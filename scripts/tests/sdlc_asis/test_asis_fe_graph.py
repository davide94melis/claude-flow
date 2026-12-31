"""Task 4 (plan 04b) - nodes, edges and frontier of the frontend layer (``sdlc_asis.fe_graph``).

The module is pure: it receives ``FrontendFile`` values that are already read (and, for the tests, built with
``read_frontend_file`` from texts in memory) and the ``EP:`` nodes of the backend layer, and it returns a
``LayerResult``. Nothing here touches a repo. The last tests read the files of the demo, in read-only mode, and
fix the numbers of the plan (DP04b-3..6, Review Focus 1).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from sdlc_asis.fe_graph import (
    FRONTEND_ONLY_EXTENSIONS,
    STATIC_EXTENSIONS,
    FrontendFile,
    LayerResult,
    build_layer,
    function_id,
    match_endpoint,
    read_frontend_file,
    resolve_target,
    screen_id,
    scripts_of,
)
from sdlc_asis.graph import Node, dangling_targets, read_layer, write_layer
from sdlc_asis.inventory import _lines_of_code

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"
WEBAPP = DEMO / "code" / "fe" / "webapp"
GOLDEN_PHASE1 = DEMO / "expected" / "golden" / "phase1"
REPO = "r"
LANGUAGES = {".jsp": "jsp", ".html": "html", ".js": "javascript", ".ts": "typescript"}


def _lines(*lines: str) -> str:
    return "".join(line + "\n" for line in lines)


def _read(path: str, text: str | None, repo: str = REPO, language: str | None = None) -> FrontendFile:
    if language is None:
        language = LANGUAGES.get(Path(path).suffix)
    return read_frontend_file(repo, path, language, text)


def _endpoint(verb: str, path: str, repo: str = "be") -> Node:
    return Node(f"EP:{verb} {path}", "endpoint", f"{verb} {path}", repo, "Api.java", 10)


def _edges(result: LayerResult, rel: str) -> list[tuple[str, str, str, str]]:
    return [(e.src, e.dst, e.confidence, e.evidence) for e in result.edges if e.rel == rel]


def _node(result: LayerResult, id_: str) -> Node:
    found = [node for node in result.nodes if node.id == id_]
    assert len(found) == 1, (id_, [node.id for node in result.nodes])
    return found[0]


def _sc(path: str, repo: str = REPO) -> str:
    return screen_id(repo, path)


def _fn(path: str, name: str, arity: int, repo: str = REPO) -> str:
    return function_id(repo, path, name, arity)


def _f(path: str, repo: str = REPO) -> str:
    return f"F:@{repo}/{path}"


def _unresolved(node: str, path: str, *lines: int) -> list[tuple[str, str, str]]:
    return [(node, "unresolved-call", f"@{REPO}/{path}#L{line}") for line in lines]


# -- nodes ---------------------------------------------------------------------------------------------------------


def test_screens_and_functions_become_nodes_with_repo_path_and_loc():
    page = _lines(
        "<html><body>",  # 1
        '<a href="b.jsp">b</a>',  # 2
        "",  # 3
        "<script>",  # 4
        "function a(x) { return x; }",  # 5
        "var f = function (p, q) {",  # 6
        "  return p;",  # 7
        "};",  # 8
        "</script>",  # 9
        "<script>",  # 10
        "function a(y) { return 2; }",  # 11: the same id as the first a, so it is dropped
        "function b() { }",  # 12
        "</script>",  # 13
        "</body></html>",  # 14
    )
    script = _lines("// helpers", "", "function go(a, b) {", "  return a + b;", "}", "", "var tail = function () { };")
    result = build_layer(
        [_read("fe/p/x.jsp", page), _read("fe/p/b.jsp", "<b>b</b>\n"), _read("fe/p/js/app.js", script)], []
    )
    assert isinstance(result, LayerResult)
    # one screen per page: kind, name = the file name, repo, path, line 1, loc as the inventory counts it
    assert _node(result, _sc("fe/p/x.jsp")) == Node(_sc("fe/p/x.jsp"), "screen", "x.jsp", REPO, "fe/p/x.jsp", 1, 13)
    assert _node(result, _sc("fe/p/x.jsp")).loc == _lines_of_code(page)
    assert _node(result, _sc("fe/p/b.jsp")) == Node(_sc("fe/p/b.jsp"), "screen", "b.jsp", REPO, "fe/p/b.jsp", 1, 1)
    # a function of an inline script: the path is the page; the duplicate of the second block is dropped
    assert _node(result, _fn("fe/p/x.jsp", "a", 1)) == Node(
        _fn("fe/p/x.jsp", "a", 1), "method", "a", REPO, "fe/p/x.jsp", 5, 1
    )
    assert _node(result, _fn("fe/p/x.jsp", "f", 2)) == Node(
        _fn("fe/p/x.jsp", "f", 2), "method", "f", REPO, "fe/p/x.jsp", 6, 3
    )
    assert _node(result, _fn("fe/p/x.jsp", "b", 0)).line == 12
    # a function of a .js file: loc = end_line - line + 1
    assert _node(result, _fn("fe/p/js/app.js", "go", 2)) == Node(
        _fn("fe/p/js/app.js", "go", 2), "method", "go", REPO, "fe/p/js/app.js", 3, 3
    )
    assert _node(result, _fn("fe/p/js/app.js", "tail", 0)).loc == 1
    assert sorted(node.kind for node in result.nodes) == ["method"] * 5 + ["screen"] * 2
    # a .js file is not a screen, and the layer writes neither F: nodes (phase 1) nor EP: nodes (backend)
    assert all(node.id.startswith(("SC:@", "M:@")) for node in result.nodes)
    assert len({node.id for node in result.nodes}) == len(result.nodes)
    assert result.counts["screens"] == 2
    assert result.counts["functions"] == 5
    assert result.counts["files"] == {"javascript": 1, "jsp": 2}


def test_duplicate_function_ids_keep_the_first_block_and_keep_its_calls():
    page = _lines(
        "<script>",  # 1
        "function load() { fetch('/api/a'); }",  # 2
        "</script>",  # 3
        "<script>",  # 4
        "function load() { fetch('/api/a'); fetch('/api/missing'); }",  # 5: dropped, its calls stay
        "</script>",  # 6
    )
    result = build_layer([_read("p.jsp", page)], [_endpoint("GET", "/api/a")])
    assert [node.id for node in result.nodes if node.kind == "method"] == [_fn("p.jsp", "load", 0)]
    assert _node(result, _fn("p.jsp", "load", 0)).line == 2
    assert _edges(result, "CONSUMES") == [(_fn("p.jsp", "load", 0), "EP:GET /api/a", "0.9", "@r/p.jsp#L2")]
    assert result.frontier == [(_fn("p.jsp", "load", 0), "unresolved-call", "@r/p.jsp#L5")]


# -- targets and NAVIGATES -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target, expected",
    [
        ("menu.jsp", "fe/webapp/menu.jsp"),
        ("./menu.jsp?x=1#a", "fe/webapp/menu.jsp"),
        ("sub/../menu.jsp", "fe/webapp/menu.jsp"),
        ("../x/y.jsp", "fe/x/y.jsp"),
        ("../../../x.jsp", "../x.jsp"),  # leaves the repo: no page of the graph can have it
        ("ordine-dettaglio.jsp?id=*", "fe/webapp/ordine-dettaglio.jsp"),  # an expression in the query is fine
        ("?id=3", "fe/webapp/ordini.jsp"),  # the page itself
        ("", "fe/webapp/ordini.jsp"),  # the page itself
        ("/ctx/ordini.jsp", "/ctx/ordini.jsp"),  # the web root is not the root of the repo: kept absolute
        ("#top", None),
        ("#", None),
        ("javascript:void(0)", None),
        ("mailto:a@b.it", None),
        ("https://host/x.jsp", None),
        ("//cdn/x.jsp", None),
        ("style.css", None),
        ("img/Logo.PNG?v=2", None),
        ("manual.pdf#p2", None),
        ("*/x.jsp", None),  # an expression in the path
        ("*", None),
        ("a/*.jsp?x=1", None),
    ],
)
def test_resolve_target(target, expected):
    assert resolve_target("fe/webapp/ordini.jsp", target) == expected


def test_links_resolve_relative_to_the_page():
    listing = _lines(
        '<a href="detail.jsp">1</a>',  # 1
        '<a href="./detail.jsp?id=3#top">2</a>',  # 2: the same pair, the first one stays
        '<a href="../menu.jsp">3</a>',  # 3
        '<form action="../shared/foot.jsp" method="post"></form>',  # 4
    )
    result = build_layer(
        [
            _read("fe/app/orders/list.jsp", listing),
            _read("fe/app/orders/detail.jsp", "<b>d</b>"),
            _read("fe/app/menu.jsp", "<b>m</b>"),
            _read("fe/app/shared/foot.jsp", "<b>f</b>"),
            # the same path in another repo is another page
            _read("fe/app/orders/detail.jsp", "<b>d</b>", repo="q"),
            _read("fe/app/menu.jsp", "<b>m</b>", repo="q"),
        ],
        [],
    )
    source = _sc("fe/app/orders/list.jsp")
    assert _edges(result, "NAVIGATES") == [
        (source, _sc("fe/app/menu.jsp"), "1.0", "@r/fe/app/orders/list.jsp#L3"),
        (source, _sc("fe/app/orders/detail.jsp"), "1.0", "@r/fe/app/orders/list.jsp#L1"),
        (source, _sc("fe/app/shared/foot.jsp"), "1.0", "@r/fe/app/orders/list.jsp#L4"),
    ]
    assert result.frontier == []
    assert result.counts["navigates"] == 3
    assert result.counts["self_links"] == 0
    assert result.links[2][2] == "action"  # the kind of the first occurrence, for navigation.json


def test_external_and_static_targets_are_counted_not_edges():
    external = ("#", "#section", "javascript:void(0)", "mailto:a@b.it", "tel:+39000", "https://example.org/x")
    external += ("//cdn.example.org/x.jsp", "style.css", "img/logo.png", "manual.pdf")
    page = _lines(*[f'<a href="{target}">x</a>' for target in external], '<a href="other.jsp">real</a>')
    result = build_layer([_read("p.jsp", page), _read("other.jsp", "<b/>")], [_endpoint("GET", "/x")])
    assert [(src, dst) for src, dst, _, _ in _edges(result, "NAVIGATES")] == [(_sc("p.jsp"), _sc("other.jsp"))]
    assert result.counts["external_links"] == 10
    assert (result.counts["navigates"], result.counts["consumes"]) == (1, 0)
    assert result.frontier == []  # nothing here is unresolved code: no frontier row for a mailto


def test_self_link_gives_no_edge_and_is_counted():
    page = _lines(
        '<form action="p.jsp" method="post"></form>',  # 1
        '<a href="p.jsp?id=7">self</a>',  # 2: a ?id= link to the same page
        '<a href="?id=8">self</a>',  # 3
        '<form action=""></form>',  # 4: reloads the page
        '<a href="./p.jsp#x">self</a>',  # 5
        '<% response.sendRedirect("p.jsp"); %>',  # 6
        '<a href="q.jsp">q</a>',  # 7
    )
    result = build_layer([_read("p.jsp", page), _read("q.jsp", "q")], [])
    assert result.counts["self_links"] == 6  # occurrences, not pairs
    assert _edges(result, "NAVIGATES") == [(_sc("p.jsp"), _sc("q.jsp"), "1.0", "@r/p.jsp#L7")]
    assert result.links == [(_sc("p.jsp"), _sc("q.jsp"), "href", 7)]
    assert all(edge.src != edge.dst for edge in result.edges)
    assert result.frontier == []  # a self link is not unresolved code


def test_link_with_an_expression_in_the_path_goes_to_the_frontier():
    page = _lines(
        '<a href="<%= base %>/x.jsp">x</a>',  # 1: an expression in the path
        '<a href="detail.jsp?id=<%= id %>">d</a>',  # 2: an expression in the query only: an edge
        '<form action="<%= act %>"></form>',  # 3: the whole target
        "<% response.sendRedirect(url); %>",  # 4: a redirect that is not a literal
        '<a href="<%= a %>.jsp?x=1">y</a>',  # 5
    )
    result = build_layer([_read("p.jsp", page), _read("detail.jsp", "d")], [_endpoint("GET", "/x")])
    assert _edges(result, "NAVIGATES") == [(_sc("p.jsp"), _sc("detail.jsp"), "1.0", "@r/p.jsp#L2")]
    assert result.frontier == _unresolved(_f("p.jsp"), "p.jsp", 1, 3, 4, 5)
    assert result.counts["unresolved_calls"] == 4


def test_an_absolute_or_unknown_target_goes_to_the_frontier_unless_it_is_an_endpoint():
    page = _lines(
        '<a href="/ctx/ordini.jsp">a</a>',  # 1: a web-root path, no endpoint
        '<a href="gone.jsp">b</a>',  # 2: not a page of the graph
        '<a href="../../../outside.jsp">c</a>',  # 3: leaves the repo
        '<a href="/api/orders/9">d</a>',  # 4: an endpoint of the backend
        '<form action="gone.do" method="post"></form>',  # 5: no page, no endpoint
        '<a href="q.jsp">q</a>',  # 6: a page wins over an endpoint with the same path
    )
    endpoints = [_endpoint("GET", "/api/orders/{id}"), _endpoint("GET", "/q.jsp")]
    result = build_layer([_read("p.jsp", page), _read("q.jsp", "q")], endpoints)
    assert _edges(result, "NAVIGATES") == [(_sc("p.jsp"), _sc("q.jsp"), "1.0", "@r/p.jsp#L6")]
    assert _edges(result, "CONSUMES") == [(_sc("p.jsp"), "EP:GET /api/orders/{id}", "0.9", "@r/p.jsp#L4")]
    assert result.frontier == _unresolved(_f("p.jsp"), "p.jsp", 1, 2, 3, 5)


def test_a_static_target_is_tried_against_the_endpoints_before_it_is_external():
    assert STATIC_EXTENSIONS == frozenset({".css", ".png", ".jpg", ".gif", ".svg", ".ico", ".pdf"})
    page = _lines(
        '<a href="export/report.pdf">1</a>',  # an endpoint is mapped there
        '<a href="/captcha.png">2</a>',
        '<a href="manual.pdf">3</a>',  # no endpoint: a static resource, external
        '<a href="docs/<%= f %>.pdf">4</a>',  # an expression in the name: external, never tried (/docs/{f} is there)
    )
    paths = ["/export/report.pdf", "/captcha.png", "/docs/{f}"]
    result = build_layer([_read("p.jsp", page)], [_endpoint("GET", path) for path in paths])
    assert _edges(result, "CONSUMES") == [
        (_sc("p.jsp"), "EP:GET /captcha.png", "0.9", "@r/p.jsp#L2"),
        (_sc("p.jsp"), "EP:GET /export/report.pdf", "0.9", "@r/p.jsp#L1"),
    ]
    assert result.counts["external_links"] == 2 and result.frontier == []


def test_a_context_root_is_taken_off_only_when_a_path_remains():
    for verb in ("GET", "ANY"):
        root = [_endpoint(verb, "/")]
        assert match_endpoint("GET", "/", root) == (f"EP:{verb} /", "0.9")  # only the url `/` reaches `/`
        for url in ("/x", "/app/", "x", "gone.jsp", "/app//"):
            assert match_endpoint("GET", url, root) is None
    page = _lines('<a href="gone.jsp">1</a>', '<a href="/help">2</a>')
    script = _lines("function f() {", "  fetch('/nope');", "  $.post('/x');", "  fetch('/');", "}")
    result = build_layer(
        [_read("p.jsp", page), _read("a.js", script)], [_endpoint("GET", "/"), _endpoint("ANY", "/")]
    )
    assert _edges(result, "CONSUMES") == [(_fn("a.js", "f", 0), "EP:GET /", "0.9", "@r/a.js#L4")]
    assert result.frontier == _unresolved(_f("p.jsp"), "p.jsp", 1, 2) + _unresolved(_fn("a.js", "f", 0), "a.js", 2, 3)


def test_one_edge_per_pair_with_the_first_evidence():
    page = _lines(
        "<html>",  # 1
        '<% if (x) { response.sendRedirect("b.jsp"); return; } %>',  # 2: first for b, kind redirect
        '<a href="b.jsp">b</a> <a href="c.jsp">c</a>',  # 3: first for c
        '<a href="c.jsp?x=1">c</a> <a href="b.jsp">b again</a>',  # 4
        '<a href="d.jsp">d</a><form action="d.jsp"></form>',  # 5: same line: the first by position is the href
    )
    result = build_layer(
        [_read("a.jsp", page), _read("b.jsp", "b"), _read("c.jsp", "c"), _read("d.jsp", "d")], []
    )
    source = _sc("a.jsp")
    assert _edges(result, "NAVIGATES") == [
        (source, _sc("b.jsp"), "1.0", "@r/a.jsp#L2"),
        (source, _sc("c.jsp"), "1.0", "@r/a.jsp#L3"),
        (source, _sc("d.jsp"), "1.0", "@r/a.jsp#L5"),
    ]
    assert result.links == [
        (source, _sc("b.jsp"), "redirect", 2),
        (source, _sc("c.jsp"), "href", 3),
        (source, _sc("d.jsp"), "href", 5),
    ]
    assert result.counts["navigates"] == 3


def test_commented_link_gives_no_edge_in_an_html_page_and_a_forward_is_a_navigation():
    page = _lines('<!-- <a href="b.html">b</a> -->', '<a href="c.html">c</a>', '<jsp:forward page="d.html"/>')
    result = build_layer([_read("a.html", page)] + [_read(f"{x}.html", x) for x in "bcd"], [])
    assert result.links == [(_sc("a.html"), _sc("c.html"), "href", 2), (_sc("a.html"), _sc("d.html"), "forward", 3)]


# -- match_endpoint and CONSUMES -----------------------------------------------------------------------------------

ENDPOINTS = [
    _endpoint("GET", "/api/orders"),
    _endpoint("POST", "/api/orders"),
    _endpoint("GET", "/api/orders/{id}"),
    _endpoint("GET", "/api/orders/new"),
    _endpoint("ANY", "/api/ping"),
    _endpoint("GET", "/api/ping"),
    _endpoint("GET", "/legacy/*"),
    _endpoint("GET", "/api/files/{name}/info"),
    _endpoint("ANY", "/api/any/{what}"),
    Node("TBL:ORDINI", "table", "ORDINI"),  # not an endpoint: ignored
]


@pytest.mark.parametrize(
    "method, url, expected",
    [
        ("GET", "/api/orders", ("EP:GET /api/orders", "0.9")),
        ("POST", "/api/orders", ("EP:POST /api/orders", "0.9")),
        ("GET", "/api/orders/42", ("EP:GET /api/orders/{id}", "0.9")),  # {id} matches any segment
        ("GET", "/api/orders/new", ("EP:GET /api/orders/new", "0.9")),  # the exact segment beats {id}
        ("GET", "/api/orders?x=1#frag", ("EP:GET /api/orders", "0.9")),  # no query, no fragment
        ("GET", "https://host:8080/api/orders?x=1", ("EP:GET /api/orders", "0.9")),  # no scheme, no host
        ("GET", "/api/orders/", ("EP:GET /api/orders", "0.9")),  # a trailing slash is not a segment
        ("GET", "/api//orders?next=http://x/y", ("EP:GET /api/orders", "0.9")),  # only a leading // is a host
        ("GET", "/shop/api/orders", ("EP:GET /api/orders", "0.6")),  # context root taken off
        ("GET", "shop/api/orders/7", ("EP:GET /api/orders/{id}", "0.6")),
        ("PUT", "/api/orders", None),  # the method must match
        ("DELETE", "/api/ping", ("EP:ANY /api/ping", "0.9")),  # ANY matches every method
        ("GET", "/api/ping", ("EP:GET /api/ping", "0.9")),  # the exact verb beats ANY
        ("*", "/api/ping", ("EP:ANY /api/ping", "0.9")),  # a dynamic method matches only ANY
        (None, "/api/ping", ("EP:ANY /api/ping", "0.9")),
        (None, "/api/orders", None),
        ("GET", "/legacy/x", None),  # a backend path with * never matches...
        ("GET", "/legacy/*", None),  # ...not even the same text
        ("GET", "/api/orders/42/extra", None),
        ("GET", "", None),
        ("GET", "?x=1", None),
        ("get", "/api/orders", ("EP:GET /api/orders", "0.9")),
    ],
)
def test_match_endpoint(method, url, expected):
    assert match_endpoint(method, url, ENDPOINTS) == expected


def test_match_endpoint_ties():
    # the exact segment beats {x} even against an exact verb, and the exact verb beats ANY and a smaller id
    exact_any = [_endpoint("GET", "/api/orders/{id}"), _endpoint("ANY", "/api/orders/new")]
    assert match_endpoint("GET", "/api/orders/new", exact_any) == ("EP:ANY /api/orders/new", "0.9")
    verb = [_endpoint("ANY", "/a/b"), _endpoint("GET", "/a/b")]
    assert match_endpoint("GET", "/a/b", verb) == ("EP:GET /a/b", "0.9")
    assert match_endpoint("GET", "/a/b", verb[::-1]) == ("EP:GET /a/b", "0.9")
    # same number of variables, same verb: the smaller id
    ids = [_endpoint("GET", "/api/{kind}/list"), _endpoint("GET", "/api/orders/{x}")]
    assert match_endpoint("GET", "/api/orders/list", ids) == ("EP:GET /api/orders/{x}", "0.9")
    assert match_endpoint("GET", "/api/orders/list", ids[::-1]) == ("EP:GET /api/orders/{x}", "0.9")
    # a direct match beats a match that needs the context root off, whatever the ids
    direct = [_endpoint("GET", "/orders"), _endpoint("GET", "/ctx/orders")]
    assert match_endpoint("GET", "/ctx/orders", direct) == ("EP:GET /ctx/orders", "0.9")
    assert match_endpoint("GET", "/ctx/orders", []) is None


def test_client_call_matches_a_backend_endpoint():
    script = _lines(
        "function load(id) {",  # 1
        "    fetch('/api/orders/' + id);",  # 2: not a literal
        "    fetch('/api/orders');",  # 3
        "}",  # 4
        "function save(o) {",  # 5
        "    var xhr = new XMLHttpRequest();",  # 6
        "    xhr.open('POST', '/shop/api/orders');",  # 7: context root off: 0.6
        "}",  # 8
        "function ping() {",  # 9
        "    $.get('/api/ping');",  # 10
        "}",  # 11
    )
    page = _lines(
        '<form action="/api/orders" method="post"></form>',  # 1
        '<a href="/api/orders/5">o</a>',  # 2
    )
    result = build_layer([_read("js/app.js", script), _read("p.jsp", page)], ENDPOINTS)
    assert _edges(result, "CONSUMES") == [
        (_fn("js/app.js", "load", 1), "EP:GET /api/orders", "0.9", "@r/js/app.js#L3"),
        (_fn("js/app.js", "ping", 0), "EP:GET /api/ping", "0.9", "@r/js/app.js#L10"),
        (_fn("js/app.js", "save", 1), "EP:POST /api/orders", "0.6", "@r/js/app.js#L7"),
        (_sc("p.jsp"), "EP:GET /api/orders/{id}", "0.9", "@r/p.jsp#L2"),
        (_sc("p.jsp"), "EP:POST /api/orders", "0.9", "@r/p.jsp#L1"),
    ]
    assert result.counts["consumes"] == 5
    # the call with a computed url is unresolved: a row of the frontier on the function
    assert result.frontier == [(_fn("js/app.js", "load", 1), "unresolved-call", "@r/js/app.js#L2")]
    # the layer holds no endpoint node: it points at the ones of the backend layer
    assert all(node.kind != "endpoint" for node in result.nodes)


def test_one_consumes_row_per_pair_with_the_strongest_confidence_then_the_lowest_line():
    page = _lines(
        '<a href="/shop/api/orders/1">1</a>',  # 1: 0.6
        '<a href="/api/orders/2">2</a>',  # 2: 0.9
        '<a href="/api/orders/3">3</a>',  # 3: 0.9, later
    )
    script = _lines("function f() {", "  fetch('/shop/api/orders/9');", "  fetch('/api/orders/8');", "}")
    result = build_layer(
        [_read("p.jsp", page), _read("a.js", script)], [_endpoint("GET", "/api/orders/{id}")]
    )
    assert _edges(result, "CONSUMES") == [
        (_fn("a.js", "f", 0), "EP:GET /api/orders/{id}", "0.9", "@r/a.js#L3"),
        (_sc("p.jsp"), "EP:GET /api/orders/{id}", "0.9", "@r/p.jsp#L2"),
    ]
    assert result.counts["edges"] == 2


def test_unmatched_client_call_goes_to_the_frontier():
    script = _lines(
        "function a() {",  # 1
        "    fetch('/api/unknown');",  # 2: no endpoint
        "    fetch(base + '/x');",  # 3: not a literal
        "    $.post('/api/orders');",  # 4: the verb is POST, not GET
        "}",  # 5
        "fetch('/api/also-unknown');",  # 6: top level: the caller is the file
        "var req = new XMLHttpRequest(); req.open(verb, url);",  # 7: nothing literal
    )
    page = _lines(
        "<script>",  # 1
        "function b() { fetch('/nope'); }",  # 2
        "fetch('/inline/nope');",  # 3: top level of a page: the caller is the page
        "</script>",  # 4
    )
    result = build_layer(
        [_read("js/app.js", script), _read("p.jsp", page)], [_endpoint("GET", "/api/orders")]
    )
    assert result.edges == []  # never a pending edge
    assert result.frontier == (
        _unresolved(_f("js/app.js"), "js/app.js", 6, 7)
        + _unresolved(_f("p.jsp"), "p.jsp", 3)
        + _unresolved(_fn("js/app.js", "a", 0), "js/app.js", 2, 3, 4)
        + _unresolved(_fn("p.jsp", "b", 0), "p.jsp", 2)
    )
    assert result.counts["unresolved_calls"] == 7
    assert result.counts["consumes"] == 0


def test_without_a_backend_layer_every_call_goes_to_the_frontier():
    files = [_read("a.js", "function a() { fetch('/api/orders'); }"), _read("p.jsp", '<a href="/api/orders">o</a>')]
    result = build_layer(files, [])
    assert result.edges == []
    assert result.frontier == _unresolved(_f("p.jsp"), "p.jsp", 1) + _unresolved(_fn("a.js", "a", 0), "a.js", 1)


def test_a_dynamic_method_consumes_only_an_any_endpoint():
    page = _lines('<form action="/api/x" method="<%= m %>"></form>', '<form action="/api/y" method="<%= m %>"></form>')
    result = build_layer([_read("p.jsp", page)], [_endpoint("ANY", "/api/x"), _endpoint("POST", "/api/y")])
    assert _edges(result, "CONSUMES") == [(_sc("p.jsp"), "EP:ANY /api/x", "0.9", "@r/p.jsp#L1")]
    assert result.frontier == [(_f("p.jsp"), "unresolved-call", "@r/p.jsp#L2")]


def test_a_redirect_is_a_get_and_a_forward_has_no_known_method():
    page = _lines('<% response.sendRedirect("/api/r"); %>', '<jsp:forward page="/api/f"/>')
    result = build_layer(
        [_read("p.jsp", page)], [_endpoint("GET", "/api/r"), _endpoint("GET", "/api/f"), _endpoint("ANY", "/api/g")]
    )
    assert _edges(result, "CONSUMES") == [(_sc("p.jsp"), "EP:GET /api/r", "0.9", "@r/p.jsp#L1")]
    assert result.frontier == [(_f("p.jsp"), "unresolved-call", "@r/p.jsp#L2")]


# -- scripts of a page, calls at the top level ----------------------------------------------------------------------


def test_an_inline_script_is_read_as_the_text_of_a_page():
    # `var ctx = <%= x %>` has no `;`: the element is blank, and the function below is not the value of `ctx`
    page = _lines("<script>", "var ctx = <%= x %>", "function f(a) { return a; }", "</script>")
    result = build_layer([_read("p.jsp", page)], [])
    assert [node.id for node in result.nodes if node.kind == "method"] == [_fn("p.jsp", "f", 1)]


def test_scripts_of_resolves_the_includes_of_a_page():
    page = _lines(
        '<script src="js/a.js"></script>',  # relative to the page
        '<script src="./js/a.js?v=3"></script>',  # the same file: once
        '<script src="../shared/b.js#x"></script>',
        '<script src="/web/lib/c.js"></script>',  # web root: the one file whose path ends so
        '<script src="/ctx/web/lib/c.js"></script>',  # context root off
        '<script src="/lib/dup.js"></script>',  # ambiguous: two files end so, none is taken
        '<script src="https://cdn.example.org/d.js"></script>',  # external
        '<script src="<%= base %>/js/f.js"></script>',  # an expression first: read as the absolute path /js/f.js
        '<script src="${ctx}/js/f.js"></script>',  # the same file: once
        '<script src="js/<%= v %>.js"></script>',  # an expression inside: skipped
        '<script src="/lib/x.js"></script>',  # a file name alone is not enough: not the x.js of fe/vendor
        '<script src="missing.js"></script>',  # not in the files
        '<script src="js/a.css"></script>',  # in the files, but not a script: nothing to read, not taken
    )
    files = [
        _read("fe/app/p.jsp", page),
        *[_read(path, "function g() {}") for path in (
            "fe/app/js/a.js", "fe/shared/b.js", "fe/web/lib/c.js", "fe/x/lib/dup.js", "fe/y/lib/dup.js",
            "fe/app/js/f.js", "fe/vendor/x.js",
        )],
        _read("fe/app/js/a.css", "x", language="css"),
        _read("fe/app/js/a.js", "other repo", repo="q"),
    ]
    by_path = {(f.repo, f.path): f for f in files}
    found = [(f.repo, f.path) for f in scripts_of(files[0], by_path)]
    assert found == [("r", p) for p in ("fe/app/js/a.js", "fe/shared/b.js", "fe/web/lib/c.js", "fe/app/js/f.js")]
    assert scripts_of(files[1], by_path) == []  # a script includes nothing
    assert scripts_of(_read("t.jsp", None), by_path) == []  # a page that was not read includes nothing


def test_top_level_script_call_is_consumed_by_every_including_page():
    # line 2 is at the top level, line 3 is inside a function: the function is the source
    boot = _lines("var x = 1;", "fetch('/api/ping');", "function f() { fetch('/api/orders'); }")
    result = build_layer(
        [
            _read("fe/js/boot.js", boot),
            _read("fe/a.jsp", '<script src="js/boot.js"></script>'),
            _read("fe/b.jsp", '<script src="js/boot.js"></script><script src="js/boot.js"></script>'),
            _read("fe/c.jsp", "<b>no script</b>"),
            _read("fe/d.jsp", _lines("<script>", "fetch('/api/orders');", "</script>")),
            _read("lonely.js", "fetch('/api/ping');\nfetch('/api/nowhere');\n"),
        ],
        [_endpoint("GET", "/api/ping"), _endpoint("GET", "/api/orders")],
    )
    assert _edges(result, "CONSUMES") == [
        (_fn("fe/js/boot.js", "f", 0), "EP:GET /api/orders", "0.9", "@r/fe/js/boot.js#L3"),
        (_sc("fe/a.jsp"), "EP:GET /api/ping", "0.9", "@r/fe/js/boot.js#L2"),
        (_sc("fe/b.jsp"), "EP:GET /api/ping", "0.9", "@r/fe/js/boot.js#L2"),
        (_sc("fe/d.jsp"), "EP:GET /api/orders", "0.9", "@r/fe/d.jsp#L2"),
    ]
    # a top-level call of a script that no page includes has no screen to carry it: the frontier, on the file
    assert result.frontier == [
        (_f("lonely.js"), "unresolved-call", "@r/lonely.js#L1"),
        (_f("lonely.js"), "unresolved-call", "@r/lonely.js#L2"),
    ]


# -- the frontier --------------------------------------------------------------------------------------------------


def test_unreadable_languages_go_to_the_frontier():
    files = [
        _read("web/a.ts", "export const x = 1;\n", language="typescript"),
        _read("web/b.vue", "<template></template>\n", language=None),
        _read("web/c.jspf", "<%-- fragment --%>\n", language=None),
        _read("web/d.tsx", "x", language=None),
        _read("web/e.jsx", None, language=None),
        _read("web/f.mjs", "export {}", language=None),
        _read("web/g.htm", "<b/>", language=None),
        _read("web/h.xhtml", "<b/>", language=None),
    ]
    result = build_layer(files, [])
    assert result.frontier == [
        (_f("web/a.ts"), "language-inventory-only:ts", "@r/web/a.ts#L1"),
        (_f("web/b.vue"), "language-inventory-only:vue", "@r/web/b.vue#L1"),
        (_f("web/c.jspf"), "language-inventory-only:jspf", "@r/web/c.jspf#L1"),
        (_f("web/d.tsx"), "language-inventory-only:tsx", "@r/web/d.tsx#L1"),
        (_f("web/e.jsx"), "language-inventory-only:jsx", "@r/web/e.jsx#L1"),
        (_f("web/f.mjs"), "language-inventory-only:mjs", "@r/web/f.mjs#L1"),
        (_f("web/g.htm"), "language-inventory-only:htm", "@r/web/g.htm#L1"),
        (_f("web/h.xhtml"), "language-inventory-only:xhtml", "@r/web/h.xhtml#L1"),
    ]
    assert result.nodes == [] and result.edges == []
    assert result.counts["language_inventory_only"] == {
        "htm": 1, "jspf": 1, "jsx": 1, "mjs": 1, "ts": 1, "tsx": 1, "vue": 1, "xhtml": 1,
    }
    assert result.counts["files"] == {}
    assert result.counts["partial_parse"] == {}
    assert {".jsx", ".tsx", ".vue", ".mjs", ".cjs", ".jspf", ".tag", ".htm", ".xhtml"} <= FRONTEND_ONLY_EXTENSIONS


def test_views_of_other_engines_go_to_the_frontier():
    extensions = ("jspx", "tagx", "ftl", "vm", "ejs", "php", "aspx")
    assert {f".{ext}" for ext in extensions} <= FRONTEND_ONLY_EXTENSIONS
    result = build_layer([_read(f"web/v.{ext}", "<p/>", language=None) for ext in extensions], [])
    assert [row[1] for row in result.frontier] == [f"language-inventory-only:{ext}" for ext in sorted(extensions)]


def test_read_frontend_file_reads_pages_and_scripts_and_leaves_other_languages_alone():
    page = _read("p.jsp", _lines("<title>T</title>", "<script>", "function f() {}", "</script>"))
    assert page.error is None and page.page is not None and page.page.title == "T"
    assert [(f.name, f.line) for s in page.scripts for f in s.functions] == [("f", 3)]  # a line of the page
    assert _read("a.js", "function g() {}\n").page is None
    unread = _read("a.ts", "export {}", language="typescript")  # not an error: the frontier says it
    assert (unread.error, unread.page, unread.scripts, unread.text) == (None, None, (), "export {}")


def test_partial_parse_goes_to_the_frontier():
    files = [
        _read("fe/not-utf8.jsp", None),  # read_text gave None
        _read("fe/page.jsp", '<a href="unclosed'),  # PageParseError
        _read("fe/script.js", "function f( {"),  # ScriptParseError
        _read("fe/old.js", None),
        _read("fe/ok.jsp", '<a href="ok2.jsp">x</a>'),
        _read("fe/ok2.jsp", "x"),
        # the page reads, one of its scripts does not: the page keeps its links, the file is partial
        _read("fe/half.jsp", _lines('<a href="ok.jsp">ok</a>', "<script>", "var s = 'open", "</script>")),
    ]
    result = build_layer(files, [])
    assert result.frontier == [
        (_f("fe/half.jsp"), "partial-parse", "@r/fe/half.jsp#L1"),
        (_f("fe/not-utf8.jsp"), "partial-parse", "@r/fe/not-utf8.jsp#L1"),
        (_f("fe/old.js"), "partial-parse", "@r/fe/old.js#L1"),
        (_f("fe/page.jsp"), "partial-parse", "@r/fe/page.jsp#L1"),
        (_f("fe/script.js"), "partial-parse", "@r/fe/script.js#L1"),
    ]
    assert result.counts["partial_parse"] == {"not-utf8": 2, "page-parse-error": 1, "script-parse-error": 2}
    # only the files that were read whole are counted as read
    assert result.counts["files"] == {"jsp": 2}
    # a page is a screen all the same, so that the links that point at it are edges and not unresolved calls
    screens = sorted(node.id for node in result.nodes if node.kind == "screen")
    assert screens == sorted(
        _sc(p) for p in ("fe/half.jsp", "fe/not-utf8.jsp", "fe/ok.jsp", "fe/ok2.jsp", "fe/page.jsp")
    )
    assert _node(result, _sc("fe/not-utf8.jsp")).loc is None
    assert _node(result, _sc("fe/page.jsp")).loc == 1
    assert _edges(result, "NAVIGATES") == [
        (_sc("fe/half.jsp"), _sc("fe/ok.jsp"), "1.0", "@r/fe/half.jsp#L1"),
        (_sc("fe/ok.jsp"), _sc("fe/ok2.jsp"), "1.0", "@r/fe/ok.jsp#L1"),
    ]
    assert not any(node.id.endswith("script.js") for node in result.nodes)


def test_frontier_rows_are_sorted_and_unique():
    script = _lines(
        "function a() { fetch('/x'); fetch('/y'); }",  # two unresolved calls on one line: one row
        "function b() { fetch('/z'); }",
    )
    page = '<a href="/m">1</a><a href="/n">2</a>\n<a href="/o">3</a>\n'
    files = [
        _read("z.ts", "x", language="typescript"),
        _read("p.jsp", page),
        _read("a.js", script),
        _read("bad.js", "function (", language="javascript"),
        _read("a.vue", "x", language=None),
    ]
    result = build_layer(files, [])
    assert result.frontier == sorted(set(result.frontier))
    assert len(result.frontier) == len(set(result.frontier))
    assert result.frontier == [
        (_f("a.vue"), "language-inventory-only:vue", "@r/a.vue#L1"),
        (_f("bad.js"), "partial-parse", "@r/bad.js#L1"),
        (_f("p.jsp"), "unresolved-call", "@r/p.jsp#L1"),
        (_f("p.jsp"), "unresolved-call", "@r/p.jsp#L2"),
        (_f("z.ts"), "language-inventory-only:ts", "@r/z.ts#L1"),
        (_fn("a.js", "a", 0), "unresolved-call", "@r/a.js#L1"),
        (_fn("a.js", "b", 0), "unresolved-call", "@r/a.js#L2"),
    ]
    # the order of the input does not change the result
    assert build_layer(files[::-1], []) == result
    assert result.counts["unresolved_calls"] == 4


# -- the demo --------------------------------------------------------------------------------------------------------

DEMO_REPO = "of-legacy"
DEMO_PAGES = ("menu.jsp", "ordini.jsp", "ordine-dettaglio.jsp", "fatture.jsp", "clienti-admin.jsp")
DEMO_SCRIPTS = ("comune.js", "ordine.js")


def _demo_files() -> list[FrontendFile]:
    def read(path: str, language: str) -> FrontendFile:
        return read_frontend_file(DEMO_REPO, f"fe/webapp/{path}", language, (WEBAPP / path).read_text(encoding="utf-8"))

    return [read(name, "jsp") for name in DEMO_PAGES] + [read(f"js/{name}", "javascript") for name in DEMO_SCRIPTS]


def _demo_sc(name: str) -> str:
    return screen_id(DEMO_REPO, f"fe/webapp/{name}.jsp")


def test_demo_layer_nodes():
    files = _demo_files()
    assert all(f.error is None for f in files)
    result = build_layer(files, [])
    kinds: dict[str, int] = {}
    for node in result.nodes:
        kinds[node.kind] = kinds.get(node.kind, 0) + 1
    assert kinds == {"screen": 5, "method": 27}
    assert result.counts["screens"] == 5 and result.counts["functions"] == 27
    assert result.counts["files"] == {"javascript": 2, "jsp": 5}
    per_file = {
        path: sum(1 for n in result.nodes if n.kind == "method" and n.path == path)
        for path in ("fe/webapp/js/comune.js", "fe/webapp/js/ordine.js")
    }
    assert per_file == {"fe/webapp/js/comune.js": 15, "fe/webapp/js/ordine.js": 12}
    # the example of the contracts (section 1): M:@of-legacy/fe/webapp/js/ordine.js#partitaIvaOk/1, line 24
    partita = _node(result, "M:@of-legacy/fe/webapp/js/ordine.js#partitaIvaOk/1")
    assert partita == Node(partita.id, "method", "partitaIvaOk", DEMO_REPO, "fe/webapp/js/ordine.js", 24, 9)
    # the loc of a screen is the loc of the F: node of the same file in phase 1 (same count, DP04b-3)
    scan_nodes, _ = read_layer(GOLDEN_PHASE1, "scan")
    file_loc = {n.id: n.loc for n in scan_nodes}
    for name in DEMO_PAGES:
        screen = _node(result, screen_id(DEMO_REPO, f"fe/webapp/{name}"))
        assert screen.kind == "screen" and screen.name == name and screen.line == 1
        assert screen.repo == DEMO_REPO and screen.path == f"fe/webapp/{name}"
        assert screen.loc == file_loc[f"F:@{DEMO_REPO}/fe/webapp/{name}"], name


def test_demo_layer_has_the_eleven_navigation_edges():
    result = build_layer(_demo_files(), [])
    base = "@of-legacy/fe/webapp/"
    expected = [
        # (src, dst, line of the evidence, kind of the first occurrence)
        ("clienti-admin", "menu", 101, "href"),
        ("fatture", "menu", 91, "href"),
        ("fatture", "ordine-dettaglio", 101, "href"),  # a second link at L131 is not another row
        ("menu", "clienti-admin", 58, "href"),
        ("menu", "fatture", 49, "href"),
        ("menu", "ordini", 41, "href"),
        ("ordine-dettaglio", "fatture", 123, "href"),
        ("ordine-dettaglio", "menu", 78, "href"),
        ("ordine-dettaglio", "ordini", 32, "redirect"),  # the sendRedirect comes before the href of L78
        ("ordini", "menu", 106, "href"),
        ("ordini", "ordine-dettaglio", 137, "href"),
    ]
    assert len(expected) == 11
    assert _edges(result, "NAVIGATES") == [
        (_demo_sc(src), _demo_sc(dst), "1.0", f"{base}{src}.jsp#L{line}") for src, dst, line, _ in expected
    ]
    assert result.links == [(_demo_sc(src), _demo_sc(dst), kind, line) for src, dst, line, kind in expected]
    # no edge from a page to itself: the 9 self links (forms that reload the page, ?id= links) are counted
    assert all(edge.src != edge.dst for edge in result.edges)
    assert result.counts["self_links"] == 9
    assert result.counts["external_links"] == 0
    assert result.counts["navigates"] == 11
    assert result.counts["consumes"] == 0
    assert result.counts["edges"] == 11
    assert result.counts["unresolved_calls"] == 0
    assert result.counts["partial_parse"] == {}
    assert result.counts["language_inventory_only"] == {}
    # the trap path menu -> ordini -> ordine-dettaglio -> fatture, and the guarded link of the admin screen
    pairs = {(e.src, e.dst) for e in result.edges}
    for src, dst in (
        ("menu", "ordini"),
        ("ordini", "ordine-dettaglio"),
        ("ordine-dettaglio", "fatture"),
        ("menu", "fatture"),
        ("menu", "clienti-admin"),
    ):
        assert (_demo_sc(src), _demo_sc(dst)) in pairs
    # nothing unresolved on the demo: the frontier has only its header
    assert result.frontier == []


def test_demo_layer_is_valid_and_independent_of_the_order_of_the_files(tmp_path):
    files = _demo_files()
    result = build_layer(files, [])
    assert build_layer(files[::-1], []) == result
    write_layer(tmp_path, "frontend", result.nodes, result.edges)
    nodes, edges = read_layer(tmp_path, "frontend")
    assert nodes == result.nodes and edges == result.edges
    assert dangling_targets(nodes, edges) == []
    assert [n.id for n in result.nodes] == sorted(n.id for n in result.nodes)
    assert [(e.src, e.dst, e.rel) for e in result.edges] == sorted((e.src, e.dst, e.rel) for e in result.edges)


def test_demo_pages_include_their_scripts():
    files = _demo_files()
    by_path = {(f.repo, f.path): f for f in files}
    ordini = next(f for f in files if f.path.endswith("/ordini.jsp"))
    assert [f.path for f in scripts_of(ordini, by_path)] == ["fe/webapp/js/comune.js", "fe/webapp/js/ordine.js"]
    fatture = next(f for f in files if f.path.endswith("/fatture.jsp"))
    assert [f.path for f in scripts_of(fatture, by_path)] == ["fe/webapp/js/comune.js"]
    menu = next(f for f in files if f.path.endswith("/menu.jsp"))
    assert scripts_of(menu, by_path) == []
    # build_layer gives the same includes, so that the Task 5 does not resolve them again
    includes = build_layer(files, []).includes
    assert includes[(DEMO_REPO, ordini.path)] == tuple((DEMO_REPO, f"fe/webapp/js/{n}") for n in DEMO_SCRIPTS)
    assert (DEMO_REPO, menu.path) not in includes and len(includes) == 4
