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
- Il comando legge solo i repo con `access: granted` **e** un commit pin (R36). Gli altri non vengono letti: dillo all'umano.
- Lo strato `backend` del grafo (fase 3, `sdlc-asis-backend`) è facoltativo, ma conviene averlo. Senza, ogni chiamata del client va in frontiera come `unresolved-call` e il comando stampa un `warning:` su stderr. Se manca, dillo all'umano e proponi di fare prima la fase 3.
- Il comando esce con exit 2 se manca lo strato `scan`, se un checkout manca o non è `ok` al commit pin, se manca git o se la cartella del progetto non esiste.
- Il comando esce con exit 1 se il progetto non passa il gate, se un'impostazione di `.sdlc-local.json` non è valida, se uno strato del grafo è incompleto o malformato, se nessun repo è `granted` con un commit pin, o se non riesce a scrivere un file.
- Se il comando rifiuta prima di scrivere (gate, impostazioni, strati, checkout), non scrive nulla. Se invece non riesce a scrivere un file, resta quello che aveva già scritto: rilancialo, perché riscrive tutto con gli stessi byte.

---

## Passi

Esegui i passi in ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio.

**1. `validate`** — la mappa deve essere coerente prima di partire.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

Exit 1 = violazioni: mostrale all'umano e fermati.

**2. `frontend-extract`** — legge il frontend dell'**intero perimetro** (invariante 7), non solo delle slice scelte: schermate, navigazione e chiamate hanno senso solo sull'insieme. Dillo all'umano. L'analisi è **solo statica**: il codice si legge dagli oggetti git al commit pin, senza far girare l'applicazione e senza crawl. Per questo il comando **non produce** `as-is/fe/aria/` né `as-is/fe/tokens.json`: sono la metà dinamica della specifica, e non si producono né a mano né da un'altra fonte.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" frontend-extract "$CTX_ROOT"
```

Oltre alla cartella del progetto ha due opzioni, di solito inutili: `--sdlc-local PATH` (il file `.sdlc-local.json` da leggere; default `<project_root>/.sdlc-local.json`) e `--checkouts-dir DIR` (la cartella che contiene i checkout dei repo, come per `validate`).

- **Che cosa legge.** Le pagine JSP e HTML, i file JavaScript (`.js`) e i blocchi `<script>` senza `src` delle pagine.
- **Che cosa stampa.** Una riga `wrote <percorso>` per ogni file scritto (undici righe) e poi un riepilogo, `frontend: <N> screens, <M> functions; <n> NAVIGATES, <c> CONSUMES; frontier <f> (<u> unresolved calls, <p> partial parse, <i> inventory only)`. Ogni avviso va su stderr come `warning: <testo>`. Il manifest `as-is/manifest.json` viene aggiornato (`extractor_versions["frontend-static"]`) ma non è nell'elenco. Rilanciarlo con gli stessi input dà gli stessi byte.
- **Lo strato `frontend` del grafo**, in `as-is/graph/layers/frontend.nodes.csv`, `as-is/graph/layers/frontend.edges.csv` e `as-is/graph/layers/frontend.frontier.csv`. Poi unisce gli strati in `as-is/graph/nodes.csv` e `as-is/graph/edges.csv`. Ogni pagina è una schermata `SC:@<repo>/<path>` e ogni funzione JavaScript di primo livello è un metodo `M:@<repo>/<path>#<nome>/<arità>`. Gli archi sono due soli: `NAVIGATES`, da schermata a schermata (link, `action` dei form, `sendRedirect`, `jsp:forward`; i link dentro i commenti non contano), e `CONSUMES`, da schermata o funzione a un endpoint `EP:` del backend (`fetch`, `xhr.open`, `$.ajax`, `$.get`, `$.post`). Un link di una pagina a se stessa non dà arco.
- **`as-is/fe/screens.json`**: per ogni pagina il titolo, i form (chiave, `action`, metodo, `onsubmit` e riga), i collegamenti, gli script inclusi e le risposte d'errore `sendError`. La lista `states` resta vuota: i nomi degli stati li darà la metà con il modello.
- **`as-is/fe/navigation.json` e `as-is/fe/navigation.graphml`**: le schermate e gli archi `NAVIGATES`, con tipo e riga.
- **`as-is/fe/fields.csv`**: una riga per ogni campo di ogni form, con tipo, `required`, `maxlength`, `pattern` e riga. Un nome di campo che contiene un'espressione JSP diventa un modello con `*` (per esempio `art_*`).
- **`as-is/fe/validation-rules.json`**: per ogni form con un gestore `onsubmit`, la funzione gestore, le funzioni che chiama (a un livello), le condizioni degli `if` con la loro riga e le costanti che usano (per esempio un limite massimo). Non sono ancora regole in forma «given/when/then»: quelle le scriverà la metà con il modello.
- **`as-is/fe/extraction-report.json`**: le cifre dell'estrazione, il cui elenco è al passo 3.
- **Che cosa va in frontiera**, cioè in `frontend.frontier.csv`, mai come un arco senza destinazione. `unresolved-call`: una chiamata del client che non combacia con nessun endpoint del backend, oppure un link con un'espressione JSP nel percorso. `language-inventory-only:<lingua>`: un file di frontend che il motore non sa leggere (TypeScript, `.jsx`, `.tsx`, `.vue`, `.mjs`, `.cjs`, `.jspf`, `.tag`, `.htm`, `.xhtml`), dove `<lingua>` è l'estensione senza il punto. `partial-parse`: un file che non è testo UTF-8, o che un lettore rifiuta.
- **Codici di uscita.** Exit 1: il progetto non passa il gate, un'impostazione non è valida, uno strato del grafo è incompleto o malformato. Exit 2: manca lo strato `scan` o un checkout, oppure manca git.

**3. Riferisci l'esito.** Mostra all'umano il riepilogo e gli eventuali `warning:` (il più importante: senza lo strato `backend` ogni chiamata del client è finita in frontiera). Poi leggi `"$CTX_ROOT/as-is/fe/extraction-report.json"` e riporta le cifre con parole semplici:

- `schema_version` e `files` (i file letti, per lingua), `screens`, `functions`, `edges` (le righe di dati di `frontend.edges.csv`), `navigates` e `consumes`.
- `self_links` (i link di una pagina a se stessa, senza arco) e `external_links` (frammenti, `javascript:`, `mailto:`, URL con host e risorse statiche: si contano e basta).
- `unresolved_calls`, `partial_parse` (per motivo) e `language_inventory_only` (per lingua): è la frontiera. Di' all'umano che cosa non è stato letto, e che la mappa è onesta su questo punto.
- `unresolved_handlers`: i form con un `onsubmit` che chiama una funzione che nessuno script letto della pagina dichiara. Non hanno una voce in `validation-rules.json`.
- `not_produced` (`as-is/fe/aria/` e `as-is/fe/tokens.json`) e `runtime_layer` (`"not run: static analysis only"`): il file dice da solo che la parte dinamica non è stata fatta.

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

**6. La metà con il modello non c'è ancora.** Chiudi dicendo all'umano che la fase, per ora, ha solo la metà deterministica. La metà con il modello (`frontend-prepare`, `frontend-ingest` e `apply`) non è ancora disponibile. I comandi `frontend-prepare` e `frontend-ingest` non esistono ancora. Il comando `apply` esiste, perché lo usano le altre fasi, ma questa fase non ha ancora proposte da dargli. Non provare a lanciarli e non inventare a mano un risultato. Quando la metà con il modello ci sarà, avrà un suo passo per le regole del client, i conflitti con il server, i giudizi sui claim dichiarati e i nomi degli stati. In quel passo `apply` offrirà sempre anche `--accept none`: l'umano respinge tutte le proposte, il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`. Per ora il ledger non cambia: `frontend-extract` non lo scrive.

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Oggi la fase non ha un passo LLM: `frontend-extract` legge il codice da solo, dagli oggetti git al commit pin, e tu non apri i file dei repo di codice, nemmeno per «dare un'occhiata». Quando ci sarà la metà con il modello, vedrà solo i payload.
2. mai scrivere nei checkout né nei repo di codice. Si scrive solo sotto `as-is/` del `project_repo`. Niente `checkout`, `reset`, `clean`, `commit` dentro un checkout; si legge dagli oggetti git al commit pin, mai dal working tree.
3. il ledger si scrive solo con `apply`. `frontend-extract` non lo tocca. Mai modificare a mano `claims.jsonl`, `evidence.ndjson` o `decisions.md`.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. Qui non ci sono prompt: la regola vale per la metà con il modello e per le fasi successive.
5. l'analisi è solo statica: niente crawl, niente applicazione in esecuzione, niente `as-is/fe/aria/` né `as-is/fe/tokens.json`. Il report dichiara «not run: static analysis only» e non va contraddetto.
6. `frontend-extract` copre l'intero perimetro (invariante 7): le slice scelte in fase 1 limitano solo la metà con il modello. Lo strato `frontend` e i file di `as-is/fe/` li produce il comando: non si modificano a mano, si rigenerano rilanciandolo.
7. ciò che il comando non sa leggere va in frontiera, e lo dici all'umano. Non completarlo a memoria e non aprire i sorgenti per «sistemarlo».
8. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
9. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`. Mai la modalità isolata di Python (`-I`).
