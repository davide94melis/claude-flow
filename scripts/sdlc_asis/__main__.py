"""Command line of the as-is tooling.

    python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py apply <project_root> --proposals PATH --by NAME
                                                   [--accept all|ID,ID] [--date YYYY-MM-DD]
                                                   [--checkouts-dir DIR]

``validate`` prints one ``CODE where: message`` line per violation, then ``OK`` or
``N violation(s)``, on stdout. Notes (things that are not violations, such as a skipped
comparison) go to stderr as ``note: <text>``. Exit status: 0 no violations, 1 violations,
2 wrong arguments or a ``project_root`` that is not a directory.

``apply`` is the only command that writes the ledger (see ``writer``): it applies the proposals
of a proposals file, all of them or the ones named by ``--accept``, and logs every decision in
``as-is/decisions.md``. A relative ``--proposals`` path is looked up under ``<project_root>`` first
(``as-is/.work/scan/proposals.json`` works from anywhere), then under the current directory. On
success it prints ``applied N proposal(s): ids`` and ``rejected M proposal(s): ids`` on stdout and
exits 0. Exit status 1 means the apply was refused or undone, with ``error: <reason>`` on stderr and
the project untouched; 2 means wrong arguments or a ``project_root`` that is not a directory.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Sequence, TextIO

from .rules import Violation, check_project_report
from .writer import ApplyError, apply_proposals, validate_date

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_REFUSED = 1  # `apply`: refused or undone
EXIT_USAGE = 2
ACCEPT_ALL = "all"


def _force_utf8(stream: TextIO) -> None:
    """Make ``stream`` write UTF-8, whatever the console code page.

    The embeddable Windows Python defaults to the ANSI code page (cp1252) when its output is
    piped, which cannot print every character of an Italian transcript or path. A stream
    without ``reconfigure`` (a test double) is left alone.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(encoding="utf-8", errors="backslashreplace")


def _one_line(text: str) -> str:
    """Collapse every run of whitespace, line breaks included, so a violation stays on one line."""
    return " ".join(text.split())


def _format(violation: Violation) -> str:
    return f"{violation.code} {violation.where}: {_one_line(violation.message)}"


def _accept_arg(value: str) -> set[str] | None:
    """``all`` is ``None`` (every proposal); otherwise a comma-separated list of proposal ids."""
    if value == ACCEPT_ALL:
        return None
    ids = {part.strip() for part in value.split(",") if part.strip()}
    if not ids:
        raise argparse.ArgumentTypeError(f"expected '{ACCEPT_ALL}' or a comma-separated list of proposal ids")
    return ids


def _date_arg(value: str) -> str:
    try:
        return validate_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sdlc-asis", description="Tooling of the as-is map.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="{validate,apply}")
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
        metavar="all|ID,ID",
        help="the proposals to apply; the others are rejected (default: all)",
    )
    apply.add_argument(
        "--date", type=_date_arg, metavar="YYYY-MM-DD", help="date of the decision (default: today)"
    )
    apply.add_argument(
        "--checkouts-dir",
        metavar="DIR",
        help="the folder that holds the clones of the code repos, as for validate",
    )
    return parser


def _validate(project_root: str, sdlc_local: str | None, checkouts_dir: str | None) -> int:
    root = Path(project_root)
    if not root.is_dir():
        print(f"error: project root is not a directory: {project_root}", file=sys.stderr)
        return EXIT_USAGE
    report = check_project_report(
        root, Path(sdlc_local) if sdlc_local else None, Path(checkouts_dir) if checkouts_dir else None
    )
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


def _apply(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        print(f"error: project root is not a directory: {args.project_root}", file=sys.stderr)
        return EXIT_USAGE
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
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit status (argparse exits 2 itself on bad usage)."""
    _force_utf8(sys.stdout)
    _force_utf8(sys.stderr)
    args = _build_parser().parse_args(argv)
    if args.command == "apply":
        return _apply(args)
    return _validate(args.project_root, args.sdlc_local, args.checkouts_dir)


if __name__ == "__main__":
    sys.exit(main())
