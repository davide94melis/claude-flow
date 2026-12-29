"""Task 9 - cross-file rules of an as-is project and the ``validate`` command line.

Every test starts from the ``make_project`` fixture (a valid project, see conftest.py) and
applies ONE mutation, so each violation code is provoked in isolation.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from sdlc_asis import rules
from sdlc_asis.repos import RepoError, RepoSnapshot
from sdlc_asis.rules import Report, Violation, check_project, check_project_report
from sdlc_asis.spans import fact_id_for, file_sha256, span_sha256

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"

MANIFEST = "as-is/manifest.json"
CLAIMS = "as-is/claims.jsonl"
EVIDENCE = "as-is/evidence.ndjson"
LANDSCAPE = "as-is/discovery/landscape.yaml"
INTERVIEW = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
AUTHORIZATION = "as-is/discovery/authorizations/2026-11-18-accesso-ba-back-end.md"
SDLC_LOCAL = ".sdlc-local.json"
UNKNOWN_FACT = "f#00000000"
ASIS_REPOS_NOTE = "asis_repos is not set in .sdlc-local.json: the repo-set comparison was skipped"
# The code project of conftest.py (`make_code_project`): repo `app`, copied to the default checkouts folder.
APP = "app"
APP_CHECKOUT = "as-is/.checkouts/app"
A_JAVA = "src/A.java"
CRLF_JAVA = "src/Crlf.java"
LATIN1_TEXT = "src/latin1.txt"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _found(root: Path, sdlc_local: Path | None = None) -> list[tuple[str, str]]:
    """``(code, where)`` of every violation of the project."""
    return [(v.code, v.where) for v in check_project(root, sdlc_local)]


def _read_json(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_bytes().decode("utf-8"))


def _write_json(root: Path, rel: str, value: object) -> None:
    (root / rel).write_bytes((json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _rows(root: Path, rel: str) -> list[dict]:
    text = (root / rel).read_bytes().decode("utf-8")
    return [json.loads(line) for line in text.split("\n") if line.strip()]


def _write_rows(root: Path, rel: str, rows: list[dict]) -> None:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (root / rel).write_bytes(text.encode("utf-8"))


def _edit_manifest(root: Path, **discovery: object) -> None:
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "discovery": {**manifest["discovery"], **discovery}})


def _write_landscape(root: Path, text: str | bytes) -> None:
    """Replace landscape.yaml and refresh the manifest hash, so only the edit itself shows up."""
    raw = text if isinstance(text, bytes) else text.encode("utf-8")
    (root / LANDSCAPE).write_bytes(raw)
    try:
        _edit_manifest(root, landscape_sha=file_sha256(root / LANDSCAPE))
    except UnicodeDecodeError:
        pass  # a non-UTF-8 landscape has no hash to record


def _edit_landscape(root: Path, old: str, new: str) -> None:
    text = (root / LANDSCAPE).read_bytes().decode("utf-8")
    assert old in text, old
    _write_landscape(root, text.replace(old, new))


def _fact_ids(root: Path) -> tuple[str, str]:
    """Ids of the interview fact and of the authorization fact of the fixture."""
    interview, authorization = _rows(root, EVIDENCE)
    return interview["fact_id"], authorization["fact_id"]


def _rewrite_fact(root: Path, fact_id: str, new_id: str | None = None, **changes: object) -> str:
    """Change fields of a fact and carry its id over to claims and landscape.

    Without ``new_id`` the id is recomputed from the (changed) anchor, so the mutation does not
    also trip FACT_ID_MISMATCH.
    """
    rows = _rows(root, EVIDENCE)
    index = next(i for i, row in enumerate(rows) if row["fact_id"] == fact_id)
    updated = {**rows[index], **changes}
    updated["fact_id"] = new_id or fact_id_for(updated["source_file"], updated["locator"], updated["span_sha256"])
    _write_rows(root, EVIDENCE, rows[:index] + [updated] + rows[index + 1:])
    claims = (root / CLAIMS).read_bytes().decode("utf-8")
    (root / CLAIMS).write_bytes(claims.replace(fact_id, updated["fact_id"]).encode("utf-8"))
    landscape = (root / LANDSCAPE).read_bytes().decode("utf-8")
    _write_landscape(root, landscape.replace(fact_id, updated["fact_id"]))
    return updated["fact_id"]


def _append_claim_revision(root: Path, **changes: object) -> dict:
    rows = _rows(root, CLAIMS)
    revision = {**rows[-1], "rev": rows[-1]["rev"] + 1, **changes}
    _write_rows(root, CLAIMS, rows + [revision])
    return revision


def _refute(root: Path, refuted_by: list[str]) -> None:
    """Append rev 2 of the declared claim: refuted, with the facts that refute it."""
    _append_claim_revision(
        root, status="refuted", refuted_by=refuted_by, refutation="Superseded by the authorization text."
    )


def _code_fact_id(root: Path) -> str:
    """Id of the fact of ``make_code_project`` that anchors ``@app/src/A.java`` (row 3 of the evidence)."""
    return _rows(root, EVIDENCE)[2]["fact_id"]


def _app_bytes(root: Path, path: str) -> bytes:
    """What the checkout of ``app`` holds in its working tree: the content at the pin, until a test dirties it."""
    return (root / APP_CHECKOUT / path).read_bytes()


def _set_pin(root: Path, repo_id: str, old: str, new: str) -> None:
    _edit_landscape(root, f"commit_pin: {old}", f"commit_pin: {new}")
    manifest = _read_json(root, MANIFEST)
    repos = [{**repo, "commit_pin": new} if repo["id"] == repo_id else repo for repo in manifest["repos"]]
    _write_json(root, MANIFEST, {**manifest, "repos": repos})


def _write_sdlc_local(root: Path, value: object, name: str = SDLC_LOCAL) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(value).encode("utf-8"))
    return path


# ---------------------------------------------------------------------------
# a valid project, and what stays valid
# ---------------------------------------------------------------------------


def test_valid_project_has_no_violations(make_project):
    assert check_project(make_project) == []


def test_violation_is_a_frozen_value():
    violation = Violation("SCHEMA", "as-is/manifest.json", "m")
    assert (violation.code, violation.where, violation.message) == ("SCHEMA", "as-is/manifest.json", "m")
    with pytest.raises(AttributeError):
        violation.code = "JSON"  # type: ignore[misc]


def test_two_revisions_only_last_counts(make_project):
    root = make_project
    _refute(root, [_fact_ids(root)[1]])
    _edit_manifest(root, unverified_declared=0)  # rev 2 is refuted: no longer "declared"; kind is unchanged
    assert check_project(root) == []


def test_stale_unverified_count_after_a_refutation_is_reported(make_project):
    root = make_project
    _refute(root, [_fact_ids(root)[1]])  # the manifest still says 1 unverified claim
    assert _found(root) == [("DECLARED_COUNT_MISMATCH", MANIFEST)]


def test_landscape_dates_and_pins_stay_strings(make_project):
    root = make_project  # revalidated_at and the dates are unquoted; an all-digit pin must not become an int
    _edit_landscape(root, "commit_pin: 7f3a91c", "commit_pin: 1234567")
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "repos": [{"id": "ba-back-end", "commit_pin": "1234567"}]})
    assert check_project(root) == []


def test_crlf_and_bom_checkout_gives_the_same_hashes(make_project):
    root = make_project
    for rel in (INTERVIEW, AUTHORIZATION, LANDSCAPE):
        text = (root / rel).read_bytes().decode("utf-8")
        (root / rel).write_bytes(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8"))
    assert check_project(root) == []


def test_text_appended_below_an_anchored_span_keeps_it_valid(make_project):
    root = make_project
    with (root / INTERVIEW).open("ab") as handle:
        handle.write("Neri: Un'ultima cosa.\n".encode("utf-8"))
    assert check_project(root) == []


def test_locator_on_the_last_line_is_in_range(make_project):
    root = make_project
    sha = span_sha256(root / INTERVIEW, "L5")
    _rewrite_fact(root, _fact_ids(root)[0], locator="L5", span_sha256=sha)
    assert check_project(root) == []


def test_out_of_scope_entry_citing_a_known_fact_is_valid(make_project):
    root = make_project
    interview_fact = _fact_ids(root)[0]
    text = (root / LANDSCAPE).read_bytes().decode("utf-8")
    _write_landscape(
        root,
        text + "  out_of_scope:\n    - id: AS400_LEGACY\n      reason: dichiarato fuori perimetro\n"
        f"      evidence: {interview_fact}\n",
    )
    assert check_project(root) == []


def test_project_without_claims_or_evidence_files_is_valid(make_project):
    root = make_project  # both files are optional: absent means empty
    (root / CLAIMS).unlink()
    (root / EVIDENCE).unlink()
    _write_landscape(
        root,
        "perimeter:\n  discovery_mode: degraded-3\n  revalidated_at: 2026-11-20\n"
        "  declared_by: { kind: none, reason: no-interlocutor }\n"
        "  repos:\n    - { id: ba-back-end, url: 'https://git.example.com/x.git', access: unknown }\n",
    )
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "repos": []})
    _edit_manifest(root, declared_claims=0, unverified_declared=0, discovery_mode="degraded-3")
    assert check_project(root) == []


def test_violations_are_sorted_by_where_then_code(make_project):
    root = make_project
    (root / CLAIMS).write_bytes((root / CLAIMS).read_bytes() + b"{broken\n")
    _edit_manifest(root, declared_claims=5)
    _write_sdlc_local(root, {"asis_repos": "other"})
    found = check_project(root)
    assert len(found) >= 3
    assert found == sorted(found, key=lambda v: (v.where, v.code))


def test_the_same_violation_is_reported_once(make_project):
    root = make_project
    interview_fact = _fact_ids(root)[0]
    rows = _rows(root, CLAIMS)
    rows[0]["evidence"] = [interview_fact, UNKNOWN_FACT, UNKNOWN_FACT]
    _write_rows(root, CLAIMS, rows)
    assert _found(root) == [("FACT_UNKNOWN", f"{CLAIMS}:1")]


# ---------------------------------------------------------------------------
# MISSING_FILE
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rel", [MANIFEST, LANDSCAPE])
def test_missing_required_file_is_a_violation(make_project, rel):
    root = make_project
    (root / rel).unlink()
    assert _found(root) == [("MISSING_FILE", rel)]


def test_a_directory_in_place_of_a_required_file_is_a_violation(make_project):
    root = make_project
    (root / MANIFEST).unlink()
    (root / MANIFEST).mkdir()
    assert _found(root) == [("MISSING_FILE", MANIFEST)]


def test_a_missing_as_is_folder_reports_both_required_files(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    assert _found(root) == [("MISSING_FILE", LANDSCAPE), ("MISSING_FILE", MANIFEST)]


def test_explicit_sdlc_local_that_does_not_exist_is_a_violation(make_project, tmp_path):
    missing = tmp_path / "nowhere" / "local.json"
    assert _found(make_project, missing) == [("MISSING_FILE", missing.as_posix())]


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------


def test_invalid_json_line_is_reported_with_its_line_number(make_project):
    root = make_project
    (root / CLAIMS).write_bytes((root / CLAIMS).read_bytes() + b"{not json\n")
    assert _found(root) == [("JSON", f"{CLAIMS}:2")]


def test_a_line_that_is_not_an_object_is_a_json_violation(make_project):
    root = make_project
    (root / EVIDENCE).write_bytes((root / EVIDENCE).read_bytes() + b"[1, 2]\n")
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("JSON", f"{EVIDENCE}:3")]
    assert "JSON object" in violations[0].message


@pytest.mark.parametrize("rel", [CLAIMS, EVIDENCE])
def test_non_utf8_ledger_file_is_one_json_violation(make_project, rel):
    root = make_project
    (root / rel).write_bytes(b'{"id": "caf\xe9"}\n')
    assert _found(root) == [("JSON", rel)]


def test_invalid_manifest_json_is_a_violation(make_project):
    root = make_project
    (root / MANIFEST).write_bytes(b'{"schema_version": ')
    assert _found(root) == [("JSON", MANIFEST)]


def test_non_standard_constant_in_the_manifest_is_a_json_violation(make_project):
    root = make_project
    (root / MANIFEST).write_bytes(b'{"schema_version": NaN, "repos": []}')
    assert _found(root) == [("JSON", MANIFEST)]


def test_invalid_sdlc_local_json_is_a_violation(make_project):
    root = make_project
    (root / SDLC_LOCAL).write_bytes(b"{not json")
    assert _found(root) == [("JSON", SDLC_LOCAL)]


# ---------------------------------------------------------------------------
# YAML
# ---------------------------------------------------------------------------


def test_unreadable_yaml_is_a_violation(make_project):
    root = make_project
    _write_landscape(root, "perimeter: [unclosed\n")
    assert _found(root) == [("YAML", LANDSCAPE)]


def test_non_utf8_landscape_is_a_yaml_violation(make_project):
    root = make_project
    _write_landscape(root, b"perimeter: caf\xe9\n")
    assert _found(root) == [("YAML", LANDSCAPE)]


def test_python_object_tags_are_not_constructed(make_project):
    root = make_project
    _write_landscape(root, 'perimeter: !!python/object/apply:os.system ["echo hi"]\n')
    assert _found(root) == [("YAML", LANDSCAPE)]


@pytest.mark.parametrize("tagged", ["!!int abc", "!!bool maybe", "!!timestamp 2026-13-45", "!!float x"])
def test_invalid_explicit_yaml_tags_are_one_violation_not_a_crash(make_project, tagged):
    root = make_project  # a constructor would raise ValueError/KeyError: that must still be a YAML violation
    _write_landscape(root, f"perimeter: {tagged}\n")
    assert _found(root) == [("YAML", LANDSCAPE)]


def test_unreadable_yaml_still_gets_the_landscape_hash_check(make_project):
    root = make_project
    (root / LANDSCAPE).write_bytes(b"perimeter: [unclosed\n")  # hash NOT refreshed
    assert sorted(_found(root)) == [("LANDSCAPE_SHA_MISMATCH", MANIFEST), ("YAML", LANDSCAPE)]


# ---------------------------------------------------------------------------
# SCHEMA
# ---------------------------------------------------------------------------


def test_claim_line_against_the_claim_schema(make_project):
    root = make_project
    rows = _rows(root, CLAIMS)
    rows[0]["unexpected"] = True
    _write_rows(root, CLAIMS, rows)
    assert _found(root) == [("SCHEMA", f"{CLAIMS}:1")]


def test_evidence_line_against_the_evidence_schema(make_project):
    root = make_project
    rows = _rows(root, EVIDENCE)
    rows[1]["human_verified"] = "yes"
    _write_rows(root, EVIDENCE, rows)
    assert _found(root) == [("SCHEMA", f"{EVIDENCE}:2")]


def test_landscape_against_the_landscape_schema(make_project):
    root = make_project
    _edit_landscape(root, "      language: java\n", "      language: java\n      unexpected: 1\n")
    assert _found(root) == [("SCHEMA", LANDSCAPE)]


def test_manifest_against_the_manifest_schema(make_project):
    root = make_project
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "schema_version": 2})
    assert _found(root) == [("SCHEMA", MANIFEST)]


def test_manifest_that_is_not_an_object_is_a_schema_violation(make_project):
    root = make_project
    (root / MANIFEST).write_bytes(b"[]")
    assert _found(root) == [("SCHEMA", MANIFEST)]


def test_empty_landscape_is_a_schema_violation(make_project):
    root = make_project
    _write_landscape(root, "")
    assert _found(root) == [("SCHEMA", LANDSCAPE)]


def test_schema_invalid_claim_still_gets_the_cross_file_checks(make_project):
    root = make_project
    rows = _rows(root, CLAIMS)
    rows[0]["unexpected"] = True
    rows[0]["evidence"].append(UNKNOWN_FACT)
    _write_rows(root, CLAIMS, rows)
    assert sorted(_found(root)) == [("FACT_UNKNOWN", f"{CLAIMS}:1"), ("SCHEMA", f"{CLAIMS}:1")]


def _odd_claims(root):
    _write_rows(root, CLAIMS, [{"id": 7, "rev": "x", "evidence": "f#12345678", "refuted_by": {"a": 1}}])


def _odd_evidence(root):
    _write_rows(root, EVIDENCE, [{"fact_id": 5, "source_file": 5, "locator": None, "span_sha256": ["x"]}])


def _odd_landscape(root):
    _write_landscape(root, "perimeter:\n  repos: not-a-list\n  databases: [1, [2], {access_evidence: 3}]\n")


def _odd_manifest(root):
    _write_json(root, MANIFEST, {"repos": 3, "discovery": ["x"]})


def _odd_discovery_counts(root):
    _edit_manifest(root, declared_claims="1", unverified_declared=True, landscape_sha=7)


ODD_TYPED = [_odd_claims, _odd_evidence, _odd_landscape, _odd_manifest, _odd_discovery_counts]


@pytest.mark.parametrize("break_it", ODD_TYPED)
def test_odd_typed_fields_never_crash_the_validator(make_project, break_it):
    root = make_project
    break_it(root)
    violations = check_project(root)
    assert violations, "an odd-typed document must be reported"
    assert any(v.code == "SCHEMA" for v in violations)


@pytest.mark.parametrize(
    ("field", "value"),
    [("source_file", "as-is/x\ud800"), ("locator", "L1\ud800"), ("span_sha256", "a" * 63 + "\ud800")],
    ids=["source_file", "locator", "span_sha256"],
)
def test_lone_surrogate_in_an_evidence_field_is_a_schema_violation_not_a_crash(make_project, field, value):
    root = make_project  # JSON allows the escape "\ud800"; UTF-8 cannot encode it, so no fact id can be derived
    rows = _rows(root, EVIDENCE)
    rows[0][field] = value
    lines = "".join(json.dumps(row) + "\n" for row in rows)  # ensure_ascii keeps the escape in the file
    (root / EVIDENCE).write_bytes(lines.encode("ascii"))
    violations = check_project(root)
    assert {violation.code for violation in violations} == {"SCHEMA"}
    assert {violation.where for violation in violations} == {f"{EVIDENCE}:1"}
    assert any("not encodable as UTF-8" in violation.message for violation in violations)


# ---------------------------------------------------------------------------
# REV_ORDER
# ---------------------------------------------------------------------------


def test_duplicate_revision_is_a_rev_order_violation(make_project):
    root = make_project
    rows = _rows(root, CLAIMS)
    _write_rows(root, CLAIMS, rows + rows)
    assert _found(root) == [("REV_ORDER", f"{CLAIMS}:2")]


# ---------------------------------------------------------------------------
# FACT_UNKNOWN, FACT_ID_MISMATCH
# ---------------------------------------------------------------------------


def test_claim_citing_an_unknown_fact_is_a_violation(make_project):
    root = make_project
    rows = _rows(root, CLAIMS)
    rows[0]["evidence"].append(UNKNOWN_FACT)
    _write_rows(root, CLAIMS, rows)
    assert _found(root) == [("FACT_UNKNOWN", f"{CLAIMS}:1")]


def test_claim_refuted_by_an_unknown_fact_is_a_violation(make_project):
    root = make_project
    _refute(root, [UNKNOWN_FACT])
    _edit_manifest(root, unverified_declared=0)
    assert _found(root) == [("FACT_UNKNOWN", f"{CLAIMS}:2")]


def test_access_evidence_of_an_unknown_fact_is_a_violation(make_project):
    root = make_project
    _edit_landscape(root, _fact_ids(root)[1], UNKNOWN_FACT)
    assert _found(root) == [("FACT_UNKNOWN", LANDSCAPE)]


def test_out_of_scope_evidence_of_an_unknown_fact_is_a_violation(make_project):
    root = make_project
    text = (root / LANDSCAPE).read_bytes().decode("utf-8")
    _write_landscape(
        root,
        text + "  out_of_scope:\n    - id: AS400_LEGACY\n      reason: fuori perimetro\n"
        f"      evidence: {UNKNOWN_FACT}\n",
    )
    assert _found(root) == [("FACT_UNKNOWN", LANDSCAPE)]


def test_unresolvable_citations_are_not_blamed_on_an_unreadable_evidence_file(make_project):
    root = make_project  # the one JSON violation is the cause; no avalanche of FACT_UNKNOWN
    (root / EVIDENCE).write_bytes(b"\xff\xfe")
    assert _found(root) == [("JSON", EVIDENCE)]


def test_fact_id_that_is_not_derived_from_its_anchor_is_a_violation(make_project):
    root = make_project
    _rewrite_fact(root, _fact_ids(root)[0], new_id="f#deadbeef")
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("FACT_ID_MISMATCH", f"{EVIDENCE}:1")]
    assert "f#deadbeef" in violations[0].message


# ---------------------------------------------------------------------------
# SPAN_FILE_MISSING, SPAN_OUT_OF_RANGE, SPAN_MISMATCH
# ---------------------------------------------------------------------------


def test_fact_whose_source_file_is_missing_is_a_violation(make_project):
    root = make_project
    (root / INTERVIEW).unlink()
    assert _found(root) == [("SPAN_FILE_MISSING", f"{EVIDENCE}:1")]


def test_fact_whose_source_file_is_a_directory_is_a_violation(make_project):
    root = make_project
    (root / INTERVIEW).unlink()
    (root / INTERVIEW).mkdir()
    assert _found(root) == [("SPAN_FILE_MISSING", f"{EVIDENCE}:1")]


def _escape_via_parent(root: Path) -> tuple[str, Path]:
    outside = root.parent / "outside.md"
    return "../outside.md", outside


def _escape_via_absolute_path(root: Path) -> tuple[str, Path]:
    outside = root.parent / "outside.md"
    return str(outside.resolve()), outside


@pytest.mark.parametrize("escape", [_escape_via_parent, _escape_via_absolute_path])
def test_source_file_escaping_the_project_is_reported_and_never_read(make_project, escape):
    root = make_project
    source_file, outside = escape(root)
    outside.write_bytes(b"\xff\xfe not UTF-8: a read would be reported as SPAN_MISMATCH\n")
    _rewrite_fact(root, _fact_ids(root)[0], source_file=source_file)
    violations = [v for v in check_project(root) if v.where == f"{EVIDENCE}:1"]
    assert sorted(v.code for v in violations) == ["SCHEMA", "SPAN_FILE_MISSING"]
    missing = next(v for v in violations if v.code == "SPAN_FILE_MISSING")
    assert "escapes the project" in missing.message


def _link_directory(link: Path, target: Path) -> None:
    """Make ``link`` a directory link to ``target``: a symlink, or a junction on Windows without privileges."""
    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("symlinks are not available here")
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False)
    if made.returncode != 0:
        pytest.skip("neither symlinks nor junctions are available here")


def test_directory_link_pointing_outside_the_project_is_reported_and_never_read(make_project):
    root = make_project
    outside = root.parent / "outside"
    outside.mkdir()
    (outside / "secret.md").write_bytes(b"\xff\xfe not UTF-8: a read would be reported as SPAN_MISMATCH\n")
    _link_directory(root / "as-is/discovery/interviews/linked", outside)
    _rewrite_fact(root, _fact_ids(root)[0], source_file="as-is/discovery/interviews/linked/secret.md")
    assert _found(root) == [("SPAN_FILE_MISSING", f"{EVIDENCE}:1")]


def test_source_file_that_is_not_a_valid_path_is_reported_without_a_crash(make_project):
    root = make_project
    _rewrite_fact(root, _fact_ids(root)[0], source_file="as-is/with\x00nul.md")
    codes = [code for code, where in _found(root) if where == f"{EVIDENCE}:1"]
    assert "SPAN_FILE_MISSING" in codes


def test_locator_past_the_end_of_the_file_is_a_violation(make_project):
    root = make_project
    _rewrite_fact(root, _fact_ids(root)[0], locator="L99")
    assert _found(root) == [("SPAN_OUT_OF_RANGE", f"{EVIDENCE}:1")]


def test_locator_with_start_after_end_is_a_violation(make_project):
    root = make_project  # "L5-L3" matches the schema grammar: the order is the validator's job
    _rewrite_fact(root, _fact_ids(root)[0], locator="L5-L3")
    assert _found(root) == [("SPAN_OUT_OF_RANGE", f"{EVIDENCE}:1")]


def test_edited_span_is_a_hash_mismatch(make_project):
    root = make_project
    text = (root / INTERVIEW).read_bytes().decode("utf-8")
    (root / INTERVIEW).write_bytes(text.replace("cuore", "centro").encode("utf-8"))
    assert _found(root) == [("SPAN_MISMATCH", f"{EVIDENCE}:1")]


def test_source_file_that_is_not_utf8_cannot_match_its_hash(make_project):
    root = make_project
    (root / INTERVIEW).write_bytes(b"\xff\xfe\n" * 5)
    assert _found(root) == [("SPAN_MISMATCH", f"{EVIDENCE}:1")]


# ---------------------------------------------------------------------------
# ACCESS_EVIDENCE_NOT_AUTHORIZATION
# ---------------------------------------------------------------------------


def test_access_evidence_must_anchor_an_authorization_document(make_project):
    root = make_project
    interview_fact, authorization_fact = _fact_ids(root)
    _edit_landscape(root, authorization_fact, interview_fact)
    assert _found(root) == [("ACCESS_EVIDENCE_NOT_AUTHORIZATION", LANDSCAPE)]


# ---------------------------------------------------------------------------
# REPO_SET_DIVERGENCE
# ---------------------------------------------------------------------------


def test_sdlc_local_repo_set_matching_the_landscape_is_valid(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": " ba-back-end ", "engine": "x"})
    assert check_project(root) == []


def test_sdlc_local_repo_set_ignores_order_and_spaces(make_project):
    root = make_project
    text = (root / LANDSCAPE).read_bytes().decode("utf-8")
    _write_landscape(
        root, text + "    - { id: ba-front-end, url: 'https://git.example.com/fe.git', access: pending }\n"
    )
    _write_sdlc_local(root, {"asis_repos": "ba-front-end , ba-back-end"})
    assert check_project(root) == []


def test_sdlc_local_without_asis_repos_is_not_compared(make_project):
    root = make_project
    _write_sdlc_local(root, {"engine": "x"})
    assert check_project(root) == []


def test_sdlc_local_repo_missing_from_the_landscape_is_a_divergence(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": "ba-back-end,ba-batch"})
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("REPO_SET_DIVERGENCE", SDLC_LOCAL)]
    assert "ba-batch" in violations[0].message


def test_landscape_repo_missing_from_sdlc_local_is_a_divergence(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": ""})
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("REPO_SET_DIVERGENCE", SDLC_LOCAL)]
    assert "ba-back-end" in violations[0].message


def test_asis_repos_that_is_not_a_string_is_a_divergence(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": ["ba-back-end"]})
    assert _found(root) == [("REPO_SET_DIVERGENCE", SDLC_LOCAL)]


def test_explicit_sdlc_local_inside_the_project_is_reported_relative(make_project):
    root = make_project
    path = _write_sdlc_local(root, {"asis_repos": "other"}, name="profile/local.json")
    assert _found(root, path) == [("REPO_SET_DIVERGENCE", "profile/local.json")]


def test_explicit_sdlc_local_outside_the_project_is_used_instead_of_the_default(make_project, tmp_path):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": "other"})  # the default file would diverge
    outside = tmp_path / "local.json"
    outside.write_bytes(json.dumps({"asis_repos": "ba-back-end"}).encode("utf-8"))
    assert check_project(root, outside) == []


def test_repo_set_is_not_compared_when_the_landscape_is_unreadable(make_project):
    root = make_project
    _write_landscape(root, "perimeter: [unclosed\n")
    _write_sdlc_local(root, {"asis_repos": "other"})
    assert _found(root) == [("YAML", LANDSCAPE)]


# ---------------------------------------------------------------------------
# MANIFEST_PIN_MISMATCH, LANDSCAPE_SHA_MISMATCH, DECLARED_COUNT_MISMATCH
# ---------------------------------------------------------------------------


def test_manifest_pin_different_from_the_landscape_pin_is_a_violation(make_project):
    root = make_project
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "repos": [{"id": "ba-back-end", "commit_pin": "abcdef1"}]})
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("MANIFEST_PIN_MISMATCH", MANIFEST)]
    assert "abcdef1" in violations[0].message and "7f3a91c" in violations[0].message


def test_manifest_repo_absent_from_the_landscape_is_not_a_pin_mismatch(make_project):
    root = make_project  # the rule covers repos present in both documents
    manifest = _read_json(root, MANIFEST)
    repos = [*manifest["repos"], {"id": "elsewhere", "commit_pin": "abcdef1"}]
    _write_json(root, MANIFEST, {**manifest, "repos": repos})
    assert check_project(root) == []


def test_landscape_edited_after_the_manifest_was_written_is_a_violation(make_project):
    root = make_project
    with (root / LANDSCAPE).open("ab") as handle:
        handle.write(b"# edited by hand\n")
    assert _found(root) == [("LANDSCAPE_SHA_MISMATCH", MANIFEST)]


def test_declared_claims_count_different_from_the_ledger_is_a_violation(make_project):
    root = make_project
    _edit_manifest(root, declared_claims=2)
    assert _found(root) == [("DECLARED_COUNT_MISMATCH", MANIFEST)]


def test_unverified_declared_count_different_from_the_ledger_is_a_violation(make_project):
    root = make_project
    _edit_manifest(root, unverified_declared=0)
    assert _found(root) == [("DECLARED_COUNT_MISMATCH", MANIFEST)]


def test_both_counts_wrong_are_two_violations(make_project):
    root = make_project
    _edit_manifest(root, declared_claims=4, unverified_declared=3)
    assert _found(root) == [("DECLARED_COUNT_MISMATCH", MANIFEST)] * 2


def test_claims_that_are_not_declared_do_not_count(make_project):
    root = make_project
    other = {
        "id": "AS-DB-001",
        "rev": 1,
        "statement": "La tabella ORDINI non ha chiavi esterne.",
        "kind": "data-derived",
        "status": "inferred",
        "evidence": [_fact_ids(root)[0]],
    }
    _write_rows(root, CLAIMS, [*_rows(root, CLAIMS), other])
    assert check_project(root) == []


# ---------------------------------------------------------------------------
# facts anchored on code: @<repo>/<path>, read at the commit pin (DP8, DP9)
# ---------------------------------------------------------------------------


def test_code_fact_verifies_against_the_pinned_blob(make_code_project):
    root = make_code_project
    assert _rows(root, EVIDENCE)[2]["source_file"] == "@app/src/A.java"
    assert check_project(root) == []


def test_code_fact_ignores_a_dirty_worktree(make_code_project):
    root = make_code_project  # the blob at the pin is what counts, not what the working tree says now
    (root / APP_CHECKOUT / A_JAVA).write_bytes(b"// edited and not committed\n")
    (root / APP_CHECKOUT / "src/New.java").write_bytes(b"// untracked\n")
    assert check_project(root) == []


def test_code_fact_on_repo_outside_perimeter(make_code_project):
    root = make_code_project
    _rewrite_fact(root, _code_fact_id(root), source_file="@ghost/src/A.java")
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("SPAN_FILE_MISSING", f"{EVIDENCE}:3")]
    assert "ghost" in violations[0].message and "perimeter.repos" in violations[0].message


def test_code_fact_path_missing_at_pin(make_code_project, add_code_fact):
    root = make_code_project  # a file that exists in the working tree only is not at the pin
    (root / APP_CHECKOUT / "src/Later.java").write_bytes(b"package it.demo.app;\n")
    add_code_fact(root, APP, "src/Later.java", "L1", b"package it.demo.app;\n")
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("SPAN_FILE_MISSING", f"{EVIDENCE}:4")]
    assert "not a file of commit" in violations[0].message


def test_code_fact_span_altered(make_code_project, add_code_fact):
    root = make_code_project  # the recorded span is not the one the pinned blob has at that locator
    add_code_fact(root, APP, A_JAVA, "L3", b"x\ny\npublic class Renamed {\n")
    assert _found(root) == [("SPAN_MISMATCH", f"{EVIDENCE}:4")]


def test_code_fact_hashes_the_normalized_blob(make_code_project, add_code_fact):
    root = make_code_project
    # The blob has a BOM and CRLF line ends: the recorded hash is on the normalized text, like for any file.
    add_code_fact(root, APP, CRLF_JAVA, "L3", _app_bytes(root, CRLF_JAVA))
    add_code_fact(root, APP, A_JAVA, "L9", b"1\n2\n3\n4\n5\n6\n7\n8\n9\n")  # the blob has 5 lines
    add_code_fact(root, APP, LATIN1_TEXT, "L1", "caffè\n".encode("utf-8"))  # the blob is ISO-8859-1
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [
        ("SPAN_OUT_OF_RANGE", f"{EVIDENCE}:5"),
        ("SPAN_MISMATCH", f"{EVIDENCE}:6"),
    ]
    assert "not valid UTF-8" in violations[1].message


def test_unavailable_checkout_is_one_violation_per_repo(make_code_project, add_code_fact):
    root = make_code_project
    for locator in ("L1", "L2"):
        add_code_fact(root, APP, A_JAVA, locator, _app_bytes(root, A_JAVA))
    _write_sdlc_local(root, {"asis_checkouts_dir": "nowhere"})  # the checkout is not where the config says
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("CHECKOUT_UNAVAILABLE", EVIDENCE)]
    assert violations[0].message.startswith("repo 'app': ")
    assert violations[0].message.endswith("; 3 fact(s) not verified")


def test_a_pin_the_checkout_does_not_have_is_unavailable_too(make_code_project):
    root = make_code_project
    pin = _read_json(root, MANIFEST)["repos"][1]["commit_pin"]
    _set_pin(root, APP, pin, "0123456789abcdef0123456789abcdef01234567")
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("CHECKOUT_UNAVAILABLE", EVIDENCE)]
    assert "not found" in violations[0].message and "1 fact(s) not verified" in violations[0].message


def test_a_repo_without_a_pin_is_unavailable(make_code_project):
    root = make_code_project
    pin = _read_json(root, MANIFEST)["repos"][1]["commit_pin"]
    _edit_landscape(
        root,
        f"      commit_pin: {pin}\n      language: java\n      access: granted\n",
        "      language: java\n      access: pending\n",
    )
    manifest = _read_json(root, MANIFEST)
    _write_json(root, MANIFEST, {**manifest, "repos": manifest["repos"][:1]})
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("CHECKOUT_UNAVAILABLE", EVIDENCE)]
    assert "no commit_pin" in violations[0].message


def test_a_tree_that_cannot_be_listed_makes_the_repo_unavailable(make_code_project, monkeypatch):
    root = make_code_project  # e.g. a Latin-1 file name: a RepoError of the whole tree, not one error per fact

    def refuse(self):
        raise RepoError("path name is not valid UTF-8: b'caff\\xe8.txt'")

    closed: list[str] = []
    real_close = RepoSnapshot.close
    monkeypatch.setattr(RepoSnapshot, "entries", refuse)
    monkeypatch.setattr(RepoSnapshot, "close", lambda self: (closed.append(self.checkout.name), real_close(self))[1])
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("CHECKOUT_UNAVAILABLE", EVIDENCE)]
    assert "not valid UTF-8" in violations[0].message and "1 fact(s) not verified" in violations[0].message
    assert closed == [APP]  # the snapshot that failed to list its tree is not leaked


def test_checkouts_dir_flag_overrides_config(make_code_project, tmp_path):
    root = make_code_project
    real = root / "as-is/.checkouts"  # where the fixture put the checkout of `app`
    _write_sdlc_local(root, {"asis_checkouts_dir": "nowhere"})  # relative: under the project root
    assert [v.code for v in check_project(root)] == ["CHECKOUT_UNAVAILABLE"]  # the config is honored
    assert check_project(root, checkouts_dir=real) == []  # the argument wins over the config
    _write_sdlc_local(root, {"asis_checkouts_dir": str(real)})
    assert check_project(root) == []  # an absolute value is used as it is
    assert [v.code for v in check_project(root, checkouts_dir=tmp_path / "void")] == ["CHECKOUT_UNAVAILABLE"]


def test_a_blank_checkouts_dir_in_the_config_is_unavailable_not_a_crash(make_code_project):
    root = make_code_project
    _write_sdlc_local(root, {"asis_checkouts_dir": " "})
    violations = check_project(root)
    assert [(v.code, v.where) for v in violations] == [("CHECKOUT_UNAVAILABLE", EVIDENCE)]
    assert "asis_checkouts_dir" in violations[0].message


@pytest.mark.parametrize(
    ("landscape", "codes"),
    [("perimeter: [unclosed\n", {"YAML"}), ("perimeter:\n  repos: not-a-list\n", {"SCHEMA"})],
    ids=["unreadable", "no-repo-list"],
)
def test_code_facts_are_skipped_when_the_landscape_has_no_usable_repo_list(make_code_project, landscape, codes):
    root = make_code_project  # the landscape problem is reported once; no avalanche of SPAN_* or CHECKOUT_*
    _write_landscape(root, landscape)
    assert {v.code for v in check_project(root)} == codes


def test_malformed_code_anchor_is_never_read_as_a_project_path(make_code_project):
    root = make_code_project  # `@app/../as-is/manifest.json` would resolve to a file of the project
    sha = span_sha256(root / MANIFEST, "L1")
    _rewrite_fact(
        root, _code_fact_id(root), source_file="@app/../as-is/manifest.json", locator="L1", span_sha256=sha
    )
    violations = [v for v in check_project(root) if v.where == f"{EVIDENCE}:3"]
    assert sorted(v.code for v in violations) == ["SCHEMA", "SPAN_FILE_MISSING"]
    missing = next(v for v in violations if v.code == "SPAN_FILE_MISSING")
    assert "not a valid '@<repo>/<path>' anchor" in missing.message


def test_each_repo_is_opened_once_and_closed(make_code_project, add_code_fact, monkeypatch):
    root = make_code_project
    add_code_fact(root, APP, A_JAVA, "L1", _app_bytes(root, A_JAVA))
    add_code_fact(root, APP, A_JAVA, "L2", _app_bytes(root, A_JAVA))
    opened: list[str] = []
    closed: list[str] = []
    real_snapshot_for, real_close = rules.snapshot_for, RepoSnapshot.close

    def counting_snapshot_for(project_root, repo_id, commit_pin, cfg):
        opened.append(repo_id)
        return real_snapshot_for(project_root, repo_id, commit_pin, cfg)

    def counting_close(self):
        closed.append(self.checkout.name)
        real_close(self)

    monkeypatch.setattr(rules, "snapshot_for", counting_snapshot_for)
    monkeypatch.setattr(RepoSnapshot, "close", counting_close)
    assert check_project(root) == []
    assert (opened, closed) == ([APP], [APP])  # three facts, one snapshot


# ---------------------------------------------------------------------------
# check_project_report: violations and notes
# ---------------------------------------------------------------------------


def test_report_of_a_valid_project_notes_that_asis_repos_is_not_set(make_project):
    report = check_project_report(make_project)
    assert isinstance(report, Report)
    assert report.violations == []
    assert report.notes == [ASIS_REPOS_NOTE]


@pytest.mark.parametrize("local", [{"engine": "x"}, {"asis_checkouts_dir": "c"}])
def test_note_when_sdlc_local_has_no_asis_repos(make_project, local):
    root = make_project
    _write_sdlc_local(root, local)
    assert check_project_report(root) == Report(violations=[], notes=[ASIS_REPOS_NOTE])


def test_no_note_when_asis_repos_is_set(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": "ba-back-end"})
    assert check_project_report(root) == Report(violations=[], notes=[])


def test_no_note_when_sdlc_local_cannot_be_read(make_project, tmp_path):
    root = make_project  # the violation says it all
    (root / SDLC_LOCAL).write_bytes(b"{not json")
    report = check_project_report(root)
    assert [(v.code, v.where) for v in report.violations] == [("JSON", SDLC_LOCAL)]
    assert report.notes == []
    missing = check_project_report(root, tmp_path / "nowhere.json")
    assert [v.code for v in missing.violations] == ["MISSING_FILE"]
    assert missing.notes == []


def test_check_project_is_the_violations_of_the_report(make_project):
    root = make_project
    _edit_manifest(root, declared_claims=5)
    violations = check_project(root)
    assert violations and violations == check_project_report(root).violations


def test_report_is_a_frozen_value():
    report = Report(violations=[], notes=[])
    with pytest.raises(AttributeError):
        report.notes = ["x"]  # type: ignore[misc]


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def _run_cli(*args: str | Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run the launcher as documented (no ``-I``) from a temp folder, without PYTHON* overrides."""
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)],
            capture_output=True, env=env, cwd=cwd or scratch, check=False,
        )


def _stdout_lines(result: subprocess.CompletedProcess) -> list[str]:
    return result.stdout.decode("utf-8").splitlines()


def _stderr_lines(result: subprocess.CompletedProcess) -> list[str]:
    return result.stderr.decode("utf-8").splitlines()


NOTE_LINES = [f"note: {ASIS_REPOS_NOTE}"]  # what a project without `asis_repos` prints on stderr


def test_cli_ok_output(make_project):
    result = _run_cli("validate", make_project)
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert _stdout_lines(result)[-1] == "OK"
    assert _stdout_lines(result) == ["OK"]
    assert _stderr_lines(result) == NOTE_LINES


def test_cli_reports_invalid_json_line_with_line_number(make_project):
    root = make_project
    (root / CLAIMS).write_bytes((root / CLAIMS).read_bytes() + b"{not json\n")
    result = _run_cli("validate", root)
    lines = _stdout_lines(result)
    assert result.returncode == 1
    assert lines[0].startswith("JSON as-is/claims.jsonl:2: ")
    assert lines[-1] == "1 violation(s)"
    assert _stderr_lines(result) == NOTE_LINES


def test_cli_missing_landscape_is_a_violation(make_project):
    root = make_project
    (root / LANDSCAPE).unlink()
    result = _run_cli("validate", root)
    lines = _stdout_lines(result)
    assert result.returncode == 1
    assert lines[0].startswith("MISSING_FILE as-is/discovery/landscape.yaml: ")
    assert lines[-1] == "1 violation(s)"


def test_cli_exit_2_on_missing_project_root(tmp_path):
    result = _run_cli("validate", tmp_path / "nowhere")
    assert result.returncode == 2
    assert result.stdout == b""
    assert b"nowhere" in result.stderr


def test_cli_exit_2_when_the_project_root_is_a_file(tmp_path):
    file = tmp_path / "a-file"
    file.write_bytes(b"")
    assert _run_cli("validate", file).returncode == 2


WRONG_ARGUMENTS = [(), ("validate",), ("validate", "a", "b"), ("explode", "x"), ("validate", "x", "--nope")]


@pytest.mark.parametrize("args", WRONG_ARGUMENTS)
def test_cli_exit_2_on_wrong_arguments(args):
    result = _run_cli(*args)
    assert result.returncode == 2
    assert b"Traceback" not in result.stderr


def test_cli_sdlc_local_option(make_project, tmp_path):
    local = tmp_path / "local.json"
    local.write_bytes(json.dumps({"asis_repos": "other"}).encode("utf-8"))
    result = _run_cli("validate", make_project, "--sdlc-local", local)
    lines = _stdout_lines(result)
    assert result.returncode == 1
    assert lines[0].startswith(f"REPO_SET_DIVERGENCE {local.as_posix()}: ")


def test_cli_reports_an_invalid_yaml_tag_as_a_violation_not_a_traceback(make_project):
    root = make_project  # a traceback also exits 1: the stdout lines tell the two apart
    _write_landscape(root, "perimeter: !!int abc\n")
    result = _run_cli("validate", root)
    lines = _stdout_lines(result)
    assert result.returncode == 1
    assert b"Traceback" not in result.stderr
    assert _stderr_lines(result) == NOTE_LINES
    assert lines[0].startswith("YAML as-is/discovery/landscape.yaml: ")
    assert lines[-1] == "1 violation(s)"


def test_cli_prints_one_line_per_violation_even_for_multiline_messages(make_project):
    root = make_project
    _write_landscape(root, "perimeter:\n  repos:\n    - id: a\n   access: b\n")  # PyYAML's message spans lines
    lines = _stdout_lines(_run_cli("validate", root))
    assert len(lines) == 2
    assert lines[0].startswith("YAML as-is/discovery/landscape.yaml: ")
    assert lines[1] == "1 violation(s)"


def test_cli_output_is_utf8_whatever_the_console_code_page(make_project, tmp_path):
    root = make_project
    accented = root.rename(tmp_path / "progetto-città-Ω")
    # Omega is outside cp1252: the default Windows console encoding could not print it.
    source_file = "as-is/discovery/interviews/2026-11-21-perché-Ω.md"
    _rewrite_fact(accented, _fact_ids(accented)[0], source_file=source_file)
    result = _run_cli("validate", accented)
    output = result.stdout.decode("utf-8")
    assert result.returncode == 1
    assert "SPAN_FILE_MISSING as-is/evidence.ndjson:1: " in output
    assert "perché-Ω" in output
    assert b"Traceback" not in result.stderr


def test_cli_turns_unreadable_inputs_into_violations_not_tracebacks(make_project):
    root = make_project
    (root / CLAIMS).write_bytes(b"\xff\xfe")
    (root / LANDSCAPE).write_bytes(b"\xff\xfe")
    (root / INTERVIEW).write_bytes(b"\xff\xfe")
    result = _run_cli("validate", root)
    lines = _stdout_lines(result)
    assert result.returncode == 1
    assert _stderr_lines(result) == NOTE_LINES
    assert lines[-1] == f"{len(lines) - 1} violation(s)"
    assert {line.split(" ", 1)[0] for line in lines[:-1]} >= {"JSON", "YAML", "SPAN_MISMATCH"}


def test_launcher_works_from_any_working_directory(make_project, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = _run_cli("validate", make_project, cwd=elsewhere)
    assert result.returncode == 0, result.stderr.decode("utf-8")


def test_cli_prints_asis_repos_note_on_stderr(make_project):
    result = _run_cli("validate", make_project)
    assert result.returncode == 0
    assert _stdout_lines(result)[-1] == "OK"
    assert _stdout_lines(result) == ["OK"]  # the note is not part of the verdict
    assert _stderr_lines(result) == [f"note: {ASIS_REPOS_NOTE}"]


def test_cli_prints_no_note_when_asis_repos_is_set(make_project):
    root = make_project
    _write_sdlc_local(root, {"asis_repos": "ba-back-end"})
    result = _run_cli("validate", root)
    assert result.returncode == 0
    assert result.stderr == b""


def test_cli_checkouts_dir_option(make_code_project):
    root = make_code_project
    _write_sdlc_local(root, {"asis_checkouts_dir": "nowhere"})
    without = _run_cli("validate", root)
    assert without.returncode == 1
    assert _stdout_lines(without)[0].startswith("CHECKOUT_UNAVAILABLE as-is/evidence.ndjson: repo 'app': ")
    assert _stdout_lines(without)[-1] == "1 violation(s)"
    with_flag = _run_cli("validate", root, "--checkouts-dir", root / "as-is/.checkouts")
    assert with_flag.returncode == 0, with_flag.stdout.decode("utf-8")
    assert _stdout_lines(with_flag) == ["OK"]


def test_the_launcher_docstring_points_to_help():
    """The commands register themselves (``cli_<name>.py``): the launcher cannot list them, ``--help`` does."""
    from sdlc_asis.__main__ import _build_parser

    commands = next(action for action in _build_parser()._actions if getattr(action, "choices", None)).choices
    assert {"validate", "apply", "backend-extract", "backend-prepare", "backend-ingest"} <= set(commands)
    docstring = LAUNCHER.read_text("utf-8").split('"""')[1]
    assert "--help" in docstring


# ---------------------------------------------------------------------------
# plan 04a, Task 5: RELATIONS_STALE (DP04a-9)
# ---------------------------------------------------------------------------

RELATIONS = "as-is/db/relations.accepted.yaml"
RELATIONS_TWO_LINES = 'format: "sdlc-asis-relations/1"\nrelations: []\n'


def _relation_claim(facts: dict[str, dict], **overrides: object) -> dict:
    claim = {
        "id": "AS-DBORDINI-001",
        "rev": 1,
        "statement": "ORDINI.COD_CLI references CLIENTI.ID_CLIENTE; the schema does not declare this foreign key.",
        "kind": "design-recovery",
        "status": "inferred",
        "evidence": list(facts),
        "relation": {
            "table": "ORDINI", "columns": ["COD_CLI"], "parent_table": "CLIENTI", "parent_columns": ["ID_CLIENTE"],
            "signals": ["join-in-code"],
        },
    }
    claim.update(overrides)
    return claim


def _relations_project(root: Path, **overrides: object) -> tuple[list[dict], dict[str, dict]]:
    """The fixture project plus one relation claim citing its two facts; the relations file is not written yet."""
    from sdlc_asis.writer import refresh_manifest

    facts = {row["fact_id"]: row for row in _rows(root, EVIDENCE)}
    claim = _relation_claim(facts, **overrides)
    _write_rows(root, CLAIMS, [*_rows(root, CLAIMS), claim])
    refresh_manifest(root)
    return [claim], facts


def _write_relations(root: Path, text: str | bytes) -> None:
    target = root / RELATIONS
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def _render_relations(claims: list[dict], facts: dict[str, dict]) -> str:
    from sdlc_asis.db_relations import render_relations

    return render_relations(claims, facts)


def test_relations_stale_is_a_code_of_the_closed_set_and_the_path_is_the_one_of_the_module():
    from sdlc_asis.db_relations import RELATIONS_PATH

    assert rules.RELATIONS_STALE == "RELATIONS_STALE"
    assert "RELATIONS_STALE" in (rules.__doc__ or "")
    assert RELATIONS_PATH == RELATIONS


def test_rules_module_stays_under_800_lines():
    assert Path(rules.__file__).read_bytes().count(b"\n") < 800  # what wc -l counts


def test_a_project_without_a_relations_file_and_without_relations_is_not_stale(make_project):
    assert _found(make_project) == []


def test_a_missing_relations_file_after_an_accepted_relation_is_stale(make_project):
    _relations_project(make_project)

    found = [v for v in check_project(make_project) if v.code == rules.RELATIONS_STALE]

    assert [(v.code, v.where) for v in found] == [(rules.RELATIONS_STALE, RELATIONS)]
    assert "missing" in found[0].message
    assert _found(make_project) == [(rules.RELATIONS_STALE, RELATIONS)]


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_the_render_of_the_claims_is_not_stale(make_project, ending):
    claims, facts = _relations_project(make_project)
    _write_relations(make_project, _render_relations(claims, facts).replace("\n", ending))

    assert _found(make_project) == []


def test_a_relations_file_edited_by_hand_is_stale(make_project):
    claims, facts = _relations_project(make_project)
    _write_relations(make_project, _render_relations(claims, facts).replace("COD_CLI", "COD_ALTRO"))

    found = [v for v in check_project(make_project) if v.code == rules.RELATIONS_STALE]

    assert [(v.code, v.where) for v in found] == [(rules.RELATIONS_STALE, RELATIONS)]
    assert "render of the claims" in found[0].message


def test_a_present_file_without_relations_is_compared_with_its_two_lines(make_project):
    _write_relations(make_project, "relations: []\n")
    assert _found(make_project) == [(rules.RELATIONS_STALE, RELATIONS)]
    _write_relations(make_project, "")
    assert _found(make_project) == [(rules.RELATIONS_STALE, RELATIONS)]
    _write_relations(make_project, RELATIONS_TWO_LINES)
    assert _found(make_project) == []


def test_a_refuted_relation_does_not_ask_for_a_file(make_project):
    _relations_project(make_project, status="refuted", refuted_by=["f#00000000"], refutation="orphans found")

    codes = {v.code for v in check_project(make_project)}

    assert rules.RELATIONS_STALE not in codes


@pytest.mark.parametrize("with_relation", [True, False], ids=["with a relation", "without relations"])
def test_a_relations_file_that_is_not_utf8_is_a_stale_violation_with_the_reason(make_project, with_relation):
    """Ruling R04a-16b: a relations file that is there but cannot be read is reported, not skipped."""
    if with_relation:
        _relations_project(make_project)
    _write_relations(make_project, b"\xff\xfe not utf-8\n")

    found = [v for v in check_project(make_project) if v.code == rules.RELATIONS_STALE]

    assert [(v.code, v.where) for v in found] == [(rules.RELATIONS_STALE, RELATIONS)]
    assert found[0].message.startswith("the file cannot be read: not valid UTF-8")


@pytest.mark.parametrize("with_relation", [True, False], ids=["with a relation", "without relations"])
def test_a_folder_in_the_place_of_the_relations_file_is_a_stale_violation_with_the_reason(make_project, with_relation):
    if with_relation:
        _relations_project(make_project)
    (make_project / RELATIONS).mkdir(parents=True)

    found = [v for v in check_project(make_project) if v.code == rules.RELATIONS_STALE]

    assert [(v.code, v.where) for v in found] == [(rules.RELATIONS_STALE, RELATIONS)]
    assert found[0].message == "the file cannot be read: is not an existing file"


def test_an_unreadable_landscape_is_still_left_to_its_own_violation_and_never_stale(make_project):
    _write_landscape_stale(make_project)  # a perimeter claim, so that the landscape would be compared
    (make_project / LANDSCAPE).write_bytes(b"\xff\xfe not utf-8\n")

    codes = {v.code for v in check_project(make_project)}

    assert rules.YAML in codes
    assert rules.LANDSCAPE_STALE not in codes


def test_unreadable_evidence_does_not_add_a_relations_stale_violation(make_project):
    _relations_project(make_project)
    (make_project / EVIDENCE).write_bytes(b"\xff\xfe not utf-8\n")

    codes = {v.code for v in check_project(make_project)}

    assert rules.JSON in codes
    assert rules.RELATIONS_STALE not in codes


@pytest.mark.parametrize(
    "overrides",
    [
        {"relation": {"table": "ORDINI", "columns": ["A", "B"], "parent_table": "CLIENTI", "parent_columns": ["X"]}},
        {"relation": "ORDINI"},
        {"evidence": ["f#0000dead"]},
    ],
    ids=["different lengths", "relation not an object", "unknown fact"],
)
def test_a_relation_claim_that_cannot_be_rendered_is_a_stale_violation_with_the_reason(make_project, overrides):
    _relations_project(make_project, **overrides)
    _write_relations(make_project, RELATIONS_TWO_LINES)

    found = [v for v in check_project(make_project) if v.code == rules.RELATIONS_STALE]

    assert len(found) == 1 and found[0].where == RELATIONS
    assert found[0].message.startswith("the relations cannot be rendered from the claims: claim AS-DBORDINI-001")


def test_the_two_projection_rules_are_independent(make_project):
    _relations_project(make_project)
    _write_landscape_stale(make_project)

    codes = {code for code, _ in _found(make_project)}

    assert rules.RELATIONS_STALE in codes and rules.LANDSCAPE_STALE in codes


def _write_landscape_stale(root: Path) -> None:
    """A perimeter claim for the repo of the fixture, with the hand-written landscape left as it is."""
    from sdlc_asis.writer import refresh_manifest

    facts = {row["fact_id"]: row for row in _rows(root, EVIDENCE)}
    perimeter = {
        "id": "AS-PERIM-001", "rev": 1, "statement": "Repo ba-back-end is in the perimeter.",
        "kind": "declared", "status": "declared", "evidence": list(facts), "scope": {}, "topic": "perimeter",
        "declared_by": {"kind": "none", "reason": "no-interlocutor"},
        "asset": {"section": "repos", "id": "ba-back-end", "access": "pending"},
    }
    _write_rows(root, CLAIMS, [*_rows(root, CLAIMS), perimeter])
    refresh_manifest(root)
