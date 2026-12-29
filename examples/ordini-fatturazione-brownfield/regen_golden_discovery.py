#!/usr/bin/env python3
"""Regenerate the golden of phase 0 (discovery) on the demo codebase.

    python regen_golden_discovery.py [out_dir]      # default: expected/golden, next to this file

The demo ships a ledger, a manifest and a landscape written by hand. This script takes them away and writes them
again with the real ``discovery-*`` commands, from the transcripts of the demo and from three invented inputs in
``expected/golden/phase0-input/``. Each step is a subprocess of ``sdlc-asis.py`` (documented form: no ``-I``, from a
temporary cwd, without ``PYTHONPATH``/``PYTHONIOENCODING``/``PYTHONUTF8`` in the environment):

1. build the demo in a temporary folder (``build_demo.build``) and remove from its ``as-is/`` the ledger
   (``claims.jsonl``, ``evidence.ndjson``), ``manifest.json`` and ``discovery/landscape.yaml``;
2. ``discovery-source --kind legacy`` stores the stale minutes (``verbale-avvio-2019.md``) redacted;
3. ``discovery-answers --batch P01 --md answers-P01.filled.md`` reads the filled perimeter form (four assets);
4. ``items-golden.json`` is copied to ``as-is/.work/discovery/``: the seven items of the hand-written ledger, the
   perimeter item the interview left out of scope, and the conflict group of the two foreign-key claims;
5. ``discovery-propose --items items-golden.json --items items-answers-P01.json`` (in that order);
6. ``apply --accept all --by golden --date 2026-11-21``, which renders the landscape, the assessments and the risks;
7. ``discovery-gate`` (it must exit 0);
8. copy the deterministic files into ``out_dir/phase0/``.

The two things the golden tests assert: the seven claims of the demo come back byte for byte (``claims.jsonl`` of the
demo, minus the perimeter claims), and the landscape written from the claims is the landscape written by hand.

``out_dir`` receives ``phase0/`` and the ``phase0/`` rows of ``REVIEW.md``, and nothing else: a recorded row of a file
that is still produced is kept, a new file starts as ``pending-human-review``, a row of a file that is no longer
produced goes, and every other row stays exactly as it is (``regen_golden.py`` owns the rows of ``phase1/`` and
``phase3/``, and ``phase3-llm/`` belongs to nobody). A file whose content changed keeps its old row: look at the diff
and review it again by hand.

``phase0/decisions.md`` is golden here, unlike the one of the other phases: ``--by`` and ``--date`` are arguments of
the run, so it holds no clock. ``egress-log.jsonl`` is not golden: it carries the hour of the redaction.

Only the standard library and PyYAML (through ``build_demo``) are used. ``build_demo`` and ``regen_golden`` are loaded
by path, with no bytecode written: a ``__pycache__`` inside the dataset would fail the test of the line ends.
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "expected" / "golden"
INPUT = DEFAULT_OUT / "phase0-input"

DECISION_DATE = "2026-11-21"
DECIDED_BY = "golden"
FORM_BATCH = "P01"
FORM_ROLE = "tech-lead"
FORM_NAME = "Sara Galli"
FORM_DATE = "2026-11-21"
LEGACY_SLUG = "verbale-avvio-2019"
LEGACY_TITLE = "Verbale di avvio"
LEGACY_DATE = "2019-05-06"

PHASE0 = "phase0/"
# What the run writes again: the hand-written ledger, manifest and landscape of the demo are removed first.
_TAKEN_OUT = ("claims.jsonl", "evidence.ndjson", "manifest.json", "discovery/landscape.yaml")
_WORK = ("as-is", ".work", "discovery")
# Golden path under ``phase0/`` -> the file of the run under ``as-is/``. Not golden: ``egress-log.jsonl`` (the hour).
_OUTPUTS = (
    ("claims.jsonl", "claims.jsonl"),
    ("evidence.ndjson", "evidence.ndjson"),
    ("manifest.json", "manifest.json"),
    ("decisions.md", "decisions.md"),
    ("proposals.json", ".work/discovery/proposals.json"),
    ("discovery/landscape.yaml", "discovery/landscape.yaml"),
    ("discovery/assessment.md", "discovery/assessment.md"),
    ("discovery/assessment.en.md", "discovery/assessment.en.md"),
    ("discovery/risks.md", "discovery/risks.md"),
    (f"discovery/answers-{FORM_BATCH}.md", f"discovery/answers-{FORM_BATCH}.md"),
    (f"discovery/sources/{LEGACY_SLUG}.md", f"discovery/sources/{LEGACY_SLUG}.md"),
)
_NEW_REVIEW_HEAD = (
    "# Golden review",
    "",
    "Human review of the golden files. `pending-human-review` means nobody has read the file yet.",
    "",
)


def _load(name: str) -> ModuleType:
    """Load ``<name>.py`` of this folder by path, without writing bytecode into the dataset (R03-81).

    Never ``import regen_golden``: the import would leave a ``__pycache__`` next to it.
    """
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def run_discovery(out_dir: Path) -> Path:
    """Steps 1-7 into ``out_dir`` (new or empty); return the ``of-specs`` folder.

    ``out_dir`` ends up with ``of-legacy/`` and ``of-specs/``. Raises ``RuntimeError`` when a command fails (the
    message carries what it printed) and ``FileExistsError`` when ``out_dir`` is not empty.
    """
    out_dir = Path(out_dir)
    _load("build_demo").build(out_dir)
    of_specs = out_dir.resolve() / "of-specs"
    asis = of_specs / "as-is"
    for rel in _TAKEN_OUT:
        (asis / rel).unlink()
    work = of_specs.joinpath(*_WORK)
    work.mkdir(parents=True, exist_ok=True)
    golden_items = work / "items-golden.json"
    golden_items.write_bytes((INPUT / "items-golden.json").read_bytes())
    run = _load("regen_golden")._run_cli
    run(
        "discovery-source", of_specs, "--kind", "legacy", "--slug", LEGACY_SLUG, "--title", LEGACY_TITLE,
        "--date", LEGACY_DATE, "--file", INPUT / "verbale-avvio-2019.md",
    )
    run(
        "discovery-answers", of_specs, "--batch", FORM_BATCH, "--md", INPUT / "answers-P01.filled.md",
        "--role", FORM_ROLE, "--name", FORM_NAME, "--date", FORM_DATE,
    )
    run("discovery-propose", of_specs, "--items", golden_items, "--items", work / f"items-answers-{FORM_BATCH}.json")
    run(
        "apply", of_specs, "--proposals", work / "proposals.json", "--accept", "all", "--by", DECIDED_BY,
        "--date", DECISION_DATE,
    )
    run("discovery-gate", of_specs)
    return of_specs


def golden_sources(of_specs: Path) -> dict[str, Path]:
    """Golden-relative path (``phase0/...``) -> the file of a run that feeds it."""
    asis = Path(of_specs) / "as-is"
    return {f"{PHASE0}{golden}": asis / produced for golden, produced in _OUTPUTS}


def _prune(folder: Path, keep: set[Path]) -> None:
    """Delete the files of ``folder`` that are not in ``keep``, then the folders left empty; nothing else."""
    if not folder.is_dir():
        return
    for path in sorted(folder.rglob("*"), reverse=True):  # a folder comes after what is inside it
        if path.is_file():
            if path not in keep:
                path.unlink()
        elif not any(path.iterdir()):
            path.rmdir()


def _review_text(files: list[str], current: str | None) -> str:
    """The ``REVIEW.md`` after a regeneration of phase 0: ``current`` with its ``phase0/`` rows replaced (R03-82).

    The rows of ``files`` form ONE contiguous block, in that order, each with what was recorded for it or as pending;
    the recorded rows of any other ``phase0/`` file are dropped. The block takes the place of the first ``phase0/`` row
    of ``current``, wherever it is in the table: it is not necessarily the last block, because every plan appends its own
    rows at the end of the table (contracts section 9) and a regeneration must not move them. Only when ``current`` has
    no ``phase0/`` row does the block go after the last row of the table. Every other line (the text, the header, the
    rows of the other phases) is kept exactly as it is, in order. ``current`` is ``None`` when there is no ``REVIEW.md``
    yet.
    """
    regen = _load("regen_golden")
    recorded: dict[str, list[str]] = {}
    kept: list[str] = []
    first_phase0 = -1  # the index in ``kept`` where the first phase0/ row stood
    last_row = -1  # the index in ``kept`` of the last line of the table that is not a phase0/ row
    for line in (current or "\n".join(_NEW_REVIEW_HEAD)).split("\n"):
        if line.startswith("|"):
            cells = regen._review_cells(line)
            if cells[0].startswith(PHASE0):
                recorded.setdefault(cells[0], cells)
                if first_phase0 < 0:
                    first_phase0 = len(kept)
                continue
            kept.append(line)
            last_row = len(kept) - 1
        else:
            kept.append(line)
    if first_phase0 < 0 and last_row < 0:  # no table yet: start one at the end of the text
        while kept and not kept[-1]:
            kept.pop()
        kept += ["", regen.REVIEW_HEADER, regen.REVIEW_RULE]
        last_row = len(kept) - 1
    at = first_phase0 if first_phase0 >= 0 else last_row + 1
    rows = [recorded.get(file, [file, regen.PENDING, "", "", ""]) for file in files]
    kept[at:at] = ["| " + " | ".join(row) + " |" for row in rows]
    text = "\n".join(kept)
    return text if text.endswith("\n") else text + "\n"


def write_golden(of_specs: Path, target: Path) -> None:
    """Step 8: replace ``phase0/`` of ``target`` with the files of a run, and update its rows of ``REVIEW.md``.

    Nothing else of ``target`` is touched. Every file is written as bytes (LF, UTF-8, as the run made it).
    """
    target = Path(target)
    sources = golden_sources(of_specs)
    _prune(target / "phase0", {target / rel for rel in sources})
    for rel, source in sources.items():
        destination = target / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
    review = target / "REVIEW.md"
    current = review.read_bytes().decode("utf-8") if review.is_file() else None
    review.write_bytes(_review_text(sorted(sources), current).encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the golden of phase 0 (discovery) on the demo codebase.")
    parser.add_argument("out_dir", nargs="?", type=Path, default=DEFAULT_OUT, help=f"default: {DEFAULT_OUT}")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            of_specs = run_discovery(Path(scratch) / "discovery")
            write_golden(of_specs, args.out_dir)
    except (RuntimeError, FileExistsError, FileNotFoundError, ValueError) as error:
        print(f"regen_golden_discovery: {error}", file=sys.stderr)
        return 1
    print(f"golden written to {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
