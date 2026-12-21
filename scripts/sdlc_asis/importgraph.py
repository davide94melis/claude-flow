"""Phase-1 raw dependency graph: a ``file`` node per inventory row and ``IMPORTS`` edges between files.

The skeleton covers the WHOLE perimeter and, on the skeleton, RECALL matters more than precision
(invariant 7): a missing edge is a regression nobody tests, a spurious one costs a test run. Every
edge carries its ``confidence`` and an evidence pointer (``graph.evidence_ref``) to the line of the
SOURCE file that holds the import or the mention. Rules, strongest first:

* ``1.0``: ``import a.b.C;`` and ``import static a.b.C.m;`` resolved to the Java file that declares
  ``C`` in package ``a.b`` (a nested type resolves to the file of its top-level type); the
  fully qualified name of a type of the repo used inline in Java code (``new a.b.C()``,
  ``a.b.C.m()``, a field type), a compile-time dependency as strong as an import (ruling R31), also
  inside a JSP scriptlet (``<% %>``, ``<%= %>``, ``<%! %>``: it is compiled Java; ruling R32b); a JSP
  ``<%@ page import="..." %>`` class (several, separated by commas); a JSP ``<%@ include file %>``,
  ``<jsp:include page>`` or ``<script src>`` that resolves, relative to the folder of the JSP, to a
  file of the repo.
* ``0.9``: ``import a.b.*;`` to the files of ``a.b`` whose type name is a token of the importing
  file (a JSP wildcard import works the same way); a token that is the simple name of a type of ANOTHER
  file of the SAME package (the default package included), unless the file declares that name itself or
  imports another type of that name.
* ``0.6``: in a ``shell`` or ``crontab`` file, a path whose last segments are the last segments, at
  least two, of a file of the repo (the longest match wins).
* ``0.5``: the fully qualified name of a type of the repo in a non-Java file (``properties``,
  ``xml``, ``yaml``, ``shell``, ``crontab``, the text of a JSP outside its ``page import`` and its
  scriptlets, a comment or a string of a scriptlet); ``a.b.C$Inner`` and ``a.b.C.member`` name
  ``a.b.C``. A path of the 0.6 rule on a full-line ``#`` comment of a ``shell`` or ``crontab`` file
  (ruling R32a): a commented line is a mention, never a strong edge; a comment after code on the
  same line is not told apart.

Java names, those of a JSP scriptlet included, are read on MASKED text (``lexing.mask``): a name in
a comment or in a string makes no edge in a Java file, and no strong one in a scriptlet (there it
is still a 0.5 mention, like any text of a JSP). Mentions in non-Java files are read on the raw text (a class name in a ``.properties`` value IS
the signal). A type that two files declare (two source roots of a monorepo) links every one of them.
No edge points at the file it leaves or at a type outside the repo. A file that is not valid UTF-8 is
read as ISO-8859-1, which keeps its edges (the ASCII it is written in decodes the same way).

Known gaps, all of the same kind (a missing edge, never a wrong one): a JSP include or script path
that starts with ``/`` (relative to the web root, a deployment convention the repo does not name and
that cannot be resolved without configuration); a type that only another repo declares.

The reading is two passes (the type index needs every Java file before any edge can be resolved) and
nothing is kept between them but names, so a repo of millions of lines does not sit in memory.
"""
from __future__ import annotations

import bisect
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import NamedTuple

from .graph import Edge, Node, evidence_ref, file_node_id
from .lexing import mask
from .repos import RepoSnapshot
from .spans import normalize_text

EXTRACTOR = "import-graph"
EXTRACTOR_VERSION = "1.0"

_EXACT, _SCOPED, _PATH, _MENTION = "1.0", "0.9", "0.6", "0.5"
_RANK = {_EXACT: 0, _SCOPED: 1, _PATH: 2, _MENTION: 3}  # smaller is stronger

_READABLE = frozenset({"text", "non-utf8"})
_TEXT_LANGUAGES = frozenset({"jsp", "properties", "xml", "yaml", "shell", "crontab"})
_PATH_LANGUAGES = frozenset({"shell", "crontab"})
_TEXT_ROLES = frozenset({"code", "config", "build"})  # a data or doc file is not read for mentions

_NAME = r"[A-Za-z_$][\w$]*"
_QUALIFIED = rf"{_NAME}(?:\s*\.\s*{_NAME})*"
_PACKAGE_RE = re.compile(rf"(?<![\w$.])package\s+(?P<name>{_QUALIFIED})\s*;")
_IMPORT_RE = re.compile(
    rf"(?<![\w$.])import\s+(?P<static>static\s+)?(?P<name>{_QUALIFIED})(?P<star>\s*\.\s*\*)?\s*;"
)
# A brace or a type declaration; braces are counted so that only depth 0 (top level) declarations count.
_DECLARATION_OR_BRACE = re.compile(
    rf"(?P<brace>[{{}}])"
    rf"|@\s*interface\s+(?P<annotation>{_NAME})"
    rf"|(?<![\w$.@])(?:class|interface|enum)\s+(?P<type>{_NAME})"
    rf"|(?<![\w$.@])record\s+(?P<record>{_NAME})\s*[(<]"
)
_IDENT_RE = re.compile(r"(?<![\w$])[A-Za-z_$][\w$]*")
_DOTTED_RE = re.compile(rf"(?<![\w$.]){_NAME}(?:\.{_NAME})+")
_SPACES = re.compile(r"\s+")
_NOT_A_BREAK = re.compile(r"[^\r\n]")

_JSP_COMMENT = re.compile(r"<%--.*?(?:--%>|\Z)", re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_PAGE_DIRECTIVE = re.compile(r"<%@\s*page\b(?P<attrs>.*?)%>", re.DOTALL)
# `<% code %>`, `<%= expression %>`, `<%! declaration %>`; not a `<%@ directive %>` or a `<%-- comment --%>`.
_SCRIPTLET = re.compile(r"<%(?![@-])[=!]?(?P<code>.*?)%>", re.DOTALL)
_IMPORT_ATTRIBUTE = re.compile(r"""\bimport\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_REFERENCE_PATTERNS = tuple(
    re.compile(rf"""{tag}[^>]*?\b{attribute}\s*=\s*(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)')""", re.DOTALL | re.IGNORECASE)
    for tag, attribute in ((r"<%@\s*include\b", "file"), (r"<jsp:include\b", "page"), (r"<script\b", "src"))
)
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
_DYNAMIC_MARKS = ("${", "#{", "<%")

_COMMENT_LINE = re.compile(r"^[ \t]*#[^\n]*", re.MULTILINE)
_PATH_TOKEN = re.compile(r"[^\s\"'`;|&<>()=:,\\]+")


class _Hit(NamedTuple):
    """One reference found in a file: the target file, the confidence and the line of the source."""

    target: str
    confidence: str
    line: int


class _Lines:
    """Line numbers of the offsets of a text; the table of line starts is built on first use."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._starts: list[int] | None = None

    def at(self, offset: int) -> int:
        if self._starts is None:
            self._starts = [0] + [found.end() for found in re.finditer("\n", self._text)]
        return bisect.bisect_right(self._starts, offset)


@dataclass(frozen=True)
class _TypeIndex:
    """The top-level Java types of the repo, by file, by qualified name and by package."""

    package_of: dict[str, str]  # Java file -> package ("" is the default package)
    types_of: dict[str, tuple[str, ...]]  # Java file -> its top-level type names
    by_fqcn: dict[str, tuple[str, ...]]  # "a.b.C" -> the files that declare it (packaged types only)
    by_package: dict[str, dict[str, tuple[str, ...]]]  # package -> simple name -> the files that declare it
    roots: frozenset[str]  # the first segment of every qualified type name: a cheap filter for dotted names

    def resolve_type(self, name: str) -> tuple[str, ...]:
        """The files of the longest prefix of ``name`` that is a type name (``a.b.C.Inner.m`` -> ``a.b.C``)."""
        segments = name.split(".")
        for size in range(len(segments), 1, -1):
            found = self.by_fqcn.get(".".join(segments[:size]))
            if found:
                return found
        return ()


@dataclass(frozen=True)
class _Repo:
    paths: frozenset[str]
    suffixes: dict[str, tuple[str, ...]]  # "dir/name" -> the files whose path ends with it
    types: _TypeIndex


def _blank(match: re.Match[str]) -> str:
    """Replacement that keeps the length and the line breaks of what it replaces."""
    return _NOT_A_BREAK.sub(" ", match.group())


def _text_of(snapshot: RepoSnapshot, path: str) -> str | None:
    """LF-normalized text of a ``text`` file; ISO-8859-1 for a ``non-utf8`` one; ``None`` for any other."""
    kind, raw = snapshot.read_classified(path)
    if raw is None:
        return None
    if kind == "text":
        return normalize_text(raw)
    if kind == "non-utf8":
        return raw.decode("latin-1").replace("\r\n", "\n").replace("\r", "\n")
    return None


# -- the Java type index (pass 1) -----------------------------------------------


def _declared_package(masked: str) -> str:
    found = _PACKAGE_RE.search(masked)
    return _SPACES.sub("", found.group("name")) if found is not None else ""


def _top_level_types(masked: str) -> tuple[str, ...]:
    depth = 0
    names: list[str] = []
    for match in _DECLARATION_OR_BRACE.finditer(masked):
        brace = match.group("brace")
        if brace == "{":
            depth += 1
        elif brace == "}":
            depth = max(depth - 1, 0)
        elif depth == 0:
            names.append(match.group("annotation") or match.group("type") or match.group("record"))
    return tuple(names)


def _build_type_index(snapshot: RepoSnapshot, rows: list[dict]) -> _TypeIndex:
    package_of: dict[str, str] = {}
    types_of: dict[str, tuple[str, ...]] = {}
    by_fqcn: defaultdict[str, list[str]] = defaultdict(list)
    by_package: defaultdict[str, defaultdict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        path = row["path"]
        if row["language"] != "java" or row["content"] not in _READABLE:
            continue
        text = _text_of(snapshot, path)
        if text is None:
            continue
        masked = mask(text, "java")
        package = _declared_package(masked)
        names = _top_level_types(masked)
        package_of[path] = package
        types_of[path] = names
        for name in names:
            by_package[package][name].append(path)
            if package:  # a type of the default package has no qualified name
                by_fqcn[f"{package}.{name}"].append(path)
    return _TypeIndex(
        package_of=package_of,
        types_of=types_of,
        by_fqcn={fqcn: tuple(paths) for fqcn, paths in by_fqcn.items()},
        by_package={
            package: {name: tuple(paths) for name, paths in names.items()} for package, names in by_package.items()
        },
        roots=frozenset(fqcn.split(".", 1)[0] for fqcn in by_fqcn),
    )


def _suffix_index(paths: list[str]) -> dict[str, tuple[str, ...]]:
    found: defaultdict[str, list[str]] = defaultdict(list)
    for path in paths:
        segments = path.split("/")
        if len(segments) >= 2:
            found["/".join(segments[-2:])].append(path)
    return {key: tuple(values) for key, values in found.items()}


# -- references (pass 2) ----------------------------------------------------------


def _token_offset(text: str, name: str) -> int:
    return re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text).start()


def _wildcard_hits(peers: dict[str, tuple[str, ...]], idents: set[str], line: int) -> list[_Hit]:
    """Edges of ``import pkg.*;`` to the files of ``pkg`` that declare a type the importer names."""
    return [_Hit(target, _SCOPED, line) for simple in sorted(peers.keys() & idents) for target in peers[simple]]


def _import_hits(name: str, wildcard: bool, line: int, index: _TypeIndex, idents: set[str]) -> list[_Hit]:
    peers = index.by_package.get(name) if wildcard else None
    if peers is not None:
        return _wildcard_hits(peers, idents, line)
    return [_Hit(target, _EXACT, line) for target in index.resolve_type(name)]


def _inline_hits(body: str, offset: int, lines: _Lines, index: _TypeIndex) -> list[_Hit]:
    """Qualified names of repo types in the code itself (``new a.b.C()``, ``a.b.C.m()``): as strong as an import.

    ``body`` is masked Java without its ``package`` and ``import`` statements, found at ``offset`` of
    the text ``lines`` numbers (0 for a Java file, the start of a scriptlet in a JSP). A name that
    starts in the middle of a chain (``this.a.b.C``) is not read from its middle: the regex starts at
    the head.
    """
    return [
        _Hit(target, _EXACT, lines.at(offset + match.start()))
        for match in _DOTTED_RE.finditer(body)
        if match.group().split(".", 1)[0] in index.roots
        for target in index.resolve_type(match.group())
    ]


def _java_hits(path: str, text: str, repo: _Repo) -> list[_Hit]:
    index = repo.types
    masked = mask(text, "java")
    lines = _Lines(masked)
    body = _PACKAGE_RE.sub(_blank, _IMPORT_RE.sub(_blank, masked), count=1)
    idents = set(_IDENT_RE.findall(body))
    hits: list[_Hit] = []
    single_imports: set[str] = set()
    for match in _IMPORT_RE.finditer(masked):
        name = _SPACES.sub("", match.group("name"))
        wildcard = match.group("star") is not None
        hits.extend(_import_hits(name, wildcard, lines.at(match.start()), index, idents))
        if not wildcard and match.group("static") is None:
            single_imports.add(name.rsplit(".", 1)[-1])
    hits.extend(_inline_hits(body, 0, lines, index))
    peers = index.by_package.get(index.package_of[path], {})
    shadowed = set(index.types_of[path]) | single_imports
    for simple in sorted((peers.keys() & idents) - shadowed):
        line = lines.at(_token_offset(body, simple))
        hits.extend(_Hit(target, _SCOPED, line) for target in peers[simple])
    return hits


def _resolve_reference(directory: str, value: str, paths: frozenset[str]) -> str | None:
    """The file ``value`` names, relative to ``directory`` (POSIX); ``None`` if it is not a file of the repo."""
    if any(mark in value for mark in _DYNAMIC_MARKS):
        return None
    value = value.strip().split("?", 1)[0].split("#", 1)[0].replace("\\", "/")
    if not value or value.startswith("/") or _SCHEME.match(value):
        return None
    target = posixpath.normpath(posixpath.join(directory, value))
    if target in (".", "..") or target.startswith("../"):
        return None  # leaves the repo
    return target if target in paths else None


def _jsp_hits(path: str, text: str, repo: _Repo) -> list[_Hit]:
    index = repo.types
    lines = _Lines(text)
    live = _JSP_COMMENT.sub(_blank, text)  # a JSP comment is dead; an HTML comment still runs its JSP elements
    idents = set(_IDENT_RE.findall(_PAGE_DIRECTIVE.sub(_blank, live)))
    hits: list[_Hit] = []
    for directive in _PAGE_DIRECTIVE.finditer(live):
        for attribute in _IMPORT_ATTRIBUTE.finditer(directive.group("attrs")):
            line = lines.at(directive.start("attrs") + attribute.start())
            for item in (attribute.group(1) or attribute.group(2) or "").split(","):
                name = item.strip()
                if name:
                    wildcard = name.endswith(".*")
                    hits.extend(_import_hits(name[:-2] if wildcard else name, wildcard, line, index, idents))
    for scriptlet in _SCRIPTLET.finditer(live):  # compiled Java: its qualified names are read like Java code
        code = scriptlet.group("code")
        hits.extend(_inline_hits(mask(code, "java"), scriptlet.start("code"), lines, index))
    directory = posixpath.dirname(path)
    visible = _HTML_COMMENT.sub(_blank, live)  # a browser ignores a commented `<script>`
    for pattern, source in zip(_REFERENCE_PATTERNS, (live, live, visible)):
        for match in pattern.finditer(source):
            target = _resolve_reference(directory, match.group("dq") or match.group("sq") or "", repo.paths)
            if target is not None:
                hits.append(_Hit(target, _EXACT, lines.at(match.start())))
    return hits


def _fqcn_hits(text: str, index: _TypeIndex) -> list[_Hit]:
    lines = _Lines(text)
    hits: list[_Hit] = []
    for match in _DOTTED_RE.finditer(text):
        name = match.group().split("$", 1)[0]  # `a.b.C$Inner` is the binary name of a nested type
        hits.extend(_Hit(target, _MENTION, lines.at(match.start())) for target in index.resolve_type(name))
    return hits


def _suffix_matches(token: str, suffixes: dict[str, tuple[str, ...]]) -> list[str]:
    """Files whose path ends with the last two (or more) segments of ``token``; the longest match wins."""
    segments = [segment for segment in token.split("/") if segment]
    if len(segments) < 2:
        return []
    best, chosen = 0, []
    for candidate in suffixes.get("/".join(segments[-2:]), ()):
        parts = candidate.split("/")
        common = 0
        while common < min(len(parts), len(segments)) and parts[-1 - common] == segments[-1 - common]:
            common += 1
        if common > best:
            best, chosen = common, [candidate]
        elif common == best:
            chosen.append(candidate)
    return chosen


def _path_hits(text: str, suffixes: dict[str, tuple[str, ...]]) -> list[_Hit]:
    """Paths of a shell or crontab file that name a file of the repo: 0.6, or 0.5 on a full-line comment."""
    live = _COMMENT_LINE.sub(_blank, text)  # same offsets as ``text``; a commented token comes out as spaces
    lines = _Lines(text)
    hits: list[_Hit] = []
    for match in _PATH_TOKEN.finditer(text):
        token = match.group().rstrip(".")
        if "/" in token:
            confidence = _PATH if live[match.start():match.end()] == match.group() else _MENTION
            line = lines.at(match.start())
            hits.extend(_Hit(target, confidence, line) for target in _suffix_matches(token, suffixes))
    return hits


def _hits_of(snapshot: RepoSnapshot, row: dict, repo: _Repo) -> list[_Hit]:
    language, path = row["language"], row["path"]
    if row["content"] not in _READABLE:
        return []
    if language != "java" and (language not in _TEXT_LANGUAGES or row["role"] not in _TEXT_ROLES):
        return []
    text = _text_of(snapshot, path)
    if text is None:
        return []
    if language == "java":
        return _java_hits(path, text, repo)
    hits: list[_Hit] = []
    if language == "jsp":
        hits.extend(_jsp_hits(path, text, repo))
        text = _PAGE_DIRECTIVE.sub(_blank, text)  # the classes of `page import` are the strong edges above
    if repo.types.by_fqcn:
        hits.extend(_fqcn_hits(text, repo.types))
    if language in _PATH_LANGUAGES:
        hits.extend(_path_hits(text, repo.suffixes))
    return hits


def _edges_of(repo_id: str, path: str, hits: list[_Hit]) -> list[Edge]:
    """One ``IMPORTS`` edge per target: the strongest confidence, on a tie the earliest line; never to ``path``."""
    def strength(hit: _Hit) -> tuple[int, int]:
        return _RANK[hit.confidence], hit.line

    best: dict[str, _Hit] = {}
    for hit in hits:
        current = best.get(hit.target)
        if hit.target != path and (current is None or strength(hit) < strength(current)):
            best[hit.target] = hit
    return [
        Edge(file_node_id(repo_id, path), file_node_id(repo_id, hit.target), "IMPORTS", hit.confidence,
             evidence_ref(repo_id, path, hit.line))
        for hit in best.values()
    ]


def raw_graph(snapshot: RepoSnapshot, repo_id: str, rows: list[dict]) -> tuple[list[Node], list[Edge]]:
    """The ``file`` nodes of every inventory row of ``repo_id`` and the ``IMPORTS`` edges between them.

    ``rows`` are the rows ``inventory.inventory_rows`` gave for this repo; there is one node per row,
    whatever its content (data, binary, non-UTF-8, link and submodule files too), named after the
    base name of the path and carrying the ``loc`` of the inventory. Nodes come out ordered by id and
    edges by ``(src, dst, rel, evidence)``, so the same repo gives the same graph. The rules, and
    what they leave out, are in the module docstring.

    Raises:
        ValueError: a row belongs to another repo than ``repo_id``.
        RepoError: git fails while a file is read.
    """
    ordered = sorted(rows, key=lambda row: row["path"])
    foreign = sorted({row["repo"] for row in ordered if row["repo"] != repo_id})
    if foreign:
        raise ValueError(f"rows of repo {', '.join(foreign)} given for repo {repo_id!r}")
    paths = [row["path"] for row in ordered]
    repo = _Repo(
        paths=frozenset(paths),
        suffixes=_suffix_index(paths),
        types=_build_type_index(snapshot, ordered),
    )
    nodes = [
        Node(id=file_node_id(repo_id, row["path"]), kind="file", name=row["path"].rsplit("/", 1)[-1],
             repo=repo_id, path=row["path"], line=None, loc=row["loc"])
        for row in ordered
    ]
    edges = [edge for row in ordered for edge in _edges_of(repo_id, row["path"], _hits_of(snapshot, row, repo))]
    return (
        sorted(nodes, key=lambda node: node.id),
        sorted(edges, key=lambda edge: (edge.src, edge.dst, edge.rel, edge.evidence)),
    )
