"""Experiment lineage: the branched tree of experiments, per arm of work, plus the effort / open-loop view.

Every experiment has a `parent` — the run it modified, resumed or fine-tuned from, or the incumbent it tried to beat.
Where the data states it (`parent` + `parent_basis` in experiments_*.json, recovered from each experiment's text and
report), that wins. Otherwise a deterministic rule infers it and says so (`basis: "inferred"`):
  1. the latest earlier ADOPTED experiment on the same story branch (the incumbent it was trying to beat);
  2. else the latest earlier experiment on the same branch;
  3. else, for a side branch, the latest experiment on `main` at or before the branch's first date (the fork point).

Open loops — what needs managing when many experiments run in parallel:
  running              still running;
  needs decision       inconclusive and nothing built on it since;
  parked               held and nothing built on it since (waiting for a trigger: data, a rule, a review).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date

LOWER_IS_BETTER = re.compile(
    r"\b(cer|wer|eer|far|frr|error|loss|wrong|silent|latency|p95|p50|nCER|bCER|review rate)\b",
    re.I,
)
_NUM = re.compile(r"[-+]?\d*\.?\d+")


def _num(v) -> float | None:
    s = str(v or "")
    m = _NUM.search(s.replace(",", ""))
    if not m:
        return None
    x = float(m.group(0))
    return x / 100 if "%" in s[m.end() : m.end() + 2] and x > 1 else x


def _dk(d: str | None) -> str:
    return str(d or "")[:10]


def build(d: dict) -> dict:
    exps = (d.get("experiments") or {}).get("items", [])
    stories = {s["id"]: s for s in (d.get("stories") or {}).get("items", [])}
    # where each experiment sits in its story: branch + step order (the first step that references it)
    where: dict[str, tuple[str, int, str]] = {}
    for sid, st in stories.items():
        for i, p in enumerate(st.get("steps", [])):
            for e in p.get("experiments") or []:
                where.setdefault(e, (p.get("branch") or "main", i, p.get("id")))
    by_id = {x["id"]: x for x in exps}
    order = {x["id"]: i for i, x in enumerate(exps)}

    rows = []
    for x in exps:
        br, si, step = where.get(x["id"], (x.get("branch") or "main", 10_000, None))
        rows.append(
            {
                "id": x["id"],
                "story": x.get("story") or "other",
                "branch": x.get("branch") or br,
                "step": step,
                "date": _dk(x.get("date")),
                "title": x.get("title", x["id"]),
                "outcome": x.get("outcome") or "unknown",
                "change": x.get("change"),
                "criterion": x.get("criterion"),
                "metrics": x.get("metrics") or [],
                "report": x.get("report"),
                "commit": x.get("commit"),
                "wandb": x.get("wandb"),
                "_si": si,
                "_o": order[x["id"]],
            }
        )
    by_story: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_story[r["story"]].append(r)
    for rs in by_story.values():
        rs.sort(key=lambda r: (r["date"], r["_si"], r["_o"]))

    # parents
    for sid, rs in by_story.items():
        for i, r in enumerate(rs):
            x = by_id[r["id"]]
            if "parent" in x and x.get("parent_basis"):
                r["parent"], r["basis"] = x.get("parent"), x.get("parent_basis")
                continue
            earlier = [q for q in rs[:i] if q["date"] <= r["date"]]
            same = [q for q in earlier if q["branch"] == r["branch"]]
            pick = next(
                (q for q in reversed(same) if q["outcome"] == "adopted"), None
            ) or (same[-1] if same else None)
            if pick is None and r["branch"] != "main":
                main = [q for q in earlier if q["branch"] == "main"]
                pick = next(
                    (q for q in reversed(main) if q["outcome"] == "adopted"), None
                ) or (main[-1] if main else None)
            r["parent"], r["basis"] = (
                (pick["id"], "inferred") if pick else (None, "root")
            )
    for (
        sid,
        rs,
    ) in (
        by_story.items()
    ):  # a parent always comes before its child (dates can be month-only)
        changed, budget = (
            True,
            len(rs) ** 2 + 1,
        )  # bounded: a cycle (reported by check) must not hang the build
        while changed and budget > 0:
            changed, budget = False, budget - 1
            pos = {r["id"]: i for i, r in enumerate(rs)}
            for i, r in enumerate(rs):
                p = pos.get(r.get("parent") or "")
                if p is not None and p > i:
                    rs.insert(p, rs.pop(i))
                    changed = True
                    break
    children: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        if r.get("parent"):
            children[r["parent"]].append(r["id"])
    today = date.today().isoformat()
    for r in rows:
        r["children"] = children.get(r["id"], [])
        loop = None
        if r["outcome"] == "running":
            loop = "running"
        elif r["outcome"] == "inconclusive" and not r["children"]:
            loop = "needs decision"
        elif r["outcome"] == "held" and not r["children"]:
            loop = "parked"
        r["loop"] = loop
        r["age_days"] = _age(r["date"], today)
        km = next(
            (
                (m.get("name"), _num(m.get("value")), m.get("value"))
                for m in r["metrics"]
                if _num(m.get("value")) is not None
            ),
            None,
        )
        r["key"] = {"name": km[0], "value": km[1], "text": km[2]} if km else None
        r.pop("_si", None)
        r.pop("_o", None)

    arms = []
    for sid, rs in by_story.items():
        st = stories.get(sid, {})
        branches = []
        for r in rs:  # lane order = first appearance, main first
            if r["branch"] not in branches:
                branches.append(r["branch"])
        if "main" in branches:
            branches.remove("main")
            branches.insert(0, "main")
        names = Counter(
            m.get("name")
            for r in rs
            for m in r["metrics"]
            if _num(m.get("value")) is not None
        )
        key = names.most_common(1)[0][0] if names else None
        frontier = []
        if (
            key and names[key] >= 4
        ):  # fewer points rarely share one eval split: no frontier
            lower = bool(LOWER_IS_BETTER.search(key))
            best = None
            for r in rs:
                v = next(
                    (
                        _num(m.get("value"))
                        for m in r["metrics"]
                        if m.get("name") == key
                    ),
                    None,
                )
                if v is None:
                    continue
                if r["outcome"] != "abandoned" and (
                    best is None or (v < best if lower else v > best)
                ):
                    best = v
                frontier.append(
                    {
                        "id": r["id"],
                        "date": r["date"],
                        "value": v,
                        "best": best,
                        "outcome": r["outcome"],
                    }
                )
        arms.append(
            {
                "id": sid,
                "title": st.get("title", sid),
                "status": st.get("status"),
                "home": st.get("home"),
                "branches": branches,
                "rows": [r["id"] for r in rs],
                "counts": dict(Counter(r["outcome"] for r in rs)),
                "first": rs[0]["date"],
                "last": rs[-1]["date"],
                "open": sum(1 for r in rs if r["loop"]),
                "key": key,
                "lower_is_better": bool(key and LOWER_IS_BETTER.search(key)),
                "frontier": frontier,
            }
        )
    arms.sort(key=lambda a: a["last"], reverse=True)
    n = len(rows)
    coverage = {
        k: sum(1 for r in rows if r.get(k)) for k in ("report", "commit", "wandb")
    }
    stated = sum(1 for r in rows if r["basis"] == "stated")
    return {
        "rows": rows,
        "arms": arms,
        "total": n,
        "coverage": coverage,
        "stated_parents": stated,
        "open": Counter(r["loop"] for r in rows if r["loop"]),
    }


def _age(d: str, today: str) -> int | None:
    try:
        return (
            date.fromisoformat(today)
            - date.fromisoformat(d if len(d) == 10 else (d + "-15")[:10])
        ).days
    except ValueError:
        return None


def check(lin: dict) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    ids = {r["id"]: r for r in lin["rows"]}
    for r in lin["rows"]:
        p = r.get("parent")
        if p and p not in ids:
            errors.append(f"experiments: {r['id']} parent {p} unknown")
        elif p and ids[p]["date"][: len(r["date"])] > r["date"][: len(ids[p]["date"])]:
            warnings.append(f"experiments: {r['id']} parent {p} is dated after it")
        seen, cur = set(), r["id"]
        while cur:
            if cur in seen:
                errors.append(f"experiments: lineage cycle through {r['id']}")
                break
            seen.add(cur)
            cur = ids.get(cur, {}).get("parent")
    return errors, warnings
