"""``landscape.yaml`` as a deterministic projection of the perimeter claims (plan 03: DP03-1, DP03-3).

The landscape of phase 0 is not written by hand: it is the render of the claims of ``topic: perimeter``
(spec 2026-09-15-brownfield-asis-design, section 4.2b). This module holds that projection and the rule that
checks it, and imports neither ``rules`` nor ``writer`` (``rules`` imports it).

* :func:`project_landscape` turns the last revisions of the claims and the indexed evidence facts into the
  landscape document, or ``None`` when no perimeter claim is in play. It validates the result against
  ``landscape.schema.json`` and refuses with :class:`LandscapeError`, naming the claim, anything it cannot
  project: it never drops a field in silence and never raises another exception for a malformed claim.
* :func:`dump_landscape` writes the document with a hand-written emitter: every string between double quotes
  in JSON style, keys in the property order of the schema, assets sorted by ``id``, LF line ends. The bytes
  do not depend on the PyYAML version, so ``landscape_sha`` is reproducible.
* :func:`stale_reason` is the rule ``LANDSCAPE_STALE``: the text of the landscape must be the render of the
  claims, apart from line ends.

Header of the landscape (the spec is silent, plan decisions DP03-3 and R03-89): ``discovery_mode`` is
``interview`` when a fact cited by a perimeter claim has the extractor ``interview``, else ``legacy-doc`` when
one has ``legacy-doc``, else ``degraded-3``; the authorization facts (a file under ``AUTHORIZATIONS_PREFIX``,
which carry the extractor ``interview`` too) are not counted, they declare nothing: otherwise a perimeter
declared by a document with one granted asset, which must cite an authorization, would read as an interview.
``declared_by`` is the projection of the oldest ``person`` claim (in
``interview``), of the oldest ``document`` claim (in ``legacy-doc``), or ``{kind: none, reason:
no-interlocutor}`` (in ``degraded-3``); on a tie the smaller claim id wins. ``revalidated_at`` is the latest
``declared_by.date`` or ``doc_date`` of the perimeter claims, whatever their kind: a perimeter claim declared
by ``none`` carries no date, so a perimeter made only of those cannot be projected.

Limit: whether a fact is an authorization is decided on the text of its ``source_file`` (a file under
``AUTHORIZATIONS_PREFIX``, no ``..`` or ``.`` segment, no character that a path cannot hold), without touching
the file system; the validator decides it on the resolved path, which only differs for a symbolic link.
"""
from __future__ import annotations

import json
import re
from types import MappingProxyType
from typing import Any, Iterable, Mapping, NamedTuple

from .schemas import validate_document

PERIMETER_SECTIONS: tuple[str, ...] = ("repos", "databases", "interfaces", "batch", "out_of_scope")
AUTHORIZATIONS_PREFIX = "as-is/discovery/authorizations/"  # local: rules imports this module, not the reverse

_ASSET_HEAD = ("id", "access", "owner", "blocker", "probe_allowed", "access_evidence")
# Property order of landscape.schema.json, fixed here and checked against the schema by a test (R03-24).
PERIMETER_KEYS: tuple[str, ...] = ("discovery_mode", "revalidated_at", "declared_by", *PERIMETER_SECTIONS)
DECLARED_BY_KEYS: tuple[str, ...] = ("kind", "role", "date", "title", "doc_date", "reason")
SECTION_KEYS: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "repos": (*_ASSET_HEAD, "url", "commit_pin", "language"),
    "databases": (*_ASSET_HEAD, "engine", "env"),
    "interfaces": (*_ASSET_HEAD, "kind", "protocol", "direction", "counterparty", "env"),
    "batch": (*_ASSET_HEAD, "scheduler", "declared_cadence"),
    "out_of_scope": ("id", "reason", "evidence"),
})

CANNOT_RENDER = "the landscape cannot be rendered from the perimeter claims"
_NO_INTERLOCUTOR = {"kind": "none", "reason": "no-interlocutor"}
_DERIVED_KEYS = frozenset({"access_evidence", "evidence"})  # taken from the facts of the claim, not from its asset
_DECLARER_KIND = {"interview": "person", "legacy-doc": "document"}  # degraded-3: nobody declared the perimeter
_DECLARER_FIELDS = {"person": ("role", "date"), "document": ("title", "doc_date")}  # the last one is the date
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PATH_CHARS = r'[^\x00-\x1f\\/:*?"<>|]+'
_AUTHORIZATION_REST = re.compile(f"{_PATH_CHARS}(?:/{_PATH_CHARS})*")
_SCHEMA_ERROR_PATH = re.compile(r"at 'perimeter/([a-z_]+)/([0-9]+)(?:/[^']*)?'")
# What `json.dumps(ensure_ascii=False)` leaves raw but a YAML double-quoted scalar cannot hold (R03-20): DEL and
# the C1 controls (a reader error, and U+0085 is also a line break that would be folded), the Unicode line and
# paragraph separators (line breaks), and the two non-characters the reader refuses.
_NEEDS_ESCAPE = re.compile(r"[\x7f-\x9f\u2028\u2029\ufffe\uffff]")


class LandscapeError(ValueError):
    """The perimeter claims cannot be projected into a valid landscape, or a document cannot be written."""


class _Declaration(NamedTuple):
    claim_id: str
    header: dict[str, str]  # {kind, role, date} | {kind, title, doc_date} | {kind}
    date: str | None


class _Entry(NamedTuple):
    claim_id: str
    section: str
    item: dict[str, Any]
    evidence: list[str]
    declaration: _Declaration


# ---------------------------------------------------------------------------
# reading one claim
# ---------------------------------------------------------------------------


def _claim_name(claim: dict, position: int) -> str:
    claim_id = claim.get("id")
    return claim_id if isinstance(claim_id, str) and claim_id else f"#{position}"


def _text(name: str, label: str, value: Any) -> Any:
    """``value`` itself; a string that cannot be written as UTF-8 (a lone surrogate, R20) is refused."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise LandscapeError(f"claim {name}: {label} is not valid UTF-8 text ({exc.reason})") from exc
    return value


def _declaration(name: str, claim: dict) -> _Declaration:
    declared = claim.get("declared_by")
    if not isinstance(declared, dict):
        raise LandscapeError(f"claim {name}: declared_by must be an object, found {type(declared).__name__}")
    kind = declared.get("kind")
    if kind == "none":
        return _Declaration(name, {"kind": "none"}, None)
    fields = _DECLARER_FIELDS.get(kind) if isinstance(kind, str) else None
    if fields is None:
        raise LandscapeError(f"claim {name}: declared_by.kind must be person, document or none, found {kind!r}")
    header = {"kind": kind}
    for field in fields:
        if not isinstance(declared.get(field), str):
            raise LandscapeError(f"claim {name}: declared_by.{field} must be a string for a {kind}")
        header[field] = _text(name, f"declared_by.{field}", declared[field])
    date = header[fields[1]]
    if not _DATE.fullmatch(date):
        raise LandscapeError(f"claim {name}: declared_by.{fields[1]} must be a date YYYY-MM-DD, found {date!r}")
    return _Declaration(name, header, date)


def _evidence(name: str, claim: dict) -> list[str]:
    evidence = claim.get("evidence")
    if not isinstance(evidence, list) or not all(isinstance(fact_id, str) for fact_id in evidence):
        raise LandscapeError(f"claim {name}: evidence must be a list of fact ids")
    return [_text(name, "evidence", fact_id) for fact_id in evidence]


def _asset(name: str, claim: dict) -> tuple[str, dict]:
    asset = claim.get("asset")
    if not isinstance(asset, dict):
        raise LandscapeError(f"claim {name}: a perimeter claim needs an asset object, found {type(asset).__name__}")
    section, asset_id = asset.get("section"), asset.get("id")
    if not isinstance(section, str) or section not in SECTION_KEYS:
        sections = ", ".join(PERIMETER_SECTIONS)
        raise LandscapeError(f"claim {name}: asset.section must be one of {sections}, found {section!r}")
    if not isinstance(asset_id, str):
        raise LandscapeError(f"claim {name}: asset.id must be a string, found {asset_id!r}")
    allowed = set(SECTION_KEYS[section]) - _DERIVED_KEYS
    unknown = sorted(str(key) for key in asset if key != "section" and key not in allowed)
    if unknown:
        raise LandscapeError(f"claim {name}: asset field {', '.join(unknown)} is not a property of {section}")
    return section, asset


def _is_authorization(fact: Any) -> bool:
    source_file = fact.get("source_file") if isinstance(fact, dict) else None
    if not isinstance(source_file, str) or not source_file.startswith(AUTHORIZATIONS_PREFIX):
        return False
    rest = source_file[len(AUTHORIZATIONS_PREFIX):]
    return bool(_AUTHORIZATION_REST.fullmatch(rest)) and not {".", ".."} & set(rest.split("/"))


def _item(name: str, section: str, asset: dict, evidence: list[str], facts: Mapping[str, dict]) -> dict[str, Any]:
    item = {
        key: _text(name, f"asset.{key}", asset[key])
        for key in SECTION_KEYS[section]
        if key in asset and key not in _DERIVED_KEYS
    }
    if section == "out_of_scope":
        if not evidence:
            raise LandscapeError(f"claim {name}: out_of_scope/{item['id']} cites no fact (the first is its evidence)")
        item["evidence"] = evidence[0]
        return item
    authorization = next((fact_id for fact_id in evidence if _is_authorization(facts.get(fact_id))), None)
    if authorization is not None:
        item["access_evidence"] = authorization
    elif item.get("access") == "granted":
        raise LandscapeError(
            f"claim {name}: {section}/{item['id']} is granted but none of its facts is an authorization "
            f"(a file under {AUTHORIZATIONS_PREFIX})"
        )
    return item


def _entry(position: int, claim: dict, facts: Mapping[str, dict]) -> _Entry:
    name = _claim_name(claim, position)
    section, asset = _asset(name, claim)
    evidence = _evidence(name, claim)
    return _Entry(name, section, _item(name, section, asset, evidence, facts), evidence, _declaration(name, claim))


# ---------------------------------------------------------------------------
# the projection
# ---------------------------------------------------------------------------


def _extractors(entries: list[_Entry], facts: Mapping[str, dict]) -> set[str]:
    """The extractors of the declaration facts the claims cite: an authorization fact declares nothing (R03-89)."""
    found = set()
    for entry in entries:
        for fact_id in entry.evidence:
            fact = facts.get(fact_id)
            if isinstance(fact, dict) and isinstance(fact.get("extractor"), str) and not _is_authorization(fact):
                found.add(fact["extractor"])
    return found


def _mismatch(mode: str, wanted: str, declarations: list[_Declaration]) -> LandscapeError:
    found = ", ".join(f"{d.claim_id} ({d.header['kind']})" for d in sorted(declarations, key=lambda d: d.claim_id))
    return LandscapeError(
        f"the discovery mode is {mode}, but no perimeter claim is declared by a {wanted}; "
        f"the perimeter claims are {found}"
    )


def _header(entries: list[_Entry], facts: Mapping[str, dict]) -> dict[str, Any]:
    extractors = _extractors(entries, facts)
    mode = "interview" if "interview" in extractors else "legacy-doc" if "legacy-doc" in extractors else "degraded-3"
    declarations = [entry.declaration for entry in entries]
    wanted = _DECLARER_KIND.get(mode)
    if wanted is None:
        declared_by = dict(_NO_INTERLOCUTOR)
    else:
        candidates = [d for d in declarations if d.header["kind"] == wanted and d.date is not None]
        if not candidates:
            raise _mismatch(mode, wanted, declarations)
        declared_by = dict(min(candidates, key=lambda d: (d.date, d.claim_id)).header)
    dates = [d.date for d in declarations if d.date is not None]
    if not dates:
        raise LandscapeError(
            "no perimeter claim carries a declaration date (declared_by.date or declared_by.doc_date): "
            "revalidated_at cannot be derived"
        )
    return {"discovery_mode": mode, "revalidated_at": max(dates), "declared_by": declared_by}


def _sections(entries: list[_Entry]) -> tuple[dict[str, list[dict]], dict[tuple[str, int], str]]:
    """The items per section, sorted by ``id``, and the claim behind each ``(section, index)``."""
    first_claim: dict[tuple[str, str], str] = {}
    for entry in entries:
        key = (entry.section, entry.item["id"])
        if key in first_claim:
            raise LandscapeError(
                f"claims {first_claim[key]} and {entry.claim_id} both describe {entry.section}/{key[1]}: "
                "revise one of them (an asset has one claim)"
            )
        first_claim[key] = entry.claim_id
    items: dict[str, list[dict]] = {}
    owners: dict[tuple[str, int], str] = {}
    for section in PERIMETER_SECTIONS:
        chosen = sorted((entry for entry in entries if entry.section == section), key=lambda entry: entry.item["id"])
        items[section] = [entry.item for entry in chosen]
        owners.update({(section, index): entry.claim_id for index, entry in enumerate(chosen)})
    return items, owners


def _named_error(message: str, owners: Mapping[tuple[str, int], str]) -> str:
    """A schema error with the claim behind the item it points at, when the path says which item."""
    match = _SCHEMA_ERROR_PATH.match(message)
    claim_id = owners.get((match.group(1), int(match.group(2)))) if match else None
    return message if claim_id is None else f"{message} (claim {claim_id})"


def project_landscape(claims: Iterable[dict], facts: Mapping[str, dict]) -> dict | None:
    """The landscape document of the perimeter claims, or ``None`` when there is none.

    ``claims`` are the last revisions (the ones of other topics, and the ``refuted`` ones, are not part of the
    projection); ``facts`` maps a fact id to its evidence line.

    Raises:
        LandscapeError: a perimeter claim is malformed or has a field its section does not have, a granted
            asset has no authorization fact, two claims describe one asset, no declaration gives the header,
            or the result does not pass ``landscape.schema.json``. The message names the claim.
    """
    claims = list(claims)
    entries: list[_Entry] = []
    for position, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            raise LandscapeError(f"claim #{position} is not an object")
        if claim.get("topic") == "perimeter" and claim.get("status") != "refuted":
            entries.append(_entry(position, claim, facts))
    if not entries:
        return None
    items, owners = _sections(entries)
    perimeter = _header(entries, facts)
    perimeter["repos"] = items["repos"]
    perimeter.update({section: items[section] for section in PERIMETER_SECTIONS[1:] if items[section]})
    document = {"perimeter": perimeter}
    errors = validate_document("landscape", document)
    if errors:
        detail = "; ".join(_named_error(error, owners) for error in errors)
        raise LandscapeError(f"the perimeter claims do not make a valid landscape: {detail}")
    return document


# ---------------------------------------------------------------------------
# the emitter
# ---------------------------------------------------------------------------


def _scalar(path: str, value: Any) -> str:
    """A string between double quotes, JSON style, or a YAML boolean."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if not isinstance(value, str):
        raise LandscapeError(f"{path} must be a string or a boolean, found {type(value).__name__}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise LandscapeError(f"{path} is not valid UTF-8 text ({exc.reason})") from exc
    quoted = json.dumps(value, ensure_ascii=False)
    return _NEEDS_ESCAPE.sub(lambda match: "\\u" + format(ord(match.group()), "04x"), quoted)


def _flat(path: str, data: Any, order: tuple[str, ...]) -> list[str]:
    """The ``key: value`` lines of a flat mapping in ``order``; a key that is not in ``order`` is refused."""
    if not isinstance(data, dict):
        raise LandscapeError(f"{path} must be an object, found {type(data).__name__}")
    _refuse_unknown(path, data, order)
    return [f"{key}: {_scalar(f'{path}.{key}', data[key])}" for key in order if key in data]


def _section_lines(section: str, items: Any) -> list[str]:
    if items is None or items == []:
        return ["  repos: []"] if section == "repos" else []  # repos is required, the other sections are optional
    path = f"perimeter.{section}"
    if not isinstance(items, list):
        raise LandscapeError(f"{path} must be a list, found {type(items).__name__}")
    lines = [f"  {section}:"]
    for index, item in enumerate(items):
        body = _flat(f"{path}[{index}]", item, SECTION_KEYS[section]) or ["{}"]
        lines.append(f"    - {body[0]}")
        lines.extend(f"      {line}" for line in body[1:])
    return lines


def _refuse_unknown(path: str, data: dict, order: tuple[str, ...]) -> None:
    unknown = sorted(str(key) for key in data if key not in order)
    if unknown:
        raise LandscapeError(f"{path} has keys that the landscape schema does not know: {', '.join(unknown)}")


def dump_landscape(document: dict) -> str:
    """The text of a landscape document: LF line ends, a final newline, the same bytes for the same document.

    ``repos`` is always written (it is required, as ``repos: []`` when empty); the other empty sections are left out.

    Raises:
        LandscapeError: the document has a key the schema does not know, a value that is neither a string nor
            a boolean, or a string that cannot be encoded in UTF-8.
    """
    if not isinstance(document, dict) or set(document) != {"perimeter"}:
        raise LandscapeError("a landscape document is an object with the single key perimeter")
    perimeter = document["perimeter"]
    if not isinstance(perimeter, dict):
        raise LandscapeError(f"perimeter must be an object, found {type(perimeter).__name__}")
    _refuse_unknown("perimeter", perimeter, PERIMETER_KEYS)
    lines = ["perimeter:"]
    for key in ("discovery_mode", "revalidated_at"):
        if key in perimeter:
            lines.append(f"  {key}: {_scalar('perimeter.' + key, perimeter[key])}")
    if "declared_by" in perimeter:
        body = _flat("perimeter.declared_by", perimeter["declared_by"], DECLARED_BY_KEYS)
        lines.extend(["  declared_by:", *(f"    {line}" for line in body)] if body else ["  declared_by: {}"])
    for section in PERIMETER_SECTIONS:
        lines.extend(_section_lines(section, perimeter.get(section)))
    return "\n".join(lines) + "\n"


def render_landscape_text(claims: Iterable[dict], facts: Mapping[str, dict]) -> str | None:
    """The text of the landscape of ``claims`` (see :func:`project_landscape`), or ``None`` without perimeter claims."""
    document = project_landscape(claims, facts)
    return None if document is None else dump_landscape(document)


def _first_difference(actual: str, rendered: str) -> int:
    """The 1-based number of the first line where the two texts differ (past the shorter one, if it is a prefix)."""
    actual_lines, rendered_lines = actual.split("\n"), rendered.split("\n")
    for number, (have, want) in enumerate(zip(actual_lines, rendered_lines), start=1):
        if have != want:
            return number
    return min(len(actual_lines), len(rendered_lines)) + 1


def stale_reason(landscape_text: str, claims: Iterable[dict], facts: Mapping[str, dict]) -> str | None:
    """Why ``landscape_text`` is not the landscape of the perimeter claims, or ``None`` when it is (or there are none).

    The comparison ignores line ends (CRLF and CR count as LF). A perimeter that cannot be projected is a reason
    too, and the function never raises for it: the validator that calls it must report, not fail.
    """
    claims = list(claims)
    try:
        rendered = render_landscape_text(claims, facts)
    except LandscapeError as exc:
        return f"{CANNOT_RENDER}: {exc}"
    if rendered is None:
        return None
    actual = landscape_text.replace("\r\n", "\n").replace("\r", "\n")
    if actual == rendered:
        return None
    line = _first_difference(actual, rendered)
    return (
        f"the landscape differs from the render of the perimeter claims (first difference at line {line}): "
        "render it again with discovery-render"
    )
