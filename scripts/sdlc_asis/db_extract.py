"""Phase 2, deterministic core: ``schema.json``, the ``db`` layer of the graph, the frontier, the CRUD matrix, the column
mapping and the extraction report (plan 04a, Task 11; DP04a-2, DP04a-3, DP04a-11, DP04a-12, DP04a-16).

``db_extract`` runs on every granted and pinned repo of the landscape (invariant 7: the whole perimeter, never a slice):

1. all the checkouts are opened first; the SQL and XML files of every repo are read as text (``db_sources``);
2. ``db_ddl.parse_ddl`` replays the DDL files of all the repos, ``db_catalog.merge_catalog`` merges the catalog export when
   there is one, ``db_plsql.parse_plsql`` reads the routines;
3. for each repo the Java files are parsed once, and the same list feeds ``backend.sql_statements_of`` and
   ``db_orm.extract_orm`` (the SQL of the code, the ORM and the column mapping); the statements are kept in memory only
   (``SqlStatement.text`` is never written);
4. the files are written: ``as-is/db/{schema.json,crud-matrix.csv,column-mapping.csv,extraction-report.json}``, the candidate
   foreign keys and the probes (``relations.candidates.jsonl``, ``relations.probes.csv`` and, only while a probe is still
   pending, ``as-is/.work/db/probes.sql``: see ``db_candidate_files``) and, when a
   catalog is in effect, the normalized ``as-is/db/catalog/*.csv``; the three files of the ``db`` layer
   (``db.nodes.csv``, ``db.edges.csv``, ``db.frontier.csv``), the merged graph, and the manifest (``extractor_versions``
   ``ddl``, ``catalog`` and ``orm``, all ``1.0``). Nothing is written before every input has been read and checked; only the
   refresh of the merged graph and of the manifest, at the very end, can still refuse (``ScanRefused``).

The catalog: ``catalog`` (a folder) and ``database`` (the id of a ``granted`` database of the landscape) import an export;
it is kept normalized under ``as-is/db/catalog/``. Without them, the catalog that an earlier run stored is read again:
``catalog.database`` of the previous ``extraction-report.json`` names the database, read before any file is written; if
that database is no longer ``granted`` in the landscape the stored catalog is ignored and a warning says so. ``probes`` (a CSV
of probe results) and ``date`` (the day they were taken) merge the counts into the ``done`` rows of ``relations.probes.csv``;
the rows already ``done`` are kept by every later extraction.

``table.database`` of ``schema.json`` is the id of the only database of the landscape when it declares one, else the id the
catalog was imported for (a table of the export), else ``""``. The CRUD matrix and the column mapping keep only the tables
of the schema (a name that is no table of it, say the alias of a subquery, has no row); the graph gives a stub node to a
table that a routine or a view touches and no DDL declares (see ``db_layer``).

The report counts: ``files.ddl`` the SQL files that are not ``data`` read as text, ``files.plsql`` those among them with at
least one routine, ``files.seed`` the SQL files whose role is ``data``, ``files.java`` the Java files parsed,
``files.orm`` the hbm and mapper XML files plus the Java files with an ``@Entity``; ``statements_ignored`` the groups of
Java string literals that name no table and no routine; ``mapping.skipped`` the (table, column) keys left out of the
mapping for a name outside the grammar of a claim.
``undeclared`` (R04a-117) is what only the graph knows: ``tables`` the sorted names of the stub nodes (a table a routine or a
view touches that no DDL or export declares) and ``crud_rows_dropped`` the rows of the CRUD matrix left out because their
table is not in the schema; each is also a warning of the run.
"""
from __future__ import annotations

import json
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .backend import SqlStatement, _parse_files, sql_statements_of
from .backend_sql import sql_uses
from .db_candidate_files import RelationFiles, relation_files
from .db_catalog import Catalog, CatalogError, merge_catalog, normalized_files, read_catalog
from .db_code import code_joins, crud_rows
from .db_ddl import DdlResult, parse_ddl
from .db_landscape import DatabaseAsset, read_databases
from .db_layer import build_layer, frontier_rows, undeclared_of, undeclared_warnings
from .db_model import SchemaModel
from .db_orm import OrmResult, extract_orm
from .db_outputs import (
    CANDIDATES_PATH, CATALOG_DIR, CLASSIFICATION_PATH, CRUD_PATH, DB_DIR, ERD_PATH, FRONTIER_PATH, MAPPING_PATH,
    PROBES_PATH, PROBES_SQL_PATH, REPORT_PATH, SCHEMA_PATH, WORK_DIR, crud_text, frontier_text, json_text,
    mapping_table, mapping_text, schema_document,
)
from .db_plsql import PlsqlResult, parse_plsql
from .db_probes import probe_date
from .db_sources import RepoSources, read_sources
from .graph import merge_layers, write_layer
from .inventory import inventory_rows
from .repos import RepoError, RepoSnapshot
from .scan import (
    ScanEnvironmentError, ScanRefused, _checkout_of, _environment_message, _gate, _open, _settings, _targets,
)
from .spans import repo_source
from .writer import refresh_manifest

__all__ = [
    "CANDIDATES_PATH", "CATALOG_DIR", "CLASSIFICATION_PATH", "CRUD_PATH", "DB_DIR", "DbExtractRun", "ERD_PATH",
    "EXTRACTOR", "EXTRACTOR_VERSION", "FRONTIER_PATH", "MAPPING_PATH", "PROBES_PATH", "PROBES_SQL_PATH", "REPORT_PATH",
    "SCHEMA_PATH", "WORK_DIR", "db_extract",
]

EXTRACTOR = "db"
EXTRACTOR_VERSION = "1.0"
_EXTRACTOR_VERSIONS = {"ddl": EXTRACTOR_VERSION, "catalog": EXTRACTOR_VERSION, "orm": EXTRACTOR_VERSION}
_MANIFEST_PATH = "as-is/manifest.json"
_DEFAULT_DIALECT = "oracle"


@dataclass
class DbExtractRun:
    """What ``db_extract`` did: the paths written (relative to the project root, POSIX) and the warnings."""

    written: list[str]
    warnings: list[str]


@dataclass(frozen=True)
class _CatalogPlan:
    database: str
    catalog: Catalog | None


@dataclass(frozen=True)
class _Code:
    """What the Java code and the ORM mappings of one repo say about the database."""

    java_files: int
    skipped: list[dict]
    statements: list[SqlStatement]
    ignored: int
    orm: OrmResult


# -- the catalog -------------------------------------------------------------------------------------------


def _stored_database(root: Path, warnings: list[str]) -> str:
    """``catalog.database`` of the previous report (``""`` when there is none), read before anything is written."""
    path = root / REPORT_PATH
    if not path.is_file():
        return ""
    try:
        report = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        report = None
    if not isinstance(report, dict):
        warnings.append(f"{REPORT_PATH} cannot be read: a catalog stored by an earlier extraction is not used")
        return ""
    catalog = report.get("catalog")
    name = catalog.get("database") if isinstance(catalog, dict) and catalog.get("imported") is True else ""
    return name if isinstance(name, str) else ""


def _resolve_catalog(
    root: Path, assets: list[DatabaseAsset], catalog: Path | None, database: str | None, warnings: list[str]
) -> _CatalogPlan:
    by_id = {asset.id: asset for asset in assets}
    if catalog is not None:
        if not database:
            raise ScanRefused("--catalog needs --database: the id of the database of the landscape the export is from")
        asset = by_id.get(database)
        if asset is None:
            raise ScanRefused(f"database {database!r} is not a database of the landscape: no catalog is imported for it")
        if asset.access != "granted":
            raise ScanRefused(
                f"database {database}: access is {asset.access or 'not set'}: a catalog is accepted only for a granted database"
            )
        return _CatalogPlan(database, read_catalog(Path(catalog)))
    if database is not None:
        raise ScanRefused("--database goes with --catalog: it names the database an export is imported for")
    stored = _stored_database(root, warnings)
    if not stored:
        if (root / CATALOG_DIR).is_dir():
            warnings.append(
                f"{CATALOG_DIR} holds a catalog that this extraction does not use (no database of the landscape is granted "
                "for it): import it again with --catalog and --database, or delete the folder"
            )
        return _CatalogPlan("", None)
    asset = by_id.get(stored)
    if asset is None or asset.access != "granted":
        warnings.append(
            f"the catalog stored for database {stored} is ignored: the landscape no longer lists that database as granted "
            f"(its files stay in {CATALOG_DIR}; the next runs warn while they do)"
        )
        return _CatalogPlan("", None)
    try:
        return _CatalogPlan(stored, read_catalog(root / CATALOG_DIR))
    except CatalogError as exc:
        raise CatalogError(
            f"the catalog stored for database {stored} cannot be read ({CATALOG_DIR}): {exc}; import it again with --catalog"
        ) from exc


# -- reading ---------------------------------------------------------------------------------------------------


@contextmanager
def _environment(root: Path, cfg: dict[str, str], target):
    try:
        yield
    except RepoError as exc:
        raise ScanEnvironmentError(_environment_message(target, _checkout_of(root, cfg, target), exc)) from exc


def _read_code(
    snapshot: RepoSnapshot, repo: str, rows: list[dict], sources: RepoSources, schema: SchemaModel
) -> _Code:
    files, skipped = _parse_files(snapshot, repo, rows)
    statements = sql_statements_of(files, repo)
    ignored = sum(1 for statement in statements if not any(sql_uses(statement.text)))
    orm = extract_orm(files, sources.xml_files, schema, statements, repo)
    return _Code(len(files), skipped, statements, ignored, orm)


def _model(sources: list[RepoSources], plan: _CatalogPlan) -> tuple[DdlResult, SchemaModel, PlsqlResult]:
    ddl = parse_ddl([file for found in sources for file in found.ddl_files])
    schema = merge_catalog(ddl, plan.catalog, plan.database) if plan.catalog is not None else ddl.schema
    return ddl, schema, parse_plsql(ddl.statements)


# -- the outputs -------------------------------------------------------------------------------------------------


def _report(
    schema: SchemaModel, plsql: PlsqlResult, sources: list[RepoSources], codes: list[_Code], skipped: list[dict],
    mapping: tuple[list[list[str]], int], edges: int, plan: _CatalogPlan, dialect: str, relations: dict, undeclared: dict,
) -> dict:
    rows, left_out = mapping
    tables = list(schema.tables.values())
    ddl_files = sum(len([f for f in found.ddl_files if f.role != "data"]) for found in sources)
    plsql_files = len({(routine.repo, routine.path) for routine in plsql.routines})
    return {
        "engine": EXTRACTOR,
        "engine_version": EXTRACTOR_VERSION,
        "dialect": dialect,
        "files": {
            "ddl": ddl_files, "plsql": plsql_files, "seed": sum(found.seed_files for found in sources),
            "java": sum(code.java_files for code in codes), "orm": sum(code.orm.orm_files for code in codes),
        },
        "skipped": sorted(skipped, key=lambda item: (item["path"], item["reason"])),
        "tables": sum(1 for table in tables if table.kind == "table"),
        "views": sum(1 for table in tables if table.kind == "view"),
        "columns": sum(len(table.columns) for table in tables),
        "routines": len(plsql.routines),
        "declared_fks": sum(len(table.foreign_keys) for table in tables),
        "candidates": relations["candidates"],
        "candidates_skipped": relations["candidates_skipped"],
        "candidates_capped": relations["candidates_capped"],
        "edges": edges,
        "collisions": sorted(schema.collisions, key=lambda item: item["name"]),
        "duplicates": sorted(schema.duplicates, key=lambda i: (i["name"], i["repo"], i["path"], i["line"])),
        "only_in_ddl": list(schema.only_in_ddl),
        "only_in_catalog": list(schema.only_in_catalog),
        "catalog": {"database": plan.database, "imported": plan.catalog is not None},
        "probes": relations["probes"],
        "mapping": {
            "rows": len(rows), "different": sum(1 for row in rows if row[4] == "different"),
            "ambiguous": sum(code.orm.ambiguous for code in codes),
            "unresolved": sum(code.orm.unresolved for code in codes), "skipped": left_out,
        },
        "orm": {
            "jpa_entities": sum(code.orm.jpa_entities for code in codes),
            "hbm_classes": sum(code.orm.hbm_classes for code in codes),
            "unsupported": sorted({name for code in codes for name in code.orm.unsupported}),
        },
        "statements_ignored": sum(code.ignored for code in codes),
        "undeclared": undeclared,
    }


def _write_text(root: Path, rel: str, text: str) -> str:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))  # bytes: no platform adds a CR
    return rel


def _write_all(root: Path, texts: dict[str, str], nodes, edges, frontier: str) -> list[str]:
    written = [_write_text(root, rel, texts[rel]) for rel in sorted(texts)]
    asis = root / "as-is"
    write_layer(asis, "db", nodes, edges)
    written += [f"as-is/graph/layers/db.{kind}.csv" for kind in ("nodes", "edges")]
    written.append(_write_text(root, FRONTIER_PATH, frontier))
    manifest = root / _MANIFEST_PATH
    before = manifest.read_bytes() if manifest.is_file() else None
    try:
        merge_layers(asis)
        refresh_manifest(root, extractor_versions=_EXTRACTOR_VERSIONS)
    except ValueError as exc:
        raise ScanRefused(f"the graph or {_MANIFEST_PATH} cannot be refreshed: {exc}") from exc
    written += ["as-is/graph/nodes.csv", "as-is/graph/edges.csv"]
    return written + ([_MANIFEST_PATH] if manifest.read_bytes() != before else [])


# -- the command ---------------------------------------------------------------------------------------------------


def db_extract(
    project_root: Path | str,
    *,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    catalog: Path | None = None,
    database: str | None = None,
    probes: Path | None = None,
    date: str | None = None,
) -> DbExtractRun:
    """Run the deterministic core of phase 2 on every granted and pinned repo and write its outputs (module docstring).

    Same gate, settings and checkouts as ``scan``. ``probes`` is a CSV file of probe results and needs ``date``
    (``YYYY-MM-DD``, the day the queries ran): see ``db_candidate_files``.

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, no repo can be read, the catalog is for a database
            that is unknown or not granted (the message names it), or the graph or the manifest cannot be refreshed.
        ProbeError (a ``ScanRefused``): ``probes`` without a valid ``date``, a cell, a candidate or a database that the import
            cannot take, or a stored result that cannot be read.
        CatalogError: the export, or the catalog stored by an earlier run, is not valid.
        ScanEnvironmentError: git is missing, or a checkout is missing or does not hold its pin. Nothing is written.
    """
    root = Path(project_root)
    if probes is not None:
        probe_date(date)
    warnings = _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets, _unscanned = _targets(root)
    if not targets:
        raise ScanRefused("no repo of perimeter.repos in the landscape is granted and pinned: nothing to extract")
    assets = read_databases(root)
    plan = _resolve_catalog(root, assets, catalog, database, warnings)
    with ExitStack() as stack:
        opened = [(target, _open(stack, root, cfg, target)) for target in targets]
        inputs: list[tuple[RepoSnapshot, list[dict], RepoSources]] = []
        for target, snapshot in opened:
            with _environment(root, cfg, target):
                rows = inventory_rows(snapshot, target.id, {})
                inputs.append((snapshot, rows, read_sources(snapshot, target.id, rows)))
        sources = [found for _snapshot, _rows, found in inputs]
        ddl, schema, plsql = _model(sources, plan)
        codes: list[_Code] = []
        for (target, _), (snapshot, rows, found) in zip(opened, inputs):
            with _environment(root, cfg, target):
                codes.append(_read_code(snapshot, target.id, rows, found, schema))
    joins = code_joins([statement for code in codes for statement in code.statements], plsql.statements)
    files = relation_files(root, assets, schema, ddl, joins, [item for code in codes for item in code.orm.relations], probes, date)
    warnings += files.warnings
    written, notes = _assemble(root, assets, plan, ddl, schema, plsql, sources, codes, files)
    return DbExtractRun(written, warnings + notes)


def _assemble(
    root: Path, assets: list[DatabaseAsset], plan: _CatalogPlan, ddl: DdlResult, schema: SchemaModel,
    plsql: PlsqlResult, sources: list[RepoSources], codes: list[_Code], files: RelationFiles,
) -> tuple[list[str], list[str]]:
    """Write everything; return the paths written and the warnings of the extraction itself (the undeclared names)."""
    ids = [asset.id for asset in assets]
    single = ids[0] if len(ids) == 1 else ""
    dialect = (assets[0].engine if len(assets) == 1 else "") or _DEFAULT_DIALECT
    crud = crud_rows([statement for code in codes for statement in code.statements], plsql)
    nodes, edges = build_layer(schema, ddl.schema, plsql, crud)
    mapping = mapping_table([row for code in codes for row in code.orm.mappings])
    skipped = [item for found in sources for item in found.skipped]
    skipped += [item for code in codes for item in code.skipped]
    skipped += [{"path": repo_source(repo, path), "reason": why} for code in codes for repo, path, _line, why in code.orm.problems]
    frontier = frontier_rows(assets, ddl.problems, plsql, [item for found in sources for item in found.unread_sql])
    undeclared = undeclared_of(schema, nodes, crud)
    report = _report(
        schema, plsql, sources, codes, skipped, mapping, len(set(edges)), plan, dialect, files.report, undeclared
    )
    texts = {
        SCHEMA_PATH: json_text(schema_document(
            schema, plsql.routines, dialect=dialect, databases=ids, single_database=single, ddl_schema=ddl.schema
        )),
        CRUD_PATH: crud_text(row for row in crud if row.table in schema.tables),
        MAPPING_PATH: mapping_text(mapping[0]),
        REPORT_PATH: json_text(report),
    }
    texts.update(files.texts)
    if plan.catalog is not None:
        texts.update({f"{CATALOG_DIR}/{name}": text for name, text in normalized_files(plan.catalog).items()})
    if files.script:
        texts[PROBES_SQL_PATH] = files.script
    else:
        (root / PROBES_SQL_PATH).unlink(missing_ok=True)  # a script of an earlier run that has nothing left to ask
    return _write_all(root, texts, nodes, edges, frontier_text(frontier)), undeclared_warnings(undeclared)
