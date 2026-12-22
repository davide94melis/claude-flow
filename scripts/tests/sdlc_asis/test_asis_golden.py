"""Task 17 (plan 02) - ``golden.compare_rules``: the rules extracted by the model against the planted traps.

The tests build a tiny dataset (``code/be/Foo.java`` and friends) in a temp folder and synthetic traps whose
pattern matches a known span, so every expectation is a line number the test can count. One test reads the real
``expected/traps.yaml`` of the demo to pin the field names the reader relies on.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from sdlc_asis.golden import CompareReport, compare_rules, load_rules, load_traps, recall, render_compare

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
DEMO = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"

FOO = "\n".join(
    [
        "// Rif. ultima modifica: T-1",           # 1
        "class Foo {",                             # 2
        "    void first() {",                      # 3
        "        if (a > MAX) {",                  # 4  <- trap T-A spans 4-5
        "            throw new X();",              # 5
        "        }",                               # 6
        "    }",                                   # 7
        "    void second() {",                     # 8
        "        commit();",                       # 9  <- trap T-B spans 9
        "    }",                                   # 10
        "}",                                       # 11
    ]
) + "\n"
BAR = "// Rif. ultima modifica: T-2\nclass Bar {\n    int x = 42;\n}\n"

TRAP_A = {
    "id": "T-A", "phase": 3, "file": "code/be/Foo.java", "pattern": r"if \(a > MAX\) \{\n\s+throw new X\(\);",
    "expect": {"kind": "business-rule"},
}
TRAP_B = {
    "id": "T-B", "phase": 3, "file": "code/be/Foo.java", "pattern": r"commit\(\);",
    "expect": {"kind": "transaction-boundary"},
}


def _fact(source_file: str, locator: str) -> dict:
    return {"fact_id": "f#00000000", "source_file": source_file, "locator": locator, "span_sha256": "0" * 64}


def _rule(claim_id: str, *facts: dict) -> dict:
    return {"id": claim_id, "kind": "design-recovery", "evidence": list(facts), "behavior": {"given": "g"}}


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    root = tmp_path / "dataset"
    (root / "code" / "be").mkdir(parents=True)
    (root / "code" / "be" / "Foo.java").write_bytes(FOO.encode("utf-8"))
    (root / "code" / "be" / "Bar.java").write_bytes(BAR.encode("utf-8"))
    return root


# --- hits, misses, unlisted ---------------------------------------------------------------------


def test_a_rule_overlapping_the_trap_span_is_a_hit(dataset):
    report = compare_rules([TRAP_A], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L5-L7"))], dataset_root=dataset)

    assert report.hits == [("T-A", "R-1")]
    assert report.misses == []
    assert report.unlisted == []


def test_a_rule_citing_the_same_file_without_overlap_is_a_miss_and_unlisted(dataset):
    report = compare_rules([TRAP_A], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L8-L10"))], dataset_root=dataset)

    assert report.hits == []
    assert report.misses == ["T-A"]
    assert report.unlisted == ["R-1"]


def test_the_span_bounds_are_inclusive_on_both_sides(dataset):
    before = _rule("R-before", _fact("@of-legacy/be/Foo.java", "L1-L4"))  # last line = first line of the trap
    after = _rule("R-after", _fact("@of-legacy/be/Foo.java", "L5"))  # first line = last line of the trap
    outside = _rule("R-outside", _fact("@of-legacy/be/Foo.java", "L6-L7"))

    report = compare_rules([TRAP_A], [before, after, outside], dataset_root=dataset)

    assert report.hits == [("T-A", "R-after"), ("T-A", "R-before")]
    assert report.unlisted == ["R-outside"]


def test_a_rule_on_another_file_hits_nothing(dataset):
    report = compare_rules([TRAP_A], [_rule("R-1", _fact("@of-legacy/be/Bar.java", "L1-L4"))], dataset_root=dataset)

    assert report.hits == []
    assert report.misses == ["T-A"]
    assert report.unlisted == ["R-1"]


def test_the_repo_anchor_maps_code_x_to_at_repo_x(dataset):
    # `code/be/Foo.java` <-> `@<any repo>/be/Foo.java`; the path must match whole, not by suffix.
    suffix_only = _rule("R-suffix", _fact("@of-legacy/other/be/Foo.java", "L4-L5"))
    project_relative = _rule("R-relative", _fact("as-is/discovery/notes.md", "L4-L5"))

    report = compare_rules([TRAP_A], [suffix_only, project_relative], dataset_root=dataset)

    assert report.hits == []
    assert report.unlisted == ["R-relative", "R-suffix"]


def test_one_rule_hitting_two_traps_records_both_pairs(dataset):
    wide = _rule("R-wide", _fact("@of-legacy/be/Foo.java", "L4-L9"))

    report = compare_rules([TRAP_B, TRAP_A], [wide], dataset_root=dataset)

    assert report.hits == [("T-A", "R-wide"), ("T-B", "R-wide")]
    assert report.misses == []
    assert report.unlisted == []


def test_several_rules_on_one_trap_and_several_facts_on_one_rule(dataset):
    two_facts = _rule("R-2", _fact("@of-legacy/be/Bar.java", "L1"), _fact("@of-legacy/be/Foo.java", "L9"))
    plain = _rule("R-1", _fact("@of-legacy/be/Foo.java", "L9"))

    report = compare_rules([TRAP_B], [two_facts, plain], dataset_root=dataset)

    assert report.hits == [("T-B", "R-1"), ("T-B", "R-2")]  # one pair per (trap, rule), not per fact
    assert report.unlisted == []


def test_outputs_are_sorted_whatever_the_input_order(dataset):
    rules = [_rule("R-9", _fact("@r/be/Bar.java", "L1")), _rule("R-3", _fact("@r/be/Foo.java", "L4"))]
    traps = [TRAP_B, TRAP_A]

    first = compare_rules(traps, rules, dataset_root=dataset)
    second = compare_rules(list(reversed(traps)), list(reversed(rules)), dataset_root=dataset)

    assert first == second
    assert first.hits == [("T-A", "R-3")]
    assert first.misses == ["T-B"]
    assert first.unlisted == ["R-9"]


# --- which traps count --------------------------------------------------------------------------


def test_only_phase_3_traps_of_the_four_kinds_count(dataset):
    ignored = [
        {**TRAP_A, "id": "T-P2", "phase": 2},
        {**TRAP_A, "id": "T-KIND", "expect": {"kind": "naming-discrepancy"}},
        {**TRAP_A, "id": "T-ABSENT", "absent": True, "pattern": "not in the file"},
    ]
    kinds = ("business-rule", "state-machine", "transaction-boundary", "failure-mode")
    counted = [{**TRAP_A, "id": f"T-{kind}", "expect": {"kind": kind}} for kind in kinds]
    rule = _rule("R-1", _fact("@of-legacy/be/Foo.java", "L4"))

    report = compare_rules([*ignored, *counted], [rule], dataset_root=dataset)

    assert [trap for trap, _ in report.hits] == sorted(f"T-{kind}" for kind in kinds)
    assert report.misses == []


def test_a_rule_hitting_only_an_ignored_trap_is_unlisted(dataset):
    ignored = {**TRAP_A, "phase": 2}

    report = compare_rules([ignored], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L4"))], dataset_root=dataset)

    assert report == CompareReport(hits=[], misses=[], unlisted=["R-1"], trap_spans={})


# --- the trap span ------------------------------------------------------------------------------


def test_a_zero_width_anchor_is_the_whole_file(dataset):
    # `\A(?= ... )` patterns (most of the Java traps) match with width 0 at offset 0: line 1 alone would make them
    # unhittable, so they stand for the whole file.
    lookahead_only = {**TRAP_A, "id": "T-LOOK", "pattern": r"(?sx)\A (?= .*? throw\s+new\s+X )"}
    rule = _rule("R-1", _fact("@of-legacy/be/Foo.java", "L10-L11"))

    report = compare_rules([lookahead_only], [rule], dataset_root=dataset)

    assert report.hits == [("T-LOOK", "R-1")]
    assert report.trap_spans == {"T-LOOK": "whole file"}


def test_a_zero_width_match_after_the_start_is_a_point_span(dataset):
    # Only a zero-width match at offset 0 is a whole-file anchor: a lookbehind/lookahead further down is a point.
    point = {**TRAP_B, "id": "T-POINT", "pattern": r"(?<=\n)(?=        commit\(\);)"}
    near = _rule("R-near", _fact("@of-legacy/be/Foo.java", "L9"))
    far = _rule("R-far", _fact("@of-legacy/be/Foo.java", "L10-L11"))

    report = compare_rules([point], [near, far], dataset_root=dataset)

    assert report.trap_spans == {"T-POINT": "L9"}
    assert report.hits == [("T-POINT", "R-near")]
    assert report.unlisted == ["R-far"]


def test_a_zero_width_match_at_the_end_of_the_file_is_the_last_line(dataset):
    at_end = {**TRAP_B, "id": "T-END", "pattern": r"\Z"}  # offset == len(text), after the final newline

    report = compare_rules([at_end], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L11"))], dataset_root=dataset)

    assert report.trap_spans == {"T-END": "L11"}
    assert report.hits == [("T-END", "R-1")]


def test_a_pattern_ending_in_a_newline_ends_on_the_line_of_that_newline(dataset):
    ends_in_newline = {**TRAP_B, "id": "T-NL", "pattern": r"commit\(\);\n"}
    on_the_line = _rule("R-on", _fact("@of-legacy/be/Foo.java", "L9"))
    next_line = _rule("R-next", _fact("@of-legacy/be/Foo.java", "L10"))

    report = compare_rules([ends_in_newline], [on_the_line, next_line], dataset_root=dataset)

    assert report.trap_spans == {"T-NL": "L9"}
    assert report.hits == [("T-NL", "R-on")]
    assert report.unlisted == ["R-next"]


def test_a_rule_ending_just_before_the_trap_span_misses(dataset):
    before = _rule("R-before", _fact("@of-legacy/be/Foo.java", "L2-L3"))  # the trap starts on line 4

    report = compare_rules([TRAP_A], [before], dataset_root=dataset)

    assert report.hits == []
    assert report.misses == ["T-A"]


def test_a_consuming_match_reports_its_line_range(dataset):
    report = compare_rules([TRAP_A, TRAP_B], [], dataset_root=dataset)

    assert report.trap_spans == {"T-A": "L4-L5", "T-B": "L9"}


def test_the_pattern_is_searched_with_re_m(dataset):
    anchored = {**TRAP_B, "id": "T-M", "pattern": r"^        commit\(\);$"}

    report = compare_rules([anchored], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L9"))], dataset_root=dataset)

    assert report.hits == [("T-M", "R-1")]


def test_crlf_files_count_lines_like_the_normalized_text(dataset):
    (dataset / "code" / "be" / "Foo.java").write_bytes(FOO.replace("\n", "\r\n").encode("utf-8"))

    report = compare_rules([TRAP_A], [], dataset_root=dataset)

    assert report.trap_spans == {"T-A": "L4-L5"}


# --- dataset errors and bad inputs ----------------------------------------------------------------


def test_a_pattern_that_does_not_match_its_file_is_a_dataset_error(dataset):
    broken = {**TRAP_A, "id": "T-BROKEN", "pattern": "text that is not in the file"}

    with pytest.raises(ValueError, match="T-BROKEN"):
        compare_rules([TRAP_A, broken], [], dataset_root=dataset)


def test_a_missing_trap_file_is_a_dataset_error(dataset):
    missing = {**TRAP_A, "id": "T-GONE", "file": "code/be/Gone.java"}

    with pytest.raises(ValueError, match="T-GONE"):
        compare_rules([missing], [], dataset_root=dataset)


def test_an_invalid_pattern_names_the_trap(dataset):
    invalid = {**TRAP_A, "id": "T-REGEX", "pattern": "("}

    with pytest.raises(ValueError, match="T-REGEX"):
        compare_rules([invalid], [], dataset_root=dataset)


def test_a_trap_file_outside_code_cannot_be_anchored(dataset):
    (dataset / "specs").mkdir()
    (dataset / "specs" / "x.md").write_text("commit();\n", encoding="utf-8")
    outside = {**TRAP_B, "id": "T-OUT", "file": "specs/x.md"}

    with pytest.raises(ValueError, match="T-OUT"):
        compare_rules([outside], [], dataset_root=dataset)


def test_a_rule_with_an_unresolved_fact_id_is_refused(dataset):
    raw = {"id": "R-1", "evidence": ["f#deadbeef"]}

    with pytest.raises(ValueError, match="R-1.*load_rules"):
        compare_rules([TRAP_A], [raw], dataset_root=dataset)


@pytest.mark.parametrize("evidence", ["f#deadbeef", {"fact_id": "f#1"}, 7, None])
def test_a_rule_whose_evidence_is_not_a_list_is_refused(dataset, evidence):
    with pytest.raises(ValueError, match="R-1.*evidence"):
        compare_rules([TRAP_A], [{"id": "R-1", "evidence": evidence}], dataset_root=dataset)


def test_duplicate_trap_ids_are_a_dataset_error(dataset):
    clone = {**TRAP_B, "id": "T-A"}

    with pytest.raises(ValueError, match="T-A"):
        compare_rules([TRAP_A, clone], [], dataset_root=dataset)


def test_duplicate_ids_of_traps_that_do_not_count_are_an_error_too(dataset):
    ignored = {**TRAP_A, "id": "T-DUP", "phase": 2}

    with pytest.raises(ValueError, match="T-DUP"):
        compare_rules([ignored, dict(ignored)], [], dataset_root=dataset)


def test_a_rule_without_id_is_refused(dataset):
    with pytest.raises(ValueError, match="id"):
        compare_rules([TRAP_A], [{"evidence": []}], dataset_root=dataset)


def test_a_malformed_locator_names_the_rule(dataset):
    with pytest.raises(ValueError, match="R-1"):
        compare_rules([TRAP_A], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L9-L3"))], dataset_root=dataset)


def test_the_dataset_is_only_read(dataset):
    before = {path: path.read_bytes() for path in dataset.rglob("*") if path.is_file()}

    compare_rules([TRAP_A, TRAP_B], [_rule("R-1", _fact("@of-legacy/be/Foo.java", "L4"))], dataset_root=dataset)

    assert {path: path.read_bytes() for path in dataset.rglob("*") if path.is_file()} == before


# --- render ---------------------------------------------------------------------------------------


def test_render_compare_reports_recall_hits_misses_and_unlisted():
    report = CompareReport(
        hits=[("T-A", "OF-ORD-001")], misses=["T-B", "T-C"], unlisted=["OF-ORD-002"],
        trap_spans={"T-A": "L4-L5", "T-B": "whole file", "T-C": "L9"},
    )

    text = render_compare(report)

    assert text.endswith("\n") and "\r" not in text
    assert "Recall on the traps: **1/3" in text  # a trap hit by two rules counts once
    assert "| T-A | OF-ORD-001 | L4-L5 |" in text
    misses = text.split("## Misses")[1].split("## ")[0]
    assert "- T-B (whole file)" in misses
    assert "- T-C (L9)" in misses
    unlisted = text.split("## unlisted — needs human verdict")[1]
    assert "OF-ORD-002" in unlisted


def test_render_compare_splits_the_recall_into_span_level_and_file_level_traps():
    report = CompareReport(
        hits=[("T-A", "R-1"), ("T-B", "R-1"), ("T-C", "R-2")],
        misses=["T-D", "T-E", "T-F"],
        unlisted=[],
        trap_spans={"T-A": "L4-L5", "T-B": "whole file", "T-C": "whole file", "T-D": "L9", "T-E": "whole file", "T-F": "L1"},
    )

    lines = render_compare(report).split("\n")

    assert any(line.startswith("Recall on the traps: **3/6") for line in lines)
    assert "- span-level traps: 1/3" in lines  # T-A hit; T-D, T-F missed
    assert "- file-level traps (upper bound — a hit only means the rule cites the file): 2/3" in lines
    assert "upper bound" in "\n".join(lines)


def test_render_compare_without_spans_calls_every_trap_file_level():
    report = CompareReport(hits=[("T-A", "R-1")], misses=["T-B"], unlisted=[])

    lines = render_compare(report).split("\n")

    assert "- span-level traps: 0/0" in lines
    assert "- file-level traps (upper bound — a hit only means the rule cites the file): 1/2" in lines


def test_render_compare_counts_a_trap_hit_twice_once():
    report = CompareReport(hits=[("T-A", "R-1"), ("T-A", "R-2")], misses=["T-B"], unlisted=[])

    assert "**1/2" in render_compare(report)


def test_render_compare_of_an_empty_report_is_well_formed():
    text = render_compare(CompareReport(hits=[], misses=[], unlisted=[]))

    assert "0/0" in text
    assert "## unlisted — needs human verdict" in text
    assert render_compare(CompareReport(hits=[], misses=[], unlisted=[])) == text


def test_render_compare_with_a_focus_adds_the_recall_on_those_traps():
    report = CompareReport(
        hits=[("T-A", "R-1"), ("T-C", "R-1")], misses=["T-B", "T-D"], unlisted=[],
        trap_spans={"T-A": "L4", "T-B": "L5", "T-C": "whole file", "T-D": "whole file"},
    )

    focused = render_compare(report, focus=["T-A", "T-B", "T-C"]).split("\n")
    plain = render_compare(report).split("\n")

    assert "- focus traps (T-A, T-B, T-C): 2/3" in focused
    assert not any(line.startswith("- focus traps") for line in plain)
    assert any(line.startswith("Recall on the traps: **2/4") for line in focused)  # the overall line stays


def test_render_compare_refuses_a_focus_on_a_trap_that_is_not_counted():
    report = CompareReport(hits=[("T-A", "R-1")], misses=[], unlisted=[])

    with pytest.raises(ValueError, match="T-NOPE"):
        render_compare(report, focus=["T-A", "T-NOPE"])


# --- recall -----------------------------------------------------------------------------------------


def test_recall_is_hit_traps_over_counted_traps():
    report = CompareReport(hits=[("T-A", "R-1"), ("T-A", "R-2")], misses=["T-B", "T-C"], unlisted=[])

    assert recall(report) == (1, 3)


def test_recall_can_be_restricted_to_some_traps():
    report = CompareReport(hits=[("T-A", "R-1"), ("T-C", "R-1")], misses=["T-B", "T-D"], unlisted=[])

    assert recall(report, ["T-A", "T-B"]) == (1, 2)
    assert recall(report, iter(["T-C"])) == (1, 1)  # any iterable
    assert recall(report, []) == (0, 0)


def test_recall_refuses_an_id_that_is_not_a_counted_trap():
    report = CompareReport(hits=[("T-A", "R-1")], misses=["T-B"], unlisted=[])

    with pytest.raises(ValueError, match="T-NOPE"):
        recall(report, ["T-A", "T-NOPE"])


def test_recall_of_an_empty_report_is_zero_over_zero():
    assert recall(CompareReport(hits=[], misses=[], unlisted=[])) == (0, 0)


# --- loading --------------------------------------------------------------------------------------


def test_load_traps_reads_the_yaml_list(tmp_path):
    path = tmp_path / "traps.yaml"
    path.write_text(yaml.safe_dump([TRAP_A, TRAP_B]), encoding="utf-8")

    assert load_traps(path) == [TRAP_A, TRAP_B]


def test_load_traps_refuses_a_document_that_is_not_a_list(tmp_path):
    path = tmp_path / "traps.yaml"
    path.write_text("a: 1\n", encoding="utf-8")

    with pytest.raises(ValueError, match="list"):
        load_traps(path)


def _write_project(root: Path, rules: list[dict], facts: list[dict]) -> None:
    (root / "as-is" / "be").mkdir(parents=True)
    (root / "as-is" / "be" / "rules.jsonl").write_text(
        "".join(json.dumps(rule) + "\n" for rule in rules), encoding="utf-8"
    )
    (root / "as-is" / "evidence.ndjson").write_text(
        "".join(json.dumps(fact) + "\n" for fact in facts), encoding="utf-8"
    )


def test_load_rules_resolves_the_fact_ids_of_each_rule(tmp_path):
    fact_a = {**_fact("@of-legacy/be/Foo.java", "L4-L5"), "fact_id": "f#aaaaaaaa"}
    fact_b = {**_fact("@of-legacy/be/Foo.java", "L9"), "fact_id": "f#bbbbbbbb"}
    unrelated = {**_fact("@of-legacy/be/Bar.java", "L1"), "fact_id": "f#cccccccc"}
    _write_project(
        tmp_path,
        [{"id": "R-1", "evidence": ["f#aaaaaaaa", "f#bbbbbbbb"]}, {"id": "R-2", "evidence": ["f#aaaaaaaa"]}],
        [fact_a, fact_b, unrelated],
    )

    rules = load_rules(tmp_path)

    assert [rule["id"] for rule in rules] == ["R-1", "R-2"]
    assert rules[0]["evidence"] == [fact_a, fact_b]
    assert rules[1]["evidence"] == [fact_a]


def test_load_rules_refuses_a_fact_id_missing_from_the_ledger(tmp_path):
    _write_project(tmp_path, [{"id": "R-1", "evidence": ["f#deadbeef"]}], [])

    with pytest.raises(ValueError, match="R-1.*f#deadbeef"):
        load_rules(tmp_path)


@pytest.mark.parametrize("evidence", [None, "f#aaaaaaaa", 3])
def test_load_rules_refuses_an_evidence_that_is_not_a_list(tmp_path, evidence):
    _write_project(tmp_path, [{"id": "R-1", "evidence": evidence}], [])

    with pytest.raises(ValueError, match="R-1.*evidence"):
        load_rules(tmp_path)


def test_load_rules_of_a_project_without_rules_is_empty(tmp_path):
    _write_project(tmp_path, [], [])

    assert load_rules(tmp_path) == []


def test_load_rules_then_compare_rules_end_to_end(tmp_path, dataset):
    fact = {**_fact("@of-legacy/be/Foo.java", "L5"), "fact_id": "f#aaaaaaaa"}
    _write_project(tmp_path, [{"id": "R-1", "evidence": ["f#aaaaaaaa"]}], [fact])

    report = compare_rules([TRAP_A, TRAP_B], load_rules(tmp_path), dataset_root=dataset)

    assert report.hits == [("T-A", "R-1")]
    assert report.misses == ["T-B"]


# --- the real traps of the demo -------------------------------------------------------------------

ELIGIBLE_ON_THE_DEMO = ["T-BE-03", "T-BE-04", "T-BE-05", "T-BE-06", "T-BE-07", "T-BE-08", "T-DB-06", "T-FE-01"]


def test_every_eligible_trap_of_the_demo_anchors_in_its_file():
    traps = load_traps(DEMO / "expected" / "traps.yaml")

    report = compare_rules(traps, [], dataset_root=DEMO)  # a trap that does not match raises

    assert report.misses == ELIGIBLE_ON_THE_DEMO
    assert set(report.trap_spans) == set(ELIGIBLE_ON_THE_DEMO)


def test_a_rule_on_the_real_invoice_transaction_hits_t_be_07():
    traps = load_traps(DEMO / "expected" / "traps.yaml")
    probe = compare_rules([t for t in traps if t["id"] == "T-BE-07"], [], dataset_root=DEMO)
    first_line = int(probe.trap_spans["T-BE-07"].split("-")[0].lstrip("L"))
    rule = _rule(
        "R-real", _fact("@of-legacy/be/src/main/java/it/demo/of/fatturazione/InvoiceService.java", f"L{first_line}")
    )

    report = compare_rules(traps, [rule], dataset_root=DEMO)

    assert ("T-BE-07", "R-real") in report.hits
    assert report.unlisted == []
