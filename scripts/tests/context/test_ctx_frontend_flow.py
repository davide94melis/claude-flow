"""The whole of phase 4, the half with the model, through the launcher, on a copy of the demo (Task 12 of plan 04b).

select (the four Java slices of the demo) -> frontend-extract -> frontend-prepare -> a synthetic workflow result with the real
citations of `ordine.js` (the one of `test_ctx_frontend_ingest.py`) -> frontend-ingest -> apply -> the render of
`fe/screens.json`. `prepared4`, `ingested4c` and `flow4` are module fixtures, each a copy of the one before; they are
read-only once built, and every test that writes works on `copy_project(<fixture>, tmp_path)`.

The render of phase 4 after `apply` does not write `be/rules.jsonl` (`test_the_render_does_not_render_the_rules_of_the_server`);
the render of phase 3 that follows it does, and takes the rules of the server only: the filter of `bridge.render_rules`
(Task 9, `core:`), proved here on the flow (`test_the_render_of_phase_3_after_apply_holds_the_rules_of_the_server_only`).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from phase4_helpers import as_is_snapshot, copy_project, extracted_copy, run_cli, screens
from sdlc_asis import bridge
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.writer import card_hash
from test_ctx_frontend_ingest import (
    CLAIMS, DECLARED, ORDINI, QUANTITY, SLICE, STATE, VAT, WORK, _declared_on_ordini, _result,
)
from test_ctx_phase_outputs import CONTRACTS, missing_exits, undeclared_files

ARGS = f"{WORK}/args.json"
PROPOSALS = f"{WORK}/proposals.json"
SCREENS = "as-is/fe/screens.json"
RULES = "as-is/be/rules.jsonl"
MANIFEST = "as-is/manifest.json"
STATE_TEXT = "Session expired answer: The page answers 401 when the user has no session."


def _out(done) -> str:
    return done.stdout.decode("utf-8", "replace")


def _err(done) -> str:
    return done.stderr.decode("utf-8", "replace")


def _ok(done) -> None:
    assert done.returncode == 0, _out(done) + _err(done)


def _apply(root: Path, accept: str):
    return run_cli("apply", root, "--proposals", PROPOSALS, "--by", "tester", "--accept", accept, "--date", "2026-12-31")


def _manifest(root: Path) -> dict:
    return json.loads((root / MANIFEST).read_bytes().decode("utf-8"))


def _last(root: Path) -> dict:
    return project_last_rev(read_jsonl(root / CLAIMS)[0])


def _write_result(root: Path, result: dict) -> Path:
    path = root / "result.json"
    path.write_text(json.dumps(result), "utf-8")
    return path


@pytest.fixture(scope="module")
def extracted4(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("extracted4"))


@pytest.fixture(scope="module")
def prepared4(extracted4, tmp_path_factory):
    """(root, the process of `frontend-prepare`): a copy of `extracted4` with a declared claim on the order screen."""
    root = copy_project(extracted4, tmp_path_factory.mktemp("prepared4"))
    _declared_on_ordini(root)
    done = run_cli("frontend-prepare", root, "--slices", SLICE)
    _ok(done)
    return root, done


@pytest.fixture(scope="module")
def ingested4c(prepared4, tmp_path_factory):
    """(root, the process of `frontend-ingest`): the same, after the ingest of the synthetic result."""
    root = copy_project(prepared4[0], tmp_path_factory.mktemp("ingested4c"))
    done = run_cli("frontend-ingest", root, "--result", _write_result(root, _result()))
    _ok(done)
    return root, done


@pytest.fixture(scope="module")
def flow4(ingested4c, tmp_path_factory):
    """(root, the process of `apply`, `be/rules.jsonl` and the manifest before it): `apply --accept all`."""
    root = copy_project(ingested4c[0], tmp_path_factory.mktemp("flow4"))
    rules, manifest = (root / RULES).read_bytes(), _manifest(root)
    done = _apply(root, "all")
    _ok(done)
    return root, done, rules, manifest


def test_help_lists_the_two_commands():
    done = run_cli("--help")
    assert done.returncode == 0
    for command in ("frontend-prepare", "frontend-ingest"):
        assert command in _out(done)


# -- frontend-prepare ----------------------------------------------------------------------------------------------


def test_prepare_prints_the_args_and_the_estimate(prepared4):
    root, done = prepared4
    lines = _out(done).splitlines()
    assert lines[0] == f"wrote {ARGS}"
    assert lines[1].startswith("estimate: 1 slice(s), ") and lines[2].startswith("with agent context: about ")
    assert lines[3:] == [f"{SLICE}: 80 server rule(s) sent"] and _err(done) == ""  # the demo pages import OrderService
    args = json.loads((root / ARGS).read_bytes().decode("utf-8"))
    assert [item["slice"] for item in args["slices"]] == [SLICE] and [item["id"] for item in args["declared"]] == [DECLARED]


def test_without_slices_the_selected_java_slices_are_skipped_one_line_each(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    selected = json.loads((root / "as-is/slice-selection.json").read_bytes().decode("utf-8"))["slices"]
    assert selected and SLICE not in selected  # the selection of the demo is its Java modules: the pages need --slices
    done = run_cli("frontend-prepare", root)
    _ok(done)
    lines = _out(done).splitlines()
    assert lines[0] == f"wrote {ARGS}" and lines[1].startswith("estimate: 0 slice(s), ")
    reason = ": no page or script in the slice: nothing for the model to read"
    assert [line.removesuffix(reason) for line in lines[3:]] == [f"skipped {name}" for name in selected]
    assert all(line.endswith(reason) for line in lines[3:])


def test_select_with_five_slices_sends_the_one_with_pages_and_skips_the_four_java_ones(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    java = json.loads((root / "as-is/slice-selection.json").read_bytes().decode("utf-8"))["slices"]
    assert len(java) == 4
    _ok(run_cli("select", root, "--slices", ",".join([*java, SLICE]), "--by", "tester"))
    done = run_cli("frontend-prepare", root)  # no --slices: the selection decides
    _ok(done)
    lines = _out(done).splitlines()
    assert lines[0] == f"wrote {ARGS}" and lines[1].startswith("estimate: 1 slice(s), ")
    reason = ": no page or script in the slice: nothing for the model to read"
    assert [line.removesuffix(reason) for line in lines[3:-1]] == [f"skipped {name}" for name in java]
    assert lines[-1] == f"{SLICE}: 80 server rule(s) sent"
    assert [item["slice"] for item in json.loads((root / ARGS).read_bytes().decode("utf-8"))["slices"]] == [SLICE]


# -- frontend-ingest -----------------------------------------------------------------------------------------------


def test_ingest_prints_the_proposals_the_counts_and_one_line_per_rejection(ingested4c):
    _root, done = ingested4c
    lines = _out(done).splitlines()
    assert lines[:2] == [f"wrote {PROPOSALS}", "created 3, revised 3, rejected 2"]
    assert len(lines) == 4 and all(line.startswith("rejected: ") and " -- " in line for line in lines[2:])
    assert any("conflicts_with AS-BATCH-001" in line for line in lines[2:])
    assert any("source not in the payload of the slice" in line for line in lines[2:])


def test_the_proposals_hold_the_rules_the_state_the_groups_and_the_verdict(ingested4c):
    root, _done = ingested4c
    proposals = json.loads((root / PROPOSALS).read_bytes().decode("utf-8"))
    assert proposals["phase"] == "frontend"
    assert [(item["id"], item["action"]) for item in proposals["proposals"]] == [
        (QUANTITY, "create"), (VAT, "create"), (STATE, "create"), ("AS-ORDINI-004", "revise"), ("AS-ORDINI-011", "revise"),
        (DECLARED, "revise"),
    ]


# -- apply, and the render that follows it -----------------------------------------------------------------------


def test_apply_all_applies_the_six_proposals_and_renders_the_screens(flow4):
    _root, done, _rules, _manifest_before = flow4
    lines = _out(done).splitlines()
    assert lines[0] == f"applied 6 proposal(s): {QUANTITY}, {VAT}, {STATE}, AS-ORDINI-004, AS-ORDINI-011, {DECLARED}"
    assert lines[1] == "rejected 0 proposal(s)"
    assert lines[2:] == [f"wrote {SCREENS}"]


def test_flow_puts_each_client_rule_in_a_group_with_its_server_rule(flow4):
    last = _last(flow4[0])
    assert last[QUANTITY]["conflict_group"] == last["AS-ORDINI-011"]["conflict_group"] == "cg#quantity-limit"
    assert last[VAT]["conflict_group"] == last["AS-ORDINI-004"]["conflict_group"] == "cg#vat-length"
    assert last[QUANTITY]["behavior"]["phase"] == "frontend" and last[QUANTITY]["behavior"]["given"]
    assert "conflict_group" not in last["AS-ORDINI-003"]  # a server rule of the module that nobody contradicts
    assert last[DECLARED]["status"] == "refuted"


def test_frontend_ingest_run_again_after_apply_makes_no_second_rule(flow4, tmp_path):
    root = copy_project(flow4[0], tmp_path)
    before = _last(root)
    done = run_cli("frontend-ingest", root, "--result", root / "result.json")
    lines = _out(done).splitlines()
    assert done.returncode == 1, _out(done) + _err(done)  # rules in the result, and no proposal is born
    assert lines[:2] == [f"wrote {PROPOSALS}", "created 0, revised 0, rejected 4"]
    reasons = {line.split(" -- ", 1)[0]: line.split(" -- ", 1)[1] for line in lines[2:]}
    assert reasons[f"rejected: {_result()['rules'][0]['statement']}"] == f"already in the ledger as {QUANTITY}"
    assert reasons[f"rejected: {_result()['rules'][1]['statement']}"] == f"already in the ledger as {VAT}"
    assert any(line.startswith("rejected: state Session expired answer") and "state already named" in line for line in lines[2:])
    assert json.loads((root / PROPOSALS).read_bytes().decode("utf-8"))["proposals"] == []
    assert _last(root) == before  # the ingest writes the proposals only


def test_the_named_state_is_in_screens_json_under_its_screen(flow4):
    root = flow4[0]
    by_id = {screen["id"]: screen for screen in screens(root)["screens"]}
    assert by_id["SC:" + ORDINI]["states"] == [{
        "claim": STATE, "name": "Session expired answer", "description": "The page answers 401 when the user has no session.",
    }]
    assert _last(root)[STATE]["statement"] == STATE_TEXT
    assert [s["id"] for s in by_id.values() if s["states"]] == ["SC:" + ORDINI]


def test_the_render_records_the_prompt_and_the_hash_of_its_input_in_the_manifest(flow4):
    root = flow4[0]
    manifest = _manifest(root)
    assert manifest["prompt_versions"]["frontend-rules"] == "1.0"
    assert manifest["card_hashes"][SCREENS] == card_hash([_last(root)[STATE]], "1.0")


def test_the_render_does_not_render_the_rules_of_the_server(flow4):
    root, done, rules_before, manifest_before = flow4
    assert f"wrote {RULES}" not in _out(done)
    assert (root / RULES).read_bytes() == rules_before
    assert _manifest(root)["card_hashes"][RULES] == manifest_before["card_hashes"][RULES]


def test_the_render_of_phase_3_after_apply_holds_the_rules_of_the_server_only(flow4, tmp_path):
    root = copy_project(flow4[0], tmp_path)
    last = _last(root)
    assert last[QUANTITY]["behavior"]["phase"] == last[VAT]["behavior"]["phase"] == "frontend"  # the ledger has them
    assert bridge.render_rules(root) == 100  # the 100 rules of the pilot, and none of the client
    rows = [json.loads(line) for line in (root / RULES).read_bytes().decode("utf-8").splitlines()]
    ids = [row["id"] for row in rows]
    assert len(ids) == 100 and ids == sorted(ids) and QUANTITY not in ids and VAT not in ids
    assert all(row["behavior"].get("phase") != "frontend" for row in rows)
    # the two server rules that joined a group in phase 4 are there with their revision 2 and the group
    assert {row["id"]: row["conflict_group"] for row in rows if row["rev"] == 2} == {
        "AS-ORDINI-004": "cg#vat-length", "AS-ORDINI-011": "cg#quantity-limit",
    }
    assert all("conflict_group" not in row for row in rows if row["rev"] == 1)
    assert _manifest(root)["card_hashes"][RULES] == card_hash(rows, bridge.PROMPT_VERSION)


def test_project_validates_after_apply(flow4):
    done = run_cli("validate", flow4[0])
    assert done.returncode == 0, _out(done) + _err(done)
    assert _out(done).splitlines()[-1] == "OK"


def test_a_second_frontend_extract_keeps_the_states(flow4, tmp_path):
    root = flow4[0]
    again = copy_project(root, tmp_path)
    done = run_cli("frontend-extract", again)
    _ok(done)
    assert (again / SCREENS).read_bytes() == (root / SCREENS).read_bytes()
    assert any(screen["states"] for screen in screens(again)["screens"])


def test_every_file_of_the_flow_is_in_a_contract(flow4):
    assert undeclared_files(flow4[0], CONTRACTS) == []


def test_every_exit_of_frontend_exists_after_the_flow(flow4):
    assert missing_exits(flow4[0], CONTRACTS["frontend"]) == []


def test_every_file_the_flow_writes_is_in_the_exit_of_frontend(flow4, post_phase3_project):
    """Not only in some contract (the test above): what the commands of the phase write or change, outside its work
    folder, is in the `exit` of the contract of the phase (Task 14: the ledger, its logs and the manifest)."""
    contract = CONTRACTS["frontend"]
    before, after = as_is_snapshot(post_phase3_project), as_is_snapshot(flow4[0])
    written = {path for path, data in after.items() if before.get(path) != data and not path.startswith(contract["work_dir"])}
    assert {"as-is/claims.jsonl", "as-is/cost-log.jsonl", "as-is/egress-log.jsonl", "as-is/decisions.md", SCREENS} <= written
    assert written <= set(contract["exit"]), sorted(written - set(contract["exit"]))


def test_apply_none_rejects_every_proposal_and_leaves_the_ledger_as_it_was(ingested4c, tmp_path):
    root = copy_project(ingested4c[0], tmp_path)
    before = (root / CLAIMS).read_bytes()
    screens_before = (root / SCREENS).read_bytes()
    done = _apply(root, "none")
    _ok(done)
    assert _out(done).splitlines()[:2] == ["applied 0 proposal(s)", f"rejected 6 proposal(s): {QUANTITY}, {VAT}, {STATE}, AS-ORDINI-004, AS-ORDINI-011, {DECLARED}"]
    assert (root / CLAIMS).read_bytes() == before
    decisions = (root / "as-is/decisions.md").read_text("utf-8")
    fields = [line[2:].split(" · ") for line in decisions.splitlines() if line.startswith("- 2026-12-31 · frontend · ")]
    assert [(item[2], item[3], item[4]) for item in fields] == [  # id, verdict, who
        (claim, "rejected", "tester") for claim in (QUANTITY, VAT, STATE, "AS-ORDINI-004", "AS-ORDINI-011", DECLARED)
    ]
    assert (root / SCREENS).read_bytes() == screens_before and all(not s["states"] for s in screens(root)["screens"])
    assert "frontend-rules" not in _manifest(root).get("prompt_versions", {})
    assert SCREENS not in _manifest(root).get("card_hashes", {})


# -- the exits of the commands -------------------------------------------------------------------------------------


def _bad_rule() -> dict:
    rule = _result()["rules"][0]
    return {**rule, "citations": [{**rule["citations"][0], "quote": "this text is nowhere in the file at all"}]}


def _bad_state() -> dict:
    state = _result()["states"][0]
    return {**state, "citations": [{**state["citations"][0], "quote": "this text is nowhere in the file at all"}]}


@pytest.mark.parametrize("what", ["rules", "states"])
def test_ingest_exits_1_when_the_result_had_rules_or_states_and_no_proposal_is_born(prepared4, tmp_path, what):
    root = copy_project(prepared4[0], tmp_path)
    result = {"partial": False, "prompt_version": "1.0", "rules": [], "states": [], "verdicts": []}
    result[what] = [_bad_rule() if what == "rules" else _bad_state()]
    done = run_cli("frontend-ingest", root, "--result", _write_result(root, result))
    assert done.returncode == 1, _out(done) + _err(done)
    lines = _out(done).splitlines()
    assert lines[:2] == [f"wrote {PROPOSALS}", "created 0, revised 0, rejected 1"]
    assert lines[2].startswith("rejected: ") and " -- no valid citation" in lines[2]


def test_a_valid_verdict_is_a_proposal_so_the_exit_is_0_even_if_the_rule_was_rejected(prepared4, tmp_path):
    root = copy_project(prepared4[0], tmp_path)
    result = {**_result(), "rules": [_bad_rule()], "states": []}
    done = run_cli("frontend-ingest", root, "--result", _write_result(root, result))
    assert done.returncode == 0, _out(done) + _err(done)
    assert "created 0, revised 1, rejected 1" in _out(done)


def test_an_empty_result_is_not_a_refusal(prepared4, tmp_path):
    root = copy_project(prepared4[0], tmp_path)
    result = {"partial": False, "prompt_version": "1.0", "rules": [], "states": [], "verdicts": []}
    done = run_cli("frontend-ingest", root, "--result", _write_result(root, result))
    assert done.returncode == 0, _out(done) + _err(done)
    assert _out(done).splitlines() == [f"wrote {PROPOSALS}", "created 0, revised 0, rejected 0"]


def test_cli_errors_are_usage_errors(extracted4, post_phase3_project, tmp_path):
    root = copy_project(extracted4, tmp_path / "a")
    result = _write_result(root, _result())
    missing_args = run_cli("frontend-ingest", root, "--result", result)  # no frontend-prepare yet
    assert missing_args.returncode == 2 and "frontend-prepare" in _err(missing_args)
    assert run_cli("frontend-prepare", tmp_path / "nowhere").returncode == 2
    assert run_cli("frontend-ingest", tmp_path / "nowhere", "--result", result).returncode == 2
    no_slice = run_cli("frontend-prepare", root, "--slices", ",")
    assert no_slice.returncode == 2 and "expected a comma-separated list of slice ids" in _err(no_slice)
    assert run_cli("frontend-ingest", root).returncode == 2  # --result is required
    plain = copy_project(post_phase3_project, tmp_path / "b")  # frontend-extract was not run
    before_extract = run_cli("frontend-prepare", plain, "--slices", SLICE)
    assert before_extract.returncode == 2 and "frontend-extract" in _err(before_extract)
    run_cli("frontend-prepare", root, "--slices", SLICE)
    unreadable = root / "bad.json"
    unreadable.write_text("this is not json", "utf-8")
    bad = run_cli("frontend-ingest", root, "--result", unreadable)
    assert bad.returncode == 2 and "cannot read the workflow result" in _err(bad)
    assert "Traceback" not in _err(bad)
