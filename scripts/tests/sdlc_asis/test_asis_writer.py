"""Task 4 - the only writer of the as-is ledger: proposals files, ``apply``, fact minting, manifest refresh.

Every project test starts from the ``make_project`` fixture of conftest.py (a valid project: one
interview fact, one authorization fact, one ``declared`` claim) and checks, besides the result, that
``check_project_report`` still finds no violation: the writer must leave a project the validator accepts.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import sdlc_asis.rules as asis_rules
import sdlc_asis.writer as asis_writer
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.rules import Report, Violation, check_project_report
from sdlc_asis.spans import file_sha256, span_sha256
from sdlc_asis.writer import (
    CLAIM_KEY_ORDER,
    FACT_KEY_ORDER,
    ApplyError,
    ApplyResult,
    Proposal,
    ProposalSet,
    append_lines,
    apply_proposals,
    card_hash,
    dumps_line,
    ledger_sha256,
    load_proposals,
    make_fact,
    next_claim_id,
    refresh_manifest,
    revise,
    write_proposals,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_ASIS = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is"
LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

MANIFEST = "as-is/manifest.json"
CLAIMS = "as-is/claims.jsonl"
EVIDENCE = "as-is/evidence.ndjson"
DECISIONS = "as-is/decisions.md"
LANDSCAPE = "as-is/discovery/landscape.yaml"
PROPOSALS = "as-is/.work/scan/proposals.json"
INTERVIEW = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
LEDGER_FILES = (CLAIMS, EVIDENCE, MANIFEST, DECISIONS)
DECLARED_BY = {
    "kind": "person",
    "role": "tech-lead",
    "name": "Galli",
    "date": "2026-11-21",
    "session": "2026-11-20-architetto-neri",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _bytes(root: Path) -> dict[str, bytes | None]:
    """The bytes of every file the writer may touch (``None``: the file does not exist)."""
    return {rel: (root / rel).read_bytes() if (root / rel).exists() else None for rel in LEDGER_FILES}


def _lines(root: Path, rel: str) -> list[str]:
    return (root / rel).read_bytes().decode("utf-8").split("\n")[:-1]


def _fact(root: Path, locator: str, source_file: str = INTERVIEW) -> dict:
    return make_fact(
        source_file,
        locator,
        span_sha256(root / source_file, locator),
        extractor="interview",
        extractor_version="1",
        method="stakeholder-declared",
        confidence=0.9,
    )


def _declared(claim_id: str, fact: dict, statement: str = "Il batch si ferma con una partita IVA vuota.") -> dict:
    return {
        "id": claim_id,
        "rev": 1,
        "statement": statement,
        "kind": "declared",
        "status": "declared",
        "evidence": [fact["fact_id"]],
        "scope": {"modules": ["batch"]},
        "topic": "risk",
        "declared_by": DECLARED_BY,
    }


def _recovery(claim_id: str, fact: dict) -> dict:
    return {
        "id": claim_id,
        "rev": 1,
        "statement": "La fatturazione dipende dal modulo ordini.",
        "kind": "design-recovery",
        "status": "inferred",
        "evidence": [fact["fact_id"]],
    }


def _create(proposal_id: str, claim: dict, *facts: dict) -> Proposal:
    return Proposal(proposal_id, "create", claim, tuple(facts), f"{claim['id']}: created")


def _last(root: Path, claim_id: str) -> dict:
    return project_last_rev(read_jsonl(root / CLAIMS)[0])[claim_id]


def _refute(root: Path, claim_id: str, fact: dict, proposal_id: str = "P-REV") -> Proposal:
    claim = revise(
        _last(root, claim_id),
        status="refuted",
        refuted_by=[fact["fact_id"]],
        refutation="measured: the claim does not hold",
    )
    return Proposal(proposal_id, "revise", claim, (fact,), f"{claim_id}: refuted")


def _write_set(root: Path, *proposals: Proposal, phase: str = "scan") -> Path:
    path = root / PROPOSALS
    write_proposals(path, phase=phase, proposals=list(proposals), claims_sha256=ledger_sha256(root))
    return path


def _apply(root: Path, path: Path, accept: set[str] | None = None, **kwargs) -> ApplyResult:
    return apply_proposals(
        root, path, accept=accept, decided_by=kwargs.pop("decided_by", "Mario Rossi"),
        date=kwargs.pop("date", "2026-12-21"), **kwargs,
    )


def _three_proposals(root: Path) -> tuple[Proposal, Proposal, Proposal]:
    """P1 creates a declared claim, P2 refutes AS-ARCH-001, P3 creates a design-recovery claim."""
    f5, f3, f2 = _fact(root, "L5"), _fact(root, "L3"), _fact(root, "L2")
    return (
        _create("P1", _declared("AS-RISK-001", f5), f5),
        _refute(root, "AS-ARCH-001", f3, proposal_id="P2"),
        _create("P3", _recovery("AS-ARCH-002", f2), f2),
    )


# ---------------------------------------------------------------------------
# dumps_line / append_lines
# ---------------------------------------------------------------------------


def test_dumps_line_reproduces_the_demo_ledger_bytes():
    for rel, order in (("claims.jsonl", CLAIM_KEY_ORDER), ("evidence.ndjson", FACT_KEY_ORDER)):
        lines = (DEMO_ASIS / rel).read_text(encoding="utf-8").splitlines()
        assert lines
        for line in lines:
            assert dumps_line(json.loads(line), order) == line


def test_key_orders_cover_exactly_the_schema_properties():
    from sdlc_asis.schemas import load_schema

    assert set(CLAIM_KEY_ORDER) == set(load_schema("claim")["properties"])
    assert set(FACT_KEY_ORDER) == set(load_schema("evidence")["properties"])
    assert CLAIM_KEY_ORDER.index("declared_by") < CLAIM_KEY_ORDER.index("criticality")  # ruling R23
    assert CLAIM_KEY_ORDER.index("asset") == CLAIM_KEY_ORDER.index("criticality") + 1  # plan decision DP03-1


def test_dumps_line_writes_the_asset_of_a_perimeter_claim_after_the_declared_by():
    claim = {
        "id": "AS-PERIM-001", "rev": 1, "statement": "Repo of-legacy is in the perimeter (access: pending).",
        "kind": "declared", "status": "declared", "evidence": ["f#a91c0b3e"], "scope": {}, "topic": "perimeter",
        "declared_by": {"kind": "none", "reason": "no-interlocutor"}, "conflict_group": "cg#x",
        "asset": {"section": "repos", "id": "of-legacy", "access": "pending"},
    }
    from sdlc_asis.schemas import validate_document

    assert validate_document("claim", claim) == []
    keys = list(json.loads(dumps_line(claim, CLAIM_KEY_ORDER)))
    assert keys.index("asset") == keys.index("declared_by") + 1
    assert keys.index("conflict_group") == keys.index("asset") + 1


def test_dumps_line_puts_known_keys_first_then_the_others_alphabetically():
    line = dumps_line({"zeta": 1, "id": "x", "alpha": 2, "rev": 1}, ("id", "rev", "statement"))
    assert line == '{"id": "x", "rev": 1, "alpha": 2, "zeta": 1}'


def test_dumps_line_keeps_non_ascii_and_nested_order_and_has_no_newline():
    line = dumps_line({"statement": "è così\nsì", "scope": {"b": 1, "a": 2}}, CLAIM_KEY_ORDER)
    assert line == '{"statement": "è così\\nsì", "scope": {"b": 1, "a": 2}}'
    assert "\n" not in line


def test_append_lines_adds_a_missing_final_newline(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b'{"a": 1}')
    append_lines(path, ['{"b": 2}', '{"c": 3}'])
    assert path.read_bytes() == b'{"a": 1}\n{"b": 2}\n{"c": 3}\n'


def test_append_lines_does_not_double_the_final_newline(tmp_path):
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b'{"a": 1}\n')
    append_lines(path, ['{"b": 2}'])
    assert path.read_bytes() == b'{"a": 1}\n{"b": 2}\n'


def test_append_lines_creates_the_file_and_its_folders_with_lf(tmp_path):
    path = tmp_path / "a" / "b" / "decisions.md"
    append_lines(path, ["one", "two"])
    assert path.read_bytes() == b"one\ntwo\n"


def test_append_lines_with_nothing_to_add_creates_nothing(tmp_path):
    path = tmp_path / "a" / "ledger.jsonl"
    append_lines(path, [])
    assert not path.exists() and not path.parent.exists()


@pytest.mark.parametrize("bad", ["a\nb", "a\r", "a\r\nb"])
def test_append_lines_rejects_a_line_with_a_line_break(tmp_path, bad):
    path = tmp_path / "ledger.jsonl"
    with pytest.raises(ValueError, match="line break"):
        append_lines(path, ["fine", bad])
    assert not path.exists()


# ---------------------------------------------------------------------------
# make_fact / next_claim_id / revise / card_hash
# ---------------------------------------------------------------------------

_SHA = "a" * 64


def test_make_fact_derives_the_id_and_rejects_invalid():
    from sdlc_asis.spans import fact_id_for

    fact = make_fact(
        "as-is/discovery/interviews/x.md", "L4", _SHA,
        extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.9,
    )
    assert fact["fact_id"] == fact_id_for("as-is/discovery/interviews/x.md", "L4", _SHA)
    assert list(fact) == list(FACT_KEY_ORDER[:-1])  # no `note` unless given
    assert fact["human_verified"] is False
    with pytest.raises(ValueError, match="confidence"):  # interview + 0.6 is not allowed by the schema
        make_fact(
            "as-is/discovery/interviews/x.md", "L4", _SHA,
            extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.6,
        )
    with pytest.raises(ValueError, match="locator"):
        make_fact(
            "as-is/x.md", "4", _SHA,
            extractor="census", extractor_version="1", method="static-read", confidence=1.0,
        )


def test_make_fact_keeps_the_note_last_and_writes_whole_confidences_as_floats():
    fact = make_fact(
        "@app/src/A.java", "L1-L3", _SHA,
        extractor="inventory", extractor_version="1.0", method="static-read", confidence=1, note="churn row",
    )
    assert list(fact) == list(FACT_KEY_ORDER)
    assert fact["note"] == "churn row"
    assert dumps_line(fact, FACT_KEY_ORDER).count('"confidence": 1.0') == 1


def test_next_claim_id():
    assert next_claim_id([], "ORDINI") == "AS-ORDINI-001"
    assert next_claim_id(["AS-ORDINI-001", "AS-ORDINI-007", "AS-FATT-020"], "ORDINI") == "AS-ORDINI-008"
    assert next_claim_id(iter(["AS-X1-009"]), "X1") == "AS-X1-010"
    assert next_claim_id(["AS-ORDINI-0001", "AS-ORDINI-A07", "not an id"], "ORDINI") == "AS-ORDINI-001"
    for bad_area in ("ordini", "1ORD", "", "OR-DINI", "ORDINI\n"):
        with pytest.raises(ValueError, match="area"):
            next_claim_id([], bad_area)
    with pytest.raises(ValueError, match="999"):
        next_claim_id(["AS-ORDINI-999"], "ORDINI")


def test_revise_increments_rev_and_keeps_kind():
    last = {"id": "AS-ARCH-001", "rev": 2, "kind": "declared", "status": "declared", "evidence": ["f#00000001"]}
    revised = revise(last, status="refuted", refutation="measured")
    assert revised == {
        "id": "AS-ARCH-001", "rev": 3, "kind": "declared", "status": "refuted",
        "evidence": ["f#00000001"], "refutation": "measured",
    }
    assert last["rev"] == 2 and last["status"] == "declared"  # the argument is not touched
    assert revised["evidence"] is not last["evidence"]
    assert revise(last, id="AS-ARCH-001", kind="declared")["rev"] == 3  # restating them is fine
    for changes in ({"id": "AS-ARCH-002"}, {"kind": "design-recovery"}):
        with pytest.raises(ValueError, match="id|kind"):
            revise(last, **changes)
    with pytest.raises(ValueError, match="rev"):
        revise(last, rev=9)


def test_card_hash_matches_the_documented_formula_and_ignores_input_order():
    first = {"id": "AS-A-001", "rev": 1, "statement": "è", "kind": "declared"}
    second = {"id": "AS-A-002", "rev": 1, "statement": "b", "kind": "declared"}
    payload = json.dumps(
        {"claims": [first, second], "prompt_version": "1.0"},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    expected = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    assert card_hash([second, first], "1.0") == card_hash([first, second], "1.0") == expected
    assert card_hash([first, second], "1.1") != expected
    assert card_hash([first], "1.0") != expected


# ---------------------------------------------------------------------------
# proposals files
# ---------------------------------------------------------------------------


def test_proposals_round_trip_with_indent_2_and_lf(tmp_path):
    claim = {"id": "AS-ARCH-002", "rev": 1, "statement": "è", "kind": "design-recovery", "status": "inferred",
             "evidence": ["f#00000001"]}
    fact = make_fact(
        "as-is/x.md", "L1", _SHA, extractor="census", extractor_version="1", method="static-read", confidence=1.0
    )
    proposals = [Proposal("P1", "create", claim, (fact,), "AS-ARCH-002: created")]
    path = tmp_path / "work" / "scan" / "proposals.json"
    write_proposals(path, phase="scan", proposals=proposals, claims_sha256=_SHA, extra={"slice_plan": "x"})
    raw = path.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"}\n") and b'\n  "phase": "scan"' in raw
    loaded = load_proposals(path)
    assert loaded == ProposalSet("scan", _SHA, tuple(proposals), {"slice_plan": "x"})
    write_proposals(path, phase="scan", proposals=[], claims_sha256=_SHA)
    assert load_proposals(path) == ProposalSet("scan", _SHA, (), {})


def test_proposal_and_proposal_set_are_frozen_and_validate_the_action():
    proposal = Proposal("P1", "create", {"id": "AS-A-001"}, [], "s")  # a list is turned into a tuple
    assert proposal.facts == ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        proposal.id = "P2"  # type: ignore[misc]
    with pytest.raises(ValueError, match="action"):
        Proposal("P1", "delete", {}, (), "s")
    with pytest.raises(dataclasses.FrozenInstanceError):
        ProposalSet("scan", _SHA, (), {}).phase = "x"  # type: ignore[misc]


def _valid_document() -> dict:
    return {
        "phase": "scan", "claims_sha256": _SHA, "extra": {},
        "proposals": [{"id": "P1", "action": "create", "claim": {"id": "AS-A-001"}, "facts": [], "summary": "s"}],
    }


def _break(document: dict, key: str, value) -> dict:
    return {**document, key: value}


def _break_proposal(document: dict, key: str, value) -> dict:
    return {**document, "proposals": [{**document["proposals"][0], key: value}]}


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: [d], "object"),
        (lambda d: _break(d, "phase", ""), "phase"),
        (lambda d: _break(d, "phase", 7), "phase"),
        (lambda d: _break(d, "claims_sha256", "abc"), "claims_sha256"),
        (lambda d: _break(d, "extra", []), "extra"),
        (lambda d: _break(d, "proposals", {}), "proposals"),
        (lambda d: _break(d, "proposals", [1]), "proposal"),
        (lambda d: _break_proposal(d, "action", "delete"), "action"),
        (lambda d: _break_proposal(d, "claim", []), "claim"),
        (lambda d: _break_proposal(d, "facts", {}), "facts"),
        (lambda d: _break_proposal(d, "facts", [3]), "facts"),
        (lambda d: _break_proposal(d, "summary", None), "summary"),
        (lambda d: _break_proposal(d, "id", ""), "id"),
        (lambda d: {**d, "proposals": d["proposals"] * 2}, "duplicate"),
    ],
)
def test_load_proposals_rejects_a_malformed_file(tmp_path, mutate, message):
    path = tmp_path / "proposals.json"
    path.write_text(json.dumps(mutate(_valid_document())), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_proposals(path)


def test_load_proposals_rejects_text_that_is_not_json(tmp_path):
    path = tmp_path / "proposals.json"
    path.write_bytes(b"{not json")
    with pytest.raises(ValueError, match="JSON"):
        load_proposals(path)
    path.write_bytes(b'{"phase": NaN}')
    with pytest.raises(ValueError, match="JSON"):
        load_proposals(path)


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------


def test_ledger_sha256_is_the_normalized_hash_or_the_hash_of_nothing(make_project):
    root = make_project
    assert ledger_sha256(root) == file_sha256(root / CLAIMS)
    (root / CLAIMS).write_bytes((root / CLAIMS).read_bytes().replace(b"\n", b"\r\n"))
    assert ledger_sha256(root) == file_sha256(root / CLAIMS)  # CRLF and LF checkouts agree
    (root / CLAIMS).unlink()
    assert ledger_sha256(root) == hashlib.sha256(b"").hexdigest()


def test_apply_appends_accepted_and_logs_every_decision(make_project):
    root = make_project
    p1, p2, p3 = _three_proposals(root)
    path = _write_set(root, p1, p2, p3)
    before = _bytes(root)

    result = _apply(root, path, accept={"P1", "P2"}, date="2026-12-21", decided_by="Mario Rossi")

    assert result == ApplyResult(applied=["P1", "P2"], rejected=["P3"])
    # claims: the original line is untouched, then the accepted claims, in proposal order, in CLAIM_KEY_ORDER
    expected_claims = before[CLAIMS].decode("utf-8") + "".join(
        dumps_line(proposal.claim, CLAIM_KEY_ORDER) + "\n" for proposal in (p1, p2)
    )
    assert (root / CLAIMS).read_bytes().decode("utf-8") == expected_claims
    # evidence: only the facts of the accepted proposals, after the existing ones
    expected_evidence = before[EVIDENCE].decode("utf-8") + "".join(
        dumps_line(fact, FACT_KEY_ORDER) + "\n" for proposal in (p1, p2) for fact in proposal.facts
    )
    assert (root / EVIDENCE).read_bytes().decode("utf-8") == expected_evidence
    assert p3.facts[0]["fact_id"] not in expected_evidence
    # decisions: one line per proposal, accepted or not
    assert (root / DECISIONS).read_bytes().decode("utf-8") == (
        "- 2026-12-21 · scan · P1 · accepted · Mario Rossi · AS-RISK-001: created\n"
        "- 2026-12-21 · scan · P2 · accepted · Mario Rossi · AS-ARCH-001: refuted\n"
        "- 2026-12-21 · scan · P3 · rejected · Mario Rossi · AS-ARCH-002: created\n"
    )
    # manifest: AS-RISK-001 is a new declared claim, AS-ARCH-001 is no longer unverified
    discovery = json.loads((root / MANIFEST).read_text(encoding="utf-8"))["discovery"]
    assert (discovery["declared_claims"], discovery["unverified_declared"]) == (2, 1)
    assert check_project_report(root).violations == []


def test_apply_with_accept_none_applies_everything(make_project):
    root = make_project
    proposals = _three_proposals(root)
    result = _apply(root, _write_set(root, *proposals), accept=None)
    assert result == ApplyResult(applied=["P1", "P2", "P3"], rejected=[])
    assert len(_lines(root, CLAIMS)) == 4
    assert check_project_report(root).violations == []


def test_apply_with_nothing_accepted_only_logs_the_decisions(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    before = _bytes(root)
    result = _apply(root, path, accept=set())
    assert result == ApplyResult(applied=[], rejected=["P1", "P2", "P3"])
    after = _bytes(root)
    untouched = (CLAIMS, EVIDENCE, MANIFEST)
    assert {rel: after[rel] for rel in untouched} == {rel: before[rel] for rel in untouched}
    assert _lines(root, DECISIONS) == [
        f"- 2026-12-21 · scan · {pid} · rejected · Mario Rossi · {summary}"
        for pid, summary in (
            ("P1", "AS-RISK-001: created"), ("P2", "AS-ARCH-001: refuted"), ("P3", "AS-ARCH-002: created")
        )
    ]


def test_apply_appends_to_an_existing_decisions_file_even_without_final_newline(make_project):
    root = make_project
    (root / DECISIONS).write_bytes("# Decisions\n- old line".encode("utf-8"))
    path = _write_set(root, _three_proposals(root)[2])
    _apply(root, path, accept={"P3"})
    lines = _lines(root, DECISIONS)
    assert lines[:2] == ["# Decisions", "- old line"] and len(lines) == 3


def test_apply_keeps_a_decision_on_one_line_whatever_the_text(make_project):
    root = make_project
    f5 = _fact(root, "L5")
    proposal = Proposal("P1", "create", _declared("AS-RISK-001", f5), (f5,), "first line\nsecond  line\r\nthird")
    _apply(root, _write_set(root, proposal), accept=None, decided_by="Mario\nRossi")
    assert _lines(root, DECISIONS) == [
        "- 2026-12-21 · scan · P1 · accepted · Mario Rossi · first line second line third"
    ]


def test_apply_refuses_when_the_ledger_changed(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    append_lines(root / CLAIMS, [dumps_line(_recovery("AS-ARCH-009", _fact(root, "L1")), CLAIM_KEY_ORDER)])
    before = _bytes(root)
    with pytest.raises(ApplyError, match="the ledger changed since the proposals were generated; re-run the phase"):
        _apply(root, path, accept=None)
    assert _bytes(root) == before
    assert not (root / DECISIONS).exists()


def test_apply_refuses_a_stale_ledger_even_when_nothing_is_accepted(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    append_lines(root / CLAIMS, [dumps_line(_recovery("AS-ARCH-009", _fact(root, "L1")), CLAIM_KEY_ORDER)])
    with pytest.raises(ApplyError, match="ledger changed"):
        _apply(root, path, accept=set())
    assert not (root / DECISIONS).exists()


def test_apply_accepts_the_hash_of_a_missing_ledger(make_project):
    root = make_project
    (root / CLAIMS).unlink()
    f5 = _fact(root, "L5")
    path = _write_set(root, Proposal("P1", "create", _declared("AS-RISK-001", f5), (f5,), "s"))
    assert load_proposals(path).claims_sha256 == hashlib.sha256(b"").hexdigest()
    _apply(root, path, accept=None)
    assert [json.loads(line)["id"] for line in _lines(root, CLAIMS)] == ["AS-RISK-001"]


def test_apply_is_atomic_when_it_would_add_a_violation(make_project):
    root = make_project
    good = _fact(root, "L5")
    bad = make_fact(  # a consistent id on a span hash that is not the span's: SPAN_MISMATCH
        INTERVIEW, "L2", "0" * 64,
        extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.9,
    )
    path = _write_set(
        root,
        _create("P1", _declared("AS-RISK-001", good), good),
        _create("P2", _recovery("AS-ARCH-002", bad), bad),
    )
    before = _bytes(root)
    with pytest.raises(ApplyError, match="SPAN_MISMATCH") as caught:
        _apply(root, path, accept=None)
    assert {violation.code for violation in caught.value.violations} == {"SPAN_MISMATCH"}
    assert _bytes(root) == before  # byte for byte, decisions.md included
    assert not (root / DECISIONS).exists()


def test_apply_restore_deletes_a_file_that_did_not_exist_before(make_project):
    root = make_project
    (root / MANIFEST).unlink()  # the manifest is created by the apply, then must disappear again
    (root / EVIDENCE).unlink()
    bad = make_fact(
        INTERVIEW, "L2", "0" * 64,
        extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.9,
    )
    path = _write_set(root, _create("P1", _recovery("AS-ARCH-002", bad), bad))
    before = _bytes(root)
    assert before[MANIFEST] is None and before[EVIDENCE] is None
    with pytest.raises(ApplyError):
        _apply(root, path, accept=None)
    assert _bytes(root) == before


def _violations_after_the_append(monkeypatch, *extra: Violation) -> list[int]:
    """Make the writer see ``extra`` in the report of the project AFTER the append (the first call is the real one).

    Returns the list that counts the calls, so a test can tell that both reports were asked for.
    """
    real = asis_writer.check_project_report
    calls: list[int] = []

    def fake(root, **kwargs):
        calls.append(1)
        report = real(root, **kwargs)
        return report if len(calls) == 1 else Report(violations=[*report.violations, *extra], notes=report.notes)

    monkeypatch.setattr("sdlc_asis.writer.check_project_report", fake)
    return calls


def test_apply_is_not_undone_by_landscape_stale(make_project, monkeypatch):
    """Plan decision DP03-3: the renderer rewrites the landscape right after the apply, so the rule cannot undo it."""
    root = make_project
    stale = Violation(asis_rules.LANDSCAPE_STALE, LANDSCAPE, "the landscape differs from its render")
    assert asis_writer.RENDERED_AFTER_APPLY == frozenset({asis_rules.LANDSCAPE_STALE, asis_rules.RELATIONS_STALE})
    assert isinstance(asis_writer.RENDERED_AFTER_APPLY, frozenset)
    fact = _fact(root, "L5")
    path = _write_set(root, _create("P1", _declared("AS-RISK-001", fact), fact))
    calls = _violations_after_the_append(monkeypatch, stale)

    result = _apply(root, path, accept=None)

    assert result == ApplyResult(applied=["P1"], rejected=[])
    assert len(calls) == 2  # the report before and the report after were both asked for
    assert "AS-RISK-001" in project_last_rev(read_jsonl(root / CLAIMS)[0])
    assert _lines(root, DECISIONS) == ["- 2026-12-21 · scan · P1 · accepted · Mario Rossi · AS-RISK-001: created"]


def test_apply_still_undoes_itself_for_another_violation_next_to_landscape_stale(make_project, monkeypatch):
    root = make_project
    stale = Violation(asis_rules.LANDSCAPE_STALE, LANDSCAPE, "the landscape differs from its render")
    other = Violation("FACT_UNKNOWN", "as-is/claims.jsonl:9", "unknown fact f#00000000")  # a negative control
    fact = _fact(root, "L5")
    path = _write_set(root, _create("P1", _declared("AS-RISK-001", fact), fact))
    before = _bytes(root)
    _violations_after_the_append(monkeypatch, stale, other)

    with pytest.raises(ApplyError, match="FACT_UNKNOWN") as caught:
        _apply(root, path, accept=None)

    assert {violation.code for violation in caught.value.violations} == {"FACT_UNKNOWN"}  # the stale one is not listed
    assert asis_rules.LANDSCAPE_STALE not in str(caught.value)
    assert _bytes(root) == before  # byte for byte, decisions.md included


def test_landscape_stale_is_a_code_of_the_closed_set():
    assert asis_rules.LANDSCAPE_STALE == "LANDSCAPE_STALE"
    assert "LANDSCAPE_STALE" in (asis_rules.__doc__ or "")  # the closed list of codes in the module docstring


def test_apply_fixes_a_stale_manifest_without_calling_it_a_new_violation(make_project):
    root = make_project
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    manifest["discovery"]["declared_claims"] = 5  # a violation that already exists
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    assert [v.code for v in check_project_report(root).violations] == ["DECLARED_COUNT_MISMATCH"]
    path = _write_set(root, _three_proposals(root)[2])
    _apply(root, path, accept=None)
    assert check_project_report(root).violations == []


def test_apply_does_not_hide_a_violation_that_it_could_not_fix(make_project):
    root = make_project
    text = (root / INTERVIEW).read_text(encoding="utf-8").replace("cuore", "centro")  # line 4 of the interview
    (root / INTERVIEW).write_bytes(text.encode("utf-8"))
    before_codes = [v.code for v in check_project_report(root).violations]
    assert before_codes == ["SPAN_MISMATCH"]  # the interview fact of the fixture no longer holds
    fact = make_fact(  # an anchor on the changed file that DOES hold
        INTERVIEW, "L1", span_sha256(root / INTERVIEW, "L1"),
        extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.9,
    )
    path = _write_set(root, _create("P1", _recovery("AS-ARCH-002", fact), fact))
    _apply(root, path, accept=None)  # the old violation is not new: the apply goes through
    assert [v.code for v in check_project_report(root).violations] == before_codes


def test_apply_skips_facts_already_in_the_ledger(make_project):
    root = make_project
    known = _fact(root, "L4")  # the fact of the fixture's claim: same anchor, same id
    assert known["fact_id"] in (root / EVIDENCE).read_text(encoding="utf-8")
    shared = _fact(root, "L5")
    path = _write_set(
        root,
        _create("P1", _declared("AS-RISK-001", known), known, shared),
        _create("P2", _recovery("AS-ARCH-002", shared), shared),  # the same new fact twice, in two proposals
    )
    evidence_before = _lines(root, EVIDENCE)
    _apply(root, path, accept=None)
    evidence_after = _lines(root, EVIDENCE)
    assert evidence_after[: len(evidence_before)] == evidence_before
    assert evidence_after[len(evidence_before):] == [dumps_line(shared, FACT_KEY_ORDER)]
    assert check_project_report(root).violations == []


def test_apply_rejects_an_unknown_id_in_accept(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    before = _bytes(root)
    with pytest.raises(ApplyError, match="P9"):
        _apply(root, path, accept={"P1", "P9"})
    assert _bytes(root) == before


def test_apply_rejects_a_create_whose_id_already_exists(make_project):
    root = make_project
    f5 = _fact(root, "L5")
    path = _write_set(root, _create("P1", _declared("AS-ARCH-001", f5), f5))
    before = _bytes(root)
    with pytest.raises(ApplyError, match="AS-ARCH-001"):
        _apply(root, path, accept=None)
    assert _bytes(root) == before


def test_apply_rejects_a_create_with_a_rev_other_than_1(make_project):
    root = make_project
    f5 = _fact(root, "L5")
    claim = {**_declared("AS-RISK-001", f5), "rev": 2}
    path = _write_set(root, _create("P1", claim, f5))
    with pytest.raises(ApplyError, match="rev"):
        _apply(root, path, accept=None)


def test_apply_rejects_a_revise_of_an_unknown_claim(make_project):
    root = make_project
    f3 = _fact(root, "L3")
    ghost = {**_recovery("AS-ARCH-009", f3), "rev": 2}
    path = _write_set(root, Proposal("P1", "revise", ghost, (f3,), "s"))
    before = _bytes(root)
    with pytest.raises(ApplyError, match="AS-ARCH-009"):
        _apply(root, path, accept=None)
    assert _bytes(root) == before


def test_apply_rejects_a_revise_that_skips_a_revision(make_project):
    root = make_project
    f3 = _fact(root, "L3")
    refuted = _refute(root, "AS-ARCH-001", f3)
    skipped = dataclasses.replace(refuted, claim={**refuted.claim, "rev": 5})
    with pytest.raises(ApplyError, match="rev"):
        _apply(root, _write_set(root, skipped), accept=None)


def _create_then_refute(root: Path) -> tuple[Proposal, Proposal]:
    f5, f3 = _fact(root, "L5"), _fact(root, "L3")
    created = _create("P1", _declared("AS-RISK-001", f5), f5)
    later = Proposal(
        "P2", "revise",
        revise(created.claim, status="refuted", refuted_by=[f3["fact_id"]], refutation="measured"),
        (f3,), "AS-RISK-001: refuted",
    )
    return created, later


def test_apply_lets_a_revise_follow_a_create_of_the_same_file(make_project):
    root = make_project
    path = _write_set(root, *_create_then_refute(root))
    assert _apply(root, path, accept=None).applied == ["P1", "P2"]
    assert _last(root, "AS-RISK-001")["rev"] == 2
    assert check_project_report(root).violations == []


def test_apply_rejects_a_revise_whose_create_was_not_accepted(make_project):
    root = make_project
    path = _write_set(root, *_create_then_refute(root))
    before = _bytes(root)
    with pytest.raises(ApplyError, match="AS-RISK-001"):
        _apply(root, path, accept={"P2"})
    assert _bytes(root) == before


def test_apply_reports_unreadable_proposals_as_an_apply_error(make_project, tmp_path):
    root = make_project
    with pytest.raises(ApplyError, match="proposals"):
        _apply(root, tmp_path / "missing.json", accept=None)
    broken = tmp_path / "broken.json"
    broken.write_bytes(b"{nope")
    with pytest.raises(ApplyError, match="JSON"):
        _apply(root, broken, accept=None)


def test_apply_validates_the_date_and_the_author(make_project):
    root = make_project
    path = _write_set(root, _three_proposals(root)[2])
    for date in ("21/12/2026", "2026-12-21\n", ""):
        with pytest.raises(ApplyError, match="date"):
            _apply(root, path, accept=None, date=date)
    with pytest.raises(ApplyError, match="decided_by"):
        _apply(root, path, accept=None, decided_by="  ")
    assert not (root / DECISIONS).exists()


def test_apply_verifies_code_facts_at_the_pin_and_takes_checkouts_dir(make_code_project, tmp_path):
    root = make_code_project
    fact = make_fact(
        "@app/src/A.java", "L1", hashlib.sha256(b"package it.demo.app;").hexdigest(),
        extractor="regex", extractor_version="1.0", method="static-read", confidence=0.9,
    )
    path = _write_set(root, _create("P1", _recovery("AS-ARCH-009", fact), fact))
    before = _bytes(root)
    # a folder with no clones: the new fact cannot be verified
    with pytest.raises(ApplyError, match="CHECKOUT_UNAVAILABLE"):
        _apply(root, path, accept=None, checkouts_dir=tmp_path / "nowhere")
    assert _bytes(root) == before
    _apply(root, path, accept=None)  # the default checkouts folder of the project holds the clone
    assert check_project_report(root).violations == []
    assert [repo["id"] for repo in json.loads((root / MANIFEST).read_text("utf-8"))["repos"]] == ["ba-back-end", "app"]


# ---------------------------------------------------------------------------
# refresh_manifest
# ---------------------------------------------------------------------------


def test_refresh_manifest_recomputes_declared_counts(make_project):
    root = make_project
    fact_id = _fact(root, "L3")["fact_id"]
    refuted = revise(_last(root, "AS-ARCH-001"), status="refuted", refuted_by=[fact_id], refutation="measured")
    append_lines(root / EVIDENCE, [dumps_line(_fact(root, "L3"), FACT_KEY_ORDER)])
    append_lines(root / CLAIMS, [dumps_line(refuted, CLAIM_KEY_ORDER)])
    assert [v.code for v in check_project_report(root).violations] == ["DECLARED_COUNT_MISMATCH"]  # 1/1 is stale
    manifest = refresh_manifest(root)
    assert (manifest["discovery"]["declared_claims"], manifest["discovery"]["unverified_declared"]) == (1, 0)
    assert json.loads((root / MANIFEST).read_text(encoding="utf-8")) == manifest
    assert check_project_report(root).violations == []


def test_refresh_manifest_recomputes_landscape_sha_and_mode(make_project):
    root = make_project
    landscape = (root / LANDSCAPE).read_text(encoding="utf-8")
    landscape = landscape.replace("discovery_mode: interview", "discovery_mode: legacy-doc")
    (root / LANDSCAPE).write_bytes(landscape.encode("utf-8"))
    manifest = refresh_manifest(root)
    assert manifest["discovery"]["landscape_sha"] == file_sha256(root / LANDSCAPE)
    assert manifest["discovery"]["discovery_mode"] == "legacy-doc"
    assert manifest["discovery"]["landscape"] == LANDSCAPE


def test_refresh_manifest_creates_a_missing_manifest(make_project):
    root = make_project
    expected = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    (root / MANIFEST).unlink()
    manifest = refresh_manifest(root)
    assert manifest == expected  # repos come from the landscape pins, discovery from landscape and ledger
    raw = (root / MANIFEST).read_bytes()
    assert raw == (json.dumps(expected, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    assert b"\r" not in raw
    assert check_project_report(root).violations == []


def test_refresh_manifest_merges_the_maps_and_the_repos(make_project):
    root = make_project
    refresh_manifest(
        root,
        extractor_versions={"inventory": "1.0"},
        prompt_versions={"backend-rules": "1.0"},
        card_hashes={"as-is/be/rules.jsonl": "a" * 64},
        inventory_sha256="b" * 64,
    )
    manifest = refresh_manifest(
        root,
        repos=[{"id": "ba-back-end", "commit_pin": "7f3a91c"}, {"id": "other", "commit_pin": "abcdef1"}],
        extractor_versions={"import-graph": "1.0", "inventory": "1.1"},
        card_hashes={"as-is/be/other.jsonl": "c" * 64},
    )
    assert manifest["extractor_versions"] == {"import-graph": "1.0", "inventory": "1.1"}
    assert manifest["prompt_versions"] == {"backend-rules": "1.0"}
    assert manifest["card_hashes"] == {"as-is/be/other.jsonl": "c" * 64, "as-is/be/rules.jsonl": "a" * 64}
    assert manifest["inventory_sha256"] == "b" * 64
    both = [{"id": "ba-back-end", "commit_pin": "7f3a91c"}, {"id": "other", "commit_pin": "abcdef1"}]
    assert manifest["repos"] == both
    assert refresh_manifest(root, repos={"ba-back-end": "7f3a91c"})["repos"] == both  # a mapping id -> pin works too


def test_refresh_manifest_drops_the_repos_it_is_told_to_drop(make_project):
    root = make_project
    both = [{"id": "ba-back-end", "commit_pin": "7f3a91c"}, {"id": "other", "commit_pin": "abcdef1"}]
    refresh_manifest(root, repos=both)

    manifest = refresh_manifest(root, drop_repos=["other", "never-there"])  # an id that is not there is no error

    assert manifest["repos"] == [{"id": "ba-back-end", "commit_pin": "7f3a91c"}]
    assert refresh_manifest(root, drop_repos=["other"]) == manifest  # idempotent
    # the same call may merge a pin and drop another one
    both_again = refresh_manifest(root, repos={"third": "1234567"}, drop_repos=["ba-back-end"])
    assert both_again["repos"] == [{"id": "third", "commit_pin": "1234567"}]


def test_refresh_manifest_refuses_to_merge_and_drop_the_same_repo_and_leaves_the_file_alone(make_project):
    root = make_project
    before = (root / MANIFEST).read_bytes()
    with pytest.raises(ValueError, match="ba-back-end"):
        refresh_manifest(root, repos={"ba-back-end": "7f3a91c"}, drop_repos=["ba-back-end"])
    with pytest.raises(ValueError, match="drop_repos"):
        refresh_manifest(root, drop_repos="ba-back-end")  # a bare string would be read letter by letter
    assert (root / MANIFEST).read_bytes() == before


def test_refresh_manifest_is_idempotent(make_project):
    root = make_project
    first = refresh_manifest(root, extractor_versions={"inventory": "1.0"})
    raw = (root / MANIFEST).read_bytes()
    assert refresh_manifest(root, extractor_versions={"inventory": "1.0"}) == first
    assert (root / MANIFEST).read_bytes() == raw


def test_refresh_manifest_refuses_an_invalid_result_and_leaves_the_file_alone(make_project):
    root = make_project
    before = (root / MANIFEST).read_bytes()
    with pytest.raises(ValueError, match="card_hashes"):
        refresh_manifest(root, card_hashes={"as-is/be/rules.jsonl": "not a hash"})
    with pytest.raises(ValueError, match="commit_pin"):
        refresh_manifest(root, repos=[{"id": "x", "commit_pin": "HEAD"}])
    assert (root / MANIFEST).read_bytes() == before


@pytest.mark.parametrize(
    "damage", ["bad yaml", "landscape without mode", "bad manifest json", "manifest not an object"]
)
def test_refresh_manifest_reports_unreadable_inputs_as_value_errors(make_project, damage):
    root = make_project
    if damage == "bad yaml":
        (root / LANDSCAPE).write_bytes(b"perimeter: [unclosed\n")
    elif damage == "landscape without mode":
        (root / LANDSCAPE).write_bytes(b"perimeter: {}\n")
    elif damage == "bad manifest json":
        (root / MANIFEST).write_bytes(b"{nope")
    else:
        (root / MANIFEST).write_bytes(b"[]")
    with pytest.raises(ValueError):
        refresh_manifest(root)


def test_refresh_manifest_reads_the_landscape_without_converting_dates_or_pins(make_project):
    root = make_project
    text = (root / LANDSCAPE).read_text(encoding="utf-8").replace("commit_pin: 7f3a91c", "commit_pin: 1234567")
    (root / LANDSCAPE).write_bytes(text.encode("utf-8"))
    (root / MANIFEST).unlink()
    assert refresh_manifest(root)["repos"] == [{"id": "ba-back-end", "commit_pin": "1234567"}]  # a str, not an int


def test_refresh_manifest_without_a_landscape_writes_a_manifest_without_discovery(make_project):
    root = make_project
    (root / LANDSCAPE).unlink()
    (root / MANIFEST).unlink()

    manifest = refresh_manifest(root)  # plan decision DP03-2: the landscape is a render that may not exist yet

    assert manifest == {"schema_version": 1, "repos": []}
    raw = (root / MANIFEST).read_bytes()
    assert json.loads(raw.decode("utf-8")) == manifest and "discovery" not in manifest
    assert raw.endswith(b"\n") and b"\r" not in raw
    assert refresh_manifest(root) == manifest and (root / MANIFEST).read_bytes() == raw  # idempotent


def test_refresh_manifest_without_a_landscape_takes_the_repos_of_the_argument(make_project):
    root = make_project
    (root / LANDSCAPE).unlink()
    (root / MANIFEST).unlink()
    expected = [{"id": "ba-back-end", "commit_pin": "7f3a91c"}]

    assert refresh_manifest(root, repos={"ba-back-end": "7f3a91c"}) == {"schema_version": 1, "repos": expected}
    (root / MANIFEST).unlink()
    assert refresh_manifest(root, repos=expected)["repos"] == expected  # a list of objects works too
    assert "discovery" not in json.loads((root / MANIFEST).read_text(encoding="utf-8"))


def test_refresh_manifest_without_a_landscape_drops_the_old_discovery_block_and_keeps_the_rest(make_project):
    root = make_project
    refresh_manifest(
        root,
        repos=[{"id": "other", "commit_pin": "abcdef1"}],
        extractor_versions={"inventory": "1.0"},
        prompt_versions={"backend-rules": "1.0"},
        card_hashes={"as-is/be/rules.jsonl": "a" * 64},
        inventory_sha256="b" * 64,
    )
    before = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    assert "discovery" in before  # the block that must not be carried over (ruling R03-18)
    (root / LANDSCAPE).unlink()

    manifest = refresh_manifest(root)

    assert "discovery" not in manifest
    assert manifest == {key: value for key, value in before.items() if key != "discovery"}
    assert json.loads((root / MANIFEST).read_text(encoding="utf-8")) == manifest
    merged = refresh_manifest(root, repos={"ba-back-end": "7f3a91c"})  # the repos argument still merges by id
    assert {repo["id"] for repo in merged["repos"]} == {"ba-back-end", "other"} and "discovery" not in merged


def test_refresh_manifest_recomputes_discovery_once_the_landscape_is_back(make_project):
    root = make_project
    landscape = (root / LANDSCAPE).read_bytes()
    (root / LANDSCAPE).unlink()
    assert "discovery" not in refresh_manifest(root)
    (root / LANDSCAPE).write_bytes(landscape)
    assert refresh_manifest(root)["discovery"]["landscape"] == LANDSCAPE
    assert check_project_report(root).violations == []


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def _run_cli(*args: str | Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run the launcher as documented (no ``-I``) from a temp folder, without PYTHON* overrides."""
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)],
            capture_output=True, env=env, cwd=cwd or scratch, check=False,
        )


def _out(result: subprocess.CompletedProcess) -> list[str]:
    return result.stdout.decode("utf-8").splitlines()


def _err(result: subprocess.CompletedProcess) -> list[str]:
    return result.stderr.decode("utf-8").splitlines()


def test_cli_apply_exit_codes(make_project, tmp_path):
    root = make_project
    path = _write_set(root, *_three_proposals(root))

    ok = _run_cli("apply", root, "--proposals", path, "--by", "Mario Rossi", "--date", "2026-12-21")
    assert ok.returncode == 0, ok.stderr.decode("utf-8")
    assert _out(ok) == ["applied 3 proposal(s): P1, P2, P3", "rejected 0 proposal(s)"]
    assert len(_lines(root, DECISIONS)) == 3
    assert check_project_report(root).violations == []

    again = _run_cli("apply", root, "--proposals", path, "--by", "Mario Rossi")  # the ledger moved on
    assert again.returncode == 1
    assert _out(again) == []
    assert _err(again) == ["error: the ledger changed since the proposals were generated; re-run the phase"]

    for args in (
        ("apply", root, "--proposals", path),  # --by is required
        ("apply", root, "--by", "x"),  # --proposals is required
        ("apply", root, "--proposals", path, "--by", "x", "--date", "21/12/2026"),
        ("apply", root, "--proposals", path, "--by", "x", "--accept", ","),  # separators and no id
        ("apply", tmp_path / "not-a-folder", "--proposals", path, "--by", "x"),
    ):
        assert _run_cli(*args).returncode == 2, args


def test_cli_apply_accept_list_and_default_date(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    result = _run_cli("apply", root, "--proposals", path, "--by", "Mario Rossi", "--accept", "P1, P3")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert _out(result) == ["applied 2 proposal(s): P1, P3", "rejected 1 proposal(s): P2"]
    decisions = _lines(root, DECISIONS)
    verdicts = [line.split(" · ")[2:4] for line in decisions]
    assert verdicts == [["P1", "accepted"], ["P2", "rejected"], ["P3", "accepted"]]
    date = decisions[0].split(" · ")[0]
    assert date.startswith("- ") and len(date) == 12 and date[2:6].isdigit()  # today, as YYYY-MM-DD


def test_cli_apply_accept_all_keyword(make_project):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    result = _run_cli("apply", root, "--proposals", path, "--by", "x", "--accept", "all", "--date", "2026-12-21")
    assert result.returncode == 0 and _out(result)[0] == "applied 3 proposal(s): P1, P2, P3"


def test_cli_apply_resolves_a_relative_proposals_path_from_the_project_root(make_project):
    root = make_project
    _write_set(root, _three_proposals(root)[2])
    result = _run_cli("apply", root, "--proposals", PROPOSALS, "--by", "x", "--date", "2026-12-21")  # cwd is elsewhere
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert _out(result) == ["applied 1 proposal(s): P3", "rejected 0 proposal(s)"]


def test_cli_apply_resolves_a_relative_proposals_path_from_the_cwd_when_not_in_the_root(make_project, tmp_path):
    root = make_project
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    write_proposals(
        cwd / "p.json", phase="scan", proposals=[_three_proposals(root)[2]], claims_sha256=ledger_sha256(root)
    )
    result = _run_cli("apply", root, "--proposals", "p.json", "--by", "x", "--date", "2026-12-21", cwd=cwd)
    assert result.returncode == 0, result.stderr.decode("utf-8")


def test_cli_apply_reports_the_new_violations_on_stderr_and_restores(make_project):
    root = make_project
    bad = make_fact(
        INTERVIEW, "L2", "0" * 64,
        extractor="interview", extractor_version="1", method="stakeholder-declared", confidence=0.9,
    )
    path = _write_set(root, _create("P1", _recovery("AS-ARCH-002", bad), bad))
    before = _bytes(root)
    result = _run_cli("apply", root, "--proposals", path, "--by", "x")
    assert result.returncode == 1
    assert _err(result)[0].startswith("error: ") and any("SPAN_MISMATCH" in line for line in _err(result))
    assert _bytes(root) == before


@pytest.mark.parametrize("accept", ["none", "NONE", "", "  "])
def test_cli_apply_accept_none_rejects_every_proposal_and_logs_each_one(make_project, accept):
    root = make_project
    path = _write_set(root, *_three_proposals(root))
    before = {rel: (root / rel).read_bytes() for rel in ("as-is/claims.jsonl", "as-is/evidence.ndjson")}
    result = _run_cli("apply", root, "--proposals", path, "--by", "Mario Rossi", "--accept", accept, "--date", "2026-12-21")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert _out(result) == ["applied 0 proposal(s)", "rejected 3 proposal(s): P1, P2, P3"]
    assert {rel: (root / rel).read_bytes() for rel in before} == before  # the ledger is untouched
    decisions = _lines(root, DECISIONS)
    assert [line.split(" · ")[2:5] for line in decisions] == [
        ["P1", "rejected", "Mario Rossi"], ["P2", "rejected", "Mario Rossi"], ["P3", "rejected", "Mario Rossi"],
    ]
    assert check_project_report(root).violations == []


RELATIONS = "as-is/db/relations.accepted.yaml"


def test_apply_is_not_undone_by_relations_stale(make_project, monkeypatch):
    """Plan decision DP04a-9: the renderer of phase 2 rewrites the relations right after the apply."""
    root = make_project
    stale = Violation(asis_rules.RELATIONS_STALE, RELATIONS, "the relations differ from their render")
    assert asis_rules.RELATIONS_STALE in asis_writer.RENDERED_AFTER_APPLY
    assert asis_rules.LANDSCAPE_STALE in asis_writer.RENDERED_AFTER_APPLY
    assert isinstance(asis_writer.RENDERED_AFTER_APPLY, frozenset)
    fact = _fact(root, "L5")
    path = _write_set(root, _create("P1", _declared("AS-RISK-001", fact), fact))
    calls = _violations_after_the_append(monkeypatch, stale)

    result = _apply(root, path, accept=None)

    assert result == ApplyResult(applied=["P1"], rejected=[])
    assert len(calls) == 2  # the report before and the report after were both asked for
    assert "AS-RISK-001" in project_last_rev(read_jsonl(root / CLAIMS)[0])
    assert _lines(root, DECISIONS) == ["- 2026-12-21 · scan · P1 · accepted · Mario Rossi · AS-RISK-001: created"]


def test_apply_still_undoes_itself_for_another_violation_next_to_relations_stale(make_project, monkeypatch):
    root = make_project
    stale = Violation(asis_rules.RELATIONS_STALE, RELATIONS, "the relations differ from their render")
    other = Violation("FACT_UNKNOWN", "as-is/claims.jsonl:9", "unknown fact f#00000000")  # a negative control
    fact = _fact(root, "L5")
    path = _write_set(root, _create("P1", _declared("AS-RISK-001", fact), fact))
    before = _bytes(root)
    _violations_after_the_append(monkeypatch, stale, other)

    with pytest.raises(ApplyError, match="FACT_UNKNOWN") as caught:
        _apply(root, path, accept=None)

    assert {violation.code for violation in caught.value.violations} == {"FACT_UNKNOWN"}
    assert asis_rules.RELATIONS_STALE not in str(caught.value)
    assert _bytes(root) == before


def test_relations_stale_is_a_code_of_the_closed_set():
    assert asis_rules.RELATIONS_STALE == "RELATIONS_STALE"
    assert "RELATIONS_STALE" in (asis_rules.__doc__ or "")  # the closed list of codes in the module docstring


def test_the_claim_key_order_writes_relation_and_table_class_right_after_the_asset():
    assert CLAIM_KEY_ORDER.index("relation") == CLAIM_KEY_ORDER.index("asset") + 1
    assert CLAIM_KEY_ORDER.index("table_class") == CLAIM_KEY_ORDER.index("relation") + 1


def test_dumps_line_writes_the_relation_of_a_claim_in_the_order_it_was_built():
    relation = {
        "table": "ORDINI", "columns": ["COD_CLI"], "parent_table": "CLIENTI", "parent_columns": ["ID_CLIENTE"],
        "schema": "APP", "parent_schema": "REF", "database": "OF_ORA", "signals": ["join-in-code"],
    }
    claim = {
        "id": "AS-DBORDINI-001", "rev": 1, "statement": "ORDINI.COD_CLI references CLIENTI.ID_CLIENTE.",
        "kind": "design-recovery", "status": "inferred", "evidence": ["f#a91c0b3e"], "relation": relation,
    }
    line = dumps_line(claim, CLAIM_KEY_ORDER)

    assert json.loads(line) == claim
    assert list(json.loads(line)["relation"]) == list(relation)
    assert line.index('"evidence"') < line.index('"relation"')
    table_class = {"table": "ORDINI", "class": "transaction"}
    assert '"table_class": {"table": "ORDINI", "class": "transaction"}' in dumps_line(
        {**{k: v for k, v in claim.items() if k != "relation"}, "table_class": table_class}, CLAIM_KEY_ORDER
    )
