"""Plan 03, Task 10 - the deterministic renders of phase 0: landscape, assessment, risks.

``render_assessment`` and ``render_risks`` are pure functions of the last revisions of the claims and of the
evidence facts; ``render_discovery`` reads the project, writes the files that changed (and only those) and
refreshes the manifest with the ``card_hashes`` of the renders. No model, no clock. The demo project of the
plugin is built with ``build_demo.build`` into a temporary folder and copied for each test, never read from
``examples/`` for writing (R03-69).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from sdlc_asis import discovery_render
from sdlc_asis.discovery_landscape import dump_landscape, project_landscape
from sdlc_asis.discovery_render import (
    ASSESSMENT,
    ASSESSMENT_EN,
    RENDER_PROMPT_VERSION,
    RISKS,
    render_assessment,
    render_discovery,
    render_risks,
)
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.rules import CLAIMS_PATH, EVIDENCE_PATH, LANDSCAPE_PATH, MANIFEST_PATH, check_project
from sdlc_asis.scan import ScanRefused
from sdlc_asis.schemas import validate_document
from sdlc_asis.spans import file_sha256, normalize_text
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, card_hash, dumps_line

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DATASET = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"
DEMO_ASIS = DATASET / "specs" / "as-is"
SDLC_LOCAL = ".sdlc-local.json"
PIN = "11c42e5c51b73770ab26d39bc08ffcb94642c618"
FOUR_RENDERS = [LANDSCAPE_PATH, ASSESSMENT, ASSESSMENT_EN, RISKS]
INTERVIEW_GALLI = "as-is/discovery/interviews/2026-11-21-tech-lead-galli.md"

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
CENSUS_DOCUMENT = {"kind": "document", "title": "Census acme", "doc_date": "2026-12-01", "slug": "census-acme"}


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def _demo_claims() -> list[dict]:
    rows, _ = read_jsonl(DEMO_ASIS / "claims.jsonl")
    return sorted(project_last_rev(rows).values(), key=lambda claim: claim["id"])


def _demo_facts() -> dict[str, dict]:
    rows, _ = read_jsonl(DEMO_ASIS / "evidence.ndjson")
    return {row.data["fact_id"]: row.data for row in rows}


def _claim(claim_id: str, topic: str = "architecture", fact: str = "f#85db56d4", **extra: object) -> dict:
    return {
        "id": claim_id,
        "rev": 1,
        "statement": f"statement of {claim_id}",
        "kind": "declared",
        "status": "declared",
        "evidence": [fact],
        "scope": {"modules": ["ordini"]},
        "topic": topic,
        "declared_by": NERI,
        **extra,
    }


def _perimeter_claim(claim_id: str, asset: dict, evidence: list[str], declared_by: dict = NERI) -> dict:
    return _claim(claim_id, "perimeter", evidence[0], evidence=evidence, scope={}, declared_by=declared_by, asset=asset)


def _repo_claim() -> dict:
    asset = {
        "section": "repos", "id": "of-legacy", "url": "../of-legacy", "language": "java",
        "owner": "team-ordini-fatturazione", "access": "granted", "probe_allowed": False, "commit_pin": PIN,
    }
    return _perimeter_claim("AS-PERIM-001", asset, ["f#85db56d4", "f#d209a361"])


def _database_claim() -> dict:
    asset = {
        "section": "databases", "id": "OF_ORA", "engine": "oracle", "env": "produzione",
        "owner": "team-dba", "access": "pending", "probe_allowed": False,
        "blocker": "The read-only account on the Oracle catalogue has not been released yet.",
    }
    return _perimeter_claim("AS-PERIM-002", asset, ["f#2756068b"], GALLI)


def _census_claim() -> dict:
    asset = {"section": "repos", "id": "billing", "url": "https://git.example/billing.git",
             "owner": "unknown", "access": "unknown", "probe_allowed": False}
    return _perimeter_claim("AS-PERIM-003", asset, ["f#c3a00001"], CENSUS_DOCUMENT)


def _census_fact() -> dict:
    return {
        "fact_id": "f#c3a00001", "source_file": "as-is/discovery/sources/census-acme.md", "locator": "L5",
        "span_sha256": "0" * 64, "extractor": "census", "extractor_version": "1", "method": "static-read",
        "confidence": 0.3, "human_verified": False,
    }


def _jsonl(rows: list[dict]) -> bytes:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")


def _bare_project(root: Path, claims: list[dict], facts: list[dict]) -> Path:
    """A project folder with just a ledger: no landscape, no manifest."""
    (root / "as-is").mkdir(parents=True)
    (root / CLAIMS_PATH).write_bytes(_jsonl(claims))
    (root / EVIDENCE_PATH).write_bytes(_jsonl(facts))
    return root


def _add_claims(root: Path, *claims: dict) -> None:
    append_lines(root / CLAIMS_PATH, [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])


def _manifest(root: Path) -> dict:
    return json.loads((root / MANIFEST_PATH).read_bytes().decode("utf-8"))


def _text(root: Path, rel: str) -> str:
    return normalize_text((root / rel).read_bytes())


def _snapshot(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def _line_of(text: str, claim_id: str) -> str:
    return next(line for line in text.splitlines() if f"| {claim_id} |" in line)


def _load_build_demo():
    """``build_demo.py`` loaded by path, with no ``__pycache__`` left inside the dataset (R03-69)."""
    spec = importlib.util.spec_from_file_location("build_demo_for_discovery_render", DATASET / "build_demo.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


@pytest.fixture(scope="module")
def built_demo(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("built-demo") / "out"
    _load_build_demo().build(out)
    return out


@pytest.fixture
def demo(built_demo: Path, tmp_path: Path) -> Path:
    """``of-specs`` of a fresh copy of the built demo (``of-legacy`` beside it, as the validator expects)."""
    shutil.copytree(built_demo / "of-legacy", tmp_path / "of-legacy")
    shutil.copytree(built_demo / "of-specs", tmp_path / "of-specs")
    return tmp_path / "of-specs"


# ---------------------------------------------------------------------------
# risks.md
# ---------------------------------------------------------------------------


def test_risks_names_the_declared_risk_with_the_anchor_of_its_first_fact():
    text = render_risks(_demo_claims(), _demo_facts())

    assert text.startswith("# Declared risks\n")
    assert f"{INTERVIEW_GALLI}:L19" in _line_of(text, "AS-RISK-001")
    assert "Con una partita IVA vuota il batch notturno si ferma." in _line_of(text, "AS-RISK-001")


def test_risks_row_carries_status_kind_confidence_and_attribution():
    row = _line_of(render_risks(_demo_claims(), _demo_facts()), "AS-RISK-001")

    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[2:6] == ["declared", "declared", "0.70", "Sara Galli (tech-lead), 2026-11-21"]


def test_the_confidence_and_the_anchor_are_those_of_the_first_fact_of_the_claim():
    risk = next(claim for claim in _demo_claims() if claim["id"] == "AS-RISK-001")
    two_facts = {**risk, "evidence": ["f#2756068b", "f#85db56d4"]}  # 0.7 first, 0.9 last
    reversed_facts = {**risk, "evidence": ["f#85db56d4", "f#2756068b"]}

    first = _line_of(render_risks([two_facts], _demo_facts()), "AS-RISK-001")
    last = _line_of(render_risks([reversed_facts], _demo_facts()), "AS-RISK-001")

    assert "| 0.70 |" in first and f"{INTERVIEW_GALLI}:L19" in first
    assert "| 0.90 |" in last and "2026-11-20-architetto-neri.md:L16" in last


def test_the_risks_render_does_not_resolve_the_facts_of_other_topics():
    broken = _claim("AS-ARCH-070", "architecture", "f#deadbeef")  # its fact is missing: a matter for the assessment

    assert render_risks([broken, *_demo_claims()], _demo_facts()) == render_risks(_demo_claims(), _demo_facts())


def test_risks_lists_only_declared_risk_claims():
    text = render_risks(_demo_claims(), _demo_facts())

    assert "AS-ARCH-001" not in text and "AS-HIST-001" not in text and "AS-ARCH-005" not in text


def test_a_gap_claim_of_topic_risk_goes_to_the_gaps_section_not_to_the_rows():
    gap = _claim("AS-RISK-009", "risk", "f#61e89d91", status="gap", statement="nobody could answer")
    text = render_risks([*_demo_claims(), gap], _demo_facts())

    rows, gaps = text.split("\n## Gaps\n")
    assert "AS-RISK-009" not in rows and "AS-RISK-001" in rows
    assert "AS-RISK-009" in gaps and "nobody could answer" in gaps
    assert "as-is/discovery/questionnaire-B01.md:L13" in gaps
    assert "AS-RISK-001" not in gaps


def test_risks_without_risks_says_so_and_still_has_the_gaps_section():
    text = render_risks([_claim("AS-ARCH-001")], _demo_facts())

    assert "No declared risks." in text
    assert "\n## Gaps\n" in text and "No gaps." in text


def test_a_risk_claim_that_is_not_declared_kind_is_not_a_declared_risk():
    claim = {**_claim("AS-RISK-007", "risk"), "kind": "design-recovery"}
    for key in ("topic", "declared_by"):
        del claim[key]

    assert "AS-RISK-007" not in render_risks([claim], _demo_facts())


# ---------------------------------------------------------------------------
# assessment.md
# ---------------------------------------------------------------------------


def _assessment(language: str = "it", mode: str | None = "interview", revalidated_at: str | None = "2026-11-21") -> str:
    return render_assessment(
        _demo_claims(), _demo_facts(), language=language, mode=mode, revalidated_at=revalidated_at
    )


def test_assessment_it_shows_conflict_group_gap_and_document_date():
    text = _assessment()

    assert text.startswith("# Assessment della fase 0 (AS-IS MAP)\n")
    assert "cg#fk-dichiarate: AS-ARCH-003, AS-ARCH-004" in text
    assert "AS-ARCH-005" in text
    assert "2017-03-14" in text


def test_assessment_row_shows_status_kind_confidence_and_attribution():
    text = _assessment()

    assert _line_of(text, "AS-ARCH-001") == (
        "| AS-ARCH-001 | Il cuore del sistema è il modulo Ordini. | declared | declared | 0.90 "
        "| Paolo Neri (solution-architect), 2026-11-20 |"
    )
    assert _line_of(text, "AS-HIST-001") == (
        "| AS-HIST-001 | L'esportazione fatture gira alle 02:00. | declared | declared | 0.30 "
        "| documento: Runbook: esportazione fatture, 2017-03-14 |"
    )


def test_assessment_has_one_table_per_topic_in_a_fixed_order():
    text = _assessment()

    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert headings == ["## Architettura", "## Criticità", "## Rischi", "## Gruppi di conflitto", "## Gap"]
    assert text.count("| id | statement | status | kind | confidence | attribuzione |") == 3


def test_assessment_counts_declared_unverified_and_gap_like_the_manifest():
    text = _assessment()

    assert "- Claim dichiarati: 7\n" in text
    assert "- Non verificati: 6\n" in text
    assert "- Gap: 1\n" in text


def test_assessment_shows_the_mode_and_the_revalidation_date():
    text = _assessment()

    assert "- Modalità: `interview`\n" in text
    assert "- Perimetro rivalidato il: 2026-11-21\n" in text


def test_assessment_gap_table_names_the_anchor_of_the_question():
    gaps = _assessment().split("\n## Gap\n")[1]

    assert "AS-ARCH-005" in gaps and "as-is/discovery/questionnaire-B01.md:L13" in gaps


def test_assessment_without_a_perimeter_says_so_and_omits_the_date():
    text = _assessment(mode=None, revalidated_at=None)

    assert "- Modalità: perimetro non ancora raccolto\n" in text
    assert "rivalidato" not in text


@pytest.mark.parametrize(
    ("language", "banner"),
    [("it", "COPERTURA RIDOTTA"), ("en", "REDUCED COVERAGE")],
)
def test_degraded_mode_puts_the_banner_right_after_the_title(language: str, banner: str):
    lines = _assessment(language, mode="degraded-3").splitlines()

    assert lines[0].startswith("# ")
    assert banner in lines[1] and lines[1].startswith("> ")


@pytest.mark.parametrize("language", ["it", "en"])
@pytest.mark.parametrize("mode", ["interview", "legacy-doc", None])
def test_no_banner_outside_the_degraded_mode(language: str, mode: str | None):
    assert "COPERTURA RIDOTTA" not in _assessment(language, mode)
    assert "REDUCED COVERAGE" not in _assessment(language, mode)


def test_assessment_en_is_in_english():
    text = _assessment("en")

    assert text.startswith("# Assessment of phase 0 (AS-IS MAP)\n")
    assert "- Declared claims: 7\n" in text
    assert "- Mode: `interview`\n" in text
    assert "| id | statement | status | kind | confidence | attribution |" in text
    assert "document: Runbook: esportazione fatture, 2017-03-14" in text
    assert "Architettura" not in text and "documento" not in text


@pytest.mark.parametrize("language", ["it", "en"])
def test_the_same_input_gives_the_same_bytes_whatever_the_order(language: str):
    claims = _demo_claims()

    first = render_assessment(claims, _demo_facts(), language=language, mode="interview")
    second = render_assessment(list(reversed(claims)), _demo_facts(), language=language, mode="interview")

    assert first == second == _assessment(language, revalidated_at=None)
    assert render_risks(claims, _demo_facts()) == render_risks(list(reversed(claims)), _demo_facts())


def test_a_render_uses_lf_and_ends_with_one_newline():
    for text in (_assessment(), _assessment("en"), render_risks(_demo_claims(), _demo_facts())):
        assert "\r" not in text
        assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("language", ["fr", "", "IT"])
def test_an_unsupported_language_is_refused_by_the_key_name(language: str):
    with pytest.raises(ValueError, match="interaction_language"):
        render_assessment(_demo_claims(), _demo_facts(), language=language, mode=None)


def test_a_table_cell_cannot_break_the_table():
    claim = _claim("AS-ARCH-050", statement="left | right\nsecond line")
    row = _line_of(render_assessment([claim], _demo_facts(), language="en", mode=None), "AS-ARCH-050")

    assert "left \\| right second line" in row
    assert len(row.replace("\\|", "").split("|")) == 8  # six cells between the outer pipes


def test_a_refuted_claim_is_shown_with_its_status():
    claim = {**_claim("AS-ARCH-051"), "status": "refuted"}
    text = render_assessment([claim], _demo_facts(), language="en", mode=None)

    assert "| refuted |" in _line_of(text, "AS-ARCH-051")
    assert "- Declared claims: 1\n" in text and "- Unverified: 0\n" in text


def test_only_declared_claims_are_rendered_and_the_others_need_no_fact():
    other = {"id": "AS-BE-001", "rev": 1, "statement": "x", "kind": "design-recovery", "status": "inferred",
             "evidence": ["f#00000000"], "scope": {"modules": ["ordini"]}}
    with_other = render_assessment([*_demo_claims(), other], _demo_facts(), language="it", mode=None)

    assert "AS-BE-001" not in with_other
    assert with_other == render_assessment(_demo_claims(), _demo_facts(), language="it", mode=None)


@pytest.mark.parametrize("render", ["assessment", "risks"])
def test_a_missing_fact_is_refused_naming_the_claim_and_the_fact(render: str):
    claim = _claim("AS-RISK-040", "risk", "f#deadbeef")
    call = (
        (lambda: render_assessment([claim], {}, language="en", mode=None))
        if render == "assessment" else (lambda: render_risks([claim], {}))
    )

    with pytest.raises(ValueError, match=r"AS-RISK-040.*f#deadbeef"):
        call()


def test_a_claim_without_evidence_is_refused_naming_it():
    with pytest.raises(ValueError, match="AS-ARCH-052"):
        render_assessment([_claim("AS-ARCH-052", evidence=[])], _demo_facts(), language="en", mode=None)


def test_an_unknown_topic_is_refused_naming_the_claim():
    with pytest.raises(ValueError, match="AS-ARCH-053.*topic"):
        render_assessment([_claim("AS-ARCH-053", "weather")], _demo_facts(), language="en", mode=None)


def test_a_claim_with_a_malformed_attribution_is_refused_naming_it():
    claim = _claim("AS-ARCH-054", declared_by={"kind": "person", "role": "x"})

    with pytest.raises(ValueError, match="AS-ARCH-054.*declared_by"):
        render_assessment([claim], _demo_facts(), language="en", mode=None)


def test_the_render_module_reads_no_clock():
    source = Path(discovery_render.__file__).read_text(encoding="utf-8")

    for needle in ("import datetime", "from datetime", "import time", "today()", "now()"):
        assert needle not in source


# ---------------------------------------------------------------------------
# render_discovery on the demo (Review Focus 3)
# ---------------------------------------------------------------------------


def test_the_demo_keeps_its_hand_written_landscape_and_gets_the_three_renders(demo: Path):
    landscape_before = (demo / LANDSCAPE_PATH).read_bytes()

    written = render_discovery(demo)

    assert (demo / LANDSCAPE_PATH).read_bytes() == landscape_before
    assert written == [ASSESSMENT, ASSESSMENT_EN, RISKS, MANIFEST_PATH]
    claims, facts = _demo_claims(), _demo_facts()
    assert _text(demo, ASSESSMENT) == render_assessment(
        claims, facts, language="it", mode="interview", revalidated_at="2026-11-21"
    )
    assert _text(demo, ASSESSMENT_EN) == render_assessment(
        claims, facts, language="en", mode="interview", revalidated_at="2026-11-21"
    )
    assert _text(demo, RISKS) == render_risks(claims, facts)
    assert check_project(demo) == []  # LANDSCAPE_SHA_MISMATCH and LANDSCAPE_STALE included


def test_the_manifest_of_the_demo_records_the_three_renders_and_no_landscape_hash(demo: Path):
    manifest_before = _manifest(demo)

    render_discovery(demo)

    manifest = _manifest(demo)
    assert set(manifest["card_hashes"]) == {ASSESSMENT, ASSESSMENT_EN, RISKS}
    assert manifest["discovery"] == manifest_before["discovery"]
    assert manifest["repos"] == manifest_before["repos"]
    assert manifest["discovery"]["landscape_sha"] == file_sha256(demo / LANDSCAPE_PATH)


def test_the_card_hashes_follow_the_prompt_versions_of_the_ruling_r03_66(demo: Path):
    render_discovery(demo)

    hashes = _manifest(demo)["card_hashes"]
    declared = [claim for claim in _demo_claims() if claim["kind"] == "declared"]
    risks = [claim for claim in declared if claim["topic"] == "risk"]
    assert RENDER_PROMPT_VERSION == "discovery-render-1"
    assert hashes[ASSESSMENT] == card_hash(declared, "discovery-render-1:it:interview")
    assert hashes[ASSESSMENT_EN] == card_hash(declared, "discovery-render-1:en:interview")
    assert hashes[RISKS] == card_hash(risks, "discovery-render-1")


def test_the_pins_of_the_manifest_follow_the_hand_written_landscape(demo: Path):
    manifest = _manifest(demo)
    manifest["repos"] = [{"id": "of-legacy", "commit_pin": "a" * 40}]
    (demo / MANIFEST_PATH).write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    assert {violation.code for violation in check_project(demo)} == {"MANIFEST_PIN_MISMATCH"}

    render_discovery(demo)

    assert _manifest(demo)["repos"] == [{"id": "of-legacy", "commit_pin": PIN}]
    assert check_project(demo) == []


def test_a_hand_written_landscape_without_a_repo_list_does_not_break_the_render(demo: Path):
    (demo / LANDSCAPE_PATH).write_bytes(b"perimeter:\n  discovery_mode: interview\n  repos:\n")

    render_discovery(demo)

    assert "- Modalità: `interview`\n" in _text(demo, ASSESSMENT)


def test_a_hand_written_repo_without_an_id_does_not_break_the_render(demo: Path):
    (demo / LANDSCAPE_PATH).write_bytes(
        b"perimeter:\n  discovery_mode: interview\n  repos:\n    - commit_pin: abc1234\n"
    )

    render_discovery(demo)

    assert "- Modalità: `interview`\n" in _text(demo, ASSESSMENT)


def test_a_second_run_writes_nothing(demo: Path):
    render_discovery(demo)
    before = _snapshot(demo)

    assert render_discovery(demo) == []
    assert _snapshot(demo) == before


def test_a_render_in_the_other_language_follows_interaction_language(demo: Path):
    (demo / SDLC_LOCAL).write_bytes(
        _jsonl([{**json.loads((demo / SDLC_LOCAL).read_bytes()), "interaction_language": "en"}])
    )

    render_discovery(demo)

    assert (demo / ASSESSMENT).read_bytes() == (demo / ASSESSMENT_EN).read_bytes()
    assert _text(demo, ASSESSMENT).startswith("# Assessment of phase 0")
    hashes = _manifest(demo)["card_hashes"]
    assert hashes[ASSESSMENT] == hashes[ASSESSMENT_EN]


def test_an_unsupported_interaction_language_refuses_the_render_and_writes_nothing(demo: Path):
    config = json.loads((demo / SDLC_LOCAL).read_bytes())
    (demo / SDLC_LOCAL).write_bytes(_jsonl([{**config, "interaction_language": "fr"}]))
    before = _snapshot(demo)

    with pytest.raises(ScanRefused, match="interaction_language"):
        render_discovery(demo)

    assert _snapshot(demo) == before


def test_only_the_renders_whose_claims_changed_are_rewritten(demo: Path):
    render_discovery(demo)
    hashes_before = _manifest(demo)["card_hashes"]
    architecture = next(claim for claim in _demo_claims() if claim["id"] == "AS-ARCH-001")
    _add_claims(demo, {**architecture, "rev": 2, "statement": "Il cuore del sistema è Ordini."})

    written = render_discovery(demo)

    assert written == [ASSESSMENT, ASSESSMENT_EN, MANIFEST_PATH]
    hashes = _manifest(demo)["card_hashes"]
    assert hashes[RISKS] == hashes_before[RISKS]
    assert hashes[ASSESSMENT] != hashes_before[ASSESSMENT]
    assert "Il cuore del sistema è Ordini." in _text(demo, ASSESSMENT)


def test_a_checkout_that_turned_lf_into_crlf_changed_nothing(demo: Path):
    render_discovery(demo)
    crlf = (demo / ASSESSMENT).read_bytes().replace(b"\n", b"\r\n")
    (demo / ASSESSMENT).write_bytes(crlf)

    assert ASSESSMENT not in render_discovery(demo)
    assert (demo / ASSESSMENT).read_bytes() == crlf


def test_the_render_files_are_written_with_lf_only(demo: Path):
    render_discovery(demo)

    for rel in (ASSESSMENT, ASSESSMENT_EN, RISKS):
        assert b"\r" not in (demo / rel).read_bytes()


# ---------------------------------------------------------------------------
# render_discovery with perimeter claims
# ---------------------------------------------------------------------------


def _demo_without_landscape(demo: Path, *claims: dict) -> Path:
    (demo / LANDSCAPE_PATH).unlink()
    (demo / MANIFEST_PATH).unlink()
    _add_claims(demo, *claims)
    return demo


def test_perimeter_claims_without_a_landscape_write_it_and_refresh_the_manifest(demo: Path):
    claims = [_repo_claim(), _database_claim()]
    _demo_without_landscape(demo, *claims)

    written = render_discovery(demo)

    assert written == [LANDSCAPE_PATH, ASSESSMENT, ASSESSMENT_EN, RISKS, MANIFEST_PATH]
    document = project_landscape(claims, _demo_facts())
    assert _text(demo, LANDSCAPE_PATH) == dump_landscape(document)
    assert validate_document("landscape", document) == []
    manifest = _manifest(demo)
    assert manifest["discovery"]["landscape_sha"] == file_sha256(demo / LANDSCAPE_PATH)
    assert manifest["discovery"]["discovery_mode"] == "interview"
    assert manifest["discovery"]["declared_claims"] == 9
    assert manifest["repos"] == [{"id": "of-legacy", "commit_pin": PIN}]
    assert set(manifest["card_hashes"]) == set(FOUR_RENDERS)


def test_the_landscape_hash_is_the_one_of_the_perimeter_claims_and_the_plain_constant(demo: Path):
    claims = [_repo_claim(), _database_claim()]
    retired = {**_database_claim(), "id": "AS-PERIM-009", "status": "refuted"}
    retired["asset"] = {**retired["asset"], "id": "OLD_ORA"}
    _demo_without_landscape(demo, *claims, retired)

    render_discovery(demo)

    assert "OLD_ORA" not in _text(demo, LANDSCAPE_PATH)  # a retired asset is not rendered, nor hashed
    assert _manifest(demo)["card_hashes"][LANDSCAPE_PATH] == card_hash(claims, "discovery-render-1")


def test_the_assessment_shows_the_header_of_the_rendered_landscape(demo: Path):
    _demo_without_landscape(demo, _repo_claim(), _database_claim())

    render_discovery(demo)

    text = _text(demo, ASSESSMENT)
    assert "- Modalità: `interview`\n" in text
    assert "- Perimetro rivalidato il: 2026-11-21\n" in text  # the latest declaration date of the perimeter claims
    assert "## Perimetro" in text and "AS-PERIM-001" in text


def test_the_project_with_a_rendered_landscape_validates(demo: Path):
    _demo_without_landscape(demo, _repo_claim(), _database_claim())

    render_discovery(demo)

    assert check_project(demo) == []


def test_a_landscape_of_unpinned_repos_leaves_the_manifest_repos_empty(tmp_path: Path):
    root = _bare_project(tmp_path / "project", [_census_claim()], [_census_fact()])

    written = render_discovery(root)

    assert written == [LANDSCAPE_PATH, ASSESSMENT, ASSESSMENT_EN, RISKS, MANIFEST_PATH]
    manifest = _manifest(root)
    assert manifest["repos"] == []
    assert manifest["discovery"]["discovery_mode"] == "degraded-3"
    assert "COPERTURA RIDOTTA" in _text(root, ASSESSMENT).splitlines()[1]
    assert "REDUCED COVERAGE" in _text(root, ASSESSMENT_EN).splitlines()[1]


def _unpinned_revision_of_the_repo() -> dict:
    """The claim of ``_repo_claim`` revised to ``pending``, with no pin and no authorization (a second round)."""
    asset = {
        "section": "repos", "id": "of-legacy", "url": "../of-legacy", "owner": "unknown", "access": "pending",
        "probe_allowed": False, "blocker": "The access is being renegotiated.",
    }
    return {
        **_repo_claim(), "rev": 2, "statement": "Repo of-legacy is in the perimeter (access: pending).",
        "evidence": ["f#85db56d4"], "asset": asset,
    }


def test_a_repo_that_loses_its_pin_in_a_later_round_loses_it_in_the_manifest_too(demo: Path):
    _demo_without_landscape(demo, _repo_claim(), _database_claim())
    render_discovery(demo)
    assert _manifest(demo)["repos"] == [{"id": "of-legacy", "commit_pin": PIN}]
    _add_claims(demo, _unpinned_revision_of_the_repo())

    written = render_discovery(demo)

    assert MANIFEST_PATH in written
    assert _manifest(demo)["repos"] == []
    assert check_project(demo) == []  # no MANIFEST_PIN_MISMATCH
    assert render_discovery(demo) == []  # and a second run has nothing left to do


def test_a_pin_that_is_still_in_the_landscape_stays_in_the_manifest_when_another_repo_loses_its(demo: Path):
    other = _perimeter_claim(
        "AS-PERIM-004",
        {"section": "repos", "id": "of-web", "url": "../of-web", "owner": "team-web", "access": "granted",
         "probe_allowed": False, "commit_pin": "1234567"},
        ["f#85db56d4", "f#d209a361"],
    )
    _demo_without_landscape(demo, _repo_claim(), other)
    render_discovery(demo)
    _add_claims(demo, _unpinned_revision_of_the_repo())

    render_discovery(demo)

    assert _manifest(demo)["repos"] == [{"id": "of-web", "commit_pin": "1234567"}]
    # the demo's asis_repos names only of-legacy, so the repo set diverges; the pins agree
    assert {violation.code for violation in check_project(demo)} == {"REPO_SET_DIVERGENCE"}


def test_a_perimeter_that_cannot_be_projected_refuses_the_render_and_writes_nothing(demo: Path):
    granted_without_authorization = {**_repo_claim(), "evidence": ["f#85db56d4"]}
    _demo_without_landscape(demo, granted_without_authorization)
    before = _snapshot(demo)

    with pytest.raises(ScanRefused, match=r"the discovery render failed: .*AS-PERIM-001"):
        render_discovery(demo)

    assert _snapshot(demo) == before


# ---------------------------------------------------------------------------
# render_discovery without a landscape
# ---------------------------------------------------------------------------


def test_without_landscape_or_manifest_the_manifest_is_not_created(tmp_path: Path):
    root = _bare_project(tmp_path / "project", _demo_claims(), list(_demo_facts().values()))

    written = render_discovery(root)

    assert written == [ASSESSMENT, ASSESSMENT_EN, RISKS]
    assert not (root / MANIFEST_PATH).exists() and not (root / LANDSCAPE_PATH).exists()
    assert "- Modalità: perimetro non ancora raccolto\n" in _text(root, ASSESSMENT)
    assert "rivalidato" not in _text(root, ASSESSMENT)


def test_an_empty_project_gets_empty_renders(tmp_path: Path):
    root = _bare_project(tmp_path / "project", [], [])

    render_discovery(root)

    assert "- Claim dichiarati: 0\n" in _text(root, ASSESSMENT)
    assert "No declared risks." in _text(root, RISKS)
    assert not (root / MANIFEST_PATH).exists()


def test_a_root_that_is_not_a_folder_is_refused_and_nothing_is_created(tmp_path: Path):
    missing = tmp_path / "typo"

    with pytest.raises(ScanRefused, match="the discovery render failed: .*typo"):
        render_discovery(missing)

    assert not missing.exists()


def test_a_project_without_a_ledger_still_renders(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()

    assert render_discovery(root) == [ASSESSMENT, ASSESSMENT_EN, RISKS]


def test_without_landscape_but_with_a_manifest_the_hashes_are_recorded_and_discovery_is_dropped(demo: Path):
    (demo / LANDSCAPE_PATH).unlink()

    render_discovery(demo)

    manifest = _manifest(demo)
    assert "discovery" not in manifest
    assert set(manifest["card_hashes"]) == {ASSESSMENT, ASSESSMENT_EN, RISKS}
    assert "- Modalità: perimetro non ancora raccolto\n" in _text(demo, ASSESSMENT)


# ---------------------------------------------------------------------------
# refusals (R03-68)
# ---------------------------------------------------------------------------


def test_a_missing_fact_refuses_the_render_naming_claim_and_fact_and_keeps_the_ledger(tmp_path: Path):
    root = _bare_project(tmp_path / "project", [_claim("AS-ARCH-060", fact="f#deadbeef")], [])
    ledger = (root / CLAIMS_PATH).read_bytes()

    with pytest.raises(ScanRefused, match=r"the discovery render failed: .*AS-ARCH-060.*f#deadbeef"):
        render_discovery(root)

    assert (root / CLAIMS_PATH).read_bytes() == ledger
    assert not (root / ASSESSMENT).exists()


def test_an_unreadable_manifest_refuses_the_render(demo: Path):
    (demo / MANIFEST_PATH).write_bytes(b"{not json")

    with pytest.raises(ScanRefused, match="the discovery render failed: "):
        render_discovery(demo)


def test_an_unreadable_hand_written_landscape_refuses_before_anything_is_written(demo: Path):
    (demo / LANDSCAPE_PATH).write_bytes(b"perimeter: [unclosed\n")
    before = _snapshot(demo)

    with pytest.raises(ScanRefused, match="the discovery render failed: "):
        render_discovery(demo)

    assert _snapshot(demo) == before


def test_an_unreadable_settings_file_refuses_the_render(demo: Path):
    (demo / SDLC_LOCAL).write_bytes(b"{not json")

    with pytest.raises(ScanRefused, match=r"the discovery render failed: .*\.sdlc-local\.json"):
        render_discovery(demo)


def test_a_failed_render_can_be_run_again_once_the_cause_is_gone(tmp_path: Path):
    root = _bare_project(tmp_path / "project", [_claim("AS-ARCH-061", fact="f#85db56d4")], [])
    with pytest.raises(ScanRefused):
        render_discovery(root)

    (root / EVIDENCE_PATH).write_bytes(_jsonl(list(_demo_facts().values())))

    assert render_discovery(root) == [ASSESSMENT, ASSESSMENT_EN, RISKS]
