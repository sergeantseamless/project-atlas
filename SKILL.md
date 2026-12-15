---
name: project-atlas
description: Build (or update) a "Project Atlas" for a repo — one local, dark-mode page that is dashboard + mind map + layered architecture map + one nested zoomable graph (open boxes in place) + the branched tree of experiments, with stories of every effort (start → observation → decision → why → now), model/data inventory and lineage, plan revisions (old path vs new), loose ends, and comments the user leaves for Claude. Use when the user asks for a project dashboard, mind map, architecture map, experiment tracker/tree, "atlas", or to do "the same thing" for another repo.
---

# Project Atlas

Ships a working template (`template/`) and a scaffold script — do NOT rebuild the renderer. The work is the CONTENT,
taken from raw sources, and the proof that it is right. Read `references/method.md` once (why each ingredient exists).

## Non-negotiables
- Local only: binds 127.0.0.1, vendored libs, no CDN, nothing posted anywhere. Never push. Commit only when the user asks.
- Every number comes from a raw source and carries a ref. Never invent values. PII / customer data / secrets never enter
  the atlas (example callouts use synthetic data).
- Data and view stay separate: content in `dashboard/data/*.json`, repo specifics in `dashboard/atlas.config.json`.

## Workflow
**0 · Orient (no questions unless blocked).** Read the repo's CLAUDE.md / README / plans; find the data root(s), sibling
repos, how the code pins deployed models, and whether there is a labeling/review UI. Ask the user only for what the repo
cannot tell you (one AskUserQuestion, ≤ 2 questions).

**1 · Scaffold.**
```bash
python3 ~/.claude/skills/project-atlas/scripts/new_atlas.py <repo> --title "<Name> Atlas" --author <user> \
  [--data-root /abs/path] [--sibling prefix=dirname] [--port 8790]
python3 <repo>/dashboard/serve.py --check        # 0 errors on the empty seed
```
Then fill `atlas.config.json`: `live_models` = regex rules that read which model files the code loads (e.g.
`{"file": "src/pkg/config.py", "pattern": "default=\"data/(models/[^\"]+)\"", "atlas_prefix": "data:", "stem": "models/"}`);
`review_progress_url` if a review UI exposes progress JSON; `map.bands` / `map.area_order` after phase 3.

**2 · Study raw sources → data files.** Launch the study lanes in parallel (`references/agent-briefs.md` §1), one file each.
Meanwhile write `meta.json` yourself (headline, now, next, KPIs, locations, milestones). Merge, then `--check` to 0 errors.

**3 · Map.** Write `map_overview.json` yourself: the whole system on one page as 2–3 lanes at different speeds (e.g. one
request · days of labeling · weeks of training), numbered steps, boxes that `opens` area frames. Launch frame authors
(§2) for the area frames (+ a few level-2 drill-downs). Set `map.bands` in the config. Give each story a `home` (the
overview box it belongs to). Add `plans.json` from the plan history (old plan files vs current, superseded decisions,
pivot/hold steps) — revisions, never edits.

**4 · Experiments.** If experiments lack `parent`, run the lineage extraction (§3) and merge (keep stated vs inferred).
Tell the repo's CLAUDE.md: register every new experiment with `serve.py --exp-open` and close it with `--exp-close`.

**5 · Prove it (other than you or the user).**
- `make atlas-check` 0 errors 0 warnings (clutter budget included) · `make atlas-verify` 0 problems — plant one wrong status
  and one missing ref once to see it fire · `dashboard/tests/test_atlas.py` passes inside the repo's test suite.
- Browser (Playwright): every tab, 0 console errors; on Explore, 40 random open/close/lens actions with 0 arrows ending on
  hidden boxes and no open box over budget; phone viewport (390×844).
- Independent verifier agent (§4) on ≥ 50 claims; fix what it finds.
- Cold reader (§5) with `dashboard/reader_test.json` (6–10 questions, answers from raw sources). Fix cheap friction.

**6 · Serve + hand over.** `tmux new -d -s <repo>-atlas 'while true; do make atlas; sleep 2; done'`; it answers loopback
names only (DNS-rebinding guard), so do not put a proxy in front of it. Add a short
"Project Atlas" block to the repo's CLAUDE.md: `make atlas`, run `make atlas-inbox` at session start and answer comments
(`serve.py --reply/--resolve`), keep data current, register experiments. Report what was built, the proof results, and
what is open — briefly.

## Optional layers (add when the repo needs them)
- **Levels.** A big repo gets one atlas per folder: `serve.py --init-scope <folder> --title T [--areas a,b]` writes
  `<folder>/.atlas/scope.json` + `.atlas/data/`; the level inherits its parent's items for its areas and the page gets a
  level picker. `make atlas-scopes` lists them; `make atlas ATLAS_ROOT=~/repos` serves every repo's levels in one page.
- **Docs.** `make atlas-docs` registers the repo's markdown in `data/docs.json`; add Notion / Google links by hand (or with
  `NOTION_TOKEN` / `GOOGLE_OAUTH_TOKEN` set, their text is cached, git-ignored, for reading inline). Docs open in the
  drawer next to the item, with back/forward history; boxes and items get a `</>` link to their code.
- **Cloud.** A `cloud` block in `atlas.config.json` (profile, regions, group tags, count-only types; SCHEMA.md) and
  `make atlas-cloud` give a Cloud tab (graph, explore, cost dashboard) from a read-only snapshot. Use a read-only role;
  the snapshot is git-ignored and never enters the main data bundle.

## Updating an existing atlas (every later session)
`make atlas-inbox` → answer/resolve threads → apply the changes to the JSON → `make atlas-check` + `make atlas-verify`.
New code from the skill template: `new_atlas.py <repo> --title … --force` refreshes code, keeps data/config/comments.

## Files
`template/dashboard/` renderer (app.js, map.js, explore.js, flow.js, experiments.js, work.js, docs.js, cloud.js, style.css, index.html), server + projections
(serve.py, scopes.py, tree.py, lineage.py, flow.py: the flowchart inside a Python function, call arrows between a file's functions, its plain-English notes (FLOW_NOTES.md: a writer pass, then a separate checker pass) and a PR's changes), importers/, vendor/ (cytoscape, dagre, elkjs), SCHEMA.md, empty valid data/,
`template/dashboard/tests/test_atlas.py`.
`references/method.md` (why), `references/agent-briefs.md` (agent prompts), `PROMPT.md` (portable prompt, no skill needed).
