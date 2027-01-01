"""SKILL.md e contratto della fase 4 (`sdlc-asis-frontend`): la meta' deterministica (Task 7 del piano 04b) e la
meta' con il modello (Task 14).

I controlli strutturali comuni a tutte le skill as-is stanno in `test_ctx_asis_skills.py`; qui solo quelli della fase:
il comando `frontend-extract` con le sue opzioni, l'analisi solo statica, i file di `as-is/fe/` e il report, la
frontiera e i codici di uscita dei Prerequisiti; poi `frontend-prepare`, il workflow `sdlc-asis-frontend-rules.js`
citato con il suo `scriptPath`, le chiavi di `args.json` e del risultato, `frontend-ingest`, il gate sui gruppi in
contraddizione (tutti i membri o nessuno) e `apply`; e il contratto di fase, che cambia nello stesso commit.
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
from phase4_helpers import WRITTEN, extracted_copy, run_cli
from sdlc_asis import bridge_frontend
from sdlc_asis.fe_graph import FRONTEND_ONLY_EXTENSIONS
from sdlc_asis.fe_outputs import summary_line
from sdlc_asis.phases import validate_contract
from test_ctx_asis_skills import PHASE, SLASH
from test_ctx_frontend_ingest import SLICE, _declared_on_ordini, _result

NAME = "sdlc-asis-frontend"
LAUNCHER = SCRIPTS / "sdlc-asis.py"
CONTRACT = PLUGIN_ROOT / "templates" / "asis" / "phases" / "frontend.json"
PHASE_COMMANDS = ["validate", "frontend-extract", "frontend-prepare", "frontend-ingest", "apply"]
WORKFLOW = "sdlc-asis-frontend-rules.js"
WORKFLOW_PATH = "${CLAUDE_PLUGIN_ROOT}/workflows/" + WORKFLOW
WORK = "as-is/.work/frontend"


@pytest.fixture
def text(skill_text) -> str:
    return skill_text(NAME)


@pytest.fixture(scope="module")
def flow(post_phase3_project, tmp_path_factory):
    """Il demo dopo `frontend-extract`, con un claim dichiarato sulla pagina degli ordini: `frontend-prepare` sulla slice
    del frontend e `frontend-ingest` di un risultato sintetico. Sola lettura: le righe stampate e `args.json` veri,
    contro cui si controlla la skill."""
    root = extracted_copy(post_phase3_project, tmp_path_factory.mktemp("skill4"))
    _declared_on_ordini(root)
    prepare = run_cli("frontend-prepare", root, "--slices", SLICE)
    assert prepare.returncode == 0, prepare.stderr
    result = root / "result.json"
    result.write_text(json.dumps(_result()), "utf-8")
    ingest = run_cli("frontend-ingest", root, "--result", result)
    assert ingest.returncode == 0, ingest.stderr
    return SimpleNamespace(
        args=json.loads((root / WORK / "args.json").read_bytes().decode("utf-8")),
        prepare=prepare.stdout.decode("utf-8").splitlines(), ingest=ingest.stdout.decode("utf-8").splitlines(),
    )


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


def _contract() -> dict:
    return json.loads(CONTRACT.read_bytes().decode("utf-8"))


def test_contract_lists_the_five_commands_and_has_a_gate():
    contract = _contract()
    assert contract["commands"] == PHASE_COMMANDS
    assert contract["gate"] is True and contract["graph_layer"] == "frontend"


def test_contract_entry_and_exit_hold_the_files_of_the_model_half():
    contract = _contract()
    assert {"as-is/slice-selection.json", "as-is/claims.jsonl"} <= set(contract["entry"])
    assert {
        "as-is/claims.jsonl", "as-is/evidence.ndjson", "as-is/decisions.md", "as-is/egress-log.jsonl",
        "as-is/cost-log.jsonl",
    } <= set(contract["exit"])
    for key in ("entry", "exit"):
        assert len(set(contract[key])) == len(contract[key]), key
    validate_contract(contract, "frontend.json")  # the work folder is never an exit


def test_the_skill_passes_every_structural_check(text, tmp_path):
    check_frontmatter(text, NAME, SLASH[NAME], PHASE[NAME])
    check_max_lines(text)
    check_sections_and_rules(text)
    check_commit_snippet(text)
    check_apply_reject_all(text)
    check_cited_commands(text, PHASE_COMMANDS, cli_choices(LAUNCHER, tmp_path))


def test_the_skill_is_no_longer_a_skeleton(text):
    assert "> scheletro:" not in text
    assert "(scheletro)" not in text
    assert "non è ancora operativa" not in text
    assert "Chiudi dicendo all'umano che la fase è ancora uno scheletro" not in text
    assert "nessuna: scheletro senza passo LLM" not in text


def test_skill_cites_the_phase_commands_in_order(text):
    assert cited_commands(text) == [*PHASE_COMMANDS, "validate"]


def test_every_command_of_the_phase_has_a_bash_block_with_the_project_root(text):
    blocks = "\n".join(bash_blocks(text))
    for command in PHASE_COMMANDS:
        assert f'sdlc-asis.py" {command} "$CTX_ROOT"' in blocks, command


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


def test_orchestration_section_names_the_modes_and_the_existing_workflow(text):
    section = _section(text, "## Modalità di orchestrazione (classic | deep)")
    assert f"scriptPath: {WORKFLOW_PATH}" in section
    assert (PLUGIN_ROOT / "workflows" / WORKFLOW).is_file()
    for needle in (
        "`deep`", "`classic`", "un agente per slice", "un payload alla volta", "COPERTURA RIDOTTA", "escalation silenziosa",
    ):
        assert needle in section, needle
    assert "nessuna, per ora" not in text and "Non si risolve" not in text


# --- gate, commit e passo finale ------------------------------------------------------------------------------


def test_the_gates_are_the_cost_the_proposals_and_the_commit(text):
    gate = _section(text, "## Gate")
    rows = [ln for ln in gate.split("\n") if ln.startswith("| ⏸")]
    assert [row.split("|")[1].strip() for row in rows] == ["⏸ Costo", "⏸ Proposte", "⏸ Commit"]
    assert "`frontend-prepare`" in rows[0] and "`frontend-ingest`" in rows[1] and "`apply --accept`" in rows[1]
    assert "`gate: true`" in gate and "non un gate di fase" not in gate and "`gate: false`" not in gate
    commit = next(step for step in _steps(text) if "Commit.**" in step.split("\n")[0])
    assert "AskUserQuestion" in commit or "conferma" in commit
    assert "docs(as-is): fase 4" in commit
    assert _steps(text)[-1] == commit


def test_nothing_of_the_phase_is_said_to_be_missing_any_more(text):
    for old in (
        "non è ancora disponibile", "non c'è ancora", "Per ora c'è solo la metà deterministica",
        "Non lanciare nessuno dei tre comandi", "La metà con il modello non c'è ancora", "resta vuota",
        "Oggi la fase ha una sola metà", "Oggi la fase non ha un passo LLM",
    ):
        assert old not in text, old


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


def test_the_gate_section_says_why_the_contract_has_a_gate(text):
    gate = _section(text, "## Gate")
    assert "`gate: true`" in gate and "due scelte umane sul contenuto" in gate and "conferma di processo" in gate
    assert _contract()["gate"] is True


# --- Task 14: la meta' con il modello -------------------------------------------------------------------------


def _bare(steps: str) -> list[str]:
    """Le righe dei passi che nominano `as-is/.work/frontend/` senza `$CTX_ROOT/` davanti (la riga `wrote ...` che il
    comando stampa e' un'altra cosa)."""
    return [ln for ln in steps.split("\n") if re.search(r"(?<!\$CTX_ROOT/)(?<!wrote )as-is/\.work/frontend/", ln)]


def _llm_step(text: str) -> str:
    return next(step for step in _steps(text) if "Passo LLM" in step.split("\n")[0])


def test_the_steps_are_the_twelve_of_the_two_halves_in_order(text):
    firsts = [step.split("\n")[0] for step in _steps(text)]
    assert len(firsts) == 12
    expected = (
        "`validate`", "`frontend-extract`", "Riferisci l'esito", "`frontend-prepare`", "⏸ Stima di costo", "Passo LLM",
        "Salva il risultato", "`frontend-ingest`", "⏸ Gate proposte", "`validate`", "Costo stimato contro costo effettivo",
        "Commit.",
    )
    for number, (first, needle) in enumerate(zip(firsts, expected), start=1):
        assert first.startswith(f"**{number}. ") and needle in first, (number, first)


def test_the_description_and_the_intro_say_that_the_model_half_is_there(text):
    description = next(line for line in text.split("\n") if line.startswith("description:"))
    for needle in ("regole di validazione del client", "gruppi", "stati delle schermate", "claim dichiarati", "payload"):
        assert needle in description, needle
    intro = next(ln for ln in text.split("\n")[5:] if ln.strip() and not ln.startswith("#"))
    assert intro.startswith("Due metà.") and "`frontend-extract`" in intro and "`apply`" in intro


# --- frontend-prepare e la stima --------------------------------------------------------------------------------


def test_prepare_step_names_the_command_the_slices_the_args_and_the_skipped_lines(text, flow):
    step = _step_with(text, "frontend-prepare")
    for needle in (
        'sdlc-asis.py" frontend-prepare "$CTX_ROOT"', "`--slices`", "`<repo>:<modulo>`", "`select`",
        "as-is/slice-selection.json", "$CTX_ROOT/as-is/.work/frontend/args.json", "guardia di egress",
        "skipped <slice>: <motivo>", bridge_frontend.REASON_NO_FILES, "`frontend-extract`", "as-is/egress-log.jsonl",
        "Exit 1", "Exit 2", "con almeno una pagina o uno script",
    ):
        assert needle in step, needle
    assert flow.prepare[0] == f"wrote {WORK}/args.json" and f"`{flow.prepare[0]}`" in step
    assert "`estimate:`" in step and "`with agent context:`" in step
    assert flow.prepare[1].startswith("estimate: ") and flow.prepare[2].startswith("with agent context: ")


def test_prepare_says_what_the_payload_holds(text):
    step = _step_with(text, "frontend-prepare")
    for needle in (
        "`sources`", "as-is/fe/validation-rules.json", "regole del server", "`declared`", "che non si cita",
        "le costanti come mappa nome → valore", "id, `statement`, `given`, `when`, `then`",
    ):
        assert needle in step, needle


def test_an_empty_args_skips_the_model_half_and_the_cost_step_says_it_does_not_apply(text):
    step = _step_with(text, "frontend-prepare")
    match = re.search(r"Se `slices` di `args.json` è vuoto.*?salta al passo (\d+)", step)
    assert match, "no line says what to do when args.json has no slice"
    target = int(match.group(1))
    assert target == 10 and "`validate`" in _steps(text)[target - 1].split("\n")[0]
    assert "il passo 11 non si applica" in step
    cost = _steps(text)[10]
    assert "Costo stimato contro costo effettivo" in cost.split("\n")[0] and "non si applica" in cost


def test_the_cost_gate_shows_both_estimates_and_asks_before_the_llm_step(text, flow):
    steps = passi(text)
    gate = steps[steps.index("**5. ⏸ Stima di costo.**"):steps.index("**6. Passo LLM**")]
    for needle in (
        "with agent context", "entrambe", "i dollari coprono solo il payload", "un agente per slice", "`estimates`",
        "due letture del payload", "AskUserQuestion", "$CTX_ROOT/as-is/.work/frontend/args.json",
    ):
        assert needle in gate, needle
    assert flow.args["estimates"][SLICE]["agents"] == 1 == bridge_frontend.AGENTS_PER_SLICE


def test_the_gates_ask_before_the_llm_step_and_before_apply(text):
    steps = passi(text).split("\n")
    ask = [i for i, line in enumerate(steps) if "AskUserQuestion" in line]

    def at(pattern: str) -> int:
        return next(i for i, line in enumerate(steps) if re.search(pattern, line))

    prepare, ingest, apply_, workflow = (
        at(r"sdlc-asis\.py\"?\s+frontend-prepare\b"), at(r"sdlc-asis\.py\"?\s+frontend-ingest\b"),
        at(r"sdlc-asis\.py\"?\s+apply\b"), at("scriptPath"),
    )
    assert any(prepare < i < workflow for i in ask), "cost gate between prepare and the LLM step"
    assert any(ingest < i < apply_ for i in ask), "proposals gate between ingest and apply"


# --- il passo LLM, le chiavi di args.json e del risultato -----------------------------------------------------


def test_deep_mode_gives_the_workflow_the_content_of_args_json(text):
    deep = next(line for line in _llm_step(text).split("\n") if line.startswith("- **`deep`**"))
    for needle in (
        f"scriptPath: {WORKFLOW_PATH}", "il **contenuto** di", '"$CTX_ROOT/as-is/.work/frontend/args.json"',
        "`skipped` e `estimates`", '`"model"`', "non scrive nulla",
    ):
        assert needle in deep, needle


def test_the_skill_names_every_key_of_the_real_args_json(text, flow):
    llm = _llm_step(text)
    args = flow.args
    keys = {*args, *args["slices"][0], *args["declared"][0]}
    assert {"prompt_version", "language", "model", "slices", "declared", "skipped", "estimates"} <= set(args)
    assert {"slice", "payload_path", "payload_sha256", "sources", "screens", "server_rules"} <= set(args["slices"][0])
    assert {"id", "statement", "slices"} == set(args["declared"][0])
    for key in sorted(keys - {"estimates", "skipped", "model"}):
        assert f"`{key}`" in llm, key
    assert "`skipped` e `estimates`" in llm and '`"model"`' in llm  # the three the workflow ignores or takes as an option


def test_classic_mode_spells_out_the_result_shape_of_the_workflow(text):
    llm = _llm_step(text)
    classic = llm[llm.index("- **`classic`**"):]
    for needle in (
        "args.json", "`declared`", "`language`", "`prompt_version`", "buildRulesPrompt", "sola lettura",
        f"${{CLAUDE_PLUGIN_ROOT}}/workflows/{WORKFLOW}", "un payload alla volta", "result.json", '"partial": true',
        '"rules"', '"states"', '"verdicts"', '"meta_run"', '"output_tokens": 0', "n/d", "mai i sorgenti",
    ):
        assert needle in classic, needle
    # the keys of each entry are those that `frontend-ingest` reads (the synthetic result of the tests of ingest) ...
    result = _result()
    for group in ("rules", "states", "verdicts"):
        shown = re.search(rf'"{group}": \[\{{([^}}]*)\}}\]', classic)
        assert shown, group
        assert {key.strip() for key in shown.group(1).split(",")} == set(result[group][0]), group
    # ... and those of `meta_run` are the ones the workflow returns
    source = (PLUGIN_ROOT / "workflows" / WORKFLOW).read_text("utf-8")
    block = source.rsplit("meta_run: {", 1)[1].split("}", 1)[0]
    meta = set(re.findall(r'"(\w+)":', re.search(r'"meta_run": \{([^}]*)\}', classic).group(1)))
    assert meta == {"slices", "failed", "rules", "states", "verdicts", "output_tokens"}
    assert all(re.search(rf"\b{key}\b", block) for key in meta)


def test_the_llm_step_says_what_a_rule_a_state_and_a_verdict_are(text):
    llm = _llm_step(text)
    for needle in (
        "forma EARS", "`conflicts_with`", "`conflict_group`", "`[a-z0-9][a-z0-9-]*`", "40 caratteri", "senza `cg#`",
        "almeno due parole", "80 caratteri", "300 caratteri", "L'assenza di evidenza non è una smentita",
        "`confirmed`", "`refuted`", "60 righe", "8 caratteri", "non si cita", "citazioni solo sul client",
        "`as-is/fe/validation-rules.json#<slice>`", "`as-is/claims.jsonl#server-rules`",
    ):
        assert needle in llm, needle


def test_the_result_is_saved_by_the_skill_and_only_there(text):
    step = next(s for s in _steps(text) if "Salva il risultato" in s.split("\n")[0])
    assert '"$CTX_ROOT/as-is/.work/frontend/result.json"' in step
    assert "Il workflow non fa I/O" in step and "lo scrivi tu, e solo lì" in step


# --- frontend-ingest -----------------------------------------------------------------------------------------


def test_ingest_step_prints_the_lines_of_the_command_and_names_its_exit_codes(text, flow):
    step = _step_with(text, "frontend-ingest")
    for needle in (
        '--result "$CTX_ROOT/as-is/.work/frontend/result.json"', "$CTX_ROOT/as-is/.work/frontend/proposals.json",
        "as-is/cost-log.jsonl", "Exit 1", "Exit 2", "nessuna proposta", "non scrive il ledger",
        "`created N, revised M, rejected K`", "`rejected: <cosa> -- <perché>`", "già applicato",
    ):
        assert needle in step, needle
    assert f"`wrote {WORK}/proposals.json`" in step and flow.ingest[0] == f"wrote {WORK}/proposals.json"
    assert re.sub(r"\d+", "N", flow.ingest[1]) == "created N, revised N, rejected N"
    assert all(line.startswith("rejected: ") and " -- " in line for line in flow.ingest[2:])


def test_ingest_says_which_proposals_are_born(text):
    step = _step_with(text, "frontend-ingest")
    for needle in ("`create`", "`revise`", "regola del client", "stato", "regola del server", "claim dichiarato"):
        assert needle in step, needle


# --- il gate sui gruppi e apply --------------------------------------------------------------------------------


def _gate_step(text: str) -> str:
    return next(s for s in _steps(text) if "Gate proposte" in s.split("\n")[0])


def test_the_proposals_gate_shows_everything_and_asks_with_askuserquestion(text):
    gate = _gate_step(text)
    first = gate.split("\n")[0]
    assert "AskUserQuestion" in gate
    for needle in ("regole del client", "gruppi in contraddizione", "stati", "verdetti", "scarti con il motivo", "`refuted`"):
        assert needle in first or needle in gate, needle
    assert "vince sempre" in gate and "già confermato o già smentito" in gate


def test_a_conflict_group_is_accepted_whole_or_not_at_all(text):
    gate = _gate_step(text)
    for needle in (
        "tutti i membri o nessuno", "`conflict_group`", "`cg#", "regola del client", "regole del server", "`create`", "`revise`",
        "conflict group cg#", "il modello propone", "l'umano conferma", "respingi tutto il gruppo",
    ):
        assert needle in gate, needle
    rule = next(line for line in _section(text, "## Regole fondamentali").split("\n") if line.startswith("11."))
    assert "tutti i membri o nessuno" in rule and "l'umano" in rule


def test_apply_step_names_the_command_the_reject_all_and_the_permanent_rejections(text):
    gate = _gate_step(text)
    for needle in (
        'sdlc-asis.py" apply "$CTX_ROOT"', '--proposals "$CTX_ROOT/as-is/.work/frontend/proposals.json"', '--by "<nome>"',
        '--accept "<id1>,<id2>"', "`--accept all` solo se li accetta tutti", "`--accept none`",
        "ogni rifiuto lascia la sua riga", "`as-is/decisions.md`", "lasciate fuori da `--accept`", "in modo permanente",
    ):
        assert needle in gate, needle
    check_apply_reject_all(text)


def test_apply_renders_the_screens_and_leaves_the_rules_of_the_server_for_phase_3(text):
    gate = _gate_step(text)
    for needle in (
        "`wrote as-is/fe/screens.json`", "`states`", "`as-is/fe/screens.json`", "`frontend-extract`", "`frontend-rules`",
        "`as-is/be/rules.jsonl`", "prossimo render della fase 3", "`behavior.phase = \"frontend\"`", "`validate` dice ok lo stesso",
    ):
        assert needle in gate, needle


def test_apply_exit_1_after_the_applied_lines_does_not_ask_to_start_again(text):
    gate = _gate_step(text)
    assert "ledger cambiato dopo `frontend-ingest`: rifai dal passo 8" in gate
    assert "`applied N proposal(s)`" in gate and "`rejected M proposal(s)`" in gate
    assert "non rifare dal passo 8" in gate and "rilancia `frontend-extract`" in gate


def test_work_paths_are_anchored_to_the_project_root(text):
    assert _bare(passi(text)) == []
    blocks = "\n".join(bash_blocks(text))
    assert f'--result "$CTX_ROOT/{WORK}/result.json"' in blocks
    assert f'--proposals "$CTX_ROOT/{WORK}/proposals.json"' in blocks


def test_the_cost_step_compares_estimate_and_actual_and_writes_not_available_for_classic(text):
    step = next(s for s in _steps(text) if "Costo stimato contro costo effettivo" in s.split("\n")[0])
    for needle in ("as-is/cost-log.jsonl", "`estimated_tokens_in/out`", "`output_tokens`", "n/d", "`classic`"):
        assert needle in step, needle


def test_the_prerequisites_say_what_the_model_half_needs(text):
    prerequisites = _section(text, "## Prerequisiti")
    for needle in (
        "as-is/slice-selection.json", "`--slices`", "as-is/claims.jsonl", "regole del server", "`frontend-extract`",
        "Workflow tool", "COPERTURA RIDOTTA",
    ):
        assert needle in prerequisites, needle


def test_the_rules_cover_the_citations_the_ledger_and_the_modes(text):
    rules = _section(text, "## Regole fondamentali")
    lines = [line for line in rules.split("\n") if re.match(r"\d+\. ", line)]
    assert [line.split(".")[0] for line in lines] == [str(n) for n in range(1, 13)]
    assert "payload" in lines[0] and "`payload_path`" in lines[0]
    assert "`frontend-prepare`" in lines[2] and "`frontend-ingest`" in lines[2] and "`apply`" in lines[2]
    assert "`frontend-prepare`" in lines[3] and "guardia di egress" in lines[3]
    assert "citazioni" in lines[9] and "`frontend-ingest`" in lines[9]
    assert "un payload alla volta" in lines[11] and "COPERTURA RIDOTTA" in lines[11]


# --- dalla revisione del workflow: slice fallite e regole senza schermata ------------------------------------------


def test_the_result_step_reads_the_failed_slices_and_stops_when_all_of_them_failed(text):
    step = next(s for s in _steps(text) if "Salva il risultato" in s.split("\n")[0])
    for needle in (
        "`meta_run.failed`", "riportale all'umano", "tutte le slice", "fermati", "`created 0, revised 0, rejected 0`",
        "nessuna riga di rifiuto", "`frontend-ingest` non lo vede",
    ):
        assert needle in step, needle
    # the first thing the step does with the value is to save it; the check comes after, before the ingest
    assert step.index("result.json") < step.index("`meta_run.failed`")


def test_a_rule_with_no_screen_of_the_slice_is_said_to_be_rejected(text):
    from sdlc_asis import bridge_frontend_ingest

    step = _step_with(text, "frontend-ingest")
    assert f"`{bridge_frontend_ingest.REASON_NO_SCREEN}`" in step
    for needle in ("nessuna pagina include", "Fra le righe `rejected:`", "almeno una schermata"):
        assert needle in step, needle
    llm = _llm_step(text)
    assert "una regola di uno script che nessuna pagina include, né della slice né di un'altra" in llm
    assert "In una slice che ha schermate" in llm  # a slice of orphan scripts has no screen: the rule is born without one
    assert "nasce senza `scope.screens`" in llm
