"""Plan 04a, Task 10 - ``db_orm``: JPA, ``hbm.xml``, MyBatis, the order and the speed of the result.

The fixtures (a schema, a DAO, an entity, an ``hbm.xml``) are in ``orm_data.py``; the demo and ``ResultSet`` are in
``test_asis_db_orm.py``.
"""
from __future__ import annotations

import contextlib
import socket
import threading
import time
import xml.sax

import pytest
from orm_data import HBM, SCHEMA, BEAN, dao, entity, hbm, java_files, jpa, keys, run

from sdlc_asis.backend import sql_statements_of
from sdlc_asis.db_orm import OrmRelation, extract_orm



def test_an_entity_with_a_table_gives_its_table_and_a_mapping_for_each_column_annotation() -> None:
    body = (
        '    @Id\n    @Column(name = "ID_CLIENTE")\n    private Long id;\n\n'
        '    @Column(name="RAG_SOC") private String ragSoc; // c\n    private String free;\n'
        '    @Column(name = "TIPO_PAG", length = 2)\n    private String tipoPag;\n'
    )
    result = jpa(entity(body=body))
    assert result.entities == {"app.Cli": "CLIENTI"}
    assert [(m.table, m.column, m.code_type, m.code_field, m.match, m.source, m.line) for m in result.mappings] == [
        ("CLIENTI", "ID_CLIENTE", "app.Cli", "id", "different", "jpa", 9),
        ("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same", "jpa", 11),
        ("CLIENTI", "TIPO_PAG", "app.Cli", "tipoPag", "same", "jpa", 14),
    ]
    assert {(m.repo, m.path) for m in result.mappings} == {("r", "app/A.java")}
    assert (result.jpa_entities, result.hbm_classes, result.orm_files) == (1, 0, 1)
    assert result.relations == [] and result.unsupported == () and result.problems == []


def test_an_annotation_of_a_comment_or_of_another_field_is_not_the_one_of_the_field() -> None:
    body = (
        '    // @Column(name = "A_COMMENT")\n    private String one;\n'
        '    /* @Column(name = "B_COMMENT") */\n    private String two;\n'
        '    @Column(name = "RAG_SOC")\n    private String three;\n'
        "    private String four;\n"
    )
    assert [(m.column, m.code_field) for m in jpa(entity(body=body)).mappings] == [("RAG_SOC", "three")]


def test_an_entity_with_no_table_annotation_gives_nothing_and_a_table_with_no_entity_neither() -> None:
    body = '    @Column(name = "RAG_SOC")\n    private String ragSoc;\n'
    bare = jpa(entity(header="@Entity", body=body))
    assert (bare.entities, bare.mappings, bare.jpa_entities) == ({}, [], 0)
    assert bare.orm_files == 1  # it is a file of the ORM all the same
    no_entity = jpa(entity(header='@Table(name = "clienti")', body=body))
    assert (no_entity.entities, no_entity.mappings) == ({}, [])


def test_an_entity_annotation_of_another_library_is_not_jpa() -> None:
    body = '    @Column(name = "RAG_SOC")\n    private String ragSoc;\n'
    other = entity(imports="import com.other.annotation.Entity;\nimport com.other.annotation.Table;", body=body)
    assert jpa(other).entities == {}
    assert jpa(entity(imports="import jakarta.persistence.Entity;\nimport jakarta.persistence.Table;\nimport jakarta.persistence.Column;", body=body)).entities == {"app.Cli": "CLIENTI"}
    assert jpa(entity(imports="import javax.persistence.Entity;", body=body)).entities == {}  # `Table` is not imported
    qualified = entity(imports="", header='@javax.persistence.Entity\n@javax.persistence.Table(name = "ordini")', body="    @javax.persistence.Column(name = \"COD_CLI\")\n    private Long codCli;\n")
    assert jpa(qualified).entities == {"app.Cli": "ORDINI"}
    assert keys(jpa(qualified)) == [("ORDINI", "COD_CLI", "app.Cli", "codCli", "same")]


def test_the_table_name_is_the_name_argument_without_schema_quotes_or_case() -> None:
    for written, expected in (('name = "ordini"', "ORDINI"), ('schema = "S", name = "ordini"', "ORDINI"), ('name = "S.ordini"', "ORDINI"),
                              ('name = "\\"Ordini\\""', "ORDINI"), ('name = "`ordini`"', "ORDINI")):
        assert jpa(entity(header=f"@Entity\n@Table({written})")).entities == {"app.Cli": expected}, written
    nested = '@Entity\n@Table(uniqueConstraints = @UniqueConstraint(name = "UK_X", columnNames = {"A"}), name = "ordini")'
    assert jpa(entity(header=nested)).entities == {"app.Cli": "ORDINI"}
    assert jpa(entity(header='@Entity\n@Table(schema = "S")')).entities == {}  # no name: no table
    assert jpa(entity(header='@Entity\n@Table')).entities == {}


def test_a_many_to_one_with_a_join_column_is_a_relation_to_the_table_of_the_entity_it_names() -> None:
    parent = entity(name="Cli", body="    @Id\n    @Column(name = \"ID_CLIENTE\")\n    private Long id;\n")
    child_body = (
        '    @ManyToOne\n    @JoinColumn(name = "cod_cli", referencedColumnName = "id_cliente")\n    private Cli cliente;\n'
    )
    child = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=child_body)
    result = jpa(parent, child)
    assert result.relations == [OrmRelation("ORDINI", ("COD_CLI",), "CLIENTI", ("ID_CLIENTE",), "r", "app/B.java", 9, "jpa")]


def test_a_join_column_with_no_referenced_column_points_at_the_primary_key_of_the_schema() -> None:
    parent = entity(name="Cli")
    child = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body='    @OneToOne\n    @JoinColumn(name = "COD_CLI")\n    private Cli cliente;\n')
    [relation] = jpa(parent, child).relations
    assert (relation.table, relation.columns, relation.parent_table, relation.parent_columns) == ("ORDINI", ("COD_CLI",), "CLIENTI", ("ID_CLIENTE",))
    no_pk = entity(header='@Entity\n@Table(name = "righe")', name="Cli")  # a table with no primary key: nothing to point at
    [lone] = jpa(no_pk, child).relations
    assert (lone.parent_table, lone.parent_columns) == ("RIGHE", ())
    unknown = entity(header='@Entity\n@Table(name = "sconosciuta")', name="Cli")  # a table the schema does not hold
    [lost] = jpa(unknown, child).relations
    assert (lost.parent_table, lost.parent_columns) == ("SCONOSCIUTA", ())


def test_a_composite_join_column_is_one_relation_and_a_relation_needs_an_entity_on_the_other_side() -> None:
    parent = entity(name="Cli")
    two = (
        '    @ManyToOne\n    @JoinColumns({@JoinColumn(name = "A", referencedColumnName = "X"), @JoinColumn(name = "B", referencedColumnName = "Y")})\n'
        "    private Cli cliente;\n"
    )
    child = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=two)
    [relation] = jpa(parent, child).relations
    assert (relation.columns, relation.parent_columns) == (("A", "B"), ("X", "Y"))
    plain = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body='    @ManyToOne\n    @JoinColumn(name = "A")\n    private Plain cliente;\n')
    assert jpa(parent, plain).relations == []  # `Plain` is no entity of the repo
    assert jpa(plain).relations == []


def test_a_one_to_many_with_mapped_by_and_a_join_column_without_a_relation_annotation_give_no_relation() -> None:
    body = (
        '    @OneToMany(mappedBy = "cliente")\n    private java.util.List<Ord> ordini;\n'
        '    @JoinColumn(name = "COD_CLI")\n    private Cli lonely;\n'
        '    @ManyToOne\n    private Cli nojoin;\n'
    )
    assert jpa(entity(body=body)).relations == []


def test_a_join_table_gives_two_relations() -> None:
    other = entity(header='@Entity\n@Table(name = "articoli")', name="Art")
    body = (
        '    @ManyToMany\n    @JoinTable(name = "ord_art", joinColumns = {@JoinColumn(name = "ID_ORD")},\n'
        '            inverseJoinColumns = @JoinColumn(name = "ID_ART", referencedColumnName = "ID_ARTICOLO"))\n'
        "    private java.util.Set<Art> articoli;\n"
    )
    owner = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body)
    relations = jpa(other, owner).relations
    assert [(r.table, r.columns, r.parent_table, r.parent_columns, r.line, r.source) for r in relations] == [
        ("ORD_ART", ("ID_ART",), "ARTICOLI", ("ID_ARTICOLO",), 10, "jpa"),
        ("ORD_ART", ("ID_ORD",), "ORDINI", ("ID_ORDINE",), 10, "jpa"),
    ]


def test_a_join_table_with_no_entity_on_the_other_side_gives_the_owning_relation_only() -> None:
    body = '    @ManyToMany\n    @JoinTable(name = "ord_art", joinColumns = @JoinColumn(name = "ID_ORD"), inverseJoinColumns = @JoinColumn(name = "ID_ART"))\n    private java.util.Set<Plain> articoli;\n'
    owner = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body)
    assert [(r.table, r.columns, r.parent_table) for r in jpa(owner).relations] == [("ORD_ART", ("ID_ORD",), "ORDINI")]
    nameless = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body.replace('name = "ord_art", ', ""))
    assert jpa(nameless).relations == []


def test_the_entities_of_other_files_and_inner_types_are_found() -> None:
    inner = entity(header="", name="Outer", body='    @Entity\n    @Table(name = "articoli")\n    public static class Inner {\n        @Column(name = "DESCRIZIONE")\n        String d;\n    }')
    result = jpa(inner)
    assert result.entities == {"app.Outer.Inner": "ARTICOLI"}
    assert keys(result) == [("ARTICOLI", "DESCRIZIONE", "app.Outer.Inner", "d", "different")]


def test_a_class_without_entity_or_a_syntax_error_does_not_stop_the_others() -> None:
    broken = "package app;\nimport javax.persistence.*;\n@Entity\n@Table(name = \"ordini\")\npublic class Broken {\n    @Column(name = \"COD_CLI\"\n    private Long x;\n"
    good = entity(body='    @Column(name = "RAG_SOC")\n    private String ragSoc;\n')
    result = jpa(broken, good)
    assert result.entities["app.Cli"] == "CLIENTI"
    assert [(m.table, m.column, m.code_type) for m in result.mappings if m.code_type == "app.Cli"] == [("CLIENTI", "RAG_SOC", "app.Cli")]
    assert all(m.code_type != "app.Broken" or m.column != "COD_CLI" for m in result.mappings)


def test_an_hbm_file_gives_entities_mappings_and_relations_with_the_line_of_the_element() -> None:
    result = hbm()
    assert result.entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}
    assert [(m.table, m.column, m.code_type, m.code_field, m.match, m.source, m.path, m.line) for m in result.mappings] == [
        ("CLIENTI", "ID_CLIENTE", "app.Cli", "id", "different", "hbm", "m/cli.hbm.xml", 5),
        ("CLIENTI", "NOTE", "app.Cli", "note", "same", "hbm", "m/cli.hbm.xml", 7),
        ("CLIENTI", "RAG_SOC", "app.Cli", "ragSoc", "same", "hbm", "m/cli.hbm.xml", 6),
        ("ORDINI", "ID_ORDINE", "app.Ord", "idOrdine", "same", "hbm", "m/cli.hbm.xml", 13),
    ]
    assert result.relations == [OrmRelation("ORDINI", ("COD_CLI",), "CLIENTI", ("ID_CLIENTE",), "r", "m/cli.hbm.xml", 14, "hbm")]
    assert (result.jpa_entities, result.hbm_classes, result.orm_files) == (0, 2, 1)
    assert result.unsupported == () and result.problems == []


def test_an_hbm_class_in_the_repo_is_named_by_its_qualified_name_and_one_outside_by_the_name_written() -> None:
    sources = {"app/Cli.java": "package app;\npublic class Cli {\n}\n"}
    text = HBM.replace('package="app"', "").replace('name="Cli" table', 'name="app.Cli" table').replace('class="Cli"', 'class="app.Cli"')
    assert hbm(text, sources=sources).entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}
    outside = '<hibernate-mapping><class name="ext.Thing" table="ordini"><property name="x" column="COD_CLI"/></class></hibernate-mapping>'
    result = hbm(outside)
    assert result.entities == {"ext.Thing": "ORDINI"}
    assert keys(result) == [("ORDINI", "COD_CLI", "ext.Thing", "x", "different")]


def test_an_hbm_namespace_and_a_prefix_are_read_by_the_local_names() -> None:
    text = (
        '<hb:hibernate-mapping xmlns:hb="http://www.hibernate.org/xsd/hibernate-mapping">'
        '<hb:class name="a.B" table="ordini"><hb:property name="codCli" column="COD_CLI"/></hb:class></hb:hibernate-mapping>'
    )
    assert keys(hbm(text)) == [("ORDINI", "COD_CLI", "a.B", "codCli", "same")]
    default_ns = '<hibernate-mapping xmlns="urn:x"><class name="a.B" table="ordini"><property name="codCli" column="COD_CLI"/></class></hibernate-mapping>'
    assert keys(hbm(default_ns)) == [("ORDINI", "COD_CLI", "a.B", "codCli", "same")]


def test_an_hbm_with_an_internal_subset_is_a_problem_and_is_not_read() -> None:
    text = (
        '<?xml version="1.0"?>\n<!DOCTYPE hibernate-mapping [\n  <!ENTITY a "AAAA">\n  <!ENTITY b "&a;&a;&a;&a;">\n]>\n'
        '<hibernate-mapping><class name="a.B" table="ordini"><property name="x" column="COD_CLI"/></class></hibernate-mapping>\n'
    )
    result = hbm(text)
    assert result.problems == [("r", "m/cli.hbm.xml", 2, "XML with an internal DOCTYPE subset is not read")]
    assert result.mappings == [] and result.entities == {} and result.relations == []
    assert result.orm_files == 1


def test_a_mapper_with_an_internal_subset_is_a_problem_too_and_is_still_mybatis() -> None:
    text = '<!DOCTYPE mapper [<!ENTITY x "y">]>\n<mapper namespace="a.B"></mapper>\n'
    result = hbm(text, name="m/a.xml")
    assert result.problems == [("r", "m/a.xml", 1, "XML with an internal DOCTYPE subset is not read")]
    assert result.unsupported == ("mybatis",)


def test_a_file_with_an_internal_subset_and_another_root_is_ignored_without_a_problem() -> None:
    pom = '<?xml version="1.0"?>\n<!DOCTYPE project [<!ENTITY x "y">]>\n<project><class name="a.B" table="t"/></project>\n'
    result = hbm(pom, name="pom.xml")
    assert (result.problems, result.unsupported, result.entities, result.orm_files) == ([], (), {}, 0)
    commented = "<!-- <hibernate-mapping> -->\n<!DOCTYPE x [<!ENTITY y \"z\">]>\n<x/>\n"
    result = hbm(commented, name="x.xml")
    assert (result.problems, result.unsupported, result.entities, result.orm_files) == ([], (), {}, 0)


def test_a_comment_and_a_processing_instruction_before_the_root_do_not_hide_it() -> None:
    text = "<?xml version=\"1.0\"?>\n<!-- <project> a license -->\n<?pi x?>\n" + HBM.split("\n", 2)[2]
    assert hbm(text).entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}
    assert hbm("﻿" + HBM).entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}


def test_a_mybatis_mapper_is_unsupported_once() -> None:
    mapper = '<?xml version="1.0"?>\n<!DOCTYPE mapper PUBLIC "-//mybatis.org//DTD Mapper 3.0//EN" "http://mybatis.org/dtd/mybatis-3-mapper.dtd">\n<mapper namespace="a.B"><select id="x">SELECT 1</select></mapper>\n'
    result = run({}, xml={"m/a.xml": mapper, "m/b.xml": mapper, "m/c.hbm.xml": HBM})
    assert result.unsupported == ("mybatis",)
    assert result.orm_files == 3
    assert result.problems == [] and "app.Cli" in result.entities


def test_a_malformed_hbm_is_a_problem_and_never_an_exception() -> None:
    result = hbm('<hibernate-mapping>\n<class name="a.B" table="ordini">\n<property name="x"\n</class>')
    assert [(p[0], p[1], p[3]) for p in result.problems] == [("r", "m/cli.hbm.xml", "hbm file is not well-formed XML")]
    assert result.problems[0][2] >= 1
    assert result.mappings == [] and result.entities == {}


def test_an_xml_file_that_is_no_mapping_is_ignored() -> None:
    beans = '<beans><class name="a.B" table="ordini"><property name="x" column="COD_CLI"/></class></beans>'
    broken = "<<<< not xml at all"
    empty = ""
    result = run({}, xml={"a.xml": beans, "b.xml": broken, "c.xml": empty, "d.xml": "<project>"})
    assert (result.entities, result.mappings, result.problems, result.unsupported, result.orm_files) == ({}, [], [], (), 0)


def test_an_hbm_does_not_load_an_external_dtd_or_entity() -> None:
    text = '<!DOCTYPE hibernate-mapping SYSTEM "file:///nonexistent/dtd.dtd">\n<hibernate-mapping><class name="a.B" table="ordini"/></hibernate-mapping>'
    assert hbm(text).entities == {"a.B": "ORDINI"}


def test_hbm_and_jpa_entities_are_counted_apart_and_both_are_in_the_entities() -> None:
    result = run(
        {"app/A.java": entity(body='    @Column(name = "RAG_SOC")\n    private String ragSoc;\n')}, xml={"m/cli.hbm.xml": HBM}
    )
    assert result.entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}
    assert (result.jpa_entities, result.hbm_classes, result.orm_files) == (1, 2, 2)


def test_the_result_holds_names_and_no_text_of_the_customer() -> None:
    secret = "ACME-SEGRETO-4711"
    java = entity(body=f'    private static final String K = "{secret}";\n    // {secret}\n    @Column(name = "RAG_SOC")\n    private String ragSoc;\n')
    xml = HBM.replace("<hibernate-mapping", f'<!-- {secret} -->\n<hibernate-mapping', 1).replace('length="40"', f'default="{secret}"')
    bad = f'<!DOCTYPE hibernate-mapping [<!ENTITY x "{secret}">]><hibernate-mapping/>'
    dao_src = dao(f'        c.setRagSoc(rs.getString("RAG_SOC"));\n        log("{secret}");', sql=f"SELECT RAG_SOC FROM CLIENTI WHERE X = '{secret}'")
    files = java_files({"app/A.java": java, "app/CliDao.java": dao_src, "app/Cli.java": BEAN})
    result = extract_orm(files, [("m/a.hbm.xml", xml), ("m/bad.xml", bad)], SCHEMA, sql_statements_of(files, "r"), "r")
    assert result.mappings and result.entities and result.problems
    assert secret not in repr(result)
    assert all(secret not in text for problem in result.problems for text in map(str, problem))


def test_the_result_does_not_depend_on_the_order_of_the_inputs() -> None:
    sources = {"app/CliDao.java": dao('        c.setRagSoc(rs.getString("RAG_SOC"));'), "app/Cli.java": BEAN,
               "app/A.java": entity(body='    @Column(name = "RAG_SOC")\n    private String ragSoc;\n')}
    xml = {"m/b.hbm.xml": HBM, "m/a.hbm.xml": HBM.replace("clienti", "ordini")}
    forward = run(sources, xml=xml)
    backward = run(dict(reversed(list(sources.items()))), xml=dict(reversed(list(xml.items()))))
    assert forward == backward
    rows = [(m.table, m.column, m.code_type, m.code_field, m.source, m.path, m.line) for m in forward.mappings]
    assert rows == sorted(rows)


def test_a_result_is_made_of_plain_frozen_data() -> None:
    result = hbm()
    with pytest.raises(AttributeError):
        result.ambiguous = 3  # type: ignore[misc]
    with pytest.raises(AttributeError):
        result.mappings[0].table = "X"  # type: ignore[misc]
    assert isinstance(result.entities, dict) and isinstance(result.unsupported, tuple) and isinstance(result.problems, list)


def test_four_times_the_entities_and_hbm_files_take_about_four_times_the_time() -> None:
    def build(count: int):
        sources = {}
        for i in range(count):
            body = "".join(
                f'    @Column(name = "C{k}")\n    private String f{k};\n    @ManyToOne\n    @JoinColumn(name = "R{k}")\n    private E{i} p{k};\n'
                for k in range(8)
            )
            sources[f"app/E{i}.java"] = entity(header=f'@Entity\n@Table(name = "t{i}")', name=f"E{i}", body=body)
        xml = [
            (f"m/h{i}.hbm.xml", '<hibernate-mapping><class name="x.H%d" table="h%d">%s</class></hibernate-mapping>' % (
                i, i, "".join(f'<property name="p{k}" column="C{k}"/>' for k in range(8))))
            for i in range(count)
        ]
        return sources, xml

    def timed(count: int) -> float:
        sources, xml = build(count)
        files = java_files(sources)
        statements = sql_statements_of(files, "r")
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = extract_orm(files, xml, SCHEMA, statements, "r")
            times.append(time.perf_counter() - started)
        assert len(result.mappings) == 16 * count and len(result.relations) == 8 * count
        return min(times)

    small, large = timed(100), timed(400)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.2f}s, {large:.2f}s)"


def test_an_hbm_link_may_point_at_a_jpa_entity_and_a_property_ref_has_no_parent_columns() -> None:
    text = (
        '<hibernate-mapping package="app"><class name="Ord" table="ordini">'
        '<many-to-one name="c" class="Cli" column="COD_CLI"/>'
        '<many-to-one name="d" class="Cli" column="X" property-ref="code"/>'
        "</class></hibernate-mapping>"
    )
    result = run({"app/A.java": entity(name="Cli")}, xml={"m/o.hbm.xml": text})
    assert [(r.columns, r.parent_table, r.parent_columns, r.source) for r in result.relations] == [
        (("COD_CLI",), "CLIENTI", ("ID_CLIENTE",), "hbm"),
        (("X",), "CLIENTI", (), "hbm"),
    ]


def test_the_annotations_of_a_method_are_not_the_ones_of_the_next_field() -> None:
    body = (
        '    @Column(name = "RAG_SOC")\n    public String getRagSoc() {\n        return ragSoc;\n    }\n'
        '    private String ragSoc;\n    private java.util.List<String> xs = java.util.Arrays.asList("a", "b");\n'
        '    @Column(name = "NOTE") private String note;\n'
    )
    assert keys(jpa(entity(body=body))) == [("CLIENTI", "NOTE", "app.Cli", "note", "same")]


def test_a_join_column_with_no_name_gives_no_relation_and_a_partial_reference_falls_back_to_the_key() -> None:
    parent = entity(name="Cli")

    def child(annotation: str) -> str:
        body = f"    @ManyToOne\n    {annotation}\n    private Cli cliente;\n"
        return entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body)

    assert jpa(parent, child('@JoinColumn(referencedColumnName = "X")')).relations == []
    [partial] = jpa(
        parent, child('@JoinColumns({@JoinColumn(name = "A", referencedColumnName = "X"), @JoinColumn(name = "B")})')
    ).relations
    assert (partial.columns, partial.parent_columns) == (("A", "B"), ())  # the key of CLIENTI has one column, not two
    [single] = jpa(parent, child('@JoinColumn(name = "A", referencedColumnName = "X")')).relations
    assert single.parent_columns == ("X",)


def test_an_annotation_of_a_package_that_is_not_jpa_is_not_one() -> None:
    header = '@com.other.Entity\n@javax.persistence.Table(name = "ordini")'
    assert jpa(entity(header=header, imports="")).entities == {}
    assert jpa(entity(header='@javax.persistence.Entity\n@com.other.Table(name = "ordini")', imports="")).entities == {}


def test_a_type_with_a_table_and_no_entity_is_none_even_beside_an_entity() -> None:
    both = (
        "package app;\nimport javax.persistence.*;\n@Entity\n@Table(name = \"clienti\")\nclass One {\n}\n"
        '@Table(name = "ordini")\nclass Two {\n    @Column(name = "COD_CLI")\n    Long codCli;\n}\n'
    )
    result = jpa(both)
    assert result.entities == {"app.One": "CLIENTI"} and result.mappings == []


def test_a_column_annotation_with_no_name_gives_no_mapping() -> None:
    body = '    @Column(length = 5)\n    private String x;\n    @Column(name = "")\n    private String y;\n    @Column(name = "RAG_SOC")\n    private String z;\n'
    assert [(m.column, m.code_field) for m in jpa(entity(body=body)).mappings] == [("RAG_SOC", "z")]


def test_a_root_name_hidden_in_an_entity_of_the_subset_does_not_change_the_root() -> None:
    text = (
        '<!DOCTYPE hibernate-mapping [\n  <!ENTITY a "x">\n  <!ENTITY b \'<project/>\'>\n]>\n'
        '<hibernate-mapping><class name="a.B" table="ordini"/></hibernate-mapping>\n'
    )
    result = hbm(text)
    assert result.problems == [("r", "m/cli.hbm.xml", 1, "XML with an internal DOCTYPE subset is not read")]
    assert result.entities == {}


def test_the_problems_are_in_the_order_of_the_paths_whatever_the_order_of_the_files() -> None:
    bad = "<!DOCTYPE hibernate-mapping [<!ENTITY a \"b\">]><hibernate-mapping/>"
    result = run({}, xml={"m/z.hbm.xml": bad, "m/a.hbm.xml": bad, "m/b.hbm.xml": "<hibernate-mapping><class"})
    assert [(p[1], p[3]) for p in result.problems] == [
        ("m/a.hbm.xml", "XML with an internal DOCTYPE subset is not read"),
        ("m/b.hbm.xml", "hbm file is not well-formed XML"),
        ("m/z.hbm.xml", "XML with an internal DOCTYPE subset is not read"),
    ]


# --- fix round 1 (R04a-114): subset problems never silent, linear generic reads, plain names, one parser ----------------

SUBSET_PROBLEM = "XML with an internal DOCTYPE subset is not read"


def test_an_unbalanced_quote_in_a_comment_of_the_subset_does_not_hide_the_file() -> None:
    prolog = '<?xml version="1.0"?>\n<!DOCTYPE {root} [\n  <!-- it\'s a comment -->\n  <!ENTITY a "AAAA">\n]>\n'
    body = '<{root}><class name="a.B" table="ordini"/><!-- don\'t --></{root}>\n'
    hbm_result = hbm((prolog + body).format(root="hibernate-mapping"))
    assert hbm_result.problems == [("r", "m/cli.hbm.xml", 2, SUBSET_PROBLEM)] and hbm_result.orm_files == 1
    mapper = hbm((prolog + body).format(root="mapper"), name="m/a.xml")
    assert mapper.problems == [("r", "m/a.xml", 2, SUBSET_PROBLEM)] and mapper.unsupported == ("mybatis",)


def test_a_comment_or_a_processing_instruction_in_the_subset_may_hold_any_marks() -> None:
    text = (
        '<!DOCTYPE hibernate-mapping [\n  <!-- ]> " \' -->\n  <?pi ]> \'?>\n  <!ENTITY a "x">\n'
        "  <!ENTITY b '<project/>'>\n]>\n<hibernate-mapping/>\n"  # a `]` in a comment must not end the subset early
    )
    result = hbm(text)
    assert result.problems == [("r", "m/cli.hbm.xml", 1, SUBSET_PROBLEM)] and result.orm_files == 1


def test_a_doctype_that_never_ends_names_the_root_and_is_never_a_silent_skip() -> None:
    swallowed = '<!DOCTYPE hibernate-mapping [\n  <!ENTITY a "x>\n]>\n<hibernate-mapping name="Cli"/>\n'
    assert hbm(swallowed).problems == [("r", "m/cli.hbm.xml", 1, SUBSET_PROBLEM)]
    mapper = hbm('<!DOCTYPE mapper [\n  <!ENTITY a "x>\n]>\n<mapper namespace="a"/>\n', name="m/a.xml")
    assert mapper.problems == [("r", "m/a.xml", 1, SUBSET_PROBLEM)] and mapper.unsupported == ("mybatis",)
    cut = hbm('<!DOCTYPE hibernate-mapping PUBLIC "-//Hibernate/Hibernate Mapping DTD 3.0//EN')
    assert [(p[1], p[3]) for p in cut.problems] == [("m/cli.hbm.xml", "hbm file is not well-formed XML")]
    other = hbm('<!DOCTYPE project [\n  <!ENTITY a "x>\n]>\n<project name="Cli"/>\n', name="pom.xml")
    assert (other.problems, other.unsupported, other.orm_files) == ([], (), 0)


def test_the_xml_reader_does_not_depend_on_the_parser_list_of_the_environment(monkeypatch) -> None:
    monkeypatch.setattr(xml.sax, "default_parser_list", ["no_such_parser_module"])
    assert hbm().entities == {"app.Cli": "CLIENTI", "app.Ord": "ORDINI"}


@contextlib.contextmanager
def _closing_server():
    """A local server that accepts every connection, closes it at once and counts it (a list that grows): a reader that
    connects fails the read at once and is counted, it does not wait for an answer for ever."""
    connections: list[str] = []
    stop = threading.Event()
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(5)
        server.settimeout(0.05)

        def serve() -> None:
            while True:
                try:
                    client, _ = server.accept()
                except TimeoutError:
                    if stop.is_set():  # the backlog is empty and the test has done
                        return
                    continue
                connections.append("connected")
                client.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.getsockname()[1]}/x.dtd", connections
        finally:
            stop.set()
            thread.join(5)
        assert not thread.is_alive()


def test_an_hbm_never_connects_for_a_dtd_or_an_entity() -> None:
    root = '<hibernate-mapping><class name="a.B" table="ordini"/>%s</hibernate-mapping>'
    failure = None
    with _closing_server() as (url, connections):
        texts = {
            "m/dtd.hbm.xml": f'<!DOCTYPE hibernate-mapping SYSTEM "{url}">\n' + root % "",
            "m/general.hbm.xml": f'<!DOCTYPE hibernate-mapping [<!ENTITY e SYSTEM "{url}">]>\n' + root % "&e;",
            "m/parameter.hbm.xml": f'<!DOCTYPE hibernate-mapping [<!ENTITY % p SYSTEM "{url}"> %p;]>\n' + root % "",
            "m/undeclared.hbm.xml": f'<!DOCTYPE hibernate-mapping SYSTEM "{url}">\n' + root % "&e;",
        }
        try:
            result = run({}, xml=texts)
        except Exception as error:  # a connection that was opened is closed by the server and fails the read
            failure = error
    assert not connections, f"the reader connected {len(connections)} time(s) for a DTD or an entity"
    assert failure is None, failure
    assert result.entities == {"a.B": "ORDINI"}  # the files with a plain external DTD are read, the DTD is not
    assert sorted((p[1], p[3]) for p in result.problems) == [
        ("m/general.hbm.xml", SUBSET_PROBLEM), ("m/parameter.hbm.xml", SUBSET_PROBLEM),
    ]


def test_a_long_word_run_before_the_generic_argument_of_a_field_takes_linear_time() -> None:
    def timed(size: int) -> float:
        body = (
            '    @ManyToMany\n    @JoinTable(name = "ord_art", joinColumns = @JoinColumn(name = "ID_ORD"))\n'
            f"    private {'a' * size}<Plain> articoli;\n"
        )
        files = java_files({"app/Ord.java": entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body)})
        statements = sql_statements_of(files, "r")
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = extract_orm(files, [], SCHEMA, statements, "r")
            times.append(time.perf_counter() - started)
        assert [r.table for r in result.relations] == ["ORD_ART"]
        return min(times)

    small, large = timed(4000), timed(16000)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.3f}s, {large:.3f}s)"


def test_the_generic_argument_of_a_join_table_field_may_be_spaced_qualified_or_nested() -> None:
    other = entity(header='@Entity\n@Table(name = "articoli")', name="Art")
    base = '    @ManyToMany\n    @JoinTable(name = "ord_art", joinColumns = @JoinColumn(name = "ID_ORD"), inverseJoinColumns = @JoinColumn(name = "ID_ART"))\n'
    for declared in ("Set<Art>", "java.util.Set< Art >", "java.util.Set<app.Art>", "Set<Art >"):
        owner = entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=base + f"    private {declared} articoli;\n")
        assert len(jpa(other, owner).relations) == 2, declared


def test_a_name_of_blanks_or_quotes_is_no_name() -> None:
    columns = '    @Column(name = "RAG_SOC")\n    private String ragSoc;\n'
    assert jpa(entity(header='@Entity\n@Table(name = " ")', body=columns)).entities == {}
    assert jpa(entity(header='@Entity\n@Table(name = "\\"\\"")', body=columns)).entities == {}
    parent = entity(name="Cli")
    for annotation in ('@JoinColumn(name = " ")', '@JoinColumn(name = "\\"\\"")'):
        body = f"    @ManyToOne\n    {annotation}\n    private Cli cliente;\n"
        assert jpa(parent, entity(header='@Entity\n@Table(name = "ordini")', name="Ord", body=body)).relations == []


def test_the_entities_are_in_the_order_of_their_names() -> None:
    zeta = entity(header='@Entity\n@Table(name = "ordini")', name="Zeta")
    alfa = entity(header='@Entity\n@Table(name = "clienti")', name="Alfa")
    assert list(jpa(zeta, alfa).entities) == ["app.Alfa", "app.Zeta"]
    mixed = run({"app/Zeta.java": zeta}, xml={"m/cli.hbm.xml": HBM})
    assert list(mixed.entities) == sorted(mixed.entities)


# --- fix round 2 (R04a-116): a comment or a PI that never ends is read in linear time ---------------------------------------


@pytest.mark.parametrize("shape", ["<!--", "<?"])
@pytest.mark.parametrize(
    ("head", "problem"),
    [("<!DOCTYPE hibernate-mapping ", "hbm file is not well-formed XML"), ("<!DOCTYPE hibernate-mapping [\n", SUBSET_PROBLEM)],
)
def test_a_comment_or_a_processing_instruction_that_never_ends_takes_linear_time_and_is_never_a_silent_skip(shape, head, problem) -> None:
    def timed(size: int) -> float:
        texts = {"m/cli.hbm.xml": head + shape * size}
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = run({}, xml=texts)
            times.append(time.perf_counter() - started)
        assert [p[3] for p in result.problems] == [problem] and result.orm_files == 1
        return min(times)

    small, large = timed(3000), timed(12000)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.3f}s, {large:.3f}s)"


def test_many_doctypes_with_a_subset_take_linear_time_and_the_line_is_the_one_of_the_last() -> None:
    def timed(size: int) -> float:
        texts = {"m/cli.hbm.xml": "<!DOCTYPE hibernate-mapping [x]>\n" * size + "<hibernate-mapping/>"}
        times = []
        for _ in range(3):
            started = time.perf_counter()
            result = run({}, xml=texts)
            times.append(time.perf_counter() - started)
        assert result.problems == [("r", "m/cli.hbm.xml", size, SUBSET_PROBLEM)]
        return min(times)

    small, large = timed(3000), timed(12000)
    assert large / small < 8, f"x4 gave x{large / small:.1f} ({small:.3f}s, {large:.3f}s)"


def test_a_comment_or_a_processing_instruction_that_never_ends_in_the_subset_still_names_the_root() -> None:
    for opening in ("<!--", "<?"):
        text = f'<!DOCTYPE mapper [\n  {opening} never closed\n]>\n<mapper namespace="a"/>\n'
        result = hbm(text, name="m/a.xml")
        assert result.problems == [("r", "m/a.xml", 1, SUBSET_PROBLEM)] and result.unsupported == ("mybatis",)
        other = hbm(text.replace("mapper", "project"), name="pom.xml")
        assert (other.problems, other.unsupported, other.orm_files) == ([], (), 0)
