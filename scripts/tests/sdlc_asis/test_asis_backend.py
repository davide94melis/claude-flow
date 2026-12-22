"""Task 11 (plan 02) - phase 3, deterministic core: symbols, ``backend`` graph layer, report, ``backend-extract``.

ONE git repo holds every Java fixture of the module and is extracted ONCE (ruling R29: a git call costs ~0.4 s);
the tests read the result. Only the CLI test builds a whole scan project.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from sdlc_asis.backend import BackendResult, extract_backend, write_backend
from sdlc_asis.backend_sql import sql_uses, string_groups
from sdlc_asis.graph import dangling_targets, merge_layers, write_layer
from sdlc_asis.inventory import inventory_rows
from sdlc_asis.repos import RepoSnapshot

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")
REPO = "r"
DATE = "2026-11-01T10:00:00"
ROOT = "src/main/java/p/"

SOURCES = {
    "A.java": """package p;

import java.sql.Connection;

public class A {
    private Helper helper;

    public void run(Helper param, Connection con) throws Exception {
        Util.stat();
        Target t = new Target();
        this.own();
        own();
        helper.assist();
        param.assist();
        mystery.unique(1);
        mystery.triple();
        mystery.many();
        con.close();
        con.prepareStatement("SELECT 1");
    }

    void own() { }
}
""",
    "Util.java": "package p;\n\npublic class Util {\n    public static void stat() { }\n}\n",
    "Target.java": "package p;\n\npublic class Target {\n}\n",
    "Helper.java": "package p;\n\npublic class Helper {\n    public void assist() { }\n}\n",
    "Closer.java": "package p;\n\npublic class Closer {\n    public void close() { }\n}\n",
    "Uniq.java": "package p;\n\npublic class Uniq {\n    public void unique(int n) { }\n}\n",
    **{f"T{n}.java": f"package p;\n\npublic class T{n} {{\n    public void triple() {{ }}\n}}\n" for n in (1, 2, 3)},
    **{f"M{n}.java": f"package p;\n\npublic class M{n} {{\n    public void many() {{ }}\n}}\n" for n in range(6)},
    "Repo.java": """package p;

import java.sql.CallableStatement;
import java.sql.Connection;

public class Repo {
    private static final String BASE = "SELECT ID, NOME FROM CLIENTI c " + "JOIN ORDINI o ON o.ID = c.ID";
    private static final String UNUSED = "SELECT 1 FROM NEVER_READ";

    public void work(Connection con) throws Exception {
        con.prepareStatement(BASE + " WHERE X = ?");
        con.prepareStatement("INSERT INTO FATTURE (A, B) "
                + "VALUES (?, ?)");
        con.prepareStatement("UPDATE RIGHE SET X = 1 WHERE Y = 2");
        con.prepareStatement("DELETE FROM TMP_X WHERE A = 1");
        con.prepareStatement("select count(*) from DUAL");
        con.prepareStatement("MERGE INTO CACHE_T USING SRC_T ON (a = b) WHEN MATCHED THEN UPDATE SET x = 1");
        // "SELECT * FROM COMMENTED"
        System.out.println("read from STDIN");
    }

    public void routines(Connection con) throws Exception {
        CallableStatement cs = con.prepareCall("{? = call PKG_FATTURAZIONE.CALCOLA_SCONTO(?, ?, ?)}");
        con.prepareCall("BEGIN ? := pkg_x.fn(?); END;");
        con.prepareCall("{call PKG_Y.PROC}");
        con.prepareCall("{call SIMPLE_PROC(?)}");
    }
}
""",
    "Ctl.java": """package p;

@RestController
@RequestMapping("/api")
public class Ctl {
    @GetMapping("/users")
    public void list() { }

    @PostMapping("/users")
    public void add() { }

    @RequestMapping(value = "/x",
            method = RequestMethod.DELETE)
    public void del() { }

    @DeleteMapping
    public void root() { }
}
""",
    "OrderServlet.java": """package p;

@WebServlet("/orders")
public class OrderServlet {
    protected void doGet(Object req, Object resp) { }
    protected void doPost(Object req, Object resp) { }
    void helper() { }
}
""",
    "Res.java": """package p;

@Path("/res")
public class Res {
    @GET
    @Path("{id}")
    public void one() { }

    @POST
    public void create() { }

    public void plain() { }
}
""",
    "Over.java": """package p;

public class Over {
    public void same(String a) { }
    public void same(int a) { }
    public static class Inner {
        public void deep() { }
    }
}
""",
    "Broken.java": "package p;\n\npublic class Broken {\n    void a() { }\n",
}
LATIN1 = b"package p;\n\npublic class Latin {\n    // caff\xe8\n    void x() { }\n}\n"


@pytest.fixture(scope="module")
def extracted(tmp_path_factory, git_run) -> BackendResult:
    repo = tmp_path_factory.mktemp("backend-repo")
    git_run(repo, "init", "-q")
    for name, text in SOURCES.items():
        (repo / ROOT / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / ROOT / name).write_bytes(text.encode("utf-8"))
    (repo / ROOT / "Latin.java").write_bytes(LATIN1)
    git_run(repo, "add", "-A", date=DATE)
    git_run(repo, "commit", "-q", "-m", "c1", date=DATE)
    with RepoSnapshot(repo, git_run(repo, "rev-parse", "HEAD")) as snapshot:
        return extract_backend(snapshot, REPO, inventory_rows(snapshot, REPO, {}))


def _edges(result: BackendResult, src: str, rel: str) -> dict[str, str]:
    return {edge.dst: edge.confidence for edge in result.edges if edge.src == src and edge.rel == rel}


def test_call_resolution_tiers(extracted):
    calls = _edges(extracted, "M:p.A#run/2", "CALLS")
    assert calls["M:p.Util#stat/0"] == "1.0"
    assert calls["M:p.Target#<init>/0"] == "1.0"  # new T() on a class with no constructor: the implicit one
    assert calls["M:p.A#own/0"] == "0.9"  # this.own() and own()
    assert calls["M:p.Helper#assist/0"] == "0.9"  # a field and a parameter with a declared type
    assert calls["M:p.Uniq#unique/1"] == "0.6"  # unknown receiver, name and arity unique in the repo
    assert {dst: calls[dst] for dst in calls if "#triple/" in dst} == {f"M:p.T{n}#triple/0": "0.2" for n in (1, 2, 3)}
    assert not [dst for dst in calls if "#many/" in dst]  # six candidates: no edge
    assert "M:p.Closer#close/0" not in calls  # con is a Connection: an external receiver never falls to a tier
    summary = extracted.report["calls"]
    assert summary["unresolved"] == 1
    # 0.9: four typed calls of A.run plus the four stored routines of Repo.routines; one site is counted once
    assert summary["by_confidence"] == {"1.0": 2, "0.9": 8, "0.6": 1, "0.5": 0, "0.2": 1}
    assert summary["total"] == 13  # resolved sites + unresolved: the sum of by_confidence and unresolved


def test_reads_and_writes_from_literals_and_constants(extracted):
    reads = _edges(extracted, "M:p.Repo#work/1", "READS")
    writes = _edges(extracted, "M:p.Repo#work/1", "WRITES")
    assert set(reads) == {"TBL:CLIENTI", "TBL:ORDINI", "TBL:SRC_T"}  # BASE is a constant named in the body
    assert set(writes) == {"TBL:FATTURE", "TBL:RIGHE", "TBL:TMP_X", "TBL:CACHE_T"}
    assert set(reads.values()) | set(writes.values()) == {"0.9"}
    evidence = {e.dst: e.evidence for e in extracted.edges if e.src == "M:p.Repo#work/1" and e.rel == "WRITES"}
    assert evidence["TBL:FATTURE"] == "@r/src/main/java/p/Repo.java#L12"  # the line the literal starts on
    assert evidence["TBL:RIGHE"] == "@r/src/main/java/p/Repo.java#L14"
    assert evidence["TBL:CACHE_T"] == "@r/src/main/java/p/Repo.java#L17"
    tables = {node.id: node for node in extracted.nodes if node.kind == "table"}
    assert {"TBL:CLIENTI", "TBL:FATTURE"} <= set(tables) and all(t.path == "" for t in tables.values())
    assert not {"TBL:DUAL", "TBL:NEVER_READ", "TBL:COMMENTED", "TBL:STDIN"} & set(tables)


def test_stored_procedure_call_creates_a_stub_routine(extracted):
    calls = _edges(extracted, "M:p.Repo#routines/1", "CALLS")
    assert calls == {
        "M:PKG_FATTURAZIONE.CALCOLA_SCONTO": "0.9", "M:PKG_X.FN": "0.9", "M:PKG_Y.PROC": "0.9",
        "M:SIMPLE_PROC": "0.9",  # R48: a routine outside a package is M:<ROUTINE>, no arity
    }
    assert next(n for n in extracted.nodes if n.id == "M:SIMPLE_PROC").path == ""
    stub = next(node for node in extracted.nodes if node.id == "M:PKG_FATTURAZIONE.CALCOLA_SCONTO")
    assert (stub.kind, stub.path, stub.name) == ("method", "", "PKG_FATTURAZIONE.CALCOLA_SCONTO")


def test_exposes_from_annotations(extracted):
    exposes = {edge.dst: (edge.src, edge.confidence) for edge in extracted.edges if edge.rel == "EXPOSES"}
    assert exposes == {
        "EP:GET /api/users": ("M:p.Ctl#list/0", "1.0"),
        "EP:POST /api/users": ("M:p.Ctl#add/0", "1.0"),
        "EP:DELETE /api/x": ("M:p.Ctl#del/0", "1.0"),
        "EP:DELETE /api": ("M:p.Ctl#root/0", "1.0"),
        "EP:GET /orders": ("M:p.OrderServlet#doGet/2", "1.0"),
        "EP:POST /orders": ("M:p.OrderServlet#doPost/2", "1.0"),
        "EP:GET /res/{id}": ("M:p.Res#one/0", "1.0"),
        "EP:POST /res": ("M:p.Res#create/0", "1.0"),
    }
    assert {node.kind for node in extracted.nodes if node.id.startswith("EP:")} == {"endpoint"}


def test_symbols_rows_and_contains(extracted):
    assert [row["id"] for row in extracted.symbols] == sorted(row["id"] for row in extracted.symbols)
    row = next(row for row in extracted.symbols if row["id"] == "M:p.A#run/2")
    assert list(row) == ["id", "kind", "name", "repo", "path", "line_start", "line_end", "signature", "modifiers"]
    assert (row["kind"], row["name"], row["repo"], row["path"]) == ("method", "run", "r", "src/main/java/p/A.java")
    assert (row["line_start"], row["line_end"], row["modifiers"]) == (8, 20, ["public"])
    assert row["signature"] == "void run(Helper helper, Connection con)".replace("helper", "param")
    kinds = {row["id"]: row["kind"] for row in extracted.symbols}
    assert kinds["T:p.A"] == "type" and kinds["T:p.Over.Inner"] == "type" and kinds["M:p.Over.Inner#deep/0"] == "method"
    contains = {(e.src, e.dst) for e in extracted.edges if e.rel == "CONTAINS"}
    assert ("F:@r/src/main/java/p/A.java", "T:p.A") in contains and ("T:p.A", "M:p.A#run/2") in contains
    assert ("T:p.Over", "M:p.Over#same/1") in contains and sum(1 for row in extracted.symbols if row["id"] == "M:p.Over#same/1") == 1


def test_every_symbol_has_a_graph_node(extracted, tmp_path):
    asis = tmp_path / "as-is"
    write_layer(asis, "backend", extracted.nodes, extracted.edges)
    merge_layers(asis)
    with (asis / "graph" / "nodes.csv").open(encoding="utf-8", newline="") as stream:
        merged = {row["id"]: row for row in csv.DictReader(stream)}
    assert {row["id"] for row in extracted.symbols} <= set(merged)  # spec section 8: completeness of the graph
    with (asis / "graph" / "edges.csv").open(encoding="utf-8", newline="") as stream:
        ends = {end for row in csv.DictReader(stream) for end in (row["src"], row["dst"])}
    assert ends <= set(merged) and dangling_targets(extracted.nodes, extracted.edges) == []
    assert all(merged[row["id"]]["path"] == row["path"] for row in extracted.symbols)


def test_extract_reports_non_utf8_files(extracted):
    skipped = extracted.report["skipped"]
    assert {"path": "@r/src/main/java/p/Latin.java", "reason": "non-utf8"} in skipped
    assert {"path": "@r/src/main/java/p/Broken.java", "reason": "partial"} in skipped  # kept, but flagged
    assert skipped == sorted(skipped, key=lambda item: item["path"])
    assert not any(row["path"].endswith("Latin.java") for row in extracted.symbols)  # not read
    assert any(row["id"] == "T:p.Broken" for row in extracted.symbols)  # the part that parsed is kept
    assert extracted.report["languages"] == {"java": {"files": len(SOURCES) + 1, "fidelity": "symbols+calls"}}
    assert extracted.report["engine"] == "regex" and extracted.report["engine_version"] == "1.0"


def _run(*args) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)], capture_output=True, env=env, cwd=scratch, check=False
        )


def test_backend_extract_cli_writes_and_validates(make_scan_project):
    root = make_scan_project
    done = _run("backend-extract", root)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    stdout = done.stdout.decode("utf-8")
    assert "wrote as-is/be/symbols.jsonl" in stdout and "wrote as-is/be/extraction-report.json" in stdout
    ids = [json.loads(line)["id"] for line in (root / "as-is/be/symbols.jsonl").read_text("utf-8").splitlines()]
    assert ids == sorted(ids) and {"T:it.demo.a.A", "M:it.demo.a.A#run/1", "M:it.demo.b.B#twice/1"} <= set(ids)
    edges = (root / "as-is/graph/edges.csv").read_text("utf-8")
    assert "M:it.demo.a.A#run/1,M:it.demo.b.B#<init>/0,CALLS,1.0," in edges
    assert "M:it.demo.a.A#run/1,M:it.demo.b.B#twice/1,CALLS,0.6," in edges
    for name in ("tx-boundaries.json", "jobs.json", "dead-code-candidates.csv"):
        assert f"wrote as-is/be/{name}" in stdout
    assert json.loads((root / "as-is/be/tx-boundaries.json").read_text("utf-8")) == []
    assert json.loads((root / "as-is/be/jobs.json").read_text("utf-8")) == {"jobs": [], "entry_points": []}
    header = (root / "as-is/be/dead-code-candidates.csv").read_text("utf-8").splitlines()[0]
    assert header == "symbol,kind,path,static_referrers,statically_reachable_from,runtime_hits_90d,reflection_risk,reflection_evidence"
    report = json.loads((root / "as-is/be/extraction-report.json").read_text("utf-8"))
    # two Java files in ba-back-end (A, B) and two in app (A, Crlf)
    assert report["languages"]["java"] == {"files": 4, "fidelity": "symbols+calls"} and report["skipped"] == []
    assert json.loads((root / "as-is/manifest.json").read_text("utf-8"))["extractor_versions"]["regex"] == "1.0"
    first = {p: p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file() and ".checkouts" not in p.parts}
    assert _run("backend-extract", root).returncode == 0
    assert all(path.read_bytes() == data for path, data in first.items() if path.name != "manifest.json")
    checked = _run("validate", root)
    assert checked.returncode == 0, checked.stdout.decode("utf-8", "replace")


def test_backend_extract_refuses_a_missing_checkout(make_scan_project):
    root = make_scan_project
    git_dir = root / "as-is/.checkouts/ba-back-end/.git"
    shutil.rmtree(git_dir, onerror=lambda func, path, _exc: (os.chmod(path, 0o700), func(path)))
    done = _run("backend-extract", root)
    assert done.returncode == 2 and b"ba-back-end" in done.stderr
    assert not (root / "as-is/be").exists()


def test_duplicate_edges_keep_the_strongest_then_the_earliest_line():
    from sdlc_asis.backend import _dedupe
    from sdlc_asis.graph import Edge

    kept = _dedupe([
        Edge("M:a#m/0", "TBL:T", "READS", "0.9", "@r/A.java#L148"),
        Edge("M:a#m/0", "TBL:T", "READS", "0.9", "@r/A.java#L76"),  # '#L148' < '#L76' as text, not as a number
        Edge("M:a#m/0", "M:b#n/0", "CALLS", "0.2", "@r/A.java#L3"),
        Edge("M:a#m/0", "M:b#n/0", "CALLS", "0.6", "@r/A.java#L9"),
    ])
    assert [(e.dst, e.confidence, e.evidence) for e in kept] == [
        ("M:b#n/0", "0.6", "@r/A.java#L9"), ("TBL:T", "0.9", "@r/A.java#L76"),
    ]


# -- fix round 1: SQL idioms, inheritance, initializers, IMPLEMENTS ---------------------------------------------

MORE = {
    "q/sql/Sqls.java": """package q.sql;

public class Sqls {
    public void lower(java.sql.Connection con) throws Exception {
        con.prepareStatement("select * from clienti");
        con.prepareStatement("insert into fatture (a) values (?)");
        con.prepareStatement("SELECT * FROM Ordini o");
        con.prepareStatement("SELECT * FROM scott.RIGHE");
        con.prepareStatement("select a from alfa x, beta y where x.id = y.id");
        con.prepareStatement("select a from t1 inner join t2 on t1.id = t2.id");
        con.prepareStatement("Cannot select from the list; insert into the list");
    }

    public void builder(java.sql.Connection con) throws Exception {
        StringBuilder sb = new StringBuilder();
        sb.append("SELECT a ").append("FROM APP_CLIENTI c");
        sb.append(" WHERE x = ?");
        StringBuilder up = new StringBuilder();
        up.append("UPDATE APP_FATTURE");
        up.append(" SET X = 1");
        String q = "SELECT * ";
        q += "FROM APP_PLUS";
        String c = "DELETE ".concat("FROM APP_CONCAT");
        String v = "SELECT " + col() + " FROM APP_OPERAND";
    }

    String col() { return "a"; }
}
""",
    "q/A.java": "package q;\n\npublic class A {\n    protected Dao dao;\n    public void m() { }\n}\n",
    "q/Dao.java": "package q;\n\npublic class Dao {\n    public void find() { }\n}\n",
    "q/B.java": """package q;

import static q.lib.Util2.stat2;

public class B extends A implements I {
    void go(I i) {
        m();
        super.m();
        dao.find();
        i.jm();
        stat2();
        q.lib.Util2.stat3();
        new Outer.Inner().inner();
        Outer.Inner.sm();
        mystery.five();
        mystery.six();
    }
}
""",
    "q/J.java": "package q;\n\npublic interface J {\n    void jm();\n}\n",
    "q/I.java": "package q;\n\npublic interface I extends J {\n    void im();\n}\n",
    "q/lib/Util2.java": "package q.lib;\n\npublic class Util2 {\n    public static void stat2() { }\n    public static void stat3() { }\n}\n",
    "q/Outer.java": """package q;

public class Outer {
    void outerHelper() { }

    public static class Inner {
        public void inner() { outerHelper(); }
        public static void sm() { }
    }
}
""",
    **{f"q/F{n}.java": f"package q;\n\npublic class F{n} {{\n    public void five() {{ }}\n}}\n" for n in range(5)},
    **{f"q/S{n}.java": f"package q;\n\npublic class S{n} {{\n    public void six() {{ }}\n}}\n" for n in range(6)},
    "q/Owner.java": """package q;

public class Owner {
    private Dao dao = new Dao();
    private static final String Q = "SELECT 1 FROM NOT_FROM_A_CONSTANT";
    private final String purge = String.valueOf("DELETE FROM INIT_LOG WHERE 1 = 1");

    static {
        init();
    }

    static void init() { }

    @Deprecated
    void later() { }
}
""",
}


@pytest.fixture(scope="module")
def more(tmp_path_factory, git_run) -> BackendResult:
    repo = tmp_path_factory.mktemp("backend-more")
    git_run(repo, "init", "-q")
    for name, text in MORE.items():
        (repo / "src" / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / "src" / name).write_bytes(text.encode("utf-8"))
    git_run(repo, "add", "-A", date=DATE)
    git_run(repo, "commit", "-q", "-m", "c1", date=DATE)
    with RepoSnapshot(repo, git_run(repo, "rev-parse", "HEAD")) as snapshot:
        return extract_backend(snapshot, REPO, inventory_rows(snapshot, REPO, {}))


def _tables(result: BackendResult, src: str, rel: str) -> set[str]:
    return set(_edges(result, src, rel))


def test_tables_in_any_case_with_schema_and_comma_joins(more):
    reads = _tables(more, "M:q.sql.Sqls#lower/1", "READS")
    assert reads == {"TBL:CLIENTI", "TBL:ORDINI", "TBL:RIGHE", "TBL:ALFA", "TBL:BETA", "TBL:T1", "TBL:T2"}
    assert _tables(more, "M:q.sql.Sqls#lower/1", "WRITES") == {"TBL:FATTURE"}  # prose ("insert into the list") is not SQL
    assert {n.name for n in more.nodes if n.kind == "table"} >= {"CLIENTI", "FATTURE", "RIGHE"}  # upper-cased, no schema


def test_sql_built_across_append_plus_equals_and_concat(more):
    src = "M:q.sql.Sqls#builder/1"
    assert _tables(more, src, "READS") == {"TBL:APP_CLIENTI", "TBL:APP_PLUS", "TBL:APP_OPERAND"}
    assert _tables(more, src, "WRITES") == {"TBL:APP_FATTURE", "TBL:APP_CONCAT"}  # UPDATE .. then SET in another append


def test_inheritance_interfaces_statics_nested_and_the_five_candidates_boundary(more):
    calls = _edges(more, "M:q.B#go/1", "CALLS")
    assert calls["M:q.A#m/0"] == "0.9"  # inherited m() and super.m()
    assert calls["M:q.Dao#find/0"] == "0.9"  # the field dao is declared in the superclass A
    assert calls["M:q.J#jm/0"] == "0.9"  # i.jm(): I extends J, the supertype of an interface is [extends] + implements
    assert calls["M:q.lib.Util2#stat2/0"] == "1.0"  # static import
    assert calls["M:q.lib.Util2#stat3/0"] == "1.0"  # pkg.Type.m() without an import
    assert calls["M:q.Outer.Inner#<init>/0"] == "1.0" and calls["M:q.Outer.Inner#inner/0"] == "0.6"
    assert calls["M:q.Outer.Inner#sm/0"] == "1.0"  # Outer.Inner.sm(): a nested type, qualified
    assert {dst: c for dst, c in calls.items() if "#five/" in dst} == {f"M:q.F{n}#five/0": "0.2" for n in range(5)}
    assert not [dst for dst in calls if "#six/" in dst]  # exactly 6: no edge
    assert _edges(more, "M:q.Outer.Inner#inner/0", "CALLS") == {"M:q.Outer#outerHelper/0": "0.9"}  # enclosing type


def test_implements_edges_between_types_of_the_repo(more):
    implements = {(e.src, e.dst): (e.confidence, e.evidence) for e in more.edges if e.rel == "IMPLEMENTS"}
    assert implements[("T:q.B", "T:q.A")] == ("1.0", "@r/src/q/B.java#L5")  # evidence on the declaration line
    assert ("T:q.B", "T:q.I") in implements and ("T:q.I", "T:q.J") in implements  # an interface extends an interface
    assert all(dst.startswith("T:q.") for _src, dst in implements)  # only types of the repo


def test_initializers_belong_to_the_type_node(more):
    owner = "T:q.Owner"
    assert _edges(more, owner, "CALLS") == {"M:q.Dao#<init>/0": "1.0", "M:q.Owner#init/0": "0.9"}
    assert _tables(more, owner, "WRITES") == {"TBL:INIT_LOG"}  # a literal in an initializer; the constant Q is not read
    assert not [e for e in more.edges if e.dst == "TBL:NOT_FROM_A_CONSTANT"]
    assert not [e for e in more.edges if e.src == owner and e.rel == "CALLS" and e.dst == "M:q.Owner#later/0"]  # annotations are no calls
    assert ("F:@r/src/q/Owner.java", owner) in {(e.src, e.dst) for e in more.edges if e.rel == "CONTAINS"}


# -- Task 12: transaction boundaries, jobs, dead-code candidates -------------------------------------------

JAVA = "src/main/java/"
TX_JOBS = {
    JAVA + "p/Tx.java": """package p;

import java.sql.Connection;

public class Tx {
    public void single(Connection con) throws Exception {
        con.setAutoCommit(false);
        con.prepareStatement("INSERT INTO FATTURE (A) VALUES (?)");
        con.prepareStatement("UPDATE ORDINI SET X = 1");
        con.prepareStatement("SELECT A FROM CLIENTI");
        con.prepareCall("{call PKG_X.PROC(?)}");
        con.commit();
    }

    public void split(Connection con) throws Exception {
        con.setAutoCommit(false);
        con.prepareStatement("DELETE FROM TMP_X");
        con.commit();
        con.prepareStatement("DELETE FROM TMP_Y");
        con.commit();
        con.rollback();
    }

    public void rollbackOnly(Connection con) throws Exception {
        con.rollback();
    }

    public void noTransaction(Connection con) throws Exception {
        con.prepareStatement("SELECT 1 FROM CLIENTI");
    }

    public void viaDao(Connection con) throws Exception {
        con.setAutoCommit(false);
        new Dao().save(con);
        con.commit();
    }
}
""",
    JAVA + "p/Dao.java": "package p;\n\nimport java.sql.Connection;\n\npublic class Dao {\n    public void save(Connection con) throws Exception {\n"
                         "        con.prepareStatement(\"INSERT INTO AUDIT_LOG (A) VALUES (?)\");\n"
                         "        con.prepareCall(\"{call PKG_Y.AUDIT(?)}\");\n    }\n}\n",
    JAVA + "p/Svc.java": """package p;

import java.sql.Connection;

public class Svc {
    public void run(Connection con) throws Exception {
        con.prepareStatement("SELECT A FROM EARLY_T");
        con.setAutoCommit(false);
        con.prepareStatement("UPDATE ORDINI SET X = 1");
        con.commit();
        new Notifier().send(con);
        new Inner().own(con);
        con.prepareStatement("DELETE FROM LATE_T");
    }

    public void nested(Connection con) throws Exception {
        con.setAutoCommit(false);
        con.prepareStatement("UPDATE ORD2 SET X = 1");
        new Inner().own(con);
        con.commit();
    }

    public void looped(Connection con) throws Exception {
        con.setAutoCommit(false);
        for (int i = 0; i < 10; i++) {
            con.prepareStatement("INSERT INTO BATCH_T (A) VALUES (?)");
            if (i % 5 == 0) {
                con.commit();
            }
        }
    }

    public void unbraced(Connection con) throws Exception {
        con.setAutoCommit(false);
        for (int i = 0; i < 3; i++) con.commit();
    }

    public void afterTheLoop(Connection con) throws Exception {
        con.setAutoCommit(false);
        for (int i = 0; i < 3; i++) {
            con.prepareStatement("INSERT INTO LOOP_T (A) VALUES (?)");
        }
        while (false) {
        }
        con.commit();
    }
}
""",
    JAVA + "p/Notifier.java": "package p;\n\nimport java.sql.Connection;\n\npublic class Notifier {\n    public void send(Connection con) throws Exception {\n"
                             "        con.prepareStatement(\"INSERT INTO NOTIFICHE (A) VALUES (?)\");\n    }\n}\n",
    JAVA + "p/Inner.java": "package p;\n\nimport java.sql.Connection;\n\npublic class Inner {\n    public void own(Connection con) throws Exception {\n"
                          "        con.setAutoCommit(false);\n        con.prepareStatement(\"UPDATE OTHER_T SET A = 1\");\n        con.commit();\n    }\n}\n",
    JAVA + "p/batch/Job.java": "package p.batch;\n\npublic class Job {\n    public static void main(String[] args) {\n"
                               "        new p.Worker().go();\n    }\n}\n",
    JAVA + "p/batch/NoMain.java": "package p.batch;\n\npublic class NoMain {\n    public void main2() { }\n}\n",
    JAVA + "p/Worker.java": "package p;\n\npublic class Worker {\n    public void go() { }\n}\n",
    JAVA + "p/Direct.java": "package p;\n\npublic class Direct {\n    public static void main(String[] args) { }\n}\n",
    "batch/crontab": "# Rif. ultima modifica: T-1\n# a comment\nSHELL=/bin/sh\nMAILTO=x@example.com\n"
                     "0 23 * * 1-5 /opt/app/batch/run.sh >> /var/log/x 2>&1\n"
                     "*/5 * * * * /opt/app/batch/missing.sh\n"
                     "# 30 1 * * * /opt/app/batch/commented.sh\n"
                     "15 4 * * * java -cp /opt/a.jar p.Direct\n",
    "batch/run.sh": "#!/bin/sh\n# the class p.batch.NoMain is not run here\njava -cp x.jar p.batch.Job \"$1\"\n",
}


def _build_repo(tmp_path_factory, git_run, name: str, files: dict[str, str]) -> BackendResult:
    repo = tmp_path_factory.mktemp(name)
    git_run(repo, "init", "-q")
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_bytes(text.encode("utf-8"))
    git_run(repo, "add", "-A", date=DATE)
    git_run(repo, "commit", "-q", "-m", "c1", date=DATE)
    with RepoSnapshot(repo, git_run(repo, "rev-parse", "HEAD")) as snapshot:
        return extract_backend(snapshot, REPO, inventory_rows(snapshot, REPO, {}))


@pytest.fixture(scope="module")
def txjobs(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-txjobs", TX_JOBS)


def _tx(result: BackendResult) -> dict[str, dict]:
    return {row["method"]: row for row in result.tx}


def test_tx_boundary_single_commit_with_writes(txjobs):
    row = _tx(txjobs)["M:p.Tx#single/1"]
    assert list(row) == [
        "method", "path", "begin_line", "commit_lines", "rollback_lines", "writes", "reads", "calls", "nested_boundaries",
        "single_transaction",
    ]
    assert row["path"] == "@r/src/main/java/p/Tx.java"
    assert (row["begin_line"], row["commit_lines"], row["rollback_lines"]) == (7, [12], [])
    assert (row["writes"], row["reads"], row["calls"]) == (["FATTURE", "ORDINI"], ["CLIENTI"], ["PKG_X.PROC"])
    assert row["single_transaction"] is True
    assert [r["method"] for r in txjobs.tx] == sorted(r["method"] for r in txjobs.tx)
    assert "M:p.Tx#noTransaction/1" not in _tx(txjobs)  # no begin, commit or rollback: not a boundary
    via = _tx(txjobs)["M:p.Tx#viaDao/1"]  # the SQL of a callee that gets the connection runs in the transaction
    assert (via["writes"], via["calls"], via["single_transaction"]) == (["AUDIT_LOG"], ["PKG_Y.AUDIT"], True)


def test_tx_boundary_flags_an_intermediate_commit(txjobs):
    row = _tx(txjobs)["M:p.Tx#split/1"]
    assert (row["begin_line"], row["commit_lines"], row["rollback_lines"]) == (16, [18, 20], [21])
    assert row["single_transaction"] is False and row["writes"] == ["TMP_X", "TMP_Y"]
    bare = _tx(txjobs)["M:p.Tx#rollbackOnly/1"]
    assert (bare["begin_line"], bare["commit_lines"], bare["rollback_lines"]) == (None, [], [25])
    assert bare["single_transaction"] is False


def test_cron_job_launches_the_main_through_the_script(txjobs):
    jobs = {job["id"]: job for job in txjobs.jobs["jobs"]}
    assert set(jobs) == {"JOB:cron:run.sh", "JOB:cron:missing.sh", "JOB:cron:java"}  # env lines and comments make none
    job = jobs["JOB:cron:run.sh"]
    assert list(job) == ["id", "scheduler", "schedule", "command", "line", "source", "script", "launches"]
    assert (job["scheduler"], job["schedule"], job["line"]) == ("cron", "0 23 * * 1-5", 5)
    assert job["command"] == "/opt/app/batch/run.sh >> /var/log/x 2>&1"
    assert (job["source"], job["script"]) == ("@r/batch/crontab", "@r/batch/run.sh")
    assert job["launches"] == ["p.batch.Job"]  # p.batch.NoMain has no main: not launched
    assert jobs["JOB:cron:missing.sh"]["script"] is None and jobs["JOB:cron:missing.sh"]["launches"] == []
    assert jobs["JOB:cron:java"]["launches"] == ["p.Direct"]  # the command itself names the class
    entry = {item["method"]: item for item in txjobs.jobs["entry_points"]}
    assert entry["M:p.batch.Job#main/1"] == {
        "type": "p.batch.Job", "method": "M:p.batch.Job#main/1", "launched_by": ["JOB:cron:run.sh"],
    }
    assert set(entry) == {"M:p.batch.Job#main/1", "M:p.Direct#main/1"}
    schedules = [e for e in txjobs.edges if e.rel == "SCHEDULES"]
    assert [(e.src, e.dst, e.confidence, e.evidence) for e in schedules] == [
        ("JOB:cron:run.sh", "F:@r/batch/run.sh", "1.0", "@r/batch/crontab#L5")
    ]
    assert ("F:@r/batch/run.sh", "M:p.batch.Job#main/1", "0.9", "@r/batch/run.sh#L3") in {
        (e.src, e.dst, e.confidence, e.evidence) for e in txjobs.edges if e.rel == "CALLS"
    }
    node = next(n for n in txjobs.nodes if n.id == "JOB:cron:run.sh")
    assert (node.kind, node.path, node.line) == ("job", "batch/crontab", 5)
    assert dangling_targets(txjobs.nodes, txjobs.edges) == []


REFLECT = {
    JAVA + "p/Main.java": """package p;

import java.util.Properties;
import p.fmt.Fmt;
import p.fmt.Plain;

public class Main {
    public static void main(String[] args) {
        Fmt f = new Plain();
        f.format();
        new Loader().load(new Properties());
    }
}
""",
    JAVA + "p/Loader.java": """package p;

import java.util.Properties;

public class Loader {
    public Object load(Properties props) throws Exception {
        Class<?> c = Class.forName(props.getProperty("fmt.class"));
        Class.forName("oracle.jdbc.OracleDriver");
        return c.newInstance();
    }
}
""",
    JAVA + "p/fmt/Fmt.java": "package p.fmt;\n\npublic interface Fmt {\n    void format();\n}\n",
    JAVA + "p/fmt/Plain.java": "package p.fmt;\n\npublic class Plain implements Fmt {\n    public void format() { }\n}\n",
    JAVA + "p/fmt/Other.java": "package p.fmt;\n\npublic class Other implements Fmt {\n    public void format() { }\n}\n",
    JAVA + "p/fmt/Legacy.java": "package p.fmt;\n\npublic class Legacy implements Fmt {\n    public void format() { }\n}\n",
    JAVA + "p/Orphan.java": "package p;\n\npublic class Orphan {\n    public void lost() { }\n}\n",
    "src/main/resources/app.properties": "# Rif. ultima modifica: T-2\nfmt.class=p.fmt.Legacy\ndb.driver=oracle.jdbc.OracleDriver\n",
}
UNRESOLVED = {
    JAVA + "p/Main.java": "package p;\n\npublic class Main {\n    public static void main(String[] args) throws Exception {\n"
                          "        String name = args[0];\n        Class.forName(name);\n    }\n}\n",
    JAVA + "p/Orphan.java": "package p;\n\npublic class Orphan {\n}\n",
}


@pytest.fixture(scope="module")
def reflect(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-reflect", REFLECT)


@pytest.fixture(scope="module")
def unresolved(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-unresolved", UNRESOLVED)


def _dead(result: BackendResult) -> dict[str, dict]:
    return {row["symbol"]: row for row in result.dead}


def test_reflection_via_properties_reaches_the_class(reflect):
    reflected = [e for e in reflect.edges if e.confidence == "0.5"]
    assert [(e.src, e.dst, e.rel, e.evidence) for e in reflected] == [
        ("M:p.Loader#load/1", "M:p.fmt.Legacy#<init>/0", "CALLS", "@r/src/main/java/p/Loader.java#L7")
    ]  # the literal oracle.jdbc.OracleDriver and db.driver name no type of the repo: no edge
    assert reflect.report["calls"]["by_confidence"]["0.5"] == 1
    legacy = _dead(reflect)["T:p.fmt.Legacy"]
    assert list(legacy) == [
        "symbol", "kind", "path", "static_referrers", "statically_reachable_from", "runtime_hits_90d", "reflection_risk",
        "reflection_evidence",
    ]
    assert (legacy["kind"], legacy["path"]) == ("type", "@r/src/main/java/p/fmt/Legacy.java")
    assert legacy["statically_reachable_from"] == "M:p.Main#main/1"  # through the 0.5 edge
    assert (legacy["reflection_risk"], legacy["runtime_hits_90d"], legacy["static_referrers"]) == ("high", "n/a", "")
    assert legacy["reflection_evidence"] == (
        "@r/src/main/java/p/Loader.java#L7;@r/src/main/resources/app.properties#L2"
    )


def test_unresolvable_forname_gives_medium_risk(unresolved):
    orphan = _dead(unresolved)["T:p.Orphan"]
    assert (orphan["reflection_risk"], orphan["statically_reachable_from"]) == ("medium", "none")
    assert orphan["reflection_evidence"] == "@r/src/main/java/p/Main.java#L6"  # the Class.forName that resolves to nothing
    assert unresolved.report["calls"]["unresolved"] == 1 and not [e for e in unresolved.edges if e.confidence == "0.5"]


def test_entry_points_and_strongly_reached_types_are_not_candidates(reflect):
    dead = _dead(reflect)
    # Main is an entry point; Plain is built with new; Fmt is called through; Loader is called from main
    assert set(dead) == {"T:p.fmt.Legacy", "T:p.fmt.Other", "T:p.Orphan"}
    other = dead["T:p.fmt.Other"]  # R52: it only implements a reached interface, a weak step: a candidate, broadly reached
    assert (other["statically_reachable_from"], other["reflection_risk"], other["reflection_evidence"]) == (
        "M:p.Main#main/1", "low", ""
    )
    assert dead["T:p.Orphan"]["reflection_risk"] == "low" and dead["T:p.Orphan"]["statically_reachable_from"] == "none"
    assert dead["T:p.Orphan"]["reflection_evidence"] == "" and dead["T:p.Orphan"]["static_referrers"] == ""
    assert [row["symbol"] for row in reflect.dead] == sorted(row["symbol"] for row in reflect.dead)


SCHEDULING_EDGES = {
    JAVA + "p/Bean.java": "package p;\n\npublic class Bean {\n    public String name() {\n        return new Helper().text();\n    }\n}\n",
    JAVA + "p/Helper.java": "package p;\n\npublic class Helper {\n    public String text() { return \"x\"; }\n}\n",
    JAVA + "p/Dead.java": "package p;\n\npublic class Dead {\n}\n",
    "web/page.jsp": "<%@ page import=\"p.Bean\" %>\n<html><body><%= new Bean().name() %></body></html>\n",
    "ops/crontab": "0 1 * * * /opt/x/a.sh\n0 2 * * * /opt/x/a.sh --again\n",
}


@pytest.fixture(scope="module")
def scheduling_edges(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-sched-edges", SCHEDULING_EDGES)


def test_a_jsp_is_an_entry_point_for_the_types_it_imports(scheduling_edges):
    assert [row["symbol"] for row in scheduling_edges.dead] == ["T:p.Dead"]  # Bean by the page import, Helper through Bean
    assert scheduling_edges.dead[0]["statically_reachable_from"] == "none"


def test_two_cron_lines_with_the_same_command_name_get_the_line_in_the_id(scheduling_edges):
    jobs = scheduling_edges.jobs["jobs"]
    assert [(job["id"], job["line"], job["script"]) for job in jobs] == [
        ("JOB:cron:a.sh#L1", 1, None), ("JOB:cron:a.sh#L2", 2, None)
    ]
    assert len({node.id for node in scheduling_edges.nodes if node.kind == "job"}) == 2


DISPATCH = {
    JAVA + "p/Main.java": "package p;\n\npublic class Main {\n    public static void main(String[] args) {\n"
                          "        I i = new ImplA();\n        i.run();\n        Color c = Color.RED;\n        Mode m = Mode.A;\n    }\n\n    enum Mode {\n        A\n    }\n}\n",
    JAVA + "p/I.java": "package p;\n\npublic interface I {\n    void run();\n}\n",
    JAVA + "p/ImplA.java": "package p;\n\npublic class ImplA implements I {\n    public void run() { }\n}\n",
    JAVA + "p/ImplB.java": "package p;\n\npublic class ImplB implements I {\n    public void run() { }\n}\n",
    JAVA + "p/ImplC.java": "package p;\n\n@Service\npublic class ImplC implements I {\n    public void run() { }\n}\n",
    JAVA + "p/Color.java": "package p;\n\npublic enum Color {\n    RED\n}\n",
}


@pytest.fixture(scope="module")
def dispatch(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-dispatch", DISPATCH)


def test_dispatch_is_a_weak_step_and_new_is_a_strong_one(dispatch):
    dead = _dead(dispatch)
    # I is called from main; ImplA is built with new there; Color is only named (a strong import of a reached file);
    # Main.Mode is a nested enum of a reached file (CONTAINS)
    assert set(dead) == {"T:p.ImplB", "T:p.ImplC"}
    impl_b = dead["T:p.ImplB"]  # no new: reached only by dispatch through I
    assert (impl_b["statically_reachable_from"], impl_b["reflection_risk"], impl_b["reflection_evidence"]) == (
        "M:p.Main#main/1", "low", ""
    )
    assert impl_b["static_referrers"] == ""


def test_a_container_annotation_makes_the_risk_medium_and_is_named_in_the_evidence(dispatch):
    impl_c = _dead(dispatch)["T:p.ImplC"]
    assert (impl_c["reflection_risk"], impl_c["statically_reachable_from"]) == ("medium", "M:p.Main#main/1")
    assert impl_c["reflection_evidence"] == "annotation:Service @r/src/main/java/p/ImplC.java#L3"  # the annotation line, not the header


def test_tx_footprint_stops_at_the_last_commit_and_the_opening(txjobs):
    row = _tx(txjobs)["M:p.Svc#run/1"]
    # EARLY_T is read before the opening, LATE_T is deleted after the commit, Notifier.send and Inner.own are called after it
    assert (row["begin_line"], row["commit_lines"]) == (8, [10])
    assert (row["writes"], row["reads"], row["nested_boundaries"]) == (["ORDINI"], [], [])
    assert row["single_transaction"] is True


def test_a_nested_boundary_is_listed_not_followed_and_breaks_atomicity(txjobs):
    row = _tx(txjobs)["M:p.Svc#nested/1"]
    assert row["nested_boundaries"] == ["M:p.Inner#own/1"]  # Inner.own opens and commits a transaction of its own
    assert row["writes"] == ["ORD2"]  # OTHER_T belongs to the nested transaction
    assert row["single_transaction"] is False
    assert _tx(txjobs)["M:p.Inner#own/1"]["writes"] == ["OTHER_T"]  # and it is a boundary of its own


def test_a_commit_in_a_loop_is_not_a_single_transaction(txjobs):
    assert _tx(txjobs)["M:p.Svc#looped/1"]["single_transaction"] is False  # commit every N rows
    assert _tx(txjobs)["M:p.Svc#unbraced/1"]["single_transaction"] is False  # for (..) con.commit();
    after = _tx(txjobs)["M:p.Svc#afterTheLoop/1"]
    assert (after["single_transaction"], after["writes"]) == (True, ["LOOP_T"])  # loops that end before the commit do not count


# ---------------------------------------------------------------------------
# final-review wave (I2): a literal joined across `;` only when the receiver is the same
# ---------------------------------------------------------------------------


def _groups(source: str) -> list[str]:
    return [value for _offset, value in string_groups(source, source, 0, len(source))]


def _reads_of(source: str) -> list[str]:
    return [table for value in _groups(source) for table in sql_uses(value)[0]]


@pytest.mark.parametrize(
    "source",
    [
        'sb.append("SELECT a FROM ORDERS"); log.append("loaded from cache");',
        'String q = "SELECT a FROM ORDERS"; msg += "loaded from cache";',
        'String q = "SELECT a FROM ORDERS"; msg = msg + "loaded from cache";',
        'String q = "SELECT a FROM ORDERS"; q = other + "loaded from cache";',
        'run("SELECT a FROM ORDERS"); sb.append("loaded from cache");',
        'sb.append("SELECT a FROM ORDERS").append(" WHERE 1 = 1"); log.append("loaded from cache");',
    ],
)
def test_literals_of_two_unrelated_receivers_are_not_one_statement(source):
    assert "CACHE" not in _reads_of(source) and _reads_of(source) == ["ORDERS"]
    assert len(_groups(source)) >= 2


@pytest.mark.parametrize(
    "source",
    [
        'sb.append("SELECT a "); sb.append("FROM ORDERS");',
        'this.sb.append("SELECT a "); this.sb.append("FROM ORDERS");',
        'sb.append("SELECT a ").append("x "); sb.append("FROM ORDERS");',
        'String q = "SELECT a "; q += "FROM ORDERS";',
        'String q = "SELECT a "; q = q + "FROM ORDERS";',
        'q = prefix + "SELECT a "; q += "FROM ORDERS";',
        'StringBuilder sb = new StringBuilder("SELECT a "); sb.append("FROM ORDERS");',
    ],
)
def test_literals_of_one_receiver_across_statements_are_still_one_statement(source):
    assert _reads_of(source) == ["ORDERS"] and len(_groups(source)) == 1


def test_a_chain_is_joined_but_the_next_receiver_is_not():
    source = 'sb.append("SELECT a ").append("FROM ORDERS"); log.append("from cache"); log.append("x");'
    assert _groups(source) == ["SELECT a  FROM ORDERS", "from cache x"]


SECRET_CRON = {
    JAVA + "p/Main.java": "package p;\n\npublic class Main {\n    public static void main(String[] args) { }\n}\n",
    "ops/crontab": "0 2 * * * PGPASSWORD=Sup3rS3cret /opt/x/run.sh --password=Hunter2xx --user=bob\n"
                   "30 3 * * * /opt/x/other.sh --token=Hunter2xx\n",
}


@pytest.fixture(scope="module")
def secretcron(tmp_path_factory, git_run) -> BackendResult:
    return _build_repo(tmp_path_factory, git_run, "backend-secretcron", SECRET_CRON)


def test_the_command_of_a_job_is_redacted_but_its_schedule_and_id_are_not(secretcron):
    jobs = {job["id"]: job for job in secretcron.jobs["jobs"]}
    assert set(jobs) == {"JOB:cron:run.sh", "JOB:cron:other.sh"}  # the id comes from the first non-assignment word
    run, other = jobs["JOB:cron:run.sh"], jobs["JOB:cron:other.sh"]
    assert run["command"] == "PGPASSWORD=‹SECRET#1› /opt/x/run.sh --password=‹SECRET#2› --user=bob"
    assert other["command"] == "/opt/x/other.sh --token=‹SECRET#2›"  # the same value is the same placeholder
    assert (run["schedule"], other["schedule"]) == ("0 2 * * *", "30 3 * * *")
    assert not any(leak in json.dumps(secretcron.jobs, ensure_ascii=False) for leak in ("Sup3rS3cret", "Hunter2xx"))
