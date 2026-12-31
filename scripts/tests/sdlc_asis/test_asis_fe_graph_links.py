"""Final review of part 1 (plan 04b) - the reading of a file that holds an odd number, and the links with an expression.

Two things that ``test_asis_fe_graph.py`` (close to its size limit) does not carry: ``read_frontend_file`` never
stops the run and never calls a page unreadable for a number it does not understand, and a link that starts with a JSP
expression (``${pageContext.request.contextPath}/x.jsp``, the usual form of a real JSP) is read as the absolute path
that follows the expression, like a ``<script src>``. Texts in memory only.
"""
from __future__ import annotations

import pytest

from sdlc_asis.fe_graph import (
    FrontendFile,
    LayerResult,
    build_layer,
    match_endpoint,
    read_frontend_file,
    resolve_target,
    screen_id,
)
from sdlc_asis.fe_outputs import screens_document
from sdlc_asis.fe_script import Constant
from sdlc_asis.graph import Node

REPO = "r"
LANGUAGES = {".jsp": "jsp", ".html": "html", ".js": "javascript"}


def _lines(*lines: str) -> str:
    return "".join(line + "\n" for line in lines)


def _read(path: str, text: str | None, repo: str = REPO) -> FrontendFile:
    return read_frontend_file(repo, path, LANGUAGES[path[path.rindex("."):]], text)


def _endpoint(verb: str, path: str) -> Node:
    return Node(f"EP:{verb} {path}", "endpoint", f"{verb} {path}", "be", "Api.java", 10)


def _edges(result: LayerResult, rel: str) -> list[tuple[str, str, str, str]]:
    return [(e.src, e.dst, e.confidence, e.evidence) for e in result.edges if e.rel == rel]


def _sc(path: str, repo: str = REPO) -> str:
    return screen_id(repo, path)


def _unresolved(path: str, *lines: int) -> list[tuple[str, str, str]]:
    return [(f"F:@{REPO}/{path}", "unresolved-call", f"@{REPO}/{path}#L{line}") for line in lines]


# -- reading -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "page",
    [
        '<form name="f"><input name="a" maxlength="²"></form><a href="b.jsp">b</a>\n',
        '<form name="f"><input name="a" maxlength="' + "9" * 5000 + '"></form><a href="b.jsp">b</a>\n',
        '<% response.sendError(²); %><a href="b.jsp">b</a>\n',
        '<% response.sendError(' + "9" * 5000 + '); %><a href="b.jsp">b</a>\n',
        "<% if (a0) { x(); }" + "".join(f" else if (a{i}) {{ x(); }}" for i in range(1, 3000))
        + ' else { response.sendError(403); } %><a href="b.jsp">b</a>\n',
        "<% if (a) { x(); }" + " else { y(); }" * 5000 + ' else { response.sendError(403); } %><a href="b.jsp">b</a>\n',
        '<a title="x<b:c" href="b.jsp">b</a>\n',
    ],
)
def test_a_page_that_holds_an_odd_number_or_a_long_chain_is_read_whole(page):
    file = _read("p.jsp", page)
    assert file.error is None and file.page is not None
    assert [link.target for link in file.page.links] == ["b.jsp"]


def test_a_script_with_a_number_of_thousands_of_digits_is_read_whole():
    file = _read("a.js", "var HUGE = " + "9" * 5000 + ";\nfunction f(a) { return a; }\n")
    assert file.error is None
    assert [function.name for function in file.scripts[0].functions] == ["f"]


def test_a_blank_string_in_the_script_of_a_page_is_a_constant():
    text = _lines("<script>", 'var PAD = "    ";', "var ctx = <%= x %>", "function f(a) {}", "</script>")
    file = _read("p.jsp", text)
    assert file.scripts[0].constants == (Constant("PAD", "    ", 2),)
    assert [(function.name, function.line) for function in file.scripts[0].functions] == [("f", 4)]


# -- a link that starts with an expression --------------------------------------------------------------------------

LIST_PAGE = _lines(
    '<a href="${pageContext.request.contextPath}/ordini.jsp">1</a>',  # 1: the only page that ends so
    '<a href="<%= request.getContextPath() %>/shared/foot.jsp?x=1#a">2</a>',  # 2: a folder and a file
    '<form action="${ctx}/menu.jsp" method="post"></form>',  # 3: an action
    '<% response.sendRedirect(request.getContextPath() + "/detail.jsp"); %>',  # 4: a redirect
    '<a href="${ctx}/dup.jsp">5</a>',  # 5: two pages end so: none is taken
    '<a href="${ctx}/other.jsp">6</a>',  # 6: a page of another repo is not one of this repo
    '<form action="${ctx}/api/ping"></form>',  # 7: no page: an endpoint, with the expression off
    '<a href="${ctx}/gone.jsp">8</a>',  # 8: nothing
    '<a href="${ctx}/list.jsp">9</a>',  # 9: the page itself
    '<a href="${ctx}/sub/${f}.jsp">10</a>',  # 10: another expression inside the path
    '<a href="${ctx}/ctx/shared/head.jsp">11</a>',  # 11: the context root and then a folder and a file
    '<a href="${ctx}/ctx/gone2.jsp">12</a>',  # 12: one segment after the context root: not tried
    '<a href="${ctx}/ordini.jsp?id=<%= id %>">13</a>',  # 13: the same pair as 1: the first one stays
    '<a href="${ctx}/">14</a>',  # 14: the home of the application: the endpoint at /
    '<jsp:forward page="${ctx}/menu.jsp"/>',  # 15: the same pair as 3
    '<img src="${ctx}/img/logo.png">',  # not a link
)


def _list_files() -> list[FrontendFile]:
    return [
        _read("fe/app/list.jsp", LIST_PAGE),
        *[_read(f"fe/app/{name}.jsp", "<b/>\n") for name in ("ordini", "menu", "detail")],
        *[_read(f"fe/app/shared/{name}.jsp", "<b/>\n") for name in ("foot", "head")],
        _read("fe/a/dup.jsp", "<b/>\n"),
        _read("fe/b/dup.jsp", "<b/>\n"),
        _read("fe/app/other.jsp", "<b/>\n", repo="q"),
    ]


def test_a_link_that_starts_with_an_expression_is_read_as_an_absolute_path():
    result = build_layer(_list_files(), [_endpoint("GET", "/api/ping"), _endpoint("GET", "/")])
    source = _sc("fe/app/list.jsp")
    evidence = "@r/fe/app/list.jsp#L"
    assert _edges(result, "NAVIGATES") == [
        (source, _sc("fe/app/detail.jsp"), "1.0", f"{evidence}4"),
        (source, _sc("fe/app/menu.jsp"), "1.0", f"{evidence}3"),
        (source, _sc("fe/app/ordini.jsp"), "1.0", f"{evidence}1"),
        (source, _sc("fe/app/shared/foot.jsp"), "1.0", f"{evidence}2"),
        (source, _sc("fe/app/shared/head.jsp"), "1.0", f"{evidence}11"),
    ]
    assert result.links == [
        (source, _sc("fe/app/detail.jsp"), "redirect", 4),
        (source, _sc("fe/app/menu.jsp"), "action", 3),
        (source, _sc("fe/app/ordini.jsp"), "href", 1),
        (source, _sc("fe/app/shared/foot.jsp"), "href", 2),
        (source, _sc("fe/app/shared/head.jsp"), "href", 11),
    ]
    # an endpoint, with the expression off: the context root was the expression, so 0.6 (as in DP04b-5)
    assert _edges(result, "CONSUMES") == [
        (source, "EP:GET /", "0.6", f"{evidence}14"),
        (source, "EP:GET /api/ping", "0.6", f"{evidence}7"),
    ]
    assert result.frontier == sorted(_unresolved("fe/app/list.jsp", 5, 6, 8, 10, 12))  # sorted as text: L10 first
    assert result.counts["self_links"] == 1
    assert (result.counts["navigates"], result.counts["consumes"], result.counts["unresolved_calls"]) == (5, 2, 5)
    assert result.counts["external_links"] == 0


def test_a_link_with_an_expression_stays_in_the_frontier_without_a_page_or_an_endpoint_that_ends_so():
    page = _lines(
        '<a href="<%= base %>/x.jsp">1</a>', '<a href="detail.jsp?id=<%= id %>">2</a>', '<a href="<%= a %>.jsp">3</a>'
    )
    result = build_layer([_read("p.jsp", page), _read("detail.jsp", "d")], [_endpoint("GET", "/x")])
    assert [(e.dst, e.evidence) for e in result.edges] == [(_sc("detail.jsp"), "@r/p.jsp#L2")]
    assert result.frontier == _unresolved("p.jsp", 1, 3)


def test_resolve_target_reads_a_leading_expression_only_with_a_way_to_find_the_page():
    def find(path: str) -> str | None:
        return {"/ordini.jsp": "fe/app/ordini.jsp"}.get(path)

    assert resolve_target("fe/app/list.jsp", "*/ordini.jsp?x=1") is None  # nothing to look in
    assert resolve_target("fe/app/list.jsp", "*/ordini.jsp?x=1", find) == "fe/app/ordini.jsp"
    assert resolve_target("fe/app/list.jsp", "*/gone.jsp", find) is None
    assert resolve_target("fe/app/list.jsp", "*/a/*.jsp", find) is None  # another expression inside
    assert resolve_target("fe/app/list.jsp", "*", find) is None
    assert resolve_target("fe/app/list.jsp", "menu.jsp", find) == "fe/app/menu.jsp"  # the other targets are as before


def test_match_endpoint_of_a_url_without_its_expression_is_a_match_without_the_context_root():
    endpoints = [_endpoint("GET", "/api/ping"), _endpoint("GET", "/api/orders/{id}")]
    assert match_endpoint("GET", "/api/ping", endpoints) == ("EP:GET /api/ping", "0.9")
    assert match_endpoint("GET", "/api/ping", endpoints, rooted=True) == ("EP:GET /api/ping", "0.6")
    assert match_endpoint("GET", "/ctx/api/orders/4", endpoints, rooted=True) == ("EP:GET /api/orders/{id}", "0.6")
    assert match_endpoint("GET", "/gone", endpoints, rooted=True) is None


def test_screens_json_says_the_page_that_a_link_with_an_expression_reaches():
    files = _list_files()
    result = build_layer(files, [])
    (screen,) = [s for s in screens_document(files, result)["screens"] if s["path"] == "fe/app/list.jsp"]
    reached = [(link["line"], link["kind"], link["screen"]) for link in screen["links"]]
    assert reached == [
        (1, "href", _sc("fe/app/ordini.jsp")),
        (2, "href", _sc("fe/app/shared/foot.jsp")),
        (3, "action", _sc("fe/app/menu.jsp")),
        (4, "redirect", _sc("fe/app/detail.jsp")),
        (5, "href", None),
        (6, "href", None),
        (7, "action", None),
        (8, "href", None),
        (9, "href", _sc("fe/app/list.jsp")),  # the page itself, as for any link to itself
        (10, "href", None),
        (11, "href", _sc("fe/app/shared/head.jsp")),
        (12, "href", None),
        (13, "href", _sc("fe/app/ordini.jsp")),
        (14, "href", None),
        (15, "forward", _sc("fe/app/menu.jsp")),
    ]
    # every NAVIGATES edge of the layer is a link of the file with that screen
    reached_screens = {screen for _line, _kind, screen in reached if screen is not None} - {_sc("fe/app/list.jsp")}
    assert {edge.dst for edge in result.edges if edge.rel == "NAVIGATES"} == reached_screens
