"""Plan 03, Task 4 - landscape.yaml as a deterministic projection of the perimeter claims, and LANDSCAPE_STALE.

The projection (``discovery_landscape.project_landscape``) is a pure function of the last revisions of the
claims of ``topic: perimeter`` and of the evidence facts they cite. ``dump_landscape`` writes it with a
hand-written emitter (every string between double quotes, JSON style), so the bytes do not depend on the
PyYAML version; the tests read the text back with the validator's own loader (ruling R15). The rule
``LANDSCAPE_STALE`` compares the file with that render.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

import sdlc_asis.rules as asis_rules
from sdlc_asis.discovery_landscape import (
    AUTHORIZATIONS_PREFIX,
    DECLARED_BY_KEYS,
    PERIMETER_KEYS,
    PERIMETER_SECTIONS,
    SECTION_KEYS,
    LandscapeError,
    dump_landscape,
    project_landscape,
    render_landscape_text,
    stale_reason,
)
from sdlc_asis.rules import LANDSCAPE_PATH, LANDSCAPE_STALE, _LandscapeLoader, check_project
from sdlc_asis.schemas import load_schema, validate_document
from sdlc_asis.spans import normalize_text
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, dumps_line, refresh_manifest

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO_SPECS = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield" / "specs"
DEMO_ASIS = DEMO_SPECS / "as-is"
CLAIMS = "as-is/claims.jsonl"
EVIDENCE = "as-is/evidence.ndjson"
CANNOT_RENDER = "the landscape cannot be rendered from the perimeter claims"

NERI = {
    "kind": "person",
    "role": "solution-architect",
    "name": "Paolo Neri",
    "date": "2026-11-20",
    "session": "2026-11-20-architetto-neri",
}
GALLI = {
    "kind": "person",
    "role": "tech-lead",
    "name": "Sara Galli",
    "date": "2026-11-21",
    "session": "2026-11-21-tech-lead-galli",
}
RUNBOOK = {
    "kind": "document",
    "title": "Runbook: esportazione fatture",
    "doc_date": "2017-03-14",
    "slug": "runbook-esportazione-fatture",
}
CENSUS_DOCUMENT = {
    "kind": "document",
    "title": "Census acme",
    "doc_date": "2026-12-01",
    "slug": "census-acme",
}
NO_INTERLOCUTOR = {"kind": "none", "reason": "no-interlocutor"}

AUTHORIZATION_FILE = "as-is/discovery/authorizations/accesso-repo-of-legacy.md"
INTERVIEW_FILE = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def _read_text(path: Path) -> str:
    return normalize_text(path.read_bytes())


def _demo_facts() -> dict[str, dict]:
    rows = [json.loads(line) for line in _read_text(DEMO_ASIS / "evidence.ndjson").splitlines() if line]
    return {row["fact_id"]: row for row in rows}


def _fact(fact_id: str, source_file: str = INTERVIEW_FILE, extractor: str = "interview") -> dict:
    return {
        "fact_id": fact_id,
        "source_file": source_file,
        "locator": "L1",
        "span_sha256": "0" * 64,
        "extractor": extractor,
        "extractor_version": "1",
        "method": "stakeholder-declared",
        "confidence": 0.9,
        "human_verified": False,
    }


def _claim(claim_id: str, asset: dict, evidence: list[str], declared_by: dict = NERI, **extra: object) -> dict:
    return {
        "id": claim_id,
        "rev": 1,
        "statement": f"{asset.get('section')}/{asset.get('id')} is in the perimeter.",
        "kind": "declared",
        "status": "declared",
        "evidence": list(evidence),
        "scope": {},
        "topic": "perimeter",
        "declared_by": declared_by,
        "asset": asset,
        **extra,
    }


def _pending_repo(asset_id: str = "of-legacy", **extra: object) -> dict:
    return {
        "section": "repos",
        "id": asset_id,
        "url": f"../{asset_id}",
        "access": "pending",
        "probe_allowed": False,
        **extra,
    }


def _demo_claims() -> list[dict]:
    """The five perimeter claims that carry the values of the hand-written demo landscape (R03-23)."""
    return [
        _claim(
            "AS-PERIM-001",
            {
                "section": "repos",
                "id": "of-legacy",
                "url": "../of-legacy",
                "language": "java",
                "owner": "team-ordini-fatturazione",
                "access": "granted",
                "probe_allowed": False,
                "commit_pin": "11c42e5c51b73770ab26d39bc08ffcb94642c618",
            },
            ["f#85db56d4", "f#d209a361"],
            NERI,
        ),
        _claim(
            "AS-PERIM-002",
            {
                "section": "databases",
                "id": "OF_ORA",
                "engine": "oracle",
                "env": "produzione",
                "owner": "team-dba",
                "access": "pending",
                "probe_allowed": False,
                "blocker": (
                    "L'utenza di sola lettura sul catalogo Oracle non è ancora stata rilasciata: "
                    "la richiesta è aperta presso il DBA."
                ),
            },
            ["f#2756068b"],
            GALLI,
        ),
        _claim(
            "AS-PERIM-003",
            {
                "section": "interfaces",
                "id": "IF_FATT_OUT",
                "kind": "file-exchange",
                "protocol": "sftp-fixed-width",
                "direction": "outbound",
                "counterparty": "STUDIO-CONTABILE",
                "env": "produzione",
                "owner": "team-ordini-fatturazione",
                "access": "pending",
                "probe_allowed": False,
                "blocker": "Nessun contatto ancora con lo studio contabile: il tracciato è noto solo dal codice.",
            },
            ["f#ffa49840"],
            NERI,
        ),
        _claim(
            "AS-PERIM-004",
            {
                "section": "batch",
                "id": "JOB_EXPORT_FATTURE",
                "scheduler": "cron",
                "declared_cadence": "02:00 ogni notte (dal runbook del 2017)",
                "owner": "team-ordini-fatturazione",
                "access": "pending",
                "probe_allowed": False,
                "blocker": "Il crontab di produzione non è stato ancora letto: la cadenza viene solo dal runbook.",
            },
            ["f#93085a9a"],
            NERI,
        ),
        _claim(
            "AS-PERIM-005",
            {
                "section": "out_of_scope",
                "id": "MAGAZZINO_AS400",
                "reason": "Gestito da un altro fornitore: il cliente ha chiesto di non leggerlo né toccarlo.",
            },
            ["f#c8dc2739", "f#85db56d4"],
            NERI,
        ),
    ]


def _reload(text: str) -> object:
    return yaml.load(text, Loader=_LandscapeLoader)  # noqa: S506 - the validator's own SafeLoader subclass


def _document(declared_by: dict | None = None, **sections: list) -> dict:
    return {
        "perimeter": {
            "discovery_mode": "interview",
            "revalidated_at": "2026-11-21",
            "declared_by": declared_by or {"kind": "person", "role": "tech-lead", "date": "2026-11-21"},
            "repos": [],
            **sections,
        }
    }


# ---------------------------------------------------------------------------
# the projection reproduces the demo
# ---------------------------------------------------------------------------


def test_projection_reproduces_the_demo_landscape():
    document = project_landscape(_demo_claims(), _demo_facts())

    reloaded = _reload(dump_landscape(document))
    demo = _reload(_read_text(DEMO_SPECS / "as-is" / "discovery" / "landscape.yaml"))

    assert reloaded == demo
    assert validate_document("landscape", document) == []


def test_projection_accepts_any_iterable_of_claims():
    claims = _demo_claims()

    assert project_landscape(iter(claims), _demo_facts()) == project_landscape(claims, _demo_facts())
    assert project_landscape({claim["id"]: claim for claim in claims}.values(), _demo_facts()) is not None


def test_the_other_claims_of_the_ledger_are_not_part_of_the_projection():
    other = {
        "id": "AS-ARCH-001",
        "rev": 1,
        "statement": "x",
        "kind": "declared",
        "status": "declared",
        "evidence": ["f#85db56d4"],
        "scope": {"modules": ["ordini"]},
        "topic": "criticality",
        "declared_by": NERI,
        "criticality": 3,
    }

    assert project_landscape([other, *_demo_claims()], _demo_facts()) == project_landscape(
        _demo_claims(), _demo_facts()
    )


def test_no_perimeter_claim_gives_none():
    assert project_landscape([], {}) is None
    assert render_landscape_text([], {}) is None
    assert stale_reason("anything at all\n", [], {}) is None


def test_refuted_claims_are_not_projected():
    refuted = {**_demo_claims()[1], "status": "refuted", "refuted_by": ["f#d209a361"], "refutation": "gone"}
    claims = [*_demo_claims()[:1], refuted, *_demo_claims()[2:]]

    document = project_landscape(claims, _demo_facts())

    assert "databases" not in document["perimeter"]
    assert project_landscape([refuted], _demo_facts()) is None
    assert stale_reason("anything\n", [refuted], _demo_facts()) is None


def test_assets_are_sorted_by_id_in_plain_string_order():
    claims = [
        _claim("AS-PERIM-001", _pending_repo("b-repo"), ["f#85db56d4"]),
        _claim("AS-PERIM-002", _pending_repo("a-repo"), ["f#85db56d4"]),
        _claim("AS-PERIM-003", _pending_repo("B-repo"), ["f#85db56d4"]),
    ]

    document = project_landscape(claims, _demo_facts())

    assert [item["id"] for item in document["perimeter"]["repos"]] == ["B-repo", "a-repo", "b-repo"]


# ---------------------------------------------------------------------------
# header: discovery_mode, declared_by, revalidated_at (DP03-3)
# ---------------------------------------------------------------------------


def test_header_with_an_interview_fact_takes_the_oldest_person():
    facts = {"f#00000001": _fact("f#00000001"), "f#00000002": _fact("f#00000002", extractor="legacy-doc")}
    claims = [
        _claim("AS-PERIM-001", _pending_repo("a"), ["f#00000001"], GALLI),
        _claim("AS-PERIM-002", _pending_repo("b"), ["f#00000002"], NERI),
        _claim("AS-PERIM-003", _pending_repo("c"), ["f#00000002"], RUNBOOK),
    ]

    perimeter = project_landscape(claims, facts)["perimeter"]

    assert perimeter["discovery_mode"] == "interview"
    assert perimeter["declared_by"] == {"kind": "person", "role": "solution-architect", "date": "2026-11-20"}
    assert perimeter["revalidated_at"] == "2026-11-21"


def test_header_ties_on_the_date_go_to_the_smaller_claim_id():
    facts = {"f#00000001": _fact("f#00000001")}
    first = {**NERI, "role": "architect-first"}
    second = {**NERI, "role": "architect-second"}
    claims = [
        _claim("AS-PERIM-002", _pending_repo("b"), ["f#00000001"], second),
        _claim("AS-PERIM-001", _pending_repo("a"), ["f#00000001"], first),
    ]

    perimeter = project_landscape(claims, facts)["perimeter"]

    assert perimeter["declared_by"]["role"] == "architect-first"


def test_header_with_only_legacy_doc_facts_takes_the_oldest_document():
    facts = {"f#00000002": _fact("f#00000002", "as-is/discovery/sources/runbook.md", "legacy-doc")}
    newer = {**RUNBOOK, "title": "Newer note", "doc_date": "2019-05-01", "slug": "newer-note"}
    claims = [
        _claim("AS-PERIM-001", _pending_repo("a"), ["f#00000002"], newer),
        _claim("AS-PERIM-002", _pending_repo("b"), ["f#00000002"], RUNBOOK),
    ]

    perimeter = project_landscape(claims, facts)["perimeter"]

    assert perimeter["discovery_mode"] == "legacy-doc"
    assert perimeter["declared_by"] == {"kind": "document", "title": "Runbook: esportazione fatture", "doc_date": "2017-03-14"}
    assert perimeter["revalidated_at"] == "2019-05-01"


def test_header_with_only_census_facts_is_degraded_without_interlocutor():
    facts = {"f#00000003": _fact("f#00000003", "as-is/discovery/sources/census-acme.md", "census")}
    claims = [_claim("AS-PERIM-001", _pending_repo("a", access="unknown"), ["f#00000003"], CENSUS_DOCUMENT)]

    document = project_landscape(claims, facts)

    assert document["perimeter"]["discovery_mode"] == "degraded-3"
    assert document["perimeter"]["declared_by"] == NO_INTERLOCUTOR
    assert document["perimeter"]["revalidated_at"] == "2026-12-01"
    assert validate_document("landscape", document) == []


def test_a_granted_asset_in_degraded_mode_is_refused_by_the_schema():
    facts = {
        "f#00000003": _fact("f#00000003", "as-is/discovery/sources/census-acme.md", "census"),
        "f#00000004": _fact("f#00000004", AUTHORIZATION_FILE, "census"),
    }
    granted = _pending_repo("a", access="granted", commit_pin="0123456")
    claims = [_claim("AS-PERIM-001", granted, ["f#00000003", "f#00000004"], CENSUS_DOCUMENT)]

    with pytest.raises(LandscapeError, match="AS-PERIM-001"):
        project_landscape(claims, facts)


def test_interview_mode_without_a_person_claim_is_refused():
    facts = {"f#00000001": _fact("f#00000001")}
    claims = [_claim("AS-PERIM-001", _pending_repo("a"), ["f#00000001"], RUNBOOK)]

    with pytest.raises(LandscapeError, match="person"):
        project_landscape(claims, facts)


def test_a_mode_and_claim_kind_mismatch_lists_the_claims_and_their_declared_by_kinds():
    facts = {"f#00000001": _fact("f#00000001"), "f#00000003": _fact("f#00000003", extractor="census")}
    claims = [
        _claim("AS-PERIM-002", _pending_repo("b"), ["f#00000003"], NO_INTERLOCUTOR),
        _claim("AS-PERIM-001", _pending_repo("a"), ["f#00000001"], RUNBOOK),
    ]

    with pytest.raises(LandscapeError) as caught:
        project_landscape(claims, facts)

    message = str(caught.value)
    assert "interview" in message
    assert "a person" in message
    assert "AS-PERIM-001 (document), AS-PERIM-002 (none)" in message  # sorted by claim id


def _granted_repo_citing(*fact_ids: str, claim_id: str = "AS-PERIM-001", declared_by: dict = NERI) -> list[dict]:
    return [_claim(claim_id, _granted_repo(), list(fact_ids), declared_by)]


def test_an_authorization_fact_does_not_decide_the_mode_of_a_document_declared_perimeter():
    # The anchor table gives an authorization fact the extractor `interview`; a granted asset must cite one.
    facts = {
        "f#00000002": _fact("f#00000002", "as-is/discovery/sources/runbook.md", "legacy-doc"),
        "f#00000009": _fact("f#00000009", AUTHORIZATION_FILE, "interview"),
    }

    document = project_landscape(_granted_repo_citing("f#00000002", "f#00000009", declared_by=RUNBOOK), facts)

    perimeter = document["perimeter"]
    assert perimeter["discovery_mode"] == "legacy-doc"
    assert perimeter["declared_by"] == {"kind": "document", "title": "Runbook: esportazione fatture", "doc_date": "2017-03-14"}
    assert perimeter["repos"][0]["access_evidence"] == "f#00000009"
    assert validate_document("landscape", document) == []


def test_an_interview_declared_perimeter_with_a_granted_asset_is_still_interview():
    facts = {
        "f#00000001": _fact("f#00000001"),
        "f#00000009": _fact("f#00000009", AUTHORIZATION_FILE, "interview"),
    }

    perimeter = project_landscape(_granted_repo_citing("f#00000001", "f#00000009"), facts)["perimeter"]

    assert perimeter["discovery_mode"] == "interview"
    assert perimeter["declared_by"] == {"kind": "person", "role": "solution-architect", "date": "2026-11-20"}
    assert perimeter["repos"][0]["access_evidence"] == "f#00000009"


def test_an_authorization_fact_alone_never_makes_a_mode():
    facts = {
        "f#00000003": _fact("f#00000003", "as-is/discovery/sources/census-acme.md", "census"),
        "f#00000009": _fact("f#00000009", AUTHORIZATION_FILE, "interview"),
    }
    pending = _pending_repo("a", access="unknown")
    claims = [_claim("AS-PERIM-001", pending, ["f#00000003", "f#00000009"], CENSUS_DOCUMENT)]

    perimeter = project_landscape(claims, facts)["perimeter"]

    assert perimeter["discovery_mode"] == "degraded-3"
    assert perimeter["declared_by"] == NO_INTERLOCUTOR


def test_the_demo_perimeter_is_still_interview_with_the_authorization_fact_left_out():
    facts = _demo_facts()
    assert facts["f#d209a361"]["extractor"] == "interview"  # the authorization fact of the demo says so too
    only_authorization = [_claim("AS-PERIM-001", _pending_repo(), ["f#d209a361"], NERI)]

    perimeter = project_landscape(only_authorization, facts)["perimeter"]

    assert perimeter["discovery_mode"] == "degraded-3"  # nothing else declares it: the authorization does not
    assert perimeter["declared_by"] == NO_INTERLOCUTOR
    assert project_landscape(_demo_claims(), facts)["perimeter"]["discovery_mode"] == "interview"


def test_a_projection_without_any_declaration_date_is_refused():
    facts = {"f#00000003": _fact("f#00000003", "as-is/discovery/sources/census-acme.md", "census")}
    claims = [_claim("AS-PERIM-001", _pending_repo("a"), ["f#00000003"], NO_INTERLOCUTOR)]

    with pytest.raises(LandscapeError, match="date"):
        project_landscape(claims, facts)


# ---------------------------------------------------------------------------
# what the projection refuses
# ---------------------------------------------------------------------------


def _granted_repo(asset_id: str = "of-legacy") -> dict:
    return _pending_repo(asset_id, access="granted", commit_pin="11c42e5c51b73770ab26d39bc08ffcb94642c618")


def test_granted_asset_without_an_authorization_fact_is_refused_and_named():
    claims = [_claim("AS-PERIM-007", _granted_repo(), ["f#85db56d4"])]

    with pytest.raises(LandscapeError) as caught:
        project_landscape(claims, _demo_facts())

    assert "AS-PERIM-007" in str(caught.value)
    assert "of-legacy" in str(caught.value)
    assert "authoriz" in str(caught.value)


@pytest.mark.parametrize(
    "source_file",
    [
        "as-is/discovery/authorizations/../interviews/x.md",
        "as-is/discovery/authorizations/",
        "as-is/discovery/interviews/authorizations/x.md",
        "as-is/discovery/authorizations-old/x.md",
        "as-is/discovery/authorizations\\x.md",
        "@of-legacy/as-is/discovery/authorizations/x.md",
    ],
)
def test_only_a_file_really_under_authorizations_counts_as_an_authorization(source_file):
    facts = {**_demo_facts(), "f#00000009": _fact("f#00000009", source_file)}
    claims = [_claim("AS-PERIM-001", _granted_repo(), ["f#85db56d4", "f#00000009"])]

    with pytest.raises(LandscapeError, match="authoriz"):
        project_landscape(claims, facts)


def test_access_evidence_is_the_first_authorization_fact_of_the_claim():
    facts = {**_demo_facts(), "f#00000009": _fact("f#00000009", AUTHORIZATION_FILE + "x")}
    claims = [_claim("AS-PERIM-001", _granted_repo(), ["f#85db56d4", "f#00000009", "f#d209a361"])]

    item = project_landscape(claims, facts)["perimeter"]["repos"][0]

    assert item["access_evidence"] == "f#00000009"


def test_a_pending_asset_without_an_authorization_fact_has_no_access_evidence():
    claims = [_claim("AS-PERIM-001", _pending_repo(), ["f#85db56d4"])]

    item = project_landscape(claims, _demo_facts())["perimeter"]["repos"][0]

    assert "access_evidence" not in item


def test_two_claims_for_the_same_asset_are_refused_and_both_named():
    claims = [
        _claim("AS-PERIM-001", _pending_repo(), ["f#85db56d4"]),
        _claim("AS-PERIM-002", _pending_repo(url="../elsewhere"), ["f#85db56d4"]),
    ]

    with pytest.raises(LandscapeError) as caught:
        project_landscape(claims, _demo_facts())

    assert "AS-PERIM-001" in str(caught.value)
    assert "AS-PERIM-002" in str(caught.value)
    assert "of-legacy" in str(caught.value)


def test_the_same_id_in_two_sections_is_not_a_duplicate():
    claims = [
        _claim("AS-PERIM-001", _pending_repo("shared"), ["f#85db56d4"]),
        _claim("AS-PERIM-002", {"section": "databases", "id": "shared", "access": "unknown"}, ["f#85db56d4"]),
    ]

    perimeter = project_landscape(claims, _demo_facts())["perimeter"]

    assert [item["id"] for item in perimeter["repos"]] == ["shared"]
    assert [item["id"] for item in perimeter["databases"]] == ["shared"]


@pytest.mark.parametrize(
    ("section", "field"),
    [
        ("repos", "engine"),
        ("repos", "scheduler"),
        ("databases", "url"),
        ("interfaces", "language"),
        ("batch", "protocol"),
        ("out_of_scope", "access"),
        ("out_of_scope", "owner"),
        ("repos", "access_evidence"),
        ("repos", "colour"),
    ],
)
def test_an_asset_field_that_is_not_a_property_of_its_section_is_refused_not_dropped(section, field):
    asset = {"section": section, "id": "x", "access": "pending", "url": "u", "reason": "r", field: "value"}
    if section == "out_of_scope":
        asset = {"section": section, "id": "x", "reason": "r", field: "value"}
    claims = [_claim("AS-PERIM-042", asset, ["f#85db56d4"])]

    with pytest.raises(LandscapeError) as caught:
        project_landscape(claims, _demo_facts())

    assert "AS-PERIM-042" in str(caught.value)
    assert field in str(caught.value)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda claim: claim.pop("asset"),
        lambda claim: claim.update(asset=7),
        lambda claim: claim.update(asset=None),
        lambda claim: claim.update(asset=[]),
        lambda claim: claim.update(asset={}),
        lambda claim: claim.update(asset={"id": "x", "access": "pending"}),
        lambda claim: claim.update(asset={"section": "nonsense", "id": "x"}),
        lambda claim: claim.update(asset={"section": 7, "id": "x"}),
        lambda claim: claim.update(asset={"section": ["repos"], "id": "x"}),
        lambda claim: claim.update(asset={"section": "repos"}),
        lambda claim: claim.update(asset={"section": "repos", "id": 7}),
        lambda claim: claim.update(asset={"section": "repos", "id": "has space", "access": "pending", "url": "u"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x\n", "access": "pending", "url": "u"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "pending"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "url": "u"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": 7, "url": "u"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "maybe", "url": "u"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "pending", "url": 7}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "pending", "url": "u", "probe_allowed": "no"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "granted", "url": "u", "commit_pin": "0123456"}),
        lambda claim: claim.update(asset={"section": "repos", "id": "x", "access": "pending", "url": "u", "commit_pin": "XYZ"}),
        lambda claim: claim.update(asset={"section": "interfaces", "id": "x", "access": "pending", "direction": "sideways"}),
        lambda claim: claim.update(asset={"section": "out_of_scope", "id": "x"}),
        lambda claim: claim.update(asset={"section": "out_of_scope", "id": "x", "reason": 7}),
        lambda claim: claim.update(asset={"section": "out_of_scope", "id": "x", "reason": "r"}, evidence=[]),
        lambda claim: claim.pop("evidence"),
        lambda claim: claim.update(evidence="f#85db56d4"),
        lambda claim: claim.update(evidence=[7]),
        lambda claim: claim.update(evidence=None),
        lambda claim: claim.pop("declared_by"),
        lambda claim: claim.update(declared_by=7),
        lambda claim: claim.update(declared_by={}),
        lambda claim: claim.update(declared_by={"kind": "robot"}),
        lambda claim: claim.update(declared_by={"kind": 7}),
        lambda claim: claim.update(declared_by={"kind": "person", "date": "2026-11-20"}),
        lambda claim: claim.update(declared_by={"kind": "person", "role": "x"}),
        lambda claim: claim.update(declared_by={"kind": "person", "role": "x", "date": "2026-1-1"}),
        lambda claim: claim.update(declared_by={"kind": "person", "role": "x", "date": 20261120}),
        lambda claim: claim.update(declared_by={"kind": "person", "role": 7, "date": "2026-11-20"}),
        lambda claim: claim.update(declared_by={"kind": "document", "title": "t"}),
        lambda claim: claim.update(declared_by={"kind": "document", "doc_date": "2017-03-14"}),
        lambda claim: claim.update(declared_by={"kind": "document", "title": "t", "doc_date": "2017-03-14\n"}),
    ],
)
def test_a_malformed_perimeter_claim_is_a_landscape_error_that_names_the_claim(mutate):
    claim = _claim("AS-PERIM-013", _pending_repo(), ["f#85db56d4"])
    mutate(claim)

    with pytest.raises(LandscapeError, match="AS-PERIM-013"):
        project_landscape([claim], _demo_facts())


def test_a_claim_that_is_not_an_object_is_a_landscape_error():
    with pytest.raises(LandscapeError, match="claim #2"):
        project_landscape([_demo_claims()[0], 7], _demo_facts())


def test_a_claim_without_an_id_is_named_by_its_position():
    claim = _claim("AS-PERIM-001", _pending_repo(), ["f#85db56d4"])
    del claim["id"]
    del claim["asset"]

    with pytest.raises(LandscapeError, match="claim #1"):
        project_landscape([claim], _demo_facts())


def test_the_schema_errors_of_the_projection_are_in_the_message():
    claim = _claim("AS-PERIM-013", {"section": "repos", "id": "x", "access": "pending"}, ["f#85db56d4"])

    with pytest.raises(LandscapeError) as caught:
        project_landscape([claim], _demo_facts())

    assert "'url' is a required property" in str(caught.value)
    assert "AS-PERIM-013" in str(caught.value)


def test_an_out_of_scope_evidence_missing_from_the_facts_is_still_emitted():
    claim = _claim("AS-PERIM-001", {"section": "out_of_scope", "id": "x", "reason": "r"}, ["f#0badf00d"])

    document = project_landscape([claim], {"f#85db56d4": _demo_facts()["f#85db56d4"]})

    assert document["perimeter"]["out_of_scope"] == [{"id": "x", "reason": "r", "evidence": "f#0badf00d"}]


def test_facts_of_an_unexpected_shape_are_ignored_and_do_not_raise():
    facts = {"f#00000001": "not a fact", "f#00000002": {"source_file": 7, "extractor": 7}, "f#00000003": {}}
    cited = ["f#00000001", "f#00000002", "f#00000003", "f#00000009"]  # the last one is not in the facts at all
    claims = [_claim("AS-PERIM-001", _pending_repo(), cited, CENSUS_DOCUMENT)]

    perimeter = project_landscape(claims, facts)["perimeter"]

    assert perimeter["discovery_mode"] == "degraded-3"
    assert "access_evidence" not in perimeter["repos"][0]


@pytest.mark.parametrize("field", ["owner", "blocker", "url"])
def test_a_string_that_cannot_be_encoded_in_utf8_is_refused_and_names_the_claim(field):
    claim = _claim("AS-PERIM-031", _pending_repo(**{field: "bad \ud800 text"}), ["f#85db56d4"])

    with pytest.raises(LandscapeError, match="AS-PERIM-031"):
        project_landscape([claim], _demo_facts())


def test_a_declared_by_string_that_cannot_be_encoded_is_refused_and_names_the_claim():
    claim = _claim("AS-PERIM-032", _pending_repo(), ["f#85db56d4"], {**NERI, "role": "x\udfff"})

    with pytest.raises(LandscapeError, match="AS-PERIM-032"):
        project_landscape([claim], _demo_facts())


# ---------------------------------------------------------------------------
# dump_landscape
# ---------------------------------------------------------------------------


def test_dump_is_deterministic_lf_and_ends_with_one_newline():
    document = project_landscape(_demo_claims(), _demo_facts())

    first = dump_landscape(document)

    assert first == dump_landscape(document)
    assert first.encode("utf-8") == dump_landscape(json.loads(json.dumps(document))).encode("utf-8")
    assert "\r" not in first
    assert first.endswith("\n")
    assert not first.endswith("\n\n")
    assert first.startswith("perimeter:\n")


def test_every_string_is_emitted_between_double_quotes_and_booleans_are_not():
    text = dump_landscape(project_landscape(_demo_claims(), _demo_facts()))

    assert '  discovery_mode: "interview"\n' in text
    assert '      access: "granted"\n' in text
    assert "      probe_allowed: false\n" in text


@pytest.mark.parametrize("identifier", ["yes", "no", "null", "true", "False", "~", "1234567", "2026-11-21", "1e3", "0x1F"])
def test_an_id_that_looks_like_another_scalar_stays_a_string(identifier):
    document = _document(repos=[{"id": identifier, "access": "pending", "url": identifier}])

    assert _reload(dump_landscape(document)) == document


def test_text_with_colons_and_hashes_survives_the_round_trip():
    blocker = "a: b # c - [d] {e} 'f' \"g\" \\h | > ! & * ? , %"
    document = _document(
        databases=[{"id": "db: one", "access": "pending", "blocker": blocker, "owner": "#team: dba"}]
    )

    assert _reload(dump_landscape(document)) == document


@pytest.mark.parametrize(
    "character",
    [
        "\u0085", "\u007f", "\u009f", "\u0080", "\u2028", "\u2029", "\ufffe", "\uffff", "\ufeff",
        "\U0001f600", "\U0010ffff", "\t", "\n", "\r", "\x00", "\x1b", "\"", "'", "\\",
    ],
    ids=ascii,
)
def test_special_characters_survive_the_round_trip_through_the_validator_loader(character):
    value = f"before{character}after{character}"
    document = _document(repos=[{"id": "x", "access": "pending", "url": "u", "owner": value, "blocker": value}])

    text = dump_landscape(document)

    assert _reload(text) == document


def test_special_characters_survive_the_projection_too():
    value = "a\u0085b\u007fc\u009fd\u2028e\ufffef \U0001f600\t'\"\\"
    claim = _claim("AS-PERIM-001", _pending_repo(owner=value, blocker=value), ["f#85db56d4"])

    document = project_landscape([claim], _demo_facts())

    assert _reload(dump_landscape(document)) == document
    assert document["perimeter"]["repos"][0]["owner"] == value


def test_dump_refuses_a_string_that_cannot_be_encoded():
    document = _document(repos=[{"id": "x", "access": "pending", "url": "bad \ud800"}])

    with pytest.raises(LandscapeError, match="UTF-8"):
        dump_landscape(document)


@pytest.mark.parametrize(
    "document",
    [
        7,
        {},
        {"perimeter": 7},
        {"perimeter": {"unknown": "x"}},
        {"other": {}, "perimeter": {}},
        _document(repos=7),
        _document(repos=[7]),
        _document(repos=[{"id": 7}]),
        _document(repos=[{"id": "x", "surprise": "y"}]),
        _document(repos=[{"id": "x", "probe_allowed": 1}]),
        _document(repos=[{"id": "x", "owner": None}]),
        _document(declared_by=7),
        _document(declared_by={"kind": "person", "shoe_size": "42"}),
    ],
)
def test_dump_refuses_a_document_that_is_not_a_landscape(document):
    with pytest.raises(LandscapeError):
        dump_landscape(document)


def test_dump_always_emits_repos_even_when_empty_and_omits_the_other_empty_sections():
    text = dump_landscape(_document(databases=[], interfaces=[], batch=[], out_of_scope=[]))

    assert text == (
        "perimeter:\n"
        '  discovery_mode: "interview"\n'
        '  revalidated_at: "2026-11-21"\n'
        "  declared_by:\n"
        '    kind: "person"\n'
        '    role: "tech-lead"\n'
        '    date: "2026-11-21"\n'
        "  repos: []\n"
    )
    without_repos = {"perimeter": {k: v for k, v in _document()["perimeter"].items() if k != "repos"}}
    assert dump_landscape(without_repos) == text


def test_dump_output_for_a_small_document_is_exactly_this():
    document = _document(
        repos=[{"url": "../a", "access": "pending", "id": "a", "probe_allowed": False}],
        out_of_scope=[{"evidence": "f#c8dc2739", "reason": "other vendor", "id": "magazzino"}],
    )

    assert dump_landscape(document) == (
        "perimeter:\n"
        '  discovery_mode: "interview"\n'
        '  revalidated_at: "2026-11-21"\n'
        "  declared_by:\n"
        '    kind: "person"\n'
        '    role: "tech-lead"\n'
        '    date: "2026-11-21"\n'
        "  repos:\n"
        '    - id: "a"\n'
        '      access: "pending"\n'
        "      probe_allowed: false\n"
        '      url: "../a"\n'
        "  out_of_scope:\n"
        '    - id: "magazzino"\n'
        '      reason: "other vendor"\n'
        '      evidence: "f#c8dc2739"\n'
    )


# ---------------------------------------------------------------------------
# key order = property order of landscape.schema.json (R03-24)
# ---------------------------------------------------------------------------


def test_the_key_orders_in_the_code_are_the_property_orders_of_the_schema():
    perimeter = load_schema("landscape")["properties"]["perimeter"]

    assert PERIMETER_SECTIONS == ("repos", "databases", "interfaces", "batch", "out_of_scope")
    assert list(PERIMETER_KEYS) == list(perimeter["properties"])
    assert list(DECLARED_BY_KEYS) == list(perimeter["properties"]["declared_by"]["properties"])
    assert set(SECTION_KEYS) == set(PERIMETER_SECTIONS)
    for section in PERIMETER_SECTIONS:
        schema_order = list(perimeter["properties"][section]["items"]["properties"])
        assert list(SECTION_KEYS[section]) == schema_order, section


def test_the_emitter_writes_the_keys_in_the_order_of_the_schema():
    perimeter_schema = load_schema("landscape")["properties"]["perimeter"]["properties"]
    sections = {
        section: [{key: ("inbound" if key == "direction" else "x") for key in reversed(SECTION_KEYS[section])}]
        for section in PERIMETER_SECTIONS
    }
    for item in sections["repos"] + sections["databases"] + sections["interfaces"] + sections["batch"]:
        item["probe_allowed"] = True
    declared_by = {key: "x" for key in reversed(DECLARED_BY_KEYS)}
    document = {"perimeter": {key: "x" for key in reversed(PERIMETER_KEYS)}}
    document["perimeter"].update(sections)
    document["perimeter"]["declared_by"] = declared_by

    reloaded = _reload(dump_landscape(document))["perimeter"]

    assert list(reloaded) == list(perimeter_schema)
    assert list(reloaded["declared_by"]) == list(perimeter_schema["declared_by"]["properties"])
    for section in PERIMETER_SECTIONS:
        assert list(reloaded[section][0]) == list(perimeter_schema[section]["items"]["properties"]), section


def test_the_projection_of_the_demo_is_emitted_in_schema_order():
    text = dump_landscape(project_landscape(_demo_claims(), _demo_facts()))
    reloaded = _reload(text)["perimeter"]
    perimeter_schema = load_schema("landscape")["properties"]["perimeter"]["properties"]

    assert list(reloaded) == list(perimeter_schema)
    for section in PERIMETER_SECTIONS:
        allowed = list(perimeter_schema[section]["items"]["properties"])
        for item in reloaded[section]:
            assert list(item) == [key for key in allowed if key in item], section


# ---------------------------------------------------------------------------
# stale_reason
# ---------------------------------------------------------------------------


def test_stale_reason_is_none_for_the_exact_render_and_for_its_other_line_ends():
    claims, facts = _demo_claims(), _demo_facts()
    text = render_landscape_text(claims, facts)

    assert text == dump_landscape(project_landscape(claims, facts))
    assert stale_reason(text, claims, facts) is None
    assert stale_reason(text.replace("\n", "\r\n"), claims, facts) is None
    assert stale_reason(text.replace("\n", "\r"), claims, facts) is None


def test_stale_reason_says_where_the_text_differs():
    claims, facts = _demo_claims(), _demo_facts()
    text = render_landscape_text(claims, facts)

    reason = stale_reason(text.replace("team-dba", "team-other"), claims, facts)

    assert reason is not None
    assert "render of the perimeter claims" in reason
    assert "line" in reason
    assert stale_reason(text + "# a hand-written comment\n", claims, facts) is not None
    assert stale_reason(text.rstrip("\n"), claims, facts) is not None
    assert stale_reason("", claims, facts) is not None


def test_stale_reason_takes_a_generator_of_claims():
    claims, facts = _demo_claims(), _demo_facts()
    text = render_landscape_text(claims, facts)

    assert stale_reason(text, (claim for claim in claims), facts) is None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda claim: claim.pop("asset"),
        lambda claim: claim.update(asset=7),
    ],
    ids=["without asset", "asset 7"],
)
def test_stale_reason_reports_a_claim_that_cannot_be_rendered_and_never_raises(mutate):
    claim = _claim("AS-PERIM-001", _pending_repo(), ["f#85db56d4"])
    mutate(claim)

    reason = stale_reason("perimeter: {}\n", [claim], _demo_facts())

    assert reason is not None
    assert reason.startswith(CANNOT_RENDER + ": ")
    assert "AS-PERIM-001" in reason


def test_stale_reason_reports_a_granted_asset_without_an_authorization_fact():
    claims = [_claim("AS-PERIM-001", _granted_repo(), ["f#85db56d4"])]

    reason = stale_reason("perimeter: {}\n", claims, _demo_facts())

    assert reason is not None
    assert reason.startswith(CANNOT_RENDER + ": ")
    assert "of-legacy" in reason


def test_the_authorizations_prefix_is_the_one_of_the_validator():
    assert AUTHORIZATIONS_PREFIX == asis_rules.AUTHORIZATIONS_DIR + "/"


# ---------------------------------------------------------------------------
# the rule LANDSCAPE_STALE on a project on disk
# ---------------------------------------------------------------------------


def _facts_of(root: Path) -> dict[str, dict]:
    rows = [json.loads(line) for line in _read_text(root / EVIDENCE).splitlines() if line]
    return {row["fact_id"]: row for row in rows}


def _fixture_fact_ids(root: Path) -> tuple[str, str]:
    """``(interview fact id, authorization fact id)`` of the ``make_project`` fixture."""
    facts = _facts_of(root)
    interview = next(fid for fid, fact in facts.items() if "/interviews/" in fact["source_file"])
    authorization = next(fid for fid, fact in facts.items() if "/authorizations/" in fact["source_file"])
    return interview, authorization


def _append_claim(root: Path, claim: dict) -> None:
    append_lines(root / CLAIMS, [dumps_line(claim, CLAIM_KEY_ORDER)])


def _write_landscape(root: Path, text: str) -> None:
    (root / LANDSCAPE_PATH).write_bytes(text.encode("utf-8"))


def _perimeter_project(root: Path) -> tuple[list[dict], dict[str, dict]]:
    """The fixture project plus one perimeter claim for its repo; returns the last revisions and the facts.

    The landscape on disk is still the hand-written one of the fixture.
    """
    interview, authorization = _fixture_fact_ids(root)
    asset = {
        "section": "repos",
        "id": "ba-back-end",
        "url": "https://git.example.com/ba/ba-back-end.git",
        "language": "java",
        "owner": "team-ordini",
        "access": "granted",
        "probe_allowed": False,
        "commit_pin": "7f3a91c",
    }
    claim = _claim("AS-PERIM-001", asset, [interview, authorization])
    _append_claim(root, claim)
    return [claim], _facts_of(root)


def _codes(root: Path) -> list[tuple[str, str]]:
    return [(violation.code, violation.where) for violation in check_project(root)]


def test_a_hand_written_landscape_is_stale_when_a_perimeter_claim_exists(make_project):
    claims, facts = _perimeter_project(make_project)
    refresh_manifest(make_project)

    found = [v for v in check_project(make_project) if v.code == LANDSCAPE_STALE]

    assert [(v.code, v.where) for v in found] == [(LANDSCAPE_STALE, "as-is/discovery/landscape.yaml")]
    assert LANDSCAPE_PATH == "as-is/discovery/landscape.yaml"
    assert "render of the perimeter claims" in found[0].message


def test_a_landscape_equal_to_the_render_is_not_stale(make_project):
    claims, facts = _perimeter_project(make_project)
    _write_landscape(make_project, render_landscape_text(claims, facts))
    refresh_manifest(make_project)

    assert check_project(make_project) == []


def test_the_render_of_a_projection_never_breaks_the_authorization_rule(make_project):
    claims, facts = _perimeter_project(make_project)
    _write_landscape(make_project, render_landscape_text(claims, facts))
    refresh_manifest(make_project)

    codes = {violation.code for violation in check_project(make_project)}

    assert asis_rules.ACCESS_EVIDENCE_NOT_AUTHORIZATION not in codes
    assert asis_rules.FACT_UNKNOWN not in codes
    assert codes == set()


def test_a_landscape_with_crlf_line_ends_is_not_stale(make_project):
    claims, facts = _perimeter_project(make_project)
    _write_landscape(make_project, render_landscape_text(claims, facts).replace("\n", "\r\n"))
    refresh_manifest(make_project)

    assert check_project(make_project) == []


def test_a_landscape_edited_by_hand_after_the_render_is_stale(make_project):
    claims, facts = _perimeter_project(make_project)
    _write_landscape(make_project, render_landscape_text(claims, facts).replace("team-ordini", "team-altro"))
    refresh_manifest(make_project)

    assert _codes(make_project) == [(LANDSCAPE_STALE, LANDSCAPE_PATH)]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda claim: claim.pop("asset"),
        lambda claim: claim.update(asset=7),
    ],
    ids=["without asset", "asset 7"],
)
def test_a_perimeter_claim_that_cannot_be_rendered_is_a_stale_violation_with_the_reason(make_project, mutate):
    interview, _ = _fixture_fact_ids(make_project)
    claim = _claim("AS-PERIM-001", _pending_repo(), [interview])
    mutate(claim)
    _append_claim(make_project, claim)
    refresh_manifest(make_project)

    found = [v for v in check_project(make_project) if v.code == LANDSCAPE_STALE]

    assert len(found) == 1
    assert found[0].where == LANDSCAPE_PATH
    assert found[0].message.startswith(CANNOT_RENDER + ": ")


def test_a_granted_perimeter_claim_without_an_authorization_fact_is_a_stale_violation(make_project):
    interview, _ = _fixture_fact_ids(make_project)
    _append_claim(make_project, _claim("AS-PERIM-001", _granted_repo(), [interview]))
    refresh_manifest(make_project)

    found = [v for v in check_project(make_project) if v.code == LANDSCAPE_STALE]

    assert len(found) == 1
    assert found[0].message.startswith(CANNOT_RENDER + ": ")
    assert "of-legacy" in found[0].message


def test_the_demo_has_no_perimeter_claim_and_validates_ok():
    assert check_project(DEMO_SPECS) == []


def test_a_project_without_a_landscape_reports_only_the_missing_file(make_project):
    _perimeter_project(make_project)
    refresh_manifest(make_project)
    (make_project / LANDSCAPE_PATH).unlink()

    assert _codes(make_project) == [(asis_rules.MISSING_FILE, LANDSCAPE_PATH)]


def test_a_project_with_unreadable_evidence_does_not_add_a_stale_violation(make_project):
    _perimeter_project(make_project)
    refresh_manifest(make_project)
    (make_project / EVIDENCE).write_bytes(b"\xff\xfe not utf-8\n")

    codes = {violation.code for violation in check_project(make_project)}

    assert asis_rules.JSON in codes
    assert LANDSCAPE_STALE not in codes


def test_a_project_without_any_perimeter_claim_is_never_stale(make_project):
    _write_landscape(make_project, "perimeter:\n  not: even a landscape\n")

    assert LANDSCAPE_STALE not in {violation.code for violation in check_project(make_project)}
