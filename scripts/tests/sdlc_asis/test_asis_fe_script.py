"""Task 3 (plan 04b) - the reader of the JavaScript of phase 4 (``sdlc_asis.fe_script``).

The reader is a pure function of the text of a script. It does not use ``lexing.mask(text, "javascript")``
alone: that mask does not know the regular expression literals (a quote inside one blanks the rest of its line),
and it closes an unterminated string at the end of its line without a word. These tests use texts in memory, and
then read the two scripts of the demo, in read-only mode.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from sdlc_asis import fe_script
from sdlc_asis.fe_markup import read_page
from sdlc_asis.fe_script import (
    Condition,
    Constant,
    Function,
    HttpCall,
    Script,
    ScriptParseError,
    handler_function,
    read_script,
)
from sdlc_asis.lexing import mask

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
JS = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code" / "fe" / "webapp" / "js"


def _signatures(script: Script) -> list[tuple[str, int, int, int]]:
    return [(f.name, f.arity, f.line, f.end_line) for f in script.functions]


def _function(script: Script, name: str, arity: int | None = None) -> Function:
    found = [f for f in script.functions if f.name == name and arity in (None, f.arity)]
    assert len(found) == 1, (name, arity, [f.name for f in script.functions])
    return found[0]


def _demo(name: str) -> Script:
    return read_script((JS / name).read_text(encoding="utf-8"))


def test_top_level_functions_with_arity_and_lines():
    text = (
        "// helpers\n"                                    # 1
        "function f(a, b) {\n"                            # 2
        "    return a + b;\n"                             # 3
        "}\n"                                             # 4
        "var g = function(x) { return x; };\n"            # 5
        "let h = function named() {\n"                    # 6
        "}\n"                                             # 7
        "const k = async function (p, q = 1, ...rest) {\n"  # 8
        "};\n"                                            # 9
        "function noArgs() { }\n"                         # 10
        "function  spaced ( a ,\n"                        # 11
        "                    b ) { return 1; }\n"         # 12
        "async function later(z) { return z; }\n"         # 13
    )
    script = read_script(text)
    assert isinstance(script, Script)
    assert _signatures(script) == [
        ("f", 2, 2, 4),
        ("g", 1, 5, 5),
        ("h", 0, 6, 7),
        ("k", 3, 8, 9),
        ("noArgs", 0, 10, 10),
        ("spaced", 2, 11, 12),
        ("later", 1, 13, 13),
    ]
    assert script.constants == ()
    assert script.http_calls == ()


def test_first_line_shifts_every_line_number():
    text = 'var N = 7;\nfunction f(a) {\n    if (a > N) {\n        fetch("/x");\n    }\n}\n'
    script = read_script(text, first_line=40)
    assert script.constants == (Constant("N", 7, 40),)
    assert _signatures(script) == [("f", 1, 41, 45)]
    assert script.functions[0].conditions == (Condition("a > N", 42),)
    assert script.http_calls == (HttpCall("GET", "/x", 43, "f", 1),)
    assert read_script(text) == read_script(text, 1)


def test_nested_functions_are_not_nodes():
    text = (
        "function outer(a) {\n"
        "    function inner(b) { return b; }\n"
        "    var other = function (c) { if (c) { return c; } return 0; };\n"
        "    return inner(a) + other(a);\n"
        "}\n"
        "(function () {\n"
        "    function hidden() {}\n"
        "})();\n"
        "if (true) { function conditional() {} }\n"
        "var table = { run: function (x) { return x; } };\n"
        "function after(a) { return a; }\n"
    )
    script = read_script(text)
    assert _signatures(script) == [("outer", 1, 1, 5), ("after", 1, 11, 11)]
    outer = script.functions[0]
    # the body of a nested function belongs to the top-level function that holds it
    assert outer.calls == ("inner", "other")
    assert outer.conditions == (Condition("c", 3),)


def test_duplicate_function_keeps_the_first():
    text = (
        "function dup(a) { return 1; }\n"
        "function dup(a) { return 2; }\n"
        "function dup(a, b) { return 3; }\n"
        "var dup = function (z) { return 4; };\n"
    )
    script = read_script(text)
    # same name and arity is the same id (M:@<path>#dup/1): the first one stays; another arity is another id
    assert _signatures(script) == [("dup", 1, 1, 1), ("dup", 2, 3, 3)]
    assert _function(script, "dup", 1).line == 1


def test_constants_are_resolved_and_booleans_skipped():
    text = (
        'var MAX_QTA_RIGA = 9999;\n'          # 1
        'var NOME = "x";\n'                   # 2
        "var flag = false;\n"                 # 3
        "var on = true, N2 = 5;\n"            # 4  (a declaration list: N2 is read, on is not)
        "const RATE = 0.25, MIN = -1, HEX = 0xFF;\n"  # 5
        "let SEP = 'a\\'b', EMPTY = \"\";\n"  # 6
        "var COMPUTED = 2 * 3;\n"             # 7
        "var NOTHING = null;\n"               # 8
        "var LATER\n"                         # 9  (no value)
        "  = 12\n"                            # 10
        "var invioInCorso = false\n"          # 11
        "function f() { var LOCAL = 3; }\n"   # 12 (not top level)
        'var TEXT = "a;b,c";\n'               # 13
        "var CONCAT = 'a' + 'b';\n"           # 14
    )
    script = read_script(text)
    assert script.constants == (
        Constant("MAX_QTA_RIGA", 9999, 1),
        Constant("NOME", "x", 2),
        Constant("N2", 5, 4),
        Constant("RATE", 0.25, 5),
        Constant("MIN", -1, 5),
        Constant("HEX", 255, 5),
        Constant("SEP", "a'b", 6),
        Constant("EMPTY", "", 6),
        Constant("LATER", 12, 9),
        Constant("TEXT", "a;b,c", 13),
    )
    assert isinstance(script.constants[0].value, int) and not isinstance(script.constants[0].value, bool)
    assert isinstance(script.constants[3].value, float)


def test_conditions_and_calls_of_a_function():
    text = (
        "var LIMITE = 100;\n"                                         # 1
        "var ALTRO = 1;\n"                                            # 2
        "function check(form, n) {\n"                                 # 3
        '    if (!soloCifre(leggi(form, "codCli"))) {\n'              # 4
        "        return false;\n"
        "    } else if (n > LIMITE\n"                                 # 6
        "               && n < 10) {\n"
        "        return true;\n"
        "    }\n"
        "    var f = function () { if (x) { y(); } };\n"              # 10
        "    while (n--) { step(n); }\n"                              # 11
        "    helper.run(n);\n"                                        # 12
        "    obj.if (n);\n"                                           # 13
        '    var msg = "if (never) { trim(z); }";\n'                  # 14
        "    // if (commented) { hidden(); }\n"                        # 15
        "    return trim(n) + trim(form) + new Thing(1);\n"           # 16
        "}\n"
        "function shadow(LIMITE) { return LIMITE + ALTRO; }\n"        # 18
    )
    script = read_script(text)
    check = _function(script, "check")
    assert check.conditions == (
        Condition('!soloCifre(leggi(form, "codCli"))', 4),
        Condition("n > LIMITE && n < 10", 6),
        Condition("x", 10),
    )
    assert check.calls == ("Thing", "leggi", "soloCifre", "step", "trim", "y")
    assert check.constants_used == ("LIMITE",)
    # a parameter that has the name of a constant hides it
    assert _function(script, "shadow").constants_used == ("ALTRO",)
    assert _function(script, "shadow").calls == ()


def test_http_calls_with_literal_and_variable_urls():
    text = (
        'fetch("/api/ordini");\n'                                          # 1
        "function salva(o, url, verbo) {\n"                                # 2
        "    var xhr = new XMLHttpRequest();\n"
        '    xhr.open("POST", "/api/ordini/" + o.id);\n'                   # 4
        '    xhr.open("put", url);\n'                                      # 5
        '    xhr.open(verbo, "/api/x");\n'                                 # 6
        '    fetch(url, {method: "DELETE"});\n'                            # 7
        '    fetch("/api/y", {headers: {}});\n'                            # 8
        '    fetch("/api/z", {method: verbo});\n'                          # 9
        '    $.get("/api/clienti");\n'                                     # 10
        '    $.post("/api/clienti", {a: 1});\n'                            # 11
        '    $.ajax({url: "/api/fatture", type: "POST"});\n'               # 12
        '    jQuery.ajax({url: url, method: "patch"});\n'                  # 13
        '    $.ajax("/api/doc");\n'                                        # 14
        "    window.open(url, nome, opzioni);\n"
        '    // fetch("/api/commented");\n'
        '    var s = "fetch(\'/api/in-a-string\')";\n'
        "    popup.open(url);\n"
        "}\n"
        'function other() { return fetch(`/api/tpl`) && fetch(`/api/${id}`); }\n'  # 20
        'xhr2.open("GET", "/api/top");\n'                                  # 21
    )
    script = read_script(text)
    assert script.http_calls == (
        HttpCall("GET", "/api/ordini", 1, None, None),
        HttpCall("POST", None, 4, "salva", 3),
        HttpCall("PUT", None, 5, "salva", 3),
        HttpCall(None, "/api/x", 6, "salva", 3),
        HttpCall("DELETE", None, 7, "salva", 3),
        HttpCall("GET", "/api/y", 8, "salva", 3),
        HttpCall(None, "/api/z", 9, "salva", 3),
        HttpCall("GET", "/api/clienti", 10, "salva", 3),
        HttpCall("POST", "/api/clienti", 11, "salva", 3),
        HttpCall("POST", "/api/fatture", 12, "salva", 3),
        HttpCall("PATCH", None, 13, "salva", 3),
        HttpCall("GET", "/api/doc", 14, "salva", 3),
        HttpCall("GET", "/api/tpl", 20, "other", 0),
        HttpCall("GET", None, 20, "other", 0),
        HttpCall("GET", "/api/top", 21, None, None),
    )


@pytest.mark.parametrize(
    ("attribute", "expected"),
    [
        ("return controllaOrdine(this)", "controllaOrdine"),
        ("  return   controllaFiltro (this) ;", "controllaFiltro"),
        ("controllaFiltro(this); return false;", "controllaFiltro"),
        ("javascript:go(this)", "go"),
        ("if (!check(this)) return false;", "check"),
        ("return !!validate(this) && other(this)", "validate"),
        # fatture.jsp:107: an escaped apostrophe and a JSP expression in the raw text of the attribute
        ("return confermaAzione('Emettere la fattura per l\\'ordine <%= h(o.getNumOrdine()) %>?')", "confermaAzione"),
        ("return confermaAzione(\"Un \\\"ordine\\\" <%= \"x\" %>\")", "confermaAzione"),
        ("return f(&quot;a&quot;)", "f"),
        ("return confirm('a(b)')", None),
        ("return confirm('http://x/y') && go(this)", "go"),
        # the dialogs of the browser are not the validator: the first call that is not one of them
        ("if (!confirm('x')) return false; return controllaOrdine(this);", "controllaOrdine"),
        ("alert('x'); prompt('y'); return f(this)", "f"),
        ("return false", None),
        ("", None),
        ("   ", None),
        (None, None),
        ("return this.form.check(this)", None),
        ("return Validator.check(this)", None),
        ("return f('unterminated", None),
    ],
)
def test_handler_function_from_an_attribute(attribute, expected):
    assert handler_function(attribute) == expected


def test_regex_literal_with_a_quote_or_a_brace():
    text = (
        "function a(s) { return /['{]/.test(s); }\n"                                     # 1
        'function b(s) { return s.replace(/"/g, "") + /\\}/.source; }\n'                 # 2
        "function c(s) {\n"                                                              # 3
        "    var r = /[/]'`/i;\n"                                                        # 4  a slash inside a class
        "    if (/\\(/.test(s)) {\n"                                                     # 5
        "        return 1;\n"
        "    }\n"
        "    return s.split(/\\//).length;\n"                                            # 8  // inside a regex
        "}\n"
        "var d = 10 / 2 / 5;\n"                                                          # 10 divisions, not a regex
        "function e(x) { return x / 2 + (x) / 3 + x[0] / 4; }\n"                         # 11
        "function f(x) {\n"                                                              # 12
        '    return typeof x == "string" ? /^"[a-z]+$/.test(x) : /\\/*\\*\\//.test(x);\n'  # 13  /* inside a regex
        "}\n"
        "function g(x) { return x.replace(/(\\d+)\\{2}/g, '$1') + 'ok'; }\n"             # 15
        "function h() { return 1; }\n"                                                   # 16
        "function k(i) { return i++ / 2 + i-- / 3; }\n"                                  # 17 postfix, then a division
        "var m = (x) => /a'b/.test(x);\n"                                                # 18 not a node, still balanced
        "function n(i) { return /}/.test(i) ? i : 0; }\n"                                # 19
    )
    script = read_script(text)
    assert _signatures(script) == [
        ("a", 1, 1, 1),
        ("b", 1, 2, 2),
        ("c", 1, 3, 9),
        ("e", 1, 11, 11),
        ("f", 1, 12, 14),
        ("g", 1, 15, 15),
        ("h", 0, 16, 16),
        ("k", 1, 17, 17),
        ("n", 1, 19, 19),
    ]
    assert script.constants == ()
    # the text of a condition is read in the original text, regular expression included
    assert _function(script, "c").conditions == (Condition("/\\(/.test(s)", 5),)
    assert _function(script, "c").calls == ()


def test_comments_strings_and_templates_hide_braces():
    script = read_script(_COMMENTS_AND_STRINGS)
    assert _signatures(script) == [("f", 0, 5, 5), ("g", 0, 6, 6)]
    assert script.constants == ()


def test_empty_and_declaration_free_texts():
    assert read_script("") == Script((), (), ())
    assert read_script("\n// nothing\n   \n") == Script((), (), ())
    assert read_script("window.onload = function () { init(); };\n").functions == ()


@pytest.mark.parametrize(
    "text",
    [
        "function f(a) {\n  return 1;\n",  # the brace never closes
        "function f(a {\n  return 1;\n}\n",  # a parenthesis never closes
        "function f(a) { return g(1; }\n",  # `)` expected, `}` found
        "var t = [1, 2;\nfunction f() {}\n",
        "function f() {} }\n",  # a stray `}`
        "function f() {} )\n",
        "var s = \"abc;\nfunction f() {}\n",  # a string that stops at the end of its line
        "var s = 'abc\n",
        "function f() { return 'a\\\n",  # an escape at the end of the text
        "var s = `abc\n",
        "/* never closed\nfunction f() {}\n",
        "var t = `a ${ {",
        "function f(a)\n",  # a header without a body
        "var f = function (a)\n",
    ],
)
def test_unclosed_body_raises_script_parse_error(text):
    with pytest.raises(ScriptParseError):
        read_script(text)


def test_script_parse_error_is_a_value_error_with_the_line():
    assert issubclass(ScriptParseError, ValueError)
    with pytest.raises(ScriptParseError, match="line 3"):
        read_script("function f() {}\nvar a = 1;\nvar s = 'x\n")
    with pytest.raises(ScriptParseError, match="line 40"):
        read_script("var s = 'x\n", first_line=40)


def test_crlf_text_reads_like_lf_text():
    lf = 'var A = "x";\nfunction f(a) {\n    if (a) {\n        return 1;\n    }\n}\n'
    assert read_script(lf.replace("\n", "\r\n")) == read_script(lf)


def test_handler_function_on_the_demo_forms():
    handlers = {}
    for name in ("ordini.jsp", "fatture.jsp", "clienti-admin.jsp", "ordine-dettaglio.jsp"):
        page = read_page((JS.parent / name).read_text(encoding="utf-8"), "jsp")
        handlers[name] = [(form.key, handler_function(form.onsubmit)) for form in page.forms if form.onsubmit]
    assert handlers == {
        "ordini.jsp": [("filtro", "controllaFiltro"), ("nuovoOrdine", "controllaOrdine")],
        "fatture.jsp": [(f"form@L{line}", "confermaAzione") for line in (106, 120, 141)],
        "clienti-admin.jsp": [("cliente", "controllaCliente")],
        "ordine-dettaglio.jsp": [],
    }


@pytest.mark.parametrize("name", ["comune.js", "ordine.js"])
def test_a_truncated_script_never_raises_anything_but_script_parse_error(name):
    text = (JS / name).read_text(encoding="utf-8")
    for end in range(0, len(text) + 1, 7):
        try:
            read_script(text[:end])
        except ScriptParseError:
            pass


@pytest.mark.parametrize("keyword", ["var", "let", "const"])
@pytest.mark.parametrize("literal", ['"x"', "'x'", "`x`", "`a${1}b`", "`two\nlines`", "/x/g", "/[/]'/"])
def test_a_literal_is_not_a_space_before_the_next_declaration(keyword, literal):
    # without a `;` the function of the next line is a declaration: S holds the literal, not the function
    for tail in ("", ";"):
        script = read_script(f"{keyword} S = {literal}{tail}\nfunction f(a) {{ return a; }}\n")
        assert [(f.name, f.arity, f.line) for f in script.functions] == [("f", 1, 2 + literal.count("\n"))]


def test_a_function_after_an_assignment_that_ends_with_a_literal():
    text = 'window.x = "s"\nfunction f() {}\nwindow.y = `t`\nfunction g() {}\nwindow.z = /u/\nfunction h() {}\n'
    assert [f.name for f in read_script(text).functions] == ["f", "g", "h"]


def _page_script(*lines: str) -> Script:
    """The script of the inline block of a page, as ``read_frontend_file`` reads it (a JSP element is a run of NUL)."""
    page = read_page("<script>\n" + "".join(line + "\n" for line in lines) + "</script>\n", "jsp")
    (inline,) = page.inline_scripts
    return read_script(inline.text, inline.first_line)


def test_a_jsp_element_in_a_page_script_is_not_a_value():
    script = _page_script(
        "var ctx = <%= x %>",  # 2: no `;`, and the value is not known
        "function f(a) { return a; }",  # 3
        "var x = <%= y %>;",  # 4
        'var y = "<%= y %>";',  # 5
        'var z = "<%= z %>/app";',  # 6
        "var LIMITE = 5;",  # 7
        'function g(a) { return fetch("<%= base %>/api"); }',  # 8
        "var w = <%-- a JSP comment is not there --%> 6;",  # 9
        "var v = <% a(); %> // note",  # 10
        "function h() {}",  # 11
        "var u = /* a */ <%= u %> /* b */",  # 12
        "function i() {}",  # 13
    )
    assert [(f.name, f.line) for f in script.functions] == [("f", 3), ("g", 8), ("h", 11), ("i", 13)]
    assert script.constants == (Constant("LIMITE", 5, 7), Constant("w", 6, 9))
    assert script.http_calls == (HttpCall("GET", None, 8, "g", 1),)


def test_a_jsp_element_in_a_condition_is_a_star():
    script = _page_script(
        "function check(f) {",  # 2
        "  if (f.q.value > <%= max %>) { return false; }",  # 3
        "  if (ruolo == '<%= role %>') { return false; }",  # 4
        "  if (<%= a %><%= b %> || f.c.value) { return true; }",  # 5: two elements side by side are one star
        "}",
    )
    assert [condition.text for condition in script.functions[0].conditions] == [
        "f.q.value > *", "ruolo == '*'", "* || f.c.value",
    ]


def test_a_string_with_a_nul_character_is_not_a_literal():
    script = read_script('var A = "x\x00y";\nvar B = "ok";\nfetch("/a\x00b");\n')
    assert script.constants == (Constant("B", "ok", 2),)
    assert script.http_calls == (HttpCall("GET", None, 3, None, None),)


_PLAIN_JS = (
    'var PAD = "    ";',  # 1
    'var MSG = "Errore:    campo obbligatorio";',  # 2
    "var MAX =    ",  # 3: blanks at the end of the line
    "    9999;",  # 4
    "var f =    ",  # 5
    "    function (a) { return a; };",  # 6
    'fetch("/api/a    b");',  # 7
)


@pytest.mark.parametrize("read", [lambda *lines: read_script("".join(f"{line}\n" for line in lines)), _page_script])
def test_a_run_of_blanks_is_white_space_in_a_js_file_and_in_a_page_script(read):
    script = read(*_PLAIN_JS)
    first = script.constants[0].line  # a page script starts on the line of its tag
    assert script.constants == (
        Constant("PAD", "    ", first),
        Constant("MSG", "Errore:    campo obbligatorio", first + 1),
        Constant("MAX", 9999, first + 2),
    )
    assert [(f.name, f.line) for f in script.functions] == [("f", first + 4)]
    assert script.http_calls[0].url == "/api/a    b"


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ('$.ajax({url: "/api/x",\n  // verb\n  type: "POST"});', ("POST", "/api/x")),
        ('fetch("/x", {\n  // the verb\n  method: "POST"\n});', ("POST", "/x")),
        ('$.ajax({\n  // endpoint\n  url: "/api/x",\n  type: "POST"\n});', ("POST", "/api/x")),
        ('fetch("/x", {/* v */ method: "PUT"});', ("PUT", "/x")),
        ('$.ajax({ /* a */ /* b */ type: "DELETE", url: "/d" });', ("DELETE", "/d")),
        ('$.ajax({\n  // url: "/old",\n  url: "/new"\n});', ("GET", "/new")),
        ('$.ajax({\n  // quoted\n  "url": "/q",\n  /* too */ \'type\': "POST"\n});', ("POST", "/q")),
        ('$.ajax({\n  // type: "GET",\n  type: "POST", url: "/p"\n});', ("POST", "/p")),
        ('$.ajax({\n // a, b: "c"\n data: {type: "GET"},\n // v\n type: "PUT",\n url: "/u"\n});', ("PUT", "/u")),
    ],
)
def test_a_comment_before_a_key_does_not_hide_it(call, expected):
    (found,) = read_script(call + "\n").http_calls
    assert (found.method, found.url) == expected


@pytest.mark.parametrize("operator", ["++", "--"])
def test_a_postfix_operator_does_not_make_the_next_function_an_expression(operator):
    script = read_script(f"var i = 0;\ni{operator}\nfunction f() {{}}\nj{operator} // note\nfunction g() {{}}\n")
    assert [(f.name, f.line) for f in script.functions] == [("f", 3), ("g", 5)]


def test_unicode_escapes_of_a_string_constant():
    text = (
        'var A = "\\ud83d\\ude00";\n'  # 1: a pair of surrogates is one character
        'var B = "\\u{1F600}";\n'  # 2
        'var C = "\\ud83d";\n'  # 3: an unpaired surrogate: the value is not known
        'var D = "\\u{110000}";\n'  # 4: out of range
        'var E = "\U0001F600";\n'  # 5: the character itself
        'var F = "\\u00e9\\x41";\n'  # 6
    )
    constants = read_script(text).constants
    assert constants == (
        Constant("A", "\U0001F600", 1),
        Constant("B", "\U0001F600", 2),
        Constant("E", "\U0001F600", 5),
        Constant("F", "\u00e9A", 6),
    )
    for constant in constants:
        constant.value.encode("utf-8")  # what a writer does with it


def test_an_inline_script_of_a_page_with_a_jsp_element():
    page = read_page(
        "<html><body>\n"
        "<script>\n"
        'var ctx = "<%= request.getContextPath() %>"\n'
        "var MAX = 7\n"
        "function f(a) { return a > MAX; }\n"
        "</script>\n"
        "</body></html>\n",
        "jsp",
    )
    (inline,) = page.inline_scripts
    script = read_script(inline.text, inline.first_line)
    assert [(f.name, f.line, f.constants_used) for f in script.functions] == [("f", 5, ("MAX",))]
    assert script.constants == (Constant("MAX", 7, 4),)


def test_string_constants_next_to_comments_and_escapes():
    text = (
        'var A = "x" // note\n'  # 1
        'var B = "y" /* note */;\n'  # 2
        'var C = /* note */ "z";\n'  # 3
        "var D = 'it\\'s';\n"  # 4
        'var E = "\\u00e9\\x41\\n";\n'  # 5
        "var F = 1e3, G = 1e999, H = .5;\n"  # 6
        'var I = "a" + "b";\n'  # 7
        'var J = "a" "b";\n'  # 8
    )
    assert read_script(text).constants == (
        Constant("A", "x", 1),
        Constant("B", "y", 2),
        Constant("C", "z", 3),
        Constant("D", "it's", 4),
        Constant("E", "éA\n", 5),
        Constant("F", 1000.0, 6),
        Constant("H", 0.5, 6),
    )


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ('$.ajax({url: "/a", data: {type: "POST", url: "/zzz"}});', ("GET", "/a")),
        ("$.ajax({data: {url: '/zzz'}, url: u});", ("GET", None)),
        ('$.ajax({headers: {method: "x"}, method: "PATCH", url: "/p"});', ("PATCH", "/p")),
        ("$.ajax({'url': '/q', \"type\": 'delete'});", ("DELETE", "/q")),
        ('$.ajax({url: "/c" + id, type: "POST"});', ("POST", None)),
        ('fetch("/f", {body: {method: "PUT"}});', ("GET", "/f")),
        ('fetch("/g", {body: "method: PUT"});', ("GET", "/g")),
    ],
)
def test_object_options_are_read_at_the_first_level_only(call, expected):
    (found,) = read_script(call + "\n").http_calls
    assert (found.method, found.url) == expected


def test_duplicate_function_keeps_the_first_and_its_http_calls():
    text = 'function a(x) { fetch("/1"); }\nfunction a(x, y) { fetch("/2"); }\nfunction a(z) { fetch("/3"); }\n'
    script = read_script(text)
    assert _signatures(script) == [("a", 1, 1, 1), ("a", 2, 2, 2)]
    # the call of the dropped duplicate stays, on the id that survived (same name, same arity)
    assert [(c.url, c.function, c.arity) for c in script.http_calls] == [("/1", "a", 1), ("/2", "a", 2), ("/3", "a", 1)]


def test_identifiers_let_the_caller_resolve_constants_of_other_scripts():
    shared = read_script("var LIMITE = 9999;\nvar NOME = 'x';\n")
    page = read_script(
        "function check(q, NOME) {\n"
        "    if (q > LIMITE && obj.LIMITE2 == NOME) { return this.q; }\n"
        "    return typeof q == 'number' ? helper(q) : null;\n"
        "}\n"
    )
    check = page.functions[0]
    assert check.constants_used == ()  # LIMITE is not a constant of THIS script
    # not the parameters, not a name after a dot, not a keyword, not a word of a string
    assert check.identifiers == ("LIMITE", "helper", "obj")
    assert {constant.name for constant in shared.constants} & set(check.identifiers) == {"LIMITE"}


def test_a_name_that_the_body_declares_is_not_a_use_of_the_constant_of_the_same_name():
    script = read_script(
        "var MAX = 10;\nvar LIMIT = 5;\nvar STEP = 2;\nvar NAME = 'n';\nvar TOP = 1;\nvar EACH = 7;\nvar OTHER = 8;\n"
        "function check(f) {\n"
        "    var MAX = parseInt(f.limit.value, 10);\n"  # a local of the same name as a constant
        "    if (f.qta.value > MAX) { return false; }\n"
        "    for (var i = 0, LIMIT = 3; i < LIMIT; i++) { step(i); }\n"  # a declaration list, in a loop head
        "    let a, STEP = 4;\n"  # a name without a value, then one with a value
        "    try { run(); } catch (NAME) { return NAME; }\n"  # the parameter of a catch
        "    function TOP() { return 1; }\n"  # a function declared inside
        "    return a + STEP + TOP() + list.map(function (EACH) { return EACH + OTHER; });\n"
        "}\n"
        "function use() { return MAX + LIMIT + STEP + NAME + TOP; }\n"  # the same names, never declared there
        "function late(n) { var n = MAX; return n + MAX; }\n"  # the parameter and the local are one name
    )
    check, use, late = (_function(script, name) for name in ("check", "use", "late"))
    # MAX, LIMIT, STEP, NAME, TOP and EACH are names of the function itself; OTHER is the constant it reads
    assert check.constants_used == ("OTHER",)
    assert check.identifiers == ("OTHER", "list", "parseInt", "run", "step")
    assert use.constants_used == ("LIMIT", "MAX", "NAME", "STEP", "TOP")
    assert late.constants_used == ("MAX",) and late.identifiers == ("MAX",)
    assert script.constants[0] == Constant("MAX", 10, 1)  # the constant itself is still a constant of the script


def test_a_template_closed_by_the_last_character_is_closed():
    read_script("var t = `abc`")
    read_script("var t = `a${`b`}c`")
    for text in ("var t = `abc", "var t = `a${`b`}c", "var t = `a${ "):
        with pytest.raises(ScriptParseError, match="template"):
            read_script(text)


# -- parity with lexing.mask ---------------------------------------------------------------------------------------

_REGEX_LITERAL = re.compile(r"/.+/[a-z]*")
_COMMENTS_AND_STRINGS = (
    "// it's a comment with { an open brace\n"
    "/* a block ' \" ` {\n"
    "   over two lines */\n"
    "var msg = `a ${ \"}\" + `n${ '{' }` } { b`;\n"
    "function f() { return 'it\\'s {' + \"}\\\"\" + `}`; }\n"
    "function g() { return 1; } // } trailing\n"
)
_ESCAPES_AND_SLASHES = (
    'var u = "http://x\\\\" + \'a//b\' + "q\\"/*"; // tail\n'
    "var v = `a\\`${ 1 / 2 }b` /* c */ + 'x';\n"
    "function h(a) { return a / 2 / 3; }\n"
)


def _differences_with_lexing(text: str) -> tuple[list[int], list[str]]:
    """``(offsets that lexing.mask blanks and fe_script keeps, the runs of text that only fe_script blanks)``."""
    mine = fe_script._clean(text, fe_script._Lines(text, 1)).replace("\x00", " ")
    theirs = mask(text, "javascript")
    assert len(mine) == len(theirs) == len(text)
    missed = [i for i, char in enumerate(text) if theirs[i] != char and mine[i] != theirs[i]]
    runs: list[str] = []
    previous = -2
    for i, char in enumerate(text):
        if mine[i] != char and theirs[i] == char:
            if i == previous + 1:
                runs[-1] += char
            else:
                runs.append(char)
            previous = i
    return missed, runs


@pytest.mark.parametrize("text", [_COMMENTS_AND_STRINGS, _ESCAPES_AND_SLASHES], ids=["comments", "escapes"])
def test_the_blanked_text_is_the_mask_of_lexing_without_regular_expressions(text):
    # strings, templates and comments are lexing's; only a regular expression literal is fe_script's own
    assert _differences_with_lexing(text) == ([], [])


@pytest.mark.parametrize(("name", "regexes"), [("comune.js", 4), ("ordine.js", 3)])
def test_the_blanked_text_of_the_demo_differs_from_lexing_only_in_regular_expressions(name, regexes):
    missed, runs = _differences_with_lexing((JS / name).read_text(encoding="utf-8"))
    assert missed == []
    assert len(runs) == regexes
    assert all(_REGEX_LITERAL.fullmatch(run) for run in runs), runs


def test_demo_scripts():
    comune = _demo("comune.js")
    ordine = _demo("ordine.js")
    assert [(f.name, f.arity, f.line) for f in comune.functions] == [
        ("trim", 1, 10),
        ("isVuoto", 1, 17),
        ("cerca", 1, 21),
        ("leggi", 2, 25),
        ("mostraErrore", 2, 34),
        ("ripulisciErrori", 1, 49),
        ("confermaAzione", 1, 62),
        ("formattaImporto", 1, 67),
        ("leggiImporto", 1, 76),
        ("soloCifre", 1, 81),
        ("dataOk", 1, 86),
        ("apriFinestra", 4, 98),
        ("evidenzia", 2, 110),
        ("bloccaDoppioInvio", 1, 117),
        ("aggiornaPagina", 0, 131),
    ]
    assert [(f.name, f.arity, f.line) for f in ordine.functions] == [
        ("quantitaOk", 1, 13),
        ("partitaIvaOk", 1, 24),
        ("prezzoOk", 1, 34),
        ("emailOk", 1, 39),
        ("capOk", 1, 46),
        ("provinciaOk", 1, 50),
        ("controllaOrdine", 1, 55),
        ("controllaCliente", 1, 92),
        ("controllaFiltro", 1, 128),
        ("aggiornaRiga", 2, 144),
        ("aggiornaTotale", 1, 159),
        ("avanzaOrdine", 3, 175),
    ]
    assert (len(comune.functions), len(ordine.functions)) == (15, 12)
    piva = _function(ordine, "partitaIvaOk", 1)
    assert (piva.line, piva.end_line) == (24, 32)
    assert _function(comune, "aggiornaPagina").end_line == 133
    # constants: invioInCorso is a boolean flag, so it is not one
    assert comune.constants == (
        Constant("COLORE_ERRORE", "#ffd6d6", 5),
        Constant("COLORE_NORMALE", "#ffffff", 6),
        Constant("FINESTRA_LARGHEZZA", 640, 7),
        Constant("FINESTRA_ALTEZZA", 480, 8),
    )
    assert ordine.constants == (
        Constant("MAX_QTA_RIGA", 9999, 6),
        Constant("LUNGHEZZA_PIVA", 11, 7),
        Constant("LUNGHEZZA_PIVA_ESTESA", 16, 8),
        Constant("RIGHE_FORM_ORDINE", 5, 11),
    )
    # the limits of the client (trap T-FE-01) sit under the functions that compare them
    assert _function(ordine, "quantitaOk").constants_used == ("MAX_QTA_RIGA",)
    assert _function(ordine, "quantitaOk").identifiers == ("MAX_QTA_RIGA", "isNaN")
    assert _function(ordine, "partitaIvaOk").constants_used == ("LUNGHEZZA_PIVA", "LUNGHEZZA_PIVA_ESTESA")
    assert _function(ordine, "controllaOrdine").constants_used == ("RIGHE_FORM_ORDINE",)
    assert _function(ordine, "controllaCliente").constants_used == ()
    assert _function(comune, "mostraErrore").constants_used == ("COLORE_ERRORE",)
    assert _function(comune, "apriFinestra").constants_used == ("FINESTRA_ALTEZZA", "FINESTRA_LARGHEZZA")
    assert _function(ordine, "partitaIvaOk").conditions == (
        Condition("isVuoto(piva)", 25),
        Condition("piva.length == LUNGHEZZA_PIVA || piva.length == LUNGHEZZA_PIVA_ESTESA", 28),
    )
    assert _function(ordine, "controllaCliente").calls == (
        "bloccaDoppioInvio",
        "capOk",
        "emailOk",
        "isVuoto",
        "leggi",
        "mostraErrore",
        "partitaIvaOk",
        "prezzoOk",
        "provinciaOk",
        "ripulisciErrori",
    )
    assert _function(ordine, "controllaOrdine").calls == (
        "alert",
        "bloccaDoppioInvio",
        "isVuoto",
        "leggi",
        "mostraErrore",
        "parseInt",
        "quantitaOk",
        "ripulisciErrori",
        "soloCifre",
        "trim",
    )
    # 35 conditions of `if`: 10 in comune.js, 25 in ordine.js
    assert sum(len(f.conditions) for f in comune.functions) == 10
    assert sum(len(f.conditions) for f in ordine.functions) == 25
    assert comune.http_calls == () and ordine.http_calls == ()


# -- the final review of part 1 -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tail",
    ["({a: 1})", "(1, 2)", "()", ".constructor", "[0]", "\n(window)", "\n  . call(this)", " /* note */ ($)"],
)
def test_a_function_that_is_called_or_read_on_the_spot_is_not_a_node(tail):
    text = (
        "var Mod = function (cfg) {\n"  # 1
        "  $.get('/api/orders');\n"  # 2
        "  return cfg;\n"  # 3
        f"}}{tail};\n"  # 4
        "function after(a) { fetch('/api/b'); }\n"
    )
    script = read_script(text)
    assert [f.name for f in script.functions] == ["after"]
    # the calls of its body stay at the top level of the file
    after = 5 + tail.count("\n")
    assert script.http_calls == (
        HttpCall("GET", "/api/orders", 2, None, None), HttpCall("GET", "/api/b", after, "after", 1),
    )


def test_a_function_that_is_assigned_and_not_called_stays_a_node():
    script = read_script(
        "var a = function () {};\nconst b = async function named(x) { return x; }\nlet c = function () {}\n"
    )
    assert [(f.name, f.arity) for f in script.functions] == [("a", 0), ("b", 1), ("c", 0)]
    # a call that follows another statement is not a call of the function
    nodes = read_script("var f = function () {};\n(function () {})();\nvar g = function () {};\n")
    assert [f.name for f in nodes.functions] == ["f", "g"]


def test_a_number_with_too_many_digits_is_not_a_constant_and_not_an_error():
    script = read_script("var HUGE = " + "9" * 5000 + ";\nvar OK = 12;\nvar SMALL = 0x" + "f" * 5000 + ";\n")
    assert [constant.name for constant in script.constants] == ["OK"]


def test_an_integer_over_64_bits_is_not_a_constant_in_either_base():
    """The cap is on the value (``bit_length() > 64``), not on the digits: 2**64-1 stays, 2**64 goes, in every base."""
    script = read_script(
        "var TOP = 18446744073709551615;\nvar OVER = 18446744073709551616;\n"
        "var HTOP = 0xFFFFFFFFFFFFFFFF;\nvar HOVER = 0x10000000000000000;\n"
        "var NEG = -18446744073709551616;\nvar NEGOK = -0xFFFFFFFFFFFFFFFF;\nvar F = 1.5e300;\n"
    )
    assert [(c.name, c.value) for c in script.constants] == [
        ("TOP", 2**64 - 1), ("HTOP", 2**64 - 1), ("NEGOK", -(2**64 - 1)), ("F", 1.5e300),
    ]
