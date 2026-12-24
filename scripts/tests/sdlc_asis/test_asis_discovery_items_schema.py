"""Task 3 of plan 03 - the file of items that ``discovery-propose`` reads (schema ``discovery-items``).

Every case builds a document from a valid one with a single change and checks the verdict of ``validate_document``. A
rejected case also names the substring that must appear in at least one error message, so a typo in a mutation
cannot make a negative case pass for the wrong reason. The last tests keep the schema in house style and tied to
the grammar of the claim and evidence schemas it feeds (no drift between a rule written twice).
"""
from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from sdlc_asis import schemas
from sdlc_asis.schemas import load_schema, validate_document

INTERVIEW_FILE = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
ANSWERS_FILE = "as-is/discovery/answers-batch.md"
AUTHORIZATION_FILE = "as-is/discovery/authorizations/of-legacy.md"
FORBIDDEN_KEYWORDS = {"$ref", "definitions", "oneOf"}
TOPICS = ["perimeter", "architecture", "criticality", "risk", "history"]
GAP_TOPICS = ["architecture", "risk", "history"]
SCOPE_KEYS = ["repos", "modules", "tables", "endpoints", "screens", "capabilities", "interfaces", "jobs"]
ASSET = {"section": "repos", "id": "of-legacy"}


def interview_item(**overrides: Any) -> dict:
    """A minimal valid item of an interview: key, topic, statement and the anchor of the quoted line."""
    return {
        "key": "batch-stops-on-empty-vat",
        "topic": "risk",
        "statement": "The nightly batch stops when the VAT number is empty.",
        "anchor": {"file": INTERVIEW_FILE, "locator": "L12"},
        **overrides,
    }


def gap_item(**overrides: Any) -> dict:
    """An item that records a question without answer: no statement, an outcome."""
    return {
        "key": "who-owns-the-export",
        "topic": "architecture",
        "status": "gap",
        "outcome": "asked-no-answer",
        "anchor": {"file": INTERVIEW_FILE, "locator": "L30-L31"},
        **overrides,
    }


def perimeter_item(**overrides: Any) -> dict:
    """An item that declares one asset of the perimeter: no statement (the code writes it), an asset."""
    return {
        "key": "repo-of-legacy",
        "topic": "perimeter",
        "asset": copy.deepcopy(ASSET),
        "anchor": {"file": INTERVIEW_FILE, "locator": "L3"},
        **overrides,
    }


def document(*items: dict, **extra: Any) -> dict:
    return {"items": list(items), **extra}


def ok(label: str, doc: dict):
    return pytest.param(doc, None, id=label)


def bad(label: str, doc: dict, needle: str):
    return pytest.param(doc, needle, id=label)


def _assert_verdict(errors: list[str], needle: str | None) -> None:
    if needle is None:
        assert errors == []
        return
    assert errors, "the document should have been rejected"
    assert any(needle in message for message in errors), errors


FULL_ITEM = interview_item(
    scope={key: ["a"] for key in SCOPE_KEYS}, said="believe", quote="the batch stops", area="BATCH",
    session="2026-11-20-architetto-neri",
)
FULL_PERIMETER_ITEM = perimeter_item(
    asset={"section": "repos", "id": "of-legacy", "access": "granted", "commit_pin": "7f3a91c", "url": "u"},
    authorization={"file": AUTHORIZATION_FILE, "locator": "L1-L4"}, said="written", quote="repo of the legacy",
)

ITEM_CASES = [
    # --- valid documents ------------------------------------------------------------------------------------
    ok("minimal interview item", document(interview_item())),
    ok("empty list of items", document()),
    ok("item with every optional field", document(FULL_ITEM)),
    ok("status declared is the default and may be written", document(interview_item(status="declared"))),
    ok("gap item", document(gap_item())),
    ok("gap item with the other outcome", document(gap_item(outcome="not-asked-no-interlocutor"))),
    ok("gap item with a scope", document(gap_item(scope={"modules": ["export"]}))),
    ok("perimeter item", document(perimeter_item())),
    ok("perimeter item with every optional field", document(FULL_PERIMETER_ITEM)),
    ok("item anchored to an answers file", document(interview_item(anchor={"file": ANSWERS_FILE, "locator": "L2"}))),
    ok("criticality item", document(interview_item(topic="criticality", criticality=3))),
    *[ok(f"topic {topic}", document(interview_item(topic=topic))) for topic in ["architecture", "risk", "history"]],
    *[ok(f"gap on topic {topic}", document(gap_item(topic=topic))) for topic in GAP_TOPICS],
    *[ok(f"criticality {value}", document(interview_item(topic="criticality", criticality=value)))
      for value in [0, 1, 2, 3]],
    *[ok(f"said {value}", document(interview_item(said=value))) for value in ["written", "read", "told", "believe"]],
    *[ok(f"scope.{key}", document(interview_item(scope={key: ["a"]}))) for key in SCOPE_KEYS],
    ok("a group", document(interview_item(), groups=[{"group": "cg#vat-rule", "members": ["a", "AS-RISK-001"]}])),
    ok("no groups", document(interview_item(), groups=[])),
    ok("two items", document(interview_item(), perimeter_item())),
    # --- the root ---------------------------------------------------------------------------------------------
    bad("root not an object", [], "at '<root>':"),
    bad("items missing", {}, "'items' is a required property"),
    bad("groups without items", {"groups": []}, "'items' is a required property"),
    bad("items not an array", {"items": {}}, "at 'items':"),
    bad("item not an object", {"items": ["x"]}, "at 'items/0':"),
    bad("unknown root key", document(interview_item(), version=1), "Additional properties are not allowed"),
    bad("groups not an array", document(interview_item(), groups={}), "at 'groups':"),
    bad("group without members", document(interview_item(), groups=[{"group": "cg#x"}]),
        "'members' is a required property"),
    bad("group without name", document(interview_item(), groups=[{"members": ["a", "b"]}]),
        "'group' is a required property"),
    bad("group member not a string", document(interview_item(), groups=[{"group": "cg#x", "members": [1]}]),
        "at 'groups/0/members/0':"),
    bad("group members not an array", document(interview_item(), groups=[{"group": "cg#x", "members": "a"}]),
        "at 'groups/0/members':"),
    bad("group with an unknown key",
        document(interview_item(), groups=[{"group": "cg#x", "members": ["a"], "note": "x"}]),
        "Additional properties are not allowed"),
    # --- required keys ------------------------------------------------------------------------------------------
    *[bad(f"missing {key}", document({k: v for k, v in interview_item().items() if k != key}),
          f"'{key}' is a required property") for key in ["key", "topic", "anchor", "statement"]],
    bad("unknown item key", document(interview_item(confidence=0.9)), "Additional properties are not allowed"),
    # --- key (a slug) -------------------------------------------------------------------------------------------
    *[ok(f"key {value!r}", document(interview_item(key=value))) for value in ["a", "a1", "a-b-1", "0a"]],
    *[bad(f"key {value!r}", document(interview_item(key=value)), "at 'items/0/key':")
      for value in ["", "-a", "A", "a_b", "a b", "a.b", "a\n", "a-B", "\u0661a"]],
    # --- topic and status -----------------------------------------------------------------------------------------
    bad("topic outside the enum", document(interview_item(topic="security")), "at 'items/0/topic':"),
    bad("status outside the enum", document(interview_item(status="confirmed")), "at 'items/0/status':"),
    # --- statement ----------------------------------------------------------------------------------------------
    bad("empty statement", document(interview_item(statement="")), "at 'items/0/statement':"),
    bad("statement not a string", document(interview_item(statement=7)), "at 'items/0/statement':"),
    bad("statement on a perimeter item", document(perimeter_item(statement="Repo of-legacy is in scope.")),
        "at 'items/0/statement':"),
    bad("statement on a gap", document(gap_item(statement="Nobody knows.")), "at 'items/0/statement':"),
    # --- gap ------------------------------------------------------------------------------------------------------
    bad("gap without outcome", document({k: v for k, v in gap_item().items() if k != "outcome"}),
        "'outcome' is a required property"),
    bad("outcome on a declared item", document(interview_item(outcome="asked-no-answer")), "at 'items/0/outcome':"),
    bad("outcome outside the enum", document(gap_item(outcome="refused")), "at 'items/0/outcome':"),
    bad("gap of the perimeter", document(gap_item(topic="perimeter", asset=copy.deepcopy(ASSET))),
        "at 'items/0/topic':"),
    bad("gap of the criticality", document(gap_item(topic="criticality", criticality=2)), "at 'items/0/topic':"),
    # --- criticality ------------------------------------------------------------------------------------------------
    bad("topic criticality without criticality", document(interview_item(topic="criticality")),
        "'criticality' is a required property"),
    bad("criticality on a topic that is not criticality", document(interview_item(criticality=2)),
        "at 'items/0/criticality':"),
    *[bad(f"criticality {value!r}", document(interview_item(topic="criticality", criticality=value)),
          "at 'items/0/criticality':") for value in [4, -1, 1.5, "2", True]],
    # --- asset ----------------------------------------------------------------------------------------------------
    bad("perimeter without asset", document({k: v for k, v in perimeter_item().items() if k != "asset"}),
        "'asset' is a required property"),
    bad("asset on a topic that is not perimeter", document(interview_item(asset=copy.deepcopy(ASSET))),
        "at 'items/0/asset':"),
    bad("asset on a gap", document(gap_item(asset=copy.deepcopy(ASSET))), "at 'items/0/asset':"),
    bad("asset with a section outside the enum", document(perimeter_item(asset={"section": "queues", "id": "x1"})),
        "at 'items/0/asset/section':"),
    bad("asset with an access outside the enum",
        document(perimeter_item(asset={"section": "repos", "id": "x1", "access": "open"})),
        "at 'items/0/asset/access':"),
    bad("asset with an unknown field",
        document(perimeter_item(asset={"section": "repos", "id": "x1", "access_evidence": "f#a91c0b3e"})),
        "Additional properties are not allowed"),
    bad("asset id with a trailing newline", document(perimeter_item(asset={"section": "repos", "id": "x\n"})),
        "at 'items/0/asset/id':"),
    # --- anchor ---------------------------------------------------------------------------------------------------
    bad("anchor not an object", document(interview_item(anchor="x")), "at 'items/0/anchor':"),
    bad("anchor without locator", document(interview_item(anchor={"file": INTERVIEW_FILE})),
        "'locator' is a required property"),
    bad("anchor without file", document(interview_item(anchor={"locator": "L1"})), "'file' is a required property"),
    bad("anchor with an unknown key", document(interview_item(anchor={"file": INTERVIEW_FILE, "locator": "L1", "x": 1})),
        "Additional properties are not allowed"),
    *[ok(f"anchor locator {value!r}", document(interview_item(anchor={"file": INTERVIEW_FILE, "locator": value})))
      for value in ["L1", "L12", "L3-L9", "L10-L10"]],
    *[bad(f"anchor locator {value!r}", document(interview_item(anchor={"file": INTERVIEW_FILE, "locator": value})),
          "at 'items/0/anchor/locator':")
      for value in ["", "L0", "L01", "l3", "3", "L3-9", "L3-L", "L3-L0", "L3 ", "L3\n", "L3-L4\n", "L\u0663"]],
    *[ok(f"anchor file {value!r}", document(interview_item(anchor={"file": value, "locator": "L1"})))
      for value in [INTERVIEW_FILE, ANSWERS_FILE, "as-is/discovery/census.json", "as-is/discovery/a b/c.md",
                    "as-is/discovery/notes.v2.md"]],
    *[bad(f"anchor file {value!r}", document(interview_item(anchor={"file": value, "locator": "L1"})),
          "at 'items/0/anchor/file':")
      for value in ["", "as-is/discovery/", "as-is/discovery", "as-is/claims.jsonl", "interviews/x.md",
                    "/as-is/discovery/x.md", "C:/as-is/discovery/x.md", "as-is/discoveryx/x.md",
                    "as-is/discovery/../claims.jsonl", "as-is/discovery/a/../../b.md", "as-is/discovery/..",
                    "as-is/discovery/x.md\n", "as-is/discovery/x\r.md", "as-is/discovery/x\n.md",
                    "as-is\\discovery\\x.md", "as-is/discovery/a\\b.md", "../as-is/discovery/x.md"]],
    # --- authorization ----------------------------------------------------------------------------------------------
    bad("authorization outside its folder",
        document({**FULL_PERIMETER_ITEM, "authorization": {"file": INTERVIEW_FILE, "locator": "L1"}}),
        "at 'items/0/authorization/file':"),
    bad("authorization climbing out of its folder",
        document(perimeter_item(authorization={"file": "as-is/discovery/authorizations/../x.md", "locator": "L1"})),
        "at 'items/0/authorization/file':"),
    bad("authorization with a trailing newline",
        document(perimeter_item(authorization={"file": AUTHORIZATION_FILE + "\n", "locator": "L1"})),
        "at 'items/0/authorization/file':"),
    bad("authorization with a bad locator",
        document(perimeter_item(authorization={"file": AUTHORIZATION_FILE, "locator": "L0"})),
        "at 'items/0/authorization/locator':"),
    bad("authorization without locator", document(perimeter_item(authorization={"file": AUTHORIZATION_FILE})),
        "'locator' is a required property"),
    bad("authorization with an unknown key",
        document(perimeter_item(authorization={"file": AUTHORIZATION_FILE, "locator": "L1", "who": "x"})),
        "Additional properties are not allowed"),
    # --- said, quote, area, session ------------------------------------------------------------------------------
    *[bad(f"said {value!r}", document(interview_item(said=value)), "at 'items/0/said':")
      for value in ["maybe", "", "Written", None, 0.9]],
    bad("empty quote", document(interview_item(quote="")), "at 'items/0/quote':"),
    bad("quote not a string", document(interview_item(quote=1)), "at 'items/0/quote':"),
    bad("empty session", document(interview_item(session="")), "at 'items/0/session':"),
    *[ok(f"area {value!r}", document(interview_item(area=value))) for value in ["A", "BATCH", "A1", "ARCH2"]],
    *[bad(f"area {value!r}", document(interview_item(area=value)), "at 'items/0/area':")
      for value in ["", "a", "1A", "A-B", "A_B", "BATCH\n", "Batch", "\u0661A"]],
    # --- scope ----------------------------------------------------------------------------------------------------
    bad("scope with an unknown key", document(interview_item(scope={"packages": ["a"]})),
        "Additional properties are not allowed"),
    bad("scope.modules not an array", document(interview_item(scope={"modules": "a"})), "at 'items/0/scope/modules':"),
    bad("scope.jobs with a non-string", document(interview_item(scope={"jobs": [1]})),
        "at 'items/0/scope/jobs/0':"),
    bad("scope not an object", document(interview_item(scope=["a"])), "at 'items/0/scope':"),
]


@pytest.mark.parametrize("doc,needle", ITEM_CASES)
def test_discovery_items_schema(doc: Any, needle: str | None) -> None:
    _assert_verdict(validate_document("discovery-items", copy.deepcopy(doc)), needle)


def test_the_errors_of_a_second_item_name_its_index() -> None:
    errors = validate_document("discovery-items", document(interview_item(), interview_item(key="A")))
    assert errors and all(message.startswith("at 'items/1/key':") for message in errors), errors


# ---------------------------------------------------------------------------
# registration and shape of the schema
# ---------------------------------------------------------------------------


def test_the_schema_is_registered_and_loads() -> None:
    assert "discovery-items" in schemas.SCHEMA_NAMES
    assert load_schema("discovery-items")["title"].startswith("As-is discovery items")
    assert validate_document("discovery-items", document()) == []


def test_load_schema_returns_an_independent_copy_of_the_items_schema() -> None:
    first = load_schema("discovery-items")
    first["properties"].clear()
    assert load_schema("discovery-items")["properties"]


def test_unknown_schema_names_list_the_items_schema() -> None:
    with pytest.raises(ValueError, match="discovery-items"):
        load_schema("discovery")


def _keys(node: Any) -> set[str]:
    """Every dict key found anywhere inside a JSON-like value."""
    if isinstance(node, dict):
        return set(node) | {key for child in node.values() for key in _keys(child)}
    if isinstance(node, list):
        return {key for child in node for key in _keys(child)}
    return set()


def _patterns(node: Any) -> list[str]:
    """Every ``pattern`` string found anywhere inside a schema."""
    found: list[str] = []
    if isinstance(node, dict):
        found += [value for key, value in node.items() if key == "pattern" and isinstance(value, str)]
        found += [pattern for child in node.values() for pattern in _patterns(child)]
    elif isinstance(node, list):
        found += [pattern for child in node for pattern in _patterns(child)]
    return found


def _item_schema() -> dict:
    return load_schema("discovery-items")["properties"]["items"]["items"]


def test_schema_is_draft07_closed_and_in_house_style() -> None:
    schema = load_schema("discovery-items")
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["items"]
    assert not (_keys(schema) & FORBIDDEN_KEYWORDS)
    item = _item_schema()
    assert item["type"] == "object" and item["additionalProperties"] is False
    for name in ["anchor", "authorization", "asset"]:
        assert item["properties"][name]["additionalProperties"] is False, name
    group = schema["properties"]["groups"]["items"]
    assert group["additionalProperties"] is False and group["required"] == ["group", "members"]


def test_every_pattern_is_newline_safe_and_ascii_only() -> None:
    patterns = _patterns(load_schema("discovery-items"))
    assert patterns, "the schema should carry anchored patterns"
    for pattern in patterns:
        assert pattern.startswith("^"), pattern
        assert pattern.endswith("$(?!\\n)"), pattern  # ruling R13: the regex text ends with $(?!\n)
        assert "\\d" not in pattern, pattern


def test_the_item_properties_are_the_documented_ones() -> None:
    item = _item_schema()
    assert set(item["properties"]) == {
        "key", "topic", "status", "statement", "scope", "criticality", "anchor", "said", "quote", "area", "asset",
        "authorization", "outcome", "session",
    }
    assert item["required"] == ["key", "topic", "anchor"]
    assert item["properties"]["status"]["default"] == "declared"
    assert item["properties"]["topic"]["enum"] == TOPICS
    assert item["properties"]["said"]["enum"] == ["written", "read", "told", "believe"]


# ---------------------------------------------------------------------------
# no drift with the schemas the items turn into
# ---------------------------------------------------------------------------


def test_the_item_asset_is_the_claim_asset() -> None:
    claim = load_schema("claim")["properties"]["asset"]
    item = _item_schema()["properties"]["asset"]
    assert json.dumps(item, sort_keys=True) == json.dumps(claim, sort_keys=True)


def test_the_item_scope_has_the_keys_of_the_claim_scope() -> None:
    """Ruling R72: a scope key that the claim does not know would pass here and fail in ``apply``."""
    claim = load_schema("claim")["properties"]["scope"]["properties"]
    item = _item_schema()["properties"]["scope"]["properties"]
    assert set(item) == set(claim) == set(SCOPE_KEYS)
    assert json.dumps(item, sort_keys=True) == json.dumps(claim, sort_keys=True)
    assert _item_schema()["properties"]["scope"]["additionalProperties"] is False


def test_the_item_criticality_and_topic_are_the_claim_ones() -> None:
    claim = load_schema("claim")["properties"]
    item = _item_schema()["properties"]
    assert item["criticality"]["type"] == claim["criticality"]["type"]
    assert (item["criticality"]["minimum"], item["criticality"]["maximum"]) == (
        claim["criticality"]["minimum"], claim["criticality"]["maximum"],
    )
    assert item["topic"]["enum"] == claim["topic"]["enum"]
    assert item["status"]["enum"] == ["declared", "gap"]
    assert set(item["status"]["enum"]) <= set(claim["status"]["enum"])


def test_the_anchor_locator_is_the_evidence_locator() -> None:
    evidence = load_schema("evidence")["properties"]["locator"]["pattern"]
    item = _item_schema()["properties"]
    assert item["anchor"]["properties"]["locator"]["pattern"] == evidence
    assert item["authorization"]["properties"]["locator"]["pattern"] == evidence


def test_the_item_files_are_under_the_discovery_folder() -> None:
    import re

    item = _item_schema()["properties"]
    anchor = item["anchor"]["properties"]["file"]["pattern"]
    authorization = item["authorization"]["properties"]["file"]["pattern"]
    assert anchor.startswith("^as-is/discovery/")
    assert authorization.startswith("^as-is/discovery/authorizations/")
    assert re.search(anchor, "as-is/discovery/authorizations/x.md")  # the second folder is inside the first
    assert re.search(authorization, "as-is/discovery/authorizations/x.md")
    assert not re.search(authorization, "as-is/discovery/x.md")
