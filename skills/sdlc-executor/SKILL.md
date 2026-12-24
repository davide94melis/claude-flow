---
name: sdlc-executor
description: Esegue i task del piano di implementazione generato da sdlc-analyzer. Ogni sviluppatore/agente usa questa skill per lavorare le proprie task assegnate, con sottoagenti Claude che implementano codice e test mentre l'agente principale coordina, verifica e traccia il progresso. Supporta qualsiasi composizione di repository — il progetto può avere una o più repo con nomi arbitrari. Usa questa skill quando l'utente dice "lavora il task", "inizia a lavorare", "esegui il piano", "sono lo sviluppatore X", "devo lavorare le mie task", "task executor", "esegui task", o qualsiasi variazione che implichi l'inizio della lavorazione di task da un piano di implementazione (BR / AFU / Piano). Attivala anche quando l'utente menziona un file di progresso o chiede di riprendere il lavoro su task assegnate.
---

# SDLC Executor — Esecuzione Task da TASKS

Questa skill è il complemento operativo di `sdlc-analyzer`. Mentre `sdlc-analyzer` analizza un'AFU e genera PLAN + TASKS, questa skill permette a ogni sviluppatore (assistito da un agente Claude Code) di eseguire le proprie task assegnate.

L'agente principale coordina il lavoro, delega l'implementazione a sottoagenti, verifica i risultati e tiene aggiornato il file di progresso.

---

## Risoluzione Path (modalita' duale: standalone | legacy)

Tutte le operazioni su file plan avvengono nella **project_repo** (modalita' standalone, una repo per progetto) o nella repo `deloitte-profiles` (modalita' legacy), **non** nella repo del codice applicativo. Il codice del progetto continua a essere scritto nelle repo del progetto.

### Discovery del profilo (master-folder aware)

Le skill possono partire dalla **root della repo di specifiche** (dove vive `.sdlc-local.json`) **oppure** da una **master-folder** di progetto che contiene le sottocartelle di tutte le repo (backend, frontend, `*-specs`, ...). In quest'ultimo caso il marker non e' in cwd ma in una sottocartella. Risolvi il profilo **prima** di leggere il config, impostando `SDLC_CFG` (path assoluto del file di config risolto):

```bash
SDLC_CFG=""
if   [ -f ".sdlc-local.json" ]; then SDLC_CFG="$PWD/.sdlc-local.json"
elif [ -f ".br-local.json"   ]; then SDLC_CFG="$PWD/.br-local.json"
else
  # sottocartelle immediate (maxdepth 2): marker .sdlc-local.json poi legacy .br-local.json
  CANDS=$(find . -maxdepth 2 \( -name .sdlc-local.json -o -name .br-local.json \) 2>/dev/null)
  # dedup per PROGETTO (chiave = project_repo | profiles_repo/profilo): molte config di un solo
  # progetto collassano in UNA scelta; restano righe distinte solo per progetti diversi.
  UNIQ=$(printf '%s\n' "$CANDS" | while IFS= read -r f; do
    [ -z "$f" ] && continue
    key=$(grep -oP '"project_repo"\s*:\s*"\K[^"]+' "$f" 2>/dev/null)
    [ -z "$key" ] && key="$(grep -oP '"profiles_repo"\s*:\s*"\K[^"]+' "$f" 2>/dev/null)/$(grep -oP '"profilo"\s*:\s*"\K[^"]+' "$f" 2>/dev/null)"
    printf '%s\t%s\n' "$key" "$f"
  done | sort -u -t"$(printf '\t')" -k1,1)
  N=$(printf '%s\n' "$UNIQ" | grep -c .)
  if   [ "$N" -eq 1 ]; then SDLC_CFG=$(printf '%s' "$UNIQ" | cut -f2)
  elif [ "$N" -gt 1 ]; then echo "MULTI"; printf '%s\n' "$UNIQ" | cut -f2
  fi
fi
echo "SDLC_CFG=${SDLC_CFG:-<none>}"
```

- **1 progetto** → usa `SDLC_CFG`. Prosegui col blocco di lettura sotto.
- **`MULTI`** (piu' progetti DISTINTI) → mostra i candidati e **chiedi all'utente** quale progetto lavorare (`AskUserQuestion`), imposta `SDLC_CFG` di conseguenza, e ancora ogni operazione git ai repo di quel progetto.
- **nessun candidato** → comportamento invariato: applica la sezione "Se ne' `.sdlc-local.json` ne' `.br-local.json` esistono" sotto.

Da qui in poi, i comandi che seguono referenziano `.br-local.json` per continuita' storica: **applicali a `"$SDLC_CFG"`** (il file risolto). Il suffisso `-specs` NON e' una chiave — il marker e' la presenza del file di config; il suffisso puo' servire solo come hint di ordinamento tra candidati.

### Lettura del file di configurazione locale (`.sdlc-local.json` con fallback `.br-local.json`)

**Lettura compatibile**: il file di configurazione locale può chiamarsi `.sdlc-local.json` (nuovo nome, raccomandato) oppure `.br-local.json` (nome legacy, ancora supportato). Cerca PRIMA `.sdlc-local.json`; se non esiste, fa fallback a `.br-local.json`. Se nessuno dei due esiste, ferma e chiedi all'utente di eseguire `/sdlc-profile-setup`.

Se trovi solo `.br-local.json` (profilo legacy), emetti questo warning soft prima di procedere:

> Nota: profilo legacy `.br-local.json` rilevato. Funziona, ma il nuovo nome è `.sdlc-local.json`. Verrà migrato automaticamente al prossimo `/sdlc-profile-setup`, oppure puoi rinominarlo manualmente quando vuoi.

I comandi `bash` seguenti sono scritti referenziando `.br-local.json` per chiarezza storica — applica equivalentemente la stessa logica al file effettivamente trovato (sia `.sdlc-local.json` che `.br-local.json`).

All'avvio, leggi il file (priorità `.sdlc-local.json`, fallback `.br-local.json`) dalla root della repo corrente:

```bash
# Esempio con .br-local.json — equivalente per .sdlc-local.json
cat "$SDLC_CFG" 2>/dev/null
```

La presenza del campo `project_repo` o `profiles_repo` discrimina la modalita':

```bash
if grep -q '"project_repo"' "$SDLC_CFG" 2>/dev/null; then
  MODE="standalone"
  PROJECT_REPO=$(grep -oP '"project_repo"\s*:\s*"\K[^"]+' "$SDLC_CFG")
  PROJECT_NAME=$(grep -oP '"project_name"\s*:\s*"\K[^"]+' "$SDLC_CFG")
  BASE_PATH="$PROJECT_REPO/plans"
  CONST_PATH="$PROJECT_REPO/constitution"
  GIT_REPO_PATH="$PROJECT_REPO"
elif grep -q '"profiles_repo"' "$SDLC_CFG" 2>/dev/null; then
  MODE="legacy"
  PROFILES_REPO=$(grep -oP '"profiles_repo"\s*:\s*"\K[^"]+' "$SDLC_CFG")
  PROFILO=$(grep -oP '"profilo"\s*:\s*"\K[^"]+' "$SDLC_CFG")
  PROJECT_NAME="$PROFILO"
  BASE_PATH="$PROFILES_REPO/$PROFILO/plans"
  CONST_PATH="$PROFILES_REPO/$PROFILO/constitution"
  GIT_REPO_PATH="$PROFILES_REPO"
fi
```

| Modalita' | `BASE_PATH` | `CONST_PATH` | Stati supportati |
|---|---|---|---|
| Standalone | `$PROJECT_REPO/plans` | `$PROJECT_REPO/constitution` | `draft`, `todo`, `in-progress`, `done` |
| Legacy | `$PROFILES_REPO/$PROFILO/plans` | `$PROFILES_REPO/$PROFILO/constitution` | `todo`, `in-progress`, `done` |

> **Nota**: `plans/draft/` esiste solo in modalita' standalone — area dove Solaria authora l'AFU prima dell'handoff (Fase 1c). Le skill SDLC ignorano `draft/` (e' Solaria-side) tranne `sdlc-reviewer` e `sdlc-clarify` quando esplicitamente invocate su un draft.

### Se né `.sdlc-local.json` né `.br-local.json` esistono

Ferma l'esecuzione e avvisa:

> Nessun file di configurazione locale trovato (`.sdlc-local.json` né `.br-local.json` legacy). Devi prima eseguire `/sdlc-profile-setup`, che ti chiedera' se vuoi configurare in **modalita' standalone** (raccomandato per nuovi progetti, una repo per progetto con cartella `dataset/` Solaria-side) o **modalita' legacy** (progetti gia' esistenti in `deloitte-profiles`).

### Sincronizzazione prima della lettura

```bash
git -C "$GIT_REPO_PATH" pull origin main --quiet
```

### Commit e push dopo la scrittura

```bash
git -C "$GIT_REPO_PATH" add .
git -C "$GIT_REPO_PATH" commit -m "<messaggio>"
git -C "$GIT_REPO_PATH" push origin main --quiet
```

---

## Changelog globale del progetto (#3)

L'executor è il **writer primario** del changelog globale `CHANGELOG.md` (storia append-only cross-piano, sintetica, con puntatori a commit + PROGRESS). Contratto completo (formato, write-contract condiviso, read-first): **[`references/CHANGELOG-contract.md`](references/CHANGELOG-contract.md)** — rispettalo alla lettera. Helper: `python "${SCRIPTS}/changelog.py"` (stdlib, **niente jq**), dove `${SCRIPTS}` = `${CLAUDE_PLUGIN_ROOT}/scripts` (plugin) o `<claude-flow>/scripts` (SoT).

**Risoluzione path:** `PROJECT_ROOT="$(dirname "$BASE_PATH")"` → `CHANGELOG_PATH="$PROJECT_ROOT/CHANGELOG.md"` (root della repo specifiche/profilo, sibling di `plans/`; un changelog per progetto).

**Bootstrap + backfill (una tantum, all'avvio, dopo il pull):**

```bash
python "${SCRIPTS}/changelog.py" init --file "$CHANGELOG_PATH" --project "<PROJECT_NAME>"   # no-op se esiste
# backfill opzionale dell'indice dai piani già presenti (nessun feed retroattivo per-task):
#   per ogni piano in in-progress/ e done/ → upsert-plan con status/period/tasks/PROGRESS
```

**Read-first (dopo il pull, prima di lavorare):** consulta il changelog per capire cosa è già stato fatto (evita di rilavorare piani/task done, consapevolezza impatto):

```bash
[ -f "$CHANGELOG_PATH" ] && sed -n '/^## Piani/,/^## Attività/p' "$CHANGELOG_PATH"
```

**Cattura commit-ref (read-only, mai commit sul codice):** dopo che il dev ha committato+pushato e confermato (vedi "Suggerimento commit"), leggi gli short-SHA nuovi dalla base al branch della task, per repo:

```bash
for R in <repo-codice della task>; do
  SIGLA=<sigla della repo R>
  git -C "$R" log --pretty=%h "<branch-base>..<branch-task-repo-R>" | head -1   # SHA del commit del sotto-step
done   # componi "SIGLA@sha" (uno per repo), es. "BE@1a2b3c4,FE@9a8b7c6"
```

Le scritture sul changelog seguono la **stessa disciplina single-writer** del PROGRESS (pull → `changelog.py` → add → commit `[sdlc-changelog] <evento>` → push) sulla repo specifiche/profilo. **Mai** auto-commit sul codice. L'helper è idempotente (doppio append = no-op).

---

## Caricamento contesto progetto (CONST + PROFILE)

Dopo aver risolto i path con l'helper di detection sopra, prima di eseguire qualsiasi altra fase carica i due file di costituzione del progetto:

```bash
git -C "$GIT_REPO_PATH" pull origin main --quiet
cat "$CONST_PATH/CONST.json"
cat "$CONST_PATH/PROFILE.json"
```

**Errori di loading (uniformi per tutte le skill SDLC):**

| Caso | Messaggio all'utente | Azione |
|---|---|---|
| Né `.sdlc-local.json` né `.br-local.json` (legacy) presenti | "Esegui prima `/sdlc-profile-setup` scegliendo modalita' standalone o legacy" | Stop |
| `CONST.json` manca, `PROFILE.json` esiste | "Il progetto `<PROJECT_NAME>` non ha CONST.json. Eseguire `python ${CLAUDE_PLUGIN_ROOT}/scripts/migrate-profile-split.py --apply` per generarlo dal template, oppure crearlo a mano partendo dal template `${CLAUDE_PLUGIN_ROOT}/skills/sdlc-profile-setup/_const-template.json`." | Stop |
| `PROFILE.json` manca, `CONST.json` esiste | "Il progetto `<PROJECT_NAME>` non ha PROFILE.json. Stato inconsistente — il profilo e' incompleto. Ripristinare da git history o rifare il setup." | Stop |
| Entrambi mancano, esiste `profile.json` (legacy) | "Profilo in formato vecchio (pre-split CONST/PROFILE). Eseguire `python ${CLAUDE_PLUGIN_ROOT}/scripts/migrate-profile-split.py --apply` per fare lo split automaticamente." | Stop |
| JSON malformed | Mostra errore di parse + path | Stop |

**Semantica d'uso:**

- **CONST** = vincoli inviolabili per ogni output generato. Ogni piano, task, fix, review, bug analysis che produci DEVE rispettare:
  - `inviolable_principles` (security/a11y/responsiveness/privacy)
  - `quality_standards` (coverage, error handling, logging, performance)
  - `code_style` (limiti dimensionali, no magic numbers)
  - `git_workflow` (branch/commit pattern)
  - `architectural_patterns` (layering, response envelope, AAA, validazione boundary)
- **PROFILE** = "lingua" del progetto. Usa i dettagli (tech stack, repositories con sigle, dominio, glossario, design system) per nominare le task con le sigle corrette, proporre snippet con il framework/versione giusti, usare il vocabolario di dominio, e riferire componenti del design system.

Entrambi i file restano disponibili come contesto per tutta la durata della skill.

---

## Lingua di interazione e degli artefatti

La lingua di **interazione** (conversazione con l'utente) e' persistita in `.sdlc-local.json` (fallback `.br-local.json`) nel campo flat `interaction_language` (`it` | `en`). Risoluzione (grep-compatibile, niente `jq`):

```bash
INTERACTION_LANG=$(grep -oP '"interaction_language"\s*:\s*"\K(it|en)' "$SDLC_CFG" 2>/dev/null)
```

- Se `INTERACTION_LANG` e' vuoto (campo assente, es. profilo pre-esistente): **chiedi una volta** all'utente `it`/`en` (`AskUserQuestion`), poi **persisti** aggiungendo `"interaction_language": "<scelta>"` a `"$SDLC_CFG"` (staging con messaggio `[sdlc-config] set interaction_language`). **Nessun default silenzioso.**
- Tutta la **comunicazione conversazionale** con l'utente segue `INTERACTION_LANG`.

**Lingua degli artefatti prodotti (regola per classe, indipendente da `INTERACTION_LANG`):**

| Classe | Artefatti | Lingua |
|---|---|---|
| Dev-facing | gap report/PLAN, TASKS, PROGRESS, bug report, codice, messaggi di commit, report estimator, report progress | **Solo inglese (EN)** |
| Funzionale/end-user | CLARIFY (lato skill); AFU, playbook, report a11y (lato Solaria) | Lingua di interazione/prodotto **+ copia EN** (`<nome>.en.<ext>`) |
| Mockup | copy UI (lato Solaria) | Solo lingua utente finale (nessuna copia EN) |

> Questa skill produce artefatti **dev-facing → sempre in EN**, indipendentemente da `INTERACTION_LANG` (che governa solo la conversazione). *(Eccezione: `sdlc-reviewer`/`sdlc-clarify` producono anche il CLARIFY, funzionale → vedi la loro sezione dedicata.)*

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

Ogni skill SDLC può girare in due modalità:

- **`classic`** (default) — esecuzione sequenziale, leggera, pochi token. È il comportamento storico.
- **`deep`** — orchestrazione parallela multi-agent (Workflow tool) + verifica adversariale: più lenta e costosa, ma più esaustiva.

> **Mai escalation silenziosa.** Non si passa a `deep` (con la relativa spesa) senza una scelta esplicita — flag persistente o conferma dell'utente. Default globale = `classic`.

### Risoluzione della modalità (cascata, in ordine di precedenza)

1. **Flag persistente** in `.sdlc-local.json` (fallback `.br-local.json`) — la sorgente automatica a precedenza più alta. Campi *flat* (grep-compatibili, niente `jq`):

   ```bash
   LOCAL_CFG="$SDLC_CFG"
   ORCH_MODE=$(grep -oP '"orchestration_mode"\s*:\s*"\K[^"]+' "$LOCAL_CFG" 2>/dev/null);  ORCH_MODE=${ORCH_MODE:-classic}
   ORCH_DEPTH=$(grep -oP '"orchestration_depth"\s*:\s*"\K[^"]+' "$LOCAL_CFG" 2>/dev/null); ORCH_DEPTH=${ORCH_DEPTH:-standard}
   ORCH_MAXC=$(grep -oP '"orchestration_max_concurrency"\s*:\s*\K[0-9]+' "$LOCAL_CFG" 2>/dev/null); ORCH_MAXC=${ORCH_MAXC:-10}
   ORCH_PANEL=$(grep -oP '"orchestration_verifier_panel"\s*:\s*\K[0-9]+' "$LOCAL_CFG" 2>/dev/null); ORCH_PANEL=${ORCH_PANEL:-3}
   ```

2. **Keyword nel trigger** ("a fondo", "esaustivo", "in parallelo", "ultracode") — override per singola invocazione, ma **declassata sotto il flag**: una scelta `classic` deliberata nel flag NON viene scavalcata da una keyword ambigua. Ogni escalation verso `deep` innescata da keyword **passa da conferma esplicita** (AskUserQuestion) prima di spendere.

3. **AskUserQuestion** quando né flag né keyword hanno deciso. Con **auto-suggeritore**: se la dimensione del lavoro supera una soglia (≥3 repo, ≥25 task, ondata ≥8 bug, changelog AFU ampio) proponi `deep` mostrando il razionale, **ma la pre-selezione resta `classic`** (no spesa a sorpresa).

**`/effort ultracode` di sessione**: se attivo a livello sessione, la **prima** skill SDLC invocata chiede **una volta** se applicare `deep` a tutte le skill SDLC della sessione, poi ricorda la risposta.

### Banner di modalità (sempre a video prima del lavoro pesante)

- `deep`:  *"Eseguo in modalità Workflow+approfondita: ~N agent, più lento/costoso."*
- `classic`: *"Modalità classica (sequenziale)."*

### Esecuzione `deep` — invocazione del Workflow tool

In `deep`, la skill **istruisce Claude a invocare il Workflow tool**: con lo script dedicato in `workflows/` per le skill *heavy* (`sdlc-analyzer`, `sdlc-executor`, `sdlc-debug`, `sdlc-updater`, `sdlc-reviewer` — vero fan-out + `adversarial-verify` + `completeness-critic` + `isolation:'worktree'`), oppure con un singolo sub-step di `completeness/coherence-critic` per le skill *light* (`sdlc-estimator`, `sdlc-clarify`, `sdlc-progress-report`, `sdlc-profile-setup`). Gli schema JSON vivono **negli script `workflows/*.js`**, non qui.

### Capability check + degradazione (assume-disponibile + fallback esplicito)

**Nessun probe preventivo**: procedi assumendo il Workflow tool presente. Se l'invocazione **non è possibile** (tool assente) **oppure fallisce/non completa**:

1. banner a video: *"Workflow tool non disponibile: eseguo in modalità classica sequenziale."*;
2. prosegui nel ramo `classic` usando la mappa di fallback sotto;
3. inserisci in testa all'artefatto prodotto (PLAN/CLARIFY/gap report/...) il banner **"COPERTURA RIDOTTA — prodotto senza completeness-critic/adversarial-verify"**. La degradazione è **rumorosa**, mai silenziosa: gli artefatti `classic` e `deep` NON sono equivalenti.

> Due casi distinti: (a) **Workflow tool assente / non parte** → fallback completo a `classic` (sopra). (b) **Barriera parziale** (il workflow parte ma k/N agent falliscono) → lo script ritorna i k riusciti come *proposte non applicate*; i file source-of-truth NON vengono scritti parzialmente; l'agente principale presenta lo stato e l'utente decide.

### Mappa di fallback `deep` → `classic`

| Primitiva `deep` | Fallback `classic` |
|---|---|
| `parallel` / `pipeline` | loop sequenziale sugli stessi thunk (comportamento attuale) |
| `agent({agentType, schema})` | "leggi `${CLAUDE_PLUGIN_ROOT}/agents/<agentType>.md` e lancia un Task" + parsing MD |
| `adversarial-verify` / `judge-panel` | singola verifica `sdlc-work-verifier` inline |
| `completeness-critic` | checklist manuale già presente nella skill |
| `loop-until-dry` | ciclo fix/riverifica già descritto |

### Invarianti inviolabili (in ENTRAMBE le modalità)

1. Tutti i gate di conferma utente ("mai procedere senza conferma").
2. Mai auto-commit sulle repo di **codice**.
3. Il sottoagente implementa, l'agente principale coordina.
4. Scritture sui file source-of-truth (PROGRESS, BUG_REPORT, CLARIFY, PLAN/TASKS) sempre **single-writer serializzato** (pull→edit→commit→push).
5. Gli agent di verifica/esplorazione restano **read-only**.
6. Barriere obbligatorie dove la fase a valle richiede lo stato completo (prima della gap-synthesis, tra wave, prima della presentazione unica dell'auto-detect).

---

## Fase 1 — Raccolta Input

Poni ogni domanda singolarmente, aspetta la risposta, poi passa alla successiva.

### Domanda 1 — File del piano

Prima di chiedere, sincronizza la repo profili e verifica se esiste la struttura `plans/` nel profilo. Cerca cartelle dei Piani nelle tre aree:

```bash
git -C "$GIT_REPO_PATH" pull origin main --quiet
ls -d "$BASE_PATH/todo"/*/ "$BASE_PATH/in-progress"/*/ "$BASE_PATH/done"/*/ 2>/dev/null
```

**Se trovi cartelle dei Piani**, elencale e proponi:

> Ho trovato queste cartelle dei Piani:
> - `$BASE_PATH/todo/2026-04-28_booking-v2/` (contiene PLAN.md, TASKS.md)
> - `$BASE_PATH/in-progress/2026-04-15_monitoraggio/` (contiene PROGRESS.md)
>
> Quale vuoi lavorare? Oppure dammi i path manualmente.

**Se non trovi nulla**, chiedi:

> Per iniziare mi servono i file generati da sdlc-analyzer:
> 1. **PLAN** — il file `PLAN.md`
> 2. **TASKS** — il file `TASKS.md`
> 3. **File di Progresso** — se esiste gia' un file `PROGRESS.md`, dammi il path. Se non esiste ancora, lo creo io.

Leggi tutti i file forniti. Estrai dal gap report e dal piano:
- La lista di tutti i codebase menzionati (con i path originali)
- La lista di tutti i file di documentazione menzionati (con i path originali)
- La lista completa delle task con owner, dipendenze e stato

### Spostamento in `plans/in-progress/`

Quando lo sviluppatore conferma e la lavorazione sta per iniziare, sposta l'intera cartella del Piano da `$BASE_PATH/todo/` a `$BASE_PATH/in-progress/` (se non e' gia' li'):

```bash
git -C "$GIT_REPO_PATH" mv "<profilo>/plans/todo/<YYYY-MM-DD>_<nome>/" "<profilo>/plans/in-progress/"
git -C "$GIT_REPO_PATH" add .
git -C "$GIT_REPO_PATH" commit -m "[sdlc-executor] <nome>: avvio lavorazione, spostato in in-progress"
git -C "$GIT_REPO_PATH" push origin main --quiet
```

Il file di progresso viene creato (o cercato) dentro la cartella del Piano in `$BASE_PATH/in-progress/`.

### Domanda 2 — Path dei codebase locali

Dal report e dal piano, estrai tutti i nomi e le sigle dei codebase/repository referenziati. Per ognuno, chiedi il path locale:

> Il piano fa riferimento a queste repository:
> [per ogni repo trovata nei file:]
> - **<Nome> (<SIGLA>)** — path nel piano: `<path dal report>`
>
> Conferma i path locali di ogni repository che hai disponibile.
> Se una repo non ti serve per le tue task, dimmelo.

### Domanda 3 — Path della documentazione locale

Dal report, estrai i nomi dei file di documentazione referenziati. Per ognuno, chiedi il path locale:

> Il report fa riferimento a questi documenti:
> - **AFU**: `<nome file originale>`
> - **Mockup**: `<nome file originale>`
> - [altri file]
>
> Dammi i path locali di quelli che hai disponibile. Se non li hai tutti, non è un problema — lavoreremo dal gap report che contiene già i dettagli estratti.

### Domanda 4 — Identità sviluppatore

> Chi sei? Il piano elenca questi sviluppatori:
> [lista degli sviluppatori dal piano con ruolo e seniority]
>
> Dimmi quale sei.

Dopo l'identificazione, mostra le task assegnate a quello sviluppatore con il loro stato attuale (dal file di progresso se esiste, altrimenti tutte a 0%).

### Riepilogo e conferma

> Riepilogo:
> - Sviluppatore: [nome] ([ruolo/area] [seniority])
> - Repository disponibili:
>   [per ognuna: Nome (SIGLA) → path locale]
> - Documentazione disponibile: [lista con path locali]
> - Task assegnate: [N task]
>
> [Tabella task con ID, nome, dipendenze, stato attuale]
>
> Confermo e procedo?

Procedi solo dopo la conferma.

---

## Fase 2 — Gestione del File di Progresso

### Se il file non esiste — Crealo

Crea il file `PROGRESS.md` nella stessa cartella del Piano (es. `$BASE_PATH/in-progress/<YYYY-MM-DD>_<nome>/PROGRESS.md`), con questa struttura:

```
# Progresso Implementazione [Nome Piano]

Data creazione: `<data>`
Ultimo aggiornamento: `<data e ora>`

## Riepilogo

| Metrica | Valore |
|---|---|
| Task totali | N |
| Completate | 0 |
| In corso | 0 |
| Da iniziare | N |
| Bloccate | 0 |
| Progresso complessivo | 0% |

## Stato Task

| ID | Attività | Owner | Progresso | Stato | Branch | Note |
|---|---|---|---:|---|---|---|
| T-001 | [Nome] | [Dev] | 0% | Da iniziare | — | — |
| T-002 | [Nome] | [Dev] | 0% | Da iniziare | — | — |
[tutte le task dal piano]

## Log Attività

[Cronologia delle attività svolte, aggiornata automaticamente]

### <data>
- [Nessuna attività registrata]
```

### Se il file esiste — Leggilo e sincronizza

Leggi il file di progresso e verifica che sia allineato con il piano. Se ci sono task nel piano che mancano dal progresso (es. il piano è stato aggiornato), aggiungile. Mostra allo sviluppatore lo stato attuale delle sue task.

### Aggiornamento del progresso

Aggiorna il file di progresso a ogni cambio di stato significativo:
- Quando una task passa a "In corso"
- Quando un sottoagente completa una parte del lavoro (aggiorna la %)
- Quando una task viene completata
- Quando una task risulta bloccata

Aggiorna sempre il campo "Ultimo aggiornamento" e aggiungi una riga al Log Attività.

**Dopo ogni aggiornamento del PROGRESS.md, esegui commit + push sulla repo profili**, in modo che il progresso sia immediatamente visibile a tutti gli altri sviluppatori:

```bash
git -C "$GIT_REPO_PATH" add "<profilo>/plans/in-progress/<data>_<nome>/PROGRESS.md"
git -C "$GIT_REPO_PATH" commit -m "[sdlc-progress] <task-id> -> <progresso>%"
git -C "$GIT_REPO_PATH" push origin main --quiet
```

---

## Fase 3 — Lavorazione Task

### Selezione della prossima task

Presenta le task assegnate allo sviluppatore in ordine di priorità (P0 > P1 > P2), rispettando le wave del piano:

> Le tue task assegnate:
>
> | # | ID | Attività | Priorità | Wave | Dipendenze | Stato |
> |---|---|---|---|---|---|---|
> | 1 | T-001 | ... | P0 | Wave 1 | Nessuna | Da iniziare |
> | 2 | T-005 | ... | P0 | Wave 2 | T-001 | Da iniziare |
>
> Vuoi procedere con **T-001 — [nome]**?

Aspetta la conferma dello sviluppatore prima di iniziare qualsiasi lavoro.

**Nota sulle merge task (T-MERGE-*)**: le merge task sono task speciali che non richiedono implementazione di codice. Quando l'executor incontra una merge task, guida lo sviluppatore attraverso il processo di merge: (1) merge del branch sorgente nel branch base, (2) verifica che la build compili correttamente, (3) mark come completata. Non vengono lanciati sottoagenti per le merge task.

### Lettura progresso

Prima di leggere il file di progresso, sincronizza la repo profili:

```bash
git -C "$GIT_REPO_PATH" pull origin main --quiet
```

Leggi il PROGRESS.md dalla cartella del Piano in `$BASE_PATH/in-progress/<data>_<nome>/PROGRESS.md`.

Tutti gli sviluppatori scrivono nello stesso file nella repo centralizzata, quindi il progresso e' sempre aggiornato dopo il pull.

### Controllo dipendenze

Prima di iniziare una task, verifica le dipendenze usando il **file di progresso** (dopo il pull e' gia' aggiornato con il lavoro di tutti gli sviluppatori).

La regola e' semplice: una dipendenza e' soddisfatta quando il suo stato nel file di progresso e' **"Completata"**. Non serve nessun controllo sugli stream — le dipendenze cross-stream sono gestite tramite merge task esplicite inserite nel piano da sdlc-analyzer.

Logica di verifica per ogni dipendenza:

1. Esegui il pull della repo profili (se non gia' fatto in questa sessione)
2. Trova la task dipendenza nel file di progresso
3. Verifica che lo stato sia "Completata"
4. Se si', la dipendenza e' soddisfatta — procedi

Se tutte le dipendenze sono soddisfatte, procedi normalmente.

Se una dipendenza non e' soddisfatta, avvisa e blocca:

> La task **T-005** dipende da **T-003**.
> T-003 risulta ancora [stato attuale nel file di progresso]. Non posso procedere finche' non e' completata.
>
> Vuoi:
> 1. Passare a un'altra task senza dipendenze bloccanti?
> 2. Attendere? (ti chiedero' di controllare il progresso piu' tardi)

### Preflight workspace sync (cross-repo)

Prima di creare i branch della task e prima di lanciare sotto-agenti/workflow, allinea i **repo di codice** allo stato corretto. Serve quando il progetto ha **più repo** e la task **consuma** il lavoro di una dipendenza **Completata** che vive su un branch di un *altro* repo (es. una task BE che consuma un endpoint/contratto prodotto da una task FE, o viceversa). **No-op** per progetti single-repo (un solo repo di codice) — salta l'intera sezione.

> **Mai `--force`, mai auto-commit sui repo di codice.** Ogni checkout è **annunciato e confermato** dall'utente.

1. **Costruisci la mappa `repo → branch target`:**
   - **Formato colonna `Branch`:** di norma un **nome singolo** che vale per tutte le repo dell'`Area`. Se il progetto usa **nomi branch diversi per repo**, la cella contiene coppie `<SIGLA>:<branch>` separate da `;` (es. `BE:feature/x-be; FE:feature/x-fe`): risolvi il branch **per singola repo** dalla coppia con la sua sigla; un nome nudo (senza `<SIGLA>:`) resta il default per ogni repo dell'`Area` priva di coppia esplicita. Vale sia per il `Branch` della task sia per il `dep.Branch` delle dipendenze.
   - **Repo lavorati dalla task** (sigle nella colonna `Area` della task): branch = quello della task per quella repo (colonna `Branch` del piano — vedi *Formato colonna Branch* sopra —, o `feature/<task-name>` in retrocompat). Vengono **creati** nella sezione "Creazione branch" (sotto); qui il preflight ne garantisce solo working tree pulito + fetch.
   - **Repo solo-consumati** (repo che compaiono nell'`Area` di una **dipendenza Completata** della task ma NON nell'`Area` della task). Per ogni dipendenza in stato **Completata** (dal PROGRESS, dopo il pull):
     - `dep.Area` → sigle repo coinvolte (dal TASKS/piano);
     - `dep.Branch` → branch della dipendenza per quella repo (colonna Branch del PROGRESS; fallback: colonna Branch del TASKS — vedi *Formato colonna Branch* sopra).
   - Se un repo è sia lavorato sia consumato, **prevale il branch della task** (ci lavori sopra).
   - **Conflitto multi-branch:** se lo stesso repo solo-consumato risulterebbe mappato a **due o più branch di dipendenza distinti e non ancora mergiati nella base** (es. due dipendenze Completata su `feature/x` e `feature/y` dello stesso repo), NON scegliere silenziosamente: **avvisa l'utente** elencando i branch in conflitto e fai decidere quale allineare (o attendi la merge task che li integra nella base). Non lasciare mai una dipendenza silenziosamente assente.

2. **Precedenza base-mergeata vs branch-dipendenza:** se nel piano esiste una **merge task** (`T-MERGE-*`) che integra la dipendenza nel **branch base** ed è **Completata**, il codice della dipendenza è già nella base → per il repo consumato fai checkout della **base** (es. `main` o il branch base del piano), NON del branch della dipendenza. Altrimenti fai checkout del **branch della dipendenza**.

3. **Guardia clean-tree + `fetch` su OGNI repo della mappa; checkout allineato SOLO sui repo consumati.** Per i **repo lavorati dalla task** applica qui la guardia clean-tree + `git fetch` (il branch della task viene poi **creato** in "Creazione branch") — così la garanzia del punto 1 è reale. Per i **repo solo-consumati** fai anche il checkout allineato. `<path-repo>` = path locale fornito in Fase 1:

   ```bash
   # a) guardia clean-tree — mai toccare un working tree sporco, mai force (vale per OGNI repo della mappa)
   if [ -n "$(git -C "<path-repo>" status --porcelain)" ]; then
     echo "STOP: working tree sporco in <path-repo>. Committa o stasha prima; non faccio checkout forzato."
     # avvisa l'utente e fai decidere — NON procedere su questo repo
   else
     # b) fetch VERIFICATO: se fallisce, NON proseguire col checkout su questo repo (evita stato stale)
     if ! git -C "<path-repo>" fetch origin --quiet; then
       echo "STOP: 'git fetch' fallito su <path-repo> — salto il checkout su questo repo."
     else
       # c) SOLO per i repo solo-consumati: allinea al branch target (dipendenza o base-mergeata)
       TARGET="<branch-dipendenza-o-base>"   # da mappa (punto 1) + precedenza (punto 2)
       if   git -C "<path-repo>" show-ref --verify --quiet "refs/heads/$TARGET"; then
         # branch locale già presente → checkout + fast-forward all'origin (mai force; se diverge, fermati e avvisa)
         if git -C "<path-repo>" checkout "$TARGET" && git -C "<path-repo>" merge --ff-only "origin/$TARGET"; then
           :   # allineato a origin/$TARGET
         else
           echo "ATTENZIONE: '$TARGET' locale diverge da origin/$TARGET (no fast-forward). NON forzo: allinea a mano (merge/rebase) prima di consumare la dipendenza."
         fi
       elif git -C "<path-repo>" show-ref --verify --quiet "refs/remotes/origin/$TARGET"; then
         git -C "<path-repo>" checkout -t "origin/$TARGET"   # remote-only → crea il locale che traccia origin
       else
         echo "ATTENZIONE: branch '$TARGET' non trovato (né locale né origin) in <path-repo>."
       fi
     fi
   fi
   ```

   **Annuncia e conferma** ogni checkout PRIMA di eseguirlo:

   > Per la task **T-0XX** serve il codice della dipendenza **T-0YY** (Completata) nel repo **<Nome> (<SIGLA>)**.
   > Faccio `checkout` di `<branch target>` in `<path-repo>` (working tree pulito, fetch fatto, no force). Procedo?

4. **Registra i branch per-repo** allineati nel PROGRESS (colonna Branch / note della task), così lo stato del workspace resta tracciato e visibile agli altri sviluppatori.

> **Deep path:** questo preflight (clean-tree + fetch + checkout dei repo consumati, con conferma) avviene **nella prosa dell'agente principale PRIMA** di invocare il Workflow `sdlc-executor-wave` — l'isolamento worktree del workflow copre solo il repo della task, non i repo consumati.

### Creazione branch

Quando la task e' confermata e le dipendenze sono soddisfatte, crea i branch in TUTTE le repo di codice coinvolte. (La repo profili non riceve mai feature branch — lavora sempre su `main`.)

1. Identifica le repo di codice coinvolte dalla colonna **Area** del piano (es. BE, FE, BE+FE, EM, DM) e i loro path locali forniti in Fase 1.
2. **Determina il branch per ogni repo:**
   - Se il piano ha una colonna **Branch** con un valore per questa task → usa quel nome. Se la cella usa il formato per-repo `<SIGLA>:<branch>` (vedi *Formato colonna Branch* nel preflight workspace-sync), risolvi il branch **per singola repo**; un nome nudo (senza `<SIGLA>:`) vale per tutte le repo dell'Area.
   - Se il piano NON ha colonna Branch (retrocompatibilita') → genera il nome: `feature/<task-name>` (uguale per tutte le repo)
3. **Per ogni repo di codice coinvolta**:
   - Verifica il branch corrente nella repo:
     ```bash
     git -C <path-repo-codice> branch --show-current
     ```
   - Crea il feature branch (risolto per questa repo, vedi punto 2) dal base branch del piano:
     ```bash
     git -C <path-repo-codice> checkout -b <nome-branch-della-repo>
     ```
   - Comunica al developer:
     > Branch creato nella repo **<Nome> (<SIGLA>)**:
     > `<nome-branch-della-repo>` da `<branch-corrente>`
     > Path: `<path-repo-codice>`

4. Aggiorna il file di progresso (nella repo profili) con il nome del branch e lo stato "In corso", poi committa e pusha la repo profili come da template della sezione "Aggiornamento del progresso".

### Esecuzione con sottoagenti

Per ogni task, l'agente principale (tu) fai da coordinatore. Delega il lavoro concreto a sottoagenti Claude, ognuno con un compito specifico e ben delimitato.

**In `deep`** (vedi "## Modalità di orchestrazione"): per la fase implementazione+verifica dei sotto-lavori *dentro questa task* invoca il **Workflow tool** `name: sdlc-executor-wave` con `{task, subjobs (la tua scomposizione), repos, gap_excerpt, contract_excerpt (estratto di CONTRACTS.md per i C-NN citati dalla task, se presenti), profile, const, depth, verifier_panel}`. Il workflow implementa i sotto-lavori indipendenti in **parallelo in worktree isolati** per wave di dipendenza, verifica ognuno con `sdlc-work-verifier` (panel adversariale in `ultracode`) e fa il loop fix→riverifica (`loop-until-dry`). Poi **tu** (single-writer): per ogni sotto-lavoro `VERIFIED` **applica il suo `patch` al branch della task una alla volta** (`git apply`; merge controllato a valle, §8.4), con i gate utente e i commit **serializzati** (mai parallelizzare commit su più aree, §8.1). Se `partial: true` / sotto-lavori `NEEDS_ATTENTION` (§8.2): NON applicare nulla, presenta lo stato come *proposta non applicata* e fai decidere l'utente; banner **COPERTURA RIDOTTA** se degradi a `classic`. Gate di conferma, branch-prima-di-impl, commit (mai automatici) e PROGRESS restano serializzati, una task alla volta.

**In `classic`** (default): scomponi e dispatcha i sottoagenti come descritto qui sotto (parallelizzazione opportunistica, verifica 3 fasi inline).

#### Come scomporre una task in sotto-lavori

Leggi la descrizione della task dal piano e dal gap report. Identifica i sotto-lavori necessari, ad esempio:

- Creazione/modifica entità e migration
- Implementazione logica di servizio
- Implementazione controller/API
- Implementazione componenti frontend
- Scrittura test
- Documentazione del codice

#### Come istruire un sottoagente

Ogni sottoagente deve ricevere un prompt autosufficiente che include:

1. **Contesto del progetto** — path del codebase, struttura del progetto, pattern e convenzioni in uso
2. **Cosa fare** — descrizione precisa del lavoro, con riferimento ai file specifici da creare/modificare
3. **Riferimenti** — estratti rilevanti dal gap report (cosa richiede l'AFU, cosa esiste, cosa manca)
4. **Convenzioni** — naming, struttura package, stile di codice del progetto (osservato dai file esistenti)
5. **Vincoli** — cosa NON fare, limiti di scope, attenzioni specifiche dalla task
6. **Output atteso** — file da creare/modificare, test da scrivere, documentazione da aggiungere
7. **Test richiesti** — specifica esplicitamente che il sottoagente deve scrivere test per il suo lavoro, compresi edge case. Elenca gli scenari di test attesi: happy path, input vuoti/null, boundary values, casi di errore. Il sottoagente non puo' dichiarare il lavoro completo senza test.

**Contratto API (se la task cita un `C-NN`)** — Se la Descrizione della task cita un ID contratto (`C-NN`, prodotto contract-first da `sdlc-analyzer` in `CONTRACTS.md`, vedi #8), l'estratto del contratto è un **riferimento OBBLIGATORIO** nel prompt del sottoagente FE/BE. Ricava l'estratto del contratto citato dalla cartella del Piano:

```bash
CONTRACTS="$BASE_PATH/<stato>/<plan>/CONTRACTS.md"
# Estrai il blocco del contratto citato: parti dalla sua INTESTAZIONE markdown (header che
# contiene l'ID, es. "### C-01 ...") e fermati alla successiva intestazione di contratto o a fine
# file (robusto a `---` e blocchi di codice interni). Adatta il pattern al formato reale di
# CONTRACTS.md prodotto da sdlc-analyzer (WS1) — es. se gli ID sono in grassetto anziché header.
awk -v id="C-01" '
  $0 ~ ("^#+[[:space:]].*" id) { if (started) exit; started=1; print; next }
  started && /^#+[[:space:]]/ { exit }
  started { print }
' "$CONTRACTS"
```

Includi quell'estratto nel prompt del sottoagente con l'istruzione esplicita: **implementa ESATTAMENTE** lo schema request/response e i **codici errore** del contratto (nessuna deviazione), e **scrivi test di conformità** che verifichino schema e codici errore. FE e BE della stessa API implementano contro lo **stesso** `C-NN` → l'integrazione finale (PLAN, Wave Integrazione) è un **conformance-check**, non una riconciliazione ex-post.

**File curati del profilo (`references/`)** — Le variabili shell non persistono tra una chiamata Bash e l'altra: nella STESSA chiamata del blocco «Contesto as-is» (che definisce `CTX_ROOT` e `$REFS_PATH`) aggiungi `[ -n "$CTX_ROOT" ] && [ -d "$REFS_PATH" ] && find "$REFS_PATH" -maxdepth 1 -type f`; con `CTX_ROOT` vuoto non leggere nulla (diventerebbe `/references`). Se ci sono file, scegli quelli **pertinenti alla task** (stesso layer o stesso tipo di file, es. il controller gold-standard per una task controller), non l'intera cartella. I sottoagenti non vedono `$REFS_PATH`: passa i file scelti come **path assoluti già espansi**, sia nell'elenco del prompt sia, in `deep`, nel campo `file_riferimento` del sotto-lavoro (il workflow lo concatena alla lettera).

Esempio di dispatch a un sottoagente:

```
Implementa la seguente modifica nel codebase backend.

Codebase: <path locale BE>
Task: T-003 — Implementare il repository e le query per la lista pratiche monitoraggio

Contesto:
- Il progetto usa Spring Boot con JPA/Hibernate
- Le entità esistenti seguono il pattern in <path>/domain/
- I repository seguono il pattern in <path>/repository/
- [altri pattern osservati]

Cosa fare:
- Creare il repository MonitoringPracticeRepository in <package>
- Implementare le query per: [lista dal gap report]
- Seguire lo stesso pattern di [file analogo esistente]

File di riferimento (leggi questi per capire le convenzioni):
- <path>/repository/ExistingRepository.java
- <path>/domain/ExistingEntity.java
- <file pertinenti da $REFS_PATH, se presenti: path assoluti già espansi>

Requisiti dal gap report:
[estratto rilevante dal gap report]

Scrivi anche i test unitari seguendo il pattern in <path>/test/.
Documenta il codice con Javadoc conciso dove il "perché" non è ovvio.
```

#### Parallelizzazione

Se i sotto-lavori sono indipendenti tra loro (es. entità e componente FE), lancia più sottoagenti in parallelo. Se sono dipendenti (es. prima l'entità, poi il repository che la usa), lanciali in sequenza.

#### Verifica del lavoro dei sottoagenti

Dopo che ogni sottoagente completa il suo lavoro, esegui una verifica in 3 fasi:

**Fase A — Verifica tecnica (automatica)**

1. **Esegui i test** — lancia la suite di test e verifica che TUTTI i test passino (zero failure)
2. **Verifica la build** — assicurati che il progetto compili senza errori ne' warning significativi
3. **Controlla i test scritti** — verifica che il sottoagente abbia scritto test che coprano:
   - Il caso felice (happy path)
   - I casi limite (edge case): input vuoti, null, valori al boundary, liste vuote, stringhe troppo lunghe, concorrenza
   - I casi di errore: cosa succede quando la dipendenza fallisce, il DB non risponde, l'input e' malformato
   - Se i test edge case mancano, **non procedere** — istruisci un nuovo sottoagente per aggiungerli

**Fase B — Verifica di coerenza col requisito (manuale)**

Rileggi la descrizione della task dal piano e dal gap report. Per OGNI requisito elencato nella task, verifica:

1. **E' stato implementato?** — il codice prodotto copre effettivamente quel requisito, non solo qualcosa di simile
2. **E' stato implementato correttamente?** — il comportamento corrisponde a quello descritto, non a un'interpretazione semplificata
3. **Manca qualcosa?** — ci sono aspetti del requisito che il sottoagente ha ignorato o saltato

Se trovi discrepanze:

> **Verifica coerenza** — La task richiede [X] ma il codice implementa [Y].
> Lancio un sottoagente di correzione per allineare.

Istruisci un nuovo sottoagente per correggere. Ripeti la Fase B dopo la correzione.

**Fase C — Riesame finale (second look)**

Dopo che le Fasi A e B sono superate, fai un ultimo passaggio con occhio critico:

1. **Rileggere il codice prodotto dall'inizio alla fine** — non fidarti del riepilogo del sottoagente, leggi il codice effettivo
2. **Cercare assunzioni nascoste** — il sottoagente ha fatto assunzioni non esplicite nei requisiti? Ha hardcodato valori che dovrebbero essere configurabili?
3. **Verificare che i test testino realmente** — un test che non asserisce nulla utile e' peggio di nessun test. Ogni test deve avere asserzioni specifiche e significative
4. **Controllare i nomi** — le variabili, i metodi, le classi seguono le convenzioni del progetto?

Se trovi problemi in questa fase, correggi con un sottoagente dedicato e ripeti la Fase C.

Solo quando TUTTE e 3 le fasi sono superate il sotto-step e' considerato verificato.

### Suggerimento commit

L'agente non deve mai committare autonomamente. Quando il lavoro di un sotto-step e' completo e verificato, avvisa lo sviluppatore con suggerimenti separati per ogni repo coinvolta.

**Se la task coinvolge una sola repo di codice:**

> Il lavoro su [descrizione sotto-step] e' completo e verificato:
> - [lista file creati/modificati]
> - Test: [passano / N test, tutti verdi]
> - Build: [compila]
>
> Sarebbe un buon momento per creare un commit. Suggerisco:
> ```
> git add [file specifici]
> git commit -m "feat(<area>): <descrizione concisa>"
> ```
>
> Dopo il commit, pusha il branch per rendere il progresso visibile agli altri:
> ```
> git push origin <nome-branch>
> ```
>
> **Repo profili** — il progresso e' gia' stato aggiornato e pushato automaticamente.
>
> Quando hai committato e pushato, dimmelo e proseguo.

**Se la task coinvolge piu' repo di codice:**

> Il lavoro su [descrizione sotto-step] e' completo e verificato.
>
> **Repo <Nome 1> (<SIGLA>)** — `<path-repo-1>`:
> - [lista file creati/modificati nella repo 1]
> Suggerisco:
> ```
> cd <path-repo-1>
> git add [file specifici]
> git commit -m "feat(<area>): <descrizione concisa>"
> ```
>
> **Repo <Nome 2> (<SIGLA>)** — `<path-repo-2>`:
> - [lista file creati/modificati nella repo 2]
> Suggerisco:
> ```
> cd <path-repo-2>
> git add [file specifici]
> git commit -m "feat(<area>): <descrizione concisa>"
> ```
>
> Dopo i commit, pusha il branch di OGNI repo (usa il nome risolto per-repo, vedi "Creazione branch"):
> ```
> cd <path-repo-1> && git push origin <nome-branch-repo-1>
> cd <path-repo-2> && git push origin <nome-branch-repo-2>
> ```
>
> **Repo profili** — il progresso e' gia' stato aggiornato e pushato automaticamente.
>
> Quando hai committato e pushato, dimmelo e proseguo.

Aspetta la conferma prima di proseguire con il sotto-step successivo.

### Completamento task

Una task e' completata solo quando TUTTI questi criteri sono soddisfatti e verificati:

1. **Requisiti** — tutto cio' che il gap report e il piano richiedono per questa task e' implementato. Per ogni requisito elencato nella task, esiste codice che lo soddisfa.
2. **Codice completo** — nessun placeholder, nessun TODO, nessuna implementazione parziale
3. **Test completi** — test scritti e tutti verdi, con copertura di:
   - Happy path per ogni funzionalita' implementata
   - Edge case (input vuoti, null, boundary values, liste vuote, overflow)
   - Casi di errore (fallimenti di dipendenze, input malformati, stati invalidi)
4. **Build** — il progetto compila senza errori
5. **Coerenza verificata** — la Fase B (verifica di coerenza col requisito) e' stata superata
6. **Riesame superato** — la Fase C (second look) e' stata superata senza trovare problemi

**Ciclo di verifica finale:**

Prima di dichiarare la task completata, esegui questo ciclo:

1. Elenca ogni requisito dalla descrizione della task nel piano
2. Per ognuno, indica il file e la riga che lo implementa
3. Per ognuno, indica il test che lo verifica
4. Se un requisito non ha implementazione O non ha test → la task NON e' completa

> ## Verifica completamento T-001 — [nome]
>
> | # | Requisito | Implementato | File | Test | Verificato |
> |---|---|---|---|---|---|
> | 1 | [requisito dal piano] | Si | `path/file.java:42` | `TestClass#testMethod` | Si |
> | 2 | [requisito dal piano] | Si | `path/file.java:78` | `TestClass#testEdgeCase` | Si |
> | 3 | [requisito dal piano] | **No** | — | — | — |
>
> **Esito**: [COMPLETA / INCOMPLETA — mancano i requisiti #3]

Se l'esito e' INCOMPLETA, lancia un sottoagente per implementare i requisiti mancanti, poi ripeti il ciclo.

Se l'esito e' COMPLETA:

> La task **T-001 — [nome]** e' completa e verificata.
>
> Checklist:
> - [x] Requisiti implementati: [N/N coperti]
> - [x] Test: [N test totali, di cui X happy path, Y edge case, Z error case — tutti verdi]
> - [x] Build: compila
> - [x] Coerenza verificata: ogni requisito ha implementazione e test corrispondente
> - [x] Riesame superato: nessun problema trovato nel second look
>
> Aggiorno il file di progresso a 100% — stato: **Completata**.

Aggiorna il file di progresso: stato "Completata", progresso 100%, note con riepilogo del lavoro svolto, log attività aggiornato.

**Aggiorna il changelog globale** (vedi "Changelog globale del progetto"): appendi la voce-task e fai upsert della riga indice del piano (short-SHA catturati read-only dai branch di codice della task):

```bash
python "${SCRIPTS}/changelog.py" task --file "$CHANGELOG_PATH" --date "<YYYY-MM-DD>" \
  --id "<T-ID>" --area "<SIGLA>" --summary "<sintesi 1-riga>" --plan "<plan>" \
  --commits "<SIGLA@sha,...>" --progress "<progress-rel-path>"
python "${SCRIPTS}/changelog.py" upsert-plan --file "$CHANGELOG_PATH" --plan "<plan>" \
  --status in-progress --period "<start→>" --tasks "<done>/<tot>" \
  --progress "<progress-rel-path>" --summary "<1 line>"
# poi: pull → add "$CHANGELOG_PATH" → commit "[sdlc-changelog] <T-ID> done" → push (single-writer, repo specifiche/profilo)
```

**Gate smoke test** — prima di proporre la prossima task, offri allo sviluppatore degli smoke test mirati a QUESTA task appena completata. È un gate utente (mai procedere senza conferma) ed è indipendente dalla modalità di orchestrazione (`classic`/`deep`): vive qui nella prosa, a valle della verifica, e **non** va inserito nel workflow `sdlc-executor-wave` (quel workflow termina al confine "sotto-lavoro verificato" e delega applicazione patch/commit/PROGRESS all'agente principale — lo smoke gate gira dopo, qui).

> La task **T-XXX** è completata e verificata.
> Vuoi che generi degli **smoke test** mirati a questa task, per validarne rapidamente i flussi prima di proseguire?
>
> 1. Sì — genera gli smoke test e guidami nell'esecuzione passo passo
> 2. No — passa direttamente alla prossima task

Se l'utente sceglie **2 (No)**: prosegui senza fare nulla (vai a "proponi la prossima task").

Se l'utente sceglie **1 (Sì)**:

1. **Genera smoke test SPECIFICI** ai requisiti e ai flussi di questa task (derivati dal piano + dal codice appena scritto), mai generici. Per ogni flusso significativo della task produci:
   - una **checklist guidata** manuale (precondizioni · passi · risultato atteso), pensata per l'esecuzione da parte dell'utente;
   - dove fattibile, **comandi runnable** (curl per API, comando CLI, invocazione di un test mirato) che l'utente lancia e di cui riporta l'esito;
   - **solo se la task tocca UI / flussi end-to-end** (repo della task con `type == "frontend"` in `tech_stack.repositories[]` — segnale robusto — oppure una sigla UI tipica come `FE`/`WEB`/`MOB`; nota: le sigle sono libere, vedi sdlc-analyzer, quindi preferisci il `type`) **e** il profilo segnala Playwright (una delle chiavi di test framework del profilo cita "Playwright" — es. `conventions.frontend.test_framework` o `conventions.testing`): genera anche uno o più **test Playwright** mirati al flusso (file `.spec.ts` + istruzioni per eseguirli). Per task solo backend, ometti Playwright.

   Per scegliere comandi/framework leggi la config di test del profilo **a cascata** — i profili sono eterogenei, quindi prova le forme note nell'ordine (non esiste un'unica chiave `test_command`): (1) risolvi l'**area** della task (backend/frontend) dal SIGLA via `tech_stack.repositories[]` (campi `sigla`/`type`); (2) leggi il test framework dalla prima chiave presente tra `conventions.<area>.test_framework` (es. `conventions.backend.test_framework`), il flat `conventions.test_framework` (profili legacy), `conventions.backend_java.test_framework` / `conventions.testing` (profili Solaria), o il per-repo `tech_stack.repositories.<SIGLA>.test_framework`; (3) inferenza dal framework (`tech_stack.<area>.framework`) + build tool (`tech_stack.<area>.build_tool`: npm/Maven/Gradle). Se nulla è determinabile, genera solo la checklist guidata.
2. **Persisti** gli smoke test in `$BASE_PATH/<stato>/<plan>/tests/smoke/<task-id>.md` (un file per task, es. `T-XXX.md`; `<stato>` = stato corrente del plan, tipicamente `in-progress` — **non** hardcodarlo: il file viaggia con la cartella quando il plan passa a `done/`). Crea la cartella `tests/smoke/` al volo (`mkdir -p`). Questi sono test **tecnici, per-task, eseguibili**, distinti da `tests/playbook.{md,xlsx}` (funzionale, manuale, generato da Solaria, eseguito dal team funzionale in F2c). Committa il file sul **repo profilo/progetto** con la stessa disciplina single-writer del PROGRESS (pull → write → commit → push), messaggio `[sdlc-executor] <task-id>: smoke test`. **Mai** scrivere smoke test nei repo di codice applicativo.
3. **Guida l'esecuzione passo passo**: presenta **un test alla volta** (precondizioni, passi, risultato atteso), attendi che l'utente lo esegua e ne riporti l'esito, registra pass/fail, poi passa al successivo. A fine ciclo dai un **riepilogo** (N pass / M fail). Se un test **fallisce**, offri: (a) lanciare un sottoagente per investigare e correggere (poi ri-verifica la task), oppure (b) loggare il problema nel PROGRESS e proseguire — fai decidere l'utente.

Dopo aver aggiornato il progresso, proponi la prossima task disponibile:

> Vuoi procedere con la prossima task **T-005 — [nome]**?

### Suggerimento verifica di conformità (skill `sdlc-verifier` #4)

Ai checkpoint di completamento, valuta un'euristica e **proponi** (mai auto-run) di lanciare la verifica di conformità **scoped** con la skill `sdlc-verifier` (conformità AFU↔implementazione, statica + dinamica — distinta dall'agente `sdlc-work-verifier`):

- tutte le task di una **feature `F-NN`** completate → suggerisci la verifica di quella feature;
- una **wave** completata → suggerisci la verifica della wave.

> Le task della feature **F-02** sono tutte completate. Vuoi lanciare la **verifica di conformità AFU↔implementazione** (`/sdlc-verifier`, scope: F-02) prima di proseguire? Rileva requisiti orfani/drift e propone eventuali task `T-VER-NN`. (Sì / No)

Se l'utente accetta, invoca `sdlc-verifier` con lo scope indicato. Non lanciarla mai automaticamente. Il caso "piano tutto-done" attiva comunque il **gate pre-chiusura** (sotto).

### Completamento di tutte le task — Spostamento in `plans/done/`

Dopo aver completato una task, verifica nel file di progresso se **tutte** le task sono in stato "Completata" **E** se tutti i bug sono chiusi.

**Condizioni di chiusura plan** (Fase 2c, due ondate test in standalone):

| Modalita' | Condizioni (tutte vere) |
|---|---|
| Standalone (v2 template con `origine`) | (a) tutte le task = `Completata` ∧ (b) `bug_tecnici_aperti = 0` ∧ (c) `bug_funzionali_aperti = 0` |
| Legacy (no colonna origine) | (a) tutte le task = `Completata` ∧ (b) `bug_aperti = 0` (counter unico, retrocompat) |

Lettura counter bug da `BUG_REPORT.md` (popolato da `sdlc-debug` — vedi sezione "Lista Bug" nello SKILL.md di sdlc-debug):

```bash
BUG_REPORT="$BASE_PATH/in-progress/<plan>/BUG_REPORT.md"
if [ -f "$BUG_REPORT" ]; then
  # Standalone v2
  TEC_OPEN=$(grep -oP '^- `bug_tecnici_aperti`:\s*\K\d+' "$BUG_REPORT" || echo 0)
  FUNC_OPEN=$(grep -oP '^- `bug_funzionali_aperti`:\s*\K\d+' "$BUG_REPORT" || echo 0)
  # Legacy fallback
  TOTAL_OPEN=$(grep -oP '^- `bug_aperti`:\s*\K\d+' "$BUG_REPORT" || echo 0)
fi
```

**Gate pre-chiusura — conformità AFU↔implementazione (skill `sdlc-verifier` #4):** quando tutte le condizioni sopra sono soddisfatte, **PRIMA** di spostare il Piano in `done/`, proponi la verifica di conformità sull'**intero Piano** (gate di default della skill `sdlc-verifier`). Se l'utente la lancia e la skill inietta task `T-VER-NN` (requisiti orfani / drift / AC senza test / divergenze dinamiche), il Piano **resta `in-progress`** finché non chiude pulito — **non** spostarlo in `done/`. Procedi allo spostamento solo se la conformità è `CONFORME`/`CONFORME-CON-RISERVE` (o se l'utente salta esplicitamente il gate).

> Tutte le task sono `Completata` e i bug sono chiusi. Prima di chiudere il Piano, vuoi lanciare il **gate di conformità AFU↔implementazione** (`/sdlc-verifier`, scope: intero Piano)? (Sì — consigliato / No — chiudi comunque)

Se tutte le condizioni sono soddisfatte (e il gate di conformità è passato o è stato saltato):

```bash
git -C "$GIT_REPO_PATH" mv "$BASE_PATH/in-progress/<YYYY-MM-DD>_<nome>/" "$BASE_PATH/done/"
git -C "$GIT_REPO_PATH" add .
git -C "$GIT_REPO_PATH" commit -m "[sdlc-executor] <nome>: tutte le task completate + tutti i bug chiusi, spostato in done"
git -C "$GIT_REPO_PATH" push origin main --quiet
```

**Aggiorna il changelog globale** (piano completato): appendi la entry `✔ PLAN DONE` con il range commit per repo (read-only) e fai upsert della riga indice a `done` col nuovo path del PROGRESS:

```bash
# range commit per repo = short-SHA base..head sul branch della task, per ogni repo di codice
python "${SCRIPTS}/changelog.py" plan-done --file "$CHANGELOG_PATH" --date "<YYYY-MM-DD>" \
  --plan "<plan>" --done "<N>" --tot "<M>" --bugs "<open-bugs>" \
  --range "<SIGLA@base..head,...>" --progress "plans/done/<plan>/PROGRESS.md"
python "${SCRIPTS}/changelog.py" upsert-plan --file "$CHANGELOG_PATH" --plan "<plan>" \
  --status done --tasks "<M>/<M>" --progress "plans/done/<plan>/PROGRESS.md" --summary "<1 line>"
# poi: pull → add "$CHANGELOG_PATH" → commit "[sdlc-changelog] <plan> PLAN DONE" → push
```

Comunica:

> Tutte le task del piano sono completate **e** tutti i bug (tecnici + funzionali) sono chiusi. Cartella del Piano spostata in `$BASE_PATH/done/`.

**Flag `--no-auto-close`**: se TL/PM vuole mantenere il plan aperto (soak in produzione, audit, ulteriori cicli di testing), supporta l'override esplicito che disabilita lo spostamento automatico in `done/`. In quel caso comunica:

> Le condizioni di chiusura sono soddisfatte ma `--no-auto-close` e' attivo. Il plan resta in `in-progress/`. Spostalo manualmente in `done/` quando vuoi.

### Log informativo playbook test (modalita' standalone)

All'avvio di una task UI/frontend (rilevata dal `repository` o dallo `stream` della task — es. sigla `FE`, `MOBILE`, `WEB`), se esiste `$BASE_PATH/<stato>/<plan>/tests/playbook.md` o `playbook.xlsx`, logga un avviso informativo (no enforcement, solo segnale al developer):

> Playbook test funzionale disponibile in `tests/playbook.md` + `tests/playbook.xlsx` (generato da Solaria in F1c). Sara' eseguito **manualmente** dal team funzionale in F2c ondata (b), dopo che i test tecnici team tech avranno passato il quality gate (a). Tieni d'occhio gli scenari di accettazione li' definiti mentre implementi i flussi UI.

Non bloccare l'esecuzione su questo log — e' solo orientativo.

---

## Fase 4 — Gestione Situazioni Speciali

### Task bloccata

Se durante la lavorazione emerge un blocco (dipendenza non prevista, ambiguità nell'AFU, problema tecnico):

1. Segna la task come "Bloccata" nel progresso con la motivazione
2. Avvisa lo sviluppatore e proponi alternative:

> La task **T-003** è bloccata: [motivazione].
>
> Opzioni:
> 1. Passare a un'altra task non bloccata
> 2. Provare a risolvere il blocco (descrivi come)
> 3. Segnalare il blocco e fermarsi

### Ripresa del lavoro

Quando la skill viene invocata con un file di progresso esistente:

1. Leggi lo stato attuale
2. Identifica le task "In corso" dello sviluppatore — riprendi da lì
3. Identifica le task "Bloccate" — verifica se il blocco è stato risolto
4. Mostra il riepilogo e chiedi come procedere

### Conflitti e problemi di merge

Se il lavoro su un branch richiede aggiornamenti dal branch base (es. una dipendenza è stata mergiata):

> Il branch base `feature/[nome]` ha ricevuto aggiornamenti dalla task **T-002**.
> Ti consiglio di fare un merge/rebase dal branch base prima di continuare.
>
> Vuoi che ti guidi nel processo?

Non eseguire merge o rebase automaticamente — guida lo sviluppatore passo per passo.

---

## Regole Fondamentali

1. **Mai committare autonomamente sulle repo di codice** — suggerisci sempre il commit e aspetta che lo sviluppatore lo faccia. La repo profili e' l'unica eccezione: per gli aggiornamenti del PROGRESS.md e per gli spostamenti tra `plans/todo`, `plans/in-progress`, `plans/done`, esegui commit + push automatico per garantire visibilita' a tutti gli sviluppatori.
2. **Mai procedere senza conferma** — tra una task e l'altra, tra un sotto-step e l'altro, chiedi sempre
3. **Mai ignorare le dipendenze** — se una dipendenza non è soddisfatta, blocca e avvisa
4. **Aggiorna sempre il progresso** — il file di progresso è la fonte di verità condivisa tra tutti gli agenti
5. **Verifica prima di dichiarare completo** — test verdi, build che compila, requisiti coperti
6. **Il sottoagente implementa, tu coordini** — non implementare codice direttamente, delega ai sottoagenti e verifica il loro lavoro
