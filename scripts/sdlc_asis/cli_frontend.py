"""The commands of phase 4 (frontend): ``frontend-extract``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py frontend-extract <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]

``frontend-extract`` runs the deterministic half of phase 4 (see ``fe_outputs``, ``fe_graph``, ``fe_markup`` and
``fe_script``): it reads every JSP, HTML and JavaScript file of the perimeter (static analysis only, no crawl), finds
the screens, the client functions, the navigation between the screens, the fields of the forms and the validation checks
of the client, and writes the ``frontend`` layer of the graph with its frontier (``frontend.nodes.csv``,
``frontend.edges.csv``, ``frontend.frontier.csv``), the merged graph, and the files of ``as-is/fe/``: ``screens.json``,
``navigation.json``, ``navigation.graphml``, ``fields.csv``, ``validation-rules.json`` and ``extraction-report.json``.
It prints one ``wrote <path>`` line per file and then a one-line summary on stdout, and each warning as
``warning: <text>`` on stderr (a missing ``backend`` layer is one: without it every call of the client goes to the
frontier). Exit status as for ``backend-extract``: 0 done; 1 refused (the project fails the gate, a setting is invalid,
or a layer of the graph is incomplete or malformed); 2 wrong arguments, a ``project_root`` that is not a directory, or a
missing ``scan`` layer or checkout. Nothing is written when the command refuses.

Phase 4 renders nothing after ``apply`` yet, so the module has no ``RENDERERS``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import fe_outputs
from .cli_registry import Handler
from .cliutil import EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, not_a_directory, one_line, paths
from .scan import ScanEnvironmentError, ScanRefused


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    extract = commands.add_parser(
        "frontend-extract", help="phase 4: frontend layer of the graph, files of as-is/fe/ and extraction report"
    )
    add_project_arguments(extract)
    return {"frontend-extract": _frontend_extract}


def _frontend_extract(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        run = fe_outputs.extract(root, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except ScanRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    for path in run.written:
        print(f"wrote {path}")
    print(run.summary)
    for warning in run.warnings:
        print(f"warning: {one_line(warning)}", file=sys.stderr)
    return EXIT_OK
