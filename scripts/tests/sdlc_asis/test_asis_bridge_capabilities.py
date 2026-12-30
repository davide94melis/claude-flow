"""Task 6 (plan 04d) - the pure functions of the prepare of phase 6: what to name, the outline, the declared claims."""
from __future__ import annotations

import pytest

from sdlc_asis import bridge_capabilities as bc
from sdlc_asis.capabilities import MapRow

A, B, C, D = "F:@r/a.java", "F:@r/b.java", "F:@r/c.java", "F:@r/d.java"


def _rows() -> list[MapRow]:
    return [
        MapRow("CAP-L1-01", 1, "CAP-L2-01", "capability"),
        MapRow("CAP-L1-01", 1, "CAP-L2-02", "capability"),
        MapRow("CAP-L1-02", 1, "CAP-L2-03", "capability"),
        MapRow("CAP-L2-01", 2, "CAP-L3-01", "capability"),
        MapRow("CAP-L2-02", 2, "CAP-L3-02", "capability"),
        MapRow("CAP-L2-03", 2, "CAP-L3-03", "capability"),
        MapRow("CAP-L3-01", 3, A, "file"),
        MapRow("CAP-L3-01", 3, B, "file"),
        MapRow("CAP-L3-01", 3, "RULE:AS-BE-001", "rule"),
        MapRow("CAP-L3-02", 3, C, "file"),
        MapRow("CAP-L3-03", 3, D, "file"),
    ]


BOUGHT = {A: ("r", "m1"), C: ("r", "m2")}


def test_to_name_skips_single_child_named_and_unbought_capabilities():
    # L1-01 has two children and bought files; L2-01/L2-02 have one child each; L1-02 is a chain with no bought file
    assert bc.to_name(_rows(), BOUGHT, set()) == {"CAP-L1-01": ["CAP-L1-01", "CAP-L3-01", "CAP-L3-02"]}
    assert bc.to_name(_rows(), BOUGHT, {"CAP-L3-01", "CAP-L1-01"}) == {"CAP-L1-01": ["CAP-L3-02"]}
    assert bc.to_name(_rows(), {D: ("r", "m3")}, set()) == {"CAP-L1-02": ["CAP-L3-03"]}
    assert bc.to_name(_rows(), {}, set()) == {}


def test_tree_outline_marks_what_to_name_and_lists_units_and_rules():
    text = bc.tree_outline(
        "CAP-L1-01", _rows(), {"CAP-L1-01", "CAP-L3-01"}, {"AS-BE-001": "A rule\nover two lines"}
    )
    assert text.splitlines() == [
        "capability tree CAP-L1-01",
        "CAP-L1-01 level 1 [to name]",
        "  CAP-L2-01 level 2",
        "    CAP-L3-01 level 3 [to name]",
        f"      unit {A}",
        f"      unit {B}",
        "      rule AS-BE-001: A rule over two lines",
        "  CAP-L2-02 level 2",
        "    CAP-L3-02 level 3",
        f"      unit {C}",
    ]
    assert "CAP-L1-02" not in text and text.endswith("\n")


def _claim(cid, **over):
    claim = {
        "id": cid, "kind": "declared", "status": "declared", "topic": "risk", "statement": f"s {cid}",
        "scope": {"capabilities": ["label-x"], "modules": ["m1"]},
    }
    claim.update(over)
    return claim


def test_declared_for_offers_judgeable_claims_with_capabilities():
    reach = {"CAP-L1-01": {("r", "it.m1")}, "CAP-L1-02": {("r", "other")}}
    claims = {
        c["id"]: c for c in (
            _claim("AS-A-001"),
            _claim("AS-A-002", topic="criticality"),
            _claim("AS-A-003", status="gap"),
            _claim("AS-A-004", status="refuted"),
            _claim("AS-A-005", scope={"capabilities": []}),
            _claim("AS-A-006", scope={"modules": ["m1"]}),
            _claim("AS-A-007", scope={"capabilities": ["l1", "l2"]}),
            _claim("AS-A-008", kind="design-recovery"),
            _claim("AS-A-009", scope={"capabilities": ["l"], "repos": ["nowhere"]}),
        )
    }
    offered = bc.declared_for(claims, reach)
    assert [(d["id"], d["trees"]) for d in offered] == [
        ("AS-A-001", ["CAP-L1-01"]),
        ("AS-A-004", ["CAP-L1-01"]),
        ("AS-A-007", ["CAP-L1-01", "CAP-L1-02"]),  # no repos/modules: every tree
    ]
    assert offered[0] == {"id": "AS-A-001", "statement": "s AS-A-001", "labels": ["label-x"], "trees": ["CAP-L1-01"]}
    assert offered[2]["labels"] == ["l1", "l2"]


def test_bought_units_keeps_only_code_text_files_of_selected_slices_in_readable_repos():
    def row(repo, module, path, role="code", content="text"):
        return {"repo": repo, "module": module, "path": path, "role": role, "content": content}

    inventory = [
        row("r", "m1", "a.java"),                      # selected: kept
        row("r", "m2", "b.java"),                      # unselected module: dropped
        row("r", "m1", "c.bin", content="binary"),     # not text: dropped
        row("r", "m1", "d.xml", role="build"),         # not code: dropped
        row("other", "m1", "e.java"),                  # repo not readable: dropped
    ]
    assert bc.bought_units(inventory, ["r:m1", "other:m1"], {"r"}) == {"F:@r/a.java": ("r", "m1")}


# ---------------------------------------------------------------------------
# Task 7 - check_name and verdict_revision
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name, ok", [
    ("Emettere le fatture", True), ("Fatture", False), ("Emettere: fatture", False), ("Emettere\nfatture", False),
    ("E " * 41, False), ("", False), (3, False),
    ("Emettere\tfatture", False), ("Emettere\u2028fatture", False), ("Emettere\u0085fatture", False),
    ("Emettere\x0bfatture", False), ("Emettere\x0cfatture", False), ("Emettere\x00fatture", False),
    ("Emettere  le   fatture", True), ("Emettere fatture\u2029", True), (" Emettere fatture ", True),  # a trailing separator is not a second line
])
def test_check_name(name, ok):
    assert (bc.check_name(name) == "") is ok
    if not ok:
        assert bc.check_name(name) == (
            "malformed name: a verb and an object, at most 80 characters, no colon or line break"
        )


def _fact(fid: str) -> dict:
    return {"fact_id": fid}


def _decl(status="declared", **more) -> dict:
    claim = {
        "id": "AS-X-001", "rev": 2, "statement": "s", "kind": "declared", "status": status, "evidence": ["f#0"],
        "scope": {"capabilities": ["label"]}, "topic": "risk",
    }
    claim.update(more)
    return claim


def _j(verdict, cap="CAP-L3-02", rationale="why", facts=("f#1",), tree="CAP-L1-01"):
    return bc.Judged(verdict, cap, tree, rationale, tuple(_fact(f) for f in facts))


def test_verdict_revision_declared_confirmed_extends_the_evidence():
    proposal = bc.verdict_revision(_decl(), [_j("confirmed", facts=("f#1", "f#0"))])
    revised = proposal.claim
    assert proposal.action == "revise" and proposal.id == "AS-X-001" and revised["rev"] == 3
    assert revised["status"] == "confirmed" and revised["evidence"] == ["f#0", "f#1"]
    assert proposal.summary == "AS-X-001: confirmed by the capabilities of CAP-L3-02"
    assert [f["fact_id"] for f in proposal.facts] == ["f#1", "f#0"]


def test_verdict_revision_refuted_wins_over_confirmed():
    proposal = bc.verdict_revision(
        _decl(), [_j("confirmed", "CAP-L3-03", facts=("f#2",)), _j("refuted", "CAP-L3-01", "no", ("f#1",))]
    )
    revised = proposal.claim
    assert revised["status"] == "refuted" and revised["refuted_by"] == ["f#1", "f#2"]
    assert revised["refutation"] == "no [conflicting verdict: confirmed on CAP-L3-03; refuted wins]"
    assert revised["scope"]["capabilities"] == ["label", "CAP-L3-01", "CAP-L3-03"]
    assert proposal.summary == "AS-X-001: refuted by the capabilities of CAP-L3-01, CAP-L3-03"


def test_verdict_revision_confirmed_then_refuted():
    claim = _decl("confirmed", evidence=["f#0", "f#9"])
    revised = bc.verdict_revision(claim, [_j("refuted", rationale="it is not so")]).claim
    assert revised["status"] == "refuted" and revised["refutation"] == "it is not so [previously confirmed]"
    assert revised["refuted_by"] == ["f#1"] and revised["evidence"] == ["f#0", "f#9"]


def test_verdict_revision_refuted_then_confirmed_stays_refuted():
    claim = _decl("refuted", refuted_by=["f#7"], refutation="old reason")
    revised = bc.verdict_revision(claim, [_j("confirmed", facts=("f#1",))]).claim
    assert revised["status"] == "refuted" and revised["refuted_by"] == ["f#7", "f#1"]
    assert revised["refutation"] == "old reason [conflicting verdict: confirmed on CAP-L3-02; refuted wins]"


def test_verdict_revision_adds_the_capability_once_after_the_labels():
    revised = bc.verdict_revision(_decl(), [_j("confirmed"), _j("confirmed", facts=("f#3",))]).claim
    assert revised["scope"]["capabilities"] == ["label", "CAP-L3-02"]
    assert bc.verdict_revision(revised, [_j("confirmed")]) is None  # nothing new: no revision
    again = bc.verdict_revision(revised, [_j("confirmed", cap="CAP-L3-05")]).claim
    assert again["scope"]["capabilities"] == ["label", "CAP-L3-02", "CAP-L3-05"]


def test_verdict_revision_does_not_repeat_a_rationale_already_in_the_refutation():
    claim = _decl("refuted", refuted_by=["f#7"], refutation="same reason")
    revised = bc.verdict_revision(claim, [_j("refuted", rationale="same reason"), _j("refuted", rationale="new one")]).claim
    assert revised["refutation"] == "same reason; new one"


# -- final wave


def test_a_short_rationale_contained_in_a_longer_one_is_still_added():
    claim = _decl("refuted", refuted_by=["f#7"], refutation="a long reason")
    revised = bc.verdict_revision(claim, [_j("refuted", rationale="a")]).claim
    assert revised["refutation"] == "a long reason; a"


def test_a_rationale_equal_to_one_part_of_a_refutation_is_not_repeated():
    claim = _decl("refuted", refuted_by=["f#7"], refutation="first; second")
    revised = bc.verdict_revision(claim, [_j("refuted", rationale="second"), _j("refuted", rationale="third")]).claim
    assert revised["refutation"] == "first; second; third"


def test_the_conflict_note_is_not_appended_twice_for_the_same_capabilities():
    claim = _decl("refuted", refuted_by=["f#7"], refutation="old reason")
    first = bc.verdict_revision(claim, [_j("confirmed", facts=("f#1",))]).claim
    assert first["refutation"].count("[conflicting verdict") == 1
    again = bc.verdict_revision(first, [_j("confirmed", facts=("f#2",)), _j("refuted", rationale="old reason")])
    assert again.claim["refutation"] == first["refutation"]  # same note, same rationale
    assert again.claim["refuted_by"] == ["f#7", "f#1", "f#2"]
    other = bc.verdict_revision(first, [_j("confirmed", cap="CAP-L3-04", facts=("f#1",))]).claim
    assert other["refutation"].count("[conflicting verdict") == 2


def test_no_revision_when_nothing_changes():
    claim = _decl("refuted", refuted_by=["f#1"], refutation="why", scope={"capabilities": ["label", "CAP-L3-02"]})
    assert bc.verdict_revision(claim, [_j("refuted", rationale="why", facts=("f#1",))]) is None
    confirmed = _decl("confirmed", evidence=["f#0", "f#1"], scope={"capabilities": ["label", "CAP-L3-02"]})
    assert bc.verdict_revision(confirmed, [_j("confirmed", facts=("f#1",))]) is None
    assert bc.verdict_revision(confirmed, [_j("confirmed", facts=("f#2",))]) is not None


@pytest.mark.parametrize("scope", [
    {"capabilities": ["label"], "interfaces": ["IF:x"]},
    {"capabilities": ["label"], "jobs": ["JOB:cron:j"]},
])
def test_declared_for_leaves_interface_and_job_claims_to_the_other_phases(scope):
    claims = {"AS-A-001": _claim("AS-A-001", scope=scope), "AS-A-002": _claim("AS-A-002", scope={
        "capabilities": ["label"], "interfaces": [], "jobs": []})}
    assert [d["id"] for d in bc.declared_for(claims, {"CAP-L1-01": {("r", "m")}})] == ["AS-A-002"]


def _wide_rows() -> list[MapRow]:
    return [
        MapRow("CAP-L1-01", 1, "CAP-L2-01", "capability"),
        MapRow("CAP-L2-01", 2, "CAP-L3-100", "capability"),
        MapRow("CAP-L2-01", 2, "CAP-L3-99", "capability"),
        MapRow("CAP-L3-99", 3, A, "file"),
        MapRow("CAP-L3-100", 3, C, "file"),
    ]


def test_capabilities_are_ordered_by_number_not_by_string():
    rows = _wide_rows()
    bought = {A: ("r", "m1"), C: ("r", "m2")}
    assert bc.to_name(rows, bought, set()) == {"CAP-L1-01": ["CAP-L2-01", "CAP-L3-99", "CAP-L3-100"]}
    lines = bc.tree_outline("CAP-L1-01", rows, set(), {}).splitlines()
    assert [line.strip().split()[0] for line in lines if "level 3" in line] == ["CAP-L3-99", "CAP-L3-100"]
    children, _parent = bc._structure(rows)
    assert bc._tree_members("CAP-L1-01", children) == ["CAP-L1-01", "CAP-L2-01", "CAP-L3-99", "CAP-L3-100"]
