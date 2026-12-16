# The method behind a Project Atlas

## What a top professional does here (that people rarely ask for)
1. **Model once, project many views.** One typed, nested graph of the project (containment + typed links) is the source;
   the Map, Explore, mind map, lineage and experiment tree are projections of it. Never hand-draw a second copy of a fact —
   bind boxes to entities (`bind`), attach stories by `home`, plans by `node`. (C4 levels; Structurizr's "model once".)
2. **A clutter budget is a rule, not a hope.** ≤ 12 boxes inside any open box (enforced by `--check`); bigger groups are
   split (e.g. models by family). Cross-component links show only for the selected box. **Lenses** add layers on demand:
   Now (default) · Plan ahead · Not pursued. Shneiderman: overview first, zoom and filter, details on demand.
3. **Time is a dimension.** Every box has a lifecycle state (idea → planned → in PR → live → held → retired / abandoned).
   A plan change is an appended **revision** (old path kept, `superseded` + reason + decision + source), never an edit.
   Experiments are a **lineage DAG** (`parent`, `change`, `criterion`), not a list — the tree is what lets a team that runs
   many experiments (coding agents!) keep track. Open loops = running · inconclusive with nothing built on it · held with
   nothing built on it.
4. **Anti-rot.** Living docs die of staleness. Every claim carries a source; `--verify` re-derives what it can from the
   repo (which model files the code actually loads vs what the atlas calls deployed; every referenced file / commit
   exists) and is mutation-tested. Experiments are registered BEFORE they run (`--exp-open`), so the tree is current.
5. **Questions first.** Write the 6–10 questions a newcomer must answer in < 30 s, with answers taken from raw sources,
   and test the page against them with a cold reader.

## The rawest material (start here, not from summaries)
- the **code**: config defaults (what is live), the orchestrator's stage order, adapters' fallback chains, run commands;
- **git**: commits per module, branches/worktrees (in flight), and the **history of plan files** (an old plan next to
  its replacement is a plan revision); review/critic iteration files hold rejected options with reasons;
- **data roots**: model files (+ sha256), metric files next to runs, manifests, review/label event logs;
- **experiment trackers** (W&B/MLflow) run configs + summaries; **reports/** with the numbers.
Docs/handoffs written by agents are secondary: use them to find raw sources, then cite the raw source.

## Methods and tools
- ELK (elkjs, layered, `hierarchyHandling: INCLUDE_CHILDREN`, ROOT coords) for nested boxes + routed, labelled arrows.
- Edge roll-up: an edge attaches to the nearest visible ancestor of each end; aggregate by (from, to) with a count; skip
  ancestor↔descendant pairs. Camera anchoring: the opened box stays where it was, then grows to a readable size.
- Git-graph rail for experiments (rows = runs in time order, rails = branches, solid = stated parent, dashed = inferred).
- Frontier ("best so far") only where ≥ 4 runs report the same metric — fewer points rarely share an eval split.
- Non-scaling strokes + counter-scaled labels for overlays that must stay visible at any zoom.

## What shows it is right — other than the builder or the user
- **The repo itself**: `make atlas-verify` (0 problems; mutation-test it once by planting a wrong status + missing ref).
- **The test suite**: `dashboard/tests/test_atlas.py` (projection invariants, plan rules, budget, lineage cycles, CLI, drift).
- **The browser**: a random walk of 40 open/close/lens actions with 0 dangling arrows and no box over budget; 0 console errors on every tab.
- **A cold reader**: a fresh agent with only the page URL answers `reader_test.json`; scored against raw-source answers.

## Lessons paid for once (don't pay again)
- Edge labels drawn under boxes / at mid-edge collide → render labels after boxes, collision-aware or let ELK place them.
- Browser caches JS: serve with `Cache-Control: no-store` and cache-bust script URLs; navigating to the same URL with only a
  new `#hash` does NOT reload the page (add `?r=N` when testing).
- Dates may be month-only (`2025-08`): compare at shared precision; order rows so a parent always precedes its child; bound
  any reordering loop (a cycle must be reported, not hang).
- "Fit everything" on a big canvas is unreadable: fit with a minimum zoom, start at the open content.
- The right panel covers what you clicked: pan the selection clear of it.
- Metrics named the same are not always comparable (different splits) — say "as reported".
- Lineage recovered by agents: keep `parent_basis` honest (stated vs inferred) and show the difference.
- Customer records / user images are PII: example callouts use synthetic data; never copy real values into the atlas.
