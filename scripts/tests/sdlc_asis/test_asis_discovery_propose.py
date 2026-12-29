"""Plan 03, Task 7 - the proposals of phase 0 (DP03-4, DP03-5, DP03-6, DP03-10, DP03-11; R03-13 to R03-54).

The flagship test turns the items of the frozen demo into proposals, applies them in a copy of the demo
folder and finds the 7 claims of ``specs/as-is/claims.jsonl`` again byte for byte. The others pin what the
rebuild takes for granted: the attribution of each anchor, the confidence of each fact, the generated
statements of the perimeter, idempotence over every revision of a claim, the conflict groups and their
candidates, and the rule that an error names the file and the key and writes nothing. Everything runs on a
copy of ``as-is/discovery`` of the demo in ``tmp_path``: nothing is ever written under ``examples/``.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from sdlc_asis import discovery_propose
from sdlc_asis.discovery_propose import (
    EXTRACTOR_VERSION,
    ITEMS_GLOB,
    PROPOSALS_PATH,
    SAID_CONFIDENCE,
    TOPIC_AREA,
    Candidate,
    ProposalPlan,
    ProposeError,
    build_proposals,
    conflict_candidates,
    load_items,
    propose,
)
from sdlc_asis.discovery_screen import item_text_problem
from sdlc_asis.discovery_transcript import read_front_matter
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.rules import check_project_report
from sdlc_asis.writer import FACT_KEY_ORDER, apply_proposals, ledger_sha256, load_proposals

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_ASIS = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is"

CLAIMS = "as-is/claims.jsonl"
EVIDENCE = "as-is/evidence.ndjson"
ITEMS_DIR = "as-is/.work/discovery"
NERI = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
GALLI = "as-is/discovery/interviews/2026-11-21-tech-lead-galli.md"
NERI_SESSION = "2026-11-20-architetto-neri"
RUNBOOK = "as-is/discovery/sources/runbook-esportazione-fatture.md"
QUESTIONNAIRE = "as-is/discovery/questionnaire-B01.md"
AUTHORIZATION = "as-is/discovery/authorizations/accesso-repo-of-legacy.md"
ANSWERS = "as-is/discovery/answers-P01.md"
CENSUS = "as-is/discovery/sources/census-gh-2026.md"
LANDSCAPE = "as-is/discovery/landscape.yaml"
COMMIT_PIN = "11c42e5c51b73770ab26d39bc08ffcb94642c618"
FK_SCOPE = {"tables": ["CLIENTI", "ORDINI", "FATTURE"]}


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def person_item(key: str, topic: str, statement: str, anchor: str, locator: str, *, said: str | None = "written",
                **fields) -> dict:
    item = {"key": key, "topic": topic, "statement": statement, "anchor": {"file": anchor, "locator": locator}}
    if said is not None:
        item["said"] = said
    item.update(fields)
    return item


def demo_document() -> dict:
    """The seven items of the demo ledger, in ledger order, and the group of its two foreign-key claims."""
    items = [
        person_item("arch-neri-core", "criticality", "Il cuore del sistema è il modulo Ordini.", NERI, "L16",
                    scope={"modules": ["ordini"]}, criticality=3),
        person_item("arch-galli-core", "criticality", "Il cuore del sistema è la Fatturazione.", GALLI, "L13",
                    said="read", scope={"modules": ["fatturazione"]}, criticality=3),
        person_item("arch-neri-fk", "architecture",
                    "Tutte le relazioni fra le tabelle sono chiavi esterne dichiarate.", NERI, "L31",
                    scope=copy.deepcopy(FK_SCOPE)),
        person_item("arch-galli-fk", "architecture",
                    "Nel database non c'è nessuna chiave esterna: le relazioni le tiene il codice.", GALLI, "L28",
                    said="read", scope=copy.deepcopy(FK_SCOPE)),
        person_item("risk-galli-vat", "risk", "Con una partita IVA vuota il batch notturno si ferma.", GALLI, "L19",
                    said="read",
                    scope={"modules": ["batch", "fatturazione"], "capabilities": ["esportazione-fatture"]}),
        {
            "key": "hist-runbook-cron", "topic": "architecture", "area": "HIST",
            "statement": "L'esportazione fatture gira alle 02:00.",
            "scope": {"modules": ["batch"], "capabilities": ["esportazione-fatture"]},
            "anchor": {"file": RUNBOOK, "locator": "L9"},
            "quote": "L'esportazione fatture gira alle 02:00",
        },
        {
            "key": "gap-b01-q-05", "topic": "architecture", "status": "gap", "outcome": "asked-no-answer",
            "session": NERI_SESSION, "scope": {"repos": ["of-legacy"]},
            "anchor": {"file": QUESTIONNAIRE, "locator": "L13"},
        },
    ]
    return {"items": items, "groups": [{"group": "cg#fk-dichiarate", "members": ["arch-neri-fk", "arch-galli-fk"]}]}


def repo_asset(**overrides) -> dict:
    asset = {
        "section": "repos", "id": "of-legacy", "access": "granted", "url": "../of-legacy", "language": "java",
        "owner": "team-ordini-fatturazione", "probe_allowed": False, "commit_pin": COMMIT_PIN,
    }
    asset.update(overrides)
    return asset


def perimeter_item(key: str, asset: dict, *, anchor: str = NERI, locator: str = "L13", said: str | None = "written",
                   authorization: bool = False) -> dict:
    item = {"key": key, "topic": "perimeter", "asset": asset, "anchor": {"file": anchor, "locator": locator}}
    if said is not None:
        item["said"] = said
    if authorization:
        item["authorization"] = {"file": AUTHORIZATION, "locator": "L6"}
    return item


def granted_repo(key: str = "p-of-legacy") -> dict:
    return perimeter_item(key, repo_asset(), authorization=True)


def write_items(root: Path, document: dict, name: str = "demo") -> Path:
    path = root / ITEMS_DIR / f"items-{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"))
    return path


def write_text(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def raw_lines(path: Path) -> list[bytes]:
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return data.split(b"\n")[:-1] if data.endswith(b"\n") else data.split(b"\n")


def apply_plan(root: Path) -> None:
    apply_proposals(root, root / PROPOSALS_PATH, accept=None, decided_by="test", date="2026-12-24")


def last_claims(root: Path) -> dict[str, dict]:
    return project_last_rev(read_jsonl(root / CLAIMS)[0])


def facts_of(plan: ProposalPlan) -> dict[str, dict]:
    return {proposal.id: proposal.facts for proposal in plan.proposals}


def claim_of(plan: ProposalPlan, key: str) -> dict:
    return next(proposal.claim for proposal in plan.proposals if proposal.id == key)


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def assert_refused(root: Path, document: dict, *needles: str) -> None:
    """``propose`` refuses ``document``, names every needle, and leaves the project exactly as it was."""
    write_items(root, document, "bad")
    before = snapshot(root)
    with pytest.raises(ProposeError) as raised:
        propose(root)
    for needle in needles:
        assert needle in str(raised.value), ascii(str(raised.value))
    assert snapshot(root) == before
    assert not (root / PROPOSALS_PATH).exists()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A project with the discovery folder of the demo (landscape.yaml included) and an empty ledger."""
    project = tmp_path / "project"
    shutil.copytree(DEMO_ASIS / "discovery", project / "as-is" / "discovery")
    return project


@pytest.fixture
def bare(root: Path) -> Path:
    """The same project without the hand-written landscape: perimeter claims render it later."""
    (root / LANDSCAPE).unlink()
    return root


# ---------------------------------------------------------------------------
# the flagship: the demo ledger comes back byte for byte
# ---------------------------------------------------------------------------


def test_items_rebuild_the_demo_ledger(root: Path) -> None:
    document = demo_document()
    write_items(root, document)

    plan = propose(root)
    apply_plan(root)

    assert [proposal.id for proposal in plan.proposals] == [item["key"] for item in document["items"]]
    assert plan.skipped == []
    assert raw_lines(root / CLAIMS) == raw_lines(DEMO_ASIS / "claims.jsonl")
    produced = raw_lines(root / EVIDENCE)
    assert len(produced) == 7
    assert set(produced) <= set(raw_lines(DEMO_ASIS / "evidence.ndjson"))
    leftovers = [(v.code, v.where) for v in check_project_report(root).violations]
    # The hand-written landscape cites two facts that no claim produces (the authorization and the out-of-scope
    # line): those two are all that is left, and apply does not count them (they were there before).
    assert leftovers == [("FACT_UNKNOWN", LANDSCAPE)] * 2


def test_the_proposals_file_carries_the_phase_and_the_hash_of_the_ledger(root: Path) -> None:
    write_items(root, demo_document())

    propose(root)

    loaded = load_proposals(root / PROPOSALS_PATH)
    assert loaded.phase == "discovery"
    assert loaded.claims_sha256 == ledger_sha256(root)
    assert [proposal.action for proposal in loaded.proposals] == ["create"] * 7
    assert [proposal.claim["id"] for proposal in loaded.proposals] == [
        "AS-ARCH-001", "AS-ARCH-002", "AS-ARCH-003", "AS-ARCH-004", "AS-RISK-001", "AS-HIST-001", "AS-ARCH-005",
    ]


def test_every_fact_has_the_fixed_fields(root: Path) -> None:
    write_items(root, demo_document())

    plan = build_proposals(root)

    assert EXTRACTOR_VERSION == "1"
    for proposal in plan.proposals:
        for fact in proposal.facts:
            assert fact["extractor_version"] == "1"
            assert fact["human_verified"] is False


def test_gap_and_legacy_facts_never_carry_a_note(root: Path) -> None:
    write_items(root, demo_document())

    facts = facts_of(build_proposals(root))

    for key, extractor, method, confidence in (
        ("gap-b01-q-05", "interview", "stakeholder-declared", 0.3),
        ("hist-runbook-cron", "legacy-doc", "legacy-doc", 0.3),
    ):
        (fact,) = facts[key]
        assert list(fact) == list(FACT_KEY_ORDER[:-1])
        assert (fact["extractor"], fact["method"], fact["confidence"]) == (extractor, method, confidence)


def test_the_constants_of_the_attribution() -> None:
    assert SAID_CONFIDENCE == {"written": 0.9, "read": 0.7, "told": 0.5, "believe": 0.3}
    assert TOPIC_AREA == {
        "criticality": "ARCH", "architecture": "ARCH", "risk": "RISK", "history": "HIST", "perimeter": "PERIM",
    }
    assert ITEMS_GLOB == "as-is/.work/discovery/items-*.json"
    assert PROPOSALS_PATH == "as-is/.work/discovery/proposals.json"


# ---------------------------------------------------------------------------
# attribution and confidence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "confidence"), sorted(SAID_CONFIDENCE.items()))
def test_said_sets_the_confidence_and_no_note(root: Path, said: str, confidence: float) -> None:
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19", said=said)]})

    (fact,) = build_proposals(root).proposals[0].facts

    assert fact["confidence"] == confidence
    assert "note" not in fact


def test_an_unqualified_answer_is_0_3_with_a_note(root: Path) -> None:
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19", said=None)]})

    (fact,) = build_proposals(root).proposals[0].facts

    assert (fact["confidence"], fact["note"]) == (0.3, "unqualified answer")
    assert (fact["extractor"], fact["method"]) == ("interview", "stakeholder-declared")


def test_told_is_0_5(root: Path) -> None:
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19", said="told")]})

    (fact,) = build_proposals(root).proposals[0].facts

    assert fact["confidence"] == 0.5


def test_the_attribution_of_an_interview_comes_from_its_front_matter(root: Path) -> None:
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19")]})

    claim = build_proposals(root).proposals[0].claim

    assert claim["declared_by"] == {
        "kind": "person", "role": "tech-lead", "name": "Sara Galli", "date": "2026-11-21",
        "session": "2026-11-21-tech-lead-galli",
    }
    assert list(claim["declared_by"]) == ["kind", "role", "name", "date", "session"]


def test_the_session_is_the_stem_of_the_file_even_when_it_breaks_the_naming_convention(root: Path) -> None:
    # session_id() would make 2026-11-20-solution-architect-neri: the demo file is not named that way (R03-38).
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", NERI, "L19")]})

    assert build_proposals(root).proposals[0].claim["declared_by"]["session"] == NERI_SESSION


def write_answers(root: Path) -> None:
    write_text(root, ANSWERS, (
        "---\nbatch: P01\nrole: tech-lead\nname: \"Sara Galli\"\ndate: 2026-11-21\nsource_sha256: "
        + "0" * 64 + "\n---\n\n# Risposte P01: perimetro e accessi\n\n## repos\n\n"
        "| id | url | access | said |\n|---|---|---|---|\n| of-legacy | ../of-legacy | pending | read |\n"
    ))


def test_a_front_matter_in_the_style_of_answers_is_read(root: Path) -> None:
    write_answers(root)

    assert read_front_matter(root / ANSWERS) == {
        "role": "tech-lead", "name": "Sara Galli", "date": "2026-11-21", "contaminated": [],
    }


def test_an_item_anchored_to_answers_takes_the_person_and_the_session_from_the_file(root: Path) -> None:
    write_answers(root)
    asset = repo_asset(access="pending", commit_pin=None)
    del asset["commit_pin"]
    write_items(root, {"items": [perimeter_item("p-p01-repos-of-legacy", asset, anchor=ANSWERS, locator="L15",
                                                said="read")]})

    plan = build_proposals(root)

    claim = plan.proposals[0].claim
    assert claim["declared_by"] == {
        "kind": "person", "role": "tech-lead", "name": "Sara Galli", "date": "2026-11-21", "session": "answers-P01",
    }
    (fact,) = plan.proposals[0].facts
    assert (fact["source_file"], fact["locator"], fact["confidence"]) == (ANSWERS, "L15", 0.7)


def test_an_unqualified_answer_in_answers_gets_the_note_too(root: Path) -> None:
    write_answers(root)
    asset = repo_asset(access="pending")
    del asset["commit_pin"]
    write_items(root, {"items": [perimeter_item("p-p01-repos-of-legacy", asset, anchor=ANSWERS, locator="L15",
                                                said=None)]})

    (fact,) = build_proposals(root).proposals[0].facts

    assert (fact["confidence"], fact["note"]) == (0.3, "unqualified answer")


def test_a_criticality_anchored_to_answers_is_refused_naming_the_key(root: Path) -> None:
    write_answers(root)
    item = person_item("crit-in-answers", "criticality", "Il cuore è Ordini.", ANSWERS, "L15", scope={"modules": ["o"]},
                       criticality=3)

    assert_refused(root, {"items": [item]}, "crit-in-answers", "answers")


@pytest.mark.parametrize(
    ("anchor", "locator", "kind"),
    [(RUNBOOK, "L9", "legacy"), (CENSUS, "L8", "census")],
)
def test_a_criticality_anchored_to_anything_but_an_interview_is_refused_naming_the_key(
    root: Path, anchor: str, locator: str, kind: str
) -> None:
    write_census(root)  # a census file to anchor to; the runbook is already in the demo folder
    item = person_item("crit-elsewhere", "criticality", "Il cuore è l'esportazione.", anchor, locator, said=None,
                       scope={"modules": ["batch"]}, criticality=3, quote="L'esportazione fatture gira alle 02:00")

    assert_refused(root, {"items": [item]}, "crit-elsewhere", "interview", kind)


def test_a_criticality_anchored_to_an_interview_is_still_accepted(root: Path) -> None:
    write_items(root, {"items": [demo_document()["items"][0]]})

    (proposal,) = build_proposals(root).proposals

    assert proposal.claim["topic"] == "criticality" and proposal.claim["criticality"] == 3


# ---------------------------------------------------------------------------
# ids, scope, key order
# ---------------------------------------------------------------------------


def test_ids_follow_the_ledger_and_the_items_of_the_run(root: Path) -> None:
    write_items(root, demo_document())
    propose(root)
    apply_plan(root)
    write_items(root, {"items": [
        person_item("more-1", "architecture", "Uno.", NERI, "L13"),
        person_item("more-2", "architecture", "Due.", NERI, "L19"),
        person_item("more-3", "risk", "Tre.", GALLI, "L22"),
    ]}, "more")

    plan = build_proposals(root, [root / ITEMS_DIR / "items-more.json"])

    assert [p.claim["id"] for p in plan.proposals] == ["AS-ARCH-006", "AS-ARCH-007", "AS-RISK-002"]


def test_a_full_area_is_refused_naming_the_area(root: Path) -> None:
    write_text(root, CLAIMS, json.dumps({"id": "AS-ZZ-999", "rev": 1}) + "\n")
    item = person_item("k", "architecture", "Uno.", NERI, "L13", area="ZZ")

    assert_refused(root, {"items": [item]}, "ZZ", "k")


def test_the_scope_is_copied_as_given_and_a_claim_has_the_key_order_of_the_ledger(root: Path) -> None:
    write_items(root, {"items": [person_item(
        "k", "architecture", "Tabelle.", NERI, "L31", scope={"tables": ["ZETA", "ALFA", "ZETA"]},
    )]})

    claim = build_proposals(root).proposals[0].claim

    assert claim["scope"] == {"tables": ["ZETA", "ALFA", "ZETA"]}
    assert claim["rev"] == 1 and claim["kind"] == "declared" and claim["status"] == "declared"


def test_scope_values_pass_the_detectors(root: Path) -> None:
    item = person_item(
        "k", "architecture", "Tabelle.", NERI, "L31", scope={"tables": ["ALFA", "mario.rossi@example.org"]},
    )

    assert_refused(root, {"items": [item]}, "scope.tables", "EMAIL=1", "not repeated")
    assert "mario.rossi" not in str(item_text_problem(item))


# ---------------------------------------------------------------------------
# idempotence
# ---------------------------------------------------------------------------


def test_after_apply_nothing_is_proposed_and_every_item_is_skipped(root: Path) -> None:
    document = demo_document()
    write_items(root, document)
    propose(root)
    apply_plan(root)
    (root / PROPOSALS_PATH).unlink()
    ledger_before = (root / CLAIMS).read_bytes()

    plan = propose(root)  # the group is still listed in the file: all its members are skipped (R03-36)

    assert plan.proposals == []
    assert [key for key, _ in plan.skipped] == [item["key"] for item in document["items"]]
    assert all(reason for _, reason in plan.skipped)
    assert not (root / PROPOSALS_PATH).exists()
    assert (root / CLAIMS).read_bytes() == ledger_before


def test_no_item_file_means_nothing_to_propose(root: Path) -> None:
    plan = propose(root)

    assert plan == ProposalPlan(proposals=[], skipped=[])
    assert not (root / PROPOSALS_PATH).exists()


def test_a_perimeter_claim_is_revised_and_an_old_item_file_never_flips_it_back(bare: Path) -> None:
    write_items(bare, {"items": [granted_repo("p-granted")]}, "p01")
    propose(bare)
    apply_plan(bare)
    pending = perimeter_item("p-pending", repo_asset(access="pending"), anchor=GALLI, locator="L13", said="read")
    del pending["asset"]["commit_pin"]
    write_items(bare, {"items": [pending]}, "p02")

    plan = propose(bare)  # both files are read: p01 was applied and is skipped, p02 revises (R03-42)
    assert [(p.id, p.action) for p in plan.proposals] == [("p-pending", "revise")]
    assert plan.skipped[0][0] == "p-granted"
    apply_plan(bare)

    revised = last_claims(bare)["AS-PERIM-001"]
    assert revised["rev"] == 2
    assert revised["statement"] == "Repo of-legacy is in the perimeter (access: pending)."
    assert revised["asset"]["access"] == "pending" and "commit_pin" not in revised["asset"]
    assert revised["declared_by"]["name"] == "Sara Galli"
    assert len(revised["evidence"]) == 1  # the authorization belonged to the old revision
    again = build_proposals(bare)  # the old statement does not match the last revision, but an older one: skipped
    assert again.proposals == []
    assert [key for key, _ in again.skipped] == ["p-granted", "p-pending"]


SCREENED_TEXTS = [
    ("statement", "Scrivere a mario.rossi@example.org per l'accesso.", "EMAIL=1", "mario.rossi"),
    ("statement", "Il batch usa password=Sup3rS3cret!x per entrare.", "SECRET=1", "Sup3rS3cret"),
    ("statement", "Il conto di appoggio è IT60X0542811101000000123456.", "IBAN=1", "IT60X05428"),
    ("quote", "il conto IT60X0542811101000000123456", "IBAN=1", "IT60X05428"),
    ("quote", "token=ghp_abcdefghijklmnopqrstuvwxyz0123456789", "SECRET=1", "ghp_abcdef"),
]


@pytest.mark.parametrize(("field", "value", "needle", "leak"), SCREENED_TEXTS)
def test_the_text_of_an_item_is_screened_by_the_detectors_and_never_repeated(
    root: Path, field: str, value: str, needle: str, leak: str
) -> None:
    item = person_item("k-leak", "risk", "Si rompe.", GALLI, "L19")
    item[field] = value
    write_items(root, {"items": [item]}, "bad")
    before = snapshot(root)

    with pytest.raises(ProposeError) as raised:
        propose(root)

    message = str(raised.value)
    for expected in ("items-bad.json", "k-leak", f"'{field}'", needle, "not repeated"):
        assert expected in message, message
    assert leak not in message, message
    assert snapshot(root) == before and not (root / PROPOSALS_PATH).exists()


@pytest.mark.parametrize(
    ("changes", "field", "needle", "leak"),
    [
        ({"owner": "mario.rossi@example.org"}, "asset.owner", "EMAIL=1", "mario.rossi"),
        ({"blocker": "serve password=Sup3rS3cret!x"}, "asset.blocker", "SECRET=1", "Sup3rS3cret"),
        ({"language": "IT60X0542811101000000123456"}, "asset.language", "IBAN=1", "IT60X05428"),
        ({"url": "https://mario:tok3n@git.example.org/x.git"}, "asset.url", "credentials", "tok3n"),
        ({"url": "deploy:hunter2@host.example:org/repo.git"}, "asset.url", "credentials", "hunter2"),
        ({"url": "https://git.example.org/x.git?private_token=abcdef123456"}, "asset.url", "query string", "abcdef123456"),
    ],
)
def test_the_free_fields_of_an_asset_are_screened_and_never_repeated(
    bare: Path, changes: dict, field: str, needle: str, leak: str
) -> None:
    item = perimeter_item("p-leak", repo_asset(**changes), authorization=True)
    write_items(bare, {"items": [item]}, "bad")
    before = snapshot(bare)

    with pytest.raises(ProposeError) as raised:
        propose(bare)

    message = str(raised.value)
    for expected in ("items-bad.json", "p-leak", f"'{field}'", needle):
        assert expected in message, message
    assert leak not in message, message
    assert snapshot(bare) == before


def test_the_reason_of_an_out_of_scope_asset_is_screened_too(bare: Path) -> None:
    asset = {"section": "out_of_scope", "id": "MAGAZZINO", "reason": "Chiedere a mario.rossi@example.org"}
    item = perimeter_item("p-out", asset, anchor=GALLI, locator="L13", said="told")

    write_items(bare, {"items": [item]}, "bad")

    with pytest.raises(ProposeError, match=r"'asset.reason'.*EMAIL=1") as raised:
        propose(bare)
    assert "mario.rossi" not in str(raised.value)


def test_a_phone_like_number_and_a_scp_url_without_a_password_are_accepted(bare: Path) -> None:
    risk = person_item("k-phone", "risk", "Il ticket 02 1234 5678 resta aperto.", GALLI, "L19")
    repo = perimeter_item("p-scp", repo_asset(url="git@github.com:org/of-legacy.git"), authorization=True)
    write_items(bare, {"items": [risk, repo]})

    plan = build_proposals(bare)

    assert [proposal.id for proposal in plan.proposals] == ["k-phone", "p-scp"]


def write_census(root: Path) -> None:
    write_text(root, CENSUS, (
        "# Census: gh-2026\n\nDocumento: census-gh-2026\nData: 2026-12-01\n\n| id | url | language | archived |\n"
        "|---|---|---|---|\n| billing | https://example.org/acme/billing.git | java | false |\n"
        "| of-legacy | https://example.org/acme/of-legacy.git | java | false |\n"
    ))


def census_item(asset_id: str, locator: str) -> dict:
    asset = {"section": "repos", "id": asset_id, "access": "unknown", "owner": "unknown", "probe_allowed": False,
             "url": f"https://example.org/acme/{asset_id}.git", "language": "java"}
    return perimeter_item(f"c-gh-2026-{asset_id}", asset, anchor=CENSUS, locator=locator, said=None)


def test_a_census_item_never_revises_an_asset_that_is_already_in_the_ledger(bare: Path) -> None:
    write_items(bare, {"items": [granted_repo()]}, "p01")
    propose(bare)
    apply_plan(bare)
    ledger_before = (bare / CLAIMS).read_bytes()
    write_census(bare)
    write_items(bare, {"items": [census_item("billing", "L8"), census_item("of-legacy", "L9")]}, "census")

    plan = propose(bare)

    assert [(proposal.id, proposal.action) for proposal in plan.proposals] == [("c-gh-2026-billing", "create")]
    reasons = dict(plan.skipped)
    assert "AS-PERIM-001" in reasons["c-gh-2026-of-legacy"] and "census" in reasons["c-gh-2026-of-legacy"]
    apply_plan(bare)
    held = last_claims(bare)["AS-PERIM-001"]
    assert held["rev"] == 1 and held["asset"]["access"] == "granted" and held["asset"]["commit_pin"] == COMMIT_PIN
    assert len(held["evidence"]) == 2  # the authorization is still there
    assert last_claims(bare)["AS-PERIM-002"]["asset"]["id"] == "billing"  # a census still makes a claim for a new asset
    assert (bare / CLAIMS).read_bytes().startswith(ledger_before)  # the old lines are untouched


def test_an_answers_row_still_revises_an_asset_that_a_census_declared(bare: Path) -> None:
    write_census(bare)
    write_items(bare, {"items": [census_item("of-legacy", "L9")]}, "census")
    propose(bare)
    apply_plan(bare)
    (bare / PROPOSALS_PATH).unlink()
    pending = perimeter_item("p-pending", repo_asset(access="pending"), anchor=GALLI, locator="L13", said="read")
    del pending["asset"]["commit_pin"]
    write_items(bare, {"items": [pending]}, "p02")

    plan = propose(bare)

    assert [(proposal.id, proposal.action) for proposal in plan.proposals] == [("p-pending", "revise")]


def test_two_items_of_the_same_asset_in_one_run_are_refused(bare: Path) -> None:
    other = perimeter_item("p-pending", repo_asset(access="pending"), anchor=GALLI, locator="L13", said="read")
    del other["asset"]["commit_pin"]

    assert_refused(bare, {"items": [granted_repo(), other]}, "p-pending", "p-of-legacy", "repos/of-legacy")


def test_two_items_that_would_revise_the_same_claim_are_refused(bare: Path) -> None:
    write_items(bare, {"items": [granted_repo()]}, "one")
    propose(bare)
    apply_plan(bare)
    (bare / PROPOSALS_PATH).unlink()
    pending = repo_asset(access="pending")
    denied = repo_asset(access="denied")
    for asset in (pending, denied):
        del asset["commit_pin"]
    write_items(bare, {"items": [
        perimeter_item("p-pending", pending, anchor=GALLI, locator="L13", said="read"),
        perimeter_item("p-denied", denied, anchor=GALLI, locator="L16", said="read"),
    ]}, "two")

    with pytest.raises(ProposeError) as raised:
        propose(bare)

    assert "p-denied" in str(raised.value) and "p-pending" in str(raised.value)
    assert not (bare / PROPOSALS_PATH).exists()


def test_two_items_that_say_the_same_thing_from_the_same_line_are_refused(root: Path) -> None:
    first = person_item("first", "risk", "Si rompe.", GALLI, "L19")
    second = person_item("second", "risk", "Si rompe.", GALLI, "L19")

    assert_refused(root, {"items": [first, second]}, "second", "first")


def test_two_items_that_cite_one_line_with_different_confidence_are_refused(root: Path) -> None:
    first = person_item("first", "risk", "Si rompe.", GALLI, "L19", said="written")
    second = person_item("second", "risk", "Si rompe davvero.", GALLI, "L19", said="read")

    assert_refused(root, {"items": [first, second]}, "second", "first")


# ---------------------------------------------------------------------------
# perimeter
# ---------------------------------------------------------------------------


def test_a_granted_repo_with_its_authorization(bare: Path) -> None:
    write_items(bare, {"items": [granted_repo()]})

    plan = propose(bare)
    apply_plan(bare)

    (proposal,) = plan.proposals
    claim = proposal.claim
    assert claim["id"] == "AS-PERIM-001"
    assert claim["statement"] == "Repo of-legacy is in the perimeter (access: granted)."
    assert claim["scope"] == {} and claim["topic"] == "perimeter" and claim["status"] == "declared"
    assert claim["asset"] == repo_asset()
    row_fact, authorization_fact = proposal.facts
    assert claim["evidence"] == [row_fact["fact_id"], authorization_fact["fact_id"]]
    assert (authorization_fact["source_file"], authorization_fact["locator"]) == (AUTHORIZATION, "L6")
    assert authorization_fact["confidence"] == 0.9 and "note" not in authorization_fact
    assert authorization_fact["fact_id"] == "f#d209a361"  # the fact of the demo ledger
    assert last_claims(bare)["AS-PERIM-001"]["rev"] == 1


def test_the_asset_keeps_the_order_of_the_landscape(bare: Path) -> None:
    shuffled = dict(reversed(list(repo_asset().items())))
    write_items(bare, {"items": [perimeter_item("p", shuffled, authorization=True)]})

    asset = build_proposals(bare).proposals[0].claim["asset"]

    assert list(asset) == ["section", "id", "access", "owner", "probe_allowed", "url", "commit_pin", "language"]


@pytest.mark.parametrize(("asset", "statement"), [
    ({"section": "databases", "id": "OF_ORA", "access": "pending", "engine": "oracle"},
     "Database OF_ORA is in the perimeter (access: pending)."),
    ({"section": "interfaces", "id": "IF_FATT_OUT", "access": "pending", "kind": "file-exchange",
      "direction": "outbound"}, "Interface IF_FATT_OUT is in the perimeter (access: pending)."),
    ({"section": "batch", "id": "JOB_EXPORT_FATTURE", "access": "pending", "scheduler": "cron"},
     "Batch JOB_EXPORT_FATTURE is in the perimeter (access: pending)."),
    ({"section": "out_of_scope", "id": "MAGAZZINO_AS400", "reason": "Gestito da un altro fornitore."},
     "MAGAZZINO_AS400 is out of scope: Gestito da un altro fornitore."),
])
def test_the_statement_of_a_perimeter_claim_is_generated(bare: Path, asset: dict, statement: str) -> None:
    write_items(bare, {"items": [perimeter_item("p", asset)]})

    assert build_proposals(bare).proposals[0].claim["statement"] == statement


def test_a_perimeter_item_does_not_carry_a_statement_or_a_scope(bare: Path) -> None:
    item = perimeter_item("p", repo_asset(access="pending"))
    item["scope"] = {"repos": ["of-legacy"]}

    assert_refused(bare, {"items": [item]}, "p", "scope")


def test_granted_without_an_authorization_is_refused_naming_the_asset(bare: Path) -> None:
    # The key does not contain the asset id: "repos/of-legacy" can only come from the message about the asset.
    item = perimeter_item("p-1", repo_asset())

    assert_refused(bare, {"items": [item]}, "item 'p-1'", "repos/of-legacy", "needs an 'authorization'")


@pytest.mark.parametrize(("label", "asset"), [
    ("no url", {k: v for k, v in repo_asset(access="pending").items() if k not in ("url", "commit_pin")}),
    ("no commit_pin", {k: v for k, v in repo_asset().items() if k != "commit_pin"}),
])
def test_a_perimeter_that_cannot_be_projected_is_refused_before_anything_is_written(
    bare: Path, label: str, asset: dict
) -> None:
    item = perimeter_item("p-of-legacy", asset, authorization=asset.get("access") == "granted")

    assert_refused(bare, {"items": [item]}, "p-of-legacy", "landscape")


def test_an_asset_id_with_a_space_is_refused(bare: Path) -> None:
    item = perimeter_item("p-of-legacy", repo_asset(id="of legacy", access="pending"))

    assert_refused(bare, {"items": [item]}, "items-bad.json", "of legacy")


def test_the_authorization_must_exist_and_stay_in_range(bare: Path) -> None:
    item = granted_repo()
    item["authorization"]["locator"] = "L99"

    assert_refused(bare, {"items": [item]}, "p-of-legacy", "L99")


def test_an_authorization_on_an_item_that_is_not_perimeter_is_refused(root: Path) -> None:
    item = person_item("k", "risk", "Si rompe.", GALLI, "L19")
    item["authorization"] = {"file": AUTHORIZATION, "locator": "L6"}

    assert_refused(root, {"items": [item]}, "k", "authorization")


def test_a_census_claim_is_declared_by_the_census_document(bare: Path) -> None:
    write_text(bare, "as-is/discovery/sources/census-gh-2026.md", (
        "# Census: gh-2026\n\nDocumento: census-gh-2026\nData: 2026-12-01\n\n| id | url | language | archived |\n"
        "|---|---|---|---|\n| billing | https://example.org/acme/billing.git | java | false |\n"
    ))
    asset = {"section": "repos", "id": "billing", "access": "unknown", "owner": "unknown", "probe_allowed": False,
             "url": "https://example.org/acme/billing.git", "language": "java"}
    write_items(bare, {"items": [perimeter_item("c-gh-2026-billing", asset,
                                                anchor="as-is/discovery/sources/census-gh-2026.md", locator="L8",
                                                said=None)]})

    proposal = build_proposals(bare).proposals[0]

    assert proposal.claim["declared_by"] == {
        "kind": "document", "title": "Census: gh-2026", "doc_date": "2026-12-01", "slug": "census-gh-2026",
    }
    (fact,) = proposal.facts
    assert list(fact) == list(FACT_KEY_ORDER[:-1])
    assert (fact["extractor"], fact["method"], fact["confidence"]) == ("census", "static-read", 0.3)
    assert proposal.claim["statement"] == "Repo billing is in the perimeter (access: unknown)."


# ---------------------------------------------------------------------------
# gaps
# ---------------------------------------------------------------------------


def gap_item(**fields) -> dict:
    item = {
        "key": "gap-b01-q-05", "topic": "architecture", "status": "gap", "outcome": "asked-no-answer",
        "session": NERI_SESSION, "scope": {"repos": ["of-legacy"]}, "anchor": {"file": QUESTIONNAIRE, "locator": "L13"},
    }
    item.update(fields)
    return {key: value for key, value in item.items() if value is not None}


def test_an_asked_gap_is_declared_by_the_person_of_the_session(root: Path) -> None:
    write_items(root, {"items": [gap_item()]})

    proposal = build_proposals(root).proposals[0]

    assert proposal.claim["status"] == "gap"
    assert proposal.claim["statement"] == "questa domanda è stata posta e nessuno ha saputo rispondere"
    assert proposal.claim["declared_by"]["name"] == "Paolo Neri"
    assert proposal.claim["declared_by"]["session"] == NERI_SESSION
    (fact,) = proposal.facts
    assert (fact["source_file"], fact["locator"], fact["confidence"]) == (QUESTIONNAIRE, "L13", 0.3)


NOT_ASKED = (
    "# Questionnaire B02: common core\n\nSent on 2026-12-01 to nobody. Estimated time: 5 minutes.\n\n"
    "Allowed outcomes: answered, asked-no-answer, not-asked-no-interlocutor.\n\n"
    "| id | question | to | outcome |\n|---|---|---|---|\n"
    "| Q-01 | Which part does nobody understand? | - | not-asked-no-interlocutor |\n"
)


def test_a_gap_that_was_never_asked_has_no_person_and_a_census_fact(root: Path) -> None:
    write_text(root, "as-is/discovery/questionnaire-B02.md", NOT_ASKED)
    item = gap_item(key="gap-b02-q-01", outcome="not-asked-no-interlocutor", session=None,
                    anchor={"file": "as-is/discovery/questionnaire-B02.md", "locator": "L9"})
    write_items(root, {"items": [item]})

    proposal = build_proposals(root).proposals[0]

    assert proposal.claim["statement"] == "questa domanda non è stata posta: nessun interlocutore disponibile"
    assert proposal.claim["declared_by"] == {"kind": "none", "reason": "no-interlocutor"}
    (fact,) = proposal.facts
    assert list(fact) == list(FACT_KEY_ORDER[:-1])
    assert (fact["extractor"], fact["method"], fact["confidence"]) == ("census", "static-read", 1.0)


def test_a_gap_that_was_never_asked_has_no_session(root: Path) -> None:
    write_text(root, "as-is/discovery/questionnaire-B02.md", NOT_ASKED)
    item = gap_item(key="gap-b02-q-01", outcome="not-asked-no-interlocutor",
                    anchor={"file": "as-is/discovery/questionnaire-B02.md", "locator": "L9"})

    assert_refused(root, {"items": [item]}, "gap-b02-q-01", "session")


@pytest.mark.parametrize(("label", "item", "needle"), [
    ("another outcome than the row", gap_item(outcome="not-asked-no-interlocutor", session=None), "outcome"),
    ("an answered row", gap_item(anchor={"file": QUESTIONNAIRE, "locator": "L9"}), "answered"),
    ("a line that is no question", gap_item(anchor={"file": QUESTIONNAIRE, "locator": "L7"}), "L7"),
    ("a range", gap_item(anchor={"file": QUESTIONNAIRE, "locator": "L13-L14"}), "L13-L14"),
    ("no session", gap_item(session=None), "session"),
    ("a session without a transcript", gap_item(session="2026-01-01-nobody"), "2026-01-01-nobody"),
    ("a session that climbs out", gap_item(session="../../x"), "session"),
])
def test_a_gap_must_be_anchored_to_a_row_with_the_same_outcome(root: Path, label: str, item: dict,
                                                              needle: str) -> None:
    assert_refused(root, {"items": [item]}, "gap-b01-q-05", needle)


def test_a_gap_must_be_anchored_to_a_questionnaire_and_the_other_way_round(root: Path) -> None:
    on_interview = gap_item(anchor={"file": NERI, "locator": "L13"})
    on_questionnaire = person_item("k", "risk", "Si rompe.", QUESTIONNAIRE, "L13")

    assert_refused(root, {"items": [on_interview]}, "gap-b01-q-05", "questionnaire")
    assert_refused(root, {"items": [on_questionnaire]}, "k", "questionnaire")


# ---------------------------------------------------------------------------
# legacy documents
# ---------------------------------------------------------------------------


def legacy_item(**fields) -> dict:
    item = {
        "key": "hist-runbook-cron", "topic": "architecture", "statement": "Gira alle 02:00.",
        "anchor": {"file": RUNBOOK, "locator": "L9"}, "quote": "gira alle 02:00 di ogni notte",
    }
    item.update(fields)
    return {key: value for key, value in item.items() if value is not None}


def test_a_legacy_claim_is_declared_by_the_document(root: Path) -> None:
    write_items(root, {"items": [legacy_item()]})

    claim = build_proposals(root).proposals[0].claim

    assert claim["declared_by"] == {
        "kind": "document", "title": "Runbook: esportazione fatture", "doc_date": "2017-03-14",
        "slug": "runbook-esportazione-fatture",
    }
    assert list(claim["declared_by"]) == ["kind", "title", "doc_date", "slug"]


def test_the_quote_is_compared_with_the_spaces_collapsed(root: Path) -> None:
    write_items(root, {"items": [legacy_item(quote="  gira   alle 02:00\ndi ogni notte ")]})

    assert build_proposals(root).proposals[0].claim["id"] == "AS-ARCH-001"


@pytest.mark.parametrize("quote", ["alle 03:00", None])
def test_a_legacy_quote_must_be_in_the_span(root: Path, quote: str | None) -> None:
    assert_refused(root, {"items": [legacy_item(quote=quote)]}, "hist-runbook-cron", "quote")


@pytest.mark.parametrize(("label", "text", "needle"), [
    ("no title", "Documento: doc\nData: 2017-03-14\n\n## A\n\nGira alle 02:00 di ogni notte.\n", "title"),
    ("no date", "# Doc\n\nDocumento: doc\n\n## A\n\nGira alle 02:00 di ogni notte.\n", "Data"),
    ("a date that does not exist", "# Doc\n\nData: 2017-13-40\n\n## A\n\nGira alle 02:00 di ogni notte.\n", "2017-13-40"),
    ("another document name", "# Doc\n\nDocumento: altro\nData: 2017-03-14\n\n## A\n\nGira alle 02:00 di ogni notte.\n",
     "altro"),
    ("a date after the first heading", "# Doc\n\n## A\n\nData: 2017-03-14\nGira alle 02:00 di ogni notte.\n", "Data"),
])
def test_the_header_of_a_legacy_document_is_checked(root: Path, label: str, text: str, needle: str) -> None:
    write_text(root, "as-is/discovery/sources/doc.md", text)
    item = legacy_item(anchor={"file": "as-is/discovery/sources/doc.md", "locator": "L" + str(text.count("\n"))})

    assert_refused(root, {"items": [item]}, "hist-runbook-cron", needle)


def test_a_header_with_other_key_value_lines_is_read(root: Path) -> None:
    # The runbook of the demo has "Redatto da:" between "Data:" and the first heading: the lines are ignored.
    write_text(root, "as-is/discovery/sources/doc.md",
               "# Doc\n\nAutore: ufficio\nData: 2017-03-14\nRedatto da: ufficio sistemi\n\n## A\n\nGira alle 02:00.\n")
    item = legacy_item(anchor={"file": "as-is/discovery/sources/doc.md", "locator": "L9"}, quote="Gira alle 02:00")
    write_items(root, {"items": [item]})

    assert build_proposals(root).proposals[0].claim["declared_by"]["doc_date"] == "2017-03-14"


def test_said_means_nothing_for_a_document(root: Path) -> None:
    assert_refused(root, {"items": [legacy_item(said="written")]}, "hist-runbook-cron", "said")


# ---------------------------------------------------------------------------
# anchors and item files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("label", "anchor", "needle"), [
    ("a file that is not there", {"file": "as-is/discovery/interviews/nobody.md", "locator": "L1"}, "nobody.md"),
    ("a line after the end", {"file": GALLI, "locator": "L999"}, "L999"),
    ("a landscape", {"file": LANDSCAPE, "locator": "L1"}, "landscape.yaml"),
    ("an authorization", {"file": AUTHORIZATION, "locator": "L6"}, "authorizations"),
    ("a backslash", {"file": "as-is\\discovery\\interviews\\x.md", "locator": "L1"}, "anchor"),
    ("a parent folder", {"file": "as-is/discovery/../claims.jsonl", "locator": "L1"}, "anchor"),
    ("a nested interview", {"file": "as-is/discovery/interviews/a/b.md", "locator": "L1"}, "interviews"),
])
def test_an_anchor_must_be_an_existing_line_of_a_known_kind_of_file(root: Path, label: str, anchor: dict,
                                                                   needle: str) -> None:
    item = {"key": "k", "topic": "risk", "statement": "Si rompe.", "anchor": anchor}

    assert_refused(root, {"items": [item]}, "k", needle)


def test_an_interview_without_a_valid_front_matter_is_refused(root: Path) -> None:
    write_text(root, "as-is/discovery/interviews/2026-12-01-nofront.md", "# No front matter\n\nD: x\nA: y\n")
    item = person_item("k", "risk", "Si rompe.", "as-is/discovery/interviews/2026-12-01-nofront.md", "L4")

    assert_refused(root, {"items": [item]}, "k", "2026-12-01-nofront.md", "front matter")


def test_a_session_name_that_scan_could_not_resolve_is_refused(root: Path) -> None:
    write_text(root, "as-is/discovery/interviews/two words.md", (root / NERI).read_bytes().decode("utf-8"))
    item = person_item("k", "risk", "Si rompe.", "as-is/discovery/interviews/two words.md", "L19")

    assert_refused(root, {"items": [item]}, "k", "two words")


def link_dir(link: Path, target: Path) -> None:
    """Make ``link`` a directory link to ``target``: a symbolic link, or a junction on Windows without the right."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)
        if made.returncode == 0:
            return
    pytest.skip("directory links are not available here")


def test_an_anchor_that_leaves_the_project_through_a_link_is_refused(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside-sources"
    outside.mkdir()
    shutil.copy2(root / RUNBOOK, outside / "runbook-esportazione-fatture.md")
    sources = root / "as-is" / "discovery" / "sources"
    sources.rename(sources.with_name("sources-real"))
    link_dir(sources, outside)

    assert_refused(root, {"items": [legacy_item()]}, "hist-runbook-cron", "outside")


def test_a_session_that_contradicts_the_anchor_file_is_refused(root: Path) -> None:
    with_session = person_item("k", "risk", "Si rompe.", GALLI, "L19", session="2026-11-20-architetto-neri")

    assert_refused(root, {"items": [with_session]}, "k", "session")


def test_a_broken_items_file_is_refused_naming_the_file(root: Path) -> None:
    path = root / ITEMS_DIR / "items-broken.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"items": [')

    with pytest.raises(ProposeError, match="items-broken.json"):
        propose(root)


def test_an_items_file_that_breaks_the_schema_is_refused_naming_the_file(root: Path) -> None:
    write_items(root, {"items": [{"key": "Bad Key", "topic": "risk"}]}, "schema")

    with pytest.raises(ProposeError, match="items-schema.json"):
        propose(root)


def test_a_non_standard_json_constant_is_refused_by_name(root: Path) -> None:
    path = root / ITEMS_DIR / "items-nan.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"items": [], "x": NaN}')

    with pytest.raises(ProposeError, match="NaN"):
        propose(root)


def test_a_front_matter_date_that_is_not_a_date_makes_an_invalid_claim_and_is_refused(root: Path) -> None:
    text = (root / GALLI).read_bytes().decode("utf-8").replace("date: 2026-11-21", "date: domani")
    write_text(root, "as-is/discovery/interviews/2026-11-21-late.md", text)
    item = person_item("k", "risk", "Si rompe.", "as-is/discovery/interviews/2026-11-21-late.md", "L19")

    assert_refused(root, {"items": [item]}, "k", "date")


def test_a_refuted_perimeter_claim_is_not_revised(bare: Path) -> None:
    refuted = {"id": "AS-PERIM-001", "rev": 1, "statement": "Repo of-legacy is in the perimeter (access: pending).",
               "kind": "declared", "status": "refuted", "evidence": ["f#00000000"], "topic": "perimeter",
               "asset": {"section": "repos", "id": "of-legacy", "access": "pending"}}
    write_text(bare, CLAIMS, json.dumps(refuted) + "\n")
    write_items(bare, {"items": [granted_repo()]})

    (proposal,) = build_proposals(bare).proposals

    assert (proposal.claim["id"], proposal.action) == ("AS-PERIM-002", "create")


def test_a_key_must_be_unique_among_all_the_files(root: Path) -> None:
    write_items(root, {"items": [person_item("same", "risk", "Uno.", GALLI, "L19")]}, "a")
    write_items(root, {"items": [person_item("same", "risk", "Due.", GALLI, "L22")]}, "b")

    with pytest.raises(ProposeError) as raised:
        propose(root)

    assert "same" in str(raised.value) and "items-a.json" in str(raised.value) and "items-b.json" in str(raised.value)
    assert not (root / PROPOSALS_PATH).exists()


def test_load_items_reads_the_files_in_name_order_and_keeps_the_given_order(root: Path) -> None:
    first = person_item("first", "risk", "Uno.", GALLI, "L19")
    second = person_item("second", "risk", "Due.", GALLI, "L22")
    third = person_item("third", "risk", "Tre.", GALLI, "L25")
    group = {"group": "cg#x", "members": ["first", "second"]}
    write_items(root, {"items": [third]}, "b")
    write_items(root, {"items": [first, second], "groups": [group]}, "a")

    by_name = load_items(root)
    given = load_items(root, [root / ITEMS_DIR / "items-b.json", root / ITEMS_DIR / "items-a.json"])

    assert [item["key"] for item in by_name[0]] == ["first", "second", "third"]
    assert by_name[1] == [group]
    assert [item["key"] for item in given[0]] == ["third", "first", "second"]
    assert load_items(root, []) == ([], [])


def test_the_bom_of_an_items_file_is_accepted(root: Path) -> None:
    path = write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19")]})
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())

    assert [item["key"] for item in load_items(root)[0]] == ["k"]


def test_a_perimeter_item_after_an_applied_one_is_projected_with_the_facts_of_the_ledger(bare: Path) -> None:
    write_items(bare, {"items": [granted_repo()]}, "one")
    propose(bare)
    apply_plan(bare)
    database = {"section": "databases", "id": "OF_ORA", "access": "pending", "engine": "oracle"}
    write_items(bare, {"items": [perimeter_item("p-db", database)]}, "two")

    plan = build_proposals(bare)  # the granted repo of the ledger still finds its authorization fact (R03-14)

    assert [(p.id, p.claim["id"]) for p in plan.proposals] == [("p-db", "AS-PERIM-002")]
    assert [key for key, _ in plan.skipped] == ["p-of-legacy"]


def test_every_summary_is_one_line_naming_the_claim(root: Path) -> None:
    write_items(root, demo_document())

    plan = build_proposals(root)

    for proposal in plan.proposals:
        assert "\n" not in proposal.summary and proposal.claim["id"] in proposal.summary


def test_a_row_of_the_ledger_without_a_revision_still_takes_its_id(root: Path) -> None:
    write_text(root, CLAIMS, json.dumps({"id": "AS-ARCH-001"}) + "\n")
    write_items(root, {"items": [person_item("k", "architecture", "Uno.", NERI, "L13")]})

    assert build_proposals(root).proposals[0].claim["id"] == "AS-ARCH-002"


def test_a_line_that_the_ledger_cites_with_another_confidence_is_refused(root: Path) -> None:
    write_items(root, {"items": [person_item("k", "risk", "Si rompe.", GALLI, "L19", said="read")]})
    (fact,) = build_proposals(root).proposals[0].facts
    write_text(root, EVIDENCE, json.dumps({**fact, "confidence": 0.9}) + "\n")
    write_items(root, {"items": [person_item("other", "risk", "Si rompe sempre.", GALLI, "L19", said="read")]})

    with pytest.raises(ProposeError) as raised:
        propose(root)

    assert "other" in str(raised.value) and "ledger" in str(raised.value)


# ---------------------------------------------------------------------------
# conflict groups
# ---------------------------------------------------------------------------


def with_groups(*groups: dict) -> dict:
    document = demo_document()
    document["groups"] = list(groups)
    return document


def test_the_group_goes_to_its_members_as_a_conflict_group(root: Path) -> None:
    write_items(root, demo_document())

    plan = build_proposals(root)

    assert claim_of(plan, "arch-neri-fk")["conflict_group"] == "cg#fk-dichiarate"
    assert claim_of(plan, "arch-galli-fk")["conflict_group"] == "cg#fk-dichiarate"
    assert "conflict_group" not in claim_of(plan, "arch-neri-core")


@pytest.mark.parametrize(("label", "group", "needle"), [
    ("one member", {"group": "cg#x", "members": ["arch-neri-fk"]}, "at least two members"),
    ("the same member twice", {"group": "cg#x", "members": ["arch-neri-fk", "arch-neri-fk"]}, "listed twice"),
    ("a bad slug", {"group": "cg#Bad", "members": ["arch-neri-fk", "arch-galli-fk"]}, "cg#Bad"),
    ("no prefix", {"group": "fk", "members": ["arch-neri-fk", "arch-galli-fk"]}, "fk"),
    ("disjoint scopes", {"group": "cg#core", "members": ["arch-neri-core", "arch-galli-core"]}, "arch-neri-core"),
    ("an unknown member", {"group": "cg#x", "members": ["arch-neri-fk", "nobody"]}, "nobody"),
])
def test_a_group_is_refused_when_it_is_not_a_conflict(root: Path, label: str, group: dict, needle: str) -> None:
    assert_refused(root, with_groups(group), needle)


def test_a_gap_cannot_be_in_a_group_even_with_a_scope_and_a_voice_that_conflict(root: Path) -> None:
    document = demo_document()
    gap = next(item for item in document["items"] if item["key"] == "gap-b01-q-05")
    gap["scope"] = copy.deepcopy(FK_SCOPE)  # the scope and the person (Neri) of arch-neri-fk: only its status differs
    document["groups"] = [{"group": "cg#fk", "members": ["arch-galli-fk", "arch-neri-fk"]}]
    write_items(root, document, "bad")

    control = build_proposals(root)  # the declared twin is a candidate against Galli, so the group is accepted
    assert claim_of(control, "arch-neri-fk")["conflict_group"] == "cg#fk"
    document["groups"] = [{"group": "cg#fk", "members": ["arch-galli-fk", "gap-b01-q-05"]}]

    assert_refused(root, document, "'gap-b01-q-05' (AS-ARCH-00", "not a candidate")


def test_a_member_cannot_be_in_two_groups(root: Path) -> None:
    pair = ["arch-neri-fk", "arch-galli-fk"]

    assert_refused(root, with_groups({"group": "cg#a", "members": pair}, {"group": "cg#b", "members": pair}),
                   "arch-neri-fk", "cg#a")


def test_the_same_group_cannot_be_listed_twice(root: Path) -> None:
    pair = ["arch-neri-fk", "arch-galli-fk"]
    write_items(root, with_groups({"group": "cg#a", "members": pair}), "one")
    write_items(root, {"items": [], "groups": [{"group": "cg#a", "members": pair}]}, "two")

    with pytest.raises(ProposeError, match="cg#a"):
        propose(root)


def test_a_group_can_join_items_of_two_files(root: Path) -> None:
    document = demo_document()
    group = document.pop("groups")
    first, second = document["items"][2], document["items"][3]
    write_items(root, {"items": [first]}, "a")
    write_items(root, {"items": [second], "groups": group}, "b")

    plan = build_proposals(root)

    assert [claim_of(plan, key)["conflict_group"] for key in ("arch-neri-fk", "arch-galli-fk")] == \
        ["cg#fk-dichiarate"] * 2


def test_an_existing_claim_receives_a_revision_when_a_group_joins_it(root: Path) -> None:
    document = demo_document()
    write_items(root, {"items": document["items"]})  # applied without the group
    propose(root)
    apply_plan(root)
    assert "conflict_group" not in last_claims(root)["AS-ARCH-003"]
    write_items(root, document)  # the group is now in the file: both members are skipped items

    plan = propose(root)
    apply_plan(root)

    assert [(p.id, p.action) for p in plan.proposals] == [("arch-neri-fk", "revise"), ("arch-galli-fk", "revise")]
    assert [claim["rev"] for claim in (p.claim for p in plan.proposals)] == [2, 2]
    assert {key for key, _ in plan.skipped} == {"arch-neri-core", "arch-galli-core", "risk-galli-vat",
                                                 "hist-runbook-cron", "gap-b01-q-05"}
    last = last_claims(root)
    assert last["AS-ARCH-003"]["conflict_group"] == last["AS-ARCH-004"]["conflict_group"] == "cg#fk-dichiarate"
    assert last["AS-ARCH-003"]["statement"] == document["items"][2]["statement"]


def test_a_member_may_be_named_by_its_claim_id(root: Path) -> None:
    items = demo_document()["items"]
    write_items(root, {"items": items})
    propose(root)
    apply_plan(root)
    write_items(root, {"items": [], "groups": [{"group": "cg#fk", "members": ["AS-ARCH-003", "AS-ARCH-004"]}]}, "g")

    plan = build_proposals(root, [root / ITEMS_DIR / "items-g.json"])

    assert [(p.id, p.action, p.claim["conflict_group"]) for p in plan.proposals] == [
        ("AS-ARCH-003", "revise", "cg#fk"), ("AS-ARCH-004", "revise", "cg#fk"),
    ]


def test_a_claim_of_another_group_is_not_moved_in_silence(root: Path) -> None:
    write_items(root, demo_document())
    propose(root)
    apply_plan(root)
    other = {"items": [], "groups": [{"group": "cg#other", "members": ["AS-ARCH-003", "AS-ARCH-004"]}]}
    write_items(root, other, "g")

    with pytest.raises(ProposeError, match="cg#fk-dichiarate"):
        build_proposals(root, [root / ITEMS_DIR / "items-g.json"])


# ---------------------------------------------------------------------------
# candidates
# ---------------------------------------------------------------------------


def demo_records(*, grouped: bool) -> list[dict]:
    rows, _ = read_jsonl(DEMO_ASIS / "claims.jsonl")
    records = list(project_last_rev(rows).values())
    if not grouped:
        records = [{k: v for k, v in record.items() if k != "conflict_group"} for record in records]
    return records


def pairs_of(candidates: list[Candidate]) -> dict[frozenset[str], Candidate]:
    return {frozenset({c.a, c.b}): c for c in candidates}


def test_the_demo_foreign_key_claims_are_candidates_before_they_are_grouped() -> None:
    pairs = pairs_of(conflict_candidates(demo_records(grouped=False)))

    pair = pairs[frozenset({"AS-ARCH-003", "AS-ARCH-004"})]
    assert (pair.a, pair.b) == ("AS-ARCH-003", "AS-ARCH-004")
    assert "tables:CLIENTI" in pair.shared
    assert pair.shared == ("tables:CLIENTI", "tables:ORDINI", "tables:FATTURE")
    assert frozenset({"AS-ARCH-001", "AS-ARCH-002"}) not in pairs  # two modules, no shared scope
    # A person against a document on the same scope is a legitimate candidate too: the list is not asserted whole.
    assert frozenset({"AS-RISK-001", "AS-HIST-001"}) in pairs


def test_a_pair_that_is_already_in_the_same_group_is_not_a_candidate() -> None:
    pairs = pairs_of(conflict_candidates(demo_records(grouped=True)))

    assert frozenset({"AS-ARCH-003", "AS-ARCH-004"}) not in pairs


def involving(pairs: dict[frozenset[str], Candidate], name: str) -> list[frozenset[str]]:
    return [pair for pair in pairs if name in pair]


@pytest.mark.parametrize("status", ["gap", "refuted"])
def test_a_gap_and_a_refuted_claim_are_never_candidates(status: str) -> None:
    # AS-ARCH-004 shares its tables with AS-ARCH-003 and is declared by another person: declared, it is a
    # candidate (the control); only its status can take it out of the list.
    records = demo_records(grouped=False)
    control = pairs_of(conflict_candidates(records))
    assert involving(control, "AS-ARCH-004") == [frozenset({"AS-ARCH-003", "AS-ARCH-004"})]
    changed = [dict(r, status=status) if r["id"] == "AS-ARCH-004" else r for r in records]

    assert involving(pairs_of(conflict_candidates(changed)), "AS-ARCH-004") == []


@pytest.mark.parametrize("status", ["gap", "refuted"])
def test_an_item_that_is_a_gap_is_not_a_candidate_either(status: str) -> None:
    claim = {"id": "AS-ARCH-001", "status": "declared", "scope": {"tables": ["T"]}, "declared_by": person("x")}
    item = {"key": "new-item", "status": "declared", "scope": {"tables": ["T"]}, "declared_by": person("y")}

    assert [(c.a, c.b) for c in conflict_candidates([claim, item])] == [("AS-ARCH-001", "new-item")]  # control
    assert conflict_candidates([claim, dict(item, status=status)]) == []


def test_only_a_declared_claim_is_a_candidate() -> None:
    first = {"id": "A", "kind": "declared", "scope": {"jobs": ["j"]}, "declared_by": person("x")}
    second = {"id": "B", "kind": "declared", "scope": {"jobs": ["j"]}, "declared_by": person("y")}

    assert len(conflict_candidates([first, second])) == 1  # control
    assert conflict_candidates([first, dict(second, kind="observed")]) == []


def person(name: str, **fields) -> dict:
    return {"kind": "person", "role": "dev", "name": name, "date": fields.get("date", "2026-01-01"),
            "session": fields.get("session", "s")}


def test_candidates_compare_scopes_without_case_and_show_the_spelling_of_the_first() -> None:
    first = {"id": "A", "status": "declared", "scope": {"tables": ["Clienti", "Ordini"]}, "declared_by": person("x")}
    second = {"id": "B", "status": "declared", "scope": {"tables": ["CLIENTI"]}, "declared_by": person("y")}

    (candidate,) = conflict_candidates([first, second])

    assert candidate == Candidate("A", "B", ("tables:Clienti",))


def test_the_same_person_in_another_session_is_not_a_conflict() -> None:
    first = {"id": "A", "status": "declared", "scope": {"jobs": ["j"]}, "declared_by": person("x", session="s1")}
    again = {"id": "B", "status": "declared", "scope": {"jobs": ["j"]},
             "declared_by": person("x", date="2027-02-02", session="s2")}
    other = {"id": "C", "status": "declared", "scope": {"jobs": ["j"]}, "declared_by": person("z")}

    pairs = pairs_of(conflict_candidates([first, again, other]))

    assert set(pairs) == {frozenset({"A", "C"}), frozenset({"B", "C"})}


def test_an_item_that_is_not_a_claim_yet_is_named_by_its_key() -> None:
    item = {"key": "new-item", "scope": {"endpoints": ["/x"]}, "declared_by": person("x")}
    claim = {"id": "AS-ARCH-001", "status": "declared", "scope": {"endpoints": ["/x"]}, "declared_by": person("y")}

    (candidate,) = conflict_candidates([claim, item])

    assert (candidate.a, candidate.b, candidate.shared) == ("AS-ARCH-001", "new-item", ("endpoints:/x",))


def test_the_scope_keys_of_the_candidates_are_the_eight_keys_of_the_claim_schema() -> None:
    from sdlc_asis.schemas import load_schema

    assert list(discovery_propose.SCOPE_KEYS) == list(load_schema("claim")["properties"]["scope"]["properties"])


# ---------------------------------------------------------------------------
# no clock, no write on error
# ---------------------------------------------------------------------------


def test_the_proposals_are_the_same_bytes_twice(root: Path) -> None:
    write_items(root, demo_document())
    propose(root)
    first = (root / PROPOSALS_PATH).read_bytes()
    (root / PROPOSALS_PATH).unlink()

    propose(root)

    assert (root / PROPOSALS_PATH).read_bytes() == first
    assert b"\r" not in first and first.endswith(b"\n")
