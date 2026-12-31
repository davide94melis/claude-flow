"""Task 2 (plan 04b) - the reader of the JSP and HTML pages of phase 4 (``sdlc_asis.fe_markup``).

The reader is a pure function of the text of a page. It has its own tokenizer: it does not mask the page
with ``lexing.mask(text, "jsp")``, which blanks the value of every attribute and takes an apostrophe of the
HTML text for a literal. These tests use texts in memory, and then read the five JSP of the demo, in read-only mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from sdlc_asis.fe_markup import (
    ErrorResponse,
    Field,
    Form,
    InlineScript,
    Link,
    Page,
    PageParseError,
    ScriptRef,
    read_page,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
WEBAPP = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code" / "fe" / "webapp"
DEMO_PAGES = ("menu.jsp", "ordini.jsp", "ordine-dettaglio.jsp", "fatture.jsp", "clienti-admin.jsp")
LANGUAGES = ("jsp", "html")


def _links(page: Page) -> list[tuple[str, str, str | None, int]]:
    return [(link.target, link.kind, link.method, link.line) for link in page.links]


def _demo(name: str) -> Page:
    return read_page((WEBAPP / name).read_text(encoding="utf-8"), "jsp")


@pytest.mark.parametrize("language", LANGUAGES)
def test_reads_title_forms_and_links(language):
    text = (
        "<html>\n"
        "<head><title>  Ordini\n  e   fatture </title></head>\n"
        "<body>\n"
        '<p><A HREF="menu.jsp">Menu</A> <a name="top">no target</a></p>\n'
        '<form name="filtro" method="get" action="ordini.jsp" onsubmit="return controllaFiltro(this)">\n'
        '  <input type="text" name="q">\n'
        "</form>\n"
        '<form name="nuovo" METHOD="Post" action="ordini.jsp?x=1#f">\n'
        "</form>\n"
        '<form action="altro.jsp"></form>\n'
        "</body></html>\n"
    )
    page = read_page(text, language)
    assert isinstance(page, Page)
    assert page.title == "Ordini e fatture"
    assert page.forms == (
        Form("filtro", "filtro", "ordini.jsp", "GET", "return controllaFiltro(this)", 6),
        Form("nuovo", "nuovo", "ordini.jsp?x=1#f", "POST", None, 9),
        Form("form@L11", None, "altro.jsp", "GET", None, 11),
    )
    assert _links(page) == [
        ("menu.jsp", "href", "GET", 5),
        ("ordini.jsp", "action", "GET", 6),
        ("ordini.jsp?x=1#f", "action", "POST", 9),
        ("altro.jsp", "action", "GET", 11),
    ]
    offsets = [link.offset for link in page.links]
    assert offsets == sorted(offsets) and len(set(offsets)) == len(offsets)
    assert page.scripts == () and page.inline_scripts == () and page.errors == ()
    assert page.fields == (Field("filtro", "q", "text", False, None, None, 7),)


def test_a_page_without_title_or_forms_is_empty():
    page = read_page("<html><body>plain</body></html>\n", "html")
    assert page == Page(None, (), (), (), (), (), ())


@pytest.mark.parametrize("language", LANGUAGES)
def test_commented_link_is_not_navigation(language):
    text = (
        '<!-- <a href="x.jsp">x</a> -->\n'
        '<%-- <a href="y.jsp">y</a> --%>\n'
        '<a href="z.jsp">z</a>\n'
        "<!--\n"
        ' <form name="w" action="w.jsp"></form>\n'
        "-->\n"
        '<!-- <a href="same-line.jsp"> --><a href="after.jsp">a</a>\n'
        '<% // response.sendRedirect("java-line.jsp");\n'
        '   /* response.sendRedirect("java-block.jsp"); */\n'
        '   String s = "response.sendRedirect(\\"in-string.jsp\\")"; %>\n'
    )
    page = read_page(text, language)
    assert [link.target for link in page.links] == ["z.jsp", "after.jsp"]
    assert page.forms == ()


def test_scriptlet_inside_an_attribute_does_not_cut_the_tag():
    text = (
        '<a href="dettaglio.jsp?id=<%= o.getId() %>" title="x">go</a>\n'
        '<input name="q" value="<%= h(a.equals("b") ? ">" : "c") %>" type="text">\n'
        '<a href=<%= "x.jsp" %> id="y">n</a>\n'
        '<option <%= sel ? "selected" : "" %> value="1">uno</option>\n'
        '<a href="${pageContext.request.contextPath}/lista.jsp?a=${param["b"]}">el</a>\n'
    )
    page = read_page(text, "jsp")
    assert _links(page) == [
        ("dettaglio.jsp?id=*", "href", "GET", 1),
        ("*", "href", "GET", 3),
        ("*/lista.jsp?a=*", "href", "GET", 5),
    ]
    assert page.fields == (Field(None, "q", "text", False, None, None, 2),)


def test_dynamic_field_name_and_title_become_patterns():
    text = (
        "<title><%= x %></title>\n"
        '<input name="art_<%= i %>" type="text">\n'
        '<input name="<%= a %>_<%= b %>" type="text">\n'
        '<input name="<%= a %><%= b %>" type="text">\n'
        '<input name="plain.*glob" type="text">\n'
    )
    page = read_page(text, "jsp")
    assert page.title == "*"
    assert [field.name for field in page.fields] == ["art_*", "*_*", "*", "plain.*glob"]
    other = read_page("<title>Ordine <%= h(o.getNum()) %> - <% x(); %>fine</title>\n", "jsp")
    assert other.title == "Ordine * - *fine"
    el = read_page("<title>Scheda ${nome}</title>", "jsp")
    assert el.title == "Scheda *"


def test_unnamed_form_has_a_line_key():
    text = (
        "<body>\n"
        '<form action="a.jsp" method="post">\n'
        '  <input type="hidden" name="azione" value="x">\n'
        '  <input type="submit" value="Ok">\n'
        "</form>\n"
        '<form action="b.jsp"><input name="id"></form>\n'
        '<form action="c.jsp"></form><form action="d.jsp"></form>\n'
        '<input name="outside">\n'
    )
    page = read_page(text, "jsp")
    assert [form.key for form in page.forms] == ["form@L2", "form@L6", "form@L7", "form@L7#2"]
    assert [form.name for form in page.forms] == [None, None, None, None]
    assert [(f.form, f.name, f.type) for f in page.fields] == [
        ("form@L2", "azione", "hidden"),
        ("form@L6", "id", "text"),
        (None, "outside", "text"),
    ]


def test_required_maxlength_pattern_are_read():
    text = (
        '<form name="f">\n'
        '<input type="text" name="cap" required maxlength="5" pattern="[0-9]{5}">\n'
        '<input type="PASSWORD" name="pw" maxlength="<%= n %>">\n'
        '<select name="s" required><option value="1">a</option></select>\n'
        '<textarea name="t" maxlength=200></textarea>\n'
        '<button name="go">Go</button><button type="button" name="b2">B</button>\n'
        '<input type="submit" value="Ok">\n'
        "</form>\n"
    )
    page = read_page(text, "jsp")
    assert page.fields == (
        Field("f", "cap", "text", True, 5, "[0-9]{5}", 2),
        Field("f", "pw", "password", False, None, None, 3),
        Field("f", "s", "select", True, None, None, 4),
        Field("f", "t", "textarea", False, 200, None, 5),
        Field("f", "go", "submit", False, None, None, 6),
        Field("f", "b2", "button", False, None, None, 6),
    )


def test_redirect_and_forward_are_links():
    text = (
        "<%\n"
        "  if (x == null) {\n"
        '      response.sendRedirect("ordini.jsp");\n'
        "      return;\n"
        "  }\n"
        "%>\n"
        '<jsp:forward page="menu.jsp" />\n'
        '<% response.sendRedirect("a.jsp?x=" + id); %>\n'
        '<% response.sendRedirect(response.encodeRedirectURL("e.jsp")); %>\n'
        "<% response.sendRedirect(url); %>\n"
        '<jsp:forward page="<%= dest %>.jsp"/>\n'
    )
    page = read_page(text, "jsp")
    assert _links(page) == [
        ("ordini.jsp", "redirect", None, 3),
        ("menu.jsp", "forward", None, 7),
        ("a.jsp?x=*", "redirect", None, 8),
        ("e.jsp", "redirect", None, 9),
        ("*", "redirect", None, 10),
        ("*.jsp", "forward", None, 11),
    ]


def test_custom_action_in_an_attribute_is_a_dynamic_value():
    text = (
        "<a href=\"<c:url value='/x.jsp'/>\">c</a>\n"
        '<a href="<c:url value="/y.jsp"/>?a=1">d</a>\n'
        '<a href="p.jsp?a=<c:out value="${x}"/>&b=2">e</a>\n'
    )
    page = read_page(text, "jsp")
    assert _links(page) == [("*", "href", "GET", 1), ("*?a=1", "href", "GET", 2), ("p.jsp?a=*&b=2", "href", "GET", 3)]


def test_self_closing_script_is_an_include():
    page = read_page('<script src="a.js"/>\n<script type="text/javascript" src="<%= base %>/b.js" />\n', "jsp")
    assert page.scripts == (ScriptRef("a.js", 1), ScriptRef("*/b.js", 2))
    assert page.inline_scripts == ()


def test_send_redirect_argument_is_read_through_comments_and_concatenation():
    text = (
        '<% response.sendRedirect("a.jsp" /* why */); %>\n'
        '<% response.sendRedirect("b" + ".jsp?x=" + n + "&y=" + m); %>\n'
        '<% response.sendRedirect(request.getContextPath() + "/c.jsp"); %>\n'
        '<% response.sendRedirect("say \\"hi\\".jsp"); %>\n'
    )
    page = read_page(text, "jsp")
    assert [link.target for link in page.links] == ["a.jsp", "b.jsp?x=*&y=*", "*/c.jsp", 'say "hi".jsp']


def test_links_come_sorted_by_line_and_offset_across_tags_and_scriptlets():
    text = (
        '<% response.sendRedirect("late.jsp"); %>\n'
        '<a href="first.jsp">a</a><% response.sendRedirect("mid.jsp"); %><a href="second.jsp">b</a>\n'
        '<% response.sendRedirect("tail.jsp"); %><a href="last.jsp">c</a>\n'
    )
    page = read_page(text, "jsp")
    assert [link.target for link in page.links] == [
        "late.jsp", "first.jsp", "mid.jsp", "second.jsp", "tail.jsp", "last.jsp",
    ]
    assert [link.line for link in page.links] == [1, 2, 2, 2, 3, 3]


def test_send_error_keeps_status_and_condition():
    text = (
        "<%\n"
        "if (utente == null) {\n"
        "    response.sendError(HttpServletResponse.SC_UNAUTHORIZED);\n"
        "    return;\n"
        "}\n"
        'if (!"ADMIN".equals(ruolo)) {\n'
        "    response.sendError(\n"
        "        HttpServletResponse.SC_FORBIDDEN);\n"
        "    return;\n"
        "}\n"
        'if (gone) response.sendError(404, "gone");\n'
        "response.sendError(500);\n"
        "%>\n"
    )
    page = read_page(text, "jsp")
    assert page.errors == (
        ErrorResponse(401, "utente == null", 3),
        ErrorResponse(403, '!"ADMIN".equals(ruolo)', 7),
        ErrorResponse(404, "gone", 11),
        ErrorResponse(500, None, 12),
    )


def test_send_error_condition_survives_template_text_and_else():
    text = (
        "<% if (a > 1 && (b || c)) { %>\n"
        "<p>text with <b>tags</b></p>\n"
        "<% response.sendError(403); %>\n"
        "<% } else { %>\n"
        "<% response.sendError(HttpServletResponse.SC_BAD_REQUEST); } %>\n"
        '<% // response.sendError(401);\n'
        'String s = "response.sendError(402)"; /* response.sendError(405) */ %>\n'
        "<% response.sendError(MyCodes.GONE); %>\n"
    )
    page = read_page(text, "jsp")
    assert page.errors == (
        ErrorResponse(403, "a > 1 && (b || c)", 3),
        ErrorResponse(400, "!(a > 1 && (b || c))", 5),
        ErrorResponse("MyCodes.GONE", None, 8),
    )


def test_inline_script_keeps_its_first_line():
    text = (
        "<html>\n"
        "<head>\n"
        '<script type="text/javascript">\n'
        "function f(a) {}\n"
        "</script>\n"
        '<script src="js/x.js"></script>\n'
        '<script language="javascript"><!--\n'
        "var x = <%= y %>;\n"
        "//--></script>\n"
        '<script type="text/x-template"><a href="t.jsp">t</a></script>\n'
        "<script></script>\n"
        "</head></html>\n"
    )
    page = read_page(text, "jsp")
    assert page.scripts == (ScriptRef("js/x.js", 6),)
    assert [script.first_line for script in page.inline_scripts] == [3, 7]
    assert page.inline_scripts[0] == InlineScript("\nfunction f(a) {}\n", 3)
    second = page.inline_scripts[1]
    assert "<!--" not in second.text and "<%" not in second.text
    assert second.text.split("\n")[1].startswith("var x =")
    assert second.text.split("\n")[2] == "//-->"
    assert len(second.text) == len("<!--\nvar x = <%= y %>;\n//-->")
    assert page.links == ()


def test_script_body_is_not_read_as_markup():
    text = (
        "<script>\n"
        'var s = "<a href=\\"inside.jsp\\">x</a>"; if (a < b && c > d) { go(); }\n'
        "</script>\n"
        '<a href="outside.jsp">o</a>\n'
    )
    page = read_page(text, "jsp")
    assert [link.target for link in page.links] == ["outside.jsp"]
    assert len(page.inline_scripts) == 1 and page.inline_scripts[0].first_line == 1


def test_apostrophe_in_html_text_does_not_hide_the_rest_of_the_line():
    text = (
        "<p>L'utente non va <a href=\"menu.jsp\">Menu</a></p>\n"
        "<tr><th>Quantita'</th><th><a href=\"ordini.jsp\">O</a></th>\n"
        'See http://example.org/x and <a href="fatture.jsp">F</a> - it\'s ok.\n'
        "<p>l'applicazione ... L'esportazione <a href=\"clienti.jsp\">C</a></p>\n"
    )
    page = read_page(text, "jsp")
    assert [link.target for link in page.links] == ["menu.jsp", "ordini.jsp", "fatture.jsp", "clienti.jsp"]


@pytest.mark.parametrize(
    ("text", "where"),
    [
        ('<a href="x.jsp"', "line 1"),
        ('<p>ok</p>\n<a href="x.jsp', "line 2"),
        ("<p>ok</p>\n<form action=\"a.jsp\"\n   method=post", "line 2"),
        ("<p>ok</p>\n<% if (x) { \n", "line 2"),
        ("<script>var x = 1;\n", "line 1"),
        ("ok\n<!-- never closed", "line 2"),
        ("ok\n<%-- never closed", "line 2"),
        ("<title>never closed", "line 1"),
        ('ok\n<% response.sendRedirect("a.jsp"; %>', "line 2"),
    ],
)
def test_unclosed_tag_raises_page_parse_error(text, where):
    with pytest.raises(PageParseError, match=where):
        read_page(text, "jsp")
    assert issubclass(PageParseError, ValueError)


def test_only_jsp_and_html_are_pages():
    with pytest.raises(ValueError, match="language"):
        read_page("<a href='x'>", "javascript")


def test_crlf_text_reads_like_lf_text():
    lf = '<title>T</title>\n<a href="a.jsp">a</a>\n<form action="b.jsp">\n</form>\n'
    assert read_page(lf.replace("\n", "\r\n"), "jsp") == read_page(lf, "jsp")


def test_demo_pages():
    pages = {name: _demo(name) for name in DEMO_PAGES}
    # titles: 5, one dynamic
    assert {name: page.title for name, page in pages.items()} == {
        "menu.jsp": "Ordini e fatturazione - Menu",
        "ordini.jsp": "Ordini",
        "ordine-dettaglio.jsp": "Ordine *",
        "fatture.jsp": "Fatture",
        "clienti-admin.jsp": "Anagrafica clienti",
    }
    # forms: 8, four without a name, all of them in fatture.jsp
    forms = [(name, form) for name, page in pages.items() for form in page.forms]
    assert len(forms) == 8
    assert [name for name, form in forms if form.name is None] == ["fatture.jsp"] * 4
    assert [form.key for form in pages["fatture.jsp"].forms] == ["form@L106", "form@L120", "form@L141", "form@L150"]
    assert [form.key for form in pages["ordini.jsp"].forms] == ["filtro", "nuovoOrdine"]
    assert [form.key for form in pages["ordine-dettaglio.jsp"].forms] == ["avanzamento"]
    assert [form.key for form in pages["clienti-admin.jsp"].forms] == ["cliente"]
    assert pages["menu.jsp"].forms == ()
    assert [(f.key, f.method, f.action, f.onsubmit, f.line) for f in pages["ordini.jsp"].forms] == [
        ("filtro", "GET", "ordini.jsp", "return controllaFiltro(this)", 111),
        ("nuovoOrdine", "POST", "ordini.jsp", "return controllaOrdine(this)", 151),
    ]
    assert pages["ordine-dettaglio.jsp"].forms[0].action == "ordine-dettaglio.jsp?id=*"
    assert pages["ordine-dettaglio.jsp"].forms[0].onsubmit is None
    first_unnamed = pages["fatture.jsp"].forms[0]
    assert first_unnamed.onsubmit == (
        "return confermaAzione('Emettere la fattura per l\\'ordine <%= h(o.getNumOrdine()) %>?')"
    )
    assert pages["fatture.jsp"].forms[3].onsubmit is None
    # links: 22 = 13 href + 8 action + 1 redirect, no forward
    links = [(name, link) for name, page in pages.items() for link in page.links]
    kinds = [link.kind for _, link in links]
    assert len(links) == 22
    counts = {kind: kinds.count(kind) for kind in ("href", "action", "redirect", "forward")}
    assert counts == {"href": 13, "action": 8, "redirect": 1, "forward": 0}
    assert _links(pages["ordine-dettaglio.jsp"]) == [
        ("ordini.jsp", "redirect", None, 32),
        ("menu.jsp", "href", "GET", 78),
        ("ordini.jsp", "href", "GET", 78),
        ("ordine-dettaglio.jsp?id=*", "action", "POST", 107),
        ("fatture.jsp?idOrdine=*", "href", "GET", 123),
    ]
    assert [(t, k, line) for t, k, _, line in _links(pages["menu.jsp"])] == [
        ("ordini.jsp", "href", 41),
        ("fatture.jsp", "href", 49),
        ("clienti-admin.jsp", "href", 58),
    ]
    assert ("ordine-dettaglio.jsp?id=*", "href", "GET", 137) in _links(pages["ordini.jsp"])
    # errors: 6 sendError, five 401 and one 403 (the page guard of the admin screen)
    errors = [(name, error) for name, page in pages.items() for error in page.errors]
    assert len(errors) == 6
    assert sorted(error.status for _, error in errors) == [401] * 5 + [403]
    assert pages["clienti-admin.jsp"].errors == (
        ErrorResponse(401, "utente == null", 30),
        ErrorResponse(403, '!"ADMIN".equals(ruolo)', 34),
    )
    assert all(error.condition == "utente == null" for name, error in errors if error.status == 401)
    # scripts: 7 with src, none inline
    assert sum(len(page.scripts) for page in pages.values()) == 7
    assert [script.src for script in pages["ordini.jsp"].scripts] == ["js/comune.js", "js/ordine.js"]
    assert pages["ordini.jsp"].scripts[1].line == 94
    assert sum(len(page.inline_scripts) for page in pages.values()) == 0
    # fields: the named controls only (30 of the 40), dynamic names as patterns
    assert {name: len(page.fields) for name, page in pages.items()} == {
        "menu.jsp": 0,
        "ordini.jsp": 9,
        "ordine-dettaglio.jsp": 1,
        "fatture.jsp": 6,
        "clienti-admin.jsp": 14,
    }
    ordini = {(field.form, field.name): field for field in pages["ordini.jsp"].fields}
    assert {name for form, name in ordini if form == "nuovoOrdine"} == {"azione", "codCli", "art_*", "qta_*", "prz_*"}
    assert {name for form, name in ordini if form == "filtro"} == {"codCliente", "stato", "dal", "al"}
    assert ordini[("filtro", "stato")].type == "select"
    assert ordini[("nuovoOrdine", "azione")].type == "hidden"
    assert all(not f.required and f.maxlength is None and f.pattern is None for p in pages.values() for f in p.fields)
    fatture_fields = [(field.form, field.name) for field in pages["fatture.jsp"].fields]
    assert fatture_fields.count(("form@L106", "azione")) == 1 and ("form@L150", "id") in fatture_fields


# -- the final review of part 1 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("digits", ["²", "٣", "5" * 5000, "1" * 10, "1,5"])
def test_a_maxlength_that_is_not_a_small_ascii_number_is_unknown_and_never_an_error(digits):
    text = f'<form name="f"><input name="a" maxlength="{digits}"><a href="b.jsp">b</a></form>\n'
    page = read_page(text, "jsp")
    assert [field.maxlength for field in page.fields] == [None]
    assert [link.target for link in page.links] == ["b.jsp"]  # the rest of the page is read
    assert read_page('<input name="a" maxlength="' + "9" * 9 + '">', "jsp").fields[0].maxlength == 999999999
    assert read_page('<input name="a" maxlength="007">', "jsp").fields[0].maxlength == 7


@pytest.mark.parametrize("argument", ["²", "٣", "7" * 5000, "1" * 10])
def test_a_send_error_argument_that_is_not_a_small_ascii_number_is_kept_as_text(argument):
    page = read_page(f'<% response.sendError({argument}); %>\n<a href="b.jsp">b</a>\n', "jsp")
    assert page.errors == (ErrorResponse(argument, None, 1),)
    assert [link.target for link in page.links] == ["b.jsp"]
    assert read_page("<% response.sendError(404); %>", "jsp").errors == (ErrorResponse(404, None, 1),)


def test_an_else_after_an_else_if_chain_has_the_negation_of_every_condition():
    text = (
        "<% if (a) { x(); } else if (b) { y(); } else { response.sendError(401); } %>\n"
        "<% if (a) { x(); } else if (b) { y(); } else if (c) { z(); } else { response.sendError(403); } %>\n"
        "<% if (a) { x(); } else if (b) { response.sendError(404); } %>\n"
        "<% if (utente == null) { r(); } else if (!admin) { response.sendError(405); } else { go(); } %>\n"
        "<% if (u) { x(); }\n  else   if (v)\n  { response.sendError(406); } %>\n"
    )
    page = read_page(text, "jsp")
    assert page.errors == (
        ErrorResponse(401, "!(a) && !(b)", 1),
        ErrorResponse(403, "!(a) && !(b) && !(c)", 2),
        ErrorResponse(404, "b", 3),  # the block of an `else if` gives its own condition, as it always did
        ErrorResponse(405, "!admin", 4),
        ErrorResponse(406, "v", 7),
    )


def test_an_else_that_does_not_close_a_chain_of_ifs_has_no_condition():
    text = (
        "<% if (a) { x(); } else { y(); } else { response.sendError(401); } %>\n"  # not valid Java: no chain to read
        "<% for (;;) { x(); } else { response.sendError(402); } %>\n"
        "<% { x(); } else { response.sendError(403); } %>\n"
    )
    assert [error.condition for error in read_page(text, "jsp").errors] == [None, None, None]


def test_a_long_chain_of_else_does_not_exhaust_the_stack():
    chain = "<% if (a0) { x(); }" + "".join(f" else if (a{i}) {{ x(); }}" for i in range(1, 3000))
    (error,) = read_page(chain + " else { response.sendError(403); } %>\n", "jsp").errors
    assert error.condition is not None
    assert error.condition.startswith("!(a0) && !(a1) && !(a2) &&") and error.condition.endswith("&& !(a2999)")
    assert error.condition.count("&&") == 2999
    plain = "<% if (a) { x(); }" + " else { y(); }" * 5000 + " else { response.sendError(403); } %>\n"
    assert read_page(plain, "jsp").errors == (ErrorResponse(403, None, 1),)


def test_a_jsp_element_in_an_inline_script_is_a_run_of_nul_characters_and_a_comment_is_blank():
    text = (
        "<script>\n"
        "var x = <%= y %>;\n"
        "<%-- note --%>\n"
        'var z = "<% if (a) { %>b<% } %>";\n'
        "if (q >\n<%= max\n%>) {}\n"
        "</script>\n"
    )
    (script,) = read_page(text, "jsp").inline_scripts
    assert script.text == (
        "\nvar x = " + "\x00" * 8 + ";\n"
        + " " * 14 + "\n"
        + 'var z = "' + "\x00" * len("<% if (a) { %>") + "b" + "\x00" * len("<% } %>") + '";\n'
        + "if (q >\n" + "\x00" * len("<%= max") + "\n\x00\x00) {}\n"
    )
    assert len(script.text) == len(text[len("<script>") : text.index("</script>")])


@pytest.mark.parametrize(
    "text, target",
    [
        ('<a title="a<b:c" href="x.jsp">t</a>\n<p>text</p>\n', "x.jsp"),
        ("<a title='a<b:c' href='x.jsp'>t</a>\n<p>text</p>\n", "x.jsp"),
        ('<input onclick="if (i<max:2) go()" name="q">\n<a href="x.jsp">y</a>\n', "x.jsp"),
        ('<a title="a<b:c d" href="x.jsp">t</a>\n', "x.jsp"),  # a tag that its own quote closes is not an action
        ('<a title="1<b:c" href="<c:url value="/z.jsp"/>">t</a>\n', "*"),  # a real action in the same tag still is
    ],
)
def test_a_less_than_sign_in_a_quoted_value_is_not_a_custom_action(text, target):
    page = read_page(text, "jsp")
    assert [link.target for link in page.links] == [target]
    assert [field.name for field in page.fields] == (["q"] if "onclick" in text else [])


def test_a_custom_action_in_the_title_is_a_star_as_in_an_attribute():
    assert read_page('<title><c:out value="${t}"/></title>\n', "jsp").title == "*"
    assert read_page("<title>Ordine <fmt:message key='n'/> - <c:out value=\"${n}\"/></title>\n", "jsp").title == (
        "Ordine * - *"
    )
    assert read_page('<title><fmt:message key="t"></fmt:message></title>\n', "jsp").title == "*"
    assert read_page("<title>a <b>b</b></title>\n", "jsp").title == "a <b>b</b>"  # plain markup is text
