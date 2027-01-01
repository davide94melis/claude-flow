"""Fixtures shared by the tests of ``db_orm`` (plan 04a, Task 10): a small schema, a DAO and a bean written as Java, an
entity, an ``hbm.xml`` and the functions that run ``extract_orm`` on them."""
from __future__ import annotations

from sdlc_asis.backend import sql_statements_of
from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_model import SchemaModel
from sdlc_asis.db_orm import OrmResult, extract_orm
from sdlc_asis.java import parse_java


DDL = """
CREATE TABLE CLIENTI (
    ID_CLIENTE NUMBER(10) NOT NULL, RAG_SOC VARCHAR2(80), NOTE VARCHAR2(40), TIPO_PAG VARCHAR2(2), CAP VARCHAR2(5),
    CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE));
CREATE TABLE ORDINI (
    ID_ORDINE NUMBER(10) NOT NULL, COD_CLI NUMBER(10), NOTE VARCHAR2(40), DT_EMIS DATE,
    CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE));
CREATE TABLE ARTICOLI (
    ID_ARTICOLO NUMBER(10) NOT NULL, DESCRIZIONE VARCHAR2(40), CONSTRAINT PK_ARTICOLI PRIMARY KEY (ID_ARTICOLO));
CREATE TABLE RIGHE (ID_RIGA NUMBER(10) NOT NULL, DESCRIZIONE VARCHAR2(40), QTA NUMBER(5));
"""


def schema_of(text: str, path: str = "db/s.sql") -> SchemaModel:
    return parse_ddl([DdlFile("r", path, text, "code")]).schema


SCHEMA = schema_of(DDL)


def java_files(sources: dict[str, str]):
    return [parse_java(path, text) for path, text in sources.items()]


def run(
    sources: dict[str, str] | None = None,
    xml: dict[str, str] | None = None,
    schema: SchemaModel = SCHEMA,
    repo: str = "r",
) -> OrmResult:
    files = java_files(sources or {})
    return extract_orm(files, list((xml or {}).items()), schema, sql_statements_of(files, repo), repo)


def keys(result: OrmResult) -> list[tuple[str, str, str, str, str]]:
    return [(m.table, m.column, m.code_type, m.code_field, m.match) for m in result.mappings]


def dao(body: str, sql: str = "SELECT ID_CLIENTE, RAG_SOC FROM CLIENTI", name: str = "CliDao", params: str = "Connection con") -> str:
    return (
        "package app;\nimport java.sql.*;\npublic class " + name + " {\n"
        f"    public Cli load({params}) throws SQLException {{\n"
        f"        PreparedStatement ps = con.prepareStatement(\"{sql}\");\n"
        "        ResultSet rs = ps.executeQuery();\n"
        "        Cli c = new Cli();\n"
        f"{body}\n"
        "        return c;\n    }\n}\n"
    )


BEAN = "package app;\npublic class Cli {\n    public void setRagSoc(String s) {}\n}\n"


def resultset(body: str, sql: str = "SELECT ID_CLIENTE, RAG_SOC FROM CLIENTI", extra: dict[str, str] | None = None, **kw):
    return run({"app/CliDao.java": dao(body, sql, **kw), "app/Cli.java": BEAN, **(extra or {})})


def entity(extra_imports: str = "", header: str = '@Entity\n@Table(name = "clienti", schema = "APP")', body: str = "",
           name: str = "Cli", package: str = "app", imports: str = "import javax.persistence.*;") -> str:
    return f"package {package};\n{imports}\n{extra_imports}\n{header}\npublic class {name} {{\n{body}\n}}\n"


def jpa(*sources: str, xml=None, schema=SCHEMA):
    return run({f"app/{n}.java": s for n, s in zip("ABCDEFGH", sources)}, xml=xml, schema=schema)


HBM = """<?xml version="1.0"?>
<!DOCTYPE hibernate-mapping PUBLIC "-//Hibernate/Hibernate Mapping DTD 3.0//EN" "http://hibernate.org/dtd/hibernate-mapping-3.0.dtd">
<hibernate-mapping package="app">
  <class name="Cli" table="clienti">
    <id name="id" column="ID_CLIENTE"/>
    <property name="ragSoc" column="RAG_SOC"/>
    <property name="note">
      <column name="NOTE" length="40"/>
    </property>
    <property name="nocolumn"/>
  </class>
  <class name="app.Ord" table="S.ordini">
    <id name="idOrdine"><column name="ID_ORDINE"/></id>
    <many-to-one name="cliente" class="Cli" column="COD_CLI"/>
    <many-to-one name="other" class="Unknown" column="X"/>
  </class>
  <class name="Free"/>
</hibernate-mapping>
"""


def hbm(text: str = HBM, name: str = "m/cli.hbm.xml", sources: dict[str, str] | None = None, schema=SCHEMA):
    return run(sources or {}, xml={name: text}, schema=schema)
