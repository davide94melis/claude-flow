"""Final review of part 1 (plan 04b) - a perimeter of several repos, and what the engine assumes of the inventory.

``frontend-extract`` reads the WHOLE perimeter (invariant 7). The demo has one repo, and the other tests give
``frontend_files`` one repo at a time or replace ``_read_perimeter``: nothing else shows that the loop over the repos
keeps every repo. Here ``extract`` runs on the backend project of the tests with two fake repos (files in memory, the
same fakes as ``test_asis_fe_outputs.py``): a repo that is dropped, or one that overwrites the other, fails these tests.
"""
from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET

import pytest

from sdlc_asis import fe_outputs
from sdlc_asis.fe_graph import FRONTEND_ONLY_EXTENSIONS
from sdlc_asis.inventory import language_of

SCRIPT_A = (
    "var MAX_A = 10;\n"
    "function f(form) {\n"
    "  if (form.qa.value > MAX_A) { return false; }\n"
    "  return true;\n"
    "}\n"
)
SCRIPT_B = SCRIPT_A.replace("MAX_A", "MAX_B").replace("qa", "qb").replace("10", "20")
MENU = (
    "<html><head><title>Menu {name}</title>\n"  # 1
    '<script src="js/app.js"></script></head><body>\n'  # 2
    '<a href="ordini.jsp">orders</a>\n'  # 3
    "{extra}"
    '<form name="f{name}" action="ordini.jsp" onsubmit="return f(this)">\n'
    '<input name="q{name}" maxlength="5"></form>\n'
    "</body></html>\n"
)
REPOS: dict[str, dict[str, str | None]] = {
    "web-a": {
        "web/menu.jsp": MENU.format(name="a", extra='<a href="report.jsp">a page that only web-b has</a>\n'),
        "web/ordini.jsp": '<a href="menu.jsp">menu</a>\n',
        "web/js/app.js": SCRIPT_A,
        "web/old.jsp": None,  # not UTF-8 text
    },
    "web-b": {
        "web/menu.jsp": MENU.format(name="b", extra=""),
        "web/ordini.jsp": '<a href="menu.jsp">menu</a>\n',
        "web/report.jsp": "<b>report</b>\n",
        "web/js/app.js": SCRIPT_B,
        "web/panel.vue": "<template></template>\n",
    },
}


class _Target:
    """What ``scan._targets`` gives: the id of a repo that is granted and pinned."""

    def __init__(self, id: str) -> None:
        self.id = id


class _Snapshot:
    def __init__(self, texts: dict[str, str | None]) -> None:
        self.texts = texts

    def read_text(self, path: str) -> str | None:
        return self.texts[path]

    def rows(self, repo: str) -> list[dict]:
        return [
            {
                "repo": repo, "path": path, "language": language_of(path),
                "content": "non-utf8" if text is None else "text",
            }
            for path, text in sorted(self.texts.items())
        ]


@pytest.fixture
def two_repos(make_backend_project, monkeypatch):
    monkeypatch.setattr(fe_outputs, "_targets", lambda _root: ([_Target(repo) for repo in REPOS], []))
    monkeypatch.setattr(fe_outputs, "_open", lambda _stack, _root, _cfg, target: _Snapshot(REPOS[target.id]))
    monkeypatch.setattr(fe_outputs, "inventory_rows", lambda snapshot, repo, _routes: snapshot.rows(repo))
    return make_backend_project


def _json(root, rel: str):
    return json.loads((root / rel).read_bytes())


def test_extract_reads_every_repo_of_the_perimeter_and_keeps_them_apart(two_repos):
    root = two_repos
    run = fe_outputs.extract(root)
    assert run.summary == (
        "frontend: 6 screens, 2 functions; 4 NAVIGATES, 0 CONSUMES; "
        "frontier 3 (1 unresolved calls, 1 partial parse, 1 inventory only)"
    )
    screens = _json(root, fe_outputs.SCREENS_PATH)["screens"]
    assert [screen["id"] for screen in screens] == [
        "SC:@web-a/web/menu.jsp", "SC:@web-a/web/old.jsp", "SC:@web-a/web/ordini.jsp",
        "SC:@web-b/web/menu.jsp", "SC:@web-b/web/ordini.jsp", "SC:@web-b/web/report.jsp",
    ]
    assert [(screen["repo"], screen["path"], screen["title"]) for screen in screens][:1] == [
        ("web-a", "web/menu.jsp", "Menu a"),
    ]
    assert {screen["id"]: screen["title"] for screen in screens}["SC:@web-b/web/menu.jsp"] == "Menu b"
    assert {screen["id"]: screen["read_error"] for screen in screens}["SC:@web-a/web/old.jsp"] == "not-utf8"
    # the links of a page stay in its repo: a page of web-a that is only in web-b is not a page of web-a
    reached = {screen["id"]: [(link["target"], link["screen"]) for link in screen["links"]] for screen in screens}
    assert reached["SC:@web-a/web/menu.jsp"] == [
        ("ordini.jsp", "SC:@web-a/web/ordini.jsp"), ("report.jsp", None), ("ordini.jsp", "SC:@web-a/web/ordini.jsp"),
    ]
    assert reached["SC:@web-b/web/menu.jsp"] == [
        ("ordini.jsp", "SC:@web-b/web/ordini.jsp"), ("ordini.jsp", "SC:@web-b/web/ordini.jsp"),
    ]
    # the scripts too: both repos have web/js/app.js, and each page includes the one of its own repo
    assert {screen["id"]: screen["scripts"] for screen in screens}["SC:@web-a/web/menu.jsp"] == ["@web-a/web/js/app.js"]
    assert {screen["id"]: screen["scripts"] for screen in screens}["SC:@web-b/web/menu.jsp"] == ["@web-b/web/js/app.js"]
    navigation = _json(root, fe_outputs.NAVIGATION_PATH)
    assert [(edge["src"], edge["dst"]) for edge in navigation["edges"]] == [
        ("SC:@web-a/web/menu.jsp", "SC:@web-a/web/ordini.jsp"),
        ("SC:@web-a/web/ordini.jsp", "SC:@web-a/web/menu.jsp"),
        ("SC:@web-b/web/menu.jsp", "SC:@web-b/web/ordini.jsp"),
        ("SC:@web-b/web/ordini.jsp", "SC:@web-b/web/menu.jsp"),
    ]
    graphml = ET.fromstring((root / fe_outputs.GRAPHML_PATH).read_bytes())
    assert len(graphml.findall(".//{*}node")) == 6 and len(graphml.findall(".//{*}edge")) == 4
    # the frontier: one row per cause, each on the file of its own repo
    frontier = (root / fe_outputs.FRONTIER_PATH).read_text(encoding="utf-8").splitlines()[1:]
    assert frontier == [
        "F:@web-a/web/menu.jsp,unresolved-call,@web-a/web/menu.jsp#L4",
        "F:@web-a/web/old.jsp,partial-parse,@web-a/web/old.jsp#L1",
        "F:@web-b/web/panel.vue,language-inventory-only:vue,@web-b/web/panel.vue#L1",
    ]
    # fields.csv and validation-rules.json: the rows of both repos
    with (root / fe_outputs.FIELDS_PATH).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [(row["screen"], row["form"], row["field"], row["maxlength"]) for row in rows] == [
        ("SC:@web-a/web/menu.jsp", "fa", "qa", "5"), ("SC:@web-b/web/menu.jsp", "fb", "qb", "5"),
    ]
    forms = _json(root, fe_outputs.VALIDATION_PATH)["forms"]
    assert [(form["screen"], form["form"], form["handler"]["id"]) for form in forms] == [
        ("SC:@web-a/web/menu.jsp", "fa", "M:@web-a/web/js/app.js#f/1"),
        ("SC:@web-b/web/menu.jsp", "fb", "M:@web-b/web/js/app.js#f/1"),
    ]
    assert [form["handler"]["constants"] for form in forms] == [
        [{"line": 1, "name": "MAX_A", "path": "@web-a/web/js/app.js", "value": 10}],
        [{"line": 1, "name": "MAX_B", "path": "@web-b/web/js/app.js", "value": 20}],
    ]
    # the report is the sum of the repos
    report = _json(root, fe_outputs.REPORT_PATH)
    assert (report["screens"], report["functions"], report["navigates"], report["unresolved_calls"]) == (6, 2, 4, 1)
    assert report["files"] == {"javascript": 2, "jsp": 5}
    assert report["partial_parse"] == {"not-utf8": 1} and report["language_inventory_only"] == {"vue": 1}
    # the merged graph holds the nodes of both repos
    nodes = {row["id"] for row in csv.DictReader((root / "as-is/graph/nodes.csv").open(encoding="utf-8", newline=""))}
    assert {"SC:@web-a/web/menu.jsp", "SC:@web-b/web/menu.jsp", "M:@web-a/web/js/app.js#f/1",
            "M:@web-b/web/js/app.js#f/1"} <= nodes


def test_the_frontend_only_extensions_have_no_language_in_the_inventory():
    # `frontend_files` takes a file whose language is jsp, html, javascript or typescript, or whose language is None
    # and whose extension is one of these: a language that lane A gave to one of them would make the file vanish
    assert sorted(FRONTEND_ONLY_EXTENSIONS) == [
        ".aspx", ".cjs", ".ejs", ".ftl", ".htm", ".jspf", ".jspx", ".jsx", ".mjs", ".php", ".tag", ".tagx", ".tsx",
        ".vm", ".vue", ".xhtml",
    ]
    for extension in sorted(FRONTEND_ONLY_EXTENSIONS):
        assert language_of("page" + extension) is None, extension
        assert language_of("PAGE" + extension.upper()) is None, extension
    assert language_of("page.ts") == "typescript"
    assert [language_of(f"page{extension}") for extension in (".jsp", ".html", ".js")] == ["jsp", "html", "javascript"]
