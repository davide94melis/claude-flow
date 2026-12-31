#!/usr/bin/env python3
"""Regenerate the golden of phase 4 (``sdlc-asis-frontend``) on the demo codebase.

    python regen_golden_frontend.py [out_dir]      # default: expected/golden, next to this file

The sequence, each step a subprocess of ``sdlc-asis.py`` (documented form: no ``-I``, from a temporary cwd,
without ``PYTHONPATH``/``PYTHONIOENCODING``/``PYTHONUTF8`` in the environment):

1. ``regen_golden.run_pipeline``: build the demo, ``scan``, ``apply``, ``scan``, ``select``, ``backend-extract``;
2. ``backend-prepare``;
3. ``backend-ingest`` on the raw result of the pilot workflow (``expected/golden/phase3-llm/workflow-result.json``);
4. ``apply --accept all --by pilot --date 2026-12-22``: the project is the one "after phase 3";
5. ``frontend-extract``: the deterministic half of phase 4, static analysis only;
6. copy the eleven files of ``PHASE4_FILES`` into ``out_dir/phase4/``.

Only ``phase4/`` and its rows of ``REVIEW.md`` belong to this script: every other row of the review table is
kept byte for byte, the rows of ``phase4/`` files no longer produced are dropped and the new ones are appended as
``pending-human-review`` (only a person marks a row ``reviewed``). It does not import ``post_phase3``.

Only the standard library and ``regen_golden`` (same folder) are used.
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "expected" / "golden"
WORKFLOW_RESULT = DEFAULT_OUT / "phase3-llm" / "workflow-result.json"

DECIDED_BY = "pilot"
DECISION_DATE = "2026-12-22"
PROPOSALS = "as-is/.work/backend/proposals.json"

# The eleven files of ``frontend-extract``, relative to ``as-is/``.
PHASE4_FILES = (
    "fe/screens.json",
    "fe/navigation.json",
    "fe/navigation.graphml",
    "fe/fields.csv",
    "fe/validation-rules.json",
    "fe/extraction-report.json",
    "graph/layers/frontend.nodes.csv",
    "graph/layers/frontend.edges.csv",
    "graph/layers/frontend.frontier.csv",
    "graph/nodes.csv",
    "graph/edges.csv",
)
PHASE4_PREFIX = "phase4/"

REVIEW_HEADER = "| File | Status | Reviewer | Date | Notes |"
REVIEW_RULE = "| --- | --- | --- | --- | --- |"
PENDING = "pending-human-review"


def _load_regen_golden() -> ModuleType:
    """``regen_golden.py`` of this folder, loaded by path and without leaving a ``__pycache__`` in the dataset."""
    spec = importlib.util.spec_from_file_location("regen_golden", HERE / "regen_golden.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["regen_golden"] = module
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def run(work: Path) -> Path:
    """Steps 1-5 into ``work`` (new or empty); return the ``of-specs`` folder."""
    regen = _load_regen_golden()
    of_specs = regen.run_pipeline(Path(work))
    regen._run_cli("backend-prepare", of_specs)
    # The subprocess cwd is temporary: ``--result`` needs an absolute path.
    regen._run_cli("backend-ingest", of_specs, "--result", WORKFLOW_RESULT.resolve())
    regen._run_cli(
        "apply", of_specs, "--proposals", PROPOSALS, "--by", DECIDED_BY, "--accept", "all", "--date", DECISION_DATE
    )
    regen._run_cli("frontend-extract", of_specs)
    return of_specs


def golden_sources(of_specs: Path) -> dict[str, Path]:
    """Golden-relative path (``phase4/<rel>``) -> the file of a run that feeds it."""
    asis = Path(of_specs) / "as-is"
    return {f"{PHASE4_PREFIX}{rel}": asis / rel for rel in PHASE4_FILES}


def update_review(path: Path, files: list[str]) -> None:
    """Bring the ``phase4/`` rows of a REVIEW.md in line with ``files``; every other line stays byte for byte.

    A recorded row of a file in ``files`` stays where it is; a ``phase4/`` row of a file not in ``files`` is
    dropped; a file without a row is appended at the end as pending, with empty Reviewer and Date. A missing
    file is created with a header and the table.
    """
    path = Path(path)
    if path.is_file():
        lines = path.read_bytes().decode("utf-8").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
    else:
        lines = [
            "# Golden review",
            "",
            "Human review of the golden. `pending-human-review` means nobody has yet read the file.",
            "",
            REVIEW_HEADER,
            REVIEW_RULE,
        ]
    kept: list[str] = []
    present: set[str] = set()
    for line in lines:
        cells = line.split("|")
        name = cells[1].strip() if line.startswith("|") and len(cells) > 2 else ""
        if name.startswith(PHASE4_PREFIX):
            if name not in files or name in present:
                continue
            present.add(name)
        kept.append(line)
    kept += [f"| {name} | {PENDING} |  |  |  |" for name in files if name not in present]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\n".join(kept) + "\n").encode("utf-8"))


def write_golden(of_specs: Path, target: Path) -> None:
    """Step 6: replace ``phase4/`` of ``target`` with the files of a run; update the rows of ``REVIEW.md``."""
    target = Path(target)
    sources = golden_sources(of_specs)
    shutil.rmtree(target / "phase4", ignore_errors=True)
    for rel, source in sources.items():
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
    update_review(target / "REVIEW.md", sorted(sources))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the golden of phase 4 on the demo codebase.")
    parser.add_argument("out_dir", nargs="?", type=Path, default=DEFAULT_OUT, help=f"default: {DEFAULT_OUT}")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            of_specs = run(Path(scratch) / "pilot")
            write_golden(of_specs, args.out_dir)
    except (RuntimeError, FileExistsError, FileNotFoundError, ValueError) as error:
        print(f"regen_golden_frontend: {error}", file=sys.stderr)
        return 1
    print(f"golden written to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
