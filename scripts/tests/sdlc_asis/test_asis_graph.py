"""Task 6 (plan 02) - the layered dependency graph and the phase-1 raw import graph.

``graph.py`` is pure CSV and sets, so it is tested without git (a git call costs ~0.4 s here, ruling
R29). The raw import graph is tested on ONE module-scoped repo that holds every kind of reference,
read and never written, plus an in-memory snapshot for the lexical edge cases of the type index.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from sdlc_asis.graph import (
    CONFIDENCES,
    EDGE_COLUMNS,
    EDGE_RELS,
    LAYER_ORDER,
    NODE_COLUMNS,
    NODE_KINDS,
    Edge,
    Node,
    dangling_targets,
    evidence_ref,
    file_node_id,
    merge_layers,
    read_layer,
    write_layer,
)
from sdlc_asis.importgraph import EXTRACTOR, EXTRACTOR_VERSION, raw_graph
from sdlc_asis.inventory import inventory_rows, language_of, role_of
from sdlc_asis.repos import RepoSnapshot

_PIN_DATE = "2026-11-20T12:00:00"
_GITLINK = "89abcdef0123456789abcdef0123456789abcdef"
REPO = "r"


# ---------------------------------------------------------------------------
# graph.py: no git
# ---------------------------------------------------------------------------


def test_constants_follow_the_spec():
    assert NODE_COLUMNS == ("id", "kind", "name", "repo", "path", "line", "loc")
    assert EDGE_COLUMNS == ("src", "dst", "rel", "confidence", "evidence")
    assert NODE_KINDS == (
        "file", "type", "method", "endpoint", "job", "table", "column", "screen", "interface", "rule", "capability",
    )
    assert EDGE_RELS == (
        "CONTAINS", "CALLS", "READS", "WRITES", "EXPOSES", "CONSUMES", "NAVIGATES", "IMPLEMENTS", "SCHEDULES",
        "IMPORTS",
    )
    assert CONFIDENCES == ("1.0", "0.9", "0.6", "0.5", "0.2")
    assert LAYER_ORDER == ("scan", "db", "backend", "frontend", "integrations", "capabilities")
    assert (EXTRACTOR, EXTRACTOR_VERSION) == ("import-graph", "1.0")


def test_ids_and_evidence_pointers():
    assert file_node_id("r", "src/a/A.java") == "F:@r/src/a/A.java"
    assert evidence_ref("r", "src/a/A.java", 3) == "@r/src/a/A.java#L3"


def test_layer_round_trip_is_sorted_and_lf(tmp_path):
    nodes = [
        Node("T:b.B", "type", "B", "r", "src/b/B.java", 3, 40),
        Node("F:@r/a.txt", "file", 'odd, "name"\nwith a break', "r", "a.txt"),
        Node("TBL:ORDINI", "table", "ORDINI"),
    ]
    edges = [
        Edge("T:b.B", "TBL:ORDINI", "READS", "0.6", "@r/src/b/B.java#L9"),
        Edge("F:@r/a.txt", "T:b.B", "IMPORTS", "1.0", "@r/a.txt#L2"),
        Edge("F:@r/a.txt", "T:b.B", "IMPORTS", "1.0", "@r/a.txt#L1"),
    ]

    write_layer(tmp_path, "scan", nodes, edges)

    node_bytes = (tmp_path / "graph" / "layers" / "scan.nodes.csv").read_bytes()
    edge_bytes = (tmp_path / "graph" / "layers" / "scan.edges.csv").read_bytes()
    assert node_bytes.decode("utf-8") == (
        "id,kind,name,repo,path,line,loc\n"
        'F:@r/a.txt,file,"odd, ""name""\nwith a break",r,a.txt,,\n'
        "T:b.B,type,B,r,src/b/B.java,3,40\n"
        "TBL:ORDINI,table,ORDINI,,,,\n"
    )
    assert edge_bytes.decode("utf-8") == (
        "src,dst,rel,confidence,evidence\n"
        "F:@r/a.txt,T:b.B,IMPORTS,1.0,@r/a.txt#L1\n"
        "F:@r/a.txt,T:b.B,IMPORTS,1.0,@r/a.txt#L2\n"
        "T:b.B,TBL:ORDINI,READS,0.6,@r/src/b/B.java#L9\n"
    )
    assert b"\r" not in node_bytes + edge_bytes  # LF whatever the platform
    read_nodes, read_edges = read_layer(tmp_path, "scan")
    assert read_nodes == [nodes[1], nodes[0], nodes[2]]  # by id; `line` and `loc` come back as None / int
    assert read_edges == [edges[2], edges[1], edges[0]]  # by (src, dst, rel, evidence)


def test_write_layer_does_not_depend_on_the_input_order(tmp_path):
    nodes = [Node(f"F:@r/{name}", "file", name, "r", name, None, size) for size, name in enumerate("cab")]
    edges = [Edge(f"F:@r/{a}", f"F:@r/{b}", "IMPORTS", "0.9", f"@r/{a}#L1") for a, b in ("ab", "ca", "bc")]

    write_layer(tmp_path / "one", "scan", nodes, edges)
    write_layer(tmp_path / "two", "scan", nodes[::-1] + nodes, edges[::-1])  # reversed, and every row twice

    for name in ("scan.nodes.csv", "scan.edges.csv"):
        assert (tmp_path / "one" / "graph" / "layers" / name).read_bytes() == (
            tmp_path / "two" / "graph" / "layers" / name
        ).read_bytes()


def test_layers_are_named_and_complete(tmp_path):
    with pytest.raises(ValueError, match="layer"):
        write_layer(tmp_path, "nope", [], [])
    with pytest.raises(ValueError, match="layer"):
        read_layer(tmp_path, "../scan")

    assert read_layer(tmp_path, "db") == ([], [])  # a phase that has not run yet has no layer

    write_layer(tmp_path, "db", [Node("TBL:A", "table", "A")], [])
    (tmp_path / "graph" / "layers" / "db.edges.csv").unlink()
    with pytest.raises(ValueError, match="incomplete"):  # half a layer is a failed write, not an empty layer
        read_layer(tmp_path, "db")


@pytest.mark.parametrize(
    ("node_text", "edge_text", "message"),
    [
        ("id,kind,name\n", "src,dst,rel,confidence,evidence\n", "header"),
        ("id,kind,name,repo,path,line,loc\nF:@r/a,file,a,r,a,,\n", "src,dst,rel,confidence\n", "header"),
        ("id,kind,name,repo,path,line,loc\nF:@r/a,file,a\n", "src,dst,rel,confidence,evidence\n", "fields"),
        ("id,kind,name,repo,path,line,loc\nF:@r/a,file,a,r,a,x,\n", "src,dst,rel,confidence,evidence\n", "line"),
        ("id,kind,name,repo,path,line,loc\nF:@r/a,package,a,r,a,,\n", "src,dst,rel,confidence,evidence\n", "kind"),
        ("id,kind,name,repo,path,line,loc\n", "src,dst,rel,confidence,evidence\nA,B,IMPORTS,0.8,e\n", "confidence"),
    ],
)
def test_read_layer_rejects_a_damaged_file(tmp_path, node_text, edge_text, message):
    layers = tmp_path / "graph" / "layers"
    layers.mkdir(parents=True)
    (layers / "scan.nodes.csv").write_bytes(node_text.encode("utf-8"))
    (layers / "scan.edges.csv").write_bytes(edge_text.encode("utf-8"))

    with pytest.raises(ValueError, match=message):
        read_layer(tmp_path, "scan")


def test_merge_prefers_the_most_specific_layer_and_max_confidence(tmp_path):
    x = "T:a.A"
    write_layer(
        tmp_path, "scan",
        [Node(x, "type", "scan-name", "r", "a/A.java", None, 10), Node("F:@r/y", "file", "y", "r", "y", None, 1)],
        [
            Edge(x, "F:@r/y", "IMPORTS", "0.9", "e2"),
            Edge(x, "F:@r/y", "CALLS", "0.2", "e5"),
            Edge(x, "TBL:Z", "READS", "0.5", "e1"),
        ],
    )
    write_layer(
        tmp_path, "db",
        [Node("TBL:Z", "table", "Z", "r", "db/z.sql", 7, None)],
        [Edge(x, "F:@r/y", "IMPORTS", "1.0", "a1")],
    )
    write_layer(
        tmp_path, "backend",
        [Node(x, "type", "A", "", "", 5, None)],
        [Edge(x, "F:@r/y", "IMPORTS", "1.0", "z9")],
    )
    write_layer(tmp_path, "capabilities", [Node(x, "type", "", "", "", None, None)], [])  # most specific, but empty

    counts = merge_layers(tmp_path)

    assert counts == (3, 3)
    nodes_text = (tmp_path / "graph" / "nodes.csv").read_text("utf-8")
    assert nodes_text == (
        "id,kind,name,repo,path,line,loc\n"
        "F:@r/y,file,y,r,y,,1\n"
        "T:a.A,type,A,r,a/A.java,5,10\n"  # name and line from backend, repo/path/loc fall through to scan
        "TBL:Z,table,Z,r,db/z.sql,7,\n"
    )
    assert (tmp_path / "graph" / "edges.csv").read_text("utf-8") == (
        "src,dst,rel,confidence,evidence\n"
        "T:a.A,F:@r/y,CALLS,0.2,e5\n"
        "T:a.A,F:@r/y,IMPORTS,1.0,a1\n"  # max confidence 1.0 (db, backend), then the smaller evidence
        "T:a.A,TBL:Z,READS,0.5,e1\n"
    )
    before = (tmp_path / "graph" / "nodes.csv").read_bytes(), (tmp_path / "graph" / "edges.csv").read_bytes()
    assert merge_layers(tmp_path) == counts  # the render is a function of the layers, not of itself
    assert ((tmp_path / "graph" / "nodes.csv").read_bytes(), (tmp_path / "graph" / "edges.csv").read_bytes()) == before


def test_merge_ranks_edges_by_confidence_first_and_breaks_a_tie_on_the_smallest_evidence(tmp_path):
    # Each pair below separates a ranking that is only "max confidence, then min evidence" from its look-alikes:
    #   a) the stronger edge wins although its evidence sorts AFTER the weaker one's (rank by evidence first: wrong);
    #   b) on a tie, the smaller evidence wins although it comes from the LATER layer (first seen wins: wrong).
    x = "T:a.A"
    write_layer(tmp_path, "scan", [], [Edge(x, "T:a.B", "CALLS", "0.9", "a0")])  # a) weaker, smaller evidence
    write_layer(tmp_path, "db", [], [Edge(x, "T:a.C", "CALLS", "1.0", "z9")])  # b) first seen of the tie
    write_layer(
        tmp_path, "backend", [],
        [
            Edge(x, "T:a.B", "CALLS", "1.0", "z9"),  # a) stronger, larger evidence
            Edge(x, "T:a.C", "CALLS", "1.0", "a1"),  # b) same confidence, smaller evidence, later layer
        ],
    )

    assert merge_layers(tmp_path) == (0, 2)

    assert (tmp_path / "graph" / "edges.csv").read_text("utf-8") == (
        "src,dst,rel,confidence,evidence\n"
        "T:a.A,T:a.B,CALLS,1.0,z9\n"
        "T:a.A,T:a.C,CALLS,1.0,a1\n"
    )


def test_merge_keeps_a_zero_loc_and_an_empty_graph_is_just_headers(tmp_path):
    assert merge_layers(tmp_path) == (0, 0)
    assert (tmp_path / "graph" / "nodes.csv").read_text("utf-8") == "id,kind,name,repo,path,line,loc\n"
    assert (tmp_path / "graph" / "edges.csv").read_text("utf-8") == "src,dst,rel,confidence,evidence\n"

    write_layer(tmp_path, "scan", [Node("F:@r/e", "file", "e", "r", "e", None, 0)], [])
    write_layer(tmp_path, "backend", [Node("F:@r/e", "file", "e", "r", "e", None, 9)], [])
    merge_layers(tmp_path)

    assert (tmp_path / "graph" / "nodes.csv").read_text("utf-8").splitlines()[1] == "F:@r/e,file,e,r,e,,9"
    write_layer(tmp_path, "backend", [Node("F:@r/e", "file", "e", "r", "e", None, None)], [])
    merge_layers(tmp_path)
    # 0 is a value, not an empty field: it is the only `loc` left, so it stays
    assert (tmp_path / "graph" / "nodes.csv").read_text("utf-8").splitlines()[1] == "F:@r/e,file,e,r,e,,0"


def test_dangling_targets():
    nodes = [Node("F:@r/a", "file", "a"), Node("T:x.X", "type", "X")]
    edges = [
        Edge("F:@r/a", "T:x.X", "IMPORTS", "1.0", "e"),
        Edge("T:x.X", "TBL:NOPE", "READS", "0.6", "e"),
        Edge("M:X.GHOST", "T:x.X", "CALLS", "0.9", "e"),
        Edge("T:x.X", "TBL:NOPE", "WRITES", "0.6", "e"),
    ]

    assert dangling_targets(nodes, edges) == ["M:X.GHOST", "TBL:NOPE"]  # both ends, each once, sorted
    assert dangling_targets(nodes, edges[:1]) == []
    assert dangling_targets([], []) == []


def test_edge_rejects_values_outside_the_closed_sets():
    with pytest.raises(ValueError, match="rel"):
        Edge("a", "b", "IMPORT", "1.0", "e")
    with pytest.raises(ValueError, match="confidence"):
        Edge("a", "b", "IMPORTS", "0.8", "e")
    with pytest.raises(ValueError, match="confidence"):
        Edge("a", "b", "IMPORTS", 1.0, "e")  # a float is not a member: the column holds the strings
    with pytest.raises(ValueError, match="kind"):
        Node("a", "package", "a")

    for rel in EDGE_RELS:
        for confidence in CONFIDENCES:
            Edge("a", "b", rel, confidence, "e")
    for kind in NODE_KINDS:
        Node("a", kind, "a")


# ---------------------------------------------------------------------------
# importgraph.py on one shared git repo
# ---------------------------------------------------------------------------

FILES: dict[str, bytes] = {
    "src/a/A.java": (
        b"// Rif. ultima modifica: T-1\n"
        b"package a;\n"
        b"import b.B;\n"
        b"import static b.Util.helper;\n"
        b"import c.*;\n"
        b"import d.Outer.Inner;\n"
        b"import ext.lib.Missing;\n"
        b"\n"
        b"public class A {\n"
        b"    // Ghost is only named in this comment\n"
        b'    private String quiet = "Quiet";\n'
        b"    Peer peer;\n"
        b"    void f() { B.go(); helper(); Wild w = null; Inner i = null; }\n"
        b"}\n"
    ),
    "src/a/Peer.java": b"package a;\npublic class Peer { }\n",
    "src/a/Ghost.java": b"package a;\npublic class Ghost { }\n",
    "src/a/Quiet.java": b"package a;\npublic class Quiet { }\n",
    "src/b/B.java": b"package b;\npublic class B { public static void go() { } }\n",
    "src/b/Util.java": b"package b;\npublic class Util { public static void helper() { } }\n",
    "src/c/Wild.java": b"package c;\npublic class Wild { }\n",
    "src/c/Unused.java": b"package c;\npublic class Unused { }\n",
    "src/d/Outer.java": b"package d;\npublic class Outer { public static class Inner { } }\n",
    "src/e/B.java": b"package e;\nclass B { }\n",
    "src/e/Shadow.java": b"package e;\nimport b.B;\nclass Shadow { B x; }\n",
    "src/g/Multi.java": b"package g;\nclass Multi { }\nclass Helper { }\n",
    "src/g/UsesHelper.java": b"package g;\nclass UsesHelper {\n    Helper h;\n}\n",
    "src/Top.java": b"public class Top { }\n",
    "src/UsesTop.java": b"public class UsesTop {\n    Top t;\n}\n",
    "src/f/Legacy.java": b"package f;\nimport b.B;\n// caff\xe8\npublic class Legacy { }\n",
    "conf/app.properties": (
        b"# configuration\n"
        b"formatter=b.B\n"
        b"groupid=b\n"
        b"other=ext.lib.Missing\n"
        b"nested=d.Outer$Inner\n"
    ),
    "conf/beans.xml": b'<beans>\n  <bean class="b.Util"/>\n</beans>\n',
    "batch/run.sh": (
        b"#!/bin/sh\n"
        b"# see conf/beans.xml for the wiring\n"
        b'. "$HOME/conf/app.properties"\n'
        b'java -cp "$CP" b.B\n'
        b"run.sh\n"
        b"echo app.properties\n"
    ),
    "batch/crontab": (
        b"# nightly jobs\n"
        b"0 23 * * * /opt/x/batch/run.sh\n"
        b"# 0 1 * * * /opt/x/conf/app.properties\n"
    ),
    "ops/crontab": b"0 1 * * * run.sh\n0 2 * * * /opt/x/run.sh\n",
    "web/pages/p.jsp": (
        b"<%-- Rif. ultima modifica: T-9 --%>\n"
        b'<%@ page contentType="text/html" import="a.Peer, b.B" %>\n'
        b'<%@ page import="c.*, java.util.*" %>\n'
        b'<%@ include file="../common/head.jspf" %>\n'
        b'<jsp:include page="part.jsp"/>\n'
        b'<script type="text/javascript" src="js/x.js"></script>\n'
        b'<script src="../../../../escape.js"></script>\n'
        b'<script src="http://cdn.example.com/lib.js"></script>\n'
        b'<script src="/abs/y.js"></script>\n'
        b'<%-- <script src="js/commented.js"></script> --%>\n'
        b'<!-- <script src="js/html-commented.js"></script> -->\n'
        b"<% Wild w = null; b.Util.helper(); %>\n"
    ),
    "web/common/head.jspf": b"<div>head</div>\n",
    "web/pages/part.jsp": b"<p>part</p>\n",
    "web/pages/js/x.js": b"var x = 1;\n",
    "web/pages/js/commented.js": b"var c = 1;\n",
    "web/pages/js/html-commented.js": b"var h = 1;\n",
    "web/abs/y.js": b"var y = 1;\n",
    "db/seed/01.csv": b"id;name\n1;x\n",
    "lib/blob.bin": b"\x00\x01\x02",
    "legacy.txt": b"caff\xe8\n",
}


def F(path: str) -> str:
    return file_node_id(REPO, path)


@dataclass(frozen=True)
class Built:
    rows: list[dict]
    nodes: list[Node]
    edges: list[Edge]
    again: tuple[list[Node], list[Edge]]

    def edges_from(self, path: str) -> dict[str, tuple[str, str, str]]:
        """``{target path: (rel, confidence, evidence)}`` of the edges that leave ``path``."""
        prefix = f"F:@{REPO}/"
        return {
            edge.dst[len(prefix):]: (edge.rel, edge.confidence, edge.evidence)
            for edge in self.edges
            if edge.src == F(path)
        }


def _imports(path: str, line: int, confidence: str) -> tuple[str, str, str]:
    return ("IMPORTS", confidence, evidence_ref(REPO, path, line))


@pytest.fixture(scope="module")
def graph_repo(tmp_path_factory, git_run) -> tuple[Path, str]:
    repo = tmp_path_factory.mktemp("graph-repo")
    git_run(repo, "init", "-q")
    for rel, content in FILES.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    git_run(repo, "add", "-A")
    git_run(repo, "commit", "-q", "-m", "files", date=_PIN_DATE)
    link_target = git_run(repo, "hash-object", "-w", "--stdin", stdin=b"legacy.txt")
    git_run(repo, "update-index", "--add", "--cacheinfo", f"120000,{link_target},alias.txt")
    git_run(repo, "update-index", "--add", "--cacheinfo", f"160000,{_GITLINK},vendor/lib")
    git_run(repo, "commit", "-q", "-m", "link and submodule", date=_PIN_DATE)
    return repo, git_run(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def built(graph_repo) -> Built:
    repo, pin = graph_repo
    with RepoSnapshot(repo, pin) as snapshot:
        rows = inventory_rows(snapshot, REPO, {})
        nodes, edges = raw_graph(snapshot, REPO, rows)
        return Built(rows, nodes, edges, raw_graph(snapshot, REPO, rows))


def test_java_import_edge(built):
    found = built.edges_from("src/a/A.java")

    assert found["src/b/B.java"] == ("IMPORTS", "1.0", "@r/src/a/A.java#L3")
    assert found["src/b/Util.java"] == _imports("src/a/A.java", 4, "1.0")  # `import static b.Util.helper;` -> the type
    assert found["src/d/Outer.java"] == _imports("src/a/A.java", 6, "1.0")  # a nested type -> the file that declares it
    assert not [path for path in found if "Missing" in path or path.startswith("ext")]  # outside the repo: no edge


def test_java_wildcard_import_links_only_the_types_the_file_names(built):
    found = built.edges_from("src/a/A.java")

    assert found["src/c/Wild.java"] == _imports("src/a/A.java", 5, "0.9")  # evidence: the import line
    assert "src/c/Unused.java" not in found


def test_same_package_reference_ignores_comments(built):
    found = built.edges_from("src/a/A.java")

    assert found["src/a/Peer.java"] == _imports("src/a/A.java", 12, "0.9")  # the line of the first mention
    assert "src/a/Ghost.java" not in found  # named only in a comment
    assert "src/a/Quiet.java" not in found  # named only in a string literal
    assert set(found) == {
        "src/b/B.java", "src/b/Util.java", "src/c/Wild.java", "src/d/Outer.java", "src/a/Peer.java",
    }


def test_a_single_type_import_shadows_the_same_package_type(built):
    assert built.edges_from("src/e/Shadow.java") == {"src/b/B.java": _imports("src/e/Shadow.java", 2, "1.0")}


def test_a_secondary_top_level_type_and_the_default_package(built):
    assert built.edges_from("src/g/UsesHelper.java") == {
        "src/g/Multi.java": _imports("src/g/UsesHelper.java", 3, "0.9"),
    }
    assert built.edges_from("src/UsesTop.java") == {"src/Top.java": _imports("src/UsesTop.java", 2, "0.9")}


def test_a_java_file_that_is_not_utf8_keeps_its_edges(built):
    assert built.edges_from("src/f/Legacy.java") == {"src/b/B.java": _imports("src/f/Legacy.java", 2, "1.0")}


def test_fqcn_in_properties_is_a_weak_edge(built):
    assert built.edges_from("conf/app.properties") == {
        "src/b/B.java": _imports("conf/app.properties", 2, "0.5"),
        "src/d/Outer.java": _imports("conf/app.properties", 5, "0.5"),  # `d.Outer$Inner`: a nested type's binary name
    }  # `groupid=b` and `ext.lib.Missing` name nothing of the repo
    assert built.edges_from("conf/beans.xml") == {"src/b/Util.java": _imports("conf/beans.xml", 2, "0.5")}


def test_shell_script_path_suffix_and_fqcn(built):
    assert built.edges_from("batch/run.sh") == {
        "conf/app.properties": _imports("batch/run.sh", 3, "0.6"),  # `$HOME/conf/app.properties` ends with 2 segments
        "src/b/B.java": _imports("batch/run.sh", 4, "0.5"),  # `java -cp ... b.B`
        "conf/beans.xml": _imports("batch/run.sh", 2, "0.5"),  # `# see conf/beans.xml ...`: a comment line is a mention
    }  # `run.sh` and `app.properties` alone are one segment


def test_crontab_path_suffix_needs_two_segments(built):
    assert built.edges_from("batch/crontab") == {
        "batch/run.sh": _imports("batch/crontab", 2, "0.6"),
        "conf/app.properties": _imports("batch/crontab", 3, "0.5"),  # a disabled job (a comment line): a mention
    }
    # `/opt/x/batch/run.sh` ends with `batch/run.sh`; a bare `run.sh` and `/opt/x/run.sh` (`x/run.sh`) match nothing
    assert built.edges_from("ops/crontab") == {}


def test_jsp_page_import_include_and_script(built):
    jsp = "web/pages/p.jsp"

    assert built.edges_from(jsp) == {
        "src/a/Peer.java": _imports(jsp, 2, "1.0"),  # several classes in one `import=""`
        "src/b/B.java": _imports(jsp, 2, "1.0"),
        "src/c/Wild.java": _imports(jsp, 3, "0.9"),  # `c.*`: only the type the page names
        "web/common/head.jspf": _imports(jsp, 4, "1.0"),  # `<%@ include file="../common/head.jspf" %>`
        "web/pages/part.jsp": _imports(jsp, 5, "1.0"),  # `<jsp:include page="part.jsp"/>`
        "web/pages/js/x.js": _imports(jsp, 6, "1.0"),  # `<script src="js/x.js">`
        "src/b/Util.java": _imports(jsp, 12, "1.0"),  # `b.Util.helper()` in a scriptlet: compiled Java
    }
    # not edges: `../../../../escape.js` leaves the repo, `http://...` is not a file, `/abs/y.js` is relative to the
    # web root, `js/commented.js` is in a JSP comment and `js/html-commented.js` in an HTML comment


def test_every_inventory_row_has_a_file_node(built):
    expected_paths = set(FILES) | {"alias.txt", "vendor/lib"}

    assert {row["path"] for row in built.rows} == expected_paths
    assert [node.id for node in built.nodes] == [F(path) for path in sorted(expected_paths)]
    by_path = {row["path"]: row for row in built.rows}
    for node in built.nodes:
        row = by_path[node.path]
        assert (node.kind, node.repo, node.line) == ("file", REPO, None)
        assert node.name == node.path.rsplit("/", 1)[-1]
        assert node.loc == row["loc"]
    # data, binary, non-UTF-8, link and submodule rows are nodes too (the denominator of the coverage)
    unreadable = ("lib/blob.bin", "legacy.txt", "alias.txt", "vendor/lib")
    assert {by_path[path]["content"] for path in ("db/seed/01.csv", *unreadable)} == {
        "text", "binary", "non-utf8", "link", "submodule",
    }
    assert {node.loc for node in built.nodes if node.path in unreadable} == {None}


def test_only_the_expected_files_have_outgoing_edges(built):
    sources = {edge.src for edge in built.edges}

    assert sources == {
        F(path) for path in (
            "src/a/A.java", "src/e/Shadow.java", "src/g/UsesHelper.java", "src/UsesTop.java", "src/f/Legacy.java",
            "conf/app.properties", "conf/beans.xml", "batch/run.sh", "batch/crontab", "web/pages/p.jsp",
        )
    }


def test_raw_graph_is_deterministic_sorted_and_self_contained(built):
    nodes, edges = built.nodes, built.edges

    assert (nodes, edges) == built.again
    assert [node.id for node in nodes] == sorted(node.id for node in nodes)
    assert edges == sorted(edges, key=lambda edge: (edge.src, edge.dst, edge.rel, edge.evidence))
    assert {edge.rel for edge in edges} == {"IMPORTS"}
    assert {edge.confidence for edge in edges} == {"1.0", "0.9", "0.6", "0.5"}
    assert all(edge.src != edge.dst for edge in edges)
    assert len({(edge.src, edge.dst, edge.rel) for edge in edges}) == len(edges)  # one edge per pair
    assert dangling_targets(nodes, edges) == []  # an edge never points outside the nodes
    for edge in edges:
        assert re.fullmatch(r"@r/.+#L[1-9][0-9]*", edge.evidence)
        assert edge.evidence.startswith(edge.src[len("F:"):] + "#L")  # the pointer is into the file the edge leaves


def test_raw_graph_round_trips_through_the_layer_files(built, tmp_path):
    write_layer(tmp_path, "scan", built.nodes, built.edges)

    assert read_layer(tmp_path, "scan") == (built.nodes, built.edges)
    assert merge_layers(tmp_path) == (len(built.nodes), len(built.edges))
    assert dangling_targets(*read_layer(tmp_path, "scan")) == []


# ---------------------------------------------------------------------------
# importgraph.py on an in-memory snapshot: the lexical edge cases of the type index (no git)
# ---------------------------------------------------------------------------


class _MemorySnapshot:
    """Just enough of ``RepoSnapshot`` for ``raw_graph``: UTF-8 text files held in memory."""

    def __init__(self, files: dict[str, str]) -> None:
        self._files = files

    def read_classified(self, path: str) -> tuple[str, bytes | None]:
        return "text", self._files[path].encode("utf-8")


def _memory_rows(files: dict[str, str], repo: str = REPO) -> list[dict]:
    rows = []
    for path in sorted(files):
        language = language_of(path)
        rows.append({
            "repo": repo, "path": path, "module": ".", "language": language, "role": role_of(path, language, "text"),
            "content": "text", "blob_sha": "0" * 40, "loc": len(files[path].splitlines()), "complexity": None,
            "churn_90d": 0,
        })
    return rows


def _memory_graph(files: dict[str, str]) -> list[Edge]:
    return raw_graph(_MemorySnapshot(files), REPO, _memory_rows(files))[1]


@pytest.mark.parametrize(
    ("declaration", "probe", "indexed"),
    [
        ("public class Outer { static class Nested { } }", "Nested", False),  # nested: not a top-level type
        ("public class Outer { static class Nested { } }", "Outer", True),
        ("@interface Marker { }", "Marker", True),
        ("public @  interface Marker { }", "Marker", True),
        ("enum Color { RED }", "Color", True),
        ("interface Api { }", "Api", True),
        ("record Pt(int x) { }", "Pt", True),
        ("class One { } class Two { }", "Two", True),
        ("public class Outer { String s = \"class Fake {\"; }", "Fake", False),  # in a string
        ("/* class Commented { } */ public class Outer { }", "Commented", False),  # in a comment
        ('public class Outer { String t = """\n class Ghost {\n"""; }', "Ghost", False),  # in a text block
        ("public class Outer { void f() { if (true) { } } } class After { }", "After", True),  # depth is back to 0
        ("public class Outer { char c = '{'; } class After { }", "After", True),  # a brace in a char literal
    ],
)
def test_only_top_level_types_are_indexed(declaration, probe, indexed):
    files = {"p/Decl.java": f"package p;\n{declaration}\n", "p/Use.java": f"package p;\nclass Use {{ {probe} x; }}\n"}

    found = {(edge.src, edge.dst) for edge in _memory_graph(files)}

    assert ((F("p/Use.java"), F("p/Decl.java")) in found) is indexed


def test_a_type_declared_in_two_files_links_every_declaring_file():
    files = {
        "m1/src/p/Dup.java": "package p;\nclass Dup { }\n",
        "m2/src/p/Dup.java": "package p;\nclass Dup { }\n",
        "m1/src/p/ByName.java": "package p;\nclass ByName { Dup d; }\n",
        "m1/src/q/ByImport.java": "package q;\nimport p.Dup;\nclass ByImport { Dup d; }\n",
    }

    edges = _memory_graph(files)

    by_name = {(e.dst, e.confidence) for e in edges if e.src == F("m1/src/p/ByName.java")}
    by_import = {(e.dst, e.confidence) for e in edges if e.src == F("m1/src/q/ByImport.java")}
    assert by_name == {(F("m1/src/p/Dup.java"), "0.9"), (F("m2/src/p/Dup.java"), "0.9")}
    assert by_import == {(F("m1/src/p/Dup.java"), "1.0"), (F("m2/src/p/Dup.java"), "1.0")}  # recall over precision


def test_rows_of_another_repo_are_rejected():
    files = {"p/A.java": "package p;\nclass A { }\n"}

    with pytest.raises(ValueError, match="repo"):
        raw_graph(_MemorySnapshot(files), REPO, _memory_rows(files, repo="other"))


def test_the_longest_path_suffix_wins_and_ties_link_every_candidate():
    files = {
        "be/conf/app.properties": "a=1\n",
        "fe/conf/app.properties": "a=2\n",
        "ops/deploy.sh": "cp /opt/x/be/conf/app.properties /tmp\ncp /opt/x/fe/conf/app.properties /tmp\n",
        "ops/other.sh": "cp /opt/x/conf/app.properties /tmp\n",
    }

    edges = _memory_graph(files)

    deploy = {(edge.dst, edge.confidence, edge.evidence) for edge in edges if edge.src == F("ops/deploy.sh")}
    assert deploy == {  # each line names its own module: the 3-segment match beats the 2-segment tie
        (F("be/conf/app.properties"), "0.6", "@r/ops/deploy.sh#L1"),
        (F("fe/conf/app.properties"), "0.6", "@r/ops/deploy.sh#L2"),
    }
    other = {(edge.dst, edge.confidence) for edge in edges if edge.src == F("ops/other.sh")}
    assert other == {(F("be/conf/app.properties"), "0.6"), (F("fe/conf/app.properties"), "0.6")}  # a tie: both


def test_lines_are_counted_on_the_normalized_text():
    files = {
        "p/A.java": "\ufeffpackage p;\r\n\rimport q.B;\r\nclass A { }\r",
        "q/B.java": "package q;\nclass B { }\n",
    }

    edges = _memory_graph(files)

    # BOM, CRLF and a lone CR: the import is on line 3
    assert [(edge.dst, edge.evidence) for edge in edges] == [(F("q/B.java"), "@r/p/A.java#L3")]


_INLINE_TARGET = (
    "package p;\n"
    "public class Target {\n"
    "    public static void go() { }\n"
    "    public static class Inner { }\n"
    "}\n"
)


def test_inline_fqcn_without_import_is_a_strong_edge():
    files = {
        "p/Target.java": _INLINE_TARGET,
        "q/Uses.java": (
            "package q;\n"                                               # 1
            "\n"                                                         # 2
            "class Uses {\n"                                             # 3
            "    p.Target field;\n"                                      # 4
            "    void f() {\n"                                           # 5
            "        new p.Target(); p.Target.go(); p.Target.Inner i;\n"  # 6
            "    }\n"
            "}\n"
        ),
        "q/Annotated.java": "package q;\nclass Annotated {\n    @p.Target void g() { }\n}\n",
    }

    edges = _memory_graph(files)

    assert [(e.src, e.dst, e.rel, e.confidence, e.evidence) for e in edges] == [
        (F("q/Annotated.java"), F("p/Target.java"), "IMPORTS", "1.0", "@r/q/Annotated.java#L3"),
        (F("q/Uses.java"), F("p/Target.java"), "IMPORTS", "1.0", "@r/q/Uses.java#L4"),  # one edge, the first line
    ]


def test_inline_fqcn_in_a_comment_or_a_string_makes_no_edge():
    files = {
        "p/Target.java": _INLINE_TARGET,
        "q/Quiet.java": (
            "package q;\n"
            "// new p.Target()\n"
            "/* p.Target.go(); */\n"
            "class Quiet {\n"
            '    String s = "p.Target";\n'
            '    String t = """\n        p.Target.Inner\n    """;\n'
            "}\n"
        ),
        "q/Chain.java": (
            "package q;\nclass Chain {\n    Object o = this.p.Target;\n    Object n = holder.p.Target.go();\n}\n"
        ),
        "q/NotAType.java": "package q;\nclass NotAType {\n    Object o = p.Missing.go();\n    Object v = p.go();\n}\n",
    }

    assert _memory_graph(files) == []  # a name in a comment or a string, a member chain, a name that is no repo type


def test_inline_fqcn_and_import_of_the_same_type_make_one_edge():
    files = {
        "p/Target.java": _INLINE_TARGET,
        "q/Both.java": "package q;\nimport p.Target;\nclass Both {\n    void f() { p.Target.go(); }\n}\n",
        "p/Peer.java": "package p;\nclass Peer {\n    Target t;\n    void f() { p.Target.go(); }\n}\n",
    }

    edges = _memory_graph(files)

    assert [(e.src, e.dst, e.confidence, e.evidence) for e in edges] == [
        # same package: 0.9 by name on line 3, 1.0 inline on line 4; the strongest confidence gives the evidence
        (F("p/Peer.java"), F("p/Target.java"), "1.0", "@r/p/Peer.java#L4"),
        (F("q/Both.java"), F("p/Target.java"), "1.0", "@r/q/Both.java#L2"),  # the import line, the earliest
    ]


def test_a_commented_path_is_a_weak_mention_never_a_strong_edge():
    files = {
        "conf/app.properties": "a=1\n",
        "ops/only-comment.sh": "#!/bin/sh\n# old: cp /opt/x/conf/app.properties /tmp\n",
        "ops/live-and-comment.sh": "# see /opt/x/conf/app.properties\ncp /opt/x/conf/app.properties /tmp\n",
        "ops/crontab": "# 0 1 * * * /opt/x/conf/app.properties\n",
    }

    edges = _memory_graph(files)

    found = {(e.src, e.dst): (e.confidence, e.evidence) for e in edges}
    assert found == {
        (F("ops/only-comment.sh"), F("conf/app.properties")): ("0.5", "@r/ops/only-comment.sh#L2"),
        (F("ops/live-and-comment.sh"), F("conf/app.properties")): ("0.6", "@r/ops/live-and-comment.sh#L2"),  # code wins
        (F("ops/crontab"), F("conf/app.properties")): ("0.5", "@r/ops/crontab#L1"),
    }
    commented_only = [e for e in edges if e.src in (F("ops/only-comment.sh"), F("ops/crontab"))]
    assert commented_only and all(float(e.confidence) < 0.6 for e in commented_only)  # never evidence of >= 0.6


def test_jsp_scriptlet_fqcn_is_a_strong_edge_and_the_html_text_a_weak_one():
    types = ("Scr", "Expr", "Decl", "Txt", "Cmt", "Str")
    files = {f"p/{name}.java": f"package p;\npublic class {name} {{ }}\n" for name in types}
    files["web/a.jsp"] = (
        '<%@ page contentType="text/html" %>\n'  # 1
        "<html>\n"  # 2
        "<p>see p.Txt in the text</p>\n"  # 3
        "<% new p.Scr(); %>\n"  # 4
        "<%= p.Expr.NAME %>\n"  # 5
        "<%! p.Decl keep; %>\n"  # 6
        "<% // p.Cmt in a comment\n"  # 7
        '   String s = "p.Str"; %>\n'  # 8
        "</html>\n"
    )

    edges = _memory_graph(files)

    found = {e.dst: (e.confidence, e.evidence) for e in edges if e.src == F("web/a.jsp")}
    assert found == {
        F("p/Scr.java"): ("1.0", "@r/web/a.jsp#L4"),  # <% ... %>
        F("p/Expr.java"): ("1.0", "@r/web/a.jsp#L5"),  # <%= ... %>
        F("p/Decl.java"): ("1.0", "@r/web/a.jsp#L6"),  # <%! ... %>
        F("p/Txt.java"): ("0.5", "@r/web/a.jsp#L3"),  # HTML text outside the scriptlets: a mention
        F("p/Cmt.java"): ("0.5", "@r/web/a.jsp#L7"),  # a Java comment or string inside a scriptlet is not code:
        F("p/Str.java"): ("0.5", "@r/web/a.jsp#L8"),  # a mention at most, never the strong tier
    }
