"""The deterministic renders of phase 0 (plan 03, Task 10): landscape, assessment and risks. No model, no clock.

* ``landscape.yaml`` is the projection of the perimeter claims (``discovery_landscape``); it is written only
  when a perimeter claim exists. The hand-written landscape of a project without one is left alone.
* ``assessment.md`` (in ``interaction_language``, ``it`` or ``en``) and ``assessment.en.md`` render the claims of
  ``kind: declared``: a table per topic, the conflict groups and the gaps, with ``status``, ``kind``, the
  confidence of the first fact and the attribution of every claim. ``risks.md`` (English) lists the declared
  risks.
* :func:`render_discovery` writes the files that changed, and only those, then refreshes the manifest with the
  ``card_hashes`` of the renders. It is the renderer that runs after every ``apply`` of the phase.

A render depends on the last revisions of the claims, on the evidence facts they cite, and on the language and
the discovery mode: the ``prompt_version`` that goes into the ``card_hash`` of an assessment carries both
(ruling R03-66), so a render that would come out different is stale.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from .config import interaction_language, read_sdlc_local
from .discovery_landscape import LandscapeError, dump_landscape, project_landscape
from .ledger import project_last_rev, read_jsonl
from .rules import CLAIMS_PATH, EVIDENCE_PATH, LANDSCAPE_PATH, MANIFEST_PATH
from .scan import ScanRefused
from .spans import normalize_text
from .writer import _read_landscape, card_hash, refresh_manifest

__all__ = [
    "ASSESSMENT",
    "ASSESSMENT_EN",
    "RENDER_PROMPT_VERSION",
    "RISKS",
    "render_assessment",
    "render_discovery",
    "render_risks",
]

ASSESSMENT = "as-is/discovery/assessment.md"
ASSESSMENT_EN = "as-is/discovery/assessment.en.md"
RISKS = "as-is/discovery/risks.md"
RENDER_PROMPT_VERSION = "discovery-render-1"

_DEGRADED_MODE = "degraded-3"
_TOPICS = ("perimeter", "architecture", "criticality", "risk", "history")  # order of the sections of assessment.md
_LINE_BREAKS = re.compile(r"\s*[\r\n]+\s*")

# What each language of assessment.md says. The column names ``status``, ``kind`` and ``confidence`` are the field
# names of the claims, kept as they are in every language.
_WORDS: Mapping[str, Mapping[str, Any]] = {
    "it": {
        "title": "Assessment della fase 0 (AS-IS MAP)",
        "banner": (
            "> **COPERTURA RIDOTTA** — il perimetro è stato raccolto senza interlocutore né documento legacy "
            "(degraded-3): quanto segue copre meno di quanto darebbe un'intervista."
        ),
        "mode": "Modalità",
        "mode_unknown": "perimetro non ancora raccolto",
        "revalidated": "Perimetro rivalidato il",
        "declared": "Claim dichiarati",
        "unverified": "Non verificati",
        "gaps": "Gap",
        "attribution": "attribuzione",
        "anchor": "ancora",
        "document": "documento",
        "nobody": "nessuno",
        "conflicts": "Gruppi di conflitto",
        "no_conflicts": "Nessun gruppo di conflitto.",
        "no_gaps": "Nessun gap.",
        "topics": {
            "perimeter": "Perimetro", "architecture": "Architettura", "criticality": "Criticità",
            "risk": "Rischi", "history": "Storia",
        },
    },
    "en": {
        "title": "Assessment of phase 0 (AS-IS MAP)",
        "banner": (
            "> **REDUCED COVERAGE** — the perimeter was collected with no interlocutor and no legacy document "
            "(degraded-3): what follows covers less than an interview would."
        ),
        "mode": "Mode",
        "mode_unknown": "perimeter not yet collected",
        "revalidated": "Perimeter revalidated on",
        "declared": "Declared claims",
        "unverified": "Unverified",
        "gaps": "Gaps",
        "attribution": "attribution",
        "anchor": "anchor",
        "document": "document",
        "nobody": "nobody",
        "conflicts": "Conflict groups",
        "no_conflicts": "No conflict groups.",
        "no_gaps": "No gaps.",
        "topics": {
            "perimeter": "Perimeter", "architecture": "Architecture", "criticality": "Criticality",
            "risk": "Risks", "history": "History",
        },
    },
}


class _Shown(NamedTuple):
    """A claim of ``kind: declared`` resolved against the evidence: what a row of a render needs."""

    id: str
    statement: str
    status: str
    kind: str
    topic: str
    confidence: str
    declared_by: dict
    anchor: str
    group: str | None


# ---------------------------------------------------------------------------
# reading one claim
# ---------------------------------------------------------------------------


def _words(language: str) -> Mapping[str, Any]:
    if language not in _WORDS:
        raise ValueError(f"interaction_language must be one of {', '.join(_WORDS)}, found {language!r}")
    return _WORDS[language]


def _declared(claims: Iterable[dict]) -> list[dict]:
    """The claims of ``kind: declared``, the ones of phase 0; the claims of other phases are not rendered here."""
    found = []
    for position, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            raise ValueError(f"claim #{position} is not an object")
        if claim.get("kind") == "declared":
            found.append(claim)
    return found


def _string(name: str, claim: dict, key: str) -> str:
    value = claim.get(key)
    if not isinstance(value, str):
        raise ValueError(f"claim {name}: {key} must be a string, found {value!r}")
    return value


def _first_fact(name: str, claim: dict, facts: Mapping[str, dict]) -> tuple[str, dict]:
    evidence = claim.get("evidence")
    if not isinstance(evidence, list) or not evidence or not isinstance(evidence[0], str):
        raise ValueError(f"claim {name}: it cites no evidence fact")
    fact = facts.get(evidence[0])
    if not isinstance(fact, dict):
        raise ValueError(f"claim {name}: the evidence fact {evidence[0]} is not in the evidence")
    return evidence[0], fact


def _confidence_and_anchor(name: str, fact_id: str, fact: dict) -> tuple[str, str]:
    confidence = fact.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError(f"claim {name}: the evidence fact {fact_id} has no numeric confidence")
    source, locator = fact.get("source_file"), fact.get("locator")
    if not isinstance(source, str) or not isinstance(locator, str):
        raise ValueError(f"claim {name}: the evidence fact {fact_id} has no source_file and locator")
    return f"{confidence:.2f}", f"{source}:{locator}"


def _shown(claim: dict, facts: Mapping[str, dict]) -> _Shown:
    claim_id = claim.get("id")
    if not isinstance(claim_id, str) or not claim_id:
        raise ValueError(f"a declared claim has no id: {claim!r}")
    topic = _string(claim_id, claim, "topic")
    if topic not in _TOPICS:
        raise ValueError(f"claim {claim_id}: topic must be one of {', '.join(_TOPICS)}, found {topic!r}")
    declared_by = claim.get("declared_by")
    if not isinstance(declared_by, dict):
        raise ValueError(f"claim {claim_id}: declared_by must be an object, found {declared_by!r}")
    fact_id, fact = _first_fact(claim_id, claim, facts)
    confidence, anchor = _confidence_and_anchor(claim_id, fact_id, fact)
    group = claim.get("conflict_group")
    return _Shown(
        claim_id, _string(claim_id, claim, "statement"), _string(claim_id, claim, "status"),
        _string(claim_id, claim, "kind"), topic, confidence, declared_by, anchor,
        group if isinstance(group, str) else None,
    )


def _declared_field(shown: _Shown, key: str) -> str:
    value = shown.declared_by.get(key)
    if not isinstance(value, str):
        raise ValueError(f"claim {shown.id}: declared_by.{key} must be a string for a {shown.declared_by.get('kind')}")
    return value


def _attribution(shown: _Shown, words: Mapping[str, Any]) -> str:
    """Who declared the claim and when: ``name (role), date``, ``document: title, doc_date`` or ``nobody (reason)``."""
    kind = shown.declared_by.get("kind")
    if kind == "person":
        name, role, date = (_declared_field(shown, key) for key in ("name", "role", "date"))
        return f"{name} ({role}), {date}"
    if kind == "document":
        title, doc_date = _declared_field(shown, "title"), _declared_field(shown, "doc_date")
        return f"{words['document']}: {title}, {doc_date}"
    if kind == "none":
        return f"{words['nobody']} ({_declared_field(shown, 'reason')})"
    raise ValueError(f"claim {shown.id}: declared_by.kind must be person, document or none, found {kind!r}")


# ---------------------------------------------------------------------------
# markdown pieces
# ---------------------------------------------------------------------------


def _cell(text: str) -> str:
    """A table cell: one line, and no pipe that would open another column."""
    return _LINE_BREAKS.sub(" ", text).replace("|", "\\|")


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = [f"| {' | '.join(headers)} |", f"| {' | '.join('---' for _ in headers)} |"]
    lines += [f"| {' | '.join(_cell(cell) for cell in row)} |" for row in rows]
    return lines


def _claim_row(shown: _Shown, words: Mapping[str, Any]) -> list[str]:
    return [shown.id, shown.statement, shown.status, shown.kind, shown.confidence, _attribution(shown, words)]


def _gap_table(gaps: Sequence[_Shown], anchor: str) -> list[str]:
    return _table(("id", "statement", anchor), [[gap.id, gap.statement, gap.anchor] for gap in gaps])


def _groups(shown: Sequence[_Shown]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for item in shown:
        if item.group is not None:
            groups.setdefault(item.group, []).append(item.id)
    return dict(sorted(groups.items()))


def _document(lines: list[str]) -> str:
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# the renders
# ---------------------------------------------------------------------------


def _counts(shown: Sequence[_Shown], words: Mapping[str, Any]) -> list[str]:
    unverified = sum(1 for item in shown if item.status == "declared")
    gaps = sum(1 for item in shown if item.status == "gap")
    return [
        f"- {words['declared']}: {len(shown)}",
        f"- {words['unverified']}: {unverified}",
        f"- {words['gaps']}: {gaps}",
    ]


def _header(words: Mapping[str, Any], mode: str | None, revalidated_at: str | None) -> list[str]:
    lines = [f"# {words['title']}"]
    if mode == _DEGRADED_MODE:
        lines.append(words["banner"])
    lines += ["", f"- {words['mode']}: " + (f"`{mode}`" if mode else words["mode_unknown"])]
    if revalidated_at:
        lines.append(f"- {words['revalidated']}: {revalidated_at}")
    return lines


def render_assessment(
    claims: Sequence[dict],
    facts: Mapping[str, dict],
    *,
    language: str,
    mode: str | None,
    revalidated_at: str | None = None,
) -> str:
    """The text of ``assessment.md`` (``language`` ``it``) or ``assessment.en.md`` (``en``).

    ``claims`` are last revisions, ``facts`` maps a fact id to its evidence line; ``mode`` is the
    ``discovery_mode`` of the landscape (``None``: no perimeter yet) and ``revalidated_at`` its date (``None``: the
    line is left out). Only the claims of ``kind: declared`` are shown, whatever the order of ``claims``.

    Raises:
        ValueError: ``language`` is not ``it`` or ``en`` (the message names ``interaction_language``), or a claim
            is malformed or cites a fact that is not in ``facts``; the message names the claim and the fact.
    """
    words = _words(language)
    shown = sorted((_shown(claim, facts) for claim in _declared(claims)), key=lambda item: item.id)
    headers = ("id", "statement", "status", "kind", "confidence", words["attribution"])
    lines = [*_header(words, mode, revalidated_at), *_counts(shown, words)]
    for topic in _TOPICS:
        rows = [_claim_row(item, words) for item in shown if item.topic == topic]
        if rows:
            lines += ["", f"## {words['topics'][topic]}", "", *_table(headers, rows)]
    groups = _groups(shown)
    lines += ["", f"## {words['conflicts']}", ""]
    lines += [f"- {group}: {', '.join(ids)}" for group, ids in groups.items()] or [words["no_conflicts"]]
    gaps = [item for item in shown if item.status == "gap"]
    lines += ["", f"## {words['gaps']}", ""]
    lines += _gap_table(gaps, words["anchor"]) if gaps else [words["no_gaps"]]
    return _document(lines)


def render_risks(claims: Sequence[dict], facts: Mapping[str, dict]) -> str:
    """The text of ``risks.md``: the declared risks (``kind: declared``, ``topic: risk``, ``status`` not ``gap``).

    The risk claims that are gaps (a question nobody could answer) are listed apart, in ``## Gaps``.

    Raises:
        ValueError: a risk claim is malformed or cites a fact that is not in ``facts``; the message names both.
    """
    words = _words("en")
    risks = sorted(
        (_shown(claim, facts) for claim in _declared(claims) if claim.get("topic") == "risk"),
        key=lambda item: item.id,
    )
    rows = [[*_claim_row(item, words), item.anchor] for item in risks if item.status != "gap"]
    gaps = [item for item in risks if item.status == "gap"]
    headers = ("id", "statement", "status", "kind", "confidence", words["attribution"], "source")
    lines = ["# Declared risks", "", *(_table(headers, rows) if rows else ["No declared risks."])]
    lines += ["", "## Gaps", "", *(_gap_table(gaps, words["anchor"]) if gaps else [words["no_gaps"]])]
    return _document(lines)


# ---------------------------------------------------------------------------
# the renderer
# ---------------------------------------------------------------------------


def _same_text(path: Path, text: str) -> bool:
    """Whether the file holds ``text``, line ends aside (a checkout that turned LF into CRLF changed nothing)."""
    try:
        return normalize_text(path.read_bytes()) == text
    except (OSError, ValueError):
        return False


def _write_if_changed(root: Path, rel: str, text: str) -> list[str]:
    """Write ``text`` as UTF-8 with LF line ends unless the file already holds it; the path written, or nothing."""
    target = root / rel
    if _same_text(target, text):
        return []
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text.encode("utf-8"))  # bytes: no platform adds a CR
    return [rel]


def _last_revisions(root: Path) -> list[dict]:
    path = root / CLAIMS_PATH
    if not path.exists():
        return []
    rows, _errors = read_jsonl(path)  # a malformed line is a violation for the validator, not for the render
    return sorted(project_last_rev(rows).values(), key=lambda claim: claim["id"])


def _facts(root: Path) -> dict[str, dict]:
    path = root / EVIDENCE_PATH
    if not path.exists():
        return {}
    rows, _errors = read_jsonl(path)
    return {row.data["fact_id"]: row.data for row in rows if isinstance(row.data.get("fact_id"), str)}


def _perimeter_of(root: Path, document: dict | None) -> dict | None:
    """``perimeter`` of the rendered landscape, else of the hand-written one; ``None`` when there is none."""
    if document is not None:
        return document["perimeter"]
    return _read_landscape(root) if (root / LANDSCAPE_PATH).exists() else None


def _text_of(perimeter: dict | None, key: str) -> str | None:
    value = None if perimeter is None else perimeter.get(key)
    return value if isinstance(value, str) else None


def _landscape_repos(perimeter: dict) -> list[dict]:
    items = perimeter.get("repos")
    return [
        item for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]


def _pinned_repos(perimeter: dict) -> list[dict]:
    """The repos of the landscape that have a ``commit_pin``, as the manifest wants them (a census gives none)."""
    return [
        {"id": item["id"], "commit_pin": item["commit_pin"]}
        for item in _landscape_repos(perimeter)
        if isinstance(item.get("commit_pin"), str)
    ]


def _unpinned_repo_ids(perimeter: dict) -> list[str]:
    """The ids of the repos of the landscape with no ``commit_pin``: a pin the manifest still holds for one is stale."""
    return [item["id"] for item in _landscape_repos(perimeter) if not isinstance(item.get("commit_pin"), str)]


def _card_hashes(claims: Sequence[dict], language: str, mode: str | None, landscape: bool) -> dict[str, str]:
    declared = _declared(claims)
    hashes = {
        ASSESSMENT: card_hash(declared, f"{RENDER_PROMPT_VERSION}:{language}:{mode}"),
        ASSESSMENT_EN: card_hash(declared, f"{RENDER_PROMPT_VERSION}:en:{mode}"),
        RISKS: card_hash([claim for claim in declared if claim.get("topic") == "risk"], RENDER_PROMPT_VERSION),
    }
    if landscape:
        perimeter = [
            claim for claim in claims if claim.get("topic") == "perimeter" and claim.get("status") != "refuted"
        ]
        hashes[LANDSCAPE_PATH] = card_hash(perimeter, RENDER_PROMPT_VERSION)
    return hashes


def _refresh(root: Path, perimeter: dict | None, hashes: Mapping[str, str]) -> list[str]:
    """Refresh the manifest, unless there is neither a landscape nor a manifest (R03-74); the path if it changed."""
    path = root / MANIFEST_PATH
    if perimeter is None and not path.exists():
        return []
    before = path.read_bytes() if path.is_file() else None
    # The landscape is authoritative for the pins, for the ones it gives and for the ones it no longer gives (a later
    # round may revise a granted repo to pending): a merge alone never removes a pin, so the manifest is told to drop it.
    repos = None if perimeter is None else _pinned_repos(perimeter)
    unpinned = None if perimeter is None else _unpinned_repo_ids(perimeter)
    refresh_manifest(root, repos=repos, drop_repos=unpinned, card_hashes=hashes)
    return [MANIFEST_PATH] if path.read_bytes() != before else []


def _render(root: Path) -> list[str]:
    if not root.is_dir():
        raise ValueError(f"{root} is not a directory")  # a typo must not grow a tree of empty folders
    language = interaction_language(read_sdlc_local(root))
    claims = _last_revisions(root)
    facts = _facts(root)
    document = project_landscape(claims, facts)
    landscape = None if document is None else dump_landscape(document)
    perimeter = _perimeter_of(root, document)
    mode, revalidated_at = _text_of(perimeter, "discovery_mode"), _text_of(perimeter, "revalidated_at")
    # Everything is computed before the first write: a language, a claim or a fact that cannot be rendered stops here.
    renders = {
        ASSESSMENT: render_assessment(claims, facts, language=language, mode=mode, revalidated_at=revalidated_at),
        ASSESSMENT_EN: render_assessment(claims, facts, language="en", mode=mode, revalidated_at=revalidated_at),
        RISKS: render_risks(claims, facts),
    }
    if landscape is not None:
        renders = {LANDSCAPE_PATH: landscape, **renders}
    written: list[str] = []
    for rel, text in renders.items():
        written += _write_if_changed(root, rel, text)
    hashes = _card_hashes(claims, language, mode, landscape is not None)
    return written + _refresh(root, perimeter, hashes)


def render_discovery(root: Path | str) -> list[str]:
    """Write the renders of phase 0 under ``root`` and refresh the manifest; return the paths written.

    The landscape is rendered when at least one perimeter claim exists (otherwise a hand-written one is left as it
    is); then ``assessment.md`` (in ``interaction_language``), ``assessment.en.md`` and ``risks.md``. A file is
    written only when its text changed, line ends aside. The manifest takes the ``card_hashes`` of the renders and,
    through ``refresh_manifest``, the ``discovery`` block of the landscape; it is not created while there is no
    landscape and no manifest yet. The returned paths are relative to ``root``, in the order of writing, and
    include the manifest when it changed.

    Raises:
        ScanRefused: the render failed (the message starts with ``the discovery render failed``): ``root`` is not a
            folder, the language is not ``it`` or ``en``, a perimeter claim cannot be projected, a claim cites a
            fact that is not in the evidence, a file cannot be read or written, the manifest cannot be refreshed.
            The claims stay as they are and the render can be run again once the cause is gone.
    """
    try:
        return _render(Path(root))
    except (LandscapeError, ValueError, OSError, yaml.YAMLError) as exc:
        raise ScanRefused(f"the discovery render failed: {exc}") from exc
