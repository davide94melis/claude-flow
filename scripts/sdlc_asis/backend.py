"""Phase 3, deterministic core: ``symbols.jsonl``, the ``backend`` layer of the graph, the extraction report.

``extract_backend`` reads EVERY Java file of a repo at its pin (invariant 7: the skeleton counts recall, so no
file is dropped for being big, old or odd) and returns the symbols, the graph nodes and edges and the report;
``write_backend`` writes them under ``as-is/be/`` and ``as-is/graph/``; ``backend_extract`` is the command.

Graph edges (DP15, DP17): ``CONTAINS`` file -> type -> method (1.0); ``IMPLEMENTS`` type -> supertype for every
``extends`` / ``implements`` between types of the repo, interfaces included (R44, R50; 1.0); ``CALLS`` by the tiers of ``backend_calls``;
``READS`` / ``WRITES`` method -> table from the SQL literals of the body and from the string constants of the
type that the body names (0.9); ``CALLS`` method -> stored routine ``M:<PKG>.<ROUTINE>`` for ``{call ..}`` and
``BEGIN ? := ..`` (0.9, a stub node with no path); ``EXPOSES`` method -> endpoint from ``@WebServlet`` (the ``do*``
methods), ``@RequestMapping`` / ``@GetMapping`` .. and JAX-RS ``@Path`` (1.0). Code in field initializers and
initializer blocks belongs to no method: its ``CALLS`` / ``READS`` / ``WRITES`` start from the type node ``T:<fqn>`` (R49;
the initializer of a string constant is not SQL read there, a method that names the constant reads it). A class with no
constructor gets an implicit ``<init>/0`` symbol, so that ``new T()`` has a node to point to.

Report: a file that is not text is listed in ``skipped`` with its ``content`` (``non-utf8``, ``binary``, ``link``,
``submodule``) and is not read; a file that parsed only in part (``complete`` is false) stays in the extraction
-- its symbols are kept -- and is listed in ``skipped`` with reason ``partial``. Paths in the report are
``@<repo>/<path>``.
"""
from __future__ import annotations

import csv
import io
import json
import re
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from .backend_calls import CodeIndex, LineMap, implicit_constructor_id, method_id, resolve_calls, resolve_region
from .backend_dead import CSV_COLUMNS, code_imports, dead_code
from .backend_jobs import scheduled_jobs, tx_boundaries
from .backend_reflection import find_reflection
from .backend_sql import sql_uses, string_groups
from .db_mask import iter_spans, mask_sql
from .graph import CONFIDENCES, Edge, Node, evidence_ref, file_node_id, merge_layers, write_layer
from .java import JavaFile, JavaMethod, JavaType, parse_java
from .repos import RepoError, RepoSnapshot
from .scan import (
    ScanEnvironmentError, ScanRefused, _checkout_of, _environment_message, _gate, _open, _settings, _targets,
)
from .inventory import inventory_rows
from .spans import repo_source
from .writer import refresh_manifest

EXTRACTOR = "regex"
EXTRACTOR_VERSION = "1.0"
SYMBOLS_PATH = "as-is/be/symbols.jsonl"
REPORT_PATH = "as-is/be/extraction-report.json"
TX_PATH = "as-is/be/tx-boundaries.json"
JOBS_PATH = "as-is/be/jobs.json"
DEAD_PATH = "as-is/be/dead-code-candidates.csv"
MANIFEST_PATH = "as-is/manifest.json"

_FIDELITY = {
    "java": "symbols+calls", "sql": "phase 2", "jsp": "phase 4", "javascript": "phase 4", "typescript": "phase 4",
    "shell": "scheduling only", "crontab": "scheduling only",
}
_DEFAULT_FIDELITY = "inventory only"
_DIRECT, _TABLE_READ_WRITE, _REFLECTION = "1.0", "0.9", "0.5"
_NAME = r"[A-Za-z_$][\w$]*"
_IDENTIFIER = re.compile(_NAME)
_TYPE_HEADER = re.compile(rf"(?<![\w$.])(?:class|interface|enum|record|@\s*interface)\s+{_NAME}")
_CHAIN_BACK = re.compile(rf"((?:{_NAME}\s*\.\s*)*{_NAME})\Z")
_REQUEST_METHOD = re.compile(r"RequestMethod\s*\.\s*(\w+)")
_MAPPING_VERBS = {
    "GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "DeleteMapping": "DELETE", "PatchMapping": "PATCH",
}
_JAXRS_VERBS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
_SERVLET_METHODS = {
    "doGet": "GET", "doPost": "POST", "doPut": "PUT", "doDelete": "DELETE", "doHead": "HEAD",
    "doOptions": "OPTIONS", "doTrace": "TRACE", "service": "ANY",
}


@dataclass
class BackendResult:
    """What ``extract_backend`` found in one repo: ``tx`` the transaction boundaries, ``jobs`` the jobs and entry points
    (``{"jobs": [...], "entry_points": [...]}``), ``dead`` the dead-code candidate rows (``backend_dead.CSV_COLUMNS``)."""

    symbols: list[dict]
    nodes: list[Node]
    edges: list[Edge]
    report: dict
    tx: list[dict] = field(default_factory=list)
    jobs: dict = field(default_factory=dict)
    dead: list[dict] = field(default_factory=list)


@dataclass
class ExtractRun:
    """What ``backend_extract`` did: the paths written (relative to the project root) and the warnings."""

    written: list[str]
    warnings: list[str]


# -- symbols ----------------------------------------------------------------------------------------


def _type_signature(jtype: JavaType) -> str:
    text = f"{jtype.kind} {jtype.name}"
    if jtype.extends:
        text += f" extends {jtype.extends}"
    if jtype.implements:
        text += f" implements {', '.join(jtype.implements)}"
    return text


def _method_signature(method: JavaMethod) -> str:
    params = ", ".join(f"{type_} {name}".strip() for type_, name in method.params)
    head = f"{method.return_type} " if method.return_type else ""
    return f"{head}{method.name}({params})"


def _span(file: JavaFile, name: str, kind: str, id_: str, start: int, end: int, signature: str, modifiers, repo: str):
    return {
        "id": id_, "kind": kind, "name": name, "repo": repo, "path": file.path, "line_start": start,
        "line_end": end, "signature": signature, "modifiers": list(modifiers),
    }


def _symbols_and_nodes(
    repo: str, files: list[JavaFile], index: CodeIndex
) -> tuple[list[dict], list[Node], list[Edge]]:
    symbols: dict[str, dict] = {}
    nodes: dict[str, Node] = {}
    edges: list[Edge] = []

    def declare(id_: str, node_kind: str, name: str, file: JavaFile, start: int, end: int, row: dict) -> bool:
        if id_ in symbols:
            return False  # a duplicate fully qualified name, or an overload of the same arity: the first one stays
        symbols[id_] = row
        nodes[id_] = Node(id_, node_kind, name, repo, file.path, start, end - start + 1)
        return True

    for file in files:
        if file.types:
            nodes[file_node_id(repo, file.path)] = Node(
                file_node_id(repo, file.path), "file", file.path.rsplit("/", 1)[-1], repo, file.path
            )
        for jtype in file.types:
            type_id = f"T:{jtype.fqn}"
            row = _span(file, jtype.name, "type", type_id, jtype.line_start, jtype.line_end,
                        _type_signature(jtype), jtype.modifiers, repo)
            if declare(type_id, "type", jtype.name, file, jtype.line_start, jtype.line_end, row):
                edges.append(Edge(file_node_id(repo, file.path), type_id, "CONTAINS", _DIRECT,
                                  evidence_ref(repo, file.path, jtype.line_start)))
            if jtype.fqn in index.types and index.file_of[jtype.fqn] is file and index.has_implicit_constructor(jtype.fqn):
                ctor_id = implicit_constructor_id(jtype.fqn)
                row = _span(file, "<init>", "method", ctor_id, jtype.line_start, jtype.line_start,
                            f"{jtype.name}()", ("implicit",), repo)
                if declare(ctor_id, "method", "<init>", file, jtype.line_start, jtype.line_start, row):
                    edges.append(Edge(type_id, ctor_id, "CONTAINS", _DIRECT,
                                      evidence_ref(repo, file.path, jtype.line_start)))
        for method in file.methods:
            id_ = method_id(method)
            row = _span(file, method.name, "method", id_, method.line_start, method.line_end,
                        _method_signature(method), method.modifiers, repo)
            if declare(id_, "method", method.name, file, method.line_start, method.line_end, row):
                edges.append(Edge(f"T:{method.type_fqn}", id_, "CONTAINS", _DIRECT,
                                  evidence_ref(repo, file.path, method.line_start)))
    return sorted(symbols.values(), key=lambda row: row["id"]), list(nodes.values()), edges


# -- endpoints -----------------------------------------------------------------------------------


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1]


def _join_path(base: str | None, sub: str | None) -> str:
    """The class-level path and the method-level one, as written, with exactly one slash between them."""
    if base is None or sub is None:
        return sub if base is None and sub is not None else (base if base is not None else "/")
    return base.rstrip("/") + "/" + sub.lstrip("/")


def _endpoints(jtype: JavaType, method: JavaMethod, header: str) -> list[tuple[str, str]]:
    """``(verb, path)`` of the endpoints ``method`` exposes; ``header`` is the text of its annotations and signature."""
    base = next((lit for name, lit in jtype.annotations if _short(name) in ("RequestMapping", "Path")), None)
    names = {_short(name) for name, _lit in method.annotations}
    found: list[tuple[str, str]] = []
    for name, literal in method.annotations:
        name = _short(name)
        if name in _MAPPING_VERBS:
            found.append((_MAPPING_VERBS[name], _join_path(base, literal)))
        elif name == "RequestMapping":
            verb = _REQUEST_METHOD.search(header)
            found.append((verb.group(1).upper() if verb else "ANY", _join_path(base, literal)))
    sub = next((lit for name, lit in method.annotations if _short(name) == "Path"), None)
    found += [(verb, _join_path(base, sub)) for verb in _JAXRS_VERBS if verb in names]
    servlet = next((lit for name, lit in jtype.annotations if _short(name) == "WebServlet"), None)
    if servlet is not None and method.name in _SERVLET_METHODS:
        found.append((_SERVLET_METHODS[method.name], servlet))
    return found


def _exposures(repo: str, file: JavaFile, lines: LineMap, index: CodeIndex) -> tuple[list[Node], list[Edge]]:
    nodes: list[Node] = []
    edges: list[Edge] = []
    for method in file.methods:
        jtype = index.types.get(method.type_fqn)
        if jtype is None or (not method.annotations and not jtype.annotations):
            continue
        end = method.body[0] if method.body else lines.offset(method.line_end + 1)
        header = file.text[lines.offset(method.line_start) : end]
        for verb, path in _endpoints(jtype, method, header):
            ep = f"EP:{verb} {path}"
            nodes.append(Node(ep, "endpoint", f"{verb} {path}", repo, file.path, method.line_start))
            edges.append(Edge(method_id(method), ep, "EXPOSES", _DIRECT, evidence_ref(repo, file.path, method.line_start)))
    return nodes, edges


# -- SQL ------------------------------------------------------------------------------------------


def _constants(files: list[JavaFile]) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for file in files:
        for item in file.fields:
            if item.string_value is not None:
                found.setdefault(item.type_fqn, {})[item.name] = item.string_value
    return found


def _named_constants(index: CodeIndex, constants, file: JavaFile, method: JavaMethod, start: int, end: int, lines: LineMap):
    """``(line, value)`` of each string constant the body names: ``NAME`` of its type or ``Type.NAME``."""
    names = {name for values in constants.values() for name in values}
    masked = file.masked
    for found in _IDENTIFIER.finditer(masked, start, end):
        if found.group() not in names:
            continue
        before = masked[max(start, found.start() - 200) : found.start()].rstrip()
        holders: list[str | None]
        if before.endswith("."):
            chain = _CHAIN_BACK.search(before[:-1].rstrip())
            holders = [index.resolve_type(re.sub(r"\s+", "", chain.group(1)), file, method.type_fqn)] if chain else []
        else:
            holders, cursor = [], method.type_fqn
            while cursor is not None:
                holders += [cursor, *index.supertypes(cursor)]
                cursor = index.parent_of(cursor)
        for holder in holders:
            value = constants.get(holder, {}).get(found.group()) if holder else None
            if value is not None:
                yield lines.line(found.start()), value
                break


def _sql_edges(repo: str, file: JavaFile, src: str, sources: list[tuple[int, str]]) -> tuple[list[Node], list[Edge]]:
    """READS / WRITES / stored-routine CALLS of the statements ``sources`` (``(line, text)``), from the node ``src``."""
    nodes: list[Node] = []
    edges: list[Edge] = []
    for line, statement in sources:
        reads, writes, routines = sql_uses(statement)
        evidence = evidence_ref(repo, file.path, line)
        for rel, tables in (("READS", reads), ("WRITES", writes)):
            for table in tables:
                nodes.append(Node(f"TBL:{table}", "table", table))
                edges.append(Edge(src, f"TBL:{table}", rel, _TABLE_READ_WRITE, evidence))
        for routine in routines:
            nodes.append(Node(f"M:{routine}", "method", routine))
            edges.append(Edge(src, f"M:{routine}", "CALLS", _TABLE_READ_WRITE, evidence))
    return nodes, edges


def _method_sources(index: CodeIndex, constants, file: JavaFile, method: JavaMethod, lines: LineMap):
    start, end = method.body[0] + 1, method.body[1]
    sources = [(lines.line(offset), value) for offset, value in string_groups(file.text, file.masked, start, end)]
    return sources + list(_named_constants(index, constants, file, method, start, end, lines))


# -- initializers (R49) ---------------------------------------------------------------------------

_NOT_NEWLINE = re.compile(r"[^\n]")
_CONSTANT_TARGET = re.compile(r"([\w$]+)\s*=\s*\Z")


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with ``spans`` replaced by blanks (line breaks kept), so that every offset stays valid."""
    parts: list[str] = []
    position = 0
    for begin, finish in sorted(spans):
        begin = max(begin, position)
        if finish > begin:
            parts += [text[position:begin], _NOT_NEWLINE.sub(" ", text[begin:finish])]
            position = finish
    return "".join(parts) + text[position:]


def _initializer_region(file: JavaFile, jtype: JavaType, index: CodeIndex, lines: LineMap):
    """``(masked, text, start, end)`` of the class-level code of ``jtype``: field initializers and initializer
    blocks. The methods (annotations and signatures included) and the nested types are blanked. ``None`` for an
    enum or an annotation (the constants of an enum are not initializer code) or a type whose braces are not found."""
    if jtype.kind in ("enum", "annotation"):
        return None
    header = _TYPE_HEADER.search(file.masked, lines.offset(jtype.line_start))
    if header is None:
        return None
    start = file.masked.find("{", header.end()) + 1
    end = file.masked.rfind("}", 0, lines.offset(jtype.line_end + 1))
    if start <= 0 or end < start:
        return None
    spans = [(lines.offset(m.line_start), lines.offset(m.line_end + 1)) for m in file.methods if m.type_fqn == jtype.fqn]
    spans += [
        (lines.offset(t.line_start), lines.offset(t.line_end + 1))
        for t in file.types if index.parent_of(t.fqn) == jtype.fqn
    ]
    return _blank(file.masked, spans), _blank(file.text, spans), start, end


def _initializer_sources(constants, owner: str, masked: str, text: str, start: int, end: int, lines: LineMap):
    """SQL statements of an initializer region; the initializer of a string constant is not one (a constant is read
    where a method names it)."""
    for offset, value in string_groups(text, masked, start, end):
        target = _CONSTANT_TARGET.search(masked, max(start, offset - 200), offset)
        if target is None or target.group(1) not in constants.get(owner, {}):
            yield lines.line(offset), value


# -- SQL statements for phase 2 ---------------------------------------------------------------------


@dataclass(frozen=True)
class SqlStatement:
    """One group of string literals of a method or of the class-level code, as phase 3 reads it for ``READS`` /
    ``WRITES``. ``src`` is the node it starts from (``M:<fqn>#<name>/<arity>`` or, for an initializer, ``T:<fqn>``),
    ``line`` the line of its first literal (of the statement that names the constant, for a constant). ``text`` has its
    SQL string literals and comments blanked (``db_mask.mask_sql``) and is no part of ``repr``.

    The text is for reading in memory only and is never written (to a file, a catalog or a report): the masking leaves a
    double-quoted literal (``WHERE NOME = "Mario Rossi"``) and any text that is no SQL (a log line, a path) as it is."""

    src: str
    repo: str
    path: str
    line: int
    text: str = field(repr=False)


_WORD_CHARACTER = re.compile(r"[\w$#]")
_LITERAL_PREFIX = re.compile(r"(?<![\w$#])(?:DATE|TIME|TIMESTAMP|INTERVAL|[NEXB])\Z", re.IGNORECASE)
_PREFIX_WINDOW = 10  # the longest prefix (TIMESTAMP) and the character before it


def _ends_in_literal(text: str, inside: bool) -> bool:
    """Whether ``text`` ends inside a SQL string literal, when it starts inside one (``inside``) or outside. An apostrophe
    that follows a letter or a digit (``l'ordine``, ``can't``) opens no literal: a SQL literal is not glued to a word. The
    exceptions are the words that type a literal, alone and in either case: ``N``, ``E``, ``X``, ``B``, ``DATE``, ``TIME``,
    ``TIMESTAMP``, ``INTERVAL`` (``U&'..'`` has an ``&`` before the quote); ``perche'`` or ``mydate'`` are not those words."""
    if "'" not in text:
        return inside
    probe = "'" + text if inside else text
    last = None
    for last in iter_spans(probe, 0, len(probe)):
        pass
    if last is None or last[1] != len(probe):
        return False
    start, _, kind = last
    if kind == "q":
        return not probe.endswith("'")
    if kind != "string" or probe.count("'", start) % 2 == 0:
        return False
    word = probe[max(0, start - _PREFIX_WINDOW) : start]
    glued = _WORD_CHARACTER.match(word[-1:]) is not None and _LITERAL_PREFIX.search(word) is None
    return not glued


def _mask_whatever_the_parity(text: str) -> str:
    """``text`` where a character stays only if ``mask_sql`` keeps it whether the text starts outside a SQL literal or
    inside one (``mask_sql(text)`` and ``mask_sql("'" + text)[1:]``): for a group that the Java code cut inside a literal,
    nothing of the value is left, whatever the cut."""
    outside, inside = mask_sql(text), mask_sql("'" + text)[1:]
    return "".join(char if char == a == b else " " for char, a, b in zip(text, outside, inside))


def sql_statements_of(files: list[JavaFile], repo_id: str) -> list[SqlStatement]:
    """EVERY group of literals of the methods and initializers of ``files`` (the parsed Java files of ``repo_id``),
    sorted by ``(path, line, src, text)``: the statements ``extract_backend`` turns into ``READS`` / ``WRITES`` /
    stored-routine ``CALLS`` and those that name no table (the caller counts what ``sql_uses`` finds in them).

    Same sources as ``extract_backend``: the literals of a method body and the string constants it names, the
    class-level code of a type (not the initializer of a string constant: a method that names the constant reads it).
    A literal of the customer in the SQL (``WHERE NAME = 'x'``) is blanked, so that no SQL literal of the customer is in
    the text; a ``--`` comment of a statement written in Java is not told from the SQL that follows it (a Java string has
    no line break) and blanks the rest of it. When the Java code cuts a group inside a SQL literal (``"WHERE N = '" +
    esc(n) + "Mario' AND .."``) the next group starts inside it, and the parity of its quotes is not the one ``mask_sql``
    assumes: the groups of one source that follow a literal left open (until a group closes it) are masked with both
    parities and keep only what both keep, which is nothing. The text is for reading in memory only: ``SqlStatement``.
    """
    index = CodeIndex(files)
    constants = _constants(files)
    found: list[SqlStatement] = []

    def take(src: str, file: JavaFile, sources) -> None:
        inside = False  # the group before left a SQL literal open: this one may start inside it
        for line, text in sources:
            masked = _mask_whatever_the_parity(text) if inside else mask_sql(text)
            found.append(SqlStatement(src, repo_id, file.path, line, masked))
            inside = _ends_in_literal(text, inside)

    for file in files:
        lines = LineMap(file.text)
        for jtype in file.types:
            region = _initializer_region(file, jtype, index, lines) if jtype.fqn in index.types else None
            if region is not None and index.file_of[jtype.fqn] is file:
                masked, text, start, end = region
                take(f"T:{jtype.fqn}", file, _initializer_sources(constants, jtype.fqn, masked, text, start, end, lines))
        for method in file.methods:
            if method.body is not None:
                take(method_id(method), file, _method_sources(index, constants, file, method, lines))
    return sorted(found, key=lambda item: (item.path, item.line, item.src, item.text))


# -- extraction -----------------------------------------------------------------------------------


def _parse_files(snapshot: RepoSnapshot, repo: str, rows: list[dict]) -> tuple[list[JavaFile], list[dict]]:
    files: list[JavaFile] = []
    skipped: list[dict] = []
    for row in sorted(rows, key=lambda item: item["path"]):
        if row["language"] != "java":
            continue
        if row["content"] != "text":
            skipped.append({"path": repo_source(repo, row["path"]), "reason": row["content"]})
            continue
        parsed = parse_java(row["path"], snapshot.read_text(row["path"]) or "")
        files.append(parsed)
        if not parsed.complete:
            skipped.append({"path": repo_source(repo, row["path"]), "reason": "partial"})
    return files, skipped


def _languages(rows: list[dict]) -> dict[str, dict]:
    counts: dict[str, int] = {}
    for row in rows:
        language = row["language"]
        if language is not None and (row["role"] == "code" or language == "crontab"):
            counts[language] = counts.get(language, 0) + 1
    return {
        language: {"files": counts[language], "fidelity": _FIDELITY.get(language, _DEFAULT_FIDELITY)}
        for language in sorted(counts)
    }


def _strength(edge: Edge) -> tuple[int, int]:
    """Order of preference between two edges of the same key: stronger confidence, then the earlier line."""
    return CONFIDENCES.index(edge.confidence), int(edge.evidence.rsplit("#L", 1)[1])


def _dedupe(edges: list[Edge]) -> list[Edge]:
    """One edge per ``(src, dst, rel)``: the strongest confidence, then the smallest evidence."""
    best: dict[tuple[str, str, str], Edge] = {}
    for edge in edges:
        key = (edge.src, edge.dst, edge.rel)
        current = best.get(key)
        if current is None or _strength(edge) < _strength(current):
            best[key] = edge
    return [best[key] for key in sorted(best)]


def extract_backend(snapshot: RepoSnapshot, repo_id: str, rows: list[dict]) -> BackendResult:
    """Symbols, backend graph layer and report of every Java file of ``rows`` (the inventory rows of ``repo_id``)."""
    files, skipped = _parse_files(snapshot, repo_id, rows)
    index = CodeIndex(files)
    symbols, nodes, edges = _symbols_and_nodes(repo_id, files, index)
    constants = _constants(files)
    by_confidence = {confidence: 0 for confidence in CONFIDENCES}
    unresolved = 0

    def take(sites, file: JavaFile) -> None:
        nonlocal unresolved
        for site in sites:
            if site.confidence is None:
                unresolved += 1
                continue
            by_confidence[site.confidence] += 1
            edges.extend(
                Edge(site.src, dst, "CALLS", site.confidence, evidence_ref(repo_id, file.path, site.line))
                for dst in site.dsts
            )

    def take_sql(src: str, file: JavaFile, sources) -> None:
        sql_nodes, sql_edges = _sql_edges(repo_id, file, src, list(sources))
        by_confidence[_TABLE_READ_WRITE] += sum(1 for edge in sql_edges if edge.rel == "CALLS")
        nodes.extend(sql_nodes)
        edges.extend(sql_edges)

    for file in files:
        lines = LineMap(file.text)
        new_nodes, new_edges = _exposures(repo_id, file, lines, index)
        nodes += new_nodes
        edges += new_edges
        for jtype in file.types:  # IMPLEMENTS (R50): every extends/implements between types of the repo
            edges += [
                Edge(f"T:{jtype.fqn}", f"T:{parent}", "IMPLEMENTS", _DIRECT, evidence_ref(repo_id, file.path, jtype.line_start))
                for parent in index.supertypes(jtype.fqn) if parent != jtype.fqn and index.file_of[jtype.fqn] is file
            ]
            region = _initializer_region(file, jtype, index, lines) if jtype.fqn in index.types else None
            if region is not None and index.file_of[jtype.fqn] is file:
                masked, text, start, end = region
                src = f"T:{jtype.fqn}"
                take(resolve_region(index, file, masked, jtype.fqn, src, (), start, end, lines), file)
                take_sql(src, file, _initializer_sources(constants, jtype.fqn, masked, text, start, end, lines))
        for method in file.methods:
            if method.body is None:
                continue
            take(resolve_calls(index, file, method, lines), file)
            take_sql(method_id(method), file, _method_sources(index, constants, file, method, lines))
    reflection = find_reflection(snapshot, repo_id, rows, files, index)  # Class.forName edges, 0.5 (DP17)
    edges += reflection.edges
    by_confidence[_REFLECTION] += reflection.resolved_sites
    unresolved += len(reflection.unresolved)
    jobs = scheduled_jobs(snapshot, repo_id, rows, files, index)
    nodes += jobs.nodes
    edges += jobs.edges
    final = _dedupe(edges)
    report = {
        "engine": EXTRACTOR,
        "engine_version": EXTRACTOR_VERSION,
        "languages": _languages(rows),
        "skipped": sorted(skipped, key=lambda item: item["path"]),
        "calls": {
            "total": sum(by_confidence.values()) + unresolved,
            "by_confidence": by_confidence,
            "unresolved": unresolved,
        },
    }
    entry_methods = [entry["method"] for entry in jobs.entry_points]
    dead = dead_code(repo_id, index, final, entry_methods, code_imports(snapshot, repo_id, rows, files, index), reflection)
    return BackendResult(
        symbols, _unique_nodes(nodes), final, report, tx_boundaries(repo_id, files, edges),
        {"jobs": jobs.jobs, "entry_points": jobs.entry_points}, dead,
    )


def _unique_nodes(nodes: list[Node]) -> list[Node]:
    """One node per id, the first one seen: the nodes with a path (the declared ones) come before the stubs."""
    by_id: dict[str, Node] = {}
    for node in sorted(nodes, key=lambda item: (item.id, item.path == "")):
        by_id.setdefault(node.id, node)
    return [by_id[key] for key in sorted(by_id)]


# -- writing --------------------------------------------------------------------------------------


def _merged_report(results: list[BackendResult]) -> dict:
    languages: dict[str, dict] = {}
    for result in results:
        for language, entry in result.report["languages"].items():
            current = languages.setdefault(language, {"files": 0, "fidelity": entry["fidelity"]})
            current["files"] += entry["files"]
    by_confidence = {confidence: 0 for confidence in CONFIDENCES}
    for result in results:
        for confidence, count in result.report["calls"]["by_confidence"].items():
            by_confidence[confidence] += count
    unresolved = sum(result.report["calls"]["unresolved"] for result in results)
    return {
        "engine": EXTRACTOR,
        "engine_version": EXTRACTOR_VERSION,
        "languages": {language: languages[language] for language in sorted(languages)},
        "skipped": sorted((item for result in results for item in result.report["skipped"]), key=lambda x: x["path"]),
        "calls": {"total": sum(by_confidence.values()) + unresolved, "by_confidence": by_confidence, "unresolved": unresolved},
    }


def _scheduling_outputs(results: list[BackendResult]) -> list[tuple[str, str]]:
    """``(path, text)`` of ``tx-boundaries.json``, ``jobs.json`` and ``dead-code-candidates.csv`` for every repo."""
    tx = sorted((row for result in results for row in result.tx), key=lambda row: (row["method"], row["path"]))
    jobs = {
        "jobs": sorted((job for result in results for job in result.jobs.get("jobs", ())), key=lambda job: job["id"]),
        "entry_points": sorted(
            (item for result in results for item in result.jobs.get("entry_points", ())),
            key=lambda item: (item["method"], item["type"]),
        ),
    }
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for row in sorted((row for result in results for row in result.dead), key=lambda row: (row["symbol"], row["path"])):
        writer.writerow([row[column] for column in CSV_COLUMNS])
    return [
        (TX_PATH, json.dumps(tx, ensure_ascii=False, indent=2) + "\n"),
        (JOBS_PATH, json.dumps(jobs, ensure_ascii=False, indent=2) + "\n"),
        (DEAD_PATH, buffer.getvalue()),
    ]


def write_backend(project_root: Path, results: list[BackendResult]) -> list[str]:
    """Write ``be/symbols.jsonl``, the ``backend`` layer, the merged graph, ``be/extraction-report.json``,
    ``be/tx-boundaries.json``, ``be/jobs.json`` and ``be/dead-code-candidates.csv``.

    Returns the paths written (relative to ``project_root``, POSIX). The manifest gets ``regex`` 1.0 as an
    extractor version.

    Raises:
        ValueError: the manifest cannot be refreshed.
    """
    root = Path(project_root)
    asis = root / "as-is"
    symbols = sorted((row for result in results for row in result.symbols), key=lambda row: (row["id"], row["repo"]))
    (asis / "be").mkdir(parents=True, exist_ok=True)
    (root / SYMBOLS_PATH).write_bytes("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in symbols).encode("utf-8"))
    write_layer(
        asis, "backend", [node for result in results for node in result.nodes],
        [edge for result in results for edge in result.edges],
    )
    merge_layers(asis)
    report = json.dumps(_merged_report(results), ensure_ascii=False, indent=2) + "\n"
    (root / REPORT_PATH).write_bytes(report.encode("utf-8"))
    for path, text in _scheduling_outputs(results):
        (root / path).write_bytes(text.encode("utf-8"))
    manifest = root / MANIFEST_PATH
    before = manifest.read_bytes() if manifest.is_file() else None
    refresh_manifest(root, extractor_versions={EXTRACTOR: EXTRACTOR_VERSION})
    written = [
        SYMBOLS_PATH, "as-is/graph/layers/backend.nodes.csv", "as-is/graph/layers/backend.edges.csv",
        "as-is/graph/nodes.csv", "as-is/graph/edges.csv", REPORT_PATH, TX_PATH, JOBS_PATH, DEAD_PATH,
    ]
    return written + ([MANIFEST_PATH] if manifest.read_bytes() != before else [])


def backend_extract(
    project_root: Path | str, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None
) -> ExtractRun:
    """Run the deterministic core of phase 3 on every granted and pinned repo of the project and write its outputs.

    Same gate, settings and checkouts as ``scan`` (only ``access: granted`` repos with a ``commit_pin``, read from
    git objects at the pin).

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, no repo can be read, or the manifest cannot
            be refreshed.
        ScanEnvironmentError: git is missing, or a checkout is missing or does not hold its pin. Nothing is written.
    """
    root = Path(project_root)
    warnings = _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    targets, _unscanned = _targets(root)
    if not targets:
        raise ScanRefused("no repo of perimeter.repos in the landscape is granted and pinned: nothing to extract")
    results: list[BackendResult] = []
    with ExitStack() as stack:
        snapshots = [(target, _open(stack, root, cfg, target)) for target in targets]
        for target, snapshot in snapshots:
            try:
                results.append(extract_backend(snapshot, target.id, inventory_rows(snapshot, target.id, {})))
            except RepoError as exc:
                raise ScanEnvironmentError(_environment_message(target, _checkout_of(root, cfg, target), exc)) from exc
    try:
        return ExtractRun(write_backend(root, results), warnings)
    except ValueError as exc:
        raise ScanRefused(f"{MANIFEST_PATH} cannot be refreshed: {exc}") from exc
