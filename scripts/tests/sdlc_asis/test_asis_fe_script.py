"""Task 3 (plan 04b) - the reader of the JavaScript of phase 4 (``sdlc_asis.fe_script``).

The reader is a pure function of the text of a script. It does not use ``lexing.mask(text, "javascript")``
alone: that mask does not know the regular expression literals (a quote inside one blanks the rest of its line),
and it closes an unterminated string at the end of its line without a word. These tests use texts in memory, and
then read the two scripts of the demo, in read-only mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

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
    assert script.http_calls == (HttpCall("GET", "/x", 43, "f"),)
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
        HttpCall("GET", "/api/ordini", 1, None),
        HttpCall("POST", None, 4, "salva"),
        HttpCall("PUT", None, 5, "salva"),
        HttpCall(None, "/api/x", 6, "salva"),
        HttpCall("DELETE", None, 7, "salva"),
        HttpCall("GET", "/api/y", 8, "salva"),
        HttpCall(None, "/api/z", 9, "salva"),
        HttpCall("GET", "/api/clienti", 10, "salva"),
        HttpCall("POST", "/api/clienti", 11, "salva"),
        HttpCall("POST", "/api/fatture", 12, "salva"),
        HttpCall("PATCH", None, 13, "salva"),
        HttpCall("GET", "/api/doc", 14, "salva"),
        HttpCall("GET", "/api/tpl", 20, "other"),
        HttpCall("GET", None, 20, "other"),
        HttpCall("GET", "/api/top", 21, None),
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
        ("return confirm('a(b)')", "confirm"),
        ("return confirm('http://x/y') && go(this)", "confirm"),
        ("return false", None),
        ("", None),
        ("   ", None),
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
    text = (
        "// it's a comment with { an open brace\n"
        "/* a block ' \" ` {\n"
        "   over two lines */\n"
        "var msg = `a ${ \"}\" + `n${ '{' }` } { b`;\n"
        "function f() { return 'it\\'s {' + \"}\\\"\" + `}`; }\n"
        "function g() { return 1; } // } trailing\n"
    )
    script = read_script(text)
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
