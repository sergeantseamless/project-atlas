"""Atlas flow: what happens inside one Python function, read from the code itself.

Stdlib `ast` + `tokenize`; the code is parsed, never imported or run.

    outline(src)                                   -> every def/method in the file: name, line, end, lines, doc
    build(src, fn=None, line=None, find_module=None) -> {"outline": [...], "fn": {...} | None}

`fn` is a qualified name (`Class.method`, `outer.inner`); without it, `line` picks the innermost function containing
that line. `find_module(dotted, level)` maps an import to a repo path (or None), so calls into other repo files link on.

A function's `body` is a list of blocks, drawn top to bottom:
    {"k": "do", "text", "calls"}                    consecutive plain statements, summarised ("sets a, b; calls f")
    {"k": "if", "branches": [{"cond", "body", "exit", "note"}], "else": [...] | None}   elif chains are one block
    {"k": "loop", "head", "body", "else"}            for / while
    {"k": "try", "body", "handlers": [{"type", "body"}], "else", "finally"}
    {"k": "with", "head", "body"}    {"k": "match", "subject", "branches"}
    {"k": "return" | "raise" | "break" | "continue", "value"}
    {"k": "def", "name", "qual"}                     a nested function or class (opens its own flow)
Every block has `line` and `end`. A full-line comment directly above a statement is its `note` ({title, more}), so the
code's own comments become the headings. A branch whose body only returns/raises/continues/breaks gets `exit`: the
page draws it as a side exit instead of a nested column.
"""

from __future__ import annotations

import ast
import builtins
import copy
import hashlib
import io
import re
import textwrap
import tokenize
from typing import Callable

FindModule = Callable[[str, int], "str | None"]
_BUILTINS = set(dir(builtins))
_SELF = re.compile(r"\b(self|cls)\.")
MAX_TEXT = 240


class _Plain(ast.NodeTransformer):
    """Small rewrites so a condition reads like a sentence: `any(x.endswith(s) for s in S)` -> `x ends with one of S`."""

    def visit_Call(self, node):
        self.generic_visit(node)
        if (
            len(node.args) == 1
            and not node.keywords
            and isinstance(node.args[0], ast.GeneratorExp)
        ):
            g = node.args[0]
            gen = g.generators[0] if len(g.generators) == 1 else None
            e = g.elt
            if (
                isinstance(node.func, ast.Name)
                and node.func.id in ("any", "all")
                and gen is not None
                and not gen.ifs
                and isinstance(e, ast.Call)
                and isinstance(e.func, ast.Attribute)
                and e.func.attr in ("endswith", "startswith")
                and len(e.args) == 1
                and isinstance(e.args[0], ast.Name)
                and isinstance(gen.target, ast.Name)
                and e.args[0].id == gen.target.id
            ):
                word = "ends" if e.func.attr == "endswith" else "starts"
                which = "one of" if node.func.id == "any" else "all of"
                return ast.Name(
                    f"{ast.unparse(e.func.value)} {word} with {which} {ast.unparse(gen.iter)}"
                )
            inner = ast.unparse(
                g
            )  # unparse wraps a lone generator argument in a second pair of parentheses
            return ast.Name(
                f"{ast.unparse(node.func)}({inner[1:-1] if inner.startswith('(') else inner})"
            )
        return node


def _short(node: ast.AST | None, n: int = MAX_TEXT) -> str:
    if node is None:
        return ""
    s = _SELF.sub("", ast.unparse(_Plain().visit(copy.deepcopy(node))))
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _doc(node: ast.AST) -> str:
    d = ast.get_docstring(node) or ""
    return re.sub(r"\s+", " ", d.split("\n\n")[0]).strip()


def _comments(src: str) -> dict[int, tuple[int, str]]:
    """Full-line comments by line, with their column (end-of-line comments annotate a line; they are no headings)."""
    full = {}
    lines = src.split(
        "\n"
    )  # not splitlines(): ast and tokenize count only \n, so \x0c or U+2028 would shift lines
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type != tokenize.COMMENT:
                continue
            row, col = tok.start
            text = tok.string.lstrip("#").strip()
            if not text or text.startswith("noqa") or text.startswith("type:"):
                continue
            if not lines[row - 1][:col].strip():
                full[row] = (col, text)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return full


# --------------------------------------------------------------------------------------------- outline
def _defs(tree: ast.AST):
    """(qualified name, node) for every function and class, outer first."""

    def walk(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                q = f"{prefix}.{ch.name}" if prefix else ch.name
                yield q, ch
                yield from walk(ch, q)
            elif not isinstance(ch, (ast.expr,)):
                yield from walk(ch, prefix)

    yield from walk(tree, "")


def _is_fn(node) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))


def _start(node) -> int:
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])


def outline_of(tree: ast.AST) -> list[dict]:
    return [
        {
            "name": q,
            "kind": "function" if _is_fn(n) else "class",
            "line": n.lineno,
            "start": _start(n),  # the first decorator, if any
            "end": n.end_lineno,
            "lines": n.end_lineno - _start(n) + 1,
            "doc": _doc(n)[:200],
        }
        for q, n in _defs(tree)
    ]


def outline(src: str) -> list[dict]:
    return outline_of(ast.parse(src))


# ----------------------------------------------------------------------------------------------- calls
class _Calls:
    """Turns a call expression into a chip: same-file functions and repo imports link to their own flow."""

    def __init__(self, tree: ast.AST, find_module: FindModule | None):
        self.defs = {q: n for q, n in _defs(tree)}
        self.names: dict[str, tuple[str | None, int, str | None]] = (
            {}
        )  # local -> (module, level, attr)
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                for a in n.names:
                    self.names[a.asname or a.name] = (n.module, n.level, a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.asname:
                        self.names[a.asname] = (a.name, 0, None)
                    else:
                        self.names[a.name.split(".")[0]] = (
                            a.name.split(".")[0],
                            0,
                            None,
                        )
        self.find = find_module
        self._mods: dict[tuple, str | None] = {}

    def _module(self, mod: str | None, level: int) -> str | None:
        key = (mod, level)
        if key not in self._mods:
            self._mods[key] = self.find(mod or "", level) if self.find else None
        return self._mods[key]

    def _local(self, q: str) -> str | None:
        n = self.defs.get(q)
        if n is None:
            return None
        if _is_fn(n):
            return q
        return (
            f"{q}.__init__" if f"{q}.__init__" in self.defs else None
        )  # no constructor: nothing to open

    def resolve(self, func: ast.expr, cls: str | None) -> dict | None:
        name = _short(func, 80)
        if isinstance(func, ast.Name):
            if func.id in self.names:
                mod, level, attr = self.names[func.id]
                if attr is None:
                    return None
                path = self._module(mod, level)
                return (
                    {"name": name, "path": path, "fn": attr} if path else {"name": name}
                )
            q = self._local(func.id)
            if q:
                return {"name": name, "fn": q}
            return None if func.id in _BUILTINS else {"name": name}
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            base, attr = func.value.id, func.attr
            if base in ("self", "cls") and cls:
                q = self._local(f"{cls}.{attr}")
                return {"name": name, "fn": q} if q else None
            if base in self.defs and not _is_fn(self.defs[base]):
                q = self._local(f"{base}.{attr}")
                return {"name": name, "fn": q} if q else None
            if base in self.names:
                mod, level, sub = self.names[base]
                dotted = f"{mod}.{sub}" if (sub and mod) else (sub or mod or "")
                path = self._module(
                    dotted, level
                )  # `import pkg.mod as m` / `from pkg import mod`
                if path:
                    return {"name": name, "path": path, "fn": attr}
                if sub and (
                    mod or level
                ):  # `from pkg.mod import Klass`, then Klass.method()
                    path = self._module(mod, level)
                    if path:
                        return {"name": name, "path": path, "fn": f"{sub}.{attr}"}
                return {"name": name}
        return None

    def of(self, nodes, cls: str | None) -> list[dict]:
        out, seen = [], set()
        for top in nodes:
            for n in ast.walk(top):
                if isinstance(n, ast.Call):
                    c = self.resolve(n.func, cls)
                    if c and c["name"] not in seen:
                        seen.add(c["name"])
                        out.append(c)
                if len(out) >= 8:
                    return out
        return out


# ----------------------------------------------------------------------------------------------- body
def _target_names(t: ast.expr) -> list[str]:
    if isinstance(t, (ast.Tuple, ast.List)):
        return [x for e in t.elts for x in _target_names(e)]
    if isinstance(t, ast.Starred):
        return _target_names(t.value)
    if isinstance(t, ast.Subscript):
        return [_short(t.value, 40) + "[…]"]
    return [_short(t, 40)]


def _summary(stmts: list[ast.stmt]) -> str:
    sets, calls, other = [], [], []
    for s in stmts:
        if isinstance(s, ast.Assign):
            sets += [x for t in s.targets for x in _target_names(t)]
        elif isinstance(s, (ast.AnnAssign, ast.AugAssign)):
            sets += _target_names(s.target)
        elif isinstance(s, ast.Expr) and isinstance(
            s.value, (ast.Yield, ast.YieldFrom)
        ):
            v = s.value.value
            other.append("yields " + (_short(v, 80) if v is not None else "nothing"))
        elif isinstance(s, ast.Expr) and isinstance(s.value, (ast.Call, ast.Await)):
            c = s.value.value if isinstance(s.value, ast.Await) else s.value
            calls.append(_short(c.func if isinstance(c, ast.Call) else c, 60))
        elif isinstance(s, ast.Assert):
            other.append("asserts " + _short(s.test, 80))
        elif isinstance(s, (ast.Import, ast.ImportFrom)):
            other.append("imports " + ", ".join(a.asname or a.name for a in s.names))
        elif isinstance(s, ast.Delete):
            other.append("deletes " + ", ".join(_short(t, 40) for t in s.targets))
        elif isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant):
            continue  # a stray string
        elif isinstance(s, (ast.Pass, ast.Global, ast.Nonlocal)):
            continue
        else:
            other.append(_short(s, 80))

    def lst(xs: list[str]) -> str:
        xs = list(dict.fromkeys(xs))
        return ", ".join(xs[:6]) + (f" +{len(xs) - 6} more" if len(xs) > 6 else "")

    parts = (
        (["sets " + lst(sets)] if sets else [])
        + (["calls " + lst(calls)] if calls else [])
        + other
    )
    return "; ".join(parts)


_SIMPLE = (
    ast.Assign,
    ast.AnnAssign,
    ast.AugAssign,
    ast.Expr,
    ast.Assert,
    ast.Import,
    ast.ImportFrom,
    ast.Delete,
    ast.Pass,
    ast.Global,
    ast.Nonlocal,
)
_EXITS = {
    ast.Return: "return",
    ast.Raise: "raise",
    ast.Break: "break",
    ast.Continue: "continue",
}


_WRAP = 60  # a comment line this long that stops mid-sentence was wrapped: the sentence goes on in the next line


def heading(lines: list[str]) -> dict:
    """A comment's box title and the rest. The title is the first line; a long first line that stops mid-sentence
    runs on into the lines after it up to the sentence's full stop, so a title never ends mid-word.
    """
    i = 0
    while (
        i + 1 < len(lines)
        and len(lines[i]) >= _WRAP
        and not re.search(r"[.!?:;]$", lines[i])
    ):
        i += 1
    head, rest = " ".join(lines[: i + 1]), lines[i + 1 :]
    if i:  # wrapped: the title ends at the first full stop past the first line
        m = re.compile(r"[.!?](?=\s)").search(head, len(lines[0]))
        if m:
            head, rest = head[: m.end()], [head[m.end() :].strip(), *rest]
    return {"title": head, "more": " ".join(x for x in rest if x)}


class _Body:
    def __init__(self, src: str, tree: ast.AST, find_module: FindModule | None):
        self.lines = src.split("\n")
        self.full = _comments(src)
        self.calls = _Calls(tree, find_module)
        self.cls: str | None = None
        self.qual = ""

    def note(self, line: int, col: int | None = None) -> dict | None:
        """The comments directly above `line` at the statement's own indent (a comment closing the body above is not
        the next statement's heading)."""
        got, i = [], line - 1
        while i in self.full and (col is None or self.full[i][0] == col):
            got.append(self.full[i][1])
            i -= 1
        if not got:
            return None
        got.reverse()
        return heading(got)

    def exit_of(self, s: ast.stmt) -> dict:
        k = _EXITS[type(s)]
        v = getattr(s, "value", None) if k == "return" else getattr(s, "exc", None)
        return {
            "k": k,
            "line": s.lineno,
            "end": s.end_lineno,
            "value": (
                _short(v, 100)
                if v is not None
                else {"return": "nothing", "raise": "the same error again"}.get(k, "")
            ),
            "calls": self.calls.of([v] if v is not None else [], self.cls),
        }

    def branch(
        self, cond, body: list[ast.stmt], line: int, note_line, col: int = 0
    ) -> dict:
        b = {
            "cond": _short(cond) if cond is not None else "",
            "line": line,
            "note": self.note(note_line, col) if note_line else None,
            "calls": self.calls.of([cond] if cond is not None else [], self.cls),
        }
        if len(body) == 1 and type(body[0]) in _EXITS:
            b["exit"] = self.exit_of(body[0])
            b["body"] = []
        else:
            b["body"] = self.blocks(body)
        return b

    def blocks(self, stmts: list[ast.stmt]) -> list[dict]:
        out: list[dict] = []
        run: list[ast.stmt] = []

        def flush():
            if not run:
                return
            text = _summary(run)
            if text:
                out.append(
                    {
                        "k": "do",
                        "line": run[0].lineno,
                        "end": run[-1].end_lineno,
                        "text": text,
                        # one or two short statements: the code itself says more than "sets d"
                        "code": (
                            "; ".join(_short(x, 100) for x in run)
                            if len(run) <= 2
                            and sum(len(_short(x, 100)) for x in run) <= 100
                            else ""
                        ),
                        "calls": self.calls.of(run, self.cls),
                        "note": self.note(run[0].lineno, run[0].col_offset),
                    }
                )
            run.clear()

        for s in stmts:
            if isinstance(s, _SIMPLE):
                if run and self.note(s.lineno, s.col_offset):
                    flush()  # a commented statement starts a new box
                run.append(s)
                continue
            flush()
            out.append(self.block(s))
        flush()
        return out

    def block(self, s: ast.stmt) -> dict:
        base = {
            "line": s.lineno,
            "end": s.end_lineno,
            "note": self.note(_start(s), s.col_offset),
        }
        if type(s) in _EXITS:
            return {**self.exit_of(s), "note": base["note"]}
        if isinstance(s, ast.If):
            branches, cur = [
                self.branch(s.test, s.body, s.lineno, s.lineno, s.col_offset)
            ], s
            while (
                len(cur.orelse) == 1
                and isinstance(cur.orelse[0], ast.If)
                and self.lines[cur.orelse[0].lineno - 1].lstrip().startswith("elif")
            ):
                cur = cur.orelse[0]
                branches.append(
                    self.branch(
                        cur.test, cur.body, cur.lineno, cur.lineno, s.col_offset
                    )
                )
            els = None
            if cur.orelse:
                els = self.branch(
                    None, cur.orelse, cur.orelse[0].lineno, None
                )  # its first statement keeps its comment
            # the comment above the `if` is already the first branch's note
            return {**base, "note": None, "k": "if", "branches": branches, "else": els}
        if isinstance(s, (ast.For, ast.AsyncFor)):
            head = f"for each {_short(s.target, 60)} in {_short(s.iter, 100)}"
            return {
                **base,
                "k": "loop",
                "head": head,
                "calls": self.calls.of([s.iter], self.cls),
                "body": self.blocks(s.body),
                "else": self.blocks(s.orelse) or None,
            }
        if isinstance(s, ast.While):
            return {
                **base,
                "k": "loop",
                "head": f"while {_short(s.test, 120)}",
                "calls": self.calls.of([s.test], self.cls),
                "body": self.blocks(s.body),
                "else": self.blocks(s.orelse) or None,
            }
        if isinstance(s, (ast.With, ast.AsyncWith)):
            items = [i.context_expr for i in s.items]
            return {
                **base,
                "k": "with",
                "head": "with " + ", ".join(_short(i, 80) for i in items),
                "calls": self.calls.of(items, self.cls),
                "body": self.blocks(s.body),
            }
        if isinstance(s, ast.Try) or type(s).__name__ == "TryStar":
            return {
                **base,
                "k": "try",
                "body": self.blocks(s.body),
                "handlers": [
                    {
                        "type": (
                            _short(h.type, 80) if h.type is not None else "any error"
                        ),
                        "line": h.lineno,
                        "body": self.blocks(h.body),
                    }
                    for h in s.handlers
                ],
                "else": self.blocks(s.orelse) or None,
                "finally": self.blocks(s.finalbody) or None,
            }
        if (
            type(s).__name__ == "Match"
        ):  # by name: ast.Match is 3.10+ and serve.py runs on any python3
            return {
                **base,
                "k": "match",
                "subject": _short(s.subject, 100),
                "branches": [
                    self.branch(
                        None,
                        c.body,
                        c.pattern.lineno,
                        c.pattern.lineno,
                        c.pattern.col_offset,
                    )
                    | {
                        "cond": "case "
                        + _short(c.pattern, 100)
                        + (f" if {_short(c.guard, 80)}" if c.guard else "")
                    }
                    for c in s.cases
                ],
            }
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(s, ast.ClassDef) else "function"
            return {
                **base,
                "k": "def",
                "kind": kind,
                "name": s.name,
                "qual": f"{self.qual}.{s.name}",
            }
        return {
            **base,
            "k": "do",
            "text": _short(s),
            "calls": self.calls.of([s], self.cls),
        }


def _walk(x):
    """Every block, branch and exit under x."""
    if isinstance(x, list):
        for y in x:
            yield from _walk(y)
    elif isinstance(x, dict):
        yield x
        for k in ("branches", "exit", "body", "else", "handlers", "finally"):
            if x.get(k):
                yield from _walk(x[k])


def build(
    src: str,
    fn: str | None = None,
    line: int | None = None,
    find_module: FindModule | None = None,
) -> dict:
    tree = ast.parse(src)
    defs = list(_defs(tree))
    out: dict = {"outline": outline_of(tree), "fn": None}
    target = None
    if fn:
        byname = dict(defs)
        target = byname.get(fn)
        if target is not None and not _is_fn(
            target
        ):  # a class: its constructor, if it has one
            init = byname.get(f"{fn}.__init__")
            fn, target = (f"{fn}.__init__", init) if init is not None else (fn, None)
    if (
        target is None and line
    ):  # no `fn`, or a stale one: the function containing the line
        hits = [
            (q, n) for q, n in defs if _is_fn(n) and _start(n) <= line <= n.end_lineno
        ]
        if hits:
            fn, target = max(hits, key=lambda h: _start(h[1]))
    if target is None:
        return out
    b = _Body(src, tree, find_module)
    byname, parts = dict(defs), fn.split(".")
    for i in range(
        len(parts) - 1, 0, -1
    ):  # the nearest enclosing class: `self.x()` resolves inside it
        if isinstance(byname.get(".".join(parts[:i])), ast.ClassDef):
            b.cls = ".".join(parts[:i])
            break
    b.qual = fn
    stmts = list(target.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(getattr(stmts[0], "value", None), ast.Constant)
    ):
        stmts = stmts[1:]  # the docstring is shown as the summary
    body = b.blocks(stmts)
    flat = list(_walk(body))
    exits = [x for x in flat if x.get("k") in ("return", "raise")]
    a = target.args
    args = [
        x.arg
        for x in a.posonlyargs + a.args + a.kwonlyargs
        if x.arg not in ("self", "cls")
    ]
    if a.vararg:
        args.append("*" + a.vararg.arg)
    if a.kwarg:
        args.append("**" + a.kwarg.arg)
    out["fn"] = {
        "name": fn,
        "line": target.lineno,
        "end": target.end_lineno,
        "lines": target.end_lineno - _start(target) + 1,
        "args": args,
        "returns": _short(target.returns, 80) if target.returns is not None else "",
        "doc": _doc(target),
        "checks": sum(1 for x in flat if "cond" in x and x.get("cond")),
        "outs": list(dict.fromkeys(x["value"] for x in exits if x["k"] == "return"))[
            :24
        ],
        "raises": list(dict.fromkeys(x["value"] for x in exits if x["k"] == "raise"))[
            :12
        ],
        "body": body,
    }
    return out


# ----------------------------------------------------------------------------------------------- graph
# The same flow as a flowchart for the Explore canvas (graph() below says how it reads).
_TITLE = (
    70  # the longest title a written note may give a box (code titles are kept whole)
)


def _cut(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[: n - 1] + "…"


def _exit_words(x: dict) -> str:
    if x["k"] == "return":
        return "→ returns " + x["value"]
    if x["k"] == "raise":
        return "→ raises " + x["value"]
    return "→ stops the loop" if x["k"] == "break" else "→ next item"


def _body(br: dict) -> list[dict]:
    """A branch's blocks; one that only exits keeps that exit apart (`exit`), so put it back as the branch's one block."""
    return br.get("body") or ([br["exit"]] if br.get("exit") else [])


def graph(fn: dict, path: str) -> dict:
    """The function as a flowchart: one box per statement run, check, loop and exit, and the arrows control takes.

    A check has a "yes" arrow into its branch and a "no" arrow onward; branches that fall through join where the code
    continues; a loop's body arrows back to its head; `return`/`raise` end a path. The code's comments title the box below
    them. A box that calls one repo function opens into it (`call`); one that calls several holds a ƒ box for each.
    """
    nodes: list[dict] = []
    edges: list[dict] = []
    loops: list[dict] = (
        []
    )  # the enclosing loops, innermost last: where break and continue go

    def add(kind, title, text="", parent=None, **kw) -> str:
        nid = f"n{len(nodes)}"
        node = {
            "id": nid,
            "parent": parent,
            "kind": kind,
            # whole: the canvas clips a long title or text to its lines, the drawer shows all of it
            "title": title,
            "text": text,
        }
        nodes.append(node | {k: v for k, v in kw.items() if v not in (None, "", [])})
        return nid

    def link(a, b, label="", kind="flow"):
        edges.append(
            {"id": f"e{len(edges)}", "from": a, "to": b, "label": label, "kind": kind}
        )

    def enter(nid, ins):
        for a, label in ins:
            link(a, nid, label, {"yes": "fyes", "no": "fno"}.get(label, "flow"))
        return nid

    def box(kind, b, title, text="", ins=(), **kw) -> str:
        """A box for block b: its comment heading (if any) is the title and the code the text."""
        note = b.get("note") or {}
        nid = add(
            kind,
            note.get("title") or title,
            text or b.get("code") or (title if note else ""),
            more=note.get("more"),
            line=b.get("line"),
            # the lines the box stands for (a statement run, a return): the drawer highlights them in the code
            end=b.get("end") if kind in ("fstep", "fend", "fraise") else None,
            **kw,
        )
        cs = [c for c in b.get("calls") or [] if c.get("fn")]
        if len(cs) == 1:  # opening the box opens the function it calls
            nodes[-1]["call"] = {
                "path": cs[0].get("path") or path,
                "fn": cs[0]["fn"],
                "name": cs[0]["name"],
            }
        for c in cs if len(cs) > 1 else []:
            add(
                "fcall",
                "ƒ " + c["name"],
                c["path"] if c.get("path") and c["path"] != path else "",
                parent=nid,
                line=b.get("line"),  # the call's line: a stable notes key
                call={"path": c.get("path") or path, "fn": c["fn"], "name": c["name"]},
            )
        return enter(nid, ins)

    def flow(blocks, ins):
        """Draw blocks in order; ins are the arrows waiting to enter the first. Returns the arrows leaving the last."""
        for b in blocks:
            ins = step(b, ins)
        return ins

    def step(b, ins):
        k = b["k"]
        if k == "do":
            return [
                (
                    box(
                        "fstep",
                        b,
                        b["text"],
                        b["code"] if b.get("note") else "",
                        ins=ins,
                    ),
                    "",
                )
            ]
        if k in ("return", "raise"):
            box(
                "fend" if k == "return" else "fraise",
                b,
                _exit_words(b).removeprefix("→ "),
                ins=ins,
            )
            return []
        if k in ("break", "continue"):
            if loops and k == "break":
                loops[-1]["breaks"] += ins
            elif loops:
                for a, label in ins:
                    link(a, loops[-1]["head"], label or "next item", "fback")
            return []
        if k == "if":
            outs = []
            for i, br in enumerate(b["branches"]):
                nid = box(
                    "fcheck",
                    br
                    | {"note": br.get("note") if i or not b.get("note") else b["note"]},
                    br["cond"] + "?",
                    ins=ins,
                    cond=br["cond"],
                )
                if _body(
                    br
                ):  # an empty branch (`pass`) takes the same way as "no": one arrow, not two
                    outs += flow(_body(br), [(nid, "yes")])
                ins = [(nid, "no")]
            return outs + (flow(_body(b["else"]), ins) if b.get("else") else ins)
        if k == "match":
            nid = box(
                "fcheck", b, "depending on " + b["subject"], ins=ins, cond=b["subject"]
            )
            outs, wild = [], False
            for br in b["branches"]:
                wild |= br["cond"] == "" or bool(
                    re.fullmatch(r"case \w+", br["cond"])
                )  # `_` or a bare name
                outs += flow(_body(br), [(nid, _cut(br["cond"], 40))])
            return outs + ([] if wild else [(nid, "no case")])
        if k == "loop":
            nid = box("floop", b, b["head"], ins=ins)
            loops.append({"head": nid, "breaks": []})
            for a, label in flow(b["body"], [(nid, "each")]):
                link(a, nid, label or "next item", "fback")
            here = loops.pop()
            done = (
                [] if b["head"] in ("while True", "while 1") else [(nid, "done")]
            )  # leaves only by break
            return (flow(b["else"], done) if b.get("else") else done) + here["breaks"]
        if k == "with":
            return flow(b["body"], [(box("fwith", b, b["head"], ins=ins), "")])
        if k == "try":
            nid = box("ftry", b, "try", ins=ins)
            outs = flow(b["body"], [(nid, "")])
            if b.get("else"):
                outs = flow(b["else"], outs)
            for h in b["handlers"]:
                hid = add("ftry", f"if it fails with {h['type']}", line=h.get("line"))
                link(nid, hid, "fails", "ffail")
                outs += flow(h["body"], [(hid, "")])
            if b.get("finally"):
                # finally runs on the way out too: when every path returned, it is drawn but the path still ends there
                fid = enter(
                    add("ftry", "always, at the end", line=b.get("line")),
                    outs or [(nid, "on the way out")],
                )
                tail = flow(b["finally"], [(fid, "")])
                outs = tail if outs else []
            return outs
        if k == "def":
            nid = add(
                "fcall",
                "ƒ " + b["name"],
                f"defines a {b['kind']}",
                line=b.get("line"),
                call={"path": path, "fn": b["qual"], "name": b["name"]},
            )
            return [(enter(nid, ins), "")]
        return ins

    short = fn["name"].split(".")[-1]
    outs = fn["outs"] + ["raises " + r for r in fn["raises"]]
    start = add(
        "fstart",
        f"{short}({', '.join(fn['args'])})"
        + (f" → {fn['returns']}" if fn["returns"] else ""),
        fn["doc"],
        exit=("can return " + ", ".join(outs)) if outs else "",
        line=fn["line"],
    )
    rest = flow(fn["body"], [(start, "")])
    if rest:  # paths that run off the end return None
        enter(
            add("fend", "returns None" if fn["outs"] else "done", line=fn.get("end")),
            rest,
        )
    return {"nodes": nodes, "edges": edges}


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _bound(fn) -> set[str]:
    """Names a function binds itself (arguments, assignments, nested defs): a call to one of them is not a
    call to the module's function of that name."""
    a = fn.args
    out = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
    out |= {x.arg for x in (a.vararg, a.kwarg) if x}
    stack = list(fn.body)
    while stack:
        x = stack.pop()
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(x.name)
            continue
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
            out.add(x.id)
        stack.extend(ast.iter_child_nodes(x))
    return out


def outline_calls(src: str) -> list[tuple[str, str]]:
    """Which functions of a file call which others of the same file: (caller, callee), each pair once, in file order.
    A call to a class is a call to its __init__. A nested def's calls are its own; graph_outline credits them to
    the function it sits in, since a nested def is not drawn. Not followed: a method inherited from a base class
    (`self.m()` where `m` is defined on the base), `self.` inside a nested def, and a module function hidden by an
    import of the same name.
    """
    tree = ast.parse(src)
    calls, out = _Calls(tree, None), {}
    for q, n in _defs(tree):
        if not _is_fn(n):
            continue
        owner = q.rsplit(".", 1)[0] if "." in q else None
        cls = owner if owner in calls.defs and not _is_fn(calls.defs[owner]) else None
        mine = _bound(n)
        # the function's own code, without recursion (a deep expression must not stop the outline);
        # nested defs are walked as their own
        stack = [x for x in n.body if not isinstance(x, _SCOPES)]
        found = []
        while stack:
            x = stack.pop()
            if isinstance(x, ast.Call) and not (
                isinstance(x.func, ast.Name) and x.func.id in mine
            ):
                r = calls.resolve(x.func, cls)
                if r and r.get("fn") and not r.get("path") and r["fn"] != q:
                    found.append((x.lineno, x.col_offset, r["fn"]))
            stack.extend(
                c for c in ast.iter_child_nodes(x) if not isinstance(c, _SCOPES[:3])
            )
        for *_, f in sorted(found):
            out[(q, f)] = None
    return list(out)


def _fn_label(name: str) -> str:
    """A function's box title in a file outline: its own name; a Java constructor (`Engine.Engine`) reads "new Engine",
    a later overload (`run~2`) "run (2)"."""
    parts = name.split(".")
    base, _, k = parts[-1].partition("~")
    ctor = len(parts) > 1 and base == parts[-2]
    return ("new " if ctor else "") + base + (f" ({k})" if k else "")


def graph_outline(
    outline: list[dict], path: str, calls: list[tuple[str, str]] | None = None
) -> dict:
    """A file with no one function named: its classes (boxes) and functions (ƒ boxes that open), in file order.
    `calls` (from outline_calls) become arrows from caller to callee, so the file reads in the order data moves
    through it. An arrow joins boxes in the same box (a method calling a function outside its class starts at
    the class), because each box is laid out on its own."""
    nodes, ids, fids = [], {}, {}  # ids: classes (they hold boxes), fids: functions
    for f in outline:
        owner = f["name"].rsplit(".", 1)[0] if "." in f["name"] else None
        if owner and owner not in ids:
            continue  # a function nested in a function: reached from its parent's flow
        nid = f"n{len(nodes)}"
        if f["kind"] == "class":
            ids[f["name"]] = nid
            nodes.append(
                {
                    "id": nid,
                    "parent": ids.get(owner),
                    "kind": "fsec",
                    "title": "class " + f["name"].split(".")[-1],
                    "text": f["doc"],
                    "line": f["line"],
                }
            )
        else:
            nodes.append(
                {
                    "id": nid,
                    "parent": ids.get(owner),
                    "kind": "fcall",
                    "title": "ƒ " + _fn_label(f["name"]),
                    "text": f"{f['lines']} lines"
                    + (f" · {f['doc']}" if f["doc"] else ""),
                    "line": f["line"],
                    "call": {"path": path, "fn": f["name"]},
                }
            )
            fids[f["name"]] = nid
    parent = {n["id"]: n["parent"] for n in nodes}
    box = {**ids, **fids}

    def drawn(q):  # a nested def is not drawn: its calls are the function's it sits in
        while q and q not in fids:
            q = q.rsplit(".", 1)[0] if "." in q else None
        return q

    def chain(nid):  # the box and the boxes it sits in, innermost first
        out = []
        while nid:
            out.append(nid)
            nid = parent[nid]
        return out

    edges, seen = [], set()
    for a, b in calls or []:
        a = drawn(a)
        if not a or b not in fids:
            continue
        ca, cb = chain(box[a]), chain(box[b])
        common = next((x for x in ca[1:] if x in cb[1:]), None)
        x = (
            ca[ca.index(common) - 1] if common else ca[-1]
        )  # each end lifted to the shared box's own child
        y = cb[cb.index(common) - 1] if common else cb[-1]
        if x != y and (x, y) not in seen:
            seen.add((x, y))
            edges.append({"id": f"c{len(edges)}", "from": x, "to": y, "kind": "call"})
    return {"nodes": nodes, "edges": edges}


# ----------------------------------------------------------------------------------------------- notes
# Plain-English notes, written by Claude ahead of time, one JSON per source file under <data>/flow_notes/<path>.json:
#     {"<qualified fn>": {"sha": "<fn_sha>", "summary": "...", "boxes": {"<key>": {"title": "...", "why": "..."}}}}
# A note is used only while the function's code is the code it was written for (`sha`); otherwise the boxes fall
# back to what the code says and the page says the notes are out of date. `skeleton` is the writer's brief.
_KEY_WORD = {
    "fstart": "start",
    "fstep": "step",
    "fcheck": "check",
    "floop": "loop",
    "fwith": "with",
    "ftry": "try",
    "fend": "end",
    "fraise": "raise",
    "fcall": "call",
}


def fn_sha(src: str, fn: dict) -> str:
    """The function's own code (def line to end, dedented), so moving it in the file or indenting it keeps its notes."""
    lines = src.split("\n")[fn["line"] - 1 : fn["end"]]
    body = textwrap.dedent("\n".join(x.rstrip() for x in lines))
    return hashlib.sha1(body.encode()).hexdigest()[:12]


def box_keys(g: dict, fn: dict) -> dict[str, str]:
    """node id -> its key in the notes: line offset from the def line and kind ("+20 check"), `#2` on a repeat."""
    out, seen = {}, {}
    for n in g["nodes"]:
        k = f"+{(n.get('line') or fn['line']) - fn['line']} {_KEY_WORD.get(n['kind'], n['kind'])}"
        seen[k] = seen.get(k, 0) + 1
        out[n["id"]] = k if seen[k] == 1 else f"{k}#{seen[k]}"
    return out


def apply_notes(g: dict, fn: dict, src: str, notes: dict | None) -> dict:
    """Put a function's notes on its flowchart. `g["notes"]`: "ok", "stale" (the code changed since) or "none"."""
    note = (notes or {}).get(fn["name"])
    if not note:
        g["notes"] = "none"
        return g
    if note.get("sha") != fn_sha(src, fn):
        g["notes"] = "stale"
        return g
    keys, boxes = box_keys(g, fn), note.get("boxes") or {}
    for n in g["nodes"]:
        if n["kind"] == "fstart":
            if note.get("summary"):
                n["text"] = note["summary"]
                n["noted"] = True
            continue
        b = boxes.get(keys[n["id"]])
        if b and b.get("title"):
            n["said"] = n["title"]  # what the code says, kept for the drawer
            n["title"] = b["title"]
            if b.get("why"):  # no why: the box keeps the code it showed
                n["text"] = b["why"]
                n["noted"] = True
    g["notes"] = "ok"
    return g


# name -> the function as the canvas draws it. The default reads Python with no call finder; serve.py passes the
# canvas's own builder (its reader by file type and call finder), so box keys match what /api/flow shows.
BuildFn = Callable[[str, str], "dict | None"]


def _build_fn(src: str, name: str) -> dict | None:
    return build(src, name)["fn"]


def skeleton(src: str, fn_name: str, build_fn: BuildFn | None = None) -> dict:
    """The brief for writing one function's notes: its sha and every box with its key, label and code lines."""
    fn = (build_fn or _build_fn)(src, fn_name)
    if fn is None:
        raise ValueError(f"no function {fn_name}")
    g, lines = graph(fn, ""), src.split("\n")
    keys = box_keys(g, fn)
    return {
        "fn": fn["name"],
        "sha": fn_sha(src, fn),
        "lines": f"{fn['line']}-{fn['end']}",
        "boxes": [
            {
                "key": keys[n["id"]],
                "label": n["title"],
                "code": (
                    lines[n["line"] - 1].strip()
                    if n.get("line") and n["kind"] != "fstart"
                    else ""
                ),
            }
            for n in g["nodes"]
            if n["kind"] != "fstart"
        ],
    }


def notes_report(src: str | None, notes: dict, build_fn: BuildFn | None = None) -> dict:
    """One notes file against its source: which functions are ok, stale (code changed) or orphaned (gone), and any
    malformed entries (unknown box keys, empty or long titles). `src` None: the source file itself is gone.
    """
    out: dict = {"ok": [], "stale": [], "orphan": [], "bad": []}
    for name, note in notes.items():
        fn = None
        if src is not None:
            try:
                fn = (build_fn or _build_fn)(src, name)
            except (SyntaxError, ValueError, RecursionError):
                fn = None
        if fn is None or fn["name"] != name:
            out["orphan"].append(name)
            continue
        if note.get("sha") != fn_sha(src, fn):
            out["stale"].append(name)
            continue
        keys = set(box_keys(graph(fn, ""), fn).values())
        for k, b in (note.get("boxes") or {}).items():
            if k not in keys:
                out["bad"].append(f"{name}: no box {k!r}")
            elif not (b or {}).get("title"):
                out["bad"].append(f"{name}: {k} has no title")
            elif len(b["title"]) > _TITLE:
                out["bad"].append(f"{name}: {k} title over {_TITLE} characters")
        if not note.get("summary"):
            out["bad"].append(f"{name}: no summary")
        out["ok"].append(name)
    return out


def _functions(src: str) -> list[str]:
    return [f["name"] for f in outline(src) if f["kind"] == "function"]


def _main(argv: list[str]) -> int:
    """`todo REPO NOTES FILE...`: briefs (skeletons) for the functions whose notes are missing or stale.
    `check REPO NOTES [FILE...]`: every notes file (or those for FILEs) against the code; exit 1 on a problem.
    """
    import json
    import sys
    from pathlib import Path

    if len(argv) < 3 or argv[0] not in ("todo", "check"):
        print(_main.__doc__)
        return 2
    cmd, repo, notes_dir, files = argv[0], Path(argv[1]), Path(argv[2]), argv[3:]

    def notes_of(rel: str) -> dict:
        f = notes_dir / (rel + ".json")
        return json.loads(f.read_text()) if f.is_file() else {}

    if cmd == "todo":
        out = []
        for rel in files:
            src = (repo / rel).read_text(encoding="utf-8-sig", errors="replace")
            have, todo = notes_of(rel), []
            for name in _functions(src):
                sk = skeleton(src, name)
                if (have.get(name) or {}).get("sha") != sk["sha"]:
                    todo.append(sk)
            if todo:
                out.append({"path": rel, "functions": todo})
        json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
        print()
        return 0
    rels = files or sorted(
        p.relative_to(notes_dir).as_posix()[: -len(".json")]
        for p in notes_dir.rglob("*.json")
    )
    problems, tally = 0, {"ok": 0, "stale": 0, "orphan": 0}
    for rel in rels:
        try:
            notes = notes_of(rel)
        except (OSError, ValueError) as e:
            print(f"BROKEN {rel}.json: {e}")
            problems += 1
            continue
        src_f = repo / rel
        src = (
            src_f.read_text(encoding="utf-8-sig", errors="replace")
            if src_f.is_file()
            else None
        )
        r = notes_report(src, notes)
        for k in tally:
            tally[k] += len(r[k])
        for name in r["orphan"]:
            print(f"ORPHAN {rel}: {name} (no such function now)")
        for msg in r["bad"]:
            print(f"BAD {rel}: {msg}")
        problems += len(r["orphan"]) + len(r["bad"])
    print(
        f"notes: {tally['ok']} ok, {tally['stale']} stale (code changed since), "
        f"{tally['orphan']} orphaned, {problems} problems"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
