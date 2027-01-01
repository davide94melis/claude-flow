"""Task 12 (plan 04b) - the states of the screens in ``screens.json``, the render after ``apply`` and the two commands.

The states are claims of the ledger (DP04b-12). One function writes them into ``screens.json`` (``fe_outputs.with_states``):
``frontend-extract`` calls it through ``screens_document`` and the renderer of ``apply`` calls it on the file that is already
there, so the two give the same bytes. The commands are exercised on the demo by ``tests/context/test_ctx_frontend_flow.py``;
here the handlers run in process with the half with the model replaced, for the exits that a demo cannot provoke.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sdlc_asis import bridge, bridge_frontend, cli_frontend, fe_outputs
from sdlc_asis.__main__ import main
from sdlc_asis.bridge_common import IngestResult
from sdlc_asis.egress import EgressBlocked, EgressRefused
from sdlc_asis.fe_graph import build_layer, read_frontend_file
from sdlc_asis.fe_outputs import SCREENS_PATH, json_bytes, screens_document, state_claims, state_of, with_states
from sdlc_asis.scan import ScanEnvironmentError, ScanRefused
from sdlc_asis.writer import card_hash

ORDERS = "@r/fe/orders.jsp"
MENU = "@r/fe/menu.jsp"
MANIFEST = "as-is/manifest.json"
CLAIMS = "as-is/claims.jsonl"


def _state(claim_id: str, text: str, screen: str = ORDERS, **more) -> dict:
    claim = {
        "id": claim_id, "rev": 1, "statement": text, "kind": "design-recovery", "status": "inferred", "evidence": [],
        "scope": {"repos": ["r"], "modules": ["fe"], "screens": [screen]},
    }
    claim.update(more)
    return claim


def _by_id(*claims: dict) -> dict[str, dict]:
    return {claim["id"]: claim for claim in claims}


# -- state_of -------------------------------------------------------------------------------------------------------


def test_state_of_gives_the_screen_and_the_name_without_case_and_extra_blanks():
    assert state_of(_state("S-1", "Order list shown: The list is shown.")) == (ORDERS, "order list shown")
    assert state_of(_state("S-1", "  Order   LIST shown : x")) == (ORDERS, "order list shown")
    assert fe_outputs.name_key(" Order   LIST ") == "order list"


@pytest.mark.parametrize(
    "change",
    [
        {"status": "refuted"},
        {"kind": "declared"},
        {"behavior": {"given": "a", "when": "b", "then": "c"}},
        {"scope": {"repos": ["r"], "screens": [ORDERS, MENU]}},
        {"scope": {"repos": ["r"]}},
        {"scope": {"screens": ORDERS}},
        {"scope": ["not", "a", "scope"]},
        {"statement": "No colon here"},
        {"statement": None},
    ],
)
def test_a_claim_that_is_not_the_name_of_one_state_is_not_a_state(change):
    assert state_of(_state("S-1", "Order list shown: The list is shown.", **change)) is None


# -- with_states ----------------------------------------------------------------------------------------------------


def _document(*ids: str) -> dict:
    return {"screens": [{"id": screen, "title": None, "states": [{"stale": True}]} for screen in ids]}


def test_states_are_listed_under_their_screen_in_the_order_of_the_claim_ids():
    claims = _by_id(
        _state("S-3", "Third state: c."), _state("S-1", "First state: a."), _state("S-2", "Menu shown: m.", screen=MENU),
    )
    document = with_states(_document("SC:" + MENU, "SC:" + ORDERS, "SC:@r/fe/none.jsp"), claims)
    menu, orders, none = document["screens"]
    assert orders["states"] == [
        {"claim": "S-1", "name": "First state", "description": "a."},
        {"claim": "S-3", "name": "Third state", "description": "c."},
    ]
    assert menu["states"] == [{"claim": "S-2", "name": "Menu shown", "description": "m."}]
    assert none["states"] == []  # the old value is replaced, not kept


def test_only_the_states_that_are_not_refuted_and_belong_to_a_screen_of_the_document_are_listed():
    claims = _by_id(
        _state("S-1", "Kept state: a."), _state("S-2", "Refuted state: b.", status="refuted"),
        _state("S-3", "Gone screen: c.", screen="@r/fe/gone.jsp"), _state("S-4", "Rule: d.", behavior={"given": "g"}),
    )
    (orders,) = with_states(_document("SC:" + ORDERS), claims)["screens"]
    assert [state["claim"] for state in orders["states"]] == ["S-1"]
    assert [claim["id"] for claim in state_claims(claims)] == ["S-1", "S-3"]


def test_the_name_and_the_description_are_stored_with_single_blanks_and_the_description_keeps_its_colons():
    claims = _by_id(_state("S-1", "Order   list  shown:  The list:  rows,   one per line. "))
    (orders,) = with_states(_document("SC:" + ORDERS), claims)["screens"]
    assert orders["states"] == [{"claim": "S-1", "name": "Order list shown", "description": "The list: rows, one per line."}]


def test_without_claims_every_screen_has_no_states_and_a_second_pass_changes_nothing():
    claims = _by_id(_state("S-1", "Kept state: a."))
    once = with_states(_document("SC:" + ORDERS, "SC:" + MENU), claims)
    twice = with_states(json.loads(json.dumps(once)), claims)
    assert once == twice
    assert [screen["states"] for screen in with_states(_document("SC:" + ORDERS), {})["screens"]] == [[]]


# -- screens_document (frontend-extract) ----------------------------------------------------------------------------


def _files():
    return [
        read_frontend_file("r", "fe/orders.jsp", "jsp", "<html><title>Orders</title></html>\n"),
        read_frontend_file("r", "fe/menu.jsp", "jsp", "<b>menu</b>\n"),
    ]


def test_screens_document_takes_the_states_from_the_claims_it_is_given():
    files = _files()
    result = build_layer(files, [])
    document = screens_document(files, result, _by_id(_state("S-2", "Second: b."), _state("S-1", "First: a.")))
    by_id = {screen["id"]: screen for screen in document["screens"]}
    assert [state["name"] for state in by_id["SC:" + ORDERS]["states"]] == ["First", "Second"]
    assert by_id["SC:" + MENU]["states"] == []
    assert screens_document(files, result) == screens_document(files, result, {})  # the old call: no states


# -- the render after apply -----------------------------------------------------------------------------------------


def _project(root: Path, claims: list[dict], document: dict | None = None) -> Path:
    (root / "as-is/fe").mkdir(parents=True)
    files = _files()
    document = document if document is not None else screens_document(files, build_layer(files, []))
    (root / SCREENS_PATH).write_bytes(json_bytes(document))
    (root / CLAIMS).write_bytes("".join(json.dumps(claim) + "\n" for claim in claims).encode("utf-8"))
    return root


def test_the_renderer_is_registered_for_the_phase_frontend():
    assert set(cli_frontend.RENDERERS) == {"frontend"}


def test_the_render_gives_the_bytes_that_frontend_extract_gives_with_the_same_ledger(tmp_path):
    claims = [_state("S-1", "Order list shown: The list is shown."), _state("S-2", "Menu shown: m.", screen=MENU)]
    root = _project(tmp_path, claims)
    assert cli_frontend.RENDERERS["frontend"](root) == [SCREENS_PATH]
    files = _files()
    expected = json_bytes(screens_document(files, build_layer(files, []), _by_id(*claims)))
    assert (root / SCREENS_PATH).read_bytes() == expected
    assert (root / SCREENS_PATH).read_bytes().count(b"\r") == 0


def test_the_render_records_the_prompt_and_the_hash_of_the_state_claims(tmp_path):
    states = [_state("S-1", "Order list shown: The list is shown."), _state("S-2", "Menu shown: m.", screen=MENU)]
    rule = _state("R-1", "A rule: x.", behavior={"given": "g", "when": "w", "then": "t"})
    root = _project(tmp_path, [*states, rule])
    cli_frontend.RENDERERS["frontend"](root)
    manifest = json.loads((root / MANIFEST).read_bytes().decode("utf-8"))
    assert manifest["prompt_versions"] == {"frontend-rules": bridge_frontend.PROMPT_VERSION}
    assert manifest["card_hashes"] == {SCREENS_PATH: card_hash(states, bridge_frontend.PROMPT_VERSION)}


def test_without_a_state_claim_the_render_leaves_the_manifest_alone(tmp_path):
    root = _project(tmp_path, [_state("S-1", "Gone: a.", status="refuted"), _state("R-1", "r: x", behavior={"given": "g"})])
    before = (root / SCREENS_PATH).read_bytes()
    assert cli_frontend.RENDERERS["frontend"](root) == [SCREENS_PATH]
    assert (root / SCREENS_PATH).read_bytes() == before and not (root / MANIFEST).exists()


def _manifest(root: Path) -> dict:
    return json.loads((root / MANIFEST).read_bytes().decode("utf-8"))


def test_a_rule_of_the_client_alone_records_the_prompt_and_leaves_the_card_hash_to_the_states(tmp_path):
    rule = _state("R-1", "A rule: x.", behavior={"given": "g", "when": "w", "then": "t", "phase": "frontend"})
    root = _project(tmp_path, [rule])
    cli_frontend.RENDERERS["frontend"](root)
    manifest = _manifest(root)
    assert manifest["prompt_versions"] == {"frontend-rules": bridge_frontend.PROMPT_VERSION}
    assert SCREENS_PATH not in manifest.get("card_hashes", {})


def test_a_refuted_rule_of_the_client_still_records_the_prompt_that_made_it(tmp_path):
    rule = _state("R-1", "A rule: x.", status="refuted", behavior={"given": "g", "phase": "frontend"})
    root = _project(tmp_path, [rule])
    cli_frontend.RENDERERS["frontend"](root)
    assert _manifest(root)["prompt_versions"] == {"frontend-rules": bridge_frontend.PROMPT_VERSION}


def test_a_rule_of_the_server_or_of_no_phase_does_not_record_the_prompt(tmp_path):
    rules = [
        _state("R-1", "r: x", behavior={"given": "g", "phase": "backend"}),
        _state("R-2", "r: y", behavior={"given": "g"}),
        _state("R-3", "r: z", behavior={"given": "g", "phase": 5}),
    ]
    root = _project(tmp_path, rules)
    cli_frontend.RENDERERS["frontend"](root)
    assert not (root / MANIFEST).exists()


def test_a_screens_file_that_cannot_be_written_is_refused_with_its_name(tmp_path, monkeypatch):
    root = _project(tmp_path, [_state("S-1", "Order list shown: a.")])
    real = Path.write_bytes

    def deny(self, data):
        if self.name == "screens.json":
            raise PermissionError("access denied")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", deny)
    with pytest.raises(ScanRefused, match="screens.json.*cannot be written.*access denied"):
        cli_frontend.RENDERERS["frontend"](root)


def test_a_refuted_state_leaves_the_screens_on_the_next_render(tmp_path):
    root = _project(tmp_path, [_state("S-1", "Order list shown: a.")])
    cli_frontend.RENDERERS["frontend"](root)
    assert [screen["states"] for screen in json.loads((root / SCREENS_PATH).read_text("utf-8"))["screens"]][1] != []
    revised = {**_state("S-1", "Order list shown: a."), "rev": 2, "status": "refuted"}
    with (root / CLAIMS).open("ab") as handle:
        handle.write((json.dumps(revised) + "\n").encode("utf-8"))
    cli_frontend.RENDERERS["frontend"](root)
    assert all(screen["states"] == [] for screen in json.loads((root / SCREENS_PATH).read_text("utf-8"))["screens"])


def test_a_second_render_gives_the_same_bytes(tmp_path):
    root = _project(tmp_path, [_state("S-1", "Order list shown: The list is shown.")])
    cli_frontend.RENDERERS["frontend"](root)
    first, manifest = (root / SCREENS_PATH).read_bytes(), (root / MANIFEST).read_bytes()
    cli_frontend.RENDERERS["frontend"](root)
    assert (root / SCREENS_PATH).read_bytes() == first and (root / MANIFEST).read_bytes() == manifest


def test_the_render_does_not_render_the_rules_of_the_server(tmp_path, monkeypatch):
    def refuse(_root):
        raise AssertionError("the render of the frontend must not call bridge.render_rules")

    monkeypatch.setattr(bridge, "render_rules", refuse)
    root = _project(tmp_path, [_state("S-1", "Order list shown: a.")])
    cli_frontend.RENDERERS["frontend"](root)
    assert not (root / bridge.RULES_PATH).exists()


def test_the_render_refuses_a_missing_or_damaged_screens_file_and_names_frontend_extract(tmp_path):
    root = _project(tmp_path / "a", [_state("S-1", "Order list shown: a.")])
    (root / SCREENS_PATH).unlink()
    with pytest.raises(ScanRefused, match="frontend-extract"):
        cli_frontend.RENDERERS["frontend"](root)
    damaged_texts = (b"not json", b"[]", b'{"screens": 3}', b'{"screens": [1]}', b'{"screens": [{"id": 3}]}', b"\xff\xfe")
    for number, text in enumerate(damaged_texts):
        damaged = _project(tmp_path / f"damaged{number}", [])
        (damaged / SCREENS_PATH).write_bytes(text)
        with pytest.raises(ScanRefused, match=SCREENS_PATH):
            cli_frontend.RENDERERS["frontend"](damaged)


def test_the_render_refuses_a_ledger_it_cannot_read_and_writes_nothing(tmp_path):
    root = _project(tmp_path, [])
    (root / CLAIMS).unlink()
    (root / CLAIMS).mkdir()  # a folder where the ledger should be
    before = (root / SCREENS_PATH).read_bytes()
    with pytest.raises(ScanRefused):
        cli_frontend.RENDERERS["frontend"](root)
    assert (root / SCREENS_PATH).read_bytes() == before


# -- the exits of the two commands ----------------------------------------------------------------------------------


def _run(capsys, *argv: str) -> tuple[int, str, str]:
    status = main(list(argv))
    captured = capsys.readouterr()
    return status, captured.out, captured.err


@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (ScanRefused("a setting is invalid"), 1, "error: a setting is invalid\n"),
        (EgressBlocked({"EMAIL": 2}), 1, "error: "),
        (EgressRefused("@r/a.png", "binary"), 1, "error: refused: @r/a.png"),
        (ScanEnvironmentError("frontend-extract was not run"), 2, "error: frontend-extract was not run\n"),
    ],
)
def test_prepare_maps_every_refusal_to_its_exit_and_says_why_on_stderr(tmp_path, monkeypatch, capsys, error, status, message):
    def prepare(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(bridge_frontend, "prepare", prepare)
    code, out, err = _run(capsys, "frontend-prepare", str(tmp_path))
    assert code == status and out == "" and err.startswith(message) and "Traceback" not in err


@pytest.mark.parametrize(
    ("error", "status"), [(ScanRefused("a setting is invalid"), 1), (ScanEnvironmentError("no args.json"), 2)]
)
def test_ingest_maps_every_refusal_to_its_exit_and_says_why_on_stderr(tmp_path, monkeypatch, capsys, error, status):
    def ingest(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(bridge_frontend, "ingest", ingest)
    code, out, err = _run(capsys, "frontend-ingest", str(tmp_path), "--result", str(tmp_path / "r.json"))
    assert code == status and out == "" and err == f"error: {error}\n"


def test_both_commands_say_when_the_project_root_is_not_a_directory(tmp_path, capsys):
    for argv in (("frontend-prepare", str(tmp_path / "no")), ("frontend-ingest", str(tmp_path / "no"), "--result", "x")):
        code, out, err = _run(capsys, *argv)
        assert (code, out) == (2, "") and err == f"error: project root is not a directory: {argv[1]}\n"


def test_prepare_hands_the_slices_and_the_paths_to_the_bridge(tmp_path, monkeypatch, capsys):
    seen = {}

    def prepare(root, **kwargs):
        seen.update(root=root, **kwargs)
        path = Path(root) / "as-is/.work/frontend/args.json"
        return bridge_frontend.PrepareRun(path, {"slices": [], "skipped": [{"slice": "r:x", "reason": "no files"}], "estimates": {}})

    monkeypatch.setattr(bridge_frontend, "prepare", prepare)
    code, out, _err = _run(
        capsys, "frontend-prepare", str(tmp_path), "--slices", "r:a, r:b", "--sdlc-local", str(tmp_path / "l.json"),
        "--checkouts-dir", str(tmp_path / "co"),
    )
    assert code == 0 and seen == {
        "root": tmp_path, "slices": ["r:a", "r:b"], "sdlc_local": tmp_path / "l.json", "checkouts_dir": tmp_path / "co",
    }
    assert out.splitlines()[0] == "wrote as-is/.work/frontend/args.json"
    assert out.splitlines()[-1] == "skipped r:x: no files"


@pytest.mark.parametrize(
    ("created", "revised", "rules_seen", "status"),
    [(0, 0, 3, 1), (0, 0, 0, 0), (2, 0, 3, 0), (0, 1, 2, 0)],
)
def test_ingest_exits_1_only_when_the_result_had_rules_or_states_and_no_proposal_was_born(
    tmp_path, monkeypatch, capsys, created, revised, rules_seen, status
):
    path = tmp_path / "as-is/.work/frontend/proposals.json"
    outcome = IngestResult(path, created, revised, [("a rule\nof the model", "no valid\ncitation")], rules_seen)
    monkeypatch.setattr(bridge_frontend, "ingest", lambda *_args, **_kwargs: outcome)
    code, out, _err = _run(capsys, "frontend-ingest", str(tmp_path), "--result", "x.json")
    assert code == status
    assert out.splitlines() == [
        "wrote as-is/.work/frontend/proposals.json", f"created {created}, revised {revised}, rejected 1",
        "rejected: a rule of the model -- no valid citation",
    ]
