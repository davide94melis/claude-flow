"""Plan 02b, Task 6 - the LLM bridge split in a part that does not depend on the phase and the bridge of phase 3.

``bridge_common`` holds the check of the citations, the claim and verdict proposals and the cost line, parametrized by an
immutable ``PhaseBridge``. ``bridge`` stays the bridge of phase 3 and builds its own ``PhaseBridge`` from its constants
(DP27). The project is the ``make_backend_project`` fixture of conftest.py: a second phase has no project of its own yet, so
the test of a "db" bridge borrows the arguments of the phase 3 prepare, copied under the work folder of the fake phase.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from backend_data import JAVA

from sdlc_asis import bridge, bridge_common
from sdlc_asis.scan import ScanEnvironmentError

AT = datetime(2026, 12, 2, 9, 30, tzinfo=timezone.utc)
LIMIT_QUOTE = 'if (amount > DAILY_LIMIT) { throw new IllegalStateException("amount above the daily limit"); }'
DB_WORK = "as-is/.work/db"
DB_RULES = "as-is/db/rules.jsonl"
FORBIDDEN_IN_COMMON = (
    "backend", "as-is/be/", "FALLBACK_AREA", "DECLARED_TOPICS", "PROMPT_NAME", "RULES_PATH", "WORK_DIR", "phase 3",
)


def _bridge(**changes) -> bridge_common.PhaseBridge:
    fields = {
        "phase": "db", "work_dir": DB_WORK, "prompt_name": "db-rules", "prompt_version": "1.0", "rules_path": DB_RULES,
        "extractor": "regex+llm", "extractor_version": "1.0", "method": "static-read", "area_of": lambda module: "DB",
    }
    return bridge_common.PhaseBridge(**{**fields, **changes})


def _cite(source: str, locator: str, quote: str) -> dict:
    return {"source_file": source, "locator": locator, "quote": quote}


def _rule(statement: str, citations: list[dict], *, confidence: float = 0.9) -> dict:
    return {
        "slice": "ba-back-end:it.demo.job", "statement": statement, "given": "a billing run",
        "when": "the amount is above the limit", "then": "the run fails", "confidence": confidence,
        "citations": citations,
    }


def _write_result(directory: Path, *, rules=(), verdicts=(), output_tokens: int = 1234) -> Path:
    path = directory / "result.json"
    path.write_text(
        json.dumps({
            "rules": list(rules), "verdicts": list(verdicts),
            "meta_run": {"slices": 1, "failed": [], "extracted": len(rules), "kept": len(rules), "output_tokens": output_tokens},
        }),
        encoding="utf-8",
    )
    return path


# -- the common part knows nothing of the phase --------------------------------------------------------------------


def test_common_bridge_has_no_backend_constants():
    source = Path(bridge_common.__file__).read_text(encoding="utf-8")
    assert [word for word in FORBIDDEN_IN_COMMON if word in source] == []


# -- a second phase ------------------------------------------------------------------------------------------------


def test_a_second_phase_bridge_ingests_its_own_rules(make_backend_project):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)  # the arguments of the slice, with the sources the model was sent
    (root / DB_WORK).mkdir(parents=True)
    shutil.copyfile(root / bridge.ARGS_PATH, root / DB_WORK / "args.json")
    rules = [
        _rule("WHEN the amount is above the limit THE SYSTEM SHALL fail", [_cite(JAVA, "L10-L12", LIMIT_QUOTE)]),
        _rule("too short", [_cite(JAVA, "L14", "x;")]),  # 2 non-space characters anchor nothing
    ]
    document = bridge_common.read_result(_write_result(root / DB_WORK, rules=rules))

    result = bridge_common.ingest_document(
        root, _bridge(), document, sdlc_local=None, checkouts_dir=None, clock=lambda: AT
    )

    assert (result.created, result.revised, result.rules_seen) == (1, 0, 2)
    ((description, reason),) = result.rejected
    assert description == "too short" and "quote too short" in reason
    assert result.proposals_path == root / DB_WORK / "proposals.json"
    proposals = json.loads(result.proposals_path.read_text("utf-8"))
    assert proposals["phase"] == "db" and proposals["extra"]["prompt_version"] == "1.0"
    (proposal,) = proposals["proposals"]
    assert proposal["id"] == "AS-DB-001"  # the area is the one of the bridge
    assert proposal["action"] == "create" and proposal["claim"]["kind"] == "design-recovery"
    (fact,) = proposal["facts"]
    assert (fact["extractor"], fact["extractor_version"], fact["method"]) == ("regex+llm", "1.0", "static-read")
    cost = [json.loads(line) for line in (root / "as-is/cost-log.jsonl").read_text("utf-8").splitlines()]
    assert [(line["at"], line["phase"], line["output_tokens"]) for line in cost] == [("2026-12-02T09:30:00Z", "db", 1234)]
    assert not (root / "as-is/.work/backend/proposals.json").exists()  # nothing of the other phase is touched
    assert not (root / DB_RULES).exists()  # the render of the rules belongs to the phase


def test_a_missing_arguments_file_names_the_prepare_of_the_phase(make_backend_project):
    with pytest.raises(ScanEnvironmentError) as raised:
        bridge_common.read_args(make_backend_project, _bridge())
    assert str(raised.value) == f"{DB_WORK}/args.json not found: run `db-prepare` first"


# -- PhaseBridge ---------------------------------------------------------------------------------------------------


def test_phase_bridge_is_immutable_and_keeps_no_trailing_slash():
    phase_bridge = _bridge(work_dir=DB_WORK + "/")
    assert phase_bridge.work_dir == DB_WORK
    assert (phase_bridge.args_path, phase_bridge.proposals_path) == (f"{DB_WORK}/args.json", f"{DB_WORK}/proposals.json")
    with pytest.raises(dataclasses.FrozenInstanceError):
        phase_bridge.phase = "other"  # type: ignore[misc]


def test_every_field_of_a_phase_bridge_is_required():
    required = {field.name for field in dataclasses.fields(bridge_common.PhaseBridge)}
    assert required == {
        "phase", "work_dir", "prompt_name", "prompt_version", "rules_path", "extractor", "extractor_version", "method",
        "area_of",
    }
    with pytest.raises(TypeError):
        bridge_common.PhaseBridge(phase="db", work_dir=DB_WORK)  # type: ignore[call-arg]


# -- the bridge of phase 3 -----------------------------------------------------------------------------------------


def test_the_bridge_of_phase_3_is_built_from_the_module_constants():
    assert bridge.BACKEND == bridge_common.PhaseBridge(
        phase=bridge.PHASE, work_dir=bridge.WORK_DIR, prompt_name=bridge.PROMPT_NAME, prompt_version=bridge.PROMPT_VERSION,
        rules_path=bridge.RULES_PATH, extractor=bridge.EXTRACTOR, extractor_version=bridge.EXTRACTOR_VERSION,
        method=bridge.METHOD, area_of=bridge._area,
    )
    assert (bridge.BACKEND.args_path, bridge.BACKEND.proposals_path) == (bridge.ARGS_PATH, bridge.PROPOSALS_PATH)
    assert bridge.IngestResult is bridge_common.IngestResult and bridge.COST_LOG_PATH == bridge_common.COST_LOG_PATH


def test_ingest_of_phase_3_reads_the_module_bridge_at_call_time(make_backend_project, monkeypatch):
    root = make_backend_project
    bridge.prepare(root, now=lambda: AT)
    rule = _rule("WHEN the amount is above the limit THE SYSTEM SHALL fail", [_cite(JAVA, "L10-L12", LIMIT_QUOTE)])
    result_path = _write_result(root / "as-is/.work/backend", rules=[rule])
    monkeypatch.setattr(bridge, "BACKEND", dataclasses.replace(bridge.BACKEND, phase="probe", area_of=lambda module: "PRB"))
    result = bridge.ingest(root, result_path, now=lambda: AT)
    proposals = json.loads(result.proposals_path.read_text("utf-8"))
    assert proposals["phase"] == "probe" and [item["id"] for item in proposals["proposals"]] == ["AS-PRB-001"]
