"""SKILL.md della fase 4: i limiti e le correzioni dell'ultima ondata della Parte 2 (piano 04b).

La portata di una slice, i segreti nei tag, il limite degli `IMPORTS`, il gruppo accettato a meta', la mappa delle capability
dopo un `apply`, il filtro di `render_rules` detto come un fatto presente, i gruppi che `assessment.md` non mostra, il rilancio
di `frontend-ingest`. Gli aghi di fase stanno in `test_ctx_frontend_skill.py`; i passi 4 e 8 sono ora a punti, e qui si prova che
lo restino.
"""
from __future__ import annotations

import re

import pytest

from ctx_helpers import passi
from test_ctx_frontend_skill import (  # noqa: F401  (flow e' una fixture)
    NAME, SLICE, _gate_step, _llm_step, _section, _step_with, _steps, flow,
)


@pytest.fixture
def text(skill_text) -> str:
    return skill_text(NAME)


def _bullets(step: str) -> list[str]:
    return [line for line in step.split("\n") if line.startswith("- ")]


# -- il passo 4 --------------------------------------------------------------------------------------------------


def test_step_4_is_a_list_and_says_where_the_ids_of_the_slices_are(text):
    step = _step_with(text, "frontend-prepare")
    assert len(_bullets(step)) >= 11
    assert "`as-is/slice-plan.md`" in step and "`<repo>:<modulo>`" in step
    assert max(len(line) for line in step.split("\n")) < 760  # no paragraph of the old kind


def test_step_4_says_what_prepare_prints_for_each_slice_and_when_it_warns(text, flow):
    step = _step_with(text, "frontend-prepare")
    assert "`<slice>: N server rule(s) sent`" in step
    assert re.fullmatch(rf"{re.escape(SLICE)}: \d+ server rule\(s\) sent", flow.prepare[3])  # the line the command prints
    assert "`warning: <slice>: no server rules reached (the pages import no Java class)`" in step
    assert "su stderr" in step and "ha dei form e nessuna regola del server" in step
    assert "`note: <slice>: N secret value(s) in JSP tags redacted ...`" in step


def test_step_4_says_what_a_slice_reaches_and_what_the_model_sees_of_the_rest(text):
    step = _step_with(text, "frontend-prepare")
    for needle in (
        "La portata di una slice", "più le pagine, di qualunque slice, che includono uno dei suoi script", "`<script src>`",
        "`args.json` le elenca in `screens`", "Le regole del server e le voci di validazione seguono le schermate",
        "il modello vede il codice solo dei file della slice", "`outside the bought slices`", "senza condizioni né costanti",
        "serve comprare anche la slice di quello script",
    ):
        assert needle in step, needle


def test_step_4_says_a_constant_and_an_onsubmit_outside_the_slice_are_not_shown(text):
    step = _step_with(text, "frontend-prepare")
    line = next(ln for ln in step.split("\n") if "il valore di una costante dichiarata in un file fuori dalla slice" in ln)
    for needle in (
        "anche se la usa una funzione della slice", "resta il nome, con la stessa nota al posto del valore",
        "il testo `onsubmit` di una pagina che non è della slice",
    ):
        assert needle in line, needle
    assert line.startswith("  - ")  # a point of the reach bullet, not a paragraph of its own


def test_step_4_counts_every_form_of_the_reached_screens_for_the_warning(text):
    step = _step_with(text, "frontend-prepare")
    assert "contano tutti i form delle schermate raggiunte, con o senza `onsubmit`" in step


def test_step_4_says_the_secrets_of_three_tags_are_redacted_by_the_command_and_the_filter_has_other_limits(text):
    step = _step_with(text, "frontend-prepare")
    for needle in (
        "I segreti nei tag", '`<c:set var="dbPassword" value="...">`', '`<jsp:setProperty property="password" value="...">`',
        '`<meta name="api-key" content="...">`', "Finché la corsia A non li copre", "ne redige il valore da solo, prima del filtro",
        "una citazione su una di quelle righe può cadere all'ingest", "`?api_key=...`",
        '`<c:set target="..." property="password" value="...">`',
    ):
        assert needle in step, needle


def test_step_4_declares_the_limits_of_the_defence_on_the_tags(text):
    step = _step_with(text, "frontend-prepare")
    line = next(ln for ln in step.split("\n") if "Anche questa difesa ha limiti" in ln)
    for needle in (
        "un altro prefisso della taglib (`<core:set>`)", "gli attributi senza apici (`<meta name=token content=...>`)",
        '`<meta property="api-key" content="...">`', "la forma Open Graph",
    ):
        assert needle in line, needle
    assert line.startswith("  - ")


def test_step_4_says_the_rules_of_the_server_come_only_from_the_imports(text):
    step = _step_with(text, "frontend-prepare")
    for needle in (
        "Le regole del server arrivano solo dagli `IMPORTS`", "importa una classe Java", "gli archi `IMPORTS` della fase 1",
        "un URL (un controller, una servlet)", "`conflicts_with` resta vuoto e nessun gruppo nasce", "È il caso della riga `warning:`",
    ):
        assert needle in step, needle


def test_prepare_exits_with_1_for_a_malformed_layer_the_ledger_or_the_facts(text):
    step = _step_with(text, "frontend-prepare")
    line = next(ln for ln in step.split("\n") if ln.startswith("Exit 1:"))
    for needle in ("il gate", "un'impostazione", "uno strato del grafo, il ledger o i fatti malformati", "guardia di egress"):
        assert needle in line, needle
    assert "Exit 2:" in line


def test_the_cost_gate_shows_the_notes_and_the_warnings_of_prepare(text):
    steps = passi(text)
    gate = steps[steps.index("**5. ⏸ Stima di costo.**"):steps.index("**6. Passo LLM**")]
    assert "le righe `note:` e `warning:` di `frontend-prepare`" in gate


def test_rule_4_does_not_promise_that_no_secret_reaches_the_model(text):
    rules = _section(text, "## Regole fondamentali")
    line = next(ln for ln in rules.split("\n") if ln.startswith("4. "))
    assert "Il filtro ha limiti noti (passo 4)" in line and "non promettere all'umano che nessun segreto arriva al modello" in line


# -- il passo 6 ---------------------------------------------------------------------------------------------------


def test_step_6_names_the_reached_screens_and_makes_the_group_compulsory_with_a_conflict(text):
    llm = _llm_step(text)
    for needle in (
        "gli id delle schermate raggiunte dalla slice (le sue pagine e quelle che includono i suoi script) senza `SC:`",
        "Se `conflicts_with` non è vuoto, `conflict_group` è OBBLIGATORIO", "la regola nasce senza gruppo e la contraddizione si perde",
        "Se `conflicts_with` è vuoto, `conflict_group` si omette", "i segnaposti `‹…›` non contano",
    ):
        assert needle in llm, needle
    assert "`conflict_group` c'è solo se" not in llm


# -- il passo 8 ---------------------------------------------------------------------------------------------------


def test_step_8_is_a_list_and_says_that_a_rule_already_in_the_ledger_is_turned_away(text):
    step = _step_with(text, "frontend-ingest")
    assert len(_bullets(step)) == 5
    for needle in (
        "`rejected: <cosa> -- already in the ledger as <id>`", "lo stesso testo e le stesse schermate di una regola viva della fase 4",
        "uno stato lo stesso nome sulla stessa schermata", "se tutto è già nel ledger il comando esce con 1",
        "Non serve a riparare un gruppo accettato a metà (passo 9)",
        "una regola uguale a una precedente dello stesso risultato (`already proposed in this result as <id>`: delle due nasce la prima)",
    ):
        assert needle in step, needle
    assert "si riconoscono come già presenti solo gli stati" not in step


# -- il passo 9 ---------------------------------------------------------------------------------------------------


def test_a_group_accepted_by_half_is_the_error_and_a_lone_create_in_an_existing_group_is_valid(text):
    gate = _gate_step(text)
    for needle in (
        "un gruppo accettato a metà (le regole del server senza la regola del client, o la regola del client senza le regole del server)",
        "`apply` non lo impedisce, e nessun comando lo ripara: lo impedisce solo questo gate",
        "Fa eccezione il gruppo che il ledger ha già", "entra in un gruppo esistente", "di solito nasce la sola `create`, senza `revise`",
        "`client rule of <slice>`", "`claim.conflict_group`", "Quella `create` da sola è valida e si accetta",
        "respingi tutto il gruppo",
        "Se `conflicts_with` nomina anche un'altra regola del server che non è già nel gruppo, nasce anche la sua `revise`",
        "allora vale la regola di sopra, tutti o nessuno",
    ):
        assert needle in gate, needle
    assert "o con la sola regola del client, dice una contraddizione" not in gate


def test_the_groups_born_in_this_phase_are_not_in_the_assessment(text):
    gate = _gate_step(text)
    assert "non compaiono in `as-is/discovery/assessment.md`" in gate and "solo i gruppi dei claim dichiarati" in gate
    assert "`conflict_group` di `as-is/claims.jsonl`" in gate


def test_the_filter_of_render_rules_is_said_as_a_fact_that_holds(text):
    gate = _gate_step(text)
    for needle in (
        "al prossimo `apply` della fase 3", "allora porta i `conflict_group` delle regole del server e salta le regole del client, che hanno",
        "`behavior.phase = \"frontend\"`", "è il filtro di `render_rules`", "`as-is/be/rules.jsonl` ha solo le regole del server",
        "Fino a quel momento il file è quello di prima",
    ):
        assert needle in gate, needle
    for gone in ("Task 9", "consenso di Davide", "Finché il filtro non c'è", "con il filtro di `render_rules` del"):
        assert gone not in text, gone  # the filter is in the code (commit core:), not a promise


def test_the_capabilities_are_built_again_after_an_apply_that_takes_rules_of_the_client(text):
    gate = _gate_step(text)
    line = next(ln for ln in gate.split("\n") if "`capabilities-build`" in ln)
    for needle in (
        "Se la fase 6 (`sdlc-asis-capabilities`) è già costruita", "anche dopo un `apply` che ha accettato regole del client",
        "nodi `RULE:`", "non si aggiorna da sola", "Nessun controllo lo segnala",
    ):
        assert needle in line, needle
    # the step that reports the outcome of the extraction keeps its own, single line
    assert len([ln for ln in _steps(text)[2].split("\n") if "`capabilities-build`" in ln]) == 1


def test_the_manifest_takes_the_prompt_when_the_ledger_has_a_claim_of_the_phase(text):
    gate = _gate_step(text)
    assert "almeno un claim della fase (una regola del client o uno stato)" in gate
    assert "se ha uno stato anche l'hash dei claim di stato" in gate
