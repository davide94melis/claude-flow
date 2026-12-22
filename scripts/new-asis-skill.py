#!/usr/bin/env python3
"""Create the skeleton of a new as-is phase (plan 02b, decision DP25).

    python plugins/sdlc-suite/scripts/new-asis-skill.py <phase> [--plugin-root DIR]

``<phase>`` is one of ``sdlc_asis.phases.PHASE_ORDER``: discovery, scan, db, backend, frontend, integrations,
capabilities, spec. The script writes three files under the plugin root and then wires the skill in:

* ``skills/sdlc-asis-<phase>/SKILL.md``, from ``templates/asis/skill-stub.md``: a skill that passes the structural
  tests of the as-is skills (frontmatter, sections, rule sentences, commit block) and runs ``validate`` only;
* ``templates/asis/phases/<phase>.json``: the contract of the phase (DP24) with ``commands: ["validate"]``, empty
  ``entry`` and ``exit``, ``gate: false`` and the graph layer of the phase (``null`` for ``discovery`` and ``spec``);
* ``scripts/sdlc_asis/cli_<phase>.py``: a command module whose ``register`` registers nothing (see ``cli_registry``).

It then runs ``inject-asis-common.py --skills-dir <root>/skills`` (never ``--replace``), which adds the shared
"Contesto as-is" block to the new SKILL.md. So the first commit of the plan that implements a phase brings its skill
into the plugin with the suite green, and nobody edits a shared file to add it.

``--plugin-root`` (default: the plugin this script belongs to) is the tree that receives the files. The stub, the
schema, ``skills/``, ``sdlc_asis/`` (the package that validates the contract) and the inject script are all taken from
that tree, so a plugin root must hold ``scripts/sdlc_asis``, ``templates/asis`` and ``skills``.

Exit status: 0 done; 1 refused because one of the three files exists (nothing is written), or
``inject-asis-common.py`` failed after the files were written (the message names them); 2 wrong arguments (an unknown
phase) or a plugin root that cannot generate: a package that does not import, no stub, a stub with a stray token, no
inject script, a contract its own schema refuses or a schema that cannot be loaded (all checked before the first
write), or a file that cannot be written (the message names the files already written).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, NamedTuple

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
STUB = ("templates", "asis", "skill-stub.md")
INJECT = ("scripts", "inject-asis-common.py")
TOKEN = re.compile(r"@@[A-Z]+@@")

# The module of the commands of a phase. It registers nothing: the plan that implements the phase fills it in.
CLI_MODULE = '''"""The commands of phase @@NUMBER@@ (@@PHASE@@): none yet.

``scripts/new-asis-skill.py`` generated this module so that the phase exists in the plugin from the first commit of
the plan that implements it. ``register`` adds the subcommands of the phase to ``commands`` (the subparsers action of
``sdlc-asis.py``) and returns their handlers by name. If the phase renders files after ``apply``, a ``RENDERERS``
dict maps ``"@@PHASE@@"`` to the function that writes them and returns the paths it wrote. The contract is described
in ``cli_registry``; no other file changes to add a command.
"""
from __future__ import annotations

import argparse

from .cli_registry import Handler


def register(commands: argparse._SubParsersAction) -> dict[str, Handler]:
    return {}
'''


class _Cannot(Exception):
    """The plugin root cannot generate (exit 2); the message says why."""


class Package(NamedTuple):
    """What the generator takes from the ``sdlc_asis`` package of the tree that is written."""

    phase_order: tuple[str, ...]
    layers: tuple[str, ...]
    validate_contract: Callable[[dict, str], None]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = _plugin_root(argv)
    try:
        package = _import_package(root)
    except _Cannot as exc:
        return _usage_error(str(exc))

    args = _parser(package.phase_order).parse_args(argv)
    phase = args.phase
    paths = _targets(root, phase)

    taken = [_rel(root, path) for path in paths.values() if path.exists() or path.is_symlink()]
    if taken:
        print(f"error: nothing written: already there: {', '.join(taken)}", file=sys.stderr)
        return EXIT_REFUSED

    contract = _contract(phase, package.phase_order, package.layers)
    try:
        package.validate_contract(contract, f"{phase}.json")
    except Exception as exc:  # the schema refuses it (ValueError) or cannot be loaded: missing, malformed
        return _usage_error(f"the contract generated for {phase!r} is not valid: {_describe(exc)}")
    stub_path = root.joinpath(*STUB)
    try:
        stub = stub_path.read_text(encoding="utf-8")  # universal newlines: a CRLF checkout reads as LF
    except (OSError, UnicodeError) as exc:
        return _usage_error(f"cannot read {_rel(root, stub_path)}: {exc}")

    values = _values(contract)
    skill = _render(stub, values)
    stray = sorted(set(TOKEN.findall(skill)))
    if stray:
        return _usage_error(f"{_rel(root, stub_path)} holds tokens that have no value: {', '.join(stray)}")
    inject = root.joinpath(*INJECT)
    if not inject.is_file():  # else the three files would be written and the skill never wired in
        return _usage_error(f"{_rel(root, inject)} is not a file: the new skill could not be wired in")
    contents = (
        (paths["skill"], skill),
        (paths["contract"], json.dumps(contract, ensure_ascii=False, indent=2) + "\n"),
        (paths["cli"], _render(CLI_MODULE, values)),
    )

    written: list[str] = []
    for path, text in contents:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))  # UTF-8 without BOM, LF, on every platform
        except OSError as exc:
            return _usage_error(f"cannot write {_rel(root, path)}: {exc}; already written: {_listed(written)}")
        written.append(_rel(root, path))
        print(f"wrote {written[-1]}")

    sys.stdout.flush()  # the output of the child follows ours in the same stream
    run = subprocess.run([sys.executable, str(inject), "--skills-dir", str(root / "skills")])
    if run.returncode != 0:
        print(
            f"error: {_rel(root, inject)} exited {run.returncode}; the files are already written: {_listed(written)}",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    return EXIT_OK


def _import_package(root: Path) -> Package:
    """Import ``sdlc_asis`` from ``<root>/scripts``: the package that validates the contract and holds the schema is
    the one of the tree that is written. Any failure of that package, a ``SyntaxError`` included, is ``_Cannot``."""
    folder = root / "scripts" / "sdlc_asis"
    if not folder.is_dir():
        raise _Cannot(f"{root} is not a plugin root: there is no scripts/sdlc_asis package in it")
    sys.path.insert(0, str(root / "scripts"))
    try:
        from sdlc_asis import graph, phases

        return Package(phases.PHASE_ORDER, graph.LAYER_ORDER, phases.validate_contract)
    except Exception as exc:
        raise _Cannot(f"cannot import sdlc_asis from {folder}: {_describe(exc)}") from exc


def _describe(exc: Exception) -> str:
    return str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"


def _plugin_root(argv: list[str]) -> Path:
    """``--plugin-root`` read before the phases are known: they come from the package of that very tree."""
    early = argparse.ArgumentParser(add_help=False)
    early.add_argument("--plugin-root", type=Path, default=DEFAULT_ROOT)
    return early.parse_known_args(argv)[0].plugin_root.resolve()


def _parser(phase_order: tuple[str, ...]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="new-asis-skill.py",
        description="Create the skeleton of an as-is phase: skill, contract and command module.",
    )
    parser.add_argument(
        "phase", choices=phase_order, metavar="PHASE", help=f"the phase to create: {', '.join(phase_order)}"
    )
    parser.add_argument(
        "--plugin-root", type=Path, default=DEFAULT_ROOT, metavar="DIR",
        help="the plugin that receives the files (default: the plugin this script belongs to)",
    )
    return parser


def _targets(root: Path, phase: str) -> dict[str, Path]:
    """The three files written for ``phase``, in the order they are listed and written."""
    return {
        "skill": root / "skills" / f"sdlc-asis-{phase}" / "SKILL.md",
        "contract": root / "templates" / "asis" / "phases" / f"{phase}.json",
        "cli": root / "scripts" / "sdlc_asis" / f"cli_{phase}.py",
    }


def _contract(phase: str, phase_order: tuple[str, ...], layers: tuple[str, ...]) -> dict:
    """The contract of the skeleton: it runs ``validate`` only and reads and writes nothing of its own yet."""
    number = phase_order.index(phase)
    skill = f"sdlc-asis-{phase}"
    return {
        "phase": phase,
        "number": number,
        "skill": skill,
        "slash": f"/{skill}",
        "label": f"fase {number} as-is",
        "commands": ["validate"],
        "work_dir": f"as-is/.work/{phase}/",
        "entry": [],
        "exit": [],
        "gate": False,
        "graph_layer": phase if phase in layers else None,
    }


def _values(contract: dict) -> dict[str, str]:
    return {
        "@@PHASE@@": contract["phase"],
        "@@NUMBER@@": str(contract["number"]),
        "@@SKILL@@": contract["skill"],
        "@@LABEL@@": contract["label"],
    }


def _render(template: str, values: dict[str, str]) -> str:
    # plain replacement: the stub holds bash (`${...}`, `$VAR`) that str.format and string.Template would read
    for token, value in values.items():
        template = template.replace(token, value)
    return template


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _listed(names: list[str]) -> str:
    return ", ".join(names) if names else "none"


def _usage_error(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
