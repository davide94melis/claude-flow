"""Golden deterministico della fase 4 sul codebase demo (Task 8, DP04b-10).

Le uscite di `frontend-extract` sul progetto «dopo la fase 3» si confrontano byte per byte con
`expected/golden/phase4/`. La sequenza e' quella di `regen_golden_frontend.py`, lanciata una volta per modulo dalla
fixture `phase4_regen`: rigioco del pilota (`scan`, `apply`, `scan`, `select`, `backend-extract`, `backend-prepare`,
`backend-ingest`, `apply`) e poi `frontend-extract`.
"""
from __future__ import annotations

import csv
import re

import pytest

from ctx_helpers import DATASET, _load_example_module

GOLDEN = DATASET / "expected" / "golden"
PHASE4 = GOLDEN / "phase4"
REVIEW = GOLDEN / "REVIEW.md"
README = DATASET / "README.md"
REGEN_HINT = "python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_frontend.py"

PHASE4_GOLDEN = (
    "phase4/fe/screens.json",
    "phase4/fe/navigation.json",
    "phase4/fe/navigation.graphml",
    "phase4/fe/fields.csv",
    "phase4/fe/validation-rules.json",
    "phase4/fe/extraction-report.json",
    "phase4/graph/layers/frontend.nodes.csv",
    "phase4/graph/layers/frontend.edges.csv",
    "phase4/graph/layers/frontend.frontier.csv",
    "phase4/graph/nodes.csv",
    "phase4/graph/edges.csv",
)
REVIEW_HEADER = "| File | Status | Reviewer | Date | Notes |"
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


@pytest.fixture(scope="module")
def regen_module():
    return _load_example_module("regen_golden_frontend")


@pytest.fixture(scope="module")
def phase4_regen(regen_module, tmp_path_factory):
    out = tmp_path_factory.mktemp("phase4-golden")
    assert regen_module.main([str(out)]) == 0
    return out


def _first_difference(fresh: bytes, committed: bytes) -> str:
    fresh_lines, committed_lines = fresh.split(b"\n"), committed.split(b"\n")
    for number, (a, b) in enumerate(zip(fresh_lines, committed_lines), start=1):
        if a != b:
            return f"line {number}: fresh {a[:160]!r} != committed {b[:160]!r}"
    return f"one file is a prefix of the other ({len(fresh_lines)} vs {len(committed_lines)} lines)"


def _committed(rel: str) -> bytes:
    return (GOLDEN / rel).read_bytes()


@pytest.mark.parametrize("rel", PHASE4_GOLDEN)
def test_golden_matches_a_fresh_regeneration(phase4_regen, rel):
    fresh = (phase4_regen / rel).read_bytes()
    committed = _committed(rel)
    assert fresh == committed, (
        f"{rel} differs from a fresh regeneration; first difference at {_first_difference(fresh, committed)}.\n"
        f"If the change is intended, regenerate with `{REGEN_HINT}` and re-review the file by hand."
    )


def test_fresh_regeneration_writes_only_phase4(phase4_regen):
    produced = sorted(p.relative_to(phase4_regen).as_posix() for p in phase4_regen.rglob("*") if p.is_file())
    assert produced == sorted(PHASE4_GOLDEN + ("REVIEW.md",))


def test_regen_script_lists_exactly_the_eleven_files(regen_module):
    assert regen_module.PHASE4_PREFIX == "phase4/"
    assert len(regen_module.PHASE4_FILES) == 11
    assert [f"{regen_module.PHASE4_PREFIX}{rel}" for rel in regen_module.PHASE4_FILES] == list(PHASE4_GOLDEN)


def test_golden_folder_holds_exactly_the_listed_files():
    found = sorted(p.relative_to(GOLDEN).as_posix() for p in PHASE4.rglob("*") if p.is_file())
    assert found == sorted(PHASE4_GOLDEN)


def test_golden_files_have_no_machine_specific_content():
    for rel in PHASE4_GOLDEN:
        data = _committed(rel)
        assert b"\r" not in data, f"{rel} has a CR"
        assert data.endswith(b"\n"), f"{rel} has no final newline"
        text = data.decode("utf-8")
        assert not text.startswith("\ufeff"), f"{rel} has a BOM"
        for marker in ("C:\\", "C:/", "/home/", "/Users/", "/tmp/", "AppData"):
            assert marker not in text, f"{rel} contains {marker!r}"


def test_loading_the_script_leaves_no_bytecode_in_the_dataset(phase4_regen):
    leftovers = [path.relative_to(DATASET).as_posix() for path in DATASET.rglob("__pycache__")]
    assert leftovers == [], "the script loads regen_golden by path without writing bytecode"


def test_golden_layer_holds_the_eleven_navigation_edges_and_no_consumes():
    with (GOLDEN / "phase4/graph/layers/frontend.edges.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert sorted(row["rel"] for row in rows).count("NAVIGATES") == 11
    assert [row for row in rows if row["rel"] != "NAVIGATES"] == []


def _review_rows(text: str) -> dict[str, list[str]]:
    rows = {}
    for line in text.split("\n"):
        if line.startswith("|") and not line.startswith("| ---") and line != REVIEW_HEADER:
            body = line.strip()[1:-1]
            cells = [c.strip() for c in _UNESCAPED_PIPE.split(body)]
            rows[cells[0]] = cells
    return rows


def test_review_md_has_one_row_per_phase4_file():
    rows = _review_rows(REVIEW.read_bytes().decode("utf-8"))
    for rel in PHASE4_GOLDEN:
        assert rel in rows, f"no row for {rel}"
        _, status, reviewer, date = rows[rel][:4]
        if status == "pending-human-review":
            assert reviewer == "" and date == "", f"{rel}: pending with reviewer or date"
        else:
            assert status == "reviewed" and reviewer and date, f"{rel}: bad row {rows[rel]}"
    assert sorted(f for f in rows if f.startswith("phase4/")) == sorted(PHASE4_GOLDEN)


_REVIEW_FILE = (
    "# Golden review\n\nintro\n\n| File | Status | Reviewer | Date | Notes |\n| --- | --- | --- | --- | --- |\n"
    "| phase1/a.csv | reviewed | Someone | 2026-12-22 | ok, with \\| a pipe |\n"
    "| phase3/b.csv | pending-human-review |  |  |  |\n"
    "| phase4/old.csv | pending-human-review |  |  |  |\n"
    "| phase4/keep.csv | reviewed | Someone | 2026-12-30 | read |\n"
    "| phase3-llm/c.json | reviewed | Someone | 2026-12-22 | x |\n"
    "| phase6/d.csv | pending-human-review |  |  |  |\n"
)


def test_update_review_keeps_every_other_row_byte_for_byte(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    path.write_bytes(_REVIEW_FILE.encode("utf-8"))
    regen_module.update_review(path, ["phase4/keep.csv", "phase4/new.csv"])
    before = [line for line in _REVIEW_FILE.split("\n") if not line.startswith("| phase4/")]
    after = path.read_bytes().decode("utf-8").split("\n")
    assert [line for line in after if not line.startswith("| phase4/")] == before


def test_update_review_drops_stale_phase4_rows_and_appends_new_ones(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    path.write_bytes(_REVIEW_FILE.encode("utf-8"))
    regen_module.update_review(path, ["phase4/keep.csv", "phase4/new.csv"])
    lines = path.read_bytes().decode("utf-8").split("\n")
    assert "| phase4/old.csv | pending-human-review |  |  |  |" not in lines
    assert "| phase4/keep.csv | reviewed | Someone | 2026-12-30 | read |" in lines
    assert lines[-2] == "| phase4/new.csv | pending-human-review |  |  |  |"
    assert lines[-1] == ""
    # a second run changes nothing
    first = path.read_bytes()
    regen_module.update_review(path, ["phase4/keep.csv", "phase4/new.csv"])
    assert path.read_bytes() == first


def test_update_review_creates_the_file_when_missing(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    regen_module.update_review(path, ["phase4/x.csv"])
    text = path.read_bytes().decode("utf-8")
    assert REVIEW_HEADER in text and "| phase4/x.csv | pending-human-review |  |  |  |" in text


def test_demo_readme_lists_the_phase4_folder():
    text = README.read_bytes().decode("utf-8")
    assert "| `phase4/` |" in text
