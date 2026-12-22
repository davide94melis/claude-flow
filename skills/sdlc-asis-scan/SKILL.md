---
name: sdlc-asis-scan
description: Fase 1 as-is della mappa del codice esistente (brownfield) - inventario dei repo ai commit pin, grafo grezzo degli import, metriche per slice, ranking A (misurato) e ranking B (pesato dalla criticità dichiarata), slice plan con la divergenza dichiarato-contro-misurato, verdetti sui claim di criticità e scelta delle slice da approfondire. Deterministica, zero LLM. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-scan` o dice "fase 1 as-is", "scan as-is", "slice plan as-is", "scegli le slice as-is"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Scan — fase 1 (inventario, ranking, slice plan)

Legge i repo di codice del cliente **ai commit pin** di `landscape.yaml`, misura (churn, complessità, accoppiamento), costruisce i due ranking e il `slice-plan.md`, propone i verdetti sui claim di criticità dichiarati e registra le slice scelte dall'umano. È la fase 1 della mappa as-is: dopo di lei, `sdlc-asis-backend` (fase 3) lavora sulle slice scelte.

> **Nessun LLM in questa skill.** Tutte le misure sono prodotte da `sdlc-asis.py` e sono riproducibili byte per byte. Il tuo ruolo è orchestrare i comandi, mostrare i documenti e raccogliere le decisioni umane.

---

## Risoluzione Path

Come nelle altre skill SDLC:

1. **Profilo:** risolvi `SDLC_CFG` cercando `.sdlc-local.json` (fallback `.br-local.json`) in cwd e nelle sottocartelle (maxdepth 2). Su più progetti distinti (`MULTI`) chiedi all'utente con `AskUserQuestion`.
2. **Radice del progetto:** `CTX_ROOT` = `project_repo` (o `profiles_repo/profilo` in modalità legacy). È la `project_root` di ogni comando `sdlc-asis.py`.
3. **Lingua:** l'interazione segue `interaction_language` (`it`|`en`); i documenti generati dal pacchetto (slice plan, messaggi, `decisions.md`) restano in inglese.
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

nessuna: fase deterministica, zero LLM. Non si risolve `classic|deep` e non si lancia nessun Workflow o sottoagente.

---

## Prerequisiti

- `$LANDSCAPE_PATH` presente (blocco «Contesto as-is» sopra): la fase 0 (discovery) ha dichiarato perimetro, repo e commit pin. **Non** condizionare a `ASIS_PRESENT`: al primo scan il manifest non esiste ancora, lo crea `scan`. Se manca, **fermati** e di' che la fase 0 va fatta prima (normalmente la sequenza la guida `sdlc-conductor`).
- `git` installato. I checkout dei repo stanno in `asis_checkouts_dir` di `.sdlc-local.json` (default `as-is/.checkouts`, una cartella per `repo_id`).
- Solo i repo con `access: granted` **e** un commit pin vengono letti (R36). Gli altri il piano di slice li dichiara come non letti: dillo all'umano, senza provare a leggerli.

---

## Passi

Esegui i passi in ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio.

**1. `validate`** — la mappa deve essere coerente prima di partire.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

Exit 1 = violazioni: mostrale all'umano e fermati.

**2. `repos`** — una riga TSV per repo: `id  url  commit_pin  checkout  status`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" repos "$CTX_ROOT"
```

Se `repos` non stampa **nessuna riga**, **fermati**: manca `landscape.yaml` (il motivo è su stderr) oppure nessun repo ha `access: granted`, e non c'è nulla da leggere.

Per ogni repo con `status` diverso da `ok`, proponi l'azione e **eseguila solo dopo conferma esplicita** (ogni azione di rete o di git è una conferma separata):

| status | cosa fare |
|---|---|
| `missing` | proponi `git clone --no-checkout -- "<url>" "<checkout>"` (URL tra virgolette, `--` prima dell'URL) |
| `commit-missing` | proponi `git -C <checkout> fetch` |
| `shallow` | proponi `git -C <checkout> fetch --unshallow` |
| `not-a-repo`, `error`, `git-missing` | **fermati e spiega**: una cartella che non è un repo non si tocca, `git` va installato, `error` si diagnostica con `scan` (anche un URL che inizia con `-` o contiene `::`: non si clona, si corregge `landscape.yaml`) |

Mai clonare sopra una cartella esistente. Dopo le azioni, rilancia `repos` finché tutti i repo letti sono `ok`.

**3. `scan`** — inventario, grafo, metriche, ranking, `slice-plan.md` e `$CTX_ROOT/as-is/.work/scan/proposals.json`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" scan "$CTX_ROOT"
```

Exit 1: perimetro che non passa il gate o misure che cambierebbero (un file di misura per pin non si riscrive); exit 2: checkout o git mancanti.

**4. Mostra lo slice plan.** Mostra all'umano, nell'ordine, le sezioni **Ranking A**, **Ranking B**, **Divergence** e **Proposed verdicts** di `as-is/slice-plan.md`.

```bash
sed -n '/^## Ranking A/,$p' "$ASIS_PATH/slice-plan.md"
```

Segnala i repo non letti (senza accesso o senza pin) e le avvertenze di `scan`.

**5. ⏸ Gate verdetti.** Chiedi con `AskUserQuestion` quali verdetti proposti accettare (uno per claim di criticità: `confirmed` o `refuted`, con la metrica che lo motiva). Poi applica **solo** quelli accettati:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/scan/proposals.json" --by "<nome>" --accept "<id1>,<id2>"
```

`--accept all` solo se l'umano li accetta tutti; `--accept none` se li respinge tutti (il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`); quelli non accettati vengono respinti e registrati in `as-is/decisions.md` in modo permanente: dillo all'umano prima di applicare. Exit 1 = `apply` rifiutato o annullato (ledger cambiato nel frattempo, violazioni nuove): riporta l'errore.

**6. `scan` di nuovo.** Il ledger è cambiato: il ranking B, la divergenza e le proposte vanno ricalcolati sul ledger nuovo.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" scan "$CTX_ROOT"
```

**7. ⏸ Gate slice.** Rimostra Ranking A, Ranking B e **Divergence** dello slice plan aggiornato e chiedi con `AskUserQuestion` **quali slice** approfondire nelle fasi successive, con la divergenza sotto gli occhi (una slice con criticità dichiarata alta e churn basso, o il contrario, è proprio ciò che il gate deve far vedere). Registra con `--ranking <A|B>` il ranking su cui l'umano ha scelto (quello che aveva sotto gli occhi), non un valore di default. Poi:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" select "$CTX_ROOT" --slices "<repo>:<modulo>,<repo>:<modulo>" --by "<nome>" --ranking <A|B>
```

Exit 1 = slice sconosciuta o non acquistabile (senza file di ruolo `code`): mostra il motivo e richiedi la scelta.

**8. `validate`** — la mappa finale deve restare coerente.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

**9. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, **senza** i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e senza i file intermedi (`as-is/.work`); mostra `git status` prima e committa solo su conferma. Il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 1 - inventario, ranking e slice selezionate"
```

Chiudi indicando il passo successivo: `sdlc-asis-backend` (fase 3) sulle slice scelte.

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Verdetti | dopo `scan`, prima di `apply` | `AskUserQuestion` sui verdetti proposti | scrittura nel ledger, solo con `apply --accept` |
| ⏸ Slice | dopo il secondo `scan`, prima di `select` | `AskUserQuestion` «quali slice», con la divergenza visibile | `slice-selection.json` per la fase 3 |
| ⏸ Rete/git | prima di ogni `git clone` o `git fetch` | conferma esplicita per azione | checkout al commit pin |
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Questa fase non ha un passo LLM: non aprire i file dei repo di codice, nemmeno per «dare un'occhiata».
2. mai scrivere nei checkout né nei repo di codice. Niente `checkout`, `reset`, `clean`, `commit` dentro un checkout; si legge dagli oggetti git al commit pin, mai dal working tree. Clone e fetch sono le uniche azioni di git ammesse, e solo su conferma.
3. il ledger si scrive solo con `apply`. Mai modificare a mano `claims.jsonl`, `evidence.ndjson` o `decisions.md`, mai riscrivere una proposta prima di applicarla.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. Qui non ci sono prompt: la regola vale per la catena delle fasi successive, quindi se un file di dati compare nello slice plan non lo si apre.
5. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
6. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`.
