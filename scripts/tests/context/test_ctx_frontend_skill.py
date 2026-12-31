"""SKILL.md e contratto della fase 4 (`sdlc-asis-frontend`), parte deterministica (Task 7 del piano 04b).

I controlli strutturali comuni a tutte le skill as-is stanno in `test_ctx_asis_skills.py`; qui solo quelli della fase:
il comando `frontend-extract` con le sue opzioni, l'analisi solo statica, i file di `as-is/fe/` e il report, la
frontiera, i codici di uscita dei Prerequisiti, e il passo finale che dice la verita' sulla meta' con il modello
(`frontend-prepare`, `frontend-ingest` e `apply` non ci sono ancora).
"""
from __future__ import annotations

import json
import re

import pytest

from ctx_helpers import (
    PLUGIN_ROOT, SCRIPTS, bash_blocks, check_apply_reject_all, check_cited_commands, check_commit_snippet,
    check_frontmatter, check_max_lines, check_sections_and_rules, cited_commands, cli_choices, passi,
)
from test_ctx_asis_skills import PHASE, SLASH

NAME = "sdlc-asis-frontend"
LAUNCHER = SCRIPTS / "sdlc-asis.py"
CONTRACT = PLUGIN_ROOT / "templates" / "asis" / "phases" / "frontend.json"
COMMANDS_OF_PART_1 = ["validate", "frontend-extract"]


@pytest.fixture
def text(skill_text) -> str:
    return skill_text(NAME)


def _section(text: str, heading: str) -> str:
    """La sezione che comincia con `heading`, fino alla `## ` successiva (esclusa)."""
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith(heading))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def _steps(text: str) -> list[str]:
    """I passi della sezione `## Passi`: ognuno comincia con `**<numero>. `."""
    return [part for part in re.split(r"(?m)^(?=\*\*\d+\. )", passi(text)) if re.match(r"\*\*\d+\. ", part)]


def _step_with(text: str, command: str) -> str:
    return next(step for step in _steps(text) if f"`{command}`**" in step.split("\n")[0])


# --- contratto e controlli strutturali ----------------------------------------------------------------------


def test_contract_lists_validate_and_frontend_extract():
    contract = json.loads(CONTRACT.read_bytes().decode("utf-8"))
    assert contract["commands"] == COMMANDS_OF_PART_1
    assert contract["gate"] is False and contract["graph_layer"] == "frontend"


def test_the_skill_passes_every_structural_check(text, tmp_path):
    check_frontmatter(text, NAME, SLASH[NAME], PHASE[NAME])
    check_max_lines(text)
    check_sections_and_rules(text)
    check_commit_snippet(text)
    check_apply_reject_all(text)
    check_cited_commands(text, COMMANDS_OF_PART_1, cli_choices(LAUNCHER, tmp_path))


def test_the_skill_is_no_longer_a_skeleton(text):
    assert "> scheletro:" not in text
    assert "(scheletro)" not in text
    assert "non è ancora operativa" not in text
    assert "Chiudi dicendo all'umano che la fase è ancora uno scheletro" not in text
    assert "nessuna: scheletro senza passo LLM" not in text


def test_skill_cites_the_phase_commands_in_order(text):
    assert cited_commands(text) == ["validate", "frontend-extract", "validate"]


def test_no_bash_block_cites_a_command_that_is_not_there_yet(text):
    blocks = "\n".join(bash_blocks(text))
    for missing in ("frontend-prepare", "frontend-ingest", " apply "):
        assert missing not in blocks, missing


# --- frontend-extract ---------------------------------------------------------------------------------------


def test_frontend_extract_covers_the_whole_perimeter_and_names_its_options(text):
    step = _step_with(text, "frontend-extract")
    assert "intero perimetro" in step and "invariante 7" in step
    assert "--sdlc-local" in step and "--checkouts-dir" in step
    assert "wrote" in step and "warning:" in step
    assert 'sdlc-asis.py" frontend-extract "$CTX_ROOT"' in step


def test_the_analysis_is_static_only_and_the_runtime_files_are_not_produced(text):
    assert "solo statica" in text and "crawl" in text
    assert "`as-is/fe/aria/`" in text and "`as-is/fe/tokens.json`" in text
    assert "non si producono" in text
    assert "not run: static analysis only" in text and "`runtime_layer`" in text
    assert "`not_produced`" in text


def test_the_skill_names_the_files_the_command_writes(text):
    step = _step_with(text, "frontend-extract")
    for needle in (
        "as-is/graph/layers/frontend.nodes.csv", "as-is/graph/layers/frontend.edges.csv",
        "as-is/graph/layers/frontend.frontier.csv", "as-is/fe/screens.json", "as-is/fe/navigation.json",
        "as-is/fe/navigation.graphml", "as-is/fe/fields.csv", "as-is/fe/validation-rules.json",
        "as-is/fe/extraction-report.json", "as-is/graph/nodes.csv", "as-is/graph/edges.csv",
        "as-is/manifest.json", "frontend-static",
    ):
        assert needle in step, needle
    for edge in ("`NAVIGATES`", "`CONSUMES`"):
        assert edge in step, edge


def test_the_skill_says_what_validation_rules_and_fields_hold(text):
    step = _step_with(text, "frontend-extract")
    for needle in ("`onsubmit`", "costanti", "as-is/fe/fields.csv", "as-is/fe/validation-rules.json", "`states`"):
        assert needle in step, needle


def test_the_skill_names_the_report_and_its_figures(text):
    for needle in (
        "as-is/fe/extraction-report.json", "`schema_version`", "`files`", "`screens`", "`functions`", "`edges`",
        "`navigates`", "`consumes`", "`self_links`", "`external_links`", "`unresolved_calls`", "`partial_parse`",
        "`language_inventory_only`", "`unresolved_handlers`", "`not_produced`", "`runtime_layer`",
    ):
        assert needle in text, needle


def test_the_skill_says_what_goes_to_the_frontier(text):
    step = _step_with(text, "frontend-extract")
    for needle in ("`unresolved-call`", "`language-inventory-only:<lingua>`", "`partial-parse`", "frontiera"):
        assert needle in step, needle
    assert "non è testo UTF-8" in step or "non è UTF-8" in step


def test_the_exit_codes_and_the_stop_rule_are_in_the_steps(text):
    steps = passi(text)
    assert "exit 1" in steps.lower() and "exit 2" in steps.lower()
    assert "Un exit 1 o 2 si riporta com'è" in steps or "su 1 e 2 **fermati**" in steps


# --- prerequisiti e modalita' --------------------------------------------------------------------------------


def test_prerequisites_state_the_exit_codes_and_the_optional_backend_layer(text):
    prerequisites = _section(text, "## Prerequisiti")
    lines = prerequisites.split("\n")
    exit_2 = next(ln for ln in lines if "exit 2" in ln)
    assert "scan" in exit_2 and "checkout" in exit_2 and "`ok`" in exit_2
    exit_1 = next(ln for ln in lines if "exit 1" in ln)
    assert "gate" in exit_1 and "impostazion" in exit_1
    backend = next(ln for ln in lines if "backend" in ln)
    assert "facoltativo" in backend and "warning:" in backend and "frontiera" in backend
    assert "`access: granted`" in prerequisites and "commit pin" in prerequisites


def test_orchestration_section_says_there_is_no_llm_step_yet(text):
    section = _section(text, "## Modalità di orchestrazione")
    assert "nessuna" in section
    assert "scriptPath" not in text and "sdlc-asis-frontend-rules.js" not in text
    assert "COPERTURA RIDOTTA" not in text


# --- gate, commit e passo finale ------------------------------------------------------------------------------


def test_the_only_gate_is_the_commit(text):
    gate = _section(text, "## Gate")
    rows = [ln for ln in gate.split("\n") if ln.startswith("| ⏸")]
    assert len(rows) == 1 and "Commit" in rows[0]
    commit = next(step for step in _steps(text) if "Commit.**" in step.split("\n")[0])
    assert "AskUserQuestion" in commit or "conferma" in commit
    assert "docs(as-is): fase 4" in commit


def test_the_last_step_says_the_model_half_is_not_available_yet(text):
    last = _steps(text)[-1]
    first_line = last.split("\n")[0]
    assert "modello" in first_line
    for needle in (
        "`frontend-prepare`", "`frontend-ingest`", "`apply`", "non è ancora disponibile", "`--accept none`",
        "ogni rifiuto lascia la sua riga", "`as-is/decisions.md`",
    ):
        assert needle in last, needle
    # e' vero: la meta' con il modello si dice in prosa, senza un blocco di codice che la faccia partire
    assert "```" not in last
    assert "sdlc-asis.py" not in last


def test_rules_state_the_static_and_the_read_only_limits(text):
    rules = _section(text, "## Regole fondamentali")
    for needle in ("solo statica", "intero perimetro", "as-is/fe/", "AskUserQuestion", "-I"):
        assert needle in rules, needle
