"""Shared fixtures of the sdlc_asis tests: a minimal, valid as-is project on disk.

``write_project`` is the model for every later test that needs a project: it computes real
span hashes and fact ids with ``sdlc_asis.spans``, so the project validates cleanly and a test
only has to apply ONE mutation to provoke ONE violation.
"""
from __future__ import annotations

import itertools
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pytest
from backend_data import CRONTAB_SRC, EMAIL, JAVA_PATH, JAVA_SRC, REPO, SCRIPT_SRC, SLICE
from db_data import DEMO_DATABASES, REPO_FILES, databases_block

from sdlc_asis.backend import backend_extract
from sdlc_asis.scan import scan, select
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, apply_proposals, dumps_line, refresh_manifest
from sdlc_asis.spans import (
    fact_id_for,
    file_sha256,
    normalize_text,
    repo_source,
    span_sha256,
    span_sha256_of_text,
)

INTERVIEW = "as-is/discovery/interviews/2026-11-20-architetto-neri.md"
AUTHORIZATION = "as-is/discovery/authorizations/2026-11-18-accesso-ba-back-end.md"

_INTERVIEW_TEXT = (
    "# Intervista architetto - 2026-11-20\n"
    "Interlocutore: Neri (architetto di soluzione)\n"
    "D: Qual è il modulo più critico?\n"
    "Neri: Il modulo ordini è il cuore del sistema: senza di esso la fatturazione si ferma.\n"
    "Neri: Il batch di fatturazione gira ogni notte alle 23:00.\n"
)
_AUTHORIZATION_TEXT = (
    "# Autorizzazione all'accesso in sola lettura\n"
    "Data: 2026-11-18\n"
    "Il responsabile del repository ba-back-end autorizza l'accesso in sola lettura al sorgente.\n"
    "Firmato: Rossi\n"
)
_COMMIT_PIN = "7f3a91c"


def _write_bytes(root: Path, rel: str, text: str) -> None:
    """Write ``text`` as UTF-8 with LF line ends, whatever the platform."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _fact(root: Path, source_file: str, locator: str) -> dict:
    """An evidence fact anchoring ``locator`` of ``source_file``; hash and id are the real ones."""
    span_sha = span_sha256(root / source_file, locator)
    return {
        "fact_id": fact_id_for(source_file, locator, span_sha),
        "source_file": source_file,
        "locator": locator,
        "span_sha256": span_sha,
        "extractor": "interview",
        "extractor_version": "1",
        "method": "stakeholder-declared",
        "confidence": 0.9,
        "human_verified": False,
    }


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def write_project(root: Path) -> Path:
    """Write a minimal valid as-is project under ``root`` and return ``root``.

    It holds one interview and one authorization transcript, one fact anchoring each, one
    ``declared`` claim on the interview fact, a landscape with a single ``granted`` repo
    whose ``access_evidence`` is the authorization fact, and the manifest tying it together.
    """
    _write_bytes(root, INTERVIEW, _INTERVIEW_TEXT)
    _write_bytes(root, AUTHORIZATION, _AUTHORIZATION_TEXT)
    interview_fact = _fact(root, INTERVIEW, "L4")
    authorization_fact = _fact(root, AUTHORIZATION, "L3")
    _write_bytes(root, "as-is/evidence.ndjson", _jsonl([interview_fact, authorization_fact]))
    claim = {
        "id": "AS-ARCH-001",
        "rev": 1,
        "statement": "Il modulo ordini è il cuore del sistema.",
        "kind": "declared",
        "status": "declared",
        "evidence": [interview_fact["fact_id"]],
        "scope": {"modules": ["ordini"]},
        "topic": "architecture",
        "declared_by": {
            "kind": "person",
            "role": "solution-architect",
            "name": "Neri",
            "date": "2026-11-20",
            "session": "2026-11-20-architetto-neri",
        },
    }
    _write_bytes(root, "as-is/claims.jsonl", _jsonl([claim]))
    # Dates, the pin and the fact id are left unquoted on purpose: the loader keeps them strings.
    _write_bytes(
        root,
        "as-is/discovery/landscape.yaml",
        "perimeter:\n"
        "  discovery_mode: interview\n"
        "  revalidated_at: 2026-11-20\n"
        "  declared_by: { kind: person, role: solution-architect, date: 2026-11-20 }\n"
        "  repos:\n"
        "    - id: ba-back-end\n"
        "      url: https://git.example.com/ba/ba-back-end.git\n"
        f"      commit_pin: {_COMMIT_PIN}\n"
        "      language: java\n"
        "      owner: team-ordini\n"
        "      access: granted\n"
        "      probe_allowed: false\n"
        f"      access_evidence: {authorization_fact['fact_id']}\n",
    )
    manifest = {
        "schema_version": 1,
        "repos": [{"id": "ba-back-end", "commit_pin": _COMMIT_PIN}],
        "discovery": {
            "landscape": "as-is/discovery/landscape.yaml",
            "landscape_sha": file_sha256(root / "as-is/discovery/landscape.yaml"),
            "discovery_mode": "interview",
            "declared_claims": 1,
            "unverified_declared": 1,
        },
    }
    _write_bytes(root, "as-is/manifest.json", json.dumps(manifest, indent=2) + "\n")
    return root


@pytest.fixture
def make_project(tmp_path: Path) -> Path:
    """Root of a freshly written minimal valid as-is project (see ``write_project``)."""
    return write_project(tmp_path / "project")


# ---------------------------------------------------------------------------
# Git fixtures: repos built under an isolated git environment
# ---------------------------------------------------------------------------

_GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "Fixture Author",
    "GIT_AUTHOR_EMAIL": "author@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture Committer",
    "GIT_COMMITTER_EMAIL": "committer@example.invalid",
}


def _git_date(iso: str) -> str:
    """An ISO 8601 date as git reads it unambiguously: UTC, explicit ``+0000`` offset.

    A date without offset is taken as UTC, never as the local time of the machine.
    """
    moment = datetime.fromisoformat(iso)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")


def _isolated_git_env(date: str | None) -> dict[str, str]:
    """The environment of every fixture git call.

    No ``GIT_*`` variable of the developer survives; system and global configuration are
    off; the identity is fixed; author and committer date are ``date`` when given. So a test
    never depends on the git configuration of the machine it runs on.
    """
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(_GIT_IDENTITY)
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        LC_ALL="C",
    )
    if date is not None:
        stamp = _git_date(date)
        env["GIT_AUTHOR_DATE"] = stamp
        env["GIT_COMMITTER_DATE"] = stamp
    return env


def _run_git(repo: Path, args: tuple[str, ...], *, date: str | None = None, stdin: bytes | None = None) -> str:
    """Run git in ``repo`` with the isolated environment; return stdout, stripped.

    Raises:
        AssertionError: git exited with a non-zero status (a broken fixture, not a product bug).
    """
    command = [
        "git",
        "-c", "core.autocrlf=false",
        "-c", "commit.gpgsign=false",
        "-c", "init.defaultBranch=main",
        *args,
    ]
    done = subprocess.run(
        command, cwd=repo, env=_isolated_git_env(date), input=stdin, capture_output=True, check=False
    )
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        raise AssertionError(f"fixture git {' '.join(args)} failed ({done.returncode}): {stderr}")
    return done.stdout.decode("utf-8", errors="replace").strip()


@pytest.fixture(scope="module")
def git_run() -> Callable[..., str]:
    """``git_run(repo, *args, date=None, stdin=None) -> str``: one isolated git call, stdout stripped.

    For tests that need what ``git_repo_factory`` cannot say: branches, merges, symlinks, gitlinks.
    ``date`` (ISO 8601) sets author and committer date. It keeps no state, so it is module-scoped:
    a module-scoped fixture can build a shared, read-only repo with it (a git call costs ~0.4 s).
    """

    def run(repo: Path, *args: str, date: str | None = None, stdin: bytes | None = None) -> str:
        return _run_git(repo, args, date=date, stdin=stdin)

    return run


@pytest.fixture
def git_repo_factory(tmp_path: Path) -> Callable[[list[tuple[str, dict[str, bytes | None]]]], tuple[Path, list[str]]]:
    """``git_repo_factory(commits) -> (repo folder, commit shas in order)``.

    ``commits`` is a list of ``(iso_date, {path: content})``: the date becomes author and
    committer date of the commit, and a content of ``None`` deletes the file. Every call builds
    a new repo under ``tmp_path``. The history is linear, on ``main``.
    """
    counter = itertools.count(1)

    def build(commits: list[tuple[str, dict[str, bytes | None]]]) -> tuple[Path, list[str]]:
        repo = tmp_path / "git-repos" / f"repo-{next(counter)}"
        repo.mkdir(parents=True)
        _run_git(repo, ("init", "-q"))
        for number, (date, changes) in enumerate(commits, start=1):
            for rel, content in changes.items():
                target = repo / rel
                if content is None:
                    target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
            _run_git(repo, ("add", "-A"), date=date)
            _run_git(repo, ("commit", "-q", "--allow-empty", "-m", f"commit {number}"), date=date)
        if not commits:
            return repo, []
        # One call for every sha (a git call costs ~0.4 s on a Windows laptop): oldest first.
        shas = _run_git(repo, ("rev-list", "--reverse", "--topo-order", "HEAD")).split()
        return repo, shas

    return build


# ---------------------------------------------------------------------------
# A project with a code repo in its perimeter: facts anchored on ``@app/...``
# ---------------------------------------------------------------------------

APP_REPO_ID = "app"
APP_SOURCE = "src/A.java"  # L3 is "public class A {"
APP_CRLF_SOURCE = "src/Crlf.java"  # committed with a BOM and CRLF line ends; its L3 is "public class Crlf {"
APP_LATIN1_SOURCE = "src/latin1.txt"  # committed as ISO-8859-1: not UTF-8
APP_FILES: dict[str, bytes] = {
    APP_SOURCE: b"package it.demo.app;\n\npublic class A {\n    int total() { return 1; }\n}\n",
    APP_CRLF_SOURCE: b"\xef\xbb\xbfpackage it.demo.app;\r\n\r\npublic class Crlf {\r\n}\r\n",
    APP_LATIN1_SOURCE: b"caff\xe8\n",
}
APP_CHECKOUT = "as-is/.checkouts/app"  # the default `asis_checkouts_dir`, relative to the project root
_APP_COMMIT_DATE = "2026-11-01T10:00:00"


def code_fact(repo_id: str, path: str, locator: str, text: bytes) -> dict:
    """An evidence fact anchoring ``locator`` of ``path`` in ``repo_id``; ``text`` is the content at the pin."""
    source_file = repo_source(repo_id, path)
    span_sha = span_sha256_of_text(normalize_text(text), locator)
    return {
        "fact_id": fact_id_for(source_file, locator, span_sha),
        "source_file": source_file,
        "locator": locator,
        "span_sha256": span_sha,
        "extractor": "regex",
        "extractor_version": "1.0",
        "method": "static-read",
        "confidence": 0.9,
        "human_verified": False,
    }


@pytest.fixture(scope="module")
def app_repo_template(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """``(repo folder, commit sha)``: ONE pristine git repo for the whole test module.

    A git call costs ~0.4 s here and a code project needs four to build its repo, so the tests
    copy this folder instead of building a repo each (a copy of a repo is a repo, same sha).
    """
    repo = tmp_path_factory.mktemp("app-template")
    _run_git(repo, ("init", "-q"))
    for rel, content in APP_FILES.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    _run_git(repo, ("add", "-A"), date=_APP_COMMIT_DATE)
    _run_git(repo, ("commit", "-q", "-m", "commit 1"), date=_APP_COMMIT_DATE)
    return repo, _run_git(repo, ("rev-parse", "HEAD"))


def _append_text(root: Path, rel: str, text: str) -> None:
    path = root / rel
    _write_bytes(root, rel, path.read_bytes().decode("utf-8") + text)


def write_code_project(root: Path, repo: Path, commit: str) -> Path:
    """Turn the valid project under ``root`` into one whose perimeter also holds the code repo ``app``.

    ``repo`` is copied to ``<root>/as-is/.checkouts/app``. ``app`` joins ``perimeter.repos`` with
    ``commit`` as its pin, a fact anchors ``@app/src/A.java`` L3, a claim cites it, and the
    manifest pin and landscape hash are refreshed: the project has no violation.
    """
    shutil.copytree(repo, root / APP_CHECKOUT)
    facts = [json.loads(line) for line in (root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()]
    authorization_fact_id = facts[1]["fact_id"]  # the access evidence of every repo of the fixture
    _append_text(
        root,
        "as-is/discovery/landscape.yaml",
        f"    - id: {APP_REPO_ID}\n"
        "      url: https://git.example.com/ba/app.git\n"
        f"      commit_pin: {commit}\n"
        "      language: java\n"
        "      access: granted\n"
        f"      access_evidence: {authorization_fact_id}\n",
    )
    fact = code_fact(APP_REPO_ID, APP_SOURCE, "L3", APP_FILES[APP_SOURCE])
    _append_text(root, "as-is/evidence.ndjson", _jsonl([fact]))
    claim = {
        "id": "AS-ARCH-002",
        "rev": 1,
        "statement": "La classe A è il punto di ingresso del modulo app.",
        "kind": "design-recovery",
        "status": "inferred",
        "evidence": [fact["fact_id"]],
    }
    _append_text(root, "as-is/claims.jsonl", _jsonl([claim]))
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    manifest["repos"].append({"id": APP_REPO_ID, "commit_pin": commit})
    manifest["discovery"]["landscape_sha"] = file_sha256(root / "as-is/discovery/landscape.yaml")
    _write_bytes(root, "as-is/manifest.json", json.dumps(manifest, indent=2) + "\n")
    return root


@pytest.fixture
def make_code_project(make_project: Path, app_repo_template: tuple[Path, str]) -> Path:
    """Root of a valid project whose perimeter holds the code repo ``app`` (see ``write_code_project``).

    The fact is row 3 of ``as-is/evidence.ndjson``; the repo is a copy of the module's template.
    """
    repo, commit = app_repo_template
    return write_code_project(make_project, repo, commit)


@pytest.fixture
def add_code_fact() -> Callable[[Path, str, str, str, bytes], dict]:
    """``add_code_fact(root, repo_id, path, locator, text) -> fact``: append a code fact to the evidence of ``root``.

    ``text`` is what the fact's span is computed from, whatever the repo really holds.
    """

    def add(root: Path, repo_id: str, path: str, locator: str, text: bytes) -> dict:
        fact = code_fact(repo_id, path, locator, text)
        _append_text(root, "as-is/evidence.ndjson", _jsonl([fact]))
        return fact

    return add


# ---------------------------------------------------------------------------
# A project to scan: two code repos, a known churn history and two criticality claims
# ---------------------------------------------------------------------------

SCAN_REPO_ID = "ba-back-end"  # the repo the base project already lists, now with a checkout and a real pin
SCAN_CHECKOUT = "as-is/.checkouts/ba-back-end"
SCAN_MODULE_A = "it.demo.a"  # 5 commits in the window
SCAN_MODULE_B = "it.demo.b"  # 1 commit in the window
SCAN_SESSION = "2026-11-20-architetto-neri"  # the interview of the base project: a clean transcript
_SCAN_A_JAVA = "src/main/java/it/demo/a/A.java"
_SCAN_B_JAVA = "src/main/java/it/demo/b/B.java"
_SCAN_DATES = (
    "2026-10-20T10:00:00", "2026-10-25T10:00:00", "2026-10-30T10:00:00", "2026-11-05T10:00:00", "2026-11-10T10:00:00",
)
_SCAN_B_BODY = (
    b"package it.demo.b;\n\npublic class B {\n"
    b"    int twice(int n) { if (n < 0) { return 0; } return n * 2; }\n}\n"
)


def _scan_a_body(revision: int) -> bytes:
    return (
        "package it.demo.a;\n\nimport it.demo.b.B;\n\npublic class A {\n"
        "    int run(int n) {\n"
        "        if (n > 0 && n < 10) { return new B().twice(n); }\n"
        "        for (int i = 0; i < n; i++) { n--; }\n"
        f"        return n; // revision {revision}\n"
        "    }\n}\n"
    ).encode("utf-8")


def _fast_import_stream(commits: list[tuple[str, dict[str, bytes]]]) -> bytes:
    """A ``git fast-import`` stream: linear history on ``main``, ``(iso date, {path: content})`` per commit."""
    out = bytearray()
    for number, (date, files) in enumerate(commits, start=1):
        stamp = f"{int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp())} +0000"
        message = f"commit {number}\n".encode("ascii")
        out += b"commit refs/heads/main\n"
        out += f"author {_GIT_IDENTITY['GIT_AUTHOR_NAME']} <{_GIT_IDENTITY['GIT_AUTHOR_EMAIL']}> {stamp}\n".encode()
        out += f"committer {_GIT_IDENTITY['GIT_COMMITTER_NAME']} <{_GIT_IDENTITY['GIT_COMMITTER_EMAIL']}> {stamp}\n".encode()
        out += b"data %d\n" % len(message) + message
        for path, content in files.items():
            out += f"M 100644 inline {path}\n".encode() + b"data %d\n" % len(content) + content + b"\n"
        out += b"\n"
    return bytes(out)


@pytest.fixture(scope="module")
def scan_repo_template(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """``(repo folder, head sha)``: ONE git repo with a known churn, built once per test module.

    Package ``it.demo.a`` (``A`` imports ``B``) is touched by 5 commits, ``it.demo.b`` by 1 (the
    first), all within 90 days of the head. Built with one ``git fast-import`` (a git call costs ~0.4 s).
    """
    repo = tmp_path_factory.mktemp("scan-template")
    _run_git(repo, ("init", "-q"))
    commits = [(_SCAN_DATES[0], {_SCAN_A_JAVA: _scan_a_body(1), _SCAN_B_JAVA: _SCAN_B_BODY})]
    commits += [(date, {_SCAN_A_JAVA: _scan_a_body(number)}) for number, date in enumerate(_SCAN_DATES[1:], start=2)]
    _run_git(repo, ("fast-import", "--quiet"), stdin=_fast_import_stream(commits))
    return repo, _run_git(repo, ("rev-parse", "HEAD"))


def _criticality_claim(claim_id: str, module: str, fact_id: str) -> dict:
    return {
        "id": claim_id,
        "rev": 1,
        "statement": f"Il modulo {module} è il più critico.",
        "kind": "declared",
        "status": "declared",
        "evidence": [fact_id],
        "scope": {"modules": [module]},
        "topic": "criticality",
        "declared_by": {
            "kind": "person",
            "role": "solution-architect",
            "name": "Neri",
            "date": "2026-11-20",
            "session": SCAN_SESSION,
        },
        "criticality": 3,
    }


def write_scan_project(root: Path, repo: Path, commit: str) -> Path:
    """Turn the code project under ``root`` into one a scan can read, and return ``root``.

    ``repo`` (the churn repo) becomes the checkout of ``ba-back-end`` and its ``commit`` the pin of that
    repo; two declared criticality-3 claims, ``AS-CRIT-001`` on ``it.demo.a`` and ``AS-CRIT-002`` on
    ``it.demo.b``, join the ledger, and the manifest follows. The project has no violation.
    """
    shutil.copytree(repo, root / SCAN_CHECKOUT)
    landscape = (root / "as-is/discovery/landscape.yaml").read_text("utf-8")
    assert f"commit_pin: {_COMMIT_PIN}" in landscape
    _write_bytes(root, "as-is/discovery/landscape.yaml", landscape.replace(_COMMIT_PIN, commit))
    interview_fact_id = json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[0])["fact_id"]
    claims = [
        _criticality_claim("AS-CRIT-001", SCAN_MODULE_A, interview_fact_id),
        _criticality_claim("AS-CRIT-002", SCAN_MODULE_B, interview_fact_id),
    ]
    _append_text(root, "as-is/claims.jsonl", _jsonl(claims))
    manifest = json.loads((root / "as-is/manifest.json").read_text("utf-8"))
    manifest["repos"][0]["commit_pin"] = commit
    manifest["discovery"]["landscape_sha"] = file_sha256(root / "as-is/discovery/landscape.yaml")
    manifest["discovery"]["declared_claims"] = 3
    manifest["discovery"]["unverified_declared"] = 3
    _write_bytes(root, "as-is/manifest.json", json.dumps(manifest, indent=2) + "\n")
    return root


@pytest.fixture(scope="module")
def build_scan_project(
    app_repo_template: tuple[Path, str], scan_repo_template: tuple[Path, str]
) -> Callable[[Path], Path]:
    """``build_scan_project(folder) -> root``: a whole scan project under ``folder`` (not yet scanned).

    For module-scoped fixtures that scan once and let the tests copy the result; ``make_scan_project``
    is the same project for a test that needs it unscanned.
    """

    def build(folder: Path) -> Path:
        root = write_code_project(write_project(folder), *app_repo_template)
        return write_scan_project(root, *scan_repo_template)

    return build


@pytest.fixture
def make_scan_project(make_code_project: Path, scan_repo_template: tuple[Path, str]) -> Path:
    """Root of a valid, unscanned project: ``make_code_project`` plus the churn repo and two criticality claims."""
    return write_scan_project(make_code_project, *scan_repo_template)


# ---------------------------------------------------------------------------
# A project ready for the LLM bridge of phase 3: scanned, one Java job slice selected, backend extracted
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def backend_repo_template(scan_repo_template, tmp_path_factory, git_run) -> tuple[Path, str]:
    """``(repo folder, head sha)``: the churn repo plus one commit with a Java job, its crontab and its script.

    A NEW fixture (it does not override ``scan_repo_template``): the scan tests keep the churn history they count on.
    The job holds an e-mail constant, the crontab an e-mail too (see ``backend_data``). Built once per module.
    """
    base, _head = scan_repo_template
    repo = tmp_path_factory.mktemp("backend-template")
    shutil.copytree(base, repo, dirs_exist_ok=True)
    git_run(repo, "reset", "-q", "--hard", "HEAD")  # the template was built by fast-import: its working tree is empty
    for rel, text in ((JAVA_PATH, JAVA_SRC), ("ops/crontab", CRONTAB_SRC), ("ops/run-nightly.sh", SCRIPT_SRC)):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    git_run(repo, "add", "-A", date="2026-11-12T10:00:00")
    git_run(repo, "commit", "-q", "-m", "jobs", date="2026-11-12T10:00:00")
    return repo, git_run(repo, "rev-parse", "HEAD")


def _declared_claim(claim_id: str, topic: str, scope: dict, *, status: str = "declared") -> dict:
    return {
        "id": claim_id, "rev": 1, "statement": f"Declared {claim_id}.", "kind": "declared", "status": status,
        "evidence": [], "scope": scope, "topic": topic,
        "declared_by": {"kind": "person", "role": "solution-architect", "name": "Neri", "date": "2026-11-20",
                        "session": SCAN_SESSION},
    }


@pytest.fixture(scope="module")
def built_backend_project(
    tmp_path_factory: pytest.TempPathFactory, app_repo_template: tuple[Path, str], backend_repo_template: tuple[Path, str]
) -> Path:
    """The project of ``make_backend_project``, built ONCE per module: tests copy it, never write to it."""
    folder = tmp_path_factory.mktemp("backend-project") / "project"
    root = write_scan_project(write_code_project(write_project(folder), *app_repo_template), *backend_repo_template)
    scan(root)
    apply_proposals(root, root / "as-is/.work/scan/proposals.json", accept=None, decided_by="tester", date="2026-12-01")
    select(root, [SLICE], decided_by="tester", ranking="A", date="2026-12-01")
    backend_extract(root)
    interview_fact = json.loads((root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()[0])["fact_id"]
    claims = [
        _declared_claim("AS-RISK-001", "risk", {"modules": ["it.demo.job"]}),
        _declared_claim("AS-ARCH-003", "architecture", {"repos": [REPO]}),
        _declared_claim("AS-HIST-001", "history", {"tables": ["FATTURE"]}),  # tables decide nothing
        # not a topic of phase 3 (criticality 0 is neutral for the slices); a perimeter claim would need an asset
        {**_declared_claim("AS-CRIT-003", "criticality", {"repos": [REPO]}), "criticality": 0},
        _declared_claim("AS-RISK-002", "risk", {"modules": ["it.demo.job"]}, status="confirmed"),  # already judged
        _declared_claim("AS-GAP-001", "risk", {"modules": ["it.demo.job"]}, status="gap"),  # phase 7
        _declared_claim("AS-RISK-003", "risk", {"modules": ["ordini"]}),  # another module
        {**_declared_claim("AS-RISK-004", "risk", {"modules": ["it.demo.job"]}), "statement": f"Contact {EMAIL} before a change."},
    ]
    for claim in claims:
        claim["evidence"] = [interview_fact]
    append_lines(root / "as-is/claims.jsonl", [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])
    refresh_manifest(root)
    return root


@pytest.fixture
def make_backend_project(built_backend_project: Path, tmp_path: Path) -> Path:
    """Root of a copy of the backend project: ``make_scan_project`` after ``scan``, ``apply`` of everything, ``select`` of
    the job slice ``ba-back-end:it.demo.job`` and ``backend-extract``, plus seven declared claims on it (see
    ``built_backend_project``). The repo holds a Java file with an e-mail constant and a ``crontab`` with its script.
    """
    destination = tmp_path / "project"
    shutil.copytree(built_backend_project, destination)
    return destination


# ---------------------------------------------------------------------------
# A project for the extraction of phase 2: the churn repo plus the files of ``db_data``, and a landscape with databases
# ---------------------------------------------------------------------------

_DB_COMMIT_DATE = "2026-11-12T10:00:00"
_DEMO_CODE = Path(__file__).resolve().parents[3] / "examples" / "ordini-fatturazione-brownfield" / "code"


def _commit_files(repo: Path, git_run: Callable[..., str], files: dict[str, bytes], message: str) -> tuple[Path, str]:
    for rel, content in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    git_run(repo, "add", "-A", date=_DB_COMMIT_DATE)
    git_run(repo, "commit", "-q", "-m", message, date=_DB_COMMIT_DATE)
    return repo, git_run(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def db_repo_template(scan_repo_template, tmp_path_factory, git_run) -> tuple[Path, str]:
    """``(repo folder, head sha)``: the churn repo plus one commit with the DDL, the package, a seed, a cp1252 ``.sql``
    file, a DAO and its bean (see ``db_data``). A NEW fixture, like ``backend_repo_template``. Built once per module."""
    base, _head = scan_repo_template
    repo = tmp_path_factory.mktemp("db-template")
    shutil.copytree(base, repo, dirs_exist_ok=True)
    git_run(repo, "reset", "-q", "--hard", "HEAD")  # the template was built by fast-import: its working tree is empty
    return _commit_files(repo, git_run, REPO_FILES, "database files")


def _with_databases(root: Path, block: str) -> Path:
    """Append ``block`` (a ``databases:`` section) LAST to the landscape, and refresh the manifest."""
    facts = [json.loads(line) for line in (root / "as-is/evidence.ndjson").read_text("utf-8").splitlines()]
    _append_text(root, "as-is/discovery/landscape.yaml", block.replace("{authorization}", facts[1]["fact_id"]))
    refresh_manifest(root)
    return root


@pytest.fixture(scope="module")
def built_db_project(
    tmp_path_factory: pytest.TempPathFactory, app_repo_template: tuple[Path, str], db_repo_template: tuple[Path, str]
) -> Path:
    """The project of ``make_db_project``, built ONCE per module: tests copy it, never write to it."""
    folder = tmp_path_factory.mktemp("db-project") / "project"
    root = write_scan_project(write_code_project(write_project(folder), *app_repo_template), *db_repo_template)
    return _with_databases(root, databases_block("{authorization}"))


@pytest.fixture
def make_db_project(built_db_project: Path, tmp_path: Path) -> Path:
    """Root of a copy of the database project: a code project whose repo ``ba-back-end`` holds the files of ``db_data``
    (DDL, a package, a seed, a cp1252 ``.sql`` file, a DAO and a JPA bean), and the repo ``app``. The landscape lists a
    ``pending`` and a ``granted`` database, last, after the repos. The manifest is refreshed; nothing is extracted."""
    destination = tmp_path / "project"
    shutil.copytree(built_db_project, destination)
    return destination


@pytest.fixture(scope="module")
def db_demo_repo_template(tmp_path_factory, git_run) -> tuple[Path, str]:
    """``(repo folder, head sha)``: a git repo that holds the code of the demo codebase, as it is on disk."""
    repo = tmp_path_factory.mktemp("db-demo-template")
    git_run(repo, "init", "-q", "-b", "main")
    files = {path.relative_to(_DEMO_CODE).as_posix(): path.read_bytes() for path in sorted(_DEMO_CODE.rglob("*")) if path.is_file()}
    return _commit_files(repo, git_run, files, "demo code")


@pytest.fixture(scope="module")
def built_db_demo_project(tmp_path_factory: pytest.TempPathFactory, db_demo_repo_template: tuple[Path, str]) -> Path:
    """A project whose only repo, ``ba-back-end``, holds the demo code; the landscape lists the database the way the
    discovery renders it (quoted id, pending, production). Built ONCE per module; tests copy it."""
    folder = tmp_path_factory.mktemp("db-demo-project") / "project"
    root = write_scan_project(write_project(folder), *db_demo_repo_template)
    return _with_databases(root, DEMO_DATABASES)
