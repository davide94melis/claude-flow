"""The commands of phase 4 (frontend): ``frontend-extract``, ``frontend-prepare`` and ``frontend-ingest``.

    python plugins/sdlc-suite/scripts/sdlc-asis.py frontend-extract <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py frontend-prepare <project_root> [--slices ID[,ID]]
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py frontend-ingest <project_root> --result PATH
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]

``frontend-extract`` runs the deterministic half of phase 4 (see ``fe_outputs``, ``fe_graph``, ``fe_markup`` and
``fe_script``): it reads every JSP, HTML and JavaScript file of the perimeter (static analysis only, no crawl), finds
the screens, the client functions, the navigation between the screens, the fields of the forms and the validation checks
of the client, and writes the ``frontend`` layer of the graph with its frontier (``frontend.nodes.csv``,
``frontend.edges.csv``, ``frontend.frontier.csv``), the merged graph, and the files of ``as-is/fe/``: ``screens.json``,
``navigation.json``, ``navigation.graphml``, ``fields.csv``, ``validation-rules.json`` and ``extraction-report.json``.
It prints one ``wrote <path>`` line per file and then a one-line summary on stdout, and each warning as
``warning: <text>`` on stderr (a missing ``backend`` layer is one: without it every call of the client goes to the
frontier). It reads the ledger too, for the states of the screens that ``apply`` has accepted (they are in
``screens.json``). Exit status as for ``backend-extract``: 0 done; 1 refused (the project fails the gate, a setting is
invalid, or a layer of the graph is incomplete or malformed); 2 wrong arguments, a ``project_root`` that is not a
directory, or a missing ``scan`` layer or checkout. Nothing is written when the command refuses.

``frontend-prepare`` builds the egress-guarded payloads of the purchased slices that hold pages or scripts (``--slices``
or the selection) and the arguments of the workflow ``sdlc-asis-frontend-rules`` (see ``bridge_frontend``): it prints
``wrote <args.json>``, the cost estimate, one ``skipped <slice>: <reason>`` line per slice left out, then for each slice
sent ``<slice>: N server rule(s) sent`` and, if a slice had secrets in the JSP tags that the egress filter does not read,
``note: <slice>: N secret value(s) in JSP tags redacted ...``. On stderr, ``warning: <slice>: no server rules reached
(the pages import no Java class)`` for a slice that has forms and no rule of the server (the rules come only from the
``IMPORTS`` of a page to a Java class). It needs the output of ``frontend-extract``. Exit status: 0 done; 1 refused (the
gate, a setting, a layer, the ledger or the facts malformed, or a payload that the egress guard blocks or refuses; the
message holds counts only); 2 wrong arguments, a missing selection, ``scan`` or ``frontend-extract`` run, or a missing
checkout.

``frontend-ingest`` checks every citation of the workflow result (``--result``) against the sources at the pins and writes
``as-is/.work/frontend/proposals.json``, printing ``wrote <path>``, ``created N, revised M, rejected K`` and one
``rejected: <what> -- <why>`` line each (see ``bridge_frontend_ingest``). Exit status: 0 done; 1 when the result held
rules or states and no proposal was born (a verdict that makes a revision is one); 2 an unreadable result or a missing
``args.json``.

``RENDERERS`` holds the render that follows an ``apply`` of the phase: ``fe/screens.json`` again, with the states the
ledger holds (DP04b-12). It does not render ``be/rules.jsonl``: the rules of the client are not rules of the server, and
that file is rendered by the next ``apply`` of phase 3.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import bridge_frontend, fe_outputs
from .cli_registry import Handler, Renderer
from .cliutil import (
    EXIT_OK, EXIT_REFUSED, EXIT_USAGE, add_project_arguments, not_a_directory, one_line, paths, slices_arg,
)
from .egress import EgressBlocked, EgressRefused
from .scan import ScanEnvironmentError, ScanRefused, _claims_last_rev
from .writer import card_hash, refresh_manifest


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    extract = commands.add_parser(
        "frontend-extract", help="phase 4: frontend layer of the graph, files of as-is/fe/ and extraction report"
    )
    add_project_arguments(extract)
    prepare = commands.add_parser(
        "frontend-prepare", help="phase 4: egress-guarded payloads and the arguments of the frontend-rules workflow"
    )
    add_project_arguments(prepare)
    prepare.add_argument(
        "--slices", type=slices_arg, metavar="ID[,ID]", help="slice ids, <repo>:<module> (default: the selection)"
    )
    ingest = commands.add_parser(
        "frontend-ingest", help="phase 4: check the workflow result against the code and write the proposals"
    )
    add_project_arguments(ingest)
    ingest.add_argument("--result", required=True, metavar="PATH", help="the JSON the workflow returned")
    return {
        "frontend-extract": _frontend_extract,
        "frontend-prepare": _frontend_prepare,
        "frontend-ingest": _frontend_ingest,
    }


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


def _frontend_prepare(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        run = bridge_frontend.prepare(root, slices=args.slices, sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
    except (ScanRefused, EgressBlocked, EgressRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ScanEnvironmentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"wrote {run.path.relative_to(root).as_posix()}")
    for line in (*bridge_frontend.summary_lines(run.args), *bridge_frontend.server_rule_lines(run.args), *run.notes):
        print(line)
    for line in run.warnings:
        print(line, file=sys.stderr)
    return EXIT_OK


def _frontend_ingest(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = paths(args)
    try:
        result = bridge_frontend.ingest(root, Path(args.result), sdlc_local=sdlc_local, checkouts_dir=checkouts_dir)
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


def _is_screen(item: object) -> bool:
    return isinstance(item, dict) and isinstance(item.get("id"), str)


def _is_client_rule(claim: dict) -> bool:
    """Whether the claim is a rule of the client: a ``behavior`` whose ``phase`` is this phase's (the prompt that made it)."""
    behavior = claim.get("behavior")
    return isinstance(behavior, dict) and behavior.get("phase") == bridge_frontend.FRONTEND.phase


def _render_frontend(root: Path | str) -> list[str]:
    """The render that follows an ``apply`` of ``frontend`` proposals: ``as-is/fe/screens.json`` with the states of the
    ledger (``fe_outputs.with_states``, the function that ``frontend-extract`` uses too).

    The file is the one ``frontend-extract`` wrote: its screens are read from it, not from the repos (the render knows
    only the project root). When the ledger holds at least one claim of this phase (a rule of the client, with
    ``behavior.phase`` ``frontend``, refuted or not, or a state), the manifest takes the prompt version ``frontend-rules``;
    when it holds a state, the ``card_hash`` of the states for ``screens.json`` too. ``be/rules.jsonl`` is not rendered:
    the rules of the client are not for it (DP04b-11).

    Raises:
        ScanRefused: ``screens.json`` is missing or is not a document of ``frontend-extract``, cannot be written, the
            ledger cannot be read, or the manifest cannot be refreshed.
    """
    root = Path(root)
    path = root / fe_outputs.SCREENS_PATH
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError as exc:
        raise ScanRefused(f"{fe_outputs.SCREENS_PATH} not found: run `frontend-extract` first") from exc
    except (OSError, ValueError) as exc:  # a folder, bytes that are not UTF-8 (a ValueError) or not JSON
        raise ScanRefused(f"{fe_outputs.SCREENS_PATH} cannot be read: {exc}") from exc
    screens = document.get("screens") if isinstance(document, dict) else None
    if not isinstance(screens, list) or not all(_is_screen(item) for item in screens):
        raise ScanRefused(f"{fe_outputs.SCREENS_PATH} is not a document of `frontend-extract`: run it again")
    claims = _claims_last_rev(root)
    try:
        path.write_bytes(fe_outputs.json_bytes(fe_outputs.with_states(document, claims)))
    except OSError as exc:
        raise ScanRefused(f"{fe_outputs.SCREENS_PATH} cannot be written: {exc}") from exc
    states = fe_outputs.state_claims(claims)
    if states or any(_is_client_rule(claim) for claim in claims.values()):
        version = bridge_frontend.PROMPT_VERSION
        try:
            refresh_manifest(
                root,
                prompt_versions={bridge_frontend.PROMPT_NAME: version},
                card_hashes={fe_outputs.SCREENS_PATH: card_hash(list(states), version)} if states else None,
            )
        except ValueError as exc:
            raise ScanRefused(f"the manifest cannot be refreshed: {exc}") from exc
    return [fe_outputs.SCREENS_PATH]


RENDERERS: dict[str, Renderer] = {bridge_frontend.PHASE: _render_frontend}
