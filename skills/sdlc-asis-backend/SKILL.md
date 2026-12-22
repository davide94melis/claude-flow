---
name: sdlc-asis-backend
description: Fase 3 as-is della mappa del codice esistente (brownfield) - estrazione deterministica di simboli, grafo del backend, confini transazionali, job e dead code candidato su tutto il perimetro, poi regole di business in forma EARS e verdetti sui claim dichiarati, estratti dall'LLM dai soli payload delle slice scelte (con guardia di egress) e verificati con citazioni sul codice al commit pin. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-backend` o dice "fase 3 as-is", "backend as-is", "regole di business as-is", "estrai le regole del backend"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Backend — fase 3 (simboli, grafo, regole di business)

Due metà. La prima è deterministica e gira su **tutto il perimetro**: simboli, call graph, confini transazionali, job, candidati dead code, matrice di copertura. La seconda è l'unico passo LLM: regole di business e verdetti sui claim dichiarati, estratti **solo dai payload** delle slice scelte in fase 1 e accettati **solo se** ogni citazione si verifica sul codice al commit pin.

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

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js` (un agente di estrazione e uno di critica per slice).
- **`classic`** (default): nessun Workflow; il main loop legge **un payload alla volta** e produce lo stesso JSON, secondo le istruzioni del passo 5.
- **Capability check:** se il Workflow tool è assente o lo script non carica, **degrada a `classic`** con banner **COPERTURA RIDOTTA**. **Mai** escalation silenziosa a `deep`.

---

## Prerequisiti

- Fase 1 completata: `as-is/slice-selection.json` esiste (`select`), e i checkout dei repo sono `ok` al commit pin (`sdlc-asis.py repos`). Se manca la selezione, `backend-prepare` esce con 2: rimanda a `sdlc-asis-scan`.
- Solo i repo `access: granted` con commit pin vengono letti (R36); gli altri il piano di slice li dichiara come non letti: dillo all'umano.
- Per `deep`, il Workflow tool; altrimenti `classic` con COPERTURA RIDOTTA.

---

## Passi

Un exit 1 o 2 di un comando si riporta com'è (`error:` su stderr) e ci si ferma.

**1. `validate`**

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**2. `backend-extract`** — su **tutto il perimetro**, non solo sulle slice scelte: i simboli, il grafo e il dead code hanno senso solo sull'insieme. Dillo esplicitamente all'umano. Scrive `as-is/be/` (simboli, confini transazionali, job, candidati dead code, `extraction-report.json`) e lo strato `backend` del grafo. Exit 1: il progetto non passa il gate; exit 2: checkout o git mancanti.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" backend-extract "$CTX_ROOT"
```

**3. `backend-prepare`** — costruisce i payload con guardia di egress (PII e segreti redatti, file di dati rifiutati) e scrive `$CTX_ROOT/as-is/.work/backend/args.json` con path assoluti dei payload; stampa la stima di costo e una riga `skipped <slice>: <motivo>` per ogni slice esclusa (default: le slice della selezione; `--slices` le sostituisce).

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" backend-prepare "$CTX_ROOT"
```

Exit 1: il gate, un'impostazione o un payload che la guardia di egress blocca (il messaggio riporta solo conteggi, mai i valori).

**4. ⏸ Stima di costo.** `backend-prepare` stampa due righe: la stima sul **solo payload** (token in ingresso e in uscita, costo in dollari) e `with agent context: about N tokens`, che aggiunge il contesto fisso degli agenti (per lo più input in cache). Mostra all'umano **entrambe** (per slice leggi `estimates` in `"$CTX_ROOT/as-is/.work/backend/args.json"`, e in totale), più le slice saltate col motivo, e dì che **i dollari coprono solo il payload**: in modalità `deep` ogni slice lancia 2 agenti (estrazione e critica) da circa 100.000 token di contesto ciascuno (calibrazione del pilota: 858.996 token effettivi contro 47.252 stimati sul payload). Chiedi conferma con `AskUserQuestion` prima di lanciare il passo LLM.

**5. Passo LLM** — solo sui payload.

- **`deep`**: Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js` e `args` = il **contenuto** di `"$CTX_ROOT/as-is/.work/backend/args.json"` (il workflow ignora `skipped` e `estimates`; un `"model"` opzionale in `args` sostituisce il modello dei sottoagenti).
- **`classic`** (il default), senza Workflow tool:
  1. leggi `"$CTX_ROOT/as-is/.work/backend/args.json"` e prendi `declared` (i claim da confermare o smentire: `{id, statement, slices}`), `language` (la lingua degli `statement`), `prompt_version` e `slices`;
  2. leggi (sola lettura) il testo dei prompt di `${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js` (`buildExtractPrompt`, `buildCritiquePrompt`) e segui quelle istruzioni per estrazione, critica e citazioni: sono la fonte delle istruzioni, non le riscrivi;
  3. **un payload alla volta**: per ogni slice leggi solo il file in `payload_path` (mai i sorgenti), estrai regole e verdetti, fai la critica (tieni o scarta ogni regola, con il motivo), poi passa alla slice dopo. I verdetti valgono solo sui claim `declared` di quella slice e solo con citazioni;
  4. scrivi `result.json` **esattamente nella forma di ritorno del workflow**: `{"partial": true, "prompt_version": "<da args>", "rules": [{slice, statement, given, when, then, confidence, citations}], "dropped": [{slice, statement, reason}], "verdicts": [{slice, claim_id, verdict, rationale, citations}], "meta_run": {"slices": N, "failed": [<slice fallite>], "extracted": N, "kept": N, "output_tokens": 0}}`. `output_tokens` resta 0: non è misurabile, e al passo 10 il costo effettivo è «n/d».

Il formato di una regola: `statement` in forma EARS, `given`, `when`, `then`, `confidence` (0-1) e **citazioni** `{source_file, locator, quote}` con locator `L<n>` o `L<a>-L<b>` e `quote` copiata dal payload. Un verdetto: `claim_id`, `verdict` (`confirmed`|`refuted`), `rationale` e citazioni. Una regola senza citazioni verificabili verrà scartata al passo 7: non inventarle.

**6. Salva il risultato** in `"$CTX_ROOT/as-is/.work/backend/result.json"`. Il workflow non fa I/O: lo scrivi tu, e solo lì.

**7. `backend-ingest`** — controlla ogni citazione contro i sorgenti al commit pin (sorgente del payload, locator esistente, `quote` presente nello span redatto) e scrive `$CTX_ROOT/as-is/.work/backend/proposals.json`; accoda una riga a `as-is/cost-log.jsonl`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" backend-ingest "$CTX_ROOT" --result "$CTX_ROOT/as-is/.work/backend/result.json"
```

Stampa `created N, revised M, rejected K` e una riga `rejected: <cosa> -- <perché>` per ogni scarto. Exit 1: c'erano regole e sono state scartate tutte.

**8. ⏸ Gate proposte.** Mostra con `AskUserQuestion` le **regole create** (con le loro citazioni), gli **scarti con il motivo** e i **verdetti** sui claim dichiarati (`confirmed`/`refuted`; a parità `refuted` vince). L'umano accetta tutto o sceglie gli id. Poi:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/backend/proposals.json" --by "<nome>" --accept "<id1>,<id2>"
```

`--accept all` solo se li accetta tutti; `--accept none` se li respinge tutti (il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`). **Attenzione:** le proposte lasciate fuori da `--accept` vengono respinte e registrate in `as-is/decisions.md` in modo permanente: dillo all'umano prima di applicare. `apply` rende anche `as-is/be/rules.jsonl`. Exit 1 = rifiutato o annullato (ledger cambiato dopo `backend-ingest`: rifai dal passo 7).

**9. `validate`**

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**10. Costo stimato contro costo effettivo.** Leggi l'ultima riga di `as-is/cost-log.jsonl` e riporta `estimated_tokens_in/out` contro `output_tokens`. `output_tokens` è l'output del workflow (la differenza fra il contatore di budget alla fine e all'avvio dello script, non il contatore dell'intero turno) ed è approssimato: include i token che il loop principale produce mentre il workflow gira. In `classic`, dove l'output non è misurato, scrivi «n/d». Segnala scostamenti grandi: servono a tarare la prossima stima.

**11. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, escludendo i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e `as-is/.work`; committa solo su conferma, e il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 3 - backend, regole di business e verdetti"
```

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Costo | dopo `backend-prepare` | `AskUserQuestion` con la stima | il passo LLM (passo 5) |
| ⏸ Proposte | dopo `backend-ingest`, prima di `apply` | `AskUserQuestion` su regole, scarti, verdetti | scrittura nel ledger, solo con `apply --accept` |
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Nel passo 5 si aprono i file in `payload_path` e nient'altro; né nel repo né nei checkout. Le citazioni portano righe e testo del payload.
2. mai scrivere nei checkout né nei repo di codice. Si scrive solo sotto `as-is/` del `project_repo`; i checkout si leggono dagli oggetti git al commit pin.
3. il ledger si scrive solo con `apply`. `result.json` e `proposals.json` sono lavoro intermedio: non si modificano a mano e non si applicano da un altro percorso.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. I file di ruolo `data` sono già rifiutati dalla guardia di egress; se `backend-prepare` esce con 1 per un payload bloccato, non aggirarlo né rimuovere la redazione: riporta il conteggio all'umano.
5. una regola senza citazioni valide non esiste: non completare a memoria un `quote` o un `locator` che `backend-ingest` scarterebbe.
6. in `classic` un payload alla volta; in `deep` solo con il Workflow tool disponibile. Mai escalation silenziosa, mai degradazione senza banner COPERTURA RIDOTTA.
7. ogni decisione umana passa da `AskUserQuestion`; `--by` è il nome della persona che decide.
