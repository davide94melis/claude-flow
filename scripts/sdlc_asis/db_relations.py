"""``relations.accepted.yaml`` as a deterministic projection of the relation claims (plan 04a: DP04a-8, DP04a-9).

The accepted foreign keys of phase 2 are not written by hand: the file is the render of the claims that carry a
``relation``, at their last revision and with the status ``inferred`` or ``confirmed``, sorted by relation id. Two
more files come out of the same render, for the tools of the 04d: ``relations.tbls.yml`` (the ``relations:`` section
of tbls) and ``relations.schemacrawler.yml`` (an attributes file with ``implicit-associations``). The module is
pure: it imports neither ``rules`` nor ``writer`` (``rules`` imports it), and it holds the constants that the other
modules of phase 2 share (the paths, the signals of a candidate, the classes of a table, the name and the version of
the prompt).

* :func:`accepted_relations` reads the claims and the indexed evidence facts into the entries of the file. It is
  total: whatever a claim holds, the only error is :class:`RelationsError`, which names the claim, because the
  validator runs on claims that do not pass the schema or cite facts that do not exist.
* :func:`render_relations`, :func:`render_tbls` and :func:`render_schemacrawler` write the three files with a
  hand-written emitter: strings between double quotes in JSON style, lists inline, LF line ends, a final newline.
  The bytes do not depend on the PyYAML version. Read the files back with ``yaml.safe_load``: the loader of the
  landscape keeps a number a string.
* :func:`stale_reason` is the rule ``RELATIONS_STALE``: the text of the file must be the render of the claims,
  apart from line ends; a missing file is stale only when at least one relation is accepted.

``confidence`` of an entry is the highest confidence among the facts of the claim whose extractor ends with
``+llm`` (the adjudication of the model), or among all its facts when there is none. ``evidence`` lists the unique
pairs (``source_file``, first line of the locator), sorted by file and then by line as a number.

Limit: a hand edit of ``relations.tbls.yml`` or ``relations.schemacrawler.yml`` is not covered by
``RELATIONS_STALE``; the golden test of the demo fixes the two derived files.
"""
from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from typing import Any

from .discovery_landscape import LandscapeError, _first_difference, _scalar
from .spans import parse_locator

RELATIONS_PATH = "as-is/db/relations.accepted.yaml"
TBLS_PATH = "as-is/db/relations.tbls.yml"
SCHEMACRAWLER_PATH = "as-is/db/relations.schemacrawler.yml"
RELATIONS_FORMAT = "sdlc-asis-relations/1"

# The signals of a candidate, in the order of the table of the plan (DP04a-6); claim.schema.json repeats them.
SIGNALS: tuple[str, ...] = (
    "orm-declared", "join-in-code", "probe-clean", "comment-mention", "name-match", "name-similar",
    "parent-name", "child-indexed", "type-exact", "pk-to-pk", "probe-orphans",
)
TABLE_CLASSES: tuple[str, ...] = (
    "entity", "transaction", "lookup", "audit", "history", "junction", "staging", "config", "unknown",
)

# The prompt of the model step: defined once, imported by db_render, db_extract and db_prepare.
PROMPT_NAME = "db-relations"
PROMPT_VERSION = "1"

ACCEPTED_STATUSES = ("inferred", "confirmed")
ENTRY_KEYS: tuple[str, ...] = (
    "id", "table", "columns", "parentTable", "parentColumns", "def", "schema", "parentSchema", "database",
    "claim", "status", "confidence", "signals", "evidence",
)
CANNOT_RENDER = "the relations cannot be rendered from the claims"
SCHEMACRAWLER_HEADER = (
    "# SchemaCrawler attributes file: implicit-associations (17.10+); older releases call the key weak-associations"
)
_LLM_EXTRACTOR_SUFFIX = "+llm"
_AREA_PREFIX = "DB"
_AREA_LENGTH = 10


class RelationsError(ValueError):
    """The relation claims cannot be rendered; the message names the claim."""


# ---------------------------------------------------------------------------
# ids and areas
# ---------------------------------------------------------------------------


def relation_id(relation: Mapping) -> str:
    """``<TABLE>.<C1>[+<C2>...]=<PARENT>.<K1>[+<K2>...]``: the id of a candidate, of a relation and of its entry."""
    child = "+".join(relation["columns"])
    parent = "+".join(relation["parent_columns"])
    return f"{relation['table']}.{child}={relation['parent_table']}.{parent}"


def area_of_table(table: str) -> str:
    """The area of the ids of a claim about ``table``: ``DB`` and its first ten letters or digits (``DBORDINI``)."""
    kept = "".join(char for char in table.upper() if "A" <= char <= "Z" or "0" <= char <= "9")
    return _AREA_PREFIX + kept[:_AREA_LENGTH]


# ---------------------------------------------------------------------------
# reading one claim
# ---------------------------------------------------------------------------


def _label(claim: Any, position: int) -> str:
    claim_id = claim.get("id") if isinstance(claim, dict) else None
    return f"claim {claim_id}" if isinstance(claim_id, str) and claim_id else f"claim #{position}"


def _utf8(label: str, field: str, value: str) -> str:
    """``value``, or a refusal when it cannot be written as UTF-8 (a lone surrogate)."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise RelationsError(f"{label}: {field} is not valid UTF-8 text ({exc.reason})") from exc
    return value


def _string(label: str, field: str, value: Any, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not value and not empty):
        article = "a string" if empty else "a non-empty string"
        raise RelationsError(f"{label}: {field} must be {article}, found {_shown(value)}")
    return _utf8(label, field, value)


def _strings(label: str, field: str, value: Any, *, unique: bool) -> list[str]:
    if not isinstance(value, list):
        raise RelationsError(f"{label}: {field} must be a list, found {type(value).__name__}")
    items = [_string(label, f"{field}[{index}]", item) for index, item in enumerate(value)]
    if unique and len(set(items)) != len(items):
        raise RelationsError(f"{label}: {field} repeats a column")
    return items


def _relation_fields(label: str, relation: Any) -> dict[str, Any]:
    if not isinstance(relation, dict):
        raise RelationsError(f"{label}: relation must be an object, found {type(relation).__name__}")
    fields: dict[str, Any] = {}
    for key in ("table", "parent_table"):
        fields[key] = _string(label, f"relation.{key}", relation.get(key))
    for key in ("columns", "parent_columns"):
        fields[key] = _strings(label, f"relation.{key}", relation.get(key), unique=True)
        if not fields[key]:
            raise RelationsError(f"{label}: relation.{key} must hold at least one column")
    if len(fields["columns"]) != len(fields["parent_columns"]):
        raise RelationsError(
            f"{label}: relation.columns and relation.parent_columns have different lengths "
            f"({len(fields['columns'])} and {len(fields['parent_columns'])})"
        )
    for key in ("schema", "parent_schema", "database"):
        fields[key] = _string(label, f"relation.{key}", relation.get(key, ""), empty=True)
    fields["signals"] = _strings(label, "relation.signals", relation.get("signals", []), unique=False)
    return fields


def _finite(value: Any) -> float | None:
    """``value`` as a float, or ``None`` for a bool, a non-number, nan, inf or an integer too big for a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _shown(value: Any) -> str:
    """A short text for a refused value; the repr of an enormous integer can itself raise, so it is not used."""
    return "an integer" if isinstance(value, int) and not isinstance(value, bool) else f"{value!r:.40}"


def _evidence(label: str, claim: dict, facts: Mapping[str, dict]) -> tuple[list[str], float]:
    """``(the pointers of the evidence, the confidence)`` of the facts that ``claim`` cites."""
    cited = claim.get("evidence")
    if not isinstance(cited, list):
        raise RelationsError(f"{label}: evidence must be a list of fact ids, found {type(cited).__name__}")
    if not cited:
        raise RelationsError(f"{label}: evidence must hold at least one fact id")
    points: set[tuple[str, int]] = set()
    llm: list[float] = []
    every: list[float] = []
    for fact_id in cited:
        if not isinstance(fact_id, str):
            raise RelationsError(f"{label}: evidence must hold fact ids, found {_shown(fact_id)}")
        if fact_id not in facts:
            raise RelationsError(f"{label}: evidence cites the unknown fact {fact_id}")
        fact = facts[fact_id]
        if not isinstance(fact, Mapping):
            raise RelationsError(f"{label}: fact {fact_id} must be an object, found {type(fact).__name__}")
        source = _string(label, f"fact {fact_id} source_file", fact.get("source_file"))
        try:
            start = parse_locator(fact.get("locator"))[0]
        except ValueError as exc:
            raise RelationsError(f"{label}: fact {fact_id} has a bad locator ({exc})") from exc
        extractor = fact.get("extractor")
        if not isinstance(extractor, str):
            raise RelationsError(f"{label}: fact {fact_id} extractor must be a string, found {_shown(extractor)}")
        confidence = _finite(fact.get("confidence"))
        if confidence is None:
            raise RelationsError(
                f"{label}: fact {fact_id} confidence must be a finite number, found {_shown(fact.get('confidence'))}"
            )
        points.add((source, start))
        every.append(confidence)
        if extractor.endswith(_LLM_EXTRACTOR_SUFFIX):
            llm.append(confidence)
    pointers = [f"{source}#L{start}" for source, start in sorted(points)]
    return pointers, max(llm or every)


def _entry(label: str, claim: dict, facts: Mapping[str, dict]) -> dict[str, Any]:
    claim_id = _string(label, "id", claim.get("id"))
    fields = _relation_fields(label, claim["relation"])
    pointers, confidence = _evidence(label, claim, facts)
    return {
        "id": relation_id(fields),
        "table": fields["table"],
        "columns": fields["columns"],
        "parentTable": fields["parent_table"],
        "parentColumns": fields["parent_columns"],
        "def": f"inferred: {claim_id}",
        "schema": fields["schema"],
        "parentSchema": fields["parent_schema"],
        "database": fields["database"],
        "claim": claim_id,
        "status": claim["status"],
        "confidence": confidence,
        "signals": fields["signals"],
        "evidence": pointers,
    }


def accepted_relations(claims: Iterable[dict], facts: Mapping[str, dict]) -> list[dict]:
    """The entries of ``relations.accepted.yaml`` (keys in :data:`ENTRY_KEYS` order), sorted by id.

    ``claims`` are the last revisions; a claim without ``relation``, or whose status is not ``inferred`` or
    ``confirmed``, is not an entry (and a refuted claim is never read any further).

    Raises:
        RelationsError: a claim that is not an object, has no id, a ``relation`` that is not an object or without
            its table and columns, ``columns`` and ``parent_columns`` that are not lists of names, repeat a name or
            differ in length, a fact id that is not in ``facts`` (or a fact that cannot be read), a confidence that
            is not a number, a string that is not UTF-8; or two claims with the same relation id.
    """
    entries: dict[str, dict] = {}
    for position, claim in enumerate(claims, start=1):
        label = _label(claim, position)
        if not isinstance(claim, dict):
            raise RelationsError(f"{label} must be an object, found {type(claim).__name__}")
        if "relation" not in claim or claim.get("status") not in ACCEPTED_STATUSES:
            continue
        entry = _entry(label, claim, facts)
        if entry["id"] in entries:
            raise RelationsError(
                f"{label}: relation {entry['id']} is already the relation of claim {entries[entry['id']]['claim']}"
            )
        entries[entry["id"]] = entry
    return [entries[key] for key in sorted(entries)]


# ---------------------------------------------------------------------------
# the emitters
# ---------------------------------------------------------------------------


def _quote(value: str) -> str:
    """A string between double quotes, JSON style (the emitter of the landscape)."""
    try:
        return _scalar("value", value)
    except LandscapeError as exc:
        raise RelationsError(f"{CANNOT_RENDER}: {exc}") from exc


def _inline(items: list[str]) -> str:
    return "[" + ", ".join(_quote(item) for item in items) + "]"


def _entry_lines(entry: dict[str, Any]) -> list[str]:
    lines = []
    for key in ENTRY_KEYS:
        value = entry[key]
        if key == "confidence":
            text = json.dumps(float(value))
        elif isinstance(value, list):
            text = _inline(value)
        else:
            text = _quote(value)
        lines.append(f"{key}: {text}")
    return [f"  - {lines[0]}", *(f"    {line}" for line in lines[1:])]


def _dump_relations(entries: list[dict]) -> str:
    lines = [f"format: {_quote(RELATIONS_FORMAT)}"]
    if not entries:
        return "\n".join([*lines, "relations: []"]) + "\n"
    lines.append("relations:")
    for entry in entries:
        lines.extend(_entry_lines(entry))
    return "\n".join(lines) + "\n"


def render_relations(claims: Iterable[dict], facts: Mapping[str, dict]) -> str:
    """The text of ``relations.accepted.yaml``: ``format`` and the entries, or ``relations: []``.

    Raises:
        RelationsError: see :func:`accepted_relations`.
    """
    return _dump_relations(accepted_relations(claims, facts))


def _qualified(schema: str, name: str) -> str:
    return f"{schema}.{name}" if schema else name


def render_tbls(relations: list[dict]) -> str:
    """``relations.tbls.yml``: the ``relations:`` section of tbls, with its five keys, from the entries."""
    if not relations:
        return "relations: []\n"
    lines = ["relations:"]
    for entry in relations:
        table = _qualified(entry["schema"], entry["table"])
        parent = _qualified(entry["parentSchema"], entry["parentTable"])
        lines += [
            f"  - table: {_quote(table)}",
            f"    columns: {_inline(entry['columns'])}",
            f"    parentTable: {_quote(parent)}",
            f"    parentColumns: {_inline(entry['parentColumns'])}",
            f"    def: {_quote(entry['def'])}",
        ]
    return "\n".join(lines) + "\n"


def render_schemacrawler(relations: list[dict]) -> str:
    """``relations.schemacrawler.yml``: an attributes file with ``implicit-associations``, from the entries.

    ``column-references`` goes from the column of the parent table to the column of the child table.
    """
    lines = [SCHEMACRAWLER_HEADER, "name: catalog"]
    if not relations:
        return "\n".join([*lines, "implicit-associations: []"]) + "\n"
    lines.append("implicit-associations:")
    for entry in relations:
        pairs = zip(entry["parentColumns"], entry["columns"])
        remark = f"inferred; claim {entry['claim']}; status {entry['status']}"
        lines += [
            f"  - name: {_quote(entry['id'])}",
            "    referenced-table:",
            f"      schema: {_quote(entry['parentSchema'])}",
            f"      name: {_quote(entry['parentTable'])}",
            "    referencing-table:",
            f"      schema: {_quote(entry['schema'])}",
            f"      name: {_quote(entry['table'])}",
            "    column-references:",
            *(f"      {_quote(parent)}: {_quote(child)}" for parent, child in pairs),
            f"    remarks: {_inline([remark])}",
        ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# the rule RELATIONS_STALE
# ---------------------------------------------------------------------------


def stale_reason(text: str | None, claims: Iterable[dict], facts: Mapping[str, dict]) -> str | None:
    """Why ``text`` is not the render of the relation claims, or ``None`` when it is (or nothing is due).

    ``text`` is ``None`` for a file that does not exist: that is stale only with at least one accepted relation. A
    text that exists is always compared with the render (two lines, without relations). The comparison ignores
    line ends. A claim that cannot be rendered is a reason too, and the function never raises for it: the
    validator that calls it must report, not fail.
    """
    claims = list(claims)
    try:
        entries = accepted_relations(claims, facts)
        rendered = _dump_relations(entries)
    except RelationsError as exc:
        return f"{CANNOT_RENDER}: {exc}"
    if text is None:
        if not entries:
            return None
        return f"the file is missing while {len(entries)} relation(s) are accepted: render it again with db-extract"
    actual = text.replace("\r\n", "\n").replace("\r", "\n")
    if actual == rendered:
        return None
    line = _first_difference(actual, rendered)
    return (
        f"the relations differ from the render of the claims (first difference at line {line}): "
        "render them again with db-extract"
    )
