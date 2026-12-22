"""Command line of the as-is tooling.

    python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py apply <project_root> --proposals PATH --by NAME
                                                   [--accept all|none|ID,ID] [--date YYYY-MM-DD]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py repos <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py scan <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-extract <project_root> [--sdlc-local PATH]
                                                   [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py select <project_root> --slices ID[,ID] --by NAME
                                                   [--ranking A|B] [--date YYYY-MM-DD]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-prepare <project_root> [--slices ID[,ID]]
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]
    python plugins/sdlc-suite/scripts/sdlc-asis.py backend-ingest <project_root> --result PATH
                                                   [--sdlc-local PATH] [--checkouts-dir DIR]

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

``select`` records the slices a person chose in ``as-is/slice-selection.json`` and prints its path. Exit status:
0 written; 1 refused (an unknown or not purchasable slice, a bad date or ranking), with ``error: <reason>`` on
stderr; 2 wrong arguments or a ``project_root`` that is not a directory.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Sequence, TextIO

from . import bridge
from .backend import backend_extract
from .egress import EgressBlocked, EgressRefused
from .rules import Violation, check_project_report
from .scan import ScanEnvironmentError, ScanRefused, repo_status, scan, select
from .writer import ApplyError, apply_proposals, load_proposals, validate_date

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_REFUSED = 1  # `apply`: refused or undone
EXIT_USAGE = 2
ACCEPT_ALL = "all"
ACCEPT_NONE = "none"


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


def _date_arg(value: str) -> str:
    try:
        return validate_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _slices_arg(value: str) -> list[str]:
    ids = [part.strip() for part in value.split(",") if part.strip()]
    if not ids:
        raise argparse.ArgumentTypeError("expected a comma-separated list of slice ids")
    return ids


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sdlc-asis", description="Tooling of the as-is map.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="{validate,apply,repos,scan,backend-extract,select,backend-prepare,backend-ingest}")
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
    for name, summary in (
        ("repos", "list the repos to clone and the state of their checkouts"),
        ("scan", "phase 1: inventory, raw graph, slice metrics, the two rankings and slice-plan.md"),
        ("backend-extract", "phase 3: symbols, backend layer of the graph and extraction report"),
    ):
        phase = commands.add_parser(name, help=summary)
        phase.add_argument("project_root", help="folder that contains as-is/")
        phase.add_argument(
            "--sdlc-local", metavar="PATH", help="the .sdlc-local.json to read (default: <project_root>/.sdlc-local.json)"
        )
        phase.add_argument(
            "--checkouts-dir",
            metavar="DIR",
            help="the folder that holds the clones of the code repos, as for validate",
        )
    choose = commands.add_parser("select", help="record the slices a person chose for the next phases")
    choose.add_argument("project_root", help="folder that contains as-is/")
    choose.add_argument("--slices", required=True, type=_slices_arg, metavar="ID[,ID]", help="slice ids, <repo>:<module>")
    choose.add_argument("--by", required=True, metavar="NAME", help="who decides; written to the selection")
    choose.add_argument(
        "--ranking", default="A", choices=("A", "B"), help="the ranking the choice was made on (default: A)"
    )
    choose.add_argument("--date", type=_date_arg, metavar="YYYY-MM-DD", help="date of the decision (default: today)")
    for name, summary in (
        ("backend-prepare", "phase 3: egress-guarded payloads and the arguments of the backend-rules workflow"),
        ("backend-ingest", "phase 3: check the workflow result against the code and write the proposals"),
    ):
        bridge_phase = commands.add_parser(name, help=summary)
        bridge_phase.add_argument("project_root", help="folder that contains as-is/")
        bridge_phase.add_argument(
            "--sdlc-local", metavar="PATH", help="the .sdlc-local.json to read (default: <project_root>/.sdlc-local.json)"
        )
        bridge_phase.add_argument(
            "--checkouts-dir", metavar="DIR", help="the folder that holds the clones of the code repos, as for validate"
        )
        if name == "backend-prepare":
            bridge_phase.add_argument(
                "--slices", type=_slices_arg, metavar="ID[,ID]", help="slice ids, <repo>:<module> (default: the selection)"
            )
        else:
            bridge_phase.add_argument("--result", required=True, metavar="PATH", help="the JSON the workflow returned")
    return parser


def _paths(args: argparse.Namespace) -> tuple[Path | None, Path | None]:
    """``(--sdlc-local, --checkouts-dir)`` as paths, ``None`` when not given."""
    return (
        Path(args.sdlc_local) if args.sdlc_local else None,
        Path(args.checkouts_dir) if args.checkouts_dir else None,
    )


def _not_a_directory(project_root: str) -> int:
    print(f"error: project root is not a directory: {project_root}", file=sys.stderr)
    return EXIT_USAGE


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


def _apply(args: argparse.Namespace) -> int:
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
    return _render_after_apply(root, _locate_proposals(root, args.proposals))


def _render_after_apply(root: Path, proposals: Path) -> int:
    """A ``backend`` apply is followed by the render of ``as-is/be/rules.jsonl``; any other phase has no render here."""
    try:
        phase = load_proposals(proposals).phase
    except (OSError, ValueError):
        return EXIT_OK  # the apply has just read this file: nothing more to say
    if phase != bridge.PHASE:
        return EXIT_OK
    try:
        bridge.render_rules(root)
    except ScanRefused as exc:
        print(f"error: the rules were not rendered: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"wrote {bridge.RULES_PATH}")
    return EXIT_OK


def _repos(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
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
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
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
        print(f"warning: {_one_line(warning)}", file=sys.stderr)
    return EXIT_OK


def _backend_extract(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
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
        print(f"warning: {_one_line(warning)}", file=sys.stderr)
    return EXIT_OK


def _backend_prepare(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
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
        return _not_a_directory(args.project_root)
    sdlc_local, checkouts_dir = _paths(args)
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
        print(f"rejected: {_one_line(description)} -- {_one_line(reason)}")
    return EXIT_REFUSED if result.rules_seen and not result.created else EXIT_OK


def _select(args: argparse.Namespace) -> int:
    root = Path(args.project_root)
    if not root.is_dir():
        return _not_a_directory(args.project_root)
    try:
        path = select(
            root, args.slices, decided_by=args.by, ranking=args.ranking, date=args.date or date.today().isoformat()
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"wrote {path.relative_to(root).as_posix()}")
    return EXIT_OK


_COMMANDS = {"validate": _validate, "apply": _apply, "repos": _repos, "scan": _scan, "backend-extract": _backend_extract, "select": _select,
             "backend-prepare": _backend_prepare, "backend-ingest": _backend_ingest}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit status (argparse exits 2 itself on bad usage)."""
    _force_utf8(sys.stdout)
    _force_utf8(sys.stderr)
    args = _build_parser().parse_args(argv)
    return _COMMANDS[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
