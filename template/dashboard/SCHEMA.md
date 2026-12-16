# Atlas data schema

All content of the atlas lives in `dashboard/data/*.json`. The page is a generic renderer — to update the atlas,
edit these files (never the HTML). Every file is `{"updated": "YYYY-MM-DD", "items": [...]}` unless noted.
Every item has a unique `id` (kebab-case, unique within its file). Comments anchor to `"<file-type>:<id>"`,
e.g. `model:ranker-v2`, so **never rename an id** once published (add `"aliases"` if you must).

Common optional fields on every item:
- `refs`: list of `{ "label": str, "href": str }` — repo-relative paths (`reports/ranker/v2_retrain.md`),
  paths under `data_root` (atlas.config.json) prefixed `data:` (`data:models/ranker/v2/model.pt`), sibling-repo paths prefixed
  with their configured prefix (`train:docs/handoff.md`), commits `commit:<sha>`, or full `https://` URLs (W&B).
- `tags`: list of str.
- `date`: `YYYY-MM-DD` (best known; `YYYY-MM` allowed).
- `notes`: str (markdown-lite: `**bold**`, `` `code` ``, line breaks).

Status vocabulary (used everywhere, drives color):
`deployed` (in the default path) · `active` (being worked on now) · `held` (built, evaluated, not deployed) ·
`rollback` (previous deployed, kept for rollback) · `retired` (superseded, kept for history) ·
`stranded` (started, never finished/abandoned without a clean conclusion) · `abandoned` (stopped with a conclusion) ·
`planned` · `reference` (external/reference only) · `unknown`.

---

## meta.json  (object, not items)
```json
{ "updated": "2026-12-07", "commit": "6d7e0a2b", "headline": "str",
  "now": ["what is happening right now", "..."],
  "next": ["ordered next steps", "..."],
  "kpis": [ { "id": "ac3", "label": "AC3 top-1 accuracy", "value": "0.811", "target": "0.85",
              "status": "ok|warn|bad|info", "ref": "reports/acceptance.md" } ],
  "locations": [ { "id": "worktree", "label": "str", "path": "str", "notes": "str" } ],
  "milestones": [ { "id": "m3e", "title": "str", "status": "...", "date": "str", "summary": "str" } ] }
```

## architecture.json
```json
{ "updated": "...",
  "stages": [ { "id": "detection", "name": "Object detection", "order": 2, "required": true,
                "module": "src/app/stages/retrieve.py", "summary": "str",
                "inputs": ["..."], "outputs": ["..."],
                "engines": [ { "id": "yolo-v2", "name": "str", "role": "primary|fallback|optional|offline-only|api-only",
                               "model": "<models.json id>", "condition": "when it is used" } ],
                "fallbacks": ["ordered description of the fallback chain"],
                "failure": "what happens on failure (hard 4xx/5xx vs soft partial)",
                "config": ["APP_* env vars that change behavior"], "status": "deployed", "refs": [] } ],
  "flows": [ { "from": "stage-id", "to": "stage-id", "label": "what passes", "kind": "data|control|fallback|optional" } ],
  "modes": [ { "id": "api-sync", "name": "str", "command": "str", "when": "str", "notes": "str", "refs": [] } ],
  "engine_modes": [ { "id": "offline", "name": "str", "summary": "str", "routes": ["..."] } ],
  "components": [ { "id": "review-ui", "name": "str", "kind": "service|tool|library|infra|script",
                    "path": "str", "summary": "str", "status": "...", "refs": [] } ] }
```

## models.json
```json
{ "updated": "...", "items": [ { "id": "ranker-v2", "stage": "ranking", "name": "str", "version": "v2",
  "status": "deployed", "arch": "str", "path": "data:models/...", "sha256": "str|null",
  "trained_on": "str (dataset ids from data.json where possible)", "data_ids": ["..."],
  "metrics": [ { "name": "nDCG@10", "value": "0.612", "split": "test", "better": "lower|higher" } ],
  "card": "docs/model_cards/ranker_v2.md", "report": "reports/...", "wandb": "https://...|null",
  "replaced": "id|null", "replaced_by": "id|null", "date": "...", "notes": "...", "refs": [] } ] }
```

## performance.json
```json
{ "updated": "...",
  "acceptance": [ { "id": "ac3", "title": "str", "metric": "str", "value": "str", "target": "str",
                    "status": "pass|fail|info|pending", "history": [ { "date": "...", "value": 0.80, "note": "str" } ],
                    "refs": [] } ],
  "components": [ { "id": "reranker", "stage": "ranking", "name": "str",
                    "metrics": [ { "name": "str", "value": "str", "target": "str|null", "split": "str", "date": "..." } ],
                    "history": [ { "date": "...", "label": "model/version", "value": 0.0, "metric": "str" } ],
                    "refs": [] } ] }
```

## data.json
```json
{ "updated": "...",
  "items": [ { "id": "clicklogs-2025q4", "name": "str", "kind": "raw|images|crops|labels|gold|synth|split|external|model-input|registry",
               "location": "data:... | <sibling>:... | /abs/path | repo path", "machine_path": "/abs/path if known",
               "count": "str (e.g. '58,213 crops')", "format": "str", "version": "v1",
               "derived_from": ["data ids"], "transform": "how it was produced (script path)",
               "used_by": ["model ids / experiment ids"], "status": "active|retired|stranded|reference",
               "pii": true, "notes": "...", "refs": [] } ],
  "labeling": [ { "id": "review-v1", "title": "str", "date": "...", "status": "done|active|planned",
                  "sections": [ { "name": "str", "done": 557, "total": 557, "notes": "str" } ],
                  "outputs": ["data ids"], "refs": [] } ] }
```

## stories.json  (the "arms" — one per effort line)
```json
{ "updated": "...", "items": [ { "id": "ranking", "title": "Search ranking", "component": "ranking",
  "status": "active", "summary": "2-4 sentences: the arc", "now": "where we are", "next": "str",
  "steps": [ { "id": "rank-01", "date": "2025-08", "kind": "start|observation|experiment|decision|deploy|hold|abandon|pivot|milestone",
               "title": "str", "detail": "what was done / seen", "why": "why we decided this",
               "result": "numbers", "outcome": "adopted|held|abandoned|inconclusive|ongoing|n/a",
               "branch": "main|<sub-arm name>",  "parent": "step id it follows from (default: previous step)",
               "models": ["model ids"], "experiments": ["experiment ids"], "refs": [] } ] } ] }
```
`branch` lets a story fork: steps on a non-`main` branch render as a side lane (e.g. "v3 distillation").
`home` (e.g. `"map:overview/rank"`) is the Map box the arm lives inside on the Explore tab (its why / not-pursued badges).

## experiments.json
```json
{ "updated": "...", "items": [ { "id": "rank-v3-distill", "story": "ranking", "title": "str", "date": "...",
  "question": "hypothesis / question", "setup": "str", "result": "str with numbers",
  "metrics": [ { "name": "str", "value": "str" } ], "outcome": "adopted|held|abandoned|inconclusive|running",
  "wandb": "https://wandb.ai/...|null", "report": "path|null", "commit": "sha|null", "refs": [] } ] }
```

Lineage fields (the experiment tree, `#/experiments`): `parent` (id of the experiment it built on — the run it modified /
resumed / fine-tuned from, or the incumbent it tried to beat; null = a new line of work), `parent_basis`
(`stated` = named in the experiment's text or report · `inferred` = chosen from chronology · `root`), `change` (≤ 12 words: what
differs from the parent), `criterion` (the pre-registered success rule, if any), `parent_evidence` (the quote / file), optional
`branch` (else the branch of the story step that references it). Without a `parent`, `lineage.py` infers one (latest adopted
run on the same branch, else the fork point on main) and marks it `inferred`. `make atlas-check` rejects unknown parents and cycles.
New experiments go in `experiments_live.json` via `serve.py --exp-open` / `--exp-close` (see README).

## decisions.json
```json
{ "updated": "...", "items": [ { "id": "d7", "title": "str", "date": "...", "decision": "str",
  "why": "str", "consequences": "str", "status": "binding|superseded", "refs": [] } ] }
```

## loose_ends.json
```json
{ "updated": "...", "items": [ { "id": "str", "title": "str",
  "kind": "next|held|stranded|known-issue|tech-debt|question|security", "priority": "P0|P1|P2|P3",
  "area": "story/stage id", "detail": "str", "blocked_by": "str|null", "status": "open|done", "refs": [] } ] }
```

---

## map_*.json — the Map canvas (frames). Files are merged: `{"updated": "...", "frames": [...]}`
Modeled on a layered architecture board: **level 0** = the whole system on one page; **level 1** = one frame per area that
tells ONE story ("the life of one X", numbered steps); **level 2** = "opened up" drill-downs of the hardest parts.
Layout is automatic from lanes/cols/rows — never give pixel coordinates.

```json
{ "id": "rank-1", "level": 1, "area": "ranking", "order": 1,
  "title": "Ranking: one query, one ordered list",
  "story": "1–2 sentences under the title: what this frame shows and how to read it (follow the numbers 1..N).",
  "parent": "overview",                       // frame this one drills down from (level 2: its level-1 frame)
  "lanes": [ { "id": "call", "title": "THE CALL (seconds)", "nodes": [
      { "id": "emb", "type": "code|artifact|store|model|gate|person|external|ui",
        "title": "Embed both crops", "text": "≤ 12 words: what it does, with a real number",
        "col": 0, "row": 0,                    // col 0..8 left→right inside the lane; row 0..2 = sub-row in the lane
        "step": 3,                             // black numbered circle (order matters)
        "status": "live|shadow|held|planned|legacy|research|off",   // pill, only where status is the point
        "dashed": false,                       // written but not deployed / not merged / manual
        "bind": "model:ranker-v2",          // anchor in the other data files → live status, metric, comments
        "loose": ["RNK-3"],                    // loose-end codes (loose_ends*.json `code`) → red pills
        "opens": "rank-2",                      // frame id this box opens up into
        "code": "src/app/stages/rank.py:42",   // optional: repo path[:line] (or a list) for the </> link when `refs` has no repo path
        "fn": "Ranker.score",                   // optional: the Python function the box is about (ƒ opens its flow)
        "refs": [ { "label": "...", "href": "src/app/stages/rank.py" } ] } ] } ],
  "edges": [ { "from": "emb", "to": "cmp", "label": "what moves (2–4 words)", "style": "solid|dashed|fallback|fail" } ],
  "steps": [ { "n": 3, "node": "emb", "text": "Tour caption: one or two sentences, concrete." } ],
  "callouts": [ { "kind": "example|variations|returns|coverage|gaps|shared|note", "title": "For example: one synthetic query",
                  "lines": ["**Event:** …", "**Speed:** …"] } ],
  "refs": [] }
```
Node types (color/shape): **code** (blue box) a job/service/stage · **artifact** (yellow box) a file a step writes ·
**store** (yellow cylinder) data at rest · **model** (purple) · **gate** (orange diamond) a check/decision ·
**person** (orange rounded) someone who decides/acts · **external** (outlined) outside this repo · **ui** (teal) a screen.
Optional `from_port` / `to_port` on an edge name the box INSIDE the frame that the `from` / `to` box opens where the arrow
really starts / ends (e.g. `"to": "rank", "to_port": "q-embed"`). Explore then moves the arrow onto that inner box when the box
is opened; without a port it uses the opened frame's single entry / exit box if there is exactly one, else the frame border.
A box's **code link** (the `</>` button, opens the file in the viewer with a GitHub link) is resolved in this order:
its own `refs` that are repo paths → its `code` field → the `bind` target's refs/path (a model card, a story step) →
for area-level boxes, the first `paths` entry of the area (a directory opens as a file listing). `code` must name a path
that exists (never guess one); `serve.py --verify` checks every `code` path and prints the share of boxes with a code link.
**Inside the code.** A box whose code link is a `.py` file can show what its function does, read from the code on request
(`flow.py`, `GET /api/flow?path=&fn=&line=`; parsed with `ast`, never run): the function named by `fn` (`Class.method`), else
the one containing the link's line, else the file's functions. Two views of the same reading:
- **ƒ** (on the Map, in the drawer's code links) opens it in the drawer, top to bottom: numbered checks with their exits, the
  code's comments as headings, ƒ links into the functions it calls (Back walks the drill-down).
- In Explore the box opens in place into a **flowchart**: each check has a *yes* and a *no* arrow, branches join where the
  code carries on, a loop's body arrows back to its head, `return`/`raise` end a path, and a box that calls a repo function
  opens into that function's own flowchart.
- A box with no one function opens into the file's **outline**: its classes and functions, with a cyan arrow from each
  function to the functions of the same file it calls (`flow.py outline_calls`), laid out callers above callees. An arrow
  joins boxes in the same box: a method calling a function outside its class starts at the class. Open a function and each
  step that calls another function of the file gets a dashed cyan arrow to that function's box (from the step itself when
  the call is folded inside it); the function-level arrow it covers fades.

**Pull requests as flowcharts.** `#/explore?pr=<branch>` (the branch page's "review it on the canvas ⑂") is the whole canvas
in review mode. The PR's own box (in "Open pull requests") lists every Python file it changes, each opening into the
functions it adds, changes or removes. Canvas boxes whose code the PR changes are lit (gold, or green for new code): when
the box names a `fn`, only if that function (or, for a class, one of its methods) changed. Open boxes with changes inside
stay readable, unchanged steps inside a changed function and a lit box's arrow neighbours are half lit, the rest is dimmed
(◐ turns dimming off). A lit box opens at the branch: its outline marks the functions the PR touches and its flowchart the
steps (`delta`), and the drawer shows the branch's code with changed lines marked. ◂ ▸ or N / Shift+N step through the
changes. Read-only by construction: `GET /api/pr?branch=` and `/api/flow?…&ref=<branch>` read with `git diff`/`cat-file`/
`ls-tree` from the commit in `branches.json` (never a checkout), and only branches listed there are accepted.

`serve.py --verify` reports a `fn` missing from the box's code file.

**Plain-English notes.** A flowchart's boxes read in plain English when the function has notes in
`data/flow_notes/<repo path>.json` (written by Claude ahead of time, one file per source file):
`{"<Class.fn>": {"sha", "summary", "boxes": {"+20 check": {"title", "why"}}}}`. The key is the box's line offset from the
`def` line and its kind; `sha` is the function's own code. A note is used only while the code is the code it was written
for: after a change the boxes say what the code says and the start box says the notes are out of date (never wrong text).
How to write and check them (two passes, writer then an independent checker): `FLOW_NOTES.md`.
`python3 dashboard/flow.py todo <repo> <notes dir> FILE...` prints the brief (every box with its key, label and code) for
functions whose notes are missing or stale; `flow.py check` and `serve.py --verify` report broken files, notes for
functions that are gone, and unknown boxes. Rules for writing them (a second pass checks each file against the code):
1. Say only what the code, its comments or its docstring say. No guessed intent ("so that …" only when the code says so).
2. No "always", "never", "can't" unless the code enforces it; name the real criterion ("by name", not "by time").
3. Examples must be inputs the code can receive. 4. A title is a short phrase (checks as a question), under 70 characters;
   the `why` is one sentence and is left out when it would only repeat the title. 5. Write for someone who has not read
   the code: what happens and why it matters, not the syntax.

Edge labels say what moves. Dashed edge = by hand / planned / not connected yet; `fallback` = taken only on failure; `fail` = error path.
Callout kinds render as tinted panels below the lanes. Example callouts must use synthetic/golden data — never real customer values.

## loose_ends.json `code`
Every loose end has a short stable `code` (area prefix + number, e.g. `RNK-3`, `IDX-7`) used by map pills.
New loose ends found while writing a map go to `loose_ends_<area>.json` (same item schema, merged by the server).

## plans.json — the plan ahead, as revisions (old paths are never edited away)
```json
{ "updated": "...", "items": [ { "id": "rank-replace-v2", "node": "map:overview/rank", "title": "Replace ranker v2",
  "goal": "what done means",
  "revisions": [ { "id": "r1", "date": "2026-11-05", "status": "superseded|done|current", "outcome": "adopted|held|abandoned|planned",
                   "title": "str", "path": ["step", "step", "..."], "reason": "why it was replaced / why this",
                   "step": "<story>/<step id> (evidence; its result fills `reason` if omitted)", "decision": "<decisions.json id>",
                   "refs": [] } ] } ] }
```
Exactly one `current` revision per plan; a `superseded` one needs a reason (own `reason` or its step's result). When the plan
changes, **add** a revision and mark the old one `superseded` — never rewrite the old path.

## Explore projection (dashboard/tree.py → /api/tree)
Not a file: one nested graph built from all of the above. Containment: overview lanes → map boxes → the frame they `opens`
(first claim, breadth-first) → its lanes → boxes; stories inside `home`; spine steps (start / decision / pivot / deploy /
hold / milestone / abandon) in order, with experiments and observations nested in the spine step they led to; plans inside
`node`, revisions inside the plan; datasets, labeling efforts and models in a separate lineage group (`derived_from`,
`used_by`, `outputs`, `replaced_by`). Each box has a lifecycle `state` and a `lens` (`now` / `plan` / `history`).
`make atlas-check` enforces: every edge end exists, ≤ 12 boxes inside any open box (clutter budget), plan invariants.

## branches.json — generated by `importers/git_branches.py` (never hand-edited)
```json
{ "updated": "...", "base": "main", "base_sha": "abc1234",
  "items": [ { "name": "feat/x", "state": "active|idle|stale|merged", "author": "str", "last_commit": "YYYY-MM-DD",
               "age_days": 3, "ahead": 4, "behind": 12, "areas": ["<area id>"], "area_files": {"<area id>": 5},
               "tickets": ["ENG-123"], "pr": {"number": 1, "state": "OPEN|MERGED|CLOSED", "title": "str", "draft": false},
               "commits": [{"sha": "", "date": "", "subject": ""}], "files": [{"path": "", "add": 0, "del": 0}] } ],
  "overlaps": [ { "path": "src/a.py", "branches": ["feat/x", "feat/y"] } ],
  "recent":   [ { "sha": "", "date": "", "subject": "", "areas": [], "pr": 921, "tickets": [] } ] }
```
State: `merged` (PR merged or nothing ahead of base), `active` (last commit ≤ `active_days`), `stale` (> `stale_days`),
otherwise `idle`. `overlaps` = files touched by two or more active/idle branches (merge-conflict risk). `recent` = base
commits within `recent_days`.

## linear.json — generated by `importers/linear.py` (or the Linear connector, same shape)
```json
{ "updated": "...", "source": "linear-api|linear-mcp",
  "items": [ { "id": "ENG-123", "title": "str", "state": "In Progress", "state_type": "started|unstarted|backlog|completed|canceled|triage",
               "assignee": "str", "project": "str", "priority": 0, "labels": [], "created": "", "updated": "",
               "started": "", "completed": "", "cycle": "", "parent": "ENG-100", "branch": "str", "url": "https://linear.app/..." } ] }
```
Tickets join the rest of the atlas by id: branch names, commit subjects and PR titles that mention `ENG-123`, and any atlas
item whose JSON text mentions it. A ticket's area comes from, in order: its Linear project (`areas.<id>.linear_projects`),
its branches' areas, the atlas items that mention it, then title keywords (`areas.<id>.keywords`).

## atlas.config.json — `areas`, `branches`, `linear`
```json
{ "areas": { "<area id = story id = overview box id>": { "paths": ["dir/"], "linear_projects": ["Name"], "keywords": ["word"] } },
  "branches": { "remote": "origin", "base": "main", "exclude": ["^dependabot/"], "ticket_pattern": "\\b([A-Za-z]{2,5}-\\d{2,5})\\b",
                "ticket_prefixes": ["ENG"], "active_days": 14, "stale_days": 60, "recent_days": 30 },
  "linear": { "workspace": "<url slug>", "teams": ["ENG"], "days": 60 },
  "github_repo": "org/repo" }
```
A path belongs to the area with the longest matching `paths` prefix. The Work map, Branches and Tickets tabs group by area.

---

## Levels (scopes): one atlas per folder
Any folder can own an atlas level, like a `CLAUDE.md` per folder. One renderer serves every level; the page has a level picker.
A level is a folder with `.atlas/scope.json` and `.atlas/data/*.json` (the same schema as `dashboard/data/`). A folder with
`dashboard/atlas.config.json` plus `dashboard/data/` is also a level (the repo root of a project that predates levels).
If the root folder passed to `serve.py --root` has neither, an empty root level named after the folder is synthesized, so one
server can list every repo that has an atlas. A level's id is its POSIX path relative to the root (`""` for the root); its
parent is the nearest ancestor level. `serve.py --init-scope PATH --title T` writes the files for a new level.
Open a level with `?scope=<id>` on any URL (the page keeps it in the hash: `#/overview?scope=pkg`); `/repo-dir/<path>` lists a
folder of the level's repo for the viewer (no dot-entries).

**Git-ignore trap.** A folder's own `.gitignore` can swallow `.atlas/` (a `*.json` or `data/` rule). Add `!.atlas/`,
`!.atlas/data/`, `!.atlas/**` and then `.atlas/data/docs_cache/` and `.atlas/data/cloud_cache/` (the caches stay ignored;
`importers/cloud.py` refuses to write a snapshot git would not ignore). `--init-scope` warns when the
new `scope.json` is ignored; check with `git check-ignore -v <folder>/.atlas/scope.json`.

```json
// <folder>/.atlas/scope.json
{ "title": "payments", "summary": "one sentence", "areas": ["payments"], "data": "data",
  "config": { "linear": { "teams": ["PAY"] } } }
```
- `areas`: area ids (see `atlas.config.json`) this level covers. Omitted: the inherited areas whose `paths` fall under this folder.
- `data`: the data directory, relative to `.atlas/` (default `data`).
- `config`: a partial `atlas.config.json`, deep-merged over the parent's effective config (dicts merge, lists and scalars replace).

**Inheritance.** For each data file a level does not own, it inherits the nearest ancestor's items filtered to its areas, so a new
level is useful on day one without copying data. A file the level owns replaces the inherited one (the more specific level wins), except `docs`: a level that owns docs gets the
inherited docs plus its own (its own items win on an id clash).

| data | a child level inherits the parent's items where |
|---|---|
| `map_*` frames | `level >= 1` and the frame's `area` is in the child's areas |
| `stories_*` | the story `id` or `component` is a child area |
| `experiments*` | the experiment's `story` is a child story, plus each one's `parent` chain |
| `loose_ends*` | `area` is a child area |
| `plans` | `area` is a child area, or `node` ends in `/<child area>` |
| `decisions` | `area` is a child area, or a `tags` entry is |
| `models` | the model `path` falls under a child area's `paths` |
| `branches` | the branch touches a child area (`areas`) |
| `linear` | the ticket's resolved area (see linear.json) is a child area |
| `docs` | `area` is a child area, or `scope` is this level's id; a level's own `docs.json` is added to these (own wins on id) rather than replacing them |
| `meta.json`, `architecture.json`, `performance.json`, `data.json` | never inherited; each level writes its own `meta.json` (headline, `now`, `next`, `kpis`), or one is synthesized from `scope.json` |

Every inherited item carries `"_from": "<parent level id>"` (`""` for the root) and `"_from_title"`; the page shows a small
"from <parent>" marker. They are added at load time, **never write `_from` into a data file**.

**Mounted repos.** A level can show ANOTHER repo's code while every atlas file stays in this one: a folder
`dashboard/mounts/<name>/` (or `.atlas/mounts/<name>/` in an `.atlas` level) with a `scope.json` like the one above plus
`"repo": "<checkout dir name>"`, and its own `data/` and `comments.jsonl`. The checkout is found next to this repo (or any
of its parents; `ATLAS_<NAME>_REPO` overrides), the same way as `siblings`. The level's id is `<name>` (under the root;
`<host id>/<name>` elsewhere) and its parent is the host level; it lists its own `areas` (paths are in the mounted repo).
The server only reads the mounted repo: files, directory listings and `git` with `GIT_OPTIONAL_LOCKS=0` (no index
refresh). Nothing (comments, caches, notes, snapshots) is written there. Code boxes may point at `.java` files: the
flowcharts read them with `flow_java.py` (same shapes as `flow.py`; methods are `Class.method`, constructors
`Class.Class`, later overloads `Class.method~2`), and a call through a typed field, parameter or local opens the callee's
file, found from the `src/<set>/java/` layout. PR review mode reads Python only.

**Comments** are per level: `<folder>/.atlas/comments.jsonl` (the root level keeps `dashboard/comments.jsonl`). A synthesized
level has no comment store. `GET /api/scopes` returns the level tree; each level's summary reads only its own `scope.json` and
`meta.json` (headline, first three `now` and `next`, `kpis`, its own open loose ends), so a parent never loads a child's data.

## docs.json and docs_changes.jsonl — the Docs tab
Documents stay where people edit them (Notion, Google Docs, the repo). The atlas keeps a version-controlled **registry** of
links and metadata, plus a local cache of the text for inline reading.
```json
{ "updated": "...", "items": [ { "id": "design-doc-x", "title": "str", "source": "notion|gdoc|gsheet|gslides|repo|url",
  "url": "https://...", "path": "repo path (source=repo)", "area": "<area id>", "scope": "<level id, optional>",
  "kind": "index|design|runbook|standard|reference|customer-facing|performance|incident|plan|notes|research",
  "hub": "str", "owner": "name", "last_edited": "ISO-8601 timestamp", "last_edited_by": "name", "fetched": "ISO-8601 timestamp", "summary": "str" } ] }
```
- The importer fills only the root level's registry and cache (`dashboard/data/`); other levels keep a hand-written `docs.json`.
- `source: repo` items are found automatically (`importers/docs.py` scans markdown) and open in the repo doc viewer.
  Config `docs.skip` (list of path regexes) leaves generated files out; dot-dirs, `vendor/` and `node_modules/` are always skipped.
- Cached text lives in `dashboard/data/docs_cache/<id>.md` (git-ignored; access control stays with the source system) and is
  served at `/api/doc-cache/<id>`. A row shows "stale" when `last_edited` is newer than `fetched`.
- `docs_changes.jsonl` is an append-only change log, one line per detected change:
  `{"date", "id", "title", "last_edited", "by", "change": "new|edited|renamed|removed"}`. Only repo items are ever auto-removed.
- Curated items are never deleted by the importer; edit the registry by hand to correct a title, area or kind.

## atlas.config.json `cloud` and cloud_cache/cloud.json — the Cloud tab
```json
"cloud": { "provider": "aws", "profile": "<aws profile>", "label": "Account name (id)",
  "regions": ["us-east-1", "..."],
  "group_tags": [ { "id": "deployment", "label": "Deployment", "keys": ["first tag key", "fallback key"] } ],
  "keep_tags": ["Name"], "count_only": ["eks:pod", "emr-serverless:*"], "max_items_per_type": 5000,
  "cost": { "months": 6, "group_tag": "<tag key>" },
  "console": "https://{region}.console.aws.amazon.com/go/view?arn={arn}", "global_region": "us-east-1" }
```
- `group_tags`: each group's value is the first of its `keys` present on a resource, else `"(untagged)"`; ids are unique.
- `keep_tags`: the only tags recorded (plus the group keys). Keys matching
  `secret|token|passw|pwd|pass$|credential|private|api[-_]?key|auth|cert` (case-insensitive) and values over 200 characters are
  always dropped; `--check` rejects such keys in `keep_tags`, `group_tags` and `cost.group_tag`.
- `count_only`: `svc:type` or `svc:*`; those resources are counted but never listed (churn: pods, spot requests, snapshots, …).
- `max_items_per_type`: listed items per `svc:type`, shared fairly across regions (a small region keeps all of its items);
  the rest are counted and reported in `capped` and `capped_by_region`.
- `cost`: Cost Explorer `months` (1 to 36, plus month to date) and the tag to group cost by; omit `group_tag` to skip that call.
- `console`: an `https://` template for the console link (`{region}`, `{arn}` are URL-encoded); `global_region` is used for
  resources without a region (S3, IAM). The level config deep-merges like the rest; `--check` validates the shape.

`<level data dir>/cloud_cache/cloud.json` is written by `importers/cloud.py` (git-ignored, never hand-edited) and served at
`/api/cloud?scope=<id>` from the level or its nearest ancestor that has one (`{}` when none):
```json
{ "version": 1, "generated": "ISO", "provider": "aws", "label": "str", "account": "id", "regions": ["..."],
  "count_only": ["svc:type"], "group_tags": [ { "id": "deployment", "label": "Deployment" } ],
  "counts": [ { "region": "us-east-2", "service": "ec2", "type": "instance", "g": { "<group id>": "value" }, "n": 12 } ],
  "items": [ { "arn": "...", "name": "Name tag or last ARN segment", "service": "lambda", "type": "function", "region": "...",
               "g": { "<group id>": "value" }, "tags": { "kept": "tags" }, "extra": { "created": "ISO", "...": "describe fields" } } ],
  "vpcs": [ { "id", "arn", "region", "name", "cidr", "is_default", "state" } ],
  "clusters": [ { "name", "arn", "region", "version", "status", "vpc", "created" } ],
  "capped": { "svc:type": 123 }, "capped_by_region": { "svc:type": { "region": 100 } },
  "cost": { "currency": "USD", "group_tag": "str", "note": "str|null", "daily": [ { "date", "total" } ],
            "months": [ { "month": "2026-11", "partial": false, "total": 0.0, "by_service": {}, "by_region": {}, "by_group": {} } ] },
  "errors": [ { "region", "call", "error" } ] }
```
`counts` covers every resource (count-only and itemized); `items` only itemized types. `region` is `"global"` for resources
whose ARN has no region (IAM, S3 buckets whose region is unknown). API Gateway ARNs take the deepest collection as their type
(`/restapis/<id>/stages/<name>` is `apigateway:stage`). Error strings have assumed-role / user ARNs and emails redacted. A run
where `get_resources` failed in every region keeps the previous snapshot unless `--force` is given. `by_group` is `null` when the tag is not activated as a
cost allocation tag (the `note` says so); `cost` is `null` with `--no-cost`.

The drawer's back and forward buttons (and Alt+Left / Alt+Right) are a UI behavior with no data behind them.
