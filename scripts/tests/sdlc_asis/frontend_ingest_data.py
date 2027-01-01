"""The fixed content and the helpers of the tests of ``bridge_frontend.ingest`` (``test_asis_bridge_frontend*.py``).

The project is ``make_backend_project`` (conftest.py): a code repo at a pin with one Java file, a ledger and a landscape. The
``args.json`` that ``frontend-prepare`` would leave is written by hand (``write_args``) so that the checks of ``ingest`` are
tried one by one, with results in memory: the Java file stands for a page or a script, because ``ingest`` does not look at
the language of a source, only at whether the citation is in the list ``sources`` of the slice. Three rules of the server
(``AS-JOB-001..003``) are added to the ledger. A test module imports the fixtures ``fe_base`` and ``fe`` from here.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from backend_data import JAVA, REPO, SLICE

from sdlc_asis import bridge_frontend as bf
from sdlc_asis.writer import CLAIM_KEY_ORDER, append_lines, dumps_line

AT = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
WORK = "as-is/.work/frontend"
ARGS = f"{WORK}/args.json"
PROPOSALS = f"{WORK}/proposals.json"
CLAIMS = "as-is/claims.jsonl"
MODULE = "it.demo.job"
PAGE = f"@{REPO}/web/ordini.jsp"  # the ids of the screens are only strings for ingest: nothing opens them
PAGE2 = f"@{REPO}/web/fatture.jsp"
SERVER = ["AS-JOB-001", "AS-JOB-002", "AS-JOB-003"]
LIMIT_LINE = ("L6", "private static final long DAILY_LIMIT = 5000;")  # a line of the Java file with no personal datum
IF_LINE = ("L10", "if (amount > DAILY_LIMIT) {")
THROW_LINE = ("L11", 'throw new IllegalStateException("amount above the daily limit");')
SENTENCE = "The list is shown with the orders of the customer."
SLUG_TOO_LONG = "a" * 41
RULE_ENTRY = "malformed rule: statement, given, when, then and a numeric confidence are required"
STATE_ENTRY = "malformed state entry: slice, screen, name and description are required"
STATE_NAME = "malformed state name: at least two words, at most 80 characters, no colon, line break or control character"
SLUG = (
    "invalid conflict group slug: lower-case letters, digits and hyphens, starting with a letter or a digit, "
    "at most 40 characters"
)
NO_SCREEN = "malformed rule: at least one screen of the slice is required"


def cite(line: tuple[str, str] = LIMIT_LINE, source: str = JAVA) -> dict:
    return {"source_file": source, "locator": line[0], "quote": line[1]}


def rule(**more) -> dict:
    entry = {
        "slice": SLICE, "screens": [PAGE], "statement": "WHEN the quantity of a row is above 5000 THE SYSTEM SHALL block the form",
        "given": "a row of the order form", "when": "the quantity is above 5000", "then": "the form is not sent",
        "confidence": 0.85, "citations": [cite()], "conflicts_with": [], "conflict_group": None,
    }
    entry.update(more)
    return entry


def state(**more) -> dict:
    entry = {
        "slice": SLICE, "screen": PAGE, "name": "Order list shown", "description": SENTENCE, "citations": [cite()],
    }
    entry.update(more)
    return entry


def verdict(claim_id: str = "AS-ARCH-003", verdict: str = "confirmed", **more) -> dict:
    entry = {
        "claim_id": claim_id, "verdict": verdict, "slice": SLICE, "citations": [cite()], "rationale": "the code says so",
    }
    entry.update(more)
    return entry


def server_rule(claim_id: str, **more) -> dict:
    claim = {
        "id": claim_id, "rev": 1, "statement": f"WHEN the job runs THE SYSTEM SHALL apply {claim_id}", "kind": "design-recovery",
        "status": "inferred", "evidence": ["f#00000000"], "scope": {"repos": [REPO], "modules": [MODULE]},
        "behavior": {"given": "a billing run", "when": "the amount is high", "then": "the run stops"},
    }
    claim.update(more)
    return claim


def declared(claim_id: str) -> dict:
    return {
        "id": claim_id, "rev": 1, "statement": "Declared.", "kind": "declared", "status": "declared", "evidence": ["f#00000000"],
        "scope": {"repos": [REPO]}, "topic": "risk",
    }


def append_claims(root: Path, claims: list[dict]) -> None:
    append_lines(root / CLAIMS, [dumps_line(claim, CLAIM_KEY_ORDER) for claim in claims])


def write_args(root: Path, **more) -> None:
    args = {
        "prompt_version": "1.0", "language": "it", "model": None,
        "slices": [{
            "slice": SLICE, "payload_path": "unused", "payload_sha256": "0" * 64, "sources": [JAVA],
            "screens": [PAGE, PAGE2], "server_rules": SERVER,
        }],
        "declared": [{"id": "AS-ARCH-003", "statement": "Declared AS-ARCH-003.", "slices": [SLICE]}],
        "skipped": [], "estimates": {SLICE: {"tokens_in": 100, "tokens_out": 50}},
    }
    args.update(more)
    path = root / ARGS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(args), "utf-8")


TOUCHED = (CLAIMS, ARGS, PROPOSALS, f"{WORK}/result.json", "as-is/inventory.jsonl", "as-is/cost-log.jsonl")


@pytest.fixture(scope="module")
def fe_base(built_backend_project, tmp_path_factory) -> Path:
    """One copy of the backend project for the module, with three rules of the server in the ledger and the args."""
    root = tmp_path_factory.mktemp("frontend-ingest") / "project"
    shutil.copytree(built_backend_project, root)
    append_claims(root, [server_rule(claim_id) for claim_id in SERVER])
    write_args(root)
    return root


@pytest.fixture
def fe(fe_base) -> Path:
    """`fe_base` for one test: the files a test (or `ingest`) writes are put back as they were when it ends. A copy of
    the project for each test costs more than the whole ingest."""
    saved = {rel: (fe_base / rel).read_bytes() if (fe_base / rel).is_file() else None for rel in TOUCHED}
    yield fe_base
    for rel, data in saved.items():
        if data is None:
            (fe_base / rel).unlink(missing_ok=True)
        else:
            (fe_base / rel).write_bytes(data)


def run_ingest(root: Path, *, rules=(), states=(), verdicts=(), tokens: int = 1234):
    """``(outcome, proposals.json parsed)`` of one ingest of a result made of the given entries."""
    result = root / WORK / "result.json"
    result.write_text(
        json.dumps({
            "rules": list(rules), "states": list(states), "verdicts": list(verdicts),
            "meta_run": {"slices": 1, "output_tokens": tokens},
        }),
        "utf-8",
    )
    outcome = bf.ingest(root, result, now=lambda: AT)
    return outcome, json.loads((root / PROPOSALS).read_text("utf-8"))


def by_action(proposals: dict, action: str) -> list[dict]:
    return [item for item in proposals["proposals"] if item["action"] == action]


def reasons(outcome) -> list[str]:
    return [reason for _what, reason in outcome.rejected]
