"""The commands of phase 6 (capabilities): ``capabilities-build``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py capabilities-build <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]

``capabilities-build`` runs the deterministic half of phase 6 (see ``render_capabilities`` and ``capabilities``): it groups
the graph of the whole perimeter into capabilities on three levels and writes ``as-is/capability-map.csv``, the
``capabilities`` layer of the graph (and the merged graph), ``capabilities.yaml``, ``traceability.csv`` and
``service-map.mmd``. It prints one ``wrote <path>`` line per file and then a one-line summary on stdout, and each
warning as ``warning: <text>`` on stderr. Exit status as for ``backend-extract``: 0 done; 1 refused (the project fails
the gate, a setting is invalid, a layer or the previous map is malformed); 2 wrong arguments, a ``project_root`` that is
not a directory, or a missing ``scan`` or ``backend`` layer or checkout.

``RENDERERS`` re-renders the layer and the files from the map and the ledger after an ``apply`` of the phase.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import render_capabilities
from .cli_registry import Handler, Renderer
from .cliutil import EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, not_a_directory, one_line, paths
from .scan import ScanEnvironmentError, ScanRefused


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    build = commands.add_parser(
        "capabilities-build", help="phase 6: capability map, capabilities layer, yaml, traceability and service map"
    )
    add_project_arguments(build)
    return {"capabilities-build": _capabilities_build}


def _capabilities_build(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        run = render_capabilities.capabilities_build(root, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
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


RENDERERS: dict[str, Renderer] = {"capabilities": render_capabilities.render_capabilities}
