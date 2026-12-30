"""SKILL.md e contratto della fase 6 (`sdlc-asis-capabilities`): comandi, limiti dichiarati, gate, forma del risultato.

I controlli strutturali comuni a tutte le skill as-is stanno in `test_ctx_asis_skills.py`; qui solo quelli della fase.
"""
from __future__ import annotations

import json
import re

import pytest

from ctx_helpers import PLUGIN_ROOT, bash_blocks, cited_commands, passi

NAME = "sdlc-asis-capabilities"


@pytest.fixture
def skill_text_6(skill_text):
    return skill_text(NAME)


def _line_of(steps: str, pattern: str) -> int:
    rx = re.compile(pattern)
    for i, line in enumerate(steps.split("\n")):
        if rx.search(line):
            return i
    raise AssertionError(f"no line matches {pattern!r}")


def test_skill_cites_the_phase_commands_in_order(skill_text_6):
    assert cited_commands(skill_text_6) == [
        "validate", "capabilities-build", "capabilities-prepare", "capabilities-ingest", "apply", "validate",
    ]


def test_skill_says_the_build_covers_the_whole_perimeter(skill_text_6):
    steps = passi(skill_text_6)
    build = steps[steps.index("**2."):steps.index("**3.")]
    assert "intero perimetro" in build and "invariante 7" in build
    assert "avviso" in build and "db" in build and "frontend" in build and "integrations" in build


def _prerequisites(text: str) -> str:
    """La sezione `## Prerequisiti`, fino alla `## ` successiva (esclusa)."""
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## Prerequisiti")), None)
    assert start is not None, "no '## Prerequisiti' section"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), None)
    assert end is not None, "no '## ' heading after '## Prerequisiti'"
    return "\n".join(lines[start:end])


def test_skill_states_the_limit_of_r04d_1(skill_text_6):
    # R04d-1 emendato (DP04d-20): le chiavi esterne accettate si usano e si contano; solo le interfacce a file restano non lette
    prerequisites = _prerequisites(skill_text_6)
    for needle in ("relations_used", "relations_skipped", "as-is/int/file-interfaces.csv", "non letto"):
        assert needle in prerequisites, needle
    assert "relations.accepted.yaml" not in prerequisites


def test_skill_names_the_workflow_and_the_reduced_coverage_banner(skill_text_6):
    text = skill_text_6
    path = "${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-capabilities-names.js"
    assert f"scriptPath: {path}" in text
    assert (PLUGIN_ROOT / "workflows" / "sdlc-asis-capabilities-names.js").is_file()
    assert "COPERTURA RIDOTTA" in text and "buildNamePrompt" in text
    assert "classic" in text and "deep" in text


def test_gates_ask_before_the_llm_step_and_before_apply(skill_text_6):
    steps = passi(skill_text_6)
    ask = [i for i, line in enumerate(steps.split("\n")) if "AskUserQuestion" in line]
    prepare_at = _line_of(steps, r"sdlc-asis\.py\"?\s+capabilities-prepare\b")
    ingest_at = _line_of(steps, r"sdlc-asis\.py\"?\s+capabilities-ingest\b")
    apply_at = _line_of(steps, r"sdlc-asis\.py\"?\s+apply\b")
    workflow_at = _line_of(steps, "scriptPath")
    assert any(prepare_at < i < workflow_at for i in ask), "cost gate between prepare and the LLM step"
    assert any(ingest_at < i < apply_at for i in ask), "proposals gate between ingest and apply"


def test_work_paths_are_anchored_to_the_project_root(skill_text_6):
    steps = passi(skill_text_6)
    assert "as-is/.work/capabilities/" in steps
    assert not re.search(r"(?<!\$CTX_ROOT/)as-is/\.work/capabilities/", steps), "bare relative work path"
    blocks = "\n".join(bash_blocks(skill_text_6))
    assert '--result "$CTX_ROOT/as-is/.work/capabilities/result.json"' in blocks
    assert '--proposals "$CTX_ROOT/as-is/.work/capabilities/proposals.json"' in blocks


def test_classic_mode_spells_out_the_result_shape(skill_text_6):
    steps = passi(skill_text_6)
    start = steps.index("- **`classic`**")
    classic = steps[start:steps.index("**6.")]
    for needle in (
        "args.json", "`declared`", "`to_name`", "`to_name: true`", "buildNamePrompt", "un payload alla volta", "result.json", '"partial": true',
        "prompt_version", '"names"', '"verdicts"', '"meta_run"', '"output_tokens": 0', "n/d",
    ):
        assert needle in classic, needle


def test_proposals_gate_covers_verdicts_and_reject_all(skill_text_6):
    steps = passi(skill_text_6)
    assert "refuted" in steps and "vince sempre" in steps
    assert "--accept none" in steps and "ogni rifiuto lascia la sua riga" in steps


def test_contract_lists_the_commands_and_has_a_gate():
    contract = json.loads((PLUGIN_ROOT / "templates" / "asis" / "phases" / "capabilities.json").read_text("utf-8"))
    assert contract["commands"] == [
        "validate", "capabilities-build", "capabilities-prepare", "capabilities-ingest", "apply",
    ]
    assert contract["gate"] is True
