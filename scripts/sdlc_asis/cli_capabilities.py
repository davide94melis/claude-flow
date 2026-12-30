"""The commands of phase 6 (capabilities): ``capabilities-build``, ``capabilities-prepare`` and ``capabilities-ingest``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py capabilities-build <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py capabilities-prepare <project_root> [--trees ID[,ID]]
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py capabilities-ingest <project_root> --result PATH
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]

``capabilities-build`` runs the deterministic half of phase 6 (see ``render_capabilities`` and ``capabilities``): it groups
the graph of the whole perimeter into capabilities on three levels and writes ``as-is/capability-map.csv``, the
``capabilities`` layer of the graph (and the merged graph), ``capabilities.yaml``, ``traceability.csv`` and
``service-map.mmd``. It prints one ``wrote <path>`` line per file and then a one-line summary on stdout, and each
warning as ``warning: <text>`` on stderr. Exit status as for ``backend-extract``: 0 done; 1 refused (the project fails
the gate, a setting is invalid, a layer, the previous map or a line of the ledger is malformed, or a relation claim is
malformed or repeats a relation already accepted by another claim); 2 wrong arguments, a ``project_root`` that is not
a directory, or a missing ``scan`` or ``backend`` layer or checkout.

``capabilities-prepare`` builds the egress-guarded payloads of the capability trees and the arguments of the workflow
``sdlc-asis-capabilities-names`` (see ``bridge_capabilities``): it prints ``wrote <args.json>`` and the cost estimate. Exit
status: 0 done; 1 refused (the gate, a setting, or a payload that the egress guard blocks or refuses; the message holds counts
only); 2 wrong arguments, a missing map, selection, scan or checkout.

``capabilities-ingest`` checks every citation of the workflow result (``--result``) against the sources at the pins and writes
``as-is/.work/capabilities/proposals.json``, printing ``wrote <path>``, ``created N, revised M, rejected K`` and one
``rejected: <what> -- <why>`` line each. Exit status: 0 done; 1 when the map changed since ``prepare``, or the result held
names and no proposal was born (no name, no verdict); 2 an unreadable result or a missing ``args.json``.

``RENDERERS`` re-renders the layer and the files from the map and the ledger after an ``apply`` of the phase.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import bridge_capabilities, render_capabilities
from .cli_registry import Handler, Renderer
from .cliutil import EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, not_a_directory, one_line, paths
from .egress import EgressBlocked, EgressRefused
from .scan import ScanEnvironmentError, ScanRefused


def trees_arg(value: str) -> list[str]:
    """The ids of ``--trees``: a comma-separated list of level-1 capability ids, with no empty list."""
    ids = [part.strip() for part in value.split(",") if part.strip()]
    if not ids:
        raise argparse.ArgumentTypeError("expected a comma-separated list of level-1 capability ids")
    return ids


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    build = commands.add_parser(
        "capabilities-build", help="phase 6: capability map, capabilities layer, yaml, traceability and service map"
    )
    add_project_arguments(build)
    prepare = commands.add_parser(
        "capabilities-prepare",
        help="phase 6: egress-guarded payloads and the arguments of the capabilities-names workflow",
    )
    add_project_arguments(prepare)
    prepare.add_argument(
        "--trees", type=trees_arg, metavar="ID[,ID]", help="level-1 capability ids (default: every tree to name)"
    )
    ingest = commands.add_parser(
        "capabilities-ingest", help="phase 6: check the workflow result against the code and write the proposals"
    )
    add_project_arguments(ingest)
    ingest.add_argument("--result", required=True, metavar="PATH", help="the JSON the workflow returned")
    return {
        "capabilities-build": _capabilities_build,
        "capabilities-prepare": _capabilities_prepare,
        "capabilities-ingest": _capabilities_ingest,
    }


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


def _capabilities_prepare(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        path = bridge_capabilities.prepare(
            root, trees=args.trees, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir
        )
    except (ScanRefused, EgressBlocked, EgressRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"wrote {path.relative_to(root).as_posix()}")
    for line in bridge_capabilities.summary_lines(json.loads(path.read_text("utf-8"))):
        print(line)
    return EXIT_OK


def _capabilities_ingest(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        result = bridge_capabilities.ingest(
            root, Path(args.result), sdlc_local=sdlc_local, checkouts_dir=checkouts_dir
        )
    except ScanRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"wrote {result.proposals_path.relative_to(root).as_posix()}")
    print(f"created {result.created}, revised {result.revised}, rejected {len(result.rejected)}")
    for description, reason in result.rejected:
        print(f"rejected: {one_line(description)} -- {one_line(reason)}")
    return EXIT_REFUSED if result.rules_seen and not result.created and not result.revised else EXIT_OK


RENDERERS: dict[str, Renderer] = {"capabilities": render_capabilities.render_capabilities}
