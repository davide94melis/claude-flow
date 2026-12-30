"""Golden deterministico della fase 6 sul codebase demo (Task 11, DP04d-14).

Le uscite di `capabilities-build` dopo il replay del pilota (nessun nome del modello) si confrontano byte per
byte con `expected/golden/phase6/`. La sequenza e' quella di `regen_golden_capabilities.py`, lanciata una volta per
modulo dalla fixture `phase6_regen`.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from ctx_helpers import DATASET, _load_example_module

GOLDEN = DATASET / "expected" / "golden"
PHASE6 = GOLDEN / "phase6"
REVIEW = GOLDEN / "REVIEW.md"
README = DATASET / "README.md"
REGEN_HINT = "python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_capabilities.py"

PHASE6_GOLDEN = (
    "phase6/capability-map.csv",
    "phase6/capabilities.yaml",
    "phase6/traceability.csv",
    "phase6/service-map.mmd",
    "phase6/graph/layers/capabilities.nodes.csv",
    "phase6/graph/layers/capabilities.edges.csv",
    "phase6/graph/layers/capabilities.frontier.csv",
    "phase6/graph/nodes.csv",
    "phase6/graph/edges.csv",
)
REVIEW_HEADER = "| File | Status | Reviewer | Date | Notes |"
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


@pytest.fixture(scope="module")
def regen_module():
    return _load_example_module("regen_golden_capabilities")


@pytest.fixture(scope="module")
def phase6_regen(regen_module, tmp_path_factory):
    out = tmp_path_factory.mktemp("phase6-golden")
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


@pytest.mark.parametrize("rel", PHASE6_GOLDEN)
def test_golden_matches_a_fresh_regeneration(phase6_regen, rel):
    fresh = (phase6_regen / rel).read_bytes()
    committed = _committed(rel)
    assert fresh == committed, (
        f"{rel} differs from a fresh regeneration; first difference at {_first_difference(fresh, committed)}.\n"
        f"If the change is intended, regenerate with `{REGEN_HINT}` and re-review the file by hand."
    )


def test_fresh_regeneration_writes_only_phase6(phase6_regen):
    produced = sorted(p.relative_to(phase6_regen).as_posix() for p in phase6_regen.rglob("*") if p.is_file())
    assert produced == sorted(PHASE6_GOLDEN + ("REVIEW.md",))


def test_golden_folder_holds_exactly_the_listed_files():
    found = sorted(p.relative_to(GOLDEN).as_posix() for p in PHASE6.rglob("*") if p.is_file())
    assert found == sorted(PHASE6_GOLDEN)


def test_golden_files_have_no_machine_specific_content():
    for rel in PHASE6_GOLDEN:
        data = _committed(rel)
        assert b"\r" not in data, f"{rel} has a CR"
        assert data.endswith(b"\n"), f"{rel} has no final newline"
        text = data.decode("utf-8")
        assert not text.startswith("\ufeff"), f"{rel} has a BOM"
        for marker in ("C:\\", "C:/", "/home/", "/Users/", "/tmp/", "AppData"):
            assert marker not in text, f"{rel} contains {marker!r}"


def test_golden_capabilities_have_no_model_name():
    document = yaml.safe_load(_committed("phase6/capabilities.yaml").decode("utf-8"))
    assert document["capabilities"], "no capability in the golden"
    assert [c["id"] for c in document["capabilities"] if c.get("name") is not None] == []


def _review_rows(text: str) -> dict[str, list[str]]:
    rows = {}
    for line in text.split("\n"):
        if line.startswith("|") and not line.startswith("| ---") and line != REVIEW_HEADER:
            body = line.strip()[1:-1]
            cells = [c.strip() for c in _UNESCAPED_PIPE.split(body)]
            rows[cells[0]] = cells
    return rows


def test_review_md_has_one_row_per_phase6_file():
    rows = _review_rows(REVIEW.read_bytes().decode("utf-8"))
    for rel in PHASE6_GOLDEN:
        assert rel in rows, f"no row for {rel}"
        _, status, reviewer, date = rows[rel][:4]
        if status == "pending-human-review":
            assert reviewer == "" and date == "", f"{rel}: pending with reviewer or date"
        else:
            assert status == "reviewed" and reviewer and date, f"{rel}: bad row {rows[rel]}"
    assert sorted(f for f in rows if f.startswith("phase6/")) == sorted(PHASE6_GOLDEN)


_REVIEW_FILE = (
    "# Golden review\n\nintro\n\n| File | Status | Reviewer | Date | Notes |\n| --- | --- | --- | --- | --- |\n"
    "| phase1/a.csv | reviewed | Someone | 2026-12-22 | ok, with \\| a pipe |\n"
    "| phase3/b.csv | pending-human-review |  |  |  |\n"
    "| phase6/old.csv | pending-human-review |  |  |  |\n"
    "| phase6/keep.csv | reviewed | Someone | 2026-12-30 | read |\n"
    "| phase3-llm/c.json | reviewed | Someone | 2026-12-22 | x |\n"
)


def test_update_review_keeps_every_other_row_byte_for_byte(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    path.write_bytes(_REVIEW_FILE.encode("utf-8"))
    regen_module.update_review(path, ["phase6/keep.csv", "phase6/new.csv"])
    before = [line for line in _REVIEW_FILE.split("\n") if not line.startswith("| phase6/")]
    after = path.read_bytes().decode("utf-8").split("\n")
    assert [line for line in after if not line.startswith("| phase6/")] == before


def test_update_review_drops_stale_phase6_rows_and_appends_new_ones(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    path.write_bytes(_REVIEW_FILE.encode("utf-8"))
    regen_module.update_review(path, ["phase6/keep.csv", "phase6/new.csv"])
    lines = path.read_bytes().decode("utf-8").split("\n")
    assert "| phase6/old.csv | pending-human-review |  |  |  |" not in lines
    assert "| phase6/keep.csv | reviewed | Someone | 2026-12-30 | read |" in lines
    assert lines[-2] == "| phase6/new.csv | pending-human-review |  |  |  |"
    assert lines[-1] == ""
    # a second run changes nothing
    first = path.read_bytes()
    regen_module.update_review(path, ["phase6/keep.csv", "phase6/new.csv"])
    assert path.read_bytes() == first


def test_update_review_creates_the_file_when_missing(regen_module, tmp_path):
    path = tmp_path / "REVIEW.md"
    regen_module.update_review(path, ["phase6/x.csv"])
    text = path.read_bytes().decode("utf-8")
    assert REVIEW_HEADER in text and "| phase6/x.csv | pending-human-review |  |  |  |" in text


def test_demo_readme_lists_the_phase6_folder():
    text = README.read_bytes().decode("utf-8")
    assert "| `phase6/` |" in text
