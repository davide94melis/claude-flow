"""The files of ``as-is/fe/``, the extraction report and the command of phase 4 (plan 04b, DP04b-7 to DP04b-9).

``extract`` is ``frontend-extract``: it reads EVERY frontend file of the perimeter at its pin (invariant 7: the slices
limit only the half that uses the model), builds the frontend layer with ``fe_graph.build_layer`` and renders the
files below. Everything is computed in memory first; nothing is written if the gate, a setting, a layer or a checkout
fails. The documents are pure functions of the files that ``frontend_files`` read and of the ``LayerResult``: the
same input gives the same bytes (UTF-8 without BOM, LF, final line break, keys and rows sorted, no date and no path of
the machine).

Files (DP04b-7):

* ``screens.json``: one entry per page (``jsp`` and ``html``), ordered by the id of its screen ``SC:@<repo>/<path>``:
  the repo and the path, the title (a JSP expression is ``*``), ``read_error`` (``null``, or how the page was read:
  ``page-parse-error`` and ``not-utf8`` give a screen with no title, no form and no link; ``script-parse-error`` gives
  a page that IS read, with its title, forms and links, that lost only the functions of the script block that the
  reader of the scripts refused), the forms (``key``, ``action``, ``method``, the raw ``onsubmit`` and the line),
  every link in the order of the page (``target`` as the page writes it with ``*`` for an expression, ``kind``,
  ``line``, and ``screen``: the page of the graph the target resolves to, the page itself included, or ``null``), the
  scripts it includes (``@<repo>/<path>``), ``errors`` (the ``sendError`` responses: status, line and the text of
  the condition of the ``if`` that holds it) and ``states`` (the names the model gave to the states of the screen, one
  ``{claim, name, description}`` per claim of the ledger that is not refuted, in the order of the ids; ``[]`` until a
  state is accepted: see ``with_states``). A form is identified by its ``name`` or by ``form@L<line>``
  (``fe_markup.Form.key``).
* ``navigation.json`` and ``navigation.graphml``: the screens and the ``NAVIGATES`` edges with their kind and line
  (the first occurrence of each pair, as in the layer). A self link is in neither.
* ``fields.csv``: ``screen,form,field,type,required,maxlength,pattern,line``, one row per ``(screen, form, field)``
  (the first control with a name stays), sorted by that key; a control outside every form has an empty ``form``; a
  name with a JSP expression is a pattern (``art_*``); a control without a name has no row.
* ``validation-rules.json``: one entry per form whose ``onsubmit`` calls a function that the page can see. The
  handler is found with ``fe_script.handler_function`` among the functions of the scripts of the page. The scripts
  of a page run in the order of the document, as a browser runs them: its inline blocks and its ``<script src>`` are
  ordered by line, and of two declarations of one name (a function, or a constant) the LAST one wins, whether it is in
  a block or in an included script (a file included twice counts where it is included last). Inside one script the
  reader keeps the first function of a name and an arity, so that limit stays. The handler entry holds its
  conditions (the ``if`` texts with their line) and the constants it reads; ``calls`` holds the same for each
  function the handler calls, ONE level down (a function that no script of the page declares has no entry; the
  handler itself is not repeated). The constants are resolved on every script of the page, not only on the script of
  the function: a top-level ``var`` with a number or a string (a boolean is not one), minus the names that the
  function declares itself (``fe_script.Function.identifiers``).
* ``extraction-report.json`` (DP04b-8): the figures of the layer, ``unresolved_handlers`` (the forms with an
  ``onsubmit`` that calls a function that no script read of the page declares: they have no entry in
  ``validation-rules.json``; a handler that calls nothing, like ``return false``, is not one) and the declaration
  that the runtime half of the spec (``as-is/fe/aria/``, ``tokens.json``) was not produced.

Which files are read (DP04b-2): the rows of ``inventory.inventory_rows(snapshot, repo, {})`` with language ``jsp``,
``html`` or ``javascript``, read with ``RepoSnapshot.read_text``; the language ``typescript`` and the extensions of
``FRONTEND_ONLY_EXTENSIONS`` are only inventoried (they go to the frontier as ``language-inventory-only:<ext>``). A
file that is not UTF-8 text (``non-utf8``, ``binary``, a link, a submodule) is a ``partial-parse`` with reason
``not-utf8``: there is no fallback to ISO-8859-1 (a legacy JSP in that charset is reported, not guessed).

The command refuses in this order (DP04b-9): gate, settings, layers, the ledger, checkouts. Exit statuses are those of
``cli_frontend``. It reads the ledger only for the states of ``screens.json``: a second run does not lose the states that
``apply`` has accepted since the first (``cli_frontend`` renders the same file after an ``apply`` of the phase).
"""
from __future__ import annotations

import copy
import json
import posixpath
import re
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from xml.sax.saxutils import escape, quoteattr

from .fe_graph import (
    FRONTEND_ONLY_EXTENSIONS,
    PAGE_LANGUAGES,
    SCRIPT_LANGUAGE,
    FrontendFile,
    LayerResult,
    _PageIndex,
    _script_file,
    _ScriptIndex,
    build_layer,
    function_id,
    read_frontend_file,
    resolve_target,
    screen_id,
)
from .fe_script import Constant, Function, handler_function
from .graph import LAYER_ORDER, Node, _csv_bytes, merge_layers, read_layer, write_layer
from .inventory import inventory_rows
from .repos import RepoError
from .scan import ScanEnvironmentError, ScanRefused, _claims_last_rev, _gate, _open, _settings, _targets
from .spans import repo_source
from .writer import refresh_manifest

__all__ = [
    "EXTRACTOR",
    "EXTRACTOR_VERSION",
    "ExtractRun",
    "FIELDS_PATH",
    "FIELD_COLUMNS",
    "FRONTIER_COLUMNS",
    "FRONTIER_HEADER",
    "FRONTIER_PATH",
    "GRAPHML_PATH",
    "NAVIGATION_PATH",
    "NOT_PRODUCED",
    "REPORT_PATH",
    "RUNTIME_LAYER",
    "SCREENS_PATH",
    "VALIDATION_PATH",
    "extract",
    "fields_bytes",
    "fields_rows",
    "frontend_files",
    "json_bytes",
    "name_key",
    "navigation_document",
    "navigation_graphml",
    "report_document",
    "screens_document",
    "state_claims",
    "state_of",
    "summary_line",
    "validation_document",
    "with_states",
]

EXTRACTOR = "frontend-static"
EXTRACTOR_VERSION = "1.0"
SCHEMA_VERSION = 1

SCREENS_PATH = "as-is/fe/screens.json"
NAVIGATION_PATH = "as-is/fe/navigation.json"
GRAPHML_PATH = "as-is/fe/navigation.graphml"
FIELDS_PATH = "as-is/fe/fields.csv"
VALIDATION_PATH = "as-is/fe/validation-rules.json"
REPORT_PATH = "as-is/fe/extraction-report.json"
FRONTIER_PATH = "as-is/graph/layers/frontend.frontier.csv"
FRONTIER_COLUMNS = ("node", "reason", "evidence")
FRONTIER_HEADER = ",".join(FRONTIER_COLUMNS) + "\n"
FIELD_COLUMNS = ("screen", "form", "field", "type", "required", "maxlength", "pattern", "line")
NOT_PRODUCED = ("as-is/fe/aria/", "as-is/fe/tokens.json")
RUNTIME_LAYER = "not run: static analysis only"

_LAYER = "frontend"
_LAYERS_DIR = "as-is/graph/layers"
_LAYER_NODES_PATH = f"{_LAYERS_DIR}/{_LAYER}.nodes.csv"
_LAYER_EDGES_PATH = f"{_LAYERS_DIR}/{_LAYER}.edges.csv"
_GRAPH_NODES_PATH = "as-is/graph/nodes.csv"
_GRAPH_EDGES_PATH = "as-is/graph/edges.csv"
_GRAPHML_NS = "http://graphml.graphdrawing.org/xmlns"
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_GRAPHML_KEYS = (
    ("name", "node", "string"), ("repo", "node", "string"), ("path", "node", "string"),
    ("kind", "edge", "string"), ("line", "edge", "int"),
)  # fmt: skip

_Files = Sequence[FrontendFile]


@dataclass
class ExtractRun:
    """What ``extract`` did: the paths written (relative to the project root), the warnings and the one-line summary."""

    written: list[str]
    warnings: list[str] = field(default_factory=list)
    summary: str = ""


# -- serialization ---------------------------------------------------------------------------------------------------


def json_bytes(document: Any) -> bytes:
    """``document`` as UTF-8 JSON: sorted keys, two-space indent, no ASCII escapes, LF and one final line break."""
    return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def fields_bytes(rows: Iterable[tuple]) -> bytes:
    """The header of ``FIELD_COLUMNS`` and ``rows`` as UTF-8 CSV with LF line ends."""
    return _csv_bytes(FIELD_COLUMNS, list(rows))


# -- the files of the perimeter --------------------------------------------------------------------------------------


def _by_path(files: _Files) -> dict[tuple[str, str], FrontendFile]:
    """The files by ``(repo, path)``; of two files with one key the first in the order of ``(repo, path)`` wins.

    This is the rule of ``fe_graph._unique``, which ``build_layer`` applies: the documents must describe the files
    that the layer describes. Keep the two equal (``test_the_first_file_with_a_path_wins_in_every_document``)."""
    found: dict[tuple[str, str], FrontendFile] = {}
    for file in sorted(files, key=lambda item: (item.repo, item.path)):
        found.setdefault((file.repo, file.path), file)
    return found


def _pages(by_path: Mapping[tuple[str, str], FrontendFile]) -> list[FrontendFile]:
    """The pages (``jsp`` and ``html``), ordered by the id of their screen."""
    pages = [file for file in by_path.values() if file.language in PAGE_LANGUAGES]
    return sorted(pages, key=lambda file: screen_id(file.repo, file.path))


def frontend_files(snapshot: Any, repo: str, rows: Iterable[Mapping[str, Any]]) -> list[FrontendFile]:
    """The frontend files among the ``inventory_rows`` of one repo, read from ``snapshot`` (DP04b-2).

    ``snapshot`` needs ``read_text(path)``. A page or a script (language ``jsp``, ``html``, ``javascript``) is read
    only when its ``content`` is ``text``; any other content gives a file with no text, which ``build_layer`` reports
    as ``partial-parse`` (``not-utf8``) and which is never read. The language ``typescript`` and the extensions of
    ``FRONTEND_ONLY_EXTENSIONS`` (language ``None`` in the inventory) give a file that is only inventoried. Every other
    row is not a frontend file.
    """
    found: list[FrontendFile] = []
    for row in rows:
        path, language = row["path"], row["language"]
        if language in (*PAGE_LANGUAGES, SCRIPT_LANGUAGE):
            text = snapshot.read_text(path) if row["content"] == "text" else None
            found.append(read_frontend_file(repo, path, language, text))
        elif language == "typescript" or (
            language is None and posixpath.splitext(path)[1].lower() in FRONTEND_ONLY_EXTENSIONS
        ):
            found.append(read_frontend_file(repo, path, language, None))
    return found


# -- screens.json ----------------------------------------------------------------------------------------------------


def _link_screen(file: FrontendFile, target: str, page_keys: set[tuple[str, str]], index: _PageIndex) -> str | None:
    def find_page(path: str) -> str | None:  # a target that begins with a JSP expression: the page that ends so
        found = index.find(file.repo, path)
        return found.path if found is not None else None

    resolved = resolve_target(file.path, target, find_page)
    return screen_id(file.repo, resolved) if resolved is not None and (file.repo, resolved) in page_keys else None


def _screen_entry(
    file: FrontendFile, page_keys: set[tuple[str, str]], result: LayerResult, index: _PageIndex
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": screen_id(file.repo, file.path),
        "repo": file.repo,
        "path": file.path,
        "title": None,
        "read_error": file.error,
        "forms": [],
        "links": [],
        "scripts": [repo_source(repo, path) for repo, path in result.includes.get((file.repo, file.path), ())],
        "errors": [],
        "states": [],
    }
    page = file.page
    if page is not None:
        entry["title"] = page.title
        entry["forms"] = [
            {
                "key": form.key, "action": form.action, "method": form.method,
                "onsubmit": form.onsubmit, "line": form.line,
            }
            for form in page.forms
        ]
        entry["links"] = [
            {
                "target": link.target, "kind": link.kind, "line": link.line,
                "screen": _link_screen(file, link.target, page_keys, index),
            }
            for link in page.links
        ]
        entry["errors"] = [
            {"status": error.status, "line": error.line, "condition": error.condition} for error in page.errors
        ]
    return entry


def screens_document(
    files: _Files, result: LayerResult, claims: Mapping[str, Mapping[str, Any]] | None = None
) -> dict[str, Any]:
    """``screens.json``: ``{"screens": [...]}``, one entry per page, in the order of the ids of the screens.

    ``claims`` are the last revisions of the ledger (``scan._claims_last_rev``): the ``states`` of the screens are the
    ones they name (``with_states``). Without them no screen has a state.
    """
    by_path = _by_path(files)
    pages = _pages(by_path)
    page_keys = {(file.repo, file.path) for file in pages}
    index = _PageIndex(by_path)
    document = {"screens": [_screen_entry(file, page_keys, result, index) for file in pages]}
    return with_states(document, claims or {})


# -- the states of the screens (DP04b-12) -----------------------------------------------------------------------------


def name_key(name: str) -> str:
    """A name as the ledger compares the names of the states of one screen: blanks collapsed, case ignored."""
    return " ".join(name.split()).casefold()


def state_of(claim: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(screen, name key)`` of a claim that names a state of a screen (DP04b-12), else ``None``: a ``design-recovery``
    claim that is not refuted, has no ``behavior`` and one screen in its scope, with the statement ``<name>: <text>``."""
    scope, statement = claim.get("scope"), claim.get("statement")
    screens = scope.get("screens") if isinstance(scope, dict) else None
    if claim.get("kind") != "design-recovery" or claim.get("status") == "refuted" or "behavior" in claim:
        return None
    if not (isinstance(screens, list) and len(screens) == 1 and isinstance(screens[0], str)):
        return None
    return (screens[0], name_key(statement.partition(":")[0])) if isinstance(statement, str) and ":" in statement else None


def state_claims(claims: Mapping[str, Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The last revisions among ``claims`` that name a state of a screen (``state_of``), ordered by id."""
    return sorted((claim for claim in claims.values() if state_of(claim) is not None), key=lambda claim: claim["id"])


def with_states(document: dict[str, Any], claims: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Set the ``states`` of every screen of ``document`` (``{"screens": [...]}``) from the claims of the ledger, and
    return ``document``: ``{claim, name, description}`` for each state claim of the screen (the id of the screen without
    ``SC:`` is the one in the scope of the claim), in the order of the claim ids. The old ``states`` are replaced.

    It is the one place that writes them: ``frontend-extract`` gets them through ``screens_document``, and the render
    that follows an ``apply`` of the phase calls it on the file that is already there, so the two give the same bytes.
    """
    found: dict[str, list[dict[str, str]]] = {}
    for claim in state_claims(claims):
        name, _, description = claim["statement"].partition(":")
        found.setdefault(claim["scope"]["screens"][0], []).append(
            {"claim": claim["id"], "name": " ".join(name.split()), "description": " ".join(description.split())}
        )
    for screen in document["screens"]:
        screen["states"] = found.get(screen["id"].removeprefix("SC:"), [])
    return document


# -- navigation.json and navigation.graphml ---------------------------------------------------------------------------


def navigation_document(result: LayerResult) -> dict[str, Any]:
    """``navigation.json``: the screens and the ``NAVIGATES`` edges, each with its kind and the line of its evidence."""
    return {
        "screens": [
            {"id": node.id, "name": node.name, "repo": node.repo, "path": node.path}
            for node in result.nodes
            if node.kind == "screen"
        ],
        "edges": [{"src": src, "dst": dst, "kind": kind, "line": line} for src, dst, kind, line in result.links],
    }


def _xml_text(text: str) -> str:
    """``text`` without the characters that XML 1.0 does not allow (a control character other than tab, line feed and
    carriage return, a lone surrogate, U+FFFE and U+FFFF): git accepts them in a path, a parser does not."""
    return _NOT_XML.sub("", text)


def navigation_graphml(result: LayerResult) -> str:
    """``navigation.graphml``: the same graph as ``navigation.json``, a directed GraphML with the nodes ordered by id
    and the edges by ``(src, dst)``. A character that XML 1.0 does not allow in a path or a name is left out."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f'<graphml xmlns="{_GRAPHML_NS}">']
    lines += [
        f'  <key id="{name}" for="{domain}" attr.name="{name}" attr.type="{kind}"/>'
        for name, domain, kind in _GRAPHML_KEYS
    ]
    lines.append('  <graph id="navigation" edgedefault="directed">')
    for node in result.nodes:
        if node.kind != "screen":
            continue
        lines.append(f"    <node id={quoteattr(_xml_text(node.id))}>")
        lines += [
            f'      <data key="{key}">{escape(_xml_text(value))}</data>'
            for key, value in (("name", node.name), ("repo", node.repo), ("path", node.path))
        ]
        lines.append("    </node>")
    for src, dst, kind, line in result.links:
        lines.append(f"    <edge source={quoteattr(_xml_text(src))} target={quoteattr(_xml_text(dst))}>")
        lines.append(f'      <data key="kind">{escape(kind)}</data>')
        lines.append(f'      <data key="line">{line}</data>')
        lines.append("    </edge>")
    lines += ["  </graph>", "</graphml>"]
    return "\n".join(lines) + "\n"


# -- fields.csv ------------------------------------------------------------------------------------------------------


def fields_rows(files: _Files) -> list[tuple]:
    """The rows of ``fields.csv`` (columns ``FIELD_COLUMNS``): one per ``(screen, form, field)``, the first control with
    that name in the page, sorted by the key. ``required`` is ``true`` or ``false``; ``maxlength`` and ``pattern`` are
    empty when the control has none."""
    rows: dict[tuple[str, str, str], tuple] = {}
    for file in _pages(_by_path(files)):
        if file.page is None:
            continue
        screen = screen_id(file.repo, file.path)
        for control in file.page.fields:
            key = (screen, control.form or "", control.name)
            rows.setdefault(key, (
                *key, control.type, "true" if control.required else "false",
                "" if control.maxlength is None else control.maxlength, control.pattern or "", control.line,
            ))  # fmt: skip
    return [rows[key] for key in sorted(rows)]


# -- validation-rules.json -------------------------------------------------------------------------------------------


class _PageScripts:
    """What the scripts of one page declare, in the order of the document: the inline blocks and the ``<script src>``
    of the page ordered by line, each declaration with the line of its block (an included script has the line of its
    tag). A browser runs them in that order, so of two declarations of one name (a function, a constant) the LAST one
    wins; a script included twice counts where it is included last."""

    def __init__(
        self, page: FrontendFile, by_path: Mapping[tuple[str, str], FrontendFile], index: _ScriptIndex,
        includes: Mapping[tuple[str, str], Any],
    ) -> None:
        events: list[tuple[int, int, FrontendFile, Function | Constant]] = []
        for script in page.scripts:  # the blocks: a declaration is at its own line of the page
            for declaration in (*script.functions, *script.constants):
                events.append((declaration.line, declaration.line, page, declaration))
        references = page.page.scripts if page.page is not None and (page.repo, page.path) in includes else ()
        for reference in references:
            included = _script_file(page, reference.src, by_path, index)  # the resolution of ``fe_graph.scripts_of``
            for script in included.scripts if included is not None else ():
                for declaration in (*script.functions, *script.constants):
                    events.append((reference.line, declaration.line, included, declaration))
        self.functions: dict[str, tuple[FrontendFile, Function]] = {}
        self.constants: dict[str, tuple[FrontendFile, Constant]] = {}
        for _position, _line, owner, declaration in sorted(events, key=lambda event: event[:2]):
            if isinstance(declaration, Function):
                self.functions[declaration.name] = (owner, declaration)
            else:
                self.constants[declaration.name] = (owner, declaration)

    def entry(self, owner: FrontendFile, function: Function) -> dict[str, Any]:
        """A function with its conditions and the constants it reads (``Function.identifiers`` against the constants
        of every script of the page)."""
        constants = []
        for name in function.identifiers:
            declared = self.constants.get(name)
            if declared is not None:
                where, constant = declared
                constants.append({
                    "name": constant.name, "value": constant.value,
                    "path": repo_source(where.repo, where.path), "line": constant.line,
                })  # fmt: skip
        return {
            "id": function_id(owner.repo, owner.path, function.name, function.arity),
            "name": function.name,
            "arity": function.arity,
            "path": repo_source(owner.repo, owner.path),
            "line": function.line,
            "end_line": function.end_line,
            "conditions": [{"line": condition.line, "text": condition.text} for condition in function.conditions],
            "constants": constants,
        }


def _validation(files: _Files, result: LayerResult) -> tuple[list[dict[str, Any]], int]:
    """The entries of ``validation-rules.json`` and the number of forms whose handler is not found."""
    by_path = _by_path(files)
    index = _ScriptIndex(by_path)
    forms: list[dict[str, Any]] = []
    unresolved = 0
    for page in _pages(by_path):
        if page.page is None:
            continue
        scripts: _PageScripts | None = None
        for form in page.page.forms:
            name = handler_function(form.onsubmit)
            if name is None:  # no handler, or one that calls nothing (``return false``): nothing to look for
                continue
            if scripts is None:
                scripts = _PageScripts(page, by_path, index, result.includes)
            found = scripts.functions.get(name)
            if found is None:
                unresolved += 1
                continue
            handler = scripts.entry(*found)
            handler["calls"] = [
                scripts.entry(*scripts.functions[callee])
                for callee in found[1].calls
                if callee in scripts.functions and scripts.functions[callee][1] is not found[1]
            ]
            forms.append({
                "screen": screen_id(page.repo, page.path), "form": form.key, "line": form.line,
                "onsubmit": form.onsubmit, "handler": handler,
            })  # fmt: skip
    return forms, unresolved


def validation_document(files: _Files, result: LayerResult) -> dict[str, Any]:
    """``validation-rules.json``: ``{"forms": [...]}``, one entry per form with an ``onsubmit`` handler that is a
    function of the scripts of its page, in the order of the screens and then of the forms (see the module
    docstring)."""
    return {"forms": _validation(files, result)[0]}


# -- extraction-report.json ------------------------------------------------------------------------------------------


def report_document(files: _Files, result: LayerResult) -> dict[str, Any]:
    """``extraction-report.json`` (DP04b-8): the counts of the layer, ``unresolved_handlers``, what was not produced
    and why."""
    return {
        "schema_version": SCHEMA_VERSION,
        **copy.deepcopy(result.counts),
        "unresolved_handlers": _validation(files, result)[1],
        "not_produced": list(NOT_PRODUCED),
        "runtime_layer": RUNTIME_LAYER,
    }


def _total(counts: Mapping[str, object], key: str) -> int:
    value = counts[key]
    return sum(value.values()) if isinstance(value, dict) else 0


def summary_line(result: LayerResult) -> str:
    """The one line that the command prints after the paths it wrote."""
    counts = result.counts
    return (
        f"frontend: {counts['screens']} screens, {counts['functions']} functions; "
        f"{counts['navigates']} NAVIGATES, {counts['consumes']} CONSUMES; "
        f"frontier {len(result.frontier)} ({counts['unresolved_calls']} unresolved calls, "
        f"{_total(counts, 'partial_parse')} partial parse, {_total(counts, 'language_inventory_only')} inventory only)"
    )


# -- the command -----------------------------------------------------------------------------------------------------


def _read_layers(asis_dir: Path) -> tuple[list[Node], bool]:
    """Read every layer but ``frontend`` (this command writes it) and return the ``EP:`` nodes of the backend layer and
    whether that layer exists. Reading them all now means that a damaged layer stops the run before anything is
    written, and not at the merge.

    Raises:
        ScanEnvironmentError: the ``scan`` layer is missing (neither of its two files).
        ScanRefused: a layer is incomplete or malformed.
    """
    base = asis_dir / "graph" / "layers"
    if not any((base / f"scan.{part}.csv").is_file() for part in ("nodes", "edges")):
        raise ScanEnvironmentError("the scan layer of the graph is missing: run `scan` first")
    endpoints: list[Node] = []
    backend_present = any((base / f"backend.{part}.csv").is_file() for part in ("nodes", "edges"))
    for name in LAYER_ORDER:
        if name == _LAYER:
            continue
        try:
            nodes, _edges = read_layer(asis_dir, name)
        except (ValueError, UnicodeDecodeError, OSError) as exc:
            raise ScanRefused(str(exc)) from exc
        if name == "backend":
            endpoints = [node for node in nodes if node.kind == "endpoint"]
    return endpoints, backend_present


def _read_perimeter(root: Path, cfg: dict[str, str], targets: list) -> list[FrontendFile]:
    """Every frontend file of every granted and pinned repo, read at its pin."""
    files: list[FrontendFile] = []
    with ExitStack() as stack:
        snapshots = [(target, _open(stack, root, cfg, target)) for target in targets]
        for target, snapshot in snapshots:
            try:
                files += frontend_files(snapshot, target.id, inventory_rows(snapshot, target.id, {}))
            except RepoError as exc:
                raise ScanEnvironmentError(f"repo {target.id}: {' '.join(str(exc).split())}") from exc
    return files


def _rendered(files: _Files, result: LayerResult, claims: Mapping[str, Mapping[str, Any]]) -> dict[str, bytes]:
    """The bytes of the frontier and of the six files of ``as-is/fe/``, by path, in the order they are written."""
    return {
        FRONTIER_PATH: _csv_bytes(FRONTIER_COLUMNS, list(result.frontier)),
        SCREENS_PATH: json_bytes(screens_document(files, result, claims)),
        NAVIGATION_PATH: json_bytes(navigation_document(result)),
        GRAPHML_PATH: navigation_graphml(result).encode("utf-8"),
        FIELDS_PATH: fields_bytes(fields_rows(files)),
        VALIDATION_PATH: json_bytes(validation_document(files, result)),
        REPORT_PATH: json_bytes(report_document(files, result)),
    }


def _write(root: Path, result: LayerResult, rendered: Mapping[str, bytes]) -> list[str]:
    """Write the layer, the frontier and the files; merge the layers; refresh the manifest (once)."""
    try:
        write_layer(root / "as-is", _LAYER, result.nodes, result.edges)
        for rel, data in rendered.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
    except OSError as exc:
        raise ScanRefused(f"cannot write the outputs of the frontend phase: {exc}") from exc
    try:
        merge_layers(root / "as-is")
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        raise ScanRefused(str(exc)) from exc
    try:
        refresh_manifest(root, extractor_versions={EXTRACTOR: EXTRACTOR_VERSION})
    except ValueError as exc:
        raise ScanRefused(f"the manifest cannot be refreshed: {exc}") from exc
    return [_LAYER_NODES_PATH, _LAYER_EDGES_PATH, *rendered, _GRAPH_NODES_PATH, _GRAPH_EDGES_PATH]


def extract(
    project_root: Path | str, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None
) -> ExtractRun:
    """Run phase 4, the deterministic half: read the frontend of the perimeter and write the layer and the files.

    Gate and settings as for ``scan`` (only ``access: granted`` repos with a ``commit_pin`` are read, from git objects
    at the pin). The ``scan`` layer must exist; the ``backend`` layer is optional, and without it every call of the
    client goes to the frontier (a warning says so). The ledger is read, never written: the states of the screens in
    ``screens.json`` come from its claims. Nothing is written if the gate, a setting, a layer, the ledger or a checkout
    fails.

    From the first write on, a failure (a file that cannot be written, layers that cannot be merged, a manifest that
    cannot be refreshed) leaves what was written so far, in this order: the ``frontend`` layer, the frontier, the six
    files of ``as-is/fe/``, the merged graph and last the manifest, which is refreshed once with the extractor
    version. Nothing is rolled back; running ``frontend-extract`` again rewrites everything and gives the same bytes.

    Returns:
        The paths written (the manifest is refreshed but not listed), the warnings (the violations of the project that
        do not stop the run, and a missing ``backend`` layer) and the summary line.

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, a layer is incomplete or malformed, the ledger
            cannot be read, no repo is granted and pinned, or the outputs cannot be written, merged or recorded in the
            manifest.
        ScanEnvironmentError: the ``scan`` layer is missing, git is missing, or a checkout is missing or does not
            hold its pin.
    """
    root = Path(project_root)
    warnings = _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    endpoints, backend_present = _read_layers(root / "as-is")
    claims = _claims_last_rev(root)  # for the states of the screens: apply puts them in the ledger, not this command
    if not backend_present:
        warnings.append(
            "the backend layer of the graph is missing: every call of the client goes to the frontier "
            "(run `backend-extract` first)"
        )
    targets, _unscanned = _targets(root)
    if not targets:
        raise ScanRefused("no repo of perimeter.repos in the landscape is granted and pinned: nothing to extract")
    files = _read_perimeter(root, cfg, targets)
    result = build_layer(files, endpoints)
    written = _write(root, result, _rendered(files, result, claims))
    return ExtractRun(written, warnings, summary_line(result))
