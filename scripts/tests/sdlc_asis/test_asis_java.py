"""Task 10 (plan 02) - the Java parser of the ``regex`` engine.

Pure unit tests: ``parse_java`` takes a path and a text, no git and no I/O. The one test that reads
files parses the legacy Java 8 of the demo codebase, as a test input only.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from sdlc_asis.java import JavaField, JavaFile, JavaMethod, JavaType, parse_java
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_JAVA = (
    PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code" / "be" / "src" / "main" / "java"
)


def src(*lines: str) -> str:
    """A Java source from its lines: the line numbers of a test are the positions in the call."""
    return "\n".join(lines) + "\n"


def parse(*lines: str) -> JavaFile:
    return parse_java("src/A.java", src(*lines))


def method(parsed: JavaFile, name: str, arity: int | None = None) -> JavaMethod:
    found = [m for m in parsed.methods if m.name == name and (arity is None or m.arity == arity)]
    assert len(found) == 1, f"{name}/{arity}: {[(m.type_fqn, m.name, m.arity) for m in parsed.methods]}"
    return found[0]


def type_(parsed: JavaFile, fqn: str) -> JavaType:
    found = [t for t in parsed.types if t.fqn == fqn]
    assert len(found) == 1, f"{fqn}: {[t.fqn for t in parsed.types]}"
    return found[0]


def field(parsed: JavaFile, name: str) -> JavaField:
    found = [f for f in parsed.fields if f.name == name]
    assert len(found) == 1, f"{name}: {[f.name for f in parsed.fields]}"
    return found[0]


# ---------------------------------------------------------------------------
# the eight tests of the brief
# ---------------------------------------------------------------------------


def test_types_methods_and_line_ranges():
    parsed = parse(
        "package it.demo;",  # 1
        "",  # 2
        "/** Service. */",  # 3
        "public class Svc {",  # 4
        "",  # 5
        "    private int count;",  # 6
        "",  # 7
        "    /** Runs. */",  # 8
        "    @Override",  # 9
        "    public String run(int a,",  # 10
        "                      int b) {",  # 11
        "        int x = a;",  # 12
        "        if (x > 0) {",  # 13
        "            x++;",  # 14
        "        }",  # 15
        "        return \"\" + x + b;",  # 16
        "    }",  # 17
        "",  # 18
        "    void other() { }",  # 19
        "}",  # 20
    )
    svc = type_(parsed, "it.demo.Svc")
    assert (svc.name, svc.kind, svc.line_start, svc.line_end) == ("Svc", "class", 4, 20)
    run = method(parsed, "run")
    # line_start is the line of the first annotation or modifier (here the annotation), never the Javadoc
    assert (run.line_start, run.line_end) == (9, 17)
    assert run.line_end - run.line_start + 1 == 9 and run.arity == 2
    assert run.type_fqn == "it.demo.Svc" and run.modifiers == ("public",)
    assert run.return_type == "String" and run.is_constructor is False
    assert run.params == (("int", "a"), ("int", "b"))
    assert run.annotations == (("Override", None),)
    other = method(parsed, "other")
    assert (other.line_start, other.line_end) == (19, 19) and other.arity == 0
    # body = offsets of the two braces, both inclusive
    start, end = run.body
    assert parsed.text[start] == "{" and parsed.text[end] == "}"
    assert parsed.text.count("\n", 0, start) + 1 == 11 and parsed.text.count("\n", 0, end) + 1 == 17


def test_braces_inside_strings_and_comments_do_not_count():
    parsed = parse(
        "class Tricky {",  # 1
        "    String open = \"{\";",  # 2
        "    char close = '}';",  # 3
        "    void a() {",  # 4
        "        String s = \"}\"; // }",  # 5
        "        /* { */",  # 6
        "        char c = '{';",  # 7
        "    }",  # 8
        "    void b() { }",  # 9
        "}",  # 10
    )
    assert parsed.complete is True
    assert [(m.name, m.line_start, m.line_end) for m in parsed.methods] == [("a", 4, 8), ("b", 9, 9)]
    assert type_(parsed, "Tricky").line_end == 10
    assert [f.name for f in parsed.fields] == ["open", "close"]


def test_generic_parameters_arity():
    parsed = parse(
        "class G {",
        "    void m(Map<String, List<X>> a, int... b) { }",
        "    void n(Map<String, Map<K, V>> a, List<? extends Number> b, Callable<Void> c) { }",
        "    void o(@Valid @RequestParam(\"a\") final String a, int b[]) { }",
        "    void p() { }",
        "    void q(String[] a, Object... rest) { }",
        "}",
    )
    m = method(parsed, "m")
    assert m.arity == 2
    assert m.params == (("Map<String, List<X>>", "a"), ("int...", "b"))
    assert method(parsed, "n").arity == 3
    o = method(parsed, "o")
    assert o.arity == 2 and o.params == (("String", "a"), ("int[]", "b"))
    assert method(parsed, "p").arity == 0 and method(parsed, "p").params == ()
    assert method(parsed, "q").params == (("String[]", "a"), ("Object...", "rest"))


def test_types_are_written_with_normalized_whitespace():
    parsed = parse(
        "class W {",
        "    Map < String,List<X> >   m;",
        "    void f(java . util . List<String>  a ,Map<K,V>b) { }",
        "}",
    )
    assert field(parsed, "m").field_type == "Map<String, List<X>>"
    assert method(parsed, "f").params == (("java.util.List<String>", "a"), ("Map<K, V>", "b"))


def test_nested_enum_interface_and_anonymous():
    parsed = parse(
        "package p;",  # 1
        "public class Outer {",  # 2
        "    public static class Inner {",  # 3
        "        void deep() { }",  # 4
        "    }",  # 5
        "    enum Mode { ON, OFF; boolean flip() { return true; } }",  # 6
        "    interface Visitor { void visit(Outer o); }",  # 7
        "    @interface Marker { }",  # 8
        "    void run() {",  # 9
        "        Runnable r = new Runnable() {",  # 10
        "            public void run() { }",  # 11
        "        };",  # 12
        "        class Local { void inLocal() { } }",  # 13
        "    }",  # 14
        "}",  # 15
    )
    assert [(t.fqn, t.name, t.kind) for t in parsed.types] == [
        ("p.Outer", "Outer", "class"),
        ("p.Outer.Inner", "Inner", "class"),
        ("p.Outer.Mode", "Mode", "enum"),
        ("p.Outer.Visitor", "Visitor", "interface"),
        ("p.Outer.Marker", "Marker", "annotation"),
    ]
    assert type_(parsed, "p.Outer.Inner").modifiers == ("public", "static")
    assert (type_(parsed, "p.Outer.Inner").line_start, type_(parsed, "p.Outer.Inner").line_end) == (3, 5)
    assert [(m.type_fqn, m.name) for m in parsed.methods] == [
        ("p.Outer.Inner", "deep"),
        ("p.Outer.Mode", "flip"),
        ("p.Outer.Visitor", "visit"),
        ("p.Outer", "run"),
    ]
    # nothing of the anonymous class (a second run) and nothing of the local class
    assert all(m.name not in ("inLocal",) for m in parsed.methods)
    assert all("Local" not in t.fqn and "Runnable" not in t.fqn for t in parsed.types)


def test_constructor_is_init():
    parsed = parse(
        "class Order {",  # 1
        "    private final long id;",  # 2
        "    public Order(long id) {",  # 3
        "        this.id = id;",  # 4
        "    }",  # 5
        "    Order() { this(0); }",  # 6
        "    <T> Order(T seed, int n) { }",  # 7
        "}",  # 8
    )
    constructors = [m for m in parsed.methods if m.is_constructor]
    assert [(m.name, m.arity, m.return_type, m.line_start, m.line_end) for m in constructors] == [
        ("<init>", 1, None, 3, 5),
        ("<init>", 0, None, 6, 6),
        ("<init>", 2, None, 7, 7),
    ]
    assert constructors[0].modifiers == ("public",) and constructors[0].type_fqn == "Order"
    assert all(not m.is_constructor for m in parsed.methods if m.name != "<init>")


def test_string_constant_concatenation():
    parsed = parse(
        "class Q {",
        "    static final String SQL = \"SELECT * \" + \"FROM T\";",
        "    private static final String LONG = \"SELECT A, \"      // columns",
        "            + \"B \" /* more */ + \"FROM T WHERE X = '1'\";",
        "    static final String SINGLE = \"only\";",
        "    static final String COMPOSED = \"a\" + OTHER;",
        "    static final String CALL = String.valueOf(1) + \"x\";",
        "    static final int NUMBER = 3;",
        "    static String declared;",
        "    static final String ESCAPED = \"say \\\"hi\\\"\\tnow\" + \"\\\\\";",
        "    static final String A = \"a\", B = \"b\" + \"c\", C;",
        "}",
    )
    assert field(parsed, "SQL").string_value == "SELECT * FROM T"
    assert field(parsed, "LONG").string_value == "SELECT A, B FROM T WHERE X = '1'"
    assert field(parsed, "SINGLE").string_value == "only"
    assert field(parsed, "COMPOSED").string_value is None  # not only literals
    assert field(parsed, "CALL").string_value is None
    assert field(parsed, "NUMBER").string_value is None
    assert field(parsed, "declared").string_value is None
    assert field(parsed, "ESCAPED").string_value == 'say "hi"\tnow\\'
    assert [(f.name, f.string_value) for f in parsed.fields if f.name in "ABC" and len(f.name) == 1] == [
        ("A", "a"),
        ("B", "bc"),
        ("C", None),
    ]
    sql = field(parsed, "SQL")
    assert sql.field_type == "String" and sql.modifiers == ("static", "final") and sql.type_fqn == "Q"


# An escape that is not valid Java is kept as written (backslash included): it must never raise.
# U+00B2 is a superscript two and U+0663 an Arabic-indic three: `str.isdigit()` accepts both.
_MALFORMED_ESCAPES = [r"\8", r"\9", r"\u12", r"\u", r"\u12g4", "\\²", "\\٣", r"\x"]


@pytest.mark.parametrize("escape", _MALFORMED_ESCAPES)
def test_malformed_string_escape_in_a_field_initializer_does_not_kill_the_file(escape):
    parsed = parse("class A {", f'    String s = "a{escape}b" + "c";', "    void after() { }", "}")
    assert parsed.complete is True
    assert field(parsed, "s").string_value == f"a{escape}bc"
    assert [m.name for m in parsed.methods] == ["after"]


@pytest.mark.parametrize("escape", _MALFORMED_ESCAPES)
def test_malformed_string_escape_in_an_annotation_argument_does_not_kill_the_file(escape):
    parsed = parse(f'@Foo("x{escape}y")', "class A {", "    void after() { }", "}")
    assert parsed.complete is True
    assert type_(parsed, "A").annotations == (("Foo", f"x{escape}y"),)
    assert [m.name for m in parsed.methods] == ["after"]


def test_valid_escapes_are_still_resolved():
    parsed = parse(
        "class E {",
        r'    String a = "A\uuu0042\101\0\377\n\t\\\"\'\s";',
        r'    String pair = "😀";',  # a surrogate pair is one character
        r'    String lone = "\ud83d";',  # a lone surrogate cannot be encoded: replaced
        '    String literal = "\U0001f600";',  # the character itself is kept as it is
        r'    String octal = "\400\78";',  # \40 then 0; \7 then 8
        "}",
    )
    assert field(parsed, "octal").string_value == " 0\x078"
    assert field(parsed, "a").string_value == "ABA\x00ÿ\n\t\\\"' "
    assert field(parsed, "pair").string_value == "\U0001f600"
    assert field(parsed, "lone").string_value == "�"
    assert field(parsed, "literal").string_value == "\U0001f600"
    for value in (field(parsed, name).string_value for name in ("a", "pair", "lone", "literal")):
        value.encode("utf-8")  # every value can be written out


def test_annotations_with_values():
    parsed = parse(
        "package web;",  # 1
        "@WebServlet(\"/x\")",  # 2
        "@SuppressWarnings({\"unchecked\", \"rawtypes\"})",  # 3
        "@Deprecated",  # 4
        "public class S {",  # 5
        "    @RequestMapping(value = \"/orders\", method = RequestMethod.GET)",  # 6
        "    @Transactional(readOnly = true)",  # 7
        "    @Path ( \"/p\" + \"/q\" )",  # 8
        "    @javax.annotation.Resource(name = \"jdbc/ds\")",  # 9
        "    public void list() { }",  # 10
        "}",  # 11
    )
    s = type_(parsed, "web.S")
    assert s.annotations == (("WebServlet", "/x"), ("SuppressWarnings", "unchecked"), ("Deprecated", None))
    assert s.line_start == 2  # the first annotation counts
    lst = method(parsed, "list")
    assert lst.annotations == (
        ("RequestMapping", "/orders"),
        ("Transactional", None),
        ("Path", "/p"),
        ("javax.annotation.Resource", "jdbc/ds"),
    )
    assert (lst.line_start, lst.line_end) == (6, 10)


def test_package_and_imports():
    parsed = parse(
        "// header",
        "/* package fake.pkg; import fake.Import; */",
        "package   it.demo.of . ordini ;",
        "",
        "import java.util.List;",
        "import java.util.*;",
        "import static it.demo.of.common.StringUtil.isBlank;",
        "import static it.demo.of.common.DateUtil.*;",
        "import  it . demo . Foo ;",
        "",
        "class A { String s = \"import not.This;\"; }",
    )
    assert parsed.package == "it.demo.of.ordini"
    assert parsed.imports == (
        "java.util.List",
        "java.util.*",
        "static it.demo.of.common.StringUtil.isBlank",
        "static it.demo.of.common.DateUtil.*",
        "it.demo.Foo",
    )
    assert type_(parsed, "it.demo.of.ordini.A").line_start == 11
    assert parse("class A { }").package == "" and type_(parse("class A { }"), "A").name == "A"


# ---------------------------------------------------------------------------
# members: bodiless methods, initializers, enums, fields
# ---------------------------------------------------------------------------


def test_interface_methods_with_and_without_body():
    parsed = parse(
        "package p;",  # 1
        "public interface Repo<T extends Base> extends Reader<T>, Closeable {",  # 2
        "    int LIMIT = 10;",  # 3
        "    T find(long id)",  # 4
        "        throws DaoException;",  # 5
        "    List<T> all();",  # 6
        "    default String label() {",  # 7
        "        return \"x\";",  # 8
        "    }",  # 9
        "    static Repo<?> none() { return null; }",  # 10
        "}",  # 11
    )
    find = method(parsed, "find")
    assert find.body is None and (find.line_start, find.line_end) == (4, 5)
    assert find.return_type == "T" and find.params == (("long", "id"),)
    all_ = method(parsed, "all")
    assert all_.body is None and (all_.line_start, all_.line_end) == (6, 6) and all_.return_type == "List<T>"
    label = method(parsed, "label")
    assert label.body is not None and label.modifiers == ("default",) and (label.line_start, label.line_end) == (7, 9)
    none = method(parsed, "none")
    assert none.modifiers == ("static",) and none.return_type == "Repo<?>"
    repo = type_(parsed, "p.Repo")
    assert repo.kind == "interface" and repo.extends is None
    assert repo.implements == ("Reader", "Closeable")  # the extended interfaces of an interface
    assert field(parsed, "LIMIT").field_type == "int"


def test_abstract_methods_and_supertypes_of_classes():
    parsed = parse(
        "public abstract class Base<T> extends Parent<T> implements Runnable, java.io.Serializable, Cmp<T, String> {",
        "    protected abstract void step(T t);",
        "    public synchronized native int count();",
        "}",
        "class Plain { }",
        "enum Kind implements Labeled { A, B }",
    )
    base = type_(parsed, "Base")
    assert base.extends == "Parent" and base.implements == ("Runnable", "java.io.Serializable", "Cmp")
    assert base.modifiers == ("public", "abstract")
    step = method(parsed, "step")
    assert step.body is None and step.modifiers == ("protected", "abstract") and step.line_end == 2
    assert method(parsed, "count").modifiers == ("public", "synchronized", "native")
    plain = type_(parsed, "Plain")
    assert plain.extends is None and plain.implements == ()
    assert type_(parsed, "Kind").implements == ("Labeled",)


def test_extends_and_super_inside_type_arguments_are_not_clause_keywords():
    parsed = parse(
        "class A extends B<List<? extends C>> implements D<Map<String, ? super E>>, F { }",
        "interface I extends J<List<? extends K>>, L { }",
        "class G<T extends Comparable<T>> extends Base<? super T> implements Cmp<T extends Object> { }",
        "enum Z implements Y<? extends X> { ONE }",
    )
    a = type_(parsed, "A")
    assert a.extends == "B" and a.implements == ("D", "F")
    i = type_(parsed, "I")
    assert i.extends is None and i.implements == ("J", "L")
    g = type_(parsed, "G")
    assert g.extends == "Base" and g.implements == ("Cmp",)
    assert type_(parsed, "Z").implements == ("Y",)
    assert parsed.complete is True


def test_initializers_enum_constants_and_anonymous_classes_are_not_members():
    parsed = parse(
        "package p;",  # 1
        "public enum Op {",  # 2
        "    PLUS(\"+\") {",  # 3
        "        int apply(int a, int b) { return a + b; }",  # 4
        "    },",  # 5
        "    MINUS(\"-\") { int apply(int a, int b) { return a - b; } },",  # 6
        "    TIMES(\"*\");",  # 7
        "",  # 8
        "    private final String sign;",  # 9
        "    static { Registry.add(\"x\"); }",  # 10
        "    { init(); }",  # 11
        "    Op(String sign) { this.sign = sign; }",  # 12
        "    int apply(int a, int b) { return 0; }",  # 13
        "    static final Comparator<Op> CMP = new Comparator<Op>() {",  # 14
        "        public int compare(Op a, Op b) { return 0; }",  # 15
        "    };",  # 16
        "    private static final Map<String, Integer> M = new HashMap<String, Integer>(), N = null;",  # 17
        "    private static final int[] ARR = { 1, 2, 3 };",  # 18
        "    Runnable r = () -> { go(); };",  # 19
        "}",  # 20
    )
    assert [t.fqn for t in parsed.types] == ["p.Op"]
    assert [(m.name, m.arity, m.line_start) for m in parsed.methods] == [("<init>", 1, 12), ("apply", 2, 13)]
    assert [(f.name, f.line) for f in parsed.fields] == [
        ("sign", 9),
        ("CMP", 14),
        ("M", 17),
        ("N", 17),
        ("ARR", 18),
        ("r", 19),
    ]
    assert field(parsed, "M").field_type == "Map<String, Integer>"
    assert parsed.complete is True


def test_generic_argument_lists_in_an_initializer_do_not_split_declarators():
    parsed = parse(
        "class T {",  # 1
        "    Triple<A,B,C> t = new Triple<A, B, C>();",  # 2
        "    Object made = Foo.<A, B, C>make();",  # 3
        "    Object o = Foo.<A, B, C>make(), p = null;",  # 4
        "    Map<A, B> m = new HashMap<A, B>(), n = new HashMap<>();",  # 5
        "    Quad<A, B, C, D> q = new Quad<A, Map<B, C>, D, List<? extends E>>();",  # 6
        "    int x = a < b ? 1 : 2, y = c > d ? 3 : 4;",  # 7
        "    boolean lt = a < b, gt = c > d;",  # 8
        "}",  # 9
    )
    assert parsed.complete is True
    assert [(f.name, f.line) for f in parsed.fields] == [
        ("t", 2),
        ("made", 3),
        ("o", 4),
        ("p", 4),
        ("m", 5),
        ("n", 5),
        ("q", 6),
        ("x", 7),
        ("y", 7),
        ("lt", 8),
        ("gt", 8),
    ]
    assert field(parsed, "t").field_type == "Triple<A, B, C>"


def test_fields_declarators_and_lines():
    parsed = parse(
        "class F {",  # 1
        "    @Autowired",  # 2
        "    private OrderDao dao;",  # 3
        "    public static final long A = 1, B = 2;",  # 4
        "    int[] xs, ys[];",  # 5
        "    private List<String> names =",  # 6
        "        new ArrayList<String>();",  # 7
        "    private volatile transient Map<String, List<Integer>> index;",  # 8
        "}",  # 9
    )
    assert [(f.name, f.field_type, f.line, f.modifiers) for f in parsed.fields] == [
        ("dao", "OrderDao", 3, ("private",)),
        ("A", "long", 4, ("public", "static", "final")),
        ("B", "long", 4, ("public", "static", "final")),
        ("xs", "int[]", 5, ()),
        ("ys", "int[][]", 5, ()),
        ("names", "List<String>", 6, ("private",)),
        ("index", "Map<String, List<Integer>>", 8, ("private", "volatile", "transient")),
    ]


def test_generic_methods_and_return_types():
    parsed = parse(
        "class U {",
        "    public static <T extends Comparable<? super T>> T max(List<? extends T> xs) { return null; }",
        "    Map<String, List<int[]>> index() { return null; }",
        "    int[] ids()[] { return null; }",
        "    java.util.List<String> names() { return null; }",
        "}",
    )
    max_ = method(parsed, "max")
    assert max_.return_type == "T" and max_.modifiers == ("public", "static") and max_.arity == 1
    assert max_.params == (("List<? extends T>", "xs"),)
    assert method(parsed, "index").return_type == "Map<String, List<int[]>>"
    assert method(parsed, "names").return_type == "java.util.List<String>"


def test_annotation_type_elements_are_bodiless_methods():
    parsed = parse(
        "public @interface Audited {",  # 1
        "    String value() default \"\";",  # 2
        "    String[] roles() default { \"a\", \"b\" };",  # 3
        "    int level();",  # 4
        "}",  # 5
    )
    assert type_(parsed, "Audited").kind == "annotation"
    assert [(m.name, m.body, m.line_start, m.line_end) for m in parsed.methods] == [
        ("value", None, 2, 2),
        ("roles", None, 3, 3),
        ("level", None, 4, 4),
    ]
    assert method(parsed, "roles").return_type == "String[]"


def test_masked_and_text_are_carried():
    text = src("class A { String s = \"{\"; // x", "}")
    parsed = parse_java("a/A.java", text)
    assert parsed.path == "a/A.java" and parsed.text == text
    assert len(parsed.masked) == len(text) and parsed.masked.count("{") == 1
    assert parsed.masked.count("\n") == text.count("\n")


# ---------------------------------------------------------------------------
# robustness: never raise
# ---------------------------------------------------------------------------


def test_unclosed_brace_returns_what_was_parsed_and_flags_the_file():
    parsed = parse(
        "class A {",  # 1
        "    void ok() { }",  # 2
        "    void broken() {",  # 3
        "        int x = 1;",  # 4
    )
    assert parsed.complete is False
    assert [m.name for m in parsed.methods] == ["ok", "broken"]
    broken = method(parsed, "broken")
    assert broken.line_start == 3 and broken.line_end == 4  # runs to the end of the text
    assert type_(parsed, "A").line_end == 4


def test_stray_closing_brace_is_tolerated_and_flagged():
    parsed = parse("class A { void m() { } }", "}", "class B { }")
    assert parsed.complete is False
    assert [t.fqn for t in parsed.types] == ["A", "B"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n\n",
        "package",
        "class",
        "class A",
        "class A {",
        "class A { void m(",
        "class A { void m(int a, ",
        "class A { int x = ",
        "class A { int x = \"abc",
        "class A { @Foo(",
        "class A { @",
        "class A { <",
        "class A<T { }",
        "}}}}{{{{",
        "enum E {",
        "enum E { A(1, { ;",
        "@interface",
        "interface I { void m(); } }",
        "public static final",
        "import ;;;\n;;; package ;",
        "class A { void m() { /* never closed",
        "class A { String s = \"\"\"text block never closed",
        "\x00\x01\x02 binary { garbage ( [",
        "class A {{{{{ void m() }}}}} }",
    ],
)
def test_garbage_and_truncated_input_never_raises(text):
    parsed = parse_java("x.java", text)
    assert isinstance(parsed, JavaFile)
    assert parsed.text == text and len(parsed.masked) == len(text)
    if text.strip() == "":
        assert parsed.complete is True and parsed.types == () and parsed.methods == ()


def test_deeply_nested_types_do_not_blow_the_stack():
    parsed = parse_java("deep.java", "class A {" * 3000)
    assert parsed.complete is False and len(parsed.types) > 0
    balanced = parse_java("deep.java", "class A {" * 3000 + "}" * 3000)
    assert isinstance(balanced, JavaFile) and len(balanced.types) > 0


def test_every_truncation_of_a_real_file_is_parsed_without_error():
    text = normalize_text((DEMO_JAVA / "it/demo/of/fatturazione/InvoiceService.java").read_bytes())
    for cut in range(0, len(text), 97):
        parsed = parse_java("InvoiceService.java", text[:cut])
        assert len(parsed.masked) == cut
    assert parse_java("InvoiceService.java", text).complete is True


_HOSTILE_FRAGMENTS = [
    r"\8", r"\u", r"\u12", r"\ud83d", "\\²", '"', "'", '"""', "/*", "<", ">", "<<", "<A, B, C>", "{", "}", "(", ")",
    "@", '@Foo("\\9")', "extends", "<? extends", "class", "enum {", "interface", ",", ";", "=", "= new X<A, B, C>(),",
]  # fmt: skip


def test_hostile_fragments_inserted_into_real_files_never_raise():
    for rel in ("fatturazione/InvoiceService.java", "ordini/OrderStatus.java", "fatturazione/InvoiceNumbering.java"):
        text = normalize_text((DEMO_JAVA / "it/demo/of" / rel).read_bytes())
        for fragment in _HOSTILE_FRAGMENTS:
            for cut in range(0, len(text), max(len(text) // 9, 1)):
                parsed = parse_java(rel, text[:cut] + fragment + text[cut:])
                for f in parsed.fields:
                    if f.string_value is not None:
                        f.string_value.encode("utf-8")  # a value can always be written out
                for t in parsed.types:
                    for _, value in t.annotations:
                        if value is not None:
                            value.encode("utf-8")


# ---------------------------------------------------------------------------
# the demo codebase (legacy Java 8): a test input, read-only
# ---------------------------------------------------------------------------


def _demo_files() -> list[Path]:
    return sorted(DEMO_JAVA.rglob("*.java"))


def _demo(rel: str) -> JavaFile:
    path = DEMO_JAVA / rel
    return parse_java(f"src/main/java/{rel}", normalize_text(path.read_bytes()))


def test_demo_codebase_parses_without_errors():
    files = _demo_files()
    assert len(files) >= 30
    for path in files:
        rel = path.relative_to(DEMO_JAVA).as_posix()
        parsed = parse_java(rel, normalize_text(path.read_bytes()))
        assert parsed.complete is True, rel
        assert len(parsed.types) >= 1, rel
        assert parsed.package.startswith("it.demo.of"), rel
        top = parsed.types[0]
        assert top.name == path.stem and top.fqn == f"{parsed.package}.{path.stem}", rel
        for m in parsed.methods:
            assert m.line_start <= m.line_end, (rel, m.name)
            if m.body is not None:
                assert parsed.text[m.body[0]] == "{" and parsed.text[m.body[1]] == "}", (rel, m.name)


def test_demo_known_facts():
    status = _demo("it/demo/of/ordini/OrderStatus.java")
    order_status = type_(status, "it.demo.of.ordini.OrderStatus")
    assert order_status.kind == "enum"
    can_move_to = method(status, "canMoveTo")
    assert can_move_to.arity == 1 and can_move_to.params == (("OrderStatus", "target"),)
    assert can_move_to.return_type == "boolean" and can_move_to.modifiers == ("public",)
    assert method(status, "fromCodice").modifiers == ("public", "static")
    assert [m.name for m in status.methods] == ["<init>", "getCodice", "fromCodice", "canMoveTo"]
    assert field(status, "codice").modifiers == ("private", "final")

    numbering = _demo("it/demo/of/fatturazione/InvoiceNumbering.java")
    sql = field(numbering, "SQL_ULTIMO")
    assert sql.field_type == "String" and sql.modifiers == ("private", "static", "final")
    assert sql.string_value.startswith("SELECT MAX(TO_NUMBER(SUBSTR(NUM_FATTURA")
    assert sql.string_value.endswith("WHERE NUM_FATTURA LIKE ?")
    assert field(numbering, "PREFISSO").string_value == "FT"
    assert field(numbering, "LOCK").string_value is None
    assert method(numbering, "next").modifiers == ("public", "static")
    assert [m.name for m in numbering.methods] == ["<init>", "next"]

    service = _demo("it/demo/of/fatturazione/InvoiceService.java")
    emetti = method(service, "emettiFattura")
    assert emetti.arity == 3 and emetti.return_type == "Invoice" and emetti.line_start == 40
    assert emetti.line_end == 195  # the closing brace of the method in the demo file

    export_formatter = _demo("it/demo/of/export/ExportFormatter.java")
    assert type_(export_formatter, "it.demo.of.export.ExportFormatter").kind == "interface"
    assert all(m.body is None for m in export_formatter.methods)

    legacy = _demo("it/demo/of/export/formatters/LegacyCsvFormatter.java")
    assert type_(legacy, "it.demo.of.export.formatters.LegacyCsvFormatter").implements == ("ExportFormatter",)

    job = _demo("it/demo/of/batch/EsportaFattureJob.java")
    main = method(job, "main")
    assert main.modifiers == ("public", "static") and main.params == (("String[]", "args"),)
    assert job.imports[0] == "it.demo.of.clienti.Customer" and "java.io.File" in job.imports
