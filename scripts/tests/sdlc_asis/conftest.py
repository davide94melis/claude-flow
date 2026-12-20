"""Shared fixtures of the sdlc_asis tests: a minimal, valid as-is project on disk.

``write_project`` is the model for every later test that needs a project: it computes real
span hashes and fact ids with ``sdlc_asis.spans``, so the project validates cleanly and a test
only has to apply ONE mutation to provoke ONE violation.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdlc_asis.spans import fact_id_for, file_sha256, span_sha256

INTERVIEW = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
AUTHORIZATION = "as-is/discovery/authorizations/2026-11-18-accesso-ba-back-end.md"

_INTERVIEW_TEXT = (
    "# Intervista architetto - 2026-11-20\n"
    "Interlocutore: Neri (architetto di soluzione)\n"
    "D: Qual è il modulo più critico?\n"
    "Neri: Il modulo ordini è il cuore del sistema: senza di esso la fatturazione si ferma.\n"
    "Neri: Il batch di fatturazione gira ogni notte alle 23:00.\n"
)
_AUTHORIZATION_TEXT = (
    "# Autorizzazione all'accesso in sola lettura\n"
    "Data: 2026-11-18\n"
    "Il responsabile del repository ba-back-end autorizza l'accesso in sola lettura al sorgente.\n"
    "Firmato: Rossi\n"
)
_COMMIT_PIN = "7f3a91c"


def _write_bytes(root: Path, rel: str, text: str) -> None:
    """Write ``text`` as UTF-8 with LF line ends, whatever the platform."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _fact(root: Path, source_file: str, locator: str) -> dict:
    """An evidence fact anchoring ``locator`` of ``source_file``; hash and id are the real ones."""
    span_sha = span_sha256(root / source_file, locator)
    return {
        "fact_id": fact_id_for(source_file, locator, span_sha),
        "source_file": source_file,
        "locator": locator,
        "span_sha256": span_sha,
        "extractor": "interview",
        "extractor_version": "1",
        "method": "stakeholder-declared",
        "confidence": 0.9,
        "human_verified": False,
    }


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def write_project(root: Path) -> Path:
    """Write a minimal valid as-is project under ``root`` and return ``root``.

    It holds one interview and one authorization transcript, one fact anchoring each, one
    ``declared`` claim on the interview fact, a landscape with a single ``granted`` repo
    whose ``access_evidence`` is the authorization fact, and the manifest tying it together.
    """
    _write_bytes(root, INTERVIEW, _INTERVIEW_TEXT)
    _write_bytes(root, AUTHORIZATION, _AUTHORIZATION_TEXT)
    interview_fact = _fact(root, INTERVIEW, "L4")
    authorization_fact = _fact(root, AUTHORIZATION, "L3")
    _write_bytes(root, "as-is/evidence.ndjson", _jsonl([interview_fact, authorization_fact]))
    claim = {
        "id": "AS-ARCH-001",
        "rev": 1,
        "statement": "Il modulo ordini è il cuore del sistema.",
        "kind": "declared",
        "status": "declared",
        "evidence": [interview_fact["fact_id"]],
        "scope": {"modules": ["ordini"]},
        "topic": "architecture",
        "declared_by": {
            "kind": "person",
            "role": "solution-architect",
            "name": "Neri",
            "date": "2026-11-20",
            "session": "2026-11-20-architetto-neri",
        },
    }
    _write_bytes(root, "as-is/claims.jsonl", _jsonl([claim]))
    # Dates, the pin and the fact id are left unquoted on purpose: the loader keeps them strings.
    _write_bytes(
        root,
        "as-is/discovery/landscape.yaml",
        "perimeter:\n"
        "  discovery_mode: interview\n"
        "  revalidated_at: 2026-11-20\n"
        "  declared_by: { kind: person, role: solution-architect, date: 2026-11-20 }\n"
        "  repos:\n"
        "    - id: ba-back-end\n"
        "      url: https://git.example.com/ba/ba-back-end.git\n"
        f"      commit_pin: {_COMMIT_PIN}\n"
        "      language: java\n"
        "      owner: team-ordini\n"
        "      access: granted\n"
        "      probe_allowed: false\n"
        f"      access_evidence: {authorization_fact['fact_id']}\n",
    )
    manifest = {
        "schema_version": 1,
        "repos": [{"id": "ba-back-end", "commit_pin": _COMMIT_PIN}],
        "discovery": {
            "landscape": "as-is/discovery/landscape.yaml",
            "landscape_sha": file_sha256(root / "as-is/discovery/landscape.yaml"),
            "discovery_mode": "interview",
            "declared_claims": 1,
            "unverified_declared": 1,
        },
    }
    _write_bytes(root, "as-is/manifest.json", json.dumps(manifest, indent=2) + "\n")
    return root


@pytest.fixture
def make_project(tmp_path: Path) -> Path:
    """Root of a freshly written minimal valid as-is project (see ``write_project``)."""
    return write_project(tmp_path / "project")
