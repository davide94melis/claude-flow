"""Phase 3, dead-code candidates with the evidence columns (plan 02, Task 12; DP18 as amended by R52). The decision stays human.

Two reachabilities from the entry points (the ``main`` methods, the exposed methods ``EXPOSES``, the JSP files; a JSP reaches
the types of the files it imports with strength, and every method of such a type is an entry):

* NARROW (strong edges, confidence >= 0.6): ``CALLS`` (``new T()`` is a call to ``T#<init>``, 1.0), the code of the initializers
  of a type (edges that start at ``T:<fqn>``, R49, run when the type is reached), ``IMPLEMENTS`` from a type to its supertypes,
  ``CONTAINS`` (a method reached reaches its type; a type reached reaches its file, and a file reached reaches all its types,
  nested ones included) and the ``IMPORTS`` >= 0.6 that leave a Java file (the types of the files that file imports). The
  enclosing type of a reached type is reached.
* BROAD (every edge: also the 0.5 reflection edges and the 0.2 ambiguous calls, and DISPATCH): when a type is reached through one of
  its members, its subtypes are reached, and a method reached reaches the methods of the same name and arity of the subtypes
  (interface dispatch, R50 as amended by R52: a weak step, like a 0.5 edge).

A CANDIDATE is a Java type (an annotation type is left out: nothing reads its uses) that the narrow reachability does not reach.
An implementation that some reachable code builds with ``new`` is narrow-reached; one that only a reached interface might dispatch to
is not: it stays a candidate, and ``statically_reachable_from`` lists the entry points that reach it the broad way.

Columns: ``static_referrers`` the types that call or extend it with strong edges; ``statically_reachable_from`` the entry points
that reach it the broad way, else ``none``; ``runtime_hits_90d`` is ``n/a`` (D8: no runtime layer); ``reflection_risk`` is ``high``
with reflection evidence for the type (a ``Class.forName`` edge, its fully qualified name in a non-Java file), else ``medium``
when the repo has an unresolved ``Class.forName`` or the type carries an annotation that makes a container build it without
``new`` (``CONTAINER_ANNOTATIONS``), else ``low``; ``reflection_evidence`` the pointers ``@<repo>/<path>#L<n>`` (the mentions in
non-Java files, the resolved ``Class.forName`` sites, the unresolved ones when there is no stronger evidence) and, for a container
annotation, ``annotation:<Name> <pointer>`` (so that no item but a pure pointer looks like one). List fields are joined with ``;``.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field

from .backend_calls import CodeIndex, LineMap, implicit_constructor_id, method_id
from .backend_reflection import Reflection
from .graph import Edge, evidence_ref, file_node_id
from .importgraph import raw_graph
from .java import JavaFile, JavaType
from .repos import RepoSnapshot
from .spans import repo_source

CSV_COLUMNS = (
    "symbol", "kind", "path", "static_referrers", "statically_reachable_from", "runtime_hits_90d", "reflection_risk",
    "reflection_evidence",
)
CONTAINER_ANNOTATIONS = frozenset({
    "Component", "Service", "Repository", "Controller", "RestController", "Configuration", "Named", "Singleton",
    "Stateless", "Stateful", "WebServlet", "WebListener", "WebFilter", "Path", "Entity",
})
STRONG_FLOOR, WEAK_FLOOR = 0.6, 0.2
_POINTER = re.compile(r"(.*)#L(\d+)\Z")
_ANNOTATION_WINDOW = 25  # lines above the type header in which its annotations are looked for


@dataclass
class CodeImports:
    """The strong ``IMPORTS`` of the repo: ``jsp_types`` JSP file node -> types it imports; ``imports`` Java file node ->
    file nodes it imports; ``declared`` file node -> the types it declares."""

    jsp_types: dict[str, list[str]] = field(default_factory=dict)
    imports: dict[str, list[str]] = field(default_factory=dict)
    declared: dict[str, list[str]] = field(default_factory=dict)


def _type_of(node: str) -> str | None:
    """The fqn of the type that owns the node ``T:<fqn>`` or ``M:<fqn>#<name>/<arity>``; ``None`` for a routine stub."""
    if node.startswith("T:"):
        return node[2:]
    return node[2:].split("#", 1)[0] if node.startswith("M:") and "#" in node else None


def _pointer_key(item: str) -> tuple[str, int]:
    """Sort key of a pointer or of ``@<Name> <pointer>``: the pointer is the last word."""
    pointer = item.rsplit(" ", 1)[-1]
    found = _POINTER.match(pointer)
    return (found.group(1), int(found.group(2))) if found else (pointer, 0)


def code_imports(
    snapshot: RepoSnapshot, repo: str, rows: list[dict], files: list[JavaFile], index: CodeIndex
) -> CodeImports:
    """The ``IMPORTS`` edges of confidence >= 0.6 that leave a Java file or a JSP (phase-1 graph)."""
    if not files:
        return CodeImports()
    language = {file_node_id(repo, row["path"]): row["language"] for row in rows}
    declared = {
        file_node_id(repo, file.path): [jtype.fqn for jtype in file.types if index.file_of.get(jtype.fqn) is file]
        for file in files
    }
    found = CodeImports(declared=declared)
    for edge in raw_graph(snapshot, repo, rows)[1]:
        if edge.rel != "IMPORTS" or float(edge.confidence) < STRONG_FLOOR:
            continue
        if language.get(edge.src) == "java":
            found.imports.setdefault(edge.src, []).append(edge.dst)
        elif language.get(edge.src) == "jsp":
            found.jsp_types.setdefault(edge.src, []).extend(declared.get(edge.dst, []))
    found.jsp_types = {jsp: sorted(set(fqns)) for jsp, fqns in found.jsp_types.items() if fqns}
    return found


class _Reach:
    """Reachability over the ``CALLS`` edges and the imports of one repo, narrow or broad (module docstring)."""

    def __init__(self, repo: str, index: CodeIndex, edges: list[Edge], graph: CodeImports) -> None:
        self.index, self.graph = index, graph
        self.out: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for edge in edges:
            if edge.rel == "CALLS":
                self.out[edge.src].append((edge.dst, float(edge.confidence)))
        self.methods = {method_id(m) for found in index.methods_of.values() for m in found}
        self.methods |= {implicit_constructor_id(fqn) for fqn in index.types if index.has_implicit_constructor(fqn)}
        self.file_node = {fqn: file_node_id(repo, index.file_of[fqn].path) for fqn in index.types}
        children: dict[str, set[str]] = defaultdict(set)
        for fqn in index.types:
            for parent in index.supertypes(fqn):
                if parent != fqn:
                    children[parent].add(fqn)
        self.subtypes: dict[str, set[str]] = {}
        for fqn in index.types:
            below: set[str] = set()
            pending = list(children.get(fqn, ()))
            while pending:
                sub = pending.pop()
                if sub not in below and sub != fqn:
                    below.add(sub)
                    pending += children.get(sub, ())
            if below:
                self.subtypes[fqn] = below

    def run(self, entries: Iterable[str], floor: float, broad: bool) -> set[str]:
        """Node ids reached from ``entries`` (method ids, or ``T:<fqn>`` for a type whose every method is an entry).

        ``floor`` is the least confidence of a ``CALLS`` edge that is followed; ``broad`` adds the dispatch to subtypes.
        Iterative: an import chain of a big repo is far deeper than the recursion limit.
        """
        index, graph = self.index, self.graph
        reached: set[str] = set()
        directs: set[str] = set()
        files: set[str] = set()
        work: deque[tuple[str, str, bool]] = deque()  # (kind, id or fqn, direct)

        def follow(source: str) -> None:
            for dst, confidence in self.out.get(source, ()):
                if confidence < floor:
                    continue
                if dst.startswith("T:") and dst[2:] in index.types:
                    work.append(("T", dst[2:], True))
                elif dst in self.methods:
                    work.append(("M", dst, True))
                else:
                    reached.add(dst)  # a stored routine stub

        for entry in entries:
            if entry.startswith("T:") and entry[2:] in index.types:
                work.append(("T", entry[2:], True))
                work.extend(("M", method_id(found), True) for found in index.methods_of.get(entry[2:], ()))
            elif entry in self.methods:
                work.append(("M", entry, True))
        while work:
            kind, name, direct = work.popleft()
            if kind == "M":
                if name in reached:
                    continue
                reached.add(name)
                fqn, member = name[2:].split("#", 1)
                work.append(("T", fqn, True))
                follow(name)
                if broad and not member.startswith("<init>"):
                    work.extend(
                        ("M", f"M:{sub}#{member}", True)
                        for sub in sorted(self.subtypes.get(fqn, ())) if f"M:{sub}#{member}" in self.methods
                    )
                continue
            if f"T:{name}" not in reached:
                reached.add(f"T:{name}")
                follow(f"T:{name}")
                work.extend(("T", parent, False) for parent in [*index.supertypes(name), index.parent_of(name)] if parent)
                node = self.file_node[name]
                if node not in files:
                    files.add(node)
                    work.extend(("T", own, False) for own in graph.declared.get(node, ()))  # CONTAINS: nested types too
                    work.extend(
                        ("T", target, True) for imported in graph.imports.get(node, ()) for target in graph.declared.get(imported, ())
                    )
            if broad and direct and name not in directs:
                directs.add(name)
                work.extend(("T", sub, False) for sub in sorted(self.subtypes.get(name, ())))
        return reached


def _referrers(edges: list[Edge], candidates: set[str]) -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        if edge.rel not in ("CALLS", "IMPLEMENTS") or float(edge.confidence) < STRONG_FLOOR:
            continue
        target, source = _type_of(edge.dst), _type_of(edge.src)
        if target in candidates and source is not None and source != target:
            found[target].add(f"T:{source}")
    return found


def _container_annotations(repo: str, jtype: JavaType, file: JavaFile) -> list[str]:
    """``annotation:<Name> <pointer>`` for each annotation of ``jtype`` that makes a container build it without ``new``."""
    names = sorted({name.rsplit(".", 1)[-1] for name, _literal in jtype.annotations} & CONTAINER_ANNOTATIONS)
    if not names:
        return []
    lines = LineMap(file.text)
    begin = lines.offset(max(1, jtype.line_start - _ANNOTATION_WINDOW))
    end = lines.offset(jtype.line_start + 1)
    found = []
    for name in names:
        hits = list(re.finditer(rf"@\s*(?:[\w$]+\s*\.\s*)*{name}\b", file.masked[begin:end]))
        line = lines.line(begin + hits[-1].start()) if hits else jtype.line_start
        found.append(f"annotation:{name} {evidence_ref(repo, file.path, line)}")
    return found


def dead_code(
    repo: str, index: CodeIndex, edges: list[Edge], entry_methods: list[str], graph: CodeImports, reflection: Reflection
) -> list[dict]:
    """The candidates of one repo, ordered by symbol. ``edges`` are the final edges of the repo."""
    exposed = sorted({edge.src for edge in edges if edge.rel == "EXPOSES"})
    entries: dict[str, list[str]] = {method: [method] for method in sorted({*entry_methods, *exposed})}
    entries.update({jsp: [f"T:{fqn}" for fqn in fqns] for jsp, fqns in graph.jsp_types.items()})
    everything = [item for found in entries.values() for item in found]
    reach = _Reach(repo, index, edges, graph)
    narrow = reach.run(everything, STRONG_FLOOR, broad=False)
    candidates = {
        fqn for fqn, jtype in index.types.items() if jtype.kind != "annotation" and f"T:{fqn}" not in narrow
    }
    if not candidates:
        return []
    from_entries: dict[str, list[str]] = defaultdict(list)
    broad_all = reach.run(everything, WEAK_FLOOR, broad=True)
    broadly = {fqn for fqn in candidates if f"T:{fqn}" in broad_all}  # only these need the entry-by-entry pass
    for label, items in entries.items() if broadly else ():
        broad = reach.run(items, WEAK_FLOOR, broad=True)
        for fqn in broadly:
            if f"T:{fqn}" in broad:
                from_entries[fqn].append(label)
    referrers = _referrers(edges, candidates)
    rows = []
    for fqn in sorted(candidates):
        pointers = {*reflection.mentions.get(fqn, ()), *reflection.sites.get(fqn, ())}
        annotations = _container_annotations(repo, index.types[fqn], index.file_of[fqn])
        risk = "high" if pointers else ("medium" if reflection.unresolved or annotations else "low")
        evidence = pointers | set(annotations) | (set() if pointers else set(reflection.unresolved))
        rows.append(dict(zip(CSV_COLUMNS, (
            f"T:{fqn}", "type", repo_source(repo, index.file_of[fqn].path),
            ";".join(sorted(referrers.get(fqn, ()))), ";".join(sorted(from_entries.get(fqn, ()))) or "none", "n/a", risk,
            ";".join(sorted(evidence, key=lambda item: (_pointer_key(item), item))),
        ))))
    return sorted(rows, key=lambda row: row["symbol"])
