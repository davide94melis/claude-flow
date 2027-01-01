"""`frontend-ingest` on the demo (Task 11 of plan 04b), in process.

`ingested4` is a module fixture: a copy of the project after `frontend-extract`, one declared claim on `ordini.jsp`,
`prepare` of the slice `of-legacy:fe/webapp` and `ingest` of a synthetic result with the real limits of the client
(`MAX_QTA_RIGA` at line 17 of `ordine.js`, the length of the VAT number at lines 24-32) against the rules of the server
(`AS-ORDINI-011`, `AS-ORDINI-004`). It is read-only once built; a test that writes works on a copy. The unit tests of the
checks, one by one, are in `tests/sdlc_asis/test_asis_bridge_frontend.py`. The command (`frontend-ingest`) is the Task 12.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from phase4_helpers import append_lines, commit_to_code, copy_project, extract, extracted_copy, inventory_row
from phase6_helpers import citation
from sdlc_asis import bridge_frontend as bf
from sdlc_asis import bridge_frontend_ingest as bi
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.writer import apply_proposals

AT = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
SLICE = "of-legacy:fe/webapp"
WORK = "as-is/.work/frontend"
CLAIMS = "as-is/claims.jsonl"
ORDINI = "@of-legacy/fe/webapp/ordini.jsp"
JS = "fe/webapp/js/ordine.js"
QUANTITY = "AS-WEBAPP-001"
VAT = "AS-WEBAPP-002"
STATE = "AS-WEBAPP-003"
DECLARED = "AS-ARCH-099"


@pytest.fixture(scope="module")
def extracted4(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("extracted4"))


def _append_claim(root: Path, claim: dict) -> None:
    path = root / CLAIMS
    data = path.read_bytes()
    path.write_bytes(data + (b"" if data.endswith(b"\n") else b"\n") + (json.dumps(claim, ensure_ascii=False) + "\n").encode("utf-8"))


def _declared_on_ordini(root: Path) -> None:
    """A declared claim about the order screen, with a fact of the ledger as its evidence (so that `apply` takes it)."""
    fact = json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[0])["fact_id"]
    _append_claim(root, {
        "id": DECLARED, "rev": 1, "statement": "The order form lets a user enter at most 999 pieces on a row.",
        "kind": "declared", "status": "declared", "evidence": [fact], "scope": {"screens": ["ordini.jsp"]},
        "topic": "architecture", "declared_by": {
            "kind": "person", "role": "solution-architect", "name": "Paolo Neri", "date": "2026-11-20",
            "session": "2026-11-20-architetto-neri",
        },
    })


def _result() -> dict:
    return {
        "partial": False, "prompt_version": bf.PROMPT_VERSION, "meta_run": {"slices": 1, "failed": [], "output_tokens": 4321},
        "rules": [
            {
                "slice": SLICE, "screens": [ORDINI],
                "statement": "WHEN the quantity of an order row is above 9999 THE SYSTEM SHALL refuse the form in the browser",
                "given": "the form of a new order in the browser", "when": "the quantity of a row is above 9999",
                "then": "the form is not sent and the error of the row is shown", "confidence": 0.9,
                "citations": [citation(JS, 6), citation(JS, 17)],
                "conflicts_with": ["AS-ORDINI-011"], "conflict_group": "quantity-limit",
            },
            {
                "slice": SLICE, "screens": [ORDINI],
                "statement": "WHEN the VAT number is filled in THE SYSTEM SHALL accept a length of 11 or 16 characters",
                "given": "the form of a customer in the browser", "when": "the VAT number is not empty",
                "then": "it passes the check if it has 11 or 16 characters", "confidence": 0.85,
                "citations": [citation(JS, 24, 32)],
                "conflicts_with": ["AS-ORDINI-004", "AS-BATCH-001"], "conflict_group": "vat-length",
            },
            {  # cites the Java of the server: not a source of the slice
                "slice": SLICE, "screens": [ORDINI], "statement": "WHEN a row is empty THE SYSTEM SHALL skip it",
                "given": "a row", "when": "it has no article", "then": "it is skipped", "confidence": 0.8,
                "citations": [citation("be/src/main/java/it/demo/of/ordini/OrderValidator.java", 1)],
            },
        ],
        "states": [{
            "slice": SLICE, "screen": "SC:" + ORDINI, "name": "Session expired answer",
            "description": "The page answers 401 when the user has no session.", "citations": [citation("fe/webapp/ordini.jsp", 31, 32)],
        }],
        "verdicts": [{
            "claim_id": DECLARED, "verdict": "refuted", "slice": SLICE, "citations": [citation(JS, 17)],
            "rationale": "the client lets 9999 pieces through, not 999",
        }],
    }


@pytest.fixture(scope="module")
def ingested4(extracted4, tmp_path_factory):
    """(root, args, outcome, proposals): the whole flow of the demo up to the proposals, on a copy of `extracted4`."""
    root = copy_project(extracted4, tmp_path_factory.mktemp("ingested4"))
    _declared_on_ordini(root)
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    result = root / WORK / "result.json"
    result.write_text(json.dumps(_result()), "utf-8")
    outcome = bf.ingest(root, result, now=lambda: AT)
    proposals = json.loads((root / WORK / "proposals.json").read_text("utf-8"))
    return root, run.args, outcome, proposals


def _by_id(proposals: dict) -> dict:
    return {item["id"]: item for item in proposals["proposals"]}


def test_the_demo_declared_claim_and_the_server_rules_are_in_the_args(ingested4):
    _root, args, _outcome, _proposals = ingested4
    assert [item["id"] for item in args["declared"]] == [DECLARED]
    [item] = args["slices"]
    assert {"AS-ORDINI-011", "AS-ORDINI-004"} <= set(item["server_rules"]) and "AS-BATCH-001" not in item["server_rules"]
    assert ORDINI in item["screens"] and "@of-legacy/fe/webapp/js/ordine.js" in item["sources"]


def test_the_quantity_rule_of_the_client_is_created_with_its_phase_and_screens(ingested4):
    _root, _args, outcome, proposals = ingested4
    created = _by_id(proposals)[QUANTITY]
    claim = created["claim"]
    assert created["action"] == "create" and (outcome.created, outcome.rules_seen) == (3, 4)
    assert claim["kind"] == "design-recovery" and claim["status"] == "inferred" and claim["rev"] == 1
    assert claim["behavior"] == {
        "given": "the form of a new order in the browser", "when": "the quantity of a row is above 9999",
        "then": "the form is not sent and the error of the row is shown", "phase": "frontend",
    }
    assert claim["scope"] == {"repos": ["of-legacy"], "modules": ["fe/webapp"], "screens": [ORDINI]}
    assert [(fact["source_file"], fact["locator"]) for fact in created["facts"]] == [
        ("@of-legacy/fe/webapp/js/ordine.js", "L6"), ("@of-legacy/fe/webapp/js/ordine.js", "L17"),
    ]
    assert claim["evidence"] == [fact["fact_id"] for fact in created["facts"]]


def test_the_server_rules_it_contradicts_get_the_same_group_in_a_revise(ingested4):
    root, _args, outcome, proposals = ingested4
    by_id = _by_id(proposals)
    last = project_last_rev(read_jsonl(root / CLAIMS)[0])
    assert by_id[QUANTITY]["claim"]["conflict_group"] == "cg#quantity-limit"
    assert by_id[VAT]["claim"]["conflict_group"] == "cg#vat-length"
    for server, client, group in (("AS-ORDINI-011", QUANTITY, "cg#quantity-limit"), ("AS-ORDINI-004", VAT, "cg#vat-length")):
        revise = by_id[server]
        assert revise["action"] == "revise" and revise["facts"] == []
        assert revise["claim"] == {**last[server], "rev": last[server]["rev"] + 1, "conflict_group": group}
        assert revise["summary"] == f"{server}: conflict group {group} with {client}"
    assert outcome.revised == 3  # the two server rules and the verdict


def test_a_member_that_the_slice_did_not_receive_is_dropped_and_the_rule_is_kept(ingested4):
    _root, _args, outcome, _proposals = ingested4
    assert ("WHEN the VAT number is filled in THE SYSTEM SHALL accept a length of 11 or 16 characters (conflicts_with AS-BATCH-001)",
            "not a rule of the server sent for this slice") in outcome.rejected


def test_a_client_rule_that_cites_the_server_is_rejected(ingested4):
    _root, _args, outcome, proposals = ingested4
    assert (
        "WHEN a row is empty THE SYSTEM SHALL skip it",
        "no valid citation (source not in the payload of the slice: "
        "@of-legacy/be/src/main/java/it/demo/of/ordini/OrderValidator.java)",
    ) in outcome.rejected
    assert not any(item["claim"].get("statement") == "WHEN a row is empty THE SYSTEM SHALL skip it" for item in proposals["proposals"])


def test_the_state_of_the_screen_is_a_claim_without_behavior(ingested4):
    _root, _args, _outcome, proposals = ingested4
    claim = _by_id(proposals)[STATE]["claim"]
    assert claim["statement"] == "Session expired answer: The page answers 401 when the user has no session."
    assert claim["scope"] == {"repos": ["of-legacy"], "modules": ["fe/webapp"], "screens": [ORDINI]}
    assert "behavior" not in claim and claim["kind"] == "design-recovery" and claim["status"] == "inferred"
    assert _by_id(proposals)[STATE]["facts"][0]["locator"] == "L31-L32"


def test_the_verdict_refutes_the_declared_claim_with_the_client_limit(ingested4):
    _root, _args, _outcome, proposals = ingested4
    revise = _by_id(proposals)[DECLARED]
    assert revise["action"] == "revise" and revise["claim"]["status"] == "refuted" and revise["claim"]["rev"] == 2
    assert revise["claim"]["refutation"] == "the client lets 9999 pieces through, not 999"
    assert revise["claim"]["refuted_by"] == [revise["facts"][0]["fact_id"]]
    assert revise["summary"] == f"{DECLARED}: refuted by the code of {SLICE}"


def test_proposals_are_in_the_order_creates_groups_verdicts(ingested4):
    _root, _args, _outcome, proposals = ingested4
    assert [(item["id"], item["action"]) for item in proposals["proposals"]] == [
        (QUANTITY, "create"), (VAT, "create"), (STATE, "create"), ("AS-ORDINI-004", "revise"), ("AS-ORDINI-011", "revise"),
        (DECLARED, "revise"),
    ]
    assert proposals["phase"] == "frontend" and proposals["extra"]["prompt_version"] == "1.0"


def test_the_proposals_apply_and_the_groups_are_in_the_ledger(ingested4, tmp_path):
    root = copy_project(ingested4[0], tmp_path / "copy")
    applied = apply_proposals(
        root, root / WORK / "proposals.json", accept=None, decided_by="tester", date="2026-12-31"
    )
    assert applied.rejected == [] and applied.applied == [
        QUANTITY, VAT, STATE, "AS-ORDINI-004", "AS-ORDINI-011", DECLARED,
    ]
    last = project_last_rev(read_jsonl(root / CLAIMS)[0])
    assert last[QUANTITY]["conflict_group"] == last["AS-ORDINI-011"]["conflict_group"] == "cg#quantity-limit"
    assert last[VAT]["conflict_group"] == last["AS-ORDINI-004"]["conflict_group"] == "cg#vat-length"
    assert last[QUANTITY]["behavior"]["phase"] == "frontend" and last["AS-ORDINI-003"].get("conflict_group") is None
    assert last[DECLARED]["status"] == "refuted" and "behavior" not in last[STATE]


def test_the_server_rules_of_the_demo_keep_their_text_when_they_join_a_group(ingested4):
    root, _args, _outcome, proposals = ingested4
    last = project_last_rev(read_jsonl(root / CLAIMS)[0])
    claim = _by_id(proposals)["AS-ORDINI-011"]["claim"]
    assert {key: value for key, value in claim.items() if key not in ("rev", "conflict_group")} == {
        key: value for key, value in last["AS-ORDINI-011"].items() if key not in ("rev", "conflict_group")
    }


def test_a_quote_on_a_line_the_filter_shaped_in_an_html_page_is_found(extracted4, tmp_path, monkeypatch):
    """The inventory calls the page `html` and the payload redacted it as `jsp` (a table of data in its `<script>` is
    `‹VALUES›` there, not in `html`): the model quotes that line, and `ingest` has to read the page the same way."""
    root = copy_project(extracted4, tmp_path)
    page = (
        "<html><body>\n<script>\n"
        'var STORICO = [["Mario", "Rossi"], ["Anna", "Bianchi"], ["Luca", "Verdi"]];\n'
        "</script>\n</body></html>\n"
    )
    commit_to_code(root, {"fe/webapp/storico.html": page.encode("utf-8")})
    append_lines(root / "as-is/inventory.jsonl", [inventory_row("fe/webapp/storico.html", "html")])
    extract(root)
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    storico = "@of-legacy/fe/webapp/storico.html"
    assert "var STORICO = ‹VALUES›;" in Path(run.args["slices"][0]["payload_path"]).read_text("utf-8")
    assert storico in run.args["slices"][0]["sources"] and storico in run.args["slices"][0]["screens"]
    rule = {
        "slice": SLICE, "screens": [storico], "statement": "WHEN the history page is shown THE SYSTEM SHALL list the rows",
        "given": "the history page", "when": "it is shown", "then": "the rows are listed", "confidence": 0.8,
        "citations": [{"source_file": storico, "locator": "L3", "quote": "var STORICO = ‹VALUES›;"}],
    }
    result = root / WORK / "result.json"
    result.write_text(json.dumps({"rules": [rule]}), "utf-8")
    outcome = bf.ingest(root, result, now=lambda: AT)
    assert (outcome.created, outcome.rejected) == (1, [])
    fact = json.loads((root / WORK / "proposals.json").read_text("utf-8"))["proposals"][0]["facts"][0]
    assert (fact["source_file"], fact["locator"]) == (storico, "L3")
    monkeypatch.setattr(bi, "PAYLOAD_LANGUAGE", {})  # read as `html`, the line is not shaped: the quote is not in it
    again = bf.ingest(root, result, now=lambda: AT)
    assert again.created == 0 and again.rejected[0][1].startswith("no valid citation (quote not found in the redacted lines L3")
