"""SKILL.md e contratto della fase 4 (`sdlc-asis-frontend`), parte deterministica (Task 7 del piano 04b).

I controlli strutturali comuni a tutte le skill as-is stanno in `test_ctx_asis_skills.py`; qui solo quelli della fase:
il comando `frontend-extract` con le sue opzioni, l'analisi solo statica, i file di `as-is/fe/` e il report, la
frontiera, i codici di uscita dei Prerequisiti, e il passo finale che dice la verita' sulla meta' con il modello
(`frontend-prepare`, `frontend-ingest` e `apply` non ci sono ancora).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from ctx_helpers import (
    PLUGIN_ROOT, SCRIPTS, bash_blocks, check_apply_reject_all, check_cited_commands, check_commit_snippet,
    check_frontmatter, check_max_lines, check_sections_and_rules, cited_commands, clean_env, cli_choices, passi,
)
from phase4_helpers import WRITTEN
from sdlc_asis.fe_graph import FRONTEND_ONLY_EXTENSIONS
from sdlc_asis.fe_outputs import summary_line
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


def test_the_stop_rule_is_in_the_steps_and_the_exit_codes_in_the_prerequisites(text):
    steps = passi(text)
    assert "exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**" in steps
    assert "nei Prerequisiti" in steps
    assert "exit 2" in _section(text, "## Prerequisiti") and "exit 1" in _section(text, "## Prerequisiti")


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


# --- giro di correzioni: ogni frase della skill e' vera rispetto al codice ----------------------------------------


def _lines_with(step: str, *needles: str) -> list[str]:
    return [line for line in step.split("\n") if all(needle in line for needle in needles)]


def test_unresolved_call_covers_calls_links_and_actions_that_lead_nowhere(text):
    step = _step_with(text, "frontend-extract")
    lines = _lines_with(step, "`unresolved-call`:")
    assert len(lines) == 1, "one line defines unresolved-call"
    for needle in (
        "non combacia con nessun endpoint", "un link o l'`action` di un form", "non porta a una pagina del grafo",
        "`missing.jsp`", "percorso assoluto", "radice web", "espressione JSP nel percorso",
    ):
        assert needle in lines[0], needle


def test_the_inventory_only_extensions_are_the_ones_of_the_code(text):
    step = _step_with(text, "frontend-extract")
    for extension in sorted(FRONTEND_ONLY_EXTENSIONS):
        assert f"`{extension}`" in step, extension
    assert "`.ts`" in step and "`language-inventory-only:ts`" in step
    assert "estensione senza il punto" in step


def test_only_some_top_level_functions_are_nodes_and_the_rest_is_said(text):
    step = _step_with(text, "frontend-extract")
    for needle in (
        "`function f(...)`", "`var`, `let` o `const f = function(...)`", "funzioni freccia", "metodi di un oggetto",
        "funzioni annidate", "si esegue subito", "non vanno in frontiera",
    ):
        assert needle in step, needle
    assert "ogni funzione JavaScript di primo livello" not in text
    figures = "\n".join(_lines_with(text, "`functions`"))
    assert "`function f(...)`" in figures and "senza nessuna riga in frontiera" in figures
    rule = next(line for line in _section(text, "## Regole fondamentali").split("\n") if line.startswith("7."))
    assert "funzioni freccia" in rule and "non danno" in rule and "frontiera" in rule


def test_consumes_comes_from_javascript_calls_and_from_links_and_actions(text):
    step = _step_with(text, "frontend-extract")
    lines = _lines_with(step, "`CONSUMES`", "`$.getJSON`")
    assert lines, "no line lists the calls of CONSUMES with $.getJSON"
    for needle in (
        "`fetch`", "`xhr.open`", "`$.ajax`", "`$.get`", "`$.post`", "`href`", "`action`", "combaciano con un endpoint",
    ):
        assert needle in lines[0], needle


def test_fields_csv_has_a_row_for_a_field_outside_every_form(text):
    step = _step_with(text, "frontend-extract")
    line = _lines_with(step, "as-is/fe/fields.csv")[0]
    assert "campo che ha un nome" in line and "colonna `form` è vuota" in line and "fuori da ogni form" in line


def test_prerequisites_say_what_is_left_after_a_late_error_and_where_unread_repos_are(text):
    prerequisites = _section(text, "## Prerequisiti")
    for needle in (
        "a scrivere i file, a unire gli strati o ad aggiornare il manifest", "dopo la prima scrittura",
        "riscrive tutto con gli stessi byte", "as-is/slice-plan.md", "non li nomina",
    ):
        assert needle in prerequisites, needle
    assert "Senza questo strato" in prerequisites


def test_exit_codes_are_said_once_in_the_prerequisites(text):
    step = _step_with(text, "frontend-extract")
    assert "**Codici di uscita.**" not in text
    assert "nei Prerequisiti" in step and "codici d'uscita" in step


def test_the_italian_does_not_confuse_the_two_halves_and_names_the_subject(text):
    assert "metà dinamica" not in text
    assert "analisi a runtime" in text
    last = _steps(text)[-1]
    assert "Non provare a lanciarli" not in last and "Non lanciare nessuno dei tre comandi" in last
    for line in _step_with(text, "frontend-extract").split("\n"):
        assert len(line) < 650, line[:80]


def test_the_options_the_skill_cites_are_those_of_the_help_of_frontend_extract(text, tmp_path):
    done = subprocess.run(
        [sys.executable, str(LAUNCHER), "frontend-extract", "--help"],
        capture_output=True, text=True, cwd=tmp_path, env=clean_env(), encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    in_help = set(re.findall(r"(?m)^\s+(--[a-z][a-z-]*(?: [A-Z]+)?)\s", done.stdout)) - {"--help"}
    assert in_help == {"--sdlc-local PATH", "--checkouts-dir DIR"}, in_help
    step = _step_with(text, "frontend-extract")
    cited = set(re.findall(r"`(--[a-z][a-z-]*(?: [A-Z]+)?)`", step))
    assert cited == in_help, cited


def test_the_summary_line_and_the_number_of_lines_are_those_of_the_command(text):
    step = _step_with(text, "frontend-extract")
    template = re.search(r"`(frontend: <N> screens[^`]*)`", step)
    assert template, "no model of the summary line"
    result = SimpleNamespace(
        counts={
            "screens": 5, "functions": 27, "navigates": 11, "consumes": 3, "unresolved_calls": 2,
            "partial_parse": {"not-utf8": 1}, "language_inventory_only": {"ts": 4},
        },
        frontier=[("n", "r", "e")] * 7,
    )
    actual = summary_line(result)
    assert re.sub(r"\d+", "<X>", actual) == re.sub(r"<[A-Za-z]>", "<X>", template.group(1))
    assert len(WRITTEN) == 11 and "(undici righe)" in step


# --- revisione finale della Parte 1: i limiti dichiarati --------------------------------------------------------


def test_the_navigations_that_the_command_does_not_read_are_said(text):
    step = _step_with(text, "frontend-extract")
    line = _lines_with(step, "Non legge altre navigazioni")
    assert len(line) == 1
    for needle in (
        "`location.href`", "`window.location`", "`location.assign`", "`location.replace`", "`window.open`",
        '`<meta http-equiv="refresh">`', "`<c:redirect>`", "`<iframe src>`", "`<frame src>`", "`onsubmit`",
        "né un arco né una riga di frontiera", "`navigates` è un numero minimo",
    ):
        assert needle in line[0], needle
    rule = next(line for line in _section(text, "## Regole fondamentali").split("\n") if line.startswith("7."))
    assert "`location.href`" in rule and "`navigates`" in rule


def test_a_link_that_starts_with_an_expression_is_read_without_it(text):
    step = _step_with(text, "frontend-extract")
    line = _lines_with(step, "`${pageContext.request.contextPath}/ordini.jsp`")
    assert len(line) == 1 and "senza l'espressione" in line[0] and "una sola pagina dello stesso repo" in line[0]
    assert "se l'espressione sta solo all'inizio" in _lines_with(step, "`unresolved-call`:")[0]


def test_the_skill_says_why_a_screen_is_empty_and_which_handler_wins(text):
    step = _step_with(text, "frontend-extract")
    line = _lines_with(step, "`read_error`")
    assert len(line) == 1
    for needle in (
        "`not-utf8`", "`page-parse-error`", "`script-parse-error`", "né collegamenti", "guarda `read_error`",
    ):
        assert needle in line[0], needle
    rules = _lines_with(step, "as-is/fe/validation-rules.json", "`onsubmit`")[0]
    assert "la prima funzione che il testo di `onsubmit` chiama" in rules
    assert "vince l'ultima dichiarazione nell'ordine del documento" in rules
    consumes = _lines_with(step, "`CONSUMES`", "`$.getJSON`")[0]
    assert "`sendRedirect`" in consumes and "`jsp:forward`" in consumes
    assert "ISO-8859-1" in _lines_with(step, "`partial-parse`:")[0]


def test_the_figures_of_the_report_say_what_they_count(text):
    frontier = _lines_with(text, "`unresolved_calls`, `partial_parse`")
    assert len(frontier) == 1
    for needle in (
        "`not-utf8`, `page-parse-error` e `script-parse-error`", "per estensione, senza il punto",
        "due chiamate sulla stessa riga contano una volta", "`self_links` ed `external_links` contano le occorrenze",
    ):
        assert needle in frontier[0], needle
    handlers = _lines_with(text, "`unresolved_handlers`:")
    assert len(handlers) == 1 and "È un numero minimo" in handlers[0]


def test_the_skill_says_to_build_the_capabilities_again_after_the_frontend(text):
    line = _lines_with(_steps(text)[2], "`capabilities-build`")  # the step that reports the outcome
    assert len(line) == 1
    for needle in (
        "`frontend-extract`", "`NAVIGATES`", "`CONSUMES`", "non si aggiorna da sola", "Nessun controllo lo segnala",
    ):
        assert needle in line[0], needle


def test_the_commit_confirmation_is_not_a_phase_gate_and_the_contract_says_so(text):
    gate = _section(text, "## Gate")
    assert len([ln for ln in gate.split("\n") if ln.startswith("| ⏸")]) == 1
    assert "non un gate di fase" in gate and "`gate: false`" in gate and "nessuna scelta umana sul contenuto" in gate
    assert json.loads(CONTRACT.read_bytes().decode("utf-8"))["gate"] is False
