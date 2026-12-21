"""Task 5 (plan 02) - phase-1 inventory of the perimeter at the pinned commit, and the
comment/string masking every later extractor reads code through.

The lexing, role, module and complexity rules are pure functions and are tested without git
(a git call costs ~0.4 s here, ruling R29). The rows of the inventory are tested on ONE
module-scoped repo that is read, never written.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

import pytest

from sdlc_asis.inventory import (
    EXTRACTOR,
    EXTRACTOR_VERSION,
    INVENTORY_PATH,
    complexity,
    inventory_rows,
    language_of,
    module_of,
    role_of,
    write_inventory,
)
from sdlc_asis.lexing import mask
from sdlc_asis.repos import RepoSnapshot

_PIN_DATE = "2026-11-20T12:00:00"
_GITLINK = "89abcdef0123456789abcdef0123456789abcdef"
ROW_KEYS = ["repo", "path", "module", "language", "role", "content", "blob_sha", "loc", "complexity", "churn_90d"]


def _blank(text: str) -> str:
    """What the mask leaves of ``text``: every character but the line breaks becomes a space."""
    return re.sub(r"[^\r\n]", " ", text)


def _assert_same_shape(text: str, masked: str) -> None:
    assert len(masked) == len(text)
    assert [i for i, c in enumerate(text) if c in "\r\n"] == [i for i, c in enumerate(masked) if c in "\r\n"]
    assert all(m == o or m == " " for o, m in zip(text, masked))  # a character is kept or blanked, never changed


# ---------------------------------------------------------------------------
# lexing.mask
# ---------------------------------------------------------------------------


def test_mask_keeps_length_and_newlines():
    source = (
        'String a = "a//b"; // tail "x"\n'
        "char q = '\"'; int n = 1;\n"
        "/* one\n two if (x) */ int m = 2;\n"
        'String t = "esc \\" // still a string"; int k = 3;\n'
    )

    masked = mask(source, "java")

    assert masked == (
        "String a = " + _blank('"a//b"') + "; " + _blank('// tail "x"') + "\n"
        "char q = " + _blank("'\"'") + "; int n = 1;\n"
        + _blank("/* one\n two if (x) */") + " int m = 2;\n"
        "String t = " + _blank('"esc \\" // still a string"') + "; int k = 3;\n"
    )
    _assert_same_shape(source, masked)


def test_mask_java_literals_end_where_the_language_ends_them():
    # An unterminated string or char literal stops at the end of its line, never at the end of the file.
    assert mask('String s = "oops\nint after = 1;\n', "java") == "String s = " + _blank('"oops') + "\nint after = 1;\n"
    assert mask("char c = 'x\nint after = 1;\n", "java") == "char c = " + _blank("'x") + "\nint after = 1;\n"
    # An unterminated block comment runs to the end of the text.
    assert mask("int a; /* open\nint b;\n", "java") == "int a; " + _blank("/* open\nint b;\n")
    # Escapes: a backslash before the closing quote keeps the string open; an escaped backslash does not.
    assert mask('x = "a\\\\"; y = 1;', "java") == "x = " + _blank('"a\\\\"') + "; y = 1;"
    assert mask("c = '\\''; d = 1;", "java") == "c = " + _blank("'\\''") + "; d = 1;"
    # A text block spans lines and may hold quotes and comment markers.
    block = 'String t = """\n  say "hi" // not a comment\n  """; int z = 1;\n'
    assert mask(block, "java") == "String t = " + _blank('"""\n  say "hi" // not a comment\n  """') + "; int z = 1;\n"


def test_mask_keeps_carriage_returns():
    source = "int a; // note\r\nint b; /* x\r\ny */ int c;\r\n"

    masked = mask(source, "java")

    assert masked == "int a; " + _blank("// note") + "\r\nint b; " + _blank("/* x\r\ny */") + " int c;\r\n"
    _assert_same_shape(source, masked)


def test_mask_javascript_template_literals():
    source = (
        "var a = `one ${x} // two\nthree`; var b = 1;\n"
        "var c = `outer ${ `inner ${y}` + \"}\" } still outer`; var d = 2; // gone\n"
        "var e = 'it' + \"s\"; /* x */ var f = 3;\n"
    )

    masked = mask(source, "javascript")

    assert masked == (
        "var a = " + _blank("`one ${x} // two\nthree`") + "; var b = 1;\n"
        "var c = " + _blank("`outer ${ `inner ${y}` + \"}\" } still outer`") + "; var d = 2; " + _blank("// gone") + "\n"
        "var e = " + _blank("'it'") + " + " + _blank('"s"') + "; " + _blank("/* x */") + " var f = 3;\n"
    )
    _assert_same_shape(source, masked)
    assert mask("var u = `never closed ${ x\nmore", "javascript") == "var u = " + _blank("`never closed ${ x\nmore")


def test_mask_sql_and_jsp_comments():
    sql = (
        "SELECT 'it''s' FROM t -- IF here\n"
        "WHERE a = 'x -- not a comment'; /* LOOP\n WHEN */ q'[it's ]' end sq'y' tail\n"
    )
    jsp = (
        "<%-- if (x) --%><% if (a) { %>\n"
        "<!-- for (;;) --><p class='c'>L'ordine</p>\n"
        '<% String s = "while"; // for\n'
        "%>\n"
    )

    assert mask(sql, "sql") == (
        "SELECT " + _blank("'it''s'") + " FROM t " + _blank("-- IF here") + "\n"
        "WHERE a = " + _blank("'x -- not a comment'") + "; " + _blank("/* LOOP\n WHEN */") + " "
        + _blank("q'[it's ]'") + " end sq" + _blank("'y'") + " tail\n"
    )
    assert mask(jsp, "jsp") == (
        _blank("<%-- if (x) --%>") + "<% if (a) { %>\n"
        + _blank("<!-- for (;;) -->") + "<p class=" + _blank("'c'") + ">L" + _blank("'ordine</p>") + "\n"
        "<% String s = " + _blank('"while"') + "; " + _blank("// for") + "\n"
        "%>\n"
    )
    _assert_same_shape(sql, mask(sql, "sql"))
    _assert_same_shape(jsp, mask(jsp, "jsp"))


def test_mask_sql_other_quoting_forms():
    assert mask("x := q'(a'b)'; y := 1;", "sql") == "x := " + _blank("q'(a'b)'") + "; y := 1;"
    assert mask("x := Q'#a'b#'; y := 1;", "sql") == "x := " + _blank("Q'#a'b#'") + "; y := 1;"
    assert mask("x := nq'<a>'; y := 1;", "sql") == "x := " + _blank("nq'<a>'") + "; y := 1;"
    assert mask("x := '''';", "sql") == "x := " + _blank("''''") + ";"  # a string holding one quote
    assert mask("x := '' || 'a';", "sql") == "x := " + _blank("''") + " || " + _blank("'a'") + ";"
    assert mask("select 1 -- end", "sql") == "select 1 " + _blank("-- end")
    assert mask("select 'open\nstill open", "sql") == "select " + _blank("'open\nstill open")  # SQL strings span lines


def test_mask_shell_crontab_and_properties_comments():
    shell = (
        "#!/bin/sh\n"
        'if [ "$#" -gt 0 ]; then echo \'a # b\' # trailing\n'
        "fi\n"
        'x=${#arr[@]}; y=a#b; echo "it\'s" \\# not; # real\n'
    )
    assert mask(shell, "shell") == (
        _blank("#!/bin/sh") + "\n"
        "if [ " + _blank('"$#"') + " -gt 0 ]; then echo " + _blank("'a # b'") + " " + _blank("# trailing") + "\n"
        "fi\n"
        "x=${#arr[@]}; y=a#b; echo " + _blank('"it\'s"') + " \\# not; " + _blank("# real") + "\n"
    )
    cron = '# m h dom mon dow command\n0 23 * * 1-5 /opt/of/run.sh "arg one" # nightly\n'
    assert mask(cron, "crontab") == (
        _blank("# m h dom mon dow command") + "\n0 23 * * 1-5 /opt/of/run.sh " + _blank('"arg one"') + " " + _blank("# nightly") + "\n"
    )
    props = "# header\n! bang comment\n  ! indented\nkey=value # inline\nurl=jdbc:x#frag\nbang=a!b\nq='kept'\n"
    assert mask(props, "properties") == (
        _blank("# header") + "\n" + _blank("! bang comment") + "\n" + _blank("  ! indented") + "\n"
        "key=value " + _blank("# inline") + "\nurl=jdbc:x#frag\nbang=a!b\nq='kept'\n"
    )


@pytest.mark.parametrize("language", [None, "python", "xml", "yaml", "markdown", "text", "json", "cobol", "make"])
def test_mask_returns_other_languages_unchanged(language):
    source = "# not masked // nor this /* x */ 'a' \"b\" -- if\n"

    assert mask(source, language) == source


def test_mask_typescript_follows_the_javascript_rules():
    source = "const a = `x ${y} // z`; const b = 'it'; // gone\nlet c: string = \"s\"; /* if */ let d = 1;\n"

    masked = mask(source, "typescript")

    assert masked == mask(source, "javascript")
    assert masked == (
        "const a = " + _blank("`x ${y} // z`") + "; const b = " + _blank("'it'") + "; " + _blank("// gone") + "\n"
        "let c: string = " + _blank('"s"') + "; " + _blank("/* if */") + " let d = 1;\n"
    )


def test_mask_csharp_follows_the_java_rules():
    source = 'string a = "a//b"; // tail\nchar q = \'"\'; /* if\n */ int n = 1;\n'

    masked = mask(source, "csharp")

    assert masked == mask(source, "java")
    assert masked == (
        "string a = " + _blank('"a//b"') + "; " + _blank("// tail") + "\n"
        "char q = " + _blank("'\"'") + "; " + _blank("/* if\n */") + " int n = 1;\n"
    )


_FUZZ_ALPHABET = [
    '"', "'", "`", "/", "*", "\\", "\n", "\r", "#", "-", "<", "%", ">", "!", "{", "}", "$", "q", "Q", "[", "]",
    "(", ")", " ", "a", "if", "é", " ", "n",
]
_FUZZ_LANGUAGES = [
    "java", "javascript", "typescript", "csharp", "jsp", "sql", "shell", "crontab", "properties", None, "python",
]


@pytest.mark.parametrize("language", _FUZZ_LANGUAGES)
def test_mask_shape_survives_any_input(language):
    rng = random.Random(20261221)
    for _ in range(300):
        source = "".join(rng.choice(_FUZZ_ALPHABET) for _ in range(rng.randint(0, 60)))

        _assert_same_shape(source, mask(source, language))


# ---------------------------------------------------------------------------
# complexity
# ---------------------------------------------------------------------------


def test_complexity_ignores_comments_and_strings():
    source = '// if for while\nString s = "if && ||"; /* case catch */\nif (x) { }\n'

    assert complexity(mask(source, "java"), "java") == 1
    assert complexity(source, "java") > 1  # the same text, unmasked, is full of decision words


@pytest.mark.parametrize("language", ["typescript", "csharp"])
def test_complexity_of_typescript_and_csharp_ignores_comments_and_strings(language):
    source = '// if for while\nvar s = "if && ||"; /* case catch */\nif (x) { }\n'

    assert complexity(mask(source, language), language) == 1


def test_complexity_counts_decision_points():
    java = "if (a && b || c) { } for (;;) { } while (x) { } switch (k) { case 1: break; } try { } catch (E e) { }"
    assert complexity(java, "java") == 7  # if && || for while case catch
    assert complexity("else if (x) { } iffy = 1; format(); ", "java") == 1  # whole words only
    for language in ("javascript", "jsp", "typescript", "csharp"):
        assert complexity("if (a && b) { }", language) == 2
    assert complexity("", "java") == 0

    # `END IF` and `END LOOP` count too: the formula is an indicator, not McCabe.
    sql = "if a then null; elsif b then null; end if; loop exit when x; end loop; exception when others then null;"
    assert complexity(sql, "sql") == 8
    assert complexity("IF a THEN NULL; END IF; Exception WHEN x THEN NULL;", "sql") == 4
    assert complexity("select 1 from dual", "sql") == 0

    shell = "if [ a ] && [ b ]; then for x in y; do :; done; elif c; then while d; do :; done; fi; case $x in a) :;; esac"
    assert complexity(shell, "shell") == 6  # if && for elif while case


@pytest.mark.parametrize("language", [None, "xml", "markdown", "properties", "crontab", "python", "json", "yaml", "cobol"])
def test_complexity_is_none_without_a_rule(language):
    assert complexity("if (a && b) { }", language) is None


# ---------------------------------------------------------------------------
# language_of / role_of / module_of
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("a/B.java", "java"), ("w/x.jsp", "jsp"), ("w/js/a.js", "javascript"), ("w/a.ts", "typescript"),
        ("db/a.sql", "sql"), ("db/a.pks", "sql"), ("db/a.pkb", "sql"), ("db/a.pls", "sql"),
        ("b/run.sh", "shell"), ("r/application.properties", "properties"), ("pom.xml", "xml"),
        ("c/a.yml", "yaml"), ("c/a.yaml", "yaml"), ("c/a.json", "json"), ("w/a.html", "html"),
        ("w/a.css", "css"), ("README.md", "markdown"), ("notes.txt", "text"), ("t/a.py", "python"),
        ("x/Foo.cs", "csharp"), ("cb/a.cbl", "cobol"), ("cb/a.cob", "cobol"), ("cb/a.cpy", "copybook"),
        ("batch/crontab", "crontab"), ("Makefile", "make"), ("docker/Dockerfile", "docker"),
        ("src/A.JAVA", "java"), ("a.b.sql", "sql"),
        ("LICENSE", None), ("img/logo.png", None), (".gitignore", None), ("conf/app.ini", None), ("Crontab", None),
    ],
)
def test_language_of(path, language):
    assert language_of(path) == language


def test_role_of():
    # content wins over everything
    assert role_of("a/B.java", "java", "binary") == "binary"
    assert role_of("db/seed/a.sql", "sql", "link") == "link"
    assert role_of("vendor/lib", None, "submodule") == "submodule"
    # data: a path segment, or an extension
    assert role_of("db/seed/a.sql", "sql", "text") == "data"
    assert role_of("exchange/t.txt", "text", "text") == "data"
    assert role_of("src/test/Fixtures/a.json", "json", "text") == "data"
    assert role_of("x/data/y.xml", "xml", "text") == "data"
    assert role_of("export/a.csv", None, "text") == "data"
    assert role_of("export/a.TSV", None, "text") == "data"
    assert role_of("export/a.dat", None, "text") == "data"
    assert role_of("export/a.dump", None, "text") == "data"
    assert role_of("db/seeded/a.sql", "sql", "text") == "code"  # a segment, not a prefix
    # the name rule does not apply to programming languages: they stay code wherever they live (R30a)
    assert role_of("be/src/main/java/it/x/data/Foo.java", "java", "text") == "code"
    assert role_of("src/samples/run.sh", "shell", "text") == "code"
    assert role_of("fe/fixtures/a.js", "javascript", "text") == "code"
    assert role_of("fe/data/a.ts", "typescript", "text") == "code"
    assert role_of("web/samples/x.jsp", "jsp", "text") == "code"
    assert role_of("x/data/Foo.cs", "csharp", "text") == "code"
    assert role_of("tools/exchange/a.py", "python", "text") == "code"
    assert role_of("cb/data/a.cbl", "cobol", "text") == "code"
    assert role_of("cb/data/a.cpy", "copybook", "text") == "code"
    assert role_of("be/src/main/java/it/x/data/Foo.java", "java", "non-utf8") == "code"
    # ... while it still applies to every other file, and the extension rule to all of them
    assert role_of("db/seed/a.sql", "sql", "text") == "data"
    assert role_of("exchange/t.txt", "text", "text") == "data"
    assert role_of("exchange/a.xml", "xml", "text") == "data"
    assert role_of("fixtures/a.yml", "yaml", "text") == "data"
    assert role_of("samples/a.md", "markdown", "text") == "data"
    assert role_of("data/a.csv", None, "text") == "data"
    assert role_of("be/src/Rates.csv", None, "text") == "data"
    # build
    assert role_of("pom.xml", "xml", "text") == "build"
    assert role_of("be/pom.xml", "xml", "text") == "build"
    assert role_of("build.gradle", None, "text") == "build"
    assert role_of("app/settings.gradle", None, "text") == "build"
    assert role_of("package.json", "json", "text") == "build"
    assert role_of("Makefile", "make", "text") == "build"
    # config
    assert role_of("batch/crontab", "crontab", "text") == "config"
    assert role_of("be/src/main/resources/application.properties", "properties", "text") == "config"
    assert role_of("c/a.yml", "yaml", "text") == "config"
    assert role_of("web/WEB-INF/web.xml", "xml", "text") == "config"
    assert role_of("c/app.ini", None, "text") == "config"
    assert role_of("c/app.conf", None, "text") == "config"
    assert role_of("c/prod.env", None, "text") == "config"
    assert role_of(".env", None, "text") == "config"
    # doc
    assert role_of("README.md", "markdown", "text") == "doc"
    assert role_of("notes.txt", "text", "text") == "doc"
    # code
    assert role_of("a/B.java", "java", "text") == "code"
    assert role_of("db/plsql/pkg.sql", "sql", "text") == "code"
    assert role_of("w/x.jsp", "jsp", "text") == "code"
    assert role_of("a/B.java", "java", "non-utf8") == "code"  # an unreadable source is still a source
    assert role_of("docker/Dockerfile", "docker", "text") == "code"
    # doc for the rest
    assert role_of("LICENSE", None, "text") == "doc"
    assert role_of("img/logo.png", None, "text") == "doc"


@pytest.mark.parametrize(
    ("path", "text", "module"),
    [
        ("be/src/main/java/it/x/A.java", "package it.x;\n\npublic class A {}\n", "it.x"),
        ("be/src/main/java/it/x/A.java", "// head\npackage  it . x ;\n", "it.x"),
        ("be/src/main/java/it/x/A.java", "/*\npackage fake.one;\n*/\n// package fake.two;\npackage it.x;\n", "it.x"),
        ("be/src/main/java/it/x/A.java", 'String s = """\npackage no;\n""";', "be/src"),  # inside a text block
        ("be/src/main/java/Top.java", "public class Top {}\n", "be/src"),  # the default package: the directories
        ("be/src/main/java/it/x/A.java", None, "be/src"),  # no text (non-text file): the directories
        ("be/src/main/java/it/x/A.jav", "package it.x;", "be/src"),  # only .java files declare a package
        ("fe/webapp/js/a.js", "var a = 1;\n", "fe/webapp"),
        ("db/plsql/pkg.sql", "package p", "db/plsql"),
        ("batch/crontab", "0 1 * * * x\n", "batch"),
        ("pom.xml", "<project/>", "."),
        ("README.md", None, "."),
        ("be/pom.xml", "<project/>", "be"),
    ],
)
def test_module_of(path, text, module):
    assert module_of(path, text) == module


# ---------------------------------------------------------------------------
# inventory_rows / write_inventory on one shared repo
# ---------------------------------------------------------------------------

A_JAVA = (
    b"// Rif. ultima modifica: T-1\n"
    b"package it.x;\n"
    b"\n"
    b"public class A {\n"
    b"    // if never counts\n"
    b"    int f(int a, int b) { if (a > 0 && b > 0) { return 1; } return 0; }\n"
    b"}\n"
)
FILES: dict[str, bytes] = {
    "be/pom.xml": b"<project/>\n",
    "be/src/main/java/it/x/A.java": A_JAVA,
    "be/src/main/java/it/x/Latin1.java": b"package it.x;\n// caff\xe8 if\npublic class Latin1 { }\n",
    "be/src/main/java/Top.java": b"public class Top { }\n",
    "be/src/main/java/it/x/data/Foo.java": b"package it.x.data;\npublic class Foo { }\n",
    "db/seed/01_stati.sql": b"INSERT INTO T VALUES (1);\n",
    "db/plsql/pkg.sql": b"CREATE PACKAGE BODY p AS\nBEGIN\n  IF x THEN NULL; END IF; -- WHEN is ignored\nEND;\n",
    "batch/crontab": b"# every night\n0 23 * * * /opt/x/run.sh\n",
    "batch/run.sh": b"#!/bin/sh\nif [ -f x ] && [ -f y ]; then echo 'if'; fi\n",
    "fe/webapp/js/a.js": b"var a = 1;\n\n  \nif (a) {}\n",
    "lib/blob.bin": b"\x00\x01\x02",
    "exchange/t.txt": b"one record\n",
    "README.md": b"# Readme\n",
    "empty.txt": b"",
    "crlf.sql": b"-- c\r\nIF a THEN NULL; END IF;\r\n",
}
CHURN = {"be/src/main/java/it/x/A.java": 7, "batch/run.sh": 2, "no/such/file.java": 99}


@pytest.fixture(scope="module")
def inventory_repo(tmp_path_factory, git_run) -> tuple[Path, str]:
    """``(repo folder, commit sha)``: files of every kind, a symlink and a gitlink."""
    repo = tmp_path_factory.mktemp("inventory-repo")
    git_run(repo, "init", "-q")
    for rel, content in FILES.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    git_run(repo, "add", "-A")
    git_run(repo, "commit", "-q", "-m", "files", date=_PIN_DATE)
    link_target = git_run(repo, "hash-object", "-w", "--stdin", stdin=b"README.md")
    git_run(repo, "update-index", "--add", "--cacheinfo", f"120000,{link_target},alias.txt")
    git_run(repo, "update-index", "--add", "--cacheinfo", f"160000,{_GITLINK},vendor/lib")
    git_run(repo, "commit", "-q", "-m", "link and submodule", date=_PIN_DATE)
    return repo, git_run(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def inventory(inventory_repo) -> list[dict]:
    repo, pin = inventory_repo
    with RepoSnapshot(repo, pin) as snapshot:
        return inventory_rows(snapshot, "app", CHURN)


@pytest.fixture(scope="module")
def by_path(inventory) -> dict[str, dict]:
    return {row["path"]: row for row in inventory}


def test_constants():
    assert INVENTORY_PATH == "as-is/inventory.jsonl"
    assert (EXTRACTOR, EXTRACTOR_VERSION) == ("inventory", "1.0")


def test_every_file_of_the_tree_has_one_row_with_the_keys_in_order(inventory, inventory_repo):
    repo, pin = inventory_repo
    with RepoSnapshot(repo, pin) as snapshot:
        entries = {entry.path: entry for entry in snapshot.entries()}

    assert {row["path"] for row in inventory} == set(entries) == set(FILES) | {"alias.txt", "vendor/lib"}
    assert len(inventory) == len(entries)
    for row in inventory:
        assert list(row) == ROW_KEYS
        assert row["repo"] == "app"
        assert row["blob_sha"] == entries[row["path"]].blob_sha


def test_text_rows(by_path):
    java = by_path["be/src/main/java/it/x/A.java"]
    assert (java["module"], java["language"], java["role"], java["content"]) == ("it.x", "java", "code", "text")
    assert (java["loc"], java["complexity"], java["churn_90d"]) == (6, 2, 7)  # one blank line; `if` and `&&`
    foo = by_path["be/src/main/java/it/x/data/Foo.java"]
    assert (foo["module"], foo["language"], foo["role"]) == ("it.x.data", "java", "code")  # a package called `data` is code
    top = by_path["be/src/main/java/Top.java"]
    assert (top["module"], top["churn_90d"]) == ("be/src", 0)  # default package; no churn entry
    pom = by_path["be/pom.xml"]
    assert (pom["module"], pom["language"], pom["role"], pom["content"]) == ("be", "xml", "build", "text")
    assert (pom["loc"], pom["complexity"], pom["churn_90d"]) == (1, None, 0)
    seed = by_path["db/seed/01_stati.sql"]
    assert (seed["module"], seed["language"], seed["role"], seed["loc"], seed["complexity"]) == ("db/seed", "sql", "data", 1, 0)
    plsql = by_path["db/plsql/pkg.sql"]
    assert (plsql["module"], plsql["role"], plsql["loc"], plsql["complexity"]) == ("db/plsql", "code", 4, 2)
    cron = by_path["batch/crontab"]
    assert (cron["module"], cron["language"], cron["role"], cron["loc"], cron["complexity"]) == ("batch", "crontab", "config", 2, None)
    shell = by_path["batch/run.sh"]
    assert (shell["language"], shell["role"], shell["complexity"], shell["churn_90d"]) == ("shell", "code", 2, 2)
    js = by_path["fe/webapp/js/a.js"]
    assert (js["module"], js["role"], js["loc"], js["complexity"]) == ("fe/webapp", "code", 2, 1)  # blank and whitespace-only lines are not counted
    exchange = by_path["exchange/t.txt"]
    assert (exchange["module"], exchange["language"], exchange["role"], exchange["loc"]) == ("exchange", "text", "data", 1)
    readme = by_path["README.md"]
    assert (readme["module"], readme["role"], readme["loc"]) == (".", "doc", 1)
    empty = by_path["empty.txt"]
    assert (empty["content"], empty["loc"], empty["complexity"]) == ("text", 0, None)


def test_crlf_text_is_read_normalized(by_path):
    crlf = by_path["crlf.sql"]

    assert (crlf["loc"], crlf["complexity"]) == (2, 2)  # the LF-normalized lines, the comment masked


def test_non_utf8_file_is_inventoried_not_dropped(by_path):
    latin1 = by_path["be/src/main/java/it/x/Latin1.java"]

    assert latin1["content"] == "non-utf8"
    assert latin1["role"] == "code"
    assert latin1["language"] == "java"
    assert latin1["loc"] is None
    assert latin1["complexity"] is None
    assert latin1["module"] == "it.x"  # the package line is ASCII, so the file stays in its slice
    assert latin1["blob_sha"]


def test_binary_link_and_submodule_rows(by_path, inventory_repo, git_run):
    repo, _ = inventory_repo

    blob = by_path["lib/blob.bin"]
    assert (blob["content"], blob["role"], blob["language"], blob["module"]) == ("binary", "binary", None, "lib")
    assert (blob["loc"], blob["complexity"]) == (None, None)
    link = by_path["alias.txt"]
    assert (link["content"], link["role"], link["module"]) == ("link", "link", ".")
    assert (link["loc"], link["complexity"]) == (None, None)
    assert link["blob_sha"] == git_run(repo, "hash-object", "--stdin", stdin=b"README.md")
    module = by_path["vendor/lib"]
    assert (module["content"], module["role"], module["language"], module["module"]) == ("submodule", "submodule", None, "vendor")
    assert (module["loc"], module["complexity"], module["blob_sha"]) == (None, None, _GITLINK)


def test_rows_sorted_and_written_with_lf(inventory, tmp_path):
    paths = [row["path"] for row in inventory]
    assert paths == sorted(paths)

    digest = write_inventory(tmp_path, inventory)

    data = (tmp_path / INVENTORY_PATH).read_bytes()
    assert digest == hashlib.sha256(data).hexdigest()
    assert b"\r" not in data
    assert data.endswith(b"\n") and not data.endswith(b"\n\n")
    lines = data.decode("utf-8").split("\n")[:-1]
    assert len(lines) == len(inventory)
    assert [json.loads(line)["path"] for line in lines] == paths
    assert lines == [json.dumps(row, ensure_ascii=False) for row in inventory]
    assert all(list(json.loads(line)) == ROW_KEYS for line in lines)


def test_write_inventory_orders_by_repo_then_path_and_keeps_unicode(tmp_path):
    def row(repo: str, path: str) -> dict:
        return dict(zip(ROW_KEYS, [repo, path, ".", None, "doc", "text", "0" * 40, 1, None, 0]))

    rows = [row("b", "a.txt"), row("a", "z.txt"), row("a", "città/è.txt"), row("a", "m.txt")]

    first = write_inventory(tmp_path, rows)
    text = (tmp_path / INVENTORY_PATH).read_text(encoding="utf-8")
    second = write_inventory(tmp_path, list(reversed(rows)))

    assert [(json.loads(line)["repo"], json.loads(line)["path"]) for line in text.splitlines()] == [
        ("a", "città/è.txt"), ("a", "m.txt"), ("a", "z.txt"), ("b", "a.txt"),
    ]
    assert "città/è.txt" in text  # not escaped: ensure_ascii=False
    assert first == second  # the same rows give the same bytes, whatever order they came in


def test_write_inventory_of_nothing_is_an_empty_file_and_overwrites(tmp_path):
    (tmp_path / "as-is").mkdir()
    (tmp_path / INVENTORY_PATH).write_bytes(b"stale\n")

    digest = write_inventory(tmp_path, [])

    assert (tmp_path / INVENTORY_PATH).read_bytes() == b""
    assert digest == hashlib.sha256(b"").hexdigest()
