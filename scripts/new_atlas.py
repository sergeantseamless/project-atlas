#!/usr/bin/env python3
"""Scaffold a Project Atlas into a repo: dashboard/ (renderer, server, projections, vendored libs, empty valid data,
dashboard/tests/test_atlas.py), Makefile targets, .gitignore lines for the local caches. Stdlib only.

    python3 new_atlas.py /path/to/repo --title "Foo Atlas" [--author me] [--data-root /abs/data] [--port 8790]
                         [--sibling prefix=dirname ...] [--force]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "template"

MAKE = """
# ---- Project Atlas (dashboard/README.md)
ATLAS_PORT ?= {port}
ATLAS_ROOT ?=
ATLAS_ROOT_FLAG = $(if $(ATLAS_ROOT),--root $(ATLAS_ROOT))
.PHONY: atlas atlas-check atlas-verify atlas-inbox atlas-branches atlas-linear atlas-scopes atlas-docs atlas-cloud
atlas:  ## serve the atlas (all levels under ATLAS_ROOT, default this repo) on http://127.0.0.1:$(ATLAS_PORT)
\tpython3 dashboard/serve.py --port $(ATLAS_PORT) $(ATLAS_ROOT_FLAG)

atlas-check:  ## validate dashboard/data/*.json (ids, cross-links, projection + clutter budget, experiment lineage)
\tpython3 dashboard/serve.py --check

atlas-verify:  ## atlas claims vs the code + git (live models, every ref exists)
\tpython3 dashboard/serve.py --verify

atlas-inbox:  ## print open atlas comment threads
\tpython3 dashboard/serve.py --inbox

atlas-branches:  ## snapshot remote branches vs the base branch (git fetch first) -> data/branches.json
\tpython3 dashboard/importers/git_branches.py --fetch

atlas-linear:  ## snapshot Linear tickets (needs LINEAR_API_KEY in the environment) -> data/linear.json
\tpython3 dashboard/importers/linear.py
""" + """{levels}"""

MAKE_ROOT = """
ATLAS_ROOT ?=
ATLAS_ROOT_FLAG = $(if $(ATLAS_ROOT),--root $(ATLAS_ROOT))
"""

# Added with levels / Docs / Cloud; appended on --force to a Makefile that predates them.
MAKE_LEVELS = """
atlas-scopes:  ## list the atlas levels under ATLAS_ROOT
\tpython3 dashboard/serve.py --list-scopes $(ATLAS_ROOT_FLAG)

atlas-docs:  ## refresh data/docs.json (repo docs; Notion/Google when NOTION_TOKEN / GOOGLE_OAUTH_TOKEN are set)
\tpython3 dashboard/importers/docs.py

atlas-cloud:  ## snapshot the cloud account, read-only (atlas.config.json cloud) -> data/cloud_cache/cloud.json
\tpython3 dashboard/importers/cloud.py $(ATLAS_ROOT_FLAG)
"""

# Local caches (Notion/Google text, the cloud snapshot) must never be committed; the cloud importer checks.
GITIGNORE = [
    "dashboard/data/docs_cache/",
    "**/.atlas/data/docs_cache/",
    "dashboard/data/cloud_cache/",
    "**/.atlas/data/cloud_cache/",
    "dashboard/mounts/*/data/docs_cache/",
    "dashboard/mounts/*/data/cloud_cache/",
    "**/.atlas/mounts/*/data/docs_cache/",
    "**/.atlas/mounts/*/data/cloud_cache/",
]


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("repo", type=Path)
    ap.add_argument("--title", required=True)
    ap.add_argument("--author", default="me")
    ap.add_argument("--data-root", default="")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument(
        "--sibling",
        action="append",
        default=[],
        help="prefix=dirname of a related repo next to this one",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="overwrite the CODE files of an existing dashboard/ (data is kept)",
    )
    a = ap.parse_args()
    repo = a.repo.resolve()
    if not (repo / ".git").exists():
        print(f"{repo} is not a git repo root")
        return 1
    dst = repo / "dashboard"
    if dst.exists() and not a.force:
        print(
            f"{dst} exists — use --force to refresh the code (data/, comments.jsonl and atlas.config.json are kept)"
        )
        return 1
    keep = (
        {"data", "comments.jsonl", "atlas.config.json", "reader_test.json", "LOCAL.md"}
        if dst.exists()
        else set()
    )
    for src in (TEMPLATE / "dashboard").iterdir():
        if src.name in keep or src.name == "__pycache__":
            continue
        target = dst / src.name
        if src.is_dir():
            shutil.copytree(
                src,
                target,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        else:
            dst.mkdir(exist_ok=True)
            shutil.copy2(src, target)
    if "atlas.config.json" not in keep:
        cfg = json.loads((TEMPLATE / "dashboard" / "atlas.config.json").read_text())
        cfg.update(
            title=a.title,
            author=a.author,
            data_root=a.data_root,
            siblings=dict(s.split("=", 1) for s in a.sibling),
        )
        (dst / "atlas.config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    full = MAKE.format(port=a.port, levels=MAKE_LEVELS)
    mk = repo / "Makefile"
    if mk.exists() and "atlas-check" not in mk.read_text():
        mk.write_text(mk.read_text().rstrip("\n") + "\n" + full)
        made = "appended to Makefile"
    elif not mk.exists():
        mk.write_text(full.lstrip("\n"))
        made = "created Makefile"
    elif "atlas-cloud" not in mk.read_text():
        text = mk.read_text()
        root = "" if "ATLAS_ROOT_FLAG" in text else MAKE_ROOT
        old_recipe = "\tpython3 dashboard/serve.py --port $(ATLAS_PORT)\n"  # the pre-levels template's atlas target
        text = text.replace(old_recipe, old_recipe[:-1] + " $(ATLAS_ROOT_FLAG)\n", 1)
        mk.write_text(text.rstrip("\n") + "\n" + root + MAKE_LEVELS)
        made = "added atlas-scopes/-docs/-cloud (and ATLAS_ROOT) to Makefile"
    else:
        made = "Makefile already has atlas targets"
    gi = repo / ".gitignore"
    have = gi.read_text().splitlines() if gi.exists() else []
    missing = [line for line in GITIGNORE if line not in have]
    if missing:
        body = "\n".join(have).rstrip("\n")
        gi.write_text(
            (body + "\n\n" if body else "")
            + (
                ""
                if "# Project Atlas local caches" in have
                else "# Project Atlas local caches\n"
            )
            + "\n".join(missing)
            + "\n"
        )
    # The suite moved to dashboard/tests/; two non-package test_atlas.py files break pytest collection.
    old_tests = repo / "tests" / "test_atlas.py"
    if old_tests.exists() and "project atlas" in old_tests.read_text().lower()[:400]:
        old_tests.unlink()
        if not any(old_tests.parent.iterdir()):
            old_tests.parent.rmdir()
        print(f"moved the atlas tests: {old_tests} -> dashboard/tests/test_atlas.py")
    print(f"atlas scaffolded in {dst} ({made}).")
    print(
        f"next: python3 {dst}/serve.py --check  →  python3 {dst}/serve.py --port {a.port}  →  http://127.0.0.1:{a.port}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
