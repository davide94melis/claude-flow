"""Phase 3, dead-code candidates with the evidence columns (plan 02, Task 12; DP18). The decision stays human.

A CANDIDATE is a Java type (an annotation type is left out: nothing reads its uses) that no entry point reaches with
strong edges (confidence >= 0.6). The entry points are the ``main`` methods, the exposed methods (``EXPOSES``) and the
JSP files (a JSP reaches the types of the files it imports with strength; every method of such a type is an entry).
Reading a ``CALLS`` edge: the method reached, its type reached; the code of the initializers of a type
(edges that start at ``T:<fqn>``) runs when the type is reached; the supertypes and the enclosing type of a reached type
are reached; and (R50, interface dispatch) when a type is reached through one of its members its subtypes are reached,
and a method reached reaches the methods of the same name and arity of the subtypes.

One exception to the dispatch rule: a type with reflection evidence (a ``Class.forName`` edge or its fully qualified name in
a non-Java file) is NOT reached through its supertype. How such a type gets built is exactly what the evidence says, and
the question "is it still used" is the human's; so it stays a candidate and the row carries the evidence that may save it.
(``DISPATCH_EXEMPT_REFLECTED`` turns the exception off.)

Columns: ``static_referrers`` the types (and JSP files) that call or extend it with strong edges; ``statically_reachable_from``
the entry points that reach it when the weak edges (0.5 reflection, 0.2 ambiguous) count too, else ``none``;
``runtime_hits_90d`` is ``n/a`` (D8: no runtime layer); ``reflection_risk`` is ``high`` with reflection evidence for the
type, else ``medium`` when the repo has an unresolved ``Class.forName``, else ``low``; ``reflection_evidence`` the
pointers ``@<repo>/<path>#L<n>`` (the mentions in non-Java files, the resolved ``Class.forName`` sites and, for
``medium``, the unresolved ones). List fields are joined with ``;``.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from collections.abc import Iterable

from .backend_calls import CodeIndex, implicit_constructor_id, method_id
from .backend_reflection import Reflection
from .graph import Edge, file_node_id
from .importgraph import raw_graph
from .java import JavaFile
from .repos import RepoSnapshot
from .spans import repo_source

CSV_COLUMNS = (
    "symbol", "kind", "path", "static_referrers", "statically_reachable_from", "runtime_hits_90d", "reflection_risk",
    "reflection_evidence",
)
DISPATCH_EXEMPT_REFLECTED = True
STRONG_FLOOR, WEAK_FLOOR = 0.6, 0.2
_POINTER = re.compile(r"(.*)#L(\d+)\Z")


def _type_of(node: str) -> str | None:
    """The fqn of the type that owns the node ``T:<fqn>`` or ``M:<fqn>#<name>/<arity>``; ``None`` for a routine stub."""
    if node.startswith("T:"):
        return node[2:]
    return node[2:].split("#", 1)[0] if node.startswith("M:") and "#" in node else None


def _pointer_key(pointer: str) -> tuple[str, int]:
    found = _POINTER.match(pointer)
    return (found.group(1), int(found.group(2))) if found else (pointer, 0)


def jsp_entries(
    snapshot: RepoSnapshot, repo: str, rows: list[dict], files: list[JavaFile], index: CodeIndex
) -> dict[str, list[str]]:
    """``JSP file node id -> fqn`` of the types of the files it imports with strength (phase-1 graph, >= 0.6)."""
    jsps = {file_node_id(repo, row["path"]) for row in rows if row["language"] == "jsp"}
    if not jsps:
        return {}
    declared = {
        file_node_id(repo, file.path): [jtype.fqn for jtype in file.types if index.file_of.get(jtype.fqn) is file]
        for file in files
    }
    found: dict[str, list[str]] = {jsp: [] for jsp in sorted(jsps)}
    for edge in raw_graph(snapshot, repo, rows)[1]:
        if edge.src in jsps and edge.rel == "IMPORTS" and float(edge.confidence) >= STRONG_FLOOR:
            found[edge.src] += declared.get(edge.dst, [])
    return {jsp: sorted(set(fqns)) for jsp, fqns in found.items() if fqns}


class _Reach:
    """Reachability over the ``CALLS`` edges of one repo, with the rules of the module docstring."""

    def __init__(self, index: CodeIndex, edges: list[Edge]) -> None:
        self.index = index
        self.out: dict[str, list[tuple[str, float]]] = defaultdict(list)
        for edge in edges:
            if edge.rel == "CALLS":
                self.out[edge.src].append((edge.dst, float(edge.confidence)))
        self.methods = {method_id(m) for found in index.methods_of.values() for m in found}
        self.methods |= {implicit_constructor_id(fqn) for fqn in index.types if index.has_implicit_constructor(fqn)}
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

    def run(self, entries: Iterable[str], floor: float, skip: frozenset[str] = frozenset()) -> set[str]:
        """Node ids reached from ``entries`` (method ids, or ``T:<fqn>`` for a type whose every method is an entry)."""
        index, reached, directs = self.index, set(), set()
        queue: deque[str] = deque()

        def method(mid: str) -> None:
            if mid in reached:
                return
            reached.add(mid)
            queue.append(mid)
            fqn, member = mid[2:].split("#", 1)
            if fqn in index.types:
                type_(fqn, True)
            if not member.startswith("<init>"):
                for sub in self.subtypes.get(fqn, ()):
                    if sub not in skip and f"M:{sub}#{member}" in self.methods:
                        method(f"M:{sub}#{member}")

        def type_(fqn: str, direct: bool) -> None:
            if f"T:{fqn}" not in reached:
                reached.add(f"T:{fqn}")
                queue.append(f"T:{fqn}")
                for parent in [*index.supertypes(fqn), index.parent_of(fqn)]:
                    if parent is not None and parent != fqn:
                        type_(parent, False)
            if direct and fqn not in directs:
                directs.add(fqn)
                for sub in self.subtypes.get(fqn, ()):
                    if sub not in skip:
                        type_(sub, False)

        for entry in entries:
            if entry.startswith("T:") and entry[2:] in index.types:
                type_(entry[2:], True)
                for found in index.methods_of.get(entry[2:], ()):
                    method(method_id(found))
            elif entry in self.methods:
                method(entry)
        while queue:
            for dst, confidence in self.out.get(queue.popleft(), ()):
                if confidence < floor:
                    continue
                if dst.startswith("T:") and dst[2:] in index.types:
                    type_(dst[2:], True)
                elif dst in self.methods:
                    method(dst)
                else:
                    reached.add(dst)  # a stored routine stub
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


def dead_code(
    repo: str, index: CodeIndex, edges: list[Edge], entry_methods: list[str], jsp_types: dict[str, list[str]],
    reflection: Reflection,
) -> list[dict]:
    """The candidates of one repo, ordered by symbol. ``edges`` are the final edges of the repo."""
    reflected = frozenset(
        fqn for fqn in index.types if reflection.mentions.get(fqn) or reflection.sites.get(fqn)
    ) if DISPATCH_EXEMPT_REFLECTED else frozenset()
    exposed = sorted({edge.src for edge in edges if edge.rel == "EXPOSES"})
    entries: dict[str, list[str]] = {method: [method] for method in sorted({*entry_methods, *exposed})}
    entries.update({jsp: [f"T:{fqn}" for fqn in fqns] for jsp, fqns in jsp_types.items()})
    reach = _Reach(index, edges)
    strong = reach.run([item for found in entries.values() for item in found], STRONG_FLOOR, reflected)
    candidates = {
        fqn for fqn, jtype in index.types.items() if jtype.kind != "annotation" and f"T:{fqn}" not in strong
    }
    if not candidates:
        return []
    from_entries: dict[str, list[str]] = defaultdict(list)
    weak_all = reach.run([item for found in entries.values() for item in found], WEAK_FLOOR)
    weakly = {fqn for fqn in candidates if f"T:{fqn}" in weak_all}  # only these need the entry-by-entry pass
    for label, items in entries.items() if weakly else ():
        weak = reach.run(items, WEAK_FLOOR)
        for fqn in weakly:
            if f"T:{fqn}" in weak:
                from_entries[fqn].append(label)
    referrers = _referrers(edges, candidates)
    rows = []
    for fqn in sorted(candidates):
        pointers = {*reflection.mentions.get(fqn, ()), *reflection.sites.get(fqn, ())}
        risk = "high" if pointers else ("medium" if reflection.unresolved else "low")
        if risk == "medium":
            pointers = set(reflection.unresolved)
        rows.append(dict(zip(CSV_COLUMNS, (
            f"T:{fqn}", "type", repo_source(repo, index.file_of[fqn].path),
            ";".join(sorted(referrers.get(fqn, ()))), ";".join(sorted(from_entries.get(fqn, ()))) or "none", "n/a", risk,
            ";".join(sorted(pointers, key=_pointer_key)),
        ))))
    return sorted(rows, key=lambda row: row["symbol"])
