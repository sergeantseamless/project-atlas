"""flow_java.py: the Java reader gives flow.py's shapes, so flow.graph / graph_outline / fn_sha / box_keys work on it.
Synthetic snippets for each construct, plus a read-only smoke run over a real Java tree when ATLAS_JAVA_SRC names one.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

DASH = Path(__file__).resolve().parents[1]
JAVA_SRC = os.environ.get(
    "ATLAS_JAVA_SRC", ""
)  # e.g. ../api: a checkout whose Java the smoke run reads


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


flow, fj = _load("flow"), _load("flow_java")

SAMPLE = """\
// Copyright (c) Acme
package com.acme.svc;

import com.acme.dep.Repo;
import com.acme.dep.Outer;
import com.acme.dep.Outer.Inner;
import static com.acme.util.Strings.trimAll;
import com.acme.wild.*;
import java.util.List;

/**
 * Handles incoming <b>orders</b> for {@code Repo}.
 *
 * More text that is not the summary.
 */
@Service
public class OrderService implements Svc {
    private final Repo repo;
    private final List<String> names, others;
    private static final int MAX = 3;

    /** Builds it. */
    public OrderService(Repo repo) {
        this.repo = repo;
    }

    public OrderService() {
        this(new Repo());
    }

    @Override
    public int handle(final Order order, String... tags) throws IOException {
        // check the input
        if (order == null) {
            return -1;
        } else if (order.isEmpty()) {
            throw new IllegalStateException("empty");
        } else {
            log(order);
        }
        int total = 0;
        total += 2;
        // persist it
        // in the repo
        repo.save(order);
        for (int i = 0; i < MAX; i++) {
            total++;
        }
        for (String t : tags) {
            if (t.isEmpty()) continue;
            helper(t);
            helper(t, 1);
        }
        outer:
        while (total > 0) {
            total--;
            if (total == 5) break outer;
        }
        do {
            total--;
        } while (total > 10);
        try (Session s = repo.open(); Lock l = s.lock()) {
            s.write(order);
        } catch (IOException | RuntimeException e) {
            throw e;
        } finally {
            close();
        }
        switch (order.kind()) {
            case A:
            case B:
                helper("ab");
                break;
            case C:
                return 3;
            default:
                helper("x");
        }
        switch (order.kind()) {
            case A, B -> helper("ab");
            case C -> { return 4; }
            default -> throw new IllegalArgumentException();
        }
        synchronized (this) {
            total = compute(total, 1);
        }
        Runnable r = () -> {
            helper("in lambda");
            return;
        };
        new Thread() {
            @Override
            public void run() { helper("anon"); }
        }.start();
        class Local {
            void go() { onlyLocal(); }
        }
        {
            total = 7;
        }
        Inner in = new Inner();
        in.poke();
        Outer.Inner.make();
        trimAll("x");
        Widget w = new Widget();
        w.spin();
        this.repo.flush();
        Point p = new Point(1, 2);
        p.sum();
        int v = switch (total) { case 1 -> 10; default -> 20; };
        return total;
    }

    private void helper(String s) {}
    private void helper(String s, int n) {}
    private int compute(int a, int b) { return a + b; }
    private void log(Order o) { compute(1, 2); }
    private void close() {}
    private void onlyLocal() {}

    abstract static class Base {
        abstract void run();
    }

    enum Kind {
        A, B {
            @Override
            String label() { return "b"; }
        }, C;

        String label() { return name(); }
    }

    record Point(int x, int y) {
        Point {
            if (x < 0) throw new IllegalArgumentException();
        }
        int sum() { return x + y; }
    }

    interface Shape {
        double area();
        default String describe() { return "shape " + area(); }
    }

    @interface Marker {
        String value() default "";
    }

    sealed interface Expr permits Lit {}
    static final class Lit implements Expr {}
}
"""

TYPES = {
    "com.acme.dep.Repo": "dep/Repo.java",
    "com.acme.dep.Outer": "dep/Outer.java",
    "com.acme.util.Strings": "util/Strings.java",
    "com.acme.wild.Widget": "wild/Widget.java",
}
looked: list[str] = []


def find_type(fqn: str):
    looked.append(fqn)
    return TYPES.get(fqn)


def _line(src: str, needle: str, nth: int = 1) -> int:
    lines, seen = src.split("\n"), 0
    for i, x in enumerate(lines, 1):
        if needle in x:
            seen += 1
            if seen == nth:
                return i
    raise AssertionError(needle)


def _handle():
    return fj.build(SAMPLE, "OrderService.handle", find_type=find_type)["fn"]


def _calls(b) -> dict:
    return {c["name"]: c for c in b.get("calls") or []}


# ----------------------------------------------------------------------------------------------- outline
def test_outline_names_kinds_and_order():
    names = [(e["name"], e["kind"]) for e in fj.outline(SAMPLE)]
    assert names[:7] == [
        ("OrderService", "class"),
        ("OrderService.OrderService", "function"),
        ("OrderService.OrderService~2", "function"),  # the second constructor overload
        ("OrderService.handle", "function"),
        (
            "OrderService.handle.Local",
            "class",
        ),  # a local class, right after the method it sits in
        ("OrderService.handle.Local.go", "function"),
        ("OrderService.helper", "function"),
    ]
    got = dict(names)
    for q, k in {
        "OrderService.helper~2": "function",
        "OrderService.Base": "class",
        "OrderService.Base.run": "function",  # abstract: listed, no body
        "OrderService.Kind": "class",
        "OrderService.Kind.B": "class",  # an enum constant with a body
        "OrderService.Kind.B.label": "function",
        "OrderService.Kind.label": "function",
        "OrderService.Point": "class",
        "OrderService.Point.Point": "function",  # the compact constructor
        "OrderService.Point.sum": "function",
        "OrderService.Shape.area": "function",
        "OrderService.Shape.describe": "function",
        "OrderService.Marker": "class",
        "OrderService.Marker.value": "function",
        "OrderService.Expr": "class",
        "OrderService.Lit": "class",
    }.items():
        assert got.get(q) == k, q
    assert (
        "OrderService.handle.run" not in got
    )  # an anonymous class stays inside its statement
    assert len(names) == len(set(names))


def test_outline_lines_and_docs():
    o = {e["name"]: e for e in fj.outline(SAMPLE)}
    cls = o["OrderService"]
    assert cls["start"] == _line(SAMPLE, "@Service") and cls["line"] == _line(
        SAMPLE, "public class OrderService"
    )
    assert cls["end"] == len(SAMPLE.rstrip("\n").split("\n"))
    assert cls["doc"] == "Handles incoming orders for Repo."
    h = o["OrderService.handle"]
    assert h["start"] == _line(SAMPLE, "@Override") and h["line"] == h["start"] + 1
    assert (
        h["end"] == _line(SAMPLE, "return total;") + 1
        and h["lines"] == h["end"] - h["start"] + 1
    )
    assert o["OrderService.OrderService"]["doc"] == "Builds it."
    run = o["OrderService.Base.run"]
    assert run["line"] == run["end"] == _line(SAMPLE, "abstract void run();")
    assert fj.functions(SAMPLE).count("OrderService.helper~2") == 1
    for bodyless in (
        "OrderService.Base.run",
        "OrderService.Shape.area",
        "OrderService.Marker.value",
    ):
        assert bodyless not in fj.functions(SAMPLE)
    assert "OrderService.Shape.describe" in fj.functions(SAMPLE)


# ----------------------------------------------------------------------------------------------- build
def test_build_picks_function_by_name_type_or_line():
    assert fj.build(SAMPLE, "OrderService")["fn"]["name"] == "OrderService.OrderService"
    assert (
        fj.build(SAMPLE, "OrderService.Point")["fn"]["name"]
        == "OrderService.Point.Point"
    )
    assert (
        fj.build(SAMPLE, "OrderService.Shape")["fn"] is None
    )  # an interface has no constructor
    assert (
        fj.build(SAMPLE, line=_line(SAMPLE, "void go()"))["fn"]["name"]
        == "OrderService.handle.Local.go"
    )
    assert (
        fj.build(SAMPLE, line=_line(SAMPLE, "total--;"))["fn"]["name"]
        == "OrderService.handle"
    )
    assert (
        fj.build(SAMPLE, "nope", line=_line(SAMPLE, "private void close"))["fn"]["name"]
        == "OrderService.close"
    )
    assert fj.build(SAMPLE)["fn"] is None and fj.build(SAMPLE)["outline"]
    run = fj.build(SAMPLE, "OrderService.Base.run")["fn"]
    assert run["body"] == [] and run["returns"] == "void"


def test_fn_header():
    fn = _handle()
    assert fn["args"] == ["order", "tags"]
    assert fn["returns"] == "int"
    assert fn["line"] == _line(SAMPLE, "public int handle")
    assert fn["outs"] == ["-1", "3", "4", "total"]
    assert fn["raises"] == [
        'new IllegalStateException("empty")',
        "e",
        "new IllegalArgumentException()",
    ]
    assert (
        fn["checks"] == 10
    )  # 2 if/else-if arms, `t.isEmpty()`, `total == 5`, 3 + 3 case labels
    ctor = fj.build(SAMPLE, "OrderService.OrderService")["fn"]
    assert ctor["returns"] == "" and ctor["args"] == ["repo"]


def test_body_block_kinds():
    kinds = [b["k"] for b in _handle()["body"]]
    assert kinds == [
        "if", "do", "do", "loop", "loop", "loop", "loop", "try", "match", "match", "with", "do", "def", "do", "return",
    ]  # fmt: skip


def test_if_else_if_folds_with_exits_and_note():
    b = _handle()["body"][0]
    assert b["note"] is None
    br = b["branches"]
    assert [x["cond"] for x in br] == ["order == null", "order.isEmpty()"]
    assert br[0]["note"] == {"title": "check the input", "more": ""}
    assert (
        br[0]["exit"]["k"] == "return"
        and br[0]["exit"]["value"] == "-1"
        and br[0]["body"] == []
    )
    assert (
        br[1]["exit"]["k"] == "raise"
        and br[1]["exit"]["value"] == 'new IllegalStateException("empty")'
    )
    assert [x["k"] for x in b["else"]["body"]] == ["do"]
    assert _calls(b["else"]["body"][0])["log"]["fn"] == "OrderService.log"


def test_do_blocks_summary_code_and_notes():
    body = _handle()["body"]
    d = body[1]
    assert d["text"] == "sets total" and d["code"] == "int total = 0; total += 2"
    assert d["line"] == _line(SAMPLE, "int total = 0") and d["end"] == d["line"] + 1
    d2 = body[2]  # a commented statement starts a new box
    assert d2["note"] == {"title": "persist it", "more": "in the repo"}
    assert d2["text"] == "calls repo.save"
    assert d2["calls"] == [
        {"name": "repo.save", "path": "dep/Repo.java", "fn": "Repo.save"}
    ]


def test_loops():
    body = _handle()["body"]
    assert body[3]["head"] == "for i < MAX" and body[3]["else"] is None
    assert body[3]["body"][0]["text"] == "sets total"
    fe = body[4]
    assert fe["head"] == "for each t in tags"
    assert (
        fe["body"][0]["k"] == "if"
        and fe["body"][0]["branches"][0]["exit"]["k"] == "continue"
    )
    # unique by name, as in flow.py: helper(t) and helper(t, 1) are one chip (outline_calls keeps both overloads)
    assert fe["body"][1]["calls"] == [{"name": "helper", "fn": "OrderService.helper"}]
    wh = body[5]  # labeled: the loop it labels
    assert wh["head"] == "while total > 0" and wh["line"] == _line(
        SAMPLE, "while (total > 0)"
    )
    assert wh["body"][1]["branches"][0]["exit"]["k"] == "break"
    assert body[6]["head"] == "do … while total > 10"


def test_try_with_resources_handlers_finally():
    t = _handle()["body"][7]
    assert t["k"] == "try" and t["else"] is None
    assert t["body"][0]["text"] == "sets s, l; calls s.write"
    assert _calls(t["body"][0])["repo.open"]["fn"] == "Repo.open"
    (h,) = t["handlers"]
    assert h["type"] == "IOException | RuntimeException" and h["line"] == _line(
        SAMPLE, "catch (IOException"
    )
    assert h["body"][0]["k"] == "raise" and h["body"][0]["value"] == "e"
    assert t["finally"][0]["calls"] == [{"name": "close", "fn": "OrderService.close"}]


def test_switch_colon_groups_and_arrows():
    body = _handle()["body"]
    old, new = body[8], body[9]
    assert old["subject"] == "order.kind()"
    assert [b["cond"] for b in old["branches"]] == ["case A, B", "case C", "default"]
    assert [x["k"] for x in old["branches"][0]["body"]] == [
        "do"
    ]  # the closing `break;` ends the switch
    assert old["branches"][1]["exit"]["value"] == "3"
    assert [b["cond"] for b in new["branches"]] == ["case A, B", "case C", "default"]
    assert new["branches"][1]["exit"]["value"] == "4"
    assert new["branches"][2]["exit"]["k"] == "raise"


def test_synchronized_lambda_anonymous_local_and_bare_block():
    body = _handle()["body"]
    w = body[10]
    assert w["k"] == "with" and w["head"] == "synchronized this"
    assert w["body"][0]["calls"] == [{"name": "compute", "fn": "OrderService.compute"}]
    d = body[11]  # the lambda and the anonymous class stay inside their statements
    assert d["text"] == "sets r; calls new Thread"
    assert d["end"] == _line(SAMPLE, "}.start();")
    df = body[12]
    assert df["k"] == "def" and df["kind"] == "class" and df["name"] == "Local"
    assert df["qual"] == "OrderService.handle.Local"
    assert body[13]["line"] == _line(
        SAMPLE, "total = 7;"
    )  # a bare block inlines its statements


def test_calls_resolution():
    looked.clear()
    c = _calls(_handle()["body"][13])
    assert c["new Inner"] == {
        "name": "new Inner",
        "path": "dep/Outer.java",
        "fn": "Outer.Inner.Inner",
    }
    assert c["in.poke"] == {
        "name": "in.poke",
        "path": "dep/Outer.java",
        "fn": "Outer.Inner.poke",
    }
    assert c["Outer.Inner.make"] == {
        "name": "Outer.Inner.make",
        "path": "dep/Outer.java",
        "fn": "Outer.Inner.make",
    }
    assert c["trimAll"] == {
        "name": "trimAll",
        "path": "util/Strings.java",
        "fn": "Strings.trimAll",
    }
    assert c["new Widget"] == {
        "name": "new Widget",
        "path": "wild/Widget.java",
        "fn": "Widget.Widget",
    }
    assert c["w.spin"]["fn"] == "Widget.spin"
    assert c["repo.flush"] == {
        "name": "repo.flush",
        "path": "dep/Repo.java",
        "fn": "Repo.flush",
    }
    assert len(c) == 8  # at most 8 per box
    assert len(looked) == len(set(looked))  # lookups are cached per build
    assert (
        "com.acme.svc.Widget" in looked and "com.acme.wild.Widget" in looked
    )  # own package before wildcards
    ctor2 = fj.build(SAMPLE, "OrderService.OrderService~2", find_type=find_type)["fn"]
    assert ctor2["body"][0]["calls"] == [
        {"name": "this", "fn": "OrderService.OrderService"},
        {"name": "new Repo", "path": "dep/Repo.java", "fn": "Repo.Repo"},
    ]
    nothing = fj.build(SAMPLE, "OrderService.Kind.label", find_type=find_type)["fn"]
    assert (
        nothing["body"][0]["calls"] == []
    )  # an inherited method: no chip, never library noise


def test_same_file_calls_and_overloads():
    rest = fj.build(SAMPLE, "OrderService.handle")["fn"]["body"][13]
    names = {c["name"]: c for c in rest["calls"]}
    assert names["new Point"] == {"name": "new Point", "fn": "OrderService.Point.Point"}
    assert "in.poke" not in names  # no find_type: other files do not resolve
    src = """class A {
        void a() { b(1); b(1, 2); this.b(); this.<String>b(1, 2, 3); A.s(); Runnable q = this::c; }
        void b(int x) {}
        void b(int x, int y) {}
        void b() {}
        void b(int... xs) {}
        static void s() {}
        void c() {}
    }"""
    (d,) = fj.build(src, "A.a")["fn"]["body"]
    assert [c["fn"] for c in d["calls"]] == [
        "A.b",
        "A.s",
    ]  # unique by name; a method reference is no call
    pairs = fj.outline_calls(src)
    assert pairs == [
        ("A.a", "A.b"),
        ("A.a", "A.b~2"),
        ("A.a", "A.b~3"),
        ("A.a", "A.b~4"),
        ("A.a", "A.s"),
    ]


def test_variables_fields_and_patterns():
    src = """package p;
    import q.Svc;
    import q.Other;
    class C {
        private Svc svc;
        void f(Other o, Object x) {
            svc.go();
            o.run();
            Svc local = make();
            local.stop();
            var v = make();
            v.hidden();
            if (x instanceof Svc s2) { s2.pat(); }
            o.chain().next();
        }
        Svc make() { return null; }
    }"""
    ft = {"q.Svc": "q/Svc.java", "q.Other": "q/Other.java"}.get
    fn = fj.build(src, "C.f", find_type=ft)["fn"]
    got = [c["fn"] for b in flow._walk(fn["body"]) for c in b.get("calls") or []]
    assert got == [
        "Svc.go",
        "Other.run",
        "C.make",
        "Svc.stop",
        "Svc.pat",
        "Other.chain",
    ]


def test_notes_from_block_comments_and_columns():
    src = """class N {
    void f() {
        /*
         * Block note title
         * more words
         */
        g();
        /** Javadoc on a statement */
        g();
        g(); // end of line: no heading
        int x = 1; /* trailing */
    }
    void g() {}
}"""
    body = fj.build(src, "N.f")["fn"]["body"]
    assert [b["note"] for b in body] == [
        {"title": "Block note title", "more": "more words"},
        {"title": "Javadoc on a statement", "more": ""},
    ]
    assert body[1]["text"] == "sets x; calls g"


def test_class_level_comment_is_not_a_statement_note():
    src = """class N {
    void f() {
        if (a) {
            g();
        // closing the body above, at another column
        }
        g();
    }
    void g() {}
}"""
    body = fj.build(src, "N.f")["fn"]["body"]
    assert body[1]["note"] is None


def test_generics_annotations_and_odd_declarations():
    src = """@SuppressWarnings({"a", "b"})
public final class G<T extends Comparable<? super T>> extends Base<Map<String, List<T>>> {
    private final Map<String, List<Map<Integer, T>>> m = new HashMap<>();
    static { init(); }
    { inst(); }
    @Nullable public <K, V extends List<K>> Map<K, V> pick(@Ann(x = "y") final Map<K, V> in, int[] a, String s[]) {
        return in;
    }
    public non-sealed class NS {}
    String text = \"\"\"
        a "quoted" { brace
        \"\"\";
    char c = '{';
    void after() {}
}"""
    o = {e["name"]: e for e in fj.outline(src)}
    assert list(o) == ["G", "G.pick", "G.NS", "G.after"]
    fn = fj.build(src, "G.pick")["fn"]
    assert fn["args"] == ["in", "a", "s"] and fn["returns"] == "Map<K, V>"
    assert o["G.after"]["line"] == src.split("\n").index("    void after() {}") + 1


def test_errors():
    with pytest.raises(ValueError):
        fj.outline("class A { void f() { }")
    with pytest.raises(ValueError):
        fj.outline("class A { void f() { ) } }")
    with pytest.raises(ValueError):
        fj.outline('class A { String s = "unterminated; }')
    deep = "class D { void f() { " + "{ " * 3000 + "x();" + " }" * 3000 + " } }"
    try:
        r = fj.build(deep, "D.f")
        assert r["fn"] is not None
    except ValueError:
        pass  # too deep to read is an answer; a RecursionError is not
    assert fj.outline("module a.b { requires c; }") == []


# ----------------------------------------------------------------------------------------------- flow.py on it
def test_flow_graph_runs_on_java():
    fn = _handle()
    g = flow.graph(fn, "svc/OrderService.java")
    kinds = {n["kind"] for n in g["nodes"]}
    assert {
        "fstart",
        "fcheck",
        "floop",
        "ftry",
        "fstep",
        "fend",
        "fraise",
        "fwith",
        "fcall",
    } <= kinds
    assert all(e["from"] != e["to"] or e["kind"] == "fback" for e in g["edges"])
    keys = flow.box_keys(g, fn)
    assert set(keys) == {n["id"] for n in g["nodes"]} and keys["n0"] == "+0 start"
    sha = flow.fn_sha(SAMPLE, fn)
    assert len(sha) == 12
    noted = flow.apply_notes(
        g, fn, SAMPLE, {fn["name"]: {"sha": sha, "summary": "Handles one order."}}
    )
    assert noted["notes"] == "ok" and noted["nodes"][0]["text"] == "Handles one order."
    for name in fj.functions(SAMPLE):
        f = fj.build(SAMPLE, name, find_type=find_type)["fn"]
        assert flow.graph(f, "x.java")["nodes"]


def test_flow_graph_outline_runs_on_java():
    pairs = fj.outline_calls(SAMPLE)
    assert len(pairs) == len(set(pairs)) and all(a != b for a, b in pairs)
    for p in [
        ("OrderService.OrderService~2", "OrderService.OrderService"),
        ("OrderService.handle", "OrderService.log"),
        ("OrderService.handle", "OrderService.helper~2"),
        ("OrderService.handle", "OrderService.Point.Point"),
        ("OrderService.handle", "OrderService.Point.sum"),
        ("OrderService.handle.Local.go", "OrderService.onlyLocal"),
        ("OrderService.log", "OrderService.compute"),
        ("OrderService.Shape.describe", "OrderService.Shape.area"),
    ]:
        assert p in pairs, p
    assert (
        "OrderService.handle",
        "OrderService.onlyLocal",
    ) not in pairs  # a local class's calls are its own
    mine = [b for a, b in pairs if a == "OrderService.handle"]
    assert (
        mine.index("OrderService.log")
        < mine.index("OrderService.helper")
        < mine.index("OrderService.close")
    )
    g = flow.graph_outline(fj.outline(SAMPLE), "svc/OrderService.java", pairs)
    assert g["nodes"] and g["edges"]
    assert any(n["title"] == "class Point" for n in g["nodes"])


# ----------------------------------------------------------------------------------------------- real files
def test_real_java_reads():
    """Read-only: every .java under $ATLAS_JAVA_SRC parses, and every method builds into a flowchart."""
    if not JAVA_SRC:
        pytest.skip("set ATLAS_JAVA_SRC to a Java checkout to run this")
    root = Path(JAVA_SRC).expanduser().resolve()
    if not root.is_dir():
        pytest.skip(f"{root} is not a folder")
    t0, n_files, n_fns, failures = time.time(), 0, 0, []
    for f in sorted(root.rglob("*.java")):
        src = f.read_text(encoding="utf-8-sig", errors="replace")
        n_files += 1
        rel = str(f.relative_to(root))
        try:
            out = fj.outline(src)
            flow.graph_outline(out, rel, fj.outline_calls(src))
        except Exception as e:  # noqa: BLE001 - a failure is counted, the run goes on
            failures.append(f"{rel}: {e!r}")
            continue
        for e in out:
            if e["kind"] != "function":
                continue
            n_fns += 1
            try:
                fn = fj.build(src, e["name"])["fn"]
                assert fn is not None and fn["name"] == e["name"]
                flow.box_keys(flow.graph(fn, rel), fn)
            except Exception as ex:  # noqa: BLE001
                failures.append(f"{rel} {e['name']}: {ex!r}")
    print(
        f"\n{root.name}: {n_files} files, {n_fns} methods, {len(failures)} failures, {time.time() - t0:.1f}s"
    )
    assert not failures, failures[:10]
