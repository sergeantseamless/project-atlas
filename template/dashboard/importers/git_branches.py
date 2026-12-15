#!/usr/bin/env python3
"""Snapshot every remote branch against the base branch into dashboard/data/branches.json (stdlib + git; `gh` optional).

For each branch: ahead/behind the base, last commit, author, changed files (+/-), the atlas areas those files belong to
(atlas.config.json `areas.<area>.paths`, longest prefix wins), ticket ids (config `branches.ticket_pattern`) found in the
branch name and its commit subjects, and its pull request (via `gh`, if installed and signed in). Also: files that two or
more live branches change (collision risk) and the base branch's recent commits by area ("shipped").

    python3 dashboard/importers/git_branches.py [--fetch]

Read-only: it never checks out, creates or deletes a branch. `--fetch` runs `git fetch --prune` first.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from collections import defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parent
CONFIG = json.loads((HERE / "atlas.config.json").read_text())
OUT = HERE / "data" / "branches.json"
DEFAULTS = {
    "remote": "origin",
    "base": "main",
    "exclude": [],
    "ticket_pattern": r"\b([A-Za-z][A-Za-z0-9]+-\d+)\b",
    "ticket_prefixes": [],
    "active_days": 14,
    "stale_days": 60,
    "recent_days": 30,
    "max_files": 60,
    "max_commits": 15,
}


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout


def area_of(path: str, rules: list[tuple[str, str]]) -> str | None:
    for prefix, area in rules:  # sorted longest prefix first
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return area
    return None


def tickets_in(text: str, pat: re.Pattern, prefixes: set[str]) -> list[str]:
    out = []
    for m in pat.finditer(text or ""):
        t = m.group(1).upper()
        if (not prefixes or t.split("-")[0] in prefixes) and t not in out:
            out.append(t)
    return out


def prs_by_branch() -> dict[str, dict]:
    if not shutil.which("gh"):
        return {}
    try:
        raw = subprocess.run(
            [
                "gh",
                "pr",
                "list",
                "--state",
                "all",
                "--limit",
                "1000",
                "--json",
                "number,title,state,isDraft,headRefName,url,mergedAt,createdAt,author",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        ).stdout
    except (subprocess.SubprocessError, OSError):
        return {}
    out: dict[str, dict] = {}
    for p in sorted(
        json.loads(raw), key=lambda p: p["number"]
    ):  # the latest PR for a head branch wins
        out[p["headRefName"]] = {
            "number": p["number"],
            "title": p["title"],
            "state": p["state"].lower(),
            "draft": p["isDraft"],
            "url": p["url"],
            "author": (p.get("author") or {}).get("login"),
            "created": (p.get("createdAt") or "")[:10] or None,
            "merged": (p.get("mergedAt") or "")[:10] or None,
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--fetch", action="store_true", help="git fetch --prune before reading branches"
    )
    a = ap.parse_args()
    cfg = {**DEFAULTS, **(CONFIG.get("branches") or {})}
    remote, base = cfg["remote"], f"{cfg['remote']}/{cfg['base']}"
    try:
        if a.fetch:
            git("fetch", remote, "--prune", "--quiet")
        git("rev-parse", "--verify", "--quiet", base)
    except subprocess.CalledProcessError:
        print(
            f"no {base}: set atlas.config.json branches.remote/base, or add the remote and run with --fetch"
        )
        return 1
    rules = sorted(
        (
            (p, area)
            for area, spec in (CONFIG.get("areas") or {}).items()
            for p in spec.get("paths", [])
        ),
        key=lambda r: -len(r[0]),
    )
    pat, prefixes = re.compile(cfg["ticket_pattern"]), set(cfg["ticket_prefixes"])
    excl = [re.compile(x) for x in cfg["exclude"]]
    prs = prs_by_branch()
    today = date.today()
    items = []
    for line in git(
        "for-each-ref",
        f"refs/remotes/{remote}",
        "--format=%(refname:short)\t%(committerdate:short)\t%(authorname)\t%(objectname:short)",
    ).splitlines():
        ref, day, author, sha = line.split("\t")
        name = ref.removeprefix(remote + "/")
        if (
            name in ("HEAD", cfg["base"])
            or ref == remote
            or any(x.search(name) for x in excl)
        ):
            continue
        behind, ahead = (
            int(x)
            for x in git(
                "rev-list", "--left-right", "--count", f"{base}...{ref}"
            ).split()
        )
        files, ins, dels = [], 0, 0
        if ahead:
            mb = git("merge-base", base, ref).strip()
            for row in git("diff", "--numstat", mb, ref).splitlines():
                i, d, f = row.split("\t", 2)
                f = f.split(" => ")[-1].replace("}", "").replace("{", "")
                ins += int(i) if i.isdigit() else 0
                dels += int(d) if d.isdigit() else 0
                files.append(f)
        commits = [
            dict(zip(("sha", "date", "subject"), c.split("\t", 2)))
            for c in git(
                "log",
                f"-{cfg['max_commits']}",
                "--date=short",
                "--format=%h\t%ad\t%s",
                f"{base}..{ref}",
            ).splitlines()
        ]
        area_n: dict[str, int] = defaultdict(int)
        for f in files:
            area_n[area_of(f, rules) or "other"] += 1
        age = (today - date.fromisoformat(day)).days
        pr = prs.get(name)
        if (pr and pr["state"] == "merged") or ahead == 0:
            state = "merged"
        elif age <= cfg["active_days"]:
            state = "active"
        elif age <= cfg["stale_days"]:
            state = "idle"
        else:
            state = "stale"
        tix = tickets_in(name, pat, prefixes)
        for c in commits:
            tix += [t for t in tickets_in(c["subject"], pat, prefixes) if t not in tix]
        if pr:
            tix += [t for t in tickets_in(pr["title"], pat, prefixes) if t not in tix]
        items.append(
            {
                "id": name,
                "name": name,
                "author": author,
                "last_commit": day,
                "age_days": age,
                "sha": sha,
                "ahead": ahead,
                "behind": behind,
                "files_changed": len(files),
                "insertions": ins,
                "deletions": dels,
                "areas": [k for k, _ in sorted(area_n.items(), key=lambda kv: -kv[1])],
                "area_files": dict(area_n),
                "tickets": tix,
                "pr": pr,
                "state": state,
                "commits": commits,
                "files": files[: cfg["max_files"]],
            }
        )
    items.sort(key=lambda b: (b["state"] == "merged", b["age_days"], b["name"]))
    touch: dict[str, list[str]] = defaultdict(list)
    for b in items:
        if b["state"] in ("active", "idle"):
            for f in b["files"]:
                touch[f].append(b["name"])
    overlaps = [
        {"file": f, "area": area_of(f, rules), "branches": bs}
        for f, bs in sorted(touch.items())
        if len(bs) > 1
    ]
    recent = []
    log = git(
        "log",
        base,
        f"--since={cfg['recent_days']} days ago",
        "--date=short",
        "--format=@@%h\t%ad\t%an\t%s",
        "--name-only",
    )
    for chunk in log.split("@@")[1:]:
        head, *paths = [x for x in chunk.splitlines() if x.strip()]
        sha, day, author, subject = head.split("\t", 3)
        area_n = defaultdict(int)
        for p in paths:
            area_n[area_of(p, rules) or "other"] += 1
        m = re.search(r"\(#(\d+)\)\s*$", subject)
        recent.append(
            {
                "sha": sha,
                "date": day,
                "author": author,
                "subject": subject,
                "pr": int(m.group(1)) if m else None,
                "areas": [k for k, _ in sorted(area_n.items(), key=lambda kv: -kv[1])],
                "tickets": tickets_in(subject, pat, prefixes),
            }
        )
    OUT.write_text(
        json.dumps(
            {
                "updated": today.isoformat(),
                "base": base,
                "base_sha": git("rev-parse", "--short", base).strip(),
                "items": items,
                "overlaps": overlaps,
                "recent": recent,
            },
            indent=1,
        )
        + "\n"
    )
    by = defaultdict(int)
    for b in items:
        by[b["state"]] += 1
    print(
        f"{len(items)} branches ({dict(by)}), {len(overlaps)} shared files, {len(recent)} recent commits on {base} -> {OUT.relative_to(REPO)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
