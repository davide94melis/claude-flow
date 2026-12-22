"""Phase 3, transaction boundaries and scheduled jobs (plan 02, Task 12; DP15, DP17).

``tx_boundaries``: every method whose body holds ``setAutoCommit(false)``, ``.commit(`` or ``.rollback(`` (read on the
masked text, so a comment or a string makes none). The footprint (``writes``, ``reads``, ``calls``) is that of the TRANSACTION
WINDOW: the SQL and the call sites of the method between the opening (else the start of the method) and the last commit (else the
last rollback, else the end of the method), plus everything a call site of the window reaches with strong edges (>= 0.6), whole:
the connection is handed to the DAOs, so their SQL runs in the transaction. What the method does after its last commit (a
notification, say) is outside. A callee that opens or commits a transaction itself is a NESTED boundary: listed in
``nested_boundaries`` (method ids) and not followed. ``single_transaction`` is true when the transaction is opened in the method,
there is exactly one commit, after the opening, that commit is not in a loop (the commit-every-N idiom) and there is no nested
boundary. A rollback-only helper is not a nested boundary (it opens and commits nothing): it is followed like any callee.

``scheduled_jobs``: a job per live line of a ``crontab`` file (five schedule fields and a command; an environment line
or a comment makes none). The script is the file of the repo that the command names by the two-segment suffix rule of
phase 1 (``importgraph``); it stays ``null`` when no file matches or when two files match equally. ``launches`` are the
types of the repo with a ``public static void main(String[])`` whose fully qualified name appears in the RAW text of the
script (a comment counts: it is a mention) or in the command itself. Edges: ``SCHEDULES`` job -> script file 1.0 and
``CALLS`` script file -> ``main`` 0.9 (a job whose command names the class directly points at the ``main`` itself).
A job id is ``JOB:cron:<base name of the command>``; two lines of one crontab that give the same name take the suffix
``#L<line>`` each. The ``command`` written to ``jobs.json`` is passed through the egress redaction (a ``PGPASSWORD=..`` or a
``--token=..`` becomes a placeholder): the schedule, the id and the analysis of the raw command are untouched.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .backend_calls import CodeIndex, LineMap, method_id
from .egress import ValueNumbering, redact
from .graph import Edge, Node, evidence_ref, file_node_id
from .importgraph import _DOTTED_RE, _READABLE, _suffix_index, _suffix_matches, _text_of
from .java import JavaFile
from .repos import RepoSnapshot
from .spans import repo_source

_BEGIN = re.compile(r"\bsetAutoCommit\s*\(\s*false\s*\)")
_COMMIT = re.compile(r"\.\s*commit\s*\(")
_ROLLBACK = re.compile(r"\.\s*rollback\s*\(")
_CRON_FIELD = r"(?:[0-9*/?,\-]|[A-Za-z]{3})+"
_CRON_LINE = re.compile(rf"^[ \t]*((?:{_CRON_FIELD}[ \t]+){{5}})(\S.*?)[ \t]*$")
_ASSIGNMENT = re.compile(r"^\w+=")
_SCRIPT_STEP = "0.9"
_STRONG = 0.6


@dataclass
class JobsResult:
    """The jobs and entry points of one repo, and the graph nodes and edges they add."""

    jobs: list[dict] = field(default_factory=list)
    entry_points: list[dict] = field(default_factory=list)
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)


# -- transactions -----------------------------------------------------------------------------------

_LOOP_HEAD = re.compile(r"\b(?:for|while)\s*\Z")
_DO_HEAD = re.compile(r"\bdo\s*\Z")
_LOOP_STATEMENT = re.compile(r"\s*(?:for|while)\s*\(")


def _evidence_line(edge: Edge) -> int:
    return int(edge.evidence.rsplit("#L", 1)[1])


def _matching_open(text: str, close_at: int) -> int:
    """Offset of the ``(`` that matches the ``)`` at ``close_at`` (``-1`` when the parentheses do not balance)."""
    depth = 0
    for at in range(close_at, -1, -1):
        if text[at] == ")":
            depth += 1
        elif text[at] == "(":
            depth -= 1
            if depth == 0:
                return at
    return -1


def _opens_loop(masked: str, start: int, brace: int) -> bool:
    """Whether the ``{`` at ``brace`` opens the body of a ``for``, a ``while`` or a ``do``."""
    before = masked[max(start, brace - 2000) : brace].rstrip()
    if before.endswith(")"):
        opening = _matching_open(before, len(before) - 1)
        return opening >= 0 and bool(_LOOP_HEAD.search(before[:opening]))
    return bool(_DO_HEAD.search(before))


def _in_loop(masked: str, start: int, offset: int) -> bool:
    """Whether ``masked[offset]`` sits in the body of a loop that begins after ``start``: a braced body, or the one
    statement of a ``for`` / ``while`` without braces."""
    stack: list[bool] = []
    depth, statement = 0, start
    for at in range(start, offset):
        char = masked[at]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "{":
            stack.append(_opens_loop(masked, start, at))
        elif char == "}" and stack:
            stack.pop()
        if depth <= 0 and char in ";{}":
            statement = at + 1  # a statement starts here (a ``;`` inside a ``for (..)`` header is at depth > 0)
    if any(stack):
        return True
    prefix = masked[statement:offset]
    head = _LOOP_STATEMENT.match(prefix)
    if head is None:
        return False
    open_parens, at = 1, head.end()
    while at < len(prefix) and open_parens:
        open_parens += {"(": 1, ")": -1}.get(prefix[at], 0)
        at += 1
    return open_parens == 0  # the header is closed and the call belongs to the one statement it governs


def _footprint(edges: list[Edge], boundaries: dict[str, dict]):
    """``footprint(method, first, last)``: the tables read, the tables written, the stored routines called and the nested
    boundaries of the transaction a method runs between the lines ``first`` and ``last`` (its own call sites and SQL outside
    that window are not counted). Callees are followed with strong edges (>= 0.6) and counted whole: the connection is handed
    to the DAOs, so their SQL runs inside. A callee that opens or commits a transaction itself is a nested boundary: it is
    listed, not followed. ``edges`` are the edges BEFORE the per-key deduplication, which would drop the evidence lines."""
    strong: dict[str, list[Edge]] = defaultdict(list)
    for edge in edges:
        if float(edge.confidence) >= _STRONG:
            strong[edge.src].append(edge)

    def footprint(method: str, first: int, last: int) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {"reads": set(), "writes": set(), "calls": set(), "nested": set()}
        seen = {method}
        pending = [(method, True)]
        while pending:
            node, root = pending.pop()
            for edge in strong.get(node, ()):
                if root and not first <= _evidence_line(edge) <= last:
                    continue
                if edge.rel in ("READS", "WRITES") and edge.dst.startswith("TBL:"):
                    found[edge.rel.lower()].add(edge.dst[len("TBL:"):])
                elif edge.rel == "CALLS" and edge.dst.startswith("M:") and "#" not in edge.dst:
                    found["calls"].add(edge.dst[len("M:"):])  # a stored routine stub has no arity
                elif edge.rel == "CALLS" and edge.dst.startswith("M:") and edge.dst not in seen:
                    seen.add(edge.dst)
                    own = boundaries.get(edge.dst)
                    if own is not None and (own["begin_line"] is not None or own["commit_lines"]):
                        found["nested"].add(edge.dst)
                    else:
                        pending.append((edge.dst, False))
        return found

    return footprint


def _window(row: dict, line_start: int, line_end: int) -> tuple[int, int]:
    """Lines of the transaction: from the opening (else the method) to the last commit (else the last rollback, else the method)."""
    ends = row["commit_lines"] or row["rollback_lines"]
    return (row["begin_line"] or line_start), (max(ends) if ends else line_end)


def tx_boundaries(repo: str, files: list[JavaFile], edges: list[Edge]) -> list[dict]:
    """The transaction boundaries of ``files``, ordered by method id; ``edges`` are the edges of the repo before deduplication."""
    found: dict[str, dict] = {}
    span: dict[str, tuple[int, int]] = {}
    for file in files:
        lines = LineMap(file.text)
        for method in file.methods:
            key = method_id(method)
            if method.body is None or key in found:
                continue
            start, end = method.body[0] + 1, method.body[1]
            begin, commits, rollbacks = (
                [lines.line(hit.start()) for hit in pattern.finditer(file.masked, start, end)]
                for pattern in (_BEGIN, _COMMIT, _ROLLBACK)
            )
            if not (begin or commits or rollbacks):
                continue
            looped = any(
                _in_loop(file.masked, start, hit.start()) for hit in _COMMIT.finditer(file.masked, start, end)
            )
            found[key] = {
                "method": key, "path": repo_source(repo, file.path),
                "begin_line": begin[0] if begin else None, "commit_lines": commits, "rollback_lines": rollbacks,
                "writes": [], "reads": [], "calls": [], "nested_boundaries": [], "single_transaction": False,
            }
            span[key] = (method.line_start, method.line_end, looped)
    footprint = _footprint(edges, found)
    for key, row in found.items():
        line_start, line_end, looped = span[key]
        used = footprint(key, *_window(row, line_start, line_end))
        row.update(
            writes=sorted(used["writes"]), reads=sorted(used["reads"]), calls=sorted(used["calls"]),
            nested_boundaries=sorted(used["nested"]),
            single_transaction=(
                row["begin_line"] is not None and len(row["commit_lines"]) == 1 and row["commit_lines"][0] >= row["begin_line"]
                and not looped and not used["nested"]
            ),
        )
    return sorted(found.values(), key=lambda row: (row["method"], row["path"]))


# -- jobs -------------------------------------------------------------------------------------------


def _mains(files: list[JavaFile], index: CodeIndex) -> dict[str, str]:
    """``fqn -> method id`` of the ``public static void main(String[])`` of every type of the repo."""
    found: dict[str, str] = {}
    for file in files:
        for method in file.methods:
            if (method.name == "main" and method.arity == 1 and "static" in method.modifiers
                    and method.type_fqn in index.types):
                found.setdefault(method.type_fqn, method_id(method))
    return found


def _launched(text: str, mains: dict[str, str]) -> dict[str, int]:
    """``fqn -> first line`` of the types with a ``main`` whose name appears in ``text`` (``a.B$C`` and ``a.B.member`` too)."""
    lines = LineMap(text)
    found: dict[str, int] = {}
    for hit in _DOTTED_RE.finditer(text):
        name = hit.group().replace("$", ".")
        while name not in mains and "." in name:
            name = name.rsplit(".", 1)[0]
        if name in mains:
            found.setdefault(name, lines.line(hit.start()))
    return found


def _script_of(command: str, suffixes: dict[str, tuple[str, ...]]) -> str | None:
    """The file of the repo that ``command`` names: the first path-like word that matches exactly one file."""
    for word in command.split():
        word = word.strip("\"'")
        if "/" in word:
            matches = _suffix_matches(word, suffixes)
            if len(matches) == 1:
                return matches[0]
    return None


def _command_name(command: str) -> str:
    words = [word for word in command.split() if not _ASSIGNMENT.match(word)]
    return words[0].strip("\"'").rsplit("/", 1)[-1] if words else "job"


def _crontab_jobs(text: str) -> list[tuple[int, str, str]]:
    """``(line, schedule, command)`` of the live lines of a crontab."""
    found = []
    for number, raw in enumerate(text.split("\n"), start=1):
        hit = _CRON_LINE.match(raw)
        if hit is not None:  # a comment never matches: ``#`` is no schedule character
            found.append((number, " ".join(hit.group(1).split()), hit.group(2)))
    return found


def _job_ids(entries: list[tuple[int, str, str]]) -> list[str]:
    names = [_command_name(command) for _line, _schedule, command in entries]
    return [f"JOB:cron:{name}#L{line}" if names.count(name) > 1 else f"JOB:cron:{name}"
            for (line, _s, _c), name in zip(entries, names)]


def scheduled_jobs(
    snapshot: RepoSnapshot, repo: str, rows: list[dict], files: list[JavaFile], index: CodeIndex
) -> JobsResult:
    """Jobs of every ``crontab`` of ``rows``, the entry points (every ``main`` of the repo) and their graph edges."""
    result = JobsResult()
    mains = _mains(files, index)
    suffixes = _suffix_index([row["path"] for row in rows])
    readable = {row["path"] for row in rows if row["content"] in _READABLE}
    launched_by: dict[str, list[str]] = defaultdict(list)
    texts: dict[str, str | None] = {}
    numbering = ValueNumbering()  # one numbering for the whole crontab set: the same secret is the same placeholder
    for row in sorted(rows, key=lambda item: item["path"]):
        if row["language"] != "crontab" or row["path"] not in readable:
            continue
        entries = _crontab_jobs(_text_of(snapshot, row["path"]) or "")
        for (line, schedule, command), job_id in zip(entries, _job_ids(entries)):
            script = _script_of(command, suffixes)
            if script is not None and script not in texts:
                texts[script] = _text_of(snapshot, script) if script in readable else None
            launches = _launched(texts[script], mains) if script and texts[script] else {}
            direct = _launched(command, mains)
            result.jobs.append({
                "id": job_id, "scheduler": "cron", "schedule": schedule,
                "command": redact(command, language="crontab", numbering=numbering).text, "line": line,
                "source": repo_source(repo, row["path"]), "script": repo_source(repo, script) if script else None,
                "launches": sorted({*launches, *direct}),
            })
            result.nodes.append(Node(job_id, "job", job_id.split(":", 2)[2], repo, row["path"], line))
            where = evidence_ref(repo, row["path"], line)
            if script is not None:
                result.nodes.append(Node(file_node_id(repo, script), "file", script.rsplit("/", 1)[-1], repo, script))
                result.edges.append(Edge(job_id, file_node_id(repo, script), "SCHEDULES", "1.0", where))
                result.edges += [
                    Edge(file_node_id(repo, script), mains[fqn], "CALLS", _SCRIPT_STEP, evidence_ref(repo, script, at))
                    for fqn, at in launches.items()
                ]
            result.edges += [Edge(job_id, mains[fqn], "CALLS", _SCRIPT_STEP, where) for fqn in direct]
            for fqn in sorted({*launches, *direct}):
                launched_by[fqn].append(job_id)
    result.jobs.sort(key=lambda job: job["id"])
    result.entry_points = [
        {"type": fqn, "method": mains[fqn], "launched_by": sorted(launched_by.get(fqn, []))}
        for fqn in sorted(mains, key=lambda name: mains[name])
    ]
    return result
