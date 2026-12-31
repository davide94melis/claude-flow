# CONTEXT 04b — `sdlc-asis-frontend` (fase 4, frontend) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire la fase 4 del motore as-is. Su tutto il frontend del perimetro, con la sola analisi statica, la fase trova le schermate, le funzioni del client, la navigazione fra le schermate, i campi dei form e i controlli di validazione del client, e scrive lo strato `frontend` del grafo con la sua frontiera e i file di `as-is/fe/`. Sulle sole slice comprate, una metà con il modello ricava le regole di validazione del client (given/when/then con citazioni), propone un gruppo di claim in contraddizione (`conflict_group`) quando una regola del client contraddice una regola del server, giudica i claim dichiarati sulle schermate e dà un nome agli stati delle schermate.

**Architecture:** il piano ha due parti sullo stesso branch.
- **Parte 1, deterministica (Task 1-8)**: moduli puri nuovi `fe_markup.py` (pagine JSP e HTML), `fe_script.py` (JavaScript), `fe_graph.py` (nodi, archi, frontiera), `fe_outputs.py` (file di `as-is/fe/` e report), orchestrati da `frontend-extract` in `cli_frontend.py`. Nessun file della corsia A cambia.
- **Parte 2, metà con il modello (Task 9-14)**: `frontend-prepare` e `frontend-ingest` in `bridge_frontend.py`, sopra le primitive pubbliche di `bridge_common` (non `ingest_document`, che è a forma di regola della fase 3: contratti §5, R91), più il workflow `sdlc-asis-frontend-rules.js`. Parte solo quando i due cancelli di DP04b-1 sono aperti.

**Tech Stack:** Python 3.11 (CI) / 3.12, stdlib + `jsonschema` + `pyyaml`, `pytest`; Node ≥ 18 per il workflow (`scripts/workflow-harness.mjs`).

**Spec e vincoli:** spec `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (§4.1 invarianti 3, 5, 7; §4.2 riga della fase 4, con la sua eccezione all'invariante 7 per il crawl); contratti `docs/superpowers/specs/2026-12-22-context-contratti.md` (§1 `SC:` e `M:@`, §2 `NAVIGATES` e `CONSUMES` e la chiave `EP:`, §4 frontiera e campo `edges`, §5 comandi e cartella `as-is/.work/frontend/`, §6 proprietà dei file, §7 verdetti: i claim con `scope.screens` o `scope.endpoints` spettano al 04b, §9 golden); estratto `docs/superpowers/context-decisioni-vincolanti.md`; guida `docs/superpowers/context-guida-ingresso.md`. Registro: `.superpowers/sdd/2026-12-30-context-04b-frontend/progress.md` (locale), con i file di lettura `understand-*.md`.

**Scelte dell'utente (2026-12-30):** solo analisi statica (niente crawl, niente `aria/*.yaml` né `tokens.json`); metà con il modello per regole, conflitti, giudizi e nomi degli stati; nessun arco nuovo fra JSP e Java (bastano gli `IMPORTS` della fase 1); estrattore per JSP, HTML e JavaScript semplice, ogni altro linguaggio di frontend in frontiera come `language-inventory-only:<lingua>`.

## Global Constraints

- Uscite deterministiche byte per byte: UTF-8 senza BOM, fine riga LF, a capo finale, righe ordinate, nessuna data né percorso di macchina (eccezioni: `egress-log.jsonl`, `cost-log.jsonl`, `decisions.md`, `as-is/.work/`).
- Il codice dei repo si legge solo da `RepoSnapshot` (helper di `scan`: `_gate`, `_settings`, `_targets`, `_open`), sull'**intero perimetro** (invariante 7); le slice limitano solo la metà con il modello.
- Nessun `python -I`; i test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cartella temporanea con `PYTHONPATH`, `PYTHONIOENCODING`, `PYTHONUTF8` tolti (`ctx_helpers.clean_env`).
- Nessun file oltre 800 righe fra quelli toccati; `SKILL.md` sotto 400 righe, sette sezioni, quattro frasi di regola (check di `ctx_helpers`).
- I comandi esistenti non cambiano; i golden `phase1/`, `phase3/`, `phase3-llm/`, `phase6/` restano identici (il golden `phase6/` non rigioca `frontend-extract`).
- **Solo file della corsia B**, salvo il commit `core:` del Task 9 (DP04b-1). Di A si **importano** anche gli helper privati, come fa il 04d (R04d-T3): `scan._gate`, `_settings`, `_targets`, `_open`, `_claims_last_rev`; `graph._csv_bytes`; `bridge_common._valid_facts`, `_text`, `_confidence`, `_list_of` (Parte 2).
- Demo congelato: niente sotto `examples/.../code/` e `specs/`.
- Ogni payload passa da `egress.build_payload` (invariante 3); il ledger si scrive solo con `apply`.
- Testo del pacchetto in inglese; `SKILL.md` e prompt del workflow in italiano. Il testo del workflow non contiene le sottostringhe `require(`, `import `, `fs.`, `Date.now`, `Math.random`, `process.` (test «nessun I/O»), nemmeno nei prompt.
- File nuovi in UTF-8 e LF; nei file esistenti le righe modificate conservano i terminatori (CRLF nel working tree, `core.autocrlf=true`).
- Commit con `git add` di percorsi espliciti, messaggio `<tipo>(<ambito>): <descrizione>` chiuso da `Co-Authored-By: Claude <noreply@anthropic.com>`; suite completa verde prima di ogni commit.

### Decisioni di piano

| # | Decisione | Perché |
|---|---|---|
| DP04b-1 | **Due parti, due cancelli.** La Parte 1 (Task 1-8) parte subito e può atterrare da sola. La Parte 2 (Task 9-14) parte solo quando (a) i Task 3-4 del piano 04a (limiti del filtro egress, R93) sono atterrati su `feat/context-phase`, e (b) Davide ha dato il consenso scritto al commit `core:` del Task 9 su `bridge.render_rules`. Se alla fine della Parte 1 un cancello è ancora chiuso, l'orchestratore si ferma e chiede all'utente se atterrare la Parte 1 | l'indice (riga 04b) e R93 legano la metà con il modello ai limiti egress del 04a, che oggi non ci sono (`egress_embedded.py` assente); la parte deterministica non manda nulla al modello |
| DP04b-2 | **Che cosa si legge.** I file dell'inventario con lingua `jsp`, `html` o `javascript`, letti con `RepoSnapshot.read_text`. I file di frontend che il motore non sa leggere vanno in frontiera come `language-inventory-only:<lingua>` (nodo `F:@<repo>/<path>`, evidenza `@<repo>/<path>#L1`): lingua `typescript` dell'inventario, e per estensione (tabella propria `FRONTEND_ONLY_EXTENSIONS`, perché l'inventario dà lingua `None`) `.jsx` `.tsx` `.vue` `.mjs` `.cjs` `.jspf` `.tag` `.htm` `.xhtml`, con `<lingua>` = l'estensione senza punto. Un file che non si legge come testo, o che il lettore non riesce a scorrere, va in frontiera come `partial-parse` | scelta dell'utente: JSP, HTML e JS; l'invariante 7 vuole che ciò che non si legge si dica |
| DP04b-3 | **Nodi.** Ogni pagina JSP o HTML è un nodo `SC:@<repo>/<path>` di `kind` `screen`, con `name` = nome del file, `repo`, `path`, `line` 1 e `loc` = righe del file. Ogni funzione JavaScript di primo livello (dichiarazione `function f(...)`, oppure `var`/`let`/`const f = function(...)`) in un file `.js` o in un blocco `<script>` senza `src` di una pagina è un nodo `M:@<repo>/<path>#<nome>/<arità>` di `kind` `method`, con `line` della dichiarazione e `loc` = righe del corpo. Lo strato non scrive nodi `F:` (sono della fase 1) né `EP:` (del backend) | contratti §1: ogni nodo con un file sorgente dichiara `repo` e `path`, perché `impact` e la fase 6 lo portano al file per `(repo, path)` |
| DP04b-4 | **Archi `NAVIGATES`** `SC:` → `SC:`, dai collegamenti di una pagina verso un'altra: `href` di `<a>`, `action` di `<form>`, `response.sendRedirect("...")`, `<jsp:forward page="...">`. Il bersaglio si risolve togliendo query e frammento, relativo alla cartella della pagina; vale solo se è una pagina del grafo dello stesso repo. Un bersaglio che è la pagina stessa (la `action` che ricarica la pagina, un `?id=` alla stessa pagina) non dà arco e si conta nel report (`self_links`). Confidence `1.0` (bersaglio letterale). Un bersaglio con un'espressione JSP nel percorso (non solo nella query), o che non è una pagina del grafo e non è una chiamata a un endpoint (DP04b-5), va in frontiera come `unresolved-call` con nodo `F:@<repo>/<path>` della pagina. Una riga per `(src, dst)`, con l'evidenza della prima occorrenza nel file; i collegamenti dentro commenti HTML o JSP non contano | contratti §2 (verso: la pagina che naviga) e §4 (`unresolved-call`, nodo `F:` chiamante); un link commentato non è navigazione (trappola T-FE-02) |
| DP04b-5 | **Archi `CONSUMES`** `SC:` o `M:@` → `EP:`, dalle chiamate HTTP del client: `fetch("...")`, `xhr.open("<METODO>", "...")`, `$.ajax`/`$.get`/`$.post` con URL letterale, e la `action` di un `<form>` che non punta a una pagina. L'URL si confronta con i nodi `EP:` dello strato `backend` (`graph.read_layer`): si tolgono schema, host, query e frammento; se non combacia così, si toglie anche il primo segmento (la context root); un segmento `{x}` del backend combacia con qualunque segmento; il metodo deve combaciare, `ANY` combacia con tutti (il metodo di un form è `GET` se manca). Confidence `0.9` se il percorso combacia senza togliere la context root, `0.6` se serve toglierla. Senza corrispondenza: frontiera `unresolved-call` con il chiamante (`M:@` se la chiamata è in una funzione, altrimenti `F:` della pagina). Senza strato `backend` ogni chiamata va in frontiera e il comando stampa un avviso | contratti §2: il frontend non conia `EP:`; la normalizzazione dell'URL «è affar suo» |
| DP04b-6 | **Nessun altro arco.** Lo strato non scrive `CONTAINS` né `CALLS` (nessuna riga dei contratti §2 li assegna al frontend), né archi fra JSP e Java (scelta dell'utente: bastano gli `IMPORTS` della fase 1). I nodi `M:@` si raggiungono per `(repo, path)` | cambiare la tabella §2 richiede il consenso della corsia A; il bisogno non c'è |
| DP04b-7 | **`as-is/fe/`**, file resi dal codice (UTF-8, LF, chiavi e righe ordinate): `screens.json` (per pagina: id, repo, path, titolo, form con nome, `action`, metodo, gestore `onsubmit` e riga; collegamenti con bersaglio, tipo e riga; script inclusi; risposte d'errore `sendError(<codice>)` con la riga e il testo della condizione che le precede; dalla Parte 2 gli stati nominati); `navigation.json` e `navigation.graphml` (le schermate e gli archi `NAVIGATES` con tipo e riga); `fields.csv` (`screen,form,field,type,required,maxlength,pattern,line`; un nome di campo con un'espressione JSP diventa un modello con `*`, per esempio `art_*`); `validation-rules.json` (per ogni form con gestore `onsubmit`: la funzione gestore, le funzioni che chiama fra quelle degli script della pagina, e per ognuna le condizioni degli `if` con riga e le costanti `var NOME = <numero o stringa>` che usano, risolte); `extraction-report.json` (DP04b-8) | spec §4.2, riga della fase 4: `fe/screens.json`, `navigation.json` + `.graphml`, `fields.csv`, `validation-rules.json`; i file del runtime (`aria/`, `tokens.json`) non si producono |
| DP04b-8 | **`fe/extraction-report.json`**: `schema_version`, `files` (per lingua letta), `screens`, `functions`, `edges` (intero: le righe di dati di `frontend.edges.csv`, contratti §4), `navigates`, `consumes`, `self_links`, `unresolved_calls`, `partial_parse`, `language_inventory_only` (per lingua), `not_produced` = `["as-is/fe/aria/", "as-is/fe/tokens.json"]` e `runtime_layer` = `"not run: static analysis only"` | contratti §4 (campo `edges`); la scelta «solo statico» va dichiarata nel file, non taciuta |
| DP04b-9 | **Strati e gate.** `frontend-extract` vuole lo strato `scan` (exit 2 se manca, come la fase 6 con `REQUIRED_LAYERS`); lo strato `backend` è facoltativo (DP04b-5). Gate e impostazioni come `scan`. Tutto si calcola in memoria e si scrive solo alla fine: lo strato `frontend` (nodi, archi, frontiera), i file di `as-is/fe/`, il grafo unito (`graph.merge_layers`) e il manifest (`extractor_versions["frontend-static"]`) | stesso schema dei comandi della fase 3 e della fase 6 |
| DP04b-10 | **Golden `phase4/`**: le uscite di `frontend-extract` sul progetto «dopo la fase 3» (`post_phase3`), rigenerate da `regen_golden_frontend.py` (sul modello di `regen_golden_capabilities.py`), con le righe `pending-human-review` in `REVIEW.md`. Nella Parte 2 lo script compra anche la slice `of-legacy:fe/webapp` con un proprio `select` a cinque slice (la selezione del pilota è della corsia A) | contratti §9 |
| DP04b-11 | **Il filtro di `render_rules` (Parte 2, commit `core:`).** Le regole del client portano `behavior.phase = "frontend"` (lo schema lascia `behavior` libero). `bridge.render_rules` salta i claim il cui `behavior.phase` è una stringa diversa da `"backend"`; un claim senza `phase` resta della fase 3. Test: un claim con `behavior.phase = "frontend"` non compare in `be/rules.jsonl`; i golden della fase 3 non cambiano (i 100 claim del pilota non hanno `phase`). La fase 6 continua a prendere ogni regola (`capabilities.rule_claims`), quindi le regole del client diventano nodi `RULE:` | contratti §5: «una seconda fase che vuole scrivere regole aggiunge prima un filtro per fase a `render_rules`»; il campo nel `behavior` evita di toccare lo schema del claim |
| DP04b-12 | **Claim della Parte 2.** Id `AS-<AREA>-NNN` con l'area del modulo come la fase 3 (`bridge._area`; sul demo `AS-WEBAPP-NNN`). `scope` = `{repos, modules, screens}`, con `screens` = gli id delle schermate senza `SC:` (`@of-legacy/fe/webapp/ordini.jsp`, come `scope.jobs` porta l'id del job senza prefisso). **Regola del client**: `kind: design-recovery`, `status: inferred`, `statement` EARS, `behavior` = `{given, when, then, phase: "frontend"}`. **Stato di una schermata**: `design-recovery`, `inferred`, senza `behavior`, `statement` = `"<nome>: <descrizione>"` con le regole del nome della fase 6 (`bridge_capabilities.check_name`: almeno due parole, al più 80 caratteri, niente due punti). **Gruppo in contraddizione**: la regola del client nasce con `conflict_group = cg#<slug>` (slug del modello, `^[a-z0-9][a-z0-9-]*$`, al più 40 caratteri) e ogni regola del server del gruppo riceve una proposta `revise` che aggiunge lo stesso `conflict_group`; una regola del server già in un altro gruppo non si sposta (riga di rifiuto). **Giudizi**: come la fase 6 (`refuted` vince sempre) | contratti §5 e §7; spec §4.1 (`conflict_group`: l'LLM propone, l'operatore conferma con `apply`) |
| DP04b-13 | **Payload della Parte 2**, uno per slice comprata che contiene pagine o script: i file JSP, HTML e JS della slice; le voci di `validation-rules.json` delle sue pagine; le regole del server dei moduli Java che le pagine della slice importano (archi `IMPORTS` della fase 1 verso file Java, poi le regole non smentite, senza `behavior.phase`, i cui fatti citano file di quei moduli: statement e given/when/then); i claim dichiarati con `scope.screens` o `scope.endpoints` che toccano le schermate della slice o gli `EP:` che consumano. Tutto passa da `egress.build_payload`; il testo del ledger con lo stesso filtro dei claim dichiarati della fase 6. Un agente per slice | invariante 3; sul demo `ordini.jsp` importa `OrderService.java`, quindi le regole di `it.demo.of.ordini` (AS-ORDINI-003, -004, -010, -011) arrivano al modello accanto a `ordine.js` (trappola T-FE-01 contro T-BE-03) |

## Review Focus

1. **Navigazione del demo** (trappole T-FE-02, 02b, 02c): `menu → ordini → ordine-dettaglio → fatture`, `menu → fatture`, `menu → clienti-admin`; nessun arco dalla pagina a sé stessa. Test: `test_demo_navigation_has_the_trap_path` (Task 6).
2. **Un link dentro un commento** non dà arco. Test: `test_commented_link_is_not_navigation` (Task 2).
3. **Le costanti della trappola T-FE-01** (`MAX_QTA_RIGA = 9999`, `LUNGHEZZA_PIVA = 11`, `LUNGHEZZA_PIVA_ESTESA = 16`) sono in `validation-rules.json` sotto i gestori `controllaOrdine` e `controllaCliente`. Test: `test_demo_validation_rules_carry_the_client_limits` (Task 6).
4. **Una chiamata HTTP senza endpoint** va in frontiera come `unresolved-call`, mai come arco pendente. Test: `test_unmatched_client_call_goes_to_the_frontier` (Task 4).
5. **Il filtro di `render_rules`**: una regola del client non finisce in `be/rules.jsonl`. Test: `test_render_rules_skips_rules_of_another_phase` (Task 9).
6. **Gruppo in contraddizione sul demo** (Parte 2): con un risultato sintetico, la regola del client su 9999 e le regole del server AS-ORDINI-011 e AS-ORDINI-004 finiscono nello stesso `cg#…` dopo `apply`. Test: `test_flow_puts_client_and_server_rules_in_one_conflict_group` (Task 12).

---

## Parte 1 — deterministica

### Task 1: Scheletro

**Files:**
- Create (con il generatore): `plugins/sdlc-suite/skills/sdlc-asis-frontend/SKILL.md`, `plugins/sdlc-suite/templates/asis/phases/frontend.json`, `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py`

- [ ] **Step 1:** dalla radice del plugin, `python scripts/new-asis-skill.py frontend`. Controlla che scriva solo i tre file (SKILL.md con il blocco «Contesto as-is» iniettato, contratto con `commands: ["validate"]`, `work_dir: as-is/.work/frontend/`, `graph_layer: frontend`, `cli_frontend.py` con `register` che restituisce `{}`).
- [ ] **Step 2: Verifica** — `test_ctx_asis_skills.py`, `test_ctx_phase_contracts.py`, `test_ctx_new_asis_skill.py`, `python scripts/inject-asis-common.py --check` (tutto `INVARIATO`) e la suite completa verdi.
- [ ] **Step 3: Commit** — `feat(sdlc-asis): scheletro della fase 4 (frontend)`

### Task 2: Lettore delle pagine (`fe_markup.py`)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_markup.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_markup.py`

**Interfaces:**
- Consumes: `lexing.mask(text, language)` (stessa lunghezza, righe conservate: dice dove sono commenti e letterali; i valori si leggono dal testo originale agli stessi offset).
- Produces: dataclass congelate `Page(title, forms, links, scripts, inline_scripts, fields, errors)`, `Form(name, action, method, onsubmit, line)`, `Link(target, kind, line)` con `kind` fra `href`, `action`, `redirect`, `forward`; `Field(form, name, type, required, maxlength, pattern, line)`; `InlineScript(text, first_line)`; `ErrorResponse(status, condition, line)`; `read_page(text: str, language: str) -> Page` per `jsp` e `html`.

- [ ] **Step 1: Test che falliscono** (testi in memoria, più due letture dei file del demo in sola lettura):

```python
def test_reads_title_forms_and_links(): ...
def test_commented_link_is_not_navigation(): ...        # <!-- <a href="x.jsp"> --> e <%-- ... --%> non danno Link
def test_scriptlet_inside_an_attribute_does_not_cut_the_tag(): ...   # href="dettaglio.jsp?id=<%= o.getId() %>"
def test_dynamic_field_name_becomes_a_pattern(): ...     # name="art_<%= i %>" -> "art_*"
def test_redirect_and_forward_are_links(): ...           # response.sendRedirect("ordini.jsp"), <jsp:forward page=...>
def test_send_error_keeps_status_and_condition(): ...    # if (!"ADMIN".equals(ruolo)) { response.sendError(...FORBIDDEN) }
def test_inline_script_keeps_its_first_line(): ...
def test_apostrophe_in_html_text_does_not_hide_the_rest_of_the_line(): ...   # menu.jsp:67, ordini.jsp:160
def test_demo_pages_read_without_errors(): ...           # i 5 JSP del demo
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.** Codici d'errore: le costanti `HttpServletResponse.SC_*` più comuni si traducono in numero (`SC_UNAUTHORIZED` 401, `SC_FORBIDDEN` 403, `SC_NOT_FOUND` 404); un numero letterale resta com'è.
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): lettore delle pagine JSP e HTML della fase 4`

### Task 3: Lettore degli script (`fe_script.py`)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_script.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_script.py`

**Interfaces:**
- Produces: `Function(name, arity, line, end_line, calls, conditions, constants_used)`, `Condition(text, line)`, `HttpCall(method, url, line, function)` (`url` `None` se non letterale), `Script(functions, constants, http_calls)`; `read_script(text: str, first_line: int = 1) -> Script`; `handler_function(attribute: str) -> str | None` (dal testo di `onsubmit`/`onclick`, per esempio `return controllaOrdine(this)` → `controllaOrdine`).

- [ ] **Step 1: Test che falliscono:**

```python
def test_top_level_functions_with_arity_and_lines(): ...   # function f(a, b) e var g = function(x)
def test_nested_functions_are_not_nodes(): ...
def test_constants_are_resolved(): ...                    # var MAX_QTA_RIGA = 9999;
def test_conditions_and_calls_of_a_function(): ...
def test_http_calls_with_literal_and_variable_urls(): ... # fetch("/api/x"), xhr.open("POST", url)
def test_handler_function_from_an_attribute(): ...
def test_regex_literal_does_not_break_the_reader(): ...   # partial-parse solo se il corpo non si chiude
def test_demo_scripts(): ...                              # 15 funzioni in comune.js, 12 in ordine.js; partitaIvaOk/1 alla riga 24
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** su `lexing.mask(text, "javascript")`; un corpo che non si chiude solleva `ScriptParseError` (il chiamante lo porta in frontiera come `partial-parse`).
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): lettore degli script della fase 4`

### Task 4: Nodi, archi e frontiera (`fe_graph.py`)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_graph.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_graph.py`

**Interfaces:**
- Consumes: `fe_markup.Page`, `fe_script.Script`, `graph.Node`, `graph.Edge`, `graph.evidence_ref`, `graph.file_node_id`.
- Produces: `FRONTEND_ONLY_EXTENSIONS`; `screen_id(repo, path)`, `function_id(repo, path, name, arity)`; `FrontendFile(repo, path, language, page: Page | None, script: Script | None, error: str | None)`; `build_layer(files: list[FrontendFile], endpoints: list[graph.Node]) -> LayerResult` con `nodes`, `edges`, `frontier` (righe `(node, reason, evidence)`), `self_links`, `counts`; `match_endpoint(method, url, endpoints) -> tuple[str, str] | None` (id `EP:` e confidence).

- [ ] **Step 1: Test che falliscono:**

```python
def test_screens_and_functions_become_nodes_with_repo_and_path(): ...
def test_links_resolve_relative_to_the_page(): ...
def test_self_link_gives_no_edge_and_is_counted(): ...
def test_link_with_an_expression_in_the_path_goes_to_the_frontier(): ...
def test_one_edge_per_pair_with_the_first_evidence(): ...
def test_client_call_matches_a_backend_endpoint(): ...       # 0.9 diretto, 0.6 senza context root, {id}, ANY
def test_unmatched_client_call_goes_to_the_frontier(): ...   # unresolved-call, nodo M:@ o F:
def test_unreadable_languages_go_to_the_frontier(): ...      # typescript, .vue, .jspf -> language-inventory-only:<lingua>
def test_partial_parse_goes_to_the_frontier(): ...
def test_frontier_rows_are_sorted_and_unique(): ...
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** (DP04b-3..6).
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): strato frontend del grafo, con frontiera`

### Task 5: File di `as-is/fe/` e comando `frontend-extract`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_outputs.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py`, `plugins/sdlc-suite/templates/asis/phases/frontend.json` (`commands` = `validate`, `frontend-extract`; `entry` = `as-is/discovery/landscape.yaml`, `as-is/inventory.jsonl`; `exit` = i file di DP04b-7 e DP04b-8 e i tre file dello strato, scritti per esteso)
- Create: `plugins/sdlc-suite/scripts/tests/context/phase4_helpers.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_outputs.py`, `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_extract.py`

**Interfaces:**
- Produces, in `fe_outputs.py`: `screens_document`, `navigation_document`, `navigation_graphml`, `fields_rows`, `validation_document`, `report_document` (DP04b-7, DP04b-8), `extract(project_root, *, sdlc_local=None, checkouts_dir=None) -> ExtractRun` (DP04b-9), `EXTRACTOR = "frontend-static"`, `EXTRACTOR_VERSION = "1"`, i percorsi delle uscite.
- Produces, in `cli_frontend.py`: `frontend-extract <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]`; righe `wrote <path>`, un riepilogo su una riga, `warning: …` su stderr; exit 0 fatto, 1 rifiutato (gate, impostazione, strato o file malformato), 2 argomenti sbagliati, `project_root` non cartella, strato `scan` o checkout mancanti.
- `phase4_helpers.py`: `copy_project`, `extracted_copy(post_phase3, dest)` (copia e lancia `frontend-extract`), sul modello di `phase6_helpers.py`.

- [ ] **Step 1: Test che falliscono:** unità sui documenti (chiavi e righe ordinate, graphml stabile, `art_*` in `fields.csv`, report con `edges` = righe degli archi) e comando sul demo:

```python
def test_extract_writes_the_layer_the_files_and_the_report(post_phase3_project, tmp_path): ...
def test_extract_is_byte_stable(post_phase3_project, tmp_path): ...        # due lanci, stessi byte
def test_extract_without_the_scan_layer_exits_2(tmp_path): ...
def test_extract_without_the_backend_layer_warns(post_phase3_project, tmp_path): ...
def test_extract_refuses_a_malformed_layer_and_writes_nothing(post_phase3_project, tmp_path): ...
def test_every_file_of_the_extract_is_in_the_contract(post_phase3_project, tmp_path): ...
def test_validate_is_ok_after_the_extract(post_phase3_project, tmp_path): ...
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — i file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-extract, file della fase 4 e report`

### Task 6: Le trappole del demo e la fase 6 con lo strato frontend

**Files:**
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_demo.py`

- [ ] **Step 1: Test** (caratterizzazione sul demo, dopo `frontend-extract`):

```python
def test_demo_navigation_has_the_trap_path(...): ...           # T-FE-02, 02b, 02c
def test_demo_admin_page_is_guarded_only_in_the_page(...): ...  # T-FE-03: sendError 403 con la condizione su ruolo
def test_demo_validation_rules_carry_the_client_limits(...): ...  # T-FE-01
def test_demo_has_no_client_http_call_and_an_empty_frontier(...): ...   # 0 CONSUMES, frontiera con sola intestazione
def test_capabilities_build_after_the_extract(...): ...        # la fase 6 legge lo strato frontend ed esce 0
```

- [ ] **Step 2: Verifica** — passano (se uno non passa per un difetto del codice dei Task 2-5, si corregge lì e si riporta).
- [ ] **Step 3: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 4: Commit** — `test(dataset): trappole del frontend del demo e fase 6 con lo strato frontend`

### Task 7: Skill della Parte 1

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-asis-frontend/SKILL.md`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_skill.py`

- [ ] **Step 1: Test che falliscono:** la skill cita `frontend-extract` con le sue opzioni; dice che l'analisi è solo statica e che `aria/` e `tokens.json` non si producono; elenca le uscite di DP04b-7 e il report; dice che cosa va in frontiera (`unresolved-call`, `language-inventory-only:<lingua>`, `partial-parse`) e che la metà con il modello non è ancora disponibile (Parte 2); i check strutturali di `ctx_helpers` passano.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi** in frasi italiane piene, sotto le 400 righe, con il blocco «Contesto as-is» identico.
- [ ] **Step 4: Verifica** — il test della skill, `test_ctx_asis_skills.py`, `inject-asis-common.py --check` e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): skill della fase 4, parte deterministica`

### Task 8: Golden `phase4/` e documenti della Parte 1

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_frontend.py`, `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase4/**`
- Modify: `expected/golden/REVIEW.md` (righe nuove `pending-human-review`, in coda), il README del demo (solo la propria riga), `docs/superpowers/plans/2026-12-19-context-00-indice.md` (solo la riga 04b), `docs/superpowers/context-decisioni-vincolanti.md` (sezione nuova «7. Piano 04b (corsia B)»: al rebase prende il numero libero successivo, come il 04d)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_golden.py`

- [ ] **Step 1: Test che falliscono:** ogni file di `phase4/` è uguale a una rigenerazione fresca; ogni file ha la sua riga in `REVIEW.md`.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Rigenera** con `python examples/ordini-fatturazione-brownfield/regen_golden_frontend.py` dalla radice del plugin; scrivi documenti, riga dell'indice e sezione dell'estratto (DP04b-1..10, frasi piene).
- [ ] **Step 4: Verifica** — i test e la suite completa verdi; `git diff --stat` mostra solo file della corsia B.
- [ ] **Step 5: Commit** — `test(dataset): golden della fase 4 (frontend), documenti della parte deterministica`

---

## Parte 2 — metà con il modello (solo con i due cancelli di DP04b-1 aperti)

### Task 9: `core:` — filtro per fase in `bridge.render_rules`

**Files:**
- Modify (corsia A, con il consenso): `plugins/sdlc-suite/scripts/sdlc_asis/bridge.py` (`render_rules`)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge_render_rules_phase.py` (file nuovo)

- [ ] **Step 1: Test che fallisce** — `test_render_rules_skips_rules_of_another_phase`: un claim con `behavior.phase = "frontend"` non compare in `be/rules.jsonl`; uno con `behavior.phase = "backend"` o senza `phase` sì.
- [ ] **Step 2: Verifica che fallisce.**
- [ ] **Step 3: Implementa** DP04b-11 (una condizione in più nel filtro; docstring aggiornata). Il file è CRLF nel working tree.
- [ ] **Step 4: Verifica** — il test, i golden `phase3/` e `phase3-llm/` invariati, la suite completa verde.
- [ ] **Step 5: Commit a sé** — `core: fix(sdlc-asis): render_rules prende solo le regole della fase 3`, con nel corpo la riga `Consenso: Davide, <data>`.

### Task 10: `frontend-prepare` (`bridge_frontend.py`, prima metà)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_frontend.py`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_prepare.py`

**Interfaces:**
- Consumes: `bridge_common.PhaseBridge`, `read_args`, `log_cost`; `egress.build_payload`, `PayloadSource`; `bridge._selected_slices`; `bridge_capabilities.guarded_declared` (o la sua copia, come la fase 6); `fe_outputs` (per le voci di `validation-rules.json`).
- Produces: `FRONTEND` (`PhaseBridge` con `phase="frontend"`, `work_dir="as-is/.work/frontend/"`, `prompt_name="frontend-rules"`, `extractor="regex+llm"`), `prepare(project_root, *, slices=None, sdlc_local=None, checkouts_dir=None) -> PrepareRun` (DP04b-13): `args.json` con `prompt_version`, `language`, `slices[{slice, payload_path, payload_sha256, sources, screens, server_rules}]`, `declared[{id, statement, slices}]`, `skipped[{slice, reason}]`, `estimates`.

- [ ] **Step 1: Test che falliscono** (sul demo con la slice `of-legacy:fe/webapp` comprata con `--slices`): payload con i 7 file; le regole AS-ORDINI-003, -004, -010, -011 nel payload della slice; una slice senza pagine né script saltata con il motivo; nessun file scritto se il filtro egress blocca; il claim dichiarato sintetico con `scope.screens` arriva al modello; stima di costo con un agente per slice.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-prepare, payload delle slice del frontend`

### Task 11: `frontend-ingest` (`bridge_frontend.py`, seconda metà)

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_frontend.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge_frontend.py`

**Interfaces:**
- Consumes: `bridge_common.check_citation`, `CitedSources`, `_valid_facts`, `_text`, `_confidence`, `_list_of`; `writer.Proposal`, `ProposalSet`, `write_proposals`, `revise`, `next_claim_id`, `make_fact`; `bridge_capabilities.check_name`.
- Produces: `ingest(project_root, result_path) -> IngestRun` (DP04b-12). Chiavi del risultato del workflow: `rules[]` (`slice`, `screens`, `statement`, `given`, `when`, `then`, `confidence`, `citations[]`, `conflicts_with[]` id di regole del server, `conflict_group` slug), `states[]` (`slice`, `screen`, `name`, `description`, `citations[]`), `verdicts[]` (`claim_id`, `verdict`, `slice`, `citations[]`, `rationale`), `meta_run.output_tokens`.

- [ ] **Step 1: Test che falliscono:** regola valida → proposta `create` con `behavior.phase = "frontend"` e `scope.screens`; citazione fuori dalle sorgenti inviate → rifiutata con la sua riga; `conflicts_with` verso una regola del server mandata → una `revise` per ogni regola del server, tutte con lo stesso `cg#…`; regola del server già in un altro gruppo → rifiuto; slug non valido → rifiuto; stato con nome valido → claim senza `behavior`; nome con due punti → rifiuto; verdetti come la fase 6 (`refuted` vince); nessuna proposta nata da un risultato con regole → exit 1 del comando (Task 12).
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-ingest, regole del client, gruppi, stati e giudizi`

### Task 12: Comandi, render dopo `apply` e flusso sul demo

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py` (`frontend-prepare`, `frontend-ingest`, `RENDERERS["frontend"]`: dopo `apply` rende gli stati nominati in `fe/screens.json`), `templates/asis/phases/frontend.json` (`commands` = `validate`, `frontend-extract`, `frontend-prepare`, `frontend-ingest`, `apply`; `gate: true`)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_flow.py`

- [ ] **Step 1: Test che falliscono:** flusso `select` a cinque slice → `frontend-extract` → `frontend-prepare` → risultato sintetico con citazioni vere da `ordine.js` e da `OrderValidator.java` → `frontend-ingest` → `apply --accept all` → `validate` OK; `test_flow_puts_client_and_server_rules_in_one_conflict_group`; gli stati nominati compaiono in `fe/screens.json`; `be/rules.jsonl` non contiene la regola del client dopo un `backend-*` successivo; `apply --accept none` lascia una riga di rifiuto per ogni proposta.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — i file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): comandi della metà con il modello della fase 4`

### Task 13: Workflow `sdlc-asis-frontend-rules.js`

**Files:**
- Create: `plugins/sdlc-suite/workflows/sdlc-asis-frontend-rules.js`
- Modify: `plugins/sdlc-suite/workflows/README.md` (solo la propria riga)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_workflow.py`

- [ ] **Step 1: Test che falliscono** (sul modello di `test_ctx_capabilities_workflow.py`): `node scripts/workflow-harness.mjs check`; prova a secco con risposte finte: un agente per slice, risultato con le chiavi di Task 11; nessuna sottostringa vietata; riga del README.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi** (prompt in italiano: regole del client in EARS con given/when/then e citazioni; `conflicts_with` solo verso le regole del server ricevute; stati delle schermate con nome di almeno due parole; giudizi sui dichiarati; mai inventare citazioni).
- [ ] **Step 4: Verifica** — i test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): workflow delle regole del frontend`

### Task 14: Skill completa, golden e documenti della Parte 2

**Files:**
- Modify: `skills/sdlc-asis-frontend/SKILL.md` (passi della metà con il modello: `frontend-prepare`, Workflow tool con `scriptPath`, `frontend-ingest`, `apply` con `--accept none` e «ogni rifiuto lascia la sua riga», gate umano sui gruppi: tutti i membri o nessuno), `test_ctx_frontend_skill.py`, `regen_golden_frontend.py` e `phase4/` se il render cambia, indice (riga 04b), estratto (sezione del 04b: DP04b-11..13)

- [ ] **Step 1: Test che falliscono** sulla skill (workflow esistente citato, le chiavi di `args.json`, il gate sui gruppi).
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi e rigenera.**
- [ ] **Step 4: Verifica** — i test, `inject-asis-common.py --check` e la suite completa verdi.
- [ ] **Step 5: Commit** — `docs(context): fase 4 completa, skill, golden e documenti della metà con il modello`

---

## Note per l'esecuzione (orchestratore)

- `superpowers:subagent-driven-development`, ogni sottoagente con `model: "sonnet"` esplicito; registro in `.superpowers/sdd/2026-12-30-context-04b-frontend/progress.md`, decisioni in corsa nella forma «Ruling: <cosa> — <perché> — <costo se sbagliata>».
- Pre-flight prima del Task 1 (4-5 lettori). Task in sequenza. Revisione con due revisori per i Task 2-5 e 10-12; un revisore per i Task 1, 6-9, 13-14. Revisione finale (tre revisori più lo smistatore dei minori, un verificatore per ogni rilievo grave) a fine Parte 1 se la Parte 1 atterra da sola, e a fine Parte 2; al più un'ondata di correzioni per ciascuna.
- **Cancelli della Parte 2 (DP04b-1)**: prima del Task 9 l'orchestratore controlla su `feat/context-phase` aggiornato che ci siano `egress_embedded.py` e i test dei Task 3-4 del 04a, e chiede all'utente il consenso di Davide per il commit `core:`. Se un cancello è chiuso, si ferma e chiede se atterrare la Parte 1.
- Atterraggio: rebase su `feat/context-phase` aggiornato (la sezione dell'estratto prende il numero libero successivo; le righe di `REVIEW.md` e del README della corsia A vengono prima), suite completa su 3.12 e 3.11, `git merge --ff-only`, push (se il terminale dà 403, lo fa l'utente da VS Code); dopo l'atterraggio un commit `docs(context)` completa la riga 04b dell'indice.
- Da segnalare a Davide (nessuna modifica nostra): il rename degli helper privati di `bridge_common` previsto dal Task 15 del piano 04a romperebbe gli import di `bridge_capabilities.py` (righe 30-33), e quindi il registro di tutti i comandi; il piano 04a prevede una sezione «6. Piano 04a» nell'estratto, dove la 6 è già del 04d; i segreti nei tag JSTL/JSP (`<c:set var="dbPassword" value="…">`, `<jsp:setProperty property="password" value="…">`) non sono redatti da `egress` né coperti dai Task 3-4 del 04a.
