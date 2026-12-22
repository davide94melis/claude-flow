"""Command line of the as-is tooling.

    python plugins/sdlc-suite/scripts/sdlc-asis.py --help
    python plugins/sdlc-suite/scripts/sdlc-asis.py <command> --help

``--help`` lists every command. This module holds ``validate`` and ``apply`` and builds the parser; every other command
is registered by its own module ``sdlc_asis/cli_<name>.py`` (see ``cli_registry``), which also documents it, so a new
command does not change this file.

    python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py apply <project_root> --proposals PATH --by NAME
                                                   [--accept all|none|ID,ID] [--date YYYY-MM-DD]
                                                   [--checkouts-dir DIR]

``validate`` prints one ``CODE where: message`` line per violation, then ``OK`` or
``N violation(s)``, on stdout. Notes (things that are not violations, such as a skipped
comparison) go to stderr as ``note: <text>``. Exit status: 0 no violations, 1 violations,
2 wrong arguments or a ``project_root`` that is not a directory.

``apply`` is the only command that writes the ledger (see ``writer``): it applies the proposals
of a proposals file, all of them or the ones named by ``--accept`` (``--accept none``, or an empty value, rejects
every proposal: the ledger stays as it is and each rejection leaves its line), and logs every decision in
``as-is/decisions.md``. A relative ``--proposals`` path is looked up under ``<project_root>`` first
(``as-is/.work/scan/proposals.json`` works from anywhere), then under the current directory. On
success it prints ``applied N proposal(s): ids`` and ``rejected M proposal(s): ids`` on stdout and
exits 0. Exit status 1 means the apply was refused or undone, with ``error: <reason>`` on stderr and
the project untouched; 2 means wrong arguments or a ``project_root`` that is not a directory.
After a successful apply, the renderer that a command module registered for the phase of the proposals file (its
``RENDERERS``) writes the files of that phase: one ``wrote <path>`` line each; a phase without a renderer prints
nothing more.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Mapping, Sequence, TextIO

from . import cli_registry
from .cli_registry import Handler, Renderer
from .cliutil import (
    EXIT_OK,
    EXIT_REFUSED,
    EXIT_USAGE,
    EXIT_VIOLATIONS,
    date_arg as _date_arg,
    not_a_directory as _not_a_directory,
    one_line as _one_line,
    paths as _paths,
)
from .rules import Violation, check_project_report
from .scan import ScanRefused
from .writer import ApplyError, apply_proposals, load_proposals

ACCEPT_ALL = "all"
ACCEPT_NONE = "none"
# The order of the commands in `--help`, in the usage line and in the error of an unknown command, as it was before the
# commands moved to their own modules. Frozen: a command registered by a new module is listed after these, in the order
# it is registered, and nobody edits this tuple.
_HELP_ORDER = ("validate", "apply", "repos", "scan", "backend-extract", "select", "backend-prepare", "backend-ingest")


def _force_utf8(stream: TextIO) -> None:
    """Make ``stream`` write UTF-8, whatever the console code page.

    The embeddable Windows Python defaults to the ANSI code page (cp1252) when its output is
    piped, which cannot print every character of an Italian transcript or path. A stream
    without ``reconfigure`` (a test double) is left alone.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="backslashreplace")


def _format(violation: Violation) -> str:
    return f"{violation.code} {violation.where}: {_one_line(violation.message)}"


def _accept_arg(value: str) -> set[str] | None:
    """``all`` is ``None`` (every proposal); ``none`` (or an empty value) is the empty set: every proposal is
    rejected and logged; otherwise a comma-separated list of proposal ids."""
    if value == ACCEPT_ALL:
        return None
    if value.strip().lower() == ACCEPT_NONE or not value.strip():
        return set()
    ids = {part.strip() for part in value.split(",") if part.strip()}
    if not ids:
        raise argparse.ArgumentTypeError(
            f"expected '{ACCEPT_ALL}', '{ACCEPT_NONE}' or a comma-separated list of proposal ids"
        )
    return ids


def _add_validate(commands: argparse._SubParsersAction) -> None:
    validate = commands.add_parser("validate", help="check the as-is project under <project_root>")
    validate.add_argument("project_root", help="folder that contains as-is/")
    validate.add_argument(
        "--sdlc-local",
        metavar="PATH",
        help="the .sdlc-local.json to compare asis_repos with "
        "(default: <project_root>/.sdlc-local.json if present)",
    )
    validate.add_argument(
        "--checkouts-dir",
        metavar="DIR",
        help="the folder that holds the clones of the code repos, one folder per repo id; a relative "
        "path is relative to the current directory "
        "(default: asis_checkouts_dir of .sdlc-local.json, else <project_root>/as-is/.checkouts)",
    )


def _add_apply(commands: argparse._SubParsersAction) -> None:
    apply = commands.add_parser("apply", help="apply a proposals file to the ledger under <project_root>")
    apply.add_argument("project_root", help="folder that contains as-is/")
    apply.add_argument(
        "--proposals",
        required=True,
        metavar="PATH",
        help="the proposals file; a relative path is looked up under <project_root>, then under the current directory",
    )
    apply.add_argument("--by", required=True, metavar="NAME", help="who decides; written to as-is/decisions.md")
    apply.add_argument(
        "--accept",
        default=ACCEPT_ALL,
        type=_accept_arg,
        metavar="all|none|ID,ID",
        help="the proposals to apply; the others are rejected and logged (default: all; none rejects every proposal)",
    )
    apply.add_argument(
        "--date", type=_date_arg, metavar="YYYY-MM-DD", help="date of the decision (default: today)"
    )
    apply.add_argument(
        "--checkouts-dir",
        metavar="DIR",
        help="the folder that holds the clones of the code repos, as for validate",
    )


def _build(modules: Sequence[ModuleType] | None = None) -> tuple[argparse.ArgumentParser, dict[str, Handler]]:
    """The parser and the handler of every command.

    ``validate`` and ``apply`` are defined here; the other commands are registered by ``modules`` (default: every
    ``cli_<name>.py`` module of the package, see ``cli_registry.discover``).

    Raises:
        cli_registry.RegistryError: a module does not import, or registers a command or a phase twice.
    """
    parser = argparse.ArgumentParser(prog="sdlc-asis", description="Tooling of the as-is map.")
    commands = parser.add_subparsers(dest="command", required=True)
    _add_validate(commands)
    _add_apply(commands)
    registered, renderers = cli_registry.build(commands, cli_registry.discover() if modules is None else modules)
    cli_registry.arrange(commands, _HELP_ORDER)
    return parser, {"validate": _validate, "apply": partial(_apply, renderers=renderers), **registered}


def _build_parser() -> argparse.ArgumentParser:
    return _build()[0]


def _validate(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
    report = check_project_report(root, sdlc_local, checkouts_dir)
    for violation in report.violations:
        print(_format(violation))
    print(f"{len(report.violations)} violation(s)" if report.violations else "OK")
    for note in report.notes:
        print(f"note: {_one_line(note)}", file=sys.stderr)
    return EXIT_VIOLATIONS if report.violations else EXIT_OK


def _locate_proposals(root: Path, value: str) -> Path:
    """An absolute path as it is; a relative one under the project root if the file is there, else as given."""
    path = Path(value)
    if path.is_absolute():
        return path
    inside = root / path
    return inside if inside.is_file() else path


def _ids(ids: list[str]) -> str:
    return f": {', '.join(ids)}" if ids else ""


def _apply(args: argparse.Namespace, renderers: Mapping[str, Renderer]) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    try:
        result = apply_proposals(
            root,
            _locate_proposals(root, args.proposals),
            accept=args.accept,
            decided_by=args.by,
            date=args.date or date.today().isoformat(),
            checkouts_dir=Path(args.checkouts_dir) if args.checkouts_dir else None,
        )
    except ApplyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"applied {len(result.applied)} proposal(s){_ids(result.applied)}")
    print(f"rejected {len(result.rejected)} proposal(s){_ids(result.rejected)}")
    return _render_after_apply(root, _locate_proposals(root, args.proposals), renderers)


def _render_after_apply(root: Path, proposals: Path, renderers: Mapping[str, Renderer]) -> int:
    """After an apply, run the renderer registered for the phase of the proposals; a phase without one has no render."""
    try:
        phase = load_proposals(proposals).phase
    except (OSError, ValueError):
        return EXIT_OK  # the apply has just read this file: nothing more to say
    render = renderers.get(phase)
    if render is None:
        return EXIT_OK
    try:
        written = render(root)
    except ScanRefused as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    for path in written:
        print(f"wrote {path}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit status (argparse exits 2 itself on bad usage)."""
    _force_utf8(sys.stdout)
    _force_utf8(sys.stderr)
    try:
        parser, handlers = _build()
    except cli_registry.RegistryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    args = parser.parse_args(argv)
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
