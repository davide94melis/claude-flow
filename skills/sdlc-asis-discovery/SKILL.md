---
name: sdlc-asis-discovery
description: Scheletro della fase 0 as-is (discovery) della mappa del codice esistente (brownfield) - per ora esegue solo `validate` e non è ancora operativa. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-discovery` o dice "fase 0 as-is"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is discovery — fase 0 as-is (scheletro)

> scheletro: la fase non è ancora operativa. Questo file lo ha generato `scripts/new-asis-skill.py` perché il plugin abbia la skill, il contratto (`templates/asis/phases/discovery.json`) e il modulo dei comandi (`scripts/sdlc_asis/cli_discovery.py`) fin dal primo commit del piano che la implementa. Per ora la skill esegue solo `validate`: quel piano riscrive questo file con i passi, i gate e i prerequisiti veri della fase.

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

nessuna: scheletro senza passo LLM. Non si risolve `classic|deep` e non si lancia nessun Workflow o sottoagente.

---

## Prerequisiti

- Nessuno, per ora: `validate` legge la mappa `as-is/` com'è e non chiede nessun file della fase.
- Il piano che implementa la fase elenca qui i file di `entry` del suo contratto.

---

## Passi

Esegui i passi in ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio.

**1. `validate`** — la mappa deve essere coerente.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
```

Exit 1 = violazioni: mostrale all'umano e fermati.

**2. I comandi della fase.** Il blocco elenca, nell'ordine della fase, ogni comando del contratto (`templates/asis/phases/discovery.json`) con le sue opzioni; i passi che li usano, i gate e i prerequisiti li scrive il piano che implementa la fase. Il passo `apply` offrirà sempre anche `--accept none` (l'umano respinge tutte le proposte: il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`). Il testo di un turno d'intervista non si passa mai in un argomento fra doppi apici: si scrive in un file e si usa `--question-file`/`--answer-file`.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-questionnaire "$CTX_ROOT" --batch <lotto> --block <core|perimeter> --date <YYYY-MM-DD> --to "<destinatari>"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-source "$CTX_ROOT" --kind <legacy|authorization> --slug <slug> --title "<titolo>" --date <YYYY-MM-DD> --file <file>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-answers "$CTX_ROOT" --batch <P01> --md <modulo.md> --role <ruolo> --name "<nome>" --date <YYYY-MM-DD>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-open "$CTX_ROOT" --role <ruolo> --name "<nome>" --date <YYYY-MM-DD>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-append "$CTX_ROOT" --session <sessione> --question-file <domanda.txt> --answer-file <risposta.txt>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-close "$CTX_ROOT" --session <sessione> --minutes <minuti>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-outcomes "$CTX_ROOT" --batch <lotto> --outcomes "$CTX_ROOT/as-is/.work/discovery/outcomes-<lotto>.json"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-census "$CTX_ROOT" --source <fonte> --export <export.json> --date <YYYY-MM-DD>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-conflicts "$CTX_ROOT"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-propose "$CTX_ROOT"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/discovery/proposals.json" --by "<chi decide>" --accept <all|none|ID,ID>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-render "$CTX_ROOT"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-gate "$CTX_ROOT"
```

**3. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, **senza** i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e senza i file intermedi (`as-is/.work`); mostra `git status` prima e committa solo su conferma. Il push è una conferma separata.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 0 - scheletro, mappa validata"
```

Chiudi dicendo all'umano che la fase è ancora uno scheletro e che il lavoro vero lo porta il suo piano.

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Commit | a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. Questa fase non ha un passo LLM: non aprire i file dei repo di codice, nemmeno per «dare un'occhiata».
2. mai scrivere nei checkout né nei repo di codice. Niente `checkout`, `reset`, `clean`, `commit` dentro un checkout; si legge dagli oggetti git al commit pin, mai dal working tree.
3. il ledger si scrive solo con `apply`. Mai modificare a mano `claims.jsonl`, `evidence.ndjson` o `decisions.md`, mai riscrivere una proposta prima di applicarla.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. Qui non ci sono prompt: la regola vale per la catena delle fasi successive.
5. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
6. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`.
