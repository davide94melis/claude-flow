"""`capabilities-ingest` on the demo (Task 7 of plan 04d), in process.

`named6` is a module fixture: a copy of a built project, `prepare`, then `ingest` of a synthetic result. It is read-only
once built; a test that runs `prepare` or `ingest` again, touches the map or asserts the absence of a file works on a copy.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ctx_helpers import DATASET
from phase6_helpers import MAP, built_copy, capability_of, citation, code_line, copy_project, synthetic_result
from sdlc_asis import bridge_capabilities as bc
from sdlc_asis.scan import ScanEnvironmentError, ScanRefused

AT = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
VALIDATOR = "be/src/main/java/it/demo/of/ordini/OrderValidator.java"
SENTENCE = "It checks an order on the server before it is accepted."


@pytest.fixture(scope="module")
def built6(post_phase3_project, tmp_path_factory):
    return built_copy(post_phase3_project, tmp_path_factory.mktemp("built6"))


def _args(root: Path) -> dict:
    return json.loads((root / bc.ARGS_PATH).read_text("utf-8"))


def _cite(source: str, which: int = 0) -> dict:
    """A valid citation on the ``which``-th line of a purchased file that has enough text to be a quote."""
    path = source.split("/", 1)[1]
    count = len((DATASET / "code" / path).read_bytes().decode("utf-8").splitlines())
    lines = [n for n in range(1, count + 1) if len(code_line(path, n).strip()) >= 12]
    return citation(path, lines[which])


def _name(cap: str, source: str, **more) -> dict:
    entry = {
        "capability": cap, "name": "Validate customer orders", "description": SENTENCE, "confidence": 0.9,
        "citations": [_cite(source)],
    }
    entry.update(more)
    return entry


def _entries(args: dict) -> dict:
    return {c["id"]: (t, c) for t in args["trees"] for c in t["capabilities"]}


def _verdict_targets(args: dict) -> dict[str, tuple[dict, dict]]:
    """claim id -> (tree entry, a capability of that tree with a purchased file) for every declared claim offered."""
    found = {}
    for item in args["declared"]:
        for tree in args["trees"]:
            if tree["tree"] in item["trees"]:
                cap = next((c for c in tree["capabilities"] if c["sources"]), None)
                if cap:
                    found.setdefault(item["id"], (tree, cap))
    return found


def _verdict(args: dict, claim_id: str, verdict: str, rationale: str = "the code says so") -> dict:
    tree, cap = _verdict_targets(args)[claim_id]
    return {
        "tree": tree["tree"], "claim_id": claim_id, "capability": cap["id"], "verdict": verdict, "rationale": rationale,
        "citations": [_cite(cap["sources"][0])],
    }


@pytest.fixture(scope="module")
def named6(built6, tmp_path_factory):
    """(root, args, outcome, proposals, good): prepare and ingest of a synthetic result with good and bad entries."""
    root = copy_project(built6, tmp_path_factory.mktemp("named6"))
    bc.prepare(root, now=lambda: AT)
    args = _args(root)
    good = capability_of(root, "F:@of-legacy/" + VALIDATOR, 3)
    tree, cap = _entries(args)[good]
    assert cap["to_name"] and any(s.endswith("OrderValidator.java") for s in cap["sources"]), cap
    source = next(s for s in cap["sources"] if s.endswith("OrderValidator.java"))
    foreign = next(  # a purchased file the capability does not own
        s for t in args["trees"] for c in t["capabilities"] for s in c["sources"] if s not in cap["sources"]
    )
    not_to_name = next(c for t in args["trees"] for c in t["capabilities"] if not c["to_name"])
    doc = {"source_file": f"{MAP}#{tree['tree']}", "locator": "L1", "quote": "capability tree " + tree["tree"]}
    names = [
        _name(good, source, citations=[{**_cite(source), "quote": "this text is nowhere in the file at all"}]),
        _name(good, source, citations=[_cite(foreign)]),  # source of another capability
        _name(good, source, citations=[doc]),
        _name(good, source, name="Validate: orders"),
        _name(good, source),  # confidence removed below
        _name(not_to_name["id"], source),
        _name(good, source),
        _name(good, source),  # duplicate
    ]
    del names[4]["confidence"]
    result = synthetic_result(root, names, [
        _verdict(args, "AS-HIST-001", "confirmed", "the runbook is right"),
        _verdict(args, "AS-RISK-001", "confirmed", "an empty VAT number stops the batch"),
    ])
    path = root / "result.json"
    path.write_text(json.dumps(result), "utf-8")
    outcome = bc.ingest(root, path, now=lambda: AT)
    proposals = json.loads((root / bc.PROPOSALS_PATH).read_text("utf-8"))
    return root, args, outcome, proposals, good


def _by_id(proposals: dict) -> dict:
    return {p["id"]: p for p in proposals["proposals"]}


def test_a_valid_name_becomes_an_as_cap_claim(named6):
    _root, _args_, outcome, proposals, good = named6
    created = [p for p in proposals["proposals"] if p["action"] == "create"]
    assert [p["id"] for p in created] == ["AS-CAP-001"] and outcome.created == 1
    claim = created[0]["claim"]
    assert claim["rev"] == 1 and claim["kind"] == "design-recovery" and claim["status"] == "inferred"
    assert claim["statement"] == f"Validate customer orders: {SENTENCE}"
    assert claim["scope"] == {"capabilities": [good]} and "behavior" not in claim
    assert claim["evidence"] and [f["fact_id"] for f in created[0]["facts"]] == claim["evidence"]
    assert created[0]["summary"] == f"AS-CAP-001: name of {good}"
    assert all(f["confidence"] == 0.9 for f in created[0]["facts"])


def test_bad_names_are_rejected_with_their_reason(named6):
    root, args, outcome, _proposals, good = named6
    reasons = [reason for _what, reason in outcome.rejected]
    tree = _entries(args)[good][0]["tree"]
    assert f"capability already named in this result: {good}" in reasons
    assert any(r.startswith("no valid citation (quote not found in the redacted lines") for r in reasons)
    assert sum(r.startswith("no valid citation (source not in the payload of the slice: @") for r in reasons) == 1
    assert f"no valid citation (source not in the payload of the slice: {MAP}#{tree})" in reasons
    assert "malformed name: a verb and an object, at most 80 characters, no colon or line break" in reasons
    assert "malformed name entry: capability, name, description and a numeric confidence are required" in reasons
    assert any(r.startswith("capability not offered for naming in this tree: CAP-") for r in reasons)
    assert outcome.rules_seen == 8


def test_verdicts_revise_the_declared_claims(named6):
    _root, _args_, outcome, proposals, _good = named6
    by_id = _by_id(proposals)
    hist, risk = by_id["AS-HIST-001"], by_id["AS-RISK-001"]
    assert outcome.revised == 2 and hist["action"] == risk["action"] == "revise"
    assert hist["claim"]["rev"] == 3 and hist["claim"]["status"] == "refuted"
    assert "[conflicting verdict: confirmed on CAP-" in hist["claim"]["refutation"]
    assert {"f#8f7a9dfb", "f#12ef3e69", "f#4bd9242d"} <= set(hist["claim"]["refuted_by"])
    assert len(hist["claim"]["refuted_by"]) > 3
    assert risk["claim"]["rev"] == 3 and risk["claim"]["status"] == "confirmed"
    caps = risk["claim"]["scope"]["capabilities"]
    assert caps[0] == "esportazione-fatture" and len(caps) == 2 and caps[1].startswith("CAP-")


def test_a_verdict_on_a_claim_not_offered_is_rejected(named6, tmp_path):
    root, args, _outcome, _proposals, _good = named6
    work = copy_project(root, tmp_path / "copy")
    tree, cap = next(iter(_verdict_targets(args).values()))
    base = {"tree": tree["tree"], "capability": cap["id"], "verdict": "refuted", "citations": [_cite(cap["sources"][0])]}
    verdicts = [
        {**base, "claim_id": "AS-BE-001"},  # not declared, not offered
        {**base, "claim_id": "AS-RISK-001", "capability": "CAP-L3-99"},  # capability not in the tree
        {**base, "claim_id": "AS-RISK-001", "verdict": "maybe"},
        {**base, "claim_id": "AS-RISK-001", "tree": "CAP-L1-99"},
    ]
    result = synthetic_result(work, [], verdicts)
    path = work / "result.json"
    path.write_text(json.dumps(result), "utf-8")
    outcome = bc.ingest(work, path, now=lambda: AT)
    reasons = [reason for _what, reason in outcome.rejected]
    assert reasons == [
        "claim not sent to the model for this tree",
        "capability not in this tree: CAP-L3-99",
        "malformed verdict: claim_id, capability and verdict (confirmed or refuted) are required",
        "tree not sent to the model: CAP-L1-99",
    ]
    assert outcome.created == outcome.revised == 0


def test_ingest_writes_proposals_and_one_cost_line(named6):
    root, args, _outcome, proposals, _good = named6
    assert proposals["phase"] == "capabilities"
    extra = proposals["extra"]
    assert extra["capability_map_sha256"] == args["capability_map_sha256"]
    assert extra["prompt_version"] == bc.PROMPT_VERSION and extra["rejected"]
    rows = [json.loads(line) for line in (root / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()]
    mine = [row for row in rows if row["phase"] == "capabilities"]
    assert len(mine) == 1 and mine[0]["output_tokens"] == 1234
    assert mine[0]["slices"] == [t["tree"] for t in args["trees"]]
    assert mine[0]["estimated_tokens_in"] > 0


def test_ingest_refuses_when_the_map_changed(built6, tmp_path):
    root = copy_project(built6, tmp_path / "copy")
    bc.prepare(root, now=lambda: AT)
    path = root / "result.json"
    path.write_text(json.dumps(synthetic_result(root, [], [])), "utf-8")
    with (root / MAP).open("ab") as handle:
        handle.write(b"CAP-L1-99,1,CAP-L2-99,capability\n")
    with pytest.raises(ScanRefused, match="changed after capabilities-prepare: run capabilities-prepare again"):
        bc.ingest(root, path, now=lambda: AT)
    assert not (root / bc.PROPOSALS_PATH).exists()


def test_ingest_without_args_is_an_environment_error(built6, tmp_path):
    root = copy_project(built6, tmp_path / "copy")
    path = root / "result.json"
    path.write_text(json.dumps({"names": [], "verdicts": []}), "utf-8")
    with pytest.raises(ScanEnvironmentError, match="capabilities-prepare"):
        bc.ingest(root, path, now=lambda: AT)


def test_a_non_string_tree_is_rejected_without_stopping_the_ingest(named6, tmp_path):
    root, args, _outcome, _proposals, good = named6
    work = copy_project(root, tmp_path / "copy")
    tree, cap = _entries(args)[good]
    source = next(s for s in cap["sources"] if s.endswith("OrderValidator.java"))
    claim_id = next(iter(_verdict_targets(args)))
    verdict = {**_verdict(args, claim_id, "refuted"), "tree": ["x"]}
    result = synthetic_result(work, [_name(good, source, tree=[]), _name(good, source, tree={}), _name(good, source)], [verdict])
    path = work / "result.json"
    path.write_text(json.dumps(result), "utf-8")
    outcome = bc.ingest(work, path, now=lambda: AT)
    reasons = [reason for _what, reason in outcome.rejected]
    assert reasons == [
        "tree not sent to the model: []", "tree not sent to the model: {}", 'tree not sent to the model: ["x"]',
    ]
    assert outcome.created == 1 and outcome.revised == 0


# -- final wave


def test_a_name_with_double_spaces_is_stored_compressed(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    bc.prepare(root, now=lambda: AT)
    args = _args(root)
    good = capability_of(root, "F:@of-legacy/" + VALIDATOR, 3)
    _tree, cap = _entries(args)[good]
    source = next(s for s in cap["sources"] if s.endswith("OrderValidator.java"))
    result = synthetic_result(root, [_name(good, source, name="Validate  customer   orders")], [])
    path = root / "result.json"
    path.write_text(json.dumps(result), "utf-8")
    bc.ingest(root, path, now=lambda: AT)
    proposals = json.loads((root / bc.PROPOSALS_PATH).read_text("utf-8"))
    created = [p for p in proposals["proposals"] if p["action"] == "create"]
    assert [p["claim"]["statement"] for p in created] == [f"Validate customer orders: {SENTENCE}"]
