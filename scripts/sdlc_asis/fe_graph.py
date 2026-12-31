"""Nodes, edges and frontier of the frontend layer of phase 4 (plan 04b, DP04b-2 to DP04b-6).

``build_layer(files, endpoints)`` turns the frontend files of the perimeter, already read, and the ``EP:`` nodes
of the backend layer into a :class:`LayerResult`. It is a pure function: it reads no file and writes nothing.
``read_frontend_file`` is the one place where a text becomes a :class:`FrontendFile` (it catches what the two
readers refuse, so that a file that cannot be read goes to the frontier and never stops the run).

Nodes (DP04b-3). A page in ``jsp`` or ``html`` is a ``screen`` node ``SC:@<repo>/<path>`` with the ``loc`` that
the inventory gives its ``F:`` node. A top-level function of a ``.js`` file, or of an inline ``<script>`` of a page
(then ``path`` is the page), is a ``method`` node ``M:@<repo>/<path>#<name>/<arity>``; of two functions with the same
id, in one file or in the blocks of one page, the first stays. A page that could not be read whole (``error`` set) is
a screen all the same, so that a link to it is an edge and not an unresolved call. The layer writes no ``F:`` node
(phase 1) and no ``EP:`` node (backend).

Edges (DP04b-4, DP04b-5, DP04b-6). ``NAVIGATES`` goes from a page to a page of the same repo (confidence ``1.0``,
one row per pair, the evidence of the first occurrence in the order of the page). ``CONSUMES`` goes from a page, or
from a function, to an ``EP:`` node of the backend layer (``0.9``, or ``0.6`` when the context root had to be taken
off the url). No other edge: ``CONTAINS`` and ``CALLS`` are not assigned to the frontend by the contracts.

A link target is one of four things:

* external, counted in ``external_links`` and nothing else: a pure fragment, any ``scheme:`` (``javascript:``,
  ``mailto:``, ``tel:``, ``https://host/...``), ``//host/...``, a static resource (``STATIC_EXTENSIONS``);
* the page itself, counted in ``self_links`` (an empty target, a bare ``?id=``, the page's own name);
* a page of the graph: a ``NAVIGATES`` edge;
* anything else: an endpoint of the backend layer if it matches one (``CONSUMES``), otherwise a frontier row
  ``unresolved-call`` on the ``F:`` node of the page. A target with a JSP expression in its path (``*`` before the
  ``?``) is not tried against the endpoints: it goes to the frontier.

Frontier rows ``(node, reason, evidence)`` (contracts section 4): ``unresolved-call`` (a client call without an
endpoint, on the ``M:@`` node of the function or on the ``F:`` node of the file), ``partial-parse`` and
``language-inventory-only:<language>`` (on the ``F:`` node of the file, evidence ``@<repo>/<path>#L1``). The rows
are sorted and unique.

Endpoint matching (``match_endpoint``): schema, host, query and fragment are taken off; empty segments are not
segments (``/a/b/`` is ``/a/b``); a segment ``{x}`` of the backend matches any segment; a backend path with a ``*``
never matches; the method must match and ``ANY`` matches every method, while a dynamic or unknown method (``None``
or ``*``) matches only ``ANY``. The url is tried as it is (confidence ``0.9``) and then without its first segment,
the context root (``0.6``). Among several matches the fewest ``{x}`` win, then an exact verb over ``ANY``, then the
smallest id.

Known limits: a url or a path is compared as text (no percent-decoding, no ``;jsessionid``), a segment is a whole
variable (``{x}``) or a whole literal (never ``file-{id}.json``), an absolute path of a link (``/ctx/page.jsp``) is
never a page of the graph because the web root is not known, and a ``<script src>`` with an absolute path is
resolved only when exactly one file of the repo ends with it.
"""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from typing import NamedTuple

from .fe_markup import Link, Page, read_page
from .fe_script import Script, read_script
from .graph import Edge, Node, evidence_ref, file_node_id
from .inventory import _lines_of_code
from .spans import repo_source

__all__ = [
    "FRONTEND_ONLY_EXTENSIONS",
    "STATIC_EXTENSIONS",
    "FrontendFile",
    "LayerResult",
    "build_layer",
    "function_id",
    "match_endpoint",
    "read_frontend_file",
    "resolve_target",
    "screen_id",
    "scripts_of",
]

PAGE_LANGUAGES = ("jsp", "html")
SCRIPT_LANGUAGE = "javascript"
# The extensions of frontend files that the engine cannot read and that the inventory gives language ``None``
# (DP04b-2); the language ``typescript`` of the inventory is the other case.
FRONTEND_ONLY_EXTENSIONS = frozenset({".jsx", ".tsx", ".vue", ".mjs", ".cjs", ".jspf", ".tag", ".htm", ".xhtml"})
# A link to one of these is not navigation and not a call (DP04b-4).
STATIC_EXTENSIONS = frozenset({".css", ".png", ".jpg", ".gif", ".svg", ".ico", ".pdf"})

NOT_UTF8 = "not-utf8"
PAGE_ERROR = "page-parse-error"
SCRIPT_ERROR = "script-parse-error"
PARTIAL_PARSE = "partial-parse"
UNRESOLVED_CALL = "unresolved-call"
INVENTORY_ONLY = "language-inventory-only:"

_DIRECT = "0.9"
_WITHOUT_CONTEXT_ROOT = "0.6"
_NAVIGATION = "1.0"

_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
_SCHEME_AND_HOST = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.\-]*:)?//[^/?#]*")
_QUERY_OR_FRAGMENT = re.compile(r"[?#]")
_VARIABLE = re.compile(r"\{[^{}]*\}")


@dataclass(frozen=True)
class FrontendFile:
    """A frontend file of the perimeter, as the caller read it.

    ``language`` is the language of the inventory (``jsp``, ``html``, ``javascript``, ``typescript``) or ``None``
    when the inventory gives none (the extensions of ``FRONTEND_ONLY_EXTENSIONS``). ``text`` is ``None`` when the
    file is not UTF-8 text. ``scripts`` holds the script of a ``.js`` file, or the inline blocks of a page in their
    order. ``error`` is ``None``, or the reason why the file was not read whole (``not-utf8``, ``page-parse-error``,
    ``script-parse-error``).
    """

    repo: str
    path: str
    language: str | None
    text: str | None
    page: Page | None = None
    scripts: tuple[Script, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class LayerResult:
    """What ``build_layer`` computes: the layer, its frontier, and the figures for ``navigation.json`` and the report.

    ``nodes`` are sorted by id, ``edges`` by ``(src, dst, rel, evidence)``, ``frontier`` rows ``(node, reason,
    evidence)`` are sorted and unique, ``links`` are ``(src, dst, kind, line)``, one per ``NAVIGATES`` edge, with the
    kind and the line of its evidence. ``counts`` has the keys ``files`` (files read whole, per language),
    ``screens``, ``functions``, ``edges``, ``navigates``, ``consumes``, ``self_links``, ``external_links``,
    ``unresolved_calls`` (rows of the frontier), ``partial_parse`` (files, per reason) and
    ``language_inventory_only`` (files, per language).
    """

    nodes: list[Node]
    edges: list[Edge]
    frontier: list[tuple[str, str, str]]
    links: list[tuple[str, str, str, int]]
    counts: dict[str, object]


_Files = dict[tuple[str, str], FrontendFile]  # the files of the perimeter, keyed by ``(repo, path)``


def screen_id(repo: str, path: str) -> str:
    """Id of the ``screen`` node of a page: ``SC:@<repo>/<path>``."""
    return "SC:" + repo_source(repo, path)


def function_id(repo: str, path: str, name: str, arity: int) -> str:
    """Id of the ``method`` node of a client function: ``M:@<repo>/<path>#<name>/<arity>``."""
    return f"M:{repo_source(repo, path)}#{name}/{arity}"


# -- reading a file --------------------------------------------------------------------------------------------------


def read_frontend_file(repo: str, path: str, language: str | None, text: str | None) -> FrontendFile:
    """Read a page or a script with ``fe_markup`` or ``fe_script`` and keep what they refuse as ``error``.

    A language that the engine does not read (``typescript``, ``None``) is not an error: the frontier says it.
    A page that reads but has an inline script that does not keeps its page, its other scripts, and the error.
    """
    if language not in (*PAGE_LANGUAGES, SCRIPT_LANGUAGE):
        return FrontendFile(repo, path, language, text)
    if text is None:
        return FrontendFile(repo, path, language, text, error=NOT_UTF8)
    if language == SCRIPT_LANGUAGE:
        try:
            return FrontendFile(repo, path, language, text, scripts=(read_script(text, 1),))
        except ValueError:  # ScriptParseError
            return FrontendFile(repo, path, language, text, error=SCRIPT_ERROR)
    try:
        page = read_page(text, language)
    except ValueError:  # PageParseError, and the bare ValueError of a Unicode digit (a minor of the page reader)
        return FrontendFile(repo, path, language, text, error=PAGE_ERROR)
    scripts: list[Script] = []
    error = None
    for inline in page.inline_scripts:
        try:
            scripts.append(read_script(inline.text, inline.first_line))
        except ValueError:
            error = SCRIPT_ERROR
    return FrontendFile(repo, path, language, text, page, tuple(scripts), error)


# -- targets ---------------------------------------------------------------------------------------------------------


class _Target(NamedTuple):
    kind: str  # "external", "expression" or "path"
    path: str  # for a "path": the normalized path, without query and fragment


def _classify(page_path: str, target: str) -> _Target:
    text = target.strip()
    if text.startswith(("#", "//")) or _SCHEME.match(text):
        return _Target("external", "")
    path = _QUERY_OR_FRAGMENT.split(text, 1)[0]
    # a resource is known to be static even when an expression is in its name
    if posixpath.splitext(path)[1].lower() in STATIC_EXTENSIONS:
        return _Target("external", "")
    if "*" in path:
        return _Target("expression", "")
    if not path:
        return _Target("path", page_path)
    if path.startswith("/"):
        return _Target("path", posixpath.normpath(path))
    return _Target("path", posixpath.normpath(posixpath.join(posixpath.dirname(page_path), path)))


def resolve_target(page_path: str, target: str) -> str | None:
    """The path in the repo that a link of the page ``page_path`` points at, without query and fragment.

    The target is relative to the folder of the page. An empty target and a bare ``?id=`` give the page itself; an
    absolute path (``/ctx/x.jsp``) is kept absolute, and one that climbs out of the repo keeps its ``..``: no page
    of the graph has such a path. ``None`` for an external target (a pure fragment, ``javascript:``, ``mailto:``,
    ``tel:``, any ``scheme:``, ``//host``), for a static resource and for a path with a JSP expression in it (``*``).
    """
    found = _classify(page_path, target)
    return found.path if found.kind == "path" else None


def _javascript(file: FrontendFile | None) -> FrontendFile | None:
    return file if file is not None and file.language == SCRIPT_LANGUAGE else None


def _script_file(page: FrontendFile, source: str, files_by_path: _Files) -> FrontendFile | None:
    text = source.strip()
    if text.startswith(("#", "//")) or _SCHEME.match(text):
        return None
    path = _QUERY_OR_FRAGMENT.split(text, 1)[0]
    if not path or "*" in path:
        return None
    if not path.startswith("/"):
        wanted = posixpath.normpath(posixpath.join(posixpath.dirname(page.path), path))
        return _javascript(files_by_path.get((page.repo, wanted)))
    # An absolute path starts at a web root that is not known: the file of the repo that ends with it, if it is
    # the only one, and then the same without its first segment (the context root).
    tail = posixpath.normpath(path).lstrip("/")
    for candidate in (tail, tail.partition("/")[2]):
        if not candidate:
            continue
        matches = [
            file
            for (repo, name), file in files_by_path.items()
            if repo == page.repo
            and file.language == SCRIPT_LANGUAGE
            and (name == candidate or name.endswith("/" + candidate))
        ]
        if len(matches) == 1:
            return matches[0]
    return None


def scripts_of(page_file: FrontendFile, files_by_path: _Files) -> list[FrontendFile]:
    """The ``.js`` files that a page includes with ``<script src>``, resolved, in order, each once.

    ``files_by_path`` is keyed by ``(repo, path)``. A source that is external, has an expression in it, names no file
    of the repo, or names a file that is not JavaScript is skipped. A file that was read with an error is returned
    all the same (its ``scripts`` is empty).
    """
    if page_file.page is None:
        return []
    found: dict[tuple[str, str], FrontendFile] = {}
    for reference in page_file.page.scripts:
        script = _script_file(page_file, reference.src, files_by_path)
        if script is not None:
            found.setdefault((script.repo, script.path), script)
    return list(found.values())


# -- endpoints -------------------------------------------------------------------------------------------------------


class _Endpoint(NamedTuple):
    id: str
    verb: str
    segments: tuple[str, ...]


def _url_segments(url: str) -> tuple[str, ...] | None:
    text = _SCHEME_AND_HOST.sub("", url.strip(), count=1)
    path = _QUERY_OR_FRAGMENT.split(text, 1)[0]
    if not path:
        return None
    return tuple(segment for segment in path.split("/") if segment)


class _Endpoints:
    """The ``EP:`` nodes of the backend layer, by number of segments."""

    def __init__(self, nodes: list[Node]) -> None:
        self._by_length: dict[int, list[_Endpoint]] = {}
        for node in nodes:
            if node.kind != "endpoint" or not node.id.startswith("EP:"):
                continue
            verb, space, path = node.id[3:].partition(" ")
            segments = tuple(segment for segment in path.split("/") if segment)
            if not verb or not space or any("*" in segment for segment in segments):
                continue  # a path with a * never matches (DP04b-5)
            self._by_length.setdefault(len(segments), []).append(_Endpoint(node.id, verb.upper(), segments))

    def _best(self, verb: str | None, segments: tuple[str, ...]) -> str | None:
        ranked = []
        for endpoint in self._by_length.get(len(segments), ()):
            if endpoint.verb != "ANY" and endpoint.verb != verb:
                continue
            variables = 0
            for wanted, given in zip(endpoint.segments, segments):
                if wanted == given:
                    continue
                if not _VARIABLE.fullmatch(wanted):
                    break
                variables += 1
            else:
                ranked.append((variables, endpoint.verb == "ANY", endpoint.id))
        return min(ranked)[2] if ranked else None

    def match(self, method: str | None, url: str) -> tuple[str, str] | None:
        segments = _url_segments(url)
        if segments is None:
            return None
        verb = method.upper() if method and method != "*" else None
        found = self._best(verb, segments)
        if found is not None:
            return found, _DIRECT
        if segments:
            found = self._best(verb, segments[1:])
            if found is not None:
                return found, _WITHOUT_CONTEXT_ROOT
        return None


def match_endpoint(method: str | None, url: str, endpoints: list[Node]) -> tuple[str, str] | None:
    """The ``EP:`` id and the confidence (``"0.9"`` or ``"0.6"``) of the endpoint that a client call reaches.

    ``method`` is ``None`` or ``*`` for a method that is not known: it matches only an ``ANY`` endpoint. Nodes of
    ``endpoints`` that are not ``EP:`` nodes are ignored. ``None`` if no endpoint matches (see the module docstring).
    """
    return _Endpoints(endpoints).match(method, url)


def _link_method(link: Link) -> str | None:
    """The method of a link as a call: a redirect is followed with GET, a forward keeps an unknown method."""
    return "GET" if link.kind == "redirect" else link.method


# -- the layer -------------------------------------------------------------------------------------------------------


def _unique(files: list[FrontendFile]) -> list[FrontendFile]:
    seen: set[tuple[str, str]] = set()
    unique = []
    for file in sorted(files, key=lambda item: (item.repo, item.path)):
        if (file.repo, file.path) not in seen:
            seen.add((file.repo, file.path))
            unique.append(file)
    return unique


def _bump(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1


class _Collector:
    def __init__(self, files: list[FrontendFile], endpoints: list[Node]) -> None:
        self._endpoints = _Endpoints(endpoints)
        by_path = {(file.repo, file.path): file for file in files}
        self._pages = {key for key, file in by_path.items() if file.language in PAGE_LANGUAGES}
        self._includers: dict[tuple[str, str], list[str]] = {}
        for file in files:
            for script in scripts_of(file, by_path):
                self._includers.setdefault((script.repo, script.path), []).append(screen_id(file.repo, file.path))
        self.nodes: dict[str, Node] = {}
        self.navigation: dict[tuple[str, str], tuple[str, int, str]] = {}  # (src, dst) -> (kind, line, evidence)
        self.consumption: dict[tuple[str, str], tuple[tuple, Edge]] = {}
        self.frontier: set[tuple[str, str, str]] = set()
        self.files_read: dict[str, int] = {}
        self.partial: dict[str, int] = {}
        self.inventory_only: dict[str, int] = {}
        self.self_links = 0
        self.external_links = 0

    def add(self, file: FrontendFile) -> None:
        if file.language not in (*PAGE_LANGUAGES, SCRIPT_LANGUAGE):
            self._inventory_only(file)
            return
        if file.error is not None:
            _bump(self.partial, file.error)
            self._frontier(file_node_id(file.repo, file.path), PARTIAL_PARSE, file, 1)
        else:
            _bump(self.files_read, file.language)
        if file.language in PAGE_LANGUAGES:
            self._screen(file)
            if file.page is not None:
                self._links(file, file.page)
        for script in file.scripts:
            self._functions(file, script)
        for script in file.scripts:
            self._calls(file, script)

    def _frontier(self, node: str, reason: str, file: FrontendFile, line: int) -> None:
        self.frontier.add((node, reason, evidence_ref(file.repo, file.path, line)))

    def _inventory_only(self, file: FrontendFile) -> None:
        language = file.language or posixpath.splitext(file.path)[1].lstrip(".").lower() or "unknown"
        _bump(self.inventory_only, language)
        self._frontier(file_node_id(file.repo, file.path), INVENTORY_ONLY + language, file, 1)

    def _screen(self, file: FrontendFile) -> None:
        loc = _lines_of_code(file.text) if file.text is not None else None
        id_ = screen_id(file.repo, file.path)
        self.nodes[id_] = Node(id_, "screen", posixpath.basename(file.path), file.repo, file.path, 1, loc)

    def _functions(self, file: FrontendFile, script: Script) -> None:
        for function in script.functions:
            id_ = function_id(file.repo, file.path, function.name, function.arity)
            if id_ not in self.nodes:  # the first one stays, across the blocks of a page too
                loc = function.end_line - function.line + 1
                self.nodes[id_] = Node(id_, "method", function.name, file.repo, file.path, function.line, loc)

    def _navigate(self, src: str, dst: str, kind: str, line: int, evidence: str) -> None:
        self.navigation.setdefault((src, dst), (kind, line, evidence))  # the links come in the order of the page

    def _consume(self, src: str, matched: tuple[str, str], line: int, evidence: str) -> None:
        endpoint, confidence = matched
        rank = (-float(confidence), line, evidence)
        current = self.consumption.get((src, endpoint))
        if current is None or rank < current[0]:
            self.consumption[(src, endpoint)] = (rank, Edge(src, endpoint, "CONSUMES", confidence, evidence))

    def _links(self, file: FrontendFile, page: Page) -> None:
        screen = screen_id(file.repo, file.path)
        owner = file_node_id(file.repo, file.path)
        for link in page.links:
            evidence = evidence_ref(file.repo, file.path, link.line)
            target = _classify(file.path, link.target)
            if target.kind == "external":
                self.external_links += 1
            elif target.kind == "expression":
                self.frontier.add((owner, UNRESOLVED_CALL, evidence))
            elif (file.repo, target.path) in self._pages:
                if target.path == file.path:
                    self.self_links += 1
                else:
                    self._navigate(screen, screen_id(file.repo, target.path), link.kind, link.line, evidence)
            else:
                matched = self._endpoints.match(_link_method(link), link.target)
                if matched is None:
                    self.frontier.add((owner, UNRESOLVED_CALL, evidence))
                else:
                    self._consume(screen, matched, link.line, evidence)

    def _calls(self, file: FrontendFile, script: Script) -> None:
        for call in script.http_calls:
            evidence = evidence_ref(file.repo, file.path, call.line)
            if call.function is not None:
                caller = function_id(file.repo, file.path, call.function, call.arity)
                sources = [caller]
            else:
                caller = file_node_id(file.repo, file.path)
                if file.language in PAGE_LANGUAGES:
                    sources = [screen_id(file.repo, file.path)]
                else:  # the top level of a .js file runs in every page that includes it
                    sources = self._includers.get((file.repo, file.path), [])
            matched = self._endpoints.match(call.method, call.url) if call.url else None
            if matched is None or not sources:
                self.frontier.add((caller, UNRESOLVED_CALL, evidence))
                continue
            for source in sources:
                self._consume(source, matched, call.line, evidence)


def build_layer(files: list[FrontendFile], endpoints: list[Node]) -> LayerResult:
    """The frontend layer of ``files`` (see the module docstring); ``endpoints`` are the ``EP:`` nodes of the backend.

    The result does not depend on the order of ``files``. With no endpoints every call of the client goes to the
    frontier.
    """
    ordered = _unique(files)
    collector = _Collector(ordered, endpoints)
    for file in ordered:
        collector.add(file)
    nodes = [collector.nodes[id_] for id_ in sorted(collector.nodes)]
    navigates = [
        Edge(src, dst, "NAVIGATES", _NAVIGATION, evidence)
        for (src, dst), (_kind, _line, evidence) in collector.navigation.items()
    ]
    consumes = [edge for _rank, edge in collector.consumption.values()]
    edges = sorted(navigates + consumes, key=lambda e: (e.src, e.dst, e.rel, e.evidence, e.confidence))
    frontier = sorted(collector.frontier)
    links = sorted((src, dst, kind, line) for (src, dst), (kind, line, _evidence) in collector.navigation.items())
    counts: dict[str, object] = {
        "files": dict(sorted(collector.files_read.items())),
        "screens": sum(1 for node in nodes if node.kind == "screen"),
        "functions": sum(1 for node in nodes if node.kind == "method"),
        "edges": len(edges),
        "navigates": len(navigates),
        "consumes": len(consumes),
        "self_links": collector.self_links,
        "external_links": collector.external_links,
        "unresolved_calls": sum(1 for _node, reason, _evidence in frontier if reason == UNRESOLVED_CALL),
        "partial_parse": dict(sorted(collector.partial.items())),
        "language_inventory_only": dict(sorted(collector.inventory_only.items())),
    }
    return LayerResult(nodes, edges, frontier, links, counts)
