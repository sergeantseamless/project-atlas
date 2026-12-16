"""Atlas levels ("scopes"): any folder can own an atlas level, like a CLAUDE.md per folder.

A scope is a folder with `.atlas/scope.json` (kind "atlas") or, for back-compat, `dashboard/atlas.config.json` plus
`dashboard/data/` (kind "legacy"). A root with neither is synthesized empty (kind "synth"). The scope id is the
folder's POSIX path relative to the root ("" for the root); a scope's parent is its nearest ancestor scope.

A scope can also mount ANOTHER repo (kind "mount"): `<host>/dashboard/mounts/<name>/scope.json` (legacy host) or
`<host>/.atlas/mounts/<name>/scope.json` (atlas host) with `"repo": "<sibling checkout dir>"`. Its atlas files (scope.json,
data/, comments.jsonl) live in the host repo; only the code is read from the mounted repo, which nothing writes to.
Its id is `<host id>/<name>` (just `<name>` under the root) and its parent is the host.

A child inherits its parent's config (deep merge) and, for every data key it does not own, the parent's items
filtered to the child's areas (each inherited item is marked `_from`). meta.json is never inherited.

Stdlib only; does not import serve.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {"node_modules", "venv", "__pycache__", "site-packages"}
# Tag keys that may hold secrets: never recorded by importers/cloud.py, refused in config by serve.py --check.
SECRET_TAG = re.compile(
    r"(?i)(secret|token|passw|pwd|pass$|credential|private|api[-_]?key|auth|cert)"
)


@dataclass
class Scope:
    id: str
    title: str
    kind: str  # atlas | legacy | synth | mount
    folder: Path
    repo: Path | None  # nearest ancestor with .git (file or dir); None for synth
    data_dir: Path | None
    comments: Path | None  # the scope's comment store; None = no store (synth)
    own_config: dict
    meta: dict  # the raw scope.json ({} for legacy / synth)
    parent: str | None = None
    children: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


MOUNT_DIRS = {"atlas": (".atlas", "mounts"), "legacy": ("dashboard", "mounts")}
_REPO_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


# ------------------------------------------------------------------------------------------- discovery
def _read_json(p: Path) -> dict:
    return json.loads(p.read_text())


def _repo_of(folder: Path) -> Path | None:
    for p in (folder, *folder.parents):
        if (p / ".git").exists():
            return p
    return None


def find_repo(name: str, near: Path | None) -> Path | None:
    """A sibling checkout: `ATLAS_<NAME>_REPO` if set, else `<dir>/<name>` with a `.git` next to `near` or any of its
    parents (worktrees sit deeper). None when there is no such checkout."""
    env = os.environ.get(f"ATLAS_{re.sub(r'[^A-Z0-9]', '_', name.upper())}_REPO")
    if env:
        p = Path(env).expanduser().resolve()
        return p if (p / ".git").exists() else None
    for d in (near.parents if near else ()):
        if (d / name / ".git").exists():
            return (d / name).resolve()
    return None


def _mounts(host: Scope) -> list[Scope]:
    """The mounted repos of `host` (see the module docstring), sorted by name."""
    sub = MOUNT_DIRS.get(host.kind)
    base = host.folder.joinpath(*sub) if sub else None
    if base is None or not base.is_dir():
        return []
    out = []
    for d in sorted(base.iterdir()):
        f = d / "scope.json"
        if not (d.is_dir() and f.is_file()) or d.name.startswith("."):
            continue
        warnings: list[str] = []
        try:
            meta = _read_json(f)
        except Exception as e:
            meta = {}
            warnings.append(f"{f.name}: {e}")
        if not isinstance(meta, dict):
            meta, warnings = {}, warnings + ["scope.json is not an object"]
        name = str(meta.get("repo") or "")
        repo = None
        if not _REPO_NAME.fullmatch(name):
            warnings.append(
                "scope.json 'repo' must be a checkout directory name (no path)"
            )
        else:
            repo = find_repo(name, host.repo)
            if repo is None:
                warnings.append(
                    f"no checkout of '{name}' next to the host repo "
                    f"(clone it there or set ATLAS_{re.sub(r'[^A-Z0-9]', '_', name.upper())}_REPO); "
                    "its code links will not open"
                )
            elif host.repo is not None and repo == host.repo.resolve():
                repo, warnings = None, warnings + [
                    "a mount cannot be its own host repo"
                ]
        base_d = d.resolve()
        data_dir: Path | None = (base_d / str(meta.get("data") or "data")).resolve()
        try:
            data_dir.relative_to(base_d)
        except ValueError:
            warnings.append(
                "scope.json 'data' points outside the mount folder; ignored"
            )
            data_dir = None
        cfg = meta.get("config") if isinstance(meta.get("config"), dict) else {}
        out.append(
            Scope(
                id=f"{host.id}/{d.name}" if host.id else d.name,
                title=str(meta.get("title") or name or d.name),
                kind="mount",
                folder=d,
                repo=repo,
                data_dir=data_dir,
                comments=d / "comments.jsonl",
                own_config=cfg,
                meta=meta,
                parent=host.id,
                warnings=warnings,
            )
        )
    return out


def _make_scope(root: Path, folder: Path, names: set[str]) -> Scope | None:
    sid = folder.relative_to(root).as_posix() if folder != root else ""
    atlas = folder / ".atlas" / "scope.json"
    has_atlas = ".atlas" in names and atlas.is_file()
    dash = folder / "dashboard"
    has_legacy = (
        "dashboard" in names
        and (dash / "atlas.config.json").is_file()
        and (dash / "data").is_dir()
    )
    if not (has_atlas or has_legacy):
        return None
    warnings: list[str] = []
    if has_atlas:
        if has_legacy:
            warnings.append(
                "has both .atlas/ and dashboard/atlas.config.json; .atlas wins"
            )
        try:
            meta = _read_json(atlas)
        except Exception as e:
            meta = {}
            warnings.append(f".atlas/scope.json: {e}")
        if not isinstance(meta, dict):
            meta = {}
            warnings.append(".atlas/scope.json is not an object")
        base = (folder / ".atlas").resolve()
        data_dir: Path | None = (base / str(meta.get("data") or "data")).resolve()
        try:
            data_dir.relative_to(base)
        except ValueError:
            warnings.append("scope.json 'data' points outside .atlas; ignored")
            data_dir = None
        cfg = meta.get("config") if isinstance(meta.get("config"), dict) else {}
        return Scope(
            id=sid,
            title=str(meta.get("title") or folder.name),
            kind="atlas",
            folder=folder,
            repo=_repo_of(folder),
            data_dir=data_dir,
            comments=folder / ".atlas" / "comments.jsonl",
            own_config=cfg,
            meta=meta,
            warnings=warnings,
        )
    try:
        cfg = _read_json(dash / "atlas.config.json")
    except Exception as e:
        cfg = {}
        warnings.append(f"dashboard/atlas.config.json: {e}")
    return Scope(
        id=sid,
        title=str(cfg.get("title") or folder.name),
        kind="legacy",
        folder=folder,
        repo=_repo_of(folder),
        data_dir=dash / "data",
        comments=dash / "comments.jsonl",
        own_config=cfg,
        meta={},
        warnings=warnings,
    )


def discover(root: Path, max_depth: int = 5) -> dict[str, Scope]:
    """Find every scope under `root` (pre-order, children sorted by id). Skips dot-dirs and SKIP_DIRS."""
    root = Path(root).expanduser().resolve()
    found: dict[str, Scope] = {}
    seen: set[str] = set()  # real paths walked, so a symlink loop or a repeated target is walked once

    def walk(d: Path, level: int) -> None:
        real = os.path.realpath(d)
        if real in seen:
            return
        seen.add(real)
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        sc = _make_scope(root, d, {e.name for e in entries})
        if sc:
            found[sc.id] = sc
        if level >= max_depth:
            return
        for e in entries:
            if (
                # a symlink to a folder counts, so one --root can gather repos that live elsewhere
                e.is_dir(follow_symlinks=True)
                and not e.name.startswith(".")
                and e.name not in SKIP_DIRS
            ):
                walk(Path(e.path), level + 1)

    walk(root, 0)
    if "" not in found:
        found[""] = Scope("", root.name, "synth", root, None, None, None, {}, {})
    for sid, sc in found.items():
        if sid == "":
            continue
        parts = sid.split("/")
        ancestors = ("/".join(parts[:i]) for i in range(len(parts) - 1, -1, -1))
        sc.parent = next(p for p in ancestors if p in found)  # "" (the root) always is
        found[sc.parent].children.append(sid)
    for host in list(found.values()):
        for m in _mounts(host):
            if m.id in found:
                host.warnings.append(
                    f"mount '{m.id}' clashes with a level of that id; skipped"
                )
                continue
            found[m.id] = m
            host.children.append(m.id)
    for sc in found.values():
        sc.children.sort()
    out: dict[str, Scope] = {}

    def order(sid: str) -> None:
        out[sid] = found[sid]
        for c in found[sid].children:
            order(c)

    order("")
    return out


# ---------------------------------------------------------------------------------------------- config
def deep_merge(a: dict, b: dict) -> dict:
    """b over a: dicts merge recursively, lists and scalars replace. Inputs are not mutated."""
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _areas(sc: Scope, parent_cfg: dict) -> list[str]:
    """scope.json `areas` -> own config `areas` -> parent areas with a path under the folder -> the area around it."""
    if isinstance(sc.meta.get("areas"), list):
        return [str(a) for a in sc.meta["areas"]]
    if isinstance(sc.own_config.get("areas"), dict):
        return list(sc.own_config["areas"])
    if (
        sc.repo is None or sc.kind == "mount"
    ):  # a mount names its areas; its folder is not in its repo
        return []
    rel = sc.folder.relative_to(sc.repo).as_posix()
    pareas = parent_cfg.get("areas") or {}
    under = [
        a
        for a, s in pareas.items()
        if any(str(p).startswith(rel + "/") for p in s.get("paths") or [])
    ]
    if under:
        return under
    inside = area_of_path(rel + "/", pareas)  # a folder deep inside one area
    return [inside] if inside else []


def _effective(scopes: dict[str, Scope], sid: str) -> tuple[dict, list[str]]:
    sc = scopes[sid]
    parent = _effective(scopes, sc.parent)[0] if sc.parent is not None else {}
    cfg = deep_merge(parent, sc.own_config)
    areas = _areas(sc, parent)
    all_areas = cfg.get("areas") or {}
    cfg["areas"] = {a: all_areas[a] for a in areas if a in all_areas}
    cfg["title"] = sc.title
    return cfg, areas


def effective_config(scopes: dict[str, Scope], sid: str) -> dict:
    """deep_merge(parent effective config, own config); `areas` restricted to the scope's areas."""
    return _effective(scopes, sid)[0]


def scope_areas(scopes: dict[str, Scope], sid: str) -> list[str]:
    return _effective(scopes, sid)[1]


# ------------------------------------------------------------------------------------- area helpers
def area_of_path(path: str, areas: dict) -> str | None:
    """Longest configured path prefix wins (same rule as git_branches.py area_of / work.js areaOfPath)."""
    p = re.sub(r"^[a-z]+:", "", str(path or ""))
    rules = sorted(
        ((str(pre), a) for a, s in areas.items() for pre in s.get("paths") or []),
        key=lambda r: -len(r[0]),
    )
    for pre, a in rules:
        if p == pre.rstrip("/") or p.startswith(pre):
            return a
    return None


def branch_areas(b: dict) -> list[str]:
    """First area plus any area holding >= 25% of the changed files, never "other" (work.js branchAreas)."""
    tot = b.get("files_changed") or 1
    files = b.get("area_files") or {}
    return [
        a
        for i, a in enumerate(b.get("areas") or [])
        if a != "other" and (i == 0 or files.get(a, 0) / tot >= 0.25)
    ]


def ticket_area(t: dict, areas: dict, branches: list[dict]) -> str | None:
    """Area of a Linear ticket: its project, then a branch naming it, then the most keywords (work.js ticketArea).

    The browser also tries a "linked item" step (atlas items that mention the ticket); that needs the page's
    entity index, so the server leaves it out and a few tickets may resolve differently there.
    """
    for a, s in areas.items():
        if t.get("project") in (s.get("linear_projects") or []):
            return a
    for b in branches:
        first = (b.get("areas") or [None])[0]
        if t.get("id") in (b.get("tickets") or []) and first and first != "other":
            return first
    text = f" {t.get('title', '')} {t.get('project') or ''} ".lower()
    best, n = None, 0
    for a, s in areas.items():
        k = sum(str(w).lower() in text for w in s.get("keywords") or [])
        if k > n:
            best, n = a, k
    return best


# ------------------------------------------------------------------------------------------------ data
def merge_dir(data_dir: Path | None) -> tuple[dict, list[str]]:
    """Merge <data_dir>/*.json into one object. `map_*`, `stories_*`, `experiments_*`, `loose_ends*` concatenate."""
    out: dict = {}
    errors: list[str] = []
    if data_dir is None or not Path(data_dir).is_dir():
        return out, errors
    for f in sorted(Path(data_dir).glob("*.json")):
        try:
            obj = json.loads(f.read_text())
        except Exception as e:  # report, keep serving the rest
            errors.append(f"{f.name}: {e}")
            continue
        key = f.stem
        if re.match(r"^map(_.+)?$", key):
            bucket = out.setdefault(
                "map", {"updated": obj.get("updated"), "frames": []}
            )
            for fr in obj.get("frames", []):
                fr.setdefault("_file", f.name)
            bucket["frames"].extend(obj.get("frames", []))
            continue
        m = re.match(r"^(stories|experiments|loose_ends)(_.+)?$", key)
        if m:
            key = m.group(1)
            bucket = out.setdefault(key, {"updated": obj.get("updated"), "items": []})
            for it in obj.get("items", []):
                it.setdefault("_file", f.name)
            bucket["items"].extend(obj.get("items", []))
            bucket["updated"] = max(
                filter(None, [bucket.get("updated"), obj.get("updated")]), default=None
            )
        else:
            out[key] = obj
    return out, errors


def _keep(obj: dict, pred, arr: str = "items") -> dict:
    return {**obj, arr: [x for x in obj.get(arr) or [] if pred(x)]}


def _experiments(obj: dict, A: set, **_) -> dict:
    """Experiments of the child's stories, plus each one's parent chain so the lineage stays closed."""
    items = obj.get("items") or []
    by_id = {x.get("id"): x for x in items}
    keep = {x.get("id") for x in items if x.get("story") in A}
    todo = list(keep)
    while todo:
        p = (by_id.get(todo.pop()) or {}).get("parent")
        if p in by_id and p not in keep:
            keep.add(p)
            todo.append(p)
    return _keep(obj, lambda x: x.get("id") in keep)


def _branches(obj: dict, A: set, **_) -> dict:
    out = _keep(obj, lambda b: bool(set(branch_areas(b)) & A))
    out["overlaps"] = [o for o in obj.get("overlaps") or [] if o.get("area") in A]
    out["recent"] = [
        r for r in obj.get("recent") or [] if (r.get("areas") or [None])[0] in A
    ]
    return out


# key -> filter(parent's value, child areas A, parent config areas, parent data, child id) -> child's value
INHERIT = {
    "map": lambda o, A, **_: _keep(
        o, lambda f: (f.get("level") or 0) >= 1 and f.get("area") in A, "frames"
    ),
    "stories": lambda o, A, **_: _keep(
        o, lambda s: s.get("id") in A or s.get("component") in A
    ),
    "experiments": _experiments,
    "loose_ends": lambda o, A, **_: _keep(o, lambda x: x.get("area") in A),
    "plans": lambda o, A, **_: _keep(
        o,
        lambda p: p.get("area") in A
        or any(str(p.get("node") or "").endswith("/" + a) for a in A),
    ),
    "decisions": lambda o, A, **_: _keep(
        o, lambda d: d.get("area") in A or bool(set(d.get("tags") or []) & A)
    ),
    "models": lambda o, A, cfg_areas, **_: _keep(
        o, lambda m: area_of_path(m.get("path"), cfg_areas) in A
    ),
    "branches": _branches,
    "linear": lambda o, A, cfg_areas, pdata, **_: _keep(
        o,
        lambda t: ticket_area(
            t, cfg_areas, (pdata.get("branches") or {}).get("items") or []
        )
        in A,
    ),
    "docs": lambda o, A, sid, **_: _keep(
        o, lambda d: d.get("area") in A or d.get("scope") == sid
    ),
}


def load_scope_data(scopes: dict[str, Scope], sid: str) -> tuple[dict, list[str]]:
    """The scope's own data, plus what it inherits from its parent (filtered to its areas), plus `_scope`."""
    sc = scopes[sid]
    data, errors = merge_dir(sc.data_dir)
    own = sorted(data)
    inherited: dict[str, str] = {}
    if sc.parent is not None:
        pdata, perr = load_scope_data(scopes, sc.parent)
        errors += [f"{sc.parent or '(root)'}: {e}" for e in perr]
        A = set(scope_areas(scopes, sid))
        cfg_areas = effective_config(scopes, sc.parent).get("areas") or {}
        for key, fn in INHERIT.items():
            if key not in pdata or (key in data and key != "docs"):
                continue
            if sc.kind == "mount" and key in ("branches", "linear"):
                continue  # the host's branch names mean nothing in the mounted repo
            val = fn(pdata[key], A, cfg_areas=cfg_areas, pdata=pdata, sid=sid)
            origin = sc.parent
            for arr in ("items", "frames"):
                for x in val.get(arr) or []:
                    x.setdefault("_from", origin)
                    x.setdefault("_from_title", scopes[origin].title)
            if key in data:  # docs: inherited plus own; own wins on id clash
                own_ids = {x.get("id") for x in data[key].get("items") or []}
                val["items"] = [
                    x for x in val.get("items") or [] if x.get("id") not in own_ids
                ] + list(data[key].get("items") or [])
            data[key] = val
            inherited[key] = (
                pdata.get("_scope", {}).get("inherited", {}).get(key, origin)
            )
    if "meta" not in data:
        data["meta"] = {
            "updated": None,
            "headline": sc.meta.get("summary") or sc.title,
            "now": [],
            "next": [],
            "kpis": [],
            "_synth": True,
        }
    data.setdefault("docs", {"updated": None, "items": []})
    chain, cur = [], sid
    while cur is not None:
        chain.insert(0, {"id": cur, "title": scopes[cur].title})
        cur = scopes[cur].parent
    root = scopes[""].folder
    data["_scope"] = {
        "id": sid,
        "title": sc.title,
        "kind": sc.kind,
        "parent": sc.parent,
        "chain": chain,
        "areas": scope_areas(scopes, sid),
        "data_dir": _rel(sc.data_dir, root),
        "comments": _rel(sc.comments, root),
        "own": own,
        "inherited": inherited,
    }
    return data, errors


def _rel(p: Path | None, root: Path) -> str | None:
    if p is None:
        return None
    try:
        return Path(p).resolve().relative_to(root).as_posix()
    except ValueError:
        return str(p)


def doc_cache(scopes: dict[str, Scope], sid: str, doc_id: str) -> Path | None:
    """<data_dir>/docs_cache/<doc_id>.md in the scope, then each ancestor. doc_id must be validated by the caller."""
    cur: str | None = sid
    while cur is not None:
        sc = scopes[cur]
        if sc.data_dir is not None:
            p = sc.data_dir / "docs_cache" / f"{doc_id}.md"
            if p.is_file():
                try:  # a symlinked cache dir/file must still resolve inside the level's data dir
                    p.resolve().relative_to(sc.data_dir.resolve())
                except ValueError:
                    return None
                return p
        cur = sc.parent
    return None


def cloud_cache(scopes: dict[str, Scope], sid: str) -> Path | None:
    """<data_dir>/cloud_cache/cloud.json of the scope or its nearest ancestor that has one (importers/cloud.py)."""
    cur: str | None = sid
    while cur is not None:
        sc = scopes[cur]
        if sc.data_dir is not None:
            p = sc.data_dir / "cloud_cache" / "cloud.json"
            if p.is_file():
                try:  # same symlink rule as doc_cache
                    p.resolve().relative_to(sc.data_dir.resolve())
                except ValueError:
                    return None
                return p
        cur = sc.parent
    return None


# --------------------------------------------------------------------------------------- tree / summary
def summary(sc: Scope) -> dict:
    """Cheap card for a scope: reads only scope.json, its own meta.json and its own loose_ends*.json."""
    meta: dict = {}
    open_loose = 0
    if sc.data_dir is not None and sc.data_dir.is_dir():
        try:
            meta = _read_json(sc.data_dir / "meta.json")
        except Exception:
            meta = {}
        for f in sc.data_dir.glob("loose_ends*.json"):
            try:
                items = _read_json(f).get("items") or []
            except Exception:
                continue
            open_loose += sum(1 for x in items if x.get("status") != "done")
    return {
        "headline": meta.get("headline") or sc.meta.get("summary") or sc.title,
        "updated": meta.get("updated"),
        "now": list(meta.get("now") or [])[:3],
        "next": list(meta.get("next") or [])[:3],
        "kpis": [
            {k: x.get(k) for k in ("id", "label", "value", "status")}
            for x in meta.get("kpis") or []
            if isinstance(x, dict)
        ],
        "open_loose": open_loose,
    }


def depth(scopes: dict[str, Scope], sid: str) -> int:
    parent = scopes[sid].parent
    return 0 if parent is None else 1 + depth(scopes, parent)


def tree_json(scopes: dict[str, Scope]) -> dict:
    """The /api/scopes body: every scope in pre-order with a summary card (never loads full data)."""
    out = []
    for sid, sc in scopes.items():
        out.append(
            {
                "id": sid,
                "title": sc.title,
                "kind": sc.kind,
                "parent": sc.parent,
                "children": sc.children,
                "depth": depth(scopes, sid),
                "areas": scope_areas(scopes, sid),
                "summary": summary(sc),
            }
        )
    return {"root": "", "scopes": out}
