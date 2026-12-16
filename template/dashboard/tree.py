"""Explore projection: one nested project graph built from the atlas data (dashboard/data/*.json).

Model once, draw many views. The Map frames, stories, lineage, plans and loose ends already exist as data; this module
projects them into ONE tree of boxes (``parent``) plus typed links (``edges``) between any two boxes. The browser only
draws it: it decides what is visible (opened boxes + lenses) and rolls each edge up to the nearest visible ancestor.

Containment rules (each box appears exactly once):
- the overview frame's lanes are the top-level groups; a map box that ``opens`` a frame contains that frame's lanes
  (first claim in breadth-first order wins; later ``opens`` of the same frame become a ``jump`` link);
- a story (arm of work) lives inside the box named by its ``home``; its spine steps (start / decision / pivot / deploy /
  hold / milestone / abandon) are shown in order, and the experiments and observations that led to a spine step are
  nested inside it as its evidence;
- a plan lives inside its ``node`` and contains its revisions (old paths stay, with the reason they were replaced);
- datasets, labeling efforts and models form a separate lineage group; map boxes ``bind`` to them with links that the
  browser shows only for the selected box.

Every box has a lifecycle ``state`` and a ``lens``: ``now`` (default), ``plan`` (planned work and plan revisions) or
``history`` (abandoned / retired / superseded / stranded — the lines not pursued).
"""

from __future__ import annotations

import re
from collections import defaultdict

BUDGET = (
    12  # max boxes visible inside one open box in the default lens (clutter budget)
)

STATE = {
    "deployed": "live",
    "live": "live",
    "shadow": "live",
    "adopted": "live",
    "binding": "live",
    "done": "live",
    "pass": "live",
    "active": "active",
    "ongoing": "active",
    "running": "active",
    "open": "active",
    "held": "held",
    "inconclusive": "held",
    "rollback": "rollback",
    "planned": "planned",
    "pending": "planned",
    "research": "research",
    "off": "off",
    "reference": "reference",
    "legacy": "retired",
    "retired": "retired",
    "superseded": "superseded",
    "stranded": "stranded",
    "abandoned": "abandoned",
}
HISTORY = {"retired", "superseded", "stranded", "abandoned"}
SPINE = {"start", "decision", "pivot", "deploy", "hold", "milestone", "abandon"}


def state_of(*vals) -> str | None:
    for v in vals:
        if v:
            s = STATE.get(str(v).lower().strip())
            if s:
                return s
    return None


def lens_of(state: str | None) -> str:
    if state in HISTORY:
        return "history"
    if state == "planned":
        return "plan"
    return "now"


def _lane_title(t: str) -> tuple[str, str]:
    m = re.match(r"^(.*?)\s*\((.*)\)\s*$", t or "")
    head, sub = (m.group(1), m.group(2)) if m else (t or "", "")
    return head[:1].upper() + head[1:].lower(), sub


def build(d: dict) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    order = [0]

    def add(nid: str, parent: str | None, title: str, kind: str, **kw) -> str:
        order[0] += 1
        st = kw.pop("state", None)
        nodes[nid] = {
            "id": nid,
            "parent": parent,
            "title": title,
            "kind": kind,
            "state": st,
            "lens": kw.pop("lens", None) or lens_of(st),
            "order": order[0],
            **kw,
        }
        return nid

    def link(a: str, b: str, label: str = "", kind: str = "flow", **kw) -> None:
        edges.append({"from": a, "to": b, "label": label, "kind": kind, **kw})

    ents = _entity_states(d)
    frames = {f["id"]: f for f in (d.get("map") or {}).get("frames", [])}
    loose = [x for x in (d.get("loose_ends") or {}).get("items", [])]
    loose_by_code = {x["code"]: "loose:" + x["id"] for x in loose if x.get("code")}

    # ------------------------------------------------------------------ map frames → nested boxes
    def emit_frame(fid: str, container: str | None, groups: bool) -> list[str]:
        fr = frames[fid]
        made = []
        lanes = fr.get("lanes", [])
        for lane in lanes:
            parent = container
            if groups and len(lanes) > 1 or container is None:
                lt, sub = _lane_title(lane.get("title", lane["id"]))
                parent = add(
                    f"lane:{fid}/{lane['id']}",
                    container,
                    lt,
                    "group",
                    sub=sub,
                    anchor=f"frame:{fid}",
                )
            for n in lane.get("nodes", []):
                nid = f"map:{fid}/{n['id']}"
                bind_state = ents.get(n.get("bind") or "")
                add(
                    nid,
                    parent,
                    n.get("title", n["id"]),
                    n.get("type", "code"),
                    text=n.get("text", ""),
                    state=state_of(n.get("status"), bind_state),
                    anchor=nid,
                    bind=n.get("bind"),
                    step=n.get("step"),
                    dashed=bool(n.get("dashed")),
                    opens=n.get("opens"),
                    badges={
                        "loose": [
                            loose_by_code[c]
                            for c in n.get("loose", [])
                            if c in loose_by_code
                        ]
                    },
                )
                made.append((nid, n))
        for e in fr.get("edges", []):
            link(
                f"map:{fid}/{e['from']}",
                f"map:{fid}/{e['to']}",
                e.get("label", ""),
                "flow",
                style=e.get("style", "solid"),
                detail=e.get("detail", ""),
                where=fr.get("title", fid),
            )
            port_edges.append((edges[-1], fid, e))
        return made

    port_edges: list[tuple[dict, str, dict]] = []
    port_errors: list[str] = []
    if "overview" in frames:
        claimed = {"overview"}
        queue = [emit_frame("overview", None, True)]
        while queue:
            made = queue.pop(0)
            for nid, n in made:
                f = n.get("opens")
                if not f or f not in frames:
                    continue
                if f in claimed:
                    nodes[nid]["jump"] = f
                    continue
                claimed.add(f)
                fr = frames[f]
                nodes[nid]["frame"] = {
                    "id": f,
                    "title": fr.get("title", f),
                    "story": fr.get("story", ""),
                }
                count = sum(len(lane.get("nodes", [])) for lane in fr.get("lanes", []))
                queue.append(emit_frame(f, nid, count > 9))
        for f in frames:  # frames nobody opens still belong somewhere
            if f not in claimed:
                holder = add(
                    f"frame:{f}",
                    None,
                    frames[f].get("title", f),
                    "group",
                    anchor=f"frame:{f}",
                )
                emit_frame(f, holder, True)
        for (
            nid,
            n,
        ) in nodes.items():  # resolve jump targets to the box that holds the frame
            if n.get("jump"):
                n["jump"] = next(
                    (
                        k
                        for k, v in nodes.items()
                        if (v.get("frame") or {}).get("id") == n["jump"]
                    ),
                    None,
                )

        # ports: an arrow into / out of a box that opens a frame really starts or ends at one box INSIDE that frame
        # (`to_port` / `from_port` on the edge, else the frame's single entry / exit). Pointing the edge at the inner box
        # lets the browser's roll-up do the rest: closed → the arrow lands on the box; opened → on the inner box.
        def resolve(
            fid: str, nid: str, port: str | None, incoming: bool, depth: int = 0
        ) -> str:
            full = f"map:{fid}/{nid}"
            inner = (nodes.get(full, {}).get("frame") or {}).get("id")
            if not inner or depth > 6:
                return full
            if port:
                if f"map:{inner}/{port}" in nodes:
                    return resolve(inner, port, None, incoming, depth + 1)
                port_errors.append(
                    f"map:{fid}: port {port!r} is not a box in frame {inner}"
                )
                return full
            ends = _ends(frames[inner], incoming)
            return (
                resolve(inner, ends[0], None, incoming, depth + 1)
                if len(ends) == 1
                else full
            )

        for edge, fid, e in port_edges:
            edge["from"] = resolve(fid, e["from"], e.get("from_port"), False)
            edge["to"] = resolve(fid, e["to"], e.get("to_port"), True)

    # ------------------------------------------------------------------ arms of work (stories)
    stories = (d.get("stories") or {}).get("items", [])
    home_stories: dict[str, list] = defaultdict(list)
    other = None
    for st in stories:
        home = st.get("home") if st.get("home") in nodes else None
        if home is None:
            other = other or add("group:arms", None, "Other arms of work", "group")
            home = other
        home_stories[home].append(st)
        sid = add(
            f"story:{st['id']}",
            home,
            st.get("title", st["id"]),
            "arm",
            text=st.get("now", ""),
            state=state_of(st.get("status")),
            anchor=f"story:{st['id']}",
        )
        _emit_story(st, sid, add, link)

    # ------------------------------------------------------------------ plans (revisions, old paths kept)
    steps_by_ref = {
        f"{st['id']}/{p['id']}": p for st in stories for p in st.get("steps", [])
    }
    plans = (d.get("plans") or {}).get("items", [])
    plan_holder = None
    home_plans: dict[str, list] = defaultdict(list)
    for pl in plans:
        holder = pl.get("node") if pl.get("node") in nodes else None
        if holder is None:
            plan_holder = plan_holder or add(
                "group:plans", None, "Plans", "group", lens="plan"
            )
            holder = plan_holder
        revs = pl.get("revisions", [])
        cur = next(
            (r for r in revs if r.get("status") == "current"), revs[-1] if revs else {}
        )
        pid = add(
            f"plan:{pl['id']}",
            holder,
            pl.get("title", pl["id"]),
            "plan",
            lens="plan",
            state=state_of(cur.get("outcome")),
            text=cur.get("title", ""),
            anchor=f"plan:{pl['id']}",
        )
        home_plans[holder].append(pid)
        prev = None
        for r in revs:
            stp = steps_by_ref.get(r.get("step") or "")
            reason = (
                r.get("reason")
                or (stp or {}).get("result")
                or (stp or {}).get("why")
                or ""
            )
            r["_reason"] = reason
            rid = add(
                f"plan:{pl['id']}/{r['id']}",
                pid,
                r.get("title", r["id"]),
                "revision",
                lens="plan",
                state=(
                    "superseded"
                    if r.get("status") == "superseded"
                    else state_of(r.get("outcome"))
                ),
                text=" → ".join(r.get("path", [])),
                anchor=f"plan:{pl['id']}/{r['id']}",
                label=(
                    "superseded"
                    if r.get("status") == "superseded"
                    else r.get("outcome")
                ),
                revision=r.get("status"),
                date=r.get("date"),
            )
            if prev:
                was = nodes[prev]
                link(
                    prev,
                    rid,
                    "replaced by" if was.get("revision") == "superseded" else "then",
                    "plan",
                    style="dashed" if was.get("revision") == "superseded" else "solid",
                    lens="plan",
                    detail=was.get("_why", ""),
                )
            nodes[rid]["_why"] = reason
            prev = rid

    # ------------------------------------------------------------------ roadmap (what is running and what is next)
    ms = [
        m
        for m in (d.get("meta") or {}).get("milestones", [])
        if state_of(m.get("status")) in {"active", "planned", "held"}
    ]
    if ms:
        rg = add(
            "group:roadmap",
            None,
            "Roadmap",
            "group",
            sub="running and next",
            anchor="general",
        )
        prev = None
        for m in ms:
            mid = add(
                f"milestone:{m['id']}",
                rg,
                m.get("title", m["id"]),
                "milestone",
                text=m.get("summary", ""),
                state=state_of(m.get("status")),
                anchor=f"milestone:{m['id']}",
            )
            if prev:
                link(prev, mid, "then", "chain")
            prev = mid

    # ------------------------------------------------------------------ lineage (data, labeling, models)
    _emit_lineage(d, nodes, add, link)

    # bind links: map box ↔ the entity it stands for (shown only for the selected box)
    for nid, n in list(nodes.items()):
        b = n.get("bind")
        if b and b in nodes and b != nid:
            link(nid, b, "is", "bind", focus=True)

    # ------------------------------------------------------------------ badges: loose / why / not pursued / plans
    for home, sts in home_stories.items():
        why, dropped = [], []
        for st in sts:
            for p in st.get("steps", []):
                a = f"step:{st['id']}/{p['id']}"
                if p.get("kind") in {"decision", "pivot"}:
                    why.append((p.get("date") or "", a))
                if p.get("outcome") in {"abandoned", "held"} or p.get("kind") in {
                    "abandon",
                    "hold",
                }:
                    dropped.append((p.get("date") or "", a))
        b = nodes[home].setdefault("badges", {})
        b["why"] = [a for _, a in sorted(why, reverse=True)]
        b["dropped"] = [a for _, a in sorted(dropped, reverse=True)]
    for home, pids in home_plans.items():
        nodes[home].setdefault("badges", {})["plan"] = [
            nodes[p]["anchor"] for p in pids
        ]

    for n in nodes.values():
        n.pop("_why", None)
    nodes_out_errors = port_errors
    for e in edges:
        e["id"] = f"{e['kind']}:{e['from']}>{e['to']}"
    return {
        "nodes": sorted(nodes.values(), key=lambda n: n["order"]),
        "edges": edges,
        "budget": BUDGET,
        "port_errors": nodes_out_errors,
    }


def _ends(frame: dict, incoming: bool) -> list[str]:
    """A frame's entry boxes (no arrow in, at least one out) or exit boxes (no arrow out, at least one in)."""
    ids = [n["id"] for lane in frame.get("lanes", []) for n in lane.get("nodes", [])]
    ins = {e["to"] for e in frame.get("edges", [])}
    outs = {e["from"] for e in frame.get("edges", [])}
    return (
        [i for i in ids if i not in ins and i in outs]
        if incoming
        else [i for i in ids if i not in outs and i in ins]
    )


def _entity_states(d: dict) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for m in (d.get("models") or {}).get("items", []):
        out["model:" + m["id"]] = m.get("status")
    for x in (d.get("data") or {}).get("items", []):
        out["data:" + x["id"]] = x.get("status")
    for x in (d.get("data") or {}).get("labeling", []):
        out["labeling:" + x["id"]] = x.get("status")
    for s in (d.get("architecture") or {}).get("stages", []):
        out["stage:" + s["id"]] = s.get("status")
    return out


def _emit_story(st: dict, sid: str, add, link) -> None:
    """Spine steps in order per branch; experiments/observations nest inside the spine step they led to."""
    by_branch: dict[str, list] = defaultdict(list)
    for p in st.get("steps", []):
        by_branch[p.get("branch") or "main"].append(p)
    first_of: dict[str, str] = {}
    spine_ids: dict[str, list[tuple[str, str]]] = {}
    for br, steps in by_branch.items():
        container = sid
        if br != "main":
            last = steps[-1]
            container = add(
                f"branch:{st['id']}/{br}",
                sid,
                f"Branch: {br}",
                "branch",
                state=state_of(last.get("outcome")),
                text=last.get("title", ""),
            )
            first_of[br] = container
        pending: list[dict] = []
        made: list[tuple[str, str]] = []

        def step_node(p: dict, parent: str) -> str:
            a = f"step:{st['id']}/{p['id']}"
            add(
                a,
                parent,
                p.get("title", p["id"]),
                "step",
                sub=p.get("kind"),
                date=p.get("date"),
                text=p.get("result") or p.get("detail") or "",
                state=state_of(p.get("outcome")),
                anchor=a,
                label=(
                    p.get("outcome")
                    if p.get("outcome") not in (None, "n/a")
                    else p.get("kind")
                ),
            )
            return a

        for p in steps:
            if p.get("kind") in SPINE:
                a = step_node(p, container)
                for ev in pending:
                    step_node(ev, a)
                pending = []
                made.append((p.get("date") or "", a))
            else:
                pending.append(p)
        for ev in pending:  # the latest work after the last spine step
            made.append((ev.get("date") or "", step_node(ev, container)))
        for (_, a), (_, b) in zip(made, made[1:]):
            link(a, b, "then", "chain")
        spine_ids[br] = made
    main = spine_ids.get("main", [])
    for (
        br,
        cont,
    ) in first_of.items():  # fork: the main step just before the branch starts
        first_date = by_branch[br][0].get("date") or ""
        src = None
        for dt, a in main:
            if dt and dt <= first_date:
                src = a
        if src:
            link(src, cont, "branched", "chain", style="dashed")


def _emit_lineage(d: dict, nodes: dict, add, link) -> None:
    data = (d.get("data") or {}).get("items", [])
    models = (d.get("models") or {}).get("items", [])
    labeling = (d.get("data") or {}).get("labeling", [])
    if not (data or models):
        return
    g = add(
        "group:lineage",
        None,
        "Data and model lineage",
        "group",
        sub="what each model was built from",
        anchor="general",
    )
    dg = add("lin:data", g, "Datasets", "group", sub=f"{len(data)} sets")
    kinds: dict[str, str] = {}
    for x in data:
        k = x.get("kind") or "other"
        if k not in kinds:
            kinds[k] = add(f"lin:data/{k}", dg, k.capitalize(), "group")
        add(
            "data:" + x["id"],
            kinds[k],
            x.get("name", x["id"]),
            "store",
            text=x.get("count", ""),
            state=state_of(x.get("status")),
            anchor="data:" + x["id"],
        )
    if labeling:
        lg = add(
            "lin:labeling",
            g,
            "Labeling efforts",
            "group",
            sub=f"{len(labeling)} efforts",
        )
        for x in labeling:
            add(
                "labeling:" + x["id"],
                lg,
                x.get("title", x["id"]),
                "ui",
                state=state_of(x.get("status")),
                anchor="labeling:" + x["id"],
            )
    mg = add("lin:models", g, "Models", "group", sub=f"{len(models)} versions")
    by_stage: dict[str, list] = defaultdict(list)
    for m in models:
        by_stage[m.get("stage") or "other"].append(m)
    for s, ms in by_stage.items():
        sg = add(
            f"lin:models/{s}", mg, s.capitalize(), "group", sub=f"{len(ms)} versions"
        )
        for fam, fms in _families(ms).items():  # keep each open box within the budget
            parent = (
                sg
                if fam is None
                else add(
                    f"lin:models/{s}/{fam}",
                    sg,
                    fam,
                    "group",
                    sub=f"{len(fms)} versions",
                )
            )
            for m in fms:
                add(
                    "model:" + m["id"],
                    parent,
                    m.get("name", m["id"]),
                    "model",
                    text=m.get("version", ""),
                    state=state_of(m.get("status")),
                    anchor="model:" + m["id"],
                )
    ids = set(nodes)
    for x in data:
        for y in x.get("derived_from") or []:
            if "data:" + y in ids:
                link(
                    "data:" + y,
                    "data:" + x["id"],
                    "derived",
                    "lineage",
                    detail=x.get("transform", ""),
                )
    for x in labeling:
        for y in x.get("outputs") or []:
            if "data:" + y in ids:
                link("labeling:" + x["id"], "data:" + y, "produced", "lineage")
    used = {
        (x["id"], u) for x in data for u in x.get("used_by") or []
    }  # the data side records most of it
    used |= {(y, m["id"]) for m in models for y in m.get("data_ids") or []}
    trained = {m["id"]: m.get("trained_on", "") for m in models}
    for y, mid in sorted(used):
        if "data:" + y in ids and "model:" + mid in ids:
            link(
                "data:" + y,
                "model:" + mid,
                "used by",
                "lineage",
                detail=trained.get(mid, ""),
            )
    for m in models:
        r = m.get("replaced_by")
        if r and "model:" + r in ids:
            link(
                "model:" + m["id"],
                "model:" + r,
                "replaced by",
                "lineage",
                style="dashed",
            )


def _families(ms: list[dict]) -> dict[str | None, list[dict]]:
    """Split an oversized model group by id family (first token, then first two tokens); small groups stay flat."""
    if len(ms) <= BUDGET:
        return {None: ms}
    out: dict[str | None, list[dict]] = defaultdict(list)
    for m in ms:
        out[m["id"].split("-")[0]].append(m)
    for fam in [f for f, v in out.items() if len(v) > BUDGET]:
        for m in out.pop(fam):
            out["-".join(m["id"].split("-")[:2])].append(m)
    return out


def check(tree: dict, d: dict) -> tuple[list[str], list[str]]:
    """Invariants of the projection. Returns (errors, warnings)."""
    errors: list[str] = list(tree.get("port_errors") or [])
    warnings: list[str] = []
    ids = {n["id"] for n in tree["nodes"]}
    for n in tree["nodes"]:
        if n["parent"] is not None and n["parent"] not in ids:
            errors.append(f"tree: {n['id']} has unknown parent {n['parent']}")
    for e in tree["edges"]:
        for end in ("from", "to"):
            if e[end] not in ids:
                errors.append(f"tree: edge {e['id']} has unknown {end} {e[end]}")
    kids: dict[str, list] = defaultdict(list)
    for n in tree["nodes"]:
        kids[n["parent"]].append(n)
    for pid, ch in kids.items():
        now = [c for c in ch if c["lens"] == "now"]
        if len(now) > BUDGET:
            warnings.append(
                f"budget: {pid or 'root'} shows {len(now)} boxes in the default lens (> {BUDGET})"
            )
    stories = {st["id"]: st for st in (d.get("stories") or {}).get("items", [])}
    steps = {f"{s}/{p['id']}" for s, st in stories.items() for p in st.get("steps", [])}
    decisions = {x["id"] for x in (d.get("decisions") or {}).get("items", [])}
    for st in stories.values():
        if st.get("home") and f"{st['home']}" not in ids and "_from" not in st:
            errors.append(f"stories: {st['id']} home {st['home']} is not a box")
    for pl in (d.get("plans") or {}).get("items", []):
        revs = pl.get("revisions", [])
        cur = [r for r in revs if r.get("status") == "current"]
        if len(cur) != 1:
            errors.append(
                f"plans: {pl['id']} has {len(cur)} current revisions (needs exactly 1)"
            )
        # an inherited story / plan (`_from`) keeps its box up a level
        if pl.get("node") not in ids and "_from" not in pl:
            errors.append(f"plans: {pl['id']} node {pl.get('node')} is not a box")
        for r in revs:
            if r.get("status") not in {"current", "superseded", "done"}:
                errors.append(
                    f"plans: {pl['id']}/{r.get('id')} status {r.get('status')!r}"
                )
            if r.get("status") == "superseded" and not r.get("_reason"):
                errors.append(
                    f"plans: {pl['id']}/{r.get('id')} is superseded without a reason"
                )
            if r.get("step") and r["step"] not in steps:
                errors.append(f"plans: {pl['id']}/{r['id']} step {r['step']} unknown")
            if r.get("decision") and r["decision"] not in decisions:
                errors.append(
                    f"plans: {pl['id']}/{r['id']} decision {r['decision']} unknown"
                )
    return errors, warnings
