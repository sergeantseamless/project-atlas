#!/usr/bin/env python3
"""Atlas server — serves the project dashboard, its data, read-only repo docs, and the comment store.

Stdlib only (runs with any python3, no venv needed). Nothing leaves the machine: binds 127.0.0.1 by default.

    python3 dashboard/serve.py                    # http://127.0.0.1:8790 (every level under --root, default this repo)
    python3 dashboard/serve.py --root ~/Documents/repos   # one page for every repo/folder that has an atlas level
    python3 dashboard/serve.py --list-scopes      # the atlas levels (scopes) under --root
    python3 dashboard/serve.py --check [--scope ID]   # validate each level's data (ids, refs, cross-links)
    python3 dashboard/serve.py --verify [--scope ID]  # check atlas claims against the code and git (live models, refs)
    python3 dashboard/serve.py --init-scope PATH --title T [--areas a,b]   # make PATH an atlas level
    python3 dashboard/serve.py --exp-open ID --story S --title T [--parent P --question Q --criterion C --change X --branch B]
    python3 dashboard/serve.py --exp-close ID --outcome adopted|held|abandoned|inconclusive --result "…" [--metric "name=value"]
    python3 dashboard/serve.py --inbox            # print open comment threads (for Claude sessions)
    python3 dashboard/serve.py --reply ID "text"  # answer a thread as claude
    python3 dashboard/serve.py --resolve ID       # mark a thread resolved

Levels: see scopes.py. Every /api/* and file endpoint takes ?scope=<id> (default: the root level).

Comments are an append-only event log per level (dashboard/comments.jsonl here, <folder>/.atlas/comments.jsonl):
    {"id", "ts", "type": "comment", "anchor", "author", "text", "parent"}   # parent = root comment id or null
    {"id", "ts", "type": "status", "target": root id, "status": "open|resolved", "author"}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import subprocess
import sys
import textwrap
import threading
import uuid
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flow as code_flow  # noqa: E402  (inside a function: its checks, loops and exits)
import flow_java  # noqa: E402  (the same flowcharts for Java files, e.g. a mounted Java repo)
import lineage as exp_lineage  # noqa: E402  (experiment tree + open loops)
import scopes  # noqa: E402  (atlas levels: discovery, config + data inheritance)
import tree as explore_tree  # noqa: E402  (Explore projection, same folder)

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
DATA_DIR = HERE / "data"
COMMENTS = HERE / "comments.jsonl"
# Everything specific to one repo lives in atlas.config.json (title, data root, sibling repos, live-model rule, map bands).
CONFIG: dict = (
    json.loads((HERE / "atlas.config.json").read_text())
    if (HERE / "atlas.config.json").exists()
    else {}
)


def _find_sibling(prefix: str, dirname: str, repo: Path = REPO) -> Path:
    """A sibling repo (refs `<prefix>:path`), found next to `repo` or any parent (worktrees sit deeper)."""
    env = os.environ.get(f"ATLAS_{prefix.upper()}_REPO")
    if env:
        return Path(env).resolve()
    hits = [p / dirname for p in repo.parents if (p / dirname / ".git").exists()]
    return (hits[0] if hits else repo.parent / dirname).resolve()


SIBLINGS: dict[str, Path] = {
    k: _find_sibling(k, v) for k, v in (CONFIG.get("siblings") or {}).items()
}

# Atlas levels under ROOT, discovered once (init_scopes; /api/scopes?refresh=1 re-runs it).
ROOT = REPO
SCOPES: dict[str, scopes.Scope] = {}


def init_scopes(root: Path = REPO) -> dict[str, scopes.Scope]:
    global ROOT, SCOPES
    ROOT = Path(root).expanduser().resolve()
    SCOPES = scopes.discover(ROOT)
    return SCOPES


def get_scope(sid: str | None) -> scopes.Scope | None:
    """Look a scope id up in the discovered levels only (ids are never joined into paths)."""
    if not SCOPES:
        init_scopes(ROOT)
    return SCOPES.get(sid or "")


def scope_config(sc: scopes.Scope) -> dict:
    return scopes.effective_config(SCOPES, sc.id)


def scope_siblings(sc: scopes.Scope) -> dict[str, Path]:
    if sc.repo is None:
        return {}
    if sc.repo == REPO:
        return SIBLINGS
    sib = scope_config(sc).get("siblings") or {}
    return {k: _find_sibling(k, v, sc.repo) for k, v in sib.items()}


# Text-ish files the doc viewer may serve. Images/data never (they may be PII).
VIEWABLE = {
    ".md",
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".py",
    ".sh",
    ".cfg",
    ".ini",
    ".csv",
    ".jsonl",
    "Makefile",
    # code the drawer colours (app.js hlLines); never .env and the like, which can hold secrets
    ".sql",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".scala",
    ".java",
    ".go",
    ".rs",
    ".kt",
    ".tf",
    "Dockerfile",
}
MAX_VIEW_BYTES = 2_000_000
_lock = threading.Lock()

STATUSES = {
    "deployed",
    "active",
    "held",
    "rollback",
    "retired",
    "stranded",
    "abandoned",
    "planned",
    "reference",
    "unknown",
    "binding",
    "superseded",
    "open",
    "done",
    "pass",
    "fail",
    "info",
    "pending",
}


# ----------------------------------------------------------------------------------------------- data
def load_data(data_dir: Path | None = None) -> tuple[dict, list[str]]:
    """Merge <data_dir>/*.json (default dashboard/data) into one object; see scopes.merge_dir."""
    return scopes.merge_dir(data_dir or DATA_DIR)


def own_data(sc: scopes.Scope) -> tuple[dict, list[str]]:
    """A level's own files only (no inheritance). This repo's level goes through load_data() (tests patch it)."""
    return load_data() if sc.data_dir == DATA_DIR else scopes.merge_dir(sc.data_dir)


def _code_ok(c) -> bool:
    return isinstance(c, str) or (
        isinstance(c, list) and all(isinstance(x, str) for x in c)
    )


COUNT_ONLY = re.compile(r"^[a-z0-9-]+:([A-Za-z0-9-]+|\*)$")


def cloud_config_errors(c) -> list[str]:
    """Shape of the `cloud` config (importers/cloud.py): regions, unique group ids, count_only patterns."""
    if not isinstance(c, dict):
        return ["must be an object"]
    out = []
    regions = c.get("regions")
    if not isinstance(regions, list) or not all(isinstance(r, str) for r in regions):
        out.append("regions must be a list of strings")
    groups = c.get("group_tags") or []
    gids = [g.get("id") if isinstance(g, dict) else None for g in groups]
    if not isinstance(groups, list) or None in gids or "" in gids:
        out.append("group_tags must be a list of {id, label, keys}")
    for d in sorted({g for g in gids if g and gids.count(g) > 1}):
        out.append(f"group_tags: duplicate id {d}")
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, dict) and not (
            isinstance(g.get("keys"), list)
            and all(isinstance(k, str) for k in g["keys"])
        ):
            out.append(f"group_tags:{g.get('id')}: keys must be a list of strings")
    for p in c.get("count_only") or []:
        if not isinstance(p, str) or not COUNT_ONLY.match(p):
            out.append(f"count_only: {p!r} is not svc:type or svc:*")
    tpl = c.get("console")
    if tpl is not None and not str(tpl).startswith("https://"):
        out.append("console must be an https:// URL template")
    # tag keys that may hold secrets are dropped by the importer anyway; refuse them here so the config says what happens
    keys = [("keep_tags", k) for k in c.get("keep_tags") or []]
    keys += [
        (f"group_tags:{g.get('id')}", k)
        for g in groups
        if isinstance(groups, list) and isinstance(g, dict)
        for k in g.get("keys") or []
        if isinstance(g.get("keys"), list)
    ]
    cost = c.get("cost") or {}
    if not isinstance(cost, dict):
        out.append("cost must be an object")
        cost = {}
    if cost.get("group_tag"):
        keys.append(("cost.group_tag", cost["group_tag"]))
    for where, k in keys:
        if not isinstance(k, str) or scopes.SECRET_TAG.search(k):
            out.append(f"{where}: {k!r} looks secret-like (or is not a string)")
    m = cost.get("months")
    if m is not None and not (
        isinstance(m, int) and not isinstance(m, bool) and 1 <= m <= 36
    ):
        out.append("cost.months must be an integer from 1 to 36")
    cap = c.get("max_items_per_type")
    if cap is not None and not (
        isinstance(cap, int) and not isinstance(cap, bool) and cap >= 1
    ):
        out.append("max_items_per_type must be a positive integer")
    return out


def check_data(sid: str = "") -> int:
    """Full check of a level's own data; the projection + lineage run on its effective (inherited) data."""
    sc = get_scope(sid)
    data, errors = own_data(sc)
    eff = data if sc.parent is None else scopes.load_scope_data(SCOPES, sc.id)[0]
    warn: list[str] = []
    ids: dict[str, set] = {}
    for key in (
        "models",
        "data",
        "stories",
        "experiments",
        "decisions",
        "loose_ends",
        "docs",
    ):
        seen: set = set()
        for it in (data.get(key) or {}).get("items", []):
            i = it.get("id")
            if not i:
                errors.append(f"{key}: item without id: {str(it)[:80]}")
            elif i in seen:
                errors.append(f"{key}: duplicate id {i}")
            seen.add(i)
            st = it.get("status")
            if st and st not in STATUSES:
                warn.append(f"{key}:{i}: unknown status {st!r}")
        ids[key] = seen
    arch = data.get("architecture") or {}
    ids["stages"] = {s.get("id") for s in arch.get("stages", [])}
    for s in arch.get("stages", []):
        for e in s.get("engines", []):
            if e.get("model") and e["model"] not in ids["models"]:
                warn.append(
                    f"architecture:{s.get('id')}: engine model {e['model']!r} not in models.json"
                )
    for st in (data.get("stories") or {}).get("items", []):
        step_ids = set()
        for p in st.get("steps", []):
            if p.get("id") in step_ids:
                errors.append(
                    f"stories:{st.get('id')}: duplicate step id {p.get('id')}"
                )
            step_ids.add(p.get("id"))
            for m in p.get("models", []) or []:
                if m not in ids["models"]:
                    warn.append(
                        f"stories:{st['id']}/{p.get('id')}: model {m!r} not in models.json"
                    )
            for x in p.get("experiments", []) or []:
                if x not in ids["experiments"]:
                    warn.append(
                        f"stories:{st['id']}/{p.get('id')}: experiment {x!r} not in experiments"
                    )
    for d in (data.get("data") or {}).get("items", []):
        for src in d.get("derived_from", []) or []:
            if src not in ids["data"]:
                warn.append(f"data:{d['id']}: derived_from {src!r} unknown")
    # map frames: edges, bind anchors, opens targets, loose codes
    anchors = (
        {f"model:{i}" for i in ids["models"]}
        | {f"data:{i}" for i in ids["data"]}
        | {f"stage:{i}" for i in ids["stages"]}
    )
    anchors |= {f"component:{c.get('id')}" for c in arch.get("components", [])} | {
        f"mode:{c.get('id')}" for c in arch.get("modes", [])
    }
    anchors |= {
        f"labeling:{lab.get('id')}"
        for lab in (data.get("data") or {}).get("labeling", [])
    }
    anchors |= (
        {f"story:{i}" for i in ids["stories"]}
        | {f"exp:{i}" for i in ids["experiments"]}
        | {f"decision:{i}" for i in ids["decisions"]}
    )
    anchors |= {f"loose:{i}" for i in ids["loose_ends"]} | {
        f"engine-mode:{c.get('id')}" for c in arch.get("engine_modes", [])
    }
    perf = data.get("performance") or {}
    anchors |= {f"ac:{a.get('id')}" for a in perf.get("acceptance", [])} | {
        f"perf:{c.get('id')}" for c in perf.get("components", [])
    }
    anchors |= {
        f"milestone:{m.get('id')}"
        for m in (data.get("meta") or {}).get("milestones", [])
    } | {f"kpi:{m.get('id')}" for m in (data.get("meta") or {}).get("kpis", [])}
    anchors |= {
        f"frame:{f.get('id')}" for f in (data.get("map") or {}).get("frames", [])
    }
    all_codes = [
        it.get("code")
        for it in (data.get("loose_ends") or {}).get("items", [])
        if it.get("code")
    ]
    codes = set(all_codes)
    for c in sorted({c for c in all_codes if all_codes.count(c) > 1}):
        errors.append(f"loose_ends: duplicate code {c}")
    frames = (data.get("map") or {}).get("frames", [])
    fids = [f.get("id") for f in frames]
    for d in {x for x in fids if fids.count(x) > 1}:
        errors.append(f"map: duplicate frame id {d}")
    for fr in frames:
        fid = fr.get("id")
        nids = set()
        for lane in fr.get("lanes", []):
            for n in lane.get("nodes", []):
                if n.get("id") in nids:
                    errors.append(f"map:{fid}: duplicate node id {n.get('id')}")
                nids.add(n.get("id"))
                if n.get("bind") and n["bind"] not in anchors:
                    warn.append(f"map:{fid}/{n.get('id')}: bind {n['bind']!r} unknown")
                if not _code_ok(n.get("code", "")):
                    errors.append(
                        f"map:{fid}/{n.get('id')}: code must be a path string or a list of them"
                    )
                if n.get("opens") and n["opens"] not in fids:
                    warn.append(
                        f"map:{fid}/{n.get('id')}: opens {n['opens']!r} (frame not written yet)"
                    )
                for c in n.get("loose", []) or []:
                    if c not in codes:
                        warn.append(
                            f"map:{fid}/{n.get('id')}: loose code {c!r} unknown"
                        )
        for e in fr.get("edges", []):
            if e.get("from") not in nids or e.get("to") not in nids:
                errors.append(
                    f"map:{fid}: edge {e.get('from')}->{e.get('to')} has an unknown end"
                )
        for st in fr.get("steps", []):
            if st.get("node") not in nids:
                errors.append(
                    f"map:{fid}: step {st.get('n')} node {st.get('node')!r} unknown"
                )
    # cloud config: an inherited one is checked once, at the level that writes it
    if sc.parent is None or "cloud" in sc.own_config:
        cloud = scope_config(sc).get("cloud")
        if cloud is not None:
            errors += [f"cloud: {e}" for e in cloud_config_errors(cloud)]
            if not scopes.cloud_cache(SCOPES, sc.id):
                warn.append(
                    "cloud: configured but no snapshot yet (make atlas-cloud -> data/cloud_cache/cloud.json)"
                )
    t_err, t_warn = explore_tree.check(explore_tree.build(eff), eff)
    l_err, l_warn = exp_lineage.check(exp_lineage.build(eff))
    errors += t_err + l_err
    if (
        sc.parent is None
    ):  # a child keeps errors only: inherited cross-refs warn at the parent
        warn += t_warn + l_warn
    for w in sc.warnings:  # level discovery problems (bad scope.json etc.)
        print("ERROR", f"{sid or '(root)'}: {w}")
    errors = errors + list(sc.warnings)
    for e in errors:
        print("ERROR", e)
    for w in warn:
        print("warn ", w)
    counts = {
        k: len((data.get(k) or {}).get("items", []))
        for k in ("models", "data", "stories", "experiments", "decisions", "loose_ends")
    }
    print(
        "counts", counts, "stages", len(arch.get("stages", [])), "frames", len(frames)
    )
    print(f"{len(errors)} errors, {len(warn)} warnings")
    return 1 if errors else 0


def _hrefs(obj, out: list[str]) -> list[str]:
    if isinstance(obj, dict):
        if isinstance(obj.get("href"), str):
            out.append(obj["href"])
        for v in obj.values():
            _hrefs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _hrefs(v, out)
    return out


def _commit_exists(repo: Path, sha: str) -> bool:
    r = subprocess.run(
        ["git", "cat-file", "-e", sha + "^{commit}"], cwd=repo, capture_output=True
    )
    return r.returncode == 0


def _code_paths(c) -> list[str]:
    """A node's `code` field ("path", "path:line" or a list of them) -> paths."""
    if not c or not _code_ok(c):
        return []
    return [re.sub(r":\d+$", "", x) for x in ([c] if isinstance(c, str) else c)]


def _repo_path(h: str) -> bool:
    return bool(h) and not re.match(r"^[a-z][\w-]*:", h)


def node_code(n: dict, area_box: str | None, data: dict, areas: dict) -> list[str]:
    """Code links of a map node, in the page's order: own repo refs -> `code` -> bind target -> area's first path."""
    refs = [r.get("href", "").split("#")[0] for r in n.get("refs") or []]
    out = [h for h in refs if _repo_path(h)] or _code_paths(n.get("code"))
    kind, _, bid = str(n.get("bind") or "").partition(":")
    if not out and kind in ("model", "story"):
        key = "models" if kind == "model" else "stories"
        ent = next(
            (x for x in (data.get(key) or {}).get("items", []) if x.get("id") == bid),
            {},
        )
        hrefs = [ent.get("path"), ent.get("card")] + [
            r.get("href", "").split("#")[0] for r in ent.get("refs") or []
        ]
        out = [h for h in hrefs if h and _repo_path(h)]
    if not out and area_box in areas:
        out = (areas[area_box].get("paths") or [])[:1]
    return out


def notes_todo(a) -> int:
    """`--notes-todo FILE...`: the writer's brief (flow.skeleton per function) for one level's code, Python or Java,
    built as /api/flow builds it. Prints [{"path", "notes", "functions": [...]}]; notes is the file to write.
    """
    sc = SCOPES[a.scope or ""]
    if not sc.repo or not sc.data_dir:
        print("this level has no code or no data folder")
        return 1
    only = set(filter(None, (a.fns or "").split(",")))
    out, problems = [], 0
    for rel in a.notes_todo:
        f = _safe_file(sc.repo, rel)
        if not f or f.suffix not in _READERS:
            print(f"not a Python or Java file in {sc.repo}: {rel}", file=sys.stderr)
            problems += 1
            continue
        rel = f.relative_to(sc.repo).as_posix()
        src = f.read_text(encoding="utf-8-sig", errors="replace")
        nf = Path(sc.data_dir) / "flow_notes" / (rel + ".json")
        have = json.loads(nf.read_text()) if nf.is_file() else {}
        build, todo = _fn_builder(sc.repo, rel), []
        names = (
            _READERS[f.suffix].functions(src)
            if f.suffix == ".java"
            else code_flow._functions(src)
        )
        for name in names:
            if only and name not in only:
                continue
            sk = code_flow.skeleton(src, name, build)
            if a.every or (have.get(name) or {}).get("sha") != sk["sha"]:
                todo.append(sk)
        if only - set(names):
            print(
                f"{rel}: no function {', '.join(sorted(only - set(names)))}",
                file=sys.stderr,
            )
            problems += 1
        if todo:
            out.append({"path": rel, "notes": str(nf), "functions": todo})
    json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
    print()
    return 1 if problems else 0


def verify_sources(sid: str = "") -> int:
    """Check atlas claims against the raw sources: the models config.py loads, and every referenced file / commit."""
    sc = get_scope(sid)
    data, errors = own_data(sc)
    cfg = CONFIG if sc.data_dir == DATA_DIR else scope_config(sc)
    repo = sc.repo or sc.folder
    sibs = scope_siblings(sc)
    problems: list[str] = list(errors)
    # 1) live models: what the code actually loads vs what the atlas calls "deployed" (rules in atlas.config.json)
    models = (data.get("models") or {}).get("items", [])
    live: set[str] = set()
    for rule in (cfg.get("live_models") or []) if "models" in data else []:
        src = repo / rule["file"]
        if not src.exists():
            problems.append(f"live model rule: {rule['file']} does not exist")
            continue
        found = set(re.findall(rule["pattern"], src.read_text()))
        live |= found
        pre, stem = rule.get("atlas_prefix", ""), rule.get("stem", "")
        # a model names the rule that proves it live with `live_via` (repos with several deploy paths, e.g. SageMaker
        # registry + Ray Serve); a model without one is checked by every rule not marked "default": false
        mine = [
            m
            for m in models
            if m.get("live_via") == rule.get("id")
            or (not m.get("live_via") and rule.get("default", True))
        ]
        by_path = {
            str(m.get("path", "")).removeprefix(pre): m
            for m in mine
            if str(m.get("path", "")).startswith(pre)
        }
        for p in sorted(found):
            m = by_path.get(p)
            if m is None:
                problems.append(
                    f"live model: {rule['file']} loads {p}, no atlas model has that path"
                )
            elif m.get("status") != "deployed":
                problems.append(
                    f"live model: {rule['file']} loads {m['id']} but the atlas says {m.get('status')!r}"
                )
        for m in mine:
            p = str(m.get("path", ""))
            if (
                m.get("status") == "deployed"
                and p.startswith(pre)
                and p[len(pre) :].startswith(stem)
                and p[len(pre) :] not in found
            ):
                problems.append(
                    f"live model: atlas says {m['id']} is deployed, {rule['file']} does not load {p[len(pre):]}"
                )
    # 2) every reference points at something that exists
    refs = sorted(set(_hrefs(data, [])))
    checked = skipped = 0
    has_git = (repo / ".git").exists()
    sib = {k: v for k, v in sibs.items() if v.exists()}
    for h in refs:
        h0 = h.split("#")[0]
        if re.match(r"^(https?:|data:|hf:|mailto:)", h0) or not h0:
            continue
        pre = h0.split(":", 1)[0] if re.match(r"^[a-z][\w-]*:", h0) else ""
        local_only = any(
            h0.startswith(x) for x in cfg.get("local_only") or []
        )  # e.g. git-ignored notes
        if (
            (h0.startswith("commit:") and not has_git)
            or (pre in sibs and pre not in sib)
            or (local_only and not has_git)
        ):
            skipped += 1  # e.g. a git-archive export: no history / no sibling repo / no git-ignored local files
            continue
        checked += 1
        if pre in sibs and h0[len(pre) + 1 :].startswith("commit:"):
            ok = _commit_exists(sibs[pre], h0[len(pre) + 1 + len("commit:") :])
        elif h0.startswith("commit:"):
            ok = _commit_exists(repo, h0[len("commit:") :])
        elif pre in sibs:
            ok = (sibs[pre] / h0[len(pre) + 1 :]).exists()
        else:
            ok = (repo / h0).exists()
        if not ok:
            problems.append(f"ref: {h} does not exist")
    # 3) map node `code` paths exist; coverage = nodes whose resolved code link exists
    areas = cfg.get("areas") or {}
    nodes = covered = 0
    for fr in (data.get("map") or {}).get("frames", []):
        for lane in fr.get("lanes", []):
            for n in lane.get("nodes", []):
                for c in _code_paths(n.get("code")):
                    if not (repo / c).exists():
                        problems.append(
                            f"code: {fr.get('id')}/{n.get('id')} {c} does not exist"
                        )
                if n.get("fn"):
                    box0 = n.get("id") if (fr.get("level") or 0) == 0 else None
                    first = (node_code(n, box0, data, areas) or [""])[0].split(":")[0]
                    py = [first] if posixpath.splitext(first)[1] in _READERS else []
                    try:
                        names = {
                            f["name"]
                            for c in py
                            for f in _READERS[posixpath.splitext(c)[1]].outline(
                                (repo / c).read_text(encoding="utf-8-sig")
                            )
                            if f["kind"] == "function"
                        }
                    except (OSError, SyntaxError, ValueError):
                        names = set()
                    if n["fn"] not in names:
                        problems.append(
                            f"fn: {fr.get('id')}/{n.get('id')} {n['fn']} not found in {', '.join(py) or 'its code (no .py/.java)'}"
                        )
                box = n.get("id") if (fr.get("level") or 0) == 0 else None
                links = node_code(n, box, data, areas)
                nodes += 1
                covered += any((repo / h).exists() for h in links)
    # 3) plain-English flow notes: broken files, notes for functions that are gone, unknown boxes (stale is fine:
    #    a stale note is never shown, the boxes say what the code says until a session rewrites it)
    nd = Path(sc.data_dir) / "flow_notes" if sc.data_dir else None
    tally = {"ok": 0, "stale": 0}
    for f in sorted(nd.rglob("*.json")) if nd and nd.is_dir() else []:
        rel = f.relative_to(nd).as_posix()[: -len(".json")]
        try:
            notes = json.loads(f.read_text())
            src = (
                (repo / rel).read_text(encoding="utf-8-sig")
                if (repo / rel).is_file()
                else None
            )
        except (OSError, ValueError) as e:
            problems.append(f"notes: {rel}.json cannot be read ({e})")
            continue
        r = code_flow.notes_report(
            src,
            notes,
            (
                _fn_builder(repo, rel)
                if posixpath.splitext(rel)[1] in _READERS
                else None
            ),
        )
        tally["ok"] += len(r["ok"])
        tally["stale"] += len(r["stale"])
        problems += [
            f"notes: {rel}: {n} is not a function there now" for n in r["orphan"]
        ]
        problems += [f"notes: {rel}: {m}" for m in r["bad"]]
    for p in problems:
        print("DRIFT", p)
    if tally["ok"] or tally["stale"]:
        print(
            f"flow notes: {tally['ok']} functions current, {tally['stale']} stale (code changed; briefs: serve.py --notes-todo FILE)"
        )
    if nodes:
        print(f"code links: {covered}/{nodes} map nodes ({100 * covered / nodes:.0f}%)")
    print(
        f"live models in code: {len(live)}; refs checked: {checked} (skipped {skipped}); {len(problems)} problems"
    )
    return 1 if problems else 0


# ------------------------------------------------------------------------------------------- comments
def read_events(path: Path | None = None) -> list[dict]:
    path = path or COMMENTS
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def append_event(ev: dict, path: Path | None = None) -> dict:
    ev = {
        "id": uuid.uuid4().hex[:10],
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **ev,
    }
    path = path or COMMENTS
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, path.open("a") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def threads(path: Path | None = None) -> list[dict]:
    """Fold the event log into threads: root comment + replies + current status."""
    roots: dict[str, dict] = {}
    order: list[str] = []
    for ev in read_events(path):
        if ev.get("type") == "comment":
            if ev.get("parent") and ev["parent"] in roots:
                roots[ev["parent"]]["replies"].append(ev)
                roots[ev["parent"]]["last_ts"] = ev["ts"]
            else:
                roots[ev["id"]] = {
                    **ev,
                    "replies": [],
                    "status": "open",
                    "last_ts": ev["ts"],
                }
                order.append(ev["id"])
        elif ev.get("type") == "status" and ev.get("target") in roots:
            roots[ev["target"]]["status"] = ev.get("status", "open")
    return [roots[i] for i in order]


# ---------------------------------------------------------------------------------------------- http
def _atlas_private(rel: str) -> bool:
    """A repo path that is a local cache or an atlas log (comments, doc changes): served through /api/* only."""
    parts = {x.lower() for x in posixpath.normpath(rel).split("/")}
    if parts & {"docs_cache", "cloud_cache"}:
        return True
    return rel.lower().endswith(".jsonl") and bool(parts & {"dashboard", ".atlas"})


def _safe_file(base: Path, rel: str) -> Path | None:
    p = (base / rel).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return (
            None  # escapes the repo (e.g. a `data` symlink to the data root) -> refused
        )
    if not p.is_file():
        return None
    if p.suffix.lower() not in VIEWABLE and p.name not in VIEWABLE:
        return None
    return p


# ------------------------------------------------------------------------------------------- PR review
# A branch's code is read with git (`git cat-file`, `git diff`, `git ls-tree`): nothing is checked out. Only branches
# in this level's branches snapshot are accepted, as `<remote>/<name>` or the snapshot's own commit, so no other git
# input reaches git; paths are literal (never globs or pathspec magic).
MAX_PR_FILES = 120
_PR_CACHE: dict = (
    {}
)  # (base sha, head sha) -> pr_functions(...): commits never change, so neither does the answer
_TREES: dict = (
    {}
)  # head sha -> its file paths, for resolving imports inside a PR's code


def _git(repo: Path, *args: str, timeout: int = 30) -> str:
    # GIT_OPTIONAL_LOCKS=0: git never refreshes the index as a side effect, so reading a repo (a mounted one too)
    # writes nothing into it
    return subprocess.run(
        ["git", "--literal-pathspecs", *args],
        cwd=repo,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        capture_output=True,
        encoding="utf-8",
        errors="replace",  # a stray latin-1 byte in a branch's file must not break the whole PR
        check=True,
        timeout=timeout,
    ).stdout


def _pr_refs(sc: scopes.Scope, data: dict, branch: str) -> tuple[str, str] | None:
    """(head sha, base sha) for a branch in the snapshot, or None. head is the snapshot's commit when this clone has it
    (so the flowcharts match the snapshot's counts), else `<remote>/<branch>`; base is the merge-base with the base.
    """
    B = data.get("branches") or {}
    item = next(
        (b for b in B.get("items") or [] if branch and b.get("name") == branch), None
    )
    if not sc.repo or item is None:
        return None
    base = B.get("base") or "origin/main"
    sha = item.get("sha") if isinstance(item.get("sha"), str) else ""
    cands = [sha + "^{commit}"] if re.fullmatch(r"[0-9a-f]{7,40}", sha) else []
    cands.append(
        (base.split("/", 1)[0] if "/" in base else "origin")
        + "/"
        + branch
        + "^{commit}"
    )
    for c in cands:
        try:
            head = _git(
                sc.repo, "rev-parse", "--verify", "--quiet", "--end-of-options", c
            ).strip()
            return head, _git(sc.repo, "merge-base", base, head).strip()
        except (subprocess.SubprocessError, OSError):
            continue
    return None


def _git_file(repo: Path, ref: str, rel: str) -> str | None:
    rel = posixpath.normpath(rel)
    if rel.startswith(("/", "..", "-")) or "\0" in rel:
        return None
    try:
        return _git(repo, "cat-file", "blob", f"{ref}:{rel}")
    except (subprocess.SubprocessError, OSError):
        return None


def _changed_lines(
    repo: Path, base: str, head: str, rel: str, old: str | None = None
) -> list[list[float]]:
    """The head-side line ranges a branch changes in one file ([a, b], inclusive). A pure deletion after line a is
    [a + .5, a + .5]: it falls inside a box or function only when both of its neighbouring lines do.
    """
    paths = (
        [old, rel] if old and old != rel else [rel]
    )  # both sides of a rename, so git pairs them
    diff = _git(
        repo,
        "diff",
        "-U0",
        "-M",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        base,
        head,
        "--",
        *paths,
    )
    out: list[list[float]] = []
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        a, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        out.append([a + 0.5, a + 0.5] if n == 0 else [a, a + n - 1])
    return out


def _hits(ranges: list[list[float]], a: int, b: int) -> bool:
    return any(x <= b and a <= y for x, y in ranges)


def _defs_by_name(src: str | None) -> dict[str, list[dict]] | None:
    """name -> its defs (a property's getter and setter share one), with `start` at the first decorator; None if the
    code does not parse."""
    if src is None:
        return {}
    try:
        out: dict[str, list[dict]] = {}
        for f in code_flow.outline(src):
            if f["kind"] == "function":
                out.setdefault(f["name"], []).append(f)
        return out
    except (SyntaxError, ValueError, RecursionError):
        return None


def _body_sha(
    src: str, f: dict
) -> str:  # decorators to end, dedented: the same text moved elsewhere hashes the same
    lines = src.split("\n")[f["start"] - 1 : f["end"]]
    return hashlib.sha1(
        textwrap.dedent("\n".join(x.rstrip() for x in lines)).encode()
    ).hexdigest()


def _pr_file(repo: Path, base: str, head: str, st: str, new: str, old: str) -> dict:
    hsrc = None if st == "D" else _git_file(repo, head, new)
    bsrc = None if st == "A" else _git_file(repo, base, old)
    row = {
        "path": new,
        "old": old if old != new else None,
        "functions": [],
        "changed": [],
        "status": {"A": "added", "D": "deleted", "R": "renamed", "C": "copied"}.get(
            st, "changed"
        ),
    }
    if max(len(hsrc or ""), len(bsrc or "")) > MAX_VIEW_BYTES:
        return {**row, "error": "too large to draw"}
    hf, bf = _defs_by_name(hsrc), _defs_by_name(bsrc)
    if hf is None:
        return {**row, "error": "does not parse as Python on the branch"}
    ranges = _changed_lines(repo, base, head, new, old) if hsrc is not None else []
    out = []
    for name, defs in hf.items():
        was = (bf or {}).get(name)
        if bf is not None and not was:
            status = "new"
        elif was and sorted(_body_sha(hsrc, f) for f in defs) == sorted(
            _body_sha(bsrc, f) for f in was
        ):
            continue  # unchanged, or only moved within the file
        elif any(_hits(ranges, f["start"], f["end"]) for f in defs) or was:
            status = "changed"
        else:
            continue
        hit = [f for f in defs if _hits(ranges, f["start"], f["end"])]
        old_shas = {_body_sha(bsrc, f) for f in was or []}
        for f in defs if status == "new" or not hit else hit:
            whole = any(a <= f["start"] and f["end"] <= b for a, b in ranges)
            out.append(
                {
                    "name": name,
                    "line": f["line"],
                    "start": f["start"],
                    "end": f["end"],
                    "status": (
                        "new"  # e.g. a setter added beside an existing getter
                        if status == "changed"
                        and whole
                        and _body_sha(hsrc, f) not in old_shas
                        else status
                    ),
                    "dup": len(defs) > 1,
                }
            )
    out += [
        {
            "name": n,
            "line": d[0]["line"],
            "start": d[0]["start"],
            "end": d[0]["end"],
            "status": "removed",
            "dup": False,
        }
        for n, d in (bf or {}).items()
        if n not in hf
    ]
    return {
        **row,
        "functions": out,
        "changed": ranges,
        **(
            {
                "note": "main's version does not parse, so new and changed are not told apart"
            }
            if bf is None
            else {}
        ),
    }


def pr_functions(repo: Path, base: str, head: str) -> dict:
    """The Python functions a branch adds, changes or removes, file by file (git diff of merge-base..head)."""
    key = (base, head)
    if key in _PR_CACHE:
        return _PR_CACHE[key]
    toks = _git(
        repo, "diff", "--name-status", "-z", "-M", "--no-color", base, head
    ).split("\0")
    rows, i = [], 0
    while i < len(toks) and toks[i]:
        st = toks[i][0]
        if st in "RC":
            rows.append((st, toks[i + 2], toks[i + 1]))
            i += 3
        else:
            rows.append((st, toks[i + 1], toks[i + 1]))
            i += 2
    py = [r for r in rows if r[1].endswith(".py") or r[2].endswith(".py")]
    files = []
    for st, new, old in py[:MAX_PR_FILES]:
        try:
            files.append(_pr_file(repo, base, head, st, new, old))
        except (subprocess.SubprocessError, OSError, ValueError, RecursionError) as e:
            files.append(
                {
                    "path": new,
                    "old": None,
                    "status": "changed",
                    "functions": [],
                    "changed": [],
                    "error": f"git could not read it: {type(e).__name__}",
                }
            )
    out = {"files": files, "truncated": len(py) > MAX_PR_FILES, "head_sha": head[:12]}
    if len(_PR_CACHE) > 32:
        _PR_CACHE.clear()
    if not any("git could not" in f.get("error", "") for f in files):
        _PR_CACHE[key] = out  # a timeout on a cold repo is tried again next time
    return out


def _pr_file_info(repo, base: str, head: str, rel: str) -> dict | None:
    """One file's entry in a branch's change list (cached), or read alone when the list stopped at its cap."""
    try:
        info = pr_functions(repo, base, head)
    except (subprocess.SubprocessError, OSError, ValueError):
        info = {"files": []}
    f = next((x for x in info["files"] if x["path"] == rel), None)
    if f is None and info.get("truncated"):
        try:
            f = _pr_file(repo, base, head, "M", rel, rel)
        except (subprocess.SubprocessError, OSError, ValueError):
            f = None
    return f


def mark_changes(
    g: dict, fn: dict, start: int, ranges: list[list[float]], status: str | None
) -> dict:
    """Mark the flowchart boxes a branch adds or changes (`delta`), and keep the function's changed lines. The
    function's own box is marked when its decorators or def line changed."""
    lo, hi = (
        start - 0.5,
        fn["end"] + 0.5,
    )  # deletion points just before or after the function count too
    mine = [[max(a, lo), min(b, hi)] for a, b in ranges if a <= hi and lo <= b]

    def span(n):
        if n["kind"] == "fstart":
            return (start, fn["line"])
        a = n.get("line") or fn["line"]
        return (a, n.get("end") or a)

    hit = []
    if status == "new":
        hit = g["nodes"]
    elif status == "changed":
        hit = [n for n in g["nodes"] if _hits(mine, *span(n))]
        for (
            p,
            q,
        ) in (
            mine
        ):  # a pure deletion: when no box spans both its neighbours, the innermost box beside it
            if p != q or p % 1 == 0 or any(_hits([[p, q]], *span(n)) for n in hit):
                continue
            near = [
                n
                for n in g["nodes"]
                if n["kind"] != "fstart"
                and any(span(n)[0] <= x <= span(n)[1] for x in (p + 0.5, p - 0.5))
            ]
            if near:
                hit.append(min(near, key=lambda n: span(n)[1] - span(n)[0]))
        if (
            not hit
        ):  # listed as changed, yet no box shows it: say so on the function's own box
            hit = [n for n in g["nodes"] if n["kind"] == "fstart"]
    for n in hit:
        n["delta"] = status
    g["changed"] = mine if status else []
    return g


def _inside(base: Path, rel: str) -> str | None:
    """`base`/`rel` as a normalised path, or None when `rel` (a request's value) would leave `base`.
    normpath + startswith is the containment check CodeQL recognises (py/path-injection).
    """
    root = os.path.normpath(os.path.abspath(base))
    full = os.path.normpath(os.path.join(root, rel))
    if not full.startswith(root + os.sep):
        return None
    return full


def _flow_notes(sc: scopes.Scope, rel: str) -> dict | None:
    """The plain-English notes for repo file `rel` (flow.py, "notes"), from <data>/flow_notes/<rel>.json, or None."""
    if not sc.data_dir:
        return None
    f = _inside(Path(sc.data_dir) / "flow_notes", rel + ".json")
    if f is None:
        return None  # outside the notes folder
    try:
        return json.loads(Path(f).read_text()) if os.path.isfile(f) else None
    except (OSError, json.JSONDecodeError):
        return None  # unreadable or broken: the boxes say what the code says


def _module_finder(repo: Path, rel: str, tree: set[str] | None = None):
    """For flow.build: an import seen in repo file `rel` -> the repo path of that module, or None (never outside repo).
    `tree`: the repo's files at a branch (a PR's code), looked up there instead of on disk.
    """
    here = (repo / rel).parent

    def find(mod: str, level: int) -> str | None:
        parts = [p for p in mod.split(".") if p]
        if level:
            base = here
            for _ in range(level - 1):
                base = base.parent
            bases = [base]
        else:  # absolute: every folder from the file's own up to the repo root (src/ layouts, sub-projects).
            # A heuristic: Python does not search the importing file's folder, so a same-named sibling can win.
            bases, d = [], here
            while d == repo or repo in d.parents:
                bases.append(d)
                d = d.parent
        for b in bases:
            cands = [b.joinpath(*parts, "__init__.py")]
            if parts:
                cands.insert(0, b.joinpath(*parts[:-1], parts[-1] + ".py"))
            for c in cands:
                if tree is not None:
                    try:
                        r = c.relative_to(repo).as_posix()
                    except ValueError:  # climbs above the repo root
                        continue
                    if r in tree:
                        return r
                elif c.is_file():
                    try:
                        return c.resolve().relative_to(repo).as_posix()
                    except ValueError:
                        continue
        return None

    return find


# Java: a fully qualified type name -> its repo path, from the `src/<set>/java/` layout (main before test). One
# index per repo and HEAD; `git ls-files` only reads.
_JAVA_INDEX: dict[tuple[str, str], dict[str, str]] = {}
_JAVA_ROOT = re.compile(r"(?:^|/)src/[^/]+/java/")


def _java_index(repo: Path) -> dict[str, str]:
    try:
        head = _git(repo, "rev-parse", "HEAD", timeout=10).strip()
    except (subprocess.SubprocessError, OSError):
        head = ""
    key = (str(repo), head)
    if (
        head and key in _JAVA_INDEX
    ):  # one listing per HEAD; without git, list every time
        return _JAVA_INDEX[key]
    try:
        files = [  # _git reads pathspecs literally, so filter here
            f
            for f in _git(repo, "ls-files", "-z", timeout=60).split("\0")
            if f.endswith(".java")
        ]
    except (subprocess.SubprocessError, OSError):
        files = [
            p.relative_to(repo).as_posix()
            for p in repo.rglob("*.java")
            if not any(x.startswith(".") for x in p.relative_to(repo).parts)
        ]
    idx: dict[str, str] = {}
    for rel in sorted(f for f in files if f):
        m = None
        for m in _JAVA_ROOT.finditer(rel):
            pass
        if m is None:
            continue
        fqn = rel[m.end() : -len(".java")].replace("/", ".")
        old = idx.get(fqn)
        if old is None or (
            "src/test/" in old and "src/test/" not in rel
        ):  # main code wins
            idx[fqn] = rel
    if len(_JAVA_INDEX) > 4:
        _JAVA_INDEX.clear()
    _JAVA_INDEX[key] = idx
    return idx


def _java_finder(repo: Path):
    """For flow_java.build: a fully qualified type name -> the repo path of its file, or None."""
    idx = _java_index(repo)
    return idx.get


_JAVA_DECLARED: dict[tuple[str, float], set[str]] = {}


def _java_declared(repo: Path, rel: str) -> set[str]:
    """The methods a repo Java file declares (cached by mtime); empty when it cannot be read."""
    f = _safe_file(repo, rel)
    if not f:
        return set()
    key = (str(f), f.stat().st_mtime)
    got = _JAVA_DECLARED.get(key)
    if got is None:
        try:
            got = {
                x["name"]
                for x in flow_java.outline(
                    f.read_text(encoding="utf-8-sig", errors="replace")
                )
                if x["kind"] == "function"
            }
        except (ValueError, RecursionError, OSError):
            got = set()
        if len(_JAVA_DECLARED) > 512:
            _JAVA_DECLARED.clear()
        _JAVA_DECLARED[key] = got
    return got


def _drop_generated_calls(repo: Path, fn: dict) -> None:
    """A call into another Java file links only if that file declares the method: Lombok's builder() and getters, and
    inherited methods, have no source to open."""
    for x in code_flow._walk(fn.get("body") or []):
        if x.get("calls"):
            x["calls"] = [
                c
                for c in x["calls"]
                if not c.get("path") or c.get("fn") in _java_declared(repo, c["path"])
            ]


# code files the flowcharts read, by suffix
_READERS = {".py": code_flow, ".java": flow_java}


def _fn_builder(repo: Path, rel: str):
    """name -> the function in repo file `rel` as /api/flow draws it (same reader, call finder and dropped calls), for
    the notes tools: a box's key depends on the calls found, so the notes must be checked against the same build.
    """
    ext = posixpath.splitext(rel)[1]
    reader = _READERS[ext]
    finder = _module_finder(repo, rel) if ext == ".py" else _java_finder(repo)

    def build(src: str, name: str) -> dict | None:
        fn = reader.build(src, name, None, finder)["fn"]
        if fn and ext == ".java":
            _drop_generated_calls(repo, fn)
        return fn

    return build


_LANG = {".py": "Python", ".java": "Java"}


DOC_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,100}")


def _safe_dir(base: Path, rel: str) -> Path | None:
    if any(seg.startswith(".") for seg in rel.split("/") if seg):
        return None
    p = (base / rel).resolve()
    try:
        p.relative_to(base)
    except ValueError:
        return None
    return p if p.is_dir() else None


def list_dir(d: Path) -> list[dict]:
    """A directory for the viewer: no dot-entries, dirs first, at most 500 entries."""
    with os.scandir(d) as it:
        es = [e for e in it if not e.name.startswith(".")]
    es.sort(key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))
    return [
        {
            "name": e.name,
            "type": "dir" if e.is_dir(follow_symlinks=False) else "file",
            "size": (
                None
                if e.is_dir(follow_symlinks=False)
                else e.stat(follow_symlinks=False).st_size
            ),
        }
        for e in es[:500]
    ]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(HERE), **kw)

    def log_message(self, fmt, *args):  # quieter
        msg = fmt % args
        if "/api/" in msg or " 4" in msg or " 5" in msg:
            sys.stderr.write(msg + "\n")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text: str, code=200, ctype="text/plain; charset=utf-8"):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _data(self, sc: scopes.Scope) -> tuple[dict, list[str]]:
        return scopes.load_scope_data(SCOPES, sc.id)

    def _host_ok(self) -> bool:
        """Only answer requests addressed to this server by a loopback name (blocks DNS rebinding)."""
        port = self.server.server_address[1]
        host = (self.headers.get("Host") or "").lower()
        return host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _not_static(self) -> bool:
        """Local caches and the comment log are read through the scoped /api/* endpoints only, never as
        static files. Checked on the resolved file path, so //, /./, .. and case variants cannot slip by.
        """
        fs = Path(self.translate_path(self.path)).resolve()
        parts = {x.lower() for x in fs.parts}
        return fs.suffix.lower() == ".jsonl" or bool(
            parts & {"docs_cache", "cloud_cache"}
        )

    def do_HEAD(self):  # noqa: N802
        if not self._host_ok():
            return self._text("forbidden host", 403)
        if self._not_static():
            return self._text("not found", 404)
        return super().do_HEAD()

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._text("forbidden host", 403)
        u = urlparse(self.path)
        path = unquote(u.path)
        qs = parse_qs(u.query)
        if (
            not path.startswith(("/api/", "/repo/", "/repo-dir/"))
            and self._not_static()
        ):
            return self._text("not found", 404)
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path in ("/", ""):
            self.path = "/index.html"
            return super().do_GET()
        sc = get_scope(qs.get("scope", [""])[0])
        if sc is None:  # the page's own static files never depend on the level
            static = (
                None if path.startswith("/api/") else _inside(HERE, path.lstrip("/"))
            )
            if static is None or not os.path.isfile(static):
                return self._json({"error": "unknown scope"}, 404)
            return super().do_GET()
        if path == "/api/scopes":
            if qs.get("refresh") == ["1"]:
                init_scopes(ROOT)
            return self._json(scopes.tree_json(SCOPES))
        if path == "/api/data":
            data, errors = self._data(sc)
            data["_errors"] = errors
            return self._json(data)
        if path == "/api/experiments":
            return self._json(exp_lineage.build(self._data(sc)[0]))
        if path == "/api/tree":
            return self._json(explore_tree.build(self._data(sc)[0]))
        if path == "/api/comments":
            return self._json(threads(sc.comments) if sc.comments else [])
        if path == "/api/config":
            cfg = scope_config(sc)
            return self._json(
                {
                    "title": cfg.get("title", "Project Atlas"),
                    "author": cfg.get("author", "me"),
                    "data_root": cfg.get("data_root", ""),
                    "siblings": sorted(scope_siblings(sc)),
                    "review": bool(cfg.get("review_progress_url")),
                    "map": cfg.get("map") or {},
                    # work.js: area grouping, branch thresholds, links (no secrets live in these keys)
                    "areas": cfg.get("areas") or {},
                    "branches": cfg.get("branches") or {},
                    "linear": cfg.get("linear") or {},
                    "github_repo": cfg.get("github_repo", ""),
                    "github_ref": (cfg.get("branches") or {}).get("base") or "main",
                    # cloud.js: empty-state hints, group labels, console link template (no credentials here)
                    "cloud": cfg.get("cloud") or {},
                    "scope": sc.id,
                }
            )
        if (
            path == "/api/review-progress"
        ):  # live labeling progress from a local review UI (localhost only)
            import urllib.request

            url = os.environ.get("ATLAS_REVIEW_URL") or scope_config(sc).get(
                "review_progress_url"
            )
            if not url:
                return self._json({"error": "no review UI configured"}, 404)
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    return self._json(json.loads(r.read()))
            except Exception as e:
                return self._json(
                    {"error": f"review UI not reachable ({e.__class__.__name__})"}, 503
                )
        if path == "/api/git":
            if sc.repo is None:
                return self._json([])
            try:
                log = subprocess.run(
                    ["git", "log", "-40", "--date=short", "--format=%h\t%ad\t%s"],
                    cwd=sc.repo,
                    capture_output=True,
                    text=True,
                    timeout=10,
                ).stdout
            except Exception as e:  # pragma: no cover
                return self._json({"error": str(e)}, 500)
            return self._json(
                [
                    dict(zip(("sha", "date", "subject"), line.split("\t", 2)))
                    for line in log.splitlines()
                ]
            )
        if path.startswith("/api/commit/"):
            sha = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[0-9a-f]{6,40}", sha):
                return self._json({"error": "bad sha"}, 400)
            repos = (sc.repo, *scope_siblings(sc).values()) if sc.repo else ()
            for repo in repos:
                r = subprocess.run(
                    [
                        "git",
                        "show",
                        "--stat",
                        "--format=%H%n%ad%n%an%n%n%B",
                        "--date=iso",
                        sha,
                    ],
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if r.returncode == 0:
                    return self._text(r.stdout[:MAX_VIEW_BYTES])
            return self._text("commit not found in this repo or its siblings", 404)
        # the cloud snapshot (MBs): fetched lazily by cloud.js, never part of /api/data
        if path == "/api/cloud":
            f = scopes.cloud_cache(SCOPES, sc.id)
            if not f:
                return self._json({})
            return self._text(
                f.read_text(errors="replace"), ctype="application/json; charset=utf-8"
            )
        if path.startswith("/api/doc-cache/"):
            doc_id = path[len("/api/doc-cache/") :]
            if not DOC_ID.fullmatch(doc_id):
                return self._json({"error": "bad doc id"}, 400)
            f = scopes.doc_cache(SCOPES, sc.id, doc_id)
            if not f:
                return self._text("no cached copy", 404)
            return self._text(
                f.read_text(errors="replace"), ctype="text/markdown; charset=utf-8"
            )
        if (
            path == "/api/flow"
        ):  # inside one Python function of this level's repo (flow.py)
            rel = qs.get("path", [""])[0]
            branch = qs.get("ref", [""])[0]
            try:
                line = int(qs.get("line", ["0"])[0] or 0) or None
            except ValueError:
                line = None
            if branch:  # the function as a branch (a PR) has it, read with git
                refs = _pr_refs(sc, self._data(sc)[0], branch)
                if not refs:
                    return self._json({"error": "unknown branch"}, 404)
                head, base = refs
                rel = posixpath.normpath(rel)
                src = _git_file(sc.repo, head, rel) if rel.endswith(".py") else None
                if src is None:  # a PR's code is read for Python files only
                    return self._json(
                        {"error": "not a Python file on that branch"}, 404
                    )
                if len(src) > MAX_VIEW_BYTES:
                    return self._json({"error": "file too large"}, 413)
                if len(_TREES) > 16:
                    _TREES.clear()
                tree = _TREES.get(head) or _TREES.setdefault(
                    head,
                    set(
                        _git(sc.repo, "ls-tree", "-r", "-z", "--name-only", head).split(
                            "\0"
                        )
                    ),
                )
                finder = _module_finder(sc.repo, rel, tree)
            else:
                f = _safe_file(sc.repo, rel) if sc.repo else None
                if not f or f.suffix not in _READERS:
                    return self._json(
                        {"error": "not a Python or Java file in this repo"}, 404
                    )
                if f.stat().st_size > MAX_VIEW_BYTES:
                    return self._json({"error": "file too large"}, 413)
                src = f.read_text(encoding="utf-8-sig", errors="replace")
                rel = f.relative_to(sc.repo).as_posix()
                finder = (
                    _module_finder(sc.repo, rel)
                    if f.suffix == ".py"
                    else _java_finder(sc.repo)
                )
            ext = posixpath.splitext(rel)[1]
            reader = _READERS[ext]
            try:
                out = reader.build(
                    src,
                    qs.get("fn", [""])[0] or None,
                    line,
                    finder,
                )
            except (SyntaxError, ValueError, RecursionError) as e:
                return self._json(
                    {"error": f"cannot read this file as {_LANG[ext]}: {e}"}, 422
                )
            out["path"] = rel
            if out["fn"] and ext == ".java":
                _drop_generated_calls(sc.repo, out["fn"])
            if out["fn"]:
                out["graph"] = code_flow.apply_notes(
                    code_flow.graph(out["fn"], out["path"]),
                    out["fn"],
                    src,
                    _flow_notes(sc, out["path"]),
                )
                if (
                    branch
                ):  # what the branch adds or changes in this function (from the PR's cached file list)
                    f = _pr_file_info(sc.repo, base, head, rel)
                    fn = out["fn"]
                    me = next(
                        (
                            x
                            for x in (f or {}).get("functions", [])
                            if x["name"] == fn["name"] and x["line"] == fn["line"]
                        ),
                        None,
                    )
                    o = next((x for x in out["outline"] if x["line"] == fn["line"]), {})
                    fn["start"] = o.get("start", fn["line"])
                    mark_changes(
                        out["graph"],
                        fn,
                        fn["start"],
                        (f or {}).get("changed", []),
                        me and me["status"],
                    )
            else:
                try:
                    calls = reader.outline_calls(src)
                except (SyntaxError, RecursionError, ValueError):
                    calls = []  # the outline still opens, without call arrows
                out["graph"] = code_flow.graph_outline(
                    out["outline"], out["path"], calls
                )
                if branch:  # the file's functions this branch adds or changes
                    st = {
                        x["name"]: x["status"]
                        for x in (_pr_file_info(sc.repo, base, head, rel) or {}).get(
                            "functions", []
                        )
                    }
                    for n in out["graph"]["nodes"]:
                        if st.get((n.get("call") or {}).get("fn")) in (
                            "new",
                            "changed",
                        ):
                            n["delta"] = st[n["call"]["fn"]]
            out["ref"] = branch or None
            return self._json(out)
        if (
            path == "/api/pr"
        ):  # the Python functions a branch (a PR) adds, changes or removes
            branch = qs.get("branch", [""])[0]
            data = self._data(sc)[0]
            refs = _pr_refs(sc, data, branch)
            if not refs:
                return self._json({"error": "unknown branch, or not in this repo"}, 404)
            try:
                out = pr_functions(sc.repo, refs[1], refs[0])
            except (subprocess.SubprocessError, OSError) as e:
                return self._json({"error": f"git could not read the branch: {e}"}, 500)
            b = next(x for x in data["branches"]["items"] if x.get("name") == branch)
            return self._json(
                {"branch": branch, "head": refs[0], "pr": b.get("pr"), **out}
            )
        if path.startswith("/repo-dir/"):
            rel = path[len("/repo-dir/") :]
            d = _safe_dir(sc.repo, rel) if sc.repo else None
            if not d:
                return self._json({"error": "not a directory in this repo"}, 404)
            return self._json({"path": rel.strip("/"), "entries": list_dir(d)})
        if (
            path.startswith("/repo/") and qs.get("ref", [""])[0]
        ):  # a file as a branch has it
            refs = _pr_refs(sc, self._data(sc)[0], qs["ref"][0])
            rel = path[len("/repo/") :]
            ext = posixpath.splitext(rel)[1].lower()
            txt = (
                _git_file(sc.repo, refs[0], rel)
                if refs
                and (ext in VIEWABLE or posixpath.basename(rel) in VIEWABLE)
                and not _atlas_private(rel)
                else None
            )
            if txt is None:
                return self._text("not on that branch, or not viewable", 404)
            return self._text(
                txt
                if len(txt) <= MAX_VIEW_BYTES
                else txt[:MAX_VIEW_BYTES] + "\n…(truncated)"
            )
        bases = [("/repo/", sc.repo)] if sc.repo else []
        bases += [(f"/{k}/", v) for k, v in scope_siblings(sc).items()]
        for prefix, base in bases:
            if path.startswith(prefix):
                f = _safe_file(base, path[len(prefix) :])
                if not f or _atlas_private(f.relative_to(base.resolve()).as_posix()):
                    return self._text(
                        "not viewable (missing, outside the repo, or not a text file)",
                        404,
                    )
                if f.stat().st_size > MAX_VIEW_BYTES:
                    return self._text(
                        f.read_text(errors="replace")[:MAX_VIEW_BYTES]
                        + "\n…(truncated)"
                    )
                return self._text(f.read_text(errors="replace"))
        if path.startswith("/repo/"):  # a level with no repo (synthesized root)
            return self._text("this level has no repo", 404)
        return super().do_GET()

    def do_POST(self):  # noqa: N802
        # Writes must come from this page: loopback Host, same Origin (or none, e.g. curl) and a JSON body,
        # which a cross-site "simple request" cannot send without a CORS preflight.
        origin = self.headers.get("Origin")
        if not self._host_ok() or (
            origin and origin != f"http://{self.headers.get('Host')}"
        ):
            return self._json({"error": "forbidden origin"}, 403)
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json({"error": "expected application/json"}, 415)
        u = urlparse(self.path)
        path = u.path
        sc = get_scope(parse_qs(u.query).get("scope", [""])[0])
        if sc is None:
            return self._json({"error": "unknown scope"}, 404)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(min(n, 200_000)) or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        m = re.fullmatch(r"/api/comments/([0-9a-f]+)/status", path)
        if (path == "/api/comments" or m) and sc.comments is None:
            return self._json({"error": "this level has no comment store"}, 403)
        author = str(body.get("author") or scope_config(sc).get("author", "me"))[:40]
        if path == "/api/comments":
            text = str(body.get("text", "")).strip()
            anchor = str(body.get("anchor", "general")).strip()[:200] or "general"
            if not text:
                return self._json({"error": "empty"}, 400)
            ev = append_event(
                {
                    "type": "comment",
                    "anchor": anchor,
                    "author": author,
                    "text": text[:20_000],
                    "parent": body.get("parent") or None,
                    "title": str(body.get("title", ""))[:200],
                },
                sc.comments,
            )
            return self._json(ev, 201)
        if m:
            st = body.get("status")
            if st not in ("open", "resolved"):
                return self._json({"error": "status must be open|resolved"}, 400)
            return self._json(
                append_event(
                    {
                        "type": "status",
                        "target": m.group(1),
                        "status": st,
                        "author": author,
                    },
                    sc.comments,
                ),
                201,
            )
        return self._json({"error": "not found"}, 404)


LIVE_EXPERIMENTS = DATA_DIR / "experiments_live.json"
OUTCOMES = {"adopted", "held", "abandoned", "inconclusive", "running"}


def exp_open(a) -> int:
    """Register an experiment BEFORE it runs: its parent, question and success criterion (pre-registration)."""
    data, _ = load_data()
    ids = {x["id"] for x in (data.get("experiments") or {}).get("items", [])}
    stories = {x["id"] for x in (data.get("stories") or {}).get("items", [])}
    if a.exp_open in ids:
        print("experiment id exists:", a.exp_open)
        return 1
    if a.story not in stories:
        print("unknown story:", a.story, "— one of", ", ".join(sorted(stories)))
        return 1
    if a.parent and a.parent not in ids:
        print("unknown parent experiment:", a.parent)
        return 1
    with _lock:
        live = (
            json.loads(LIVE_EXPERIMENTS.read_text())
            if LIVE_EXPERIMENTS.exists()
            else {"updated": None, "items": []}
        )
        live["items"].append(
            {
                "id": a.exp_open,
                "story": a.story,
                "title": a.title or a.exp_open,
                "date": datetime.now().strftime("%Y-%m-%d"),
                "question": a.question or "",
                "setup": a.change or "",
                "result": "",
                "metrics": [],
                "outcome": "running",
                "parent": a.parent,
                "parent_basis": "stated" if a.parent else "root",
                "change": a.change,
                "criterion": a.criterion,
                "branch": a.branch,
                "wandb": a.wandb,
                "report": None,
                "commit": None,
                "refs": [],
                "opened_by": a.author,
            }
        )
        live["updated"] = datetime.now().strftime("%Y-%m-%d")
        LIVE_EXPERIMENTS.write_text(
            json.dumps(live, indent=2, ensure_ascii=False) + "\n"
        )
    print("registered", a.exp_open, "(running) in", LIVE_EXPERIMENTS)
    return 0


def exp_close(a) -> int:
    """Close a registered experiment with its outcome, result and metrics."""
    if a.outcome not in OUTCOMES - {"running"}:
        print("--outcome must be one of adopted, held, abandoned, inconclusive")
        return 1
    with _lock:
        live = (
            json.loads(LIVE_EXPERIMENTS.read_text())
            if LIVE_EXPERIMENTS.exists()
            else {"items": []}
        )
        it = next((x for x in live["items"] if x["id"] == a.exp_close), None)
        if it is None:
            print(
                "not a registered (live) experiment:",
                a.exp_close,
                "— close older ones by editing experiments_*.json",
            )
            return 1
        it["outcome"], it["result"] = a.outcome, a.result or it.get("result", "")
        for m in a.metric or []:
            k, _, v = m.partition("=")
            it.setdefault("metrics", []).append({"name": k.strip(), "value": v.strip()})
        if a.report:
            it["report"] = a.report
        if a.commit:
            it["commit"] = a.commit
        it["closed"] = datetime.now().strftime("%Y-%m-%d")
        live["updated"] = it["closed"]
        LIVE_EXPERIMENTS.write_text(
            json.dumps(live, indent=2, ensure_ascii=False) + "\n"
        )
    print("closed", a.exp_close, "→", a.outcome)
    return 0


def _each_scope(a, fn) -> int:
    """Run fn(sid) for --scope, or for every level with a header; non-zero if any level fails."""
    if a.scope is not None:
        return fn(a.scope)
    rc = 0
    for sid in SCOPES:
        print(f"\n== {sid or '(root)'} ==")
        rc |= fn(sid)
    return rc


def list_scopes() -> int:
    for sid, sc in SCOPES.items():
        s = scopes.summary(sc)
        areas = ",".join(scopes.scope_areas(SCOPES, sid)) or "-"
        print(
            f"{'  ' * scopes.depth(SCOPES, sid)}{sid or '(root)'}\t{sc.title}\t{sc.kind}\tareas={areas}\topen_loose={s['open_loose']}"
            + (f"\trepo={sc.repo or '(missing)'}" if sc.kind == "mount" else "")
        )
        for w in sc.warnings:
            print(f"  warn {sid or '(root)'}: {w}")
    print(f"{len(SCOPES)} levels under {ROOT}")
    return 0


def init_scope(a) -> int:
    """Make a folder an atlas level: <folder>/.atlas/scope.json + a minimal .atlas/data/meta.json."""
    folder = Path(a.init_scope).expanduser().resolve()
    if not folder.is_dir():
        print("not a folder:", folder)
        return 1
    if (folder / ".atlas" / "scope.json").exists() or (
        folder / "dashboard" / "atlas.config.json"
    ).exists():
        print("already an atlas level:", folder)
        return 1
    title = a.title or folder.name
    spec: dict = {"title": title, "summary": "", "data": "data"}
    if a.areas:
        spec["areas"] = [x.strip() for x in a.areas.split(",") if x.strip()]
    data = folder / ".atlas" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (folder / ".atlas" / "scope.json").write_text(json.dumps(spec, indent=2) + "\n")
    meta = {
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "headline": title,
        "now": [],
        "next": [],
        "kpis": [],
    }
    (data / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print("wrote", folder / ".atlas" / "scope.json", "and", data / "meta.json")
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", str(folder / ".atlas" / "scope.json")],
        cwd=folder,
        capture_output=True,
    )
    if ignored.returncode == 0:
        print(
            "WARNING: .atlas/ is git-ignored here (a *.json or data/ rule); "
            "add `!.atlas/`, `!.atlas/data/`, `!.atlas/**` and "
            "`.atlas/data/docs_cache/` and `.atlas/data/cloud_cache/` to that folder's .gitignore."
        )
    print("Add this line to the folder's CLAUDE.md:")
    print(
        "Atlas for this folder: .atlas/ (schema: dashboard/SCHEMA.md); run `make atlas` and pick this level."
    )
    print("Restart a running atlas server to see the new level.")
    return 0


def _stores(a) -> list[scopes.Scope]:
    return [
        sc
        for sid, sc in SCOPES.items()
        if sc.comments and (a.scope is None or sid == a.scope)
    ]


def _find_thread(a, tid: str) -> tuple[scopes.Scope, dict] | tuple[None, None]:
    for sc in _stores(a):
        for t in threads(sc.comments):
            if t["id"] == tid:
                return sc, t
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--host", default=os.environ.get("ATLAS_HOST", "127.0.0.1"))
    ap.add_argument(
        "--port", type=int, default=int(os.environ.get("ATLAS_PORT", "8790"))
    )
    ap.add_argument(
        "--root", default=str(REPO), help="find atlas levels under this folder"
    )
    ap.add_argument("--scope", help="one level (id = path under --root, '' = root)")
    ap.add_argument("--list-scopes", action="store_true", help="list levels and exit")
    ap.add_argument("--init-scope", metavar="PATH", help="make PATH an atlas level")
    ap.add_argument("--areas", help="with --init-scope: comma-separated area ids")
    ap.add_argument("--check", action="store_true", help="validate data files and exit")
    ap.add_argument(
        "--verify",
        action="store_true",
        help="check atlas claims against code + git and exit",
    )
    ap.add_argument(
        "--notes-todo",
        nargs="+",
        metavar="FILE",
        help="briefs for the flow notes of FILEs (repo paths) missing or out of date at --scope, as JSON",
    )
    ap.add_argument(
        "--fns", help="with --notes-todo: only these functions (comma-separated)"
    )
    ap.add_argument(
        "--every",
        action="store_true",
        help="with --notes-todo: up-to-date functions too (the checker's brief)",
    )
    ap.add_argument("--inbox", action="store_true", help="print open threads and exit")
    ap.add_argument(
        "--all", action="store_true", help="with --inbox: include resolved threads"
    )
    ap.add_argument(
        "--reply", nargs=2, metavar=("THREAD_ID", "TEXT"), help="append a claude reply"
    )
    ap.add_argument("--resolve", metavar="THREAD_ID")
    ap.add_argument("--author", default="claude")
    ap.add_argument(
        "--exp-open", metavar="ID", help="register a new experiment (outcome running)"
    )
    ap.add_argument("--exp-close", metavar="ID", help="close a registered experiment")
    for f in (
        "story",
        "title",
        "parent",
        "question",
        "criterion",
        "change",
        "branch",
        "wandb",
        "outcome",
        "result",
        "report",
        "commit",
    ):
        ap.add_argument("--" + f)
    ap.add_argument("--metric", action="append", help="name=value (repeatable)")
    a = ap.parse_args()
    if a.init_scope:
        return init_scope(a)
    init_scopes(Path(a.root))
    if a.scope is not None and a.scope not in SCOPES:
        print("unknown scope:", a.scope, "— run --list-scopes")
        return 1
    if a.list_scopes:
        return list_scopes()
    if a.check:
        return _each_scope(a, check_data)
    if a.verify:
        return _each_scope(a, verify_sources)
    if a.notes_todo:
        return notes_todo(a)
    if a.exp_open:  # experiments are registered at this repo's root level
        return exp_open(a)
    if a.exp_close:
        return exp_close(a)
    if a.inbox:
        for sc in _stores(a):
            for t in threads(sc.comments):
                if t["status"] == "open" or a.all:
                    print(
                        f"\n[{t['id']}] {sc.id or '(root)'}  {t['status'].upper()}  anchor={t['anchor']}  {t.get('title', '')}  ({t['ts']})"
                    )
                    print(f"  {t['author']}: {t['text']}")
                    for r in t["replies"]:
                        print(f"  ↳ {r['author']} ({r['ts']}): {r['text']}")
        return 0
    if a.reply or a.resolve:
        tid = a.reply[0] if a.reply else a.resolve
        sc, t = _find_thread(a, tid)
        if sc is None:
            print("unknown thread id", tid)
            return 1
        ev = (
            {
                "type": "comment",
                "anchor": t["anchor"],
                "author": a.author,
                "text": a.reply[1],
                "parent": tid,
            }
            if a.reply
            else {
                "type": "status",
                "target": tid,
                "status": "resolved",
                "author": a.author,
            }
        )
        print(append_event(ev, sc.comments))
        return 0
    mimetypes.add_type("application/javascript", ".js")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    root = SCOPES[""]
    print(
        f"{root.title} on http://{a.host}:{a.port}  ({len(SCOPES)} atlas levels under {ROOT}; siblings {', '.join(f'{k}={v}' for k, v in scope_siblings(root).items()) or 'none'})",
        flush=True,
    )
    for sid, sc in SCOPES.items():
        for w in sc.warnings:
            print(f"warn {sid or '(root)'}: {w}", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
