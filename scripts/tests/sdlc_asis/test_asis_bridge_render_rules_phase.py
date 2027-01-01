"""Task 9 (plan 04b, DP04b-11) - ``bridge.render_rules`` takes only the rules of phase 3.

The rules of the client carry ``behavior.phase = "frontend"`` and must not reach ``as-is/be/rules.jsonl``. A claim with no
``phase`` is a rule of phase 3 (the 100 claims of the pilot have none, so the golden files of phase 3 do not change), and
so is one with ``phase = "backend"``. A ``phase`` that is not a string counts as no ``phase``, the same reading of the
one predicate of the frontend phase, ``bridge_frontend.is_server_rule``.

The project is the ``make_backend_project`` fixture of conftest.py; the rules are appended to its ledger.
"""
from __future__ import annotations

import json
from pathlib import Path

from sdlc_asis import bridge
from sdlc_asis.bridge_frontend import is_server_rule
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, card_hash, dumps_line, refresh_manifest

RULES = "as-is/be/rules.jsonl"
CLAIMS = "as-is/claims.jsonl"
_THEN = {"given": "g", "when": "w", "then": "t"}


def _fact(root: Path) -> str:
    return json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[2])["fact_id"]


def _rule(claim_id: str, fact: str, **behavior_extra: object) -> dict:
    return {
        "id": claim_id, "rev": 1, "statement": f"Rule {claim_id}.", "kind": "design-recovery", "status": "inferred",
        "evidence": [fact], "behavior": {**_THEN, **behavior_extra},
    }


def _append(root: Path, claims: list[dict]) -> None:
    append_lines(root / CLAIMS, [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])
    refresh_manifest(root)


def _rendered(root: Path) -> list[str]:
    return [json.loads(line)["id"] for line in (root / RULES).read_text("utf-8").splitlines()]


def _rendered_after_render(root: Path) -> list[str]:
    bridge.render_rules(root)
    return _rendered(root)


def test_render_rules_skips_rules_of_another_phase(make_backend_project):
    root = make_backend_project
    fact = _fact(root)
    _append(root, [
        _rule("AS-PHA-001", fact),  # no phase: a rule of phase 3
        _rule("AS-PHA-002", fact, phase="backend"),
        _rule("AS-PHA-003", fact, phase="frontend"),  # the client's: stays out
        _rule("AS-PHA-004", fact, phase="a-later-phase"),  # any string but backend is another phase's
        _rule("AS-PHA-005", fact, phase=7),  # not a string: counts as no phase
        _rule("AS-PHA-006", fact, phase=None),
    ])
    assert bridge.render_rules(root) == 4
    assert _rendered(root) == ["AS-PHA-001", "AS-PHA-002", "AS-PHA-005", "AS-PHA-006"]
    kept = [json.loads(line) for line in (root / RULES).read_text("utf-8").splitlines()]
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    assert manifest["card_hashes"][RULES] == card_hash(kept, bridge.PROMPT_VERSION)  # the hash is of what was written


def test_render_rules_follows_the_last_revision_of_a_rule_that_changed_phase(make_backend_project):
    # the filter reads the last revision: a rule of phase 3 revised into a client rule leaves the file, and the reverse
    root = make_backend_project
    fact = _fact(root)
    _append(root, [_rule("AS-PHA-001", fact), _rule("AS-PHA-002", fact, phase="frontend")])
    assert _rendered_after_render(root) == ["AS-PHA-001"]
    revised = [
        {**_rule("AS-PHA-001", fact, phase="frontend"), "rev": 2},
        {**_rule("AS-PHA-002", fact, phase="backend"), "rev": 2},
    ]
    _append(root, revised)
    assert _rendered_after_render(root) == ["AS-PHA-002"]


def test_render_rules_and_is_server_rule_read_the_phase_the_same_way(make_backend_project):
    # parity with the predicate of the frontend phase, for the claims it does not refuse for another reason (a refuted one)
    root = make_backend_project
    fact = _fact(root)
    _append(root, [
        _rule("AS-PHA-001", fact), _rule("AS-PHA-002", fact, phase="backend"), _rule("AS-PHA-003", fact, phase="frontend"),
        _rule("AS-PHA-004", fact, phase=["frontend"]), _rule("AS-PHA-005", fact, phase=""), _rule("AS-PHA-006", fact, phase="Backend"),
    ])
    rendered = _rendered_after_render(root)
    rows, _errors = read_jsonl(root / CLAIMS)
    last = project_last_rev(rows)
    ids = [claim_id for claim_id in last if claim_id.startswith("AS-PHA-")]
    assert sorted(ids) == [f"AS-PHA-00{n}" for n in range(1, 7)]
    assert {claim_id: claim_id in rendered for claim_id in ids} == {claim_id: is_server_rule(last[claim_id]) for claim_id in ids}
