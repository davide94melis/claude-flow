"""The files of one repo that phase 2 reads as text (plan 04a, Task 11; DP04a-3).

``read_sources`` goes through the inventory rows of a repo at its pin and returns, for the repo:

* the SQL files read as text, as :class:`DdlFile` (role as the inventory says: a ``data`` file is a seed, and ``db_ddl``
  only counts its ``INSERT`` statements);
* the XML files read as text, as ``(path, text)`` pairs, for the ORM reader (it picks the hbm files and the mappers);
* the files it could not read as text (``non-utf8``, ``binary``, ``link``, ``submodule``): each is listed in ``skipped``
  with its ``content`` as the reason and, for a SQL file, in ``unread_sql`` (a ``partial-parse`` row of the frontier);
* the number of SQL files whose role is ``data`` (``seed_files``).

The Java files are not read here: ``backend._parse_files`` parses them once for each repo, in the second pass.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .db_ddl import DdlFile
from .repos import RepoSnapshot
from .spans import repo_source

__all__ = ["RepoSources", "read_sources"]


@dataclass
class RepoSources:
    repo: str
    ddl_files: list[DdlFile] = field(default_factory=list)
    xml_files: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    unread_sql: list[tuple[str, str]] = field(default_factory=list)
    seed_files: int = 0


def read_sources(snapshot: RepoSnapshot, repo: str, rows: list[dict]) -> RepoSources:
    """The SQL and XML files of ``rows`` (the inventory rows of ``repo``), read from ``snapshot``.

    Raises:
        RepoError: git fails.
    """
    found = RepoSources(repo)
    for row in rows:
        language, path = row["language"], row["path"]
        if language not in ("sql", "xml"):
            continue
        if language == "sql" and row["role"] == "data":
            found.seed_files += 1
        if row["content"] != "text":
            found.skipped.append({"path": repo_source(repo, path), "reason": row["content"]})
            if language == "sql":
                found.unread_sql.append((repo, path))
            continue
        text = snapshot.read_text(path) or ""
        if language == "sql":
            found.ddl_files.append(DdlFile(repo, path, text, row["role"]))
        else:
            found.xml_files.append((path, text))
    return found
