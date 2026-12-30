"""The export of the catalog that the tests use: a small valid export and the helpers that write it like a DBA.

Tests import it with ``from catalog_data import ...`` (in prepend mode pytest puts this folder on ``sys.path``, as it
does for ``backend_data``). Every name is invented.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from sdlc_asis.db_catalog import CATALOG_FILES, CatalogError, merge_catalog, read_catalog
from sdlc_asis.db_ddl import DdlFile, parse_ddl

EMAIL = "mario.rossi@example.com"
IBAN = "IT60X0542811101000000123456"
CF = "RSSMRA85T10A562S"
SECRET = "password='hunter2abc'"


def export_files() -> dict[str, list[tuple[str, ...]]]:
    """A small export: two tables, keys, a foreign key, indexes (one for the PK, one functional), comments."""
    return {
        "columns.csv": [
            ("OFAPP", "CLIENTI", "ID_CLIENTE", "1", "NUMBER", "22", "10", "0", "N", ""),
            ("OFAPP", "CLIENTI", "RAGIONE_SOCIALE", "2", "VARCHAR2", "30", "", "", "Y", ""),
            ("OFAPP", "CLIENTI", "FIDO", "3", "NUMBER", "22", "10", "2", "Y", "0 "),
            ("OFAPP", "ORDINI", "ID_ORDINE", "1", "NUMBER", "22", "", "", "N", ""),
            ("OFAPP", "ORDINI", "ID_CLIENTE", "2", "NUMBER", "22", "10", "0", "N", ""),
            ("OFAPP", "ORDINI", "TS", "3", "TIMESTAMP(6)", "11", "", "6", "Y", "SYSTIMESTAMP"),
            ("OFAPP", "ORDINI", "NOTE", "4", "CLOB", "4000", "", "", "Y", ""),
        ],
        "constraints.csv": [
            ("OFAPP", "PK_CLIENTI", "P", "CLIENTI", "", "", "ENABLED", ""),
            ("OFAPP", "PK_ORDINI", "P", "ORDINI", "", "", "ENABLED", ""),
            ("OFAPP", "FK_ORDINI_CLIENTI", "R", "ORDINI", "OFAPP", "PK_CLIENTI", "ENABLED", ""),
            ("OFAPP", "UQ_CLIENTI_RS", "U", "CLIENTI", "", "", "ENABLED", ""),
            ("OFAPP", "CK_CLIENTI_FIDO", "C", "CLIENTI", "", "", "ENABLED", "FIDO >= 0"),
            ("OFAPP", "SYS_C001", "C", "CLIENTI", "", "", "ENABLED", '"ID_CLIENTE" IS NOT NULL'),
            ("OFAPP", "SYS_V001", "V", "ORDINI", "", "", "ENABLED", ""),
            ("OFAPP", "SYS_O001", "O", "ORDINI", "", "", "ENABLED", ""),
        ],
        "constraint_columns.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "ID_CLIENTE", "1"),
            ("OFAPP", "PK_ORDINI", "ORDINI", "ID_ORDINE", "1"),
            ("OFAPP", "FK_ORDINI_CLIENTI", "ORDINI", "ID_CLIENTE", "1"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "RAGIONE_SOCIALE", "1"),
            ("OFAPP", "CK_CLIENTI_FIDO", "CLIENTI", "FIDO", ""),
        ],
        "indexes.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "UNIQUE"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "UNIQUE"),
            ("OFAPP", "IX_ORDINI_CLIENTE", "ORDINI", "NONUNIQUE"),
            ("OFAPP", "UX_ORDINI_TS", "ORDINI", "UNIQUE"),
            ("OFAPP", "IX_CLIENTI_UPPER", "CLIENTI", "NONUNIQUE"),
        ],
        "index_columns.csv": [
            ("OFAPP", "PK_CLIENTI", "CLIENTI", "ID_CLIENTE", "1"),
            ("OFAPP", "UQ_CLIENTI_RS", "CLIENTI", "RAGIONE_SOCIALE", "1"),
            ("OFAPP", "IX_ORDINI_CLIENTE", "ORDINI", "ID_CLIENTE", "1"),
            ("OFAPP", "UX_ORDINI_TS", "ORDINI", "TS", "1"),
            ("OFAPP", "IX_CLIENTI_UPPER", "CLIENTI", "SYS_NC00004$", "1"),
        ],
        "table_comments.csv": [("OFAPP", "CLIENTI", "Customer master")],
        "column_comments.csv": [("OFAPP", "CLIENTI", "FIDO", "Credit line, in euro")],
    }


def csv_text(name: str, rows: list[tuple[str, ...]], *, eol: str = "\n", upper: bool = False) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator=eol)
    writer.writerow([h.upper() if upper else h for h in CATALOG_FILES[name]])
    writer.writerows(rows)
    return buffer.getvalue()


def write_export(folder: Path, files: dict, **options) -> Path:
    """Write ``files`` (name -> rows, or raw text, or raw bytes) in ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        if isinstance(content, bytes):
            data = content
        else:
            text = content if isinstance(content, str) else csv_text(name, content, **options)
            data = text.encode("utf-8")
        (folder / name).write_bytes(data)
    return folder


def load(tmp_path: Path, files: dict | None = None, **options):
    return read_catalog(write_export(tmp_path / "export", export_files() if files is None else files, **options))


def with_rows(name: str, rows: list[tuple[str, ...]]) -> dict:
    files = export_files()
    files[name] = rows
    return files


def ddl_of(text: str, *data: str):
    files = [DdlFile("repo", "db/a.sql", text, "code")]
    files += [DdlFile("repo", f"db/seed{i}.sql", seed, "data") for i, seed in enumerate(data)]
    return parse_ddl(files)


EMPTY_DDL = ddl_of("")


def merged(tmp_path: Path, files: dict | None = None, ddl=EMPTY_DDL, database: str = "OFPROD"):
    return merge_catalog(ddl, load(tmp_path, files), database)


def refusal(tmp_path: Path, files: dict, **limits) -> str:
    with pytest.raises(CatalogError) as caught:
        read_catalog(write_export(tmp_path / "bad", files), **limits)
    return str(caught.value)
