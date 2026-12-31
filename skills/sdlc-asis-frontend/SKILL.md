---
name: sdlc-asis-frontend
description: Fase 4 as-is della mappa del codice esistente (brownfield) - analisi solo statica del frontend su tutto il perimetro (pagine JSP e HTML, JavaScript semplice) che trova schermate, funzioni del client, navigazione fra le schermate, chiamate del client agli endpoint del backend, campi dei form e controlli di validazione del client, con una frontiera per ciò che non si riesce a leggere. Per ora c'è solo la metà deterministica (`frontend-extract`); la metà con il modello non è ancora disponibile. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-frontend` o dice "fase 4 as-is", "frontend as-is", "schermate as-is", "navigazione as-is"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Frontend — fase 4 (schermate, navigazione, controlli del client)

Oggi la fase ha una sola metà, quella deterministica. Il comando `frontend-extract` legge tutto il frontend del perimetro con la sola analisi statica. Poi scrive lo strato `frontend` del grafo e i file di `as-is/fe/`. La metà con il modello (le regole di validazione del client, i conflitti con le regole del server, i giudizi sui claim dichiarati sulle schermate e i nomi degli stati) non è ancora disponibile.

---

## Risoluzione Path

Come nelle altre skill SDLC:

1. **Profilo:** risolvi `SDLC_CFG` cercando `.sdlc-local.json` (fallback `.br-local.json`) in cwd e nelle sottocartelle (maxdepth 2). Su più progetti distinti (`MULTI`) chiedi all'utente con `AskUserQuestion`.
2. **Radice del progetto:** `CTX_ROOT` = `project_repo` (o `profiles_repo/profilo` in modalità legacy). È la `project_root` di ogni comando `sdlc-asis.py`.
3. **Lingua:** l'interazione segue `interaction_language` (`it`|`en`); i documenti generati dal pacchetto (messaggi, `decisions.md`) restano in inglese.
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

## Modalità di orchestrazione

nessuna, per ora: la parte che c'è oggi è deterministica e non ha un passo LLM. Non si risolve `classic|deep` e non si lancia nessun Workflow o sottoagente. Quando ci sarà la metà con il modello, questa sezione dirà come scegliere la modalità.

---

## Prerequisiti

- Fase 1 completata (`sdlc-asis-scan`): ci sono `as-is/discovery/landscape.yaml`, `as-is/inventory.jsonl` e lo strato `scan` del grafo. I checkout dei repo stanno in `asis_checkouts_dir` di `.sdlc-local.json` (default `as-is/.checkouts`) e sono `ok` al commit pin (`sdlc-asis.py repos`).
- Il comando legge solo i repo con `access: granted` **e** un commit pin (R36). Gli altri il comando non li nomina, né su stdout né su stderr: li dichiara `as-is/slice-plan.md`, che scrive `scan`. Dillo all'umano e rimanda a quel file.
- Lo strato `backend` del grafo (fase 3, `sdlc-asis-backend`) è facoltativo, ma conviene averlo. Senza questo strato, ogni chiamata del client va in frontiera come `unresolved-call` e il comando stampa un `warning:` su stderr. Se manca, dillo all'umano e proponi di fare prima la fase 3.
- Il comando esce con exit 2 se manca lo strato `scan`, se un checkout manca o non è `ok` al commit pin, se manca git o se la cartella del progetto non esiste.
- Il comando esce con exit 1 se il progetto non passa il gate, se un'impostazione di `.sdlc-local.json` non è valida, se uno strato del grafo è incompleto o malformato, se nessun repo è `granted` con un commit pin, o se non riesce a scrivere i file, a unire gli strati o ad aggiornare il manifest.
- Se il comando rifiuta prima di scrivere (gate, impostazioni, strati, checkout), non scrive nulla. Se l'errore arriva dopo la prima scrittura, resta quello che il comando aveva già scritto: rilancialo, perché riscrive tutto con gli stessi byte.

---

## Passi

Esegui i passi in ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio.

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
- **Scrive `as-is/fe/screens.json`**: per ogni pagina il titolo, i form (chiave, `action`, metodo, `onsubmit` e riga), i collegamenti, gli script inclusi e le risposte d'errore `sendError`. La lista `states` resta vuota: i nomi degli stati li darà la metà con il modello.
- **Dice se una pagina non si è letta.** Ogni voce di `screens.json` ha `read_error`: `null` se la pagina si è letta per intero, altrimenti il motivo (`not-utf8`, `page-parse-error` o `script-parse-error`). Con i primi due la voce non ha titolo, form né collegamenti: se una schermata ti sembra vuota, guarda `read_error`.
- **Scrive `as-is/fe/navigation.json` e `as-is/fe/navigation.graphml`**: le schermate e gli archi `NAVIGATES`, con tipo e riga.
- **Scrive `as-is/fe/fields.csv`**: una riga per ogni campo che ha un nome, con tipo, `required`, `maxlength`, `pattern` e riga. La colonna `form` è vuota se il campo sta fuori da ogni form. Un nome di campo che contiene un'espressione JSP diventa un modello con `*` (per esempio `art_*`).
- **Scrive `as-is/fe/validation-rules.json`**: per ogni form con un gestore `onsubmit`, la funzione gestore, le funzioni che chiama (a un livello), le condizioni degli `if` con la loro riga e le costanti che usano (per esempio un limite massimo). Il gestore è la prima funzione che il testo di `onsubmit` chiama. Se due script della pagina dichiarano lo stesso nome (una funzione o una costante) vince l'ultima dichiarazione nell'ordine del documento. Non sono ancora regole in forma «given/when/then»: quelle le scriverà la metà con il modello.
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

**4. `validate`** — la mappa deve restare coerente dopo la scrittura dello strato.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**5. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, **senza** i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e senza i file intermedi (`as-is/.work`); mostra `git status` prima e committa solo su conferma. Il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 4 - frontend, schermate, navigazione e controlli del client"
```

**6. La metà con il modello non c'è ancora.** Chiudi dicendo all'umano che la fase, per ora, ha solo la metà deterministica.

- **Che cosa non c'è.** La metà con il modello (`frontend-prepare`, `frontend-ingest` e `apply`) non è ancora disponibile. `frontend-prepare` e `frontend-ingest` non esistono ancora. `apply` esiste, perché lo usano le altre fasi, ma questa fase non ha ancora proposte da dargli.
- **Che cosa fare.** Non lanciare nessuno dei tre comandi per questa fase, e non inventare a mano un risultato. Per ora il ledger non cambia: `frontend-extract` non lo scrive.
- **Che cosa succederà.** La metà con il modello avrà un suo passo per le regole del client, i conflitti con il server, i giudizi sui claim dichiarati e i nomi degli stati. In quel passo `apply` offrirà sempre anche `--accept none`: l'umano respinge tutte le proposte, il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`.

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

La conferma del commit è una conferma di processo e non un gate di fase: il contratto della fase ha `gate: false`, perché la Parte 1 non ha nessuna scelta umana sul contenuto.

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Oggi la fase non ha un passo LLM: `frontend-extract` legge il codice da solo, dagli oggetti git al commit pin, e tu non apri i file dei repo di codice, nemmeno per «dare un'occhiata». Quando ci sarà la metà con il modello, vedrà solo i payload.
2. mai scrivere nei checkout né nei repo di codice. Si scrive solo sotto `as-is/` del `project_repo`. Niente `checkout`, `reset`, `clean`, `commit` dentro un checkout; si legge dagli oggetti git al commit pin, mai dal working tree.
3. il ledger si scrive solo con `apply`. `frontend-extract` non lo tocca. Mai modificare a mano `claims.jsonl`, `evidence.ndjson` o `decisions.md`.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. Qui non ci sono prompt: la regola vale per la metà con il modello e per le fasi successive.
5. l'analisi è solo statica: niente crawl, niente applicazione in esecuzione, niente `as-is/fe/aria/` né `as-is/fe/tokens.json`. Il report dichiara «not run: static analysis only» e non va contraddetto.
6. `frontend-extract` copre l'intero perimetro (invariante 7): le slice scelte in fase 1 limitano solo la metà con il modello. Lo strato `frontend` e i file di `as-is/fe/` li produce il comando: non si modificano a mano, si rigenerano rilanciandolo.
7. va in frontiera ciò che il comando non sa leggere come file (un file in una lingua che non legge, un file che non è testo UTF-8, un file che un lettore rifiuta) e ciò che non sa risolvere (una chiamata o un link senza destinazione), e lo dici all'umano. Le forme di JavaScript che il lettore non riconosce (le funzioni freccia, i metodi di un oggetto, le funzioni annidate e quelle dentro una funzione che si esegue subito) non danno né un nodo né una riga di frontiera: se `functions` ti sembra basso, dillo. Lo stesso vale per le navigazioni che il comando non legge (`location.href`, `window.open`, `<meta http-equiv="refresh">`, `<iframe src>` e simili): se `navigates` ti sembra basso, dillo. Non completare nulla a memoria e non aprire i sorgenti per «sistemarlo».
8. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
9. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`. Mai la modalità isolata di Python (`-I`).
