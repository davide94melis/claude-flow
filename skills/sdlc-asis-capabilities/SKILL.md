---
name: sdlc-asis-capabilities
description: Fase 6 as-is della mappa del codice esistente (brownfield) - raggruppa in modo deterministico il grafo dell'intero perimetro in capability su tre livelli (mappa, strato `capabilities`, tracciabilità, mappa dei servizi), poi un passo LLM dà a ogni capability un nome «verbo + oggetto» e giudica i claim dichiarati che la nominano, leggendo i soli payload delle slice scelte (con guardia di egress) e accettando solo risposte con citazioni verificate sul codice al commit pin. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-capabilities` o dice "fase 6 as-is", "capability as-is", "mappa delle capability"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Capabilities — fase 6 (mappa delle capability)

Due metà. La prima è deterministica e gira sull'**intero perimetro**: raggruppa il grafo in capability su tre livelli e scrive la mappa, lo strato `capabilities` del grafo, la tracciabilità e la mappa dei servizi. La seconda è l'unico passo LLM: un nome per capability e i verdetti sui claim dichiarati, dai **soli payload** delle slice comprate e accettati **solo se** ogni citazione si verifica sul codice al commit pin.

---

## Risoluzione Path

Come nelle altre skill SDLC:

1. **Profilo:** risolvi `SDLC_CFG` cercando `.sdlc-local.json` (fallback `.br-local.json`) in cwd e nelle sottocartelle (maxdepth 2). Su più progetti distinti (`MULTI`) chiedi all'utente con `AskUserQuestion`.
2. **Radice del progetto:** `CTX_ROOT` = `project_repo` (o `profiles_repo/profilo` in modalità legacy). È la `project_root` di ogni comando `sdlc-asis.py`.
3. **Lingua:** l'interazione segue `interaction_language` (`it`|`en`); i documenti generati dal pacchetto restano in inglese. Il prompt dei sottoagenti usa `language` di `args.json`.
4. **Launcher:** `python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" <comando> "$CTX_ROOT" …`. Mai la modalità isolata di Python (`-I`).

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

Risolvi la modalità con la **cascata standard** (flag `.sdlc-local.json` → keyword nel trigger → `AskUserQuestion`, default `classic`). Banner sempre a video. La modalità riguarda solo il passo LLM (passo 5): il resto è deterministico.

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-capabilities-names.js` (un agente per albero di primo livello).
- **`classic`** (default): nessun Workflow; il main loop legge **un payload alla volta** e produce lo stesso JSON, secondo le istruzioni del passo 5.
- **Capability check:** se il Workflow tool è assente o lo script non carica, **degrada a `classic`** con banner **COPERTURA RIDOTTA**. **Mai** escalation silenziosa a `deep`.

---

## Prerequisiti

- Fase 3 applicata: ci sono gli strati `scan` e `backend` del grafo e le regole nel ledger (`as-is/claims.jsonl`). Senza uno dei due strati `capabilities-build` esce con 2: rimanda a `sdlc-asis-scan` o a `sdlc-asis-backend`.
- Fase 1 completata: `as-is/slice-selection.json` esiste, e i checkout dei repo sono `ok` al commit pin (`sdlc-asis.py repos`). Senza selezione `capabilities-prepare` esce con 2. Solo i repo `access: granted` con commit pin vengono letti: dillo all'umano.
- **Limite noto (R04d-1), da dire all'umano all'inizio.** Le chiavi esterne accettate dalla fase 2 (i claim di relazione) pesano nel raggruppamento quando ci sono: le due tabelle di ogni relazione usata (tutte e due nel grafo e diverse fra loro) risultano più legate fra loro. `capabilities.yaml` dice in `relations_used` quante ne sono state usate e in `relations_skipped` quante saltate (una tabella fuori dal grafo, oppure una chiave su sé stessa). I due numeri si ricalcolano dal ledger ogni volta che i file della fase vengono riscritti, cioè con `capabilities-build` e con `apply`, mentre i gruppi restano quelli dell'ultima costruzione: se dopo la costruzione la fase 2 accetta altre chiavi esterne, si rilancia `capabilities-build`. Il file `as-is/int/file-interfaces.csv` (le interfacce a file) resta non letto finché la fase 5 (`sdlc-asis-integrations`) non ne fissa le colonne, e `capabilities.yaml` lo scrive in `not_read`.
- Per `deep`, il Workflow tool; altrimenti `classic` con COPERTURA RIDOTTA.

---

## Passi

Un exit 1 o 2 di un comando si riporta com'è (`error:` su stderr) e ci si ferma.

**1. `validate`**

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**2. `capabilities-build`** — copre l'**intero perimetro** (invariante 7), non solo le slice scelte: un raggruppamento ha senso solo sull'insieme. Dillo all'umano. Legge i cinque strati del grafo (mai lo strato `capabilities`) e scrive `as-is/capability-map.csv`, lo strato `capabilities`, `capabilities.yaml`, `traceability.csv` e `service-map.mmd`. Per ogni strato opzionale mancante (db, frontend, integrations) stampa un avviso `warning:` su stderr: riportali all'umano, la costruzione riesce lo stesso. Rilanciarlo con gli stessi input non cambia nulla e conserva gli id delle capability. Exit 1: il progetto non passa il gate, uno strato o la mappa precedente è malformato o incompleto, un claim di relazione è malformato o ripete una relazione già accettata da un altro claim (il messaggio ne riporta l'id: si corregge o si smentisce quel claim nella fase 2), oppure una riga di `claims.jsonl`, `evidence.ndjson`, `be/symbols.jsonl` o `inventory.jsonl` non è un oggetto JSON valido (il messaggio riporta il file e la riga: un ledger rotto non si costruisce sopra, e nulla viene scritto); exit 2: strato `scan` o `backend` o checkout mancanti.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" capabilities-build "$CTX_ROOT"
```

**3. `capabilities-prepare`** — costruisce un payload per albero di primo livello (il codice dei soli file comprati, più l'albero e le regole come testo) con guardia di egress (PII e segreti redatti, file di dati rifiutati) e scrive `$CTX_ROOT/as-is/.work/capabilities/args.json` con path assoluti dei payload. Stampa la stima di costo e una riga `skipped <albero>: <motivo>` per ogni albero escluso. Di default prepara tutti gli alberi da nominare; `--trees ID[,ID]` (gli id di primo livello) li restringe. Se `trees` di `args.json` è vuoto, per qualunque motivo (leggi le righe `skipped`: per esempio nessuna capability ha file comprati), non c'è nulla da nominare: dillo e salta al passo 9. In quel caso il passo 10 non si applica, perché non c'è stato nessun passo LLM.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" capabilities-prepare "$CTX_ROOT"
```

Exit 1: il gate, un'impostazione o un payload che la guardia di egress blocca (il messaggio riporta solo conteggi, mai i valori). Exit 2: mappa, selezione o checkout mancanti.

**4. ⏸ Stima di costo.** `capabilities-prepare` stampa due righe: la stima sul **solo payload** (token in ingresso e in uscita, dollari) e `with agent context: about N tokens`, che aggiunge il contesto fisso dell'agente (per lo più input in cache). Mostra all'umano **entrambe** (per albero leggi `estimates` in `"$CTX_ROOT/as-is/.work/capabilities/args.json"`), più gli alberi saltati col motivo. Digli che **i dollari coprono solo il payload**, che si lancia **un agente per albero**, e che la stima è prudente: conta due letture del payload, il workflow ne fa una. Chiedi conferma con `AskUserQuestion` prima di lanciare il passo LLM.

**5. Passo LLM** — solo sui payload.

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-capabilities-names.js` e `args` = il **contenuto** di `"$CTX_ROOT/as-is/.work/capabilities/args.json"` (il workflow ignora `skipped` e `estimates`; un `"model"` opzionale in `args` sostituisce il modello dei sottoagenti).
- **`classic`** (il default), senza Workflow tool:
  1. leggi `"$CTX_ROOT/as-is/.work/capabilities/args.json"` e prendi `trees` (per albero: `tree`, `payload_path`, `capabilities`: tutte le capability dell'albero, ciascuna con `id`, `level`, `parent`, `to_name` e `sources`), `declared` (i claim da confermare o smentire: `{id, statement, labels, trees}`), `language` (la lingua di nomi e descrizioni) e `prompt_version`;
  2. leggi (sola lettura) il testo del prompt di `${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-capabilities-names.js` (`buildNamePrompt`) e segui quelle istruzioni per nomi, verdetti e citazioni: sono la fonte delle istruzioni, non le riscrivi;
  3. **un payload alla volta**: per ogni albero leggi solo il file in `payload_path` (mai i sorgenti), dai un nome **solo** alle capability con `to_name: true` (le altre sono già nominate o non si nominano: servono a orientarti), citando soltanto i `sources` di quella capability; poi emetti i verdetti sui claim di quell'albero, solo con citazioni (un verdetto può riguardare qualsiasi capability dell'albero); passa all'albero dopo;
  4. scrivi `result.json` **esattamente nella forma di ritorno del workflow**: `{"partial": true, "prompt_version": "<da args>", "names": [{tree, capability, name, description, confidence, citations}], "verdicts": [{tree, claim_id, capability, verdict, rationale, citations}], "meta_run": {"trees": N, "failed": [<alberi falliti>], "named": N, "output_tokens": 0}}`. `output_tokens` resta 0: non è misurabile, e al passo 10 il costo effettivo è «n/d».

Un nome ha almeno due parole (verbo all'infinito più oggetto), al più 80 caratteri e niente due punti; la descrizione è una frase di al più 300 caratteri. Le citazioni sono `{source_file, locator, quote}` con locator `L<n>` o `L<a>-L<b>` e `quote` copiata dal payload, in un file della capability stessa. La sorgente `capability-map.csv#<albero>` del payload descrive la struttura e **non si cita**. Un nome o un verdetto senza citazioni verificabili verrà scartato al passo 7: non inventarle.

**6. Salva il risultato** in `"$CTX_ROOT/as-is/.work/capabilities/result.json"`. Il workflow non fa I/O: lo scrivi tu, e solo lì.

**7. `capabilities-ingest`** — controlla ogni citazione contro i sorgenti al commit pin e scrive `$CTX_ROOT/as-is/.work/capabilities/proposals.json`; accoda una riga a `as-is/cost-log.jsonl`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" capabilities-ingest "$CTX_ROOT" --result "$CTX_ROOT/as-is/.work/capabilities/result.json"
```

Stampa `created N, revised M, rejected K` e una riga `rejected: <cosa> -- <perché>` per ogni scarto. Exit 1: la mappa è cambiata dopo `capabilities-prepare` (qualcuno ha rilanciato `capabilities-build`: rifai dal passo 3), oppure c'erano nomi e non è nata nessuna proposta. Exit 2: risultato illeggibile o `args.json` mancante.

**8. ⏸ Gate proposte.** Mostra con `AskUserQuestion` i **nomi proposti** (capability, nome, descrizione, citazioni), gli **scarti con il motivo** e i **verdetti** sui claim dichiarati (`confirmed`/`refuted`). Un verdetto può rivedere un claim già confermato o già smentito, e `refuted` vince sempre. L'umano accetta tutto o sceglie gli id. Poi:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/capabilities/proposals.json" --by "<nome>" --accept "<id1>,<id2>"
```

`--accept all` solo se li accetta tutti; `--accept none` se li respinge tutti (il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`). **Attenzione:** le proposte lasciate fuori da `--accept` vengono respinte e registrate in `as-is/decisions.md` in modo permanente: dillo all'umano prima di applicare. `apply` rigioca anche lo strato `capabilities`, `capabilities.yaml`, `traceability.csv` e `service-map.mmd` con i nomi accettati. Exit 1 = rifiutato o annullato (ledger cambiato dopo `capabilities-ingest`: rifai dal passo 7). Se invece l'exit 1 arriva dopo le righe `applied N proposal(s)` e `rejected M proposal(s)`, che `apply` stampa quando ha scritto il ledger, i nomi e i verdetti accettati sono già nel ledger: non rifare dal passo 7, correggi la causa riportata su stderr (per esempio un claim di relazione malformato, da correggere o smentire nella fase 2) e rilancia `capabilities-build`, che riscrive anche i nomi già accettati.

**9. `validate`**

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**10. Costo stimato contro costo effettivo.** Se al passo 3 hai saltato al passo 9, questo passo non si applica. Altrimenti leggi l'ultima riga di `as-is/cost-log.jsonl` e riporta `estimated_tokens_in/out` contro `output_tokens`. `output_tokens` è l'output del workflow (differenza del contatore di budget fra fine e avvio dello script) ed è approssimato. In `classic`, dove l'output non è misurato, scrivi «n/d». Segnala scostamenti grandi: servono a tarare la prossima stima.

**11. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, escludendo i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e `as-is/.work`; committa solo su conferma, e il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 6 - capability, nomi e verdetti"
```

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Costo | dopo `capabilities-prepare` | `AskUserQuestion` con la stima | il passo LLM (passo 5) |
| ⏸ Proposte | dopo `capabilities-ingest`, prima di `apply` | `AskUserQuestion` su nomi, scarti, verdetti | scrittura nel ledger, solo con `apply --accept` |
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Nel passo 5 si aprono i file in `payload_path` e nient'altro; né nel repo né nei checkout. Le citazioni portano righe e testo del payload.
2. mai scrivere nei checkout né nei repo di codice. Si scrive solo sotto `as-is/` del `project_repo`; i checkout si leggono dagli oggetti git al commit pin.
3. il ledger si scrive solo con `apply`. `result.json` e `proposals.json` sono lavoro intermedio: non si modificano a mano e non si applicano da un altro percorso.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. I file di ruolo `data` sono già rifiutati dalla guardia di egress; se `capabilities-prepare` esce con 1 per un payload bloccato, non aggirarlo né rimuovere la redazione: riporta il conteggio all'umano.
5. un nome senza citazioni valide non esiste: non completare a memoria un `quote` o un `locator` che `capabilities-ingest` scarterebbe.
6. la sorgente `doc` dell'albero (`capability-map.csv#<albero>`) descrive la struttura e non si cita.
7. in `classic` un payload alla volta; in `deep` solo con il Workflow tool disponibile. Mai escalation silenziosa, mai degradazione senza banner COPERTURA RIDOTTA.
8. ogni decisione umana passa da `AskUserQuestion`; `--by` è il nome della persona che decide.
