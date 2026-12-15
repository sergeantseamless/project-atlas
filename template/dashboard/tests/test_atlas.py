"""Project Atlas guards (dashboard/): the projection's invariants on the real data, plus fault-injection on a tiny
synthetic dataset so every rule is proven to fire. Stdlib + pytest only; no GPU, no network.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from argparse import Namespace
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

DASH = Path(__file__).resolve().parents[1]


def _load(name: str):
    sys.path.insert(0, str(DASH))
    try:
        spec = importlib.util.spec_from_file_location(
            f"atlas_t_{name}", DASH / f"{name}.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.path.remove(str(DASH))


serve, tree, lineage, flow = (
    _load("serve"),
    _load("tree"),
    _load("lineage"),
    _load("flow"),
)
scp = (
    serve.scopes
)  # the module serve itself uses, so monkeypatching it is seen by serve
_spec = importlib.util.spec_from_file_location(
    "atlas_t_docs", DASH / "importers" / "docs.py"
)
docs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(docs)


def tiny() -> dict:
    """Two frames, one story with two experiments, one plan — the smallest data that exercises every rule."""
    return {
        "map": {
            "frames": [
                {
                    "id": "overview",
                    "level": 0,
                    "lanes": [
                        {
                            "id": "run",
                            "title": "RUNNING (seconds)",
                            "nodes": [
                                {
                                    "id": "a",
                                    "type": "code",
                                    "title": "A",
                                    "opens": "a-1",
                                },
                                {"id": "b", "type": "model", "title": "B"},
                            ],
                        }
                    ],
                    "edges": [{"from": "a", "to": "b", "label": "data"}],
                },
                {
                    "id": "a-1",
                    "level": 1,
                    "parent": "overview",
                    "lanes": [
                        {
                            "id": "in",
                            "title": "INSIDE",
                            "nodes": [
                                {"id": "x", "type": "code", "title": "X"},
                                {"id": "y", "type": "artifact", "title": "Y"},
                            ],
                        }
                    ],
                    "edges": [{"from": "x", "to": "y", "label": "writes"}],
                },
            ]
        },
        "stories": {
            "items": [
                {
                    "id": "s",
                    "title": "S",
                    "home": "map:overview/a",
                    "status": "active",
                    "steps": [
                        {
                            "id": "s1",
                            "kind": "start",
                            "title": "start",
                            "date": "2026-01-01",
                            "experiments": ["e1"],
                        },
                        {
                            "id": "s2",
                            "kind": "decision",
                            "title": "decide",
                            "date": "2026-01-02",
                            "experiments": ["e2"],
                            "why": "because",
                        },
                    ],
                }
            ]
        },
        "experiments": {
            "items": [
                {
                    "id": "e1",
                    "story": "s",
                    "title": "base",
                    "date": "2026-01-01",
                    "outcome": "adopted",
                    "metrics": [],
                    "parent": None,
                    "parent_basis": "root",
                },
                {
                    "id": "e2",
                    "story": "s",
                    "title": "try",
                    "date": "2026-01-02",
                    "outcome": "inconclusive",
                    "metrics": [],
                    "parent": "e1",
                    "parent_basis": "stated",
                },
            ]
        },
        "plans": {
            "items": [
                {
                    "id": "p",
                    "node": "map:overview/a",
                    "title": "P",
                    "revisions": [
                        {
                            "id": "r1",
                            "date": "2026-01-01",
                            "status": "superseded",
                            "outcome": "abandoned",
                            "title": "old",
                            "path": ["x"],
                            "reason": "why not",
                        },
                        {
                            "id": "r2",
                            "date": "2026-01-02",
                            "status": "current",
                            "outcome": "planned",
                            "title": "new",
                            "path": ["y"],
                        },
                    ],
                }
            ]
        },
        "decisions": {"items": []},
        "models": {"items": []},
        "data": {"items": [], "labeling": []},
        "loose_ends": {"items": []},
        "meta": {},
    }


def test_real_data_is_clean():
    d, errors = serve.load_data()
    assert errors == []
    t_err, t_warn = tree.check(tree.build(d), d)
    l_err, l_warn = lineage.check(lineage.build(d))
    assert t_err == [] and l_err == []
    assert [
        w for w in t_warn if w.startswith("budget:")
    ] == [], "an open box shows more than the clutter budget"


def test_tiny_projection_and_lineage():
    d = tiny()
    t = tree.build(d)
    assert tree.check(t, d) == ([], [])
    ids = {n["id"]: n for n in t["nodes"]}
    assert ids["map:a-1/x"]["parent"] in {
        "map:overview/a",
        "lane:a-1/in",
    }  # the frame opens INSIDE the box
    assert ids["story:s"]["parent"] == "map:overview/a" and ids["map:overview/a"][
        "badges"
    ]["plan"] == ["plan:p"]
    lin = lineage.build(copy.deepcopy(d))
    rows = {r["id"]: r for r in lin["rows"]}
    assert rows["e2"]["parent"] == "e1" and rows["e2"]["loop"] == "needs decision"


def test_rules_fire():
    d = tiny()
    d["plans"]["items"][0]["revisions"][0]["status"] = "current"
    assert any("current revisions" in e for e in tree.check(tree.build(d), d)[0])
    d = tiny()
    d["plans"]["items"][0]["revisions"][0].pop("reason")
    assert any("without a reason" in e for e in tree.check(tree.build(d), d)[0])
    d = tiny()
    d["map"]["frames"][0]["lanes"][0]["nodes"] += [
        {"id": f"z{i}", "type": "code", "title": "z"} for i in range(tree.BUDGET)
    ]
    assert any(w.startswith("budget:") for w in tree.check(tree.build(d), d)[1])
    d = tiny()
    d["experiments"]["items"][0].update(parent="e2", parent_basis="stated")
    assert any("cycle" in e for e in lineage.check(lineage.build(d))[0])


def test_experiment_register_and_close(tmp_path, monkeypatch):
    d = tiny()
    monkeypatch.setattr(serve, "load_data", lambda *a, **k: (d, []))
    live = tmp_path / "experiments_live.json"
    monkeypatch.setattr(serve, "LIVE_EXPERIMENTS", live)
    base = dict(
        story="s",
        title="t",
        parent="e2",
        question="q",
        criterion="rule",
        change="c",
        branch=None,
        wandb=None,
        author="test",
        outcome=None,
        result=None,
        report=None,
        commit=None,
        metric=None,
    )
    assert serve.exp_open(Namespace(exp_open="e3", exp_close=None, **base)) == 0
    assert (
        serve.exp_open(
            Namespace(exp_open="e4", exp_close=None, **{**base, "parent": "nope"})
        )
        == 1
    )
    assert (
        serve.exp_close(
            Namespace(
                exp_open=None,
                exp_close="e3",
                **{**base, "outcome": "held", "result": "r", "metric": ["m=1"]},
            )
        )
        == 0
    )
    assert json.loads(live.read_text())["items"][0]["outcome"] == "held"


def test_verify_catches_drift(monkeypatch, tmp_path):
    d = tiny()
    d["decisions"]["items"] = [
        {
            "id": "d1",
            "title": "t",
            "refs": [{"label": "x", "href": "docs/__does_not_exist__.md"}],
        }
    ]
    monkeypatch.setattr(serve, "load_data", lambda *a, **k: (d, []))
    assert serve.verify_sources() == 1


def test_ports_move_arrows_into_opened_boxes():
    d = tiny()
    d["map"]["frames"][0]["lanes"][0]["nodes"].append(
        {"id": "c", "type": "code", "title": "C"}
    )
    d["map"]["frames"][0]["edges"].append(
        {"from": "c", "to": "a", "label": "in", "to_port": "x"}
    )
    t = tree.build(d)
    edges = {(e["label"]): e for e in t["edges"]}
    assert edges["in"]["to"] == "map:a-1/x"  # explicit port
    assert (
        edges["data"]["from"] == "map:a-1/y"
    )  # inferred: a-1 has exactly one exit box
    d["map"]["frames"][0]["edges"][-1]["to_port"] = "nope"
    assert any("port 'nope'" in e for e in tree.check(tree.build(d), d)[0])


# ================================================================================================ levels (scopes)
def wj(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))
    return path


REV = {
    "id": "r",
    "date": "2026-01-01",
    "status": "current",
    "outcome": "planned",
    "title": "r",
    "path": [],
}


def make_levels(root: Path) -> Path:
    """root = a legacy repo (.git dir, dashboard/ config + data) with areas pkgA/pkgB under pkg/ and `other`;
    root/pkg is a child level with no data of its own, so everything it shows is inherited.
    """
    (root / ".git").mkdir(parents=True)
    areas = {
        "pkgA": {
            "paths": ["pkg/"],
            "linear_projects": ["PKG-proj"],
            "keywords": ["widget"],
        },
        "pkgB": {"paths": ["pkg/sub/"]},
        "other": {"paths": ["other/"]},
    }
    wj(
        root / "dashboard" / "atlas.config.json",
        {
            "title": "Root Atlas",
            "author": "me",
            "areas": areas,
            "branches": {"base": "main", "stale_days": 14},
        },
    )
    d = root / "dashboard" / "data"
    box = lambda i: {"id": i, "type": "code", "title": i}  # noqa: E731
    wj(
        d / "map.json",
        {
            "updated": "2026-01-01",
            "frames": [
                {
                    "id": "overview",
                    "level": 0,
                    "area": "overview",
                    "lanes": [
                        {
                            "id": "l",
                            "title": "L",
                            "nodes": [box("pkgA"), box("pkgB"), box("other")],
                        }
                    ],
                    "edges": [],
                },
                {
                    "id": "fa",
                    "level": 1,
                    "area": "pkgA",
                    "parent": "overview",
                    "lanes": [{"id": "i", "title": "I", "nodes": [box("x")]}],
                    "edges": [],
                },
                {
                    "id": "fo",
                    "level": 1,
                    "area": "other",
                    "parent": "overview",
                    "lanes": [{"id": "i", "title": "I", "nodes": [box("y")]}],
                    "edges": [],
                },
            ],
        },
    )
    wj(
        d / "stories.json",
        {
            "items": [
                {"id": "pkgA", "title": "A", "home": "map:overview/pkgA", "steps": []},
                {
                    "id": "other",
                    "title": "O",
                    "home": "map:overview/other",
                    "steps": [],
                },
                {
                    "id": "sB",
                    "component": "pkgB",
                    "title": "B",
                    "home": "map:overview/pkgB",
                    "steps": [],
                },
            ]
        },
    )

    def ex(i, story, parent):
        return {
            "id": i,
            "story": story,
            "title": i,
            "date": "2026-01-01",
            "outcome": "adopted",
            "metrics": [],
            "parent": parent,
            "parent_basis": "stated" if parent else "root",
        }

    wj(
        d / "experiments.json",
        {
            "items": [
                ex("e1", "other", None),
                ex("e2", "pkgA", "e1"),
                ex("e3", "other", None),
            ]
        },
    )
    wj(
        d / "plans.json",
        {
            "items": [
                {
                    "id": "p1",
                    "node": "map:overview/pkgA",
                    "title": "p1",
                    "revisions": [REV],
                },
                {
                    "id": "p2",
                    "node": "map:overview/other",
                    "area": "other",
                    "title": "p2",
                    "revisions": [REV],
                },
                {
                    "id": "p3",
                    "node": "map:overview/pkgB",
                    "area": "pkgB",
                    "title": "p3",
                    "revisions": [REV],
                },
            ]
        },
    )
    wj(
        d / "decisions.json",
        {
            "items": [
                {"id": "d1", "title": "d1", "tags": ["pkgA", "x"]},
                {"id": "d2", "title": "d2", "tags": ["other"]},
            ]
        },
    )
    wj(
        d / "models.json",
        {
            "items": [
                {"id": "m1", "title": "m1", "path": "pkg/model.py"},
                {"id": "m2", "title": "m2", "path": "other/model.py"},
            ]
        },
    )
    wj(
        d / "branches.json",
        {
            "base": "main",
            "base_sha": "abc",
            "updated": "2026-01-01",
            "items": [
                {
                    "name": "b1",
                    "areas": ["pkgA"],
                    "files_changed": 4,
                    "tickets": ["T-2"],
                },
                {
                    "name": "b2",
                    "areas": ["other", "pkgA"],
                    "files_changed": 10,
                    "area_files": {"other": 8, "pkgA": 2},
                },
                {
                    "name": "b3",
                    "areas": ["other", "pkgB"],
                    "files_changed": 10,
                    "area_files": {"other": 6, "pkgB": 4},
                },
            ],
            "overlaps": [{"area": "pkgA"}, {"area": "other"}],
            "recent": [
                {"sha": "1", "areas": ["pkgA"]},
                {"sha": "2", "areas": ["other"]},
            ],
        },
    )
    wj(
        d / "linear.json",
        {
            "updated": "2026-01-01",
            "source": "t",
            "items": [
                {"id": "T-1", "title": "plain", "project": "PKG-proj"},
                {"id": "T-2", "title": "plain", "project": "none"},
                {"id": "T-3", "title": "Fix the Widget bug", "project": None},
                {"id": "T-4", "title": "unrelated", "project": "none"},
            ],
        },
    )
    wj(
        d / "docs.json",
        {
            "updated": "2026-01-01",
            "items": [
                {"id": "doc1", "title": "d", "area": "pkgA"},
                {"id": "doc2", "title": "d", "area": "other"},
                {"id": "doc3", "title": "d", "area": "other", "scope": "pkg"},
            ],
        },
    )
    wj(d / "meta.json", {"updated": "2026-01-01", "headline": "root", "now": []})
    wj(d / "architecture.json", {"stages": []})
    wj(d / "performance.json", {"acceptance": []})
    wj(root / "pkg" / ".atlas" / "scope.json", {"title": "Pkg"})
    return root


def ids(obj: dict, key: str = "items") -> set:
    return {x["id"] if "id" in x else x["name"] for x in obj[key]}


@pytest.fixture
def levels(tmp_path):
    root = make_levels(tmp_path / "repo")
    return scp.discover(root)


@pytest.fixture
def restore_scopes():
    yield
    serve.init_scopes(serve.REPO)


# ---- 1. discovery
def test_discover_synthesizes_root_titled_after_folder(tmp_path):
    root = tmp_path / "myproj"
    root.mkdir()
    s = scp.discover(root)
    assert list(s) == [""] and s[""].kind == "synth"
    assert s[""].title == "myproj" and s[""].repo is None and s[""].comments is None


def test_discover_legacy_repo_with_git_dir(levels):
    root = levels[""]
    assert root.kind == "legacy" and root.title == "Root Atlas"
    assert (
        root.repo == root.folder and root.data_dir == root.folder / "dashboard" / "data"
    )
    assert root.comments == root.folder / "dashboard" / "comments.jsonl"


def test_discover_nested_atlas_links_parent_and_children(levels):
    assert levels["pkg"].kind == "atlas" and levels["pkg"].parent == ""
    assert levels[""].children == ["pkg"] and levels["pkg"].children == []
    assert levels["pkg"].repo == levels[""].folder  # nearest ancestor with .git
    assert levels["pkg"].comments == levels["pkg"].folder / ".atlas" / "comments.jsonl"


def test_discover_is_preorder_with_sorted_children(tmp_path):
    for n in ("b", "a"):
        wj(tmp_path / n / ".atlas" / "scope.json", {"title": n})
    wj(tmp_path / "a" / "z" / ".atlas" / "scope.json", {"title": "z"})
    s = scp.discover(tmp_path)
    assert list(s) == ["", "a", "a/z", "b"] and s[""].children == ["a", "b"]
    assert s["a/z"].parent == "a"


def test_discover_skips_dot_dirs_and_vendored_dirs(tmp_path):
    for p in (".claude/x", ".git/y", "node_modules/z", "venv/w", "real"):
        wj(tmp_path / p / ".atlas" / "scope.json", {"title": p})
    assert set(scp.discover(tmp_path)) == {"", "real"}


def test_discover_depth_limit_holds(tmp_path):
    for p in ("a/b", "a/b/c"):
        wj(tmp_path / p / ".atlas" / "scope.json", {"title": p})
    assert "a/b" in scp.discover(tmp_path, max_depth=2)
    assert "a/b/c" not in scp.discover(tmp_path, max_depth=2)
    assert "a/b/c" in scp.discover(tmp_path, max_depth=3)


def test_discover_does_not_follow_symlinks(tmp_path):
    real = tmp_path / "elsewhere"
    wj(real / ".atlas" / "scope.json", {"title": "e"})
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(real, target_is_directory=True)
    assert set(scp.discover(root)) == {""}


def test_discover_atlas_marker_wins_over_legacy_with_warning(tmp_path):
    wj(tmp_path / "dashboard" / "atlas.config.json", {"title": "legacy"})
    (tmp_path / "dashboard" / "data").mkdir()
    wj(tmp_path / ".atlas" / "scope.json", {"title": "atlas"})
    sc = scp.discover(tmp_path)[""]
    assert sc.kind == "atlas" and sc.title == "atlas" and sc.warnings


def test_discover_rejects_data_dir_outside_dot_atlas(tmp_path):
    wj(tmp_path / ".atlas" / "scope.json", {"title": "t", "data": "../.."})
    sc = scp.discover(tmp_path)[""]
    assert sc.data_dir is None and any("outside" in w for w in sc.warnings)
    assert scp.merge_dir(sc.data_dir) == ({}, [])


# ---- 2. deep_merge
def test_deep_merge_recurses_dicts_and_replaces_lists_and_scalars():
    a = {"x": {"y": 1, "z": [1, 2]}, "s": "a", "keep": 1}
    b = {"x": {"z": [9], "w": 2}, "s": "b"}
    assert scp.deep_merge(a, b) == {
        "x": {"y": 1, "z": [9], "w": 2},
        "s": "b",
        "keep": 1,
    }


def test_deep_merge_does_not_mutate_inputs():
    a, b = {"x": {"y": [1]}}, {"x": {"y": [2], "n": {"k": 1}}}
    a0, b0 = copy.deepcopy(a), copy.deepcopy(b)
    out = scp.deep_merge(a, b)
    out["x"]["n"]["k"] = 99
    assert a == a0 and b == b0


# ---- 3. child areas
def test_child_areas_derived_from_path_prefixes(levels):
    assert scp.scope_areas(levels, "pkg") == [
        "pkgA",
        "pkgB",
    ]  # pkg/ and pkg/sub/, not other/


def test_explicit_scope_json_areas_win(tmp_path):
    root = make_levels(tmp_path / "repo")
    wj(root / "pkg" / ".atlas" / "scope.json", {"title": "Pkg", "areas": ["other"]})
    assert scp.scope_areas(scp.discover(root), "pkg") == ["other"]


def test_own_config_areas_define_a_legacy_child_under_a_synth_root(tmp_path):
    repo = tmp_path / "repoA"
    (repo / ".git").mkdir(parents=True)
    wj(repo / "dashboard" / "atlas.config.json", {"areas": {"one": {}, "two": {}}})
    (repo / "dashboard" / "data").mkdir()
    assert scp.scope_areas(scp.discover(tmp_path), "repoA") == ["one", "two"]


def test_effective_config_restricts_areas_and_deep_merges_own_config(tmp_path):
    root = make_levels(tmp_path / "repo")
    wj(
        root / "pkg" / ".atlas" / "scope.json",
        {"title": "Pkg", "config": {"branches": {"stale_days": 3}}},
    )
    cfg = scp.effective_config(scp.discover(root), "pkg")
    assert set(cfg["areas"]) == {"pkgA", "pkgB"} and cfg["title"] == "Pkg"
    assert cfg["branches"] == {"base": "main", "stale_days": 3}


# ---- 4. inheritance filter
def test_inherit_marks_items_from_root_and_synthesizes_meta(levels):
    data, errors = scp.load_scope_data(levels, "pkg")
    assert errors == []
    for key, arr in (("stories", "items"), ("map", "frames"), ("plans", "items")):
        assert data[key][arr] and all(x["_from"] == "" for x in data[key][arr])
        assert all(x["_from_title"] == "Root Atlas" for x in data[key][arr])
    assert data["meta"]["_synth"] is True and data["meta"]["now"] == []
    assert data["_scope"]["inherited"]["stories"] == ""
    assert data["_scope"]["chain"] == [
        {"id": "", "title": "Root Atlas"},
        {"id": "pkg", "title": "Pkg"},
    ]


def test_inherit_never_carries_architecture_or_performance(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert "architecture" not in data and "performance" not in data


def test_inherit_drops_level_zero_frames_and_other_areas(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["map"], "frames") == {"fa"}


def test_inherit_stories_by_id_or_component(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["stories"]) == {"pkgA", "sB"}


def test_inherit_experiment_keeps_parent_chain_across_stories(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["experiments"]) == {
        "e1",
        "e2",
    }  # e1 is `other`'s, kept as e2's parent
    assert lineage.check(lineage.build(data))[0] == []


def test_inherit_plans_by_node_suffix_and_area(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["plans"]) == {"p1", "p3"}


def test_inherit_decisions_by_tag_and_models_by_path_area(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["decisions"]) == {"d1"} and ids(data["models"]) == {"m1"}


def test_inherit_branches_use_the_25_percent_rule(levels):
    b, _ = scp.load_scope_data(levels, "pkg")
    b = b["branches"]
    assert ids(b) == {"b1", "b3"}  # b2: pkgA holds 20% of its files, below the 25% bar
    assert [o["area"] for o in b["overlaps"]] == ["pkgA"]
    assert [r["sha"] for r in b["recent"]] == ["1"]
    assert b["base"] == "main" and b["base_sha"] == "abc"


def test_inherit_linear_by_project_branch_and_keyword(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["linear"]) == {
        "T-1",
        "T-2",
        "T-3",
    }  # project, branch ticket, keyword
    assert data["linear"]["source"] == "t"


def test_inherit_docs_by_area_or_scope(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert ids(data["docs"]) == {"doc1", "doc3"}


def test_level_owning_docs_gets_inherited_plus_own_own_wins(tmp_path):
    root = make_levels(tmp_path / "repo")
    wj(
        root / "pkg" / ".atlas" / "data" / "docs.json",
        {"items": [{"id": "mine", "title": "m"}, {"id": "doc1", "title": "own"}]},
    )
    s = scp.discover(root)
    data, _ = scp.load_scope_data(s, "pkg")
    assert ids(data["docs"]) == {"doc1", "doc3", "mine"}  # inherited + own
    by = {x["id"]: x for x in data["docs"]["items"]}
    assert by["doc1"]["title"] == "own" and "_from" not in by["doc1"]
    assert by["doc3"]["_from"] == "" and "_from" not in by["mine"]


def test_inherited_data_passes_projection_check_without_level_zero_frame(levels):
    data, _ = scp.load_scope_data(levels, "pkg")
    assert (
        tree.check(tree.build(data), data)[0] == []
    )  # inherited `home`/`node` are exempt


def test_ticket_area_resolution_order():
    areas = {
        "a": {"linear_projects": ["P"], "keywords": ["zeta"]},
        "b": {"keywords": ["zeta"]},
    }
    br = [{"areas": ["b"], "tickets": ["T"]}, {"areas": ["other"], "tickets": ["U"]}]
    assert scp.ticket_area({"id": "x", "project": "P"}, areas, br) == "a"
    assert scp.ticket_area({"id": "T", "project": "q"}, areas, br) == "b"
    assert scp.ticket_area({"id": "U", "title": "zeta"}, areas, br) in ("a", "b")
    assert scp.ticket_area({"id": "n", "title": "nothing"}, areas, br) is None


def test_area_of_path_longest_prefix_wins():
    areas = {"a": {"paths": ["pkg/"]}, "b": {"paths": ["pkg/sub/"]}}
    assert scp.area_of_path("pkg/sub/x.py", areas) == "b"
    assert scp.area_of_path("pkg/x.py", areas) == "a"
    assert scp.area_of_path("zzz/x.py", areas) is None


# ---- 5. override
def test_child_owning_a_key_inherits_nothing_for_it(tmp_path):
    root = make_levels(tmp_path / "repo")
    wj(
        root / "pkg" / ".atlas" / "data" / "stories_own.json",
        {"items": [{"id": "mine", "title": "m", "steps": []}]},
    )
    s = scp.discover(root)
    data, _ = scp.load_scope_data(s, "pkg")
    assert ids(data["stories"]) == {"mine"}
    assert not any("_from" in x for x in data["stories"]["items"])
    assert (
        "stories" not in data["_scope"]["inherited"]
        and "stories" in data["_scope"]["own"]
    )
    assert ids(data["plans"]) == {"p1", "p3"}  # other keys still inherited


# ---- 6. tree_json
def test_tree_json_reads_only_meta_scope_json_and_loose_ends(tmp_path, monkeypatch):
    root = make_levels(tmp_path / "repo")
    d = root / "pkg" / ".atlas" / "data"
    wj(
        d / "meta.json",
        {
            "headline": "H",
            "updated": "2026-02-02",
            "now": list("abcde"),
            "next": ["n"],
            "kpis": [{"id": "k", "label": "K", "value": "1", "status": "pass", "x": 1}],
        },
    )
    wj(
        d / "loose_ends.json",
        {"items": [{"id": "1", "status": "open"}, {"id": "2", "status": "done"}]},
    )
    (d / "stories.json").write_text("{ this is not json")
    s = scp.discover(root)

    def boom(*a, **k):
        raise AssertionError("tree_json must not load full data")

    monkeypatch.setattr(scp, "merge_dir", boom)
    monkeypatch.setattr(scp, "load_scope_data", boom)
    out = scp.tree_json(s)
    assert out["root"] == "" and [x["id"] for x in out["scopes"]] == ["", "pkg"]
    pkg = out["scopes"][1]
    assert (
        pkg["depth"] == 1 and pkg["parent"] == "" and pkg["areas"] == ["pkgA", "pkgB"]
    )
    assert pkg["summary"]["now"] == list("abc") and pkg["summary"]["open_loose"] == 1
    assert pkg["summary"]["kpis"] == [
        {"id": "k", "label": "K", "value": "1", "status": "pass"}
    ]
    assert out["scopes"][0]["children"] == ["pkg"]


def test_doc_cache_looks_in_scope_then_ancestors(levels):
    p = levels[""].data_dir / "docs_cache" / "n1.md"
    p.parent.mkdir()
    p.write_text("# cached")
    assert scp.doc_cache(levels, "pkg", "n1") == p
    assert scp.doc_cache(levels, "pkg", "missing") is None


# ---- 7. docs importer
def run_git(repo: Path, *args: str, date: str = "2026-01-02T12:00:00") -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
        "TZ": "UTC",
    }
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "user.name=Ada Lovelace",
         "-c", "user.email=ada@example.invalid", *args],
        cwd=repo, check=True, capture_output=True, env=env,
    )  # fmt: skip


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "gr"
    repo.mkdir()
    run_git(repo, "init", "-q")
    files = {
        "docs/guide.md": "intro\n# Guide Title\n",
        "README.md": "# Root Readme\n",
        "pkg/README.md": "# Pkg Readme\n",
        "docs/vendor/skip.md": "# no\n",
        ".claude/CLAUDE.md": "# no\n",
        "dashboard/vendor/x.md": "# no\n",
        "notes/random.md": "# no\n",
        "src/code.py": "x = 1\n",
    }
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    run_git(repo, "add", "-f", ".")
    run_git(repo, "commit", "-q", "-m", "init")
    return repo


def test_scan_repo_finds_titles_dates_areas_and_skips_vendored(git_repo):
    items = {i["id"]: i for i in docs.scan_repo(git_repo, {"pkg": {"paths": ["pkg/"]}})}
    assert set(items) == {"repo-docs-guide", "repo-readme", "repo-pkg-readme"}
    g = items["repo-docs-guide"]
    assert (
        g["title"] == "Guide Title"
        and g["source"] == "repo"
        and g["url"] == "docs/guide.md"
    )
    assert g["last_edited"] == "2026-01-02" and g["last_edited_by"] == "Ada Lovelace"
    assert items["repo-pkg-readme"]["area"] == "pkg" and g["area"] == "other"
    assert items["repo-readme"]["kind"] == "reference"


def test_scan_repo_ids_are_unique(git_repo):
    got = [i["id"] for i in docs.scan_repo(git_repo, {})]
    assert len(got) == len(set(got))


def item(i, title="T", edited="2026-01-01", source="repo"):
    return {"id": i, "title": title, "last_edited": edited, "source": source}


def test_diff_registry_reports_new_edited_renamed_and_removed():
    old = [item("a"), item("b"), item("c"), item("d")]
    new = [item("a", edited="2026-02-02"), item("c", title="T2"), item("d"), item("e")]
    got = {c["id"]: c["change"] for c in docs.diff_registry(old, new, "2026-03-03")}
    assert got == {"a": "edited", "c": "renamed", "b": "removed", "e": "new"}


def test_diff_registry_never_removes_non_repo_items():
    old = [item("n", source="notion")]
    assert docs.diff_registry(old, [], "2026-03-03") == []


def test_diff_registry_no_changes_gives_no_lines():
    assert docs.diff_registry([item("a")], [item("a")], "2026-03-03") == []


def rt(text):
    return [{"plain_text": text}]


def test_blocks_to_md_basic_blocks():
    blocks = [
        {"type": "heading_2", "heading_2": {"rich_text": rt("Head")}},
        {"type": "paragraph", "paragraph": {"rich_text": rt("para")}},
        {"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rt("b")}},
        {"type": "numbered_list_item", "numbered_list_item": {"rich_text": rt("one")}},
        {"type": "numbered_list_item", "numbered_list_item": {"rich_text": rt("two")}},
        {"type": "to_do", "to_do": {"rich_text": rt("t"), "checked": True}},
        {"type": "code", "code": {"rich_text": rt("x=1"), "language": "python"}},
        {"type": "divider", "divider": {}},
        {"type": "mystery", "mystery": {"rich_text": rt("fallback")}},
    ]
    md = docs.blocks_to_md(blocks)
    for line in ("## Head", "para", "- b", "1. one", "2. two", "- [x] t",
                 "```python\nx=1\n```", "---", "fallback"):  # fmt: skip
        assert line in md


def test_blocks_to_md_indents_children():
    b = [
        {
            "type": "bulleted_list_item",
            "bulleted_list_item": {"rich_text": rt("p")},
            "children": [
                {
                    "type": "bulleted_list_item",
                    "bulleted_list_item": {"rich_text": rt("c")},
                }
            ],
        }
    ]
    assert "- p" in docs.blocks_to_md(b) and "  - c" in docs.blocks_to_md(b)


@pytest.fixture
def importer_env(tmp_path, monkeypatch, git_repo):
    here = tmp_path / "dash"
    wj(here / "atlas.config.json", {"areas": {"pkg": {"paths": ["pkg/"]}}})
    monkeypatch.setattr(docs, "HERE", here)
    monkeypatch.setattr(docs, "REPO", git_repo)
    monkeypatch.setattr(docs, "OUT", here / "data" / "docs.json")
    monkeypatch.setattr(docs, "CHANGES", here / "data" / "docs_changes.jsonl")
    monkeypatch.setattr(docs, "CACHE", here / "data" / "docs_cache")
    (here / "data").mkdir()

    def boom(*a, **k):
        raise AssertionError("network call")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    return here


def test_main_no_fetch_makes_no_network_call_even_with_tokens(
    importer_env, monkeypatch
):
    monkeypatch.setenv("NOTION_TOKEN", "t")
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN", "t")
    assert docs.main(["--no-fetch"]) == 0
    reg = json.loads(docs.OUT.read_text())
    assert {i["id"] for i in reg["items"]} == {
        "repo-docs-guide",
        "repo-readme",
        "repo-pkg-readme",
    }
    assert {json.loads(x)["change"] for x in docs.CHANGES.read_text().splitlines()} == {
        "new"
    }


def test_main_without_tokens_makes_no_network_call(importer_env, monkeypatch, capsys):
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN", raising=False)
    assert docs.main([]) == 0
    assert "No NOTION_TOKEN" in capsys.readouterr().out


def test_main_second_run_is_idempotent_and_keeps_seed_rows(importer_env, tmp_path):
    seed = tmp_path / "seed.tsv"
    seed.write_text(
        "id\ttitle\turl\tarea\tkind\nn1\tNotion doc\thttps://www.notion.so/x-"
        + "a" * 32
        + "\tpkg\tnotes\n"
    )
    assert docs.main(["--no-fetch", "--seed", str(seed)]) == 0
    first = json.loads(docs.OUT.read_text())
    assert next(i for i in first["items"] if i["id"] == "n1")["source"] == "notion"
    n = len(docs.CHANGES.read_text().splitlines())
    assert docs.main(["--no-fetch", "--seed", str(seed)]) == 0
    assert len(docs.CHANGES.read_text().splitlines()) == n
    assert json.loads(docs.OUT.read_text())["updated"] == first["updated"]


def test_source_of_classifies_urls():
    assert docs.source_of("https://www.notion.so/x") == "notion"
    assert docs.source_of("https://docs.google.com/document/d/1/edit") == "gdoc"
    assert docs.source_of("https://docs.google.com/spreadsheets/d/1/edit") == "gsheet"
    assert docs.source_of("https://example.com/") == "url"


# ---- 8. path safety through HTTP
@pytest.fixture
def http(tmp_path, restore_scopes):
    """A real server on an ephemeral port: synth root with repoA (legacy, with docs) and nothing else."""
    root = tmp_path / "hroot"
    repo = root / "repoA"
    (repo / ".git").mkdir(parents=True)
    wj(
        repo / "dashboard" / "atlas.config.json",
        {"title": "Repo A", "areas": {"a": {"paths": ["docs/"]}}},
    )
    wj(repo / "dashboard" / "data" / "meta.json", {"headline": "A", "now": []})
    (repo / "dashboard" / "data" / "docs_cache").mkdir()
    (repo / "dashboard" / "data" / "docs_cache" / "n1.md").write_text(
        "# cached notion\n"
    )
    (repo / "docs").mkdir()
    (repo / "docs" / "guide.md").write_text("# hello\n")
    (repo / "docs" / ".hidden").write_text("x")
    (repo / "docs" / "sub").mkdir()
    (repo / "docs" / "image.png").write_bytes(b"\x89PNG")
    outside = tmp_path / "outside.md"
    outside.write_text("OUTSIDE")
    (repo / "docs" / "escape.md").symlink_to(outside)
    serve.init_scopes(root)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(
            base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers

    yield call
    srv.shutdown()
    srv.server_close()


def test_http_synth_root_has_no_repo_files(http):
    assert http("/repo/x")[0] == 404
    assert http("/repo-dir/x")[0] == 404


def test_http_repo_file_traversal_is_refused(http):
    assert http("/repo/..%2F..%2Fetc/passwd?scope=repoA")[0] == 404
    assert http("/repo/..%2Foutside.md?scope=repoA")[0] == 404


def test_http_symlink_escaping_the_repo_is_refused(http):
    status, body, _ = http("/repo/docs/escape.md?scope=repoA")
    assert status == 404 and "OUTSIDE" not in body


def test_http_valid_repo_doc_is_served_and_binary_is_not(http):
    status, body, _ = http("/repo/docs/guide.md?scope=repoA")
    assert status == 200 and body == "# hello\n"
    assert http("/repo/docs/image.png?scope=repoA")[0] == 404


def test_http_repo_dir_lists_dirs_first_without_dot_entries(http):
    status, body, _ = http("/repo-dir/docs?scope=repoA")
    entries = json.loads(body)["entries"]
    assert status == 200 and entries[0] == {"name": "sub", "type": "dir", "size": None}
    names = [e["name"] for e in entries]
    assert ".hidden" not in names and names == [
        "sub",
        "escape.md",
        "guide.md",
        "image.png",
    ]
    assert json.loads(body)["path"] == "docs"


def test_http_repo_dir_is_confined_to_the_repo(http):
    assert http("/repo-dir/..?scope=repoA")[0] == 404
    assert http("/repo-dir/..%2F..?scope=repoA")[0] == 404
    assert http("/repo-dir/%2Fetc?scope=repoA")[0] == 404


def test_http_repo_dir_refuses_a_file_path(http):
    assert http("/repo-dir/docs/guide.md?scope=repoA")[0] == 404


def test_http_repo_dir_root_lists_the_repo(http):
    status, body, _ = http("/repo-dir/?scope=repoA")
    assert status == 200 and "docs" in [e["name"] for e in json.loads(body)["entries"]]


def test_http_bad_doc_cache_id_is_400(http):
    assert http("/api/doc-cache/BAD..ID?scope=repoA")[0] == 400
    assert http("/api/doc-cache/..%2Fx?scope=repoA")[0] == 400


def test_http_doc_cache_serves_markdown_or_404(http):
    status, body, headers = http("/api/doc-cache/n1?scope=repoA")
    assert status == 200 and body == "# cached notion\n"
    assert headers["Content-Type"].startswith("text/markdown")
    assert http("/api/doc-cache/nope?scope=repoA")[0] == 404


def test_http_unknown_scope_is_404(http):
    status, body, _ = http("/api/data?scope=nope")
    assert status == 404 and json.loads(body) == {"error": "unknown scope"}
    assert http("/repo/docs/guide.md?scope=..")[0] == 404


def test_http_synth_comments_post_is_403_and_get_is_empty(http):
    status, body, _ = http("/api/comments?scope=", {"text": "hi"})
    assert status == 403 and "no comment store" in json.loads(body)["error"]
    assert json.loads(http("/api/comments")[1]) == []


def test_http_legacy_comments_round_trip(http, tmp_path):
    status, body, _ = http("/api/comments?scope=repoA", {"text": "hi", "anchor": "a"})
    assert status == 201
    got = json.loads(http("/api/comments?scope=repoA")[1])
    assert [t["text"] for t in got] == ["hi"]
    assert json.loads(http("/api/comments")[1]) == []  # the root's store is separate


def test_http_data_without_scope_keeps_keys_and_adds_scope(http):
    d = json.loads(http("/api/data")[1])
    assert {"meta", "docs", "_scope", "_errors"} <= set(d) and d["_scope"]["id"] == ""
    a = json.loads(http("/api/data?scope=repoA")[1])
    assert a["meta"]["headline"] == "A" and a["_scope"]["kind"] == "legacy"


def test_http_scopes_endpoint_lists_levels_and_refresh_picks_up_new_ones(
    http, tmp_path
):
    out = json.loads(http("/api/scopes")[1])
    assert [s["id"] for s in out["scopes"]] == ["", "repoA"]
    wj(tmp_path / "hroot" / "newer" / ".atlas" / "scope.json", {"title": "N"})
    assert len(json.loads(http("/api/scopes")[1])["scopes"]) == 2
    assert len(json.loads(http("/api/scopes?refresh=1")[1])["scopes"]) == 3


def test_http_config_is_scoped(http):
    c = json.loads(http("/api/config?scope=repoA")[1])
    assert (
        c["scope"] == "repoA" and c["title"] == "Repo A" and list(c["areas"]) == ["a"]
    )
    assert c["github_ref"] == "main" and "github_repo" in c


def test_http_real_root_data_keeps_todays_keys(restore_scopes):
    serve.init_scopes(serve.REPO)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/data"
        d = json.load(urllib.request.urlopen(url, timeout=30))
    finally:
        srv.shutdown()
        srv.server_close()
    assert set(serve.load_data()[0]) <= set(d) and "_scope" in d


# ---- code links: --check / --verify
def code_level(tmp_path, code):
    root = tmp_path / "cl"
    (root / ".git").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "real.py").write_text("x = 1\n")
    wj(root / ".atlas" / "scope.json", {"title": "CL"})
    node = {"id": "n", "type": "code", "title": "N"}
    if code is not None:
        node["code"] = code
    wj(
        root / ".atlas" / "data" / "map.json",
        {
            "frames": [
                {
                    "id": "overview",
                    "level": 0,
                    "lanes": [{"id": "l", "title": "L", "nodes": [node]}],
                    "edges": [],
                }
            ]
        },
    )
    serve.init_scopes(root)
    return root


@pytest.mark.parametrize("bad", [5, {"a": 1}, ["src/real.py", 3], [["x"]]])
def test_check_rejects_non_string_code(tmp_path, restore_scopes, capsys, bad):
    code_level(tmp_path, bad)
    assert serve.check_data("") == 1
    assert "code must be a path string" in capsys.readouterr().out


@pytest.mark.parametrize("ok", ["src/real.py", "src/real.py:3", ["src/real.py", "src"]])
def test_check_accepts_string_or_list_of_string_code(tmp_path, restore_scopes, ok):
    code_level(tmp_path, ok)
    assert serve.check_data("") == 0


def test_check_flags_duplicate_doc_ids(tmp_path, restore_scopes, capsys):
    root = code_level(tmp_path, None)
    wj(root / ".atlas" / "data" / "docs.json", {"items": [{"id": "d"}, {"id": "d"}]})
    assert (
        serve.check_data("") == 1 and "docs: duplicate id d" in capsys.readouterr().out
    )


def test_verify_reports_missing_code_path(tmp_path, restore_scopes, capsys):
    code_level(tmp_path, ["src/real.py", "src/gone.py:9"])
    assert serve.verify_sources("") == 1
    out = capsys.readouterr().out
    assert "src/gone.py does not exist" in out and "real.py does not exist" not in out


def test_verify_accepts_existing_file_and_dir_code_and_prints_coverage(
    tmp_path, restore_scopes, capsys
):
    code_level(tmp_path, ["src/real.py:1", "src"])
    assert serve.verify_sources("") == 0
    assert "code links: 1/1 map nodes (100%)" in capsys.readouterr().out


def test_verify_coverage_counts_nodes_without_a_code_link(
    tmp_path, restore_scopes, capsys
):
    code_level(tmp_path, None)
    serve.verify_sources("")
    assert "code links: 0/1 map nodes (0%)" in capsys.readouterr().out


# ---- CLI
def test_init_scope_writes_files_and_refuses_a_second_time(tmp_path, capsys):
    a = Namespace(init_scope=str(tmp_path), title="T", areas="x, y")
    assert serve.init_scope(a) == 0
    spec = json.loads((tmp_path / ".atlas" / "scope.json").read_text())
    assert spec["title"] == "T" and spec["areas"] == ["x", "y"]
    assert (
        json.loads((tmp_path / ".atlas" / "data" / "meta.json").read_text())["headline"]
        == "T"
    )
    assert serve.init_scope(a) == 1
    assert scp.discover(tmp_path)[""].kind == "atlas"


def test_cli_check_without_scope_fails_if_any_level_fails(
    tmp_path, restore_scopes, monkeypatch, capsys
):
    root = make_levels(tmp_path / "repo")
    wj(
        root / "pkg" / ".atlas" / "data" / "map.json",
        {
            "frames": [
                {
                    "id": "f",
                    "level": 1,
                    "lanes": [{"id": "l", "nodes": [{"id": "n", "code": 7}]}],
                }
            ]
        },
    )
    monkeypatch.setattr(sys, "argv", ["serve.py", "--root", str(root), "--check"])
    assert serve.main() == 1
    out = capsys.readouterr().out
    assert "== (root) ==" in out and "== pkg ==" in out
    monkeypatch.setattr(
        sys, "argv", ["serve.py", "--root", str(root), "--check", "--scope", ""]
    )
    assert serve.main() == 0


def test_cli_unknown_scope_exits_nonzero(tmp_path, restore_scopes, monkeypatch):
    monkeypatch.setattr(
        sys, "argv", ["serve.py", "--root", str(tmp_path), "--check", "--scope", "nope"]
    )
    assert serve.main() == 1


# ---- 9. the real repo
def test_every_real_level_passes_check(restore_scopes):
    s = serve.init_scopes(serve.REPO)
    failing = [sid for sid in s if serve.check_data(sid) != 0]
    assert failing == []


# ---- 10. cloud snapshot importer (fake boto3; no network) + /api/cloud + --check
_cspec = importlib.util.spec_from_file_location(
    "atlas_t_cloud", DASH / "importers" / "cloud.py"
)
cloud = importlib.util.module_from_spec(_cspec)
_cspec.loader.exec_module(cloud)


class FakeClient:
    """Records every operation called on it; answers from `plan[(service, op)]` (a dict or fn(region, kwargs))."""

    def __init__(self, service, region, plan, log):
        self.service, self.region, self.plan, self.log = service, region, plan, log

    def __getattr__(self, op):
        def call(**kw):
            self.log.append((self.service, self.region, op))
            h = self.plan.get((self.service, op), {})
            return h(self.region, kw) if callable(h) else h

        return call


class FakeSession:
    def __init__(self, plan):
        self.plan, self.log, self.clients = plan, [], []

    def client(self, service, region_name=None):
        self.clients.append((service, region_name))
        return FakeClient(service, region_name, self.plan, self.log)


CLOUD_CFG = {
    "provider": "aws",
    "group_tags": [
        {"id": "deployment", "label": "Deployment", "keys": ["dep", "dep-alt"]},
        {"id": "env", "label": "Env", "keys": ["environment"]},
    ],
    "keep_tags": ["Name"],
    "count_only": ["eks:pod", "emr-serverless:*"],
    "max_items_per_type": 2,
    "cost": {"months": 2, "group_tag": "dep"},
}


def tags(**kv):
    return [{"Key": k.replace("_", "-"), "Value": v} for k, v in kv.items()]


def cloud_plan(fail_region=None):
    def resources(region, kw):
        if region == fail_region:
            raise RuntimeError("AccessDenied")
        if kw.get("PaginationToken") is None:
            return {
                "ResourceTagMappingList": [
                    {
                        "ResourceARN": f"arn:aws:eks:{region}:1:pod/c/p1",
                        "Tags": tags(dep="c-1"),
                    },
                    {
                        "ResourceARN": f"arn:aws:eks:{region}:1:cluster/main",
                        "Tags": tags(dep="c-1", Name="Main"),
                    },
                ],
                "PaginationToken": "next",
            }
        return {
            "ResourceTagMappingList": [
                {
                    "ResourceARN": f"arn:aws:lambda:{region}:1:function:fn",
                    "Tags": tags(dep_alt="c-2", environment="prod"),
                }
            ],
            "PaginationToken": "",
        }

    return {
        ("sts", "get_caller_identity"): {"Account": "123"},
        ("resourcegroupstaggingapi", "get_resources"): resources,
        ("ec2", "describe_vpcs"): lambda r, kw: {
            "Vpcs": [{"VpcId": "vpc-1", "CidrBlock": "10.0.0.0/16", "IsDefault": False}]
        },
        ("eks", "list_clusters"): {"clusters": ["main"]},
        ("eks", "describe_cluster"): lambda r, kw: {
            "cluster": {
                "name": "main",
                "arn": f"arn:aws:eks:{r}:1:cluster/main",
                "version": "1.31",
                "status": "ACTIVE",
                "resourcesVpcConfig": {"vpcId": "vpc-1"},
                "tags": {"environment": "prod"},
            }
        },
        ("s3", "list_buckets"): {"Buckets": [{"Name": "bkt"}]},
    }


def test_cloud_parse_arn_types():
    p = cloud.parse_arn
    assert p("arn:aws:ec2:us-east-2:1:instance/i-1") == (
        "ec2",
        "instance",
        "us-east-2",
        "i-1",
    )
    assert p("arn:aws:s3:::my-bucket")[:2] == ("s3", "bucket")
    assert p("arn:aws:s3:::my-bucket")[3] == "my-bucket"
    assert p("arn:aws:apigateway:us-east-2::/restapis/abc")[1] == "restapi"
    assert p("arn:aws:lambda:us-east-2:1:function:fn")[1::2] == ("function", "fn")
    assert p("arn:aws:logs:us-east-2:1:log-group:/aws/x")[1] == "log-group"
    assert p("arn:aws:sqs:us-east-2:1:q1")[1] == "queue"
    assert p("arn:aws:foo:us-east-2:1:")[1] == "foo"
    assert cloud.is_count_only("emr-serverless", "applications", {"emr-serverless:*"})
    assert not cloud.is_count_only("eks", "cluster", {"eks:pod"})


def test_cloud_tags_groups_and_secret_drop():
    t = cloud.clean_tags(
        {
            "Name": "a",
            "db_password": "x",
            "API-Token": "y",
            "dep": "c",
            "long": "z" * 201,
        }
    )
    assert t == {"Name": "a", "dep": "c"}
    g = cloud.group_values({"dep-alt": "c-2"}, CLOUD_CFG["group_tags"])
    assert g == {"deployment": "c-2", "env": "(untagged)"}


def test_cloud_build_counts_items_and_cap():
    def rec(arn, **t):
        return {"arn": arn, "region": "r1", "tags": t, "extra": {}}

    res = {
        a: rec(a, dep="c-1", Name="n", Owner="me", secret_name="s")
        for a in (
            "arn:aws:eks:r1:1:pod/c/p1",
            "arn:aws:eks:r1:1:pod/c/p2",
            "arn:aws:emr-serverless:r1:1:/applications/x",
            "arn:aws:lambda:r1:1:function:a",
            "arn:aws:lambda:r1:1:function:b",
            "arn:aws:lambda:r1:1:function:c",
        )
    }
    out = cloud.build(
        CLOUD_CFG,
        [{"resources": res, "vpcs": [], "clusters": [], "errors": []}],
        [{"name": "bkt", "created": "2020"}],
    )
    n = {(c["service"], c["type"]): c["n"] for c in out["counts"]}
    assert n[("eks", "pod")] == 2 and n[("lambda", "function")] == 3
    assert sum(c["n"] for c in out["counts"]) == 7  # every resource is counted
    types = {(i["service"], i["type"]) for i in out["items"]}
    assert ("eks", "pod") not in types and ("emr-serverless", "") not in types
    assert not any(i["service"] == "emr-serverless" for i in out["items"])
    assert out["capped"] == {"lambda:function": 1}
    fn = next(i for i in out["items"] if i["service"] == "lambda")
    assert fn["tags"] == {"Name": "n", "dep": "c-1"}  # Owner not kept, secret dropped
    assert fn["g"] == {"deployment": "c-1", "env": "(untagged)"}
    bkt = next(i for i in out["items"] if i["service"] == "s3")
    assert bkt["region"] == "global" and bkt["type"] == "bucket"


def test_cloud_wrapper_refuses_non_allowlisted_ops_before_any_client():
    sess = FakeSession({})
    aws = cloud.ReadOnlyAWS(sess)
    for svc, op in (
        ("lambda", "list_functions"),
        ("lambda", "get_function"),
        ("secretsmanager", "get_secret_value"),
        ("ssm", "get_parameters"),
        ("ecs", "describe_task_definition"),
        ("ec2", "terminate_instances"),
    ):
        with pytest.raises(cloud.NotAllowed):
            aws.call(svc, "us-east-1", op)
    assert sess.clients == [] and sess.log == []


def test_cloud_snapshot_merges_by_arn_and_only_calls_allowlisted_ops():
    sess = FakeSession(cloud_plan())
    snap = cloud.snapshot(sess, CLOUD_CFG, ["r1"], with_cost=False)
    assert {(svc, op) for svc, _, op in sess.log} <= cloud.ALLOWED
    assert snap["account"] == "123" and snap["errors"] == [] and snap["cost"] is None
    cl = [i for i in snap["items"] if i["type"] == "cluster"]
    assert len(cl) == 1  # tagged ARN + describe_cluster = one item
    assert cl[0]["extra"]["version"] == "1.31" and cl[0]["g"]["env"] == "prod"
    assert cl[0]["name"] == "Main"
    assert snap["clusters"][0]["vpc"] == "vpc-1" and snap["vpcs"][0]["id"] == "vpc-1"
    assert any(i["arn"] == "arn:aws:ec2:r1:123:vpc/vpc-1" for i in snap["items"])
    fn = next(i for i in snap["items"] if i["type"] == "function")
    assert fn["g"]["deployment"] == "c-2"  # second key of the group
    assert snap["count_only"] == ["eks:pod", "emr-serverless:*"]


def test_cloud_one_failing_region_is_recorded_and_others_kept():
    sess = FakeSession(cloud_plan(fail_region="bad"))
    snap = cloud.snapshot(sess, CLOUD_CFG, ["r1", "bad"], with_cost=False)
    errs = [e for e in snap["errors"] if e["region"] == "bad"]
    assert (
        errs
        and errs[0]["call"] == "get_resources"
        and "AccessDenied" in errs[0]["error"]
    )
    regions = {c["region"] for c in snap["counts"]}
    assert "r1" in regions
    assert any(i["arn"] == "arn:aws:lambda:r1:1:function:fn" for i in snap["items"])
    # the failing region's other calls still ran (its VPC is there)
    assert any(v["region"] == "bad" for v in snap["vpcs"])


def _ce_plan(tag_keys):
    def ce(region, kw):
        def period(s, e):
            return {"Start": s, "End": e}

        if kw["Granularity"] == "DAILY":
            return {
                "ResultsByTime": [
                    {
                        "TimePeriod": period("2026-12-01", "2026-12-02"),
                        "Total": {"UnblendedCost": {"Amount": "10.004"}},
                    }
                ]
            }
        g = kw["GroupBy"][0]
        keys = (
            tag_keys
            if g["Type"] == "TAG"
            else (["EC2", "S3"] if g["Key"] == "SERVICE" else ["us-east-2"])
        )
        return {
            "ResultsByTime": [
                {
                    "TimePeriod": period(s, e),
                    "Groups": [
                        {"Keys": [k], "Metrics": {"UnblendedCost": {"Amount": "1.005"}}}
                        for k in keys
                    ],
                }
                for s, e in (("2026-11-01", "2026-12-01"), ("2026-12-01", "2026-12-11"))
            ]
        }

    return {("ce", "get_cost_and_usage"): ce}


def test_cloud_cost_parsing_and_untagged_note():
    from datetime import date

    today = date(2026, 12, 11)
    sess = FakeSession(_ce_plan(["dep$c-1", "dep$"]))
    cost, errs = cloud.collect_cost(
        cloud.ReadOnlyAWS(sess), {"months": 1, "group_tag": "dep"}, today
    )
    assert errs == [] and len(sess.log) == 4  # service, region, tag, daily
    nov, dec = cost["months"]
    assert nov["month"] == "2026-11" and not nov["partial"] and dec["partial"]
    assert nov["total"] == 2.0 and nov["by_service"] == {"EC2": 1.0, "S3": 1.0}
    assert nov["by_region"] == {"us-east-2": 1.0}
    assert nov["by_group"] == {"c-1": 1.0, "(untagged)": 1.0}
    assert (
        cost["daily"] == [{"date": "2026-12-01", "total": 10.0}]
        and cost["note"] is None
    )
    sess = FakeSession(
        _ce_plan(["dep$"])
    )  # tag never activated: CE returns only the empty key
    cost, _ = cloud.collect_cost(
        cloud.ReadOnlyAWS(sess), {"months": 1, "group_tag": "dep"}, today
    )
    assert all(m["by_group"] is None for m in cost["months"])
    assert "not activated" in cost["note"]


def _cloud_level(tmp_path, cfg=CLOUD_CFG, ignore=True):
    """A real git repo whose root is an atlas level with a `cloud` config (snapshot dir git-ignored unless ignore=False)."""
    root = tmp_path / "cl"
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if ignore:
        (root / ".gitignore").write_text(".atlas/data/cloud_cache/\n")
    wj(
        root / ".atlas" / "scope.json",
        {"title": "CL", "config": {"cloud": {**cfg, "regions": ["r1"]}}},
    )
    wj(root / ".atlas" / "data" / "meta.json", {"headline": "x", "now": []})
    return root


def test_cloud_main_writes_snapshot_atomically_and_sso_hint(
    tmp_path, monkeypatch, capsys
):
    import types

    root = _cloud_level(tmp_path)
    fake = types.SimpleNamespace(
        Session=lambda profile_name=None: FakeSession(cloud_plan())
    )
    monkeypatch.setitem(sys.modules, "boto3", fake)
    assert cloud.main(["--root", str(root), "--no-cost"]) == 0
    out = root / ".atlas" / "data" / "cloud_cache" / "cloud.json"
    snap = json.loads(out.read_text())
    assert snap["version"] == 1 and snap["regions"] == ["r1"]
    assert [p.name for p in out.parent.iterdir()] == ["cloud.json"]  # no temp file left
    assert "r1:" in capsys.readouterr().out

    class UnauthorizedSSOTokenError(Exception):
        pass

    def boom(**kw):
        raise UnauthorizedSSOTokenError("token expired")

    plan = {**cloud_plan(), ("sts", "get_caller_identity"): lambda r, kw: boom()}
    fake.Session = lambda profile_name=None: FakeSession(plan)
    assert cloud.main(["--root", str(root), "--no-cost"]) == 2
    assert "aws sso login --profile" in capsys.readouterr().err


def test_http_cloud_serves_nearest_ancestor_snapshot_or_empty(tmp_path, restore_scopes):
    root = tmp_path / "hroot"
    repo = root / "repoA"
    (repo / ".git").mkdir(parents=True)
    wj(repo / "dashboard" / "atlas.config.json", {"title": "Repo A"})
    wj(repo / "dashboard" / "data" / "meta.json", {"headline": "A", "now": []})
    wj(
        repo / "dashboard" / "data" / "cloud_cache" / "cloud.json",
        {"version": 1, "account": "A"},
    )
    wj(repo / "pkg" / ".atlas" / "scope.json", {"title": "Pkg"})
    serve.init_scopes(root)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:

        def get(q):
            with urllib.request.urlopen(base + "/api/cloud" + q, timeout=10) as r:
                return r.status, json.loads(r.read())

        assert get("?scope=repoA/pkg") == (200, {"version": 1, "account": "A"})
        assert get("?scope=repoA")[1]["account"] == "A"
        assert get("") == (200, {})  # synthesized root: nothing at or above it
    finally:
        srv.shutdown()
        srv.server_close()


def test_check_flags_bad_cloud_config_and_warns_without_snapshot(
    tmp_path, restore_scopes, capsys
):
    root = _cloud_level(tmp_path)
    serve.init_scopes(root)
    assert serve.check_data("") == 0
    assert "cloud: configured but no snapshot" in capsys.readouterr().out
    bad = {
        **CLOUD_CFG,
        "regions": "us-east-2",
        "group_tags": [{"id": "a", "keys": []}, {"id": "a", "keys": []}],
        "count_only": ["EKS:pod", "eks:*", "eks"],
    }
    wj(root / ".atlas" / "scope.json", {"title": "CL", "config": {"cloud": bad}})
    serve.init_scopes(root)
    assert serve.check_data("") == 1
    out = capsys.readouterr().out
    assert "cloud: regions must be a list of strings" in out
    assert "cloud: group_tags: duplicate id a" in out
    assert "'EKS:pod' is not svc:type" in out and "'eks' is not svc:type" in out
    assert "'eks:*'" not in out


# ---- 11. cloud review fixes (security + correctness)
def test_every_real_level_git_ignores_its_cloud_snapshot(restore_scopes):
    found = serve.init_scopes(serve.REPO)
    for sid, sc in found.items():
        if sc.data_dir is None:
            continue
        for name in ("cloud.json", "cloud.json.tmp123"):
            p = sc.data_dir / "cloud_cache" / name
            r = subprocess.run(
                ["git", "check-ignore", "-q", "--no-index", str(p)], cwd=serve.REPO
            )
            assert r.returncode == 0, f"{sid or '(root)'}: {p} is not git-ignored"


def test_cloud_main_refuses_an_output_path_git_would_commit(
    tmp_path, monkeypatch, capsys
):
    import types

    root = _cloud_level(tmp_path, ignore=False)
    sess = FakeSession(cloud_plan())
    monkeypatch.setitem(
        sys.modules, "boto3", types.SimpleNamespace(Session=lambda **kw: sess)
    )
    assert cloud.main(["--root", str(root), "--no-cost"]) == 1
    assert "git does not ignore it" in capsys.readouterr().err
    assert not (root / ".atlas" / "data" / "cloud_cache").exists()
    assert sess.log == []  # refused before any AWS call


def test_cloud_main_keeps_previous_snapshot_when_every_region_failed(
    tmp_path, monkeypatch, capsys
):
    import types

    root = _cloud_level(tmp_path)
    out = wj(root / ".atlas" / "data" / "cloud_cache" / "cloud.json", {"old": 1})
    monkeypatch.setitem(
        sys.modules,
        "boto3",
        types.SimpleNamespace(Session=lambda **kw: FakeSession(cloud_plan("r1"))),
    )
    assert cloud.main(["--root", str(root), "--no-cost"]) == 1
    assert json.loads(out.read_text()) == {"old": 1}
    assert "failed in every region" in capsys.readouterr().err
    assert cloud.main(["--root", str(root), "--no-cost", "--force"]) == 0
    assert json.loads(out.read_text())["version"] == 1


def test_cloud_allowlist_is_service_operation_pairs():
    sess = FakeSession({})
    aws = cloud.ReadOnlyAWS(sess)
    for svc, op in (
        ("emr", "describe_cluster"),
        ("ecs", "list_clusters"),
        ("kafka", "list_clusters"),
        ("apigateway", "get_resources"),
        ("sagemaker", "describe_endpoint_config"),
    ):
        with pytest.raises(cloud.NotAllowed):
            aws.call(svc, "us-east-1", op)
        with pytest.raises(cloud.NotAllowed):
            next(aws.pages(svc, "us-east-1", op))
    with pytest.raises(cloud.NotAllowed):
        aws._client("secretsmanager", "us-east-1")
    assert sess.clients == [] and sess.log == []
    assert ("eks", "describe_cluster") in cloud.ALLOWED


def test_cloud_error_strings_redact_identity():
    e = RuntimeError(
        "User: arn:aws:sts::123456789012:assumed-role/AWSReservedSSO_Viewer_ab12/jane.doe@example.com "
        "is not authorized; also arn:aws:iam::123456789012:user/bob and mail jane@example.com"
    )
    msg = cloud.err_text(e)
    assert "jane" not in msg and "bob" not in msg and "123456789012" not in msg
    assert "assumed-role/<redacted>" in msg and msg.startswith("RuntimeError: ")
    plan = {
        **cloud_plan(),
        ("ec2", "describe_vpcs"): lambda r, kw: (_ for _ in ()).throw(e),
    }
    snap = cloud.snapshot(FakeSession(plan), CLOUD_CFG, ["r1"], with_cost=False)
    assert snap["errors"] and all("jane" not in x["error"] for x in snap["errors"])


def test_cloud_wider_secret_keys_and_clean_vpc_name():
    keys = ["api_key", "ApiKey", "db_pwd", "DB_PASS", "auth-header", "tls-cert", "Name"]
    assert list(cloud.clean_tags({k: "v" for k in keys})) == ["Name"]
    plan = {
        **cloud_plan(),
        ("ec2", "describe_vpcs"): lambda r, kw: {
            "Vpcs": [{"VpcId": "vpc-9", "Tags": [{"Key": "Name", "Value": "x" * 300}]}]
        },
    }
    snap = cloud.snapshot(FakeSession(plan), CLOUD_CFG, ["r1"], with_cost=False)
    assert snap["vpcs"][0]["name"] is None  # over 200 characters: dropped


def test_check_rejects_secret_like_cloud_keys_and_bad_numbers(
    tmp_path, restore_scopes, capsys
):
    root = _cloud_level(tmp_path)
    bad = {
        **CLOUD_CFG,
        "regions": ["r1"],
        "keep_tags": ["Name", "db_password", "api-key"],
        "cost": {"months": 0, "group_tag": "auth_token"},
        "max_items_per_type": -5,
    }
    wj(root / ".atlas" / "scope.json", {"title": "CL", "config": {"cloud": bad}})
    serve.init_scopes(root)
    assert serve.check_data("") == 1
    out = capsys.readouterr().out
    assert "keep_tags: 'db_password' looks secret-like" in out
    assert "keep_tags: 'api-key' looks secret-like" in out
    assert "cost.group_tag: 'auth_token' looks secret-like" in out
    assert "cost.months must be an integer from 1 to 36" in out
    assert "max_items_per_type must be a positive integer" in out
    assert "'Name'" not in out


def test_cloud_apigateway_stage_and_readable_names():
    p = cloud.parse_arn
    assert p("arn:aws:apigateway:r1::/restapis/abc/stages/Prod")[1::2] == (
        "stage",
        "abc/Prod",
    )
    assert p("arn:aws:apigateway:r1::/apis/xyz/stages/$default")[1] == "stage"
    assert p("arn:aws:apigateway:r1::/restapis/abc")[1] == "restapi"
    elb = "arn:aws:elasticloadbalancing:r1:1:loadbalancer/app/my-alb/50dc6c495c0c9188"
    assert p(elb)[1::2] == ("loadbalancer", "my-alb")
    tg = "arn:aws:elasticloadbalancing:r1:1:targetgroup/my-tg/73e2d6bc24d8a067"
    assert p(tg)[3] == "my-tg"
    lst = "arn:aws:elasticloadbalancing:r1:1:listener/app/my-alb/50dc6c495c0c9188/f2f7dc8efc522ab2"
    assert p(lst)[1::2] == ("listener", "my-alb")
    assert p("arn:aws:logs:r1:1:log-group:/aws/rds/db1/postgresql:*")[3] == (
        "/aws/rds/db1/postgresql"
    )
    assert p("arn:aws:ecs:r1:1:task-definition/web:12")[1::2] == (
        "task-definition",
        "web:12",
    )


def test_cloud_cap_is_shared_across_regions():
    def item(region, name):
        return {
            "arn": f"arn:aws:lambda:{region}:1:function:{name}",
            "region": region,
            "tags": {},
            "extra": {},
        }

    res = {}
    for region, names in (("eu-west-2", "ab"), ("us-west-2", "cd"), ("ap-1", "e")):
        for n in names:
            it = item(region, n)
            res[it["arn"]] = it
    cfg = {**CLOUD_CFG, "max_items_per_type": 3}
    out = cloud.build(
        cfg, [{"resources": res, "vpcs": [], "clusters": [], "errors": []}], []
    )
    kept = sorted(i["region"] for i in out["items"])
    assert kept == ["ap-1", "eu-west-2", "us-west-2"]  # every region keeps one
    assert out["capped"] == {"lambda:function": 2}
    assert out["capped_by_region"] == {
        "lambda:function": {"eu-west-2": 1, "us-west-2": 1}
    }


def test_cloud_cost_months_clamped_tag_failure_noted_and_secret_tag_skipped():
    from datetime import date

    today = date(2026, 12, 11)
    sess = FakeSession(_ce_plan(["dep$c-1"]))
    cost, _ = cloud.collect_cost(cloud.ReadOnlyAWS(sess), {"months": -3}, today)
    assert [m["month"] for m in cost["months"]] == [
        "2026-11",
        "2026-12",
    ]  # clamped to 1

    def fails_on_tag(region, kw):
        if kw.get("GroupBy", [{}])[0].get("Type") == "TAG":
            raise RuntimeError("AccessDenied")
        return _ce_plan(["x"])[("ce", "get_cost_and_usage")](region, kw)

    sess = FakeSession({("ce", "get_cost_and_usage"): fails_on_tag})
    cost, errs = cloud.collect_cost(
        cloud.ReadOnlyAWS(sess), {"months": 1, "group_tag": "dep"}, today
    )
    assert errs[0]["call"] == "get_cost_and_usage:tag" and "failed" in cost["note"]
    sess = FakeSession(_ce_plan(["dep$c-1"]))
    cost, _ = cloud.collect_cost(
        cloud.ReadOnlyAWS(sess), {"months": 1, "group_tag": "api_token"}, today
    )
    assert (
        len(sess.log) == 3 and "secret-like" in cost["note"]
    )  # the tag call was never made


def test_cloud_partition_comes_from_caller_identity():
    plan = {
        **cloud_plan(),
        ("sts", "get_caller_identity"): {
            "Account": "123",
            "Arn": "arn:aws-cn:sts::123:assumed-role/r/s",
        },
    }
    snap = cloud.snapshot(FakeSession(plan), CLOUD_CFG, ["r1"], with_cost=False)
    arns = {i["arn"] for i in snap["items"]}
    assert "arn:aws-cn:ec2:r1:123:vpc/vpc-1" in arns and "arn:aws-cn:s3:::bkt" in arns


def test_cloud_summary_lists_regions_outside_the_config():
    snap = {
        "regions": ["r1"],
        "counts": [
            {"region": "r1", "service": "s", "type": "t", "n": 2},
            {"region": "ca-central-1", "service": "s3", "type": "bucket", "n": 1},
        ],
        "vpcs": [],
        "clusters": [],
        "errors": [],
    }
    lines = cloud.summary_lines(snap)
    assert lines[0].startswith("r1: 2 ") and lines[1].startswith("ca-central-1: 1 ")


# ---- template review fixes
def test_scan_repo_skips_config_patterns(git_repo):
    got = {i["id"] for i in docs.scan_repo(git_repo, {}, [r"^docs/"])}
    assert "repo-docs-guide" not in got and "repo-readme" in got


def test_docs_import_runs_on_a_config_without_areas(git_repo, monkeypatch):
    dash = git_repo / "dashboard"
    wj(dash / "atlas.config.json", {"title": "Fresh"})  # the seed config has no `areas`
    (dash / "data").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(docs, "HERE", dash)
    monkeypatch.setattr(docs, "REPO", git_repo)
    monkeypatch.setattr(docs, "OUT", dash / "data" / "docs.json")
    monkeypatch.setattr(docs, "CHANGES", dash / "data" / "docs_changes.jsonl")
    monkeypatch.setattr(docs, "CACHE", dash / "data" / "docs_cache")
    assert docs.main(["--no-fetch"]) == 0
    items = json.loads((dash / "data" / "docs.json").read_text())["items"]
    assert items and {i["area"] for i in items} <= {"other"}


def test_http_local_caches_and_comment_log_are_not_static_files(http):
    assert http("/index.html")[0] == 200
    for path in (
        "/comments.jsonl",
        "/data/cloud_cache/cloud.json",
        "/data/docs_cache/n1.md",
        "/data/docs_changes.jsonl",
        "/data//cloud_cache/cloud.json",
        "/data/./cloud_cache/cloud.json",
        "/x/../data/cloud_cache/cloud.json",
        "/DATA/Cloud_Cache/cloud.json",
        "/comments.JSONL",
    ):
        assert http(path)[0] == 404, path


def test_head_gets_the_host_check(http):  # `http` sets up a level, so the server starts
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        r = urllib.request.Request(
            base + "/index.html", headers={"Host": "evil.example"}, method="HEAD"
        )
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(r, timeout=10)
        assert e.value.code == 403
        r = urllib.request.Request(base + "/index.html", method="HEAD")
        with urllib.request.urlopen(r, timeout=10) as ok:
            assert ok.status == 200
    finally:
        srv.shutdown()
        srv.server_close()


# ---- flow: inside a function (flow.py, /api/flow)
FLOW_SRC = """
from pkg.helpers import clean
from . import sibling


class Detector:
    \"\"\"Picks a type.\"\"\"

    def __init__(self, hints=None):
        self.hints = hints or []

    def detect(self, name, values):
        \"\"\"Classify one column.\"\"\"
        low = clean(name)
        # 1. Hints win
        # (the user knows best)
        if name in self.hints:
            return "HINT"
        elif any(low.endswith(s) for s in ("_id", "_key")):
            return "ID"
        # 2. Look at the values
        for v in values:
            if not v:
                continue
            if self._num(v):
                break
        try:
            sibling.check(values)
        except ValueError:
            raise
        if len(values) > 3:
            low = low.upper()
        else:
            return "SHORT"
        return None

    def _num(self, v):
        def inner():
            return 1

        return str(v).isdigit()
"""


def test_flow_outline_draws_calls_between_functions():
    src = """
class A:
    def __init__(self):
        self.x = helper(1)

    def run(self):
        y = self.step()
        return B().go(y)

    def step(self):
        return helper(2)


class B:
    def go(self, y):
        def inner():
            return helper(3)

        return inner()


def helper(v):
    return v


def top():
    return A().run() + top()
"""
    calls = flow.outline_calls(src)
    assert ("A.run", "A.step") in calls and ("top", "A.__init__") in calls
    assert ("B.go.inner", "helper") in calls and (
        "top",
        "top",
    ) not in calls  # no self-calls
    g = flow.graph_outline(flow.outline(src), "m.py", calls)
    title = {n["id"]: n["title"] for n in g["nodes"]}
    assert (
        "ƒ inner" not in title.values()
    )  # a nested def is reached from its parent's flow
    pairs = {(title[e["from"]], title[e["to"]]) for e in g["edges"]}
    # each arrow joins boxes in the same box: a method calling a function outside its class starts at the class
    assert pairs == {
        ("ƒ run", "ƒ step"),
        ("class A", "ƒ helper"),
        ("class B", "ƒ helper"),  # B().go(y): B has no __init__, so no arrow to B
        ("ƒ top", "class A"),
    }
    assert all(e["kind"] == "call" for e in g["edges"])
    # a name the caller binds itself is not the module's function of that name
    shadow = "def inner():\n    pass\n\n\ndef outer(inner=None):\n    inner()\n\n\ndef other():\n    def inner():\n        pass\n\n    inner()\n"
    assert flow.outline_calls(shadow) == []
    # a very deep expression is walked without recursion
    deep = (
        "def g():\n    return 1\n\n\ndef f():\n    return "
        + "+".join(["g()"] * 1500)
        + "\n"
    )
    assert flow.outline_calls(deep) == [("f", "g")]


def test_flow_reads_checks_exits_and_comment_headings():
    d = flow.build(FLOW_SRC, fn="Detector.detect")
    f = d["fn"]
    assert f["name"] == "Detector.detect" and f["args"] == ["name", "values"]
    assert f["doc"] == "Classify one column." and f["outs"] == [
        "'HINT'",
        "'ID'",
        "'SHORT'",
        "None",
    ]
    body = f["body"]
    assert body[0]["k"] == "do" and body[0]["text"] == "sets low"
    gate = body[1]
    assert (
        gate["k"] == "if" and gate["note"] is None and len(gate["branches"]) == 2
    )  # elif is one block
    first, second = gate["branches"]
    assert first["note"] == {"title": "1. Hints win", "more": "(the user knows best)"}
    assert (
        first["exit"]["value"] == "'HINT'" and first["cond"] == "name in hints"
    )  # self. dropped
    assert second["cond"] == "low ends with one of ('_id', '_key')"
    loop = body[2]
    assert (
        loop["k"] == "loop"
        and loop["head"] == "for each v in values"
        and loop["note"]["title"] == "2. Look at the values"
    )
    assert loop["body"][0]["branches"][0]["exit"]["k"] == "continue"
    assert [h["type"] for h in body[3]["handlers"]] == ["ValueError"] and body[3][
        "handlers"
    ][0]["body"][0]["k"] == "raise"
    last_if = body[4]
    assert (
        last_if["else"]["exit"]["value"] == "'SHORT'"
        and last_if["branches"][0]["body"][0]["text"] == "sets low"
    )
    assert body[5]["k"] == "return" and body[5]["value"] == "None"
    assert f["checks"] == 5  # if, elif, if not v, if _num, if len


def test_flow_links_calls_to_same_file_and_repo_functions():
    seen = []

    def find(mod, level):
        seen.append((mod, level))
        return {
            ("pkg.helpers", 0): "pkg/helpers.py",
            ("sibling", 1): "pkg/sibling.py",
        }.get((mod, level))

    f = flow.build(FLOW_SRC, fn="Detector.detect", find_module=find)["fn"]
    assert f["body"][0]["calls"] == [
        {"name": "clean", "path": "pkg/helpers.py", "fn": "clean"}
    ]
    inner_if = f["body"][2]["body"][1]["branches"][0]
    assert inner_if["calls"] == [
        {"name": "_num", "fn": "Detector._num"}
    ]  # self._num -> this class
    assert f["body"][3]["body"][0]["calls"] == [
        {"name": "sibling.check", "path": "pkg/sibling.py", "fn": "check"}
    ]
    builtin = flow.build(FLOW_SRC, fn="Detector.detect")["fn"]["body"][4]["branches"][
        0
    ]["calls"]
    assert builtin == []  # len() is not a chip


def test_flow_picks_by_line_class_or_falls_back_to_the_outline():
    line = FLOW_SRC.splitlines().index("            return 1") + 1
    assert (
        flow.build(FLOW_SRC, line=line)["fn"]["name"] == "Detector._num.inner"
    )  # innermost
    assert flow.build(FLOW_SRC, fn="Detector")["fn"]["name"] == "Detector.__init__"
    d = flow.build(FLOW_SRC, fn="Detector.gone")
    assert d["fn"] is None and [o["name"] for o in d["outline"]] == [
        "Detector",
        "Detector.__init__",
        "Detector.detect",
        "Detector._num",
        "Detector._num.inner",
    ]
    nested = flow.build(FLOW_SRC, fn="Detector._num")["fn"]["body"][0]
    assert nested == {**nested, "k": "def", "qual": "Detector._num.inner"}


def test_module_finder_stays_in_the_repo(tmp_path):
    repo = tmp_path / "r"
    (repo / "proj" / "src" / "pkg").mkdir(parents=True)
    (repo / "proj" / "src" / "pkg" / "a.py").write_text("")
    (repo / "proj" / "src" / "pkg" / "b.py").write_text("")
    (tmp_path / "outside.py").write_text("")
    find = serve._module_finder(repo.resolve(), "proj/src/pkg/a.py")
    assert (
        find("pkg.b", 0) == "proj/src/pkg/b.py"
    )  # src layout: found from an ancestor folder
    assert find("b", 1) == "proj/src/pkg/b.py"
    assert find("outside", 0) is None and find("outside", 5) is None
    assert find("numpy", 0) is None


def test_http_flow_serves_python_only_inside_the_repo(http, tmp_path):
    pkg = tmp_path / "hroot" / "repoA" / "pkg"
    pkg.mkdir()
    (pkg / "m.py").write_text("def f(x):\n    if x:\n        return 1\n    return 2\n")
    (pkg / "bad.py").write_text("def (:\n")
    status, body, _ = http("/api/flow?scope=repoA&path=pkg/m.py&fn=f")
    d = json.loads(body)
    assert status == 200 and d["path"] == "pkg/m.py" and d["fn"]["outs"] == ["1", "2"]
    assert [n["kind"] for n in d["graph"]["nodes"]] == [
        "fstart",
        "fcheck",
        "fend",
        "fend",
    ]
    assert (
        json.loads(http("/api/flow?scope=repoA&path=pkg/m.py")[1])["graph"]["nodes"][0][
            "call"
        ]["fn"]
        == "f"
    )
    assert (
        json.loads(http("/api/flow?scope=repoA&path=pkg/m.py&line=3")[1])["fn"]["name"]
        == "f"
    )
    assert http("/api/flow?scope=repoA&path=pkg/bad.py")[0] == 422
    assert http("/api/flow?scope=repoA&path=docs/guide.md")[0] == 404
    assert http("/api/flow?scope=repoA&path=../outside.md")[0] == 404
    assert http("/api/flow?path=pkg/m.py")[0] == 404  # the synth root has no repo


TRICKY_SRC = """def f(a, b):
    for i in a:
        g(i)
        # TODO cleanup inside the loop
    result = 1
    if a:
        h()
        # end of a branch
    elif b:
        pass
    else:
        # fallback path
        y = 2
    yield result
    raise
"""


def test_flow_comment_must_sit_at_the_statements_indent():
    f = flow.build(TRICKY_SRC, fn="f")["fn"]
    loop, setter, gate = f["body"][0], f["body"][1], f["body"][2]
    assert (
        loop["k"] == "loop" and setter["note"] is None
    )  # the loop's closing comment is not `result = 1`'s heading
    assert [b["note"] for b in gate["branches"]] == [None, None]
    assert (
        gate["else"]["note"] is None
        and gate["else"]["body"][0]["note"]["title"] == "fallback path"
    )  # once only
    assert f["body"][3]["text"] == "yields result"
    assert f["body"][4]["value"] == "the same error again" and f["raises"] == [
        "the same error again"
    ]


def test_flow_line_numbers_survive_form_feeds():
    src = "def f(x):\n    \x0c\n    # heading\n    if x:\n        return 1\n    elif x > 2:\n        return 2\n    return 3\n"
    gate = flow.build(src, fn="f")["fn"]["body"][0]
    assert (
        len(gate["branches"]) == 2 and gate["branches"][0]["note"]["title"] == "heading"
    )


def test_flow_graph_of_a_file_lists_its_functions_under_their_classes():
    g = flow.graph_outline(flow.outline(FLOW_SRC), "pkg/d.py")
    assert [(n["kind"], n["title"], n["parent"]) for n in g["nodes"]] == [
        ("fsec", "class Detector", None),
        ("fcall", "ƒ __init__", "n0"),
        ("fcall", "ƒ detect", "n0"),
        ("fcall", "ƒ _num", "n0"),
    ]


def _arrows(src, fn="f"):
    g = flow.graph(flow.build(src, fn=fn)["fn"], "p.py")
    by = {n["id"]: n["title"] for n in g["nodes"]}
    return {(by[e["from"]], by[e["to"]]): e["label"] for e in g["edges"]}


def test_flow_graph_is_a_flowchart_checks_branch_and_paths_join():
    a = _arrows(
        "def f(x):\n    if x:\n        y = 1\n    elif x > 2:\n        return 2\n    z = 3\n"
    )
    assert a[("x?", "sets y")] == "yes" and a[("x?", "x > 2?")] == "no"
    assert a[("x > 2?", "returns 2")] == "yes" and a[("x > 2?", "sets z")] == "no"
    assert a[("sets y", "sets z")] == ""  # the yes-path joins where the code carries on
    assert ("returns 2", "sets z") not in a  # a return ends its path
    assert a[("sets z", "returns None")] == ""  # running off the end


def test_flow_graph_loops_arrow_back_and_break_leaves():
    a = _arrows(
        "def f(xs):\n    for x in xs:\n        if not x:\n            continue\n"
        "        if x > 9:\n            break\n        g(x)\n    return xs\n"
    )
    assert a[("for each x in xs", "not x?")] == "each"
    assert a[("not x?", "for each x in xs")] == "yes"  # continue: back to the head
    assert a[("calls g", "for each x in xs")] == "next item"
    assert a[("x > 9?", "returns xs")] == "yes"  # break: out of the loop
    assert a[("for each x in xs", "returns xs")] == "done"


def test_flow_graph_try_fails_into_handlers_and_recovers():
    a = _arrows(
        "def f():\n    try:\n        a()\n    except KeyError:\n        b()\n"
        "    except ValueError:\n        raise\n    c()\n"
    )
    assert a[("try", "if it fails with KeyError")] == "fails"
    assert a[("calls b", "calls c")] == "" and a[("calls a", "calls c")] == ""
    assert ("if it fails with ValueError", "calls c") not in a  # re-raising ends there


def test_flow_graph_headings_title_boxes_and_calls_open():
    g = flow.graph(flow.build(FLOW_SRC, fn="Detector.detect")["fn"], "pkg/d.py")
    top = [n for n in g["nodes"] if n["parent"] is None]
    assert top[0]["kind"] == "fstart" and top[0]["title"] == "detect(name, values)"
    hint = next(n for n in top if n["title"] == "1. Hints win")
    assert hint["kind"] == "fcheck" and hint["text"] == "name in hints?"
    one = next(n for n in g["nodes"] if n.get("call", {}).get("name") == "_num")
    assert one["call"] == {"path": "pkg/d.py", "fn": "Detector._num", "name": "_num"}
    assert all(
        n["parent"] is None for n in g["nodes"] if n["kind"] != "fcall"
    )  # one flat chart
    assert {"fstart", "fcheck", "floop", "ftry", "fend", "fraise"} <= {
        n["kind"] for n in top
    }


def test_flow_graph_edge_cases_from_review():
    fin = _arrows("def f():\n    try:\n        return g()\n    finally:\n        h()\n")
    assert fin[("try", "always, at the end")] == "on the way out"
    assert not any(b == "returns None" for _, b in fin)  # every path returned
    spin = _arrows("def f():\n    while True:\n        g()\n")
    assert not any(label == "done" for label in spin.values())
    nop = _arrows("def f(x):\n    if x:\n        pass\n    g()\n")
    assert nop == {("f(x)", "x?"): "", ("x?", "calls g"): "no", ("calls g", "done"): ""}


def test_http_repo_serves_code_the_drawer_colours_but_not_env_files(http, tmp_path):
    root = tmp_path / "hroot" / "repoA"
    (root / "q.sql").write_text("select 1\n")
    (root / "app.ts").write_text("const x = 1\n")
    (root / ".env").write_text("TOKEN=not-a-real-one\n")
    assert http("/repo/q.sql?scope=repoA")[0] == 200
    assert http("/repo/app.ts?scope=repoA")[0] == 200
    assert http("/repo/.env?scope=repoA")[0] == 404


_NOTED = (
    "def f(x):\n    y = g(x)  # one-liner\n    if y:\n        return 1\n    return 2\n"
)


def test_flow_tail_comments_are_not_titles_and_short_runs_show_their_code():
    g = flow.graph(flow.build(_NOTED, fn="f")["fn"], "p.py")
    step = next(n for n in g["nodes"] if n["kind"] == "fstep")
    assert step["title"] == "sets y" and step["text"] == "y = g(x)"


def test_flow_notes_apply_while_the_code_matches_and_say_stale_after():
    fn = flow.build(_NOTED, fn="f")["fn"]
    sk = flow.skeleton(_NOTED, "f")
    assert [b["key"] for b in sk["boxes"]] == [
        "+1 step",
        "+2 check",
        "+3 end",
        "+4 end",
    ]
    notes = {
        "f": {
            "sha": sk["sha"],
            "summary": "Says 1 or 2.",
            "boxes": {"+2 check": {"title": "Is y set?", "why": "Only then 1."}},
        }
    }
    g = flow.apply_notes(flow.graph(fn, "p.py"), fn, _NOTED, notes)
    check = next(n for n in g["nodes"] if n["kind"] == "fcheck")
    assert (
        g["notes"] == "ok" and check["title"] == "Is y set?" and check["said"] == "y?"
    )
    assert g["nodes"][0]["text"] == "Says 1 or 2."
    # moved down the file and indented: the same function, the same notes
    moved = "import os\n\nclass C:\n" + "".join(
        "    " + x + "\n" for x in _NOTED.splitlines()
    )
    fn2 = flow.build(moved, fn="C.f")["fn"]
    assert flow.fn_sha(moved, fn2) == sk["sha"]
    # the code changed: no notes are used, and the page is told
    changed = _NOTED.replace("return 2", "return 3")
    fn3 = flow.build(changed, fn="f")["fn"]
    g3 = flow.apply_notes(flow.graph(fn3, "p.py"), fn3, changed, notes)
    assert g3["notes"] == "stale" and not any(n.get("noted") for n in g3["nodes"])
    assert flow.apply_notes(flow.graph(fn, "p.py"), fn, _NOTED, None)["notes"] == "none"


def test_http_flow_reads_notes_from_the_data_folder_only(http, tmp_path):
    repo = tmp_path / "hroot" / "repoA"
    (repo / "pkg").mkdir(exist_ok=True)
    (repo / "pkg" / "n.py").write_text(_NOTED)
    sha = flow.skeleton(_NOTED, "f")["sha"]
    nd = repo / "dashboard" / "data" / "flow_notes" / "pkg"
    nd.mkdir(parents=True)
    (nd / "n.py.json").write_text(
        json.dumps({"f": {"sha": sha, "boxes": {"+3 end": {"title": "One"}}}})
    )
    g = json.loads(http("/api/flow?scope=repoA&path=pkg/n.py&fn=f")[1])["graph"]
    assert g["notes"] == "ok" and "One" in [n["title"] for n in g["nodes"]]


def test_flow_notes_report_flags_orphans_bad_keys_and_missing_sources(tmp_path):
    sk = flow.skeleton(_NOTED, "f")
    notes = {
        "f": {"sha": sk["sha"], "summary": "S", "boxes": {"+9 step": {"title": "x"}}},
        "gone": {"sha": "0", "summary": "S", "boxes": {}},
    }
    r = flow.notes_report(_NOTED, notes)
    assert r["ok"] == ["f"] and r["orphan"] == ["gone"]
    assert r["bad"] == ["f: no box '+9 step'"]
    assert flow.notes_report(None, notes)["orphan"] == ["f", "gone"]
    # the CLI: todo lists only what is missing or stale; check fails on the bad key
    (tmp_path / "m.py").write_text(_NOTED)
    nd = tmp_path / "notes"
    nd.mkdir()
    (nd / "m.py.json").write_text(json.dumps({"f": notes["f"]}))
    run = [sys.executable, str(Path(flow.__file__)), "todo", str(tmp_path), str(nd)]
    assert (
        json.loads(
            subprocess.run(run + ["m.py"], capture_output=True, text=True).stdout
        )
        == []
    )
    run[2] = "check"
    out = subprocess.run(run, capture_output=True, text=True)
    assert out.returncode == 1 and "BAD m.py: f: no box '+9 step'" in out.stdout


def test_http_pr_lists_changed_functions_and_draws_them_at_the_branch(http, tmp_path):
    repo = tmp_path / "hroot" / "repoA"
    shutil.rmtree(repo / ".git")

    def git(*a):
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *a],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (repo / "m.py").write_text(
        "def keep(x):\n    return x\n\n\ndef edit(x):\n    y = x + 1\n    return y\n\n\ndef gone():\n    pass\n"
    )
    git("add", "m.py")
    git("commit", "-qm", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-qb", "feat/x")
    (repo / "m.py").write_text(
        "def keep(x):\n    return x\n\n\ndef edit(x):\n    y = x + 2\n    return y\n\n\ndef fresh():\n    return keep(1)\n"
    )
    git("commit", "-qam", "pr")
    git("update-ref", "refs/remotes/origin/feat/x", "HEAD")
    git(
        "checkout", "-q", "main"
    )  # the working tree stays on main: the PR is read with git only
    wj(
        repo / "dashboard" / "data" / "branches.json",
        {"base": "origin/main", "items": [{"name": "feat/x", "pr": {"number": 7}}]},
    )
    d = json.loads(http("/api/pr?scope=repoA&branch=feat/x")[1])
    st = {f["name"]: f["status"] for f in d["files"][0]["functions"]}
    assert st == {"edit": "changed", "fresh": "new", "gone": "removed"}
    assert d["pr"]["number"] == 7 and d["files"][0]["changed"] == [[6, 6], [10, 11]]
    # a changed function: only the box on the changed line is marked; the code is the branch's
    g = json.loads(http("/api/flow?scope=repoA&path=m.py&fn=edit&ref=feat/x")[1])
    assert g["ref"] == "feat/x" and g["graph"]["changed"] == [[6, 6]]
    marked = [n["title"] for n in g["graph"]["nodes"] if n.get("delta")]
    assert marked == ["sets y"]
    # a new function is new throughout; main has no such function
    g = json.loads(http("/api/flow?scope=repoA&path=m.py&fn=fresh&ref=feat/x")[1])
    assert {n.get("delta") for n in g["graph"]["nodes"]} == {"new"}
    assert json.loads(http("/api/flow?scope=repoA&path=m.py&fn=fresh")[1])["fn"] is None
    assert "x + 2" in http("/repo/m.py?scope=repoA&ref=feat/x")[1]
    # the whole file at the branch: the functions it adds or changes are marked, the rest are not
    g = json.loads(http("/api/flow?scope=repoA&path=m.py&ref=feat/x")[1])
    st = {n["title"]: n.get("delta") for n in g["graph"]["nodes"]}
    assert st == {"ƒ keep": None, "ƒ edit": "changed", "ƒ fresh": "new"}
    title = {n["id"]: n["title"] for n in g["graph"]["nodes"]}
    assert [
        (title[e["from"]], title[e["to"]], e["kind"]) for e in g["graph"]["edges"]
    ] == [("ƒ fresh", "ƒ keep", "call")]
    # only branches in the snapshot, only viewable files, nothing outside the repo
    for bad in (
        "/api/pr?scope=repoA&branch=main~1",
        "/api/pr?scope=repoA&branch=--output=x",
        "/api/flow?scope=repoA&path=m.py&fn=edit&ref=HEAD",
        "/api/flow?scope=repoA&path=../m.py&fn=edit&ref=feat/x",
        "/repo/m.py?scope=repoA&ref=origin/main",
        "/repo/.env?scope=repoA&ref=feat/x",
    ):
        assert http(bad)[0] == 404, bad


def test_pr_functions_handle_renames_decorators_moves_bad_bytes_and_parse_errors(
    tmp_path,
):
    repo = tmp_path / "r"
    repo.mkdir()

    def git(*a):
        return subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *a],
            cwd=repo,
            check=True,
            capture_output=True,
        ).stdout.decode()

    def w(name, text):
        (repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    body = "".join(
        f"\n\ndef f{i}(x):\n    y = x + {i}\n    return y\n" for i in range(6)
    )
    w("ren.py", body)
    w("dec.py", "import functools\n\n\n@functools.cache\ndef g(x):\n    return x\n")
    w("mv.py", "def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    w("syn.py", "def ok():\n    return 1\n")
    w("lat.py", "def k():\n    return 1\n")
    w("adj.py", "def a():\n    return 1\ndef c():\n    return 3\n")
    w("sig.py", "def s(x):\n    return x\n")
    prop = "class D:\n    @property\n    def y(self):\n        return 1\n"
    w("prop.py", prop)
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD").strip()
    git("mv", "ren.py", "ren2.py")
    w("ren2.py", body.replace("x + 3", "x + 30"))  # moved and one small edit
    w(
        "dec.py",
        "import functools\n\n\n@functools.lru_cache(maxsize=None)\ndef g(x):\n    return x\n",
    )
    w(
        "mv.py", "def b():\n    return 2\n\n\ndef a():\n    return 1\n"
    )  # swapped, no edits
    w("syn.py", "def ok():\n    return 1\n\n\ndef broken(:\n")
    w("lat.py", b"def k():\n    # caf\xe9\n    return 1\n")
    w("adj.py", "def a():\n    return 1\n")  # c removed right after a
    w("sig.py", "def s(x, y=2):\n    return x\n")
    w("prop.py", prop + "\n    @y.setter\n    def y(self, v):\n        pass\n")
    git("add", "-A")
    git("commit", "-qm", "pr")
    head = git("rev-parse", "HEAD").strip()
    files = {f["path"]: f for f in serve.pr_functions(repo, base, head)["files"]}
    st = {
        p: [(x["name"], x["status"]) for x in f["functions"]] for p, f in files.items()
    }
    assert files["ren2.py"]["old"] == "ren.py" and st["ren2.py"] == [("f3", "changed")]
    assert st["dec.py"] == [("g", "changed")]  # a decorator-only change counts
    assert st["mv.py"] == []  # moved, not changed
    assert (
        "parse" in files["syn.py"]["error"] and st["syn.py"] == []
    )  # no fake removals
    assert st["lat.py"] == [("k", "changed")]  # a latin-1 byte does not break the PR
    assert st["adj.py"] == [("c", "removed")]  # the deletion after a does not flag a
    assert st["sig.py"] == [("s", "changed")]
    assert st["prop.py"] == [("D.y", "new")]  # a setter beside an existing getter
    # the flowchart: a signature change marks the function's own box
    src = (repo / "sig.py").read_text()
    out = flow.build(src, "s")
    g = serve.mark_changes(
        flow.graph(out["fn"], "sig.py"),
        out["fn"],
        1,
        files["sig.py"]["changed"],
        "changed",
    )
    assert [n["kind"] for n in g["nodes"] if n.get("delta")] == ["fstart"]


def test_pr_deletions_show_on_a_box_and_a_new_setter_is_new():
    def marked(src, fn, ranges, status="changed"):
        out = flow.build(src, fn)
        f = out["fn"]
        start = next(o["start"] for o in out["outline"] if o["line"] == f["line"])
        g = serve.mark_changes(flow.graph(f, "x.py"), f, start, ranges, status)
        return [(n["kind"], n.get("line")) for n in g["nodes"] if n.get("delta")], g

    # `print(x)` deleted between lines 2 and 3: the next statement is marked, and the code panel keeps the point
    src = "def h(x):\n    y = x + 1\n    z = y * 2\n    return z\n"
    got, g = marked(src, "h", [[2.5, 2.5]])
    assert got == [("fstep", 2)] or got == [("fstep", 3)], got
    assert g["changed"] == [[2.5, 2.5]]
    # a deletion right after the last line: the function's own box says it changed
    got, _ = marked("def t(x):\n    return x\n", "t", [[2.5, 2.5]])
    assert got == [("fend", 2)]


# ---- mounted repos: a level whose atlas files live in the host repo and whose code is another checkout
def make_mount(
    tmp_path: Path, name: str = "other-repo", repo: str | None = None
) -> tuple[Path, Path]:
    """tmp/host (legacy level, from make_levels) with dashboard/mounts/<name>/ naming tmp/<repo> as its code."""
    host = make_levels(tmp_path / "host")
    other = tmp_path / (repo or name)
    (other / ".git").mkdir(parents=True)
    src = other / "svc" / "src" / "main" / "java" / "com" / "acme"
    src.mkdir(parents=True)
    (src / "Engine.java").write_text(
        "package com.acme;\n\npublic class Engine {\n  private final Rules rules;\n\n"
        "  public int run(int x) {\n    if (x > 0) {\n      return rules.apply(x);\n    }\n    return 0;\n  }\n}\n"
    )
    (src / "Rules.java").write_text(
        "package com.acme;\n\npublic class Rules {\n  public int apply(int x) {\n    return x + 1;\n  }\n}\n"
    )
    m = host / "dashboard" / "mounts" / name
    (m / "data").mkdir(parents=True)
    wj(
        m / "scope.json",
        {
            "title": "Other",
            "repo": repo or name,
            "areas": ["eng"],
            "config": {"areas": {"eng": {"paths": ["svc/"]}}},
        },
    )
    wj(m / "data" / "meta.json", {"updated": "2026-01-01", "headline": "other repo"})
    return host, other


def test_mount_is_a_child_level_of_its_host(tmp_path):
    host, other = make_mount(tmp_path)
    s = scp.discover(host)
    m = s["other-repo"]
    assert m.kind == "mount" and m.parent == "" and "other-repo" in s[""].children
    assert m.repo == other.resolve() and m.warnings == []
    # every atlas file of the mount is in the host repo; only the code is in the other one
    assert (
        m.data_dir == (host / "dashboard" / "mounts" / "other-repo" / "data").resolve()
    )
    assert m.comments == host / "dashboard" / "mounts" / "other-repo" / "comments.jsonl"
    assert scp.scope_areas(s, "other-repo") == ["eng"]
    cfg = scp.effective_config(s, "other-repo")
    assert list(cfg["areas"]) == ["eng"]


def test_mount_without_a_checkout_warns_and_has_no_repo(tmp_path):
    host, other = make_mount(tmp_path)
    shutil.rmtree(other)
    m = scp.discover(host)["other-repo"]
    assert m.repo is None and any("no checkout" in w for w in m.warnings)


def test_mount_repo_must_be_a_plain_directory_name(tmp_path):
    host, _ = make_mount(tmp_path)
    f = host / "dashboard" / "mounts" / "other-repo" / "scope.json"
    wj(f, {"repo": "../../etc"})
    m = scp.discover(host)["other-repo"]
    assert m.repo is None and any("directory name" in w for w in m.warnings)


def test_mount_repo_env_override(tmp_path, monkeypatch):
    host, other = make_mount(tmp_path)
    elsewhere = tmp_path / "x" / "clone"
    (elsewhere / ".git").mkdir(parents=True)
    monkeypatch.setenv("ATLAS_OTHER_REPO_REPO", str(elsewhere))
    assert scp.discover(host)["other-repo"].repo == elsewhere.resolve()


def test_mount_reads_code_and_writes_nothing_into_the_mounted_repo(
    tmp_path, restore_scopes
):
    host, other = make_mount(tmp_path)
    before = sorted(str(p.relative_to(other)) for p in other.rglob("*"))
    serve.init_scopes(host)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    rel = "svc/src/main/java/com/acme/Engine.java"
    try:
        with urllib.request.urlopen(
            f"{base}/repo/{rel}?scope=other-repo", timeout=10
        ) as r:
            assert "class Engine" in r.read().decode()
        with urllib.request.urlopen(
            f"{base}/api/flow?scope=other-repo&path={rel}&fn=Engine.run", timeout=10
        ) as r:
            d = json.load(r)
        assert d["fn"]["name"] == "Engine.run" and d["graph"]["nodes"]
        calls = [
            c
            for b in d["fn"]["body"]
            for br in b.get("branches") or []
            for c in (br.get("exit") or {}).get("calls", [])
        ]
        assert {
            "name": "rules.apply",
            "path": "svc/src/main/java/com/acme/Rules.java",
            "fn": "Rules.apply",
        } in calls
        with urllib.request.urlopen(
            f"{base}/api/flow?scope=other-repo&path={rel}", timeout=10
        ) as r:
            assert [n["title"] for n in json.load(r)["graph"]["nodes"]] == [
                "class Engine",
                "ƒ run",
            ]
        req = urllib.request.Request(
            f"{base}/api/comments?scope=other-repo",
            data=json.dumps({"anchor": "general", "text": "hi"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=10).read()
    finally:
        srv.shutdown()
        srv.server_close()
    assert (host / "dashboard" / "mounts" / "other-repo" / "comments.jsonl").is_file()
    assert sorted(str(p.relative_to(other)) for p in other.rglob("*")) == before


def test_comment_title_runs_to_the_end_of_its_sentence():
    # a long comment line that wraps mid-sentence: the title is the whole sentence, not the first line
    got = flow.heading(
        [
            "The vendor's client is sync and most of each request is blocked on the",
            "call. Invoked directly from this async handler it would pin the loop.",
        ]
    )
    assert got == {
        "title": "The vendor's client is sync and most of each request is blocked on the call.",
        "more": "Invoked directly from this async handler it would pin the loop.",
    }
    # a short first line is a heading of its own
    assert (
        flow.heading(["1. Hints win", "(the user knows best)"])["title"]
        == "1. Hints win"
    )


def test_flowchart_keeps_long_titles_whole():
    # the canvas clips a long title with CSS; the data (and the drawer) keep every word
    long = "this comment is far longer than any box is wide " * 3
    src = f"def f(x):\n    # {long.strip()}\n    y = x + 1\n    return y\n"
    g = flow.graph(flow.build(src, "f")["fn"], "m.py")
    assert any(n["title"] == long.strip() for n in g["nodes"])


def test_mounted_java_function_shows_its_notes(tmp_path, restore_scopes, capsys):
    # notes for a Java method on a mounted level: written from the brief the canvas's own build gives (the call box
    # keys depend on the calls it finds), kept in the host repo, shown on the flowchart, checked by --verify
    host, other = make_mount(tmp_path)
    serve.init_scopes(host)
    rel = "svc/src/main/java/com/acme/Engine.java"
    src = (other / rel).read_text()
    sk = flow.skeleton(src, "Engine.run", serve._fn_builder(other.resolve(), rel))
    boxes = {b["key"]: {"title": f"Box {i}"} for i, b in enumerate(sk["boxes"])}
    note = {
        "sha": sk["sha"],
        "summary": "Runs the rules on a positive x.",
        "boxes": boxes,
    }
    nf = (
        host
        / "dashboard"
        / "mounts"
        / "other-repo"
        / "data"
        / "flow_notes"
        / (rel + ".json")
    )
    nf.parent.mkdir(parents=True)
    wj(nf, {"Engine.run": note})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/flow?scope=other-repo&path={rel}&fn=Engine.run"
        with urllib.request.urlopen(url, timeout=10) as r:
            g = json.load(r)["graph"]
    finally:
        srv.shutdown()
        srv.server_close()
    assert g["notes"] == "ok"
    assert {n["title"] for n in g["nodes"]} >= {b["title"] for b in boxes.values()}
    assert serve.verify_sources("other-repo") == 0
    assert "flow notes: 1 functions current, 0 stale" in capsys.readouterr().out


def test_outline_names_java_constructors_and_overloads_plainly():
    assert flow._fn_label("Engine.Engine") == "new Engine"
    assert flow._fn_label("Engine.Engine~2") == "new Engine (2)"
    assert flow._fn_label("Engine.Ctx.run~3") == "run (3)"
    assert (
        flow._fn_label("load") == "load" and flow._fn_label("C.__init__") == "__init__"
    )


# ---- review fixes: caches through /repo/, docs importer edge cases, mounts and the Java caches
def test_http_repo_paths_never_serve_caches_or_atlas_logs(http, tmp_path):
    repo = tmp_path / "hroot" / "repoA"
    (repo / "dashboard" / "comments.jsonl").write_text('{"x": 1}\n')
    (repo / "dashboard" / "data" / "cloud_cache").mkdir()
    (repo / "dashboard" / "data" / "cloud_cache" / "cloud.json").write_text("{}")
    (repo / "docs" / "rows.jsonl").write_text('{"y": 2}\n')
    for path in (
        "/repo/dashboard/comments.jsonl",
        "/repo/dashboard/data/docs_cache/n1.md",
        "/repo/dashboard/data/cloud_cache/cloud.json",
        "/repo/dashboard//data/./docs_cache/n1.md",
        "/repo/DASHBOARD/Comments.JSONL",
    ):
        assert http(path + "?scope=repoA")[0] == 404, path
    # the repo's own .jsonl data, outside the atlas folders, is still viewable
    assert http("/repo/docs/rows.jsonl?scope=repoA")[0] == 200


def test_diff_registry_handles_an_untitled_item():
    old = [{"id": "a", "source": "repo"}]
    new = [
        {"id": "a", "title": "Now titled", "source": "repo"},
        {"id": "b", "source": "repo"},
    ]
    got = {c["id"]: c for c in docs.diff_registry(old, new, "2026-03-03")}
    assert got["a"]["change"] == "renamed" and got["b"]["title"] == "b"


def test_docs_cache_refuses_odd_ids_and_an_unignored_folder(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        docs.cache_file("../x")
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setattr(docs, "CACHE", repo / "dashboard" / "data" / "docs_cache")
    with pytest.raises(SystemExit):  # not git-ignored: private text could be committed
        docs.open_cache()
    assert not docs.CACHE.exists()
    (repo / ".gitignore").write_text("dashboard/data/docs_cache/\n")
    docs.open_cache()
    assert docs.CACHE.is_dir()


def test_mount_does_not_inherit_the_hosts_branches(tmp_path):
    host, _ = make_mount(tmp_path)
    f = host / "dashboard" / "mounts" / "other-repo" / "scope.json"
    wj(f, {"title": "Other", "repo": "other-repo", "areas": ["pkgA"]})
    wj(
        host / "dashboard" / "data" / "branches.json",
        {"items": [{"name": "feat/x", "areas": ["pkgA"], "files_changed": 1}]},
    )
    s = scp.discover(host)
    data, _ = scp.load_scope_data(s, "other-repo")
    assert "branches" not in data


def test_module_finder_on_a_branch_ignores_imports_above_the_repo(tmp_path):
    repo = tmp_path / "r"
    (repo / "pkg").mkdir(parents=True)
    find = serve._module_finder(
        repo.resolve(), "pkg/a.py", tree={"pkg/a.py", "pkg/b.py"}
    )
    assert find("b", 1) == "pkg/b.py"
    assert find("x", 5) is None  # climbs above the root: not found, no error


def test_java_index_is_listed_once_per_head(tmp_path, monkeypatch):
    calls = []

    def fake_git(repo, *args, **kw):
        calls.append(args[0])
        return "abc\n" if args[0] == "rev-parse" else "a/src/main/java/p/A.java\0"

    monkeypatch.setattr(serve, "_git", fake_git)
    serve._JAVA_INDEX.clear()
    assert serve._java_index(tmp_path) == {"p.A": "a/src/main/java/p/A.java"}
    serve._java_index(tmp_path)
    assert calls.count("ls-files") == 1 and calls.count("rev-parse") == 2


def test_atlas_private_paths():
    for rel in (
        "dashboard/comments.jsonl",
        ".atlas/data/docs_changes.jsonl",
        "dashboard/data/docs_cache/a.md",
        "pkg/.atlas/data/cloud_cache/cloud.json",
        "x/../dashboard/Comments.JSONL",
    ):
        assert serve._atlas_private(rel), rel
    for rel in ("logs/run.jsonl", "dashboard/data/meta.json", "docs/guide.md"):
        assert not serve._atlas_private(rel), rel
