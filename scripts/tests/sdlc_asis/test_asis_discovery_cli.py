"""Plan 03, Task 11 - the twelve ``discovery-*`` commands and the contract of phase 0 (DP03-12, DP03-14).

Every behavior is checked through the real command line (``[sys.executable, LAUNCHER, ...]``, R19), launched from a
folder that is not the project, with ``PYTHONPATH``, ``PYTHONIOENCODING`` and ``PYTHONUTF8`` removed. The standard
output of a process is read with ``splitlines()`` and ``json.loads``, never compared with a line-feed literal: on
Windows a pipe carries CRLF (R03-76 b). Only what argparse alone decides (which command has which option, a usage
error) is read in process. A process costs about a second, so the projects that several tests start from are built
once per module and copied.

The shared project is the one of Review Focus 2: no landscape and no ledger, a perimeter form with one ``granted`` repo
and an authorization stored by ``discovery-source``, then a second round with a ``pending`` database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

import pytest
import yaml

from sdlc_asis.__main__ import _build
from sdlc_asis.phases import load_contracts
from sdlc_asis.schemas import SCHEMAS_DIR
from sdlc_asis.spans import fact_id_for, normalize_text, span_sha256_of_text

LAUNCHER = Path(__file__).resolve().parents[2] / "sdlc-asis.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

LEGACY = ("validate", "apply", "repos", "scan", "backend-extract", "select", "backend-prepare", "backend-ingest")
REGISTERED = (
    "discovery-questionnaire", "discovery-session-open", "discovery-session-append", "discovery-session-close",
    "discovery-outcomes", "discovery-answers", "discovery-source", "discovery-census", "discovery-conflicts",
    "discovery-propose", "discovery-render", "discovery-gate",
)
CONTRACT_COMMANDS = (
    "discovery-questionnaire", "discovery-source", "discovery-answers", "discovery-session-open",
    "discovery-session-append", "discovery-session-close", "discovery-outcomes", "discovery-census",
    "discovery-conflicts", "discovery-propose", "validate", "apply", "discovery-render", "discovery-gate",
)
CONTRACT_EXIT = (
    "as-is/discovery/landscape.yaml", "as-is/discovery/assessment.md", "as-is/discovery/assessment.en.md",
    "as-is/discovery/risks.md", "as-is/claims.jsonl", "as-is/evidence.ndjson", "as-is/decisions.md",
    "as-is/egress-log.jsonl", "as-is/manifest.json",
)

WORK = "as-is/.work/discovery"
LANDSCAPE = "as-is/discovery/landscape.yaml"
PROPOSALS = f"{WORK}/proposals.json"
QUESTIONNAIRE = "as-is/discovery/questionnaire-B01.md"
GAPS = f"{WORK}/items-gaps-B01.json"
AUTHORIZATION_TEXT = "Il responsabile autorizza l'accesso in sola lettura al repository of-legacy.\nFirmato: Rossi\n"

FORM_P01 = """# Questionario P01: perimetro e accessi

## repos
| id | url | commit_pin | language | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|---|
| of-legacy | https://git.example.org/acme/of-legacy.git | 7f3a91c | java | Neri | granted | false |  | acc-legacy#L5 | written |
"""
FORM_P02 = """# Questionario P02: perimetro e accessi

## databases
| id | engine | env | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|
| of-db | oracle | prod | Neri | pending | false | credenziali in arrivo |  | told |
"""


# ---------------------------------------------------------------------------------------------- the command line


class Run(NamedTuple):
    code: int
    out: str
    err: str

    @property
    def lines(self) -> list[str]:
        return self.out.splitlines()


def cli(*args: object, cwd: Path, stdin: bytes | None = None) -> Run:
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    # a process that is given no input must not inherit the stdin of pytest
    feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    done = subprocess.run(
        [sys.executable, str(LAUNCHER), *(str(arg) for arg in args)],
        capture_output=True, cwd=cwd, env=env, check=False, **feed,
    )
    return Run(done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8"))


class Project:
    """A project folder, and a folder of its own to launch from and to keep the input files of the person."""

    def __init__(self, base: Path) -> None:
        self.root = base / "project"
        self.cwd = base / "cwd"
        self.root.mkdir(parents=True, exist_ok=True)
        self.cwd.mkdir(parents=True, exist_ok=True)

    def run(self, command: str, *args: object, stdin: bytes | None = None) -> Run:
        return cli(command, self.root, *args, cwd=self.cwd, stdin=stdin)

    def put(self, name: str, content: str | bytes) -> Path:
        """An input file of the person, outside the project."""
        path = self.cwd / name
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def read(self, rel: str) -> str:
        return (self.root / rel).read_bytes().decode("utf-8")

    def exists(self, rel: str) -> bool:
        return (self.root / rel).exists()

    def snapshot(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.root).as_posix(): path.read_bytes()
            for path in sorted(self.root.rglob("*"))
            if path.is_file()
        }


def ok(result: Run) -> Run:
    assert result.code == 0, f"rc {result.code}\nstdout: {result.out}\nstderr: {result.err}"
    return result


def refused(result: Run) -> Run:
    assert result.code == 1, f"rc {result.code}\nstdout: {result.out}\nstderr: {result.err}"
    assert result.err.startswith("error: "), result.err
    return result


def closed(result: Run) -> int:
    """A closed gate: rc 1, the violations on stdout (the last line counts them) and ONE ``error:`` line on stderr."""
    assert result.code == 1, f"rc {result.code}\nstdout: {result.out}\nstderr: {result.err}"
    counted = re.fullmatch(r"(\d+) violation\(s\)", result.lines[-1])
    assert counted is not None and "OK" not in result.lines, result.out
    assert result.err.splitlines() == [f"error: the perimeter gate is closed: {counted.group(1)} violation(s)"], result.err
    return int(counted.group(1))


def copy_of(base: Path, tmp_path: Path) -> Project:
    shutil.copytree(base, tmp_path / "copy")
    return Project(tmp_path / "copy")


def authorize(project: Project) -> Run:
    source = project.put("auth.txt", AUTHORIZATION_TEXT)
    return ok(project.run(
        "discovery-source", "--kind", "authorization", "--slug", "acc-legacy", "--title", "Autorizzazione di accesso",
        "--date", "2026-11-18", "--file", source,
    ))


def answer(project: Project, batch: str, form: str) -> Run:
    return ok(project.run(
        "discovery-answers", "--batch", batch, "--md", project.put(f"form-{batch}.md", form),
        "--role", "architect", "--name", "Marco Neri", "--date", "2026-12-01",
    ))


def propose(project: Project) -> Run:
    return ok(project.run("discovery-propose"))


def apply_all(project: Project, accept: str = "all", date: str = "2026-12-02") -> Run:
    return ok(project.run("apply", "--proposals", PROPOSALS, "--by", "Test", "--accept", accept, "--date", date))


def landscape_of(project: Project) -> dict:
    return yaml.safe_load(project.read(LANDSCAPE))["perimeter"]


class Steps(NamedTuple):
    base: Path
    outputs: dict[str, Run]


@pytest.fixture(scope="module")
def before_apply(tmp_path_factory: pytest.TempPathFactory) -> Steps:
    """Review Focus 2 up to the proposals: an authorization, the answers of the form P01 and the proposals."""
    base = tmp_path_factory.mktemp("before-apply")
    project = Project(base)
    outputs = {"authorize": authorize(project), "answer": answer(project, "P01", FORM_P01)}
    assert not project.exists(LANDSCAPE) and not project.exists("as-is/claims.jsonl")
    outputs["propose"] = propose(project)
    return Steps(base, outputs)


@pytest.fixture(scope="module")
def landscape_base(before_apply: Steps, tmp_path_factory: pytest.TempPathFactory) -> Steps:
    """The first apply of Review Focus 2, and the ``validate`` that follows it."""
    base = tmp_path_factory.mktemp("landscape")
    project = copy_of(before_apply.base, base)
    outputs = {"apply": apply_all(project), "validate": project.run("validate")}
    return Steps(base / "copy", outputs)


@pytest.fixture
def after_round_one(landscape_base: Steps, tmp_path: Path) -> Project:
    return copy_of(landscape_base.base, tmp_path)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


@pytest.fixture(scope="module")
def core_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project with the core questionnaire B01, every row pending."""
    base = tmp_path_factory.mktemp("core")
    ok(Project(base).run(
        "discovery-questionnaire", "--batch", "B01", "--block", "core", "--date", "2026-12-01", "--to", "Neri, Galli",
        "--language", "en",
    ))
    return base


@pytest.fixture
def core(core_base: Path, tmp_path: Path) -> Project:
    return copy_of(core_base, tmp_path)


# ------------------------------------------------------------------------------------ the contract and the parser


def test_help_lists_the_twelve_discovery_commands_after_the_historical_eight(tmp_path: Path) -> None:
    listed = re.search(r"\{([^}]*)\}", ok(cli("--help", cwd=tmp_path)).out)
    assert listed is not None
    commands = listed.group(1).split(",")
    assert tuple(commands[: len(LEGACY)]) == LEGACY
    # The commands of the other phases (``cli_capabilities``, ``cli_db``, ...) are registered in module-name order, so
    # they may come before the ``discovery-*`` ones: what is fixed is that the twelve follow the historical eight, in
    # their registration order, and that none of them sits among the eight.
    assert not [name for name in commands[: len(LEGACY)] if name.startswith("discovery-")]
    discovery = tuple(name for name in commands[len(LEGACY):] if name.startswith("discovery-"))
    assert discovery == REGISTERED


def test_the_contract_names_the_fourteen_commands_and_the_nine_files_and_the_code_knows_them() -> None:
    contract = load_contracts(SCHEMAS_DIR)["discovery"]
    assert tuple(contract["commands"]) == CONTRACT_COMMANDS
    assert tuple(contract["exit"]) == CONTRACT_EXIT
    assert (contract["entry"], contract["gate"], contract["graph_layer"]) == ([], True, None)
    assert contract["work_dir"] == "as-is/.work/discovery/"
    handlers = _build()[1]
    assert set(contract["commands"]) <= set(handlers)
    assert set(REGISTERED) == set(contract["commands"]) - {"validate", "apply"}


def _parsers() -> tuple[argparse.ArgumentParser, dict[str, argparse.ArgumentParser]]:
    parser = _build()[0]
    action = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    return parser, {name: action.choices[name] for name in REGISTERED}


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {option for action in parser._actions for option in action.option_strings}


def test_no_command_reads_the_checkouts_only_two_read_sdlc_local_and_the_root_comes_first() -> None:
    parsers = _parsers()[1]
    for name, parser in parsers.items():
        assert "--checkouts-dir" not in _options(parser), name
        positionals = [action.dest for action in parser._actions if not action.option_strings and action.dest != "help"]
        assert positionals[0] == "project_root", name
    assert {name for name, parser in parsers.items() if "--sdlc-local" in _options(parser)} == {
        "discovery-questionnaire", "discovery-gate",
    }


def test_items_is_repeatable_and_a_text_of_a_turn_has_exactly_one_form() -> None:
    parsers = _parsers()[1]
    for name in ("discovery-conflicts", "discovery-propose"):
        assert parsers[name].parse_args(["root", "--items", "b.json", "--items", "a.json"]).items == ["b.json", "a.json"]
        assert parsers[name].parse_args(["root"]).items is None
    append = parsers["discovery-session-append"]
    for argv in (
        ["r", "--session", "s", "--question", "q", "--question-file", "q.txt", "--answer", "a"],
        ["r", "--session", "s", "--question", "q"],
    ):
        with pytest.raises(SystemExit) as raised:
            append.parse_args(argv)
        assert raised.value.code == 2


_MINIMAL = {
    "discovery-questionnaire": ("--batch", "B01", "--block", "core", "--date", "2026-12-01", "--to", "x"),
    "discovery-session-open": ("--role", "architect", "--name", "Anna Verdi", "--date", "2026-12-01"),
    "discovery-session-append": ("--session", "s", "--question", "q", "--answer", "a"),
    "discovery-session-close": ("--session", "s", "--minutes", "1"),
    "discovery-outcomes": ("--batch", "B01", "--outcomes", "o.json"),
    "discovery-answers": (
        "--batch", "P01", "--md", "f.md", "--role", "architect", "--name", "Anna Verdi", "--date", "2026-12-01",
    ),
    "discovery-source": ("--kind", "legacy", "--slug", "doc", "--title", "T", "--date", "2026-12-01", "--file", "f"),
    "discovery-census": ("--source", "acme", "--export", "e.json", "--date", "2026-12-01"),
    "discovery-conflicts": (), "discovery-propose": (), "discovery-render": (), "discovery-gate": (),
}


@pytest.mark.parametrize("command", REGISTERED)
def test_a_project_root_that_is_not_a_folder_is_a_usage_error(command: str, tmp_path: Path, capsys) -> None:
    not_a_folder = tmp_path / "file.txt"
    not_a_folder.write_bytes(b"x")
    parser, handlers = _build()[0], _build()[1]
    code = handlers[command](parser.parse_args([command, str(not_a_folder), *_MINIMAL[command]]))
    captured = capsys.readouterr()
    assert code == 2 and "not a directory" in captured.err and captured.out == ""


# ----------------------------------------------------------------------------------- Review Focus 2: the perimeter


def test_the_first_apply_on_a_project_with_no_landscape_and_no_ledger_renders_the_landscape(
    before_apply: Steps, landscape_base: Steps
) -> None:
    stored = (before_apply.base / "project/as-is/discovery/authorizations/acc-legacy.md").read_bytes().decode("utf-8")
    assert stored.splitlines()[4].startswith("Il responsabile autorizza")  # the line the form cites: L5
    assert before_apply.outputs["answer"].lines == [
        "wrote as-is/discovery/answers-P01.md", f"wrote {WORK}/items-answers-P01.json", "1 perimeter item(s)",
    ]
    proposed = before_apply.outputs["propose"]
    assert f"wrote {PROPOSALS}" in proposed.lines
    assert any(line.startswith("proposal p-p01-repos-of-legacy: ") for line in proposed.lines)
    applied = landscape_base.outputs["apply"]
    assert f"wrote {LANDSCAPE}" in applied.lines and "wrote as-is/discovery/assessment.md" in applied.lines
    assert landscape_base.outputs["validate"].lines == ["OK"]


def test_the_landscape_of_the_first_round_has_the_repo_with_its_pin(after_round_one: Project) -> None:
    repos = landscape_of(after_round_one)["repos"]
    assert [repo["id"] for repo in repos] == ["of-legacy"]
    assert repos[0]["commit_pin"] == "7f3a91c" and repos[0]["access"] == "granted"


def test_a_second_round_with_a_pending_database_applies_and_regenerates_the_landscape(after_round_one: Project) -> None:
    assert "databases" not in landscape_of(after_round_one)
    answer(after_round_one, "P02", FORM_P02)
    proposed = propose(after_round_one)
    assert any(line.startswith("skipped p-p01-repos-of-legacy: ") for line in proposed.lines)
    assert sum(line.startswith("proposal ") for line in proposed.lines) == 1
    assert f"wrote {LANDSCAPE}" in apply_all(after_round_one, date="2026-12-03").lines
    assert ok(after_round_one.run("validate")).lines == ["OK"]
    after = landscape_of(after_round_one)
    assert [repo["id"] for repo in after["repos"]] == ["of-legacy"]
    assert [(db["id"], db["access"]) for db in after["databases"]] == [("of-db", "pending")]


FORM_P02_UNPINNED = """# Questionario P02: perimetro e accessi

## repos
| id | url | commit_pin | language | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|---|
| of-legacy | https://git.example.org/acme/of-legacy.git |  | java | Neri | pending | false | accesso in rinegoziazione |  | told |
"""


def test_a_second_round_that_takes_the_pin_of_a_repo_away_leaves_a_manifest_that_validates(
    after_round_one: Project,
) -> None:
    assert json.loads(after_round_one.read("as-is/manifest.json"))["repos"] == [
        {"id": "of-legacy", "commit_pin": "7f3a91c"}
    ]
    answer(after_round_one, "P02", FORM_P02_UNPINNED)  # the correction of the perimeter that the skill prescribes
    proposed = propose(after_round_one)
    assert any(line.startswith("proposal p-p02-repos-of-legacy: revise AS-PERIM-001") for line in proposed.lines)
    apply_all(after_round_one, date="2026-12-03")

    assert ok(after_round_one.run("validate")).lines == ["OK"]  # no MANIFEST_PIN_MISMATCH
    assert json.loads(after_round_one.read("as-is/manifest.json"))["repos"] == []
    assert "commit_pin" not in landscape_of(after_round_one)["repos"][0]
    assert ok(after_round_one.run("discovery-render")).lines == []


def test_apply_with_none_accepted_still_runs_the_renderer_and_leaves_no_landscape(
    before_apply: Steps, tmp_path: Path
) -> None:
    project = copy_of(before_apply.base, tmp_path)
    applied = apply_all(project, accept="none")
    assert "rejected 1 proposal(s): p-p01-repos-of-legacy" in applied.lines
    assert "wrote as-is/discovery/assessment.md" in applied.lines
    assert not project.exists(LANDSCAPE)
    assert not project.exists("as-is/claims.jsonl") or project.read("as-is/claims.jsonl") == ""  # no claim accepted


def test_discovery_render_is_idempotent_and_refuses_an_unsupported_language(after_round_one: Project) -> None:
    assert ok(after_round_one.run("discovery-render")).lines == []
    after_round_one.write(".sdlc-local.json", '{"interaction_language": "fr"}\n')
    before = after_round_one.snapshot()
    assert "discovery render failed" in refused(after_round_one.run("discovery-render")).err
    assert after_round_one.snapshot() == before


# ----------------------------------------------------------------------------------------------- discovery-gate


def test_the_gate_refuses_a_project_with_no_landscape(project: Project) -> None:
    assert "landscape.yaml" in refused(project.run("discovery-gate")).err


def test_the_gate_asks_for_asis_repos_when_the_key_is_missing(after_round_one: Project) -> None:
    result = after_round_one.run("discovery-gate")
    assert closed(result) == 1 and '"asis_repos": "of-legacy"' in result.lines
    assert any(line.startswith("ASIS_REPOS_MISSING ") for line in result.lines)
    assert "add this line to .sdlc-local.json:" in result.lines  # the key is not there: it is added
    after_round_one.write(".sdlc-local.json", '{"interaction_language": "it"}\n')
    again = after_round_one.run("discovery-gate")
    assert closed(again) == 1 and '"asis_repos": "of-legacy"' in again.lines


def test_the_gate_passes_when_asis_repos_is_the_repo_set_of_the_landscape(after_round_one: Project) -> None:
    after_round_one.write(".sdlc-local.json", '{"asis_repos": "of-legacy"}\n')
    passed = ok(after_round_one.run("discovery-gate"))
    assert passed.lines == ["OK"] and passed.err == ""
    elsewhere = after_round_one.put("other-local.json", '{"asis_repos": "of-legacy"}\n')
    assert ok(after_round_one.run("discovery-gate", "--sdlc-local", elsewhere)).lines == ["OK"]


def test_the_gate_reports_a_diverging_repo_set_with_the_line_to_use(after_round_one: Project) -> None:
    after_round_one.write(".sdlc-local.json", '{"asis_repos": "of-legacy,of-other"}\n')
    result = after_round_one.run("discovery-gate")
    assert closed(result) == 1
    assert any(line.startswith("REPO_SET_DIVERGENCE ") for line in result.lines)
    assert '"asis_repos": "of-legacy"' in result.lines
    assert not any(line.startswith("ASIS_REPOS_MISSING ") for line in result.lines)
    # the key is there: the line replaces its value, it is not a second key (C2)
    assert "set asis_repos in .sdlc-local.json to:" in result.lines
    assert "add this line to .sdlc-local.json:" not in result.lines


def test_an_asis_repos_that_is_not_a_string_is_a_divergence_and_not_also_a_missing_key(
    after_round_one: Project,
) -> None:
    after_round_one.write(".sdlc-local.json", '{"asis_repos": ["of-legacy"]}\n')
    result = after_round_one.run("discovery-gate")
    assert closed(result) == 1  # one violation, not two: the key is there, it is just not a string
    assert any(line.startswith("REPO_SET_DIVERGENCE ") for line in result.lines)
    assert not any(line.startswith("ASIS_REPOS_MISSING ") for line in result.lines)
    assert '"asis_repos": "of-legacy"' in result.lines


FORM_P03_REPO = """# Questionario P02: perimetro e accessi

## repos
| id | url | commit_pin | language | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|---|
| a-tools | https://git.example.org/acme/a-tools.git |  | python | Neri | pending | false | in attesa |  | told |
"""


def test_the_gate_line_lists_every_repo_sorted_and_joined_by_commas(after_round_one: Project) -> None:
    answer(after_round_one, "P02", FORM_P03_REPO)
    propose(after_round_one)
    apply_all(after_round_one, date="2026-12-03")
    assert [repo["id"] for repo in landscape_of(after_round_one)["repos"]] == ["a-tools", "of-legacy"]
    result = after_round_one.run("discovery-gate")
    assert closed(result) == 1 and '"asis_repos": "a-tools,of-legacy"' in result.lines  # no space after the comma
    after_round_one.write(".sdlc-local.json", '{"asis_repos": "of-legacy, a-tools"}\n')
    assert ok(after_round_one.run("discovery-gate")).lines == ["OK"]  # the order in the file does not matter


def test_the_gate_reports_a_landscape_edited_by_hand_as_stale(after_round_one: Project) -> None:
    after_round_one.write(".sdlc-local.json", '{"asis_repos": "of-legacy"}\n')
    text = after_round_one.read(LANDSCAPE)
    assert "Neri" in text
    after_round_one.write(LANDSCAPE, text.replace("Neri", "Verdi"))
    result = after_round_one.run("discovery-gate")
    assert closed(result) >= 1
    assert any(line.startswith("LANDSCAPE_STALE ") for line in result.lines)


def test_the_gate_refuses_an_explicit_sdlc_local_that_does_not_exist(after_round_one: Project) -> None:
    result = refused(after_round_one.run("discovery-gate", "--sdlc-local", after_round_one.cwd / "missing.json"))
    assert "missing.json" in result.err


# ------------------------------------------------------------------------------------------ discovery-questionnaire


def _rows(text: str) -> list[str]:
    return re.findall(r"^\| (Q-[A-Z0-9]+) \|", text, re.M)


def test_the_core_questionnaire_is_pending_never_overwritten_and_a_role_adds_rows(core: Project) -> None:
    text = core.read(QUESTIONNAIRE)
    assert text.startswith("# Questionnaire B01: common core\n") and "\r" not in text
    assert _rows(text) and text.count("| pending |") == len(_rows(text))
    base = ["discovery-questionnaire", "--block", "core", "--date", "2026-12-01", "--to", "Neri", "--language", "en"]
    before = core.snapshot()
    refused(core.run(*base, "--batch", "B01"))
    assert core.snapshot() == before
    ok(core.run(*base, "--batch", "B02", "--roles", "architect,sme"))
    assert len(_rows(core.read("as-is/discovery/questionnaire-B02.md"))) > len(_rows(text))
    refused(core.run(*base, "--batch", "B03", "--roles", "wizard"))
    assert not core.exists("as-is/discovery/questionnaire-B03.md")


def test_the_perimeter_form_needs_a_batch_that_starts_with_p(project: Project) -> None:
    base = ["discovery-questionnaire", "--block", "perimeter", "--date", "2026-12-01", "--to", "Neri", "--language", "en"]
    result = refused(project.run(*base, "--batch", "B01"))
    assert "P" in result.err and project.snapshot() == {}
    assert ok(project.run(*base, "--batch", "P01")).lines == ["wrote as-is/discovery/questionnaire-P01.md"]
    assert project.read("as-is/discovery/questionnaire-P01.md").startswith("# Questionnaire P01: perimeter and access\n")
    assert "--roles" in refused(project.run(*base, "--batch", "P02", "--roles", "sme")).err


def test_the_language_comes_from_interaction_language_and_an_unsupported_one_names_the_key(project: Project) -> None:
    base = ["discovery-questionnaire", "--block", "core", "--date", "2026-12-01", "--to", "Neri"]
    project.write(".sdlc-local.json", '{"interaction_language": "fr"}\n')
    assert "interaction_language" in refused(project.run(*base, "--batch", "B01")).err
    assert "interaction_language" in refused(project.run(*base, "--batch", "B01", "--language", "de")).err
    assert not project.exists("as-is/discovery/questionnaire-B01.md")
    ok(project.run(*base, "--batch", "B01", "--language", "en"))
    project.write(".sdlc-local.json", '{"interaction_language": "en"}\n')
    ok(project.run(*base, "--batch", "B02"))
    assert project.read("as-is/discovery/questionnaire-B01.md").startswith("# Questionnaire B01")
    assert project.read("as-is/discovery/questionnaire-B02.md").startswith("# Questionnaire B02")
    assert "nowhere.json" in refused(project.run(*base, "--batch", "B03", "--sdlc-local", project.cwd / "nowhere.json")).err
    ok(project.run(*base, "--batch", "B04", "--sdlc-local", project.put("it.json", "{}\n")))
    assert project.read("as-is/discovery/questionnaire-B04.md").startswith("# Questionario B04")


# ---------------------------------------------------------------------------------------------- session commands


def _open(project: Project, name: str = "Anna Verdi", role: str = "architect", *extra: object) -> str:
    return ok(project.run("discovery-session-open", "--role", role, "--name", name, "--date", "2026-12-01", *extra)).lines[0]


def test_a_session_opens_takes_two_turns_closes_and_then_refuses_a_third(project: Project) -> None:
    assert _open(project, "Anna Verdi", "architect", "--contaminated", "*") == "2026-12-01-architect-verdi"
    session = "2026-12-01-architect-verdi"
    path = f"as-is/discovery/interviews/{session}.md"
    assert project.read(path).splitlines()[4] == 'contaminated: ["*"]'
    first = json.loads(ok(project.run(
        "discovery-session-append", "--session", session, "--question=Dove sta il batch?",
        "--answer=Sul server di produzione.",
    )).out)
    second = json.loads(ok(project.run(
        "discovery-session-append", "--session", session, "--question", "E il database?",
        "--answer", "Scrivimi a anna.verdi@example.org per il resto.", "--speaker", "Verdi A.",
    )).out)
    assert first == {"question": "L10", "answer": "L11", "redactions": {}}
    assert (second["question"], second["answer"]) == ("L13", "L14") and second["redactions"] == {"EMAIL": 1}
    lines = project.read(path).splitlines()
    assert lines[9] == "D: Dove sta il batch?" and lines[10] == "Verdi: Sul server di produzione."
    assert lines[13].startswith("Verdi A.: ") and "anna.verdi@example.org" not in "\n".join(lines)
    assert ok(project.run("discovery-session-close", "--session", session, "--minutes", "35")).lines == [
        f"closed {session}: 35 min"
    ]
    assert project.read(path).rstrip("\n").endswith("<!-- session closed: 35 min -->")
    before = project.snapshot()
    third = refused(project.run("discovery-session-append", "--session", session, "--question", "q", "--answer", "a"))
    assert "closed" in third.err and project.snapshot() == before
    assert "closed" in refused(project.run("discovery-session-close", "--session", session, "--minutes", "1")).err


def test_the_text_of_a_turn_comes_from_files_and_stdin_never_through_a_shell(project: Project) -> None:
    session = _open(project, "Luca Bianchi", "sme")
    hostile = 'Dice "tutto" ok; $(whoami) `id` $HOME \\ fine'
    ok(project.run(
        "discovery-session-append", "--session", session, "--question-file", project.put("q.txt", "Cosa succede?\n"),
        "--answer-file", project.put("a.txt", hostile.encode("utf-8") + b"\r\n"),
    ))
    ok(project.run(
        "discovery-session-append", "--session", session, "--question", "E poi?", "--answer-file", "-",
        stdin="Si ferma tutto. È così.\n".encode("utf-8"),
    ))
    ok(project.run(
        "discovery-session-append", "--session", session, "--question-file", "-", "--answer", "No.",
        stdin="Perché?\n".encode("utf-8"),
    ))
    lines = project.read(f"as-is/discovery/interviews/{session}.md").splitlines()
    assert f"Bianchi: {hostile}" in lines and "D: Cosa succede?" in lines
    assert "Bianchi: Si ferma tutto. È così." in lines and "D: Perché?" in lines
    before = project.snapshot()
    both = refused(project.run(
        "discovery-session-append", "--session", session, "--question-file", "-", "--answer-file", "-", stdin=b"x\n",
    ))
    assert "stdin" in both.err
    refused(project.run(
        "discovery-session-append", "--session", session, "--question", "q", "--answer-file", project.cwd / "nope.txt",
    ))
    bad = project.put("bad.txt", b"caff\xe8\n")
    assert "UTF-8" in refused(project.run(
        "discovery-session-append", "--session", session, "--question", "q", "--answer-file", bad,
    )).err
    assert project.snapshot() == before


def test_an_os_error_of_the_transcript_is_an_error_line_and_exit_1_not_a_traceback(project: Project) -> None:
    session = _open(project, "Luca Bianchi", "sme")
    path = project.root / f"as-is/discovery/interviews/{session}.md"
    path.chmod(stat.S_IREAD)  # append_lines opens it for appending: the OS refuses, and it is not a TranscriptError
    try:
        result = project.run("discovery-session-append", "--session", session, "--question", "q", "--answer", "a")
    finally:
        path.chmod(stat.S_IWRITE | stat.S_IREAD)
    assert result.code == 1 and result.err.startswith("error: ") and "Traceback" not in result.err


def test_a_session_that_does_not_exist_and_one_that_is_opened_twice_are_refused(project: Project) -> None:
    assert "not found" in refused(project.run(
        "discovery-session-append", "--session", "nope", "--question", "q", "--answer", "a",
    )).err
    _open(project, "Luca Bianchi", "sme")
    before = project.snapshot()
    assert "already exists" in refused(project.run(
        "discovery-session-open", "--role", "sme", "--name", "Luca Bianchi", "--date", "2026-12-01",
    )).err
    assert project.snapshot() == before


# --------------------------------------------------------------------------------------------- discovery-outcomes


def _outcomes_for(rows: list[str], **special: dict) -> dict:
    return {row: special.get(row, {"to": "Neri, Galli", "outcome": "answered"}) for row in rows}


def _write_outcomes(project: Project, document: object) -> Path:
    return project.put("outcomes.json", json.dumps(document))


def _close(project: Project, document: object) -> Run:
    return project.run("discovery-outcomes", "--batch", "B01", "--outcomes", _write_outcomes(project, document))


def test_outcomes_close_the_questionnaire_and_write_the_gap_items(core: Project) -> None:
    rows = _rows(core.read(QUESTIONNAIRE))
    unknown, unasked = rows[0], rows[1]
    document = _outcomes_for(rows, **{
        unknown: {
            "to": "Neri", "outcome": "asked-no-answer", "session": "2026-12-01-architect-neri",
            "scope": {"repos": ["of-legacy"]},
        },
        unasked: {"to": "Galli", "outcome": "not-asked-no-interlocutor"},
    })
    assert ok(_close(core, document)).lines == [f"wrote {QUESTIONNAIRE}", f"wrote {GAPS}", "2 gap item(s)"]
    closed = core.read(QUESTIONNAIRE)
    assert "| pending |" not in closed and "\r" not in closed
    assert "| Neri | asked-no-answer |" in closed and "| Galli | not-asked-no-interlocutor |" in closed
    items = json.loads(core.read(GAPS))["items"]
    assert [item["key"] for item in items] == [f"gap-b01-{unknown.lower()}", f"gap-b01-{unasked.lower()}"]
    assert items[0]["session"] == "2026-12-01-architect-neri" and items[0]["scope"] == {"repos": ["of-legacy"]}
    assert items[0]["anchor"]["file"] == QUESTIONNAIRE
    assert "pending" in refused(_close(core, document)).err  # a closed batch is immutable


def test_a_questionnaire_that_is_all_answered_gives_an_empty_item_file(core: Project) -> None:
    result = ok(_close(core, _outcomes_for(_rows(core.read(QUESTIONNAIRE)))))
    assert result.lines[-1] == "0 gap item(s)" and json.loads(core.read(GAPS)) == {"items": []}


def _edit(document: dict, rows: list[str], entry: object) -> dict:
    return {**document, rows[0]: entry}


def test_bad_outcomes_are_refused_before_anything_is_written(core: Project) -> None:
    rows = _rows(core.read(QUESTIONNAIRE))
    good = _outcomes_for(rows)
    asked = {"to": "x", "outcome": "asked-no-answer", "session": "s"}
    cases = {
        "an entry that is not an object": (_edit(good, rows, "answered"), "object"),
        "a missing entry": ({k: v for k, v in good.items() if k != rows[0]}, "no outcome for"),
        "an unknown outcome": (_edit(good, rows, {"to": "x", "outcome": "maybe"}), "maybe"),
        "asked-no-answer without a session": (
            _edit(good, rows, {"to": "x", "outcome": "asked-no-answer"}), "session"),
        "a session on an answered question": (
            _edit(good, rows, {"to": "x", "outcome": "answered", "session": "s"}), "session"),
        "a scope that is not an object": (_edit(good, rows, {**asked, "scope": ["of-legacy"]}), "scope"),
        "a scope key the items do not know": (_edit(good, rows, {**asked, "scope": {"colour": ["red"]}}), "colour"),
        "a key nobody knows": (_edit(good, rows, {"to": "x", "outcome": "answered", "mood": "ok"}), "mood"),
    }
    before = core.snapshot()
    for label, (document, needle) in cases.items():
        result = refused(_close(core, document))
        assert needle in result.err, (label, result.err)
        assert core.snapshot() == before, label  # nothing was written, the questionnaire is still pending
    assert not core.exists(GAPS) and "| pending |" in core.read(QUESTIONNAIRE)


def test_an_outcomes_file_that_is_not_json_not_an_object_or_missing_is_refused(core: Project) -> None:
    run = lambda path: core.run("discovery-outcomes", "--batch", "B01", "--outcomes", path)  # noqa: E731
    assert "JSON" in refused(run(core.put("broken.json", "{ not json"))).err
    assert "object" in refused(run(_write_outcomes(core, ["Q-01"]))).err
    assert "none.json" in refused(run(core.cwd / "none.json")).err


def test_a_perimeter_form_is_refused_by_its_title_and_so_is_a_missing_questionnaire(project: Project) -> None:
    for batch, language in (("P01", "it"), ("P02", "en")):
        ok(project.run(
            "discovery-questionnaire", "--batch", batch, "--block", "perimeter", "--date", "2026-12-01", "--to", "Neri",
            "--language", language,
        ))
    before = project.snapshot()
    for batch in ("P01", "P02"):
        result = refused(project.run(
            "discovery-outcomes", "--batch", batch,
            "--outcomes", _write_outcomes(project, {"Q-P1": {"to": "x", "outcome": "answered"}}),
        ))
        assert "perimeter" in result.err, batch
    missing = refused(project.run("discovery-outcomes", "--batch", "B09", "--outcomes", _write_outcomes(project, {})))
    assert "questionnaire-B09.md" in missing.err and project.snapshot() == before


def test_a_questionnaire_that_a_fact_already_cites_is_refused_and_left_intact(core: Project) -> None:
    rows = _rows(core.read(QUESTIONNAIRE))
    sha = span_sha256_of_text(normalize_text(core.read(QUESTIONNAIRE).encode("utf-8")), "L9")
    fact = {
        "fact_id": fact_id_for(QUESTIONNAIRE, "L9", sha), "source_file": QUESTIONNAIRE, "locator": "L9",
        "span_sha256": sha, "extractor": "interview", "extractor_version": "1", "method": "stakeholder-declared",
        "confidence": 0.3, "human_verified": False,
    }
    core.write("as-is/evidence.ndjson", json.dumps(fact) + "\n")
    before = core.snapshot()
    result = refused(_close(core, _outcomes_for(rows)))
    assert "cited" in result.err and fact["fact_id"] in result.err
    assert core.snapshot() == before and not core.exists(GAPS)


# ---------------------------------------------------------------------------------------------- discovery-answers


def _docx(path: Path, rows: list[list[str]]) -> Path:
    namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def cell(text: str) -> str:
        return f"<w:tc><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p></w:tc>"

    table = "".join("<w:tr>" + "".join(cell(text) for text in row) + "</w:tr>" for row in rows)
    body = (
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>repos</w:t></w:r></w:p>'
        f"<w:tbl><w:tblPr/><w:tblGrid/>{table}</w:tbl>"
    )
    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{namespace}">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("word/document.xml", document.encode("utf-8"))
    return path


def _answers_args(batch: str, source: Path, flag: str = "--md", date: str = "2026-12-01") -> tuple[object, ...]:
    return ("--batch", batch, flag, source, "--role", "architect", "--name", "Marco Neri", "--date", date)


def test_answers_write_the_canonical_file_and_the_items_with_the_hash_of_the_normalized_input(project: Project) -> None:
    crlf_with_bom = b"\xef\xbb\xbf" + FORM_P01.replace("\n", "\r\n").encode("utf-8")
    result = ok(project.run("discovery-answers", *_answers_args("P01", project.put("form.md", crlf_with_bom))))
    assert result.lines == [
        "wrote as-is/discovery/answers-P01.md", f"wrote {WORK}/items-answers-P01.json", "1 perimeter item(s)",
    ]
    text = project.read("as-is/discovery/answers-P01.md")
    assert f"source_sha256: {hashlib.sha256(FORM_P01.encode('utf-8')).hexdigest()}" in text.splitlines()
    assert "\r" not in text and text.startswith("---\nbatch: P01\nrole: architect\n")
    items = json.loads(project.read(f"{WORK}/items-answers-P01.json"))["items"]
    assert [item["key"] for item in items] == ["p-p01-repos-of-legacy"]
    assert items[0]["anchor"]["file"] == "as-is/discovery/answers-P01.md"
    before = project.snapshot()
    again = refused(project.run("discovery-answers", *_answers_args("P01", project.put("again.md", FORM_P01), date="2026-12-02")))
    assert "already exists" in again.err and project.snapshot() == before  # a closed batch is never overwritten


def test_answers_from_a_docx_hash_the_raw_bytes_of_the_file(project: Project) -> None:
    header = ["id", "url", "commit_pin", "language", "owner", "access", "probe_allowed", "blocker", "authorization", "said"]
    row = ["of-legacy", "https://git.example.org/acme/of-legacy.git", "7f3a91c", "java", "Neri", "Granted", "", "",
           "acc-legacy#L5", "Written"]
    form = _docx(project.cwd / "form.docx", [header, row])
    ok(project.run("discovery-answers", *_answers_args("P01", form, "--docx")))
    text = project.read("as-is/discovery/answers-P01.md")
    assert f"source_sha256: {hashlib.sha256(form.read_bytes()).hexdigest()}" in text.splitlines()
    assert "| of-legacy |" in text and "| granted |" in text  # the closed vocabularies come out in lower case


def test_bad_answers_are_refused_and_write_nothing(project: Project) -> None:
    no_row = FORM_P01.rsplit("| of-legacy", 1)[0]
    cases = (
        ("a batch that is not a perimeter batch", "B01", FORM_P01, "P"),
        ("a document with no table at all", "P01", "Solo prosa, nessuna tabella.\n", "no row"),
        ("a form with headers and no row", "P01", no_row, "no row"),
        ("a granted asset with no authorization", "P01", FORM_P01.replace("acc-legacy#L5", ""), "authorization"),
        ("text that is not UTF-8", "P01", b"## repos\n| id |\n|---|\n| caff\xe8 |\n", "UTF-8"),
        # E1: a free cell goes into committed files as it is, so the form is refused and nothing is written
        ("a repo url with credentials", "P01", FORM_P01.replace("https://git", "https://mario:tok3n@git"), "credentials"),
        ("an email in owner", "P01", FORM_P01.replace("| Neri |", "| mario.rossi@example.org |"), "EMAIL=1"),
        ("an iban in the blocker", "P01", FORM_P01.replace("false |  |", "false | IT60X0542811101000000123456 |"), "IBAN=1"),
    )
    for label, batch, content, needle in cases:
        result = refused(project.run("discovery-answers", *_answers_args(batch, project.put("bad.md", content))))
        assert needle in result.err, (label, result.err)
        assert not any(leak in result.err for leak in ("tok3n", "mario.rossi", "IT60X0542")), (label, result.err)
        assert project.snapshot() == {}, label
    for source in (project.put("not.docx", b"plain text"), project.cwd / "absent.docx"):
        result = refused(project.run("discovery-answers", *_answers_args("P01", source, "--docx")))
        assert source.name in result.err and project.snapshot() == {}


# ----------------------------------------------------------------------------------------------- discovery-source


def test_a_legacy_document_is_redacted_and_its_payload_path_is_absolute(project: Project) -> None:
    text = "Verbale di avvio.\nContatto: mario.rossi@example.org per l'accesso.\nIl batch gira di notte.\n"
    source = project.put("verbale.txt", b"\xef\xbb\xbf" + text.encode("utf-8"))
    args = ("--kind", "legacy", "--slug", "verbale-avvio", "--title", "Verbale di avvio", "--date", "2019-05-03")
    result = ok(project.run("discovery-source", *args, "--file", source))
    assert result.lines[0] == "wrote as-is/discovery/sources/verbale-avvio.md"
    assert "redacted: EMAIL=1" in result.lines
    payload = Path(next(line for line in result.lines if line.startswith("payload: ")).removeprefix("payload: "))
    assert payload.is_absolute() and payload.is_file()
    assert payload == (project.root / WORK / "payload-verbale-avvio.txt").resolve()
    stored = project.read("as-is/discovery/sources/verbale-avvio.md")
    assert "mario.rossi@example.org" not in stored and "Documento: verbale-avvio" in stored
    assert project.exists("as-is/egress-log.jsonl")
    before = project.snapshot()  # a stored source is never overwritten
    assert "already exists" in refused(project.run("discovery-source", *args, "--file", source)).err
    assert project.snapshot() == before


def test_an_authorization_is_stored_without_a_payload(project: Project) -> None:
    assert authorize(project).lines == ["wrote as-is/discovery/authorizations/acc-legacy.md", "redacted: none"]
    assert not project.exists(WORK) and not project.exists("as-is/egress-log.jsonl")


def test_a_source_that_is_not_utf8_or_not_there_is_refused_without_guessing_the_encoding(project: Project) -> None:
    args = ("--kind", "legacy", "--slug", "old-doc", "--title", "Old", "--date", "2019-05-03")
    old = project.put("old.txt", "Perché è così\n".encode("cp1252"))
    assert "not valid UTF-8: re-save the file as UTF-8" in refused(project.run("discovery-source", *args, "--file", old)).err
    assert "gone.txt" in refused(project.run("discovery-source", *args, "--file", project.cwd / "gone.txt")).err
    assert project.snapshot() == {}


# ----------------------------------------------------------------------------------------------- discovery-census

CENSUS_ROWS = [
    {"name": "of-core", "clone_url": "https://git.example.org/acme/of-core.git", "language": "Java", "archived": False},
    {"name": ".github", "clone_url": "https://git.example.org/acme/.github.git", "language": None, "archived": False},
    {"name": "of-web", "html_url": "https://git.example.org/acme/of-web", "language": None, "archived": True},
]


def _census(project: Project, export: str | bytes, source: str = "acme") -> Run:
    return project.run(
        "discovery-census", "--source", source, "--export", project.put("export.json", export), "--date", "2026-12-01",
    )


def test_a_census_stores_the_repos_skips_invalid_names_and_writes_the_items(project: Project) -> None:
    result = ok(_census(project, json.dumps(CENSUS_ROWS)))
    assert "skipped .github: not a valid asset id" in result.err.splitlines()
    assert result.lines == [
        "wrote as-is/discovery/sources/census-acme.md", f"wrote {WORK}/items-census-acme.json", "2 repo(s), 1 skipped",
    ]
    stored = project.read("as-is/discovery/sources/census-acme.md")
    assert "| of-core |" in stored and "| of-web |" in stored and ".github" not in stored
    items = json.loads(project.read(f"{WORK}/items-census-acme.json"))["items"]
    assert [item["asset"]["id"] for item in items] == ["of-core", "of-web"]
    assert all(item["anchor"]["file"] == "as-is/discovery/sources/census-acme.md" for item in items)
    assert not project.exists("as-is/egress-log.jsonl")
    before = project.snapshot()  # a census is never overwritten; a later one is a new source
    assert "already exists" in refused(_census(project, json.dumps(CENSUS_ROWS[:1]))).err
    assert project.snapshot() == before
    ok(_census(project, json.dumps(CENSUS_ROWS[:1]), source="acme-2"))


def test_a_census_reads_pages_glued_together_nested_lists_and_one_object_per_line(project: Project) -> None:
    shapes = {
        "pages": json.dumps(CENSUS_ROWS[:1]) + json.dumps(CENSUS_ROWS[2:]),
        "lines": "\n".join(json.dumps(row) for row in (CENSUS_ROWS[0], CENSUS_ROWS[2])) + "\n",
        "nested": json.dumps([CENSUS_ROWS[:1], CENSUS_ROWS[2:]]).encode("utf-8-sig"),
    }
    for source, export in shapes.items():
        ok(_census(project, export, source=source))
        items = json.loads(project.read(f"{WORK}/items-census-{source}.json"))["items"]
        assert [item["asset"]["id"] for item in items] == ["of-core", "of-web"], source


def test_a_bad_census_is_refused_without_repeating_a_secret_and_writes_nothing(project: Project) -> None:
    secret_url = "https://user:s3cr3t-pass@git.example.org/acme/of-core.git"
    cases = {
        "an empty list": ("[]", "no repository"),
        "two rows for the same repo": (json.dumps([CENSUS_ROWS[0], CENSUS_ROWS[0]]), "of-core"),
        "a url with credentials": (json.dumps([{"name": "of-core", "clone_url": secret_url}]), "of-core"),
        "text that is not UTF-8": (b"[{\"name\": \"caff\xe8\"}]", "UTF-8"),
    }
    for label, (export, needle) in cases.items():
        result = refused(_census(project, export))
        assert needle in result.err and "s3cr3t" not in result.err + result.out, (label, result.err)
    missing = refused(project.run(
        "discovery-census", "--source", "acme", "--export", project.cwd / "none.json", "--date", "2026-12-01",
    ))
    assert "none.json" in missing.err and project.snapshot() == {}


def test_a_census_after_the_perimeter_round_skips_the_granted_repo_and_the_ledger_stays_valid(
    after_round_one: Project,
) -> None:
    ledger_before = after_round_one.read("as-is/claims.jsonl")
    export = [
        {"name": "of-legacy", "clone_url": "https://git.example.org/acme/of-legacy.git", "language": "Java"},
        {"name": "of-new", "clone_url": "https://git.example.org/acme/of-new.git", "language": "Go"},
    ]
    ok(_census(after_round_one, json.dumps(export)))

    proposed = propose(after_round_one)

    skipped = [line for line in proposed.lines if line.startswith("skipped c-acme-of-legacy: ")]
    assert len(skipped) == 1 and "AS-PERIM-001" in skipped[0]
    assert [line.split(":")[0] for line in proposed.lines if line.startswith("proposal ")] == ["proposal c-acme-of-new"]
    assert after_round_one.read("as-is/claims.jsonl") == ledger_before  # propose writes no claim
    apply_all(after_round_one, date="2026-12-03")

    assert ok(after_round_one.run("validate")).lines == ["OK"]
    by_id = {repo["id"]: repo for repo in landscape_of(after_round_one)["repos"]}
    assert by_id["of-legacy"]["access"] == "granted" and by_id["of-legacy"]["commit_pin"] == "7f3a91c"
    assert by_id["of-new"]["access"] == "unknown"
    assert json.loads(after_round_one.read("as-is/manifest.json"))["repos"] == [
        {"id": "of-legacy", "commit_pin": "7f3a91c"}
    ]


# ------------------------------------------------------------------------ discovery-conflicts, discovery-propose


def _interview(project: Project, role: str, name: str, answer_text: str) -> tuple[str, str]:
    session = _open(project, name, role)
    turn = json.loads(ok(project.run(
        "discovery-session-append", "--session", session, "--question", "Dove stanno i clienti?",
        "--answer", answer_text,
    )).out)
    return session, turn["answer"]


def _architecture_item(key: str, session: str, locator: str, statement: str, table: str) -> dict:
    return {
        "key": key, "topic": "architecture", "statement": statement, "scope": {"tables": [table]}, "said": "told",
        "anchor": {"file": f"as-is/discovery/interviews/{session}.md", "locator": locator},
    }


def _items(project: Project, name: str, items: list[dict], groups: list[dict] | None = None) -> Path:
    rel = f"{WORK}/items-{name}.json"
    project.write(rel, json.dumps({"items": items} if groups is None else {"items": items, "groups": groups}))
    return project.root / rel


@pytest.fixture(scope="module")
def voices_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two interviews that disagree about where the customers are: two item files, nothing proposed yet."""
    base = tmp_path_factory.mktemp("voices")
    project = Project(base)
    neri, at_neri = _interview(project, "architect", "Marco Neri", "I clienti stanno nella tabella CLIENTI.")
    galli, at_galli = _interview(project, "tech-lead", "Luca Galli", "I clienti stanno in ANAGRAFICA e clienti.")
    _items(project, "a-neri", [_architecture_item("arch-neri", neri, at_neri, "Clienti in CLIENTI.", "CLIENTI")])
    _items(project, "b-galli", [_architecture_item("arch-galli", galli, at_galli, "Clienti in ANAGRAFICA.", "clienti")])
    return base


@pytest.fixture
def voices(voices_base: Path, tmp_path: Path) -> Project:
    return copy_of(voices_base, tmp_path)


def test_conflicts_name_new_items_by_key_and_ledger_claims_by_id(voices: Project) -> None:
    expected = [{"a": "arch-neri", "b": "arch-galli", "shared": ["tables:CLIENTI"]}]
    assert json.loads(ok(voices.run("discovery-conflicts")).out) == expected  # no --items: the glob, in name order
    assert not voices.exists(PROPOSALS)
    propose(voices)
    apply_all(voices)
    claims = json.loads(ok(voices.run("discovery-conflicts")).out)
    assert [(pair["a"], pair["b"]) for pair in claims] == [("AS-ARCH-001", "AS-ARCH-002")]
    assert claims[0]["shared"] == ["tables:CLIENTI"]


def test_the_order_of_the_items_flags_is_the_order_of_the_items(voices: Project) -> None:
    neri, galli = voices.root / WORK / "items-a-neri.json", voices.root / WORK / "items-b-galli.json"
    forward = json.loads(ok(voices.run("discovery-conflicts", "--items", neri, "--items", galli)).out)
    backward = json.loads(ok(voices.run("discovery-conflicts", "--items", galli, "--items", neri)).out)
    assert (forward[0]["a"], forward[0]["b"]) == ("arch-neri", "arch-galli")
    assert (backward[0]["a"], backward[0]["b"]) == ("arch-galli", "arch-neri")
    assert json.loads(ok(voices.run("discovery-conflicts", "--items", neri)).out) == []
    relative = ok(voices.run("discovery-conflicts", "--items", f"{WORK}/items-a-neri.json"))  # looked up under the root
    assert json.loads(relative.out) == []


def test_a_group_in_the_items_takes_a_pair_out_of_the_candidates(voices: Project) -> None:
    _items(voices, "z-groups", [], groups=[{"group": "cg#clienti", "members": ["arch-neri", "arch-galli"]}])
    assert json.loads(ok(voices.run("discovery-conflicts")).out) == []
    proposed = propose(voices)
    assert sum(line.startswith("proposal ") for line in proposed.lines) == 2
    proposals = json.loads(voices.read(PROPOSALS))["proposals"]
    assert {proposal["claim"]["conflict_group"] for proposal in proposals} == {"cg#clienti"}


def test_propose_lists_every_proposal_and_skipped_item_and_then_deletes_the_stale_file(voices: Project) -> None:
    proposed = propose(voices)
    assert proposed.lines[0] == f"wrote {PROPOSALS}" and proposed.lines[-1] == "2 proposal(s), 0 skipped"
    assert [line.split(":")[0] for line in proposed.lines if line.startswith("proposal ")] == [
        "proposal arch-neri", "proposal arch-galli",
    ]
    apply_all(voices)
    assert voices.exists(PROPOSALS)  # apply leaves its file: only the next propose knows it is stale
    again = propose(voices)  # everything is in the ledger: the plan is empty
    assert [line.split(":")[0] for line in again.lines if line.startswith("skipped ")] == [
        "skipped arch-neri", "skipped arch-galli",
    ]
    assert again.lines[-1] == "0 proposal(s), 2 skipped"
    assert f"removed {PROPOSALS}" in again.lines and not voices.exists(PROPOSALS)
    assert not any(line.startswith("removed ") for line in propose(voices).lines)


def test_propose_deletes_the_stale_proposals_when_an_item_file_is_wrong(voices: Project) -> None:
    propose(voices)
    voices.write(f"{WORK}/items-broken.json", "{ not json")
    result = refused(voices.run("discovery-propose"))
    assert "items-broken.json" in result.err and f"removed {PROPOSALS}" in result.lines
    assert not voices.exists(PROPOSALS)


def test_a_missing_items_file_writes_nothing(voices: Project) -> None:
    before = voices.snapshot()
    for command in ("discovery-propose", "discovery-conflicts"):
        result = refused(voices.run(command, "--items", voices.cwd / "none.json"))
        assert "none.json" in result.err
    assert voices.snapshot() == before
