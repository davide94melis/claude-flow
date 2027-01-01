"""`frontend-prepare` on the demo (Task 10 of plan 04b), in process.

`extracted4` is the copy of `post_phase3_project` after `frontend-extract`: read-only. The slice of the frontend of the
demo, `of-legacy:fe/webapp`, is not among the four slices that `post_phase3_project` bought, so the tests pass it with
`slices=` (what `--slices` does on the command line, where it wins over the selection). A test that writes, or that
asserts the absence of a file, works on a fresh copy.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

import pytest

from ctx_helpers import DATASET
from phase4_helpers import as_is_snapshot, copy_project, extracted_copy, screens, validation
from sdlc_asis import bridge, egress
from sdlc_asis import bridge_frontend as bf
from sdlc_asis.egress import EGRESS_LOG
from sdlc_asis.render_slices import _fixed
from sdlc_asis.scan import ScanEnvironmentError

AT = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)
SLICE = "of-legacy:fe/webapp"
WORK = "as-is/.work/frontend"
FILES = [  # the five pages and the two scripts of the slice, by path
    "@of-legacy/fe/webapp/clienti-admin.jsp", "@of-legacy/fe/webapp/fatture.jsp", "@of-legacy/fe/webapp/js/comune.js",
    "@of-legacy/fe/webapp/js/ordine.js", "@of-legacy/fe/webapp/menu.jsp", "@of-legacy/fe/webapp/ordine-dettaglio.jsp",
    "@of-legacy/fe/webapp/ordini.jsp",
]
PAGES = [name for name in FILES if name.endswith(".jsp")]
VALIDATION_SOURCE = f"as-is/fe/validation-rules.json#{SLICE}"
RULES_SOURCE = "as-is/claims.jsonl#server-rules"
# the 33 rules of it.demo.of.ordini and the 47 of it.demo.of.fatturazione: the Java modules that the pages import
SERVER_RULES = 80
CONTEXT_PER_AGENT = 100_000


@pytest.fixture(scope="module")
def extracted4(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("extracted4"))


@pytest.fixture(scope="module")
def prepared(extracted4, tmp_path_factory):
    """(root, run, egress-log lines added, as-is before): one prepare of the demo slice on a copy of `extracted4`."""
    root = copy_project(extracted4, tmp_path_factory.mktemp("prepared"))
    before = (root / EGRESS_LOG).read_text("utf-8").splitlines()
    snapshot = as_is_snapshot(root)
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    after = (root / EGRESS_LOG).read_text("utf-8").splitlines()
    return root, run, [json.loads(line) for line in after[len(before):]], snapshot


def _payload_text(run: bf.PrepareRun) -> str:
    return Path(run.args["slices"][0]["payload_path"]).read_bytes().decode("utf-8")


def _headers(text: str) -> list[str]:
    return [line[4:-4] for line in text.splitlines() if line.startswith("=== ") and line.endswith(" ===")]


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=repo, capture_output=True, check=True,
    )
    return done.stdout.decode("utf-8").strip()


def _append_to_code(root: Path, rel: str, data: bytes) -> None:
    """Commit `data` at the end of `rel` in the copy of the code repo; move the pins of the copy to the new commit."""
    repo = root.parent / "of-legacy"
    target = repo / rel
    old_pin = _git(repo, "rev-parse", "HEAD")
    target.write_bytes(target.read_bytes() + data)
    _git(repo, "add", "--", rel)
    _git(repo, "commit", "-q", "-m", "append", "--", rel)
    new_pin = _git(repo, "rev-parse", "HEAD")
    assert new_pin != old_pin
    for name in ("as-is/discovery/landscape.yaml", "as-is/manifest.json"):
        path = root / name
        path.write_bytes(path.read_bytes().replace(old_pin.encode(), new_pin.encode()))


def _append_lines(path: Path, lines: list[str]) -> None:
    """Add lines to a ledger or a layer file of a copy (LF, a missing last line break added)."""
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        data += b"\n"
    path.write_bytes(data + "".join(line + "\n" for line in lines).encode("utf-8"))


def _declared(
    claim_id: str, statement: str, scope: dict, *, topic: str = "architecture", status: str = "declared"
) -> str:
    claim = {
        "id": claim_id, "rev": 1, "statement": statement, "kind": "declared", "status": status,
        "evidence": ["f#85db56d4"], "scope": scope, "topic": topic,
        "declared_by": {
            "kind": "person", "role": "solution-architect", "name": "Paolo Neri", "date": "2026-11-20",
            "session": "2026-11-20-architetto-neri",
        },
    }
    return json.dumps(claim, ensure_ascii=False)


# -- the bridge and the run --------------------------------------------------------------------------------------


def test_the_bridge_of_the_phase_has_its_nine_fields():
    assert (
        bf.FRONTEND.phase, bf.FRONTEND.prompt_name, bf.FRONTEND.prompt_version, bf.FRONTEND.rules_path,
        bf.FRONTEND.extractor, bf.FRONTEND.extractor_version, bf.FRONTEND.method,
    ) == (
        "frontend", "frontend-rules", "1.0", "as-is/fe/validation-rules.json",
        "regex+llm", "1.0", "static-read",
    )
    assert bf.FRONTEND.work_dir == WORK  # stored without the trailing slash of the contract (`as-is/.work/frontend/`)
    assert bf.FRONTEND.args_path == f"{WORK}/args.json" and bf.FRONTEND.proposals_path == f"{WORK}/proposals.json"
    assert bf.FRONTEND.area_of is bridge._area and bf.FRONTEND.area_of("webapp") == "WEBAPP"


def test_prepare_returns_the_path_and_the_document_of_args(prepared):
    root, run, _added, _before = prepared
    assert run.path == root / WORK / "args.json"
    assert json.loads(run.path.read_bytes().decode("utf-8")) == run.args
    assert run.path.read_bytes().endswith(b"\n") and b"\r" not in run.path.read_bytes()


def test_args_of_the_demo_slice(prepared):
    root, run, _added, _before = prepared
    args = run.args
    assert set(args) == {"prompt_version", "language", "model", "slices", "declared", "skipped", "estimates"}
    assert args["prompt_version"] == bf.PROMPT_VERSION == "1.0" and args["language"] and args["model"] is None
    assert args["declared"] == [] and args["skipped"] == []
    (entry,) = args["slices"]
    assert set(entry) == {"slice", "payload_path", "payload_sha256", "sources", "screens", "server_rules"}
    assert entry["slice"] == SLICE
    payload = Path(entry["payload_path"])
    assert payload.is_absolute() and payload.is_file()
    assert payload.name == bridge.payload_file_name(SLICE)
    assert payload.parent == (root / WORK).resolve()
    assert hashlib.sha256(payload.read_bytes()).hexdigest() == entry["payload_sha256"]
    assert b"\r" not in payload.read_bytes()


def test_the_payload_holds_the_seven_files_and_sources_names_only_those(prepared):
    _root, run, _added, _before = prepared
    (entry,) = run.args["slices"]
    assert entry["sources"] == FILES
    text = _payload_text(run)
    # two blocks of context, not citable, then the code of the slice in the order of `sources`
    assert _headers(text) == [VALIDATION_SOURCE, RULES_SOURCE, *FILES]
    assert not any(name.endswith(".java") or name.startswith("as-is/") for name in entry["sources"])
    assert "class OrderService" not in text  # the Java of the modules is not in the payload, only its rules


def test_the_screens_of_the_slice_are_its_five_pages_without_the_prefix(prepared):
    _root, run, _added, _before = prepared
    (entry,) = run.args["slices"]
    assert entry["screens"] == PAGES


def test_the_payload_carries_the_validation_entries_of_the_pages(prepared):
    root, run, _added, _before = prepared
    text = _payload_text(run)
    block = text[text.index(f"=== {VALIDATION_SOURCE} ==="):text.index(f"=== {RULES_SOURCE} ===")]
    entries = validation(root)["forms"]
    assert entries and all(entry["screen"] in block for entry in entries)
    needles = ("controllaOrdine", "MAX_QTA_RIGA", "9999", "controllaCliente", "LUNGHEZZA_PIVA", "LUNGHEZZA_PIVA_ESTESA")
    for needle in needles:
        assert needle in block, needle


def test_the_payload_carries_the_server_rules_of_the_modules_the_pages_import(prepared):
    root, run, _added, _before = prepared
    (entry,) = run.args["slices"]
    ids = entry["server_rules"]
    assert len(ids) == SERVER_RULES and ids == sorted(ids) and len(set(ids)) == SERVER_RULES
    assert {"AS-ORDINI-003", "AS-ORDINI-004", "AS-ORDINI-010", "AS-ORDINI-011"} <= set(ids)
    areas = {rule_id.rsplit("-", 1)[0] for rule_id in ids}
    assert areas == {"AS-ORDINI", "AS-FATTURAZIONE"}  # not the batch, not the export
    text = _payload_text(run)
    block = text[text.index(f"=== {RULES_SOURCE} ==="):text.index(f"=== {FILES[0]} ===")]
    lines = (root / "as-is/claims.jsonl").read_bytes().decode("utf-8").split("\n")
    ledger = {row["id"]: row for row in (json.loads(line) for line in lines if line.strip())}  # the last revision wins
    assert len(re.findall(r"^\d+\| AS-[A-Z]+-\d+: ", block, re.MULTILINE)) == SERVER_RULES
    for rule_id in ("AS-ORDINI-004", "AS-ORDINI-011"):
        statement = " ".join(ledger[rule_id]["statement"].split())
        assert f"| {rule_id}: {statement}" in block
        behavior = ledger[rule_id]["behavior"]
        for key in ("given", "when", "then"):
            assert f"|   {key}: {' '.join(behavior[key].split())}" in block


def test_prepare_logs_the_payload_without_content_and_adds_nothing_else(prepared):
    root, run, added, before = prepared
    (line,) = added  # no declared claim touches the demo slice: no second line
    assert (line["prompt"], line["prompt_version"], line["blocked"], line["at"]) == (
        "frontend-rules", "1.0", False, "2026-12-30T09:00:00Z",
    )
    assert line["sources"] == [VALIDATION_SOURCE, RULES_SOURCE, *FILES]
    assert line["redactions"] == {}
    assert line["payload_sha256"] == run.args["slices"][0]["payload_sha256"]
    # the ledger, the graph and the files of the phase are as they were: only the work folder and the egress log changed
    after = as_is_snapshot(root)
    changed = {name for name in set(after) | set(before) if after.get(name) != before.get(name)}
    assert changed == {EGRESS_LOG, f"{WORK}/args.json", f"{WORK}/{bridge.payload_file_name(SLICE)}"}


def test_prepare_twice_gives_the_same_bytes(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    first = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    kept = {path.name: path.read_bytes() for path in (root / WORK).iterdir()}
    second = bf.prepare(root, slices=[SLICE], now=lambda: AT.replace(hour=18))
    assert first.args == second.args
    assert {path.name: path.read_bytes() for path in (root / WORK).iterdir()} == kept  # no date in what it writes
    assert sorted(kept) == ["args.json", bridge.payload_file_name(SLICE)]


# -- which slices are sent ---------------------------------------------------------------------------------------


def test_a_slice_without_pages_or_scripts_is_skipped_with_the_reason(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    run = bf.prepare(root, slices=["of-legacy:it.demo.of.ordini", SLICE, "of-legacy:no.such.module"], now=lambda: AT)
    assert [entry["slice"] for entry in run.args["slices"]] == [SLICE]
    assert run.args["skipped"] == [
        {"slice": "of-legacy:it.demo.of.ordini", "reason": bf.REASON_NO_FILES},
        {"slice": "of-legacy:no.such.module", "reason": bf.REASON_NO_FILES},
    ]
    assert bf.REASON_NO_FILES == "no page or script in the slice: nothing for the model to read"
    assert set(run.args["estimates"]) == {SLICE}


def test_a_slice_of_a_repo_that_is_not_granted_and_pinned_is_skipped(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    row = {
        "repo": "ghost", "path": "x/a.jsp", "module": "x", "language": "jsp", "role": "code", "content": "text",
        "blob_sha": "0" * 40, "loc": 1, "complexity": 0, "churn_90d": 0,
    }
    _append_lines(root / "as-is/inventory.jsonl", [json.dumps(row)])
    run = bf.prepare(root, slices=["ghost:x"], now=lambda: AT)
    assert run.args["slices"] == []
    reason = "repo ghost is not granted and pinned in the landscape"
    assert run.args["skipped"] == [{"slice": "ghost:x", "reason": reason}]


def test_without_slices_the_selection_decides_and_its_java_slices_send_nothing(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    before_log = (root / EGRESS_LOG).read_bytes()
    run = bf.prepare(root, now=lambda: AT)
    selected = json.loads((root / "as-is/slice-selection.json").read_bytes().decode("utf-8"))["slices"]
    assert selected and run.args["slices"] == [] and run.args["estimates"] == {}
    assert [item["slice"] for item in run.args["skipped"]] == selected
    assert {item["reason"] for item in run.args["skipped"]} == {bf.REASON_NO_FILES}
    assert run.path.is_file() and not list((root / WORK).glob("*.payload.md"))
    assert (root / EGRESS_LOG).read_bytes() == before_log  # nothing was built, so nothing was logged


def test_prepare_needs_frontend_extract(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path)
    with pytest.raises(ScanEnvironmentError, match="frontend-extract"):
        bf.prepare(root, slices=[SLICE], now=lambda: AT)
    assert not (root / WORK).exists()


# -- the guard of the egress -------------------------------------------------------------------------------------


def test_a_blocked_payload_writes_nothing(extracted4, tmp_path, monkeypatch):
    root = copy_project(extracted4, tmp_path)

    def blocked(*_args, **_kwargs):
        raise egress.EgressBlocked({"EMAIL": 1})

    monkeypatch.setattr(bf, "build_payload", blocked)
    with pytest.raises(egress.EgressBlocked):
        bf.prepare(root, slices=[SLICE], now=lambda: AT)
    assert not (root / WORK).exists()


def test_a_blocked_declared_statement_writes_no_payload_either(extracted4, tmp_path, monkeypatch):
    root = copy_project(extracted4, tmp_path)
    claim = _declared("AS-ARCH-901", "Ordini solo da ordini.jsp.", {"screens": ["ordini.jsp"]})
    _append_lines(root / "as-is/claims.jsonl", [claim])
    real = bf.build_payload

    def block_the_statements(sources, **kwargs):
        if kwargs["prompt"] == bf.DECLARED_PROMPT:
            raise egress.EgressBlocked({"EMAIL": 1})
        return real(sources, **kwargs)

    monkeypatch.setattr(bf, "build_payload", block_the_statements)
    with pytest.raises(egress.EgressBlocked):
        bf.prepare(root, slices=[SLICE], now=lambda: AT)
    assert not (root / WORK).exists()  # the payload of the slice was built, and still nothing is on disk


def test_a_data_table_in_a_script_is_redacted_by_the_embedded_data_limit(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    table = '\nvar ANAGRAFICA = [["Mario", "Rossi"], ["Anna", "Bianchi"], ["Luca", "Verdi"]];\n'
    _append_to_code(root, "fe/webapp/js/ordine.js", table.encode("utf-8"))
    before = (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    text = _payload_text(run)
    assert "var ANAGRAFICA = ‹VALUES›;" in text
    for name in ("Mario", "Rossi", "Bianchi", "Verdi"):
        assert name not in text and name not in run.path.read_bytes().decode("utf-8")
    added = [json.loads(line) for line in (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()[len(before):]]
    assert [line["redactions"] for line in added if line["prompt"] == bf.PROMPT_NAME] == [{"VALUES": 1}]


def test_a_personal_datum_in_a_page_never_reaches_the_payload(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    _append_to_code(root, "fe/webapp/menu.jsp", b"\n<%-- contact: mario.rossi@example.com --%>\n")
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    text = _payload_text(run)
    assert "menu.jsp" in text and "mario.rossi@example.com" not in text
    assert "mario.rossi@example.com" not in run.path.read_bytes().decode("utf-8")
    assert "‹EMAIL#1›" in text


# -- the declared claims -----------------------------------------------------------------------------------------


def test_a_declared_claim_of_the_screens_reaches_the_model_and_the_others_do_not(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    _append_lines(root / "as-is/claims.jsonl", [
        _declared("AS-ARCH-901", "Gli ordini si inseriscono solo da ordini.jsp.", {"screens": ["ordini.jsp"]}),
        _declared("AS-RISK-901", "Il menu e' la sola porta.", {"screens": ["FE/WEBAPP/MENU.JSP"]},
                  topic="risk", status="confirmed"),
        _declared("AS-HIST-901", "Le fatture si leggono da qui.", {"screens": ["@of-legacy/fe/webapp/fatture.jsp"]},
                  topic="history", status="refuted"),
        _declared("AS-ARCH-902", "Scope con interfaccia.", {"screens": ["ordini.jsp"], "interfaces": ["IF:x"]}),
        _declared("AS-ARCH-903", "Scope con job.", {"screens": ["ordini.jsp"], "jobs": ["JOB:x"]}),
        _declared("AS-ARCH-904", "Criticita'.", {"screens": ["ordini.jsp"]}, topic="criticality"),
        _declared("AS-ARCH-905", "Un gap.", {"screens": ["ordini.jsp"]}, status="gap"),
        _declared("AS-ARCH-906", "Un'altra schermata.", {"screens": ["altra.jsp"]}),
        _declared("AS-ARCH-907", "Solo il modulo.", {"modules": ["fe/webapp"]}),
    ])
    before = (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    assert [(item["id"], item["slices"]) for item in run.args["declared"]] == [
        ("AS-ARCH-901", [SLICE]), ("AS-HIST-901", [SLICE]), ("AS-RISK-901", [SLICE]),
    ]
    assert run.args["declared"][0]["statement"] == "Gli ordini si inseriscono solo da ordini.jsp."
    added = [json.loads(line) for line in (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()[len(before):]]
    assert [line["prompt"] for line in added] == [bf.PROMPT_NAME, bf.DECLARED_PROMPT]
    assert added[1]["sources"] == [
        f"as-is/claims.jsonl#{claim_id}" for claim_id in ("AS-ARCH-901", "AS-HIST-901", "AS-RISK-901")
    ]


def test_a_declared_claim_of_an_endpoint_that_the_slice_consumes_reaches_the_model(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    edge = "SC:@of-legacy/fe/webapp/ordini.jsp,EP:GET /api/orders,CONSUMES,0.9,@of-legacy/fe/webapp/ordini.jsp#L10"
    _append_lines(root / "as-is/graph/layers/frontend.edges.csv", [edge])
    _append_lines(root / "as-is/claims.jsonl", [
        _declared("AS-ARCH-901", "L'elenco ordini e' un servizio.", {"endpoints": ["GET /api/orders"]}),
        _declared("AS-ARCH-902", "Lo stesso, con il prefisso.", {"endpoints": ["EP:GET /api/orders"]}),
        _declared("AS-ARCH-903", "Un altro servizio.", {"endpoints": ["GET /api/other"]}),
    ])
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    assert [item["id"] for item in run.args["declared"]] == ["AS-ARCH-901", "AS-ARCH-902"]


def test_declared_for_matches_screens_by_id_path_or_file_name_and_endpoints_by_id():
    reach = {
        "r:a": bf.Reach(screens=("@r/fe/a/Orders.jsp",), endpoints=frozenset({"EP:GET /api/orders/{id}"})),
        "r:b": bf.Reach(screens=("@r/fe/b/menu.html",), endpoints=frozenset()),
    }
    claims = {
        "C1": {"id": "C1", "statement": "by id", "scope": {"screens": ["@r/fe/a/Orders.jsp"]}},
        "C2": {"id": "C2", "statement": "by path", "scope": {"screens": ["fe/a/orders.jsp"]}},
        "C3": {"id": "C3", "statement": "by name, any case", "scope": {"screens": ["ORDERS.JSP", "x.jsp"]}},
        "C4": {"id": "C4", "statement": "by the name, in the other slice", "scope": {"screens": ["Menu.html"]}},
        "C5": {"id": "C5", "statement": "endpoint, prefix", "scope": {"endpoints": ["EP:GET /api/orders/{id}"]}},
        "C6": {"id": "C6", "statement": "endpoint, no prefix", "scope": {"endpoints": ["GET /api/orders/{id}"]}},
        "C7": {"id": "C7", "statement": "other endpoints", "scope": {"endpoints": ["get /api/orders/{id}", "GET /x"]}},
        "C8": {"id": "C8", "statement": "no screen, no endpoint", "scope": {"modules": ["fe"], "screens": []}},
        "C9": {"id": "C9", "statement": "a name that is only a part", "scope": {"screens": ["rders.jsp", "fe/a"]}},
        "C10": {"id": "C10", "statement": "not a string", "scope": {"screens": [3, None]}},
    }
    for claim in claims.values():
        claim.update({"kind": "declared", "status": "declared", "topic": "risk"})
    offered = {item["id"]: item["slices"] for item in bf.declared_for(claims, reach)}
    assert offered == {
        "C1": ["r:a"], "C2": ["r:a"], "C3": ["r:a"], "C4": ["r:b"], "C5": ["r:a"], "C6": ["r:a"],
    }
    assert [item["id"] for item in bf.declared_for(claims, reach)] == sorted(offered)  # by claim id
    assert bf.declared_for(claims, {}) == []


def test_the_statements_of_the_declared_claims_are_redacted_in_args(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    _append_lines(root / "as-is/claims.jsonl", [
        _declared("AS-ARCH-901", "Scrivere a mario.rossi@example.com per ordini.jsp.", {"screens": ["ordini.jsp"]}),
    ])
    run = bf.prepare(root, slices=[SLICE], now=lambda: AT)
    (item,) = run.args["declared"]
    assert item["statement"] == "Scrivere a ‹EMAIL#1› per ordini.jsp."
    assert "example.com" not in run.path.read_bytes().decode("utf-8")
    assert "example.com" not in (root / EGRESS_LOG).read_bytes().decode("utf-8")


def test_guarded_declared_copy_redacts_like_the_phase_3_original(tmp_path):
    """The copy in bridge_frontend must redact exactly as bridge._guarded_declared; only the logged prompt differs."""
    declared = [
        {"id": "AS-X-001", "statement": "Contact mario.rossi@example.com about the export", "slices": []},
        {"id": "AS-X-002", "statement": "Mail anna.bianchi@example.org and mario.rossi@example.com", "slices": ["a"]},
    ]
    out = {}
    for name, func in (("phase3", bridge._guarded_declared), ("phase4", bf._guarded_declared)):
        root = tmp_path / name
        (root / "as-is").mkdir(parents=True)
        out[name] = [d["statement"] for d in func(root, declared, lambda: AT)]
        out[name + "-log"] = json.loads((root / EGRESS_LOG).read_text("utf-8").splitlines()[-1])
    assert out["phase3"] == out["phase4"]
    assert "example.com" not in "".join(out["phase4"])
    assert out["phase3-log"]["prompt"] == "backend-rules:declared"
    assert out["phase4-log"]["prompt"] == bf.DECLARED_PROMPT == "frontend-rules:declared"
    assert out["phase3-log"]["sources"] == out["phase4-log"]["sources"]
    assert bf._guarded_declared(tmp_path / "none", [], lambda: AT) == []


# -- the server rules --------------------------------------------------------------------------------------------


def _rule(rule_id: str, *facts: str, status: str = "inferred", behavior: dict | None = None) -> dict:
    return {
        "id": rule_id, "rev": 1, "statement": f"statement of {rule_id}", "kind": "design-recovery", "status": status,
        "evidence": list(facts), "scope": {"repos": ["r"], "modules": ["m"]},
        "behavior": {"given": "g", "when": "w", "then": "t"} if behavior is None else behavior,
    }


def test_server_rules_are_the_unrefuted_server_rules_with_a_fact_on_an_imported_module():
    facts = {
        "f#1": {"source_file": "@r/a/One.java"}, "f#2": {"source_file": "@r/b/Two.java"},
        "f#3": {"source_file": "@r/a/Three.java"}, "f#4": {"source_file": "as-is/discovery/notes.md"},
        "f#5": {"source_file": "@other/a/One.java"},
    }
    module_of = {
        ("r", "a/One.java"): "a", ("r", "b/Two.java"): "b", ("r", "a/Three.java"): "a", ("other", "a/One.java"): "a",
    }
    claims = {
        "R1": _rule("R1", "f#1"),
        "R2": _rule("R2", "f#2"),  # a module that no page imports
        "R3": _rule("R3", "f#2", "f#3"),  # one fact is enough
        "R4": _rule("R4", "f#1", status="refuted"),
        "R5": _rule("R5", "f#1", behavior={"given": "g", "when": "w", "then": "t", "phase": "frontend"}),
        "R6": _rule("R6", "f#1", behavior={"given": "g", "phase": "backend"}),
        "R7": _rule("R7", "f#1", behavior={"when": "w"}),  # no `given`: not a rule
        "R8": _rule("R8", "f#4", "f#5", "f#none"),  # no fact on a file of an imported module
        "R9": {**_rule("R9", "f#1"), "kind": "declared"},
        "R0": _rule("R0", "f#3", status="confirmed"),
    }
    found = bf.server_rules(claims, facts, module_of, {("r", "a")})
    assert [claim["id"] for claim in found] == ["R0", "R1", "R3", "R6"]


# -- the estimate ------------------------------------------------------------------------------------------------


def test_the_estimate_counts_one_agent_per_slice(prepared):
    _root, run, _added, _before = prepared
    assert set(run.args["estimates"]) == {SLICE}
    item = run.args["estimates"][SLICE]
    assert set(item) == {"tokens_in", "tokens_out", "usd", "agents", "tokens_with_agent_context"}
    assert item["agents"] == 1 == bf.AGENTS_PER_SLICE
    assert item["tokens_with_agent_context"] == item["tokens_in"] + item["tokens_out"] + CONTEXT_PER_AGENT
    assert re.fullmatch(r"\d+\.\d{4}", item["usd"])
    # the two passes of the estimate read at least the seven files (LF text, as git holds them)
    texts = [(DATASET / "code" / name.split("/", 1)[1]).read_bytes().decode("utf-8") for name in FILES]
    chars = sum(len(text.replace("\r\n", "\n")) for text in texts)
    assert item["tokens_in"] >= 2 * math.ceil(chars / 4)


def test_the_summary_has_the_estimate_the_context_and_the_skipped_slices(prepared):
    _root, run, _added, _before = prepared
    lines = bf.summary_lines(run.args)
    item = run.args["estimates"][SLICE]
    assert lines[0] == (
        f"estimate: 1 slice(s), {item['tokens_in']:,} tokens in / {item['tokens_out']:,} out, "
        f"about {_fixed(Fraction(item['usd']), 2)} USD"
    )
    assert lines[1] == (
        f"with agent context: about {item['tokens_with_agent_context']:,} tokens "
        "(mostly cached input; payload-only USD above)"
    )
    assert len(lines) == 2
    skipped = {"slices": [], "estimates": {}, "skipped": [{"slice": "r:x", "reason": "because"}]}
    assert bf.summary_lines(skipped)[2:] == ["skipped r:x: because"]


def test_the_screens_of_args_are_screens_of_the_extraction(prepared):
    root, run, _added, _before = prepared
    ids = {entry["id"][3:] for entry in screens(root)["screens"]}
    assert set(run.args["slices"][0]["screens"]) <= ids
