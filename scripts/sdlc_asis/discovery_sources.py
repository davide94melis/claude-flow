"""Steps 2 and 3 of phase 0: the documents of the client and the census of its repositories (plan 03: DP03-10, DP03-11).

Step 2 brings a document into ``as-is/``, never the original: :func:`store_document` writes the **redacted** text
under a fixed header, so that the repository that is committed holds nothing a person said in confidence. A legacy
document (``kind="legacy"``) also gets the payload the model reads, built by ``egress.build_payload`` from the stored
file under its real path (so the ``L<n>`` the model cites are the lines of the file) and one line in the egress log,
and the model never sees anything but that payload. An authorization (``kind="authorization"``) is stored redacted
and nothing else: it is read by people and cited by the landscape as the evidence of an access.

The stored file is::

    # <title>
    <blank>
    Documento: <slug>        (legacy documents only)
    Data: <doc_date>
    <blank>
    <the redacted text, same number of lines as the original>

Step 3 is the census of the repositories of the client, got by the skill with ``gh api`` after a confirmation: the
package never touches the network. :func:`load_census_export` reads what ``gh`` printed (a list, pages glued one
after the other, or one object per line), :func:`normalize_census` reduces it to the four fields the perimeter needs,
:func:`store_census` writes ``sources/census-<source>.md`` (never over a file that exists: a later census is a
new ``source``) and :func:`census_items` turns each line of that file into a perimeter item anchored on it. A census
is public information about the repositories, not a document of a person: it is neither redacted nor sent to the
model, and its facts are ``census`` / ``static-read`` with the fixed confidence of ``discovery_propose``.

Every failure is a :class:`SourceError` that names the slug, the repository or the line. A message never repeats a
URL, because a URL can hold a credential. The clock is read only by the egress log, through ``now``.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .discovery_answers import item_key
from .egress import EGRESS_LOG, EgressBlocked, Payload, PayloadSource, build_payload, findings, redact
from .rules import AUTHORIZATIONS_DIR
from .spans import normalize_text
from .writer import validate_date

SOURCES_DIR = "as-is/discovery/sources"
WORK_DIR = "as-is/.work/discovery"
LEGACY_PROMPT = "discovery-legacy-doc"
LEGACY_PROMPT_VERSION = "1"
CENSUS_PREFIX = "census-"
NOT_AN_ASSET_ID = "not a valid asset id"

_KINDS = ("legacy", "authorization")
_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")  # a slug, a census source
_LETTER = re.compile(r"[a-z]")
_ASSET_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")  # the grammar of landscape.schema.json
_URL_UNSAFE = re.compile(r"[\s\x00-\x1f\x7f|]")
_CELL_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029|]")
_JSON_SPACE = re.compile(r"\s*")
_URL_FIELDS = ("clone_url", "html_url", "url")  # in order of preference (R03-61)
_KEY_PREFIX = "c"
_TABLE_HEADER = "| id | url | language | archived |"
_TABLE_SEPARATOR = "|---|---|---|---|"
_CELLS = 4


class SourceError(ValueError):
    """A document, a census export or an argument is not valid; the message names the slug, repository or line."""


@dataclass(frozen=True)
class StoredSource:
    """What was written: the path of the file relative to the project root, that of its payload (legacy documents
    only) and the redactions made, by type."""

    path: str
    payload_path: str | None
    redactions: dict[str, int]


@dataclass(frozen=True)
class CensusRow:
    """The four fields of a repository the census keeps; ``language`` and ``archived`` are ``""`` when unknown."""

    id: str
    url: str
    language: str
    archived: str


# ---------------------------------------------------------------------------
# arguments and files
# ---------------------------------------------------------------------------


def _check_name(value: str, label: str) -> str:
    if not isinstance(value, str) or _NAME.fullmatch(value) is None:
        raise SourceError(
            f"{label} {value!r} must be lowercase letters, digits and '-', starting with a letter or a digit"
        )
    return value


def _check_slug(slug: str) -> str:
    _check_name(slug, "slug")
    if _LETTER.search(slug) is None:
        raise SourceError(
            f"the slug {slug!r} has no letter: a name made of digits can be read as a phone number and block the payload"
        )
    if slug.startswith(CENSUS_PREFIX):
        raise SourceError(f"the slug {slug!r} starts with '{CENSUS_PREFIX}', a name kept for the census")
    return slug


def _is_utf8(text: str) -> bool:
    """Whether ``text`` can be written as UTF-8: a lone surrogate (from a JSON escape, say) cannot."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _check_title(title: str) -> str:
    if not isinstance(title, str) or not title.strip():
        raise SourceError("the title must be a non-empty string")
    title = title.strip()
    if len(title.splitlines()) != 1:
        raise SourceError("the title must be on one line")
    if not _is_utf8(title):
        raise SourceError("the title holds a character that cannot be written as UTF-8 (a lone surrogate)")
    return title


def _check_date(value: str) -> str:
    try:
        return validate_date(value)
    except ValueError as exc:
        raise SourceError(str(exc)) from exc


def _normalized_text(text: str) -> str:
    """``text`` with LF line ends, no BOM and a final LF, as ``spans.normalize_text`` reads a file (R03-59)."""
    if not isinstance(text, str):
        raise SourceError("the text must be a string")
    try:
        body = normalize_text(text.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise SourceError("the text holds a character that cannot be written as UTF-8 (a lone surrogate)") from exc
    if not body.strip():
        raise SourceError("the text is empty: there is nothing to store")
    return body if body.endswith("\n") else body + "\n"


def _write(root: Path, rel: str, text: str, *, replace: bool) -> None:
    """Write ``text`` as UTF-8 bytes (so LF stays LF on Windows); without ``replace`` a file that exists is refused."""
    path = root / rel
    try:
        data = text.encode("utf-8")  # before anything is created: a failure here leaves no file and no folder
    except UnicodeEncodeError as exc:
        raise SourceError(f"{rel} cannot be written: the text holds a character that is not valid UTF-8") from exc
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SourceError(f"{rel} cannot be written: {exc.strerror or exc}") from exc
    try:
        with path.open("wb" if replace else "xb") as handle:
            handle.write(data)
    except FileExistsError as exc:
        raise SourceError(f"{rel} already exists: a stored source is never overwritten") from exc
    except OSError as exc:
        raise SourceError(f"{rel} cannot be written: {exc.strerror or exc}") from exc


# ---------------------------------------------------------------------------
# a document of the client
# ---------------------------------------------------------------------------


def _header(kind: str, slug: str, title: str, doc_date: str) -> str:
    lines = [f"# {title}", ""]
    if kind == "legacy":
        lines.append(f"Documento: {slug}")
    lines += [f"Data: {doc_date}", ""]
    return "\n".join(lines) + "\n"


def _refuse_leftovers(slug: str, stored: str) -> None:
    """An authorization has no payload to check it, so the redacted text is checked here."""
    left = findings(stored)
    if left:
        detail = ", ".join(f"{kind}={count}" for kind, count in left.items())
        raise SourceError(
            f"{slug}: the text still matches a personal-data detector after redaction ({detail}); nothing was stored"
        )


def _legacy_payload(root: Path, slug: str, rel: str, stored: str, now: Callable[[], datetime]) -> Payload:
    """The payload of the stored file under its real path (R03-56); a block leaves its audit line in the log (R03-57)."""
    source = PayloadSource(rel, stored, "doc", None)
    try:
        return build_payload(
            [source], prompt=LEGACY_PROMPT, prompt_version=LEGACY_PROMPT_VERSION, log_path=root / EGRESS_LOG, now=now
        )
    except EgressBlocked as exc:
        hint = ""
        if findings(rel):
            hint = (
                " (its file name matches a personal-data detector: choose a slug without a run of digits "
                "that looks like a phone number)"
            )
        raise SourceError(
            f"{slug}: {exc}{hint}; nothing was stored, the blocked attempt stays in {EGRESS_LOG}"
        ) from exc
    except OSError as exc:
        raise SourceError(f"{slug}: the egress log cannot be written: {exc.strerror or exc}") from exc


def store_document(
    root: Path,
    *,
    kind: str,
    slug: str,
    title: str,
    doc_date: str,
    text: str,
    now: Callable[[], datetime],
) -> StoredSource:
    """Store ``text`` redacted under the fixed header, and for a legacy document its payload.

    ``kind`` is ``legacy`` (``sources/<slug>.md``, payload in ``as-is/.work/discovery/payload-<slug>.txt`` and one
    line in the egress log) or ``authorization`` (``authorizations/<slug>.md``, nothing else; ``now`` is not read).
    The text is normalized first (LF, no BOM) and the **whole** stored text is redacted, header included, so the
    original has as many lines as the redacted body. The payload and the source are written only after the payload
    is built, the payload first: a file that exists is never overwritten.

    Raises:
        SourceError: an argument is not valid (the slug is lowercase letters, digits and ``-``, with a letter, and is
            never ``census-…``), the file exists, the payload is blocked (no file is written and the log keeps the
            line with ``blocked: true``), or a file cannot be written.
    """
    if kind not in _KINDS:
        raise SourceError(f"kind {kind!r} must be one of: {', '.join(_KINDS)}")
    _check_slug(slug)
    title = _check_title(title)
    date = _check_date(doc_date)
    body = _normalized_text(text)
    root = Path(root)
    folder = SOURCES_DIR if kind == "legacy" else AUTHORIZATIONS_DIR
    rel = f"{folder}/{slug}.md"
    if (root / rel).exists():
        raise SourceError(f"{rel} already exists: a stored source is never overwritten")
    redaction = redact(_header(kind, slug, title, date) + body, language=None)
    if kind == "authorization":
        _refuse_leftovers(slug, redaction.text)
        _write(root, rel, redaction.text, replace=False)
        return StoredSource(rel, None, redaction.counts)
    payload = _legacy_payload(root, slug, rel, redaction.text, now)
    payload_rel = f"{WORK_DIR}/payload-{slug}.txt"
    _write(root, payload_rel, payload.text, replace=True)
    _write(root, rel, redaction.text, replace=False)
    return StoredSource(rel, payload_rel, redaction.counts)


# ---------------------------------------------------------------------------
# the census: from the export to rows
# ---------------------------------------------------------------------------


def _check_url(name: str, url: str) -> None:
    if not url or _URL_UNSAFE.search(url):
        raise SourceError(f"{name}: the url is empty or holds a space, a control character or '|'")
    try:
        parts = urlsplit(url)
        credentials = parts.username is not None or parts.password is not None
    except ValueError:  # the error of urlsplit may quote the netloc, so it is not repeated
        raise SourceError(f"{name}: the url cannot be parsed") from None
    if credentials:
        raise SourceError(f"{name}: the url carries credentials: use the url without user information")
    if parts.query or parts.fragment:
        raise SourceError(
            f"{name}: the url has a query string or a fragment: a clone url has neither, and either can carry a secret"
        )
    secrets = findings(url).get("SECRET", 0)  # only secrets: a phone-like repo name or `git@host:` is not a refusal
    if secrets:
        raise SourceError(f"{name}: the url matches a secret detector (SECRET={secrets}); it is not repeated")


def _check_row(row: CensusRow) -> None:
    """Raise :class:`SourceError`, naming the repository, if ``row`` could not be a line of the census file."""
    cells = (row.id, row.url, row.language, row.archived)
    if not all(isinstance(cell, str) for cell in cells):
        raise SourceError(f"{row.id!r}: every cell of a census row must be a string")
    if not all(_is_utf8(cell) for cell in cells):
        raise SourceError(f"{row.id!r}: a cell holds a character that cannot be written as UTF-8 (a lone surrogate)")
    name = row.id
    if _ASSET_ID.fullmatch(name) is None:
        raise SourceError(f"{name!r} is {NOT_AN_ASSET_ID}")
    _check_url(name, row.url)
    if _CELL_UNSAFE.search(row.language) or row.language != " ".join(row.language.split()):
        raise SourceError(f"{name}: the language must be one line of plain text without '|'")
    if row.archived not in ("", "true", "false"):
        raise SourceError(f"{name}: archived must be 'true', 'false' or empty")


def _register(owners: dict[str, tuple[str, str]], key: str, row_id: str, where: str) -> None:
    """Remember the key of an item; two ids that give the same key (R03-52) cannot both be in one census."""
    other = owners.get(key)
    if other is None:
        owners[key] = (row_id, where)
        return
    other_id, other_where = other
    if other_id == row_id:
        raise SourceError(f"{row_id} appears twice in the census ({other_where} and {where})")
    raise SourceError(
        f"{other_id} ({other_where}) and {row_id} ({where}) give the same item key: "
        "ids are compared in lower case, with '_', '.' and '-' alike"
    )


def _entries(export: Any) -> list[Any]:
    if not isinstance(export, list):
        raise SourceError("the census export must be a list of repositories")
    entries: list[Any] = []
    for element in export:
        if isinstance(element, list):  # one page of a paginated export
            entries.extend(element)
        else:
            entries.append(element)
    if not entries:
        raise SourceError("the census export is empty: it lists no repository")
    return entries


def _entry_name(entry: Any, position: int) -> str:
    """The name of the repository: ``name`` wins over ``id``, which counts only as a string (R03-61)."""
    if not isinstance(entry, dict):
        raise SourceError(f"entry {position} of the census export is not an object")
    name = entry.get("name")
    if name is not None and not isinstance(name, str):
        raise SourceError(f"entry {position}: 'name' must be a string")
    if name:
        return name
    identifier = entry.get("id")
    if isinstance(identifier, str) and identifier:
        return identifier
    raise SourceError(f"entry {position} has no 'name' and no string 'id'")


def _entry_url(name: str, entry: dict) -> str:
    for field in _URL_FIELDS:
        value = entry.get(field)
        if value is None or value == "":
            continue
        if not isinstance(value, str):
            raise SourceError(f"{name}: {field!r} must be a string")
        return value
    raise SourceError(f"{name}: it has no 'clone_url', 'html_url' or 'url'")


def _entry_language(name: str, entry: dict) -> str:
    language = entry.get("language")
    if language is None:
        return ""
    if not isinstance(language, str):
        raise SourceError(f"{name}: 'language' must be a string or null")
    return " ".join(language.split())


def _entry_archived(name: str, entry: dict) -> str:
    archived = entry.get("archived")
    if archived is None:
        return ""
    if not isinstance(archived, bool):
        raise SourceError(f"{name}: 'archived' must be true, false or null")
    return "true" if archived else "false"


def load_census_export(text: str) -> list:
    """The JSON values of an export: one list, pages printed one after the other, or one object per line.

    A single list comes back as it is; anything else comes back as the list of the values read, which
    :func:`normalize_census` flattens one level. A leading BOM is dropped. Nothing of the text is repeated in an error.

    Raises:
        SourceError: the text is not JSON (the message gives the line and the column).
    """
    if not isinstance(text, str):
        raise SourceError("the census export must be text")
    text = text.removeprefix("\ufeff")
    decoder = json.JSONDecoder()
    values: list[Any] = []
    position = _JSON_SPACE.match(text, 0).end()
    while position < len(text):
        try:
            value, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError as exc:
            raise SourceError(f"the census export is not JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}") from exc
        except (ValueError, RecursionError) as exc:
            raise SourceError(f"the census export cannot be read as JSON ({type(exc).__name__})") from exc
        values.append(value)
        position = _JSON_SPACE.match(text, position).end()
    if len(values) == 1 and isinstance(values[0], list):
        return values[0]
    return values


def normalize_census(export: Any) -> tuple[list[CensusRow], list[tuple[str, str]]]:
    """The rows of a census export, and the names that were skipped with their reason.

    ``export`` is a list of repositories, or a list of lists (one level, the pages of ``gh api --paginate``). A
    repository is an object with ``name`` (or, when there is none, a string ``id``) and a url from ``clone_url``, then
    ``html_url``, then ``url``; only ``id``, ``url``, ``language`` and ``archived`` are kept. A name outside the grammar
    of the landscape ids (``.github``) is skipped, and listed as ``(name, "not a valid asset id")``.

    Raises:
        SourceError: the export is empty or has no usable repository, an entry has no name, no url or a field of the
            wrong type, a url carries credentials, a query string, a fragment or something a secret detector flags
            (the url is never repeated), or two repositories are the same one (the same id, or ids that give the
            same item key). The message names the repository.
    """
    rows: list[CensusRow] = []
    skipped: list[tuple[str, str]] = []
    owners: dict[str, tuple[str, str]] = {}
    for position, entry in enumerate(_entries(export), start=1):
        name = _entry_name(entry, position)
        if _ASSET_ID.fullmatch(name) is None:
            skipped.append((name if name.isprintable() else ascii(name), NOT_AN_ASSET_ID))
            continue
        row = CensusRow(name, _entry_url(name, entry), _entry_language(name, entry), _entry_archived(name, entry))
        _check_row(row)
        _register(owners, item_key(_KEY_PREFIX, name), name, f"entry {position}")
        rows.append(row)
    if not rows:
        raise SourceError(f"the census export has no repository left: {len(skipped)} name(s) were skipped")
    return rows, skipped


# ---------------------------------------------------------------------------
# the census file and its items
# ---------------------------------------------------------------------------


def render_census(rows: Sequence[CensusRow], *, source: str, date: str) -> str:
    """The text of ``sources/census-<source>.md``: the fixed header and one table row per repository, sorted by id.

    Raises:
        SourceError: ``source`` or ``date`` is not valid, there is no row, a row is not valid or two rows are the
            same repository.
    """
    _check_name(source, "source")
    _check_date(date)
    if not rows:
        raise SourceError("a census with no repository is not stored")
    owners: dict[str, tuple[str, str]] = {}
    for number, row in enumerate(rows, start=1):
        _check_row(row)
        _register(owners, item_key(_KEY_PREFIX, row.id), row.id, f"row {number}")
    lines = [
        f"# Census: {source}", "", f"Documento: {CENSUS_PREFIX}{source}", f"Data: {date}", "",
        _TABLE_HEADER, _TABLE_SEPARATOR,
    ]
    lines += [
        f"| {row.id} | {row.url} | {row.language} | {row.archived} |" for row in sorted(rows, key=lambda row: row.id)
    ]
    return "\n".join(lines) + "\n"


def store_census(root: Path, *, source: str, date: str, rows: Sequence[CensusRow]) -> StoredSource:
    """Write ``sources/census-<source>.md``: no payload, no log line, no redaction, never over a file that exists.

    A census taken later is a new ``source``: the claims anchor on lines of this file, and a cited line is immutable.

    Raises:
        SourceError: as :func:`render_census`, or the file exists, or it cannot be written.
    """
    text = render_census(rows, source=source, date=date)
    rel = f"{SOURCES_DIR}/{CENSUS_PREFIX}{source}.md"
    _write(Path(root), rel, text, replace=False)
    return StoredSource(rel, None, {})


def _census_row(line: str, number: int) -> CensusRow:
    stripped = line.strip()
    if len(stripped) < 2 or not (stripped.startswith("|") and stripped.endswith("|")):
        raise SourceError(f"line {number} is not a row of the table")
    cells = [cell.strip() for cell in stripped[1:-1].split("|")]
    if len(cells) != _CELLS:
        raise SourceError(f"line {number}: a row has {_CELLS} cells, found {len(cells)}")
    row = CensusRow(*cells)
    try:
        _check_row(row)
    except SourceError as exc:
        raise SourceError(f"line {number}: {exc}") from exc
    return row


def _census_item(source: str, row: CensusRow, number: int) -> dict:
    asset = {
        "section": "repos", "id": row.id, "access": "unknown", "owner": "unknown", "probe_allowed": False,
        "url": row.url,
    }
    if row.language:
        asset["language"] = row.language
    return {
        "key": item_key(_KEY_PREFIX, source, row.id),
        "topic": "perimeter",
        "asset": asset,
        "anchor": {"file": f"{SOURCES_DIR}/{CENSUS_PREFIX}{source}.md", "locator": f"L{number}"},
    }


def census_items(text: str, source: str) -> list[dict]:
    """One perimeter item per row of the census file ``text``, anchored on the line of the row.

    An item is a ``repos`` asset with ``access: unknown``, ``owner: unknown``, ``probe_allowed: false``, the ``url``
    and the ``language`` when there is one, and the key ``c-<source>-<id>`` built by ``discovery_answers.item_key``. It
    carries no ``said``: the confidence of a census is fixed. The file is read as ``propose`` reads it, with LF line
    ends and no BOM, and every row is checked again: a hand-edited file cannot slip a credential or a bad id through.

    Raises:
        SourceError: ``text`` is not the census of ``source``, has no table or no row, a row is not valid, or two rows
            are the same repository (the message gives the lines).
    """
    _check_name(source, "source")
    lines = _normalized_text(text).split("\n")
    title = f"# Census: {source}"
    if lines[0] != title:
        raise SourceError(f"this is not the census {source!r}: its first line must be {title!r}")
    if _TABLE_HEADER not in lines:
        raise SourceError(f"the census has no table {_TABLE_HEADER!r}")
    start = lines.index(_TABLE_HEADER)
    if lines[start + 1 : start + 2] != [_TABLE_SEPARATOR]:
        raise SourceError(f"line {start + 2}: the table has no separator row {_TABLE_SEPARATOR!r}")
    items: list[dict] = []
    owners: dict[str, tuple[str, str]] = {}
    for index in range(start + 2, len(lines)):
        if not lines[index].strip():
            continue
        number = index + 1
        row = _census_row(lines[index], number)
        item = _census_item(source, row, number)
        _register(owners, item["key"], row.id, f"line {number}")
        items.append(item)
    if not items:
        raise SourceError("the census table has no rows")
    return items
