"""Task 6 - the first data contracts of the as-is map: `claim` and `evidence`.

Every case mutates an in-memory copy of a valid base document (spec section 4.1) and
checks the verdict of `validate_document`. A rejected case also names the substring
that must appear in at least one error message, so a typo in a mutation cannot make a
negative case pass for the wrong reason.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Callable

import pytest

from sdlc_asis import schemas
from sdlc_asis.schemas import load_schema, validate_document
from sdlc_asis.spans import split_repo_source

Mutation = Callable[[dict], Any]

DEMO_CLAIMS = (
    Path(__file__).resolve().parents[3]
    / "examples" / "ordini-fatturazione-brownfield" / "specs" / "as-is" / "claims.jsonl"
)

# ---------------------------------------------------------------------------
# claim - base documents
# ---------------------------------------------------------------------------

BASE_CLAIM: dict = {
    "id": "AS-DIV-007",
    "rev": 1,
    "statement": "WHEN a dividend is in foreign currency THE SYSTEM SHALL apply the ECB fixing",
    "kind": "design-recovery",
    "status": "inferred",
    "evidence": ["f#a91c0b3e"],
}


def person(**overrides: Any) -> dict:
    """A complete `declared_by` of kind `person`, with optional overrides."""
    return {
        "kind": "person",
        "role": "solution-architect",
        "name": "M. Rossi",
        "date": "2026-09-20",
        "session": "interviews/2026-09-20-architetto-rossi.md",
        **overrides,
    }


def document(**overrides: Any) -> dict:
    """A complete `declared_by` of kind `document`, with optional overrides."""
    return {"kind": "document", "title": "Manual", "doc_date": "2019-03-01", "slug": "manual-2019", **overrides}


# 2026-09-20 written with Arabic-Indic digits: `\d` would accept it under Python's `re`.
NON_ASCII_DATE = "٢٠٢٦-٠٩-٢٠"


def declared() -> dict:
    """Fields that turn the base claim into a complete `kind: declared` claim."""
    return {
        "kind": "declared",
        "status": "declared",
        "topic": "architecture",
        "scope": {"modules": ["it.x"]},
        "declared_by": person(),
    }


def declared_gap() -> dict:
    """Like `declared()`, but a `gap` with no interlocutor."""
    return {
        **declared(),
        "status": "gap",
        "declared_by": {"kind": "none", "reason": "no-interlocutor"},
    }


def ok(label: str, mutate: Mutation):
    return pytest.param(mutate, None, id=label)


def bad(label: str, mutate: Mutation, needle: str):
    return pytest.param(mutate, needle, id=label)


def setf(**fields: Any) -> Mutation:
    return lambda doc: doc.update(copy.deepcopy(fields))


def as_declared(**fields: Any) -> Mutation:
    """Base claim -> complete declared claim, then `fields` on top."""

    def mutate(doc: dict) -> None:
        doc.update(declared())
        doc.update(copy.deepcopy(fields))

    return mutate


def with_declared_by(declared_by: dict) -> Mutation:
    def mutate(doc: dict) -> None:
        doc.update(declared())
        doc["declared_by"] = copy.deepcopy(declared_by)

    return mutate


def drop(*keys: str) -> Mutation:
    def mutate(doc: dict) -> None:
        for key in keys:
            doc.pop(key)

    return mutate


def declared_without(*keys: str) -> Mutation:
    def mutate(doc: dict) -> None:
        doc.update(declared())
        for key in keys:
            doc.pop(key)

    return mutate


# ---------------------------------------------------------------------------
# claim - cases
# ---------------------------------------------------------------------------

REQUIRED_CLAIM = ["id", "rev", "statement", "kind", "status", "evidence"]
VALID_IDS = ["AS-DIV-007", "AS-A1-001", "AS-ARCH-002", "AS-X-999"]
BAD_IDS = [
    "AS-div-7", "AS-DIV-7", "AS-DIV-0007", "AS-1V-007", "as-DIV-007",
    "AS--007", "AS-DIV-007 ", "AS-DIV_007", "AS-DIV-00A", "",
]
BAD_FACT_REFS = ["f#a91c", "f#A91C0B3E", "f#a91c0b3e0", "a91c0b3e", "f#g91c0b3e", "f-a91c0b3e", ""]
SCOPE_KEYS = ["repos", "modules", "tables", "endpoints", "screens", "capabilities",
              "interfaces", "jobs"]
ASSET_SECTIONS = ["repos", "databases", "interfaces", "batch", "out_of_scope"]

CLAIM_CASES = [
    # --- minimum cases from the brief ---------------------------------------
    ok("valid inferred claim", lambda c: c),
    bad("orphan claim: empty evidence", setf(evidence=[]), "at 'evidence':"),
    bad("declared without declared_by", declared_without("declared_by"), "'declared_by' is a required property"),
    bad("refuted without refuted_by", setf(status="refuted", refutation="x"), "'refuted_by' is a required property"),
    ok("refuted with refuted_by+refutation",
       setf(status="refuted", refuted_by=["f#0000aaaa"], refutation="x")),
    bad("criticality without topic",
        lambda c: (c.update(declared()), c.update(topic="risk", criticality=2)), "at 'criticality':"),
    bad("topic on non-declared claim", setf(topic="risk"), "at 'topic':"),
    bad("declared_by person without session",
        lambda c: (c.update(declared()), c["declared_by"].pop("session")), "'session' is a required property"),
    ok("declared_by none with reason", lambda c: c.update(declared_gap())),
    bad("bad id grammar", setf(id="AS-div-7"), "at 'id':"),
    # --- required keys -------------------------------------------------------
    *[bad(f"missing required {key}", drop(key), f"'{key}' is a required property") for key in REQUIRED_CLAIM],
    bad("empty statement", setf(statement=""), "at 'statement':"),
    bad("statement not a string", setf(statement=7), "at 'statement':"),
    bad("unknown root key", setf(owner="x"), "Additional properties are not allowed"),
    # --- id ------------------------------------------------------------------
    *[ok(f"id {value!r} is valid", setf(id=value)) for value in VALID_IDS],
    *[bad(f"id {value!r} is rejected", setf(id=value), "at 'id':") for value in BAD_IDS],
    # --- rev -----------------------------------------------------------------
    ok("rev 1", setf(rev=1)),
    ok("rev 12", setf(rev=12)),
    bad("rev 0", setf(rev=0), "at 'rev':"),
    bad("rev -1", setf(rev=-1), "at 'rev':"),
    bad("rev 1.5", setf(rev=1.5), "at 'rev':"),
    bad("rev as string", setf(rev="1"), "at 'rev':"),
    bad("rev as boolean", setf(rev=True), "at 'rev':"),
    # --- kind ----------------------------------------------------------------
    *[ok(f"kind {kind} (non-declared)", setf(kind=kind))
      for kind in ["redocumentation", "design-recovery", "data-derived", "config-derived"]],
    ok("kind declared (complete)", lambda c: c.update(declared())),
    bad("kind outside the enum", setf(kind="inferred"), "at 'kind':"),
    # --- status --------------------------------------------------------------
    *[ok(f"status {status}", setf(status=status)) for status in ["confirmed", "inferred", "declared", "gap"]],
    bad("status outside the enum", setf(status="open"), "at 'status':"),
    # --- evidence / refuted_by ------------------------------------------------
    ok("evidence with two facts", setf(evidence=["f#a91c0b3e", "f#b03e55aa"])),
    bad("evidence as a string", setf(evidence="f#a91c0b3e"), "at 'evidence':"),
    *[bad(f"evidence item {value!r}", setf(evidence=[value]), "at 'evidence/0':") for value in BAD_FACT_REFS],
    bad("refuted_by empty",
        setf(status="refuted", refuted_by=[], refutation="x"), "at 'refuted_by':"),
    bad("refuted_by item with short hash",
        setf(status="refuted", refuted_by=["f#0000aa"], refutation="x"), "at 'refuted_by/0':"),
    # --- scope ---------------------------------------------------------------
    *[ok(f"scope.{key}", as_declared(scope={key: ["a", "b"]})) for key in SCOPE_KEYS],
    ok("scope with all keys", as_declared(scope={key: ["a"] for key in SCOPE_KEYS})),
    ok("scope with interfaces and jobs",
       as_declared(scope={"interfaces": ["IF_FATT_OUT"], "jobs": ["cron:run-export.sh"]})),
    ok("scope on a non-declared claim", setf(scope={"tables": ["POSIZ"]})),
    bad("scope with an unknown key", as_declared(scope={"modules": ["a"], "packages": ["b"]}),
        "Additional properties are not allowed"),
    bad("scope with an unknown queues key", as_declared(scope={"queues": ["x"]}),
        "Additional properties are not allowed"),
    bad("scope.modules not an array", as_declared(scope={"modules": "it.x"}), "at 'scope/modules':"),
    bad("scope.modules with a non-string", as_declared(scope={"modules": [1]}), "at 'scope/modules/0':"),
    bad("scope.interfaces with a non-string", as_declared(scope={"interfaces": [1]}),
        "at 'scope/interfaces/0':"),
    bad("scope.jobs not an array", as_declared(scope={"jobs": "cron:run-export.sh"}),
        "at 'scope/jobs':"),
    bad("scope.jobs with a non-string", as_declared(scope={"jobs": [True]}),
        "at 'scope/jobs/0':"),
    bad("scope not an object", as_declared(scope=["it.x"]), "at 'scope':"),
    # --- topic ---------------------------------------------------------------
    *[ok(f"topic {topic}", as_declared(topic=topic)) for topic in ["architecture", "risk", "history"]],
    ok("topic criticality with criticality", as_declared(topic="criticality", criticality=3)),
    bad("topic outside the enum", as_declared(topic="security"), "at 'topic':"),
    # --- asset (plan decision DP03-1): present if and only if topic is perimeter ------------------------------
    ok("topic perimeter with asset",
       as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "of-legacy"})),
    *[ok(f"asset in section {section}", as_declared(topic="perimeter", scope={}, asset={"section": section, "id": "x1"}))
      for section in ASSET_SECTIONS],
    ok("asset with every field",
       as_declared(topic="perimeter", scope={}, asset={
           "section": "repos", "id": "of-legacy", "access": "granted", "probe_allowed": False, "owner": "ops",
           "blocker": "none", "url": "https://git.example.invalid/of-legacy", "commit_pin": "7f3a91c",
           "language": "java", "engine": "db2", "env": "prod", "kind": "queue", "protocol": "mq",
           "direction": "bidirectional", "counterparty": "billing", "scheduler": "cron",
           "declared_cadence": "nightly", "reason": "decommissioned",
       })),
    ok("asset out_of_scope with a reason",
       as_declared(topic="perimeter", scope={}, asset={"section": "out_of_scope", "id": "old-crm", "reason": "retired"})),
    bad("topic perimeter without asset", as_declared(topic="perimeter", scope={}), "'asset' is a required property"),
    bad("asset on topic risk", as_declared(topic="risk", asset={"section": "repos", "id": "x1"}), "at 'asset':"),
    bad("asset on topic criticality",
        as_declared(topic="criticality", criticality=2, asset={"section": "repos", "id": "x1"}), "at 'asset':"),
    bad("asset on a non-declared claim", setf(asset={"section": "repos", "id": "x1"}), "at 'asset':"),
    bad("topic perimeter on a non-declared claim, with asset",
        setf(topic="perimeter", asset={"section": "repos", "id": "x1"}), "at 'topic':"),
    bad("asset not an object", as_declared(topic="perimeter", scope={}, asset="of-legacy"), "at 'asset':"),
    bad("asset without section",
        as_declared(topic="perimeter", scope={}, asset={"id": "x1"}), "'section' is a required property"),
    bad("asset without id",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos"}), "'id' is a required property"),
    bad("asset.section outside the enum",
        as_declared(topic="perimeter", scope={}, asset={"section": "queues", "id": "x1"}), "at 'asset/section':"),
    bad("asset.access outside the enum",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x1", "access": "open"}),
        "at 'asset/access':"),
    bad("asset.direction outside the enum",
        as_declared(topic="perimeter", scope={}, asset={"section": "interfaces", "id": "x1", "direction": "in"}),
        "at 'asset/direction':"),
    bad("asset.commit_pin that is not a pin",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x1", "commit_pin": "HEAD"}),
        "at 'asset/commit_pin':"),
    bad("asset.probe_allowed not a boolean",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x1", "probe_allowed": "no"}),
        "at 'asset/probe_allowed':"),
    bad("asset with an unknown field",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x1", "access_evidence": "f#a91c0b3e"}),
        "Additional properties are not allowed"),
    bad("asset.id with a trailing newline",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x\n"}), "at 'asset/id':"),
    bad("asset.commit_pin with a trailing newline",
        as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": "x1", "commit_pin": "7f3a91c\n"}),
        "at 'asset/commit_pin':"),
    *[bad(f"asset.id {value!r}",
          as_declared(topic="perimeter", scope={}, asset={"section": "repos", "id": value}), "at 'asset/id':")
      for value in ["", "-x", ".github", "a b", "a/b"]],
    # --- criticality ---------------------------------------------------------
    *[ok(f"criticality {value}", as_declared(topic="criticality", criticality=value)) for value in [0, 1, 2, 3]],
    bad("criticality 4", as_declared(topic="criticality", criticality=4), "at 'criticality':"),
    bad("criticality -1", as_declared(topic="criticality", criticality=-1), "at 'criticality':"),
    bad("criticality 1.5", as_declared(topic="criticality", criticality=1.5), "at 'criticality':"),
    bad("criticality as string", as_declared(topic="criticality", criticality="2"), "at 'criticality':"),
    bad("topic criticality without criticality", as_declared(topic="criticality"),
        "'criticality' is a required property"),
    bad("criticality on a topic that is not criticality", as_declared(topic="architecture", criticality=2),
        "at 'criticality':"),
    # --- conflict_group ------------------------------------------------------
    ok("conflict_group cg#modulo-core", setf(conflict_group="cg#modulo-core")),
    ok("conflict_group cg#a1", setf(conflict_group="cg#a1")),
    ok("conflict_group on a declared claim", as_declared(conflict_group="cg#modulo-core")),
    *[bad(f"conflict_group {value!r}", setf(conflict_group=value), "at 'conflict_group':")
      for value in ["cg#", "cg#-x", "cg#Modulo", "cg#a_b", "modulo-core", "cg:modulo"]],
    # --- free optional fields -------------------------------------------------
    ok("liveness, behavior, verification, review, refutation are free",
       setf(liveness={"source": "apm-90d", "hits": 12410},
            behavior={"pre": "a", "post": "b", "inv": "c"},
            verification={"test_ref": "parity/dividends.feature:41"},
            review={"sme": "x", "verdict": "voluto", "date": "2026-09-20"},
            refutation="no counter-evidence yet")),
    # --- status = refuted ----------------------------------------------------
    bad("refuted with refuted_by but no refutation",
        setf(status="refuted", refuted_by=["f#0000aaaa"]), "'refutation' is a required property"),
    bad("refuted with neither", setf(status="refuted"), "'refuted_by' is a required property"),
    ok("refuted declared claim, complete (spec example)",
       as_declared(status="refuted", topic="criticality", criticality=3, conflict_group="cg#modulo-core",
                   scope={"repos": ["ba-back-end"], "modules": ["it.x.posizioni"], "tables": ["POSIZ"]},
                   evidence=["f#7d21aa01"], refuted_by=["f#c410bb02"],
                   refutation="90-day churn = 3 commits; the measured hot spot is elsewhere")),
    ok("refuted_by without status refuted is tolerated", setf(refuted_by=["f#0000aaaa"])),
    # --- kind = declared -----------------------------------------------------
    *[bad(f"declared without {key}", declared_without(key), f"'{key}' is a required property")
      for key in ["topic", "scope"]],
    ok("declared gap, complete", lambda c: c.update(declared_gap())),
    # --- kind != declared ----------------------------------------------------
    bad("declared_by on a non-declared claim", setf(declared_by=person()), "at 'declared_by':"),
    bad("criticality on a non-declared claim", setf(criticality=1), "at 'criticality':"),
    bad("topic criticality + criticality on a non-declared claim", setf(topic="criticality", criticality=1),
        "at 'topic':"),
    # --- declared_by = person ------------------------------------------------
    ok("declared_by person, complete", with_declared_by(person())),
    *[bad(f"declared_by person without {key}",
          with_declared_by({k: v for k, v in person().items() if k != key}),
          f"'{key}' is a required property") for key in ["role", "name", "date", "session"]],
    *[bad(f"declared_by person with date {value!r}", with_declared_by(person(date=value)), "at 'declared_by/date':")
      for value in ["20/09/2026", "2026-9-20", "2026-09-20T10:00", "yesterday"]],
    bad("declared_by person carrying a document field", with_declared_by(person(slug="x")),
        "Additional properties are not allowed"),
    bad("declared_by person carrying a reason", with_declared_by(person(reason="x")),
        "Additional properties are not allowed"),
    # --- declared_by = document ----------------------------------------------
    ok("declared_by document, complete",
       with_declared_by({"kind": "document", "title": "Manual", "doc_date": "2019-03-01", "slug": "manual-2019"})),
    *[bad(f"declared_by document without {key}",
          with_declared_by({k: v for k, v in
                            {"kind": "document", "title": "Manual", "doc_date": "2019-03-01", "slug": "m"}.items()
                            if k != key}),
          f"'{key}' is a required property") for key in ["title", "doc_date", "slug"]],
    bad("declared_by document with a bad doc_date",
        with_declared_by({"kind": "document", "title": "Manual", "doc_date": "March 2019", "slug": "m"}),
        "at 'declared_by/doc_date':"),
    bad("declared_by document carrying person fields",
        with_declared_by({"kind": "document", "title": "Manual", "doc_date": "2019-03-01", "slug": "m",
                          "name": "x"}), "Additional properties are not allowed"),
    # --- declared_by = none --------------------------------------------------
    bad("declared_by none without reason", with_declared_by({"kind": "none"}), "'reason' is a required property"),
    bad("declared_by none carrying a name", with_declared_by({"kind": "none", "reason": "x", "name": "y"}),
        "Additional properties are not allowed"),
    # --- declared_by discriminator -------------------------------------------
    bad("declared_by with an unknown kind", with_declared_by({"kind": "robot", "reason": "x"}),
        "at 'declared_by/kind':"),
    bad("declared_by without kind", with_declared_by({"reason": "x"}), "'kind' is a required property"),
    bad("declared_by not an object", with_declared_by("M. Rossi"), "at 'declared_by':"),
    # --- anchors are newline-safe, dates are ASCII-only (ruling R13) ---------
    # Under Python's `re`, a bare `$` also matches before a final newline: `AS-DIV-007\n`
    # would be a second, distinct id and never supersede revision 1 of AS-DIV-007.
    *[bad(f"{label} with a trailing newline", mutate, needle) for label, mutate, needle in [
        ("id", setf(id="AS-DIV-007\n"), "at 'id':"),
        ("evidence item", setf(evidence=["f#a91c0b3e\n"]), "at 'evidence/0':"),
        ("refuted_by item", setf(status="refuted", refuted_by=["f#0000aaaa\n"], refutation="x"),
         "at 'refuted_by/0':"),
        ("conflict_group", setf(conflict_group="cg#modulo-core\n"), "at 'conflict_group':"),
        ("declared_by person date", with_declared_by(person(date="2026-09-20\n")), "at 'declared_by/date':"),
        ("declared_by document doc_date", with_declared_by(document(doc_date="2019-03-01\n")),
         "at 'declared_by/doc_date':"),
    ]],
    bad("declared_by person date in non-ASCII digits", with_declared_by(person(date=NON_ASCII_DATE)),
        "at 'declared_by/date':"),
    bad("declared_by document doc_date in non-ASCII digits", with_declared_by(document(doc_date=NON_ASCII_DATE)),
        "at 'declared_by/doc_date':"),
]


@pytest.mark.parametrize("mutate,needle", CLAIM_CASES)
def test_claim_schema(mutate: Mutation, needle: str | None) -> None:
    claim = copy.deepcopy(BASE_CLAIM)
    mutate(claim)
    _assert_verdict(validate_document("claim", claim), needle)


def test_the_demo_ledger_claims_stay_valid() -> None:
    lines = DEMO_CLAIMS.read_bytes().decode("utf-8").splitlines()
    assert len(lines) == 7
    for line in lines:
        assert validate_document("claim", json.loads(line)) == [], line


def test_asset_fields_have_the_grammar_of_the_landscape_schema() -> None:
    """Ruling R03-13: a claim that validates must be projectable, so ``asset`` repeats the landscape grammar."""
    asset = load_schema("claim")["properties"]["asset"]["properties"]
    perimeter = load_schema("landscape")["properties"]["perimeter"]["properties"]
    sections = {name: perimeter[name]["items"]["properties"] for name in ["repos", "databases", "interfaces", "batch"]}
    sections["out_of_scope"] = perimeter["out_of_scope"]["items"]["properties"]
    for section, fields in sections.items():
        assert asset["id"] == fields["id"], section
        if "access" in fields:
            assert asset["access"] == fields["access"], section
    assert asset["commit_pin"] == sections["repos"]["commit_pin"]
    assert asset["direction"] == sections["interfaces"]["direction"]
    assert asset["probe_allowed"] == sections["repos"]["probe_allowed"]
    for key in ["owner", "blocker", "url", "language", "engine", "env", "kind", "protocol", "counterparty",
                "scheduler", "declared_cadence", "reason"]:
        assert asset[key] == {"type": "string"}, key
    assert asset["section"]["enum"] == ASSET_SECTIONS
    # every landscape field of every section is a field of the claim asset, and nothing else is
    landscape_fields = {key for fields in sections.values() for key in fields} - {"access_evidence", "evidence"}
    assert set(asset) == landscape_fields | {"section"}


# ---------------------------------------------------------------------------
# evidence - base documents and cases
# ---------------------------------------------------------------------------

BASE_FACT: dict = {
    "fact_id": "f#a91c0b3e",
    "source_file": "src/div/FxResolver.java",
    "locator": "L88-L104",
    "span_sha256": "9f2c" * 16,
    "extractor": "ctags+llm",
    "extractor_version": "2.1",
    "method": "static-read",
    "confidence": 0.82,
    "human_verified": True,
}
REQUIRED_FACT = [
    "fact_id", "source_file", "locator", "span_sha256", "extractor",
    "extractor_version", "method", "confidence", "human_verified",
]
CODE_TOOLS = [
    "inventory", "import-graph", "ddl", "catalog", "orm", "ctags", "tree-sitter", "regex", "config", "crawl",
]
SOURCE_ONLY_TOOLS = ["census", "interview", "legacy-doc"]


def interview(**overrides: Any) -> Mutation:
    """Base fact -> a stakeholder-declared fact, then `overrides` on top."""
    fields = {"source_file": "as-is/discovery/interviews/2026-09-20-architetto-rossi.md",
              "extractor": "interview", "extractor_version": "1.0",
              "method": "stakeholder-declared", "confidence": 0.5, **overrides}
    return setf(**fields)


def legacy(**overrides: Any) -> Mutation:
    """Base fact -> a legacy-doc fact (0.3, unverified), then `overrides` on top."""
    fields = {"source_file": "as-is/discovery/sources/manual-2019.md",
              "extractor": "legacy-doc", "extractor_version": "1.0",
              "method": "legacy-doc", "confidence": 0.3, "human_verified": False, **overrides}
    return setf(**fields)


EVIDENCE_CASES = [
    # --- minimum cases from the brief ---------------------------------------
    ok("valid static-read fact", lambda f: f),
    bad("legacy-doc 0.5 without human_verified", legacy(confidence=0.5), "at '<root>':"),
    ok("legacy-doc 0.5 with human_verified and note",
       legacy(confidence=0.5, human_verified=True, note="checked against the production module")),
    bad("stakeholder-declared with 0.8", interview(confidence=0.8), "at 'confidence':"),
    bad("interview+llm", interview(extractor="interview+llm"), "at 'extractor':"),
    ok("tree-sitter+llm", setf(extractor="tree-sitter+llm")),
    bad("locator L0", setf(locator="L0"), "at 'locator':"),
    bad("absolute source_file", setf(source_file="/etc/passwd"), "at 'source_file':"),
    bad("source_file with ..", setf(source_file="../outside.java"), "at 'source_file':"),
    # --- required keys -------------------------------------------------------
    *[bad(f"missing required {key}", drop(key), f"'{key}' is a required property") for key in REQUIRED_FACT],
    bad("unknown root key", setf(origin="x"), "Additional properties are not allowed"),
    # --- fact_id -------------------------------------------------------------
    *[bad(f"fact_id {value!r}", setf(fact_id=value), "at 'fact_id':")
      for value in ["f#a91c", "f#A91C0B3E", "f#a91c0b3e0", "a91c0b3e", ""]],
    # --- source_file ---------------------------------------------------------
    ok("source_file in a nested folder", setf(source_file="as-is/discovery/interviews/2026-09-20-x.md")),
    *[bad(f"source_file {value!r}", setf(source_file=value), "at 'source_file':")
      for value in ["/src/A.java", "C:/src/A.java", "c:\\src\\A.java", "src/../A.java", "..", "../A.java", ""]],
    # --- locator -------------------------------------------------------------
    ok("locator single line", setf(locator="L1")),
    ok("locator range", setf(locator="L88-L104")),
    *[bad(f"locator {value!r}", setf(locator=value), "at 'locator':")
      for value in ["L0", "L01", "L88-104", "L88-", "L1-L0", "88", "L88-L104-L5", "l88", "L-3", ""]],
    # --- span_sha256 ---------------------------------------------------------
    ok("span_sha256 64 hex digits", setf(span_sha256="0123456789abcdef" * 4)),
    *[bad(f"span_sha256 {label}", setf(span_sha256=value), "at 'span_sha256':")
      for label, value in [("63 digits", "a" * 63), ("65 digits", "a" * 65), ("uppercase", "A" * 64),
                           ("non-hex", "g" * 64), ("empty", "")]],
    # --- extractor -----------------------------------------------------------
    *[ok(f"extractor {tool}", setf(extractor=tool)) for tool in CODE_TOOLS],
    *[ok(f"extractor {tool}+llm", setf(extractor=f"{tool}+llm")) for tool in CODE_TOOLS],
    # interview and legacy-doc are paired with their own method (see the pairing block below)
    ok("extractor census (no suffix allowed)", setf(extractor="census")),
    ok("extractor interview (no suffix allowed)", interview()),
    ok("extractor legacy-doc (no suffix allowed)", legacy()),
    *[bad(f"extractor {tool}+llm", setf(extractor=f"{tool}+llm"), "at 'extractor':") for tool in SOURCE_ONLY_TOOLS],
    *[bad(f"extractor {value!r}", setf(extractor=value), "at 'extractor':")
      for value in ["grep", "ctags+", "LLM", "tree-sitter+llm+llm", "ctags +llm", "+llm", ""]],
    # --- extractor_version, human_verified, note ------------------------------
    bad("extractor_version empty", setf(extractor_version=""), "at 'extractor_version':"),
    bad("extractor_version not a string", setf(extractor_version=2.1), "at 'extractor_version':"),
    bad("human_verified not a boolean", setf(human_verified="yes"), "at 'human_verified':"),
    ok("note on a static-read fact", setf(note="manual check")),
    bad("note not a string", setf(note=5), "at 'note':"),
    # --- method / confidence --------------------------------------------------
    bad("method outside the enum", setf(method="guess"), "at 'method':"),
    ok("dynamic-probe", setf(method="dynamic-probe")),
    ok("confidence 0", setf(confidence=0)),
    ok("confidence 1", setf(confidence=1)),
    bad("confidence -0.1", setf(confidence=-0.1), "at 'confidence':"),
    bad("confidence 1.1", setf(confidence=1.1), "at 'confidence':"),
    bad("confidence as string", setf(confidence="0.5"), "at 'confidence':"),
    # --- method = stakeholder-declared ----------------------------------------
    *[ok(f"stakeholder-declared with {value}", interview(confidence=value)) for value in [0.9, 0.7, 0.5, 0.3]],
    *[bad(f"stakeholder-declared with {value}", interview(confidence=value), "at 'confidence':")
      for value in [0.8, 0.6, 0.4, 1, 0]],
    bad("stakeholder-declared with extractor ctags", interview(extractor="ctags"), "at 'extractor':"),
    bad("stakeholder-declared with extractor legacy-doc", interview(extractor="legacy-doc"), "at 'extractor':"),
    # --- method = legacy-doc ---------------------------------------------------
    ok("legacy-doc 0.3 unverified", legacy()),
    ok("legacy-doc at the 0.4 ceiling, unverified", legacy(confidence=0.4)),
    ok("legacy-doc 0 unverified", legacy(confidence=0)),
    bad("legacy-doc 0.41 unverified", legacy(confidence=0.41), "at '<root>':"),
    bad("legacy-doc 0.5 verified but without a note", legacy(confidence=0.5, human_verified=True),
        "'note' is a required property"),
    bad("legacy-doc 0.5 with a note but unverified", legacy(confidence=0.5, note="checked"),
        "at 'human_verified':"),
    bad("legacy-doc 0.5 verified with an empty note", legacy(confidence=0.5, human_verified=True, note=""),
        "at 'note':"),
    ok("legacy-doc 1.0 verified with a note", legacy(confidence=1, human_verified=True, note="signed off by the owner")),
    bad("legacy-doc with extractor interview", legacy(extractor="interview"), "at 'extractor':"),
    bad("legacy-doc with extractor ctags", legacy(extractor="ctags"), "at 'extractor':"),
    # --- anchors are newline-safe (ruling R13) ---------------------------------
    *[bad(f"{label} with a trailing newline", mutate, needle) for label, mutate, needle in [
        ("fact_id", setf(fact_id="f#a91c0b3e\n"), "at 'fact_id':"),
        ("source_file", setf(source_file="src/A.java\n"), "at 'source_file':"),
        ("locator range", setf(locator="L88-L104\n"), "at 'locator':"),
        ("locator single line", setf(locator="L1\n"), "at 'locator':"),
        ("span_sha256", setf(span_sha256="a" * 64 + "\n"), "at 'span_sha256':"),
        ("extractor tool", setf(extractor="ctags\n"), "at 'extractor':"),
        ("extractor tool+llm", setf(extractor="ctags+llm\n"), "at 'extractor':"),
        ("extractor census", setf(extractor="census\n"), "at 'extractor':"),
    ]],
    # --- extractor <-> method pairing holds in both directions (ruling R14) -----
    # Without it, `interview` or `legacy-doc` under another method skips the closed
    # confidence map and the 0.4 ceiling.
    bad("extractor interview with method static-read at 0.95 (bypass of the confidence map)",
        setf(extractor="interview", method="static-read", confidence=0.95), "at 'method':"),
    bad("extractor legacy-doc with method static-read at 0.95 unverified (bypass of the 0.4 ceiling)",
        setf(extractor="legacy-doc", method="static-read", confidence=0.95, human_verified=False),
        "at 'method':"),
    bad("extractor interview with method dynamic-probe",
        setf(extractor="interview", method="dynamic-probe"), "at 'method':"),
    bad("extractor interview with method legacy-doc",
        setf(extractor="interview", method="legacy-doc", confidence=0.3), "at 'method':"),
    bad("extractor legacy-doc with method dynamic-probe",
        setf(extractor="legacy-doc", method="dynamic-probe"), "at 'method':"),
    bad("extractor legacy-doc with method stakeholder-declared",
        setf(extractor="legacy-doc", method="stakeholder-declared", confidence=0.5), "at 'method':"),
    ok("extractor census stays unpaired", setf(extractor="census", method="dynamic-probe")),
]


@pytest.mark.parametrize("mutate,needle", EVIDENCE_CASES)
def test_evidence_schema(mutate: Mutation, needle: str | None) -> None:
    fact = copy.deepcopy(BASE_FACT)
    mutate(fact)
    _assert_verdict(validate_document("evidence", fact), needle)


# `source_file` is a path of the project, or a code anchor `@<repo_id>/<path>` (plan decision DP8).
SOURCE_FILE_FORMS = [
    ("@of-legacy/be/src/A.java", True),
    ("@app/src/A.java", True),
    ("@a/b c/è.java", True),
    ("as-is/discovery/x.md", True),
    ("src/A.java", True),
    ("@/abs", False),
    ("@r/../x", False),
    ("@r/a/../b", False),
    ("@r/..", False),
    ("@r/a/..", False),
    ("@r/a..b/c.java", True),  # `..` inside a name is a name; only a whole segment climbs
    ("@r/a../c.java", True),
    ("@r/..a/c.java", True),
    ("@r/.../c.java", True),
    ("@r", False),
    ("@r/", False),
    ("@r//x", False),
    ("@r/a\r", False),
    ("@r/a\n", False),
    ("@-r/a", False),
    ("@.r/a", False),
    ("@r s/a", False),
    ("@@r/a", False),
    ("src/A.java\r", False),
    ("src/A.java\n", False),
    ("a\rb", False),
    ("/src/A.java", False),
    ("C:/src/A.java", False),
    ("src/../A.java", False),
    ("", False),
    ("@", False),
]


@pytest.mark.parametrize("value,accepted", SOURCE_FILE_FORMS)
def test_evidence_source_file_forms(value: str, accepted: bool) -> None:
    errors = validate_document("evidence", {**BASE_FACT, "source_file": value})
    if accepted:
        assert errors == []
    else:
        assert any(message.startswith("at 'source_file':") for message in errors), errors


@pytest.mark.parametrize("value,accepted", SOURCE_FILE_FORMS)
def test_split_repo_source_follows_the_second_alternative_of_the_schema(value: str, accepted: bool) -> None:
    """One grammar, two readers: the schema and ``spans.split_repo_source`` must not drift apart."""
    code_pattern = load_schema("evidence")["properties"]["source_file"]["anyOf"][1]["pattern"]
    in_schema = re.search(code_pattern, value) is not None
    assert (split_repo_source(value) is not None) == in_schema
    if value.startswith("@"):
        assert in_schema == accepted


# ---------------------------------------------------------------------------
# schema loading and the shape of validate_document
# ---------------------------------------------------------------------------

FORBIDDEN_KEYWORDS = {"$ref", "definitions", "oneOf"}


def _assert_verdict(errors: list[str], needle: str | None) -> None:
    if needle is None:
        assert errors == []
        return
    assert errors, "the document should have been rejected"
    assert any(needle in message for message in errors), errors


def _keys(node: Any) -> set[str]:
    """Every dict key found anywhere inside a JSON-like value."""
    if isinstance(node, dict):
        return set(node) | {key for child in node.values() for key in _keys(child)}
    if isinstance(node, list):
        return {key for child in node for key in _keys(child)}
    return set()


@pytest.mark.parametrize("name", ["claim", "evidence"])
def test_schema_is_draft07_closed_and_in_house_style(name: str) -> None:
    schema = load_schema(name)
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert not (_keys(schema) & FORBIDDEN_KEYWORDS)


@pytest.mark.parametrize("name", ["", "Claim", "claims", "other", "../claim", "claim.schema", None])
def test_load_schema_rejects_unknown_names(name: Any) -> None:
    with pytest.raises(ValueError):
        load_schema(name)


def test_validate_document_rejects_unknown_names() -> None:
    with pytest.raises(ValueError):
        validate_document("other", {})


def test_load_schema_returns_an_independent_copy() -> None:
    first = load_schema("claim")
    first["properties"].clear()
    assert load_schema("claim")["properties"], "mutating a returned schema must not touch the cached one"


def test_load_schema_checks_the_schema_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = schemas.Draft7Validator.check_schema
    monkeypatch.setattr(schemas.Draft7Validator, "check_schema", staticmethod(lambda s: (calls.append("x"), real(s))))
    schemas._load_checked.cache_clear()
    load_schema("evidence")
    load_schema("evidence")
    assert calls == ["x"]
    schemas._load_checked.cache_clear()


def test_root_errors_are_reported_at_the_root() -> None:
    assert validate_document("claim", []) == ["at '<root>': [] is not of type 'object'"]


def test_errors_carry_the_json_path_and_come_sorted() -> None:
    claim = copy.deepcopy(BASE_CLAIM)
    claim.update(id="bad", rev=0, evidence=["f#a91c0b3e", "oops"])
    errors = validate_document("claim", claim)
    assert errors == sorted(errors)
    assert len(errors) == 3
    assert all(message.startswith("at '") and "': " in message for message in errors)
    assert any(message.startswith("at 'evidence/1': ") for message in errors)
    assert any(message.startswith("at 'id': ") for message in errors)
    assert any(message.startswith("at 'rev': ") for message in errors)


def test_a_valid_document_yields_an_empty_list() -> None:
    assert validate_document("claim", BASE_CLAIM) == []
    assert validate_document("evidence", BASE_FACT) == []


# ---------------------------------------------------------------------------
# plan 04a, Task 5: the claims of phase 2, `relation` and `table_class` (DP04a-8)
# ---------------------------------------------------------------------------


def relation(**overrides: Any) -> dict:
    """A complete `relation` of a candidate foreign key, with optional overrides."""
    return {
        "table": "ORDINI", "columns": ["COD_CLI"], "parent_table": "CLIENTI", "parent_columns": ["ID_CLIENTE"],
        "signals": ["join-in-code", "name-similar"], **overrides,
    }


def with_relation(**overrides: Any) -> Mutation:
    return setf(relation=relation(**overrides))


def with_table_class(**overrides: Any) -> Mutation:
    return setf(table_class={"table": "ORDINI", "class": "transaction", **overrides})


RELATION_CASES = [
    ok("design-recovery with a relation", with_relation()),
    ok("a relation with every optional field",
       with_relation(schema="APP", parent_schema="REF", database="of.ora-1", signals=[])),
    ok("a relation of a composite key", with_relation(columns=["A", "B"], parent_columns=["X", "Y"])),
    ok("a refuted relation", lambda c: (with_relation()(c), c.update(
        status="refuted", refuted_by=["f#0000aaaa"], refutation="orphans found"))),
    ok("a relation with a database in lower case with a dot and a hyphen", with_relation(database="of.ora-1")),
    ok("a relation whose names hold the three symbols", with_relation(table="T$#_1", columns=["C$#_1"])),
    ok("design-recovery with a table_class", with_table_class()),
    *[ok(f"table_class {name}", with_table_class(**{"class": name})) for name in [
        "entity", "transaction", "lookup", "audit", "history", "junction", "staging", "config", "unknown"]],
    bad("relation on a declared claim", lambda c: (c.update(declared()), with_relation()(c)), "at 'relation':"),
    bad("table_class on a declared claim", lambda c: (c.update(declared()), with_table_class()(c)),
        "at 'table_class':"),
    *[bad(f"relation on kind {kind}", lambda c, kind=kind: (with_relation()(c), c.update(kind=kind)), "at 'kind':")
      for kind in ["redocumentation", "data-derived", "config-derived"]],
    *[bad(f"table_class on kind {kind}", lambda c, kind=kind: (with_table_class()(c), c.update(kind=kind)),
          "at 'kind':") for kind in ["redocumentation", "data-derived", "config-derived"]],
    bad("relation and table_class together", lambda c: (with_relation()(c), with_table_class()(c)),
        "should not be valid"),
    bad("relation without parent_table", lambda c: (with_relation()(c), c["relation"].pop("parent_table")),
        "'parent_table' is a required property"),
    bad("relation with an unknown key", with_relation(extra="x"), "Additional properties"),
    bad("relation that is not an object", setf(relation="ORDINI"), "at 'relation':"),
    bad("empty columns", with_relation(columns=[]), "at 'relation/columns':"),
    bad("empty parent_columns", with_relation(parent_columns=[]), "at 'relation/parent_columns':"),
    bad("columns repeating a column", with_relation(columns=["A", "A"], parent_columns=["X", "Y"]),
        "at 'relation/columns':"),
    bad("a table in lower case", with_relation(table="ordini"), "at 'relation/table':"),
    bad("a quoted table", with_relation(table='"Ordini Storici"'), "at 'relation/table':"),
    bad("a table with a space", with_relation(table="Ordini Storici"), "at 'relation/table':"),
    bad("a table with an accent", with_relation(table="CITTÀ"), "at 'relation/table':"),
    bad("a table with a trailing newline", with_relation(table="ORDINI\n"), "at 'relation/table':"),
    bad("a parent table in lower case", with_relation(parent_table="clienti"), "at 'relation/parent_table':"),
    bad("a column in lower case", with_relation(columns=["cod_cli"]), "at 'relation/columns/0':"),
    bad("a quoted column", with_relation(columns=['"COD CLI"']), "at 'relation/columns/0':"),
    bad("a parent column with an accent", with_relation(parent_columns=["ID_CLIENTÈ"]),
        "at 'relation/parent_columns/0':"),
    bad("an empty schema", with_relation(schema=""), "at 'relation/schema':"),
    bad("an empty parent schema", with_relation(parent_schema=""), "at 'relation/parent_schema':"),
    bad("a database with a space", with_relation(database="OF ORA"), "at 'relation/database':"),
    bad("an empty database", with_relation(database=""), "at 'relation/database':"),
    bad("a database that starts with a dot", with_relation(database=".ora"), "at 'relation/database':"),
    bad("a signal out of the enum", with_relation(signals=["name-guess"]), "at 'relation/signals/0':"),
    bad("a repeated signal", with_relation(signals=["name-match", "name-match"]), "at 'relation/signals':"),
    bad("a table_class with a class out of the enum", with_table_class(**{"class": "dimension"}),
        "at 'table_class/class':"),
    bad("a table_class without a class", lambda c: (with_table_class()(c), c["table_class"].pop("class")),
        "'class' is a required property"),
    bad("a table_class with a table in lower case", with_table_class(table="ordini"), "at 'table_class/table':"),
    bad("a table_class with an unknown key", lambda c: (with_table_class()(c), c["table_class"].update(x=1)),
        "Additional properties"),
]


@pytest.mark.parametrize("mutate,needle", RELATION_CASES)
def test_claim_schema_relation_and_table_class(mutate: Mutation, needle: str | None) -> None:
    claim = copy.deepcopy(BASE_CLAIM)
    mutate(claim)
    _assert_verdict(validate_document("claim", claim), needle)


def test_signals_and_table_classes_are_the_enums_of_the_db_relations_module() -> None:
    """Like the grammar of `asset`: the module that renders the claims and the schema that admits them agree."""
    from sdlc_asis import db_relations

    properties = load_schema("claim")["properties"]
    assert list(db_relations.SIGNALS) == properties["relation"]["properties"]["signals"]["items"]["enum"]
    assert list(db_relations.TABLE_CLASSES) == properties["table_class"]["properties"]["class"]["enum"]


def test_the_relation_keys_of_the_schema_are_in_the_order_of_the_claim_object() -> None:
    """`dumps_line` does not reorder nested keys: the claim writes them in the order of the schema (R04a-22)."""
    properties = load_schema("claim")["properties"]
    assert list(properties["relation"]["properties"]) == [
        "table", "columns", "parent_table", "parent_columns", "schema", "parent_schema", "database", "signals",
    ]
    assert list(properties["table_class"]["properties"]) == ["table", "class"]


def _patterns(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["pattern"]] if isinstance(node.get("pattern"), str) else []
        return found + [pattern for value in node.values() for pattern in _patterns(value)]
    if isinstance(node, list):
        return [pattern for value in node for pattern in _patterns(value)]
    return []


def test_every_pattern_of_relation_and_table_class_ends_with_the_newline_guard_of_the_other_patterns() -> None:
    """R13: the guard is written `$(?!\\n)` in JSON, so the regex holds the text `\n` and not a raw line feed."""
    guard = r"$(?!\n)"
    properties = load_schema("claim")["properties"]
    mine = _patterns(properties["relation"]) + _patterns(properties["table_class"])
    assert len(mine) == 6  # table, columns[], parent_table, parent_columns[], database; table_class.table
    for pattern in mine:
        assert pattern.endswith(guard), pattern
        assert "\n" not in pattern, pattern  # a real line feed would be a different regex
    assert all(pattern.endswith(guard) for pattern in _patterns(load_schema("claim")))
