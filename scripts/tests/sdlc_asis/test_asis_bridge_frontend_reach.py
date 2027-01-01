"""Plan 04b, the final wave of Part 2 - what a slice reaches, and the forms of a secret that ``prepare`` keeps out.

The reach of a slice (``bridge_frontend`` docstring, DP04b-13): its screens are its pages plus the pages, of any slice, that
include one of its scripts; the entries of ``validation-rules.json`` of those screens show the conditions and the constants
only of the functions that are in a file of the slice (the others are an ``id`` and a note); an id of ``scope.screens`` may
carry ``SC:``. The tags of a page that name a secret (``<c:set var="dbPassword" ...>``, ``<jsp:setProperty
property="password" ...>``, ``<meta name="api-key" content=...>``) are redacted by ``prepare`` before ``egress`` sees the page.
The demo, with the split layout, is in ``tests/context/test_ctx_frontend_reach.py``.
"""
from __future__ import annotations

import pytest

from sdlc_asis import bridge_frontend as bf
from sdlc_asis.egress import ValueNumbering

SCRIPT_IN = "@r/fe/js/in.js"
SCRIPT_OUT = "@r/fe/shared/out.js"
PAGE = "@r/fe/jsp/ordini.jsp"


def _function(name: str, path: str, **more) -> dict:
    item = {
        "id": f"M:{path}#{name}/1", "name": name, "arity": 1, "line": 3, "end_line": 9, "path": path,
        "conditions": [{"line": 4, "text": f"{name}Value > LIMIT_{name.upper()}"}],
        "constants": [{"name": f"LIMIT_{name.upper()}", "value": 9999, "path": path, "line": 1}],
    }
    item.update(more)
    return item


def _form(handler: dict) -> dict:
    return {"form": "ordine", "screen": f"SC:{PAGE}", "line": 5, "onsubmit": "return a(this)", "handler": handler}


# -- the functions outside the slice ------------------------------------------------------------------------


def test_a_function_of_a_file_outside_the_slice_is_only_its_id_and_the_note():
    inside = _function("inside", SCRIPT_IN)
    outside = _function("outside", SCRIPT_OUT)
    shown = bf._context_form(_form({**inside, "calls": [outside, _function("again", SCRIPT_IN)]}), None, {SCRIPT_IN, PAGE})
    assert shown["handler"]["conditions"] == [{"line": 4, "text": "insideValue > LIMIT_INSIDE"}]
    assert shown["handler"]["constants"] == {"LIMIT_INSIDE": 9999}
    first, second = shown["handler"]["calls"]
    assert first == {"id": "M:@r/fe/shared/out.js#outside/1", "note": "outside the bought slices"}
    assert second["constants"] == {"LIMIT_AGAIN": 9999} and second["conditions"][0]["text"] == "againValue > LIMIT_AGAIN"
    assert bf.OUTSIDE_NOTE == "outside the bought slices"


def test_a_handler_outside_the_slice_takes_what_it_calls_with_it():
    handler = {**_function("outside", SCRIPT_OUT), "calls": [_function("inside", SCRIPT_IN)]}
    shown = bf._context_form(_form(handler), None, {SCRIPT_IN, PAGE})
    assert shown["handler"] == {"id": "M:@r/fe/shared/out.js#outside/1", "note": "outside the bought slices"}
    text = repr(shown)
    assert "LIMIT_" not in text and "9999" not in text and "LIMIT_INSIDE" not in text


def test_without_a_set_of_files_every_function_is_shown_as_it_was():
    handler = {**_function("inside", SCRIPT_IN), "calls": [_function("outside", SCRIPT_OUT)]}
    shown = bf._context_form(_form(handler))
    assert shown["handler"]["calls"][0]["constants"] == {"LIMIT_OUTSIDE": 9999}
    assert "note" not in shown["handler"] and "note" not in shown["handler"]["calls"][0]


def test_the_id_of_an_outside_function_that_holds_a_secret_word_keeps_the_next_key_apart():
    handler = {**_function("inside", SCRIPT_IN), "calls": [_function("checkPassword", SCRIPT_OUT)]}
    shown = bf._context_form(_form(handler), None, {SCRIPT_IN, PAGE})
    (call,) = shown["handler"]["calls"]
    assert list(call) == ["id", "note"] and call["id"].endswith("#checkPassword/1")  # no `name` after the id


def test_a_constant_declared_in_a_file_outside_the_slice_shows_its_name_and_the_note_but_not_its_value():
    # `LIMITE_SEGRETO` is declared in a script that the slice did not buy and used by a function that it did
    inside = _function("inside", SCRIPT_IN)
    inside["constants"].append({"name": "LIMITE_SEGRETO", "value": 4242, "path": SCRIPT_OUT, "line": 2})
    shown = bf._context_form(_form(inside), None, {SCRIPT_IN, PAGE})
    assert shown["handler"]["constants"] == {"LIMIT_INSIDE": 9999, "LIMITE_SEGRETO": "outside the bought slices"}
    assert "4242" not in repr(shown)
    assert [item["name"] for item in inside["constants"]] == ["LIMIT_INSIDE", "LIMITE_SEGRETO"]  # the entry is not changed


def test_without_a_set_of_files_a_constant_of_any_file_is_shown_with_its_value():
    inside = _function("inside", SCRIPT_IN)
    inside["constants"].append({"name": "LIMITE_SEGRETO", "value": 4242, "path": SCRIPT_OUT, "line": 2})
    assert bf._context_form(_form(inside))["handler"]["constants"] == {"LIMIT_INSIDE": 9999, "LIMITE_SEGRETO": 4242}


def test_the_onsubmit_text_of_a_page_outside_the_slice_is_not_shown():
    # the slice of the scripts reaches the page that includes them, but the page is not its own: its inline `onsubmit`
    # (a condition written in the page, with its scriptlet) is code that the slice did not buy
    handler = _function("inside", SCRIPT_IN)
    only_scripts = bf._context_form(_form(handler), None, {SCRIPT_IN})
    assert "onsubmit" not in only_scripts and only_scripts["handler"]["constants"] == {"LIMIT_INSIDE": 9999}
    assert only_scripts["line"] == 5 and only_scripts["screen"] == f"SC:{PAGE}#ordine"
    with_page = bf._context_form(_form(handler), None, {SCRIPT_IN, PAGE})
    assert with_page["onsubmit"] == "return a(this)"
    assert bf._context_form(_form(handler))["onsubmit"] == "return a(this)"  # no set of files: as it was


# -- the id of a screen with or without SC: -----------------------------------------------------------------


def test_declared_for_takes_the_screen_with_the_sc_prefix_too_and_the_endpoint_with_or_without_ep():
    reach = {"r:fe/jsp": bf.Reach(screens=(PAGE,), endpoints=frozenset({"EP:GET /ordini"}))}
    forms = {
        "by file name": {"screens": ["ordini.jsp"]},
        "by id": {"screens": [PAGE]},
        "by id with SC:": {"screens": ["SC:" + PAGE]},
        "by id with SC: in capitals": {"screens": ["sc:" + PAGE.upper()]},
        "by endpoint": {"endpoints": ["GET /ordini"]},
        "by endpoint with EP:": {"endpoints": ["EP:GET /ordini"]},
        "another screen": {"screens": ["SC:@r/fe/jsp/altra.jsp"]},
        "a prefix only": {"screens": ["SC:"]},
    }
    claims = {
        name: {"id": f"C{number}", "statement": name, "kind": "declared", "status": "declared", "topic": "risk", "scope": scope}
        for number, (name, scope) in enumerate(forms.items(), start=1)
    }
    offered = {item["statement"] for item in bf.declared_for({claim["id"]: claim for claim in claims.values()}, reach)}
    assert offered == {name for name in forms if not name.startswith(("another", "a prefix"))}


# -- the tags that name a secret ------------------------------------------------------------------------------


TAGS = """<html>
<c:set var="dbPassword" value="hunter2xyz99"/>
<jsp:setProperty name="db" property="password" value="s3cr3tPwd"/>
<meta name="api-key" content="AKIAABCDEFGHIJKLMNOP">
<c:set var="titolo" value="Ordini"/>
</html>
"""


def _tags(text: str, numbering: ValueNumbering | None = None) -> tuple[str, int]:
    return bf.redact_tags(text, numbering if numbering is not None else ValueNumbering())


def test_the_value_of_a_tag_that_names_a_secret_becomes_a_placeholder_and_is_counted():
    text, count = _tags(TAGS)
    for value in ("hunter2xyz99", "s3cr3tPwd", "AKIAABCDEFGHIJKLMNOP"):
        assert value not in text
    assert count == 3
    assert text.splitlines() == [
        "<html>",
        '<c:set var="dbPassword" value="‹SECRET#1›"/>',
        '<jsp:setProperty name="db" property="password" value="‹SECRET#2›"/>',
        '<meta name="api-key" content="‹SECRET#3›">',
        '<c:set var="titolo" value="Ordini"/>',
        "</html>",
    ]


def test_the_same_value_gets_the_same_number_and_two_pages_share_the_numbering():
    numbering = ValueNumbering()
    one, _ = _tags('<c:set var="dbPassword" value="hunter2xyz99"/>\n<c:set var="adminPwd" value="hunter2xyz99"/>\n', numbering)
    two, _ = _tags('<c:set var="apiToken" value="other-value-77"/>\n', numbering)
    assert one.count("‹SECRET#1›") == 2 and "‹SECRET#2›" in two


@pytest.mark.parametrize(
    "tag, secret",
    [
        ('<c:set value="hunter2xyz99" var="dbPassword" scope="session"/>', "hunter2xyz99"),  # value before var
        ("<c:set var='dbPassword' value='hunter2xyz99'/>", "hunter2xyz99"),  # single quotes
        ('<c:set var="dbPassword"\n       value="hunter2xyz99"/>', "hunter2xyz99"),  # a tag on two lines
        ('<c:set var="SECRET_KEY">hunter2xyz99</c:set>', "hunter2xyz99"),  # the value is the body
        ('<C:SET VAR="dbPassword" VALUE="hunter2xyz99"/>', "hunter2xyz99"),  # capitals
        ('<jsp:setProperty property="passwd" name="db" value="hunter2xyz99"/>', "hunter2xyz99"),
        ('<meta content="hunter2xyz99" name="csrf-token">', "hunter2xyz99"),  # content before name
        ('<meta name="API_KEY" content="hunter2xyz99" />', "hunter2xyz99"),
    ],
)
def test_the_forms_of_the_three_tags(tag, secret):
    text, count = _tags(f"<p>x</p>\n{tag}\n<p>y</p>\n")
    assert secret not in text and count == 1 and "‹SECRET#1›" in text
    assert text.count("\n") == tag.count("\n") + 3  # the lines stay where they were


@pytest.mark.parametrize(
    "tag",
    [
        '<c:set var="titolo" value="Ordini"/>',
        '<c:set var="passwordMinLength" value="8"/>',  # shorter than a secret can be
        '<c:set var="dbPassword" value=""/>',
        '<c:set var="dbPassword"/>',
        '<jsp:setProperty name="order" property="quantity" value="55555"/>',
        '<jsp:setProperty name="order" property="*"/>',
        '<meta name="description" content="Gestione degli ordini">',
        '<meta charset="utf-8">',
        '<meta http-equiv="X-UA-Compatible" content="IE=edge">',
        '<input name="password" value="visible-by-design">',  # not one of the three tags (egress reads it)
    ],
)
def test_a_tag_that_does_not_hold_a_secret_is_left_alone(tag):
    text = f"<p>x</p>\n{tag}\n"
    assert _tags(text) == (text, 0)


def test_the_name_of_the_secret_is_the_list_that_egress_uses():
    from sdlc_asis import egress

    assert bf._SECRET_KEYWORD is egress._SECRET_KEYWORD
    for name in ("password", "passwd", "pwd", "secret", "token", "api-key", "api_key", "apikey"):
        text, count = _tags(f'<c:set var="x{name.upper()}y" value="hunter2xyz99"/>')
        assert count == 1, name


@pytest.mark.parametrize(
    "tag",
    [
        '<c:set target="${cfg}" property="password" value="hunter2xyz99"/>',
        "<c:set target='${cfg}' property='apiToken' value='hunter2xyz99'/>",
        '<c:set value="hunter2xyz99" property="db_secret" target="${cfg}"/>',  # any order
        '<c:set target="${cfg}" property="passwd">hunter2xyz99</c:set>',  # the value is the body
    ],
)
def test_c_set_with_a_target_and_a_property_that_names_a_secret_is_redacted(tag):
    text, count = _tags(f"<p>x</p>\n{tag}\n")
    assert "hunter2xyz99" not in text and count == 1 and "‹SECRET#1›" in text


@pytest.mark.parametrize(
    "tag",
    [
        '<c:set target="${cfg}" property="title" value="Ordini di oggi"/>',
        '<c:set target="${cfg}" property="password" value="abc"/>',  # shorter than a secret can be
        '<c:set target="${cfg}" property="password"/>',
    ],
)
def test_c_set_with_a_target_and_a_property_that_names_no_secret_is_left_alone(tag):
    text = f"<p>x</p>\n{tag}\n"
    assert _tags(text) == (text, 0)


@pytest.mark.parametrize(
    "tag",
    [
        '<core:set var="dbPassword" value="hunter2xyz99"/>',  # a prefix of the taglib other than `c`
        '<jstl:set var="dbPassword" value="hunter2xyz99"/>',
        "<meta name=token content=hunter2xyz99>",  # attributes with no quotes (HTML5)
        '<meta property="api-key" content="hunter2xyz99">',  # the Open Graph form: `property`, not `name`
    ],
)
def test_the_declared_limits_of_the_defence_are_still_limits(tag):
    # not a promise: these forms stay as they are (the skill and the docstring of ``bridge_frontend`` say so); a test that
    # starts to fail here means the defence grew, and the two texts have to change with it
    text = f"<p>x</p>\n{tag}\n"
    assert _tags(text) == (text, 0)


def test_a_text_with_no_such_tag_is_returned_as_the_same_object():
    text = "<html><body>\n<p>nothing</p>\n</body></html>\n"
    assert _tags(text)[0] is text
