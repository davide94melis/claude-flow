"""Plan 02b, task 1 - the subcommands register themselves from ``sdlc_asis/cli_<name>.py`` modules.

Two things are checked here. The first is the registry (``cli_registry``): modules are discovered in name order, a
command or a phase registered twice and a module that does not import stop the build with an error that names the
module, and the render that follows ``apply`` is looked up by phase. The second is that the refactor changed nothing
anybody can see: ``--help``, the message of a missing or an unknown command and the ``--help`` of every command are
pinned byte for byte against the text the tool printed before the commands moved out of ``__main__.py`` (commit
``bb71647``, ``COLUMNS=80``). Those pins are made on the eight commands that existed then (``_legacy_build``), so a
plan that adds a command with a new ``cli_<name>.py`` file does not have to edit this file.

Some of the text is argparse's own and changes with the interpreter (3.11 quotes the choices of ``invalid choice``,
3.12 does not). That text is not pinned as a literal: the parser is compared with a *reference* parser built the way
``bb71647`` built it, on the interpreter that runs the test (``_reference_parser``), so the same file is green on every
Python the CI uses.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import io
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

from sdlc_asis import bridge, cli_backend, cli_registry, cli_scan
from sdlc_asis.__main__ import _HELP_ORDER, _build, _build_parser, main
from sdlc_asis.cli_registry import RegistryError, arrange, build, discover
from sdlc_asis.scan import ScanRefused
from sdlc_asis.writer import ledger_sha256, write_proposals

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")
LEGACY = ("validate", "apply", "repos", "scan", "backend-extract", "select", "backend-prepare", "backend-ingest")
LEGACY_METAVAR = "{" + ",".join(LEGACY) + "}"

# -- what the tool printed at bb71647, COLUMNS=80 ---------------------------------------------------------------

LEGACY_USAGE = f"""usage: sdlc-asis [-h]
                 {LEGACY_METAVAR}
                 ...
"""

LEGACY_HELP = LEGACY_USAGE + f"""
Tooling of the as-is map.

positional arguments:
  {LEGACY_METAVAR}
    validate            check the as-is project under <project_root>
    apply               apply a proposals file to the ledger under
                        <project_root>
    repos               list the repos to clone and the state of their
                        checkouts
    scan                phase 1: inventory, raw graph, slice metrics, the two
                        rankings and slice-plan.md
    backend-extract     phase 3: symbols, backend layer of the graph and
                        extraction report
    select              record the slices a person chose for the next phases
    backend-prepare     phase 3: egress-guarded payloads and the arguments of
                        the backend-rules workflow
    backend-ingest      phase 3: check the workflow result against the code
                        and write the proposals

options:
  -h, --help            show this help message and exit
"""

LEGACY_NO_COMMAND = LEGACY_USAGE + f"sdlc-asis: error: the following arguments are required: {LEGACY_METAVAR}\n"

# The text of an unknown command up to the list of choices; how argparse prints the choices depends on the Python
# version (quoted on 3.11, bare on 3.12), so the list itself is checked against the reference parser.
LEGACY_BOGUS_COMMAND_START = LEGACY_USAGE + (
    f"sdlc-asis: error: argument {LEGACY_METAVAR}: invalid choice: 'bogus' (choose from "
)

# the summary line of each command at bb71647, in the order of the first parser
LEGACY_SUMMARIES = (
    ("validate", "check the as-is project under <project_root>"),
    ("apply", "apply a proposals file to the ledger under <project_root>"),
    ("repos", "list the repos to clone and the state of their checkouts"),
    ("scan", "phase 1: inventory, raw graph, slice metrics, the two rankings and slice-plan.md"),
    ("backend-extract", "phase 3: symbols, backend layer of the graph and extraction report"),
    ("select", "record the slices a person chose for the next phases"),
    ("backend-prepare", "phase 3: egress-guarded payloads and the arguments of the backend-rules workflow"),
    ("backend-ingest", "phase 3: check the workflow result against the code and write the proposals"),
)

# sha256 of the ``<command> --help`` text (LF, COLUMNS=80) at bb71647: a pin for the parsers that moved.
# To read the text behind a hash: ``git show bb71647:plugins/sdlc-suite/scripts/sdlc_asis/__main__.py``.
LEGACY_COMMAND_HELP_SHA256 = {
    "validate": "cdd1cd5309015ffd11997917cd73e7ea9cdec0258904689e1f809d5ad6aaad93",
    "apply": "c4307c9dce388f15572c929e2043407fca08deac475a25c1283d109ec071b71b",
    "repos": "312665ff10e949d43d790e388aa47a395af3406a5c7c4377178083d5de0cdd81",
    "scan": "ee0263290f3fcdb78f80e1d97eaf14a3e9f02b9b552f0f40ac76a83b9ded0665",
    "backend-extract": "757c14bbb5ac1094e8e09f549def936afe41f0ed620062a3f9533c8e9a0843ed",
    "select": "cf7b3b093da8ec1f5662bb7d8e3df1a401be4a7a94e35a8441216125d06041b7",
    "backend-prepare": "38a6ee4049d1052616333e4537668116b85341ddb87b458d14158dd52ff58b4f",
    "backend-ingest": "9edfe25513b8a6b015cb2a9ce13bcebadb2a731a87a91544e545f4d4e8609e50",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _legacy_build():
    """The parser and the handlers of the eight commands that existed at bb71647 (and no other)."""
    return _build(modules=[cli_backend, cli_scan])


def _choices(parser: argparse.ArgumentParser) -> list[str]:
    return list(next(action for action in parser._actions if getattr(action, "choices", None)).choices)


def _reference_parser() -> argparse.ArgumentParser:
    """The top-level parser the way ``bb71647`` built it: one ``add_parser`` per command, in the legacy order.

    Only what the top-level messages print is reproduced (the program, the description, the metavar and the summary
    of each command); the options of every command are checked by the ``--help`` hashes. The text this parser prints
    is, by construction, what the argparse of the running Python prints for the legacy tool.
    """
    parser = argparse.ArgumentParser(prog="sdlc-asis", description="Tooling of the as-is map.")
    commands = parser.add_subparsers(dest="command", required=True, metavar=LEGACY_METAVAR)
    for name, summary in LEGACY_SUMMARIES:
        commands.add_parser(name, help=summary)
    return parser


def _reference_run(*argv: str) -> tuple[int, str, str]:
    """``(exit code, stdout, stderr)`` of ``_reference_parser().parse_args(argv)``."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), pytest.raises(SystemExit) as exit_info:
        _reference_parser().parse_args(list(argv))
    return exit_info.value.code, out.getvalue(), err.getvalue()


@pytest.fixture
def narrow_terminal(monkeypatch) -> None:
    """argparse wraps at the width of the terminal: the pinned text was captured at 80 columns."""
    monkeypatch.setenv("COLUMNS", "80")


def _launcher(*args: str) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    env["COLUMNS"] = "80"
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *args], capture_output=True, env=env, cwd=scratch, check=False
        )


def _text(data: bytes) -> str:
    return data.decode("utf-8").replace("\r\n", "\n")


@pytest.fixture
def fake_package(tmp_path, monkeypatch):
    """``make({module_name: source})`` writes a package with a unique name under ``tmp_path`` and returns its name.

    The package is put on ``sys.path`` for the test and its modules are dropped from ``sys.modules`` afterwards,
    so that a broken or a duplicated fake module cannot leak into another test.
    """
    names: list[str] = []

    def make(modules: dict[str, str]) -> str:
        package = f"fakecli_{uuid.uuid4().hex[:8]}"
        folder = tmp_path / package
        folder.mkdir()
        (folder / "__init__.py").write_text("", encoding="utf-8")
        for name, source in modules.items():
            (folder / f"{name}.py").write_text(source, encoding="utf-8")
        monkeypatch.syspath_prepend(str(tmp_path))
        importlib.invalidate_caches()
        names.append(package)
        return package

    yield make
    for loaded in [name for name in sys.modules if name.split(".")[0] in names]:
        del sys.modules[loaded]


def _registers(*commands: str, renderers: tuple[str, ...] = ()) -> str:
    """Source of a fake ``cli_*`` module that registers ``commands`` and renders the phases ``renderers``."""
    lines = [
        "def _handler(args):",
        "    return 0",
        "",
        "def _render(root):",
        "    return []",
        "",
        "def register(commands):",
        *(f"    commands.add_parser({name!r}, help='fake')" for name in commands),
        f"    return {{{', '.join(f'{name!r}: _handler' for name in commands)}}}",
    ]
    if renderers:
        lines += ["", f"RENDERERS = {{{', '.join(f'{phase!r}: _render' for phase in renderers)}}}"]
    return "\n".join(lines) + "\n"


def _new_commands() -> argparse._SubParsersAction:
    return argparse.ArgumentParser(prog="fake").add_subparsers(dest="command")


# ---------------------------------------------------------------------------
# the commands registered by the real modules
# ---------------------------------------------------------------------------


def test_help_lists_the_same_commands():
    parser, handlers = _legacy_build()
    assert set(_choices(parser)) == set(LEGACY) == set(handlers)
    # the registry the tool really builds: the eight come first, in their old order; later plans add after them
    real = _choices(_build_parser())
    assert real[: len(LEGACY)] == list(LEGACY)
    listed = re.search(r"\{([^}]*)\}", _text(_launcher("--help").stdout))
    assert listed is not None and listed.group(1).split(",") == real


def test_the_real_registry_finds_the_command_modules_and_not_the_helpers():
    names = [module.__name__ for module in discover()]
    assert names == sorted(names)
    assert {"sdlc_asis.cli_backend", "sdlc_asis.cli_scan"} <= set(names)
    assert not {"sdlc_asis.cli_registry", "sdlc_asis.cliutil"} & set(names)


def test_cli_modules_never_import_from_main():
    """Under ``python -m sdlc_asis`` the package module ``__main__`` would be executed a second time."""
    for module in discover():
        source = Path(module.__file__).read_text("utf-8")
        assert not re.search(r"^\s*(from\s+\S*__main__|import\s+\S*__main__)", source, re.MULTILINE), module.__name__


# ---------------------------------------------------------------------------
# nothing visible changed (byte-for-byte pins)
# ---------------------------------------------------------------------------


def test_the_reference_parser_prints_the_pinned_legacy_text(narrow_terminal):
    """The reference is faithful: where the text does not depend on the Python version it is the pinned text."""
    assert _reference_parser().format_help() == LEGACY_HELP
    assert _reference_run() == (2, "", LEGACY_NO_COMMAND)
    code, out, err = _reference_run("bogus")
    assert (code, out) == (2, "") and err.startswith(LEGACY_BOGUS_COMMAND_START) and err.endswith(")\n")


def test_help_is_byte_identical_to_the_legacy_text(narrow_terminal):
    parser = _legacy_build()[0]
    assert parser.format_help() == LEGACY_HELP
    assert parser.format_help() == _reference_parser().format_help()


def test_no_command_error_is_byte_identical_to_the_legacy_text(narrow_terminal, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _legacy_build()[0].parse_args([])
    captured = capsys.readouterr()
    assert (exit_info.value.code, captured.out, captured.err) == (2, "", LEGACY_NO_COMMAND)
    assert (exit_info.value.code, captured.out, captured.err) == _reference_run()


def test_unknown_command_error_is_byte_identical_to_the_legacy_text(narrow_terminal, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _legacy_build()[0].parse_args(["bogus"])
    captured = capsys.readouterr()
    assert (exit_info.value.code, captured.out, captured.err) == _reference_run("bogus")
    assert captured.err.startswith(LEGACY_BOGUS_COMMAND_START)


@pytest.mark.parametrize("command", LEGACY)
def test_command_help_is_byte_identical_to_the_legacy_text(command, narrow_terminal, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _legacy_build()[0].parse_args([command, "--help"])
    captured = capsys.readouterr()
    assert exit_info.value.code == 0 and captured.err == ""
    assert hashlib.sha256(captured.out.encode("utf-8")).hexdigest() == LEGACY_COMMAND_HELP_SHA256[command]


def test_the_launcher_keeps_the_legacy_commands_first_and_their_messages():
    helped = _launcher("--help")
    assert helped.returncode == 0 and helped.stderr == b""
    assert _text(helped.stdout).startswith("usage: sdlc-asis [-h]\n                 {" + ",".join(LEGACY))
    missing = _launcher()
    assert missing.returncode == 2 and missing.stdout == b""
    assert f"error: the following arguments are required: {LEGACY_METAVAR[:-1]}" in _text(missing.stderr)
    unknown = _launcher("bogus")
    assert unknown.returncode == 2 and unknown.stdout == b""
    assert f"error: argument {LEGACY_METAVAR[:-1]}" in _text(unknown.stderr)
    # the legacy choices come first, printed the way the running argparse prints them (quoted or not); the reference
    # parser has only the legacy commands, so what is compared is its list without the closing parenthesis
    reference_error = _reference_run("bogus")[2]
    legacy_choices = reference_error[reference_error.index("(choose from "):].rstrip("\n").removesuffix(")")
    assert legacy_choices in _text(unknown.stderr)


# ---------------------------------------------------------------------------
# discover and build
# ---------------------------------------------------------------------------


def test_discover_is_in_name_order_and_skips_what_is_not_a_command_module(fake_package):
    package = fake_package({
        "cli_b": _registers("beta"),
        "cli_a": _registers("alpha"),
        "cli_registry": "raise RuntimeError('the registry itself is never imported as a command module')\n",
        "helper": "raise RuntimeError('a module that is not cli_* is never imported')\n",
    })
    assert [module.__name__ for module in discover(package)] == [f"{package}.cli_a", f"{package}.cli_b"]


def test_duplicate_command_names_both_modules(fake_package):
    package = fake_package({"cli_one": _registers("scan"), "cli_two": _registers("scan")})
    with pytest.raises(RegistryError) as raised:
        build(_new_commands(), discover(package))
    assert f"{package}.cli_one" in str(raised.value) and f"{package}.cli_two" in str(raised.value)
    assert "scan" in str(raised.value)


def test_duplicate_command_returned_without_a_second_parser_names_both_modules(fake_package):
    """A module that only returns a handler for a name somebody else registered is found too."""
    stolen = "def register(commands):\n    return {'scan': lambda args: 0}\n"
    package = fake_package({"cli_one": _registers("scan"), "cli_two": stolen})
    with pytest.raises(RegistryError) as raised:
        build(_new_commands(), discover(package))
    assert f"{package}.cli_one" in str(raised.value) and f"{package}.cli_two" in str(raised.value)


def test_a_command_of_main_cannot_be_taken_by_a_module(fake_package):
    package = fake_package({"cli_one": _registers("validate")})
    commands = _new_commands()
    commands.add_parser("validate")  # as __main__ does before it asks the registry
    with pytest.raises(RegistryError) as raised:
        build(commands, discover(package), owner="the main module")
    assert f"{package}.cli_one" in str(raised.value) and "the main module" in str(raised.value)


def test_duplicate_renderer_names_both_modules(fake_package):
    package = fake_package({
        "cli_one": _registers("one", renderers=("backend",)),
        "cli_two": _registers("two", renderers=("backend",)),
    })
    with pytest.raises(RegistryError) as raised:
        build(_new_commands(), discover(package))
    assert f"{package}.cli_one" in str(raised.value) and f"{package}.cli_two" in str(raised.value)
    assert "backend" in str(raised.value)


def test_broken_module_is_named(fake_package):
    package = fake_package({"cli_ok": _registers("ok"), "cli_rotto": "def register(:\n"})
    with pytest.raises(RegistryError) as raised:
        discover(package)
    assert "cli_rotto" in str(raised.value) and "SyntaxError" in str(raised.value)


def test_module_that_fails_while_importing_is_named_with_its_cause(fake_package):
    package = fake_package({"cli_bad": "import a_module_that_does_not_exist_anywhere\n"})
    with pytest.raises(RegistryError) as raised:
        discover(package)
    assert "cli_bad" in str(raised.value) and "ModuleNotFoundError" in str(raised.value)


def test_module_without_register_is_named(fake_package):
    package = fake_package({"cli_forgot": "def regster(commands):\n    return {}\n"})
    with pytest.raises(RegistryError) as raised:
        discover(package)
    assert "cli_forgot" in str(raised.value) and "register" in str(raised.value)


def test_a_module_that_registers_nothing_and_has_no_renderers_is_valid(fake_package):
    """What ``new-asis-skill.py`` generates: ``register`` returns ``{}``, no ``RENDERERS``."""
    package = fake_package({"cli_db": "def register(commands):\n    return {}\n"})
    commands = _new_commands()
    assert build(commands, discover(package)) == ({}, {})
    assert list(commands.choices) == []


def test_handlers_and_renderers_come_back_by_name(fake_package):
    package = fake_package({
        "cli_a": _registers("alpha", "beta", renderers=("one",)),
        "cli_b": _registers("gamma", renderers=("two",)),
    })
    commands = _new_commands()
    handlers, renderers = build(commands, discover(package))
    assert list(handlers) == ["alpha", "beta", "gamma"] and list(commands.choices) == ["alpha", "beta", "gamma"]
    assert list(renderers) == ["one", "two"] and all(callable(render) for render in renderers.values())


@pytest.mark.parametrize(
    "source",
    [
        # a handler for a parser that was never added
        "def register(commands):\n    return {'ghost': lambda args: 0}\n",
        # a parser that nobody handles
        "def register(commands):\n    commands.add_parser('orphan')\n    return {}\n",
        # register forgot its return
        "def register(commands):\n    commands.add_parser('lost')\n",
    ],
    ids=["handler-without-parser", "parser-without-handler", "no-return"],
)
def test_inconsistent_register_is_named(fake_package, source):
    package = fake_package({"cli_odd": source})
    with pytest.raises(RegistryError) as raised:
        build(_new_commands(), discover(package))
    assert f"{package}.cli_odd" in str(raised.value)


# ---------------------------------------------------------------------------
# arrange: the order and the metavar
# ---------------------------------------------------------------------------


def test_arrange_puts_the_given_names_first_then_the_rest_in_registration_order():
    parser = argparse.ArgumentParser(prog="fake")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("c", "a", "z", "b", "y"):
        commands.add_parser(name, help=f"the {name} command")
    arrange(commands, ("a", "b", "missing", "c"))
    assert list(commands.choices) == ["a", "b", "c", "z", "y"]
    assert commands.metavar == "{a,b,c,z,y}"
    listed = re.findall(r"^    (\w)  ", parser.format_help(), re.MULTILINE)
    assert listed == ["a", "b", "c", "z", "y"]
    assert "{a,b,c,z,y}" in parser.format_usage()


def test_arrange_keeps_parsers_that_are_added_later_in_the_same_map():
    parser = argparse.ArgumentParser(prog="fake")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("b")
    arrange(commands, ("a", "b"))
    commands.add_parser("a")
    assert parser.parse_args(["a"]).command == "a" and parser.parse_args(["b"]).command == "b"


def test_the_help_order_is_the_eight_legacy_commands():
    assert _HELP_ORDER == LEGACY


# ---------------------------------------------------------------------------
# apply renders through the registry
# ---------------------------------------------------------------------------


def _proposals_of(root: Path, phase: str) -> Path:
    """A valid proposals file with nothing to apply: ``apply`` runs, then the render of the phase."""
    path = root / "as-is" / ".work" / phase / "proposals.json"
    write_proposals(path, phase=phase, proposals=[], claims_sha256=ledger_sha256(root))
    return path


def _apply(root: Path, proposals: Path, capsys) -> tuple[int, str, str]:
    status = main(["apply", str(root), "--proposals", str(proposals), "--by", "tester", "--date", "2026-12-22"])
    captured = capsys.readouterr()
    return status, captured.out, captured.err


def test_apply_renders_through_the_registry(make_project, monkeypatch, capsys):
    calls: list[Path] = []

    def render(root: Path) -> list[str]:
        calls.append(root)
        return ["as-is/be/first.txt", "as-is/be/second.txt"]

    monkeypatch.setattr(cli_backend, "RENDERERS", {"backend": render})
    root = make_project
    status, out, err = _apply(root, _proposals_of(root, "backend"), capsys)
    assert (status, err) == (0, "")
    assert out == (
        "applied 0 proposal(s)\nrejected 0 proposal(s)\nwrote as-is/be/first.txt\nwrote as-is/be/second.txt\n"
    )
    assert calls == [root]


def test_a_phase_without_a_renderer_prints_nothing_more_and_exits_0(make_project, monkeypatch, capsys):
    calls: list[Path] = []
    monkeypatch.setattr(cli_backend, "RENDERERS", {"backend": lambda root: calls.append(root) or []})
    root = make_project
    status, out, err = _apply(root, _proposals_of(root, "scan"), capsys)
    assert (status, out, err) == (0, "applied 0 proposal(s)\nrejected 0 proposal(s)\n", "")
    assert calls == []


def test_a_refused_render_is_an_error_with_exit_1(make_project, monkeypatch, capsys):
    def render(root: Path) -> list[str]:
        raise ScanRefused("the ledger cannot be read")

    monkeypatch.setattr(cli_backend, "RENDERERS", {"backend": render})
    root = make_project
    status, out, err = _apply(root, _proposals_of(root, "backend"), capsys)
    assert status == 1 and out == "applied 0 proposal(s)\nrejected 0 proposal(s)\n"
    assert err == "error: the ledger cannot be read\n"


def test_backend_renders_the_rules_file_and_names_it(make_project, capsys):
    root = make_project
    status, out, err = _apply(root, _proposals_of(root, "backend"), capsys)
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == f"wrote {bridge.RULES_PATH}" and (root / bridge.RULES_PATH).is_file()


def test_backend_render_refused_keeps_the_message_it_always_had(make_project, monkeypatch, capsys):
    def refuse(root: Path) -> int:
        raise ScanRefused("as-is/manifest.json cannot be refreshed: boom")

    monkeypatch.setattr(bridge, "render_rules", refuse)
    root = make_project
    status, _out, err = _apply(root, _proposals_of(root, "backend"), capsys)
    assert status == 1
    assert err == "error: the rules were not rendered: as-is/manifest.json cannot be refreshed: boom\n"


def test_backend_renderer_is_registered_under_the_phase_of_the_bridge():
    assert list(cli_backend.RENDERERS) == [bridge.PHASE]


# ---------------------------------------------------------------------------
# main and a registry that cannot be built
# ---------------------------------------------------------------------------


def test_main_reports_a_registry_error_without_a_traceback(monkeypatch, capsys):
    def broken(package: str = "sdlc_asis"):
        raise RegistryError("cannot import sdlc_asis.cli_rotto: SyntaxError: invalid syntax")

    monkeypatch.setattr(cli_registry, "discover", broken)
    assert main(["validate", "anywhere"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "error: cannot import sdlc_asis.cli_rotto: SyntaxError: invalid syntax\n"


def test_build_parser_still_returns_only_the_parser():
    parser = _build_parser()
    assert isinstance(parser, argparse.ArgumentParser) and parser.prog == "sdlc-asis"
    assert _choices(parser)[:2] == ["validate", "apply"]
