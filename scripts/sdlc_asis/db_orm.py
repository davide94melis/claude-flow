"""ORM and the mapping of columns to the fields of the code, for phase 2 (plan 04a, Task 10; DP04a-12, DP04a-21).

``extract_orm`` reads one repo and returns what the code says about its database, apart from the SQL itself:

* ``ResultSet`` (``db_orm_rs``): ``<recv>.set<F>(.. rs.get<X>("<COL>") ..)`` ties a column to a field; the table of the
  column is the only one of the schema that has it, else the only one the class of the method reads or writes, else the
  column is ambiguous (counted, no row); a column that no table has is unresolved (counted, no row).
* JPA (``db_orm_jpa``): ``@Entity`` with ``@Table``, ``@Column(name)``, ``@ManyToOne`` / ``@OneToOne`` with ``@JoinColumn`` and
  ``@JoinTable`` (foreign keys).
* ``hbm.xml`` (``db_orm_xml``): ``class``, ``id``, ``property`` and ``many-to-one``. A MyBatis mapper is not read: the result
  lists ``mybatis`` as unsupported. The bind side (``PreparedStatement``, positional parameters) is out of 04a (DP04a-21).

The parsed Java files, the XML files as ``(path, text)`` pairs (only the ``language: xml`` ones of the repo), the schema and
the SQL statements of the same repo come from the caller; nothing is read from disk and no text of the code or of the
mapping is returned: only names, paths, lines and fixed sentences. ``mappings`` and ``relations`` are sorted, one item for
each place (the caller merges the places of one column-field pair), and so are the ``entities``.
"""
from __future__ import annotations

from .backend import SqlStatement
from .backend_calls import CodeIndex
from .db_model import SchemaModel
from .db_orm_jpa import read_jpa
from .db_orm_model import ColumnMapping, OrmRelation, OrmResult
from .db_orm_rs import read_resultset
from .db_orm_xml import hbm_rows, read_xml
from .java import JavaFile

__all__ = ["ColumnMapping", "OrmRelation", "OrmResult", "extract_orm"]

MYBATIS = "mybatis"


def _mapping_key(mapping: ColumnMapping) -> tuple:
    return (mapping.table, mapping.column, mapping.code_type, mapping.code_field, mapping.source, mapping.repo, mapping.path, mapping.line)


def _relation_key(relation: OrmRelation) -> tuple:
    return (
        relation.table, relation.columns, relation.parent_table, relation.parent_columns, relation.repo, relation.path,
        relation.line, relation.source,
    )


def extract_orm(
    java_files: list[JavaFile],
    xml_files: list[tuple[str, str]],
    schema: SchemaModel,
    statements: list[SqlStatement],
    repo_id: str,
) -> OrmResult:
    """The ORM relations, the column-to-field mappings and the entities of one repo (one call for each repo)."""
    index = CodeIndex(java_files)
    jpa = read_jpa(java_files, index, schema, repo_id)
    scan = read_xml(xml_files, repo_id)
    hbm_entities, hbm_mappings, hbm_relations = hbm_rows(scan.classes, schema, repo_id, jpa.entities)
    resultset, ambiguous, unresolved = read_resultset(java_files, index, schema, statements, repo_id)
    return OrmResult(
        relations=sorted(set(jpa.relations + hbm_relations), key=_relation_key),
        mappings=sorted(set(resultset + jpa.mappings + hbm_mappings), key=_mapping_key),
        entities=dict(sorted({**hbm_entities, **jpa.entities}.items())),
        unsupported=(MYBATIS,) if scan.mybatis else (),
        problems=sorted(scan.problems),
        ambiguous=ambiguous,
        jpa_entities=len(jpa.entities),
        hbm_classes=len(scan.classes),
        orm_files=scan.files + jpa.files,
        unresolved=unresolved,
    )
