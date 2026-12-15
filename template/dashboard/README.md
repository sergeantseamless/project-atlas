# Project Atlas — dashboard + mind map + architecture map + experiment tree

```bash
make atlas            # http://127.0.0.1:8790   (stdlib python3 only; no venv, no network)
make atlas-check      # validate data/*.json: ids, cross-links, Explore projection + clutter budget, experiment lineage
make atlas-verify     # atlas claims vs the code + git: live models (atlas.config.json live_models), every ref exists
make atlas-inbox      # open comment threads (the user talks to Claude by commenting on any item)
```

Repo specifics live in **`atlas.config.json`**: title, author, `data_root` (data outside git; `data:` refs copy paths only),
`siblings` (`{"prefix": "dirname"}` — other repos referenced as `prefix:path`), `review_progress_url` (optional live
labeling progress), `local_only` (ref prefixes of git-ignored local files — skipped by `--verify` outside a git checkout), `live_models` (regex rules that read which model files the code loads → `--verify`), and the Map's
`bands` / `area_order`. Content lives in `data/*.json` (schema: `SCHEMA.md`); the page is a generic renderer — edit JSON, never HTML.

Tabs: Overview · **Work map** (by area: live · in flight · next · blocked/open · shipped) · **Branches** · **Tickets** (Linear) · **Docs** · **Cloud** · **Map** (layered frames: whole system → one frame per area "the life of one X" → opened-up drill-downs;
walk-throughs; click a box for its flows + arrows to the same thing elsewhere; click an arrow label for details) ·
**Explore** (one nested live graph: double-click a box to open it in place; rolled-up arrows; ⚠ ◷ ⚖ ✖ badges; lenses
plan ahead / not pursued; a box with Python code opens into its flowchart, with call arrows between the functions of a file;
`#/explore?pr=<branch>` reviews a PR on the whole canvas, its changes lit and the rest dimmed) · Pipeline · Mind map · Stories · Models · Data · Performance · **Experiments** (⑂ tree of
branched experiments per arm · ▦ effort + open loops + frontiers · ☰ table) · Decisions · Loose ends · Comments.

Register every experiment before it runs; close it when it ends:
```bash
python3 dashboard/serve.py --exp-open ID --story S --parent P --title T --question Q --criterion "rule" --change "what differs"
python3 dashboard/serve.py --exp-close ID --outcome adopted|held|abandoned|inconclusive --result "…" --metric name=value
```
Comments: `make atlas-inbox`, answer with `python3 dashboard/serve.py --reply <id> "…"`, resolve with `--resolve <id>`.
Privacy: binds 127.0.0.1; the doc viewer serves only text files inside this repo and its configured siblings.

Repo-specific notes go in `dashboard/LOCAL.md`: `new_atlas.py --force` refreshes every template file (this README included) and keeps `LOCAL.md`, `data/`, `atlas.config.json`, `comments.jsonl` and files the template does not have.

Branches and tickets: `make atlas-branches` (git fetch + `importers/git_branches.py`) and `make atlas-linear` (`importers/linear.py`, needs `LINEAR_API_KEY`). Both are grouped by `atlas.config.json` `areas` (`paths`, `linear_projects`, `keywords`).

## Levels
Any folder can own an atlas level: `<folder>/.atlas/scope.json` plus `.atlas/data/*.json` (same schema as `dashboard/data/`).
Make one with `python3 dashboard/serve.py --init-scope PATH --title T`; a level inherits its parent's items for its areas
(see SCHEMA.md). Serve a different tree with `--root DIR`; list levels with `make atlas-scopes`; open one with `?scope=<id>`.
Check that the folder's `.gitignore` does not swallow `.atlas/`.
A level can also show another checkout's code (Java too) while its files stay in this repo: `dashboard/mounts/<name>/`
with a `scope.json` naming the `repo` (SCHEMA.md, "Mounted repos"). The other checkout is only read, never written.

## Code flowcharts
`flow.py` reads a function with `ast` (never runs it) and Explore draws it in place; `/api/flow` serves it. Boxes read in
plain English when `data/flow_notes/` has notes for the function: write and check them as `FLOW_NOTES.md` says, and run
`python3 dashboard/flow.py check . dashboard/data/flow_notes` (also part of `make atlas-verify`) after code changes; a stale
note is never shown. PR review mode and its read-only git reads are described in SCHEMA.md ("Pull requests as flowcharts").

## Docs
The Docs tab is a registry of links (Notion, Google, repo markdown) in `data/docs.json`. `make atlas-docs` scans repo markdown
and, when `NOTION_TOKEN` / `GOOGLE_OAUTH_TOKEN` are set, caches Notion/Google text locally (git-ignored) for inline reading.
Click a doc to read it in the drawer; its back/forward buttons (Alt+Left / Alt+Right) walk the drawer history. The `</>` link
on a box or item opens the code it points to in the same drawer, and `#/docs!doc:<id>` is a shareable link to a doc.

## Cloud
The Cloud tab maps the cloud account (v1: AWS) from a snapshot: **Graph** (account → region → group tag → one box per
resource type, sized by count; VPCs and clusters inside their region), **Explore** (search and facet the itemized resources;
filters live in the URL) and **Dashboard** (counts, monthly cost by service / region / group tag, daily spend, snapshot errors).
`make atlas-cloud` runs `importers/cloud.py` with the profile, regions and tag keys from `atlas.config.json` `cloud` (SCHEMA.md).
It is read-only by construction: every AWS call goes through one wrapper with an allowlist of list/describe/get operations
(nothing that returns secret values, parameters or env vars), secret-like tag keys are dropped, and high-churn types are kept as
counts only. The snapshot lands in `data/cloud_cache/cloud.json` (git-ignored) and is served at `/api/cloud`, never in the
main data bundle. A refresh makes four Cost Explorer calls, about $0.04; `--no-cost` skips them. Needs `boto3` and a logged-in
profile (`aws sso login --profile <profile>`).
