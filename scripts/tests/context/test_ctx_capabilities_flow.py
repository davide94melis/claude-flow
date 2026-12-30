"""The whole of phase 6 through the launcher, on a copy of the demo (Task 8 of plan 04d).

build -> prepare -> a synthetic workflow result -> ingest -> apply -> render. `flow6` is a module fixture that only this
file writes; every other test that writes works on `copy_project(<fixture>, tmp_path)`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from ctx_helpers import DATASET
from phase6_helpers import built_copy, capability_of, citation, code_line, copy_project, run_cli, synthetic_result
from sdlc_asis import bridge
from sdlc_asis.graph import read_layer
from test_ctx_phase_outputs import CONTRACTS, missing_exits, undeclared_files

VALIDATOR = "be/src/main/java/it/demo/of/ordini/OrderValidator.java"
SENTENCE = "It checks an order on the server before it is accepted."
ARGS = "as-is/.work/capabilities/args.json"
PROPOSALS = "as-is/.work/capabilities/proposals.json"
NAME = "Validate customer orders"


def _out(done) -> str:
    return done.stdout.decode("utf-8", "replace")


def _err(done) -> str:
    return done.stderr.decode("utf-8", "replace")


def _cite(source: str) -> dict:
    path = source.split("/", 1)[1]
    count = len((DATASET / "code" / path).read_bytes().decode("utf-8").splitlines())
    line = next(n for n in range(1, count + 1) if len(code_line(path, n).strip()) >= 12)
    return citation(path, line)


def _name_entry(cap: str, source: str, **more) -> dict:
    entry = {
        "capability": cap, "name": NAME, "description": SENTENCE, "confidence": 0.9, "citations": [_cite(source)],
    }
    entry.update(more)
    return entry


def _args(root: Path) -> dict:
    return json.loads((root / ARGS).read_text("utf-8"))


def _good(root: Path) -> tuple[str, str]:
    """The L3 capability of the validator and one purchased file it owns."""
    cap_id = capability_of(root, "F:@of-legacy/" + VALIDATOR, 3)
    args = _args(root)
    cap = next(c for t in args["trees"] for c in t["capabilities"] if c["id"] == cap_id)
    return cap_id, next(s for s in cap["sources"] if s.endswith("OrderValidator.java"))


def _write_result(root: Path, names: list[dict], verdicts: list[dict] | None = None) -> Path:
    path = root / "result.json"
    path.write_text(json.dumps(synthetic_result(root, names, verdicts or [])), "utf-8")
    return path


def _prepared(root: Path) -> None:
    done = run_cli("capabilities-prepare", root)
    assert done.returncode == 0, _out(done) + _err(done)


def _verdict(root: Path) -> dict:
    args = _args(root)
    for item in args["declared"]:
        for tree in args["trees"]:
            if tree["tree"] in item["trees"]:
                cap = next((c for c in tree["capabilities"] if c["sources"]), None)
                if cap:
                    return {
                        "tree": tree["tree"], "claim_id": item["id"], "capability": cap["id"],
                        "verdict": "confirmed", "rationale": "the code says so", "citations": [_cite(cap["sources"][0])],
                    }
    raise AssertionError("no declared claim can be judged")


@pytest.fixture(scope="module")
def built6(post_phase3_project, tmp_path_factory):
    return built_copy(post_phase3_project, tmp_path_factory.mktemp("built6"))


@pytest.fixture(scope="module")
def flow6(built6, tmp_path_factory):
    """(root, cap_id, outputs): build -> prepare -> ingest of a synthetic result -> apply --accept all."""
    root = copy_project(built6, tmp_path_factory.mktemp("flow6"))
    prepare = run_cli("capabilities-prepare", root)
    assert prepare.returncode == 0, _out(prepare) + _err(prepare)
    cap_id, source = _good(root)
    result = _write_result(root, [_name_entry(cap_id, source)])
    ingest = run_cli("capabilities-ingest", root, "--result", result)
    assert ingest.returncode == 0, _out(ingest) + _err(ingest)
    apply = run_cli(
        "apply", root, "--proposals", root / PROPOSALS, "--by", "tester", "--accept", "all", "--date", "2026-12-24"
    )
    assert apply.returncode == 0, _out(apply) + _err(apply)
    return root, cap_id, {"prepare": prepare, "ingest": ingest, "apply": apply}


def test_help_lists_the_three_commands():
    done = run_cli("--help")
    assert done.returncode == 0
    for command in ("capabilities-build", "capabilities-prepare", "capabilities-ingest"):
        assert command in _out(done)


def test_full_flow_names_a_capability(flow6):
    root, cap_id, outputs = flow6
    assert _out(outputs["prepare"]).startswith(f"wrote {ARGS}")
    assert f"wrote {PROPOSALS}" in _out(outputs["ingest"])
    assert "created 1, revised 0, rejected 0" in _out(outputs["ingest"])
    wrote = [line for line in _out(outputs["apply"]).splitlines() if line.startswith("wrote ")]
    assert "wrote as-is/capabilities.yaml" in wrote and "wrote as-is/traceability.csv" in wrote
    document = yaml.safe_load((root / "as-is/capabilities.yaml").read_text("utf-8"))
    cap = next(c for c in document["capabilities"] if c["id"] == cap_id)
    assert cap["name"] == NAME and cap["claim"] == "AS-CAP-001" and cap["claim_status"] == "inferred"
    nodes, _ = read_layer(root / "as-is", "capabilities")
    assert next(n for n in nodes if n.id == cap_id).name == NAME
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    assert manifest["prompt_versions"]["capabilities-names"] == "1.0"
    assert manifest["card_hashes"]["as-is/capabilities.yaml"]


def test_named_capabilities_never_reach_the_rules(flow6):
    root, _, _ = flow6
    assert bridge.render_rules(root) == 100
    assert "AS-CAP-" not in (root / "as-is/be/rules.jsonl").read_text("utf-8")


def test_project_validates_after_apply(flow6):
    done = run_cli("validate", flow6[0])
    assert done.returncode == 0, _out(done) + _err(done)


def test_apply_none_leaves_the_ledger_as_it_was(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    _prepared(root)
    cap_id, source = _good(root)
    ingest = run_cli("capabilities-ingest", root, "--result", _write_result(root, [_name_entry(cap_id, source)]))
    assert ingest.returncode == 0, _out(ingest) + _err(ingest)
    before = (root / "as-is/claims.jsonl").read_bytes()
    done = run_cli(
        "apply", root, "--proposals", root / PROPOSALS, "--by", "tester", "--accept", "none", "--date", "2026-12-24"
    )
    assert done.returncode == 0, _out(done) + _err(done)
    assert (root / "as-is/claims.jsonl").read_bytes() == before
    decisions = (root / "as-is/decisions.md").read_text("utf-8")
    assert sum(1 for line in decisions.splitlines() if "rejected" in line and "capabilities" in line) == 1
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    assert "capabilities-names" not in manifest.get("prompt_versions", {})


def test_ingest_cli_errors(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    result = root / "result.json"
    result.write_text("{}", "utf-8")
    assert run_cli("capabilities-ingest", root, "--result", result).returncode == 2  # no args.json
    assert run_cli("capabilities-prepare", tmp_path / "nowhere").returncode == 2
    _prepared(root)
    result.write_text("this is not json", "utf-8")
    assert run_cli("capabilities-ingest", root, "--result", result).returncode == 2
    cap_id, source = _good(root)
    bad = _name_entry(cap_id, source, citations=[{**_cite(source), "quote": "this text is nowhere in the file at all"}])
    bad_only = run_cli("capabilities-ingest", root, "--result", _write_result(root, [bad]))
    assert bad_only.returncode == 1, _out(bad_only) + _err(bad_only)
    assert "created 0, revised 0, rejected 1" in _out(bad_only)
    assert "rejected: " in _out(bad_only) and " -- " in _out(bad_only)
    mixed = run_cli("capabilities-ingest", root, "--result", _write_result(root, [bad], [_verdict(root)]))
    assert mixed.returncode == 0, _out(mixed) + _err(mixed)
    assert "created 0, revised 1, rejected 1" in _out(mixed)


def test_every_file_of_the_flow_is_in_a_contract(flow6):
    assert undeclared_files(flow6[0], CONTRACTS) == []


def test_every_exit_of_capabilities_exists_after_the_flow(flow6):
    assert missing_exits(flow6[0], CONTRACTS["capabilities"]) == []


# -- final wave


def test_apply_after_the_scan_layer_is_removed_exits_1_without_a_traceback(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    _prepared(root)
    cap_id, source = _good(root)
    ingest = run_cli("capabilities-ingest", root, "--result", _write_result(root, [_name_entry(cap_id, source)]))
    assert ingest.returncode == 0, _out(ingest) + _err(ingest)
    layers = root / "as-is/graph/layers"
    (layers / "scan.nodes.csv").unlink()
    (layers / "scan.edges.csv").unlink()
    done = run_cli(
        "apply", root, "--proposals", root / PROPOSALS, "--by", "tester", "--accept", "all", "--date", "2026-12-24"
    )
    assert done.returncode == 1, _out(done) + _err(done)
    assert "Traceback" not in _err(done) and "error: " in _err(done) and "scan" in _err(done)


def test_a_second_build_after_a_name_keeps_the_map_and_the_name(flow6, tmp_path):
    root, cap_id, _outputs = flow6
    again = copy_project(root, tmp_path)
    done = run_cli("capabilities-build", again)
    assert done.returncode == 0, _out(done) + _err(done)
    assert (again / "as-is/capability-map.csv").read_bytes() == (root / "as-is/capability-map.csv").read_bytes()
    document = yaml.safe_load((again / "as-is/capabilities.yaml").read_text("utf-8"))
    cap = next(c for c in document["capabilities"] if c["id"] == cap_id)
    assert cap["name"] == NAME and cap["claim"] == "AS-CAP-001"
    nodes, _ = read_layer(again / "as-is", "capabilities")
    assert next(n for n in nodes if n.id == cap_id).name == NAME


def test_trees_with_no_id_is_a_usage_error_naming_capability_ids(built6, tmp_path):
    root = copy_project(built6, tmp_path)
    done = run_cli("capabilities-prepare", root, "--trees", ",")
    assert done.returncode == 2
    assert "expected a comma-separated list of level-1 capability ids" in _err(done)
    assert "slice" not in _err(done)
