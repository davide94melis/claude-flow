"""Plan 04a, Task 10 - ORM and the mapping of columns to the fields of the code (``db_orm``): the demo and ``ResultSet``.

The demo is read the way production reads it (``spans.normalize_text``, ``parse_java``, ``parse_ddl``,
``sql_statements_of``). The synthetic cases use invented tables (``CLIENTI``, ``ORDINI``, ``ARTICOLI``) and beans; JPA,
``hbm.xml`` and MyBatis are in ``test_asis_db_orm_mapping.py``.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from orm_data import BEAN, SCHEMA, dao, java_files, keys, resultset, run

from sdlc_asis.backend import sql_statements_of
from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_orm import ColumnMapping, OrmResult, extract_orm
from sdlc_asis.java import parse_java
from sdlc_asis.spans import normalize_text

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"
CODE = DEMO / "code"
REPO = "of-legacy"
DDL_PATH = "db/ddl/01_tabelle.sql"
JAVA_ROOT = "be/src/main/java/it/demo/of/"


@pytest.fixture(scope="module")
def demo() -> OrmResult:
    files = [
        parse_java(path.relative_to(CODE).as_posix(), normalize_text(path.read_bytes()))
        for path in sorted(CODE.rglob("*.java"))
    ]
    schema = parse_ddl([DdlFile(REPO, DDL_PATH, normalize_text((CODE / DDL_PATH).read_bytes()), "code")]).schema
    pom = ("be/pom.xml", normalize_text((CODE / "be" / "pom.xml").read_bytes()))
    return extract_orm(files, [pom], schema, sql_statements_of(files, REPO), REPO)


def find(result: OrmResult, table: str, column: str, code_type: str) -> ColumnMapping:
    [found] = [m for m in result.mappings if (m.table, m.column) == (table, column) and m.code_type.endswith(code_type)]
    return found


def test_the_four_discrepancies_of_the_demo_with_the_line_of_the_literal(demo) -> None:
    customer = find(demo, "CLIENTI", "RAG_SOC", ".Customer")
    assert (customer.code_type, customer.code_field, customer.match) == ("it.demo.of.clienti.Customer", "companyName", "different")
    assert (customer.source, customer.repo, customer.path, customer.line) == (
        "resultset", REPO, JAVA_ROOT + "clienti/CustomerDao.java", 113,
    )
    credit = find(demo, "CLIENTI", "FIDO", ".Customer")  # through the local variable: the line is the literal, not the setter
    assert (credit.code_field, credit.match, credit.line) == ("creditLimit", "different", 124)
    issued = find(demo, "FATTURE", "DT_EMIS", ".Invoice")  # the setter of the field `issueDate`
    assert (issued.code_type, issued.code_field, issued.match, issued.line) == (
        "it.demo.of.fatturazione.Invoice", "issueDate", "different", 154,
    )
    assert issued.path == JAVA_ROOT + "fatturazione/InvoiceDao.java"
    order = find(demo, "CLIENTI", "RAG_SOC", ".Order")  # the customer's name read by the order query
    assert (order.code_type, order.code_field, order.match, order.line) == (
        "it.demo.of.ordini.Order", "companyName", "different", 198,
    )
    assert order.path == JAVA_ROOT + "ordini/OrderDao.java"


def test_a_column_that_has_the_name_of_the_field_is_the_same(demo) -> None:
    vat = find(demo, "CLIENTI", "PARTITA_IVA", ".Customer")
    assert (vat.code_field, vat.match, vat.source) == ("partitaIva", "same", "resultset")
    wrapped = find(demo, "ORDINI", "STATO", ".Order")  # the getter is inside a call: ``OrderStatus.fromCodice(rs.getString(..))``
    assert (wrapped.code_field, wrapped.match, wrapped.line) == ("stato", "same", 202)
    total = find(demo, "ORDINI", "TOT_ORDINE", ".Order")  # through a local variable, like FIDO
    assert (total.code_field, total.match, total.line) == ("totOrdine", "same", 203)
    wrapped_total = find(demo, "FATTURE", "TOTALE", ".Invoice")  # ``nonNullo(rs.getBigDecimal(..))``
    assert (wrapped_total.code_field, wrapped_total.match) == ("totale", "same")


def test_the_demo_has_46_resolved_rows_4_different_and_12_ambiguous_columns(demo) -> None:
    assert len(demo.mappings) == 46
    assert [(m.table, m.column) for m in demo.mappings if m.match == "different"] == [
        ("CLIENTI", "FIDO"), ("CLIENTI", "RAG_SOC"), ("CLIENTI", "RAG_SOC"), ("FATTURE", "DT_EMIS"),
    ]
    assert demo.ambiguous == 12
    by_type: dict[str, int] = {}
    for mapping in demo.mappings:
        by_type[mapping.code_type.rsplit(".", 1)[-1]] = by_type.get(mapping.code_type.rsplit(".", 1)[-1], 0) + 1
    assert by_type == {"Customer": 14, "Invoice": 11, "InvoiceLine": 6, "Order": 9, "OrderLine": 6}
    assert {m.source for m in demo.mappings} == {"resultset"}
    assert len({(m.table, m.column, m.code_type, m.code_field) for m in demo.mappings}) == 46


def test_the_resolution_follows_the_schema_then_the_tables_of_the_class_then_gives_up(demo) -> None:
    resolved = {(m.table, m.column, m.code_type.rsplit(".", 1)[-1]) for m in demo.mappings}
    assert ("CLIENTI", "FLG_ATTIVO", "Customer") in resolved  # in two tables of the schema, one read by CustomerDao
    assert ("RIGHE_FATTURA", "NUM_RIGA", "InvoiceLine") in resolved
    assert ("RIGHE_ORDINE", "NUM_RIGA", "OrderLine") in resolved  # the same column, the other table, the other DAO
    assert ("FATTURE", "ID_CLIENTE", "Invoice") in resolved
    names = {(t, c) for t, c, _ in resolved}
    for ambiguous in (("CLIENTI", "ID_CLIENTE"), ("CLIENTI", "NOTE"), ("ORDINI", "NOTE"), ("FATTURE", "ID_FATTURA"),
                      ("RIGHE_FATTURA", "DESCRIZIONE"), ("ARTICOLI", "DESCRIZIONE"), ("ORDINI", "ID_ORDINE")):
        assert ambiguous not in names  # two tables the class reads have the column: no row


def test_the_demo_has_no_orm_and_the_pom_is_no_problem(demo) -> None:
    assert demo.relations == []
    assert demo.entities == {}
    assert demo.unsupported == ()
    assert demo.problems == []
    assert (demo.jpa_entities, demo.hbm_classes, demo.orm_files) == (0, 0, 0)


def test_the_mappings_are_sorted_and_carry_no_text_of_the_code(demo) -> None:
    rows = [(m.table, m.column, m.code_type, m.code_field, m.source, m.repo, m.path, m.line) for m in demo.mappings]
    assert rows == sorted(rows)
    assert all(m.line >= 1 and m.path.endswith(".java") for m in demo.mappings)


def test_a_column_that_is_unique_in_the_schema_gives_its_table() -> None:
    result = resultset('        c.setRagSoc(rs.getString("RAG_SOC"));', sql="SELECT 1 FROM ARTICOLI")
    assert keys(result) == [("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same")]
    assert result.ambiguous == 0
    [mapping] = result.mappings
    assert (mapping.source, mapping.repo, mapping.path, mapping.line) == ("resultset", "r", "app/CliDao.java", 8)


def test_a_column_in_two_tables_takes_the_only_one_the_class_reads() -> None:
    result = resultset('        c.setNote(rs.getString("NOTE"));', sql="SELECT NOTE FROM CLIENTI")
    assert keys(result) == [("CLIENTI", "NOTE", "app.Cli", "note", "same")]
    assert resultset('        c.setNote(rs.getString("NOTE"));', sql="UPDATE ORDINI SET NOTE = ?").mappings[0].table == "ORDINI"


def test_a_column_in_two_tables_that_the_class_reads_is_ambiguous_and_counted() -> None:
    result = resultset('        c.setNote(rs.getString("NOTE"));', sql="SELECT NOTE FROM CLIENTI c JOIN ORDINI o ON o.COD_CLI = c.ID_CLIENTE")
    assert result.mappings == [] and result.ambiguous == 1


def test_a_column_in_two_tables_that_the_class_does_not_read_is_ambiguous() -> None:
    result = resultset('        c.setNote(rs.getString("NOTE"));', sql="SELECT ID_ARTICOLO FROM ARTICOLI")
    assert result.mappings == [] and result.ambiguous == 1


def test_the_tables_of_a_class_are_those_of_its_own_code_and_not_the_ones_of_the_bean() -> None:
    other = dao("", sql="SELECT NOTE FROM ORDINI", name="OrdDao")
    mapper = (
        "package app;\nimport java.sql.*;\npublic class CliMapper {\n"
        "    Cli map(ResultSet rs) throws SQLException {\n        Cli c = new Cli();\n"
        '        c.setNote(rs.getString("NOTE"));\n        return c;\n    }\n}\n'
    )
    result = run({"app/OrdDao.java": other, "app/CliMapper.java": mapper, "app/Cli.java": BEAN})
    assert result.mappings == [] and result.ambiguous == 1  # CliMapper reads nothing: OrdDao's table is no help


def test_the_code_of_a_field_initializer_counts_for_the_class() -> None:
    mapper = (
        "package app;\nimport java.sql.*;\npublic class CliMapper {\n"
        '    private final Object q = prepare("SELECT NOTE FROM CLIENTI");\n'
        "    Cli map(ResultSet rs) throws SQLException {\n        Cli c = new Cli();\n"
        '        c.setNote(rs.getString("NOTE"));\n        return c;\n    }\n}\n'
    )
    assert keys(run({"app/CliMapper.java": mapper, "app/Cli.java": BEAN})) == [("CLIENTI", "NOTE", "app.Cli", "note", "same")]


def test_a_column_that_the_schema_does_not_know_gives_no_row_and_is_not_ambiguous() -> None:
    result = resultset('        c.setTotale(rs.getString("TOTALE_CALCOLATO"));')
    assert result.mappings == [] and result.ambiguous == 0


def test_a_getter_wrapped_in_calls_is_read_and_the_line_is_the_one_of_the_literal() -> None:
    body = '        c.setRagSoc(Stato.fromCodice(\n                nonNullo(rs.getString("RAG_SOC"))));'
    [mapping] = resultset(body).mappings
    assert (mapping.column, mapping.code_field, mapping.line) == ("RAG_SOC", "ragSoc", 9)


def test_two_getters_in_one_setter_are_not_read() -> None:
    result = resultset('        c.setRagSoc(rs.getString("RAG_SOC") + rs.getString("NOTE"));')
    assert result.mappings == [] and result.ambiguous == 0


def test_a_setter_with_no_getter_by_name_gives_nothing() -> None:
    body = (
        '        c.setRagSoc(rs.getString(1));\n        c.setRagSoc(rs.getString(name));\n'
        '        c.setRagSoc(request.getParameter("RAG_SOC"));\n        c.setRagSoc(map.get("RAG_SOC"));\n'
        '        c.setRagSoc(rs.next("RAG_SOC"));\n        c.setRagSoc("RAG_SOC");\n'
    )
    assert resultset(body).mappings == []


def test_a_getter_that_is_not_in_a_setter_gives_nothing() -> None:
    assert resultset('        String s = rs.getString("RAG_SOC");\n        log(s);').mappings == []


def test_a_local_variable_carries_the_getter_to_a_later_setter() -> None:
    body = (
        '        BigDecimal v = rs.getBigDecimal("RAG_SOC");\n        c.setRagSoc(v == null ? ZERO : v);\n'
        "        c.setOther(v);"
    )
    mappings = resultset(body).mappings
    assert [(m.code_field, m.line) for m in mappings] == [("other", 8), ("ragSoc", 8)]  # the line of the getter, for each setter


def test_a_variable_that_is_assigned_again_ends_its_range() -> None:
    body = (
        '        String v = rs.getString("RAG_SOC");\n        c.setRagSoc(v);\n'
        '        v = rs.getString("NOTE");\n        c.setNote(v);'
    )
    assert keys(resultset(body)) == [("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same")]


def test_a_setter_before_the_declaration_of_the_variable_does_not_use_it() -> None:
    body = '        c.setRagSoc(v);\n        String v = rs.getString("RAG_SOC");'
    assert resultset(body).mappings == []


def test_a_variable_that_the_setter_only_names_inside_another_word_is_not_used() -> None:
    body = '        String v = rs.getString("RAG_SOC");\n        c.setRagSoc(vv + v1 + x.v);'
    assert resultset(body).mappings == []


def test_a_setter_with_its_own_getter_is_not_counted_twice_through_a_variable() -> None:
    body = '        String v = rs.getString("RAG_SOC");\n        c.setRagSoc(v + rs.getString("NOTE"));'
    assert resultset(body).mappings == []  # two getters: not read, and the variable is not a second path to it


def test_the_receiver_may_be_a_parameter_of_the_method() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class CliDao {\n"
        '    void fill(Connection con, Cli riga) throws SQLException {\n'
        '        ResultSet rs = con.prepareStatement("SELECT RAG_SOC FROM CLIENTI").executeQuery();\n'
        '        riga.setRagSoc(rs.getString("RAG_SOC"));\n    }\n}\n'
    )
    result = run({"app/CliDao.java": src, "app/Cli.java": BEAN})
    assert keys(result) == [("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same")]


def test_a_parameter_that_is_hidden_by_a_local_of_another_type_gives_the_local() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class CliDao {\n"
        '    void fill(Connection con, Cli riga) throws SQLException {\n'
        '        ResultSet rs = con.prepareStatement("SELECT RAG_SOC FROM CLIENTI").executeQuery();\n'
        '        Other riga = new Other();\n'
        '        riga.setRagSoc(rs.getString("RAG_SOC"));\n    }\n}\n'
    )
    assert keys(run({"app/CliDao.java": src, "app/Cli.java": BEAN}))[0][2] == "Other"


def test_a_receiver_with_no_declaration_gives_nothing() -> None:
    body = '        unknown.setRagSoc(rs.getString("RAG_SOC"));\n        this.setRagSoc(rs.getString("RAG_SOC"));'
    result = resultset(body)
    assert result.mappings == [] and result.ambiguous == 0


def test_a_receiver_that_is_the_result_of_a_call_gives_nothing() -> None:
    assert resultset('        c.getInner().setRagSoc(rs.getString("RAG_SOC"));').mappings == []


def test_the_type_is_qualified_when_it_is_in_the_repo_and_the_simple_name_otherwise() -> None:
    body = (
        '        Cli c2 = new Cli();\n        ExternalBean b = new ExternalBean();\n        com.ext.Wrapped w = new com.ext.Wrapped();\n'
        '        c2.setRagSoc(rs.getString("RAG_SOC"));\n        b.setTipoPag(rs.getString("TIPO_PAG"));\n'
        '        w.setCap(rs.getString("CAP"));'
    )
    found = {(m.column, m.code_type) for m in resultset(body).mappings}
    assert found == {("RAG_SOC", "app.Cli"), ("TIPO_PAG", "ExternalBean"), ("CAP", "Wrapped")}


def test_the_type_of_a_generic_or_array_local_is_the_bare_name() -> None:
    body = '        Cli[] many = new Cli[1];\n        List<Cli> list = null;\n        many.setRagSoc(rs.getString("RAG_SOC"));'
    assert resultset(body).mappings[0].code_type == "app.Cli"


def test_var_takes_its_type_from_the_constructor() -> None:
    assert keys(resultset('        var v = new Cli();\n        v.setRagSoc(rs.getString("RAG_SOC"));')) == [
        ("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same"),
    ]


def test_the_type_is_looked_up_from_the_class_of_the_method(tmp_path=None) -> None:
    other_bean = "package other;\npublic class Cli {\n}\n"
    extra = {"other/Cli.java": other_bean}
    imported = dao('        c.setRagSoc(rs.getString("RAG_SOC"));').replace("import java.sql.*;", "import java.sql.*;\nimport other.Cli;")
    result = run({"app/CliDao.java": imported, "app/Cli.java": BEAN, **extra})
    assert result.mappings[0].code_type == "other.Cli"


@pytest.mark.parametrize(
    ("column", "setter", "match"),
    [
        ("TIPO_PAG", "setTipoPag", "same"),
        ("RAG_SOC", "setCompanyName", "different"),
        ("RAG_SOC", "setRagsoc", "same"),  # the comparison ignores the case
        ("CAP", "setCAP", "same"),  # an acronym keeps its case: the field is ``CAP``
        ("CAP", "setCap", "same"),
        ("RAG_SOC", "setRagSocieta", "different"),
    ],
)
def test_the_match_is_the_column_without_underscores_against_the_field_in_lower_case(column, setter, match) -> None:
    [mapping] = resultset(f'        c.{setter}(rs.getString("{column}"));', sql="SELECT 1 FROM ARTICOLI").mappings
    assert mapping.match == match


def test_the_field_is_the_setter_name_without_set_and_with_its_first_letter_in_lower_case() -> None:
    found = resultset(
        '        c.setX(rs.getString("CAP"));\n        c.setIdCliente(rs.getString("TIPO_PAG"));\n        c.setURL(rs.getString("RAG_SOC"));'
    ).mappings
    assert {m.column: m.code_field for m in found} == {"CAP": "x", "TIPO_PAG": "idCliente", "RAG_SOC": "URL"}


def test_a_getter_of_any_jdbc_type_is_read_and_one_that_is_no_jdbc_type_is_not() -> None:
    body = "\n".join(
        f'        c.setF{i}(rs.get{kind}("CAP"));'
        for i, kind in enumerate(["String", "Int", "Long", "BigDecimal", "Timestamp", "Date", "Boolean", "Object", "Double", "Bytes", "Clob", "NString"])
    ) + '\n        c.setP(rs.getProperty("CAP"));\n        c.setQ(rs.getParameter("CAP"));\n        c.setR(rs.getAttribute("CAP"));'
    fields = [m.code_field for m in resultset(body).mappings]
    assert sorted(fields) == sorted(f"f{i}" for i in range(12))


def test_the_receiver_of_the_getter_may_have_any_name() -> None:
    body = '        c.setCap(resultSet.getString("CAP"));\n        c.setTipoPag(res.getString("TIPO_PAG"));'
    assert [m.column for m in resultset(body).mappings] == ["CAP", "TIPO_PAG"]


def test_a_constructor_and_an_initializer_less_class_are_read_too() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class CliRow {\n"
        '    private final Object q = prepare("SELECT RAG_SOC FROM CLIENTI");\n'
        "    public CliRow(ResultSet rs, Cli c) throws SQLException {\n"
        '        c.setRagSoc(rs.getString("RAG_SOC"));\n    }\n}\n'
    )
    assert keys(run({"app/CliRow.java": src, "app/Cli.java": BEAN})) == [("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same")]


def test_an_inner_class_uses_its_own_tables() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class Outer {\n"
        '    void a() { run("SELECT NOTE FROM ORDINI"); }\n'
        "    static class Inner {\n"
        '        void q() { run("SELECT NOTE FROM CLIENTI"); }\n'
        "        void m(ResultSet rs, Cli c) throws SQLException {\n"
        '            c.setNote(rs.getString("NOTE"));\n        }\n    }\n}\n'
    )
    assert keys(run({"app/Outer.java": src, "app/Cli.java": BEAN}))[0][:2] == ("CLIENTI", "NOTE")


def test_a_comment_or_a_string_that_looks_like_a_setter_is_not_read() -> None:
    body = (
        '        // c.setRagSoc(rs.getString("RAG_SOC"));\n        /* c.setRagSoc(rs.getString("RAG_SOC")); */\n'
        '        log("c.setRagSoc(rs.getString(\\"RAG_SOC\\"))");'
    )
    assert resultset(body).mappings == []


def test_four_times_the_resultset_classes_take_about_four_times_the_time() -> None:
    def build(count: int):
        sources = {}
        for i in range(count):
            body = "\n".join(f'        c.setNote{j}(rs.getString("NOTE"));\n        v{j} = 1;' for j in range(6))
            sources[f"app/D{i}.java"] = dao(body, sql="SELECT NOTE FROM CLIENTI", name=f"D{i}") + "\n"
        return sources

    def timed(count: int) -> float:
        files = java_files(build(count))
        statements = sql_statements_of(files, "r")
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = extract_orm(files, [], SCHEMA, statements, "r")
            times.append(time.perf_counter() - started)
        assert len(result.mappings) == 6 * count and result.ambiguous == 0
        return min(times)

    small, large = timed(150), timed(600)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.2f}s, {large:.2f}s)"


def test_a_mapping_of_a_property_that_is_not_a_field_of_the_class_is_still_the_name_of_the_setter() -> None:
    body = '        c.setFoo(rs.getString("CAP"));'
    assert resultset(body).mappings[0].code_field == "foo"  # the bean needs no such field: the setter is what the code says


def test_a_variable_with_two_getters_in_its_initializer_is_no_source() -> None:
    body = '        String v = rs.getString("RAG_SOC") + rs.getString("NOTE");\n        c.setRagSoc(v);'
    assert resultset(body).mappings == []


def test_a_keyword_is_no_type_of_a_receiver() -> None:
    body = '        if (c == null) return other = c;\n        other.setRagSoc(rs.getString("RAG_SOC"));'
    assert resultset(body).mappings == []


def test_a_var_whose_type_is_unknown_gives_no_receiver() -> None:
    body = '        var v = make();\n        v.setRagSoc(rs.getString("RAG_SOC"));'
    assert resultset(body).mappings == []


def test_the_type_of_a_generic_parameter_is_its_bare_name() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class CliDao {\n"
        '    void fill(Connection con, Holder<String> h, Holder<?>[] hs) throws SQLException {\n'
        '        ResultSet rs = con.prepareStatement("SELECT RAG_SOC FROM CLIENTI").executeQuery();\n'
        '        h.setRagSoc(rs.getString("RAG_SOC"));\n    }\n}\n'
    )
    result = run({"app/CliDao.java": src, "app/Holder.java": "package app;\npublic class Holder<T> {\n}\n"})
    assert [m.code_type for m in result.mappings] == ["app.Holder"]


def test_a_name_that_is_declared_twice_takes_the_nearest_declaration_above() -> None:
    body = (
        '        { Cli a = new Cli(); a.setCap(rs.getString("CAP")); }\n'
        '        { Other a = new Other(); a.setRagSoc(rs.getString("RAG_SOC")); }'
    )
    assert {(m.column, m.code_type) for m in resultset(body).mappings} == {("CAP", "app.Cli"), ("RAG_SOC", "Other")}


def test_the_simple_name_of_an_outside_generic_type_has_no_type_arguments() -> None:
    src = (
        "package app;\nimport java.sql.*;\npublic class CliDao {\n"
        '    void fill(Connection con, com.ext.Wrapper<java.lang.String> w) throws SQLException {\n'
        '        ResultSet rs = con.prepareStatement("SELECT RAG_SOC FROM CLIENTI").executeQuery();\n'
        '        w.setRagSoc(rs.getString("RAG_SOC"));\n    }\n}\n'
    )
    assert [m.code_type for m in run({"app/CliDao.java": src}).mappings] == ["Wrapper"]
