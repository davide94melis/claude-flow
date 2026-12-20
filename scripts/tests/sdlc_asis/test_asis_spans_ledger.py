"""Task 8 - evidence-anchor primitives of the as-is ledger.

`spans` hashes LF-normalized text and spans of it (DP2) and derives fact ids from the
anchor (DP1); `ledger` reads `claims.jsonl` and projects the last revision of each claim.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest

from sdlc_asis.ledger import Row, project_last_rev, read_jsonl, revision_errors
from sdlc_asis.spans import (
    fact_id_for,
    file_sha256,
    normalize_text,
    parse_locator,
    span_sha256,
    span_text,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write(tmp_path: Path, name: str, raw: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(raw)
    return path


# ---------------------------------------------------------------------------
# spans - normalization
# ---------------------------------------------------------------------------


def test_normalize_text_strips_bom_and_unifies_line_endings():
    assert normalize_text("\ufeffa\r\nb\rc\nd".encode()) == "a\nb\nc\nd"


def test_normalize_text_strips_only_a_leading_bom():
    assert normalize_text("a\ufeffb".encode()) == "a\ufeffb"
    assert normalize_text("\ufeff\ufeffa".encode()) == "\ufeffa"


def test_normalize_text_cr_before_crlf_is_two_line_breaks():
    assert normalize_text(b"a\r\r\nb") == "a\n\nb"


def test_normalize_text_empty_input_is_empty_text():
    assert normalize_text(b"") == ""


def test_normalize_text_rejects_non_utf8_bytes():
    with pytest.raises(UnicodeDecodeError):
        normalize_text(b"caff\xe8\n")  # latin-1 'e grave', not UTF-8


# ---------------------------------------------------------------------------
# spans - locator grammar
# ---------------------------------------------------------------------------


def test_locator_grammar():
    assert parse_locator("L7") == (7, 7)
    assert parse_locator("L2-L5") == (2, 5)
    assert parse_locator("L3-L3") == (3, 3)
    assert parse_locator("L10") == (10, 10)


@pytest.mark.parametrize(
    "locator",
    [
        "L0",  # 1-based
        "L5-L2",  # a > b
        "5-6",  # no L prefix
        "L2-",  # open range
        "",
        "L",
        "L-2",
        "l2",  # case-sensitive
        "L02",  # no leading zero
        "L2-L02",
        " L2",
        "L2 ",
        "L2\n",  # ruling R13: a trailing newline is not part of the grammar
        "L2-L3\n",
        "L1-L2-L3",
        "L1.5",
        "L\u0663",  # Arabic-Indic digit: [0-9] only, never \d
    ],
)
def test_locator_grammar_rejects_malformed(locator):
    with pytest.raises(ValueError):
        parse_locator(locator)


def test_parse_locator_rejects_a_non_string():
    with pytest.raises(ValueError):
        parse_locator(7)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# spans - span text and hash (DP2)
# ---------------------------------------------------------------------------


def test_span_hash_identical_for_crlf_and_lf(tmp_path):
    body = "riga uno\nperché due\nriga tre\n"
    (tmp_path / "lf.md").write_bytes(body.encode())
    (tmp_path / "crlf.md").write_bytes(("\ufeff" + body.replace("\n", "\r\n")).encode())
    assert span_sha256(tmp_path / "lf.md", "L2-L3") == span_sha256(tmp_path / "crlf.md", "L2-L3")
    assert span_sha256(tmp_path / "lf.md", "L2") == hashlib.sha256("perché due".encode()).hexdigest()


def test_span_hash_identical_for_cr_only_line_endings(tmp_path):
    lf = _write(tmp_path, "lf.md", b"one\ntwo\nthree\n")
    cr = _write(tmp_path, "cr.md", b"one\rtwo\rthree\r")
    assert span_sha256(cr, "L2") == span_sha256(lf, "L2") == _sha("two")
    assert span_sha256(cr, "L1-L3") == span_sha256(lf, "L1-L3") == _sha("one\ntwo\nthree")


def test_span_text_joins_lines_without_trailing_newline():
    assert span_text("a\nb\nc\n", "L1-L3") == "a\nb\nc"
    assert span_text("a\nb\nc\n", "L2") == "b"


def test_span_text_trailing_newline_or_not_gives_the_same_lines():
    with_nl, without_nl = "a\nb\nc\n", "a\nb\nc"
    for locator in ("L1", "L3", "L1-L3", "L2-L3"):
        assert span_text(with_nl, locator) == span_text(without_nl, locator)
    for text in (with_nl, without_nl):
        with pytest.raises(ValueError):
            span_text(text, "L4")


def test_span_text_only_one_trailing_newline_is_removed():
    # "a\n\n" is the lines ["a", ""]: the empty last line is addressable.
    assert span_text("a\n\n", "L2") == ""
    assert span_text("a\n\n", "L1-L2") == "a\n"
    with pytest.raises(ValueError):
        span_text("a\n\n", "L3")


def test_span_text_a_lone_newline_is_one_empty_line():
    assert span_text("\n", "L1") == ""
    with pytest.raises(ValueError):
        span_text("\n", "L2")


def test_locator_out_of_range_raises(tmp_path):
    path = _write(tmp_path, "three.md", b"a\nb\nc\n")
    with pytest.raises(ValueError):
        span_sha256(path, "L3-L9")
    with pytest.raises(ValueError):
        span_sha256(path, "L4")
    assert span_sha256(path, "L3") == _sha("c")  # the last line is in range


def test_locator_malformed_raises_from_span_text():
    with pytest.raises(ValueError):
        span_text("a\nb\n", "L2-L1")


def test_empty_file_has_no_lines(tmp_path):
    path = _write(tmp_path, "empty.md", b"")
    with pytest.raises(ValueError):
        span_sha256(path, "L1")
    with pytest.raises(ValueError):
        span_text("", "L1")
    assert file_sha256(path) == hashlib.sha256(b"").hexdigest()


def test_span_sha256_rejects_non_utf8_file(tmp_path):
    path = _write(tmp_path, "latin1.md", b"caff\xe8\n")
    with pytest.raises(UnicodeDecodeError):
        span_sha256(path, "L1")
    with pytest.raises(UnicodeDecodeError):
        file_sha256(path)


# ---------------------------------------------------------------------------
# spans - whole-file hash
# ---------------------------------------------------------------------------


def test_file_sha256_identical_for_crlf_lf_and_bom_variants(tmp_path):
    body = "riga uno\nperché due\nriga tre\n"
    variants = {
        "lf": body.encode(),
        "crlf": body.replace("\n", "\r\n").encode(),
        "cr": body.replace("\n", "\r").encode(),
        "bom_lf": ("\ufeff" + body).encode(),
        "bom_crlf": ("\ufeff" + body.replace("\n", "\r\n")).encode(),
    }
    hashes = {name: file_sha256(_write(tmp_path, f"{name}.md", raw)) for name, raw in variants.items()}
    assert set(hashes.values()) == {_sha(body)}


def test_file_sha256_keeps_the_normalized_trailing_newline(tmp_path):
    with_nl = _write(tmp_path, "with.md", b"a\n")
    without_nl = _write(tmp_path, "without.md", b"a")
    assert file_sha256(with_nl) == _sha("a\n")
    assert file_sha256(without_nl) == _sha("a")
    assert file_sha256(with_nl) != file_sha256(without_nl)


def test_file_sha256_changes_with_content(tmp_path):
    first = _write(tmp_path, "first.md", b"a\nb\n")
    second = _write(tmp_path, "second.md", b"a\nc\n")
    assert file_sha256(first) != file_sha256(second)


# ---------------------------------------------------------------------------
# spans - fact id (DP1)
# ---------------------------------------------------------------------------


def test_fact_id_is_derived_from_anchor():
    span = "0123456789abcdef" * 4
    expected = "f#" + hashlib.sha256(f"a.md\nL2\n{span}".encode()).hexdigest()[:8]
    assert fact_id_for("a.md", "L2", span) == expected
    assert fact_id_for("a.md", "L2", "0" * 64) == "f#d654b36e"  # pinned literal


def test_fact_id_depends_on_every_part_of_the_anchor():
    span = "0" * 64
    base = fact_id_for("a.md", "L2", span)
    assert fact_id_for("b.md", "L2", span) != base
    assert fact_id_for("a.md", "L3", span) != base
    assert fact_id_for("a.md", "L2", "1" * 64) != base


def test_fact_id_matches_the_evidence_schema_pattern():
    import re

    assert re.fullmatch(r"f#[0-9a-f]{8}", fact_id_for("src/A.java", "L1-L9", "f" * 64))


# ---------------------------------------------------------------------------
# ledger - reading
# ---------------------------------------------------------------------------


def _jsonl(tmp_path: Path, text: str, name: str = "claims.jsonl") -> Path:
    return _write(tmp_path, name, text.encode("utf-8"))


def test_invalid_json_line_reported_with_number(tmp_path):
    path = _jsonl(tmp_path, '{"id": "a", "rev": 1}\n{"id": "b", "rev": 1}\n{"id": "c", "re')
    rows, errors = read_jsonl(path)
    assert [row.line for row in rows] == [1, 2]
    assert [row.data["id"] for row in rows] == ["a", "b"]
    assert [number for number, _ in errors] == [3]
    assert errors[0][1]  # a non-empty message


def test_blank_lines_are_ignored_but_still_counted(tmp_path):
    path = _jsonl(tmp_path, '\n{"id": "a", "rev": 1}\n   \t\n\n{"id": "b", "rev": 1}\n\n')
    rows, errors = read_jsonl(path)
    assert errors == []
    assert [(row.line, row.data["id"]) for row in rows] == [(2, "a"), (5, "b")]


def test_json_line_that_is_not_an_object_is_an_error(tmp_path):
    path = _jsonl(tmp_path, '{"id": "a", "rev": 1}\n[1, 2]\n42\n"text"\nnull\ntrue\n{"id": "b", "rev": 1}\n')
    rows, errors = read_jsonl(path)
    assert [row.line for row in rows] == [1, 7]
    assert [number for number, _ in errors] == [2, 3, 4, 5, 6]
    assert "array" in errors[0][1]


def test_bom_and_crlf_file_still_parses(tmp_path):
    body = '{"id": "a", "rev": 1}\n{"id": "b", "rev": 1}\n'
    path = _write(tmp_path, "claims.jsonl", ("\ufeff" + body.replace("\n", "\r\n")).encode())
    rows, errors = read_jsonl(path)
    assert errors == []
    assert [(row.line, row.data["id"]) for row in rows] == [(1, "a"), (2, "b")]


def test_cr_only_file_still_parses(tmp_path):
    path = _write(tmp_path, "claims.jsonl", b'{"id": "a", "rev": 1}\r{"id": "b", "rev": 1}\r')
    rows, errors = read_jsonl(path)
    assert errors == []
    assert [row.line for row in rows] == [1, 2]


def test_unicode_line_separator_inside_a_string_does_not_shift_line_numbers(tmp_path):
    # U+2028 is legal raw inside a JSON string; str.splitlines() would split on it.
    first = json.dumps({"id": "a", "rev": 1, "statement": "x\u2028y"}, ensure_ascii=False)
    path = _jsonl(tmp_path, first + '\n{"broken\n{"id": "b", "rev": 1}\n')
    rows, errors = read_jsonl(path)
    assert [row.line for row in rows] == [1, 3]
    assert rows[0].data["statement"] == "x\u2028y"
    assert [number for number, _ in errors] == [2]


def test_empty_file_gives_no_rows_and_no_errors(tmp_path):
    assert read_jsonl(_jsonl(tmp_path, "")) == ([], [])


def test_read_jsonl_rejects_non_utf8_file(tmp_path):
    path = _write(tmp_path, "claims.jsonl", b'{"id": "caff\xe8", "rev": 1}\n')
    with pytest.raises(UnicodeDecodeError):
        read_jsonl(path)


def test_row_is_immutable():
    row = Row(line=1, data={"id": "a"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        row.line = 2  # type: ignore[misc]


# ---------------------------------------------------------------------------
# ledger - last-revision projection
# ---------------------------------------------------------------------------


def _row(line: int, **data) -> Row:
    return Row(line=line, data=data)


def test_last_rev_projection_wins():
    rows = [
        _row(1, id="AS-X-001", rev=1, status="declared"),
        _row(2, id="AS-X-002", rev=1, status="inferred"),
        _row(3, id="AS-X-001", rev=2, status="refuted"),
    ]
    projected = project_last_rev(rows)
    assert set(projected) == {"AS-X-001", "AS-X-002"}
    assert projected["AS-X-001"]["status"] == "refuted"
    assert projected["AS-X-001"] is rows[2].data
    assert projected["AS-X-002"]["status"] == "inferred"


def test_projection_picks_the_highest_rev_not_the_last_line():
    rows = [_row(1, id="a", rev=2, tag="high"), _row(2, id="a", rev=1, tag="low")]
    assert project_last_rev(rows)["a"]["tag"] == "high"


def test_projection_on_a_tie_keeps_the_later_row():
    rows = [_row(1, id="a", rev=1, tag="first"), _row(2, id="a", rev=1, tag="second")]
    assert project_last_rev(rows)["a"]["tag"] == "second"


def test_projection_skips_rows_without_a_usable_id_or_rev():
    rows = [
        _row(1, rev=1),
        _row(2, id="a"),
        _row(3, id=5, rev=1),
        _row(4, id="a", rev="2"),
        _row(5, id="a", rev=True),
        _row(6, id="a", rev=1.5),
        _row(7, id="a", rev=1, tag="good"),
    ]
    assert project_last_rev(rows) == {"a": {"id": "a", "rev": 1, "tag": "good"}}


def test_projection_of_no_rows_is_empty():
    assert project_last_rev([]) == {}


# ---------------------------------------------------------------------------
# ledger - revision order
# ---------------------------------------------------------------------------


def test_duplicate_rev_is_an_error():
    rows = [_row(1, id="a", rev=1), _row(2, id="a", rev=1)]
    errors = revision_errors(rows)
    assert [number for number, _ in errors] == [2]
    assert "a" in errors[0][1]


def test_rev_regression_is_an_error():
    rows = [_row(1, id="a", rev=1), _row(2, id="a", rev=2), _row(3, id="a", rev=1)]
    assert [number for number, _ in revision_errors(rows)] == [3]


def test_rev_is_compared_against_the_highest_seen():
    rows = [_row(1, id="a", rev=1), _row(2, id="a", rev=3), _row(3, id="a", rev=2), _row(4, id="a", rev=3)]
    assert [number for number, _ in revision_errors(rows)] == [3, 4]


def test_strictly_increasing_revs_are_clean_even_with_gaps_and_interleaving():
    rows = [
        _row(1, id="a", rev=1),
        _row(2, id="b", rev=1),
        _row(3, id="a", rev=2),
        _row(4, id="b", rev=5),
        _row(5, id="a", rev=9),
    ]
    assert revision_errors(rows) == []


def test_revision_order_is_per_id():
    rows = [_row(1, id="a", rev=3), _row(2, id="b", rev=1)]
    assert revision_errors(rows) == []


def test_revision_errors_skip_rows_without_a_usable_id_or_rev():
    rows = [
        _row(1, rev=1),
        _row(2, id="a"),
        _row(3, id=5, rev=1),
        _row(4, id="a", rev="1"),
        _row(5, id="a", rev=True),
        _row(6, id="a", rev=1),
        _row(7, id="a", rev=1.0),
        _row(8, id="a", rev=2),
    ]
    assert revision_errors(rows) == []


def test_revision_errors_of_no_rows_is_empty():
    assert revision_errors([]) == []


def test_reading_then_checking_a_ledger_file(tmp_path):
    path = _jsonl(
        tmp_path,
        "\n".join(
            [
                '{"id": "AS-X-001", "rev": 1, "status": "declared"}',
                '{"id": "AS-X-001", "rev": 2, "status": "refuted"}',
                '{"id": "AS-X-001", "rev": 2, "status": "verified"}',
            ]
        )
        + "\n",
    )
    rows, errors = read_jsonl(path)
    assert errors == []
    assert [number for number, _ in revision_errors(rows)] == [3]
    assert project_last_rev(rows)["AS-X-001"]["status"] == "verified"
