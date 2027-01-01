# CONTEXT 04b — `sdlc-asis-frontend` (fase 4, frontend) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire la fase 4 del motore as-is. Su tutto il frontend del perimetro, con la sola analisi statica, la fase trova le schermate, le funzioni del client, la navigazione fra le schermate, i campi dei form e i controlli di validazione del client. Scrive lo strato `frontend` del grafo con la sua frontiera e i file di `as-is/fe/`. Sulle sole slice comprate, una metà con il modello fa quattro cose:
- ricava le regole di validazione del client (given/when/then con citazioni);
- propone un gruppo di claim in contraddizione (`conflict_group`) quando una regola del client contraddice una regola del server;
- giudica i claim dichiarati sulle schermate;
- dà un nome agli stati delle schermate.

**Architecture:** il piano ha due parti sullo stesso branch.
- **Parte 1, deterministica (Task 1-8)**: moduli puri nuovi `fe_markup.py` (pagine JSP e HTML), `fe_script.py` (JavaScript), `fe_graph.py` (nodi, archi, frontiera), `fe_outputs.py` (file di `as-is/fe/`, report, comando). Il comando è `frontend-extract`, in `cli_frontend.py`. Nessun file della corsia A cambia.
- **Parte 2, metà con il modello (Task 9-14)**: `frontend-prepare` e `frontend-ingest` in `bridge_frontend.py`, sopra le primitive di `bridge_common`, più il workflow `sdlc-asis-frontend-rules.js`. Non usa `ingest_document`, che ha la forma delle regole della fase 3 (contratti §5, R91). La Parte 2 parte solo quando i cancelli di DP04b-1 sono aperti. *(Emendata in corso d'opera: l'ordine di esecuzione è stato 10 → 11 → 12 → 13 → 14, poi 9 (il commit `core:`, quando arriva il consenso di Davide); il Task 14 è atterrato senza il 9. `frontend-ingest` sta in `bridge_frontend_ingest.py`, perché `bridge_frontend.py` avrebbe superato le 800 righe, e la lista degli stati di `screens.json` la rende `fe_outputs.with_states`.)*

**Tech Stack:** Python 3.11 (CI) / 3.12, stdlib + `jsonschema` + `pyyaml`, `pytest`; Node ≥ 18 per il workflow (`scripts/workflow-harness.mjs`).

**Spec e vincoli:**
- spec `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md`: §4.1 invarianti 3, 5 e 7; §4.2 riga della fase 4, con la sua eccezione all'invariante 7 per il crawl;
- contratti `docs/superpowers/specs/2026-12-22-context-contratti.md`: §1 `SC:` e `M:@`; §2 `NAVIGATES`, `CONSUMES` e la chiave `EP:`; §4 frontiera e campo `edges`; §5 comandi e cartella `as-is/.work/frontend/`; §6 proprietà dei file; §7 verdetti (i claim con `scope.screens` o `scope.endpoints` spettano al 04b); §9 golden;
- estratto `docs/superpowers/context-decisioni-vincolanti.md` e guida `docs/superpowers/context-guida-ingresso.md`.

Registro locale: `.superpowers/sdd/2026-12-30-context-04b-frontend/progress.md`, con i file di lettura `understand-*.md` e il pre-flight `preflight-findings.md`.

**Scelte dell'utente (2026-12-30):**
- solo analisi statica: niente crawl, niente `aria/*.yaml` né `tokens.json`;
- metà con il modello per regole, conflitti, giudizi e nomi degli stati;
- nessun arco nuovo fra JSP e Java: bastano gli `IMPORTS` della fase 1;
- estrattore per JSP, HTML e JavaScript semplice; ogni altro linguaggio di frontend va in frontiera come `language-inventory-only:<lingua>`, ma solo per le estensioni dell'elenco chiuso di DP04b-2: un file di un'altra estensione, che l'inventario non chiama `jsp`, `html`, `javascript` né `typescript`, non è un file di frontend e non lascia nessuna riga.

## Global Constraints

- Uscite deterministiche byte per byte: UTF-8 senza BOM, fine riga LF, a capo finale, righe ordinate, nessuna data né percorso di macchina (eccezioni: `egress-log.jsonl`, `cost-log.jsonl`, `decisions.md`, `as-is/.work/`).
- Il codice dei repo si legge solo da `RepoSnapshot` (helper di `scan`: `_gate`, `_settings`, `_targets`, `_open`) e dall'elenco di `inventory.inventory_rows(snapshot, repo, {})`, come fa il backend, sull'**intero perimetro** (invariante 7); le slice limitano solo la metà con il modello.
- Nessun `python -I`; i test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cartella temporanea con `PYTHONPATH`, `PYTHONIOENCODING`, `PYTHONUTF8` tolti (`ctx_helpers.clean_env`).
- Nessun file oltre 800 righe fra quelli toccati; `SKILL.md` sotto 400 righe, sette sezioni, quattro frasi di regola (check di `ctx_helpers`).
- I comandi esistenti non cambiano; i golden `phase1/`, `phase3/`, `phase3-llm/`, `phase6/` restano identici (il golden `phase6/` non rigioca `frontend-extract`).
- **Il contratto di fase cambia `commands` solo nello stesso commit della skill**: `check_cited_commands` vuole che la skill citi ogni comando del contratto (Task 7 e Task 14; i Task 5 e 12 toccano solo `entry` ed `exit` o nulla).
- **Solo file della corsia B**, salvo il commit `core:` del Task 9 (DP04b-1). Di A si **importano** anche gli helper privati, come fa il 04d (R04d-T3): `scan._gate`, `_settings`, `_targets`, `_open`, `_claims_last_rev`; `graph._csv_bytes`; `lexing._template_end` (Task 3); `inventory._lines_of_code` (Task 4); nella Parte 2 `bridge._selected_slices`, `bridge._area`, e gli helper di `bridge_common` con il nome che hanno al momento (DP04b-14).
- Demo congelato: niente sotto `examples/.../code/` e `specs/`.
- Ogni payload passa da `egress.build_payload` (invariante 3); il ledger si scrive solo con `apply`.
- Testo del pacchetto in inglese; `SKILL.md` e prompt del workflow in italiano. Il testo del workflow non contiene le sottostringhe `require(`, `import `, `fs.`, `Date.now`, `Math.random`, `process.` (test «nessun I/O»), nemmeno nei prompt.
- File nuovi in UTF-8 e LF; nei file esistenti le righe modificate conservano i terminatori (CRLF nel working tree, `core.autocrlf=true`).
- Commit con `git add` di percorsi espliciti, messaggio `<tipo>(<ambito>): <descrizione>` chiuso da `Co-Authored-By: Claude <noreply@anthropic.com>`; suite completa verde prima di ogni commit.

### Decisioni di piano

| # | Decisione | Perché |
|---|---|---|
| DP04b-1 | **Due parti, due cancelli.** La Parte 1 (Task 1-8) parte subito e può atterrare da sola. La Parte 2 (Task 9-14) parte solo quando (a) i Task 3-4 del piano 04a (limiti del filtro egress, R93) sono atterrati su `feat/context-phase`: segni osservabili `scripts/sdlc_asis/egress_embedded.py` e i test `test_asis_egress_quotes.py` e `test_asis_egress_tokens.py`; e (b) Davide ha dato il consenso scritto al commit `core:` del Task 9. Se alla fine della Parte 1 un cancello è ancora chiuso, la Parte 1 atterra da sola | l'indice (riga 04b) e R93 legano la metà con il modello ai limiti egress del 04a, che oggi non ci sono; la parte deterministica non manda nulla al modello *(Emendata in corso d'opera: la Parte 2 è partita con il cancello (b) chiuso, per decisione esplicita dell'utente del 2026-12-30: i Task 10-14 si eseguono su un branch nuovo senza il Task 9, e la Parte 2 non atterra senza di lui.)* |
| DP04b-2 | **Che cosa si legge.** I file dell'elenco di `inventory_rows` con lingua `jsp`, `html` o `javascript`, letti con `RepoSnapshot.read_text`. I file di frontend che il motore non sa leggere vanno in frontiera come `language-inventory-only:<lingua>`, con nodo `F:@<repo>/<path>` ed evidenza `@<repo>/<path>#L1`. Sono la lingua `typescript` dell'inventario e, per estensione, le sedici dell'elenco chiuso `.jsx` `.tsx` `.vue` `.mjs` `.cjs` `.jspf` `.tag` `.htm` `.xhtml` `.jspx` `.tagx` `.ftl` `.vm` `.ejs` `.php` `.aspx`: per queste serve una tabella propria, `FRONTEND_ONLY_EXTENSIONS`, perché l'inventario dà lingua `None`; `<lingua>` è sempre l'estensione senza punto, anche per i file `typescript` (`ts`). Va in frontiera come `partial-parse` (stesso nodo, stessa evidenza) un file per cui `read_text` restituisce `None` (non è testo UTF-8) o che un lettore rifiuta (`PageParseError`, `ScriptParseError`), e il report ne conta il motivo: `not-utf8`, `page-parse-error` o `script-parse-error`. Per un file che non è UTF-8 non si prova nessun ripiego su latin-1 | scelta dell'utente: JSP, HTML e JS; l'invariante 7 vuole che ciò che non si legge si dica *(Emendata in corso d'opera: l'elenco ha sedici estensioni, perché a `.jspx` `.tagx` `.ftl` `.vm` `.ejs` `.php` `.aspx` si è aggiunto ciò che altri motori chiamano vista; l'etichetta è sempre l'estensione; i motivi di `partial-parse` sono tre. Un frontend scritto in ISO-8859-1 resta non letto: la revisione finale della Parte 1 ha confermato la scelta, e la skill e l'estratto la dichiarano.)* |
| DP04b-3 | **Nodi.** Ogni pagina JSP o HTML è un nodo `SC:@<repo>/<path>` di `kind` `screen`: `name` = nome del file, `repo` e `path` pieni, `line` 1, `loc` contato come l'inventario (righe non vuote, `inventory._lines_of_code`), quindi uguale al `loc` del nodo `F:` della fase 1. Ogni funzione JavaScript di primo livello è un nodo `M:@<repo>/<path>#<nome>/<arità>` di `kind` `method`: dichiarazione `function f(...)`, oppure `var`/`let`/`const f = function(...)`, in un file `.js` o in un blocco `<script>` senza `src` di una pagina (allora `path` è la pagina); `line` è quella della dichiarazione, `loc` = `end_line - line + 1`, come il backend. Se due funzioni hanno lo stesso id, resta la prima, come fa il backend. Le due forme sono le sole che diventano nodi: le funzioni freccia, i metodi di un oggetto, le funzioni annidate in un'altra, tutto ciò che sta dentro una funzione invocata subito e `var x = function (...) {...}(...)` (dove `x` è il risultato della chiamata, non una funzione) non sono nodi e non vanno in frontiera, quindi `functions` è un numero minimo. Lo strato non scrive nodi `F:` (sono della fase 1) né `EP:` (del backend) | contratti §1: ogni nodo con un file sorgente dichiara `repo` e `path`, perché `impact` e la fase 6 lo portano al file per `(repo, path)` *(Emendata in corso d'opera: le forme che il lettore non riconosce restano fuori dal grafo senza una riga di frontiera, e lo dichiarano la skill e l'estratto.)* |
| DP04b-4 | **Archi `NAVIGATES`** `SC:` → `SC:`, dai collegamenti di una pagina: `href` di `<a>`, `action` di `<form>`, `response.sendRedirect("...")`, `<jsp:forward page="...">`. Il bersaglio si risolve togliendo query e frammento, relativo alla cartella della pagina (`fe_graph.resolve_target`); vale se è una pagina del grafo dello stesso repo.<br>**Senza arco né frontiera, contati nel report come `external_links`:** frammento puro, `javascript:`, `mailto:`, `tel:`, un URL con schema e host, una risorsa statica (`.css`, `.png`, `.jpg`, `.gif`, `.svg`, `.ico`, `.pdf`) a cui nessun endpoint risponde: si prova prima sugli endpoint, e se il suo nome contiene un'espressione JSP non si prova ed è esterna.<br>**Self-link:** un bersaglio che è la pagina stessa (la `action` che ricarica la pagina, un `?id=` alla stessa pagina) non dà arco; il report conta le occorrenze in `self_links` (sul demo 9).<br>**Espressione all'inizio:** un bersaglio che comincia con un'espressione JSP e continua con un percorso (`${pageContext.request.contextPath}/ordini.jsp`, `<%= request.getContextPath() %>/ordini.jsp`: la forma usuale delle JSP reali) si legge come un `<script src>`: si toglie l'espressione e il resto è un percorso assoluto. Si cercano le pagine dello stesso repo il cui percorso finisce così, prima il percorso intero e poi quello senza il primo segmento se restano almeno due segmenti (una cartella e un file); vale solo se ne combacia una sola. Allora è un arco `NAVIGATES`, oppure un `self_links` se è la pagina stessa. Se non è una pagina si prova sugli endpoint (DP04b-5), e un endpoint che combacia dà un arco `CONSUMES` con confidence `0.6`.<br>**Frontiera `unresolved-call`, con nodo `F:` della pagina:** un'espressione JSP in un altro punto del percorso, o tutto il bersaglio (non solo nella query); un bersaglio con l'espressione all'inizio che non è né una pagina né un endpoint; un percorso che comincia con `/` o che non è una pagina del grafo, quando non combacia nemmeno con un endpoint (DP04b-5).<br>**Limite noto della Parte 1, né arco né frontiera:** le navigazioni che i lettori non riconoscono, cioè `location.href`, `window.location`, `document.location`, `location.assign` e `location.replace`, `window.open`, `<meta http-equiv="refresh">`, `<c:redirect>`, `<iframe src>`, `<frame src>` e i gestori diversi da `onsubmit` (per esempio un `onclick`). Su una pagina che naviga così `NAVIGATES` è un minimo.<br>Confidence `1.0`. Una riga per `(src, dst)`, con l'evidenza della prima occorrenza nell'ordine del file (riga, poi posizione). I collegamenti dentro commenti HTML o JSP non contano | contratti §2 (verso: la pagina che naviga) e §4 (`unresolved-call`, nodo `F:` chiamante); un link commentato non è navigazione (trappola T-FE-02) *(Emendata in corso d'opera: i bersagli con un'espressione all'inizio si risolvono come gli script, perché sono la forma usuale delle JSP reali; il limite delle navigazioni non lette è dichiarato, non corretto: riconoscerle è una scelta di un piano successivo.)* |
| DP04b-5 | **Archi `CONSUMES`** `SC:` o `M:@` → `EP:`, dalle chiamate HTTP del client: `fetch("...")`, `xhr.open("<METODO>", "...")`, `$.ajax`/`$.get`/`$.post` con URL letterale, e un `href` o una `action` di un `<form>` che non puntano a una pagina.<br>**Confronto con i nodi `EP:` dello strato `backend`** (`graph.read_layer`): si tolgono schema, host, query e frammento; se non combacia così, si toglie anche il primo segmento (la context root), ma solo se dopo ne resta un altro: `/x` e `/app/` non arrivano mai a un endpoint `/`, ci arriva solo l'URL `/`. Un segmento `{x}` del backend combacia con un segmento qualunque; un percorso del backend con `*` non combacia mai. Il metodo deve combaciare e `ANY` combacia con tutti; il metodo di un `href` è `GET`, quello di un form è `GET` se manca. Fra più corrispondenze vince il segmento esatto su `{x}`, poi il verbo esatto su `ANY`, poi l'id minore.<br>**Confidence:** `0.9` se il percorso combacia senza togliere la context root, `0.6` se serve toglierla. Una riga per `(src, dst)`: la confidence più alta, poi la riga più bassa.<br>**Chi è la sorgente:** la pagina (`SC:`) per i collegamenti del markup; la funzione (`M:@`) per una chiamata dentro una funzione; ogni pagina che include lo script per una chiamata fuori da ogni funzione nodo di un file `.js` (il «primo livello» di DP04b-3).<br>**Senza corrispondenza:** frontiera `unresolved-call` con il chiamante (`M:@` se la chiamata è in una funzione, altrimenti `F:` del file). Senza strato `backend` ogni chiamata va in frontiera e il comando stampa un avviso | contratti §2: il frontend non conia `EP:`, e la normalizzazione dell'URL «è affar suo» *(Emendata in corso d'opera: la context root si toglie solo se resta un segmento; una risorsa statica si prova prima sugli endpoint; per un collegamento con un'espressione all'inizio ogni corrispondenza vale `0.6`, perché l'espressione era la context root. Il testo completo della sorgente di `CONSUMES` sta nell'estratto, DP04b-5.)* |
| DP04b-6 | **Nessun altro arco.** Lo strato non scrive `CONTAINS` né `CALLS`, perché nessuna riga dei contratti §2 li assegna al frontend. Non scrive nemmeno archi fra JSP e Java: bastano gli `IMPORTS` della fase 1, come ha scelto l'utente. I nodi `M:@` si raggiungono per `(repo, path)`, e l'estratto lo scrive come regola per il piano 05 | cambiare la tabella §2 richiede il consenso della corsia A; il bisogno non c'è |
| DP04b-7 | **I file di `as-is/fe/`.** Li rende il codice: UTF-8, LF, chiavi e righe ordinate. Un form si identifica con il suo `name`, oppure con `form@L<riga>` se non ha nome (con `#2`, `#3`, … se la chiave è già usata nella stessa pagina).<br>**`screens.json`**, per pagina: id, repo, path, titolo (un'espressione JSP diventa `*`), `read_error` (`null`, oppure il motivo di DP04b-2 per cui la pagina non si è letta per intero); i form con chiave, `action`, metodo, `onsubmit` grezzo e riga; i collegamenti con bersaglio, tipo, riga e `screen` (la schermata a cui il bersaglio porta, o `null`); gli script inclusi; le risposte d'errore `sendError(<codice>)` con la riga e il testo della condizione dell'`if` che le contiene; `states` (lista vuota nella Parte 1, DP04b-12).<br>**`navigation.json` e `navigation.graphml`**: le schermate e gli archi `NAVIGATES` con tipo e riga.<br>**`fields.csv`**, colonne `screen,form,field,type,required,maxlength,pattern,line`, una riga per `(screen, form, field)` (`screen` è l'id della schermata, `form` la chiave del form). Un nome di campo con un'espressione JSP diventa un modello con `*` (per esempio `art_*`); i controlli senza nome non hanno riga.<br>**`validation-rules.json`**, per ogni form con gestore `onsubmit` (solo `onsubmit`: è la validazione che precede l'invio):<br>- la funzione gestore (la prima funzione chiamata nel testo di `onsubmit`), trovata fra gli script della pagina: se due script dichiarano lo stesso nome vince l'ultima dichiarazione nell'ordine del documento;<br>- le funzioni che chiama, a un livello;<br>- per ognuna, le condizioni degli `if` con la riga e le costanti che usa, risolte su tutti gli script della pagina: `var`, `let` o `const` di primo livello con un numero o una stringa, i booleani esclusi.<br>**`extraction-report.json`** (DP04b-8) | spec §4.2, riga della fase 4: `fe/screens.json`, `navigation.json` + `.graphml`, `fields.csv`, `validation-rules.json`; i file del runtime (`aria/`, `tokens.json`) non si producono *(Emendata in corso d'opera: `read_error`, `screen` e la chiave `#2` sono aggiunte della Parte 1; nelle voci di `validation-rules.json` `path` è `@<repo>/<percorso>`, mentre in `screens.json` è il percorso nel repo.)* |
| DP04b-8 | **`fe/extraction-report.json`**: `schema_version`, `files` (per lingua letta), `screens`, `functions`, `edges` (intero: le righe di dati di `frontend.edges.csv`, contratti §4), `navigates`, `consumes`, `self_links`, `external_links`, `unresolved_calls`, `partial_parse` (per motivo), `language_inventory_only` (per estensione senza punto), `unresolved_handlers` (i form con un `onsubmit` che chiama una funzione che nessuno script letto della pagina dichiara), `not_produced` = `["as-is/fe/aria/", "as-is/fe/tokens.json"]` e `runtime_layer` = `"not run: static analysis only"` | contratti §4 (campo `edges`); la scelta «solo statico» va dichiarata nel file, non taciuta *(Emendata in corso d'opera: il report ha quindici chiavi, con `unresolved_handlers`; `unresolved_calls` conta le righe `unresolved-call` della frontiera, una per nodo ed evidenza, mentre `self_links` ed `external_links` contano le occorrenze.)* |
| DP04b-9 | **Strati e gate.** L'ordine è: gate, poi impostazioni, poi strati, tutto prima di scrivere.<br>**Strato `scan`:** se mancano i suoi due file, `ScanEnvironmentError` («the scan layer of the graph is missing: run `scan` first») ed exit 2.<br>**Lettura degli strati:** con `graph.read_layer`; un file malformato dà `ScanRefused` ed exit 1. Lo strato `backend` è facoltativo (DP04b-5).<br>**Scrittura, solo alla fine:** lo strato `frontend` (nodi, archi, frontiera), i file di `as-is/fe/`, il grafo unito (`graph.merge_layers`) e il manifest, con `extractor_versions["frontend-static"] = "1.0"`. Gate e impostazioni come `scan` | stesso schema dei comandi della fase 3 e della fase 6 |
| DP04b-10 | **Golden `phase4/`**: le uscite di `frontend-extract` sul progetto «dopo la fase 3» (`post_phase3`). Lo rigenera `regen_golden_frontend.py`, sul modello di `regen_golden_capabilities.py`, con l'elenco esplicito `PHASE4_FILES` dei 11 file e le righe `pending-human-review` in `REVIEW.md` | contratti §9 |
| DP04b-11 | **Il filtro di `render_rules` (Parte 2, commit `core:`).** Le regole del client portano `behavior.phase = "frontend"` (lo schema lascia `behavior` libero). `bridge.render_rules` salta i claim il cui `behavior.phase` è una stringa diversa da `"backend"`; un claim senza `phase` resta della fase 3.<br>**Test:** un claim con `behavior.phase = "frontend"` non compare in `be/rules.jsonl`; i golden della fase 3 non cambiano (i 100 claim del pilota non hanno `phase`).<br>La fase 6 continua a prendere ogni regola (`capabilities.rule_claims`), quindi le regole del client diventano nodi `RULE:` | contratti §5: «una seconda fase che vuole scrivere regole aggiunge prima un filtro per fase a `render_rules`»; il campo nel `behavior` evita di toccare lo schema del claim *(Emendata in corso d'opera: «regola del server» è un solo predicato, `bridge_frontend.is_server_rule`: un claim `design-recovery` con `behavior.given` stringa, non smentito, con `behavior.phase` assente, non stringa o `backend`; lo usano `frontend-prepare` e `frontend-ingest`. L'`apply` della fase 4 non riscrive `be/rules.jsonl`, che si aggiorna al prossimo render della fase 3. Il commit `core:` è il Task 9, che si esegue dopo i Task 10-14 e quando Davide dà il consenso. Le regole del client non hanno un file reso: si leggono dal ledger (`behavior.phase = "frontend"`) o come nodi `RULE:`. Finché il Task 9 non c'è, ogni render della fase 3 scrive anche le regole del client in `be/rules.jsonl`: le frasi della skill e dell'estratto che dicono il contrario valgono dal Task 9.)* |
| DP04b-12 | **Claim della Parte 2.** Id `AS-<AREA>-NNN` con l'area del modulo come la fase 3 (`bridge._area`; sul demo `AS-WEBAPP-NNN`). `scope` = `{repos, modules, screens}`, con `screens` = gli id delle schermate senza `SC:` (`@of-legacy/fe/webapp/ordini.jsp`, come `scope.jobs` porta l'id del job senza prefisso).<br>**Regola del client:** `kind: design-recovery`, `status: inferred`, `statement` EARS, `behavior` = `{given, when, then, phase: "frontend"}`.<br>**Stato di una schermata:** `design-recovery`, `inferred`, senza `behavior`, `scope.screens` con una sola schermata, `statement` = `"<nome>: <descrizione>"`. Valgono le regole del nome e della descrizione della fase 6; il nome si salva come `' '.join(name.split())`. `screens.json` elenca sotto `states`, per ogni schermata, gli stati non smentiti in ordine di id (`{claim, name, description}`). Li rende una sola funzione, usata sia da `frontend-extract` sia dal renderer dopo `apply`.<br>**Gruppo in contraddizione:**<br>- La regola del client nasce con `conflict_group = cg#<slug>`. Se una regola del server indicata in `conflicts_with` è già in un gruppo, la regola del client entra in quel gruppo. Altrimenti lo slug è quello del modello: `^[a-z0-9][a-z0-9-]*$` con `fullmatch`, al più 40 caratteri, non già usato nel ledger.<br>- Ogni regola del server del gruppo che non ne fa già parte riceve una proposta `revise` che aggiunge il `conflict_group`, una sola per regola e per run.<br>- Un membro rifiutato toglie solo sé stesso; se non resta nessun membro del server, la regola del client nasce senza gruppo.<br>**Giudizi:** come la fase 6, con `refuted` che vince sempre | contratti §5 e §7; spec §4.1 (`conflict_group`: l'LLM propone, l'operatore conferma con `apply`) *(Emendata in corso d'opera: i giudizi usano la stessa funzione della fase 6, `bridge_capabilities.verdict_revision` con i parametri `scope_of` e `judges`, con lo scope lasciato com'è. Se i membri di `conflicts_with` sono in gruppi diversi, la regola del client entra nel primo, nell'ordine di `conflicts_with`, e gli altri si scartano con una riga. Uno stato già nominato per la stessa schermata non nasce due volte, ma solo fra gli stati non smentiti; lo stesso vale per una regola del client con lo stesso `statement` (spazi ridotti, senza distinguere le maiuscole) e le stesse schermate di una regola viva della fase 4 nel ledger (`already in the ledger as <id>`). `scope.screens` manca se la slice non ha schermate, e lo slug è obbligatorio se `conflicts_with` non è vuoto. `frontend-ingest` esce con 1 se il risultato aveva regole o stati e nessuna proposta. Il renderer dopo `apply` registra nel manifest `prompt_versions["frontend-rules"]` se il ledger ha un claim della fase (una regola del client o uno stato) e `card_hashes` solo se ha uno stato. `apply` non impedisce un gruppo accettato a metà (un controllo sarebbe della corsia A): resta il gate della skill. Il testo completo sta nell'estratto, DP04b-12.)* |
| DP04b-13 | **Payload della Parte 2**, uno per slice comprata che contiene pagine o script. Le **schermate che una slice raggiunge** sono le sue pagine più le pagine, di qualunque slice, che includono uno dei suoi script (i `<script src>` risolti, `LayerResult.includes`): `args.json` le elenca in `screens`, e l'ingest le accetta in `rule.screens` e in `state.screen`. Il payload ha tre blocchi e, fuori dal payload, i claim dichiarati:<br>1. I file JSP, HTML e JS della slice. Sono le sole `sources` citabili: la regola del client cita solo il client, e lega le regole del server attraverso `conflicts_with`.<br>2. Le voci di `validation-rules.json` delle schermate raggiunte, con condizioni e costanti solo delle funzioni che stanno in un file della slice: una funzione di un file fuori dalla slice compare con il solo `id` e la nota `"outside the bought slices"`, senza condizioni né costanti.<br>3. Le regole del server, come testo del ledger (id, statement, given/when/then). Sono quelle dei moduli Java che le schermate raggiunte importano: archi `IMPORTS` della fase 1 verso file Java, poi le regole non smentite, senza `behavior.phase`, con un fatto su un file di quei moduli. Sul demo sono 80, e il test lo fissa.<br>4. Fuori dal payload, i claim dichiarati che toccano la slice. Il filtro è come R04d-4: `kind: declared`, `topic` fra `architecture`, `risk` e `history`, `status` fra `declared`, `confirmed` e `refuted`, con `scope.screens` o `scope.endpoints` non vuoti e senza `scope.interfaces` né `scope.jobs` (contratti §7). L'abbinamento è deterministico:<br>- una voce di `scope.screens` tocca una schermata se è uguale al suo id con o senza `SC:`, o al suo `path`, o al nome del file (senza distinguere maiuscole);<br>- una voce di `scope.endpoints` tocca un `EP:` consumato se è uguale al suo id, con o senza `EP:`.<br>Tutto passa da `egress.build_payload`, e il testo del ledger con la copia di `_guarded_declared` (DP04b-14). Un agente per slice: una stima propria, come la fase 6 | invariante 3; sul demo `ordini.jsp` importa `OrderService.java`, quindi arrivano al modello 80 regole (33 di ordini e 47 di fatturazione) accanto a `ordine.js`; le quattro che contano per la trappola T-FE-01 contro T-BE-03 sono AS-ORDINI-003, -004, -010 e -011 *(Emendata in corso d'opera: «regola del server» è un claim con `behavior.phase` assente o `backend` (DP04b-11); le voci di `validation-rules.json` entrano con le costanti come mappa nome → valore e le condizioni redatte come codice JavaScript; le pagine `html` vanno al filtro come `jsp`; i due blocchi di contesto non si citano e `frontend-ingest` rifiuta una citazione fuori da `sources`; la stima ha un agente per slice. Il filtro non legge tre tag che nominano un segreto (`<c:set var="dbPassword" value="…">`, `<jsp:setProperty property="password" value="…">`, `<meta name="api-key" content="…">`): finché la corsia A non li copre, `frontend-prepare` ne redige il valore prima di `build_payload` e conta la redazione. `frontend-prepare` stampa per ogni slice le regole del server inviate e un avviso se una slice con form non ne riceve nessuna, perché arrivano solo per gli `IMPORTS` da JSP a Java. Il testo completo sta nell'estratto, DP04b-13.)* |
| DP04b-14 | **Nomi degli helper di `bridge_common` (Parte 2).** Il piano 04a (Task 15) rinomina alcuni helper privati, e oggi non è atterrato. Prima del Task 10 l'orchestratore guarda che cosa esporta `bridge_common` su `feat/context-phase`: se ci sono i nomi pubblici, si importano quelli, altrimenti i privati. `_guarded_declared` si copia in `bridge_frontend.py`, con il prompt `frontend-rules:declared` e un test di parità come quello della fase 6 | la fase 6 importa già quei privati: un rename della corsia A deve rompere in modo visibile, non in silenzio *(Emendata in corso d'opera: gli helper di `bridge_common` non erano stati rinominati all'ultimo controllo (2026-12-30, `e1e095a`), quindi si importano i privati `_text`, `_confidence`, `_list_of`; con `bridge._sources_of`, che il piano non elencava, accanto a `bridge._area` e `bridge._selected_slices`, più `render_slices._fixed` e `bridge_capabilities._shown`; con la difesa sui tag si aggiungono `egress._SECRET_KEYWORD`, `_MIN_SECRET_LENGTH`, `_append_log` e `_utc_stamp`, e `bridge_capabilities._encodable` e `_clean`, che dalla fase 6 la fase 4 importa. La logica dei verdetti non si copia: `frontend-ingest` chiama `bridge_capabilities.verdict_revision`, `check_name` e `checked_facts` della fase 6, e lo stesso `is_server_rule` serve a `prepare` e a `ingest`; solo `_guarded_declared` si copia. Il testo completo sta nell'estratto, DP04b-14 e R04b-T3.)* |

## Review Focus

1. **Navigazione del demo** (trappole T-FE-02, 02b, 02c). Sono esattamente 11 archi con riga e tipo:
   - `menu` verso `ordini`, `fatture` e `clienti-admin`;
   - `ordini` verso `menu` e `ordine-dettaglio`;
   - `ordine-dettaglio` verso `menu`, `ordini` (evidenza L32, `redirect`) e `fatture`;
   - `fatture` verso `menu` e `ordine-dettaglio`;
   - `clienti-admin` verso `menu`.

   Nessun arco dalla pagina a sé stessa: `self_links` vale 9. Test: `test_demo_navigation_has_the_trap_path` (Task 6).
2. **Un link dentro un commento** HTML o JSP non dà arco, anche in una pagina `html`. Test: `test_commented_link_is_not_navigation` (Task 2).
3. **Le costanti della trappola T-FE-01** sono in `validation-rules.json`:
   - `MAX_QTA_RIGA = 9999` sotto `quantitaOk`, raggiunta da `controllaOrdine`;
   - `LUNGHEZZA_PIVA = 11` e `LUNGHEZZA_PIVA_ESTESA = 16` sotto `partitaIvaOk`, raggiunta da `controllaCliente`.

   Test: `test_demo_validation_rules_carry_the_client_limits` (Task 6).
4. **Una chiamata HTTP senza endpoint** va in frontiera come `unresolved-call`, mai come arco pendente. Test: `test_unmatched_client_call_goes_to_the_frontier` (Task 4).
5. **Il filtro di `render_rules`**: una regola del client non finisce in `be/rules.jsonl`. Test: `test_render_rules_skips_rules_of_another_phase` (Task 9).
6. **Gruppo in contraddizione sul demo** (Parte 2): con un risultato sintetico, dopo `apply` la regola del client su 9999 e le regole del server AS-ORDINI-011 e AS-ORDINI-004 sono nello stesso `cg#…`. Test: `test_flow_puts_each_client_rule_in_a_group_with_its_server_rule` (Task 12). *(Emendato in corso d'opera: la regola sul 9999 con AS-ORDINI-011 e quella sulla partita IVA con AS-ORDINI-004 stanno ciascuna nel suo `cg#`, `cg#quantity-limit` e `cg#vat-length`: il gruppo lo propone il modello per ogni contraddizione, e una sola regola del client con `conflicts_with` su tutte e due le metterebbe insieme.)*

---

## Parte 1 — deterministica

### Task 1: Scheletro

**Files:**
- Create (con il generatore): `plugins/sdlc-suite/skills/sdlc-asis-frontend/SKILL.md`, `plugins/sdlc-suite/templates/asis/phases/frontend.json`, `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py`

- [ ] **Step 1:** dalla radice del plugin, `python scripts/new-asis-skill.py frontend`. Controlla che scriva solo i tre file:
  - `SKILL.md`, con il blocco «Contesto as-is» iniettato;
  - il contratto, con `commands: ["validate"]`, `work_dir: as-is/.work/frontend/` e `graph_layer: frontend`;
  - `cli_frontend.py`, con `register` che restituisce `{}`.
- [ ] **Step 2: Verifica** — devono essere verdi:
  - `test_ctx_asis_skills.py`, `test_ctx_phase_contracts.py` e `test_ctx_new_asis_skill.py`;
  - `python scripts/inject-asis-common.py --check`, con tutte le righe `INVARIATO` (diventano 18);
  - la suite completa.
- [ ] **Step 3: Commit** — `feat(sdlc-asis): scheletro della fase 4 (frontend)`

### Task 2: Lettore delle pagine (`fe_markup.py`)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_markup.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_markup.py`

**Interfaces:**
- **Come legge.** Il lettore non maschera tutto il file con `lexing.mask(text, "jsp")`, che svuota i valori degli attributi e scambia un apostrofo nel testo HTML per un letterale. Ha un tokenizer proprio:
  - toglie i commenti `<%-- --%>` e `<!-- -->` con espressioni regolari, conservando le righe, come `importgraph._blank`;
  - legge tag e attributi dal testo grezzo, saltando i `<% %>` dentro i valori;
  - usa `lexing.mask(code, "java")` solo sul codice degli scriptlet (per `sendRedirect`, `sendError` e le loro condizioni).

  Le pagine `html` passano dallo stesso tokenizer.
- **Produces** (dataclass congelate):
  - `Page(title, forms, links, scripts, inline_scripts, fields, errors)`;
  - `Form(key, name, action, method, onsubmit, line)`, con `key` = `name` oppure `form@L<riga>`;
  - `Link(target, kind, method, line, offset)`, con `kind` fra `href`, `action`, `redirect` e `forward`, e `method` = `GET` per `href`, il metodo del form (`GET` se manca) per `action`, `None` per `redirect` e `forward`. `Page.links` è ordinata per `(line, offset)`;
  - `ScriptRef(src, line)`;
  - `Field(form, name, type, required, maxlength, pattern, line)`;
  - `InlineScript(text, first_line)`, con `first_line` = la riga del primo carattere del testo, cioè la riga in cui finisce il tag `<script>`;
  - `ErrorResponse(status, condition, line)`;
  - `PageParseError(ValueError)`, sollevata se un tag o uno scriptlet non si chiude;
  - `read_page(text: str, language: str) -> Page`, per `jsp` e `html`.

- [ ] **Step 1: Test che falliscono.** Testi in memoria, più la lettura dei cinque JSP del demo in sola lettura:

```python
def test_reads_title_forms_and_links(): ...
def test_commented_link_is_not_navigation(): ...        # <!-- <a href="x.jsp"> --> e <%-- ... --%>, language jsp e html
def test_scriptlet_inside_an_attribute_does_not_cut_the_tag(): ...   # href="dettaglio.jsp?id=<%= o.getId() %>"
def test_dynamic_field_name_and_title_become_patterns(): ...     # name="art_<%= i %>" -> "art_*"; <title><%= x %></title> -> "*"
def test_unnamed_form_has_a_line_key(): ...                # form@L<riga>
def test_required_maxlength_pattern_are_read(): ...        # in memoria: il demo non li ha
def test_redirect_and_forward_are_links(): ...           # response.sendRedirect("ordini.jsp"), <jsp:forward page=...>
def test_send_error_keeps_status_and_condition(): ...    # if (!"ADMIN".equals(ruolo)) { response.sendError(...FORBIDDEN) }
def test_inline_script_keeps_its_first_line(): ...
def test_apostrophe_in_html_text_does_not_hide_the_rest_of_the_line(): ...   # come menu.jsp:67, ordini.jsp:160
def test_unclosed_tag_raises_page_parse_error(): ...
def test_demo_pages(): ...   # 5 titoli (uno con *), 8 form (4 senza nome, tutti in fatture.jsp), 22 link (13 href, 8 action, 1 redirect), 6 sendError (5 x 401, 1 x 403 a clienti-admin.jsp:34), 7 script src, 0 script inline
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
- **Consumes:** `lexing.mask` e l'helper privato `lexing._template_end`.
- **Produces:**
  - `Constant(name, value, line)`, con `value` intero, decimale o stringa; i booleani sono esclusi;
  - `Function(name, arity, line, end_line, calls, conditions, constants_used, identifiers)`, con `calls`, `constants_used` e `identifiers` come tuple ordinate di nomi (`identifiers` sono tutti i nomi che il corpo legge, per risolvere le costanti dichiarate da un altro script della pagina);
  - `Condition(text, line)`;
  - `HttpCall(method, url, line, function, arity)`: `method` è `None` se non è letterale, `url` è `None` se non è letterale, `function` e `arity` sono il nome e l'arità della funzione che la contiene (insieme, l'id del suo nodo), oppure `None` al primo livello;
  - `Script(functions, constants, http_calls)`;
  - `ScriptParseError(ValueError)`, se parentesi, graffe o stringhe non si chiudono; mai un `IndexError`;
  - `read_script(text: str, first_line: int = 1) -> Script`; il corpo di un blocco `<script>` arriva da `read_page` con una corsa di caratteri NUL al posto di ogni elemento JSP (un parametro `from_page`, che la Parte 1 ha avuto per un tempo, è stato tolto nella revisione finale);
  - `handler_function(attribute: str) -> str | None`, che dal testo grezzo di un gestore estrae il nome della funzione chiamata (per esempio `return controllaOrdine(this)` → `controllaOrdine`).
- **Come legge.** Su `lexing.mask(text, "javascript")`, più un passaggio proprio per i letterali regex, prima di contare parentesi e graffe: una `/` dopo `( , = : [ ! & | ? { } ;` o dopo `return` apre una regex.

- [ ] **Step 1: Test che falliscono:**

```python
def test_top_level_functions_with_arity_and_lines(): ...   # function f(a, b) e var g = function(x)
def test_nested_functions_are_not_nodes(): ...
def test_duplicate_function_keeps_the_first(): ...
def test_constants_are_resolved_and_booleans_skipped(): ...   # var MAX_QTA_RIGA = 9999; var NOME = "x"; var flag = false
def test_conditions_and_calls_of_a_function(): ...
def test_http_calls_with_literal_and_variable_urls(): ... # fetch("/api/x"), xhr.open("POST", url), al primo livello e in funzione
def test_handler_function_from_an_attribute(): ...        # anche con un'espressione JSP nel testo (fatture.jsp:107)
def test_regex_literal_with_a_quote_or_a_brace(): ...     # /['{]/ non rompe il conteggio
def test_unclosed_body_raises_script_parse_error(): ...
def test_demo_scripts(): ...   # 15 funzioni in comune.js, 12 in ordine.js; partitaIvaOk/1 righe 24-32; costanti: 4 in comune.js, 4 in ordine.js (MAX_QTA_RIGA 9999, LUNGHEZZA_PIVA 11, LUNGHEZZA_PIVA_ESTESA 16, RIGHE_FORM_ORDINE 5); 0 chiamate HTTP
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): lettore degli script della fase 4`

### Task 4: Nodi, archi e frontiera (`fe_graph.py`)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_graph.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_graph.py`

**Interfaces:**
- **Consumes:** `fe_markup`, `fe_script`, `graph.Node`, `graph.Edge`, `graph.evidence_ref`, `graph.file_node_id`, `inventory._lines_of_code`.
- **Produces:**
  - `FRONTEND_ONLY_EXTENSIONS` e `STATIC_EXTENSIONS`;
  - `screen_id(repo, path)` e `function_id(repo, path, name, arity)`;
  - `resolve_target(page_path, target, find_page=None) -> str | None`, il percorso nel repo senza query né frammento, oppure `None` per i bersagli esterni, statici o con un'espressione nel percorso; per un bersaglio che comincia con un'espressione (`*/x.jsp`) dà la pagina che `find_page` trova per il percorso assoluto, e `None` senza `find_page`;
  - `scripts_of(page_file, files_by_path) -> list[FrontendFile]`, gli script inclusi da una pagina, risolti;
  - `FrontendFile(repo, path, language, text, page: Page | None, scripts: tuple[Script, ...], error: str | None)`: `scripts` contiene lo script del file `.js`, oppure i blocchi inline della pagina in ordine; `read_frontend_file(repo, path, language, text)` è l'unico punto dove un testo diventa un `FrontendFile`, e tiene come `error` ciò che i due lettori rifiutano;
  - `build_layer(files: list[FrontendFile], endpoints: list[graph.Node]) -> LayerResult`;
  - `LayerResult(nodes, edges, frontier, links, counts, includes)`: `frontier` sono righe `(node, reason, evidence)` ordinate e uniche; `links` sono tuple `(src, dst, kind, line)` per `navigation.json`; `counts` per il report; `includes` porta, per ogni pagina che include script, i `(repo, path)` degli script risolti, perché nessuno li risolva due volte;
  - `match_endpoint(method, url, endpoints, *, rooted=False) -> tuple[str, str] | None`, cioè l'id `EP:` e la confidence (`rooted` è vero per un URL a cui è già stata tolta l'espressione iniziale: ogni corrispondenza vale `0.6`).

- [ ] **Step 1: Test che falliscono:**

```python
def test_screens_and_functions_become_nodes_with_repo_path_and_loc(): ...   # loc della SC: = loc della F: della fase 1
def test_links_resolve_relative_to_the_page(): ...
def test_external_and_static_targets_are_counted_not_edges(): ...
def test_self_link_gives_no_edge_and_is_counted(): ...
def test_link_with_an_expression_in_the_path_goes_to_the_frontier(): ...
def test_one_edge_per_pair_with_the_first_evidence(): ...
def test_client_call_matches_a_backend_endpoint(): ...       # 0.9 diretto, 0.6 senza context root, {id}, ANY, spareggi, * mai
def test_unmatched_client_call_goes_to_the_frontier(): ...   # unresolved-call, nodo M:@ o F:
def test_top_level_script_call_is_consumed_by_every_including_page(): ...
def test_unreadable_languages_go_to_the_frontier(): ...      # typescript, .vue, .jspf -> language-inventory-only:<lingua>
def test_partial_parse_goes_to_the_frontier(): ...           # read_text None, PageParseError, ScriptParseError
def test_frontier_rows_are_sorted_and_unique(): ...
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** (DP04b-2..6).
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): strato frontend del grafo, con frontiera`

### Task 5: File di `as-is/fe/` e comando `frontend-extract`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/fe_outputs.py`, `plugins/sdlc-suite/scripts/tests/context/phase4_helpers.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py`; `plugins/sdlc-suite/templates/asis/phases/frontend.json` (**solo** `entry` ed `exit`, `commands` resta `["validate"]`). `entry` = `as-is/discovery/landscape.yaml`, `as-is/inventory.jsonl`, `as-is/graph/layers/scan.nodes.csv`, `as-is/graph/layers/scan.edges.csv`; `exit` = i sei file di `as-is/fe/`, i tre file dello strato `frontend`, `as-is/graph/nodes.csv`, `as-is/graph/edges.csv` e `as-is/manifest.json`. Tutti i percorsi sono scritti per esteso.
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_fe_outputs.py`, `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_extract.py`

**Interfaces:**
- **Produces, in `fe_outputs.py`:**
  - `screens_document`, `navigation_document`, `navigation_graphml`, `fields_rows`, `validation_document` e `report_document` (DP04b-7, DP04b-8);
  - `extract(project_root, *, sdlc_local=None, checkouts_dir=None) -> ExtractRun`, con `written`, `warnings` e `summary` (DP04b-9);
  - `EXTRACTOR = "frontend-static"`, `EXTRACTOR_VERSION = "1.0"`, i percorsi delle uscite, `FRONTIER_HEADER = "node,reason,evidence\n"`.

  `fe_outputs` usa `fe_graph.resolve_target`, `LayerResult.links` e `LayerResult.includes`; per risolvere gli script e i collegamenti con un'espressione all'inizio come `build_layer` importa i privati `_script_file`, `_ScriptIndex` e `_PageIndex` di `fe_graph`, e per leggere un repo ha `frontend_files(snapshot, repo, rows)`.
- **Produces, in `cli_frontend.py`:** `frontend-extract <project_root> [--sdlc-local PATH] [--checkouts-dir DIR]`.
  - **Righe stampate:** `wrote <path>` per file, un riepilogo su una riga, `warning: …` su stderr.
  - **Exit:** 0 fatto; 1 rifiutato (gate, impostazione, strato malformato); 2 argomenti sbagliati, `project_root` che non è una cartella, strato `scan` o checkout mancanti.
  - **Docstring del modulo:** sul modello di `cli_capabilities.py`.
- **`phase4_helpers.py`:** importa `copy_project` e `run_cli` da `phase6_helpers`, e aggiunge `extracted_copy(post_phase3, dest)` (copia e lancia `frontend-extract`) e i lettori dei file di `fe/` che servono al Task 6.

- [ ] **Step 1: Test che falliscono.** Unità sui documenti: chiavi e righe ordinate, graphml stabile, `art_*` in `fields.csv`, chiave `form@L<riga>` per i form di `fatture.jsp`, report con `edges` = righe degli archi, `states` vuota. Poi il comando sul demo:

```python
def test_extract_writes_the_layer_the_files_and_the_report(post_phase3_project, tmp_path): ...
def test_extract_is_byte_stable(post_phase3_project, tmp_path): ...        # due lanci, stessi byte
def test_extract_without_the_scan_layer_exits_2_and_writes_nothing(post_phase3_project, tmp_path): ...   # copia senza i due file dello strato scan
def test_extract_without_the_backend_layer_warns(post_phase3_project, tmp_path): ...
def test_extract_refuses_a_malformed_layer_and_writes_nothing(post_phase3_project, tmp_path): ...
def test_every_file_of_the_extract_is_in_the_contract(post_phase3_project, tmp_path): ...
def test_every_exit_of_frontend_exists_after_the_extract(post_phase3_project, tmp_path): ...
def test_validate_is_ok_after_the_extract(post_phase3_project, tmp_path): ...
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — i file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-extract, file della fase 4 e report`

### Task 6: Le trappole del demo e la fase 6 con lo strato frontend

**Files:**
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_demo.py`

- [ ] **Step 1: Test.** Caratterizzazione sul demo, dopo `frontend-extract`. Ogni asserzione resta su ciò che i file portano:

```python
def test_demo_navigation_has_the_trap_path(...): ...           # T-FE-02, 02b, 02c: esattamente gli 11 archi (src, dst, riga, tipo) del Review Focus; self_links 9
def test_demo_admin_page_has_a_403_guard_in_the_page(...): ...  # T-FE-03: sendError 403 con la condizione su ruolo, riga 34
def test_demo_validation_rules_carry_the_client_limits(...): ...  # T-FE-01
def test_demo_report_counts(...): ...   # screens 5, functions 27, navigates 11, consumes 0, edges 11, unresolved_calls 0
def test_demo_frontier_has_only_the_header(...): ...
def test_capabilities_build_after_the_extract(...): ...        # la fase 6 legge lo strato frontend ed esce 0
```

- [ ] **Step 2: Verifica.** I test passano; se uno non passa per un difetto del codice dei Task 2-5, si corregge lì e si riporta.
- [ ] **Step 3: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 4: Commit** — `test(dataset): trappole del frontend del demo e fase 6 con lo strato frontend`

### Task 7: Skill e comandi della Parte 1

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-asis-frontend/SKILL.md`, `plugins/sdlc-suite/templates/asis/phases/frontend.json` (`commands` = `["validate", "frontend-extract"]`, nello stesso commit)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_skill.py`

- [ ] **Step 1: Test che falliscono.** La skill deve dire:
  - `frontend-extract` con le sue opzioni;
  - che l'analisi è solo statica, e che `aria/` e `tokens.json` non si producono;
  - le uscite di DP04b-7 e il report;
  - che cosa va in frontiera: `unresolved-call`, `language-inventory-only:<lingua>` e `partial-parse`;
  - nei Prerequisiti, exit 2 senza strato `scan` o senza checkout `ok`, ed exit 1 per gate e impostazioni.

  Inoltre:
  - il contratto elenca `validate` e `frontend-extract`;
  - i check strutturali di `ctx_helpers` passano.

  Per `check_apply_reject_all`, l'ultimo dei Passi spiega che la metà con il modello (`frontend-prepare`, `frontend-ingest`, `apply`) non è ancora disponibile. Dice anche che, quando lo sarà, `apply` offrirà `--accept none` e che ogni rifiuto lascia la sua riga. Il passo è vero e non cita comandi che non esistono.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi** in frasi italiane piene, sotto le 400 righe, con il blocco «Contesto as-is» identico.
- [ ] **Step 4: Verifica** — il test della skill, `test_ctx_asis_skills.py`, `test_ctx_phase_contracts.py`, `inject-asis-common.py --check` e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): skill della fase 4, parte deterministica`

### Task 8: Golden `phase4/` e documenti della Parte 1

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_frontend.py` e `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase4/**`. Lo script ha `PHASE4_FILES`, l'elenco esplicito degli 11 percorsi relativi ad `as-is/`, come il 04d con i suoi file:
  - `fe/screens.json`, `fe/navigation.json`, `fe/navigation.graphml`, `fe/fields.csv`, `fe/validation-rules.json`, `fe/extraction-report.json`;
  - `graph/layers/frontend.nodes.csv`, `frontend.edges.csv`, `frontend.frontier.csv`;
  - `graph/nodes.csv` e `graph/edges.csv`.

  Ha anche `PHASE4_PREFIX = "phase4/"` e `update_review`, che accoda le righe mancanti.
- Modify:
  - `expected/golden/REVIEW.md`: righe nuove `pending-human-review`, in coda;
  - il README del demo: solo la propria riga;
  - `docs/superpowers/plans/2026-12-19-context-00-indice.md`: solo la riga 04b, a 8 celle;
  - `docs/superpowers/context-decisioni-vincolanti.md`: sezione nuova `## <n>. Piano 04b (corsia B)`, con `n` = primo numero libero al momento del commit (oggi 7), da rinumerare al rebase. La sezione contiene solo le regole che vincolano chi legge l'uscita della fase (DP04b-2..9, compresa la regola del salto per `(repo, path)` per il piano 05, che è DP04b-6, e la riga `R04b-T3` sugli helper privati della corsia A), in frasi piene, con le parole spiegate una volta.
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_golden.py`

- [ ] **Step 1: Test che falliscono:** ogni file di `phase4/` è uguale a una rigenerazione fresca; ogni file ha la sua riga in `REVIEW.md`.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Rigenera e scrivi.**
  - Rigenera con `python examples/ordini-fatturazione-brownfield/regen_golden_frontend.py` dalla radice del plugin.
  - Scrivi i documenti e la sezione dell'estratto.
  - Nella colonna «Stato» della riga 04b dell'indice scrivi solo fatti già veri: «Parte 1 eseguita il <data>».
- [ ] **Step 4: Verifica** — i test e la suite completa verdi; `git diff --stat` mostra solo file della corsia B.
- [ ] **Step 5: Commit** — `test(dataset): golden della fase 4 (frontend), documenti della parte deterministica`

---

## Parte 2 — metà con il modello (solo con i cancelli di DP04b-1 aperti)

### Task 9: `core:` — filtro per fase in `bridge.render_rules`

**Files:**
- Modify (corsia A, con il consenso): `plugins/sdlc-suite/scripts/sdlc_asis/bridge.py` (`render_rules` e la sua docstring)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge_render_rules_phase.py` (file nuovo)

- [ ] **Step 1: Test che fallisce** — `test_render_rules_skips_rules_of_another_phase`: un claim con `behavior.phase = "frontend"` non compare in `be/rules.jsonl`; uno con `behavior.phase = "backend"` o senza `phase` sì.
- [ ] **Step 2: Verifica che fallisce.**
- [ ] **Step 3: Implementa** DP04b-11: una condizione in più nel filtro, con la docstring aggiornata. Il file è CRLF nel working tree.
- [ ] **Step 4: Verifica** — il test, i golden `phase3/` e `phase3-llm/` invariati, la suite completa verde.
- [ ] **Step 5: Commit a sé** — `core: fix(sdlc-asis): render_rules prende solo le regole della fase 3`, con nel corpo la riga `Consenso: Davide, <data>`. Con lo stesso consenso, un commit `core: docs(context)` aggiunge una frase ai contratti §5: il filtro esiste, e la seconda fase che scrive regole mette `behavior.phase`.

### Task 10: `frontend-prepare` (`bridge_frontend.py`, prima metà)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_frontend.py`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_prepare.py`

**Interfaces:**
- **Consumes:**
  - da `bridge_common`: `PhaseBridge`, `read_args`, `log_cost` e gli helper di DP04b-14;
  - da `egress`: `build_payload` e `PayloadSource`;
  - da `bridge`: `_selected_slices` e `_area`;
  - da `fe_outputs`: le voci di `validation-rules.json`;
  - lo strato `scan` (`IMPORTS`).
- **Produces:**
  - `FRONTEND`, un `PhaseBridge` con i nove campi: `phase="frontend"`, `work_dir="as-is/.work/frontend/"`, `prompt_name="frontend-rules"`, `prompt_version="1.0"`, `rules_path="as-is/fe/validation-rules.json"`, `extractor="regex+llm"`, `extractor_version="1.0"`, `method="static-read"`, `area_of=bridge._area`;
  - `prepare(project_root, *, slices=None, sdlc_local=None, checkouts_dir=None, now=None) -> PrepareRun`, con gli stessi argomenti di `bridge.prepare` (DP04b-13). Scrive `args.json` con `prompt_version`, `language`, `slices[{slice, payload_path, payload_sha256, sources, screens, server_rules}]`, `declared[{id, statement, slices}]`, `skipped[{slice, reason}]` ed `estimates`. La stima è propria (`_estimate_lines`, un agente per slice), come la fase 6.

- [ ] **Step 1: Test che falliscono.** Sul demo, con la slice `of-legacy:fe/webapp` comprata con `--slices`:
  - il payload contiene i 7 file, e `sources` contiene solo quelli;
  - nel payload della slice ci sono le 80 regole del server, fra cui AS-ORDINI-003, -004, -010 e -011;
  - una slice senza pagine né script è saltata, con il motivo;
  - se il filtro egress blocca, non si scrive nessun file;
  - una tabella di dati in un JS sintetico è redatta dal limite (a) del 04a;
  - il claim dichiarato sintetico con `scope.screens` arriva al modello, mentre uno con `scope.interfaces` no;
  - la copia di `_guarded_declared` dà lo stesso testo dell'originale (test di parità);
  - la stima conta un agente per slice.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-prepare, payload delle slice del frontend`

### Task 11: `frontend-ingest` (`bridge_frontend_ingest.py`, seconda metà) *(Emendata in corso d'opera: il piano diceva `bridge_frontend.py`, che con l'ingest avrebbe superato le 800 righe; `bridge_frontend.ingest` e `IngestRun` si caricano da lì alla prima richiesta)*

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_frontend_ingest.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_frontend.py` (solo la riesportazione di `ingest` e `IngestRun`)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge_frontend.py`

**Interfaces:**
- **Consumes:** `bridge_common.check_citation`, `CitedSources` e gli helper di DP04b-14; `writer.Proposal`, `ProposalSet`, `write_proposals`, `revise`, `next_claim_id` e `make_fact`; le regole del nome e della descrizione della fase 6 (`bridge_capabilities`).
- **Produces:** `ingest(project_root, result_path, *, sdlc_local=None, checkouts_dir=None, now=None) -> IngestRun`, con `proposals_path`, `created`, `revised`, `rejected` e `rules_seen` (DP04b-12).
- **Chiavi del risultato del workflow:**
  - `rules[]`: `slice`, `screens`, `statement`, `given`, `when`, `then`, `confidence`, `citations[]`, `conflicts_with[]` (id di regole del server ricevute), `conflict_group` (lo slug);
  - `states[]`: `slice`, `screen`, `name`, `description`, `citations[]`;
  - `verdicts[]`: `claim_id`, `verdict`, `slice`, `citations[]`, `rationale`;
  - `meta_run.output_tokens`.

- [ ] **Step 1: Test che falliscono:**
  - una regola valida dà una proposta `create`, con `behavior.phase = "frontend"` e `scope.screens`;
  - una citazione fuori dalle sorgenti inviate è rifiutata, con la sua riga;
  - un `conflicts_with` verso regole del server inviate dà una `revise` per ogni regola, tutte con lo stesso `cg#…`;
  - se una regola del server è già in un gruppo, la regola del client entra in quel gruppo;
  - uno slug non valido o già usato è rifiutato;
  - se nessun membro del server sopravvive, la regola del client nasce senza gruppo;
  - uno stato con nome valido dà un claim senza `behavior`; un nome con due punti è rifiutato;
  - i verdetti seguono la fase 6 (`refuted` vince).
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — il file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): frontend-ingest, regole del client, gruppi, stati e giudizi`

### Task 12: Comandi, render dopo `apply` e flusso sul demo

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/cli_frontend.py`: handler `frontend-prepare` e `frontend-ingest`, più `RENDERERS["frontend"]`, che dopo `apply` riscrive `fe/screens.json` con gli stati (DP04b-12) e registra `prompt_versions["frontend-rules"]` se il ledger ha un claim della fase (una regola del client o uno stato) e `card_hashes["as-is/fe/screens.json"]` solo se ha un claim di stato. Il renderer non chiama `bridge.render_rules`: `be/rules.jsonl` si aggiorna al prossimo render della fase 3, e la skill lo dice. Il contratto non cambia qui.
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_flow.py`

- [ ] **Step 1: Test che falliscono.**
  - **Flusso:** `select` a cinque slice → `frontend-extract` → `frontend-prepare` → risultato sintetico con citazioni vere da `ordine.js` → `frontend-ingest` → `apply --accept all` → `validate` OK.
  - **Gruppo:** `test_flow_puts_each_client_rule_in_a_group_with_its_server_rule`.
  - **Stati:** gli stati nominati compaiono in `fe/screens.json`.
  - **Filtro:** dopo `bridge.render_rules`, `be/rules.jsonl` non contiene la regola del client. *(Emendata in corso d'opera: spostato nel Task 9, con il filtro. Senza il filtro l'asserzione non può passare: `test_ctx_frontend_flow.py` mostra solo che il render dopo `apply` non rende le regole del server.)*
  - **Rifiuto totale:** `apply --accept none` lascia una riga di rifiuto per ogni proposta.
  - **Uscita di `frontend-ingest`:** exit 1 se un risultato con regole non fa nascere nessuna proposta.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — i file di test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): comandi della metà con il modello della fase 4`

### Task 13: Workflow `sdlc-asis-frontend-rules.js`

**Files:**
- Create: `plugins/sdlc-suite/workflows/sdlc-asis-frontend-rules.js`
- Modify: `plugins/sdlc-suite/workflows/README.md` (solo la propria riga)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_frontend_workflow.py`

- [ ] **Step 1: Test che falliscono**, sul modello di `test_ctx_capabilities_workflow.py`:
  - `node scripts/workflow-harness.mjs check`;
  - prova a secco con risposte finte: un agente per slice, risultato con le chiavi del Task 11;
  - nessuna sottostringa vietata;
  - la riga del README.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi.** Il prompt è in italiano e chiede:
  - regole del client in EARS, con given/when/then e citazioni;
  - `conflicts_with` solo verso le regole del server ricevute;
  - stati delle schermate con un nome di almeno due parole;
  - giudizi sui claim dichiarati;
  - di non inventare mai citazioni.
- [ ] **Step 4: Verifica** — i test e la suite completa verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): workflow delle regole del frontend`

### Task 14: Skill completa, contratto, golden e documenti della Parte 2

**Files:**
- Modify:
  - `skills/sdlc-asis-frontend/SKILL.md`: i passi della metà con il modello, cioè `frontend-prepare`, il Workflow tool con `scriptPath`, `frontend-ingest` e `apply` con `--accept none` e «ogni rifiuto lascia la sua riga»; il gate umano sui gruppi, tutti i membri o nessuno; il fatto che `be/rules.jsonl` si aggiorna al prossimo render della fase 3;
  - `templates/asis/phases/frontend.json`, nello stesso commit: `commands` = `validate`, `frontend-extract`, `frontend-prepare`, `frontend-ingest`, `apply`; `gate: true`; `entry` aggiunge `as-is/slice-selection.json` e `as-is/claims.jsonl`; `exit` aggiunge `as-is/claims.jsonl`, `as-is/evidence.ndjson`, `as-is/decisions.md`, `as-is/egress-log.jsonl` e `as-is/cost-log.jsonl`;
  - `test_ctx_frontend_skill.py`, e i due test gemelli sul contratto;
  - `regen_golden_frontend.py` e `phase4/`, se il render cambia;
  - indice (riga 04b) ed estratto (sezione del 04b: DP04b-11..13). L'estratto dice anche che la fase 7 deve leggere `conflict_group` da ogni `kind` di claim.

- [ ] **Step 1: Test che falliscono:** sulla skill (il workflow esistente citato, le chiavi di `args.json`, il gate sui gruppi) e sul contratto.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Scrivi e rigenera.**
- [ ] **Step 4: Verifica** — i test, `inject-asis-common.py --check` e la suite completa verdi.
- [ ] **Step 5: Commit** — `docs(context): fase 4 completa, skill, golden e documenti della metà con il modello`

---

## Note per l'esecuzione (orchestratore)

- **Metodo:** `superpowers:subagent-driven-development`, con ogni sottoagente su `model: "sonnet"` esplicito. Il registro è `.superpowers/sdd/2026-12-30-context-04b-frontend/progress.md`; le decisioni in corsa si scrivono nella forma «Ruling: <cosa> — <perché> — <costo se sbagliata>».
- **Revisioni:** i task vanno in sequenza.
  - Due revisori per i Task 2-5 e 10-12, uno per i Task 1, 6-9, 13 e 14.
  - Revisione finale (tre revisori più lo smistatore dei minori, un verificatore per ogni rilievo grave) a fine Parte 1, se la Parte 1 atterra da sola, e a fine Parte 2.
  - Al più un'ondata di correzioni per ciascuna.
- **Cancelli della Parte 2 (DP04b-1, DP04b-14):** prima del Task 9 l'orchestratore controlla su `feat/context-phase` aggiornato:
  1. i segni dei Task 3-4 del 04a;
  2. i nomi esportati da `bridge_common`;
  3. il consenso di Davide, da chiedere all'utente.

  Se un cancello è chiuso, la Parte 1 atterra da sola e la Parte 2 aspetta.
- **Atterraggio:**
  - rebase su `feat/context-phase` aggiornato. La sezione dell'estratto prende il numero libero successivo; le righe della corsia A in `REVIEW.md` e nel README vengono prima delle nostre; un conflitto sulla riga 04b dell'indice si risolve tenendo entrambe le informazioni;
  - suite completa su 3.12 e su 3.11;
  - `git merge --ff-only`;
  - push. Se il terminale dà 403, lo fa l'utente da VS Code.

  Dopo l'atterraggio, un commit `docs(context)` completa la riga 04b dell'indice.
  - La Parte 2 non atterra senza il Task 9: le frasi della skill e dell'estratto sul filtro di `render_rules` (`be/rules.jsonl` non contiene le regole del client) sono vere solo dopo quel commit. *(Task 9 eseguito il 2026-12-31, dopo i Task 10-14, con il consenso di Davide: tre commit `core:` (filtro e test, contratti §5, docstring del modulo `bridge`) e un commit della fase 4 con l'asserzione nel test di flusso.)*
- **Da segnalare a Davide** (nessuna modifica nostra):
  - il rename degli helper privati di `bridge_common`, previsto dal Task 15 del piano 04a, romperebbe gli import di `bridge_capabilities.py` (righe 30-33), e quindi il registro di tutti i comandi;
  - il piano 04a prevede una sezione «6. Piano 04a» nell'estratto, ma la 6 è già del 04d;
  - `egress` non redige i segreti scritti nei tag JSTL/JSP (`<c:set var="dbPassword" value="…">`, `<jsp:setProperty property="password" value="…">`) né nei `<meta name="api-key" content="…">`, e i Task 3-4 del 04a non li coprono. Non copre nemmeno un token nella query di un URL (`?api_key=…`) né la parte di una password prima della `@` in un URL con credenziali. Finché non li copre, la fase 4 redige da sola i tre tag (`bridge_frontend.redact_tags`), e la difesa si toglie quando `egress` li copre;
  - `discovery_render` (`assessment.md`) elenca solo i gruppi dei claim `declared`: i gruppi nati nella fase 4 non compaiono nell'assessment;
  - la riga 04a dell'indice dei piani dice ancora «da scrivere», senza il link al piano `2026-12-28-context-04a-db.md`: è della corsia A;
  - con il Task 9 cambiano `render_rules` e i contratti §5; restano da allineare due testi della corsia A che dicono ancora che `render_rules` non filtra: la guida d'ingresso (riga ~147) e la riga R91 della sezione 4 dell'estratto.
