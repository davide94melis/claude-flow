"""Phase 3, reflection evidence for the dead-code candidates (plan 02, Task 12; DP17, DP18).

Three things, all read on the repo at its pin:

* ``Class.forName(<expr>)`` in a method body. ``<expr>`` is read in three ways: ``x.getProperty("<k>")`` with ``<k>=<fqn>``
  in a ``.properties`` file of the repo gives a ``CALLS`` edge of confidence 0.5 from the method to the no-argument
  constructor of ``<fqn>`` (to the type node when the type has no such constructor); a string literal that names a
  type of the repo gives the same edge; a literal or a property that names no type of the repo (a JDBC driver) is
  resolved to something outside the repo and gives nothing. Anything else (a variable, a call, a property that no file
  defines) is an UNRESOLVED site: it is counted and its pointer is kept, and it makes the risk ``medium`` for the
  candidates of the repo.
* The mentions of a type by its fully qualified name in a non-Java text file (``properties``, ``xml``, ``yaml``,
  ``shell``, ``crontab``, ``jsp``): a pointer ``@<repo>/<path>#L<n>`` each.
* The resolved ``Class.forName`` sites, by target type.

Limits: ``Class.forName`` in a field initializer or an initializer block is not read; ``ClassLoader.loadClass``,
``Class.forName`` with a ``ClassLoader`` argument and service loaders are not read.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .backend_calls import CodeIndex, LineMap, implicit_constructor_id, method_id
from .graph import Edge, evidence_ref
from .importgraph import _DOTTED_RE, _READABLE, _TEXT_LANGUAGES, _TEXT_ROLES, _text_of
from .java import JavaFile
from .repos import RepoSnapshot

_REFLECTION = "0.5"
_FORNAME = re.compile(r"\bClass\s*\.\s*forName\s*\(")
_PROPERTY = re.compile(r'\s*[\w$.]+\s*\.\s*getProperty\s*\(\s*"((?:[^"\\]|\\.)*)"\s*(?:,[^()]*)?\)\s*\Z')
_LITERAL = re.compile(r'\s*"((?:[^"\\]|\\.)*)"\s*\Z')
_PROPERTY_LINE = re.compile(r"^[ \t]*([^\s=:#!][^=:\s]*)[ \t]*[=:][ \t]*(.*?)[ \t]*$")


@dataclass
class Reflection:
    """``edges``: the 0.5 edges. ``sites``: resolved ``Class.forName`` pointers by type fqn. ``mentions``: pointers of the
    mentions in non-Java files by type fqn. ``unresolved``: pointers of the sites that resolve to nothing."""

    edges: list[Edge] = field(default_factory=list)
    sites: dict[str, list[str]] = field(default_factory=dict)
    mentions: dict[str, list[str]] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)
    resolved_sites: int = 0


def _type_named(token: str, types) -> str | None:
    """The type of ``types`` that ``token`` names: ``a.B``, ``a.B$C`` and ``a.B.member`` all give ``a.B``."""
    name = token.replace("$", ".")
    while name not in types and "." in name:
        name = name.rsplit(".", 1)[0]
    return name if name in types else None


def _exact_type(value: str, types) -> str | None:
    """The type of ``types`` whose fully qualified name ``value`` is, whole (``a.B$C`` is ``a.B.C``), else ``None``."""
    name = value.strip().replace("$", ".")
    return name if name in types else None


def _readable_text(snapshot: RepoSnapshot, rows: list[dict], languages) -> list[tuple[dict, str]]:
    found = []
    for row in sorted(rows, key=lambda item: item["path"]):
        if row["language"] in languages and row["role"] in _TEXT_ROLES and row["content"] in _READABLE:
            text = _text_of(snapshot, row["path"])
            if text is not None:
                found.append((row, text))
    return found


def _properties(texts: list[tuple[dict, str]], types) -> tuple[set[str], dict[str, list[tuple[str, str, int]]]]:
    """``(every key defined, key -> [(type fqn, path, line)])`` of the ``.properties`` files, values that name types of the repo."""
    keys: set[str] = set()
    targets: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    for row, text in texts:
        if row["language"] != "properties":
            continue
        for number, raw in enumerate(text.split("\n"), start=1):
            hit = _PROPERTY_LINE.match(raw)
            if hit is None:
                continue
            keys.add(hit.group(1))
            for value in hit.group(2).split(","):
                fqn = _exact_type(value, types)
                if fqn is not None:
                    targets[hit.group(1)].append((fqn, row["path"], number))
    return keys, targets


def _close_paren(masked: str, open_at: int, end: int) -> int:
    depth = 0
    for at in range(open_at, end):
        if masked[at] == "(":
            depth += 1
        elif masked[at] == ")":
            depth -= 1
            if depth == 0:
                return at
    return -1


def _constructor(index: CodeIndex, fqn: str) -> str:
    """The no-argument constructor of ``fqn`` (explicit or implicit), else the type node."""
    wanted = implicit_constructor_id(fqn)
    explicit = any(m.is_constructor and m.arity == 0 for m in index.methods_of.get(fqn, ()))
    return wanted if explicit or index.has_implicit_constructor(fqn) else f"T:{fqn}"


def find_reflection(
    snapshot: RepoSnapshot, repo: str, rows: list[dict], files: list[JavaFile], index: CodeIndex
) -> Reflection:
    """The reflection evidence of the repo (see the module docstring)."""
    result = Reflection()
    texts = _readable_text(snapshot, rows, _TEXT_LANGUAGES)
    mentions: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for row, text in texts:
        lines = LineMap(text)
        for hit in _DOTTED_RE.finditer(text):
            fqn = _type_named(hit.group(), index.types)
            if fqn is not None:
                mentions[fqn].add((row["path"], lines.line(hit.start())))
    keys, targets = _properties(texts, index.types)
    sites: dict[str, set[str]] = defaultdict(set)
    for file in files:
        lines = LineMap(file.text)
        for method in file.methods:
            if method.body is None:
                continue
            start, end = method.body[0] + 1, method.body[1]
            for hit in _FORNAME.finditer(file.masked, start, end):
                close = _close_paren(file.masked, hit.end() - 1, end)
                argument = file.text[hit.end() : close] if close > 0 else ""
                where = evidence_ref(repo, file.path, lines.line(hit.start()))
                found = _targets(argument, keys, targets, index)
                if found is None:
                    result.unresolved.append(where)
                    continue
                result.resolved_sites += bool(found)
                for fqn in found:
                    result.edges.append(Edge(method_id(method), _constructor(index, fqn), "CALLS", _REFLECTION, where))
                    sites[fqn].add(where)
    result.sites = {fqn: sorted(pointers) for fqn, pointers in sites.items()}
    result.mentions = {
        fqn: [evidence_ref(repo, path, line) for path, line in sorted(found)] for fqn, found in mentions.items()
    }
    result.unresolved.sort()
    return result


def _targets(argument: str, keys: set[str], targets, index: CodeIndex) -> list[str] | None:
    """The types ``Class.forName(<argument>)`` loads (empty: outside the repo), or ``None`` when it cannot be told."""
    literal = _LITERAL.match(argument)
    if literal is not None:
        fqn = _exact_type(literal.group(1), index.types)
        return [fqn] if fqn is not None else []
    prop = _PROPERTY.match(argument)
    if prop is not None and prop.group(1) in keys:
        return sorted({fqn for fqn, _path, _line in targets.get(prop.group(1), ())})
    return None
