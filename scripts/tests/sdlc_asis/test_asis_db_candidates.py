"""Plan 04a, Task 12 - phase 2, foreign-key candidates (``db_candidates``): the signals, the pruning and the order.

The demo is read the way production reads it (``parse_ddl`` on its DDL, ``code_joins`` on its Java statements); the ten
candidates of the plan are pinned with their exact signals, the others (16 expected false positives) are only counted. The
synthetic cases parse small DDL texts with invented names.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import time
from pathlib import Path

import pytest

from sdlc_asis import db_candidate_index, db_candidates, db_relations
from sdlc_asis.backend import SqlStatement, sql_statements_of
from sdlc_asis.db_candidates import (
    GENERIC_TOKENS, SIGNALS, WEIGHTS, Candidate, candidates, candidates_text, candidates_with_cuts, in_claim_grammar, name_tokens,
)
from sdlc_asis.db_code import JoinEvidence, code_joins
from sdlc_asis.db_ddl import DdlFile, DdlResult, parse_ddl
from sdlc_asis.db_model import Column, Constraint, ForeignKey, SchemaModel, Table
from sdlc_asis.db_orm_model import OrmRelation
from sdlc_asis.db_plsql import parse_plsql
from sdlc_asis.db_probes import ProbeResult
from sdlc_asis.java import parse_java
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
CODE = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "code"
REPO = "of-legacy"
DDL_PATH = "db/ddl/01_tabelle.sql"
PACKAGE_SQL = "db/plsql/pkg_fatturazione.sql"
ORDER_DAO = "be/src/main/java/it/demo/of/ordini/OrderDao.java"
COD_CLI = "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"

# The ten candidates of the plan with their exact signals (R04a-76); the order is the one of SIGNALS.
TEN = {
    COD_CLI: ("join-in-code", "name-similar", "child-indexed", "type-exact"),
    "ORDINI.STATO=STATI_ORDINE.COD_STATO": ("comment-mention", "name-similar", "parent-name", "child-indexed", "type-exact"),
    "RIGHE_ORDINE.ID_ORDINE=ORDINI.ID_ORDINE": ("name-match", "parent-name", "child-indexed", "type-exact"),
    "RIGHE_ORDINE.ID_ART=ARTICOLI.ID_ARTICOLO": ("name-similar", "child-indexed", "type-exact"),
    "FATTURE.ID_CLIENTE=CLIENTI.ID_CLIENTE": ("name-match", "parent-name", "child-indexed", "type-exact"),
    "FATTURE.ID_ORDINE=ORDINI.ID_ORDINE": ("name-match", "parent-name", "child-indexed", "type-exact"),
    "RIGHE_FATTURA.ID_FATTURA=FATTURE.ID_FATTURA": ("name-match", "parent-name", "child-indexed", "type-exact"),
    "RIGHE_FATTURA.ID_ARTICOLO=ARTICOLI.ID_ARTICOLO": ("name-match", "parent-name", "type-exact"),
    "ORD_STORICO_2009.ID_ORDINE=ORDINI.ID_ORDINE": ("name-match", "parent-name", "type-exact", "pk-to-pk"),
    "RIGHE_ORDINE.ID_ORDINE=ORD_STORICO_2009.ID_ORDINE": ("name-match", "child-indexed", "type-exact"),
}
NOT_POSITIVE = {  # the five that never go to the model: id -> score
    "FATTURE.ID_FATTURA=RIGHE_FATTURA.ID_RIGA_FAT": -5,
    "ORDINI.ID_ORDINE=ORD_STORICO_2009.ID_ORDINE": -5,
    "RIGHE_ORDINE.ID_RIGA=RIGHE_FATTURA.ID_RIGA_FAT": -15,
    "RIGHE_FATTURA.ID_RIGA_FAT=RIGHE_ORDINE.ID_RIGA": -15,
    "RIGHE_FATTURA.ID_RIGA_FAT=FATTURE.ID_FATTURA": -15,
}


def ddl_of(text: str, *, path: str = "db/a.sql", repo: str = "r") -> DdlResult:
    return parse_ddl([DdlFile(repo, path, normalize_text(text.encode("utf-8")), "code")])


def found(text: str, joins=(), orm=(), probes=None, **keywords) -> dict[str, Candidate]:
    """The candidates of a DDL text by id."""
    ddl = ddl_of(text)
    items = candidates(ddl.schema, ddl.comment_blocks, list(joins), list(orm), probes or {}, **keywords)
    return {item.id: item for item in items}


# ---------------------------------------------------------------------------
# the demo
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo_ddl() -> DdlResult:
    return ddl_of((CODE / DDL_PATH).read_bytes().decode("utf-8"), path=DDL_PATH, repo=REPO)


@pytest.fixture(scope="module")
def demo_joins() -> list[JoinEvidence]:
    files = [
        parse_java(path.relative_to(CODE).as_posix(), normalize_text(path.read_bytes())) for path in sorted(CODE.rglob("*.java"))
    ]
    statements: list[SqlStatement] = sql_statements_of(files, REPO)
    package = normalize_text((CODE / PACKAGE_SQL).read_bytes())
    plsql = parse_plsql(parse_ddl([DdlFile(REPO, PACKAGE_SQL, package, "code")]).statements)
    return code_joins(statements, plsql.statements)


@pytest.fixture(scope="module")
def demo(demo_ddl, demo_joins) -> list[Candidate]:
    return candidates(demo_ddl.schema, demo_ddl.comment_blocks, demo_joins, [], {})


def test_the_signals_and_their_weights_are_the_table_of_the_plan() -> None:
    assert list(WEIGHTS.items()) == [
        ("orm-declared", 40), ("join-in-code", 30), ("probe-clean", 30), ("comment-mention", 20), ("name-match", 20),
        ("name-similar", 10), ("parent-name", 10), ("child-indexed", 10), ("type-exact", 5), ("pk-to-pk", -30),
        ("probe-orphans", -50),
    ]
    assert SIGNALS == tuple(WEIGHTS) and len(SIGNALS) == 11
    assert set(WEIGHTS) == set(db_relations.SIGNALS) and SIGNALS == db_relations.SIGNALS
    assert GENERIC_TOKENS == {"COD", "CODE", "NUM", "NBR", "KEY", "REF", "SEQ", "IDX", "FLG", "FLAG"}


def test_the_tokens_of_a_name_drop_the_short_the_numeric_and_the_generic_ones() -> None:
    assert name_tokens("COD_CLI") == ("CLI",)
    assert name_tokens("ID_ARTICOLO") == ("ARTICOLO",)
    assert name_tokens("ORD_STORICO_2009") == ("ORD", "STORICO")
    assert name_tokens("NUM_FLG_REF") == () and name_tokens("ID") == () and name_tokens("") == ()
    assert name_tokens("A$BCD#EFG") == ("BCD", "EFG")  # the three separators
    assert name_tokens("ID_CLI_CLI") == ("CLI",)  # a token once
    assert name_tokens("id_cliente") == ("CLIENTE",)


def test_the_demo_has_the_ten_candidates_of_the_plan_with_exactly_their_signals(demo) -> None:
    by_id = {item.id: item for item in demo}
    for ident, signals in TEN.items():
        assert by_id[ident].signals == signals, ident
        assert by_id[ident].score == sum(WEIGHTS[name] for name in signals), ident


def test_the_demo_has_twenty_six_candidates_and_five_of_them_never_reach_the_model(demo) -> None:
    assert len(demo) == 26 and len({item.id for item in demo}) == 26
    assert {item.id: item.score for item in demo if item.score <= 0} == NOT_POSITIVE
    assert sum(1 for item in demo if item.score > 0) == 21
    assert all(item.score == sum(WEIGHTS[name] for name in item.signals) for item in demo)
    assert all(item.signals == tuple(name for name in SIGNALS if name in item.signals) for item in demo)
    assert [(-item.score, item.id) for item in demo] == sorted((-item.score, item.id) for item in demo)
    assert demo[0].id == COD_CLI and demo[0].score == 55


def test_the_demo_false_positives_are_there_for_the_model_to_reject_and_the_families_that_must_miss_do(demo) -> None:
    ids = {item.id for item in demo}
    assert {"FATTURE.STATO_PAG=STATI_ORDINE.COD_STATO", "ORD_STORICO_2009.TOT_ORDINE=ORDINI.ID_ORDINE"} <= ids
    assert not [i for i in ids if i.startswith("AUDIT_EVENTI.ID_ENTITA=")]  # no candidate from ID_ENTITA
    assert "ORDINI.COD_CLI=STATI_ORDINE.COD_STATO" not in ids  # NUMBER against VARCHAR2: other families
    assert [i for i in ids if i.startswith("ORDINI.COD_CLI=")] == [COD_CLI]
    assert "RIGHE_ORDINE.NUM_RIGA=RIGHE_ORDINE.ID_RIGA" not in ids  # a self-reference with no strong signal
    assert not [item for item in demo if item.table == item.parent_table]
    assert all(len(item.columns) == 1 and len(item.parent_columns) == 1 for item in demo)


def test_the_join_of_the_code_gives_the_candidate_the_two_lines_of_its_statements_and_the_ddl_line(demo) -> None:
    item = next(item for item in demo if item.id == COD_CLI)
    java = f"@{REPO}/{ORDER_DAO}"
    assert {f"{java}#L29", f"{java}#L45"} <= set(item.evidence) and item.evidence[:2] == (f"{java}#L29", f"{java}#L45")  # joins first
    assert item.evidence[-1] == f"@{REPO}/{DDL_PATH}#L82"  # then the DDL line of the child column, on its own
    assert (item.table, item.columns, item.parent_table, item.parent_columns) == ("ORDINI", ("COD_CLI",), "CLIENTI", ("ID_CLIENTE",))
    other = next(item for item in demo if item.id == "ORDINI.STATO=STATI_ORDINE.COD_STATO")
    assert other.evidence == (f"@{REPO}/{DDL_PATH}#L86",)
    assert sum(1 for item in demo if "join-in-code" in item.signals) == 1


def test_the_database_of_a_candidate_is_the_one_of_its_child_table_or_the_default(demo_ddl) -> None:
    schema = demo_ddl.schema
    plain = candidates(schema, demo_ddl.comment_blocks, [], [], {})
    assert {item.database for item in plain} == {""}
    named = candidates(schema, demo_ddl.comment_blocks, [], [], {}, default_database="OF_ORA")
    assert {item.database for item in named} == {"OF_ORA"} and len(named) == len(plain)
    tables = dict(schema.tables)
    tables["ORDINI"] = dataclasses.replace(tables["ORDINI"], database="OTHER")
    tables["CLIENTI"] = dataclasses.replace(tables["CLIENTI"], database="THIRD")
    mixed = {i.id: i for i in candidates(dataclasses.replace(schema, tables=tables), demo_ddl.comment_blocks, [], [], {})}
    assert mixed["ORDINI.STATO=STATI_ORDINE.COD_STATO"].database == "OTHER"  # the child names it, the parent has none: no conflict
    assert mixed["RIGHE_ORDINE.ID_ORDINE=ORDINI.ID_ORDINE"].database == ""
    assert COD_CLI not in mixed  # two named databases that differ: no pair (the names alone would give one)


def test_a_row_of_the_candidates_file_has_the_keys_of_the_plan_in_order(demo) -> None:
    lines = candidates_text(demo).splitlines()
    assert len(lines) == 26 and candidates_text(demo).endswith("\n") and "\r" not in candidates_text(demo)
    first = json.loads(lines[0])
    assert list(first) == ["id", "table", "columns", "parent_table", "parent_columns", "database", "score", "signals", "evidence"]
    assert first["id"] == COD_CLI and first["columns"] == ["COD_CLI"] and first["score"] == 55
    assert first["signals"] == list(TEN[COD_CLI]) and first["evidence"][0].endswith("OrderDao.java#L29")
    assert candidates_text([]) == ""
    assert [json.loads(line)["id"] for line in lines] == [item.id for item in demo]


def test_the_names_of_the_claim_grammar_are_upper_case_digits_underscore_dollar_and_hash(demo) -> None:
    assert all(in_claim_grammar(item) for item in demo)
    odd = dataclasses.replace(demo[0], table="ORDINI STORICI")
    assert not in_claim_grammar(odd)
    assert not in_claim_grammar(dataclasses.replace(demo[0], parent_columns=("ID cliente",)))
    assert not in_claim_grammar(dataclasses.replace(demo[0], columns=("COD_CLI", "x")))
    assert in_claim_grammar(dataclasses.replace(demo[0], table="2009_ORD$#"))


def test_the_candidates_do_not_depend_on_the_order_of_the_joins_and_are_a_pure_function(demo_ddl, demo_joins) -> None:
    schema, blocks = demo_ddl.schema, demo_ddl.comment_blocks
    first = candidates(schema, blocks, demo_joins, [], {})
    assert candidates(schema, blocks, list(reversed(demo_joins)), [], {}) == first
    assert candidates(schema, blocks, iter(demo_joins), iter([]), {}) == first  # any iterable
    assert candidates(schema, blocks, demo_joins, [], {}) == first
    assert isinstance(first[0], Candidate) and dataclasses.is_dataclass(first[0])
    with pytest.raises(dataclasses.FrozenInstanceError):
        first[0].score = 0  # type: ignore[misc]


def test_the_candidates_never_import_the_probes_at_run_time_and_the_probes_import_the_candidate() -> None:
    package = PLUGIN_ROOT / "scripts" / "sdlc_asis"

    def top_level(name: str) -> dict[str, set[str]]:
        tree = ast.parse((package / f"{name}.py").read_text("utf-8"))
        return {node.module: {alias.name for alias in node.names} for node in tree.body if isinstance(node, ast.ImportFrom) and node.level}

    assert "db_probes" not in top_level("db_candidates")
    assert top_level("db_probes")["db_candidates"] == {"Candidate"}
    guarded = [n for n in ast.parse((package / "db_candidates.py").read_text("utf-8")).body if isinstance(n, ast.If)]
    assert any("db_probes" in ast.dump(n) for n in guarded)  # ProbeResult is imported under TYPE_CHECKING


@pytest.mark.parametrize("name", ["db_candidates", "db_candidate_index", "db_probes", "db_candidate_files"])
def test_the_modules_of_the_candidates_stay_small(name) -> None:
    """A guard against a module that grows without being split; the ceiling is 450 lines, not the 400 of the target."""
    assert len((PLUGIN_ROOT / "scripts" / "sdlc_asis" / f"{name}.py").read_text("utf-8").splitlines()) < 450


# ---------------------------------------------------------------------------
# the rules, on small schemas
# ---------------------------------------------------------------------------

PARENT_CHILD = """
CREATE TABLE CLIENTI (ID_CLIENTE NUMBER(10) NOT NULL, CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE));
CREATE TABLE ORDINI (ID_ORDINE NUMBER(10) NOT NULL, ID_CLIENTE NUMBER(10), CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE){fk});
"""


def test_a_pair_the_ddl_already_declares_as_a_foreign_key_is_not_a_candidate() -> None:
    assert "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE" in found(PARENT_CHILD.format(fk=""))
    explicit = ", CONSTRAINT FK_O FOREIGN KEY (ID_CLIENTE) REFERENCES CLIENTI (ID_CLIENTE)"
    assert "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE" not in found(PARENT_CHILD.format(fk=explicit))
    implicit = ", CONSTRAINT FK_O FOREIGN KEY (ID_CLIENTE) REFERENCES CLIENTI"  # no column: the primary key of CLIENTI
    assert "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE" not in found(PARENT_CHILD.format(fk=implicit))
    disabled = explicit + " DISABLE"
    assert "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE" not in found(PARENT_CHILD.format(fk=disabled))


def test_a_pair_needs_the_same_family_of_type_and_a_date_has_none() -> None:
    text = """
    CREATE TABLE STATI (COD_STATO VARCHAR2(2) NOT NULL, CONSTRAINT PK_STATI PRIMARY KEY (COD_STATO));
    CREATE TABLE DOC (ID_DOC NUMBER(10) NOT NULL, COD_STATO NUMBER(2), STATO_TXT CHAR(2), STATO_DT DATE,
                      CONSTRAINT PK_DOC PRIMARY KEY (ID_DOC));
    CREATE TABLE RAWS (ID_RAW RAW(16) NOT NULL, CONSTRAINT PK_RAWS PRIMARY KEY (ID_RAW));
    CREATE TABLE REFS (ID_REF NUMBER(10), ID_RAW RAW(16), CONSTRAINT PK_REFS PRIMARY KEY (ID_REF));
    """
    ids = found(text)
    assert "DOC.COD_STATO=STATI.COD_STATO" not in ids  # the same name, NUMBER against VARCHAR2
    assert ids["DOC.STATO_TXT=STATI.COD_STATO"].signals == ("name-similar", "parent-name")  # CHAR and VARCHAR2: one family
    assert "DOC.STATO_DT=STATI.COD_STATO" not in ids and not [i for i in ids if i.startswith("DOC.STATO_DT")]
    assert "REFS.ID_RAW=RAWS.ID_RAW" in ids  # RAW is a family
    assert "REFS.ID_RAW=STATI.COD_STATO" not in ids


def test_a_view_is_neither_a_child_nor_a_parent() -> None:
    schema = ddl_of(PARENT_CHILD.format(fk="")).schema
    assert candidates(schema, {}, [], [], {})  # as tables there are candidates
    tables = {name: dataclasses.replace(table, kind="view") for name, table in schema.tables.items()}
    assert candidates(dataclasses.replace(schema, tables=tables), {}, [], [], {}) == []


SELF = """
-- ID_EMP_PADRE punta a EMP.ID_EMP
CREATE TABLE EMP (ID_EMP NUMBER(10) NOT NULL, ID_EMP_PADRE NUMBER(10), CONSTRAINT PK_EMP PRIMARY KEY (ID_EMP));
"""
SELF_ID = "EMP.ID_EMP_PADRE=EMP.ID_EMP"


def test_a_self_reference_needs_a_strong_signal_and_never_a_column_with_itself() -> None:
    plain = "CREATE TABLE EMP (ID_EMP NUMBER(10) NOT NULL, ID_EMP_PADRE NUMBER(10), CONSTRAINT PK_EMP PRIMARY KEY (ID_EMP));"
    assert found(plain) == {}  # name-similar only: not enough
    join = JoinEvidence("EMP", "ID_EMP", "EMP", "ID_EMP_PADRE", "r", "src/Emp.java", 7)
    with_join = found(plain, joins=[join])
    assert list(with_join) == [SELF_ID] and with_join[SELF_ID].signals == ("join-in-code", "name-similar", "type-exact")
    with_comment = found(SELF)
    assert list(with_comment) == [SELF_ID] and with_comment[SELF_ID].signals == ("comment-mention", "name-similar", "type-exact")
    relation = OrmRelation("EMP", ("ID_EMP_PADRE",), "EMP", ("ID_EMP",), "r", "src/Emp.java", 9, "jpa")
    with_orm = found(plain, orm=[relation])
    assert with_orm[SELF_ID].signals == ("orm-declared", "name-similar", "type-exact")
    same_column = JoinEvidence("EMP", "ID_EMP", "EMP", "ID_EMP", "r", "src/Emp.java", 7)
    assert found(plain, joins=[same_column]) == {}


def test_a_join_or_a_comment_between_columns_of_different_families_is_no_candidate() -> None:
    text = """
    -- RIF punta a ID_CLIENTE di CLIENTI
    CREATE TABLE DOC (ID_DOC NUMBER(10) NOT NULL, RIF VARCHAR2(10), NUM_X NUMBER(10), CONSTRAINT PK_DOC PRIMARY KEY (ID_DOC));
    CREATE TABLE CLIENTI (ID_CLIENTE NUMBER(10) NOT NULL, CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE));
    """
    join = JoinEvidence("DOC", "RIF", "CLIENTI", "ID_CLIENTE", "r", "b/D.java", 3)
    assert found(text, joins=[join]) == {}  # VARCHAR2 against NUMBER: the comment and the join cannot make it a pair
    dated = text.replace("RIF VARCHAR2(10)", "RIF DATE")
    assert found(dated, joins=[join]) == {}  # a date is no family at all


def test_a_parent_key_is_a_single_column_primary_key_unique_constraint_or_unique_index() -> None:
    text = """
    CREATE TABLE PADRE (ID_PADRE NUMBER(5) NOT NULL, COD_UQ NUMBER(5), COD_IX NUMBER(5), COD_NOUNIQUE NUMBER(5),
                        COD_DUE NUMBER(5), COD_TRE NUMBER(5), CONSTRAINT PK_PADRE PRIMARY KEY (ID_PADRE),
                        CONSTRAINT UQ_PADRE UNIQUE (COD_UQ), CONSTRAINT UQ_DUE UNIQUE (COD_DUE, COD_TRE));
    CREATE UNIQUE INDEX UX_PADRE ON PADRE (COD_IX);
    CREATE INDEX IX_PADRE ON PADRE (COD_NOUNIQUE);
    CREATE TABLE FIGLIO (ID_FIGLIO NUMBER(5) NOT NULL, RIF_UQ NUMBER(5), RIF_IX NUMBER(5), RIF_NOUNIQUE NUMBER(5), RIF_DUE NUMBER(5),
                         CONSTRAINT PK_FIGLIO PRIMARY KEY (ID_FIGLIO));
    """

    def join(column: str, key: str) -> JoinEvidence:
        return JoinEvidence("FIGLIO", column, "PADRE", key, "r", "b/F.java", 5)

    ids = found(text, joins=[join("RIF_UQ", "COD_UQ"), join("RIF_IX", "COD_IX"), join("RIF_NOUNIQUE", "COD_NOUNIQUE"), join("RIF_DUE", "COD_DUE")])
    assert set(ids) == {"FIGLIO.RIF_UQ=PADRE.COD_UQ", "FIGLIO.RIF_IX=PADRE.COD_IX"}  # not a plain index, not half of a pair


def test_a_foreign_key_that_names_no_parent_column_is_resolved_to_the_primary_key_of_its_parent() -> None:
    schema = ddl_of(PARENT_CHILD.format(fk="")).schema
    tables = dict(schema.tables)
    tables["ORDINI"] = dataclasses.replace(tables["ORDINI"], foreign_keys=(ForeignKey(None, ("ID_CLIENTE",), "CLIENTI", (), "ENABLED"),))
    assert candidates(dataclasses.replace(schema, tables=tables), {}, [], [], {}) == []
    assert [c.id for c in candidates(schema, {}, [], [], {})] == ["ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE"]


def test_pk_to_pk_needs_the_whole_key_on_both_sides() -> None:
    text = """
    CREATE TABLE PADRE (ID_PADRE NUMBER(5) NOT NULL, COD_UQ NUMBER(5), CONSTRAINT PK_PADRE PRIMARY KEY (ID_PADRE),
                        CONSTRAINT UQ_PADRE UNIQUE (COD_UQ));
    CREATE TABLE FIGLIO (ID_FIGLIO NUMBER(5) NOT NULL, CONSTRAINT PK_FIGLIO PRIMARY KEY (ID_FIGLIO));
    """
    ids = found(text, joins=[JoinEvidence("FIGLIO", "ID_FIGLIO", "PADRE", "COD_UQ", "r", "b/F.java", 5),
                             JoinEvidence("FIGLIO", "ID_FIGLIO", "PADRE", "ID_PADRE", "r", "b/F.java", 6)])
    assert ids["FIGLIO.ID_FIGLIO=PADRE.COD_UQ"].signals == ("join-in-code", "type-exact")  # the key of PADRE is not its primary key
    assert ids["FIGLIO.ID_FIGLIO=PADRE.ID_PADRE"].signals == ("join-in-code", "type-exact", "pk-to-pk")


def test_the_candidates_file_keeps_a_letter_that_is_not_ascii_as_it_is() -> None:
    item = Candidate("CITTÀ.X=Y.Z", "CITTÀ", ("X",), "Y", ("Z",), "", 5, ("name-match",), ())
    assert "CITTÀ" in candidates_text([item]) and "\\u" not in candidates_text([item])


def test_a_join_makes_a_candidate_in_both_orientations_when_both_sides_are_keys_and_only_toward_a_key() -> None:
    text = """
    CREATE TABLE ALFA (ID_A NUMBER(5) NOT NULL, NOTE_A NUMBER(5), CONSTRAINT PK_A PRIMARY KEY (ID_A));
    CREATE TABLE BETA (ID_B NUMBER(5) NOT NULL, NOTE_B NUMBER(5), CONSTRAINT PK_B PRIMARY KEY (ID_B));
    """
    both = found(text, joins=[JoinEvidence("ALFA", "ID_A", "BETA", "ID_B", "r", "x/A.java", 4)])
    assert set(both) == {"ALFA.ID_A=BETA.ID_B", "BETA.ID_B=ALFA.ID_A"}
    assert both["ALFA.ID_A=BETA.ID_B"].signals == ("join-in-code", "type-exact", "pk-to-pk")
    toward_key = found(text, joins=[JoinEvidence("ALFA", "NOTE_A", "BETA", "ID_B", "r", "x/A.java", 4)])
    assert set(toward_key) == {"ALFA.NOTE_A=BETA.ID_B"}  # NOTE_B is no key: nothing points at it
    assert found(text, joins=[JoinEvidence("ALFA", "NOTE_A", "BETA", "NOTE_B", "r", "x/A.java", 4)]) == {}
    unknown = JoinEvidence("ALFA", "ID_A", "ESTERNA", "ID_X", "r", "x/A.java", 4)
    assert found(text, joins=[unknown, JoinEvidence("ALFA", "NO_COL", "BETA", "ID_B", "r", "x/A.java", 4)]) == {}


def test_the_evidence_of_joins_and_orm_is_sorted_unique_and_followed_by_the_ddl_line_of_the_child() -> None:
    text = PARENT_CHILD.format(fk="")
    joins = [
        JoinEvidence("ORDINI", "ID_CLIENTE", "CLIENTI", "ID_CLIENTE", "r", "b/Two.java", 20),
        JoinEvidence("CLIENTI", "ID_CLIENTE", "ORDINI", "ID_CLIENTE", "r", "b/One.java", 9),
        JoinEvidence("CLIENTI", "ID_CLIENTE", "ORDINI", "ID_CLIENTE", "r", "b/One.java", 100),
        JoinEvidence("ORDINI", "ID_CLIENTE", "CLIENTI", "ID_CLIENTE", "r", "b/Two.java", 20),
    ]
    relation = OrmRelation("ORDINI", ("ID_CLIENTE",), "CLIENTI", ("ID_CLIENTE",), "r", "b/Order.java", 5, "jpa")
    item = found(text, joins=joins, orm=[relation])["ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE"]
    assert item.evidence == (  # one list sorted by (repo, path, line as a number), then the line of the child column
        "@r/b/One.java#L9", "@r/b/One.java#L100", "@r/b/Order.java#L5", "@r/b/Two.java#L20", "@r/db/a.sql#L3",
    )
    assert item.signals == ("orm-declared", "join-in-code", "name-match", "parent-name", "type-exact")


def test_an_orm_relation_is_a_candidate_with_no_other_signal_composite_ones_included() -> None:
    text = """
    CREATE TABLE RIGHE (ID_ORD NUMBER(10) NOT NULL, NUM_R NUMBER(4) NOT NULL, CONSTRAINT PK_RIGHE PRIMARY KEY (ID_ORD, NUM_R));
    CREATE TABLE NOTE (ID_NOTA NUMBER(10) NOT NULL, ID_ORD NUMBER(10), NUM_R NUMBER(4), RIF VARCHAR2(5),
                       CONSTRAINT PK_NOTE PRIMARY KEY (ID_NOTA));
    """
    composite = OrmRelation("NOTE", ("ID_ORD", "NUM_R"), "RIGHE", ("ID_ORD", "NUM_R"), "r", "b/Nota.java", 11, "hbm")
    odd = OrmRelation("NOTE", ("RIF",), "RIGHE", ("ID_ORD",), "r", "b/Nota.java", 12, "jpa")  # VARCHAR2 to NUMBER: declared anyway
    assert found(text) == {}  # no single-column key, no name in common: nothing without the mapping
    items = found(text, orm=[composite, odd])
    key = "NOTE.ID_ORD+NUM_R=RIGHE.ID_ORD+NUM_R"
    assert set(items) == {key, "NOTE.RIF=RIGHE.ID_ORD"}
    assert items[key].columns == ("ID_ORD", "NUM_R") and items[key].parent_columns == ("ID_ORD", "NUM_R")
    assert items[key].signals == ("orm-declared", "name-match", "type-exact") and items[key].score == 65
    assert items[key].evidence == ("@r/b/Nota.java#L11", "@r/db/a.sql#L3")
    assert items["NOTE.RIF=RIGHE.ID_ORD"].signals == ("orm-declared",) and items["NOTE.RIF=RIGHE.ID_ORD"].score == 40
    assert items["NOTE.RIF=RIGHE.ID_ORD"].evidence == ("@r/b/Nota.java#L12", "@r/db/a.sql#L3")


def test_an_orm_relation_that_cannot_be_grounded_in_the_schema_is_skipped() -> None:
    text = PARENT_CHILD.format(fk="")

    def rel(table="ORDINI", columns=("ID_CLIENTE",), parent="CLIENTI", pcols=("ID_CLIENTE",)):
        return OrmRelation(table, columns, parent, pcols, "r", "b/O.java", 3, "jpa")

    for bad in (rel(table="NOPE"), rel(parent="NOPE"), rel(columns=("NO_COL",)), rel(pcols=("NO_COL",)), rel(pcols=()),
                rel(columns=("ID_CLIENTE", "ID_ORDINE")), rel(columns=())):
        assert [i for i, c in found(text, orm=[bad]).items() if "orm-declared" in c.signals] == [], bad
    explicit = ", CONSTRAINT FK_O FOREIGN KEY (ID_CLIENTE) REFERENCES CLIENTI (ID_CLIENTE)"
    assert found(PARENT_CHILD.format(fk=explicit), orm=[rel()]) == {}  # the mapping repeats a declared foreign key


def test_a_comment_that_names_the_child_the_parent_and_its_key_as_whole_words_is_a_signal() -> None:
    base = """
    {above}CREATE TABLE DOC (ID_DOC NUMBER(10) NOT NULL, RIF NUMBER(10), CONSTRAINT PK_DOC PRIMARY KEY (ID_DOC));
    CREATE TABLE CLIENTI (ID_CLIENTE NUMBER(10) NOT NULL, CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE));
    {below}
    """
    target = "DOC.RIF=CLIENTI.ID_CLIENTE"
    block = found(base.format(above="-- RIF e un cliente: clienti.id_cliente\n", below=""))
    assert block[target].signals == ("comment-mention", "type-exact")  # no name signal at all, and the case is ignored
    on_column = found(base.format(above="", below="COMMENT ON COLUMN DOC.RIF IS 'RIF points to CLIENTI (ID_CLIENTE)';"))
    assert on_column[target].signals == ("comment-mention", "type-exact")
    on_table = found(base.format(above="", below="COMMENT ON TABLE DOC IS 'RIF -> ID_CLIENTE of CLIENTI';"))
    assert on_table[target].signals == ("comment-mention", "type-exact")
    for text in (
        "-- RIF e un cliente: clienti\n",  # no key
        "-- RIF punta a ID_CLIENTE\n",  # no parent table
        "-- clienti.id_cliente\n",  # no child column
        "-- RIFERIMENTO a clienti.id_cliente\n",  # RIFERIMENTO is not RIF
        "-- RIF a clienti.id_clientex\n",  # a part of a word is no mention
    ):
        assert target not in found(base.format(above=text, below="")), text
    assert target not in found(base.format(above="-- RIF e clienti.id_cliente\n\n", below=""))  # not right above the CREATE


def test_name_similar_uses_the_tokens_of_the_parent_table_when_its_key_has_no_core() -> None:
    text = """
    CREATE TABLE CLIENTI (ID NUMBER(10) NOT NULL, CONSTRAINT PK_CLIENTI PRIMARY KEY (ID));
    CREATE TABLE ORDINI (ID NUMBER(10) NOT NULL, CLIENTI_REF NUMBER(10), CONSTRAINT PK_ORDINI PRIMARY KEY (ID));
    """
    ids = found(text)
    assert ids["ORDINI.CLIENTI_REF=CLIENTI.ID"].signals == ("name-similar", "parent-name", "type-exact")
    assert ids["ORDINI.ID=CLIENTI.ID"].signals == ("name-match", "type-exact", "pk-to-pk")  # a name in common is a signal, not a proof
    assert "ORDINI.CLIENTI_REF=ORDINI.ID" not in ids


def test_a_child_is_indexed_when_it_leads_an_index_that_is_not_the_single_column_primary_key() -> None:
    text = """
    CREATE TABLE ALFA (ID_ALFA NUMBER(10) NOT NULL, CONSTRAINT PK_ALFA PRIMARY KEY (ID_ALFA));
    CREATE TABLE BETA (ID_BETA NUMBER(10) NOT NULL, ALFA_UNO NUMBER(10), ALFA_DUE NUMBER(10), ID_ALFA NUMBER(10),
                       CONSTRAINT PK_BETA PRIMARY KEY (ID_BETA));
    CREATE INDEX IX1 ON BETA (ALFA_UNO, ALFA_DUE);
    CREATE UNIQUE INDEX UX ON BETA (ID_BETA);
    CREATE TABLE GAMMA (ID_ALFA NUMBER(10) NOT NULL, CONSTRAINT PK_GAMMA PRIMARY KEY (ID_ALFA));
    CREATE UNIQUE INDEX UG ON GAMMA (ID_ALFA);
    """
    ids = found(text)
    assert "child-indexed" in ids["BETA.ALFA_UNO=ALFA.ID_ALFA"].signals
    assert "child-indexed" not in ids["BETA.ALFA_DUE=ALFA.ID_ALFA"].signals  # the second column of an index
    assert "child-indexed" not in ids["BETA.ID_ALFA=ALFA.ID_ALFA"].signals
    assert ids["GAMMA.ID_ALFA=ALFA.ID_ALFA"].signals == ("name-match", "parent-name", "type-exact", "pk-to-pk")


def test_the_type_is_exact_with_the_same_base_and_arguments_and_byte_or_char_do_not_count() -> None:
    text = """
    CREATE TABLE PAD (ID_PAD VARCHAR2(10 CHAR) NOT NULL, CONSTRAINT PK_PAD PRIMARY KEY (ID_PAD));
    CREATE TABLE FIG (ID_FIG NUMBER(5) NOT NULL, PAD_A VARCHAR2(10 BYTE), PAD_B VARCHAR2(10), PAD_C VARCHAR2(11),
                      PAD_D CHAR(10), CONSTRAINT PK_FIG PRIMARY KEY (ID_FIG));
    """
    ids = found(text)
    assert "type-exact" in ids["FIG.PAD_A=PAD.ID_PAD"].signals and "type-exact" in ids["FIG.PAD_B=PAD.ID_PAD"].signals
    assert "type-exact" not in ids["FIG.PAD_C=PAD.ID_PAD"].signals and "type-exact" not in ids["FIG.PAD_D=PAD.ID_PAD"].signals


def test_a_clean_probe_adds_thirty_and_orphans_take_fifty_and_a_probe_never_creates_a_candidate() -> None:
    text = PARENT_CHILD.format(fk="")
    ident = "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE"
    plain = found(text)[ident]
    assert plain.signals == ("name-match", "parent-name", "type-exact") and plain.score == 35

    def probe(**changes) -> dict[str, ProbeResult]:
        values = {"child_rows": 100, "child_nonnull": 90, "orphan_rows": 0, "parent_rows": 40, "parent_distinct": 40}
        return {ident: ProbeResult(ident, **{**values, **changes}, run_date="2026-12-31")}

    clean = found(text, probes=probe())[ident]
    assert clean.signals == ("probe-clean", "name-match", "parent-name", "type-exact") and clean.score == 65
    orphans = found(text, probes=probe(orphan_rows=2))[ident]
    assert orphans.signals == ("name-match", "parent-name", "type-exact", "probe-orphans") and orphans.score == -15
    assert found(text, probes=probe(child_nonnull=0))[ident].signals == plain.signals  # nothing was there to check
    assert found(text, probes=probe(parent_distinct=39))[ident].signals == plain.signals  # the key is not unique
    only = {"NOPE.X=NOPE.Y": ProbeResult("NOPE.X=NOPE.Y", 1, 1, 0, 1, 1, "2026-12-31")}
    assert set(found(text, probes=only)) == set(found(text))  # a result for what is no candidate is ignored


def test_the_ddl_line_of_the_child_is_given_only_for_a_column_the_ddl_declares() -> None:
    ddl = ddl_of(PARENT_CHILD.format(fk=""))
    schema = ddl.schema
    ident = "ORDINI.ID_CLIENTE=CLIENTI.ID_CLIENTE"

    def evidence(model: SchemaModel, **keywords) -> tuple[str, ...]:
        return next(c for c in candidates(model, {}, [], [], {}, **keywords) if c.id == ident).evidence

    assert evidence(schema) == ("@r/db/a.sql#L3",)
    only_catalog = dict(schema.tables)
    only_catalog["ORDINI"] = dataclasses.replace(only_catalog["ORDINI"], repo=None, path=None, line=None, source="catalog")
    assert evidence(dataclasses.replace(schema, tables=only_catalog)) == ()
    merged = dict(schema.tables)
    orders = merged["ORDINI"]
    columns = tuple(dataclasses.replace(c, line=999) if c.name == "ID_CLIENTE" else c for c in orders.columns)
    merged["ORDINI"] = dataclasses.replace(orders, columns=columns, source="ddl+catalog")
    model = dataclasses.replace(schema, tables=merged)
    assert evidence(model) == ()  # the merged model does not say which columns the DDL declared
    assert evidence(model, ddl_schema=schema) == ("@r/db/a.sql#L3",)  # the line is the one of the DDL, not the 999 of the export
    without = ddl_of(
        "CREATE TABLE ORDINI (ID_ORDINE NUMBER(10) NOT NULL, CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE));\n"
        "CREATE TABLE CLIENTI (ID_CLIENTE NUMBER(10) NOT NULL, CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE));"
    ).schema
    assert evidence(model, ddl_schema=without) == ()  # a column of the export alone: no DDL line to point at
    assert evidence(model, ddl_schema=SchemaModel()) == ()


def test_a_name_or_token_shared_by_too_many_parent_keys_says_nothing_unless_the_table_name_agrees(monkeypatch) -> None:
    monkeypatch.setattr(db_candidate_index, "MAX_SHARED_KEYS", 3)

    def schema_with(parents: int) -> str:
        text = "".join(
            f"CREATE TABLE PARENT{n} (KEYNAME NUMBER(5) NOT NULL, CONSTRAINT PK_P{n} PRIMARY KEY (KEYNAME));\n" for n in range(parents)
        )
        return text + "CREATE TABLE CHILD (ID_CHILD NUMBER(5) NOT NULL, KEYNAME NUMBER(5), CONSTRAINT PK_CHILD PRIMARY KEY (ID_CHILD));"

    assert found(schema_with(3))  # three parents: the name still counts
    assert found(schema_with(4)) == {}
    join = JoinEvidence("CHILD", "KEYNAME", "PARENT0", "KEYNAME", "r", "b/C.java", 8)
    strong = found(schema_with(4), joins=[join])
    assert set(strong) == {"CHILD.KEYNAME=PARENT0.KEYNAME"}  # a strong signal is not capped
    assert strong["CHILD.KEYNAME=PARENT0.KEYNAME"].signals == ("join-in-code", "name-match", "type-exact")


def _coded(n: int) -> str:
    """A table name whose first four letters encode ``n``: no two share a four-letter head (the parent-name rule)."""
    letters = []
    for _ in range(4):
        n, rest = divmod(n, 26)
        letters.append(chr(ord("A") + rest))
    return "".join(reversed(letters)) + "X"


def _guid_schema(tables: int) -> str:
    """``tables`` parents with a primary key ``GUID`` (more than the cap) and one child with a column per parent."""
    text = "".join(
        f"CREATE TABLE {_coded(n)} (GUID VARCHAR2(36) NOT NULL, CONSTRAINT PK_{n} PRIMARY KEY (GUID));\n" for n in range(tables)
    )
    columns = ", ".join(f"{_coded(n)}_GUID VARCHAR2(36)" for n in (0, 5, 69)) + ", REF_GUID VARCHAR2(36)"
    return text + f"CREATE TABLE CHILD (ID_CHILD NUMBER(5) NOT NULL, {columns}, CONSTRAINT PK_CHILD PRIMARY KEY (ID_CHILD));"


def test_over_the_cap_the_keys_whose_table_agrees_with_the_column_name_are_kept_and_the_cuts_are_counted() -> None:
    ddl = ddl_of(_guid_schema(70))  # 70 parents, each with a key GUID: the bucket of the name GUID is over the 64-key cap
    items, cuts = candidates_with_cuts(ddl.schema, ddl.comment_blocks, [], [], {})
    by_id = {item.id: item for item in items}
    assert set(by_id) == {
        f"CHILD.{_coded(n)}_GUID={_coded(n)}.GUID" for n in (0, 5, 69)
    }  # the parent a column names is still reached; REF_GUID (no table agrees) and the other 67 parents are not
    assert by_id[f"CHILD.{_coded(0)}_GUID={_coded(0)}.GUID"].signals == ("name-similar", "parent-name", "type-exact")
    # a lookup is counted once per over-full bucket and column: the name and the token GUID of the key of each of the 70
    # parents (2 each), and the token GUID of each of the four columns of the child
    assert cuts == 70 * 2 + 4
    assert candidates(ddl.schema, ddl.comment_blocks, [], [], {}) == items  # the plain function gives the same list


def test_a_schema_with_no_bucket_over_the_cap_has_no_cut() -> None:
    ddl = ddl_of(_guid_schema(5))
    assert candidates_with_cuts(ddl.schema, ddl.comment_blocks, [], [], {})[1] == 0


def test_the_rescue_is_itself_bounded_by_the_cap(monkeypatch) -> None:
    monkeypatch.setattr(db_candidate_index, "MAX_SHARED_KEYS", 3)
    text = "".join(f"CREATE TABLE CUST{n} (GUID VARCHAR2(36) NOT NULL, CONSTRAINT PK_C{n} PRIMARY KEY (GUID));\n" for n in range(4))
    text += "CREATE TABLE CHILD (ID_CHILD NUMBER(5) NOT NULL, CUSTOMER_GUID VARCHAR2(36), CONSTRAINT PK_CHILD PRIMARY KEY (ID_CHILD));"
    ddl = ddl_of(text)
    items, cuts = candidates_with_cuts(ddl.schema, ddl.comment_blocks, [], [], {})
    # four tables agree with CUSTOMER (head CUST): more than the cap of 3, so none is kept; 4 keys x 2 buckets + the 1 column
    assert items == [] and cuts == 4 * 2 + 1


# ---------------------------------------------------------------------------
# cost
# ---------------------------------------------------------------------------


def _table(name: str, columns: list[tuple[str, str]], key: str) -> Table:
    return Table(
        name=name, schema="", kind="table", columns=tuple(Column(c, t, True, None, 2 + n, None) for n, (c, t) in enumerate(columns)),
        primary_key=Constraint(f"PK_{name}", (key,)), unique=(), foreign_keys=(), indexes=(), checks=(), grants=(), comment=None,
        repo="r", path="a.sql", line=1, source="ddl", database=None, seed_rows=0,
    )


def _token(n: int) -> str:
    letters = []
    for _ in range(5):
        n, rest = divmod(n, 26)
        letters.append(chr(ord("A") + rest))
    return "Q" + "".join(reversed(letters))  # six letters: no token is the prefix of another


def _synthetic(tables: int) -> SchemaModel:
    built = {}
    for n in range(tables):
        mine, other = _token(n), _token((n * 7 + 3) % tables)
        name = f"T_{mine}"
        built[name] = _table(name, [(f"ID_{mine}", "NUMBER(10)"), (f"FK_{other}", "NUMBER(10)"), ("NOTE_TXT", "VARCHAR2(40)")], f"ID_{mine}")
    return SchemaModel(tables=built)


def test_four_times_the_schema_costs_less_than_eight_times_the_time_and_finds_one_pair_per_table() -> None:
    def best(tables: int) -> tuple[float, int]:
        model = _synthetic(tables)
        times = []
        for _ in range(3):
            start = time.perf_counter()
            result = candidates(model, {}, [], [], {})
            times.append(time.perf_counter() - start)
        return min(times), len(result)

    small, small_count = best(500)
    large, large_count = best(2000)
    assert (small_count, large_count) == (500, 2000)  # one FK_<x> against ID_<x> per table
    assert large < 8 * max(small, 0.002), (small, large)
