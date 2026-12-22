"""The commands of phase 1: ``repos``, ``scan`` and ``select``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py repos <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py scan <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py select <project_root> --slices ID[,ID] --by NAME
                                                   [--ranking A|B] [--date YYYY-MM-DD]

``repos`` prints one TSV line per repo to clone, ``id  url  commit_pin  checkout path  status``, and exits 0
whatever the statuses are (2 only for a ``project_root`` that is not a directory). The status is ``ok``,
``missing`` (no folder: clone it), ``not-a-repo`` (a folder that is no git repo: do not clone over it),
``commit-missing`` (fetch), ``shallow`` (fetch the full history), ``git-missing`` (install git) or ``error``
(git refused the repo for another reason: ``scan`` shows why). The clone itself is made by the skill.

``scan`` runs phase 1 (see ``scan``): it prints ``scanned N slice(s), K proposal(s)`` and one
``wrote <path>`` line per file on stdout, and each warning as ``warning: <text>`` on stderr. Exit status: 0 done;
1 refused (the perimeter fails the gate, a measurement file would change), with ``error: <reason>`` on stderr;
2 wrong arguments, a ``project_root`` that is not a directory, or an environment that cannot serve the scan
(a checkout or git is missing). In both failures the project is untouched.

``select`` records the slices a person chose in ``as-is/slice-selection.json`` and prints its path. Exit status:
0 written; 1 refused (an unknown or not purchasable slice, a bad date or ranking), with ``error: <reason>`` on
stderr; 2 wrong arguments or a ``project_root`` that is not a directory.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .cli_registry import Handler
from .cliutil import (
    EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, date_arg, not_a_directory, one_line, paths, slices_arg,
)
from .scan import ScanEnvironmentError, ScanRefused, repo_status, scan, select


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    for name, summary in (
        ("repos", "list the repos to clone and the state of their checkouts"),
        ("scan", "phase 1: inventory, raw graph, slice metrics, the two rankings and slice-plan.md"),
    ):
        add_project_arguments(commands.add_parser(name, help=summary))
    choose = commands.add_parser("select", help="record the slices a person chose for the next phases")
    choose.add_argument("project_root", help="folder that contains as-is/")
    choose.add_argument(
        "--slices", required=True, type=slices_arg, metavar="ID[,ID]", help="slice ids, <repo>:<module>"
    )
    choose.add_argument("--by", required=True, metavar="NAME", help="who decides; written to the selection")
    choose.add_argument(
        "--ranking", default="A", choices=("A", "B"), help="the ranking the choice was made on (default: A)"
    )
    choose.add_argument("--date", type=date_arg, metavar="YYYY-MM-DD", help="date of the decision (default: today)")
    return {"repos": _repos, "scan": _scan, "select": _select}


def _repos(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        rows = repo_status(root, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except ScanRefused as exc:  # no landscape to read: no line, the reason on stderr, and still exit 0
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_OK
    for row in rows:
        print("\t".join(row))
    return EXIT_OK


def _scan(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        result = scan(root, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except ScanRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"scanned {result.slices} slice(s), {result.proposals} proposal(s)")
    for path in result.written:
        print(f"wrote {path}")
    for warning in result.warnings:
        print(f"warning: {one_line(warning)}", file=sys.stderr)
    return EXIT_OK


def _select(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    try:
        path = select(
            root, args.slices, decided_by=args.by, ranking=args.ranking, date=args.date or date.today().isoformat()
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"wrote {path.relative_to(root).as_posix()}")
    return EXIT_OK
