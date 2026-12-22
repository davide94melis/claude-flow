"""What ``__main__.py`` and the ``cli_<name>.py`` command modules have in common.

It is a module of its own because a command module must never import ``__main__``: under ``python -m sdlc_asis`` that
module runs as ``__main__`` and an import of it would execute it a second time. Its name does not start with ``cli_``
on purpose: the registry takes every ``cli_*`` module for a command module (see ``cli_registry``).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .writer import validate_date

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_REFUSED = 1  # `apply`: refused or undone
EXIT_USAGE = 2


def one_line(text: str) -> str:
    """Collapse every run of whitespace, line breaks included, so a violation stays on one line."""
    return " ".join(text.split())


def date_arg(value: str) -> str:
    try:
        return validate_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def slices_arg(value: str) -> list[str]:
    ids = [part.strip() for part in value.split(",") if part.strip()]
    if not ids:
        raise argparse.ArgumentTypeError("expected a comma-separated list of slice ids")
    return ids


def add_project_arguments(parser: argparse.ArgumentParser) -> None:
    """The arguments of a phase command: ``project_root``, ``--sdlc-local`` and ``--checkouts-dir``."""
    parser.add_argument("project_root", help="folder that contains as-is/")
    parser.add_argument(
        "--sdlc-local", metavar="PATH", help="the .sdlc-local.json to read (default: <project_root>/.sdlc-local.json)"
    )
    parser.add_argument(
        "--checkouts-dir",
        metavar="DIR",
        help="the folder that holds the clones of the code repos, as for validate",
    )


def paths(args: argparse.Namespace) -> tuple[Path | None, Path | None]:
    """``(--sdlc-local, --checkouts-dir)`` as paths, ``None`` when not given."""
    return (
        Path(args.sdlc_local) if args.sdlc_local else None,
        Path(args.checkouts_dir) if args.checkouts_dir else None,
    )


def not_a_directory(project_root: str) -> int:
    print(f"error: project root is not a directory: {project_root}", file=sys.stderr)
    return EXIT_USAGE
