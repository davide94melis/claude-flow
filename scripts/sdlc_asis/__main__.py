"""Command line of the as-is tooling.

    python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]

``validate`` prints one ``CODE where: message`` line per violation, then ``OK`` or
``N violation(s)``, on stdout. Notes (things that are not violations, such as a skipped
comparison) go to stderr as ``note: <text>``. Exit status: 0 no violations, 1 violations,
2 wrong arguments or a ``project_root`` that is not a directory.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence, TextIO

from .rules import Violation, check_project_report

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_USAGE = 2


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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sdlc-asis", description="Tooling of the as-is map.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="{validate}")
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


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit status (argparse exits 2 itself on bad usage)."""
    _force_utf8(sys.stdout)
    _force_utf8(sys.stderr)
    args = _build_parser().parse_args(argv)
    return _validate(args.project_root, args.sdlc_local, args.checkouts_dir)


if __name__ == "__main__":
    sys.exit(main())
