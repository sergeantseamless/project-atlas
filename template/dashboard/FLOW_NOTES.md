# Plain-English flowchart notes: how to write and check them

The Explore tab draws a Python function as a flowchart (`flow.py`). Each box can carry a short plain-English title and a
one-sentence `why`, and each function a 1–3 sentence summary, so someone who has not read the code can follow it. Notes are
written ahead of time, by Claude agents in two separate passes: a **writer** and an independent **checker**. Never let the
writer approve its own notes: in the pilot, about 1 note in 6 was wrong before checking, and later about 1 in 200 still was.

Notes live in `data/flow_notes/<repo path>.json`; the format and the staleness rule are in SCHEMA.md ("Plain-English notes").
A note is keyed to its function's code (`sha`): when the code changes, the note stops showing until it is rewritten.

## When to run it
- After code in a noted file changes: `python3 dashboard/flow.py check . dashboard/data/flow_notes` (or `serve.py --verify`)
  lists stale and orphaned notes; `python3 dashboard/flow.py todo . dashboard/data/flow_notes FILE...` prints what to write.
- To cover a new file: run `todo` on it.
- For many files, split them into batches of a few thousand lines each; give each batch one writer, then one checker.

Run every command from the repo root.

## Mounted levels and Java
A mounted level (its code in a sibling checkout, e.g. `--scope api` for `../api`) keeps its notes in this repo, at
`dashboard/mounts/<name>/data/flow_notes/<path in that repo>.json`; never write into the other repo. Java methods are noted
like Python functions. Use serve.py instead of flow.py, so the brief comes from the same build the canvas draws (a box's key
depends on the calls it resolves across files):
- Brief: `python3 dashboard/serve.py --scope <name> --notes-todo FILE... [--fns A.m,B.n] [--every]` (`--every`: up-to-date
  functions too, the checker's list). Each entry names the `notes` file to write.
- Check: `python3 dashboard/serve.py --scope <name> --verify` reports broken notes and the current/stale counts.
- Java names: `Class.method`, nested `Outer.Inner.method`, constructors `Class.Class`, overloads `Class.m~2`, `~3`.
  A `with` box is try-with-resources, a `raise` box a `throw`. Describe what a stream or lambda produces, not its syntax.
Start with the methods its map links to (`fn` on a code box), then the rest of those files the same way.

## Writer brief
1. Get the brief: `python3 dashboard/flow.py todo . dashboard/data/flow_notes <file>`. It prints, for every function whose
   notes are missing or out of date: `fn` (qualified name), `sha`, `lines`, and `boxes`, each with `key` (e.g. "+20 check"),
   `label` (what the box says now) and `code` (the first line of its code).
2. Read the source file itself: the function's full lines, plus what it relies on (module constants, regexes, helpers).
   The brief's `code` is only the first line; never write a note from the brief alone.
3. Write `dashboard/data/flow_notes/<file>.json` (create folders as needed). Keep entries already there; add or replace only
   the functions from the brief, and end the file with a newline (the end-of-file pre-commit hook fails CI otherwise):
   ```json
   {"<fn>": {"sha": "<sha from the brief>", "summary": "...",
             "boxes": {"+20 step": {"title": "...", "why": "..."}, "+21 check": {"title": "..."}}}}
   ```
   Use the brief's keys exactly, cover every box, copy `sha` exactly.
4. `python3 dashboard/flow.py check . dashboard/data/flow_notes <file>` must print 0 problems.

Box kinds (the word after the offset): start (the function: use `summary`), step (plain statements), check (if/elif/match: a
yes arrow into the branch, a no arrow onward), loop (for/while: "each" into the body, "done" out), with, try, end (a return,
or falling off the end), raise, call (a nested function, or one of several functions a step calls).

### Writing rules (the checker looks for exactly these errors)
1. Say only what the code, its comments or its docstring say. No guessed intent; "so that …" only when the code says why.
2. No "always", "never", "can't", "only", "every" unless the code enforces it. Name the real criterion ("sorted by name",
   not "oldest first", unless the code sorts by time).
3. Examples must be inputs the code can actually receive (check regexes, types, guards).
4. When a loop stops early (break on the first failure), say so.
5. A return value that is ignored, a cap that can refuse, an exception that is swallowed: say so when it matters.
6. Titles: a short phrase under 70 characters (aim for 25–45), sentence case. Checks are questions ("File cap reached?").
   Ends say what comes back ("Return the selection", "No: not added"). Loops: "For each file". Steps: verbs.
   A try box says what it tries ("Try the backtest on this account"), never just "Try".
7. `why`: one sentence, at most 200 characters, saying what the title does not: the reason given in a comment, the effect on
   the result, the edge case. Leave it out when it would only repeat the title.
8. Write for someone who knows the domain but not this code: plain words, not syntax ("adds the file to its day's list",
   not "calls by_day.setdefault(d, []).append"). Keep identifiers only when a reader needs them.
9. Summary: what the function takes, does and returns or changes, in 1–3 sentences. A docstring can overstate what the code
   does: check the code before repeating its claim. Tests: say what the test checks and expects.
10. Never copy secrets, credentials, tokens, account numbers, emails or customer data into notes, even if the code has them;
    describe them instead ("the API key from the environment"). Invented examples count too: no real-looking emails.

The writer edits only `data/flow_notes/` files of its batch: no source code, no commits, no branch switches. A file that does
not parse is skipped and reported.

## Checker brief
The checker did not write the notes. For each function: read its full code, then every note (summary, each box's title and
why). `python3 dashboard/flow.py todo . /dev/null <file>` lists each function's boxes with keys and first code lines; a key's
offset is lines below the function's first line (decorators included).
- **WRONG**: states something the code does not do or guarantee: a false reason, an "always/never/only/every" the code does
  not enforce, an impossible example, a loop described as continuing when it breaks, a wrong yes/no reading of a check, a
  misnamed ordering, an effect that isn't there, a note on the wrong box.
- **WEAK**: true but useless (repeats the syntax, or a `why` that repeats the title).
- **LEAK**: copies a secret, token, credential, email, account number or customer value.

Fix WRONG and LEAK in place (keep keys and `sha`), WEAK when quick; leave notes that are fine. `flow.py check` must print 0
problems after each file. Report, in the final message itself: functions checked, WRONG / WEAK / LEAK fixed, a line per fix
(`file | function | key | kind | was -> now`), and anything not read.
