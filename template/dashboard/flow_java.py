"""Atlas flow for Java: what happens inside one Java method, read from the code itself, in flow.py's shapes.

Stdlib only: a small tokenizer (comments, strings, text blocks, chars, numbers, names, operators, with line and column)
and a recursive descent over declarations and statements. Expressions are never parsed: they are token ranges whose
text is the source, whitespace collapsed. The code is read, never compiled or run.

    outline(src)                                    -> every type and method: name, kind, line, start, end, lines, doc
    build(src, fn=None, line=None, find_type=None)  -> {"outline": [...], "fn": {...} | None}
    outline_calls(src)                              -> [(caller, callee)] between methods of the same file
    functions(src)                                  -> qualified names of the methods/constructors that have a body

Names: `Outer.Inner.method`; a constructor is `Class.Class`; an overload after the first in file order is `Class.m~2`,
`Class.m~3`; a local class is `Class.method.Local`; an enum constant with a body is a class `Enum.CONSTANT`.
`find_type(fqn)` maps a fully qualified type name to a repo path (or None), so calls into other repo files link on.
The body blocks are flow.py's (see its docstring), so flow.graph / graph_outline / apply_notes / fn_sha / box_keys
work unchanged. A `switch` is a "match" block, `synchronized` a "with" block, `throw` a "raise".
"""

from __future__ import annotations

import html
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Callable

try:
    import flow
except ImportError:  # loaded by path from outside dashboard/
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import flow

FindType = Callable[[str], "str | None"]
MAX_TEXT = flow.MAX_TEXT

_TOKEN = re.compile(
    r"""
    (?P<ws>[\s﻿]+)
  | (?P<lc>//[^\n]*)
  | (?P<bc>/\*.*?\*/)
  | (?P<tb>\"\"\"[ \t\f]*\r?\n(?:[^\\]|\\.)*?\"\"\")
  | (?P<str>"(?:[^"\\\n]|\\.)*")
  | (?P<chr>'(?:[^'\\\n]|\\.)+')
  | (?P<num>0[xX][0-9a-fA-F_]*(?:\.[0-9a-fA-F_]*)?(?:[pP][+-]?\d+)?[lLfFdD]?
           |0[bB][01_]+[lL]?
           |(?:\d[\d_]*(?:\.(?!\.)[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?[fFdDlL]?)
  | (?P<id>(?:[^\W\d]|\$)(?:\w|\$)*)
  | (?P<op>>>>=|<<=|>>=|->|::|\.\.\.|\+\+|--|&&|\|\||==|!=|<=|>=|[-+*/%&|^]=|[-+*/%&|^!~=<>?:;,.(){}\[\]@])
    """,
    re.S | re.X,
)
ID, OP, LIT, EOF = "id", "op", "lit", "eof"

_PRIMS = {"int", "long", "short", "byte", "char", "boolean", "float", "double", "void"}
_KW = {
    "abstract", "assert", "break", "case", "catch", "class", "const", "continue", "default", "do", "else", "enum",
    "extends", "final", "finally", "for", "goto", "if", "implements", "import", "instanceof", "interface", "native",
    "new", "package", "private", "protected", "public", "return", "static", "strictfp", "super", "switch",
    "synchronized", "this", "throw", "throws", "transient", "try", "volatile", "while", "true", "false", "null",
    "yield", "permits", "sealed",
}  # fmt: skip
_MODS = {
    "public", "private", "protected", "static", "final", "abstract", "native", "synchronized", "transient",
    "volatile", "strictfp", "default", "sealed",
}  # fmt: skip
_LOCAL_MODS = {"final", "abstract", "static", "strictfp", "sealed"}
_EXPR_KW = {
    "return",
    "throw",
    "case",
    "else",
    "yield",
    "assert",
    "do",
}  # a name after these is a call, not a decl
_ASSIGN = {"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", ">>>="}
_TYPE_TOKS = {".", ",", "?", "&", "[", "]", "<", ">", "extends", "super", "@"}
_LINT = re.compile(
    r"^(noinspection|CHECKSTYLE|NOPMD|NOSONAR|spotless:|@formatter|\$NON-NLS)"
)
_TIGHT_AFTER = {
    ".",
    ")",
    "]",
    ",",
    ";",
    "::",
}  # no space before these when the code breaks a line there
_TIGHT_BEFORE = {"(", "[", ".", "@", "::"}
_EXITS = {
    "return": "return",
    "throw": "raise",
    "break": "break",
    "continue": "continue",
}


def _short(s: str, n: int = MAX_TEXT) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _comment_lines(raw: str) -> list[str]:
    """The text lines of one comment, markers stripped."""
    if raw.startswith("//"):
        return [raw.lstrip("/").strip()]
    body = raw[3:-2] if raw.startswith("/**") else raw[2:-2]
    out = [re.sub(r"^\s*\*+", "", x).strip() for x in body.split("\n")]
    return [x for x in out if x]


def _javadoc(raw: str) -> str:
    """First paragraph of a Javadoc comment as plain text: stops at a blank line, <p> or the first @tag."""
    body = raw[3:-2]
    keep = []
    for x in body.split("\n"):
        x = re.sub(r"^\s*\*+", "", x).strip()
        if not x:
            if keep:
                break
            continue
        if x.startswith("@"):
            break
        keep.append(x)
    t = " ".join(keep)
    t = (
        re.split(r"<p\s*/?>|</p>", t, maxsplit=1, flags=re.I)[0]
        if t.lower().find("<p") > 0
        else t
    )
    t = re.sub(r"\{@(?:code|link|linkplain|literal|value)\s+([^}]*)\}", r"\1", t)
    t = re.sub(r"\{@\w+\}", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


class _Type:
    __slots__ = (
        "qual",
        "simple",
        "kind",
        "name_tok",
        "start_tok",
        "lbrace",
        "rbrace",
        "fields",
        "components",
    )

    def __init__(self, qual, simple, kind, name_tok, start_tok):
        self.qual, self.simple, self.kind = qual, simple, kind
        self.name_tok, self.start_tok = name_tok, start_tok
        self.lbrace = self.rbrace = 0
        self.fields: dict[str, str] = {}
        self.components: list[tuple[str, str]] = []


class _Fn:
    __slots__ = (
        "qual", "simple", "owner", "name_tok", "start_tok", "end_tok", "body", "params", "varargs", "ret", "ctor",
        "locals",
    )  # fmt: skip

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.locals: list[tuple[int, int]] = (
            []
        )  # token ranges of local classes (their methods are their own)


# ------------------------------------------------------------------------------------------- tokens + declarations
class _Unit:
    """One file: tokens, bracket pairs, comments, imports, and every type and method."""

    def __init__(self, src: str):
        self.src = src
        self._tokenize(src)
        self._match()
        self.pkg = ""
        self.imports: dict[str, str] = {}  # simple name -> fqn
        self.statics: dict[str, str] = (
            {}
        )  # statically imported member -> fqn of its class
        self.wild: list[str] = []
        self.types: dict[str, _Type] = {}
        self.funcs: list[_Fn] = []
        self.entries: list[tuple[str, object]] = []  # outline order
        self.methods: dict[tuple[str, str], list[_Fn]] = {}
        self.by_tok: dict[int, str] = {}  # a type's name token -> its qualified name
        self._used: dict[str, int] = {}
        self._unit()

    # ---------------------------------------------------------------- tokens
    def _tokenize(self, src: str) -> None:
        k, s, p, e, ln, cl = [], [], [], [], [], []
        comments = []  # (raw, line, col, endline, own_line, next token index)
        pos, n, line, lstart = 0, len(src), 1, 0
        match = _TOKEN.match
        while pos < n:
            m = match(src, pos)
            if m is None:
                raise ValueError(f"cannot read the code at line {line}")
            g, t, end = m.lastgroup, m.group(), m.end()
            if g == "ws":
                pass
            elif g in ("lc", "bc"):
                own = not src[lstart:pos].strip()
                nl = t.count("\n")
                if g == "bc" and own:
                    after = src.find("\n", end)
                    rest = src[end:] if after < 0 else src[end:after]
                    own = not rest.strip()
                comments.append((t, line, pos - lstart, line + nl, own, len(s)))
            else:
                k.append(ID if g == "id" else OP if g == "op" else LIT)
                s.append(t)
                p.append(pos)
                e.append(end)
                ln.append(line)
                cl.append(pos - lstart)
            nl = t.count("\n")
            if nl:
                line += nl
                lstart = pos + t.rfind("\n") + 1
            pos = end
        for _ in range(8):  # sentinels: look-ahead never runs off the end
            k.append(EOF)
            s.append("")
            p.append(n)
            e.append(n)
            ln.append(line)
            cl.append(0)
        self.k, self.s, self.p, self.e, self.ln, self.cl = k, s, p, e, ln, cl
        self.n = len(s) - 8
        self.full: dict[int, tuple[int, int, list[str]]] = (
            {}
        )  # end line -> (start line, col, text lines)
        self.docs: dict[int, str] = {}  # token index -> the Javadoc right before it
        for raw, line, col, endline, own, nxt in comments:
            if raw.startswith("/**") and len(raw) > 4:
                self.docs[nxt] = raw  # the last Javadoc before a token is its doc
            if not own:
                continue
            texts = [x for x in _comment_lines(raw) if not _LINT.match(x)]
            if texts:
                self.full[endline] = (line, col, texts)

    def _match(self) -> None:
        s, ln = self.s, self.ln
        m = [-1] * len(s)
        stack: list[int] = []
        pair = {")": "(", "]": "[", "}": "{"}
        for i in range(self.n):
            t = s[i]
            if t in ("(", "[", "{"):
                stack.append(i)
            elif t in pair:
                if not stack or s[stack[-1]] != pair[t]:
                    raise ValueError(f"unbalanced {t!r} at line {ln[i]}")
                j = stack.pop()
                m[i], m[j] = j, i
        if stack:
            raise ValueError(f"unclosed {s[stack[-1]]!r} at line {ln[stack[-1]]}")
        self.m = m

    def text(self, a: int, z: int, cap: int = 400) -> str:
        """Source text of tokens a..z-1, whitespace and comments collapsed to one space."""
        s, p, e = self.s, self.p, self.e
        if a >= z:
            return ""
        parts, size = [s[a]], len(s[a])
        for i in range(a + 1, z):
            if (
                p[i] > e[i - 1]
                and s[i] not in _TIGHT_AFTER
                and s[i - 1] not in _TIGHT_BEFORE
            ):
                parts.append(" ")
            parts.append(s[i])
            size += len(s[i]) + 1
            if size > cap:
                break
        return re.sub(r"\s+", " ", "".join(parts)).strip()

    # ---------------------------------------------------------------- skipping
    def skip_annotation(self, i: int) -> int:
        i += 1  # "@"
        while self.k[i] == ID and self.s[i + 1] == "." and self.k[i + 2] == ID:
            i += 2
        i += 1
        if self.s[i] == "(":
            i = self.m[i] + 1
        return i

    def skip_generic(self, i: int) -> int | None:
        """At `<`: the index after its closing `>` when what lies between reads as type arguments, else None."""
        s, k = self.s, self.k
        depth, j, lim = 0, i, min(i + 400, self.n)
        while j < lim:
            t = s[j]
            if t == "<":
                depth += 1
            elif t == ">":
                depth -= 1
                if depth == 0:
                    return j + 1
            elif t == "@":
                j = self.skip_annotation(j)
                continue
            elif k[j] != ID and t not in _TYPE_TOKS:
                return None
            j += 1
        return None

    def skip_type(self, i: int) -> int | None:
        s, k = self.s, self.k
        while s[i] == "@" and s[i + 1] != "interface":
            i = self.skip_annotation(i)
        if k[i] != ID or s[i] in _KW:
            return None
        i += 1
        while True:
            if s[i] == "<":
                j = self.skip_generic(i)
                if j is None:
                    return None
                i = j
            if s[i] == "." and k[i + 1] == ID and s[i + 1] not in _KW:
                i += 2
                continue
            if s[i] == "." and s[i + 1] == "@":
                i = self.skip_annotation(i + 1)
                continue
            break
        while True:
            if s[i] == "@":
                i = self.skip_annotation(i)
            elif s[i] == "[" and s[i + 1] == "]":
                i += 2
            else:
                break
        if s[i] == "...":
            i += 1
        return i

    def raw_type(self, a: int, z: int) -> str:
        """The type in tokens a..z-1 as a dotted name for lookups: generics, arrays and annotations dropped."""
        s, k = self.s, self.k
        out, i = [], a
        while i < z:
            if s[i] == "@":
                i = self.skip_annotation(i)
                continue
            if s[i] == "final":
                i += 1
                continue
            if k[i] == ID:
                out.append(s[i])
                if s[i + 1] != ".":
                    break
                i += 2
                continue
            break
        name = ".".join(out)
        return "" if name in _PRIMS or name == "var" else name

    def find(self, a: int, z: int, targets) -> int:
        """First token in a..z-1 (outside brackets) whose text is in targets, else z."""
        s, m = self.s, self.m
        i = a
        while i < z:
            t = s[i]
            if t in targets:
                return i
            i = m[i] + 1 if t in ("(", "[", "{") else i + 1
        return z

    def skip_stmt(self, i: int, limit: int) -> int:
        s, m = self.s, self.m
        while i < limit:
            t = s[i]
            if t == ";":
                return i + 1
            if t == "{":
                return m[i] + 1
            i = m[i] + 1 if t in ("(", "[") else i + 1
        return limit

    def modifiers(self, i: int) -> int:
        s = self.s
        while True:
            if s[i] == "@" and s[i + 1] != "interface":
                i = self.skip_annotation(i)
            elif s[i] in _MODS:
                i += 1
            elif s[i] == "non" and s[i + 1] == "-" and s[i + 2] == "sealed":
                i += 3
            else:
                return i

    def is_record(self, i: int) -> bool:
        return (
            self.s[i] == "record"
            and self.k[i + 1] == ID
            and self.s[i + 2] in ("(", "<")
        )

    def is_type_kw(self, i: int) -> bool:
        s = self.s
        return (
            (s[i] in ("class", "interface", "enum") and self.k[i + 1] == ID)
            or (s[i] == "@" and s[i + 1] == "interface")
            or self.is_record(i)
        )

    def unique(self, base: str) -> str:
        c = self._used.get(base, 0) + 1
        self._used[base] = c
        return base if c == 1 else f"{base}~{c}"

    # ---------------------------------------------------------------- declarations
    def _unit(self) -> None:
        s, i = self.s, 0
        while i < self.n:
            t = s[i]
            if t == "package":
                j = self.find(i, self.n, (";",))
                self.pkg = self.text(i + 1, j).replace(" ", "")
                i = j + 1
            elif t == "import":
                j = self.find(i, self.n, (";",))
                static = s[i + 1] == "static"
                name = self.text(i + 2 if static else i + 1, j).replace(" ", "")
                if name.endswith(".*"):
                    if not static:
                        self.wild.append(name[:-2])
                elif "." in name:
                    head, last = name.rsplit(".", 1)
                    if static:
                        self.statics.setdefault(last, head)
                    else:
                        self.imports[last] = name
                i = j + 1
            elif t == ";":
                i += 1
            elif t == "module" or (t == "open" and s[i + 1] == "module"):
                return  # module-info.java: no types
            else:
                j = self.modifiers(i)
                if self.is_type_kw(j):
                    i = self.type_decl(i, j, None, self.n)
                else:
                    i = max(self.skip_stmt(j, self.n), i + 1)

    def type_decl(self, start: int, i: int, prefix: str | None, limit: int) -> int:
        s, m = self.s, self.m
        if s[i] == "@":
            kind, i = "annotation", i + 2
        else:
            kind, i = s[i], i + 1
        name_tok = i
        simple = s[i]
        qual = self.unique(f"{prefix}.{simple}" if prefix else simple)
        typ = _Type(qual, simple, kind, name_tok, start)
        self.types[qual] = typ
        self.by_tok[name_tok] = qual
        self.entries.append(("class", typ))
        i += 1
        if s[i] == "<":
            i = self.skip_generic(i) or i + 1
        if kind == "record" and s[i] == "(":
            typ.components = self.params(i)[0]
            i = m[i] + 1
        while i < limit and s[i] != "{":
            if s[i] == ";":  # no body: not a type we can read
                typ.lbrace = typ.rbrace = i
                return i + 1
            i = m[i] + 1 if s[i] in ("(", "[") else i + 1
        if i >= limit:
            raise ValueError(f"no body for {simple} at line {self.ln[name_tok]}")
        typ.lbrace, typ.rbrace = i, m[i]
        for t, nm in typ.components:
            typ.fields[nm] = t
        self.class_body(typ, i + 1, m[i])
        return m[i] + 1

    def class_body(self, typ: _Type, a: int, b: int) -> None:
        s, i = self.s, a
        if typ.kind == "enum":
            i = self.enum_constants(typ, i, b)
        while i < b:
            if s[i] == ";":
                i += 1
                continue
            i = max(self.member(i, typ, b), i + 1)

    def enum_constants(self, typ: _Type, i: int, b: int) -> int:
        s, k, m = self.s, self.k, self.m
        while i < b:
            if s[i] == ";":
                return i + 1
            if s[i] == ",":
                i += 1
                continue
            start = i
            i = self.modifiers(i)
            if k[i] != ID:
                return i
            name_tok = i
            i += 1
            if s[i] == "(":
                i = m[i] + 1
            if s[i] == "{":  # a constant with its own body: an anonymous class
                qual = self.unique(f"{typ.qual}.{s[name_tok]}")
                sub = _Type(qual, s[name_tok], "class", name_tok, start)
                sub.lbrace, sub.rbrace = i, m[i]
                self.types[qual] = sub
                self.by_tok[name_tok] = qual
                self.entries.append(("class", sub))
                self.class_body(sub, i + 1, m[i])
                i = m[i] + 1
            elif s[i] not in (",", ";", "}") and i < b:
                return i  # not a constant list after all
        return i

    def member(self, i: int, typ: _Type, b: int) -> int:
        s, k = self.s, self.k
        start = i
        i = self.modifiers(i)
        if self.is_type_kw(i):
            return self.type_decl(start, i, typ.qual, b)
        if s[i] == "{":  # static or instance initializer: not drawn
            return self.m[i] + 1
        if s[i] == "<":
            j = self.skip_generic(i)
            if j is None:
                return self.skip_stmt(i, b)
            i = j
        if k[i] == ID and s[i] == typ.simple and s[i + 1] == "(":
            return self.method(start, i, typ, None, b)
        if typ.kind == "record" and s[i] == typ.simple and s[i + 1] == "{":
            return self.method(start, i, typ, None, b, compact=True)
        t = self.skip_type(i)
        if t is None or k[t] != ID:
            return self.skip_stmt(i, b)
        if s[t + 1] == "(":
            return self.method(start, t, typ, (i, t), b)
        return self.field(i, t, typ, b)

    def field(self, i: int, t: int, typ: _Type, b: int) -> int:
        s, k, m = self.s, self.k, self.m
        raw = self.raw_type(i, t)
        typ.fields.setdefault(s[t], raw)
        j = t + 1
        while j < b and s[j] != ";":
            if s[j] in ("(", "[", "{"):
                j = m[j] + 1
                continue
            if s[j] == "," and k[j + 1] == ID and s[j + 2] in ("=", ",", ";", "["):
                typ.fields.setdefault(s[j + 1], raw)
            j += 1
        return j + 1

    def params(self, lp: int) -> tuple[list[tuple[str, str]], bool]:
        """The parameters between `(` at lp and its `)`: [(type for lookups, name)], and whether the last is varargs."""
        s, k, m = self.s, self.k, self.m
        rp = m[lp]
        out, varargs = [], False
        parts, a, angle, i = [], lp + 1, 0, lp + 1
        while i < rp:
            t = s[i]
            if t in ("(", "[", "{"):
                i = m[i] + 1
                continue
            if t == "<":
                angle += 1
            elif t == ">":
                angle -= 1
            elif t == "," and angle <= 0:
                parts.append((a, i))
                a = i + 1
            i += 1
        if a < rp:
            parts.append((a, rp))
        for a, z in parts:
            j = z - 1
            while j > a and s[j] == "]" and s[j - 1] == "[":
                j -= 2
            if k[j] != ID or s[j] == "this":
                continue
            varargs = any(s[x] == "..." for x in range(a, j))
            out.append((self.raw_type(a, j), s[j]))
        return out, varargs

    def method(
        self, start: int, name_i: int, typ: _Type, ret, b: int, compact: bool = False
    ) -> int:
        s, m = self.s, self.m
        simple = s[name_i]
        if compact:
            params, varargs, i = list(typ.components), False, name_i + 1
        else:
            params, varargs = self.params(name_i + 1)
            i = m[name_i + 1] + 1
        while s[i] == "[" and s[i + 1] == "]":
            i += 2
        if s[i] == "throws":
            while i < b and s[i] not in ("{", ";"):
                i += 1
        body = None
        if s[i] == "{":
            body, end_tok, nxt = (i, m[i]), m[i], m[i] + 1
        elif s[i] == ";":
            end_tok, nxt = i, i + 1
        else:  # `default <value>;` in an annotation type, or something we do not read
            nxt = self.skip_stmt(i, b)
            end_tok = nxt - 1
        f = _Fn(
            qual=self.unique(f"{typ.qual}.{simple}"),
            simple=simple,
            owner=typ.qual,
            name_tok=name_i,
            start_tok=start,
            end_tok=end_tok,
            body=body,
            params=params,
            varargs=varargs,
            ret=self.text(ret[0], ret[1], 120) if ret else "",
            ctor=ret is None,
        )
        self.funcs.append(f)
        self.entries.append(("function", f))
        self.methods.setdefault((typ.qual, simple), []).append(f)
        if body:
            self.local_classes(f, body[0] + 1, body[1])
        return nxt

    def local_classes(self, f: _Fn, a: int, b: int) -> None:
        s, i = self.s, a
        while i < b:
            if s[i - 1] != "." and s[i] != "@" and self.is_type_kw(i):
                st = i
                while s[st - 1] in _LOCAL_MODS:
                    st -= 1
                j = self.type_decl(st, i, f.qual, b)
                f.locals.append((st, j - 1))
                i = j
                continue
            i += 1

    # ---------------------------------------------------------------- outline
    def outline(self) -> list[dict]:
        ln, out = self.ln, []
        for kind, x in self.entries:
            end = ln[x.rbrace] if kind == "class" else ln[x.end_tok]
            start = ln[x.start_tok]
            out.append(
                {
                    "name": x.qual,
                    "kind": kind,
                    "line": ln[x.name_tok],
                    "start": start,
                    "end": end,
                    "lines": end - start + 1,
                    "doc": self.doc(x.start_tok)[:200],
                }
            )
        return out

    def doc(self, tok: int) -> str:
        raw = self.docs.get(tok)
        return _javadoc(raw) if raw else ""


@lru_cache(maxsize=8)
def _unit(src: str) -> _Unit:
    try:
        return _Unit(src)
    except RecursionError:
        raise ValueError("the code nests too deeply to read") from None
    except IndexError:
        raise ValueError("cannot read the code") from None


# ------------------------------------------------------------------------------------------------------- calls
class _Calls:
    """Turns call sites inside one method into chips: same-file methods and repo types (via find_type) link on."""

    def __init__(self, u: _Unit, f: _Fn, find_type: FindType | None):
        self.u, self.f, self.find = u, f, find_type
        self._found: dict[str, tuple[str, str] | None] = {}
        chain, q = [], f.owner
        while (
            q
        ):  # the enclosing types, innermost first (a local class's method also sees the outer class)
            if q in u.types:
                chain.append(q)
            q = q.rsplit(".", 1)[0] if "." in q else ""
        self.chain = chain
        self.vars: dict[str, str] = {nm: t for t, nm in f.params}
        if f.body:
            self._locals(f.body[0] + 1, f.body[1])

    def _locals(self, a: int, b: int) -> None:
        """Declared local variables (and patterns, catch and for variables) with their type: `Foo x` anywhere."""
        u, s, k = self.u, self.u.s, self.u.k
        for i in range(a, b):
            if k[i] != ID or s[i] in _KW or s[i - 1] == ".":
                continue
            t = u.skip_type(i)
            if (
                t is not None
                and k[t] == ID
                and s[t] not in _KW
                and s[t + 1] not in ("(", ".")
            ):
                raw = u.raw_type(i, t)
                if raw:
                    self.vars.setdefault(s[t], raw)

    # ---------------------------------------------------------------- types
    def _lookup(self, fqn: str) -> tuple[str, str] | None:
        """(repo path, type name inside that file) for a dotted type name; `a.b.Outer.Inner` finds Outer's file."""
        if fqn in self._found:
            return self._found[fqn]
        got, segs = None, fqn.split(".")
        if self.find:
            for n in range(len(segs), 0, -1):
                if not segs[n - 1][:1].isupper():
                    break
                path = self.find(".".join(segs[:n]))
                if path:
                    top = n - 1  # the file's own top-level type
                    got = (path, ".".join(segs[top:]))
                    break
        self._found[fqn] = got
        return got

    def _local_type(self, simple: str) -> str | None:
        types = self.u.types
        for c in [self.f.qual] + self.chain:
            if f"{c}.{simple}" in types:
                return f"{c}.{simple}"
            if c in types and types[c].simple == simple:
                return c
        return simple if simple in types else None

    def type_ref(self, raw: str):
        """("local", qual) for a type of this file, ("ext", path, qual in that file), or None."""
        if not raw:
            return None
        segs = raw.split(".")
        q = self._local_type(segs[0])
        if q:
            full = ".".join([q] + segs[1:])
            return ("local", full) if full in self.u.types else None
        if not segs[0][:1].isupper():
            r = self._lookup(raw)  # fully qualified
            return ("ext",) + r if r else None
        u, rest = self.u, ("." + ".".join(segs[1:])) if len(segs) > 1 else ""
        if (
            segs[0] in u.imports
        ):  # a single-type import is the only meaning of that name
            cands = [u.imports[segs[0]]]
        else:
            cands = [f"{u.pkg}.{segs[0]}" if u.pkg else segs[0]] + [
                f"{w}.{segs[0]}" for w in u.wild
            ]
        for c in cands:
            r = self._lookup(c + rest)
            if r:
                return ("ext",) + r
        return None

    # ---------------------------------------------------------------- methods
    def _nargs(self, lp: int) -> int:
        u, s, k, m = self.u, self.u.s, self.u.k, self.u.m
        z = m[lp]
        if z == lp + 1:
            return 0
        n, i = 1, lp + 1
        while i < z:
            t = s[i]
            if t in ("(", "[", "{"):
                i = m[i] + 1
                continue
            if t == "<" and k[i - 1] == ID and s[i - 1][:1].isupper():
                j = u.skip_generic(i)
                if j:
                    i = j
                    continue
            if t == ",":
                n += 1
            i += 1
        return n

    @staticmethod
    def _pick(fns: list[_Fn], nargs: int) -> _Fn:
        for f in fns:
            if len(f.params) == nargs and not f.varargs:
                return f
        for f in fns:
            if f.varargs and nargs >= len(f.params) - 1:
                return f
        return fns[0]

    def _method(self, cls: str, name: str, lp: int) -> str | None:
        fns = self.u.methods.get((cls, name))
        return self._pick(fns, self._nargs(lp)).qual if fns else None

    def _on_type(self, ref, m: str, name: str, lp: int) -> dict | None:
        if ref is None:
            return None
        if ref[0] == "local":
            q = self._method(ref[1], m, lp)
            return {"name": name, "fn": q} if q else None
        return {"name": name, "path": ref[1], "fn": f"{ref[2]}.{m}"}

    def _var_type(self, x: str) -> str | None:
        if x in self.vars:
            return self.vars[x]
        for c in self.chain:
            t = self.u.types[c].fields.get(x)
            if t is not None:
                return t
        return None

    def _field_type(self, x: str) -> str | None:
        for c in self.chain:
            t = self.u.types[c].fields.get(x)
            if t is not None:
                return t
        return None

    def at(self, i: int) -> dict | None:
        """The call starting at token i (`new T(`, `foo(`, `x.foo(`, `T.foo(`, `this.x.foo(`), resolved, or None."""
        u, s, k = self.u, self.u.s, self.u.k
        if s[i] == "new":
            j, names = i + 1, []
            while s[j] == "@":
                j = u.skip_annotation(j)
            while k[j] == ID and s[j] not in _KW:
                names.append(s[j])
                if s[j + 1] == "." and k[j + 2] == ID:
                    j += 2
                    continue
                j += 1
                break
            if s[j] == "<":
                j = u.skip_generic(j) or j
            if not names or s[j] != "(" or names[-1] in _PRIMS:
                return None
            raw = ".".join(names)
            ref = self.type_ref(raw)
            if ref is None:
                return None
            if ref[0] == "local":
                q = self._method(ref[1], u.types[ref[1]].simple, j)
                return {"name": f"new {raw}", "fn": q} if q else None
            return {
                "name": f"new {raw}",
                "path": ref[1],
                "fn": f"{ref[2]}.{ref[2].rsplit('.', 1)[-1]}",
            }
        if (
            k[i] != ID
            or s[i + 1] != "("
            or (s[i] in _KW and s[i] != "this")
            or s[i] in _PRIMS
        ):
            return None
        name, lp, p = s[i], i + 1, i - 1
        if s[p] == ">":  # `this.<T>foo(`, or a comparison
            d, q = 0, p
            while q > max(p - 60, 0):
                if s[q] == ">":
                    d += 1
                elif s[q] == "<":
                    d -= 1
                    if d == 0:
                        break
                elif k[q] != ID and s[q] not in _TYPE_TOKS:
                    q = -1
                    break
                q -= 1
            if q > 0 and d == 0 and s[q] == "<":
                if s[q - 1] == ".":
                    p = q - 1
                elif k[q - 1] == ID:
                    return None  # `List<X> foo(`: a declaration
        if s[p] in ("new", "@", "::"):
            return None
        if s[p] == "]" and s[p - 1] == "[":
            return None
        if k[p] == ID and s[p] not in _EXPR_KW:
            return None  # `void foo(`: a method declared in an anonymous or local class
        if s[p] != ".":
            if name == "this":
                if not self.chain:
                    return None
                q = self._method(self.chain[0], u.types[self.chain[0]].simple, lp)
                return {"name": "this", "fn": q} if q else None
            for c in self.chain:
                q = self._method(c, name, lp)
                if q:
                    return {"name": name, "fn": q}
            if name in u.statics:
                r = self._lookup(f"{u.statics[name]}")
                if r:
                    return {"name": name, "path": r[0], "fn": f"{r[1]}.{name}"}
            return None
        r = p - 1
        if k[r] != ID:
            return None
        if s[r - 1] != ".":
            x = s[r]
            if x == "this":
                for c in self.chain:
                    q = self._method(c, name, lp)
                    if q:
                        return {"name": name, "fn": q}
                return None
            if x == "super" or x in _KW:
                return None
            t = self._var_type(x)
            if t is not None:
                return self._on_type(self.type_ref(t), name, f"{x}.{name}", lp)
            if (
                x[:1].isupper() and x not in u.statics
            ):  # a statically imported constant is no type
                return self._on_type(self.type_ref(x), name, f"{x}.{name}", lp)
            return None
        a = r - 2
        if k[a] == ID and s[a - 1] != ".":
            x, y = s[a], s[r]
            if x == "this":
                t = self._field_type(y)
                return (
                    self._on_type(self.type_ref(t), name, f"{y}.{name}", lp)
                    if t
                    else None
                )
            if x[:1].isupper() and y[:1].isupper() and x not in self.vars:
                return self._on_type(
                    self.type_ref(f"{x}.{y}"), name, f"{x}.{y}.{name}", lp
                )
        return None

    def sites(self, a: int, b: int, skip=()):
        """Resolved calls in tokens a..b-1, in order; ranges in skip are left out (local classes)."""
        s, i = self.u.s, a
        skip = sorted(skip)
        while i < b:
            if skip and i == skip[0][0]:
                i = skip.pop(0)[1] + 1
                continue
            if (s[i + 1] == "(" or s[i] == "new") and self.u.k[i] == ID:
                c = self.at(i)
                if c:
                    yield i, c
            i += 1

    def of(self, ranges) -> list[dict]:
        out, seen = [], set()
        for a, z in ranges:
            for _, c in self.sites(a, z):
                if c["name"] not in seen:
                    seen.add(c["name"])
                    out.append(c)
                    if len(out) >= 8:
                        return out
        return out


# ------------------------------------------------------------------------------------------------- statements
class _Stmts:
    """Statements of a method body: dicts with "t" (kind), "i" (first token), "j" (last token) and parts."""

    def __init__(self, u: _Unit):
        self.u = u

    def block(self, a: int, b: int) -> list[dict]:
        out, i = [], a
        while i < b:
            st, j = self.stmt(i, b)
            if st is not None:
                out.append(st)
            i = max(j, i + 1)
        return out

    def stmt(self, i: int, b: int) -> tuple[dict | None, int]:
        st, j = self._stmt(i, b)
        if st is not None:
            st.setdefault("i", i)
            st["j"] = max(j - 1, st["i"])
        return st, j

    def _stmt(self, i: int, b: int) -> tuple[dict | None, int]:
        u = self.u
        s, k, m = u.s, u.k, u.m
        t = s[i]
        if t == ";":
            return None, i + 1
        if t == "{":
            return {"t": "block", "stmts": self.block(i + 1, m[i])}, m[i] + 1
        if (
            k[i] == ID and s[i + 1] == ":" and t not in ("default", "case")
        ):  # a label: the statement it labels
            inner, j = self.stmt(i + 2, b)
            return inner, j
        if t == "if" and s[i + 1] == "(":
            return self._if(i, b)
        if t == "for" and s[i + 1] == "(":
            lp, rp = i + 1, m[i + 1]
            body, j = self.stmt(rp + 1, b)
            semi = u.find(lp + 1, rp, (";",))
            if semi < rp:
                semi2 = u.find(semi + 1, rp, (";",))
                st = {
                    "t": "for",
                    "init": (lp + 1, semi),
                    "cond": (semi + 1, semi2),
                    "upd": (semi2 + 1, rp),
                }
            else:
                colon = u.find(lp + 1, rp, (":",))
                st = {"t": "foreach", "var": (lp + 1, colon), "iter": (colon + 1, rp)}
            st["body"] = body
            return st, j
        if t == "while" and s[i + 1] == "(":
            body, j = self.stmt(m[i + 1] + 1, b)
            return {"t": "while", "cond": (i + 2, m[i + 1]), "body": body}, j
        if t == "do":
            body, j = self.stmt(i + 1, b)
            if s[j] == "while" and s[j + 1] == "(":
                cond, j = (j + 2, m[j + 1]), m[j + 1] + 1
                if s[j] == ";":
                    j += 1
            else:
                cond = (j, j)
            return {"t": "dowhile", "cond": cond, "body": body}, j
        if t == "try" and s[i + 1] in ("{", "("):
            return self._try(i, b)
        if t == "switch" and s[i + 1] == "(" and s[m[i + 1] + 1] == "{":
            return self._switch(i, b)
        if t == "synchronized" and s[i + 1] == "(" and s[m[i + 1] + 1] == "{":
            lb = m[i + 1] + 1
            return {
                "t": "sync",
                "lock": (i + 2, m[i + 1]),
                "stmts": self.block(lb + 1, m[lb]),
            }, m[lb] + 1
        if t in _EXITS:
            semi = u.find(i + 1, b, (";",))
            return {"t": t, "value": (i + 1, semi)}, semi + 1
        if (
            t == "yield"
            and s[i + 1] not in ("=", ".", "[", "(", "++", "--", ")", ";", ",")
            and s[i + 1][-1:] != "="
        ):
            semi = u.find(i + 1, b, (";",))
            return {"t": "simple", "a": i, "z": semi}, semi + 1
        j0 = i
        while s[j0] == "@" or s[j0] in _LOCAL_MODS:
            j0 = u.skip_annotation(j0) if s[j0] == "@" else j0 + 1
        if u.is_type_kw(j0) and s[j0] != "@":
            lb = j0
            while lb < b and s[lb] != "{":
                lb = m[lb] + 1 if s[lb] in ("(", "[") else lb + 1
            end = m[lb] if lb < b else b - 1
            return {"t": "def", "name": s[j0 + 1], "tok": j0 + 1}, end + 1
        semi = u.find(i, b, (";",))
        return {"t": "simple", "a": i, "z": semi}, semi + 1

    def _if(self, i: int, b: int):
        s, m = self.u.s, self.u.m
        arms, els, j = [], None, i
        while True:
            lp = i + 1
            body, j = self.stmt(m[lp] + 1, b)
            arms.append({"cond": (lp + 1, m[lp]), "body": body, "tok": i})
            if s[j] == "else" and j < b:
                if s[j + 1] == "if" and s[j + 2] == "(":
                    i = j + 1
                    continue
                els, j = self.stmt(j + 1, b)
            return {"t": "if", "arms": arms, "else": els}, j

    def _try(self, i: int, b: int):
        u = self.u
        s, k, m = u.s, u.k, u.m
        j, res = i + 1, []
        if s[j] == "(":
            a, rp = j + 1, m[j]
            while a < rp:
                semi = u.find(a, rp, (";",))
                if semi > a:
                    res.append(
                        {"t": "simple", "a": a, "z": semi, "i": a, "j": semi - 1}
                    )
                a = semi + 1
            j = rp + 1
        if s[j] != "{":
            return {"t": "simple", "a": i, "z": j}, j
        body = res + self.block(j + 1, m[j])
        j = m[j] + 1
        handlers, fin = [], None
        while s[j] == "catch" and s[j + 1] == "(":
            lp, rp = j + 1, m[j + 1]
            name = rp - 1
            a = lp + 1
            while s[a] == "final" or s[a] == "@":
                a = u.skip_annotation(a) if s[a] == "@" else a + 1
            typ = u.text(a, name if k[name] == ID else rp, 120)
            hb = rp + 1
            if s[hb] != "{":
                break
            handlers.append({"type": typ, "tok": j, "stmts": self.block(hb + 1, m[hb])})
            j = m[hb] + 1
        if s[j] == "finally" and s[j + 1] == "{":
            fin = self.block(j + 2, m[j + 1])
            j = m[j + 1] + 1
        return {"t": "try", "body": body, "handlers": handlers, "finally": fin}, j

    def _switch(self, i: int, b: int):
        u = self.u
        s, m = u.s, u.m
        lp = i + 1
        lb = m[lp] + 1
        rb = m[lb]
        groups, cur, j = [], None, lb + 1
        while j < rb:
            if s[j] == "case" or (s[j] == "default" and s[j + 1] in (":", "->")):
                c = u.find(j + 1, rb, (":", "->"))
                label = "default" if s[j] == "default" else u.text(j + 1, c, 200)
                if s[c] == "->":
                    if s[c + 1] == "{":
                        body, nxt = self.block(c + 2, m[c + 1]), m[c + 1] + 1
                    else:
                        st, nxt = self.stmt(c + 1, rb)
                        body = [st] if st else []
                    groups.append(
                        {"labels": [label], "tok": j, "stmts": body, "arrow": True}
                    )
                    cur, j = None, nxt
                    continue
                if cur is not None and not cur["stmts"]:
                    cur["labels"].append(label)
                else:
                    cur = {"labels": [label], "tok": j, "stmts": [], "arrow": False}
                    groups.append(cur)
                j = c + 1
                continue
            st, nxt = self.stmt(j, rb)
            if cur is None:
                cur = {"labels": ["default"], "tok": j, "stmts": [], "arrow": False}
                groups.append(cur)
            if st is not None:
                cur["stmts"].append(st)
            j = max(nxt, j + 1)
        return {"t": "switch", "subject": (lp + 1, m[lp]), "groups": groups}, rb + 1


# ------------------------------------------------------------------------------------------------------- body
def _flat(stmts) -> list[dict]:
    """Bare `{ … }` blocks inline their statements."""
    out = []
    for st in stmts or []:
        if st is None:
            continue
        if st["t"] == "block":
            out += _flat(st["stmts"])
        else:
            out.append(st)
    return out


def _as_list(st) -> list[dict]:
    return _flat([st]) if st is not None else []


class _Body:
    def __init__(self, u: _Unit, calls: _Calls, qual: str):
        self.u, self.calls, self.qual = u, calls, qual

    def line(self, i: int) -> int:
        return self.u.ln[i]

    def text(self, r, n: int = MAX_TEXT) -> str:
        return _short(self.u.text(r[0], r[1], n + 40), n)

    def note(self, line: int, col: int | None = None) -> dict | None:
        """The comments directly above `line` at the statement's own column."""
        full, got, i = self.u.full, [], line - 1
        while i in full and (col is None or full[i][1] == col):
            got = full[i][2] + got
            i = full[i][0] - 1
        if not got:
            return None
        return flow.heading(got)

    def note_of(self, st: dict) -> dict | None:
        return self.note(self.line(st["i"]), self.u.cl[st["i"]])

    # ---------------------------------------------------------------- simple statements
    def _target(self, a: int, z: int) -> str:
        u = self.u
        if z > a and u.s[z - 1] == "]" and u.m[z - 1] > a:
            return _short(re.sub(r"^this\.", "", u.text(a, u.m[z - 1], 60)), 40) + "[…]"
        return _short(re.sub(r"^this\.", "", u.text(a, z, 60)), 40)

    def classify(self, st: dict) -> tuple[str, object]:
        u = self.u
        s, k, m = u.s, u.k, u.m
        a, z = st["a"], st["z"]
        if a >= z:
            return "none", None
        if s[a] == "yield":
            return "yield", _short(u.text(a + 1, z, 120), 80) or "nothing"
        if s[a] == "assert":
            return "assert", _short(u.text(a + 1, u.find(a + 1, z, (":",)), 120), 80)
        d = a
        while s[d] == "@" or s[d] == "final":
            d = u.skip_annotation(d) if s[d] == "@" else d + 1
        t = u.skip_type(d)
        if (
            t is not None
            and t < z
            and k[t] == ID
            and s[t] not in _KW
            and (t + 1 == z or s[t + 1] in ("=", ",", "["))
        ):
            names, j = [s[t]], t + 1
            while j < z:
                if s[j] in ("(", "[", "{"):
                    j = m[j] + 1
                    continue
                if (
                    s[j] == ","
                    and k[j + 1] == ID
                    and (j + 2 >= z or s[j + 2] in ("=", ",", "["))
                ):
                    names.append(s[j + 1])
                j += 1
            return "sets", names
        eq = u.find(a, z, _ASSIGN | {"->"})
        if eq < z and s[eq] != "->":
            return "sets", [self._target(a, eq)]
        if s[a] in ("++", "--"):
            return "sets", [self._target(a + 1, z)]
        if s[z - 1] in ("++", "--"):
            return "sets", [self._target(a, z - 1)]
        if s[a] == "new":
            return "calls", ("new " + u.raw_type(a + 1, z)).strip()
        if s[z - 1] == ")" and k[m[z - 1] - 1] == ID:
            callee = u.text(a, m[z - 1], 120)
            callee = re.sub(r"\.\s*<[^()]*?>\s*", ".", re.sub(r"\bthis\.", "", callee))
            return "calls", _short(callee, 60)
        return "other", _short(u.text(a, z, 120), 80)

    def summary(self, run: list[dict]) -> str:
        sets, calls, other = [], [], []
        for st in run:
            kind, v = self.classify(st)
            if kind == "sets":
                sets += v
            elif kind == "calls":
                calls.append(v)
            elif kind == "yield":
                other.append("yields " + v)
            elif kind == "assert":
                other.append("asserts " + v)
            elif kind == "other":
                other.append(v)

        def lst(xs: list[str]) -> str:
            xs = list(dict.fromkeys(xs))
            return ", ".join(xs[:6]) + (f" +{len(xs) - 6} more" if len(xs) > 6 else "")

        parts = (
            (["sets " + lst(sets)] if sets else [])
            + (["calls " + lst(calls)] if calls else [])
            + other
        )
        return "; ".join(parts)

    # ---------------------------------------------------------------- blocks
    def exit_of(self, st: dict) -> dict:
        k = _EXITS[st["t"]]
        a, z = st["value"]
        v = self.text((a, z), 100) if k in ("return", "raise") and z > a else ""
        return {
            "k": k,
            "line": self.line(st["i"]),
            "end": self.line(st["j"]),
            "value": v
            or {"return": "nothing", "raise": "the same error again"}.get(k, ""),
            "calls": self.calls.of([(a, z)]) if k in ("return", "raise") else [],
        }

    def branch(
        self, cond, body: list[dict], line: int, note_line, col: int = 0
    ) -> dict:
        b = {
            "cond": self.text(cond) if cond is not None else "",
            "line": line,
            "note": self.note(note_line, col) if note_line else None,
            "calls": self.calls.of([cond]) if cond is not None else [],
        }
        if len(body) == 1 and body[0]["t"] in _EXITS:
            b["exit"] = self.exit_of(body[0])
            b["body"] = []
        else:
            b["body"] = self.blocks(body)
        return b

    def blocks(self, stmts: list[dict]) -> list[dict]:
        out: list[dict] = []
        run: list[dict] = []
        u = self.u

        def flush():
            if not run:
                return
            text = self.summary(run)
            if text:
                codes = [_short(u.text(x["a"], x["z"], 140), 100) for x in run]
                out.append(
                    {
                        "k": "do",
                        "line": self.line(run[0]["i"]),
                        "end": self.line(run[-1]["j"]),
                        "text": text,
                        "code": (
                            "; ".join(codes)
                            if len(run) <= 2 and sum(len(c) for c in codes) <= 100
                            else ""
                        ),
                        "calls": self.calls.of([(x["a"], x["z"]) for x in run]),
                        "note": self.note_of(run[0]),
                    }
                )
            run.clear()

        for st in _flat(stmts):
            if st["t"] == "simple":
                if run and self.note_of(st):
                    flush()  # a commented statement starts a new box
                run.append(st)
                continue
            flush()
            out.append(self.block(st))
        flush()
        return out

    def block(self, st: dict) -> dict:
        u = self.u
        t, i = st["t"], st["i"]
        base = {
            "line": self.line(i),
            "end": self.line(st["j"]),
            "note": self.note_of(st),
        }
        if t in _EXITS:
            return {**self.exit_of(st), "note": base["note"]}
        if t == "if":
            col = u.cl[i]
            branches = []
            for n, arm in enumerate(st["arms"]):
                ln = self.line(arm["tok"])
                branches.append(
                    self.branch(arm["cond"], _as_list(arm["body"]), ln, ln, col)
                )
            els = None
            if st["else"] is not None:
                body = _as_list(st["else"])
                els = self.branch(
                    None, body, self.line(body[0]["i"]) if body else base["end"], None
                )
            return {**base, "note": None, "k": "if", "branches": branches, "else": els}
        if t in ("for", "foreach", "while", "dowhile"):
            if t == "foreach":
                va, vz = st["var"]
                var = u.s[vz - 1] if vz > va else "item"
                head, rng = f"for each {var} in {self.text(st['iter'], 100)}", [
                    st["iter"]
                ]
            elif t == "for":
                cond = self.text(st["cond"], 120)
                head, rng = ("for " + cond) if cond else "while True", [
                    st["init"],
                    st["cond"],
                    st["upd"],
                ]
            else:
                cond = self.text(st["cond"], 120)
                head = (
                    "while True"
                    if cond == "true"
                    else ("while " if t == "while" else "do … while ") + cond
                )
                rng = [st["cond"]]
            return {
                **base,
                "k": "loop",
                "head": head,
                "calls": self.calls.of(rng),
                "body": self.blocks(_as_list(st["body"])),
                "else": None,
            }
        if t == "sync":
            return {
                **base,
                "k": "with",
                "head": "synchronized " + self.text(st["lock"], 80),
                "calls": self.calls.of([st["lock"]]),
                "body": self.blocks(st["stmts"]),
            }
        if t == "try":
            return {
                **base,
                "k": "try",
                "body": self.blocks(st["body"]),
                "handlers": [
                    {
                        "type": h["type"] or "any error",
                        "line": self.line(h["tok"]),
                        "body": self.blocks(h["stmts"]),
                    }
                    for h in st["handlers"]
                ],
                "else": None,
                "finally": self.blocks(st["finally"]) if st["finally"] else None,
            }
        if t == "switch":
            branches = []
            for g in st["groups"]:
                body = _flat(g["stmts"])
                if (
                    not g["arrow"]
                    and body
                    and body[-1]["t"] == "break"
                    and body[-1]["value"][1] == body[-1]["value"][0]
                ):
                    body = body[:-1]  # `break;` ends the switch, not a loop
                labels = [x for x in g["labels"] if x != "default"]
                cond = "case " + ", ".join(g["labels"]) if labels else "default"
                ln = self.line(g["tok"])
                br = self.branch(None, body, ln, ln, u.cl[g["tok"]])
                branches.append(br | {"cond": _short(cond, 100)})
            return {
                **base,
                "k": "match",
                "subject": self.text(st["subject"], 100),
                "calls": self.calls.of([st["subject"]]),
                "branches": branches,
            }
        if t == "def":
            name = st["name"]
            return {
                **base,
                "k": "def",
                "kind": "class",
                "name": name,
                "qual": u.by_tok.get(st["tok"], f"{self.qual}.{name}"),
            }
        return {
            **base,
            "k": "do",
            "text": self.text((st.get("a", i), st.get("z", i)), MAX_TEXT),
            "calls": [],
        }


# -------------------------------------------------------------------------------------------------------- API
def outline(src: str) -> list[dict]:
    return _unit(src).outline()


def functions(src: str) -> list[str]:
    return [f.qual for f in _unit(src).funcs if f.body]


def build(
    src: str,
    fn: str | None = None,
    line: int | None = None,
    find_type: FindType | None = None,
) -> dict:
    u = _unit(src)
    out: dict = {"outline": u.outline(), "fn": None}
    byname = {f.qual: f for f in u.funcs}
    target = None
    if fn:
        target = byname.get(fn)
        if (
            target is None and fn in u.types
        ):  # a type: its first constructor, if it has one
            ctors = u.methods.get((fn, u.types[fn].simple))
            if not ctors:
                return out
            target = ctors[0]
    if target is None and line:
        ln = u.ln
        hits = [f for f in u.funcs if ln[f.start_tok] <= line <= ln[f.end_tok]]
        if hits:
            target = max(hits, key=lambda f: (ln[f.start_tok], f.start_tok))
    if target is None:
        return out
    try:
        calls = _Calls(u, target, find_type)
        b = _Body(u, calls, target.qual)
        stmts = (
            _Stmts(u).block(target.body[0] + 1, target.body[1]) if target.body else []
        )
        body = b.blocks(stmts)
    except RecursionError:
        raise ValueError("the code nests too deeply to read") from None
    flat = list(flow._walk(body))
    exits = [x for x in flat if x.get("k") in ("return", "raise")]
    ln = u.ln
    out["fn"] = {
        "name": target.qual,
        "line": ln[target.name_tok],
        "end": ln[target.end_tok],
        "lines": ln[target.end_tok] - ln[target.start_tok] + 1,
        "args": [nm for _, nm in target.params],
        "returns": "" if target.ctor else _short(target.ret, 80),
        "doc": u.doc(target.start_tok),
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


def outline_calls(src: str) -> list[tuple[str, str]]:
    """Which methods of a file call which others of the same file: (caller, callee), each pair once, in file order.
    `new T(…)` of a type in the file is a call to its constructor. Not followed: inherited methods, calls on
    a variable whose type is not declared (`var`, lambda parameters), and chains past their first link.
    """
    u, out = _unit(src), {}
    for f in u.funcs:
        if not f.body:
            continue
        calls = _Calls(u, f, None)
        for _, c in calls.sites(f.body[0] + 1, f.body[1], f.locals):
            if c.get("fn") and not c.get("path") and c["fn"] != f.qual:
                out[(f.qual, c["fn"])] = None
    return list(out)
