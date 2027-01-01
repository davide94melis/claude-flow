"""Task 5 (plan 04b) - the files of ``as-is/fe/`` and the report (``sdlc_asis.fe_outputs``).

The documents are pure: they receive the ``FrontendFile`` values that ``read_frontend_file`` builds from texts in memory
and the ``LayerResult`` of ``build_layer``, and return a dict, a text or rows. Nothing here touches a repo or a disk
(the command is exercised on the demo by ``tests/context/test_ctx_frontend_extract.py``). The only fake is the
snapshot of ``frontend_files``, which needs nothing but ``read_text``.
"""
from __future__ import annotations

import csv
import io
import json
import random
import xml.etree.ElementTree as ET

import pytest

from sdlc_asis import fe_outputs
from sdlc_asis.fe_graph import FrontendFile, build_layer, read_frontend_file
from sdlc_asis.fe_outputs import (
    FIELD_COLUMNS,
    FRONTIER_HEADER,
    NOT_PRODUCED,
    RUNTIME_LAYER,
    fields_bytes,
    fields_rows,
    frontend_files,
    json_bytes,
    navigation_document,
    navigation_graphml,
    report_document,
    screens_document,
    validation_document,
)
from sdlc_asis.graph import Node, read_layer, write_layer
from sdlc_asis.scan import ScanEnvironmentError

REPO = "r"
LANGUAGES = {".jsp": "jsp", ".html": "html", ".js": "javascript", ".ts": "typescript"}
ORDERS = "@r/fe/orders.jsp"
ORDERS_ID = "SC:@r/fe/orders.jsp"
MENU_ID = "SC:@r/fe/menu.jsp"
COMMON = "@r/fe/js/common.js"


def _lines(*lines: str) -> str:
    return "".join(line + "\n" for line in lines)


def _read(path: str, text: str | None, repo: str = REPO, language: str | None = None) -> FrontendFile:
    if language is None:
        language = LANGUAGES.get("." + path.rsplit(".", 1)[-1])
    return read_frontend_file(repo, path, language, text)


# The page that most tests read. Line numbers matter: they are the evidence of the documents.
ORDERS_PAGE = _lines(
    '<%@ page contentType="text/html" %>',  # 1
    "<html><head><title>Orders <%= x %></title>",  # 2
    '<script src="js/common.js"></script>',  # 3
    "<script>",  # 4
    "var LIMIT = 10;",  # 5
    'var LABEL = "qty";',  # 6
    "var ON = true;",  # 7
    "function check(form) {",  # 8
    "  if (qty(form.q.value) > LIMIT) { return false; }",  # 9
    "  if (!ON) { return true; }",  # 10
    "  return ok(form);",  # 11
    "}",  # 12
    "</script></head><body>",  # 13
    '<a href="menu.jsp">menu</a>',  # 14
    '<form name="f1" action="orders.jsp" method="post" onsubmit="return check(this)">',  # 15
    '<input type="text" name="q" maxlength="4" required>',  # 16
    '<input type="text" name="art_<%= i %>" pattern="[0-9]+">',  # 17
    "</form>",  # 18
    '<form action="menu.jsp"><input name="id"><input type="radio" name="id"></form>',  # 19
    '<input type="text" name="loose">',  # 20
    "<% if (u == null) { response.sendError(401); return; } %>",  # 21
    "</body></html>",  # 22
)
COMMON_JS = _lines(
    "var LIMIT = 99;",  # 1: the page declares its own LIMIT first, so this one is not the one that counts
    "var MIN = 1;",  # 2
    "function qty(v) {",  # 3
    "  if (v < MIN) { return 0; }",  # 4
    "  return parseInt(v, 10);",  # 5
    "}",  # 6
    "function ok(form) {",  # 7
    "  if (form.x == LABEL) { return false; }",  # 8: LABEL is declared in the page, not in this script
    "  return deep(form);",  # 9
    "}",  # 10
    "function deep(form) {",  # 11: two calls away from the handler: not listed
    "  if (form.y == MIN) { return false; }",  # 12
    "  return true;",  # 13
    "}",  # 14
)
OTHER_PAGE = _lines(
    '<form name="a" onsubmit="return missing(this)"></form>',  # 1: a function that no script of the page declares
    '<form name="b" onsubmit="return false"></form>',  # 2
    "<form name=\"c\" onsubmit=\"if (!confirm('x')) return false; return later(this)\"></form>",  # 3
    '<form name="d"></form>',  # 4: no handler
    "<script>function later(f) { return f.ok; }</script>",  # 5
)
DUP_PAGE = _lines(  # the inline block comes after the script that it declares the same names as
    '<script src="a.js"></script>',  # 1
    "<script>var CAP = 1; function f(x) { if (x > CAP) { return 1; } return 0; }</script>",  # 2
    '<form name="d" onsubmit="return f(this)"></form>',  # 3
)
LATE_PAGE = _lines(  # the same blocks the other way round: the included script comes last
    "<script>var CAP = 1; function f(x) { if (x > CAP) { return 1; } return 0; }</script>",  # 1
    '<script src="a.js"></script>',  # 2
    '<form name="d" onsubmit="return f(this)"></form>',  # 3
)
DUP_JS = _lines("var CAP = 3;", "function f(x) { if (x > CAP) { return 2; } return 3; }")


def _project() -> list[FrontendFile]:
    return [
        _read("fe/orders.jsp", ORDERS_PAGE),
        _read("fe/menu.jsp", "<b>m</b>\n"),
        _read("fe/js/common.js", COMMON_JS),
    ]


def _documents(files: list[FrontendFile], endpoints: list[Node] | None = None) -> dict[str, bytes]:
    """Every output of the module, as bytes, for a project."""
    result = build_layer(files, endpoints or [])
    return {
        "screens": json_bytes(screens_document(files, result)),
        "navigation": json_bytes(navigation_document(result)),
        "graphml": navigation_graphml(result).encode("utf-8"),
        "fields": fields_bytes(fields_rows(files)),
        "validation": json_bytes(validation_document(files, result)),
        "report": json_bytes(report_document(files, result)),
    }


# -- serialization --------------------------------------------------------------------------------------------------


def test_json_bytes_sorts_the_keys_and_ends_with_one_lf_without_ascii_escapes():
    data = json_bytes({"b": [1, {"z": "è", "a": None}], "a": "x"})
    assert data == '{\n  "a": "x",\n  "b": [\n    1,\n    {\n      "a": null,\n      "z": "è"\n    }\n  ]\n}\n'.encode()
    assert b"\r" not in data and not data.startswith(b"\xef\xbb\xbf")


def test_fields_bytes_are_utf8_csv_with_lf_and_the_header_of_the_contract():
    assert FIELD_COLUMNS == ("screen", "form", "field", "type", "required", "maxlength", "pattern", "line")
    data = fields_bytes([("SC:@r/p.jsp", "", "a,b", "text", "false", "", 'x"y', 3)])
    assert data == b'screen,form,field,type,required,maxlength,pattern,line\nSC:@r/p.jsp,,"a,b",text,false,,"x""y",3\n'
    assert fields_bytes([]) == b"screen,form,field,type,required,maxlength,pattern,line\n"


def test_the_frontier_header_is_the_one_of_the_contract_and_is_made_of_its_columns():
    assert FRONTIER_HEADER == "node,reason,evidence\n" == ",".join(fe_outputs.FRONTIER_COLUMNS) + "\n"


# -- screens.json ---------------------------------------------------------------------------------------------------


def test_screens_document_describes_every_page_with_forms_links_scripts_and_error_responses():
    files = _project()
    document = screens_document(files, build_layer(files, []))
    assert list(document) == ["screens"]
    assert [screen["id"] for screen in document["screens"]] == [MENU_ID, ORDERS_ID]  # no screen for the .js file
    menu, orders = document["screens"]
    assert menu == {
        "id": MENU_ID, "repo": "r", "path": "fe/menu.jsp", "title": None, "read_error": None,
        "forms": [], "links": [], "scripts": [], "errors": [], "states": [],
    }
    assert orders == {
        "id": ORDERS_ID, "repo": "r", "path": "fe/orders.jsp",
        "title": "Orders *",  # a JSP expression is a star
        "read_error": None,  # how the page was read; `errors` are the sendError responses of the page
        "forms": [
            {"key": "f1", "action": "orders.jsp", "method": "POST", "onsubmit": "return check(this)", "line": 15},
            {"key": "form@L19", "action": "menu.jsp", "method": "GET", "onsubmit": None, "line": 19},
        ],
        "links": [  # every occurrence, in the order of the page; `screen` is the page of the graph the target is
            {"target": "menu.jsp", "kind": "href", "line": 14, "screen": MENU_ID},
            {"target": "orders.jsp", "kind": "action", "line": 15, "screen": ORDERS_ID},  # the page itself
            {"target": "menu.jsp", "kind": "action", "line": 19, "screen": MENU_ID},
        ],
        "scripts": [COMMON],
        "errors": [{"status": 401, "line": 21, "condition": "u == null"}],
        "states": [],  # the model names the states (part 2): none in part 1
    }


def test_a_link_that_is_not_a_page_of_the_graph_has_no_screen():
    page = _lines(
        '<a href="gone.jsp">1</a>', '<a href="https://x.test/a.jsp">2</a>', '<a href="#top">3</a>',
        '<a href="menu.jsp">4</a>', '<a href="other.jsp">5</a>',
    )
    files = [  # `other.jsp` is a page of the repo q only: from a page of the repo r it is not a page of the graph
        _read("fe/p.jsp", page), _read("fe/menu.jsp", "<b/>\n"), _read("fe/other.jsp", "<b/>\n", repo="q"),
    ]
    (screen,) = [s for s in screens_document(files, build_layer(files, []))["screens"] if s["id"].endswith("/p.jsp")]
    assert [(link["target"], link["screen"]) for link in screen["links"]] == [
        ("gone.jsp", None), ("https://x.test/a.jsp", None), ("#top", None), ("menu.jsp", MENU_ID), ("other.jsp", None),
    ]


def test_screens_are_sorted_by_id_across_repos_and_a_page_of_another_repo_is_another_page():
    files = [
        _read("p.jsp", "<b/>\n", repo="b"),
        _read("p.jsp", "<b/>\n", repo="a-b"),
        _read("q.jsp", "<b/>\n", repo="a"),
        _read("p.jsp", "<b/>\n", repo="a"),
    ]
    ids = [screen["id"] for screen in screens_document(files, build_layer(files, []))["screens"]]
    assert ids == sorted(ids) == ["SC:@a-b/p.jsp", "SC:@a/p.jsp", "SC:@a/q.jsp", "SC:@b/p.jsp"]


def test_a_page_that_could_not_be_read_is_a_screen_with_its_read_error_and_nothing_else():
    files = [_read("fe/broken.jsp", "<% never closed\n<a href=\"x.jsp\">x</a>\n"), _read("fe/x.jsp", "<b/>\n")]
    result = build_layer(files, [])
    (broken,) = [s for s in screens_document(files, result)["screens"] if s["path"] == "fe/broken.jsp"]
    assert broken == {
        "id": "SC:@r/fe/broken.jsp", "repo": "r", "path": "fe/broken.jsp", "title": None,
        "read_error": "page-parse-error", "forms": [], "links": [], "scripts": [], "errors": [], "states": [],
    }
    assert validation_document(files, result) == {"forms": []}
    assert fields_rows(files) == []


def test_a_page_that_is_not_utf8_text_is_a_screen_too():
    files = [_read("fe/old.jsp", None)]
    (screen,) = screens_document(files, build_layer(files, []))["screens"]
    assert screen["read_error"] == "not-utf8" and screen["title"] is None and screen["forms"] == screen["links"] == []


def test_a_page_with_a_script_that_was_refused_is_read_all_the_same_without_the_functions_of_that_script():
    page = _lines(
        "<title>T</title>",  # 1
        '<a href="menu.jsp">menu</a>',  # 2
        "<script>function good(f) { return true; }</script>",  # 3
        "<script>var s = 'never closed;</script>",  # 4: the reader of the scripts refuses this block
        '<form name="f" onsubmit="return good(this)"><input name="x"></form>',  # 5
        '<form name="g" onsubmit="return lost(this)"></form>',  # 6
    )
    files = [_read("fe/p.jsp", page), _read("fe/menu.jsp", "<b/>\n")]
    result = build_layer(files, [])
    (screen,) = [s for s in screens_document(files, result)["screens"] if s["path"] == "fe/p.jsp"]
    assert screen["read_error"] == "script-parse-error" and screen["title"] == "T"  # the page itself is read
    assert [form["key"] for form in screen["forms"]] == ["f", "g"] and len(screen["links"]) == 1
    assert [row[2] for row in fields_rows(files)] == ["x"]
    assert [entry["form"] for entry in validation_document(files, result)["forms"]] == ["f"]  # `good` is still there


# -- navigation.json and navigation.graphml -------------------------------------------------------------------------


def test_navigation_document_lists_the_screens_and_the_navigates_edges_with_kind_and_line():
    files = _project() + [_read("fe/redirect.jsp", "<% response.sendRedirect(\"menu.jsp\"); %>\n")]
    document = navigation_document(build_layer(files, []))
    assert document == {
        "screens": [
            {"id": MENU_ID, "name": "menu.jsp", "repo": "r", "path": "fe/menu.jsp"},
            {"id": ORDERS_ID, "name": "orders.jsp", "repo": "r", "path": "fe/orders.jsp"},
            {"id": "SC:@r/fe/redirect.jsp", "name": "redirect.jsp", "repo": "r", "path": "fe/redirect.jsp"},
        ],
        "edges": [
            {"src": ORDERS_ID, "dst": MENU_ID, "kind": "href", "line": 14},  # the first occurrence of the pair
            {"src": "SC:@r/fe/redirect.jsp", "dst": MENU_ID, "kind": "redirect", "line": 1},
        ],
    }


def test_navigation_graphml_pins_the_text_of_a_small_graph():
    files = [_read("a.jsp", '<a href="b.jsp">b</a>\n'), _read("b.jsp", "<b/>\n")]
    assert navigation_graphml(build_layer(files, [])) == (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">\n'
        '  <key id="name" for="node" attr.name="name" attr.type="string"/>\n'
        '  <key id="repo" for="node" attr.name="repo" attr.type="string"/>\n'
        '  <key id="path" for="node" attr.name="path" attr.type="string"/>\n'
        '  <key id="kind" for="edge" attr.name="kind" attr.type="string"/>\n'
        '  <key id="line" for="edge" attr.name="line" attr.type="int"/>\n'
        '  <graph id="navigation" edgedefault="directed">\n'
        '    <node id="SC:@r/a.jsp">\n'
        '      <data key="name">a.jsp</data>\n'
        '      <data key="repo">r</data>\n'
        '      <data key="path">a.jsp</data>\n'
        "    </node>\n"
        '    <node id="SC:@r/b.jsp">\n'
        '      <data key="name">b.jsp</data>\n'
        '      <data key="repo">r</data>\n'
        '      <data key="path">b.jsp</data>\n'
        "    </node>\n"
        '    <edge source="SC:@r/a.jsp" target="SC:@r/b.jsp">\n'
        '      <data key="kind">href</data>\n'
        '      <data key="line">1</data>\n'
        "    </edge>\n"
        "  </graph>\n"
        "</graphml>\n"
    )


def test_navigation_graphml_lists_the_edges_in_the_order_of_navigation_json():
    files = [
        _read("c.jsp", '<a href="a.jsp">1</a><a href="b.jsp">2</a>\n'),
        _read("b.jsp", '<a href="a.jsp">3</a>\n'),
        _read("a.jsp", '<a href="c.jsp">4</a>\n'),
    ]
    result = build_layer(files, [])
    root = ET.fromstring(navigation_graphml(result).encode("utf-8"))
    pairs = [(edge.get("source"), edge.get("target")) for edge in root.findall(".//{*}edge")]
    assert pairs == [(edge["src"], edge["dst"]) for edge in navigation_document(result)["edges"]]
    assert pairs == sorted(pairs) and len(pairs) == 4


def test_navigation_graphml_escapes_the_text_and_parses_as_xml():
    files = [
        _read("fe/menu.jsp", '<a href="r&d/x.jsp">x</a>\n'),
        _read("fe/r&d/x.jsp", "<b/>\n"),
        _read("fe/q<1>.jsp", "<b/>\n"),
    ]
    text = navigation_graphml(build_layer(files, []))
    assert "r&amp;d/x.jsp" in text and "q&lt;1&gt;.jsp" in text
    namespace = {"g": "http://graphml.graphdrawing.org/xmlns"}
    root = ET.fromstring(text.encode("utf-8"))
    assert [node.get("id") for node in root.findall(".//g:node", namespace)] == [
        "SC:@r/fe/menu.jsp", "SC:@r/fe/q<1>.jsp", "SC:@r/fe/r&d/x.jsp",
    ]
    (edge,) = root.findall(".//g:edge", namespace)
    assert (edge.get("source"), edge.get("target")) == ("SC:@r/fe/menu.jsp", "SC:@r/fe/r&d/x.jsp")


def test_navigation_graphml_leaves_out_the_characters_that_xml_does_not_allow():
    # git and UTF-8 accept a control character in a path; an XML 1.0 parser (Gephi, yEd) does not
    files = [
        _read("we\x01ird/a.jsp", '<a href="b.jsp">b</a>\n'),
        _read("we\x01ird/b.jsp", "<b/>\n"),
        _read("t\x1fab\x0b.jsp", "<b/>\n"),
        _read("tab\tand\ufffeok.jsp", "<b/>\n"),
    ]
    result = build_layer(files, [])
    root = ET.fromstring(navigation_graphml(result).encode("utf-8"))  # well formed
    namespace = {"g": "http://graphml.graphdrawing.org/xmlns"}
    assert [node.get("id") for node in root.findall(".//g:node", namespace)] == [
        "SC:@r/tab.jsp", "SC:@r/tab\tandok.jsp", "SC:@r/weird/a.jsp", "SC:@r/weird/b.jsp",
    ]
    (edge,) = root.findall(".//g:edge", namespace)
    assert (edge.get("source"), edge.get("target")) == ("SC:@r/weird/a.jsp", "SC:@r/weird/b.jsp")
    # the other documents keep the path as it is
    assert [screen["path"] for screen in navigation_document(result)["screens"]][-2] == "we\x01ird/a.jsp"


# -- fields.csv -----------------------------------------------------------------------------------------------------


def test_fields_rows_one_row_per_screen_form_and_field_sorted_with_expression_names_as_patterns():
    rows = fields_rows(_project())
    assert rows == [
        # a control outside every form has an empty form key
        (ORDERS_ID, "", "loose", "text", "false", "", "", 20),
        # `art_<%= i %>` is the pattern `art_*`; maxlength and pattern are kept
        (ORDERS_ID, "f1", "art_*", "text", "false", "", "[0-9]+", 17),
        (ORDERS_ID, "f1", "q", "text", "true", 4, "", 16),
        # a form without a name is `form@L<line>`; of two controls with one name the first stays
        (ORDERS_ID, "form@L19", "id", "text", "false", "", "", 19),
    ]
    assert rows == sorted(rows, key=lambda row: row[:3])


def test_fields_rows_of_several_pages_and_a_controls_without_a_name():
    files = [
        _read("fe/b.jsp", '<form name="z"><input name="n"><select name="s"></select><input type="submit"></form>\n'),
        _read("fe/a.html", '<textarea name="t"></textarea><button name="go"></button>\n'),
    ]
    rows = fields_rows(files)
    assert [(row[0], row[1], row[2], row[3]) for row in rows] == [
        ("SC:@r/fe/a.html", "", "go", "submit"),
        ("SC:@r/fe/a.html", "", "t", "textarea"),
        ("SC:@r/fe/b.jsp", "z", "n", "text"),
        ("SC:@r/fe/b.jsp", "z", "s", "select"),
    ]  # the submit without a name has no row


def test_fields_bytes_roundtrip_through_a_csv_reader():
    parsed = list(csv.reader(io.StringIO(fields_bytes(fields_rows(_project())).decode("utf-8"), newline="")))
    assert tuple(parsed[0]) == FIELD_COLUMNS
    assert parsed[1:] == [[str(cell) for cell in row] for row in fields_rows(_project())]


# -- validation-rules.json ------------------------------------------------------------------------------------------


def test_validation_document_follows_the_onsubmit_handler_one_level_with_conditions_and_constants():
    files = _project()
    document = validation_document(files, build_layer(files, []))
    assert list(document) == ["forms"]
    (entry,) = document["forms"]  # `form@L19` has no handler
    assert (entry["screen"], entry["form"], entry["line"]) == (ORDERS_ID, "f1", 15)
    assert entry["onsubmit"] == "return check(this)"
    handler = entry["handler"]
    assert handler["id"] == "M:@r/fe/orders.jsp#check/1"
    assert (handler["name"], handler["arity"], handler["path"], handler["line"], handler["end_line"]) == (
        "check", 1, ORDERS, 8, 12,
    )
    assert handler["conditions"] == [
        {"line": 9, "text": "qty(form.q.value) > LIMIT"},
        {"line": 10, "text": "!ON"},
    ]
    # the constants are resolved on every script of the page: the LIMIT of the inline block wins over the one of
    # common.js because the block comes after the `<script src>` in the document; a boolean is not a constant
    assert handler["constants"] == [{"name": "LIMIT", "value": 10, "path": ORDERS, "line": 5}]
    ok, qty = handler["calls"]  # sorted by name; `deep` is two calls away; `parseInt` is no function of the page
    assert (ok["name"], qty["name"]) == ("ok", "qty")
    assert qty["id"] == "M:@r/fe/js/common.js#qty/1" and qty["path"] == COMMON and (qty["line"], qty["end_line"]) == (3, 6)
    assert qty["conditions"] == [{"line": 4, "text": "v < MIN"}]
    assert qty["constants"] == [{"name": "MIN", "value": 1, "path": COMMON, "line": 2}]
    # `ok` reads LABEL, a string that the page declares and the script does not
    assert ok["constants"] == [{"name": "LABEL", "value": "qty", "path": ORDERS, "line": 6}]
    assert "calls" not in qty and "calls" not in ok


def test_a_handler_that_is_not_a_function_of_the_page_gives_no_entry():
    files = [_read("fe/other.jsp", OTHER_PAGE)]
    document = validation_document(files, build_layer(files, []))
    assert [(entry["form"], entry["handler"]["name"], entry["handler"]["calls"]) for entry in document["forms"]] == [
        ("c", "later", []),  # `missing` is declared nowhere, `return false` calls nothing, `confirm` is a dialog
    ]


def test_the_last_declaration_in_document_order_wins_for_inline_blocks_and_included_scripts_alike():
    files = [_read("fe/dup.jsp", DUP_PAGE), _read("fe/late.jsp", LATE_PAGE), _read("fe/a.js", DUP_JS)]
    handlers = {e["screen"]: e["handler"] for e in validation_document(files, build_layer(files, []))["forms"]}
    # the browser runs the blocks and the scripts in the order of the page; of two declarations the later one stays
    inline_last, included_last = handlers["SC:@r/fe/dup.jsp"], handlers["SC:@r/fe/late.jsp"]
    assert (inline_last["path"], inline_last["line"]) == ("@r/fe/dup.jsp", 2)
    assert inline_last["constants"] == [{"name": "CAP", "value": 1, "path": "@r/fe/dup.jsp", "line": 2}]
    assert (included_last["path"], included_last["line"]) == ("@r/fe/a.js", 2)
    assert included_last["constants"] == [{"name": "CAP", "value": 3, "path": "@r/fe/a.js", "line": 1}]


def test_a_script_included_twice_counts_where_it_is_included_last():
    page = _lines(
        '<script src="a.js"></script>',  # 1
        "<script>var CAP = 1;</script>",  # 2
        '<script src="a.js"></script>',  # 3: the same file runs again, after the block: CAP is 3 again
        '<form name="d" onsubmit="return f(this)"></form>',  # 4
    )
    files = [_read("fe/p.jsp", page), _read("fe/a.js", DUP_JS)]
    (entry,) = validation_document(files, build_layer(files, []))["forms"]
    assert entry["handler"]["constants"] == [{"name": "CAP", "value": 3, "path": "@r/fe/a.js", "line": 1}]


def test_a_huge_hexadecimal_read_by_a_handler_is_no_constant_and_breaks_no_document():
    """A hexadecimal of thousands of digits has no value the file can hold: the handler keeps its conditions, no constant
    is recorded and every document is still rendered (it was a ``ValueError`` of ``json``)."""
    page = _lines(
        "<script>var BIG = 0x" + "f" * 5000 + "; var CAP = 7;",  # 1
        "function chk(f) { if (f.v > BIG || f.w > CAP) { return false; } return true; }</script>",  # 2
        '<form name="a" onsubmit="return chk(this)"></form>',  # 3
    )
    files = [_read("fe/p.jsp", page)]
    documents = _documents(files)
    (entry,) = json.loads(documents["validation"])["forms"]
    assert [c["name"] for c in entry["handler"]["constants"]] == ["CAP"]
    assert [c["text"] for c in entry["handler"]["conditions"]] == ["f.v > BIG || f.w > CAP"]


def test_a_name_that_the_function_declares_does_not_take_the_constant_of_the_page():
    page = _lines(
        "<script>var MAX = 10; var STEP = 2;",  # 1
        "function check(f) { var MAX = parseInt(f.limit.value, 10); if (f.qta.value > MAX) { return false; } return 1; }",
        "function by(f, STEP) { if (f.v > STEP) { return false; } return true; }",  # 3: a parameter of the same name
        "function plain(f) { if (f.v > MAX) { return false; } return true; }",  # 4: reads the constant of the page
        "function all(f) { return check(f) && by(f, 1) && plain(f); }</script>",  # 5
        '<form name="a" onsubmit="return all(this)"></form>',
    )
    files = [_read("fe/p.jsp", page)]
    (entry,) = validation_document(files, build_layer(files, []))["forms"]
    used = {call["name"]: [constant["name"] for constant in call["constants"]] for call in entry["handler"]["calls"]}
    assert used == {"check": [], "by": [], "plain": ["MAX"]}


def test_a_handler_that_calls_itself_does_not_list_itself_among_its_calls():
    page = _lines(
        "<script>function go(f) { if (f.v) { return go(f.next); } return helper(f); }",
        "function helper(f) { return true; }</script>",
        '<form name="a" onsubmit="return go(this)"></form>',
    )
    files = [_read("fe/p.jsp", page)]
    (entry,) = validation_document(files, build_layer(files, []))["forms"]
    assert [call["name"] for call in entry["handler"]["calls"]] == ["helper"]


def test_a_script_of_another_page_is_not_a_script_of_this_one():
    page = _lines('<form name="f" onsubmit="return go(this)"></form>', "<script>var X = 1;</script>")
    other = _lines("<script>function go(f) { if (f.v > X) { return false; } return true; }</script>")
    files = [_read("fe/one.jsp", page), _read("fe/two.jsp", other)]
    assert validation_document(files, build_layer(files, [])) == {"forms": []}


def test_a_script_included_with_the_same_file_by_two_pages_is_resolved_for_each():
    page = _lines('<script src="s.js"></script>', '<form name="f" onsubmit="return go(this)"></form>')
    script = "var CAP = 3;\nfunction go(f) { if (f.v > CAP) { return false; } return true; }\n"
    files = [_read("fe/one.jsp", page), _read("fe/two.jsp", page), _read("fe/s.js", script)]
    forms = validation_document(files, build_layer(files, []))["forms"]
    assert [entry["screen"] for entry in forms] == ["SC:@r/fe/one.jsp", "SC:@r/fe/two.jsp"]
    assert all(entry["handler"]["constants"] == [{"name": "CAP", "value": 3, "path": "@r/fe/s.js", "line": 1}] for entry in forms)


def test_a_page_with_two_forms_on_one_handler_has_one_entry_per_form():
    page = _lines(
        "<script>function go(f) { return true; }</script>",
        '<form name="a" onsubmit="return go(this)"></form>',
        '<form onsubmit="return go(this)"></form>',
    )
    files = [_read("fe/p.jsp", page)]
    assert [entry["form"] for entry in validation_document(files, build_layer(files, []))["forms"]] == ["a", "form@L3"]


# -- extraction-report.json -----------------------------------------------------------------------------------------


def test_report_carries_the_figures_of_the_layer_and_declares_what_it_did_not_do():
    endpoint = Node("EP:GET /api/a", "endpoint", "GET /api/a", "be", "Api.java", 10)
    files = _project() + [
        _read("fe/app.js", "function load() { fetch('/api/a'); fetch('/api/none'); }\n"),
        _read("fe/page.tsx", None, language=None),
        _read("fe/old.jsp", None),
    ]
    result = build_layer(files, [endpoint])
    report = report_document(files, result)
    assert report == {
        "schema_version": 1,
        "files": {"javascript": 2, "jsp": 2},
        "screens": 3,
        "functions": 5,
        "edges": 2,  # the rows of data of frontend.edges.csv: one NAVIGATES and one CONSUMES
        "navigates": 1,
        "consumes": 1,
        "self_links": 1,
        "external_links": 0,
        "unresolved_calls": 1,
        "unresolved_handlers": 0,  # the one form of the project that has an `onsubmit` finds its function
        "partial_parse": {"not-utf8": 1},
        "language_inventory_only": {"tsx": 1},
        "not_produced": ["as-is/fe/aria/", "as-is/fe/tokens.json"],
        "runtime_layer": "not run: static analysis only",
    }
    assert report["edges"] == len(result.edges) and tuple(NOT_PRODUCED) == tuple(report["not_produced"])
    assert RUNTIME_LAYER == report["runtime_layer"]


def test_report_counts_the_forms_whose_handler_is_not_a_function_of_the_page():
    refused = _lines(  # the block that declares `lost` is refused by the reader of the scripts
        "<script>function lost(f) { return 1; } var s = 'never closed;</script>",
        '<form name="a" onsubmit="return lost(this)"></form>',
        '<form name="b" onsubmit="return false"></form>',  # no function to look for
    )
    files = [_read("fe/other.jsp", OTHER_PAGE), _read("fe/refused.jsp", refused), _read("fe/ok.jsp", DUP_PAGE)]
    files.append(_read("fe/a.js", DUP_JS))
    result = build_layer(files, [])
    # `missing` of other.jsp and `lost` of refused.jsp; `later` and `f` are found, `return false` is no handler
    assert report_document(files, result)["unresolved_handlers"] == 2
    assert [entry["form"] for entry in validation_document(files, result)["forms"]] == ["d", "c"]  # none for those two


def test_report_document_does_not_share_the_counts_of_the_result():
    files = _project()
    result = build_layer(files, [])
    report = report_document(files, result)
    report["files"]["jsp"] = 99
    assert result.counts["files"]["jsp"] == 2


def test_the_first_file_with_a_path_wins_in_every_document():
    first = _read("fe/p.jsp", _lines(
        "<title>one</title>",
        '<form name="a" onsubmit="return go(this)"><input name="x"></form>',
        "<script>function go(f) { return 1; }</script>",
    ))
    second = _read("fe/p.jsp", _lines("<title>two</title>", '<form name="b"><input name="y"></form>'))
    alone = _documents([first])
    assert _documents([first, second]) == alone
    assert _documents([second, first]) == _documents([second]) != alone


def test_summary_line_counts_the_frontier_by_cause():
    files = [
        _read("a.jsp", '<a href="b.jsp">b</a><a href="/nowhere/x.jsp">x</a>\n'),
        _read("b.jsp", "<b/>\n"),
        _read("old.jsp", None),
        _read("page.tsx", None, language=None),
    ]
    assert fe_outputs.summary_line(build_layer(files, [])) == (
        "frontend: 3 screens, 0 functions; 1 NAVIGATES, 0 CONSUMES; "
        "frontier 3 (1 unresolved calls, 1 partial parse, 1 inventory only)"
    )


# -- determinism ----------------------------------------------------------------------------------------------------


def test_every_document_is_the_same_whatever_the_order_of_the_files():
    endpoint = Node("EP:GET /api/a", "endpoint", "GET /api/a", "be", "Api.java", 10)
    files = _project() + [
        _read("fe/other.jsp", OTHER_PAGE),
        _read("fe/dup.jsp", DUP_PAGE),
        _read("fe/a.js", DUP_JS),
        _read("fe/app.js", "function load() { fetch('/api/a'); }\n"),
        _read("p.jsp", "<b/>\n", repo="q"),
    ]
    reference = _documents(files, [endpoint])
    shuffler = random.Random(7)
    for _ in range(5):
        shuffled = list(files)
        shuffler.shuffle(shuffled)
        assert _documents(shuffled, [endpoint]) == reference
    for name, data in reference.items():
        assert b"\r" not in data and data.endswith(b"\n") and not data.endswith(b"\n\n"), name


def test_documents_are_json_serializable_and_carry_no_machine_path():
    for name, data in _documents(_project()).items():
        if name not in ("fields", "graphml"):
            json.loads(data.decode("utf-8"))
        assert b":\\" not in data and b"/Users/" not in data, name


# -- which files of a repo are read ---------------------------------------------------------------------------------


class _Snapshot:
    """What ``frontend_files`` needs of a ``RepoSnapshot``: the text of a path."""

    def __init__(self, texts: dict[str, str]) -> None:
        self.texts = texts
        self.read: list[str] = []

    def read_text(self, path: str) -> str | None:
        self.read.append(path)
        return self.texts[path]


def _row(path: str, language: str | None, content: str = "text") -> dict:
    return {"repo": "r", "path": path, "language": language, "content": content}


def test_frontend_files_reads_jsp_html_and_js_and_only_inventories_the_rest():
    snapshot = _Snapshot({"a.jsp": "<b/>", "b.html": "<b/>", "c.js": "var a = 1;"})
    rows = [
        _row("a.jsp", "jsp"), _row("b.html", "html"), _row("c.js", "javascript"),
        _row("d.ts", "typescript"), _row("e.TSX", None), _row("f.vue", None), _row("g.jspf", None),
        _row("h.htm", None), _row("i.xhtml", None), _row("j.mjs", None), _row("k.cjs", None), _row("l.jsx", None),
        _row("m.tag", None),
        # the views of other engines, and the rows that are no frontend file
        _row("s.jspx", None), _row("t.tagx", None), _row("u.ftl", None), _row("v.vm", None), _row("w.EJS", None),
        _row("x.php", None), _row("y.aspx", None),
        _row("n.java", "java"), _row("o.css", "css"), _row("p.json", "json"), _row("q", None), _row("r.png", None),
    ]
    files = frontend_files(snapshot, "r", rows)
    assert [(file.path, file.language, file.error) for file in files] == [
        ("a.jsp", "jsp", None), ("b.html", "html", None), ("c.js", "javascript", None),
        ("d.ts", "typescript", None), ("e.TSX", None, None), ("f.vue", None, None), ("g.jspf", None, None),
        ("h.htm", None, None), ("i.xhtml", None, None), ("j.mjs", None, None), ("k.cjs", None, None),
        ("l.jsx", None, None), ("m.tag", None, None), ("s.jspx", None, None), ("t.tagx", None, None),
        ("u.ftl", None, None), ("v.vm", None, None), ("w.EJS", None, None), ("x.php", None, None),
        ("y.aspx", None, None),
    ]
    assert all(file.repo == "r" for file in files)
    assert snapshot.read == ["a.jsp", "b.html", "c.js"]  # a file that is only inventoried is not read
    result = build_layer(files, [])
    assert result.counts["language_inventory_only"] == {
        "cjs": 1, "htm": 1, "jsx": 1, "jspf": 1, "mjs": 1, "tag": 1, "ts": 1, "tsx": 1, "vue": 1, "xhtml": 1,
        "jspx": 1, "tagx": 1, "ftl": 1, "vm": 1, "ejs": 1, "php": 1, "aspx": 1,
    }


def test_frontend_files_keeps_a_file_that_is_not_utf8_text_as_a_partial_parse_and_never_reads_it():
    snapshot = _Snapshot({"a.jsp": "<b/>"})
    rows = [
        _row("a.jsp", "jsp"), _row("b.jsp", "jsp", "non-utf8"), _row("c.js", "javascript", "binary"),
        _row("d.html", "html", "link"), _row("e.js", "javascript", "submodule"),
    ]
    files = frontend_files(snapshot, "r", rows)
    assert [(file.path, file.error) for file in files] == [
        ("a.jsp", None), ("b.jsp", "not-utf8"), ("c.js", "not-utf8"), ("d.html", "not-utf8"), ("e.js", "not-utf8"),
    ]
    assert snapshot.read == ["a.jsp"]
    assert build_layer(files, []).counts["partial_parse"] == {"not-utf8": 4}


def test_the_module_names_its_extractor_and_every_output_path():
    assert (fe_outputs.EXTRACTOR, fe_outputs.EXTRACTOR_VERSION) == ("frontend-static", "1.0")
    assert [
        fe_outputs.SCREENS_PATH, fe_outputs.NAVIGATION_PATH, fe_outputs.GRAPHML_PATH, fe_outputs.FIELDS_PATH,
        fe_outputs.VALIDATION_PATH, fe_outputs.REPORT_PATH,
    ] == [
        "as-is/fe/screens.json", "as-is/fe/navigation.json", "as-is/fe/navigation.graphml", "as-is/fe/fields.csv",
        "as-is/fe/validation-rules.json", "as-is/fe/extraction-report.json",
    ]
    assert fe_outputs.FRONTIER_PATH == "as-is/graph/layers/frontend.frontier.csv"
    for name in ("SCREENS_PATH", "NAVIGATION_PATH", "GRAPHML_PATH", "FIELDS_PATH", "VALIDATION_PATH", "REPORT_PATH",
                 "FRONTIER_PATH", "FRONTIER_COLUMNS"):
        assert name in fe_outputs.__all__, name  # the paths are part of what the module produces


# -- the command, on a repo with no frontend file ---------------------------------------------------------------------


def test_extract_on_a_repo_without_frontend_files_writes_an_empty_layer_and_keeps_the_graph(make_backend_project):
    root = make_backend_project
    graph_before = {rel: (root / rel).read_bytes() for rel in ("as-is/graph/nodes.csv", "as-is/graph/edges.csv")}
    run = fe_outputs.extract(root)
    assert run.written == [
        "as-is/graph/layers/frontend.nodes.csv", "as-is/graph/layers/frontend.edges.csv", fe_outputs.FRONTIER_PATH,
        fe_outputs.SCREENS_PATH, fe_outputs.NAVIGATION_PATH, fe_outputs.GRAPHML_PATH, fe_outputs.FIELDS_PATH,
        fe_outputs.VALIDATION_PATH, fe_outputs.REPORT_PATH, "as-is/graph/nodes.csv", "as-is/graph/edges.csv",
    ]
    assert run.summary == (
        "frontend: 0 screens, 0 functions; 0 NAVIGATES, 0 CONSUMES; "
        "frontier 0 (0 unresolved calls, 0 partial parse, 0 inventory only)"
    )
    assert not any("layer of the graph is missing" in warning for warning in run.warnings)
    header = b"id,kind,name,repo,path,line,loc\n"
    assert (root / "as-is/graph/layers/frontend.nodes.csv").read_bytes() == header
    assert (root / "as-is/graph/layers/frontend.edges.csv").read_bytes() == b"src,dst,rel,confidence,evidence\n"
    assert (root / fe_outputs.FRONTIER_PATH).read_bytes() == FRONTIER_HEADER.encode("utf-8")
    assert json.loads((root / fe_outputs.SCREENS_PATH).read_bytes()) == {"screens": []}
    assert json.loads((root / fe_outputs.NAVIGATION_PATH).read_bytes()) == {"screens": [], "edges": []}
    assert json.loads((root / fe_outputs.VALIDATION_PATH).read_bytes()) == {"forms": []}
    assert (root / fe_outputs.FIELDS_PATH).read_bytes() == fields_bytes([])
    assert ET.fromstring((root / fe_outputs.GRAPHML_PATH).read_bytes()).findall(".//{*}node") == []
    report = json.loads((root / fe_outputs.REPORT_PATH).read_bytes())
    assert (report["files"], report["screens"], report["edges"], report["partial_parse"]) == ({}, 0, 0, {})
    assert {rel: (root / rel).read_bytes() for rel in graph_before} == graph_before  # an empty layer changes no row
    manifest = json.loads((root / "as-is/manifest.json").read_bytes())
    assert manifest["extractor_versions"]["frontend-static"] == "1.0" and manifest["extractor_versions"]["regex"] == "1.0"
    first = {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file()}
    fe_outputs.extract(root)
    assert {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file()} == first


# -- the layers that the command reads, and what it writes when the frontend has something to say ----------------------


def test_read_layers_gives_the_endpoints_of_the_backend_layer_and_says_whether_it_is_there(tmp_path):
    asis = tmp_path / "as-is"
    with pytest.raises(ScanEnvironmentError, match="the scan layer of the graph is missing: run `scan` first"):
        fe_outputs._read_layers(asis)
    write_layer(asis, "scan", [Node("F:@r/a.js", "file", "a.js", "r", "a.js", None, 1)], [])
    assert fe_outputs._read_layers(asis) == ([], False)  # no backend layer: no endpoint, and the command warns
    endpoint = Node("EP:GET /api/orders", "endpoint", "GET /api/orders", "be", "Api.java", 10)
    other = [Node("T:a.B", "type", "B", "be", "B.java", 1, 5), Node("JOB:cron:nightly", "job", "nightly", "be", "c", 1)]
    write_layer(asis, "backend", [*other, endpoint], [])
    assert fe_outputs._read_layers(asis) == ([endpoint], True)


def _csv_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


def test_extract_gives_the_endpoints_to_the_layer_and_writes_the_frontier_and_the_merged_graph(
    make_backend_project, monkeypatch
):
    root, asis = make_backend_project, make_backend_project / "as-is"
    nodes, edges = read_layer(asis, "backend")
    endpoint = Node("EP:GET /api/orders", "endpoint", "GET /api/orders", "ba-back-end", "Api.java", 10)
    write_layer(asis, "backend", [*nodes, endpoint], edges)
    files = [
        _read("fe/app.js", _lines("function load() {", "  fetch('/api/orders');", "  fetch('/api/none');", "}"), "ba-back-end"),
        _read("fe/old.jsp", None, "ba-back-end"),  # not text
        _read("fe/page.tsx", None, "ba-back-end", language=None),  # a language that is only inventoried
    ]
    monkeypatch.setattr(fe_outputs, "_read_perimeter", lambda *_arguments: files)
    run = fe_outputs.extract(root)
    assert not any("layer of the graph is missing" in warning for warning in run.warnings)
    consumes = ["M:@ba-back-end/fe/app.js#load/0", "EP:GET /api/orders", "CONSUMES", "0.9", "@ba-back-end/fe/app.js#L2"]
    assert _csv_rows(asis / "graph/layers/frontend.edges.csv")[1:] == [consumes]
    assert (asis / "graph/layers/frontend.frontier.csv").read_bytes().decode("utf-8") == (
        "node,reason,evidence\n"
        "F:@ba-back-end/fe/old.jsp,partial-parse,@ba-back-end/fe/old.jsp#L1\n"
        "F:@ba-back-end/fe/page.tsx,language-inventory-only:tsx,@ba-back-end/fe/page.tsx#L1\n"
        "M:@ba-back-end/fe/app.js#load/0,unresolved-call,@ba-back-end/fe/app.js#L3\n"
    )
    # the merged graph holds the layer: the function, the endpoint it consumes (from the backend) and the edge
    merged_nodes = {row[0] for row in _csv_rows(asis / "graph/nodes.csv")[1:]}
    assert {"M:@ba-back-end/fe/app.js#load/0", "EP:GET /api/orders"} <= merged_nodes
    assert consumes in _csv_rows(asis / "graph/edges.csv")
    report = json.loads((asis / "fe/extraction-report.json").read_bytes())
    assert (report["consumes"], report["unresolved_calls"], report["partial_parse"]) == (1, 1, {"not-utf8": 1})
    assert report["language_inventory_only"] == {"tsx": 1} and report["edges"] == 1
