"""Phase 4, the LLM half (plan 04b): ``prepare`` builds one egress-guarded payload per purchased slice of the frontend.

The model reads payloads and nothing else (invariants 3 and 7). In phase 4 it derives the validation rules of the
client, proposes a ``conflict_group`` when a rule of the client contradicts a rule of the server, judges the declared
claims on the screens and names the states of the screens (DP04b-12). ``prepare`` is ``frontend-prepare``: for each
slice that holds pages or scripts it builds ONE payload (DP04b-13) of three blocks, and a fourth thing outside it:

1. ``as-is/fe/validation-rules.json#<slice>``, a ``doc`` source: the entries of ``validation-rules.json`` of the screens
   the slice reaches, with the constants of each function as a map name -> value (``_context_form``: see below);
2. ``as-is/claims.jsonl#server-rules``, a ``doc`` source: the rules of the server that those screens reach, as id,
   statement, given, when and then. They are the last-revision ``design-recovery`` claims with a ``behavior.given``
   that are not refuted, are not the rules of another phase (``behavior.phase`` absent or ``backend``) and hold a
   fact on a file of a Java module that a screen the slice reaches imports (``IMPORTS`` edges of phase 1: a page that
   reaches the server by a URL and imports no Java class brings no rule, and ``frontend-prepare`` says so);
3. the JSP, HTML and JavaScript files of the slice (role ``code``, text): the only ``sources`` of ``args.json``, hence
   the only files a citation may name. The two blocks above are context: ``bridge_common.check_citation`` reads only
   ``@<repo>/<path>``;
4. outside the payload, through ``_guarded_declared``: the declared claims that touch the slice (``declared_for``).

What a slice reaches (DP04b-13). The screens a slice reaches are its pages plus the pages, of any slice, that include one
of its scripts (the ``<script src>`` of the page, resolved by ``fe_graph``: the ``scripts`` of ``screens.json``): a script
is run by the pages that include it, and the slice that bought only the scripts must see them. ``args.json`` lists those
screens in ``screens`` (``frontend-ingest`` takes them in ``rule.screens`` and ``state.screen``). The rules of the server
and the entries of validation follow the screens, not the files of the slice; but the model sees the CODE only of the files
it bought: an entry shows the conditions and the constants only of the functions that are in a file of the slice, and a
function of any other file is its ``id`` and the note ``outside the bought slices`` (``OUTSIDE_NOTE``), with no condition,
no constant and, for a handler, nothing of what it calls. The value of a constant declared in another file, even one that a
function of the slice uses, is that note too (its name stays), and the ``onsubmit`` text of a page that is not in the
slice is left out.

Everything goes through ``egress.build_payload`` (redacted, refused if a personal datum is left, logged) and all the
payloads are built before any file is written, so a blocked payload leaves nothing on disk (the log line it leaves
says ``blocked``). ``prepare`` writes ``as-is/.work/frontend/args.json`` and one ``<slice>.payload.md`` per slice
(``payload_path`` is absolute, ruling R53). The estimate is its own: one agent per slice, as phase 6 counts one per
tree. The lines ``frontend-prepare`` prints are those of phase 3 (``summary_lines``): ``estimates`` carries the count; then
one line for each slice with the rules of the server it carries (``server_rule_lines``), the ``notes`` of ``PrepareRun`` (the
secrets redacted in tags) and, on stderr, its ``warnings``: a slice whose screens have forms (every form of ``screens.json``,
with an ``onsubmit`` or not: the model can derive rules from the fields of any) and that reaches no rule of the server.

Six things keep the egress filter honest here (invariant 3), and each has a test:

* The filter reads a value by the NAME of its key (``*_PASSWORD``, ``*_TOKEN``...). A constant of a handler written as
  ``{"name": "DB_PASSWORD", "value": "..."}`` would give it the next key, not the value: so the block shows the
  constants as ``{"DB_PASSWORD": "..."}`` (and their path and line, that the model reads in the code, are left out).
  The block has the language ``CONTEXT_LANGUAGE``: not ``None`` (an unknown language redacts an unquoted number of four
  digits under such a name, a limit of the form) and not ``json`` (it would shape a list of conditions into
  ``‹VALUES›``).
* A condition is code, and the block is not read as code: a list of names or a table of records written in an ``if``
  would stay in the clear, while the same line in the page becomes ``‹VALUES›``. So the ``text`` of every condition goes
  through ``redact(..., language="javascript")`` before it enters the block (``CONDITION_LANGUAGE``).
* The filter also reads a string that holds ``password``, ``token``, ``secret``... and is followed by a comma as the key
  of a pair (``"<key>", "<value>"``), and redacts the next token: a handler ``controllaPassword`` would take the key
  after ``name``, and a form ``secretForm`` the key after ``form``. The keys of the block are sorted, so the entry is
  shaped to leave no such string before a comma: a function shows no ``path`` (it is in its ``id``, and ``name`` is the
  last key), and the entry shows the screen and the form in ONE string, ``SC:@<repo>/<path>#<form>``, under ``screen``
  (the last key). The ``id`` of a function ends in ``/<arity>``, which no key can end with. A limit that stays, with
  no leak: a constant whose string value holds one of the words, followed by another constant, still takes the name of
  that constant.
* The conditions are redacted before ``build_payload`` sees the block, with ONE ``ValueNumbering`` for the block of a
  slice (two different e-mail addresses in two conditions are ``‹EMAIL#1›`` and ``‹EMAIL#2›``). Two limits stay, with no
  leak: ``egress-log.jsonl`` counts only what ``build_payload`` redacts, not what the conditions had already lost (a
  table, an address), because ``build_payload`` takes no numbering and sees the text with the placeholders in it; and
  the numbers of the block are its own, so a ``‹EMAIL#1›`` of the block and one of a source can be two different values.
* The inventory calls an HTML page ``html``, which ``egress_embedded.EMBEDDED_LANGUAGES`` does not read: a table of data
  in its ``<script>`` would go out as it is. The payload gives the filter ``jsp`` for those files
  (``PAYLOAD_LANGUAGE``), the same markup with the same scripts. At ``ingest`` ``bridge_common.CitedSources`` reads the
  cited file again with the same mapping, so the quote of the model is checked against the text the model saw (a quote
  that includes a line the filter shaped as ``‹VALUES›`` is found).
* The filter does not read three tags of a page that name a secret by the value of an attribute: ``<c:set var="dbPassword"
  value="...">`` (also with the value as the body), ``<jsp:setProperty property="password" value="...">`` and ``<meta
  name="api-key" content="...">``. A TEMPORARY defence of this phase, to be removed when ``egress`` covers these forms:
  ``redact_tags`` replaces the value with ``‹SECRET#n›`` (the numbers are its own) in the text of the pages before
  ``build_payload`` sees it, with the list of names of ``egress`` (``_SECRET_KEYWORD``) and its minimum length of a
  secret, and the count is the second line of the egress log of the slice (``TAGS_PROMPT``) and a ``note:`` of the
  command. At ``ingest`` the page is read again without it, so a quote on one of those lines may be dropped: the safe side.
  Its limits (each one pinned by a test): the prefix of the ``c:set`` is ``c`` (``<core:set>`` is not read), the
  attributes want quotes (``<meta name=token content=abc>`` is not read), and a ``<meta property="api-key">`` (the Open
  Graph form) names no secret here, because the name is ``name``.

The command needs the output of ``frontend-extract``: ``as-is/fe/screens.json``, ``as-is/fe/validation-rules.json``
and the ``frontend`` layer of the graph (the screens, the entries of the pages and the endpoints they consume).
The helpers of ``bridge``, ``bridge_common`` and ``scan`` keep the names they have today (DP04b-14): a rename in lane A
must break this module in the open. ``_guarded_declared`` is copied, not imported, because it carries the name of
this phase's prompt.

The other half, ``ingest`` (the check of the result of the workflow, Task 11), is in ``bridge_frontend_ingest``: this file
would pass 800 lines. ``bridge_frontend.ingest`` and ``bridge_frontend.IngestRun`` are loaded from there on first use (a
module ``__getattr__``), because ``bridge_frontend_ingest`` imports this module and an import at the top would be a circle.
"""
from __future__ import annotations

import json
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Set as AbstractSet
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .bridge import _area, _selected_slices, _sources_of, payload_file_name, summary_lines
from .bridge_common import PhaseBridge, read_json, read_rows, split_slice, utc_now
from .capabilities import read_facts, rule_claims
from .config import interaction_language, usd_per_mtok
from .egress import (
    EGRESS_LOG, PayloadSource, ValueNumbering, _MIN_SECRET_LENGTH, _SECRET_KEYWORD, _append_log, _utc_stamp, build_payload,
    redact,
)
from .fe_graph import PAGE_LANGUAGES, SCRIPT_LANGUAGE
from .fe_outputs import SCREENS_PATH, VALIDATION_PATH, json_bytes
from .graph import Edge, read_layer
from .inventory import INVENTORY_PATH
from .render_slices import _fixed
from .repos import RepoError, RepoSnapshot
from .rules import CLAIMS_PATH
from .scan import ScanEnvironmentError, ScanRefused, _claims_last_rev, _gate, _open, _settings, _targets
from .slices import estimate_cost, tokens_with_agent_context
from .spans import split_repo_source

if TYPE_CHECKING:
    from .bridge_frontend_ingest import IngestRun, ingest

__all__ = [
    "AGENTS_PER_SLICE", "DECLARED_PROMPT", "FRONTEND", "IngestRun", "OUTSIDE_NOTE", "PROMPT_NAME", "PROMPT_VERSION",
    "PrepareRun", "Reach", "TAGS_PROMPT", "declared_for", "ingest", "is_server_rule", "prepare", "redact_tags",
    "server_rule_lines", "server_rules", "summary_lines",
]

PHASE = "frontend"
PROMPT_NAME = "frontend-rules"
PROMPT_VERSION = "1.0"
DECLARED_PROMPT = f"{PROMPT_NAME}:declared"  # the egress-log name of the declared statements
TAGS_PROMPT = f"{PROMPT_NAME}:tags"  # the egress-log name of the secrets of tags redacted before the filter
OUTSIDE_NOTE = "outside the bought slices"  # what a function of a file that is not in the slice shows besides its id
DECLARED_TOPICS = frozenset({"architecture", "risk", "history"})
JUDGED_STATUSES = frozenset({"declared", "confirmed", "refuted"})
SERVER_PHASE = "backend"  # the ``behavior.phase`` of a rule of the server, when a claim has one (DP04b-11)
CODE_LANGUAGES = (*PAGE_LANGUAGES, SCRIPT_LANGUAGE)
AGENTS_PER_SLICE = 1  # phase 3 counts two per slice (extract, critique); the frontend has one pass
USD_PLACES = 4
RULES_SOURCE = f"{CLAIMS_PATH}#server-rules"
REASON_NO_FILES = "no page or script in the slice: nothing for the model to read"
CONTEXT_LANGUAGE = "markdown"  # a language that is neither an unquoted-secret one nor an embedded-data one (see above)
CONDITION_LANGUAGE = "javascript"  # the language the text of a condition is redacted in (it is code, see above)
PAYLOAD_LANGUAGE = {"html": "jsp"}  # the language the egress filter is given for a file, by the one of the inventory
PAGE_FILTER_LANGUAGE = "jsp"  # the language of a page (``.jsp`` or ``.html``) when the filter reads it

# Built once (as ``bridge.BACKEND``): patching a constant later does not change FRONTEND. The work folder and the path
# of ``args.json`` are ``FRONTEND.work_dir`` and ``FRONTEND.args_path``, not a second spelling of them.
FRONTEND = PhaseBridge(
    phase=PHASE, work_dir="as-is/.work/frontend/", prompt_name=PROMPT_NAME, prompt_version=PROMPT_VERSION,
    rules_path=VALIDATION_PATH, extractor="regex+llm", extractor_version="1.0", method="static-read", area_of=_area,
)


@dataclass(frozen=True)
class PrepareRun:
    """What ``prepare`` did: the path of ``args.json`` and the document written there (the same JSON, parsed), the
    ``note:`` lines (stdout) and the ``warning:`` lines (stderr) that the command prints after the estimate."""

    path: Path
    args: dict[str, Any]
    notes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Reach:
    """What a sent slice shows of the frontend: the ids of the screens it reaches without ``SC:`` (``@<repo>/<path>``: its
    pages and the pages that include its scripts) and the ``EP:`` ids of the endpoints that its pages and functions
    consume (``CONSUMES`` edges of the ``frontend`` layer)."""

    screens: tuple[str, ...]
    endpoints: frozenset[str]


@dataclass(frozen=True)
class _Project:
    """What ``prepare`` reads of the project, once, to build the payloads."""

    screens: frozenset[str]  # the ids of ``screens.json`` without ``SC:``
    scripts: Mapping[str, frozenset[str]]  # a screen of them -> the scripts it includes (``@<repo>/<path>``)
    forms: tuple[dict, ...]  # the entries of ``validation-rules.json``
    form_counts: Mapping[str, int]  # a screen of them -> the forms of the page in ``screens.json`` (with or without ``onsubmit``)
    consumes: Mapping[tuple[str, str], frozenset[str]]  # (repo, path) of a node of the layer -> the ``EP:`` it consumes
    imports: tuple[Edge, ...]  # the edges of the ``scan`` layer
    claims: Mapping[str, dict]  # the last revision of every claim
    facts: Mapping[str, dict]
    rows_by_key: Mapping[tuple[str, str], dict]  # the inventory, by ``(repo, path)``
    module_of: Mapping[tuple[str, str], str]  # the module of each of them


@dataclass(frozen=True)
class _Plan:
    """What ``args.json`` says of a sent slice, besides its payload."""

    sources: list[str]
    screens: list[str]  # the screens the slice reaches (see the module docstring)
    server_rules: list[str]
    reach: Reach
    forms: int  # the forms, with or without ``onsubmit``, of the screens it reaches (``screens.json``)


# ---------------------------------------------------------------------------
# reading the project
# ---------------------------------------------------------------------------


def _layer(root: Path, name: str) -> tuple[list, list[Edge]]:
    try:
        return read_layer(root / "as-is", name)
    except (ValueError, UnicodeDecodeError, OSError) as exc:
        raise ScanRefused(str(exc)) from exc


def _read_project(root: Path, inventory: list[dict], *, with_facts: bool) -> _Project:
    """The output of ``frontend-extract``, the ``scan`` layer, the ledger and (when a slice is sent) the facts.

    A malformed line of ``claims.jsonl`` is skipped (as ``scan._claims_last_rev`` does for every phase); the facts are
    read strictly.

    Raises:
        ScanEnvironmentError: ``screens.json`` or ``validation-rules.json`` is missing or is not what
            ``frontend-extract`` writes, or the ``scan`` layer is missing.
        ScanRefused: a layer, the ledger file or the facts cannot be read, or are malformed.
    """
    hint = "run `frontend-extract` first"
    screens = read_json(root, SCREENS_PATH, hint)
    validation = read_json(root, VALIDATION_PATH, hint)
    entries = screens.get("screens") if isinstance(screens, dict) else None
    forms = validation.get("forms") if isinstance(validation, dict) else None
    if not isinstance(entries, list) or not isinstance(forms, list):
        raise ScanEnvironmentError(f"{SCREENS_PATH} or {VALIDATION_PATH} is not a document of frontend-extract: {hint}")
    screen_entries = [
        entry for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].startswith("SC:")
    ]
    ids = {entry["id"][len("SC:"):] for entry in screen_entries}
    scripts = {
        entry["id"][len("SC:"):]: frozenset(item for item in entry.get("scripts") or () if isinstance(item, str))
        for entry in screen_entries if isinstance(entry.get("scripts"), list)
    }
    form_counts = {
        entry["id"][len("SC:"):]: len([form for form in entry.get("forms") or () if isinstance(form, dict)])
        for entry in screen_entries if isinstance(entry.get("forms"), list)
    }
    nodes, edges = _layer(root, "frontend")
    where = {node.id: (node.repo, node.path) for node in nodes}
    consumes: dict[tuple[str, str], set[str]] = defaultdict(set)
    for edge in edges:
        if edge.rel == "CONSUMES" and edge.src in where and edge.dst.startswith("EP:"):
            consumes[where[edge.src]].add(edge.dst)
    scan_nodes, scan_edges = _layer(root, "scan")
    if not scan_nodes:
        raise ScanEnvironmentError("the scan layer of the graph is missing: run `scan` first")
    rows_by_key = {(row["repo"], row["path"]): row for row in inventory}
    return _Project(
        screens=frozenset(ids), scripts=scripts, forms=tuple(form for form in forms if isinstance(form, dict)),
        form_counts=form_counts,
        consumes={key: frozenset(value) for key, value in consumes.items()}, imports=tuple(scan_edges),
        claims=_claims_last_rev(root), facts=read_facts(root) if with_facts else {}, rows_by_key=rows_by_key,
        module_of={key: row["module"] for key, row in rows_by_key.items()},
    )


def _frontend_rows(inventory: Iterable[dict], name: str) -> list[dict]:
    """The inventory rows of the pages and scripts of the slice ``name`` that may enter a payload (code, text)."""
    repo, module = split_slice(name)
    rows = (
        row for row in inventory
        if row["repo"] == repo and row["module"] == module and row["language"] in CODE_LANGUAGES
        and row["role"] == "code" and row["content"] == "text"
    )
    return sorted(rows, key=lambda row: row["path"])


# ---------------------------------------------------------------------------
# the rules of the server
# ---------------------------------------------------------------------------


def _fact_module(fact: Any, module_of: Mapping[tuple[str, str], str]) -> tuple[str, str] | None:
    """``(repo, module)`` of the code file a fact is anchored on, or ``None`` (an unknown fact, a document, a file that
    the inventory does not know)."""
    located = split_repo_source(fact.get("source_file")) if isinstance(fact, Mapping) else None
    module = module_of.get(located) if located is not None else None
    return (located[0], module) if located is not None and module is not None else None


def is_server_rule(claim: Mapping[str, Any] | None) -> bool:
    """Whether ``claim`` (the last revision of a claim of the ledger) is a rule of the server (DP04b-11): a
    ``design-recovery`` claim with a string ``behavior.given`` that is not refuted (``capabilities.rule_claims``) and is
    not the rule of another phase. A ``behavior.phase`` that is a string other than ``backend`` is the client's; a claim
    with no ``phase``, or with one that is not a string, is the server's.

    The one predicate of the phase: ``server_rules`` (what ``prepare`` sends to the model) and ``ingest`` (what it takes
    as the member of a conflict group) both call it, so what is sent is what is accepted.
    """
    if not isinstance(claim, Mapping) or not rule_claims({"": claim}):
        return False
    phase = claim["behavior"].get("phase")
    return not (isinstance(phase, str) and phase != SERVER_PHASE)


def server_rules(
    claims: Mapping[str, dict], facts: Mapping[str, dict], module_of: Mapping[tuple[str, str], str],
    imported: set[tuple[str, str]],
) -> list[dict]:
    """The rules of the server the model reads next to the client (DP04b-13), by claim id.

    A rule is one that ``is_server_rule`` says. ``imported`` holds the ``(repo, module)`` of the Java modules that the
    slice imports; a rule counts when one of its facts is anchored on a file of one of them. ``module_of`` maps
    ``(repo, path)`` to the module of the inventory.
    """
    return [
        rule for rule in rule_claims(claims)
        if is_server_rule(rule)
        and any(_fact_module(facts.get(fact_id), module_of) in imported for fact_id in rule.get("evidence") or [])
    ]


def _imported_modules(
    edges: Iterable[Edge], files: set[str], rows_by_key: Mapping[tuple[str, str], dict]
) -> set[tuple[str, str]]:
    """``(repo, module)`` of the Java files that ``files`` (``F:@<repo>/<path>`` ids) import, by ``IMPORTS`` edges."""
    modules = set()
    for edge in edges:
        if edge.rel != "IMPORTS" or edge.src not in files or not edge.dst.startswith("F:"):
            continue
        located = split_repo_source(edge.dst[len("F:"):])
        row = rows_by_key.get(located) if located is not None else None
        if row is not None and row["language"] == "java":
            modules.add((row["repo"], row["module"]))
    return modules


def _constants_map(constants: Any, files: AbstractSet[str] | None = None) -> Any:
    """The ``constants`` of a function of ``validation-rules.json`` (a list of ``{name, value, path, line}``) as a map
    ``{name: value}``; anything else (no ``constants`` key, a value that is not a list) is returned as it is. With
    ``files``, the source files of the slice, a constant declared in any other file (its ``path``; none is the same) is
    its name and ``OUTSIDE_NOTE`` in place of the value: the value is code of a file the slice did not buy."""
    if not isinstance(constants, list):
        return constants
    return {
        item["name"]: item.get("value") if files is None or item.get("path") in files else OUTSIDE_NOTE
        for item in constants if isinstance(item, dict) and "name" in item
    }


def _redacted_conditions(conditions: Any, numbering: ValueNumbering) -> Any:
    """The ``conditions`` of a function with the ``text`` of each one through the embedded-data limit, as the code of the
    page goes: a table of data written in an ``if`` becomes ``‹VALUES›``. Anything else is returned as it is."""
    if not isinstance(conditions, list):
        return conditions
    return [
        {**item, "text": redact(item["text"], language=CONDITION_LANGUAGE, numbering=numbering).text}
        if isinstance(item, dict) and isinstance(item.get("text"), str) else item
        for item in conditions
    ]


def _context_function(function: Mapping[str, Any], numbering: ValueNumbering, files: AbstractSet[str] | None = None) -> dict:
    """A function of an entry (the handler or one it calls) as the block shows it: no ``path`` (it is in the ``id``),
    the ``constants`` as a map name -> value and the text of each condition redacted. With ``files`` (the source files of
    the slice), a function whose ``path`` is not one of them is only its ``id`` and ``OUTSIDE_NOTE``, and a constant
    of the function declared in another file shows ``OUTSIDE_NOTE`` for its value."""
    if files is not None and function.get("path") not in files:
        return {**({"id": function["id"]} if "id" in function else {}), "note": OUTSIDE_NOTE}
    shown = {key: value for key, value in function.items() if key != "path"}
    if "constants" in shown:
        shown["constants"] = _constants_map(shown["constants"], files)
    if "conditions" in shown:
        shown["conditions"] = _redacted_conditions(shown["conditions"], numbering)
    return shown


def _context_form(form: dict, numbering: ValueNumbering | None = None, files: AbstractSet[str] | None = None) -> dict:
    """An entry of ``validation-rules.json`` as the context block of the payload shows it. The entry of the file is not
    changed. See the module docstring for why of each of the four:

    * ``screen`` and ``form`` become one string, ``<screen>#<form>``, under ``screen``, the last of the sorted keys (so
      a form named ``secretForm`` is not followed by a comma and a key);
    * the handler and each function it calls lose their ``path`` (``name`` is then their last key), their ``constants``
      become a map name -> value and the ``text`` of each of their conditions goes through the embedded-data limit, all
      the conditions of the block with ONE ``numbering`` (two different values are two placeholders; without one, the
      numbering is the one of this entry);
    * with ``files``, the source files of the slice, a function of any other file is only its ``id`` and ``OUTSIDE_NOTE``
      (``_context_function``), a handler of another file takes with it the functions it calls, a constant declared in
      another file has ``OUTSIDE_NOTE`` for its value, and the ``onsubmit`` text of a page that is not in ``files`` is
      left out: the model reads the code of the files it bought and of no other;
    * an entry with no handler goes as it is.
    """
    numbering = numbering if numbering is not None else ValueNumbering()
    shown = dict(form)
    if isinstance(form.get("screen"), str) and isinstance(form.get("form"), str):
        shown["screen"] = f"{form['screen']}#{shown.pop('form')}"
    if files is not None and isinstance(form.get("screen"), str) and form["screen"].removeprefix("SC:") not in files:
        shown.pop("onsubmit", None)  # inline code of a page the slice did not buy (a slice of scripts reaches it)
    handler = form.get("handler")
    if isinstance(handler, dict):
        function = _context_function(handler, numbering, files)
        if function.get("note") != OUTSIDE_NOTE and isinstance(handler.get("calls"), list):
            function["calls"] = [
                _context_function(call, numbering, files) if isinstance(call, dict) else call for call in handler["calls"]
            ]
        shown["handler"] = function
    return shown


def _flat(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _rules_text(rules: Iterable[dict]) -> str:
    """The text of the server-rules block: ``<id>: <statement>`` and its given, when and then, one line each."""
    lines = []
    for rule in rules:
        lines.append(f"{rule['id']}: {_flat(rule.get('statement'))}")
        behavior = rule["behavior"]
        parts = [(key, behavior[key]) for key in ("given", "when", "then") if isinstance(behavior.get(key), str)]
        lines += [f"  {key}: {_flat(value)}" for key, value in parts]
    return "".join(line + "\n" for line in lines)


# ---------------------------------------------------------------------------
# the tags that name a secret (a temporary defence: see the module docstring)
# ---------------------------------------------------------------------------

# The three tags, as (the attributes one of which names the secret, the attribute that holds its value): ``<c:set>`` names it
# by ``var`` or, with a ``target``, by ``property``. A tag is read up to the first ``>`` outside a quoted value, at most
# ``_MAX_TAG`` characters (a value can run over lines).
_TAG_ATTRIBUTES = {
    "c:set": (("var", "property"), "value"), "jsp:setproperty": (("property",), "value"), "meta": (("name",), "content"),
}
_MAX_TAG = 2000
_TAG = re.compile(
    rf"""<(?P<tag>c:set|jsp:setProperty|meta)\b(?P<attributes>(?:"[^"]*"|'[^']*'|[^<>"']){{0,{_MAX_TAG}}})>""", re.IGNORECASE
)
_ATTRIBUTE = re.compile(r"""(?P<name>[\w:.-]+)\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)')""")
_SET_BODY = re.compile(r"(?P<value>[^<]*)</c:set\s*>", re.IGNORECASE)


def _placeholder(value: str, numbering: ValueNumbering) -> str:
    """``‹SECRET#n›`` for ``value`` (one number for each different value), and the line breaks it had: the line numbers
    of the page do not move."""
    return f"‹SECRET#{numbering.number('SECRET', value)}›" + "\n" * value.count("\n")


def redact_tags(text: str, numbering: ValueNumbering) -> tuple[str, int]:
    """``text`` of a page with the value of every ``<c:set var=...>`` (or ``<c:set target=... property=...>``),
    ``<jsp:setProperty property=...>`` and ``<meta name=...>`` whose ``var``, ``property`` or ``name`` holds a secret word
    (``egress._SECRET_KEYWORD``) replaced with ``‹SECRET#n›``, and the number of values replaced. A value shorter than a
    secret can be (``egress._MIN_SECRET_LENGTH``) stays. The value of ``<c:set>`` is ``value=`` or, with none, the body of
    the tag. When there is nothing to replace ``text`` itself is returned."""
    edits: list[tuple[int, int, str]] = []
    for tag in _TAG.finditer(text):
        key_names, value_name = _TAG_ATTRIBUTES[tag.group("tag").lower()]
        found = {}
        for attribute in _ATTRIBUTE.finditer(tag.group("attributes")):
            group = "double" if attribute.group("double") is not None else "single"
            found.setdefault(attribute.group("name").lower(), (
                attribute.group(group), tag.start("attributes") + attribute.start(group), tag.start("attributes") + attribute.end(group),
            ))
        if not any(name in found and _SECRET_KEYWORD.search(found[name][0]) for name in key_names):
            continue
        if value_name in found:
            value, start, end = found[value_name]
        elif tag.group("tag").lower() == "c:set" and not tag.group("attributes").rstrip().endswith("/"):
            body = _SET_BODY.match(text, tag.end())
            if body is None:
                continue
            value, start, end = body.group("value").strip(), None, None
            if value:
                start = tag.end() + body.group("value").index(value)
                end = start + len(value)
        else:
            continue
        if start is not None and len(value) >= _MIN_SECRET_LENGTH:
            edits.append((start, end, value))
    if not edits:
        return text, 0
    pieces, at = [], 0
    for start, end, value in edits:
        pieces += [text[at:start], _placeholder(value, numbering)]
        at = end
    pieces.append(text[at:])
    return "".join(pieces), len(edits)


def _redact_page_tags(sources: list[PayloadSource], numbering: ValueNumbering) -> tuple[list[PayloadSource], dict[str, int]]:
    """``sources`` with ``redact_tags`` applied to the code files the filter reads as pages (the language ``jsp``), and
    the number of values replaced in each file that had some."""
    done, counts = [], {}
    for source in sources:
        if source.role == "code" and source.language == PAGE_FILTER_LANGUAGE:
            text, count = redact_tags(source.text, numbering)
            if count:
                counts[source.source_file] = count
                source = replace(source, text=text)
        done.append(source)
    return done, counts


def _log_tags(root: Path, payload: Any, counts: Mapping[str, int], clock: Callable[[], datetime]) -> None:
    """The second line of the egress log of a slice that had tags to redact: what ``build_payload`` could not count, with
    the shape of its own lines (it is the same payload: the same ``payload_sha256``)."""
    _append_log(root / EGRESS_LOG, {
        "at": _utc_stamp(clock()), "prompt": TAGS_PROMPT, "prompt_version": PROMPT_VERSION,
        "payload_sha256": payload.sha256, "sources": [redact(name).text for name in counts],
        "redactions": {"SECRET": sum(counts.values())}, "blocked": False,
    })


# ---------------------------------------------------------------------------
# the declared claims
# ---------------------------------------------------------------------------


def _strings(scope: Mapping[str, Any], key: str) -> list[str]:
    value = scope.get(key)
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _screen_keys(screen: str) -> set[str]:
    """What a ``scope.screens`` entry may say to name the screen ``@<repo>/<path>``: its id with or without ``SC:``, its
    path or its file name, case folded."""
    located = split_repo_source(screen)
    path = located[1] if located is not None else screen
    return {screen.casefold(), f"SC:{screen}".casefold(), path.casefold(), posixpath.basename(path).casefold()}


def _touches(scope: Mapping[str, Any], reach: Reach) -> bool:
    wanted = {entry.casefold() for entry in _strings(scope, "screens")}
    if wanted and any(wanted & _screen_keys(screen) for screen in reach.screens):
        return True
    endpoints = set(_strings(scope, "endpoints"))
    return any({endpoint, endpoint.removeprefix("EP:")} & endpoints for endpoint in reach.endpoints)


def _judgeable(claim: Mapping[str, Any]) -> bool:
    """Whether the model may judge the claim, whatever the slice (DP04b-13, from R04d-4): a declared claim of a topic
    and a status of the closed sets, about screens or endpoints and about no interface and no job (contracts, section
    7)."""
    scope, status, topic = claim.get("scope"), claim.get("status"), claim.get("topic")
    if claim.get("kind") != "declared" or not isinstance(scope, Mapping) or not isinstance(claim.get("statement"), str):
        return False
    if not (isinstance(status, str) and isinstance(topic, str)):
        return False
    if status not in JUDGED_STATUSES or topic not in DECLARED_TOPICS:
        return False
    return bool(_strings(scope, "screens") or _strings(scope, "endpoints")) and not (
        _strings(scope, "interfaces") or _strings(scope, "jobs")
    )


def declared_for(claims: Mapping[str, dict], reach: Mapping[str, Reach]) -> list[dict]:
    """The declared claims the model may judge (DP04b-13), by claim id: ``{id, statement, slices}``.

    Last revision, ``kind: declared``, a ``topic`` of ``DECLARED_TOPICS``, a ``status`` of ``JUDGED_STATUSES``, a
    non-empty ``scope.screens`` or ``scope.endpoints`` and no ``scope.interfaces`` or ``scope.jobs``. ``reach`` maps
    each sent slice to the screens it reaches; ``slices`` lists the ones the claim touches, in the order of ``reach``. A
    ``scope.screens`` entry touches a screen when it is equal, ignoring case, to its id with or without ``SC:`` (the id
    of ``nodes.csv``), to its path or to its file name; a ``scope.endpoints`` entry touches a consumed endpoint when it
    is equal to its ``EP:`` id, with or without the ``EP:``. ``scope.repos`` and ``scope.modules`` do not decide.
    """
    offered = []
    for claim_id, claim in sorted(claims.items()):
        if not _judgeable(claim):
            continue
        slices = [name for name, item in reach.items() if _touches(claim["scope"], item)]
        if slices:
            offered.append({"id": claim_id, "statement": claim["statement"], "slices": slices})
    return offered


def _guarded_declared(root: Path, declared: list[dict], clock: Callable[[], datetime]) -> list[dict]:
    """The declared claims with their statements through the egress builder (one log line for all of them).

    Rewritten here, not imported from ``bridge``, because it carries the name and the version of the prompt of this
    phase. ``test_guarded_declared_copy_redacts_like_the_phase_3_original`` keeps it equal to the original.
    The text that goes into ``args.json`` is the redaction numbered in the same order as in the payload.
    """
    if not declared:
        return []
    sources = [PayloadSource(f"{CLAIMS_PATH}#{item['id']}", item["statement"], "doc", None) for item in declared]
    build_payload(sources, prompt=DECLARED_PROMPT, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock)
    numbering = ValueNumbering()
    return [{**item, "statement": redact(item["statement"], numbering=numbering).text} for item in declared]


# ---------------------------------------------------------------------------
# prepare
# ---------------------------------------------------------------------------


def _estimate_lines(estimates: dict[str, Any]) -> dict[str, dict]:
    """One agent per slice (``AGENTS_PER_SLICE``): phase 3 counts two per slice, so ``bridge`` has its own copy."""
    return {
        name: {
            "tokens_in": item.tokens_in, "tokens_out": item.tokens_out, "usd": _fixed(item.usd, USD_PLACES),
            "agents": AGENTS_PER_SLICE,
            "tokens_with_agent_context": tokens_with_agent_context(item, agents=AGENTS_PER_SLICE),
        }
        for name, item in estimates.items()
    }


def _slice_sources(
    name: str, rows: list[dict], code: list[PayloadSource], project: _Project
) -> tuple[list[PayloadSource], _Plan]:
    """The sources of the payload of the slice ``name`` (the two context blocks, then ``code``) and its plan. The screens
    are the ones the slice reaches (module docstring): the pages of ``code`` that are screens and every screen that includes
    a script of ``code``."""
    files = {source.source_file for source in code}
    screens = sorted(
        {file for file in files if file in project.screens}
        | {screen for screen, included in project.scripts.items() if included & files}
    )
    reached = {"SC:" + screen for screen in screens}
    forms = [form for form in project.forms if form.get("screen") in reached]
    imported = _imported_modules(project.imports, {"F:" + file for file in files | set(screens)}, project.rows_by_key)
    rules = server_rules(project.claims, project.facts, project.module_of, imported)
    consumed = frozenset().union(
        *(project.consumes.get((row["repo"], row["path"]), frozenset()) for row in rows)
    )
    numbering = ValueNumbering()  # one for the conditions of the whole block of the slice
    shown = json_bytes({"forms": [_context_form(form, numbering, files) for form in forms]}).decode("utf-8")
    sources = [
        PayloadSource(f"{VALIDATION_PATH}#{name}", shown, "doc", CONTEXT_LANGUAGE),
        PayloadSource(RULES_SOURCE, _rules_text(rules), "doc", None),
        *code,
    ]
    plan = _Plan(
        sources=[source.source_file for source in code], screens=screens, server_rules=[rule["id"] for rule in rules],
        reach=Reach(tuple(screens), consumed), forms=sum(project.form_counts.get(screen, 0) for screen in screens),
    )
    return sources, plan


def prepare(
    project_root: Path | str,
    *,
    slices: list[str] | None = None,
    sdlc_local: Path | None = None,
    checkouts_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
) -> PrepareRun:
    """Build the payloads and ``args.json`` of the workflow ``sdlc-asis-frontend-rules``; return the path and the args.

    The slices are ``slices`` (they win) or the ones of ``as-is/slice-selection.json``. Only the slices with pages or
    scripts in a granted and pinned repo are sent; the others are listed under ``skipped`` with the reason. Every
    payload is built (and logged) before any file is written, so a blocked payload leaves no payload on disk. The
    ``screens`` of a slice in ``args.json`` are the ones it reaches (module docstring); the secrets that the tags of a
    page name are redacted before the filter (``redact_tags``) and counted in ``PrepareRun.notes`` and in the egress log.

    Raises:
        ScanRefused: the project fails the gate, a setting is invalid, or a layer or the ledger is malformed.
        ScanEnvironmentError: no selection (and no ``slices``), ``scan`` or ``frontend-extract`` not run, a checkout
            missing.
        egress.EgressBlocked, egress.EgressRefused: a payload may not leave; the message holds counts only.
    """
    root = Path(project_root)
    clock = now or utc_now
    _gate(root, sdlc_local, checkouts_dir)
    cfg = _settings(root, sdlc_local, checkouts_dir)
    try:
        usd_in, usd_out = usd_per_mtok(cfg)
        language = interaction_language(cfg)
    except ValueError as exc:
        raise ScanRefused(f"invalid setting: {exc}") from exc
    wanted = list(dict.fromkeys(slices)) if slices else _selected_slices(root)
    inventory = read_rows(root, INVENTORY_PATH, "run `scan` first")
    targets = {target.id: target for target in _targets(root)[0]}
    plans: dict[str, list[dict]] = {}
    skipped: list[dict] = []
    for name in wanted:
        rows, repo = _frontend_rows(inventory, name), split_slice(name)[0]
        if not rows:
            skipped.append({"slice": name, "reason": REASON_NO_FILES})
        elif repo not in targets:
            skipped.append({"slice": name, "reason": f"repo {repo} is not granted and pinned in the landscape"})
        else:
            plans[name] = rows
    project = _read_project(root, inventory, with_facts=bool(plans))
    built: dict[str, Any] = {}
    chars: dict[str, int] = {}
    details: dict[str, _Plan] = {}
    tagged: dict[str, dict[str, int]] = {}  # slice -> file -> values redacted in its tags
    with ExitStack() as stack:
        snapshots: dict[str, RepoSnapshot] = {}
        for name, rows in plans.items():
            repo = split_slice(name)[0]
            if repo not in snapshots:
                snapshots[repo] = _open(stack, root, cfg, targets[repo])
            for_filter = [{**row, "language": PAYLOAD_LANGUAGE.get(row["language"], row["language"])} for row in rows]
            try:
                code = _sources_of(snapshots[repo], repo, for_filter)
            except RepoError as exc:
                raise ScanEnvironmentError(f"cannot read {name} at the pin: {exc}") from exc
            if not code:
                skipped.append({"slice": name, "reason": REASON_NO_FILES})
                continue
            sources, details[name] = _slice_sources(name, rows, code, project)
            chars[name] = sum(len(source.text) for source in sources)  # before redaction (ruling R25)
            sources, tagged[name] = _redact_page_tags(sources, ValueNumbering())
            built[name] = build_payload(
                sources, prompt=PROMPT_NAME, prompt_version=PROMPT_VERSION, log_path=root / EGRESS_LOG, now=clock
            )
            if tagged[name]:
                _log_tags(root, built[name], tagged[name], clock)
    skipped.sort(key=lambda item: wanted.index(item["slice"]))
    offered = declared_for(project.claims, {name: plan.reach for name, plan in details.items()})
    declared = _guarded_declared(root, offered, clock)  # before any file is written
    entries = _write_payloads(root, built, details)
    document = {
        "prompt_version": PROMPT_VERSION, "language": language, "model": None, "slices": entries,
        "declared": declared, "skipped": skipped,
        "estimates": _estimate_lines(estimate_cost(chars, usd_in, usd_out)),
    }
    path = root / FRONTEND.args_path
    path.write_bytes((json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    notes = tuple(
        f"note: {name}: {sum(counts.values())} secret value(s) in JSP tags redacted before the egress filter "
        "(it does not read these tags)"
        for name, counts in tagged.items() if counts
    )
    warnings = tuple(
        f"warning: {name}: no server rules reached (the pages import no Java class)"
        for name, plan in details.items() if plan.forms and not plan.server_rules
    )
    return PrepareRun(path, document, notes, warnings)


def server_rule_lines(args: Mapping[str, Any]) -> list[str]:
    """One line for each slice sent, after the estimate: how many rules of the server the payload carries (they come only
    from the ``IMPORTS`` of a page of JSP to Java; a slice with none has no contradiction to find)."""
    return [f"{item['slice']}: {len(item['server_rules'])} server rule(s) sent" for item in args.get("slices", [])]


def _write_payloads(root: Path, built: dict[str, Any], details: Mapping[str, _Plan]) -> list[dict]:
    """Write ``<FRONTEND.work_dir>/<payload_file_name(slice)>`` for each payload; the ``slices`` of args.

    ``payload_path`` is ABSOLUTE (ruling R53): the subagents of the workflow read it as it is and do not run in the
    project root. ``sources`` are the citable files only, ``screens`` the ids without ``SC:`` (the form that
    ``scope.screens`` has, DP04b-12) and ``server_rules`` the ids of the rules of the server in the payload.
    """
    work = root / FRONTEND.work_dir
    work.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, payload in built.items():
        target = work / payload_file_name(name)
        target.write_bytes(payload.text.encode("utf-8"))
        plan = details[name]
        entries.append({
            "slice": name, "payload_path": target.resolve().as_posix(), "payload_sha256": payload.sha256,
            "sources": plan.sources, "screens": plan.screens, "server_rules": plan.server_rules,
        })
    return entries


def __getattr__(name: str) -> Any:
    """``ingest`` and ``IngestRun``, from ``bridge_frontend_ingest`` (see the module docstring)."""
    if name in ("IngestRun", "ingest"):
        from . import bridge_frontend_ingest

        return getattr(bridge_frontend_ingest, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
