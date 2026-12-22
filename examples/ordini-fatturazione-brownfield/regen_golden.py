#!/usr/bin/env python3
"""Regenerate the golden of phases 1 and 3 on the demo codebase.

    python regen_golden.py [out_dir]      # default: expected/golden, next to this file

The sequence, each step a subprocess of ``sdlc-asis.py`` (documented form: no ``-I``, from a
temporary cwd, without ``PYTHONPATH``/``PYTHONIOENCODING``/``PYTHONUTF8`` in the environment):

1. build the demo in a temporary folder (``build_demo.build``);
2. ``scan``, keeping a copy of ``.work/scan/proposals.json``;
3. ``apply --accept all --by golden --date 2026-12-01``;
4. ``scan`` again (the criticality claims are now in the ledger, so ranking B differs from A);
5. ``select`` the four slices of the pilot, ranking B;
6. ``backend-extract``;
7. copy the deterministic files into ``out_dir``.

``out_dir`` receives ``phase1/``, ``phase3/`` and ``REVIEW.md``. The review table is the state of
the human review of the golden (DP21): a regeneration keeps the recorded rows of the files that
are still in the golden, adds the new ones as ``pending-human-review`` and drops the rows of
``phase1/`` and ``phase3/`` that are no longer produced. A file whose content changed keeps its
old row: look at the diff and re-review it by hand.

Only ``phase1/`` and ``phase3/`` belong to this script. Anything else under ``out_dir`` (the
``phase3-llm/`` folder of the pilot with the model, for one) is left alone, and so are its rows of
the review table, which follow the regenerated ones in the order they were recorded.

Not golden, by nature: ``.work/``, the egress and cost logs, ``decisions.md`` and
``slice-selection.json`` (machine paths or dates).

Only the standard library and PyYAML (through ``build_demo``) are used.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# .../<plugin>/examples/ordini-fatturazione-brownfield/regen_golden.py -> parents[1] = <plugin>
LAUNCHER = HERE.parents[1] / "scripts" / "sdlc-asis.py"
DEFAULT_OUT = HERE / "expected" / "golden"

DECISION_DATE = "2026-12-01"
DECIDED_BY = "golden"
PILOT_SLICES = (
    "of-legacy:it.demo.of.ordini",
    "of-legacy:it.demo.of.fatturazione",
    "of-legacy:it.demo.of.batch",
    "of-legacy:it.demo.of.export",
)
FIRST_PROPOSALS = "first-scan-proposals.json"

REVIEW_HEADER = "| File | Status | Reviewer | Date | Notes |"
REVIEW_RULE = "| --- | --- | --- | --- | --- |"
PENDING = "pending-human-review"
# The folders this script owns: it rewrites them and the review rows of their files, and nothing else.
# `phase3-llm/` starts with `phase3` but is not `phase3/`, hence the trailing slash.
GENERATED_PREFIXES = ("phase1/", "phase3/")
REVIEW_COLUMNS = 5
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

_PHASE1 = (
    "inventory.jsonl",
    "graph/layers/scan.nodes.csv",
    "graph/layers/scan.edges.csv",
    "slice-plan.md",
)
_PHASE3 = (
    "be/symbols.jsonl",
    "be/tx-boundaries.json",
    "be/jobs.json",
    "be/dead-code-candidates.csv",
    "be/extraction-report.json",
    "graph/layers/backend.nodes.csv",
    "graph/layers/backend.edges.csv",
    "graph/nodes.csv",
    "graph/edges.csv",
)


def _load_build_demo():
    spec = importlib.util.spec_from_file_location("build_demo", HERE / "build_demo.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_demo"] = module
    # No `__pycache__` inside the dataset: a test reads every file of the folder.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def _run_cli(*args: str | Path) -> None:
    """One ``sdlc-asis.py`` command as documented (R19); raises ``RuntimeError`` when it fails."""
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)], capture_output=True, env=env, cwd=scratch, check=False
        )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace") + result.stdout.decode("utf-8", "replace")
        raise RuntimeError(f"sdlc-asis {args[0]} failed with exit {result.returncode}:\n{stderr}")


def run_pipeline(out_dir: Path) -> Path:
    """Steps 1-6 into ``out_dir`` (new or empty); return the ``of-specs`` folder.

    ``out_dir`` ends up with ``of-legacy/``, ``of-specs/`` and ``first-scan-proposals.json``.
    """
    out_dir = Path(out_dir)
    _load_build_demo().build(out_dir)
    of_specs = out_dir.resolve() / "of-specs"
    proposals = of_specs / "as-is" / ".work" / "scan" / "proposals.json"
    _run_cli("scan", of_specs)
    shutil.copyfile(proposals, out_dir / FIRST_PROPOSALS)
    _run_cli("apply", of_specs, "--proposals", proposals, "--by", DECIDED_BY, "--accept", "all", "--date", DECISION_DATE)
    _run_cli("scan", of_specs)
    _run_cli(
        "select", of_specs, "--slices", ",".join(PILOT_SLICES), "--ranking", "B", "--by", DECIDED_BY, "--date", DECISION_DATE
    )
    _run_cli("backend-extract", of_specs)
    return of_specs


def golden_sources(out_dir: Path, of_specs: Path) -> dict[str, Path]:
    """Golden-relative path -> the file of a run that feeds it."""
    asis = Path(of_specs) / "as-is"
    tables = sorted((asis / "scan" / "of-legacy").glob("*.tsv"))
    if len(tables) != 1:
        raise RuntimeError(f"expected one scan table under {asis / 'scan' / 'of-legacy'}, found {len(tables)}")
    sources = {f"phase1/{rel}": asis / rel for rel in _PHASE1}
    sources[f"phase1/scan/of-legacy/{tables[0].name}"] = tables[0]
    sources["phase1/proposals.json"] = Path(out_dir) / FIRST_PROPOSALS
    sources.update({f"phase3/{rel}": asis / rel for rel in _PHASE3})
    return sources


def _review_cells(line: str) -> list[str]:
    """The five cells of a review row, always.

    Cells are split on the pipes that are not escaped (``\\|``), so a note may contain an escaped pipe. A row with
    more cells (a pipe left unescaped in the notes) gets the extra ones joined back into Notes, with the pipes
    escaped so that the row written back has five cells; a shorter row is padded with empty cells.
    """
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
    cells = [cell.strip() for cell in _UNESCAPED_PIPE.split(body)]
    if len(cells) > REVIEW_COLUMNS:
        cells = [*cells[: REVIEW_COLUMNS - 1], " \\| ".join(cells[REVIEW_COLUMNS - 1:])]
    return cells + [""] * (REVIEW_COLUMNS - len(cells))


def _read_review(path: Path) -> dict[str, list[str]]:
    """The recorded rows of a REVIEW.md, by file, in the order of the table; no file or no table: nothing recorded."""
    if not path.is_file():
        return {}
    rows: dict[str, list[str]] = {}
    for line in path.read_bytes().decode("utf-8").split("\n"):
        if not line.startswith("|"):
            continue
        cells = _review_cells(line)
        if cells[0] and cells[0] not in ("File", "---"):  # an empty first cell is a stray line, not a file
            rows[cells[0]] = cells
    return rows


def _review_text(files: list[str], recorded: dict[str, list[str]]) -> str:
    """The REVIEW.md of a regeneration: a row per regenerated file, then the recorded rows of every other file.

    The rows of ``files`` keep what was recorded for them (or start as pending). A recorded row of a file under
    ``phase1/`` or ``phase3/`` that is not in ``files`` is stale and dropped; a row of any other file is not this
    script's to judge and stays.
    """
    rows = [recorded.get(file, [file, PENDING, "", "", ""]) for file in files]
    rows += [row for file, row in recorded.items() if not file.startswith(GENERATED_PREFIXES) and file not in files]
    lines = [
        "# Golden review",
        "",
        "Human review of the golden of phases 1 and 3 on the demo codebase. The deterministic outputs are",
        "compared byte for byte by `test_ctx_pilot_golden.py`; this table records whether a person read",
        "each file and found it correct. `pending-human-review` means nobody has yet.",
        "Regenerate with `python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py`:",
        "recorded rows are kept, so re-review by hand any file whose content changed.",
        "",
        REVIEW_HEADER,
        REVIEW_RULE,
        *("| " + " | ".join(row) + " |" for row in rows),
    ]
    return "\n".join(lines) + "\n"


def write_golden(out_dir: Path, of_specs: Path, target: Path) -> None:
    """Step 7: replace ``phase1/`` and ``phase3/`` of ``target`` with the files of a run; update ``REVIEW.md``."""
    target = Path(target)
    sources = golden_sources(out_dir, of_specs)
    for phase in ("phase1", "phase3"):
        shutil.rmtree(target / phase, ignore_errors=True)
    for rel, source in sources.items():
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
    review = target / "REVIEW.md"
    text = _review_text(sorted(sources), _read_review(review))
    review.write_bytes(text.encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the golden of phases 1 and 3 on the demo codebase.")
    parser.add_argument("out_dir", nargs="?", type=Path, default=DEFAULT_OUT, help=f"default: {DEFAULT_OUT}")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            work = Path(scratch) / "pilot"
            of_specs = run_pipeline(work)
            write_golden(work, of_specs, args.out_dir)
    except (RuntimeError, FileExistsError, FileNotFoundError, ValueError) as error:
        print(f"regen_golden: {error}", file=sys.stderr)
        return 1
    print(f"golden written to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
