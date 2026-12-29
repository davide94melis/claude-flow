"""Plan 04a, Task 5 - ``db_relations``: ``relations.accepted.yaml`` and its two derived files, rendered from claims.

The module is pure (it imports neither ``rules`` nor ``writer``) and total: whatever a claim holds, the only error is
``RelationsError``, which names the claim, and ``stale_reason`` turns it into a message instead of raising.
"""
from __future__ import annotations

import ast
import copy
from pathlib import Path

import pytest
import yaml

from sdlc_asis import db_relations
from sdlc_asis.db_relations import (
    PROMPT_NAME,
    PROMPT_VERSION,
    RELATIONS_FORMAT,
    RELATIONS_PATH,
    SCHEMACRAWLER_PATH,
    SIGNALS,
    TABLE_CLASSES,
    TBLS_PATH,
    RelationsError,
    accepted_relations,
    area_of_table,
    relation_id,
    render_relations,
    render_schemacrawler,
    render_tbls,
    stale_reason,
)

DAO = "@of-legacy/be/src/main/java/it/demo/of/ordini/OrderDao.java"
DDL = "@of-legacy/db/ddl/01_tabelle.sql"
CANNOT = "the relations cannot be rendered from the claims: "

EXPECTED = (
    'format: "sdlc-asis-relations/1"\n'
    "relations:\n"
    '  - id: "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"\n'
    '    table: "ORDINI"\n'
    '    columns: ["COD_CLI"]\n'
    '    parentTable: "CLIENTI"\n'
    '    parentColumns: ["ID_CLIENTE"]\n'
    '    def: "inferred: AS-DBORDINI-001"\n'
    '    schema: ""\n'
    '    parentSchema: ""\n'
    '    database: "OF_ORA"\n'
    '    claim: "AS-DBORDINI-001"\n'
    '    status: "inferred"\n'
    "    confidence: 0.9\n"
    '    signals: ["join-in-code", "name-similar", "child-indexed", "type-exact"]\n'
    f'    evidence: ["{DAO}#L29", "{DDL}#L82"]\n'
)
EMPTY = 'format: "sdlc-asis-relations/1"\nrelations: []\n'


def _facts() -> dict[str, dict]:
    return {
        "f#00000001": {
            "fact_id": "f#00000001", "source_file": DDL, "locator": "L82", "extractor": "ddl", "confidence": 1.0,
        },
        "f#00000002": {
            "fact_id": "f#00000002", "source_file": DAO, "locator": "L29", "extractor": "regex+llm", "confidence": 0.9,
        },
    }


def _relation(**overrides) -> dict:
    relation = {
        "table": "ORDINI", "columns": ["COD_CLI"], "parent_table": "CLIENTI", "parent_columns": ["ID_CLIENTE"],
        "database": "OF_ORA", "signals": ["join-in-code", "name-similar", "child-indexed", "type-exact"],
    }
    relation.update(overrides)
    return relation


def _claim(claim_id: str = "AS-DBORDINI-001", **overrides) -> dict:
    claim = {
        "id": claim_id, "rev": 1, "statement": "ORDINI.COD_CLI references CLIENTI.ID_CLIENTE; the schema does not "
        "declare this foreign key.", "kind": "design-recovery", "status": "inferred",
        "evidence": ["f#00000001", "f#00000002"], "relation": _relation(),
    }
    claim.update(overrides)
    return claim


# ---------------------------------------------------------------------------
# the constants
# ---------------------------------------------------------------------------


def test_the_constants_of_the_module():
    assert RELATIONS_PATH == "as-is/db/relations.accepted.yaml"
    assert TBLS_PATH == "as-is/db/relations.tbls.yml"
    assert SCHEMACRAWLER_PATH == "as-is/db/relations.schemacrawler.yml"
    assert RELATIONS_FORMAT == "sdlc-asis-relations/1"
    assert (PROMPT_NAME, PROMPT_VERSION) == ("db-relations", "1")
    assert len(SIGNALS) == 11 and len(set(SIGNALS)) == 11
    assert SIGNALS == (
        "orm-declared", "join-in-code", "probe-clean", "comment-mention", "name-match", "name-similar",
        "parent-name", "child-indexed", "type-exact", "pk-to-pk", "probe-orphans",
    )
    assert TABLE_CLASSES == (
        "entity", "transaction", "lookup", "audit", "history", "junction", "staging", "config", "unknown",
    )


def test_the_module_is_pure_and_imports_neither_rules_nor_writer():
    tree = ast.parse(Path(db_relations.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level + (node.module or "")).lstrip("."))
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not {name for name in imported if name.split(".")[-1] in {"rules", "writer"}}, imported


# ---------------------------------------------------------------------------
# ids and areas
# ---------------------------------------------------------------------------


def test_relation_id_of_a_single_column_and_of_a_composite_key():
    assert relation_id(_relation()) == "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE"
    composite = {"table": "T", "columns": ["A", "B"], "parent_table": "P", "parent_columns": ["X", "Y"]}
    assert relation_id(composite) == "T.A+B=P.X+Y"


def test_area_of_table_is_db_and_the_first_ten_letters_or_digits():
    assert area_of_table("ORDINI") == "DBORDINI"
    assert area_of_table("ORD_STORICO_2009") == "DBORDSTORICO"
    assert area_of_table("RIGHE_ORDINE") == "DBRIGHEORDIN"
    assert area_of_table("T$#_1") == "DBT1"
    assert area_of_table("12345678901234") == "DB1234567890"


# ---------------------------------------------------------------------------
# relations.accepted.yaml
# ---------------------------------------------------------------------------


def test_render_relations_writes_the_form_of_the_demo_byte_for_byte():
    assert render_relations([_claim()], _facts()) == EXPECTED
    assert EXPECTED.endswith("\n") and "\r" not in EXPECTED


def test_the_render_reads_back_with_safe_load_and_keeps_confidence_a_number():
    loaded = yaml.safe_load(render_relations([_claim()], _facts()))
    entry = loaded["relations"][0]
    assert loaded["format"] == "sdlc-asis-relations/1"
    assert list(entry) == [
        "id", "table", "columns", "parentTable", "parentColumns", "def", "schema", "parentSchema", "database",
        "claim", "status", "confidence", "signals", "evidence",
    ]
    assert entry["confidence"] == 0.9 and isinstance(entry["confidence"], float)
    assert entry["columns"] == ["COD_CLI"] and entry["schema"] == ""


def test_without_relations_the_file_has_two_lines():
    assert render_relations([], {}) == EMPTY
    assert render_relations([{"id": "AS-ARCH-001", "rev": 1, "kind": "declared"}], {}) == EMPTY
    assert EMPTY.count("\n") == 2


def test_a_refuted_claim_is_not_rendered_and_a_confirmed_one_is():
    refuted = _claim("AS-DBORDINI-002", status="refuted", relation=_relation(table="FATTURE"))
    confirmed = _claim("AS-DBORDINI-003", status="confirmed", relation=_relation(columns=["COD_CLI2"]))
    gap = _claim("AS-DBORDINI-004", status="gap", relation=_relation(columns=["X"]))

    entries = accepted_relations([refuted, confirmed, gap], _facts())

    assert [(entry["claim"], entry["status"]) for entry in entries] == [("AS-DBORDINI-003", "confirmed")]
    assert entries[0]["def"] == "inferred: AS-DBORDINI-003"


def test_a_refuted_claim_with_a_malformed_relation_does_not_break_the_render():
    refuted = _claim("AS-DBORDINI-002", status="refuted", relation="garbage")
    assert render_relations([refuted], _facts()) == EMPTY


def test_the_entries_are_sorted_by_id_whatever_the_order_of_the_claims():
    first = _claim("AS-DBZ-001", relation=_relation(table="ZETA"))
    second = _claim("AS-DBA-001", relation=_relation(table="ALFA"))
    third = _claim("AS-DBM-001", relation=_relation(table="MIKE", columns=["A", "B"], parent_columns=["X", "Y"]))

    entries = accepted_relations([first, second, third], _facts())

    assert [entry["id"] for entry in entries] == sorted(entry["id"] for entry in entries)
    assert [entry["table"] for entry in entries] == ["ALFA", "MIKE", "ZETA"]
    assert accepted_relations([third, first, second], _facts()) == entries


def test_evidence_is_the_sorted_unique_pairs_with_the_line_as_an_integer():
    facts = _facts()
    facts["f#00000003"] = {"source_file": DDL, "locator": "L10", "extractor": "ddl", "confidence": 1.0}
    facts["f#00000004"] = {"source_file": DDL, "locator": "L9-L12", "extractor": "ddl", "confidence": 1.0}
    facts["f#00000005"] = {"source_file": DDL, "locator": "L10-L11", "extractor": "ddl", "confidence": 1.0}
    facts["f#00000006"] = {"source_file": DAO, "locator": "L29", "extractor": "ddl", "confidence": 1.0}  # a repeat
    claim = _claim(evidence=["f#00000003", "f#00000001", "f#00000004", "f#00000005", "f#00000002", "f#00000006"])

    entry = accepted_relations([claim], facts)[0]

    assert entry["evidence"] == [f"{DAO}#L29", f"{DDL}#L9", f"{DDL}#L10", f"{DDL}#L82"]


def test_confidence_is_the_highest_of_the_llm_facts_then_of_all_the_facts():
    facts = _facts()  # the ddl fact says 1.0, the llm one 0.9
    facts["f#00000003"] = {"source_file": DDL, "locator": "L90", "extractor": "ddl+llm", "confidence": 0.8}
    both = _claim(evidence=["f#00000001", "f#00000002", "f#00000003"])
    assert accepted_relations([both], facts)[0]["confidence"] == 0.9
    only_base = _claim(evidence=["f#00000001"])
    assert accepted_relations([only_base], facts)[0]["confidence"] == 1.0
    assert "confidence: 1.0\n" in render_relations([only_base], facts)  # json.dumps, never 1
    integer = copy.deepcopy(facts)
    integer["f#00000001"]["confidence"] = 1
    assert "confidence: 1.0\n" in render_relations([only_base], integer)


def test_the_optional_fields_of_a_relation_are_written_empty_or_as_given():
    relation = {"table": "T", "columns": ["A"], "parent_table": "P", "parent_columns": ["K"]}
    bare = render_relations([_claim(relation=relation)], _facts())
    assert '    schema: ""\n    parentSchema: ""\n    database: ""\n' in bare
    assert "    signals: []\n" in bare
    qualified = _claim(relation={**relation, "schema": "APP", "parent_schema": "REF", "database": "of.ora-1"})
    text = render_relations([qualified], _facts())
    assert '    schema: "APP"\n    parentSchema: "REF"\n    database: "of.ora-1"\n' in text


def test_a_claim_name_with_a_lone_surrogate_is_refused_not_crashed():
    claim = _claim(relation=_relation(table="ORD\ud800INI"))
    with pytest.raises(RelationsError, match="AS-DBORDINI-001"):
        render_relations([claim], _facts())
    reason = stale_reason("anything\n", [claim], _facts())
    assert reason is not None and reason.startswith(CANNOT)


# ---------------------------------------------------------------------------
# totality: the only error is RelationsError, and it names the claim
# ---------------------------------------------------------------------------

MALFORMED = {
    "columns and parent_columns of different lengths": (
        lambda c: c["relation"].update(columns=["A", "B"]), "different lengths"),
    "a relation that is not an object": (lambda c: c.update(relation="ORDINI"), "relation must be an object"),
    "a relation that is null": (lambda c: c.update(relation=None), "relation must be an object"),
    "columns that is not a list": (lambda c: c["relation"].update(columns="COD_CLI"), "columns must be a list"),
    "parent_columns that is not a list": (
        lambda c: c["relation"].update(parent_columns={"ID": 1}), "parent_columns must be a list"),
    "a column that is not a string": (lambda c: c["relation"].update(columns=[7]), "columns"),
    "columns repeating a column": (
        lambda c: c["relation"].update(columns=["A", "A"], parent_columns=["X", "Y"]), "repeats"),
    "a missing table": (lambda c: c["relation"].pop("table"), "table must be a non-empty string"),
    "a table that is not a string": (lambda c: c["relation"].update(parent_table=3), "parent_table"),
    "a schema that is not a string": (lambda c: c["relation"].update(schema=4), "schema"),
    "a database that is not a string": (lambda c: c["relation"].update(database=["x"]), "database"),
    "signals that is not a list": (lambda c: c["relation"].update(signals="join-in-code"), "signals"),
    "an unknown fact id": (lambda c: c.update(evidence=["f#00000001", "f#0000dead"]), "f#0000dead"),
    "evidence that is not a list": (lambda c: c.update(evidence="f#00000001"), "evidence must be a list"),
    "an empty evidence": (lambda c: c.update(evidence=[]), "evidence"),
    "a fact id that is not a string": (lambda c: c.update(evidence=[7]), "evidence"),
}


@pytest.mark.parametrize("label", sorted(MALFORMED))
def test_a_malformed_claim_raises_relations_error_naming_the_claim(label):
    mutate, needle = MALFORMED[label]
    claim = _claim("AS-DBBAD-001")
    mutate(claim)

    with pytest.raises(RelationsError, match="AS-DBBAD-001") as caught:
        accepted_relations([claim], _facts())
    assert needle in str(caught.value)
    with pytest.raises(RelationsError):
        render_relations([claim], _facts())


@pytest.mark.parametrize("label", sorted(MALFORMED))
def test_stale_reason_turns_every_malformed_claim_into_a_message(label):
    mutate, needle = MALFORMED[label]
    claim = _claim("AS-DBBAD-001")
    mutate(claim)

    reason = stale_reason(EMPTY, [claim], _facts())
    absent = stale_reason(None, [claim], _facts())

    assert reason is not None and reason.startswith(CANNOT + "claim AS-DBBAD-001")
    assert needle in reason and absent == reason


@pytest.mark.parametrize(
    "fact",
    [
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": "0.9"},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": None},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": True},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": float("nan")},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": float("inf")},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": 10**400},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": -(10**400)},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm", "confidence": 2**1024},
        {"source_file": DDL, "locator": "L82", "extractor": "ddl+llm"},
    ],
    ids=["string", "none", "bool", "nan", "inf", "10**400", "-10**400", "2**1024", "missing"],
)
def test_a_confidence_that_is_not_a_number_raises_relations_error(fact):
    facts = {**_facts(), "f#00000002": fact}
    with pytest.raises(RelationsError, match="AS-DBORDINI-001") as caught:
        accepted_relations([_claim()], facts)
    assert "confidence" in str(caught.value)
    assert stale_reason(EMPTY, [_claim()], facts).startswith(CANNOT)


@pytest.mark.parametrize(
    "fact",
    [
        "not an object",
        {"source_file": 7, "locator": "L1", "extractor": "ddl", "confidence": 1.0},
        {"source_file": DDL, "locator": "82", "extractor": "ddl", "confidence": 1.0},
        {"source_file": DDL, "locator": "L9-L2", "extractor": "ddl", "confidence": 1.0},
        {"source_file": DDL, "locator": None, "extractor": "ddl", "confidence": 1.0},
        {"source_file": DDL, "locator": "L1", "extractor": 5, "confidence": 1.0},
    ],
    ids=["not-object", "source-file", "locator-format", "locator-order", "locator-none", "extractor"],
)
def test_a_malformed_fact_raises_relations_error(fact):
    facts = {**_facts(), "f#00000002": fact}
    with pytest.raises(RelationsError, match="AS-DBORDINI-001"):
        accepted_relations([_claim()], facts)


def test_two_claims_with_the_same_relation_id_raise_relations_error_naming_both():
    first = _claim("AS-DBORDINI-001")
    second = _claim("AS-DBORDINI-002")

    with pytest.raises(RelationsError) as caught:
        accepted_relations([first, second], _facts())

    assert "AS-DBORDINI-002" in str(caught.value) and "AS-DBORDINI-001" in str(caught.value)
    assert "ORDINI.COD_CLI=CLIENTI.ID_CLIENTE" in str(caught.value)
    assert stale_reason(EMPTY, [first, second], _facts()).startswith(CANNOT)


def test_a_refuted_claim_with_the_same_id_is_not_a_duplicate():
    first = _claim("AS-DBORDINI-001")
    second = _claim("AS-DBORDINI-002", status="refuted")
    assert len(accepted_relations([first, second], _facts())) == 1


def test_a_claim_without_an_id_or_that_is_not_an_object_is_named_by_its_position():
    nameless = _claim()
    del nameless["id"]
    with pytest.raises(RelationsError, match="#2"):
        accepted_relations([_claim("AS-DBORDINI-009", relation=_relation(table="OTHER")), nameless], _facts())
    with pytest.raises(RelationsError, match="#1"):
        accepted_relations(["not a claim"], _facts())


def test_the_facts_are_not_modified_and_a_generator_of_claims_is_accepted():
    facts = _facts()
    before = copy.deepcopy(facts)
    assert render_relations((claim for claim in [_claim()]), facts) == EXPECTED
    assert facts == before


# ---------------------------------------------------------------------------
# stale_reason
# ---------------------------------------------------------------------------


def test_stale_reason_is_none_for_the_exact_render_and_for_its_other_line_ends():
    claims, facts = [_claim()], _facts()
    assert stale_reason(EXPECTED, claims, facts) is None
    assert stale_reason(EXPECTED.replace("\n", "\r\n"), claims, facts) is None
    assert stale_reason(EXPECTED.replace("\n", "\r"), claims, facts) is None


def test_stale_reason_says_where_the_text_differs():
    reason = stale_reason(EXPECTED.replace("OF_ORA", "OF_OTHER"), [_claim()], _facts())

    assert reason is not None and "line 11" in reason
    assert "relation" in reason.lower()
    assert stale_reason(EXPECTED + "# by hand\n", [_claim()], _facts()) is not None
    assert stale_reason("", [_claim()], _facts()) is not None


def test_a_missing_file_is_stale_only_with_an_accepted_relation():
    reason = stale_reason(None, [_claim()], _facts())

    assert reason is not None and "missing" in reason
    assert stale_reason(None, [], _facts()) is None
    assert stale_reason(None, [_claim(status="refuted")], _facts()) is None


def test_a_present_file_is_always_compared_even_without_relations():
    assert stale_reason(EMPTY, [], {}) is None
    assert stale_reason(EMPTY.replace("\n", "\r\n"), [], {}) is None
    assert stale_reason("relations: []\n", [], {}) is not None
    assert stale_reason("", [], {}) is not None
    assert stale_reason(EMPTY, [_claim()], _facts()) is not None


def test_stale_reason_takes_a_generator_of_claims():
    assert stale_reason(EXPECTED, (claim for claim in [_claim()]), _facts()) is None


# ---------------------------------------------------------------------------
# the two derived files
# ---------------------------------------------------------------------------


def _entries(*relations: dict) -> list[dict]:
    claims = [_claim(f"AS-DBT{index}-001", relation=relation) for index, relation in enumerate(relations)]
    return accepted_relations(claims, _facts())


def test_render_tbls_has_only_the_five_keys_and_qualifies_a_name_with_its_schema():
    entries = _entries(
        _relation(),
        _relation(table="RIGHE", columns=["A", "B"], parent_columns=["X", "Y"], schema="APP", parent_schema="REF"),
    )

    text = render_tbls(entries)

    assert text == (
        "relations:\n"
        '  - table: "ORDINI"\n'
        '    columns: ["COD_CLI"]\n'
        '    parentTable: "CLIENTI"\n'
        '    parentColumns: ["ID_CLIENTE"]\n'
        '    def: "inferred: AS-DBT0-001"\n'
        '  - table: "APP.RIGHE"\n'
        '    columns: ["A", "B"]\n'
        '    parentTable: "REF.CLIENTI"\n'
        '    parentColumns: ["X", "Y"]\n'
        '    def: "inferred: AS-DBT1-001"\n'
    )
    keys = ["table", "columns", "parentTable", "parentColumns", "def"]
    assert [list(item) for item in yaml.safe_load(text)["relations"]] == [keys, keys]


def test_render_tbls_without_relations():
    assert render_tbls([]) == "relations: []\n"


def test_render_schemacrawler_goes_from_the_parent_column_to_the_child_column():
    entries = _entries(_relation(columns=["COD_CLI", "COD_SEDE"], parent_columns=["ID_CLIENTE", "ID_SEDE"],
                                 schema="APP", parent_schema="REF"))

    text = render_schemacrawler(entries)

    assert text.splitlines()[0] == (
        "# SchemaCrawler attributes file: implicit-associations (17.10+); older releases call the key "
        "weak-associations"
    )
    loaded = yaml.safe_load(text)
    assert loaded["name"] == "catalog"
    [association] = loaded["implicit-associations"]
    assert association == {
        "name": "ORDINI.COD_CLI+COD_SEDE=CLIENTI.ID_CLIENTE+ID_SEDE",
        "referenced-table": {"schema": "REF", "name": "CLIENTI"},
        "referencing-table": {"schema": "APP", "name": "ORDINI"},
        "column-references": {"ID_CLIENTE": "COD_CLI", "ID_SEDE": "COD_SEDE"},
        "remarks": ["inferred; claim AS-DBT0-001; status inferred"],
    }
    assert list(association) == [
        "name", "referenced-table", "referencing-table", "column-references", "remarks",
    ]
    assert list(association["column-references"]) == ["ID_CLIENTE", "ID_SEDE"]  # the order of the columns


def test_render_schemacrawler_keeps_each_pair_even_when_the_names_differ():
    entries = _entries(_relation())  # COD_CLI (child) / ID_CLIENTE (parent)

    loaded = yaml.safe_load(render_schemacrawler(entries))

    assert loaded["implicit-associations"][0]["column-references"] == {"ID_CLIENTE": "COD_CLI"}
    assert loaded["implicit-associations"][0]["referenced-table"] == {"schema": "", "name": "CLIENTI"}


def test_render_schemacrawler_without_relations_keeps_the_header_and_an_empty_list():
    text = render_schemacrawler([])

    assert text.startswith("# SchemaCrawler attributes file: implicit-associations")
    assert yaml.safe_load(text) == {"name": "catalog", "implicit-associations": []}


def test_the_three_files_are_deterministic_and_end_with_one_newline():
    entries = _entries(_relation())
    for text in (render_relations([_claim()], _facts()), render_tbls(entries), render_schemacrawler(entries)):
        assert text.endswith("\n") and not text.endswith("\n\n") and "\r" not in text
    assert render_tbls(entries) == render_tbls(copy.deepcopy(entries))


@pytest.mark.parametrize("huge", [10**400, 10**5000], ids=["10**400", "10**5000"])
def test_an_enormous_integer_anywhere_is_refused_with_relations_error_not_overflow(huge):
    """``float(10**400)`` raises OverflowError and the repr of ``10**5000`` raises ValueError: neither may escape."""
    bad_fact = {**_facts(), "f#00000002": {"source_file": DDL, "locator": "L1", "extractor": "ddl", "confidence": huge}}
    cases = [
        ([_claim()], bad_fact),
        ([_claim(relation=_relation(table=huge))], _facts()),
        ([_claim(relation=_relation(columns=[huge]))], _facts()),
        ([_claim(evidence=[huge])], _facts()),
        ([_claim()], {**_facts(), "f#00000002": {**_facts()["f#00000002"], "extractor": huge}}),
    ]
    for claims, facts in cases:
        with pytest.raises(RelationsError, match="AS-DBORDINI-001"):
            render_relations(claims, facts)
        reason = stale_reason(EMPTY, claims, facts)
        assert reason is not None and reason.startswith(CANNOT + "claim AS-DBORDINI-001")
