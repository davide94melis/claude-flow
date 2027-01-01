---
name: sdlc-asis-frontend
description: Fase 4 as-is della mappa del codice esistente (brownfield) - analisi solo statica del frontend su tutto il perimetro (pagine JSP e HTML, JavaScript semplice) che trova schermate, funzioni del client, navigazione fra le schermate, chiamate del client agli endpoint del backend, campi dei form e controlli di validazione del client, con una frontiera per ciò che non si riesce a leggere; poi un passo LLM, sulle sole slice scelte, ricava le regole di validazione del client, propone i gruppi di claim in contraddizione con le regole del server, dà un nome agli stati delle schermate e giudica i claim dichiarati sulle schermate, leggendo i soli payload (con guardia di egress) e accettando solo risposte con citazioni verificate sul codice al commit pin. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-frontend` o dice "fase 4 as-is", "frontend as-is", "schermate as-is", "navigazione as-is"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Frontend — fase 4 (schermate, navigazione, controlli del client)

Due metà. La prima è deterministica e gira sull'**intero perimetro**: il comando `frontend-extract` legge tutto il frontend con la sola analisi statica, poi scrive lo strato `frontend` del grafo e i file di `as-is/fe/`. La seconda è l'unico passo LLM, sulle sole slice comprate: ricava le regole di validazione del client, propone i gruppi di claim in contraddizione con le regole del server, giudica i claim dichiarati sulle schermate e dà un nome agli stati. Legge i **soli payload**, e le sue risposte entrano nel ledger **solo se** ogni citazione si verifica sul codice al commit pin e l'umano le accetta con `apply`.

---

## Risoluzione Path

Come nelle altre skill SDLC:

1. **Profilo:** risolvi `SDLC_CFG` cercando `.sdlc-local.json` (fallback `.br-local.json`) in cwd e nelle sottocartelle (maxdepth 2). Su più progetti distinti (`MULTI`) chiedi all'utente con `AskUserQuestion`.
2. **Radice del progetto:** `CTX_ROOT` = `project_repo` (o `profiles_repo/profilo` in modalità legacy). È la `project_root` di ogni comando `sdlc-asis.py`.
3. **Lingua:** l'interazione segue `interaction_language` (`it`|`en`); i documenti generati dal pacchetto (messaggi, `decisions.md`) restano in inglese. Il prompt dei sottoagenti usa `language` di `args.json`.
4. **Launcher:** `python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" <comando> "$CTX_ROOT" …`. Mai la modalità isolata di Python (`-I`): il launcher ha bisogno del proprio `sys.path`.

---

## Contesto as-is

<!-- Generato da scripts/inject-asis-common.py: non modificarlo a mano, riesegui lo script con --replace. -->

La mappa as-is (fase CONTEXT, solo brownfield) vive accanto ai piani, nella cartella `as-is/`. I path valgono in entrambe le modalità. Se la mappa non esiste, la skill procede esattamente come prima: nessun errore, nessuna cartella creata.

```bash
CTX_CFG="${SDLC_CFG:-}"
[ -z "$CTX_CFG" ] && { [ -f .sdlc-local.json ] && CTX_CFG=.sdlc-local.json || CTX_CFG=.br-local.json; }
CTX_ROOT=$(grep -oP '"project_repo"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null)
if [ -z "$CTX_ROOT" ] && grep -q '"profiles_repo"' "$CTX_CFG" 2>/dev/null; then
  CTX_ROOT="$(grep -oP '"profiles_repo"\s*:\s*"\K[^"]+' "$CTX_CFG")/$(grep -oP '"profilo"\s*:\s*"\K[^"]+' "$CTX_CFG")"
fi
ASIS_PATH="$CTX_ROOT/as-is"                          # mappa as-is (tech-owned)
LANDSCAPE_PATH="$ASIS_PATH/discovery/landscape.yaml" # perimetro dichiarato (fase 0)
ASIS_MANIFEST="$ASIS_PATH/manifest.json"             # freschezza e rinvio a discovery{}
REFS_PATH="$CTX_ROOT/references"                     # estratti curati: codice gold-standard, template
if [ -n "$CTX_ROOT" ] && [ -f "$ASIS_MANIFEST" ]; then ASIS_PRESENT=yes; else ASIS_PRESENT=no; fi
echo "ASIS_PRESENT=$ASIS_PRESENT"
```

Se `ASIS_PRESENT=yes`, da `$ASIS_MANIFEST` leggi solo `repos[].commit_pin` e il blocco `discovery` (`discovery_mode`, `unverified_declared`): bastano per sapere se la mappa c'è e quanto vale. Apri `$LANDSCAPE_PATH` solo quando un passo della skill lo chiede esplicitamente.

---

## Modalità di orchestrazione (classic | deep)

Risolvi la modalità con la **cascata standard** (flag `.sdlc-local.json` → keyword nel trigger → `AskUserQuestion`, default `classic`). Banner sempre a video. La modalità riguarda solo il passo LLM (passo 6): il resto è deterministico.

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-frontend-rules.js` (un agente per slice).
- **`classic`** (default): nessun Workflow; il main loop legge **un payload alla volta** e produce lo stesso JSON, secondo le istruzioni del passo 6.
- **Capability check:** se il Workflow tool è assente o lo script non carica, **degrada a `classic`** con banner **COPERTURA RIDOTTA**. **Mai** escalation silenziosa a `deep`.

---

## Prerequisiti

- Fase 1 completata (`sdlc-asis-scan`): ci sono `as-is/discovery/landscape.yaml`, `as-is/inventory.jsonl` e lo strato `scan` del grafo. I checkout dei repo stanno in `asis_checkouts_dir` di `.sdlc-local.json` (default `as-is/.checkouts`) e sono `ok` al commit pin (`sdlc-asis.py repos`).
- Il comando legge solo i repo con `access: granted` **e** un commit pin (R36). Gli altri il comando non li nomina, né su stdout né su stderr: li dichiara `as-is/slice-plan.md`, che scrive `scan`. Dillo all'umano e rimanda a quel file.
- Lo strato `backend` del grafo (fase 3, `sdlc-asis-backend`) è facoltativo, ma conviene averlo. Senza questo strato, ogni chiamata del client va in frontiera come `unresolved-call` e il comando stampa un `warning:` su stderr. Se manca, dillo all'umano e proponi di fare prima la fase 3.
- Il comando esce con exit 2 se manca lo strato `scan`, se un checkout manca o non è `ok` al commit pin, se manca git o se la cartella del progetto non esiste.
- Il comando esce con exit 1 se il progetto non passa il gate, se un'impostazione di `.sdlc-local.json` non è valida, se uno strato del grafo è incompleto o malformato, se nessun repo è `granted` con un commit pin, o se non riesce a scrivere i file, a unire gli strati o ad aggiornare il manifest.
- Se il comando rifiuta prima di scrivere (gate, impostazioni, strati, checkout), non scrive nulla. Se l'errore arriva dopo la prima scrittura, resta quello che il comando aveva già scritto: rilancialo, perché riscrive tutto con gli stessi byte.
- Per il passo LLM servono anche: `frontend-extract` già eseguito (i file `as-is/fe/screens.json` e `as-is/fe/validation-rules.json` e lo strato `frontend`); le slice da analizzare, dalla selezione della fase 1 (`as-is/slice-selection.json`) o dall'opzione `--slices`; e, per cercare i conflitti, le regole del server nel ledger (`as-is/claims.jsonl`, fase 3). Senza regole del server il modello non ha nulla da contraddire: `conflicts_with` resta vuoto e nessun gruppo nasce.
- La selezione della fase 1 di solito elenca i moduli Java del backend, che non hanno pagine né script: `frontend-prepare` li salta con una riga `skipped`. Le slice del frontend (`<repo>:<modulo>`) si indicano con `--slices`, oppure si rifà `select` (fase 1) con anche loro.
- Per `deep`, il Workflow tool; altrimenti `classic` con COPERTURA RIDOTTA.

---

## Passi

Esegui i passi in ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio. I codici d'uscita di `frontend-extract` sono nei Prerequisiti, quelli degli altri comandi nel loro passo; `frontend-ingest` e `apply` hanno anche un exit 1 che dipende da ciò che hanno già fatto, e lo dicono.

**1. `validate`** — la mappa deve essere coerente prima di partire.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

Exit 1 = violazioni: mostrale all'umano e fermati.

**2. `frontend-extract`** — legge il frontend dell'**intero perimetro** (invariante 7), non solo delle slice scelte: schermate, navigazione e chiamate hanno senso solo sull'insieme. Dillo all'umano. L'analisi è **solo statica**: il comando legge il codice dagli oggetti git al commit pin, senza far girare l'applicazione e senza crawl. Per questo **non produce** `as-is/fe/aria/` né `as-is/fe/tokens.json`: sono i file dell'analisi a runtime, che qui non si fa. Questi file non si producono né a mano né da un'altra fonte.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" frontend-extract "$CTX_ROOT"
```

Oltre alla cartella del progetto ha due opzioni, che di solito non servono: `--sdlc-local PATH` (il file `.sdlc-local.json` da leggere; default `<project_root>/.sdlc-local.json`) e `--checkouts-dir DIR` (la cartella che contiene i checkout dei repo, come per `validate`). I codici d'uscita sono nei Prerequisiti.

- **Legge** le pagine JSP e HTML, i file JavaScript (`.js`) e i blocchi `<script>` senza `src` delle pagine.
- **Stampa** una riga `wrote <percorso>` per ogni file scritto (undici righe). Poi stampa il riepilogo `frontend: <N> screens, <M> functions; <n> NAVIGATES, <c> CONSUMES; frontier <f> (<u> unresolved calls, <p> partial parse, <i> inventory only)`. Ogni avviso va su stderr come `warning: <testo>`. Rilanciarlo con gli stessi input dà gli stessi byte.
- **Scrive lo strato `frontend` del grafo** in tre file: `as-is/graph/layers/frontend.nodes.csv`, `as-is/graph/layers/frontend.edges.csv` e `as-is/graph/layers/frontend.frontier.csv`. Poi il comando unisce gli strati in `as-is/graph/nodes.csv` e `as-is/graph/edges.csv`. Aggiorna anche `as-is/manifest.json` (`extractor_versions["frontend-static"]`), che non compare fra le righe `wrote`.
- **Crea i nodi.** Ogni pagina è una schermata `SC:@<repo>/<path>`. Ogni funzione di primo livello dichiarata con `function f(...)`, oppure con `var`, `let` o `const f = function(...)`, è un metodo `M:@<repo>/<path>#<nome>/<arità>`, anche se sta in un blocco `<script>` senza `src` di una pagina.
- **Salta alcune funzioni.** Le funzioni freccia, i metodi di un oggetto, le funzioni annidate e quelle dentro una funzione che si esegue subito non sono nodi e non vanno in frontiera: `functions` non le conta.
- **Crea gli archi `NAVIGATES`**, da schermata a schermata, dai link, dall'`action` dei form, da `sendRedirect` e da `jsp:forward`. Non conta i link dentro i commenti e non fa un arco per il link di una pagina a se stessa. Un link che comincia con un'espressione JSP e continua con un percorso (per esempio `${pageContext.request.contextPath}/ordini.jsp`) si legge senza l'espressione: porta a una pagina se una sola pagina dello stesso repo ha un percorso che finisce così.
- **Non legge altre navigazioni.** `location.href` e le altre forme di `location` (`window.location`, `location.assign`, `location.replace`), `window.open`, `<meta http-equiv="refresh">`, `<c:redirect>`, `<iframe src>`, `<frame src>` e i gestori diversi da `onsubmit` (per esempio un `onclick`) non danno né un arco né una riga di frontiera. `navigates` è un numero minimo: dillo all'umano, perché un raggio d'impatto calcolato sul grafo può sembrare più piccolo di quanto sia.
- **Crea gli archi `CONSUMES`**, da schermata o funzione a un endpoint `EP:` del backend. Nascono dalle chiamate JavaScript (`fetch`, `xhr.open`, `$.ajax`, `$.get`, `$.post`, `$.getJSON`) e anche da un `href`, dall'`action` di un form, da un `sendRedirect` (seguito come `GET`) o da un `jsp:forward` (metodo ignoto) che non portano a una pagina ma combaciano con un endpoint. Il comando non scrive nessun altro arco.
- **Scrive `as-is/fe/screens.json`**: per ogni pagina il titolo, i form (chiave, `action`, metodo, `onsubmit` e riga), i collegamenti, gli script inclusi e le risposte d'errore `sendError`. La lista `states` elenca gli stati che il modello ha nominato e che `apply` ha accettato (passo 9): è vuota finché non ce n'è nessuno, e un nuovo `frontend-extract` non li perde, perché li rilegge dal ledger.
- **Dice se una pagina non si è letta.** Ogni voce di `screens.json` ha `read_error`: `null` se la pagina si è letta per intero, altrimenti il motivo (`not-utf8`, `page-parse-error` o `script-parse-error`). Con i primi due la voce non ha titolo, form né collegamenti: se una schermata ti sembra vuota, guarda `read_error`.
- **Scrive `as-is/fe/navigation.json` e `as-is/fe/navigation.graphml`**: le schermate e gli archi `NAVIGATES`, con tipo e riga.
- **Scrive `as-is/fe/fields.csv`**: una riga per ogni campo che ha un nome, con tipo, `required`, `maxlength`, `pattern` e riga. La colonna `form` è vuota se il campo sta fuori da ogni form. Un nome di campo che contiene un'espressione JSP diventa un modello con `*` (per esempio `art_*`).
- **Scrive `as-is/fe/validation-rules.json`**: per ogni form con un gestore `onsubmit`, la funzione gestore, le funzioni che chiama (a un livello), le condizioni degli `if` con la loro riga e le costanti che usano (per esempio un limite massimo). Il gestore è la prima funzione che il testo di `onsubmit` chiama. Se due script della pagina dichiarano lo stesso nome (una funzione o una costante) vince l'ultima dichiarazione nell'ordine del documento. Non sono regole in forma «given/when/then»: quelle le ricava il passo LLM (passo 6).
- **Scrive `as-is/fe/extraction-report.json`**: le cifre dell'estrazione, elencate al passo 3.
- **Manda in frontiera** (`frontend.frontier.csv`) ciò che non sa leggere o risolvere, e non lascia mai un arco senza destinazione. I motivi sono tre:
  - `unresolved-call`: una chiamata del client che non combacia con nessun endpoint del backend, o che sta al primo livello di un file `.js` che nessuna pagina include. È anche un link o l'`action` di un form che non porta a una pagina del grafo e non combacia con nessun endpoint, per esempio `missing.jsp` o un percorso assoluto (la radice web non è nota). È anche un link con un'espressione JSP nel percorso che non si risolve in una pagina né in un endpoint (se l'espressione sta solo all'inizio, il resto si cerca prima fra le pagine e poi fra gli endpoint).
  - `language-inventory-only:<lingua>`: un file di frontend che il motore non sa leggere. Sono i file TypeScript (`.ts`) e quelli con estensione `.jsx`, `.tsx`, `.vue`, `.mjs`, `.cjs`, `.jspf`, `.tag`, `.htm`, `.xhtml`, `.jspx`, `.tagx`, `.ftl`, `.vm`, `.ejs`, `.php` o `.aspx`. La `<lingua>` è sempre l'estensione senza il punto: un file `.ts` diventa `language-inventory-only:ts`.
  - `partial-parse`: un file che non è testo UTF-8, o che un lettore rifiuta. Il comando non prova un altro codice: un frontend scritto in ISO-8859-1 ha vuote tutte le pagine con una lettera accentata.

**3. Riferisci l'esito.** Mostra all'umano il riepilogo e gli eventuali `warning:` (il più importante: senza lo strato `backend` ogni chiamata del client è finita in frontiera). Poi leggi `"$CTX_ROOT/as-is/fe/extraction-report.json"` e riporta le cifre con parole semplici:

- `schema_version`, `files` (i file letti, per lingua), `screens`, `edges` (le righe di dati di `frontend.edges.csv`), `navigates` e `consumes`.
- `functions` conta solo le funzioni di primo livello dichiarate con `function f(...)` o con `var`, `let` o `const f = function(...)`. Con JavaScript moderno il numero può essere basso senza nessuna riga in frontiera: dillo all'umano.
- `self_links` (i link di una pagina a se stessa, senza arco) e `external_links` (frammenti, `javascript:`, `mailto:`, URL con host e risorse statiche: si contano e basta).
- `unresolved_calls`, `partial_parse` (per motivo: `not-utf8`, `page-parse-error` e `script-parse-error`) e `language_inventory_only` (per estensione, senza il punto): sono la frontiera. `unresolved_calls` conta le righe di frontiera, quindi due chiamate sulla stessa riga contano una volta, mentre `self_links` ed `external_links` contano le occorrenze. Di' all'umano che cosa non è stato letto: la mappa lo dichiara.
- `unresolved_handlers`: i form con un `onsubmit` che chiama una funzione che nessuno script letto della pagina dichiara. Non hanno una voce in `validation-rules.json`. È un numero minimo: non conta i form di una pagina che non si è letta, né i gestori che chiamano solo metodi con il punto o solo `confirm`, `alert` e `prompt`.
- `not_produced` (`as-is/fe/aria/` e `as-is/fe/tokens.json`) e `runtime_layer` (`"not run: static analysis only"`): il file dice da solo che l'analisi a runtime non è stata fatta.
- Se la fase 6 (`sdlc-asis-capabilities`) è già stata costruita, rilancia `capabilities-build` dopo `frontend-extract`: gli archi `NAVIGATES` e `CONSUMES` cambiano i gruppi, e la mappa delle capability non si aggiorna da sola. Nessun controllo lo segnala, e `validate` dice ok lo stesso.

**4. `frontend-prepare`** — costruisce un payload per ogni slice comprata che contiene pagine o script, con guardia di egress (PII e segreti redatti, con i limiti detti sotto, e file di dati rifiutati), e scrive `$CTX_ROOT/as-is/.work/frontend/args.json` con path assoluti dei payload. Vuole l'output di `frontend-extract` (passo 2).

- Di default prepara le slice della selezione (`as-is/slice-selection.json`); `--slices ID[,ID]` le sostituisce. Gli id sono `<repo>:<modulo>` e si leggono in `as-is/slice-plan.md`.
- La selezione di solito elenca i moduli Java del backend, che non hanno pagine: per le slice del frontend usa `--slices`, oppure rifai `select` (fase 1) con anche loro.
- Solo le slice con almeno una pagina o uno script, in un repo `granted` con commit pin, vanno al modello: le altre le dice la riga `skipped`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" frontend-prepare "$CTX_ROOT" --slices "<repo>:<modulo>"
```

Stampa:

- `wrote as-is/.work/frontend/args.json`, due righe di stima (`estimate:` e `with agent context:`) e una riga `skipped <slice>: <motivo>` per ogni slice esclusa, per esempio `no page or script in the slice: nothing for the model to read`;
- per ogni slice inviata, `<slice>: N server rule(s) sent`, cioè quante regole del server stanno nel suo payload;
- se ha dovuto redarre segreti nei tag delle pagine (vedi i limiti qui sotto), una riga `note: <slice>: N secret value(s) in JSP tags redacted ...`;
- su stderr, `warning: <slice>: no server rules reached (the pages import no Java class)` per una slice che ha dei form e nessuna regola del server (contano tutti i form delle schermate raggiunte, con o senza `onsubmit`).

Accoda righe a `as-is/egress-log.jsonl`. Il payload di ogni slice ha tre blocchi:

- il codice: le pagine JSP e HTML e gli script JavaScript della slice, che sono le sole `sources` che una citazione può nominare;
- come contesto che non si cita, le voci di `as-is/fe/validation-rules.json` delle schermate che la slice raggiunge (le costanti come mappa nome → valore, le condizioni redatte);
- come contesto che non si cita, le regole del server che quelle schermate raggiungono (id, `statement`, `given`, `when`, `then`: quelle dei moduli Java che le schermate importano).

Fuori dal payload, in `args.json`, ci sono i claim dichiarati che toccano le schermate o gli endpoint della slice (`declared`).

Tre limiti, che dici all'umano:

- **La portata di una slice.** Le schermate che una slice raggiunge sono le sue pagine più le pagine, di qualunque slice, che includono uno dei suoi script (`<script src>`): `args.json` le elenca in `screens`. Le regole del server e le voci di validazione seguono le schermate. Ma il modello vede il codice solo dei file della slice: in una voce, una funzione che sta in un file fuori dalla slice compare con il solo `id` e la nota `outside the bought slices`, senza condizioni né costanti. Se un controllo sta in uno script fuori dalla slice, la regola non si ricava: per averla serve comprare anche la slice di quello script.
  - Lo stesso vale per il valore di una costante dichiarata in un file fuori dalla slice, anche se la usa una funzione della slice (resta il nome, con la stessa nota al posto del valore); il testo `onsubmit` di una pagina che non è della slice, invece, manca dalla voce.
- **I segreti nei tag.** Il filtro di egress non legge tre tag che nominano un segreto nel valore di un attributo: `<c:set var="dbPassword" value="...">` (anche nella forma `<c:set target="..." property="password" value="...">`), `<jsp:setProperty property="password" value="...">` e `<meta name="api-key" content="...">`. Finché la corsia A non li copre, `frontend-prepare` ne redige il valore da solo, prima del filtro: la riga `note:` dice quanti sono, e una citazione su una di quelle righe può cadere all'ingest. Restano fuori dal filtro altre forme, che la corsia A deve ancora coprire, per esempio un token nella query di un URL (`?api_key=...`): se le pagine ne hanno, dillo all'umano prima del passo 5.
  - Anche questa difesa ha limiti, e restano in chiaro: lo stesso `c:set` con un altro prefisso della taglib (`<core:set>`), un `<meta>` con gli attributi senza apici (`<meta name=token content=...>`) e un `<meta property="api-key" content="...">` (la forma Open Graph, che non ha `name`).
- **Le regole del server arrivano solo dagli `IMPORTS`.** Una schermata porta regole del server solo se importa una classe Java (gli archi `IMPORTS` della fase 1). Se raggiunge il server con un URL (un controller, una servlet) e non importa nulla, non ne porta nessuna: `conflicts_with` resta vuoto e nessun gruppo nasce. È il caso della riga `warning:`.

Exit 1: il gate, un'impostazione, uno strato del grafo, il ledger o i fatti malformati, o un payload che la guardia di egress blocca (il messaggio riporta solo conteggi, mai i valori). Exit 2: né selezione né `--slices`, strato `scan` o `frontend-extract` mancanti, checkout mancante.

Se `slices` di `args.json` è vuoto, per qualunque motivo (leggi le righe `skipped`), non c'è nulla da dare al modello: dillo e salta al passo 10. In quel caso il passo 11 non si applica, perché non c'è stato nessun passo LLM.

**5. ⏸ Stima di costo.** `frontend-prepare` stampa due righe: la stima sul **solo payload** (token in ingresso e in uscita, dollari) e `with agent context: about N tokens`, che aggiunge il contesto fisso dell'agente (per lo più input in cache). Mostra all'umano **entrambe** (per slice leggi `estimates` in `"$CTX_ROOT/as-is/.work/frontend/args.json"`), più le slice saltate col motivo e le righe `note:` e `warning:` di `frontend-prepare`, se ci sono. Digli che **i dollari coprono solo il payload**, che si lancia **un agente per slice** (la fase 3 ne lancia due) e che la stima è prudente: conta due letture del payload, il workflow ne fa una. Chiedi conferma con `AskUserQuestion` prima di lanciare il passo LLM.

**6. Passo LLM** — solo sui payload.

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-frontend-rules.js` e `args` = il **contenuto** di `"$CTX_ROOT/as-is/.work/frontend/args.json"` (il workflow ignora `skipped` e `estimates`; un `"model"` opzionale in `args` sostituisce il modello dei sottoagenti). Lancia un agente per slice e **ritorna** il risultato: non scrive nulla.
- **`classic`** (il default), senza Workflow tool:
  1. leggi `"$CTX_ROOT/as-is/.work/frontend/args.json"` e prendi `slices` (per slice: `slice`, `payload_path`, `payload_sha256`, `sources`, i soli file citabili, `screens`, gli id delle schermate raggiunte dalla slice (le sue pagine e quelle che includono i suoi script) senza `SC:`, e `server_rules`, gli id delle regole del server nel payload, le sole ammesse in `conflicts_with`), `declared` (i claim da confermare o smentire: per ognuno `id`, `statement` e `slices`), `language` (la lingua di regole e nomi) e `prompt_version`;
  2. leggi (sola lettura) il testo del prompt di `${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-frontend-rules.js` (`buildRulesPrompt`) e segui quelle istruzioni per regole, conflitti, stati, verdetti e citazioni: sono la fonte delle istruzioni, non le riscrivi;
  3. **un payload alla volta**: per ogni slice leggi solo il file in `payload_path` (mai i sorgenti), estrai regole, stati e verdetti, solo con citazioni, poi passa alla slice dopo;
  4. scrivi `result.json` (passo 7) **esattamente nella forma di ritorno del workflow**: `{"partial": true, "prompt_version": "<da args>", "rules": [{slice, screens, statement, given, when, then, confidence, citations, conflicts_with, conflict_group}], "states": [{slice, screen, name, description, citations}], "verdicts": [{slice, claim_id, verdict, rationale, citations}], "meta_run": {"slices": N, "failed": [<slice fallite>], "rules": N, "states": N, "verdicts": N, "output_tokens": 0}}`. `output_tokens` resta 0: non è misurabile, e al passo 11 il costo effettivo è «n/d».

Che cosa si chiede al modello, in `deep` e in `classic`:

- **Una regola del client** è un controllo che il client fa prima dell'invio (campo obbligatorio, lunghezza, formato, limite, intervallo, combinazione di campi): `statement` in forma EARS, `given`, `when`, `then`, `confidence` (0-1), `screens` (gli id delle schermate raggiunte dalla slice senza `SC:`, almeno uno se la slice ne ha) e citazioni solo sul client. In una slice che ha schermate, una regola di uno script che nessuna pagina include, né della slice né di un'altra, non ha una schermata da indicare, e `frontend-ingest` la scarta (in una slice di soli script che nessuna pagina include non ci sono schermate, e la regola nasce senza `scope.screens`).
- **Il conflitto con il server.** `conflicts_with` elenca gli id delle regole del server (le `server_rules` della slice, e nessun'altra) che la regola del client **contraddice** sulla stessa grandezza: non basta lo stesso argomento. Se `conflicts_with` non è vuoto, `conflict_group` è OBBLIGATORIO: uno slug `[a-z0-9][a-z0-9-]*` di al più 40 caratteri, senza `cg#` (lo aggiunge il pacchetto). Senza slug la regola nasce senza gruppo e la contraddizione si perde. Se `conflicts_with` è vuoto, `conflict_group` si omette. Il modello propone il gruppo, l'umano lo conferma al passo 9.
- **Uno stato** è una condizione riconoscibile in cui la schermata risponde, che la pagina distingue con un ramo: `screen`, `name` (almeno due parole, al più 80 caratteri, senza due punti né a capo), `description` (una frase di al più 300 caratteri) e citazioni sulle righe della pagina che lo distinguono.
- **Un verdetto** vale solo su un claim di `declared` della slice: `claim_id`, `verdict` (`confirmed` o `refuted`), `rationale` e citazioni. L'assenza di evidenza non è una smentita: senza righe che provano o contraddicono il claim, nessun verdetto.
- **Le citazioni** sono `{source_file, locator, quote}`: `source_file` è uno dei `sources` della slice, `locator` è `L<n>` o `L<a>-L<b>` (al più 60 righe), `quote` è copiata dal payload (almeno 8 caratteri non spazio, e i segnaposti `‹…›` non contano). I due blocchi di contesto del payload (`as-is/fe/validation-rules.json#<slice>` e `as-is/claims.jsonl#server-rules`) non si citano, e nemmeno il codice del server: il legame con il server lo dice `conflicts_with`. Una voce senza citazioni verificabili verrà scartata al passo 8: non inventarle.

**7. Salva il risultato** in `"$CTX_ROOT/as-is/.work/frontend/result.json"`. Il workflow non fa I/O: ritorna il valore e non scrive nulla, quindi lo scrivi tu, e solo lì (in `deep` il valore ritornato dal Workflow tool, in `classic` quello che hai prodotto). Poi leggi `meta_run.failed`: sono le slice per cui il workflow non ha avuto risposta, e riportale all'umano. Se sono fallite tutte le slice, fermati e dillo: `frontend-ingest` uscirebbe con 0 e stamperebbe `created 0, revised 0, rejected 0`, senza nessuna riga di rifiuto, e sembrerebbe una slice senza regole. Il fallimento sta nel risultato e `frontend-ingest` non lo vede. Per riprovare riparti dal passo 6.

**8. `frontend-ingest`** — controlla ogni citazione contro i sorgenti al commit pin (la citazione nomina una `source` della slice, il locator esiste, la `quote` sta nelle righe del file come le ha viste il modello) e scrive `$CTX_ROOT/as-is/.work/frontend/proposals.json`; accoda una riga a `as-is/cost-log.jsonl` e non scrive il ledger.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" frontend-ingest "$CTX_ROOT" --result "$CTX_ROOT/as-is/.work/frontend/result.json"
```

- Stampa `wrote as-is/.work/frontend/proposals.json`, poi `created N, revised M, rejected K` e una riga `rejected: <cosa> -- <perché>` per ogni scarto.
- Le proposte sono: una `create` per ogni regola del client e per ogni stato; una `revise` per ogni regola del server che entra in un gruppo; una `revise` per ogni claim dichiarato giudicato.
- Fra le righe `rejected:` l'umano può vedere, per esempio, la regola di uno script che nessuna pagina include, scartata con `malformed rule: at least one screen of the slice is required` (una regola di una slice con schermate vuole almeno una schermata), un `conflicts_with` che non è una regola del server inviata per la slice, una citazione fuori dai `sources` e una regola uguale a una precedente dello stesso risultato (`already proposed in this result as <id>`: delle due nasce la prima). Riportale tutte, perché sono il lavoro del modello che non è entrato.
- Exit 1: un'impostazione non valida, oppure il risultato aveva regole o stati e non è nata nessuna proposta (un verdetto che fa una `revise` conta come proposta). Exit 2: risultato illeggibile, `args.json` mancante (rifai il passo 4) o checkout mancante.
- Non rilanciarlo su un `result.json` già applicato con `apply`: una regola o uno stato che il ledger ha già si scarta con `rejected: <cosa> -- already in the ledger as <id>` (una regola ha lo stesso testo e le stesse schermate di una regola viva della fase 4, uno stato lo stesso nome sulla stessa schermata), e se tutto è già nel ledger il comando esce con 1. Non serve a riparare un gruppo accettato a metà (passo 9).

**9. ⏸ Gate proposte.** Mostra con `AskUserQuestion`, in quest'ordine: le **regole del client** create (given/when/then, schermate, citazioni); i **gruppi in contraddizione** (per ogni `cg#…`, la regola del client e le regole del server che entrano nel gruppo); gli **stati** proposti (schermata, nome, descrizione, citazioni); i **verdetti** sui claim dichiarati (`confirmed` o `refuted`: `refuted` vince sempre, e un verdetto può rivedere un claim già confermato o già smentito); e gli **scarti con il motivo**. L'umano accetta tutto o sceglie gli id.

**Gruppi: tutti i membri o nessuno.**

- Un gruppo si compone di una proposta `create` (la regola del client, con `conflict_group: cg#…`) e di una `revise` per ogni regola del server che non ne faceva già parte (nel riepilogo, `conflict group cg#… with <id>`). Il `cg#` sta nel campo `claim.conflict_group` di ogni proposta del gruppo.
- Le proposte con lo stesso `cg#` si accettano **tutte insieme o nessuna**: un gruppo accettato a metà (le regole del server senza la regola del client, o la regola del client senza le regole del server) dice una contraddizione che nel ledger non c'è, e il ledger non si corregge più. `apply` non lo impedisce, e nessun comando lo ripara: lo impedisce solo questo gate.
- Fa eccezione il gruppo che il ledger ha già: se la regola del client entra in un gruppo esistente, di solito nasce la sola `create`, senza `revise` (nel riepilogo è `client rule of <slice>`, e si riconosce dal campo `claim.conflict_group`). Quella `create` da sola è valida e si accetta. Se `conflicts_with` nomina anche un'altra regola del server che non è già nel gruppo, nasce anche la sua `revise`: allora vale la regola di sopra, tutti o nessuno.
- Il gruppo è una proposta: il modello propone, l'umano conferma qui. Se non è d'accordo con un solo membro, respingi tutto il gruppo e dillo.
- Una regola del client senza `cg#` non ha gruppo (nessuna contraddizione, o nessuna regola del server valida).
- I gruppi nati in questa fase non compaiono in `as-is/discovery/assessment.md`, che mostra solo i gruppi dei claim dichiarati: si vedono nel ledger (`conflict_group` di `as-is/claims.jsonl`).

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/frontend/proposals.json" --by "<nome>" --accept "<id1>,<id2>"
```

`--accept all` solo se li accetta tutti; `--accept none` se li respinge tutti (il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`). **Attenzione:** le proposte lasciate fuori da `--accept` vengono respinte e registrate in `as-is/decisions.md` in modo permanente: dillo all'umano prima di applicare. Dopo `apply` la fase riscrive `as-is/fe/screens.json`, con gli stati accettati nella lista `states` di ogni schermata (l'ultima riga stampata è `wrote as-is/fe/screens.json`), e se il ledger ha almeno un claim della fase (una regola del client o uno stato) registra nel manifest `frontend-rules`, e se ha uno stato anche l'hash dei claim di stato. Il render vuole `as-is/fe/screens.json`: se manca, `apply` scrive il ledger e poi esce con 1; non rifare dal passo 8, rilancia `frontend-extract` (che riscrive il file e tiene gli stati) e poi `validate`.

**`as-is/be/rules.jsonl` non si riscrive qui.** Il file si aggiorna al prossimo render della fase 3, cioè al prossimo `apply` della fase 3: allora porta i `conflict_group` delle regole del server e salta le regole del client, che hanno `behavior.phase = "frontend"` (è il filtro di `render_rules`: `as-is/be/rules.jsonl` ha solo le regole del server). Fino a quel momento il file è quello di prima, e `validate` dice ok lo stesso: dillo all'umano.

Se la fase 6 (`sdlc-asis-capabilities`) è già costruita, rilancia `capabilities-build` anche dopo un `apply` che ha accettato regole del client: diventano nodi `RULE:`, e la mappa delle capability non si aggiorna da sola. Nessun controllo lo segnala.

Exit 1 = rifiutato o annullato (ledger cambiato dopo `frontend-ingest`: rifai dal passo 8). Se invece l'exit 1 arriva dopo le righe `applied N proposal(s)` e `rejected M proposal(s)`, che `apply` stampa quando ha scritto il ledger, le proposte accettate sono già nel ledger: non rifare dal passo 8, correggi la causa riportata su stderr (di solito il file `screens.json` mancante).

**10. `validate`**

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**11. Costo stimato contro costo effettivo.** Se al passo 4 hai saltato al passo 10, questo passo non si applica. Altrimenti leggi l'ultima riga di `as-is/cost-log.jsonl` e riporta `estimated_tokens_in/out` contro `output_tokens`. `output_tokens` è l'output del workflow (differenza del contatore di budget fra fine e avvio dello script) ed è approssimato. In `classic`, dove l'output non è misurato, scrivi «n/d». Segnala scostamenti grandi: servono a tarare la prossima stima.

**12. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, **senza** i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e senza i file intermedi (`as-is/.work`); mostra `git status` prima e committa solo su conferma. Il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 4 - frontend, schermate, navigazione, regole e stati del client"
```

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Costo | dopo `frontend-prepare` | `AskUserQuestion` con la stima | il passo LLM (passo 6) |
| ⏸ Proposte | dopo `frontend-ingest`, prima di `apply` | `AskUserQuestion` su regole, gruppi, stati, verdetti e scarti | scrittura nel ledger, solo con `apply --accept` |
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

Il contratto della fase ha `gate: true`, per le due scelte umane sul contenuto (il costo e le proposte). La conferma del commit è una conferma di processo. Se `args.json` non ha nessuna slice da dare al modello, restano solo il commit e il `validate`.

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. `frontend-extract`, `frontend-prepare` e `frontend-ingest` leggono il codice da soli, dagli oggetti git al commit pin, e tu non apri i file dei repo di codice, nemmeno per «dare un'occhiata». Nel passo 6 si aprono i file in `payload_path` e nient'altro; né nel repo né nei checkout. Le citazioni portano righe e testo del payload.
2. mai scrivere nei checkout né nei repo di codice. Si scrive solo sotto `as-is/` del `project_repo`. Niente `checkout`, `reset`, `clean`, `commit` dentro un checkout; si legge dagli oggetti git al commit pin, mai dal working tree.
3. il ledger si scrive solo con `apply`. `frontend-extract`, `frontend-prepare` e `frontend-ingest` non lo toccano. Mai modificare a mano `claims.jsonl`, `evidence.ndjson` o `decisions.md`; `result.json` e `proposals.json` sono lavoro intermedio: non si modificano a mano e non si applicano da un altro percorso.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. I file di ruolo `data` sono già rifiutati dalla guardia di egress; se `frontend-prepare` esce con 1 per un payload bloccato, non aggirarlo né rimuovere la redazione: riporta il conteggio all'umano. Il filtro ha limiti noti (passo 4): non promettere all'umano che nessun segreto arriva al modello.
5. l'analisi è solo statica: niente crawl, niente applicazione in esecuzione, niente `as-is/fe/aria/` né `as-is/fe/tokens.json`. Il report dichiara «not run: static analysis only» e non va contraddetto.
6. `frontend-extract` copre l'intero perimetro (invariante 7): le slice scelte in fase 1 limitano solo la metà con il modello. Lo strato `frontend` e i file di `as-is/fe/` li producono i comandi: non si modificano a mano, si rigenerano rilanciandoli.
7. va in frontiera ciò che il comando non sa leggere come file (un file in una lingua che non legge, un file che non è testo UTF-8, un file che un lettore rifiuta) e ciò che non sa risolvere (una chiamata o un link senza destinazione), e lo dici all'umano. Le forme di JavaScript che il lettore non riconosce (le funzioni freccia, i metodi di un oggetto, le funzioni annidate e quelle dentro una funzione che si esegue subito) non danno né un nodo né una riga di frontiera: se `functions` ti sembra basso, dillo. Lo stesso vale per le navigazioni che il comando non legge (`location.href`, `window.open`, `<meta http-equiv="refresh">`, `<iframe src>` e simili): se `navigates` ti sembra basso, dillo. Non completare nulla a memoria e non aprire i sorgenti per «sistemarlo».
8. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
9. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`. Mai la modalità isolata di Python (`-I`).
10. una regola, uno stato o un verdetto senza citazioni valide non esiste: non completare a memoria un `quote` o un `locator` che `frontend-ingest` scarterebbe, e non citare i due blocchi di contesto del payload né il codice del server.
11. un gruppo in contraddizione si accetta per intero, tutti i membri o nessuno: lo propone il modello e lo conferma l'umano con `apply`.
12. in `classic` un payload alla volta; in `deep` solo con il Workflow tool disponibile. Mai escalation silenziosa, mai degradazione senza banner COPERTURA RIDOTTA.
