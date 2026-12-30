"""Task 6 (plan 04d) - the pure functions of the prepare of phase 6: what to name, the outline, the declared claims."""
from __future__ import annotations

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
