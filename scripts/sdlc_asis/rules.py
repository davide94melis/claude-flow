"""Cross-file validation of an as-is project.

``check_project`` reads the documents under ``<project_root>/as-is/`` and returns every
violation of the rules below, as a sorted list of :class:`Violation`. Invariant 1 of the as-is
map (no claim without a resolvable anchor) is enforced here: a claim, or the landscape, may only
cite facts of ``evidence.ndjson``, and a fact must anchor a span that exists and hashes as recorded.

Reading never raises for an expected failure (missing, non-UTF-8 or unparsable file, malformed
line, out-of-range locator, path escaping the project, checkout that cannot be read): each
becomes a violation. A rule whose input could not be read at all is skipped, so one unreadable
file gives one violation and not an avalanche of dependent ones; a single bad line does not skip
anything. Lines that fail their schema still take part in the cross-file rules wherever their
fields have a usable type.

Facts anchored on client code (plan decisions DP8, DP9): a ``source_file`` of the form
``@<repo_id>/<path>`` is verified on the git blob of ``<path>`` at the ``commit_pin`` that
``landscape.yaml`` gives to ``<repo_id>``, found in ``<asis_checkouts_dir>/<repo_id>``; the working
tree is never read. A repo outside ``perimeter.repos`` or a path absent at the pin is a
``SPAN_FILE_MISSING`` of that fact. A checkout that cannot be read (absent, not a git repo, unknown
commit, no pin) is ONE ``CHECKOUT_UNAVAILABLE`` for the repo, and its facts are not verified. When
the landscape cannot be read, or has no usable repo list, those facts are skipped without a
violation of their own: the landscape problem is already reported.

Violation codes (a closed set, one per rule):
    MISSING_FILE, JSON, YAML, SCHEMA, REV_ORDER, FACT_UNKNOWN, FACT_ID_MISMATCH,
    SPAN_FILE_MISSING, SPAN_OUT_OF_RANGE, SPAN_MISMATCH, CHECKOUT_UNAVAILABLE,
    ACCESS_EVIDENCE_NOT_AUTHORIZATION, REPO_SET_DIVERGENCE, MANIFEST_PIN_MISMATCH,
    LANDSCAPE_SHA_MISMATCH, DECLARED_COUNT_MISMATCH, LANDSCAPE_STALE, RELATIONS_STALE.

``LANDSCAPE_STALE`` is the code of the rule "landscape.yaml is the render of the perimeter claims". The
writer does not count it when it decides whether an apply must be undone (``writer.RENDERED_AFTER_APPLY``):
the renderer of phase 0 rewrites the landscape right after the apply. ``RELATIONS_STALE`` is the same rule for
``as-is/db/relations.accepted.yaml``, the render of the relation claims (DP04a-9); a missing file counts as well.

``where`` is a project-relative path with forward slashes, plus ``:<line>`` for findings on one
line of ``claims.jsonl`` or ``evidence.ndjson``. ``CHECKOUT_UNAVAILABLE`` has no line: it
concerns every fact of one repo.

Besides violations a check yields *notes* (see :class:`Report`): things worth saying that do not
break any rule, such as a comparison that was skipped because its input is not configured.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Iterator, NamedTuple

import yaml

from .config import CHECKOUTS_DIR_KEY
from .db_relations import RELATIONS_PATH, stale_reason as relations_stale_reason
from .discovery_landscape import stale_reason as landscape_stale_reason
from .ledger import Row, project_last_rev, read_jsonl, revision_errors
from .repos import RepoError, RepoSnapshot, snapshot_for
from .schemas import validate_document
from .spans import (
    fact_id_for,
    file_sha256,
    normalize_text,
    span_sha256,
    span_sha256_of_text,
    split_repo_source,
)

MISSING_FILE = "MISSING_FILE"
JSON = "JSON"
YAML = "YAML"
SCHEMA = "SCHEMA"
REV_ORDER = "REV_ORDER"
FACT_UNKNOWN = "FACT_UNKNOWN"
FACT_ID_MISMATCH = "FACT_ID_MISMATCH"
SPAN_FILE_MISSING = "SPAN_FILE_MISSING"
SPAN_OUT_OF_RANGE = "SPAN_OUT_OF_RANGE"
SPAN_MISMATCH = "SPAN_MISMATCH"
CHECKOUT_UNAVAILABLE = "CHECKOUT_UNAVAILABLE"
ACCESS_EVIDENCE_NOT_AUTHORIZATION = "ACCESS_EVIDENCE_NOT_AUTHORIZATION"
REPO_SET_DIVERGENCE = "REPO_SET_DIVERGENCE"
MANIFEST_PIN_MISMATCH = "MANIFEST_PIN_MISMATCH"
LANDSCAPE_SHA_MISMATCH = "LANDSCAPE_SHA_MISMATCH"
DECLARED_COUNT_MISMATCH = "DECLARED_COUNT_MISMATCH"
LANDSCAPE_STALE = "LANDSCAPE_STALE"
RELATIONS_STALE = "RELATIONS_STALE"

MANIFEST_PATH = "as-is/manifest.json"
CLAIMS_PATH = "as-is/claims.jsonl"
EVIDENCE_PATH = "as-is/evidence.ndjson"
LANDSCAPE_PATH = "as-is/discovery/landscape.yaml"
AUTHORIZATIONS_DIR = "as-is/discovery/authorizations"
SDLC_LOCAL_NAME = ".sdlc-local.json"
_PROJECTIONS = (  # (code, file, stale reason, whether a missing file is a text of None): the rendered files
    (LANDSCAPE_STALE, LANDSCAPE_PATH, landscape_stale_reason, False),
    (RELATIONS_STALE, RELATIONS_PATH, relations_stale_reason, True),
)

_ASSET_SECTIONS = ("repos", "databases", "interfaces", "batch")
_IMPLICIT_TAGS_KEPT = frozenset({"tag:yaml.org,2002:bool", "tag:yaml.org,2002:null"})
_EXPLICIT_TAGS_DROPPED = frozenset(
    f"tag:yaml.org,2002:{name}" for name in ("int", "float", "timestamp", "binary", "omap", "pairs", "set")
)
_EVIDENCE_ENCODED_FIELDS = ("source_file", "locator", "span_sha256")
ASIS_REPOS_NOTE = "asis_repos is not set in .sdlc-local.json: the repo-set comparison was skipped"


@dataclass(frozen=True)
class Violation:
    """One broken rule: its code, where it was found (see module docstring) and a message."""

    code: str
    where: str
    message: str


@dataclass(frozen=True)
class Report:
    """What ``check_project_report`` found: the ``violations`` (sorted, without duplicates) and the ``notes``."""

    violations: list[Violation]
    notes: list[str]


class _LandscapeLoader(yaml.SafeLoader):
    """SafeLoader that resolves ONLY booleans and null implicitly (ruling R15).

    Every other plain scalar stays a string, so ``2026-11-20`` is not turned into a date and
    an all-digit commit pin such as ``1234567`` is not turned into an integer. The constructors
    of the other scalar-like standard tags (``!!int``, ``!!float``, ``!!timestamp``, ``!!binary``,
    ``!!omap``, ``!!pairs``, ``!!set``) are dropped too, so such a tag is a YAML error, never a
    converted value or a crash inside a constructor. Python object tags are refused, as in any
    SafeLoader.
    """


# Assign a fresh dict: `add_implicit_resolver` copies the parent's table, but we need a filtered one.
_LandscapeLoader.yaml_implicit_resolvers = {
    first_char: kept
    for first_char, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    if (kept := [(tag, pattern) for tag, pattern in resolvers if tag in _IMPLICIT_TAGS_KEPT])
}
_LandscapeLoader.yaml_constructors = {
    tag: constructor
    for tag, constructor in yaml.SafeLoader.yaml_constructors.items()
    if tag not in _EXPLICIT_TAGS_DROPPED
}


class _Unreadable(Exception):
    """A file could not be read as text: carries the violation code and message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_UNREADABLE: Any = object()  # sentinel: the document could not be loaded (a violation says why)


@dataclass(frozen=True)
class _Layout:
    """The project root, as given and resolved, and the path helpers that depend on it."""

    root: Path
    resolved_root: Path

    @classmethod
    def of(cls, project_root: Path | str) -> "_Layout":
        root = Path(project_root)
        return cls(root=root, resolved_root=root.resolve())

    def rel(self, path: Path) -> str:
        """``path`` relative to the project root with forward slashes, else as given."""
        try:
            return path.resolve().relative_to(self.resolved_root).as_posix()
        except (OSError, ValueError, RuntimeError):
            return path.as_posix()

    def resolve_inside(self, source_file: str) -> Path | None:
        """Resolve a project-relative path, or ``None`` if it leaves the project or is unusable.

        Absolute, drive-qualified and UNC paths are rejected lexically, before any filesystem
        call (a UNC path would make ``resolve`` touch the network). The rest is resolved, so
        ``..`` and symlinks that lead outside the root are caught as well.
        """
        if PureWindowsPath(source_file).anchor or PurePosixPath(source_file).is_absolute():
            return None
        try:
            target = (self.root / source_file).resolve()
        except (OSError, ValueError, RuntimeError):
            return None
        return target if target.is_relative_to(self.resolved_root) else None


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def _decode_problem(exc: UnicodeDecodeError) -> str:
    return f"not valid UTF-8 ({exc.reason} at byte {exc.start})"


def _read_text(path: Path, decode_code: str) -> str:
    """Normalized text of ``path``; raises ``_Unreadable`` (MISSING_FILE or ``decode_code``)."""
    if not path.is_file():
        raise _Unreadable(MISSING_FILE, "is not an existing file" if path.exists() else "is missing")
    try:
        return normalize_text(path.read_bytes())
    except UnicodeDecodeError as exc:
        raise _Unreadable(decode_code, _decode_problem(exc)) from exc
    except OSError as exc:
        raise _Unreadable(MISSING_FILE, f"cannot be read: {exc.strerror or exc}") from exc


def _reject_constant(name: str) -> None:
    raise ValueError(f"non-standard constant {name}")


def _parse_json(text: str) -> Any:
    """``json.loads`` that rejects NaN/Infinity; raises ``ValueError`` with a readable message."""
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc
    except RecursionError as exc:
        raise ValueError("invalid JSON: nesting is too deep") from exc
    except ValueError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc


def _load_json_file(path: Path, where: str) -> tuple[Any, list[Violation]]:
    """A whole-file JSON document: ``(value, [])`` or ``(_UNREADABLE, [violation])``."""
    try:
        return _parse_json(_read_text(path, JSON)), []
    except _Unreadable as exc:
        return _UNREADABLE, [Violation(exc.code, where, exc.message)]
    except ValueError as exc:
        return _UNREADABLE, [Violation(JSON, where, str(exc))]


def _load_landscape(layout: _Layout) -> tuple[Any, list[Violation]]:
    """``landscape.yaml`` with the R15 loader: ``(value, [])`` or ``(_UNREADABLE, [violation])``."""
    try:
        text = _read_text(layout.root / LANDSCAPE_PATH, YAML)
    except _Unreadable as exc:
        return _UNREADABLE, [Violation(exc.code, LANDSCAPE_PATH, exc.message)]
    try:
        return yaml.load(text, Loader=_LandscapeLoader), []  # noqa: S506 - a SafeLoader subclass
    except (yaml.YAMLError, ValueError, KeyError, TypeError) as exc:  # the last three: constructor safety net
        return _UNREADABLE, [Violation(YAML, LANDSCAPE_PATH, f"unreadable YAML: {exc}")]
    except RecursionError:
        return _UNREADABLE, [Violation(YAML, LANDSCAPE_PATH, "unreadable YAML: nesting is too deep")]


def _load_ledger(layout: _Layout, rel: str) -> tuple[list[Row] | None, list[Violation]]:
    """Rows of an optional JSON-lines file: absent means empty, ``None`` means unreadable."""
    path = layout.root / rel
    if not path.exists():
        return [], []
    if not path.is_file():
        return None, [Violation(MISSING_FILE, rel, "is not an existing file")]
    try:
        rows, errors = read_jsonl(path)
    except UnicodeDecodeError as exc:
        return None, [Violation(JSON, rel, _decode_problem(exc))]
    except OSError as exc:
        return None, [Violation(MISSING_FILE, rel, f"cannot be read: {exc.strerror or exc}")]
    return rows, [Violation(JSON, f"{rel}:{line}", message) for line, message in errors]


# ---------------------------------------------------------------------------
# tolerant access to documents that may not have passed their schema
# ---------------------------------------------------------------------------


def _is_integer(value: Any) -> bool:
    """An ``int`` that is not a ``bool`` (``True`` is an ``int`` in Python, not in JSON)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _string_items(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _perimeter(landscape: Any) -> dict:
    perimeter = landscape.get("perimeter") if isinstance(landscape, dict) else None
    return perimeter if isinstance(perimeter, dict) else {}


def _items(perimeter: dict, section: str) -> list[dict]:
    items = perimeter.get(section)
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _landscape_repo_ids(landscape: Any) -> set[str] | None:
    """Ids of ``perimeter.repos``, or ``None`` when the landscape has no usable repo list."""
    if not isinstance(_perimeter(landscape).get("repos"), list):
        return None
    return {item["id"] for item in _items(_perimeter(landscape), "repos") if isinstance(item.get("id"), str)}


class _Citation(NamedTuple):
    label: str
    fact_id: str
    is_access_evidence: bool


def _landscape_citations(landscape: Any) -> Iterator[_Citation]:
    """Every fact id the landscape cites: ``access_evidence`` of assets and ``out_of_scope[].evidence``."""
    perimeter = _perimeter(landscape)
    for section in _ASSET_SECTIONS:
        for item in _items(perimeter, section):
            if isinstance(item.get("access_evidence"), str):
                yield _Citation(f"{section}[{item.get('id')}].access_evidence", item["access_evidence"], True)
    for item in _items(perimeter, "out_of_scope"):
        if isinstance(item.get("evidence"), str):
            yield _Citation(f"out_of_scope[{item.get('id')}].evidence", item["evidence"], False)


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------


def _document_schema_violations(name: str, document: Any, where: str) -> list[Violation]:
    return [Violation(SCHEMA, where, message) for message in validate_document(name, document)]


def _row_schema_violations(name: str, rows: list[Row], rel: str) -> list[Violation]:
    return [
        Violation(SCHEMA, f"{rel}:{row.line}", message)
        for row in rows
        for message in validate_document(name, row.data)
    ]


def _hash_problem(name: str, locator: str, recorded: Any, compute: Callable[[], str]) -> tuple[str, str] | None:
    """``(code, message)`` if ``compute()``, the hash of the span, fails or differs from ``recorded``."""
    try:
        actual = compute()
    except UnicodeDecodeError as exc:  # before ValueError, its base class
        return SPAN_MISMATCH, f"{name} is {_decode_problem(exc)}: the span hash cannot be recomputed"
    except ValueError as exc:
        return SPAN_OUT_OF_RANGE, str(exc)
    except OSError as exc:
        return SPAN_FILE_MISSING, f"{name} cannot be read: {exc.strerror or exc}"
    if actual != recorded:
        return SPAN_MISMATCH, f"span {locator} of {name} hashes to {actual}, the fact records {recorded!r}"
    return None


def _project_span_problem(
    layout: _Layout, name: str, source_file: str, locator: Any, recorded: Any
) -> tuple[str, str] | None:
    """``_span_problem`` of a ``source_file`` that is a path relative to the project root."""
    target = layout.resolve_inside(source_file)
    if target is None:
        return SPAN_FILE_MISSING, f"{name} escapes the project or is not a valid path; it was not read"
    if not target.is_file():
        return SPAN_FILE_MISSING, f"{name} is not an existing file"
    if not isinstance(locator, str):
        return None  # the schema reports a locator of the wrong type
    return _hash_problem(name, locator, recorded, lambda: span_sha256(target, locator))


class _CodeFacts:
    """Verifies the facts anchored on client code, ``@<repo_id>/<path>``, on the blobs at the repo pins.

    ``pins`` maps each id of ``perimeter.repos`` to its ``commit_pin`` (``None`` when it has none),
    or is ``None`` when the landscape gives no usable repo list: every code fact is then skipped.
    ``cfg`` holds the flat keys of ``.sdlc-local.json`` (``asis_checkouts_dir``). A snapshot is
    opened the first time its repo is needed and kept until :meth:`close`; a repo whose checkout
    cannot be opened is remembered with the reason, and each of its facts only counts as skipped.
    """

    def __init__(self, project_root: Path, pins: dict[str, str | None] | None, cfg: dict[str, str]) -> None:
        self._project_root = project_root
        self._pins = pins
        self._cfg = cfg
        self._snapshots: dict[str, RepoSnapshot] = {}
        self._reasons: dict[str, str] = {}
        self._skipped: Counter[str] = Counter()

    def __enter__(self) -> "_CodeFacts":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        for snapshot in self._snapshots.values():
            snapshot.close()
        self._snapshots.clear()

    def _snapshot(self, repo_id: str, pin: str | None) -> RepoSnapshot | None:
        """The snapshot of ``repo_id`` at ``pin``, or ``None`` after recording why it is unavailable."""
        if repo_id in self._snapshots:
            return self._snapshots[repo_id]
        if repo_id in self._reasons:
            return None
        if not pin:
            self._reasons[repo_id] = f"no commit_pin in {LANDSCAPE_PATH}"
            return None
        try:
            snapshot = snapshot_for(self._project_root, repo_id, pin, self._cfg)
        except (RepoError, ValueError, OSError) as exc:  # ValueError: a blank asis_checkouts_dir
            self._reasons[repo_id] = str(exc)
            return None
        try:  # a tree that cannot be listed (a non-UTF-8 path name...) makes the whole repo unavailable
            snapshot.entries()
        except (RepoError, ValueError, OSError) as exc:
            snapshot.close()
            self._reasons[repo_id] = str(exc)
            return None
        self._snapshots[repo_id] = snapshot
        return snapshot

    def span_problem(
        self, name: str, repo_id: str, path: str, locator: Any, recorded: Any
    ) -> tuple[str, str] | None:
        """``(code, message)`` for one fact, or ``None`` when it holds or cannot be checked (see class)."""
        if self._pins is None:
            return None
        if repo_id not in self._pins:
            return SPAN_FILE_MISSING, (
                f"{name} names repo {repo_id!r}, which is not in perimeter.repos of {LANDSCAPE_PATH}"
            )
        snapshot = self._snapshot(repo_id, self._pins[repo_id])
        if snapshot is None:
            self._skipped[repo_id] += 1
            return None
        try:
            raw = snapshot.read_bytes(path)
        except KeyError:
            return SPAN_FILE_MISSING, f"{name} is not a file of commit {snapshot.commit[:12]} of repo {repo_id!r}"
        except RepoError as exc:
            return SPAN_FILE_MISSING, f"{name} cannot be read at the pinned commit: {exc}"
        if not isinstance(locator, str):
            return None  # the schema reports a locator of the wrong type
        return _hash_problem(name, locator, recorded, lambda: span_sha256_of_text(normalize_text(raw), locator))

    def unavailable(self) -> list[Violation]:
        """One CHECKOUT_UNAVAILABLE per repo whose checkout could not be read, with its count of unverified facts."""
        return [
            Violation(
                CHECKOUT_UNAVAILABLE,
                EVIDENCE_PATH,
                f"repo {repo_id!r}: {reason}; {self._skipped[repo_id]} fact(s) not verified",
            )
            for repo_id, reason in sorted(self._reasons.items())
            if self._skipped[repo_id]
        ]


def _span_problem(
    layout: _Layout, code_facts: _CodeFacts, source_file: str, locator: Any, recorded: Any
) -> tuple[str, str] | None:
    """``(code, message)`` if the span the fact anchors is missing, out of range or altered.

    ``source_file`` starting with ``@`` is a code anchor (read at the repo pin, by ``code_facts``);
    any other value is a path relative to the project root.
    """
    name = f"source_file {source_file!r}"
    if not source_file.startswith("@"):
        return _project_span_problem(layout, name, source_file, locator, recorded)
    anchor = split_repo_source(source_file)
    if anchor is None:
        return SPAN_FILE_MISSING, f"{name} is not a valid '@<repo>/<path>' anchor; it was not read"
    return code_facts.span_problem(name, anchor[0], anchor[1], locator, recorded)


def _is_utf8_encodable(value: Any) -> bool:
    """False only for a string with a lone surrogate: JSON allows the escape u+d800, UTF-8 cannot encode it."""
    if not isinstance(value, str):
        return True
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _fact_violations(layout: _Layout, code_facts: _CodeFacts, row: Row) -> list[Violation]:
    """FACT_ID_MISMATCH and the SPAN_* codes of one evidence line."""
    where = f"{EVIDENCE_PATH}:{row.line}"
    data = row.data
    unencodable = [key for key in _EVIDENCE_ENCODED_FIELDS if not _is_utf8_encodable(data.get(key))]
    if unencodable:  # hashing and path checks would raise: report it and skip them for this fact
        return [
            Violation(SCHEMA, where, f"{key} is not encodable as UTF-8 (lone surrogate)") for key in unencodable
        ]
    fact_id, source_file, locator, recorded = (
        data.get(key) for key in ("fact_id", "source_file", "locator", "span_sha256")
    )
    found: list[Violation] = []
    if all(isinstance(value, str) for value in (fact_id, source_file, locator, recorded)):
        expected = fact_id_for(source_file, locator, recorded)
        if fact_id != expected:
            found.append(Violation(
                FACT_ID_MISMATCH, where, f"fact_id {fact_id} is not derived from its anchor; expected {expected}"
            ))
    if isinstance(source_file, str):
        problem = _span_problem(layout, code_facts, source_file, locator, recorded)
        if problem is not None:
            found.append(Violation(problem[0], where, problem[1]))
    return found


def _unknown_fact(where: str, label: str, fact_id: str) -> Violation:
    return Violation(FACT_UNKNOWN, where, f"{label} cites {fact_id}, which is not in {EVIDENCE_PATH}")


def _claim_violations(rows: list[Row], facts: dict[str, dict] | None) -> list[Violation]:
    """REV_ORDER for the ledger, FACT_UNKNOWN for every cited fact (``None``: facts unreadable)."""
    found = [
        Violation(REV_ORDER, f"{CLAIMS_PATH}:{line}", message) for line, message in revision_errors(rows)
    ]
    if facts is None:
        return found
    for row in rows:
        for field in ("evidence", "refuted_by"):
            found += [
                _unknown_fact(f"{CLAIMS_PATH}:{row.line}", field, fact_id)
                for fact_id in _string_items(row.data.get(field))
                if fact_id not in facts
            ]
    return found


def _is_authorization(layout: _Layout, fact: dict) -> bool:
    source_file = fact.get("source_file")
    target = layout.resolve_inside(source_file) if isinstance(source_file, str) else None
    return target is not None and target.is_relative_to(layout.resolved_root / AUTHORIZATIONS_DIR)


def _landscape_citation_violations(
    layout: _Layout, landscape: Any, facts: dict[str, dict]
) -> list[Violation]:
    found: list[Violation] = []
    for citation in _landscape_citations(landscape):
        fact = facts.get(citation.fact_id)
        if fact is None:
            found.append(_unknown_fact(LANDSCAPE_PATH, citation.label, citation.fact_id))
        elif citation.is_access_evidence and not _is_authorization(layout, fact):
            found.append(Violation(
                ACCESS_EVIDENCE_NOT_AUTHORIZATION,
                LANDSCAPE_PATH,
                f"{citation.label} cites {citation.fact_id}, whose source_file is not under {AUTHORIZATIONS_DIR}/",
            ))
    return found


class _SdlcLocal(NamedTuple):
    """``.sdlc-local.json`` as read once: where it is, its keys, and the violations of reading it."""

    where: str
    document: dict | None  # ``None``: the file exists (or was named) but could not be read as an object
    problems: list[Violation]


def _load_sdlc_local(layout: _Layout, sdlc_local: Path | None) -> _SdlcLocal:
    """Read ``.sdlc-local.json`` (DP4): the default file if it exists, else an empty document.

    An explicit path must exist.
    """
    explicit = sdlc_local is not None
    path = Path(sdlc_local) if explicit else layout.root / SDLC_LOCAL_NAME
    where = layout.rel(path)
    if not explicit and not path.exists():
        return _SdlcLocal(where, {}, [])
    document, problems = _load_json_file(path, where)
    if document is _UNREADABLE:
        return _SdlcLocal(where, None, problems)
    if not isinstance(document, dict):
        return _SdlcLocal(where, None, [Violation(JSON, where, "expected a JSON object")])
    return _SdlcLocal(where, document, [])


def _repo_set_violations(local: _SdlcLocal, landscape: Any) -> list[Violation]:
    """REPO_SET_DIVERGENCE (DP4): ``asis_repos`` of ``.sdlc-local.json`` against ``perimeter.repos``.

    A missing ``asis_repos`` key skips the comparison (``check_project_report`` says so in a note).
    """
    where, document = local.where, local.document
    if document is None or "asis_repos" not in document:
        return []
    declared = document["asis_repos"]
    if not isinstance(declared, str):
        found_type = type(declared).__name__
        return [Violation(
            REPO_SET_DIVERGENCE, where, f"asis_repos must be a comma-separated string, found {found_type}"
        )]
    landscape_ids = _landscape_repo_ids(landscape) if landscape is not _UNREADABLE else None
    if landscape_ids is None:
        return []
    local_ids = {part.strip() for part in declared.split(",") if part.strip()}
    if local_ids == landscape_ids:
        return []
    return [Violation(
        REPO_SET_DIVERGENCE,
        where,
        f"asis_repos differs from perimeter.repos of {LANDSCAPE_PATH}: "
        f"only in {SDLC_LOCAL_NAME}: {sorted(local_ids - landscape_ids)}; "
        f"only in the landscape: {sorted(landscape_ids - local_ids)}",
    )]


def _pin_violations(manifest: dict, landscape: Any) -> list[Violation]:
    """MANIFEST_PIN_MISMATCH for repos present in both documents (the landscape is authoritative)."""
    manifest_repos = manifest.get("repos")
    if not isinstance(manifest_repos, list) or landscape is _UNREADABLE:
        return []
    landscape_pins = {
        item["id"]: item.get("commit_pin")
        for item in _items(_perimeter(landscape), "repos")
        if isinstance(item.get("id"), str)
    }
    shared = [
        repo
        for repo in manifest_repos
        if isinstance(repo, dict) and isinstance(repo.get("id"), str) and repo["id"] in landscape_pins
    ]
    return [
        Violation(
            MANIFEST_PIN_MISMATCH,
            MANIFEST_PATH,
            f"repo {repo['id']!r}: manifest commit_pin {repo.get('commit_pin')!r} "
            f"differs from landscape commit_pin {landscape_pins[repo['id']]!r}",
        )
        for repo in shared
        if repo.get("commit_pin") != landscape_pins[repo["id"]]
    ]


def _landscape_sha_violations(layout: _Layout, discovery: dict) -> list[Violation]:
    recorded = discovery.get("landscape_sha")
    path = layout.root / LANDSCAPE_PATH
    if not isinstance(recorded, str) or not path.is_file():
        return []
    try:
        actual = file_sha256(path)
    except (UnicodeDecodeError, OSError):
        return []  # already reported while loading the landscape
    if actual == recorded:
        return []
    return [Violation(
        LANDSCAPE_SHA_MISMATCH,
        MANIFEST_PATH,
        f"discovery.landscape_sha {recorded} differs from the hash of {LANDSCAPE_PATH}: {actual}",
    )]


def _declared_count_violations(discovery: dict, rows: list[Row]) -> list[Violation]:
    """``declared_claims`` / ``unverified_declared`` against the last revision of each claim."""
    declared = [data for data in project_last_rev(rows).values() if data.get("kind") == "declared"]
    expected = {
        "declared_claims": len(declared),
        "unverified_declared": sum(1 for data in declared if data.get("status") == "declared"),
    }
    return [
        Violation(
            DECLARED_COUNT_MISMATCH,
            MANIFEST_PATH,
            f"discovery.{key} is {discovery[key]} but the last revisions of {CLAIMS_PATH} give {count}",
        )
        for key, count in expected.items()
        if _is_integer(discovery.get(key)) and discovery[key] != count
    ]


def _manifest_violations(
    layout: _Layout, manifest: Any, landscape: Any, claims: list[Row] | None
) -> list[Violation]:
    if not isinstance(manifest, dict):
        return []
    found = _pin_violations(manifest, landscape)
    discovery = manifest.get("discovery")
    if isinstance(discovery, dict):
        found += _landscape_sha_violations(layout, discovery)
        if claims is not None:
            found += _declared_count_violations(discovery, claims)
    return found


def _stale_violations(layout: _Layout, claims: list[Row] | None, facts: dict[str, dict] | None) -> list[Violation]:
    """LANDSCAPE_STALE (DP03-3), RELATIONS_STALE (DP04a-9): the file is stale, missing or (relations) unreadable."""
    if claims is None or facts is None:
        return []
    last = project_last_rev(claims).values()
    found: list[Violation] = []
    for code, path, reason_of, missing_ok in _PROJECTIONS:
        try:
            reason = reason_of(_read_text(layout.root / path, YAML), last, facts)
        except _Unreadable as exc:
            if not missing_ok:  # the landscape: _load_landscape already reports it (MISSING_FILE, YAML)
                continue
            exists = (layout.root / path).exists()
            reason = f"the file cannot be read: {exc.message}" if exists else reason_of(None, last, facts)
        found += [Violation(code, path, reason)] if reason else []
    return found


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def _index_facts(rows: list[Row] | None) -> dict[str, dict] | None:
    """Fact id -> fact data of the lines that carry a string ``fact_id`` (``None``: unreadable file)."""
    if rows is None:
        return None
    return {row.data["fact_id"]: row.data for row in rows if isinstance(row.data.get("fact_id"), str)}


def _landscape_pins(landscape: Any) -> dict[str, str | None] | None:
    """Commit pin of each repo of ``perimeter.repos`` (``None``: it has none), or ``None`` without a usable repo list."""
    if _landscape_repo_ids(landscape) is None:
        return None
    pins: dict[str, str | None] = {}
    for item in _items(_perimeter(landscape), "repos"):
        if isinstance(item.get("id"), str):
            pins[item["id"]] = item["commit_pin"] if isinstance(item.get("commit_pin"), str) else None
    return pins


def _checkout_config(local: _SdlcLocal, checkouts_dir: Path | str | None) -> dict[str, str]:
    """The string keys of ``.sdlc-local.json``; ``checkouts_dir``, when given, replaces ``asis_checkouts_dir``.

    The argument is a path as the caller wrote it: a relative one is relative to the current
    directory, unlike the value of the key, which is relative to the project root.
    """
    cfg = {key: value for key, value in (local.document or {}).items() if isinstance(value, str)}
    if checkouts_dir is not None:
        cfg[CHECKOUTS_DIR_KEY] = str(Path(checkouts_dir).absolute())
    return cfg


def _evidence_violations(layout: _Layout, evidence: list[Row] | None, code_facts: _CodeFacts) -> list[Violation]:
    """SCHEMA, FACT_ID_MISMATCH and SPAN_* of every evidence line (``None``: the file is unreadable)."""
    if evidence is None:
        return []
    return [
        *_row_schema_violations("evidence", evidence, EVIDENCE_PATH),
        *(violation for row in evidence for violation in _fact_violations(layout, code_facts, row)),
    ]


def check_project_report(
    project_root: Path | str,
    sdlc_local: Path | str | None = None,
    checkouts_dir: Path | str | None = None,
) -> Report:
    """Validate the as-is project under ``project_root``: its violations, and the notes.

    ``sdlc_local`` is the ``.sdlc-local.json`` to read ``asis_repos`` and ``asis_checkouts_dir``
    from; ``None`` means ``<project_root>/.sdlc-local.json`` when it exists. ``checkouts_dir``,
    when given, is where the code repos are cloned and wins over ``asis_checkouts_dir`` (default
    ``<project_root>/as-is/.checkouts``). The violations are sorted by ``(where, code)`` (then by
    message, for a stable order) and have no exact duplicates. Every snapshot of a code repo is
    closed before the function returns.
    """
    layout = _Layout.of(project_root)
    manifest, found = _load_json_file(layout.root / MANIFEST_PATH, MANIFEST_PATH)
    landscape, landscape_problems = _load_landscape(layout)
    claims, claims_problems = _load_ledger(layout, CLAIMS_PATH)
    evidence, evidence_problems = _load_ledger(layout, EVIDENCE_PATH)
    local = _load_sdlc_local(layout, Path(sdlc_local) if sdlc_local is not None else None)
    found = [*found, *landscape_problems, *claims_problems, *evidence_problems, *local.problems]

    if manifest is not _UNREADABLE:
        found += _document_schema_violations("manifest", manifest, MANIFEST_PATH)
    if landscape is not _UNREADABLE:
        found += _document_schema_violations("landscape", landscape, LANDSCAPE_PATH)
    with _CodeFacts(layout.root, _landscape_pins(landscape), _checkout_config(local, checkouts_dir)) as code_facts:
        found += _evidence_violations(layout, evidence, code_facts)
        found += code_facts.unavailable()
    facts = _index_facts(evidence)
    if claims is not None:
        found += _row_schema_violations("claim", claims, CLAIMS_PATH)
        found += _claim_violations(claims, facts)
    if facts is not None and landscape is not _UNREADABLE:
        found += _landscape_citation_violations(layout, landscape, facts)
    found += _stale_violations(layout, claims, facts)
    found += _manifest_violations(layout, manifest, landscape, claims)
    found += _repo_set_violations(local, landscape)
    violations = sorted(set(found), key=lambda violation: (violation.where, violation.code, violation.message))
    asis_repos_missing = local.document is not None and "asis_repos" not in local.document
    return Report(violations=violations, notes=[ASIS_REPOS_NOTE] if asis_repos_missing else [])


def check_project(
    project_root: Path | str,
    sdlc_local: Path | str | None = None,
    checkouts_dir: Path | str | None = None,
) -> list[Violation]:
    """The violations of ``check_project_report`` (same arguments), for callers that need no notes."""
    return check_project_report(project_root, sdlc_local, checkouts_dir).violations
