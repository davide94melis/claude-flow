"""Task 7 - the data contracts of the discovery phase: `landscape` and `manifest`.

`landscape` is the YAML document of the declared perimeter (spec section 4.2b) *after* it
has been loaded, so the instances here are plain dicts. `manifest` is as-is/manifest.json
(freshness plus the `discovery{}` pointer block, spec section 4.4).

Every case mutates an in-memory copy of a valid base document and checks the verdict of
`validate_document`. A rejected case also names the substring that must appear in at least
one error message (path included), so a typo in a mutation cannot make a negative case pass
for the wrong reason.

"Asset" means an item of `repos[]`, `databases[]`, `interfaces[]` or `batch[]`; the fields
they share are exercised once per array.
"""
from __future__ import annotations

import copy
import datetime
import json
from typing import Any, Callable

import pytest

from sdlc_asis.schemas import load_schema, validate_document

Mutation = Callable[[dict], Any]

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

FACT = "f#3b8e91c0"
FACT_2 = "f#8c02d4e7"
PIN = "7f3a91c"
SHA = "ab12" * 16  # 64 hex digits
# 2026-09-20 written with Arabic-Indic digits: `\d` would accept it under Python's `re`.
NON_ASCII_DATE = "٢٠٢٦-٠٩-٢٠"
ASSET_ARRAYS = ("repos", "databases", "interfaces", "batch")
DISCOVERY_MODES = ("interview", "legacy-doc", "degraded-3")


def ok(label: str, mutate: Mutation):
    return pytest.param(mutate, None, id=label)


def bad(label: str, mutate: Mutation, needle: str):
    return pytest.param(mutate, needle, id=label)


def at(path: str) -> str:
    """Needle: an error reported at `path` ('<root>' for the document itself)."""
    return f"at '{path}':"


def req(path: str, key: str) -> str:
    """Needle: `key` reported as a missing required property of the object at `path`."""
    return f"at '{path}': '{key}' is a required property"


def extra(path: str) -> str:
    """Needle: an unknown key reported in the object at `path`."""
    return f"at '{path}': Additional properties are not allowed"


def chain(*mutations: Mutation) -> Mutation:
    def mutate(doc: dict) -> None:
        for step in mutations:
            step(doc)

    return mutate


def replace_with(document: dict) -> Mutation:
    def mutate(doc: dict) -> None:
        doc.clear()
        doc.update(copy.deepcopy(document))

    return mutate


def assert_verdict(errors: list[str], needle: str | None) -> None:
    if needle is None:
        assert errors == []
        return
    assert errors, "the document should have been rejected"
    assert any(needle in message for message in errors), errors


# ---------------------------------------------------------------------------
# landscape - base documents and builders
# ---------------------------------------------------------------------------

# One minimal, valid asset per array: only `id` and `access`, plus the repo's mandatory `url`.
MINIMAL: dict[str, dict] = {
    "repos": {"id": "ba-back-end", "url": "https://git.example.org/ba-back-end.git", "access": "pending"},
    "databases": {"id": "CORE_ORA", "access": "pending"},
    "interfaces": {"id": "IF_MIFID_OUT", "access": "pending"},
    "batch": {"id": "JOB_NAV_EOD", "access": "pending"},
}

# Fields that exist only in one array, and the ones among them that are plain strings.
SPECIFIC_KEYS: dict[str, list[str]] = {
    "repos": ["url", "commit_pin", "language"],
    "databases": ["engine", "env"],
    "interfaces": ["kind", "protocol", "direction", "counterparty", "env"],
    "batch": ["scheduler", "declared_cadence"],
}
SPECIFIC_STRINGS: dict[str, list[str]] = {
    "repos": ["url", "language"],
    "databases": ["engine", "env"],
    "interfaces": ["kind", "protocol", "counterparty", "env"],
    "batch": ["scheduler", "declared_cadence"],
}

NONE_DECLARED_BY = {"kind": "none", "reason": "no-interlocutor"}


def person(**overrides: Any) -> dict:
    """A complete `declared_by` of kind `person`, with optional overrides."""
    return {"kind": "person", "role": "solution-architect", "date": "2026-09-20", **overrides}


def document(**overrides: Any) -> dict:
    """A complete `declared_by` of kind `document`, with optional overrides."""
    return {"kind": "document", "title": "Architecture manual", "doc_date": "2019-03-01", **overrides}


def base_landscape() -> dict:
    return {
        "perimeter": {
            "discovery_mode": "interview",
            "revalidated_at": "2026-09-20",
            "declared_by": person(),
            "repos": [copy.deepcopy(MINIMAL["repos"])],
        }
    }


# The example of spec section 4.2b, with full-width fact ids and the client's names made generic.
SPEC_EXAMPLE: dict = {
    "perimeter": {
        "discovery_mode": "interview",
        "revalidated_at": "2026-09-20",
        "declared_by": {"kind": "person", "role": "solution-architect", "date": "2026-09-20"},
        "repos": [
            {"id": "ba-back-end", "url": "https://git.example.org/ba-back-end.git", "commit_pin": PIN,
             "language": "java", "owner": "core-team", "access": "granted", "access_evidence": FACT}
        ],
        "databases": [
            {"id": "CORE_ORA", "engine": "oracle-19c", "env": "pre-prod", "owner": "dba-team",
             "access": "pending", "probe_allowed": False,
             "blocker": "DPA not signed - requested on 2026-09-18"}
        ],
        "interfaces": [
            {"id": "IF_MIFID_OUT", "kind": "file-exchange", "protocol": "sftp-fixed-width",
             "direction": "outbound", "counterparty": "regulator", "env": "pre-prod",
             "owner": "integration-team", "access": "unknown"}
        ],
        "batch": [
            {"id": "JOB_NAV_EOD", "scheduler": "control-m", "declared_cadence": "23:00 working days",
             "owner": "ops-team", "access": "pending", "blocker": "Control-M console not granted"}
        ],
        "out_of_scope": [
            {"id": "AS400_LEGACY", "reason": "declared out of perimeter by the solution architect",
             "evidence": FACT_2}
        ],
    }
}


def perimeter(**fields: Any) -> Mutation:
    """Set top-level keys of `perimeter`."""
    return lambda doc: doc["perimeter"].update(copy.deepcopy(fields))


def drop_perimeter(*keys: str) -> Mutation:
    def mutate(doc: dict) -> None:
        for key in keys:
            doc["perimeter"].pop(key)

    return mutate


def set_array(array: str, items: Any) -> Mutation:
    """Replace the whole array (or any perimeter key) with `items`."""
    return lambda doc: doc["perimeter"].__setitem__(array, copy.deepcopy(items))


def asset_in(array: str, drop: tuple[str, ...] = (), **fields: Any) -> Mutation:
    """Make `array` hold one asset: the minimal one for that array, `fields` on top, `drop` removed."""
    asset = {**copy.deepcopy(MINIMAL[array]), **copy.deepcopy(fields)}
    for key in drop:
        asset.pop(key)
    return set_array(array, [asset])


def granted_fields(array: str, **overrides: Any) -> dict:
    """What a valid `access: granted` asset of `array` carries on top of the minimal one."""
    fields: dict[str, Any] = {"access": "granted", "access_evidence": FACT}
    if array == "repos":
        fields["commit_pin"] = PIN
    return {**fields, **overrides}


def degraded(**fields: Any) -> Mutation:
    """The degraded-3 form of spec section 4.2b: one asset per array, everything unknown."""

    def mutate(doc: dict) -> None:
        body = doc["perimeter"]
        body["discovery_mode"] = "degraded-3"
        body["declared_by"] = dict(NONE_DECLARED_BY)
        for array in ASSET_ARRAYS:
            body[array] = [{**MINIMAL[array], "access": "unknown", "owner": "unknown"}]
        body.update(copy.deepcopy(fields))

    return mutate


def out_of_scope(**fields: Any) -> Mutation:
    base = {"id": "AS400_LEGACY", "reason": "declared out of perimeter", "evidence": FACT_2}
    return set_array("out_of_scope", [{**base, **fields}])


def out_of_scope_without(key: str) -> Mutation:
    item = {"id": "AS400_LEGACY", "reason": "declared out of perimeter", "evidence": FACT_2}
    item.pop(key)
    return set_array("out_of_scope", [item])


# ---------------------------------------------------------------------------
# landscape - cases per table row
# ---------------------------------------------------------------------------

def _granted_without(array: str, key: str) -> Mutation:
    """A granted asset of `array` that is complete except for `key`."""
    fields = granted_fields(array)
    fields.pop(key)
    return asset_in(array, **fields)


def _common_asset_cases(array: str) -> list:
    """The fields shared by all four arrays, plus the access = granted rule, for one array."""
    p = f"perimeter/{array}/0"
    asset = lambda drop=(), **fields: asset_in(array, drop, **fields)  # noqa: E731
    other = {**MINIMAL[array], "id": "SECOND_ASSET"}
    cases: list = [
        ok(f"{array}: minimal asset", asset()),
        ok(f"{array}: two assets", set_array(array, [MINIMAL[array], other])),
        bad(f"{array}: second asset is checked as well", set_array(array, [MINIMAL[array], {**other, "id": "-x"}]),
            at(f"perimeter/{array}/1/id")),
        bad(f"{array}: missing id", asset(drop=("id",)), req(p, "id")),
        bad(f"{array}: missing access", asset(drop=("access",)), req(p, "access")),
        bad(f"{array}: unknown key", asset(origin="x"), extra(p)),
        bad(f"{array}: item not an object", set_array(array, ["x"]), at(p)),
        bad(f"{array}: not an array", set_array(array, MINIMAL[array]), at(f"perimeter/{array}")),
        # --- id ---------------------------------------------------------------
        *[ok(f"{array}: id {value!r} is valid", asset(id=value))
          for value in ["CORE_ORA", "ba-back-end", "a", "9lives", "svc.v2", "A1_b-c.d"]],
        *[bad(f"{array}: id {value!r} is rejected", asset(id=value), at(f"{p}/id"))
          for value in ["", "_x", "-x", ".x", "a b", "a/b", "a:b", " a", "a ", "café", "àa"]],
        bad(f"{array}: id not a string", asset(id=7), at(f"{p}/id")),
        # --- access -----------------------------------------------------------
        *[ok(f"{array}: access {value}", asset(**granted_fields(array, access=value))
             if value == "granted" else asset(access=value))
          for value in ["granted", "pending", "denied", "unknown"]],
        *[bad(f"{array}: access {value!r}", asset(access=value), at(f"{p}/access"))
          for value in ["Granted", "GRANTED", "open", "", None, True]],
        # --- owner, blocker, probe_allowed ------------------------------------
        ok(f"{array}: owner and blocker", asset(owner="core-team", blocker="DPA not signed")),
        ok(f"{array}: owner unknown (degraded form)", asset(owner="unknown")),
        *[bad(f"{array}: {key} {value!r}", asset(**{key: value}), at(f"{p}/{key}"))
          for key in ["owner", "blocker"] for value in [5, ["a"], None]],
        ok(f"{array}: probe_allowed absent (means false)", asset()),
        ok(f"{array}: probe_allowed true", asset(probe_allowed=True)),
        ok(f"{array}: probe_allowed false", asset(probe_allowed=False)),
        *[bad(f"{array}: probe_allowed {value!r}", asset(probe_allowed=value), at(f"{p}/probe_allowed"))
          for value in ["false", "true", 0, 1, None]],
        # --- access_evidence ---------------------------------------------------
        ok(f"{array}: access_evidence on a pending asset is tolerated", asset(access_evidence=FACT)),
        *[bad(f"{array}: access_evidence {value!r}", asset(access_evidence=value), at(f"{p}/access_evidence"))
          for value in ["f#3b8e", "f#3B8E91C0", "f#3b8e91c0a", "3b8e91c0", "f#3b8e91cg", "f-3b8e91c0", "", 5]],
        # --- if access = granted: access_evidence is mandatory ------------------
        ok(f"{array}: granted with its evidence", asset(**granted_fields(array))),
        bad(f"{array}: granted without access_evidence", _granted_without(array, "access_evidence"),
            req(p, "access_evidence")),
        bad(f"{array}: granted with a malformed access_evidence",
            asset(**granted_fields(array, access_evidence="f#3b8e")), at(f"{p}/access_evidence")),
    ]
    return cases


REPO_CASES = [
    bad("repos: missing url", asset_in("repos", drop=("url",)), req("perimeter/repos/0", "url")),
    bad("repos: url not a string", asset_in("repos", url=7), at("perimeter/repos/0/url")),
    # --- commit_pin ----------------------------------------------------------
    ok("repos: pending repo needs no commit_pin", asset_in("repos")),
    *[ok(f"repos: commit_pin {value!r}", asset_in("repos", commit_pin=value))
      for value in [PIN, "0123456", "a" * 40, "0" * 7]],
    *[bad(f"repos: commit_pin {value!r}", asset_in("repos", commit_pin=value), at("perimeter/repos/0/commit_pin"))
      for value in ["7f3a91", "a" * 41, "7F3A91C", "7f3a91g", "", "HEAD", " 7f3a91c", 7]],
    # --- if access = granted: a repo also needs commit_pin --------------------
    bad("repos: granted without commit_pin", _granted_without("repos", "commit_pin"),
        req("perimeter/repos/0", "commit_pin")),
    bad("repos: granted with neither evidence nor commit_pin: commit_pin is reported",
        asset_in("repos", access="granted"), req("perimeter/repos/0", "commit_pin")),
    bad("repos: granted with neither evidence nor commit_pin: evidence is reported too",
        asset_in("repos", access="granted"), req("perimeter/repos/0", "access_evidence")),
    ok("repos: denied repo keeps a declared commit_pin", asset_in("repos", access="denied", commit_pin=PIN)),
    # --- language -----------------------------------------------------------
    ok("repos: language", asset_in("repos", language="java")),
    bad("repos: language not a string", asset_in("repos", language=["java"]), at("perimeter/repos/0/language")),
    # --- the other arrays do not demand commit_pin ----------------------------
    *[ok(f"{array}: granted needs no commit_pin", asset_in(array, **granted_fields(array)))
      for array in ["databases", "interfaces", "batch"]],
]

DIRECTION_CASES = [
    *[ok(f"interfaces: direction {value}", asset_in("interfaces", direction=value))
      for value in ["inbound", "outbound", "bidirectional"]],
    *[bad(f"interfaces: direction {value!r}", asset_in("interfaces", direction=value),
          at("perimeter/interfaces/0/direction"))
      for value in ["both", "Inbound", "OUTBOUND", "", "in", 1, None]],
]

SPECIFIC_FIELD_CASES = [
    # each array accepts its own fields...
    *[ok(f"{array}: {key} as a string", asset_in(array, **{key: "x"}))
      for array, keys in SPECIFIC_STRINGS.items() for key in keys],
    *[bad(f"{array}: {key} not a string", asset_in(array, **{key: 5}), at(f"perimeter/{array}/0/{key}"))
      for array, keys in SPECIFIC_STRINGS.items() for key in keys],
    # ...and refuses the fields of the others
    *[bad(f"{array}: carrying {key} of {owner}", asset_in(array, **{key: "inbound" if key == "direction" else "x"}),
          extra(f"perimeter/{array}/0"))
      for array in ASSET_ARRAYS for owner, keys in SPECIFIC_KEYS.items() if owner != array
      for key in keys if key not in SPECIFIC_KEYS[array]],
]

PERIMETER_CASES = [
    # --- root and perimeter ---------------------------------------------------
    ok("minimal landscape", lambda d: d),
    ok("example of spec section 4.2b", replace_with(SPEC_EXAMPLE)),
    bad("empty document", replace_with({}), req("<root>", "perimeter")),
    bad("unknown root key", lambda d: d.update(estate={}), extra("<root>")),
    bad("document not an object", replace_with([]), at("<root>")),
    bad("perimeter not an object", replace_with({"perimeter": []}), at("perimeter")),
    *[bad(f"perimeter without {key}", drop_perimeter(key), req("perimeter", key))
      for key in ["discovery_mode", "revalidated_at", "declared_by", "repos"]],
    bad("unknown perimeter key", perimeter(estate=[]), extra("perimeter")),
    bad("repos not an array", perimeter(repos={}), at("perimeter/repos")),
    # --- optional arrays -------------------------------------------------------
    ok("databases, interfaces, batch and out_of_scope may be absent", lambda d: d),
    *[bad(f"{key} not an array", perimeter(**{key: {}}), at(f"perimeter/{key}"))
      for key in ["databases", "interfaces", "batch", "out_of_scope"]],
    ok("all four optional arrays empty", perimeter(databases=[], interfaces=[], batch=[], out_of_scope=[])),
    # --- discovery_mode ---------------------------------------------------------
    ok("discovery_mode interview", perimeter(discovery_mode="interview")),
    ok("discovery_mode legacy-doc", perimeter(discovery_mode="legacy-doc", declared_by=document())),
    ok("discovery_mode degraded-3", degraded()),
    *[bad(f"discovery_mode {value!r}", perimeter(discovery_mode=value), at("perimeter/discovery_mode"))
      for value in ["Interview", "degraded", "degraded-2", "legacy_doc", "", None]],
    # --- revalidated_at ----------------------------------------------------------
    ok("revalidated_at 2026-09-20", perimeter(revalidated_at="2026-09-20")),
    *[bad(f"revalidated_at {value!r}", perimeter(revalidated_at=value), at("perimeter/revalidated_at"))
      for value in ["20/09/2026", "2026-9-20", "2026-09-20T10:00", "yesterday", "", 20260920, NON_ASCII_DATE]],
    # A YAML loader turns an unquoted 2026-09-20 into a date object: the schema asks for the
    # ISO string, so the loader (not the schema) has to hand over strings.
    bad("revalidated_at as a datetime.date", perimeter(revalidated_at=datetime.date(2026, 9, 20)),
        at("perimeter/revalidated_at")),
    # --- declared_by: discriminated by kind -------------------------------------
    ok("declared_by person, complete", perimeter(declared_by=person())),
    *[bad(f"declared_by person without {key}",
          perimeter(declared_by={k: v for k, v in person().items() if k != key}),
          req("perimeter/declared_by", key)) for key in ["role", "date"]],
    *[bad(f"declared_by person with date {value!r}", perimeter(declared_by=person(date=value)),
          at("perimeter/declared_by/date"))
      for value in ["20/09/2026", "2026-9-20", "2026-09-20T10:00", "yesterday", NON_ASCII_DATE]],
    bad("declared_by person carrying a document field", perimeter(declared_by=person(title="x")),
        extra("perimeter/declared_by")),
    bad("declared_by person carrying a reason", perimeter(declared_by=person(reason="x")),
        extra("perimeter/declared_by")),
    bad("declared_by person carrying a name (the perimeter-level attribution is role + date only)",
        perimeter(declared_by=person(name="M. Rossi")), extra("perimeter/declared_by")),
    ok("declared_by document, complete", perimeter(declared_by=document())),
    *[bad(f"declared_by document without {key}",
          perimeter(declared_by={k: v for k, v in document().items() if k != key}),
          req("perimeter/declared_by", key)) for key in ["title", "doc_date"]],
    bad("declared_by document with a bad doc_date", perimeter(declared_by=document(doc_date="March 2019")),
        at("perimeter/declared_by/doc_date")),
    bad("declared_by document carrying person fields", perimeter(declared_by=document(role="x")),
        extra("perimeter/declared_by")),
    ok("declared_by none with reason", perimeter(declared_by=NONE_DECLARED_BY)),
    bad("declared_by none without reason", perimeter(declared_by={"kind": "none"}),
        req("perimeter/declared_by", "reason")),
    bad("declared_by none carrying a role", perimeter(declared_by={"kind": "none", "reason": "x", "role": "y"}),
        extra("perimeter/declared_by")),
    bad("declared_by with an unknown kind", perimeter(declared_by={"kind": "robot", "reason": "x"}),
        at("perimeter/declared_by/kind")),
    bad("declared_by without kind", perimeter(declared_by={"reason": "x"}), req("perimeter/declared_by", "kind")),
    bad("declared_by not an object", perimeter(declared_by="M. Rossi"), at("perimeter/declared_by")),
]

OUT_OF_SCOPE_CASES = [
    ok("out_of_scope item", out_of_scope()),
    ok("out_of_scope, two items", set_array("out_of_scope", [
        {"id": "AS400_LEGACY", "reason": "x", "evidence": FACT}, {"id": "OLD_CRM", "reason": "y", "evidence": FACT_2}])),
    *[bad(f"out_of_scope without {key}", out_of_scope_without(key), req("perimeter/out_of_scope/0", key))
      for key in ["id", "reason", "evidence"]],
    bad("out_of_scope with an unknown key", out_of_scope(owner="x"), extra("perimeter/out_of_scope/0")),
    bad("out_of_scope item not an object", set_array("out_of_scope", ["AS400_LEGACY"]), at("perimeter/out_of_scope/0")),
    bad("out_of_scope reason not a string", out_of_scope(reason=5), at("perimeter/out_of_scope/0/reason")),
    *[ok(f"out_of_scope id {value!r}", out_of_scope(id=value)) for value in ["AS400_LEGACY", "old-crm", "x.y"]],
    *[bad(f"out_of_scope id {value!r}", out_of_scope(id=value), at("perimeter/out_of_scope/0/id"))
      for value in ["", "_x", "a b", "-x"]],
    *[bad(f"out_of_scope evidence {value!r}", out_of_scope(evidence=value), at("perimeter/out_of_scope/0/evidence"))
      for value in ["f#8c02", "f#8C02D4E7", "f#8c02d4e7a", "8c02d4e7", "", 5]],
]

DEGRADED_CASES = [
    # --- the degraded form is accepted ------------------------------------------
    ok("degraded-3: spec form (kind none, all unknown, no access_evidence)", degraded()),
    ok("degraded-3: only repos (optional arrays absent)",
       chain(degraded(), drop_perimeter("databases", "interfaces", "batch"))),
    ok("degraded-3: denied and pending assets are not granted",
       chain(degraded(), asset_in("databases", access="denied"), asset_in("batch", access="pending"))),
    # --- declared_by.kind must be none -------------------------------------------
    bad("degraded-3 with declared_by person", chain(degraded(), perimeter(declared_by=person())),
        at("perimeter/declared_by/kind")),
    bad("degraded-3 with declared_by document", chain(degraded(), perimeter(declared_by=document())),
        at("perimeter/declared_by/kind")),
    ok("the same declared_by person is fine outside degraded-3", chain(degraded(), perimeter(
        discovery_mode="interview", declared_by=person()))),
    # --- no asset may be granted ---------------------------------------------------
    *[bad(f"degraded-3 with a granted asset in {array}",
          chain(degraded(), asset_in(array, **granted_fields(array))), at(f"perimeter/{array}/0/access"))
      for array in ASSET_ARRAYS],
    # the very same granted asset is valid in a non-degraded landscape (so the rule above is what fails)
    *[ok(f"the same granted asset in {array} is valid under interview",
         chain(degraded(), perimeter(discovery_mode="interview", declared_by=person()),
               asset_in(array, **granted_fields(array))))
      for array in ASSET_ARRAYS],
    bad("degraded-3 with a granted asset in second position",
        chain(degraded(), set_array("repos", [
            {**MINIMAL["repos"], "access": "unknown"},
            {**MINIMAL["repos"], "id": "other", **granted_fields("repos")}])),
        at("perimeter/repos/1/access")),
    bad("degraded-3 with a granted asset lacking access_evidence: the missing evidence is reported too",
        chain(degraded(), asset_in("databases", access="granted")), req("perimeter/databases/0", "access_evidence")),
]

# Python's `re` lets `$` match before a final newline; the patterns of the as-is schemas end
# with `$(?!\n)` (ruling R13) and dates use [0-9]. One case per anchored landscape field.
NEWLINE_CASES = [
    *[bad(f"{array}: id with a trailing newline", asset_in(array, id="CORE_ORA\n"), at(f"perimeter/{array}/0/id"))
      for array in ASSET_ARRAYS],
    *[bad(f"{array}: access_evidence with a trailing newline", asset_in(array, access_evidence=FACT + "\n"),
          at(f"perimeter/{array}/0/access_evidence")) for array in ASSET_ARRAYS],
    *[bad(f"{array}: granted with access_evidence and a trailing newline",
          asset_in(array, **granted_fields(array, access_evidence=FACT + "\n")),
          at(f"perimeter/{array}/0/access_evidence")) for array in ASSET_ARRAYS],
    bad("repos: commit_pin with a trailing newline", asset_in("repos", commit_pin=PIN + "\n"),
        at("perimeter/repos/0/commit_pin")),
    bad("out_of_scope: evidence with a trailing newline", out_of_scope(evidence=FACT_2 + "\n"),
        at("perimeter/out_of_scope/0/evidence")),
    bad("out_of_scope: id with a trailing newline", out_of_scope(id="AS400_LEGACY\n"),
        at("perimeter/out_of_scope/0/id")),
    bad("revalidated_at with a trailing newline", perimeter(revalidated_at="2026-09-20\n"),
        at("perimeter/revalidated_at")),
    bad("declared_by person date with a trailing newline", perimeter(declared_by=person(date="2026-09-20\n")),
        at("perimeter/declared_by/date")),
    bad("declared_by document doc_date with a trailing newline",
        perimeter(declared_by=document(doc_date="2019-03-01\n")), at("perimeter/declared_by/doc_date")),
    bad("declared_by document doc_date in non-ASCII digits", perimeter(declared_by=document(doc_date=NON_ASCII_DATE)),
        at("perimeter/declared_by/doc_date")),
]

LANDSCAPE_CASES = [
    *PERIMETER_CASES,
    *[case for array in ASSET_ARRAYS for case in _common_asset_cases(array)],
    *REPO_CASES,
    *DIRECTION_CASES,
    *SPECIFIC_FIELD_CASES,
    *OUT_OF_SCOPE_CASES,
    *DEGRADED_CASES,
    *NEWLINE_CASES,
]


@pytest.mark.parametrize("mutate,needle", LANDSCAPE_CASES)
def test_landscape_schema(mutate: Mutation, needle: str | None) -> None:
    landscape = base_landscape()
    mutate(landscape)
    assert_verdict(validate_document("landscape", landscape), needle)


def test_spec_example_is_valid_as_is() -> None:
    assert validate_document("landscape", SPEC_EXAMPLE) == []


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------

BASE_MANIFEST: dict = {"schema_version": 1, "repos": [{"id": "ba-back-end", "commit_pin": PIN}]}


def discovery_block(**overrides: Any) -> dict:
    return {
        "landscape": "as-is/discovery/landscape.yaml",
        "landscape_sha": SHA,
        "discovery_mode": "interview",
        "declared_claims": 47,
        "unverified_declared": 12,
        **overrides,
    }


def msetf(**fields: Any) -> Mutation:
    return lambda doc: doc.update(copy.deepcopy(fields))


def mdrop(*keys: str) -> Mutation:
    def mutate(doc: dict) -> None:
        for key in keys:
            doc.pop(key)

    return mutate


def with_discovery(**overrides: Any) -> Mutation:
    return msetf(discovery=discovery_block(**overrides))


def discovery_without(key: str) -> Mutation:
    block = discovery_block()
    block.pop(key)
    return msetf(discovery=block)


def manifest_repo(**overrides: Any) -> Mutation:
    return msetf(repos=[{"id": "ba-back-end", "commit_pin": PIN, **overrides}])


def manifest_repo_without(key: str) -> Mutation:
    repo = {"id": "ba-back-end", "commit_pin": PIN}
    repo.pop(key)
    return msetf(repos=[repo])


MANIFEST_CASES = [
    # --- minimum cases from the brief ---------------------------------------
    ok("minimal manifest", lambda d: d),
    bad("unknown root key", msetf(generated_at="2026-09-20"), extra("<root>")),
    bad("discovery without landscape_sha", discovery_without("landscape_sha"),
        req("discovery", "landscape_sha")),
    # --- root ------------------------------------------------------------------
    ok("manifest with every optional block", msetf(
        extractor_versions={"ctags": "6.0", "tree-sitter": "0.22"},
        prompt_versions={"claim-writer": "3"},
        card_hashes={"as-is/AFU-ASIS-ordini.md": SHA, "as-is/AFU-ASIS-fatture.md": "0" * 64},
        inventory_sha256=SHA,
        discovery=discovery_block())),
    bad("document not an object", replace_with([]), at("<root>")),
    *[bad(f"missing required {key}", mdrop(key), req("<root>", key)) for key in ["schema_version", "repos"]],
    # --- schema_version -----------------------------------------------------------
    *[bad(f"schema_version {value!r}", msetf(schema_version=value), at("schema_version"))
      for value in [0, 2, "1", True, 1.5, None]],
    # --- repos ------------------------------------------------------------------
    ok("repos with two entries", msetf(repos=[{"id": "ba-back-end", "commit_pin": PIN},
                                              {"id": "ba-front-end", "commit_pin": "a" * 40}])),
    bad("repos not an array", msetf(repos={"id": "x", "commit_pin": PIN}), at("repos")),
    bad("repos item not an object", msetf(repos=["ba-back-end"]), at("repos/0")),
    *[bad(f"repos item without {key}", manifest_repo_without(key), req("repos/0", key))
      for key in ["id", "commit_pin"]],
    bad("repos item with an unknown key", manifest_repo(url="x"), extra("repos/0")),
    *[ok(f"repos commit_pin {value!r}", manifest_repo(commit_pin=value)) for value in [PIN, "0123456", "a" * 40]],
    *[bad(f"repos commit_pin {value!r}", manifest_repo(commit_pin=value), at("repos/0/commit_pin"))
      for value in ["7f3a91", "a" * 41, "7F3A91C", "7f3a91g", "", 7]],
    *[bad(f"repos id {value!r}", manifest_repo(id=value), at("repos/0/id")) for value in ["", "_x", "a b", 7]],
    bad("second repo is checked as well", msetf(repos=[{"id": "a", "commit_pin": PIN}, {"id": "b", "commit_pin": "z"}]),
        at("repos/1/commit_pin")),
    # --- extractor_versions / prompt_versions ---------------------------------------
    *[ok(f"{key} map of strings", msetf(**{key: {"ctags": "6.0", "regex": "1"}})) for key in
      ["extractor_versions", "prompt_versions"]],
    *[ok(f"{key} empty", msetf(**{key: {}})) for key in ["extractor_versions", "prompt_versions"]],
    *[bad(f"{key} with a non-string value", msetf(**{key: {"ctags": 6.0}}), at(f"{key}/ctags"))
      for key in ["extractor_versions", "prompt_versions"]],
    *[bad(f"{key} not an object", msetf(**{key: ["ctags"]}), at(key))
      for key in ["extractor_versions", "prompt_versions"]],
    # --- card_hashes ----------------------------------------------------------------
    ok("card_hashes map of sha256", msetf(card_hashes={"as-is/AFU-ASIS-ordini.md": SHA})),
    ok("card_hashes empty", msetf(card_hashes={})),
    *[bad(f"card_hashes value {label}", msetf(card_hashes={"as-is/AFU-ASIS-ordini.md": value}), at("card_hashes/as-is/AFU-ASIS-ordini.md"))
      for label, value in [("63 digits", "a" * 63), ("65 digits", "a" * 65), ("uppercase", "A" * 64),
                           ("non-hex", "g" * 64), ("empty", ""), ("number", 5)]],
    bad("card_hashes one bad value among good ones", msetf(card_hashes={"as-is/AFU-ASIS-ordini.md": SHA, "as-is/AFU-ASIS-fatture.md": "x"}),
        at("card_hashes/as-is/AFU-ASIS-fatture.md")),
    bad("card_hashes not an object", msetf(card_hashes=[SHA]), at("card_hashes")),
    # --- inventory_sha256 (DP3) -------------------------------------------------------
    ok("inventory_sha256 64 hex digits", msetf(inventory_sha256="0123456789abcdef" * 4)),
    *[bad(f"inventory_sha256 {label}", msetf(inventory_sha256=value), at("inventory_sha256"))
      for label, value in [("63 digits", "a" * 63), ("65 digits", "a" * 65), ("uppercase", "A" * 64),
                           ("non-hex", "g" * 64), ("empty", ""), ("number", 5)]],
    # --- discovery{} -----------------------------------------------------------------------
    ok("discovery complete (spec 4.4 block)", with_discovery()),
    ok("discovery with zero claims", with_discovery(declared_claims=0, unverified_declared=0)),
    *[bad(f"discovery without {key}", discovery_without(key), req("discovery", key))
      for key in ["landscape", "landscape_sha", "discovery_mode", "declared_claims", "unverified_declared"]],
    bad("discovery with an unknown key", with_discovery(generated_at="x"), extra("discovery")),
    bad("discovery not an object", msetf(discovery="as-is/discovery/landscape.yaml"), at("discovery")),
    *[bad(f"discovery landscape {value!r}", with_discovery(landscape=value), at("discovery/landscape"))
      for value in ["landscape.yaml", "as-is/landscape.yaml", "/as-is/discovery/landscape.yaml",
                    "as-is/discovery/landscape.yml", ""]],
    *[bad(f"discovery landscape_sha {label}", with_discovery(landscape_sha=value), at("discovery/landscape_sha"))
      for label, value in [("63 digits", "a" * 63), ("65 digits", "a" * 65), ("uppercase", "A" * 64),
                           ("non-hex", "g" * 64), ("empty", ""), ("number", 5)]],
    *[ok(f"discovery discovery_mode {value}", with_discovery(discovery_mode=value)) for value in DISCOVERY_MODES],
    *[bad(f"discovery discovery_mode {value!r}", with_discovery(discovery_mode=value),
          at("discovery/discovery_mode")) for value in ["Interview", "degraded", "", None]],
    *[ok(f"discovery {key} = {value}", with_discovery(**{key: value}))
      for key in ["declared_claims", "unverified_declared"] for value in [0, 1, 47]],
    *[bad(f"discovery {key} = {value!r}", with_discovery(**{key: value}), at(f"discovery/{key}"))
      for key in ["declared_claims", "unverified_declared"] for value in [-1, 1.5, "47", True, None]],
    # --- anchors are newline-safe (ruling R13) ----------------------------------------------
    *[bad(f"{label} with a trailing newline", mutate, needle) for label, mutate, needle in [
        ("repos id", manifest_repo(id="ba-back-end\n"), at("repos/0/id")),
        ("repos commit_pin", manifest_repo(commit_pin=PIN + "\n"), at("repos/0/commit_pin")),
        ("inventory_sha256", msetf(inventory_sha256=SHA + "\n"), at("inventory_sha256")),
        ("card_hashes value", msetf(card_hashes={"as-is/AFU-ASIS-ordini.md": SHA + "\n"}), at("card_hashes/as-is/AFU-ASIS-ordini.md")),
        ("discovery landscape_sha", with_discovery(landscape_sha=SHA + "\n"), at("discovery/landscape_sha")),
        ("discovery landscape", with_discovery(landscape="as-is/discovery/landscape.yaml\n"),
         at("discovery/landscape")),
    ]],
]


@pytest.mark.parametrize("mutate,needle", MANIFEST_CASES)
def test_manifest_schema(mutate: Mutation, needle: str | None) -> None:
    manifest = copy.deepcopy(BASE_MANIFEST)
    mutate(manifest)
    assert_verdict(validate_document("manifest", manifest), needle)


# ---------------------------------------------------------------------------
# shape of the two schemas
# ---------------------------------------------------------------------------

FORBIDDEN_KEYWORDS = {"$ref", "definitions", "oneOf"}


def _keys(node: Any) -> set[str]:
    """Every dict key found anywhere inside a JSON-like value."""
    if isinstance(node, dict):
        return set(node) | {key for child in node.values() for key in _keys(child)}
    if isinstance(node, list):
        return {key for child in node for key in _keys(child)}
    return set()


def _patterns(node: Any) -> list[str]:
    """Every `pattern` string found anywhere inside a schema."""
    found: list[str] = []
    if isinstance(node, dict):
        found += [value for key, value in node.items() if key == "pattern" and isinstance(value, str)]
        found += [pattern for child in node.values() for pattern in _patterns(child)]
    elif isinstance(node, list):
        found += [pattern for child in node for pattern in _patterns(child)]
    return found


def _canonical(node: Any) -> str:
    return json.dumps(node, sort_keys=True)


@pytest.mark.parametrize("name", ["landscape", "manifest"])
def test_schema_is_draft07_closed_and_in_house_style(name: str) -> None:
    schema = load_schema(name)
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert not (_keys(schema) & FORBIDDEN_KEYWORDS)


@pytest.mark.parametrize("name", ["landscape", "manifest"])
def test_every_pattern_is_newline_safe_and_ascii_only(name: str) -> None:
    patterns = _patterns(load_schema(name))
    assert patterns, "the schema should carry anchored patterns"
    for pattern in patterns:
        assert pattern.startswith("^"), pattern
        assert pattern.endswith("$(?!\\n)"), pattern  # ruling R13: the regex text ends with $(?!\n)
        assert "\\d" not in pattern, pattern


def test_probe_allowed_defaults_to_false_in_every_asset_section() -> None:
    properties = load_schema("landscape")["properties"]["perimeter"]["properties"]
    for array in ASSET_ARRAYS:
        probe = properties[array]["items"]["properties"]["probe_allowed"]
        assert probe["type"] == "boolean", array
        assert probe["default"] is False, array
        assert "Never true for production: invariant 4" in probe["description"], array


def test_common_asset_fields_are_declared_identically_in_the_four_arrays() -> None:
    properties = load_schema("landscape")["properties"]["perimeter"]["properties"]
    items = {array: properties[array]["items"] for array in ASSET_ARRAYS}
    for key in ["id", "access", "owner", "blocker", "probe_allowed", "access_evidence"]:
        variants = {_canonical(items[array]["properties"][key]) for array in ASSET_ARRAYS}
        assert len(variants) == 1, f"{key} drifted between the arrays"
    for array in ASSET_ARRAYS:
        assert items[array]["additionalProperties"] is False
        assert {"id", "access"} <= set(items[array]["required"])


def test_same_field_has_the_same_grammar_wherever_it_appears() -> None:
    landscape = load_schema("landscape")["properties"]["perimeter"]["properties"]
    manifest = load_schema("manifest")["properties"]
    asset = landscape["repos"]["items"]["properties"]
    scope = landscape["out_of_scope"]["items"]["properties"]
    assert scope["id"] == asset["id"] == manifest["repos"]["items"]["properties"]["id"]
    assert scope["evidence"] == asset["access_evidence"]
    assert manifest["repos"]["items"]["properties"]["commit_pin"] == asset["commit_pin"]
    assert landscape["discovery_mode"]["enum"] == manifest["discovery"]["properties"]["discovery_mode"]["enum"]
    date_pattern = landscape["revalidated_at"]["pattern"]
    assert date_pattern == landscape["declared_by"]["properties"]["date"]["pattern"]
    assert date_pattern == landscape["declared_by"]["properties"]["doc_date"]["pattern"]


def test_a_valid_document_yields_an_empty_list() -> None:
    assert validate_document("landscape", base_landscape()) == []
    assert validate_document("manifest", BASE_MANIFEST) == []


def test_errors_carry_the_json_path_and_come_sorted() -> None:
    landscape = base_landscape()
    landscape["perimeter"]["revalidated_at"] = "yesterday"
    landscape["perimeter"]["repos"][0]["id"] = "-x"
    landscape["perimeter"]["repos"][0]["access"] = "open"
    errors = validate_document("landscape", landscape)
    assert errors == sorted(errors)
    assert len(errors) == 3
    assert all(message.startswith("at '") and "': " in message for message in errors)
    assert any(message.startswith("at 'perimeter/repos/0/access': ") for message in errors)
    assert any(message.startswith("at 'perimeter/repos/0/id': ") for message in errors)
    assert any(message.startswith("at 'perimeter/revalidated_at': ") for message in errors)
