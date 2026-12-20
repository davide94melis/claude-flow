# CONTEXT 01 — Base: bonifica, contratti dati, codebase demo — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Preparare tutto ciò su cui poggiano le 10 skill della fase CONTEXT: le 12 skill esistenti senza i quattro difetti B1-B4, i contratti dati della mappa as-is con un validatore che li fa rispettare, i path as-is iniettati in ogni skill, e un codebase legacy sintetico con trappole note e una storia git deterministica.

**Architecture:** Tre filoni nello stesso branch. (1) Correzioni testuali alle `SKILL.md`, ciascuna protetta da un test pytest che legge il testo: in questo repo la prosa non fa fallire una build, il test sì. (2) Il pacchetto Python `sdlc_asis`: schemi JSON draft-07 in `templates/asis/`, hashing degli span, proiezione *last-rev* del ledger, regole fra file e la CLI `validate`. (3) Il dataset `ordini-fatturazione-brownfield`: sorgente del codebase, piano della storia, builder deterministico, fixture della fase 0 e un elenco macchina delle trappole.

**Tech Stack:** Python 3.11 (CI) / 3.12 embeddable isolato (locale), `jsonschema` (Draft7Validator), `pyyaml`, `pytest`, Git Bash; il codebase demo è Java 8 + SQL/PL-SQL Oracle + JSP/JavaScript + shell.

**Spec:** `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4). Indice dei piani: `docs/superpowers/plans/2026-12-19-context-00-indice.md`.

## Global Constraints

- Branch `feat/context-phase`. Ogni commit nel formato `<type>(<scope>): <descrizione>`, chiuso da `Co-Authored-By: Claude <noreply@anthropic.com>`.
- Test locali: `python -m pytest plugins/sdlc-suite/scripts/tests -q`, dalla radice del repo. Il Python locale **ignora `PYTHONPATH`** (`python312._pth`): gli import passano da `conftest.py`, i sottoprocessi da un launcher che fa `sys.path.insert`.
- Dipendenze ammesse: libreria standard, `jsonschema`, `pyyaml`, `pytest`. Nessun'altra.
- Schemi: draft-07 (`"$schema": "http://json-schema.org/draft-07/schema#"`), solo `if/then/else`, `allOf`, `anyOf`, `not`, `const`, `enum`, `pattern`; **niente `$ref`, `definitions`, `oneOf`** (stile di casa, verificato su 11 schemi).
- Lingua: messaggi di errore, docstring e artefatti del pacchetto `sdlc_asis` in **inglese** (spec §9: «artefatti dev-facing EN»); testo delle `SKILL.md` in **italiano**.
- `.sdlc-local.json` resta piatto e leggibile con `grep -oP`: nessuna chiave annidata, niente `jq` (spec §9).
- Hashing: ogni hash di file o di span si calcola sul testo **UTF-8 senza BOM, con fine riga normalizzati a LF**. Un checkout Windows (CRLF) e uno Linux (LF) devono dare hash identici.
- Le `SKILL.md` di executor, debug e analyzer superano già le 800 righe: ogni aggiunta resta sotto le 25 righe per skill.
- Nessuna modifica a `solaria-agents/union-agents/`, `solaria-agents/agents/` né agli schemi del contratto AFU: appartengono all'altro team (spec §4.5, passo 7, fuori finestra).
- File del codebase demo che entrano nella storia di churn: la **prima riga** è un commento `Rif. ultima modifica: <TICKET>` nella sintassi del file (`//` Java e JS, `--` SQL, `#` shell, properties e crontab, `<%-- … --%>` JSP). Il builder del Task 13 usa quella riga.
- Nomi tecnici invariati (spec §0 punto 6): `as-is/`, `as-is/discovery/`, chiavi `discovery{}` e `discovery_mode`, prefisso `sdlc-asis-`.
- **Ogni modifica va replicata anche su `claude-flow`** (richiesta dell'utente, 2026-12-19). Il clone sta in `C:/Users/davmelis/Documents/MyGitHub/claude-flow`, branch `feat/context-phase`. Dopo che la revisione di un task è passata, l'orchestratore copia i file toccati secondo la mappatura qui sotto e fa un commit su `claude-flow` **con lo stesso messaggio**. Il push lo fa solo su conferma dell'utente.

  | Marketplace (interno) | `claude-flow` (pubblico) | Come |
  |---|---|---|
  | `plugins/sdlc-suite/{skills,scripts,templates,workflows,agents,examples}/**` | `{skills,scripts,templates,workflows,agents,examples}/**` | identico byte per byte, a meno dei fine riga |
  | `docs/superpowers/{specs,plans}/<file>` di questa fase | stesso percorso | **nomi del cliente resi generici**. Per il resto il testo è identico |
  | `docs/Fasi-New-way-of-working.md` · `plugins/sdlc-suite/SDLC_SKILLS_DOCUMENTATION.md` | `docs/Fasi-New-way-of-working.md` · `SDLC_SKILLS_DOCUMENTATION.md` | identico (piano 07) |
  | `solaria-agents/**`, `.github/**`, `README.md` di radice | — | solo marketplace |

  Eccezione già esistente, da non toccare: `workflows/README.md` differisce di proposito fra i due repo (installazione da marketplace contro `sync-installed.sh`).
- I test calcolano i path **dalla radice del plugin** (la cartella che contiene `skills/` e `scripts/`), mai dalla radice del repo git: così girano identici in `claude-flow`, dove quella cartella è la radice. I test che leggono `solaria-agents/` si saltano con `pytest.skip` quando la cartella non esiste.

### Decisioni di piano (la spec le lascia aperte; il revisore le vede qui)

| # | Decisione | Perché |
|---|---|---|
| DP1 | `fact_id = "f#" + sha256("<source_file>\n<locator>\n<span_sha256>")[:8]`, e il validatore lo ricalcola | la spec chiede ID «stabili attraverso i refresh» senza dire come; derivarli dall'ancora li rende stabili e verificabili |
| DP2 | Lo span è `"\n".join(righe[start-1:end])`, dove le righe sono il testo normalizzato (vedi sopra) spezzato su `"\n"` dopo aver tolto **un** eventuale `"\n"` finale; locator `L<n>` oppure `L<a>-L<b>` con `1 ≤ a ≤ b ≤ numero righe` | la spec dice «byte del range dopo normalizzazione a LF» ma non come si delimita il range |
| DP3 | La mappa `blob_sha` sta nella colonna `blob_sha` di `inventory.jsonl`; `manifest.json` registra `inventory_sha256` per legarla | su un prodotto da ~6 MLOC (dato cliente) una mappa per file dentro il manifest pesa megabyte e duplica l'inventario |
| DP4 | `.sdlc-local.json` guadagna la chiave piatta opzionale `"asis_repos": "<id1>,<id2>"`. Se c'è, deve coincidere con gli `id` di `perimeter.repos` in `landscape.yaml`; se manca, il confronto si salta con una nota | §4.2b chiede di fallire se i due insiemi di repo divergono, ma oggi `.sdlc-local.json` non elenca alcun repo |
| DP5 | `DATASET_PATH` **si toglie** dalle 7 skill (B4): zero letture in tutto il plugin, e `dataset/` è di Solaria e in sola lettura per il tech (`profile-setup:447`) | la spec chiede di scegliere fra usarlo e toglierlo |
| DP6 | Le istanze `PROFILE.json` e `CONST.json` **non portano `$schema`**. Lo schema sta nel plugin, `templates/profile.schema.json`, e lo leggono i test e `sdlc-profile-setup` | i `$schema` attuali puntano a file mai esistiti nel repo (`git log --all -S`), e un path relativo dal repo del cliente a quello del plugin non può risolversi |
| DP7 | Il dataset demo sta in `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/`, non in `solaria-agents/datasets/` | è il banco di prova delle skill, non un input di Solaria (Solaria non lo carica mai), e così ha una controparte in `claude-flow/examples/`, dove c'è già `standalone-project/` |

## Review Focus

1. **Checkout CRLF contro LF.** Su Windows i file escono con CRLF (`core.autocrlf=true`), in CI con LF. `span_sha256`, `landscape_sha` e l'HEAD del repo demo devono coincidere nei due casi. Test: `test_span_hash_identical_for_crlf_and_lf` (Task 8), `test_build_is_deterministic_across_line_endings` (Task 13).
2. **Cartella as-is incompleta o malformata.** Manca `landscape.yaml`, `claims.jsonl` ha una riga che non è JSON, un file ha il BOM, un locator esce dal file. Il validatore deve dare una violazione con file e riga, mai una traceback, e distinguere exit 1 (violazioni) da exit 2 (uso sbagliato o path inesistente). Test: `test_cli_reports_invalid_json_line_with_line_number`, `test_cli_missing_landscape_is_a_violation`, `test_cli_exit_2_on_missing_project_root` (Task 9).
3. **Progetto senza mappa as-is.** Greenfield, o brownfield non ancora mappato, o primo avvio di `sdlc-profile-setup` senza `.sdlc-local.json`: il blocco iniettato deve dire `ASIS_PRESENT=no` ed uscire 0, senza creare cartelle. Test: `test_block_runs_without_config` (Task 3).
4. **Blocco iniettato ritoccato a mano** (il rischio V5). `--check` deve accorgersene, `--replace` deve ripristinarlo, e i fine riga del file non devono cambiare. Test: `test_check_flag_detects_drift`, `test_crlf_preserved` (Task 3).
5. **Codice demo modificato dopo aver fissato il pin.** Qualunque ritocco a `code/` cambia l'HEAD costruito e rende stantio `commit_pin`. Il test deve fallire **stampando il nuovo SHA e i due file da aggiornare**, non solo «diverso». Test: `test_commit_pin_matches_built_head` (Task 14).

---

## File Structure

```
.github/workflows/verify.yml                         MODIFY  pip + step pytest
plugins/sdlc-suite/
  skills/*/SKILL.md (12)                              MODIFY  B1 (analyzer) · B4 (7) · B3 (executor, profile-setup) · B2 (profile-setup) · blocco as-is (12)
  skills/sdlc-profile-setup/_const-template.json      MODIFY  via $schema
  templates/profile.schema.json                       CREATE  B2
  templates/asis/{claim,evidence,landscape,manifest}.schema.json   CREATE
  scripts/dualize-paths.py                            MODIFY  ritirato (B4)
  scripts/inject-asis-common.py                       CREATE
  scripts/sdlc-asis.py                                CREATE  launcher della CLI
  scripts/sdlc_asis/{__init__,__main__,schemas,spans,ledger,rules}.py   CREATE
  scripts/tests/conftest.py                           CREATE  identico a main
  scripts/tests/fixtures/expected_CONST.json          MODIFY  via $schema
  scripts/tests/context/{conftest,test_ctx_bonifica,test_ctx_inject_asis,test_ctx_profile_schema,test_ctx_demo_dataset}.py   CREATE
  scripts/tests/sdlc_asis/{conftest,test_asis_claim_evidence_schema,test_asis_landscape_manifest_schema,test_asis_spans_ledger,test_asis_rules_cli}.py   CREATE
solaria-agents/datasets/creditiva-brownfield/constitution/{PROFILE,CONST}.json        MODIFY  via $schema
solaria-agents/datasets/nogo-creditiva-brownfield/constitution/{PROFILE,CONST}.json   MODIFY  via $schema
plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/                               CREATE
  README.md · .gitattributes · churn.yaml · build_demo.py
  code/{db,be,fe,batch,exchange}/…                    il repo legacy (snapshot finale)
  specs/                                              il project_repo: .sdlc-local.json, constitution/, as-is/
  expected/traps.yaml                                 mai mostrato alle skill
```

I test di testo delle skill vivono in `tests/context/`, quelli del pacchetto in `tests/sdlc_asis/`. Nomi di file **unici** in tutto `tests/`: senza `__init__.py`, pytest in modalità prepend va in errore su due file con lo stesso nome.

---

### Task 0: Allineamento di partenza di `claude-flow`

Lo esegue l'orchestratore, prima del Task 1. Non serve un sottoagente: non si scrive codice.

**Files** (nel clone `C:/Users/davmelis/Documents/MyGitHub/claude-flow`, già riclonato il 2026-12-19 da `davide94melis/claude-flow`):
- Modify: `skills/{sdlc-analyzer,sdlc-clarify,sdlc-reviewer}/SKILL.md`

Stato verificato il 2026-12-19 (confronto senza fine riga con `origin/main` del plugin). Divergono soltanto:
- tre `SKILL.md` in cui `claude-flow` è **indietro**: gli mancano le correzioni BUG-009, BUG-010 e BUG-011 della fix-wave della fusione (`f3c38f8`, `6f72304`, `5db2e22`) e la gestione del mirror `.en` (`02c7d93`);
- `workflows/README.md`, che differisce di proposito.

- [ ] **Step 1: Crea il branch**

Run: `git -C "C:/Users/davmelis/Documents/MyGitHub/claude-flow" switch -c feat/context-phase origin/main`

- [ ] **Step 2: Copia le tre `SKILL.md` di `origin/main` del plugin e fai il commit**

Per ognuna: `git show origin/main:plugins/sdlc-suite/skills/<skill>/SKILL.md > <claude-flow>/skills/<skill>/SKILL.md`. Poi il commit `chore(sync): allinea analyzer, clarify e reviewer al plugin (fix-wave BUG-009/010/011, mirror .en)`.

- [ ] **Step 3: Verifica**

Run: `diff -rq --strip-trailing-cr` fra `skills/`, `scripts/`, `templates/`, `workflows/` e `agents/` di `origin/main` del plugin e quelli di `claude-flow`.
Expected: l'unica differenza è `workflows/README.md`.

- [ ] **Step 4: Replica spec e piani**

Copia in `claude-flow/docs/superpowers/` la spec e i due piani, con i nomi del cliente resi generici (vedi Global Constraints). Fai il commit con lo stesso messaggio usato nel marketplace.

---

### Task 1: B1 — path del manifest, più infrastruttura di test e CI

**Files:**
- Create: `plugins/sdlc-suite/scripts/tests/conftest.py`
- Create: `plugins/sdlc-suite/scripts/tests/context/conftest.py`
- Create: `plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py`
- Modify: `plugins/sdlc-suite/skills/sdlc-analyzer/SKILL.md:380,594,595`
- Modify: `.github/workflows/verify.yml`

**Interfaces:**
- Produces:
  - fixture `skills_dir() -> Path` (= `plugins/sdlc-suite/skills`) e `skill_text(name: str) -> str` (legge `skills/<name>/SKILL.md` in UTF-8, fine riga normalizzati a LF), in `tests/context/conftest.py`;
  - modulo `tests/context/ctx_helpers.py` con le costanti:
    - `PLUGIN_ROOT: Path` = `Path(__file__).resolve().parents[3]`;
    - `SCRIPTS: Path` = `PLUGIN_ROOT / "scripts"`;
    - `MARKETPLACE_ROOT: Path | None` = `PLUGIN_ROOT.parents[1]` se `PLUGIN_ROOT.parent.name == "plugins"`, altrimenti `None` (in `claude-flow`);
    - `SKILLS: tuple[str, ...]` (i 12 nomi in ordine alfabetico). I test lo importano con `from ctx_helpers import …`: in modalità prepend pytest mette la cartella del test su `sys.path`. Le costanti non stanno nel `conftest` perché tre `conftest` con lo stesso nome di modulo rendono fragile l'import. Tutti i task successivi su `tests/context/` usano fixture e modulo.

- [ ] **Step 1: Ricrea `tests/conftest.py` identico a quello di `main`**

Run: `git show main:plugins/sdlc-suite/scripts/tests/conftest.py > plugins/sdlc-suite/scripts/tests/conftest.py`
Expected: `git diff --no-index <(git show main:plugins/sdlc-suite/scripts/tests/conftest.py) plugins/sdlc-suite/scripts/tests/conftest.py` non stampa nulla. Il file definisce `plans_fixtures`, che qui nessuno usa: va lasciato così perché il merge con la dashboard resti identico.

- [ ] **Step 2: Scrivi `tests/context/conftest.py` e il test che fallisce**

```python
def test_no_skill_reads_manifest_under_requirements(skills_dir):
    hits = [f"{p.parent.name}:{n}" for p in sorted(skills_dir.glob("*/SKILL.md"))
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if "requirements/afu-manifest.json" in line]
    assert hits == [], f"manifest read under requirements/ (B1): {hits}"
```

- [ ] **Step 3: Verifica che fallisca**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py -q`
Expected: FAIL con tre occorrenze, `sdlc-analyzer:380`, `:594` e `:595`.

- [ ] **Step 4: Correggi le tre righe dell'analyzer**

Le righe esatte (greppa il testo, i numeri sono indicativi):
- `:380` `(\`requirements/afu-manifest.json\`)` → `(\`afu-manifest.json\` alla radice del piano, \`$BASE_PATH/todo/<plan>/\`)`
- `:594` `letto da requirements/afu-manifest.json` → `letto da afu-manifest.json (radice del piano)`
- `:595` ``AFU manifest: `requirements/afu-manifest.json` `` → ``AFU manifest: `afu-manifest.json` ``

Nessun'altra skill e nessun produttore cambia: reviewer, updater e i tre prompt Solaria usano già la radice del piano.

- [ ] **Step 5: Aggiungi pytest alla CI**

In `.github/workflows/verify.yml`: la riga di installazione diventa `python -m pip install --disable-pip-version-check --quiet jsonschema pytest openpyxl pyyaml`. In coda, dopo l'ultimo check, aggiungi lo step `'Check 6/6 - sdlc-suite script tests'` con lo **stesso corpo** del `Check 6/7` di `main` (`git show main:.github/workflows/verify.yml`, lo step che lancia `python -m pytest plugins/sdlc-suite/scripts/tests -q`, con `::error title=sdlc-suite script tests failed::` e la riga `Fix:`). Aggiorna il commento in testa all'elenco dei check.

- [ ] **Step 6: Verifica che tutta la suite passi**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS, compresi i 7 test esistenti di `test_migrate_profile_split.py`.

- [ ] **Step 7: Commit**

```bash
git add plugins/sdlc-suite/scripts/tests .github/workflows/verify.yml plugins/sdlc-suite/skills/sdlc-analyzer/SKILL.md
git commit -m "fix(sdlc-analyzer): manifest sempre alla radice del piano (B1); pytest in CI"
```

---

### Task 2: B4 — via `DATASET_PATH`, e `dualize-paths.py` ritirato

**Files:**
- Modify: `plugins/sdlc-suite/skills/{sdlc-analyzer,sdlc-clarify,sdlc-estimator,sdlc-executor,sdlc-progress-report,sdlc-reviewer,sdlc-updater}/SKILL.md` (due righe ciascuna)
- Modify: `plugins/sdlc-suite/scripts/dualize-paths.py`
- Modify: `plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py`

**Interfaces:**
- Consumes: `skills_dir`, `skill_text`, `SKILLS` (Task 1).
- Produces: costante `DUALIZED: tuple[str, ...]` (i 7 nomi qui sopra) e helper `path_core(text: str) -> str` in `tests/context/ctx_helpers.py`. `path_core` restituisce il testo dalla riga che inizia con `## Risoluzione Path` (inclusa) alla prima riga che inizia con `### Sincronizzazione` (esclusa).

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_dataset_path_removed_from_skills(skills_dir):
    hits = [p.parent.name for p in skills_dir.glob("*/SKILL.md")
            if "DATASET_PATH" in p.read_text(encoding="utf-8")]
    assert hits == [], f"DATASET_PATH still assigned (B4, DP5): {sorted(hits)}"

def test_dualized_path_core_identical(skill_text):
    cores = {name: path_core(skill_text(name)) for name in DUALIZED}
    assert len(set(cores.values())) == 1, "the path core diverged across the 7 dualized skills"

def test_dualize_paths_refuses_to_run():
    r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "dualize-paths.py")],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "retired" in r.stderr
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py -q`
Expected: FAIL `test_dataset_path_removed_from_skills` (7 skill); FAIL `test_dualize_paths_refuses_to_run` (lo script parte e cerca un `claude-flow` inesistente). `test_dualized_path_core_identical` passa già: è la guardia per lo Step 3.

- [ ] **Step 3: Togli le 14 righe**

In ognuna delle 7 skill, togli `DATASET_PATH="$PROJECT_REPO/dataset" …` (ramo standalone) e `DATASET_PATH="" …` (ramo legacy). Togli le stesse due righe dal template di `dualize-paths.py` (`:40` e `:49`).

- [ ] **Step 4: Ritira `dualize-paths.py`**

Subito dopo la docstring, prima di qualunque altro codice: `sys.exit(RETIRED_MESSAGE)`, con `RETIRED_MESSAGE` che dice in inglese che lo script è *retired*, che la dualizzazione si è chiusa con WS0 (commit `87824b6`), che i blocchi ora si mantengono nelle `SKILL.md`, e che rieseguirlo li sovrascriverebbe con il vecchio blocco `.br-local.json` puntando a un clone `claude-flow` che non esiste più.

- [ ] **Step 5: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add plugins/sdlc-suite/skills plugins/sdlc-suite/scripts/dualize-paths.py plugins/sdlc-suite/scripts/tests/context
git commit -m "fix(sdlc-suite): via DATASET_PATH mai letto (B4); dualize-paths ritirato"
```

---

### Task 3: `inject-asis-common.py` — i path as-is in tutte le 12 skill

**Files:**
- Create: `plugins/sdlc-suite/scripts/inject-asis-common.py`
- Create: `plugins/sdlc-suite/scripts/tests/context/test_ctx_inject_asis.py`
- Modify: le 12 `plugins/sdlc-suite/skills/*/SKILL.md` (lanciando lo script)

**Interfaces:**
- Consumes: `SKILLS`, `skills_dir`, `skill_text` (Task 1).
- Produces:
  - `ASIS_HEADING = "## Contesto as-is"` e `ANCHOR = "## Modalità di orchestrazione"`, tutti e due confrontati con `line.startswith`;
  - `build_block() -> str`: il blocco qui sotto, dall'intestazione al `---` di chiusura incluso, senza riga vuota finale;
  - `inject_text(text: str, *, replace: bool) -> tuple[str, str]`: restituisce il nuovo testo e uno stato fra `INIETTATO`, `SKIP`, `REIMPOSTATO` e `INVARIATO`. Solleva `ValueError` se manca `ANCHOR`;
  - CLI `python -I inject-asis-common.py [--replace|--force] [--check] [--dry-run] [--skills-dir PATH]`. `--check` esce con 1 se almeno una skill cambierebbe; altrimenti l'uscita è 1 su qualunque errore e 0 in tutti gli altri casi.
  - Variabili shell disponibili in ogni skill, che il Task 4 e i piani 02-07 usano: `ASIS_PATH`, `LANDSCAPE_PATH`, `ASIS_MANIFEST`, `REFS_PATH`, `ASIS_PRESENT`.

Il blocco va **subito prima** della prima riga che inizia con `ANCHOR`, seguito da una riga vuota. Quell'intestazione esiste in tutte le 12 skill, anche nelle varianti `(classic | deep)` di brandkit, merge e verifier. Il blocco è **autonomo**: non dipende da `BASE_PATH`, che `sdlc-debug`, `sdlc-merge`, `sdlc-verifier`, `sdlc-profile-setup` e `sdlc-brandkit` non hanno. Così è identico byte per byte in tutte e 12 le skill. Il testo esatto, sotto la riga d'intestazione:

````markdown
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
````

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_block_injected_once_in_every_skill(skill_text):
    for name in SKILLS:
        lines = skill_text(name).split("\n")
        idx = [i for i, l in enumerate(lines) if l.startswith(ASIS_HEADING)]
        assert len(idx) == 1, name
        nxt = next(l for l in lines[idx[0] + 1:] if l.startswith("## "))
        assert nxt.startswith(ANCHOR), name

def test_inject_is_idempotent():           # inject_text due volte: 2° stato SKIP, testo identico
def test_replace_restores_hand_edited_block():   # una riga del blocco cambiata → REIMPOSTATO, == canonico
def test_check_flag_detects_drift(tmp_path):     # copia di skills_dir, un blocco ritoccato → --check rc 1
def test_check_passes_on_repo():                 # --check sul plugin vero → rc 0 (guardia V5 in CI)
def test_crlf_preserved():                       # input CRLF → output CRLF, ogni riga
def test_missing_anchor_raises():                # testo senza ANCHOR → ValueError
def test_block_runs_without_config(tmp_path):    # bash del blocco in cartella vuota → "ASIS_PRESENT=no", rc 0, nessuna cartella creata
def test_block_detects_standalone_asis(tmp_path):  # .sdlc-local.json con project_repo e <repo>/as-is/manifest.json → "ASIS_PRESENT=yes"
def test_block_legacy_paths(tmp_path):           # profiles_repo + profilo → ASIS_PATH == <profiles>/<profilo>/as-is (stampa con echo aggiunto nel test)
```

I test bash estraggono il recinto ```` ```bash ```` da `build_block()` e lo eseguono con `subprocess.run(["bash", "-c", code], cwd=tmp_path)`.

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_inject_asis.py -q`
Expected: FAIL all'import, perché lo script non esiste ancora.

- [ ] **Step 3: Implementa lo script**

Ricalca la forma di `inject-orchestration.py`: `REPO_ROOT` e `SKILLS_DIR` derivati da `__file__`, la lista esplicita `SKILLS` delle 12 skill, gli stessi stati e lo stesso exit 1 sugli errori. Se ne discosta su tre punti:
- **`--replace`** sostituisce dalla riga di `ASIS_HEADING` alla prima riga `---` che la segue, dentro il blocco;
- **i fine riga** si preservano: leggi in binario, rileva CRLF o LF, scrivi con lo stesso terminatore;
- **la scrittura** avviene solo se il contenuto cambia.

Per importarlo dai test, che non possono fare `import` di un nome col trattino, usa `importlib.util.spec_from_file_location`.

- [ ] **Step 4: Verifica che i test unitari passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_inject_asis.py -q`
Expected: PASS tutti, tranne `test_block_injected_once_in_every_skill` e `test_check_passes_on_repo`.

- [ ] **Step 5: Lancia lo script sul plugin**

Run: `python -I plugins/sdlc-suite/scripts/inject-asis-common.py`
Expected: 12 righe `INIETTATO`, exit 0. Controlla poi con `git diff --stat` che siano state toccate solo le 12 `SKILL.md`, e solo per aggiunta.

- [ ] **Step 6: Verifica che tutta la suite passi**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add plugins/sdlc-suite/scripts/inject-asis-common.py plugins/sdlc-suite/scripts/tests/context plugins/sdlc-suite/skills
git commit -m "feat(sdlc-suite): inject-asis-common, path as-is identici nelle 12 skill"
```

---

### Task 4: B3 — `references/` ha finalmente un lettore

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-executor/SKILL.md` (sezione del prompt al sottoagente, «File di riferimento», intorno a `:636`)
- Modify: `plugins/sdlc-suite/skills/sdlc-profile-setup/SKILL.md:318-332` (Step 7, copia dei file di riferimento)
- Modify: `plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py`

**Interfaces:**
- Consumes: `REFS_PATH` dal blocco iniettato (Task 3); `skill_text` (Task 1).

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_executor_passes_curated_references(skill_text):
    text = skill_text("sdlc-executor")
    section = text[text.index("File di riferimento"):][:1500]
    assert "$REFS_PATH" in section

def test_profile_setup_copies_references_per_mode(skill_text):
    step7 = skill_text("sdlc-profile-setup").split("Verranno copiati", 1)[1][:1200]
    assert "<project_repo>/references" in step7          # standalone
    assert "<profiles_repo>/<nome>/references" in step7  # legacy
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py -q`
Expected: FAIL tutti e due.

- [ ] **Step 3: Modifica l'executor**

Prima del blocco «File di riferimento» del prompt al sottoagente, aggiungi un'istruzione di massimo 4 righe. Se `$REFS_PATH` esiste e contiene file, si scelgono quelli **pertinenti alla task** (stesso layer o stesso tipo di file) e si aggiungono all'elenco «File di riferimento»; in modalità `deep` gli stessi path vanno passati nel campo `file_riferimento` del workflow. Nel template del prompt aggiungi la voce `- <file pertinenti da $REFS_PATH, se presenti>`. Il file `workflows/sdlc-executor-wave.js` **non cambia**: legge già `file_riferimento`.

- [ ] **Step 4: Modifica lo Step 7 di profile-setup**

Il blocco `mkdir`/`cp` diventa a due rami: standalone `<project_repo>/references`, legacy `<profiles_repo>/<nome>/references`. A quel punto del setup `.sdlc-local.json` può non esistere ancora, quindi non si usa `$REFS_PATH`. La frase dell'utente diventa «Verranno copiati nella cartella `references/` del progetto (standalone) o del profilo (legacy)».

- [ ] **Step 5: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add plugins/sdlc-suite/skills/sdlc-executor/SKILL.md plugins/sdlc-suite/skills/sdlc-profile-setup/SKILL.md plugins/sdlc-suite/scripts/tests/context
git commit -m "fix(sdlc-executor): i file curati in references/ arrivano ai sottoagenti (B3)"
```

---

### Task 5: B2 — uno schema vero per `PROFILE.json`

**Files:**
- Create: `plugins/sdlc-suite/templates/profile.schema.json`
- Create: `plugins/sdlc-suite/scripts/tests/context/test_ctx_profile_schema.py`
- Modify: `plugins/sdlc-suite/skills/sdlc-profile-setup/SKILL.md` (`:140-147` controllo dello schema, `:369-392` Step 8.2)
- Modify: `plugins/sdlc-suite/skills/sdlc-profile-setup/_const-template.json:2`
- Modify: `plugins/sdlc-suite/scripts/tests/fixtures/expected_CONST.json:2`
- Modify: `solaria-agents/datasets/{creditiva-brownfield,nogo-creditiva-brownfield}/constitution/{PROFILE,CONST}.json:2`

**Interfaces:**
- Produces: `templates/profile.schema.json`, che il Task 14 usa per il `PROFILE.json` del dataset demo.

Forma canonica. La radice ha `additionalProperties: false`; gli oggetti interni sono aperti, salvo dove indicato. Riconcilia le tre forme trovate dalla ricognizione: Step 8.2, dataset brownfield, dataset greenfield.

| Chiave | Tipo | Note |
|---|---|---|
| `project` | object, **obbligatorio** | `name` string **obbligatorio**; `client`, `description`, `domain` string; `type` enum `greenfield \| brownfield` |
| `tech_stack` | object, **obbligatorio** | `repositories`: array di `{sigla (obbl.), path, type (obbl., enum backend\|frontend\|mobile\|batch\|db\|integration\|other), language, framework, build_tool, test_framework}`; `backend` e `frontend` object; `languages` array di string; `infrastructure` object; `services` array |
| `architecture` | object | `style`, `auth`, `integration_patterns`, `deployment` |
| `conventions` | object | libero: i consumatori leggono a cascata (`executor:832`) |
| `design_system` · `domain` | object | — |
| `custom_agents` | array | — |
| `progress_report_template` | object | `mode` enum `official \| custom`; `path`, `confirmed_at`, `confirmed_by` string o null |

- [ ] **Step 1: Scrivi i test che falliscono**

```python
TRACKED_PROFILES = sorted(MARKETPLACE_ROOT.glob("solaria-agents/datasets/*/constitution/PROFILE.json")) if MARKETPLACE_ROOT else []
# in claude-flow la lista è vuota: il test parametrizzato si salta da solo

@pytest.mark.parametrize("path", TRACKED_PROFILES, ids=lambda p: p.parts[-3])
def test_tracked_profiles_validate(path):
    errors = sorted(Draft7Validator(SCHEMA).iter_errors(json.loads(path.read_text("utf-8"))), key=str)
    assert not errors, [e.message for e in errors]

def test_step_8_2_template_validates(skill_text):   # blocco ```json dopo "Struttura del JSON:" → valido
def test_no_dangling_schema_refs():                 # JSON in datasets/*/constitution, skills/**, scripts/tests/fixtures:
                                                    # un "$schema" non http(s) deve risolvere a un file esistente
def test_profile_setup_points_to_plugin_schema(skill_text):
    text = skill_text("sdlc-profile-setup")
    assert "${CLAUDE_PLUGIN_ROOT}/templates/profile.schema.json" in text
    assert "profile-schema.json" not in text
```

`TRACKED_PROFILES` deve contenere i 4 profili tracciati su `origin/main`. Con `git ls-files` restano fuori dalla scansione anche i dataset non tracciati presenti sul disco dell'utente, che questo piano non tocca.

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_profile_schema.py -q`
Expected: FAIL. Lo schema non esiste; ci sono 6 `$schema` pendenti; lo Step 8.2 dichiara un `$schema`.

- [ ] **Step 3: Scrivi lo schema e togli i `$schema` pendenti**

Lo schema segue la tabella qui sopra. Dalle 6 istanze togli la riga `"$schema": …` (DP6). Il test di `migrate-profile-split` copia il template di CONST, quindi `expected_CONST.json` cambia allo stesso modo.

- [ ] **Step 4: Aggiorna `sdlc-profile-setup`**

- `:144`: il controllo cerca `${CLAUDE_PLUGIN_ROOT}/templates/profile.schema.json`, non più un file nel repo dei profili.
- `:371`: «struttura come da `profile.schema.json` del plugin».
- Nel JSON dello Step 8.2: niente `$schema`. `tech_stack` porta `"repositories": [ { "sigla": "<SIGLA>", "path": "<path>", "type": "<backend|frontend|…>" } ]`, compilato da sigla e path raccolti allo Step 3 e da tipo, linguaggio e framework dello Step 4. Lo Step 3 dice già «Salva nome, sigla e path», ma oggi nessuno step porta quei dati nel JSON.

- [ ] **Step 5: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS, compresi i test di `migrate-profile-split` e la verifica che i profili dei dataset siano validi.

- [ ] **Step 6: Commit**

```bash
git add plugins/sdlc-suite/templates/profile.schema.json plugins/sdlc-suite/skills/sdlc-profile-setup plugins/sdlc-suite/scripts/tests solaria-agents/datasets/creditiva-brownfield solaria-agents/datasets/nogo-creditiva-brownfield
git commit -m "fix(sdlc-profile-setup): schema vero di PROFILE.json, via i \$schema pendenti (B2)"
```

---

### Task 6: Schemi del ledger — `claim` ed `evidence`

**Files:**
- Create: `plugins/sdlc-suite/templates/asis/claim.schema.json`, `plugins/sdlc-suite/templates/asis/evidence.schema.json`
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/__init__.py`, `plugins/sdlc-suite/scripts/sdlc_asis/schemas.py`
- Create: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_claim_evidence_schema.py`

**Interfaces:**
- Produces:
  - `sdlc_asis.schemas.load_schema(name: str) -> dict`, con `name ∈ {"claim", "evidence", "landscape", "manifest"}`. Gli schemi stanno in `plugins/sdlc-suite/templates/asis/<name>.schema.json` e si trovano da `__file__`.
  - `sdlc_asis.schemas.validate_document(name: str, instance: dict) -> list[str]`: messaggi ordinati, nella forma `"at '<json/path>': <message>"`; la radice ha path `<root>`.

**`claim.schema.json`**, radice `additionalProperties: false`:

| Regola | Valore (spec §4.1) |
|---|---|
| obbligatori | `id`, `rev`, `statement`, `kind`, `status`, `evidence` |
| `id` | `^AS-[A-Z][A-Z0-9]*-[0-9]{3}$` |
| `rev` | integer ≥ 1 |
| `kind` | `redocumentation \| design-recovery \| data-derived \| config-derived \| declared` |
| `status` | `confirmed \| inferred \| declared \| refuted \| gap` |
| `evidence`, `refuted_by` | array, `minItems: 1`, elementi `^f#[0-9a-f]{8}$` |
| `scope` | object chiuso: `repos`, `modules`, `tables`, `endpoints`, `screens`, `capabilities`, ognuno array di string |
| `topic` | `perimeter \| architecture \| criticality \| risk \| history` |
| `criticality` | integer 0-3 |
| `conflict_group` | `^cg#[a-z0-9][a-z0-9-]*$` |
| facoltativi liberi | `liveness`, `behavior` (`pre`, `post`, `inv`), `verification` (`test_ref`), `review` (`sme`, `verdict`, `date`), `refutation` |
| se `status = refuted` | obbligatori `refuted_by` e `refutation` |
| se `kind = declared` | obbligatori `declared_by`, `topic`, `scope` |
| se `kind ≠ declared` | vietati `declared_by`, `topic`, `criticality` |
| `criticality` | presente **se e solo se** `topic = criticality` |
| `declared_by.kind = person` | obbligatori `role`, `name`, `date` (`^\d{4}-\d{2}-\d{2}$`), `session` |
| `declared_by.kind = document` | obbligatori `title`, `doc_date` (data), `slug` |
| `declared_by.kind = none` | obbligatorio `reason` |

**`evidence.schema.json`**, radice `additionalProperties: false`:

| Regola | Valore (spec §4.1, Rev. 4) |
|---|---|
| obbligatori | `fact_id`, `source_file`, `locator`, `span_sha256`, `extractor`, `extractor_version`, `method`, `confidence`, `human_verified` |
| `source_file` | relativo alla radice del progetto: `^(?!/)(?![A-Za-z]:)(?!.*\.\.).+$` |
| `locator` | `^L[1-9][0-9]*(-L[1-9][0-9]*)?$` |
| `span_sha256` | `^[0-9a-f]{64}$` |
| `extractor` | `^(inventory\|import-graph\|ddl\|catalog\|orm\|ctags\|tree-sitter\|regex\|config\|crawl)(\+llm)?$` oppure `^(census\|interview\|legacy-doc)$` |
| `method` | `static-read \| dynamic-probe \| stakeholder-declared \| legacy-doc` |
| `confidence` | number 0-1; facoltativo `note` string |
| se `method = stakeholder-declared` | `extractor` = `interview`; `confidence ∈ {0.9, 0.7, 0.5, 0.3}` |
| se `method = legacy-doc` | `extractor` = `legacy-doc`; se `confidence > 0.4` sono obbligatori `human_verified: true` e `note` |

- [ ] **Step 1: Scrivi i test parametrizzati che falliscono**

Il test di base è un claim valido, mutato in memoria: lo stesso schema di `validate_controls.py`, con `copy.deepcopy` e poi `pop` o assegnazione. Il claim di base è `{"id": "AS-DIV-007", "rev": 1, "statement": "…", "kind": "design-recovery", "status": "inferred", "evidence": ["f#a91c0b3e"]}`. Le due costanti dei casi sono:
- `DECLARED`: `kind: declared`, `status: declared`, `topic: architecture`, `scope: {"modules": ["it.x"]}` e un `declared_by` di tipo `person` completo;
- `DECLARED_GAP`: come `DECLARED`, ma con `status: gap` e `declared_by: {"kind": "none", "reason": "no-interlocutor"}`.

Casi minimi:

```python
@pytest.mark.parametrize("label,mutate,ok", [
    ("valid inferred claim",               lambda c: c,                                                True),
    ("orphan claim: empty evidence",       lambda c: c.update(evidence=[]),                            False),
    ("declared without declared_by",       lambda c: (c.update(DECLARED), c.pop("declared_by")),       False),
    ("refuted without refuted_by",         lambda c: c.update(status="refuted", refutation="x"),       False),
    ("refuted with refuted_by+refutation", lambda c: c.update(status="refuted", refuted_by=["f#0000aaaa"], refutation="x"), True),
    ("criticality without topic",          lambda c: (c.update(DECLARED), c.update(topic="risk", criticality=2)), False),
    ("topic on non-declared claim",        lambda c: c.update(topic="risk"),                           False),
    ("declared_by person without session", lambda c: (c.update(DECLARED), c["declared_by"].pop("session")), False),
    ("declared_by none with reason",       lambda c: (c.update(DECLARED_GAP)),                        True),
    ("bad id grammar",                     lambda c: c.update(id="AS-div-7"),                          False),
])
def test_claim_schema(label, mutate, ok): ...
```

Stessa struttura per `test_evidence_schema`. Casi minimi: fatto valido `static-read`; `legacy-doc` con 0.5 senza `human_verified` (fallisce); `legacy-doc` con 0.5, `human_verified: true` e `note` (passa); `stakeholder-declared` con 0.8 (fallisce); `interview+llm` (fallisce); `tree-sitter+llm` (passa); locator `L0` (fallisce); `source_file` assoluto o con `..` (fallisce).

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_claim_evidence_schema.py -q`
Expected: FAIL all'import di `sdlc_asis`.

- [ ] **Step 3: Implementa gli schemi e `schemas.py`**

Per ogni regola «se X allora Y» usa un `if/then`, tutti dentro un `allOf`. `validate_document` usa `Draft7Validator(load_schema(name)).iter_errors`; `load_schema` fa `Draft7Validator.check_schema` alla prima lettura.

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/templates/asis plugins/sdlc-suite/scripts/sdlc_asis plugins/sdlc-suite/scripts/tests/sdlc_asis
git commit -m "feat(sdlc-asis): schemi di claim ed evidence, con le regole della fase 0"
```

---

### Task 7: Schemi di `landscape.yaml` e `manifest.json`

**Files:**
- Create: `plugins/sdlc-suite/templates/asis/landscape.schema.json`, `plugins/sdlc-suite/templates/asis/manifest.schema.json`
- Create: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_landscape_manifest_schema.py`

**Interfaces:**
- Consumes: `validate_document` (Task 6), invariata.

**`landscape.schema.json`** (il documento YAML già caricato), spec §4.2b:

| Regola | Valore |
|---|---|
| radice | `{perimeter}` obbligatorio, chiusa |
| `perimeter` obbligatori | `discovery_mode` (`interview \| legacy-doc \| degraded-3`), `revalidated_at` (data), `declared_by`, `repos` |
| `perimeter` facoltativi | `databases`, `interfaces`, `batch`, `out_of_scope` (array) |
| `declared_by` | `kind` obbligatorio; `person` → `role`, `date`; `document` → `title`, `doc_date`; `none` → `reason` |
| campi comuni a ogni asset | `id` (`^[A-Za-z0-9][A-Za-z0-9_.-]*$`) e `access` (`granted \| pending \| denied \| unknown`) obbligatori; `owner`, `blocker` string; `probe_allowed` boolean (assente = false); `access_evidence` `^f#[0-9a-f]{8}$` |
| `repos[]` | + `url` obbligatorio, `commit_pin` (`^[0-9a-f]{7,40}$`), `language` |
| `databases[]` · `interfaces[]` · `batch[]` | + `engine`, `env` · + `kind`, `protocol`, `direction` (`inbound \| outbound \| bidirectional`), `counterparty`, `env` · + `scheduler`, `declared_cadence` |
| `out_of_scope[]` | `id`, `reason`, `evidence` obbligatori |
| se `access = granted` | obbligatorio `access_evidence`; per i `repos[]` anche `commit_pin` |
| se `discovery_mode = degraded-3` | `declared_by.kind` = `none` e nessun asset con `access: granted` |

**`manifest.schema.json`**, radice chiusa:

| Regola | Valore |
|---|---|
| obbligatori | `schema_version` (const 1), `repos` (array di `{id, commit_pin}`, entrambi obbligatori) |
| facoltativi | `extractor_versions` e `prompt_versions` (object di string), `card_hashes` (object con valori `^[0-9a-f]{64}$`), `inventory_sha256` (DP3), `discovery` |
| `discovery` | chiuso, tutti obbligatori: `landscape` (const `as-is/discovery/landscape.yaml`), `landscape_sha` (64 hex), `discovery_mode` (stesso enum), `declared_claims` e `unverified_declared` (integer ≥ 0) |

- [ ] **Step 1: Scrivi i test parametrizzati che falliscono**

Casi minimi della spec §8: `landscape` valido minimo (passa); forma `degraded-3` con tutto `unknown`, nessun `access_evidence` e `declared_by: {kind: none, reason: no-interlocutor}` (passa); `access: granted` senza `access_evidence` (fallisce); repo `granted` senza `commit_pin` (fallisce); `degraded-3` con un asset `granted` (fallisce); `out_of_scope` senza `evidence` (fallisce); `manifest` minimo (passa); `manifest` con chiave sconosciuta alla radice (fallisce); `discovery` senza `landscape_sha` (fallisce).

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_landscape_manifest_schema.py -q`
Expected: FAIL, perché gli schemi non esistono.

- [ ] **Step 3: Scrivi i due schemi**

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/templates/asis plugins/sdlc-suite/scripts/tests/sdlc_asis
git commit -m "feat(sdlc-asis): schemi di landscape.yaml e manifest.json"
```

---

### Task 8: Span e ledger

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/spans.py`, `plugins/sdlc-suite/scripts/sdlc_asis/ledger.py`
- Create: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_spans_ledger.py`

**Interfaces:**
- Produces (`spans.py`):
  - `normalize_text(raw: bytes) -> str`: decodifica UTF-8, toglie il BOM, porta CRLF e CR a LF. Solleva `UnicodeDecodeError` se i byte non sono UTF-8;
  - `parse_locator(locator: str) -> tuple[int, int]`: solleva `ValueError` se il formato è sbagliato o se `a > b`;
  - `span_text(text: str, locator: str) -> str` (DP2): solleva `ValueError` se il range esce dal testo;
  - `span_sha256(path: Path, locator: str) -> str`;
  - `file_sha256(path: Path) -> str`, sul testo normalizzato. Si usa per `landscape_sha`;
  - `fact_id_for(source_file: str, locator: str, span_sha: str) -> str` (DP1).
- Produces (`ledger.py`):
  - `@dataclass(frozen=True) class Row: line: int; data: dict`;
  - `read_jsonl(path: Path) -> tuple[list[Row], list[tuple[int, str]]]`: restituisce le righe valide e, per quelle che non sono JSON, coppie (numero di riga, errore). Le righe vuote si ignorano;
  - `project_last_rev(rows: list[Row]) -> dict[str, dict]`: per ogni `id`, la riga con `rev` massimo;
  - `revision_errors(rows: list[Row]) -> list[tuple[int, str]]`: per ogni `id`, i `rev` devono crescere strettamente nell'ordine del file. Un duplicato o un regresso è un errore, con il numero di riga.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_span_hash_identical_for_crlf_and_lf(tmp_path):
    body = "riga uno\nperché due\nriga tre\n"
    (tmp_path / "lf.md").write_bytes(body.encode())
    (tmp_path / "crlf.md").write_bytes(("\ufeff" + body.replace("\n", "\r\n")).encode())
    assert span_sha256(tmp_path / "lf.md", "L2-L3") == span_sha256(tmp_path / "crlf.md", "L2-L3")
    assert span_sha256(tmp_path / "lf.md", "L2") == hashlib.sha256("perché due".encode()).hexdigest()

def test_locator_out_of_range_raises(tmp_path):      # "L3-L9" su 3 righe → ValueError
def test_locator_grammar():                          # "L0", "L5-L2", "5-6", "L2-" → ValueError; "L7" → (7, 7)
def test_fact_id_is_derived_from_anchor():           # == "f#" + sha256("a.md\nL2\n<hex>")[:8]
def test_last_rev_projection_wins():                 # stesso id, rev 1 declared e rev 2 refuted → refuted
def test_duplicate_rev_is_an_error():                # due righe rev 1 per lo stesso id → errore con la 2a riga
def test_invalid_json_line_reported_with_number(tmp_path):  # riga 3 troncata → [(3, ...)], righe 1-2 lette
```

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_spans_ledger.py -q`
Expected: FAIL all'import.

- [ ] **Step 3: Implementa `spans.py` e `ledger.py`**

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/scripts/sdlc_asis plugins/sdlc-suite/scripts/tests/sdlc_asis
git commit -m "feat(sdlc-asis): hashing degli span e proiezione last-rev del ledger"
```

---

### Task 9: Regole fra file e CLI `validate`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/rules.py`, `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py`, `plugins/sdlc-suite/scripts/sdlc-asis.py`
- Create: `plugins/sdlc-suite/scripts/tests/sdlc_asis/conftest.py`, `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_rules_cli.py`

**Interfaces:**
- Consumes: `validate_document` (Task 6), `spans.*` e `ledger.*` (Task 8).
- Produces:
  - `@dataclass(frozen=True) class Violation: code: str; where: str; message: str`. `where` è `"<file relativo>[:<riga>]"`;
  - `check_project(project_root: Path, sdlc_local: Path | None = None) -> list[Violation]`, ordinata per `(where, code)`. Se `sdlc_local` è `None`, usa `<project_root>/.sdlc-local.json` quando esiste;
  - CLI `python plugins/sdlc-suite/scripts/sdlc-asis.py validate <project_root> [--sdlc-local PATH]`. Stampa `CODE where: message` per riga, poi `OK` oppure `N violation(s)`. Exit **0** senza violazioni, **1** con violazioni, **2** se `project_root` non esiste o gli argomenti sono sbagliati;
  - fixture `make_project(tmp_path) -> Path` in `tests/sdlc_asis/conftest.py`. Scrive un progetto minimo valido: `as-is/manifest.json`, `as-is/discovery/landscape.yaml` con un repo `granted`, `as-is/discovery/interviews/<file>.md`, `as-is/discovery/authorizations/<file>.md`, un fatto per ciascuno dei due documenti, e un claim `declared`. Hash e `fact_id` si calcolano con `sdlc_asis.spans`. Il Task 14 la riusa come modello.

**Codici di violazione** (insieme chiuso, uno per regola):

| Codice | Regola |
|---|---|
| `MISSING_FILE` | manca `as-is/manifest.json` o `as-is/discovery/landscape.yaml`. `claims.jsonl` ed `evidence.ndjson` sono facoltativi: assenti valgono vuoti |
| `JSON` · `YAML` | riga JSONL non valida (con numero di riga), YAML non leggibile, file non UTF-8 |
| `SCHEMA` | ogni riga di claim ed evidence, `landscape` e `manifest` contro il proprio schema |
| `REV_ORDER` | `revision_errors` |
| `FACT_UNKNOWN` | un claim cita in `evidence`/`refuted_by`, o il landscape cita in `access_evidence`/`out_of_scope[].evidence`, un `fact_id` assente da `evidence.ndjson` (invariante 1) |
| `FACT_ID_MISMATCH` | `fact_id` diverso da `fact_id_for(...)` (DP1) |
| `SPAN_FILE_MISSING` · `SPAN_OUT_OF_RANGE` · `SPAN_MISMATCH` | il `source_file` del fatto non esiste · il locator esce dal file · l'hash ricalcolato è diverso |
| `ACCESS_EVIDENCE_NOT_AUTHORIZATION` | il fatto citato da `access_evidence` non ha `source_file` sotto `as-is/discovery/authorizations/` (§4.2b) |
| `REPO_SET_DIVERGENCE` | `asis_repos` di `.sdlc-local.json` ≠ insieme degli `id` di `perimeter.repos` (DP4). Se la chiave manca, nessuna violazione |
| `MANIFEST_PIN_MISMATCH` | per un repo presente in tutti e due, `manifest.repos[].commit_pin` ≠ `landscape` `commit_pin` |
| `LANDSCAPE_SHA_MISMATCH` | `manifest.discovery.landscape_sha` ≠ `file_sha256(landscape.yaml)` |
| `DECLARED_COUNT_MISMATCH` | `discovery.declared_claims` ≠ numero di claim `kind: declared` nella proiezione last-rev; `unverified_declared` ≠ quelli con `status: declared` |

- [ ] **Step 1: Scrivi i test che falliscono**

Un test per codice, ognuno parte da `make_project` e applica **una** mutazione. Più questi:

```python
def test_valid_project_has_no_violations(make_project):        # check_project(...) == []
def test_two_revisions_only_last_counts(make_project):         # rev 2 refuted + refuted_by valido: nessuna violazione, conteggi aggiornati
def test_cli_reports_invalid_json_line_with_line_number(make_project):  # rc 1, "JSON as-is/claims.jsonl:2"
def test_cli_missing_landscape_is_a_violation(make_project):   # rc 1, "MISSING_FILE"
def test_cli_exit_2_on_missing_project_root(tmp_path):         # rc 2
def test_cli_ok_output(make_project):                          # rc 0, ultima riga "OK"
```

I test della CLI lanciano il launcher con `subprocess.run([sys.executable, str(LAUNCHER), "validate", str(root)], cwd=<cartella temporanea>)`, **senza `-I`**, togliendo dall'ambiente `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` (R19: l'interprete locale ignora già `PYTHONPATH` per via del suo `._pth`, mentre `-I` nasconderebbe i pacchetti utente, dove sta PyYAML).

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_rules_cli.py -q`
Expected: FAIL all'import.

- [ ] **Step 3: Implementa `rules.py`, `__main__.py` e il launcher**

Il launcher fa `sys.path.insert(0, <cartella scripts>)` e chiama `sdlc_asis.__main__.main()`, che usa `argparse` con un solo sottocomando, `validate`. Tutte le eccezioni attese (file, decodifica, YAML) diventano violazioni: una traceback è un bug.

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/scripts/sdlc_asis plugins/sdlc-suite/scripts/sdlc-asis.py plugins/sdlc-suite/scripts/tests/sdlc_asis
git commit -m "feat(sdlc-asis): regole fra file e CLI validate"
```

---

### Task 10: Dataset demo — impianto e strato dati

Il dominio è gestione ordini e fatturazione di un distributore all'ingrosso: neutro rispetto a qualunque cliente (spec §1, «agnostico»). Il codice è legacy **di proposito**: SQL Oracle senza FK, nomi in italiano nel DB e misti nel codice.

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/README.md`
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/.gitattributes`, con contenuto `* text=auto eol=lf`
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/code/db/ddl/01_tabelle.sql`, `code/db/plsql/pkg_fatturazione.sql`, `code/db/seed/01_stati_ordine.sql`, `code/db/seed/02_clienti.sql`
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/traps.yaml`
- Create: `plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py`

**Interfaces:**
- Produces:
  - formato di `expected/traps.yaml`: una lista di voci `{id, phase, description, file, pattern, absent?: bool, only_in?: [path], expect: {...}}`. `file` e `only_in` sono relativi alla cartella del dataset; `pattern` è una regex Python cercata in `file`; con `absent: true` il pattern **non** deve comparire; con `only_in`, il pattern può comparire solo in quei file dentro `code/`. `expect` descrive in testo strutturato l'esito che la fase indicata deve produrre, e lo leggeranno i piani 02-04. I Task 11, 12 e 14 aggiungono voci a questo file;
  - costante `DATASET = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"`, in `ctx_helpers.py`.

Trappole da piantare in questo task. Le regex vanno scritte nel file.

| id | file | cosa |
|---|---|---|
| `T-DB-01` | `code/db/ddl/01_tabelle.sql` | **nessuna FK dichiarata**: `(?i)foreign\s+key\|\breferences\b` con `absent: true` |
| `T-DB-02` | idem | relazione implicita `ORDINI.COD_CLI → CLIENTI.ID_CLIENTE`: nomi diversi, nessun vincolo |
| `T-DB-03` | `code/db/seed/01_stati_ordine.sql` | tabella di lookup `STATI_ORDINE` (`BZ`, `CF`, `EV`, `FT`, `AN`) |
| `T-DB-04` | `code/db/plsql/pkg_fatturazione.sql` | tabella di audit `AUDIT_EVENTI`, scritta solo dal package |
| `T-DB-05` | DDL, `only_in: [code/db/ddl/01_tabelle.sql]` | tabella **morta** `ORD_STORICO_2009`: definita e mai letta né scritta |
| `T-DB-06` | `code/db/plsql/pkg_fatturazione.sql` | **regola nascosta** in `PKG_FATTURAZIONE.CALCOLA_SCONTO`: 3% se il cliente ha almeno 10 ordini evasi negli ultimi 365 giorni **e** paga con bonifico anticipato (`TIPO_PAG = 'BA'`), mai sulle righe di articoli in promozione (`FLG_PROMO = 'S'`) |
| `T-DB-07` | `code/db/seed/02_clienti.sql` | `INSERT` di seed con dati personali **finti ma ben formati**: email, IBAN italiano, codice fiscale. È l'input del filtro egress del piano 02 (D12) |

Tabelle minime: `CLIENTI`, `ORDINI`, `RIGHE_ORDINE`, `ARTICOLI`, `FATTURE`, `RIGHE_FATTURA`, `STATI_ORDINE`, `AUDIT_EVENTI`, `ORD_STORICO_2009`. Colonne con nomi che il codice Java chiamerà in un altro modo: `CLIENTI.RAG_SOC`, `FATTURE.DT_EMIS`, `CLIENTI.FIDO`.

- [ ] **Step 1: Scrivi il test che fallisce**

```python
TRAPS = yaml.safe_load((DATASET / "expected/traps.yaml").read_text("utf-8")) if (DATASET / "expected/traps.yaml").exists() else []

def test_traps_file_exists():
    assert (DATASET / "expected/traps.yaml").is_file()

@pytest.mark.parametrize("trap", TRAPS, ids=lambda t: t["id"])
def test_trap_anchor(trap):
    text = (DATASET / trap["file"]).read_text("utf-8")
    found = re.search(trap["pattern"], text, re.M) is not None
    assert found != trap.get("absent", False), trap["id"]
    for other in (DATASET / "code").rglob("*"):
        if trap.get("only_in") and other.is_file() and str(other.relative_to(DATASET)).replace("\\", "/") not in trap["only_in"]:
            assert not re.search(trap["pattern"], other.read_text("utf-8", errors="replace")), (trap["id"], other)

def test_churnable_files_carry_header():   # ogni file sotto code/ con estensione .java .js .jsp .sql .sh .properties, e crontab:
                                           # la prima riga contiene "Rif. ultima modifica: "
```

- [ ] **Step 2: Verifica che fallisca**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q`
Expected: FAIL `test_traps_file_exists`.

- [ ] **Step 3: Scrivi README, `.gitattributes`, i file SQL e le voci di `traps.yaml`**

Il README spiega:
- `code/` è il repo legacy;
- `specs/` è il `project_repo`;
- le skill vedono **solo** la copia costruita da `build_demo.py`;
- `expected/` non va mai dato alle skill (è il ledger delle risposte);
- `churn.yaml` più l'intestazione `Rif. ultima modifica` producono la storia;
- il churn a 90 giorni si conta **dalla data del commit HEAD**, non dall'orologio.

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py
git commit -m "feat(dataset): ordini-fatturazione-brownfield, strato dati con trappole"
```

---

### Task 11: Dataset demo — backend Java

**Files:**
- Create: sotto `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/code/be/src/main/java/it/demo/of/`, i package `ordini/`, `fatturazione/`, `clienti/`, `common/`, `export/`, `export/formatters/`, `batch/`. Inoltre `code/be/src/main/resources/application.properties` e `code/be/pom.xml`
- Modify: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/traps.yaml`

**Interfaces:**
- Consumes: le tabelle del Task 10 (nomi esatti delle colonne); il formato di `traps.yaml`.

| id | file | cosa |
|---|---|---|
| `T-BE-01` | `ordini/OrderDao.java` | join scritta nel codice: `JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI`. È il segnale «join minati dal codice» della fase 2 |
| `T-BE-02` | `export/formatters/LegacyCsvFormatter.java`, `only_in: [code/be/src/main/resources/application.properties]` per il nome qualificato | modulo raggiungibile **solo per reflection**: `ExportService` fa `Class.forName(props.getProperty("export.formatter"))`, e il nome della classe compare solo nel file properties. È il falso positivo del dead code |
| `T-BE-03` | `ordini/OrderValidator.java` | validazione server: quantità per riga ≤ **999**, partita IVA di **11** cifre esatte |
| `T-BE-04` | `fatturazione/InvoiceNumbering.java` | numerazione `FT/<anno>/<progressivo>`, che riparte ogni anno |
| `T-BE-05` | `ordini/OrderService.java` | blocco per fido: l'ordine si rifiuta se esposizione + totale > `CLIENTI.FIDO` |
| `T-BE-06` | `ordini/OrderStatus.java` | macchina a stati `BZ→CF→EV→FT`; `AN` solo da `BZ` o `CF` |
| `T-BE-07` | `fatturazione/InvoiceService.java` | confine di transazione: `emettiFattura` scrive `FATTURE`, `RIGHE_FATTURA`, aggiorna `ORDINI` e chiama `PKG_FATTURAZIONE.CALCOLA_SCONTO`, tutto in **una** transazione |
| `T-BE-08` | `batch/EsportaFattureJob.java` | il job si ferma con eccezione se un cliente ha la partita IVA vuota: conferma il rischio dichiarato `AS-RISK-001` del Task 14 |
| `T-BE-09` | `common/NotificationService.java` | costante con un'email personale scritta nel codice (input del filtro egress, D12) |
| `T-NAM-01` | `clienti/Customer.java` | discrepanze di nome DB↔codice: `RAG_SOC`↔`companyName`, `FIDO`↔`creditLimit` (`DT_EMIS`↔`issueDate` va in `Invoice.java`) |

Il volume punta a circa **2.200 righe** non vuote di Java, con una classe per file. Le classi di `fatturazione/` devono essere le più ramificate, così che ranking A le metta in alto anche per complessità. Ogni file inizia con la riga `// Rif. ultima modifica: <TICKET>`.

- [ ] **Step 1: Aggiungi a `traps.yaml` le voci qui sopra**, con le regex. Il test parametrizzato del Task 10 diventa rosso.

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q`
Expected: FAIL sulle voci `T-BE-*` e `T-NAM-01`, perché i file non esistono.

- [ ] **Step 2: Scrivi il codice Java**, `application.properties` e `pom.xml` (Java 8, nessuna dipendenza oltre il driver JDBC dichiarato).

- [ ] **Step 3: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield
git commit -m "feat(dataset): backend Java legacy con regole, reflection e transazioni"
```

---

### Task 12: Dataset demo — frontend, batch e scambio file

**Files:**
- Create: sotto `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/code/`: `fe/webapp/{menu,ordini,ordine-dettaglio,fatture,clienti-admin}.jsp`, `fe/webapp/js/{ordine,comune}.js`, `batch/crontab`, `batch/run-export.sh`, `exchange/tracciato-fatture.txt`
- Modify: `expected/traps.yaml`, `plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py`

| id | file | cosa |
|---|---|---|
| `T-FE-01` | `fe/webapp/js/ordine.js` | validazione client **in conflitto** con il server: quantità ≤ **9999**, partita IVA di 11 **o** 16 caratteri (il caso `conflict_group` con `T-BE-03`) |
| `T-FE-02` | `fe/webapp/menu.jsp` | grafo di navigazione `menu → ordini → ordine-dettaglio → fatture` |
| `T-FE-03` | `fe/webapp/clienti-admin.jsp` | schermata visibile solo al ruolo `ADMIN` (controllo nel JSP) |
| `T-BAT-01` | `batch/crontab` | `0 23 * * 1-5 /opt/of/batch/run-export.sh`. Smentisce il runbook (02:00) di `AS-HIST-001` |
| `T-INT-01` | `exchange/tracciato-fatture.txt`, `batch/run-export.sh` | tracciato a lunghezza fissa di 120 caratteri verso un sistema esterno `STUDIO-CONTABILE`, spedito via `sftp` |

- [ ] **Step 1: Aggiungi le voci a `traps.yaml` e il test del volume**

```python
def test_demo_loc_in_range():
    n = sum(1 for p in (DATASET / "code").rglob("*") if p.is_file()
            for line in p.read_text("utf-8").splitlines() if line.strip())
    assert 3000 <= n <= 5000, n     # spec §6: ~3-5k LOC
```

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q`
Expected: FAIL sulle voci nuove e su `test_demo_loc_in_range`.

- [ ] **Step 2: Scrivi JSP, JavaScript (senza librerie, stile anni 2000), crontab, script shell e tracciato.** Il volume totale di `code/` deve stare fra 3.000 e 5.000 righe non vuote: se serve, si regola sul backend senza togliere trappole.

- [ ] **Step 3: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield plugins/sdlc-suite/scripts/tests/context
git commit -m "feat(dataset): frontend JSP, batch notturno e tracciato a lunghezza fissa"
```

---

### Task 13: Storia git deterministica — `churn.yaml` e `build_demo.py`

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/churn.yaml`, `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/build_demo.py`
- Modify: `plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py`

**Interfaces:**
- Produces:
  - `build_demo.build(out_dir: Path, source: Path | None = None) -> str`, dove `source` è la cartella da usare al posto di `code/` (serve al test sui fine riga): crea `<out_dir>/of-legacy`, un repo git con la storia, e `<out_dir>/of-specs`, copia di `specs/` dove `"project_repo"` di `.sdlc-local.json` viene riscritto al path assoluto di `of-specs`. Restituisce lo SHA dell'HEAD di `of-legacy`;
  - CLI `python build_demo.py <out_dir>`: stampa lo SHA; exit 1 se `out_dir` esiste e non è vuota. Il Task 14 e i piani 02-04 la usano per allestire il banco di prova.

**`churn.yaml`**: `head_date: 2026-12-01T18:00:00+01:00`; `import_date: 2025-01-15T09:00:00+01:00` (fuori dalla finestra dei 90 giorni); 3-4 autori fittizi con email `@of-legacy.example`; `groups`, cioè glob relative a `code/` con il numero di commit **dentro** i 90 giorni prima di `head_date`:

| glob | commit | perché |
|---|---|---|
| `be/src/main/java/it/demo/of/fatturazione/**` | 40 | l'hot spot che smentisce «il cuore è Ordini» (`AS-ARCH-001`) e conferma `AS-ARCH-002` |
| `db/plsql/**` | 8 | |
| `fe/**` | 6 | |
| `batch/**` | 5 | |
| `be/src/main/java/it/demo/of/ordini/**` | 3 | il modulo dichiarato «cuore» |
| `be/src/main/java/it/demo/of/clienti/**` | 2 | |

Algoritmo, deterministico per costruzione:
1. Il commit 0, a `import_date`, contiene tutto `code/`. Nei file dei gruppi, il ticket d'intestazione è sostituito da `IMPORT-2019`.
2. Per ogni gruppo si generano N commit. Il commit k tocca, a rotazione, i file del gruppo in ordine alfabetico e imposta il ticket a `<PREFISSO>-<k>`, dove il prefisso è derivato dal gruppo (`FAT`, `PLS`, `FE`, `BAT`, `ORD`, `CLI`). L'**ultimo** commit che tocca un file usa invece il ticket scritto nello snapshot.
3. I commit di tutti i gruppi si ordinano per data, distribuiti a intervalli uguali fra `head_date − 89 giorni` e `head_date`; a parità di data vale l'ordine della tabella.
4. Ogni commit si scrive con `GIT_AUTHOR_DATE`, `GIT_COMMITTER_DATE`, autore e committer fissati, `-c core.autocrlf=false -c commit.gpgsign=false -c init.defaultBranch=main`, e i byte dei file normalizzati a LF.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_build_is_deterministic(tmp_path):
    assert build(tmp_path / "a") == build(tmp_path / "b")

def test_build_is_deterministic_across_line_endings(tmp_path):  # code/ copiato in tmp con CRLF → stesso SHA
def test_final_tree_equals_snapshot(tmp_path):                  # ogni file di code/ (LF) == file in of-legacy
def test_churn_counts_match_churn_yaml(tmp_path):               # git log --since=head_date-90d per glob == tabella
def test_import_commit_outside_window(tmp_path):                # data del primo commit < head_date - 90 giorni
def test_specs_copy_points_to_itself(tmp_path):                 # project_repo in of-specs/.sdlc-local.json == path di of-specs
```

`build` si importa con `importlib.util.spec_from_file_location`. Il test con CRLF copia `code/` in `tmp_path` convertendo i fine riga, e passa la copia come `source`.

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q`
Expected: FAIL, perché `build_demo.py` non esiste.

- [ ] **Step 3: Scrivi `churn.yaml` e `build_demo.py`.** Per `specs/` basta per ora una cartella con il solo `.sdlc-local.json`: il resto arriva al Task 14.

- [ ] **Step 4: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield plugins/sdlc-suite/scripts/tests/context
git commit -m "feat(dataset): storia git deterministica con churn controllato"
```

---

### Task 14: Fixture della fase 0 e validazione da capo a fondo

**Files:**
- Create, sotto `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/specs/`:
  - `constitution/PROFILE.json` e `constitution/CONST.json`;
  - `as-is/manifest.json`, `as-is/claims.jsonl`, `as-is/evidence.ndjson`;
  - in `as-is/discovery/`: `landscape.yaml`, `questionnaire-B01.md`, `interviews/2026-11-20-architetto-neri.md`, `interviews/2026-11-21-tech-lead-galli.md`, `sources/runbook-esportazione-fatture.md`, `authorizations/accesso-repo-of-legacy.md`
- Modify: `specs/.sdlc-local.json`, `expected/traps.yaml`, `plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py`

**Interfaces:**
- Consumes: `build()` (Task 13); `check_project` (Task 9); `profile.schema.json` (Task 5); `spans.fact_id_for` e `spans.span_sha256` (Task 8) per calcolare gli hash a mano.

Contenuto (spec §6, ultimo elenco):

- **`.sdlc-local.json`**: `{"project_repo": ".", "project_name": "ordini-fatturazione", "asis_repos": "of-legacy"}`. `build` riscrive `project_repo`.
- **`landscape.yaml`**, con `discovery_mode: interview`:
  - repo `of-legacy`: `url: ../of-legacy`, `access: granted`, `access_evidence` sul fatto dell'autorizzazione, `commit_pin` = HEAD costruito;
  - database `OF_ORA`: `access: pending` con `blocker`;
  - interfaccia `IF_FATT_OUT`: `outbound`, `sftp-fixed-width`, controparte `STUDIO-CONTABILE`;
  - batch `JOB_EXPORT_FATTURE`;
  - `out_of_scope` `MAGAZZINO_AS400`, con `evidence` su uno span dell'intervista all'architetto.
- **Trascrizioni**: front-matter con `role`, `name`, `date`, `contaminated: []`. Nomi fittizi: Paolo Neri, architetto; Sara Galli, tech lead.
- **Claim**, uno per riga, `rev: 1`, ognuno con la sua evidenza:

| id | chi | topic | statement in sintesi | `criticality` / `conflict_group` | esito atteso (in `traps.yaml`) |
|---|---|---|---|---|---|
| `AS-ARCH-001` | Neri, conf. 0.9 | criticality | il cuore è il modulo Ordini | 3 | `refuted` dal churn (fase 1) |
| `AS-ARCH-002` | Galli, conf. 0.7 | criticality | il cuore è la Fatturazione | 3 | `confirmed` (fase 1) |
| `AS-ARCH-003` | Neri | architecture | tutte le relazioni sono FK dichiarate | `cg#fk-dichiarate` | `refuted` (fase 2, `T-DB-01`) |
| `AS-ARCH-004` | Galli | architecture | nel DB non c'è nessuna FK, le relazioni le tiene il codice | `cg#fk-dichiarate` | `confirmed` (fase 2) |
| `AS-RISK-001` | Galli | risk | con una partita IVA vuota il batch notturno si ferma | — | `confirmed` (fase 3, `T-BE-08`) |
| `AS-HIST-001` | runbook, `document`, `doc_date: 2017-03-14`, conf. 0.3 | architecture | l'esportazione fatture gira alle 02:00 | — | `refuted` (`T-BAT-01`, 23:00) |
| `AS-ARCH-005` | Neri, domanda senza risposta | architecture | «questa domanda è stata posta e nessuno ha saputo rispondere» | — | resta `gap` fino alla fase 7 |

  `AS-ARCH-005` ha `status: gap` e l'evidenza sulla riga della domanda in `questionnaire-B01.md`, che porta l'esito `asked-no-answer`.
- **`manifest.json`**: `schema_version: 1`, `repos: [{id: of-legacy, commit_pin}]`, `discovery: {landscape, landscape_sha, discovery_mode: interview, declared_claims: 7, unverified_declared: 6}`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_built_specs_validate(tmp_path):
    build(tmp_path)
    violations = check_project(tmp_path / "of-specs")
    assert violations == [], "\n".join(f"{v.code} {v.where}: {v.message}" for v in violations)

def test_commit_pin_matches_built_head(tmp_path):
    head = build(tmp_path)
    pin = yaml.safe_load((DATASET / "specs/as-is/discovery/landscape.yaml").read_text("utf-8"))["perimeter"]["repos"][0]["commit_pin"]
    assert pin == head, (f"code/ changed: set commit_pin to {head} in specs/as-is/discovery/landscape.yaml "
                         f"and repos[0].commit_pin in specs/as-is/manifest.json, then refresh landscape_sha")

def test_demo_profile_validates():               # specs/constitution/PROFILE.json contro profile.schema.json
def test_discovery_traps_declared():             # traps.yaml contiene T-DISC-01..05 con l'esito della tabella
```

Le voci `T-DISC-*` di `traps.yaml` hanno `phase` uguale alla fase che deve produrre l'esito, `file` uguale a `specs/as-is/claims.jsonl` e `pattern` uguale all'`id` del claim:
- `T-DISC-01`: `AS-ARCH-001` refuted;
- `T-DISC-02`: `AS-ARCH-002` confirmed;
- `T-DISC-03`: il gruppo `cg#fk-dichiarate`;
- `T-DISC-04`: `AS-HIST-001`;
- `T-DISC-05`: `AS-ARCH-005` gap.

- [ ] **Step 2: Verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q`
Expected: FAIL, perché le fixture non esistono.

- [ ] **Step 3: Scrivi i documenti**: trascrizioni, questionario, runbook, autorizzazione e profilo.

- [ ] **Step 4: Calcola hash e ID, poi scrivi `evidence.ndjson`, `claims.jsonl`, `landscape.yaml` e `manifest.json`**

Usa un piccolo script temporaneo **fuori dal repo**, che importa `sdlc_asis.spans` con `sys.path.insert`. L'ordine è obbligato:
1. HEAD da `build`;
2. `landscape.yaml`;
3. `file_sha256(landscape.yaml)`;
4. `manifest.json`.

- [ ] **Step 5: Verifica che passino**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests -q`
Expected: PASS.

- [ ] **Step 6: Verifica la CLI sul banco costruito**

Run: `python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/build_demo.py "$TMP/of-demo" && python plugins/sdlc-suite/scripts/sdlc-asis.py validate "$TMP/of-demo/of-specs"`
Expected: lo SHA, poi `OK`, exit 0.

- [ ] **Step 7: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield plugins/sdlc-suite/scripts/tests/context
git commit -m "feat(dataset): fixture della fase 0 e validazione completa del banco demo"
```

---

## Chiusura del piano

- [ ] Suite completa: `python -m pytest plugins/sdlc-suite/scripts/tests -q`, tutto verde.
- [ ] `python -I plugins/sdlc-suite/scripts/inject-asis-common.py --check` → exit 0.
- [ ] `diff -rq --strip-trailing-cr` fra `plugins/sdlc-suite/{skills,scripts,templates,workflows,agents,examples}` e le cartelle omonime di `claude-flow` → unica differenza `workflows/README.md`. Ogni commit del piano ha il suo gemello su `claude-flow` (`git log --format=%s`, stessi messaggi).
- [ ] La suite pytest passa **anche in `claude-flow`**: `python -m pytest scripts/tests -q` dalla radice del clone.
- [ ] Aggiorna lo stato del piano 01 nell'indice e scrivi il piano 02, con gli schemi ora fissati davanti.
