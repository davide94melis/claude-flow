"""The commands of phase 3 (backend): ``backend-extract``, ``backend-prepare`` and ``backend-ingest``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-extract <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-prepare <project_root> [--slices ID[,ID]]
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-ingest <project_root> --result PATH
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]

``backend-extract`` runs the deterministic core of phase 3 (see ``backend``) on every granted and pinned repo: it
writes ``as-is/be/symbols.jsonl``, the ``backend`` layer of the graph (and the merged graph) and
``as-is/be/extraction-report.json``, printing one ``wrote <path>`` line per file on stdout and
each warning as ``warning: <text>`` on stderr. Exit status as for ``scan``: 0 done; 1 refused (the project fails
the gate); 2 wrong arguments, a ``project_root`` that is not a directory, or a checkout or git that is missing.

``backend-prepare`` builds the egress-guarded payloads of the slices with Java files (``--slices`` or the selection) and the
arguments of the workflow ``sdlc-asis-backend-rules`` (see ``bridge``): it prints ``wrote <args.json>``, the cost estimate and
one ``skipped <slice>: <reason>`` line per slice left out. Exit status: 0 done; 1 refused (the gate, a setting, or a payload
that the egress guard blocks or refuses; the message holds counts only); 2 wrong arguments, a missing selection, a missing
scan or checkout.

``backend-ingest`` checks every citation of the workflow result (``--result``) against the sources at the pins and writes
``as-is/.work/backend/proposals.json``, printing ``wrote <path>``, ``created N, revised M, rejected K`` and one
``rejected: <what> -- <why>`` line each. Exit status: 0 done; 1 when the result held rules and every one was discarded;
2 an unreadable result or a missing ``args.json``. ``apply`` renders ``as-is/be/rules.jsonl`` after a ``backend`` proposals file.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import bridge
from .backend import backend_extract
from .cli_registry import Handler, Renderer
from .cliutil import (
    EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, not_a_directory, one_line, paths, slices_arg,
)
from .egress import EgressBlocked, EgressRefused
from .scan import ScanEnvironmentError, ScanRefused


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    extract = commands.add_parser(
        "backend-extract", help="phase 3: symbols, backend layer of the graph and extraction report"
    )
    add_project_arguments(extract)
    prepare = commands.add_parser(
        "backend-prepare", help="phase 3: egress-guarded payloads and the arguments of the backend-rules workflow"
    )
    add_project_arguments(prepare)
    prepare.add_argument(
        "--slices", type=slices_arg, metavar="ID[,ID]", help="slice ids, <repo>:<module> (default: the selection)"
    )
    ingest = commands.add_parser(
        "backend-ingest", help="phase 3: check the workflow result against the code and write the proposals"
    )
    add_project_arguments(ingest)
    ingest.add_argument("--result", required=True, metavar="PATH", help="the JSON the workflow returned")
    return {"backend-extract": _backend_extract, "backend-prepare": _backend_prepare, "backend-ingest": _backend_ingest}


def _backend_extract(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        run = backend_extract(root, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except ScanRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    for path in run.written:
        print(f"wrote {path}")
    for warning in run.warnings:
        print(f"warning: {one_line(warning)}", file=sys.stderr)
    return EXIT_OK


def _backend_prepare(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        path = bridge.prepare(root, slices=args.slices, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except (ScanRefused, EgressBlocked, EgressRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"wrote {path.relative_to(root).as_posix()}")
    for line in bridge.summary_lines(json.loads(path.read_text("utf-8"))):
        print(line)
    return EXIT_OK


def _backend_ingest(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        result = bridge.ingest(root, Path(args.result), sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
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
    return EXIT_REFUSED if result.rules_seen and not result.created else EXIT_OK


def _render_rules(root: Path) -> list[str]:
    """The render that follows an ``apply`` of ``backend`` proposals: ``as-is/be/rules.jsonl`` (see ``bridge``)."""
    try:
        bridge.render_rules(root)
    except ScanRefused as exc:
        raise ScanRefused(f"the rules were not rendered: {exc}") from exc
    return [bridge.RULES_PATH]


RENDERERS: dict[str, Renderer] = {bridge.PHASE: _render_rules}
