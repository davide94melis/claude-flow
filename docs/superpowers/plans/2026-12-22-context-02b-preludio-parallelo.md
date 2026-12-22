# Preludio al lavoro in parallelo (fase CONTEXT) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** permettere a due persone di costruire in parallelo le skill dei piani 03-07 senza toccare le stesse righe: punti di aggancio a una riga sola, un contratto per fase, un generatore di skill, un ponte LLM riusabile, un ledger «dopo la fase 3» pronto, un documento dei contratti e una guida d'ingresso.

**Architecture:** i sottocomandi di `sdlc-asis.py` si registrano da moduli `sdlc_asis/cli_<nome>.py` scoperti da soli; l'elenco delle skill si ricava dalle cartelle su disco; ogni fase dichiara il suo contratto in `templates/asis/phases/<fase>.json`, che i test delle skill e poi il conductor leggono. Il ponte LLM della fase 3 si divide in una parte generica (`bridge_common.py`) e una specifica (`bridge.py`), senza cambiare un byte delle uscite. Nessun comportamento visibile cambia: la suite e i golden restano identici.

**Tech Stack:** Python 3.12, stdlib + jsonschema + pyyaml, pytest; JSON Schema draft-07 senza `$ref`/`oneOf`.

**Spec:** `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4.1). Questo piano non aggiunge funzioni della spec: prepara il terreno ai piani 03-07, i cui confini sono nell'indice `docs/superpowers/plans/2026-12-19-context-00-indice.md`.

## Global Constraints

Valgono **tutti** i Global Constraints dei piani 01 e 02 (branch `feat/context-phase`, formato dei commit con `Co-Authored-By: Claude <noreply@anthropic.com>`, dipendenze ammesse, schemi draft-07 senza `$ref`/`oneOf`, lingua, `.sdlc-local.json` piatto, hashing LF, uscite deterministiche byte per byte, lettura del codice solo via `RepoSnapshot`, script da non eseguire mai, test lanciati dalla radice del plugin) e le decisioni vincolanti R13-R62 dei due registri. In particolare:

- **Nessun `python -I`.** I test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cwd temporanea con `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` tolti dall'ambiente.
- **Zero cambi di comportamento.** `--help`, i messaggi, i codici d'uscita, i file scritti e i golden di `examples/ordini-fatturazione-brownfield/expected/golden/` restano identici; ogni task chiude con la suite completa verde (oggi 2392 passed + 1 xfailed più gli 8 nuovi di `00eda43`).
- **Demo congelato:** nessuna modifica sotto `examples/ordini-fatturazione-brownfield/code/` e `specs/`.
- **Testo generato dal pacchetto in inglese; `SKILL.md`, documenti e prompt in italiano.**
- **Nessun file oltre le 800 righe** fra quelli toccati da un task (oggi `egress.py` ne ha 923 e non si tocca qui).
- **Replica su `claude-flow`:** la fa solo l'orchestratore della corsia A, un commit gemello alla volta, nell'ordine di atterraggio, con `mirror_commit.sh`; il collega della corsia B non ha accesso a `claude-flow`. `workflows/README.md` diverge di proposito fra i due repo: le righe nuove si riportano a mano.

### Decisioni di piano

Continuano la numerazione dei piani 01-02 (DP1-DP21).

| # | Decisione | Perché |
|---|---|---|
| DP22 | I sottocomandi si registrano da moduli `sdlc_asis/cli_<nome>.py`, scoperti con `pkgutil.iter_modules` in ordine di nome. Ogni modulo espone `register(commands) -> dict[str, Handler]` (`Handler = Callable[[argparse.Namespace], int]`) e, se la sua fase ha un render dopo `apply`, `RENDERERS: dict[str, Callable[[Path], list[str]]]` (nome della fase → funzione che scrive e restituisce i path relativi scritti). `validate` e `apply` restano in `__main__.py`. Un comando o una fase registrati due volte, o un modulo che non si importa, fermano la costruzione del parser con un errore che nomina il modulo. La `metavar` dei sottocomandi si costruisce dai nomi registrati | oggi `_COMMANDS` è su una riga, la `metavar` elenca i comandi a mano e `_render_after_apply` conosce solo `backend`: ogni piano 03-07 modificherebbe le stesse righe. Con la scoperta automatica un piano nuovo aggiunge un file e non tocca `__main__.py` |
| DP23 | L'elenco delle skill del plugin è l'insieme delle cartelle `skills/<nome>/` che contengono `SKILL.md`, in ordine alfabetico; le skill as-is sono quelle col prefisso `sdlc-asis-`. Nessun conteggio letterale in test, commenti o docstring | il 14 cablato in tre test e la tupla di `inject-asis-common.py` cambierebbero a ogni skill nuova, in entrambe le corsie |
| DP24 | Ogni fase as-is dichiara un contratto in `templates/asis/phases/<fase>.json`, validato da `templates/asis/phase.schema.json`. Campi, tutti obbligatori, `additionalProperties: false`: `phase` ∈ `discovery, scan, db, backend, frontend, integrations, capabilities, spec`; `number` 0-7 (nell'ordine appena dato); `skill` (nome della cartella); `slash` (`/<skill>`); `label` (`fase <n> as-is`); `commands` (sottocomandi che la `SKILL.md` deve citare); `work_dir` (`as-is/.work/<fase>/`); `entry` e `exit` (path relativi alla radice del progetto: ciò che serve prima e ciò che la fase scrive); `gate` (booleano: la fase lascia proposte a un gate umano); `graph_layer` (uno strato di `graph.LAYER_ORDER`, oppure `null`). Lo schema lo estende solo il piano 06 (conductor), che ne diventa proprietario | un file per fase, posseduto dal piano che costruisce la fase: niente righe condivise. È la stessa informazione che i test delle skill oggi tengono in tre dizionari e che il conductor dovrà leggere |
| DP25 | `scripts/new-asis-skill.py` crea lo scheletro di una fase: `skills/sdlc-asis-<fase>/SKILL.md` conforme ai test strutturali, `templates/asis/phases/<fase>.json` e `sdlc_asis/cli_<fase>.py` con `register` che non registra niente; poi lancia `inject-asis-common.py` senza `--replace`. Rifiuta, senza scrivere nulla, se uno dei tre file esiste già | il primo commit di ogni piano («wire») porta la skill nel plugin con la suite verde, e da lì nessuno tocca più file comuni per aggiungerla |
| DP26 | `claim.scope` guadagna `interfaces` (id delle interfacce come in `landscape.yaml`, oppure lo slug derivato della fase 5) e `jobs` (`<scheduler>:<nome>`, cioè l'id `JOB:` senza prefisso), entrambi array di stringhe | servono alle fasi 5, 6 e 7, che stanno in corsie diverse; l'estensione si fa una volta sola e prima, così nessuna corsia tocca lo schema dei claim per aggiungerle |
| DP27 | Il ponte LLM si divide: `sdlc_asis/bridge_common.py` contiene ciò che non dipende dalla fase (lettura di `args.json` e del risultato, verifica delle citazioni sullo span redatto, quote minime, verdetti con `refuted` che vince, scrittura delle proposte, log dei costi), parametrizzato da un `PhaseBridge` immutabile; `bridge.py` resta la fase 3, con le sue costanti, che costruisce il proprio `PhaseBridge`. Le funzioni pubbliche di `bridge.py` (`prepare`, `ingest`, `render_rules`, `payload_file_name`, `summary_lines`) e le loro uscite non cambiano | le metà LLM delle fasi 2, 4, 5, 6 e 7 stanno in entrambe le corsie: senza un ponte comune ognuna copierebbe 670 righe |
| DP28 | Il ledger «dopo la fase 3» per i piani 04d, 04e e 05 si ottiene rigiocando il pilota: il risultato del workflow del 2026-12-22 si salva in `expected/golden/phase3-llm/workflow-result.json` e un helper di test esegue la pipeline deterministica, `backend-prepare`, `backend-ingest` su quel file e `apply --accept all`. Niente regole scritte a mano | è un ledger reale, già approvato dalla revisione umana, e si rigenera identico; un sintetico sarebbe più povero e andrebbe revisionato |

## Review Focus

1. **Un modulo `cli_*.py` che non si importa** (un errore di sintassi in uno scheletro appena creato) non deve far sparire in silenzio i suoi comandi: la costruzione del parser fallisce e nomina il modulo. Test nel Task 1.
2. **Due moduli che registrano lo stesso comando o lo stesso renderer di fase:** errore che nomina entrambi, mai «vince l'ultimo». Test nel Task 1.
3. **Una cartella sotto `skills/` senza `SKILL.md`** (residuo di un branch) non conta come skill; una skill `sdlc-asis-*` senza contratto di fase fa fallire il test nominando la skill. Test nei Task 2 e 3.
4. **Il generatore lanciato due volte sulla stessa fase** rifiuta senza toccare nessun file, nemmeno quelli che mancherebbero. Test nel Task 4.
5. **Il replay del pilota dopo un cambio del filtro egress:** se una citazione non regge più, il test della fixture deve fallire con i conteggi nuovi, non assorbirla. Il test fissa i conteggi esatti di `created`, `revised` e `rejected`. Test nel Task 7.

---

### Task 1: Registro dei sottocomandi

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/cli_scan.py` (comandi `repos`, `scan`, `select`), `plugins/sdlc-suite/scripts/sdlc_asis/cli_backend.py` (comandi `backend-extract`, `backend-prepare`, `backend-ingest`; `RENDERERS = {"backend": ...}`), `plugins/sdlc-suite/scripts/sdlc_asis/cli_registry.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py` (via `_COMMANDS`, la `metavar` scritta a mano, `_render_after_apply` legato a `bridge.PHASE`; il docstring rimanda a `--help` invece di elencare i comandi), `plugins/sdlc-suite/scripts/sdlc-asis.py` (docstring come sopra)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_cli_registry.py`

**Interfaces:**
- Produces: `cli_registry.Handler = Callable[[argparse.Namespace], int]`; `cli_registry.Renderer = Callable[[Path], list[str]]`; `cli_registry.discover(package: str = "sdlc_asis") -> list[ModuleType]` (moduli `cli_*` in ordine di nome); `cli_registry.build(commands, modules) -> tuple[dict[str, Handler], dict[str, Renderer]]`, che solleva `RegistryError(ValueError)` per un nome duplicato (nomina i due moduli) o per un modulo che non si importa (nomina il modulo e la causa). Un modulo `cli_<nome>.py` espone `register(commands: argparse._SubParsersAction) -> dict[str, Handler]` e, se serve, `RENDERERS: dict[str, Renderer]`.
- Consumes: le funzioni handler esistenti in `__main__.py` (si spostano, non si riscrivono).

- [ ] **Step 1: Test che falliscono**
  - `test_help_lists_the_same_commands`: l'insieme delle scelte di `sdlc-asis.py --help` è esattamente `{validate, apply, repos, scan, select, backend-extract, backend-prepare, backend-ingest}`.
  - `test_duplicate_command_names_both_modules`: due moduli finti che registrano `scan` → `RegistryError` il cui messaggio contiene i due nomi di modulo.
  - `test_duplicate_renderer_names_both_modules`: due moduli finti con `RENDERERS = {"backend": ...}` → `RegistryError` con i due nomi.
  - `test_broken_module_is_named`: un modulo finto `cli_rotto` che solleva `SyntaxError` all'import → `RegistryError` che contiene `cli_rotto`.
  - `test_apply_renders_through_the_registry`: dopo un `apply` di proposte di fase `backend` viene chiamato il renderer registrato per `backend`; una fase senza renderer non stampa niente e esce 0.
  - (I moduli finti si costruiscono in un package temporaneo passato a `discover`.)
- [ ] **Step 2: Lanciali e verifica che falliscono** — `python -m pytest scripts/tests/sdlc_asis/test_asis_cli_registry.py -q` dalla radice del plugin: FAIL (manca `cli_registry`).
- [ ] **Step 3: Implementa `cli_registry.py`, sposta gli handler in `cli_scan.py` e `cli_backend.py`, riduci `__main__.py`** — la `metavar` è `"{" + ",".join(nomi) + "}"` con `validate`, `apply` in testa e poi i registrati in ordine di modulo e di registrazione.
- [ ] **Step 4: Verifica** — il file nuovo e poi la suite completa verdi; `git diff --stat` non tocca nessun golden.
- [ ] **Step 5: Commit** — `refactor(sdlc-asis): sottocomandi registrati da moduli cli_*, niente righe comuni in __main__`

### Task 2: Elenco delle skill ricavato dal disco

**Files:**
- Modify: `plugins/sdlc-suite/scripts/inject-asis-common.py` (la tupla `SKILLS` diventa `skills_on_disk(SKILLS_DIR)`; docstring senza «14»), `plugins/sdlc-suite/scripts/tests/context/ctx_helpers.py` (`SKILLS` e `ASIS_SKILLS` ricavati dal disco), `plugins/sdlc-suite/scripts/tests/context/test_ctx_asis_skills.py` (righe ~5, ~89-92, ~198-203: niente 14), `plugins/sdlc-suite/scripts/tests/context/test_ctx_inject_asis.py` (docstring e fixture)
- Test: gli stessi file

**Interfaces:**
- Produces: `skills_on_disk(skills_dir: Path) -> tuple[str, ...]` in `inject-asis-common.py` (cartelle con `SKILL.md`, ordine alfabetico), riusata da `ctx_helpers.py`; `ASIS_SKILLS = tuple(s for s in SKILLS if s.startswith("sdlc-asis-"))`.

- [ ] **Step 1: Test che falliscono**
  - `test_skills_are_the_folders_with_a_skill_md`: una cartella temporanea con `a/SKILL.md`, `b/SKILL.md` e `c/` senza file → `("a", "b")`.
  - `test_inject_check_reports_every_skill_unchanged`: sostituisce `test_inject_check_reports_14_unchanged`; il numero di righe `-> INVARIATO` è `len(SKILLS)`.
  - `test_no_literal_skill_count`: nessun file sotto `scripts/tests/context/` e `scripts/inject-asis-common.py` contiene `== 14` o la parola `14 skill`.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** `skills_on_disk` e i ricavi; `test_asis_skills_are_part_of_the_14` diventa `test_asis_skills_are_plugin_skills` (`set(ASIS_SKILLS) <= set(SKILLS)` e le due skill di oggi presenti).
- [ ] **Step 4: Verifica** — `inject-asis-common.py --check` stampa ancora `INVARIATO` per ogni skill; suite completa verde.
- [ ] **Step 5: Commit** — `refactor(skills): elenco delle skill dalle cartelle, niente conteggi scritti a mano`

### Task 3: Contratto di fase

**Files:**
- Create: `plugins/sdlc-suite/templates/asis/phase.schema.json`, `plugins/sdlc-suite/templates/asis/phases/scan.json`, `plugins/sdlc-suite/templates/asis/phases/backend.json`, `plugins/sdlc-suite/scripts/sdlc_asis/phases.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/schemas.py` (`SCHEMA_NAMES` + `phase`), `plugins/sdlc-suite/scripts/tests/context/test_ctx_asis_skills.py` (i dizionari `SLASH`, `PHASE`, `COMMANDS` si leggono dai contratti)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_phases.py`

**Interfaces:**
- Produces: `phases.PHASE_ORDER = ("discovery", "scan", "db", "backend", "frontend", "integrations", "capabilities", "spec")`; `phases.load_contracts(templates_dir: Path) -> dict[str, dict]` (chiave = `phase`; valida ogni file con lo schema; solleva `ValueError` col nome del file per un file non valido, per un `phase` diverso dal nome del file, per un `number` diverso dall'indice in `PHASE_ORDER`); `phases.contract_for_skill(contracts, skill) -> dict | None`.
- Valori dei due contratti di oggi (da `SKILL.md` e `__main__.py`, controllali sul codice): `scan` → `number 1`, `skill sdlc-asis-scan`, `label "fase 1 as-is"`, `commands` = i sottocomandi oggi in `COMMANDS["sdlc-asis-scan"]`, `work_dir "as-is/.work/scan/"`, `gate true`, `graph_layer "scan"`; `backend` → `number 3`, `skill sdlc-asis-backend`, `label "fase 3 as-is"`, `commands` = quelli di `COMMANDS["sdlc-asis-backend"]`, `work_dir "as-is/.work/backend/"`, `gate true`, `graph_layer "backend"`. `entry` ed `exit` dalle sezioni «Prerequisiti» e «Uscite» delle due `SKILL.md`.

- [ ] **Step 1: Test che falliscono**
  - `test_contracts_validate`: i due file passano lo schema; `load_contracts` restituisce `{"scan", "backend"}`.
  - `test_every_asis_skill_has_one_contract`: per ogni skill in `ASIS_SKILLS` esiste esattamente un contratto con `skill` uguale; il messaggio d'errore nomina la skill che manca.
  - `test_contract_name_and_number_must_match`: un file `db.json` con `"phase": "scan"` o con `"number": 5` → `ValueError` che nomina il file.
  - `test_skill_tests_read_the_contracts`: `SLASH[name] == contract["slash"]`, `PHASE[name] == contract["label"]`, `COMMANDS[name] == contract["commands"]` per le due skill.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** schema, due contratti, `phases.py`; in `test_ctx_asis_skills.py` i tre dizionari diventano viste sui contratti.
- [ ] **Step 4: Verifica** — suite completa verde.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): contratto di fase per skill, letto dai test e dal futuro conductor`

### Task 4: Generatore dello scheletro di una fase

**Files:**
- Create: `plugins/sdlc-suite/scripts/new-asis-skill.py`, `plugins/sdlc-suite/templates/asis/skill-stub.md`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_new_asis_skill.py`

**Interfaces:**
- Consumes: `phases.PHASE_ORDER`, `phases.load_contracts` (Task 3); il formato dei moduli `cli_*` (Task 1); `inject-asis-common.py` senza `--replace`.
- Produces: CLI `new-asis-skill.py <fase> [--plugin-root DIR]`, con `<fase>` in `PHASE_ORDER`; scrive `skills/sdlc-asis-<fase>/SKILL.md` (da `skill-stub.md`: sezioni nell'ordine che `test_ctx_asis_skills.py` richiede, le quattro frasi di regola, un solo blocco `git -C "$CTX_ROOT" add`, cita solo `validate`), `templates/asis/phases/<fase>.json` (`commands: ["validate"]`, `entry: []`, `exit: []`, `gate: false`, `graph_layer` dalla mappa fase→strato, `null` per `discovery` e `spec`) e `sdlc_asis/cli_<fase>.py` (`register` restituisce `{}`); exit 0. Esce 1 senza scrivere niente se uno dei tre file esiste; exit 2 per una fase sconosciuta.

- [ ] **Step 1: Test che falliscono** (su una copia temporanea del plugin, mai sul plugin vero)
  - `test_stub_passes_the_structural_skill_tests`: dopo `new-asis-skill.py db`, i controlli di `test_ctx_asis_skills.py` (sezioni, frasi di regola, comandi citati ⊆ `--help`, blocco commit, sotto le 400 righe, blocco as-is iniettato) passano anche per `sdlc-asis-db`. Riusa le funzioni di controllo del test esistente, non le duplica: se servono, estraile in `ctx_helpers.py`.
  - `test_refuses_when_any_file_exists`: con il solo `cli_db.py` già presente → exit 1, nessun file nuovo, `SKILL.md` assente.
  - `test_unknown_phase_is_a_usage_error`: `new-asis-skill.py frontendx` → exit 2.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa.**
- [ ] **Step 4: Verifica** — suite completa verde; nel plugin vero nessuna skill nuova.
- [ ] **Step 5: Commit** — `feat(skills): generatore dello scheletro di una fase as-is`

### Task 5: `scope.interfaces` e `scope.jobs` nei claim

**Files:**
- Modify: `plugins/sdlc-suite/templates/asis/claim.schema.json` (`scope.properties`), `plugins/sdlc-suite/scripts/sdlc_asis/writer.py` solo se l'ordine delle chiavi di `scope` è fissato lì
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_claim_evidence_schema.py`

- [ ] **Step 1: Test che falliscono**
  - `test_scope_accepts_interfaces_and_jobs`: un claim con `scope: {"interfaces": ["IF_FATT_OUT"], "jobs": ["cron:run-export.sh"]}` è valido.
  - `test_scope_interfaces_must_be_strings`: `{"interfaces": [1]}` non è valido.
  - `test_scope_still_rejects_unknown_keys`: `{"queues": ["x"]}` non è valido.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** (stessa forma delle chiavi esistenti: array di stringhe).
- [ ] **Step 4: Verifica** — suite completa verde; i golden non cambiano.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): scope dei claim con interfaces e jobs`

### Task 6: Ponte LLM generico

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/bridge_common.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/bridge.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge_common.py`; restano verdi senza modifiche `test_asis_bridge.py`, `test_ctx_pilot_golden.py`, `test_ctx_workflows.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class PhaseBridge` con almeno `phase`, `work_dir`, `prompt_name`, `prompt_version`, `extractor`, `extractor_version`, `method`, `rules_path` e i punti di variazione della fase come callable (scelta delle sorgenti di una slice, area di un claim, render); in `bridge_common`: `read_args(root, bridge)`, `check_citation(...)`, `ingest_document(root, bridge, document, ...) -> IngestResult` e `log_cost(root, bridge, args, document, clock)`. I nomi esatti dei callable li fissa l'implementatore leggendo `bridge.py`; vincolo: nessuna costante della fase 3 (`PROMPT_NAME`, `RULES_PATH`, `WORK_DIR`, `FALLBACK_AREA`, `DECLARED_TOPICS`) dentro `bridge_common.py`.
- Consumes: `bridge.py` di oggi (righe 56-79 costanti, 375-627 verifica e ingest).

- [ ] **Step 1: Test che falliscono**
  - `test_common_bridge_has_no_backend_constants`: il sorgente di `bridge_common.py` non contiene `backend`, `as-is/be/`, `backend-rules`.
  - `test_a_second_phase_bridge_ingests_its_own_rules`: un `PhaseBridge` finto (`phase="db"`, `work_dir="as-is/.work/db"`, `rules_path="as-is/db/rules.jsonl"`) ingerisce un risultato con una citazione valida e una troppo corta: una proposta, un rifiuto, il motivo `quote too short`, e proposte scritte sotto `as-is/.work/db/`.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Estrai** le parti generiche in `bridge_common.py`; `bridge.py` costruisce `BACKEND = PhaseBridge(...)` e delega. Le funzioni pubbliche di `bridge.py` mantengono firma e uscite.
- [ ] **Step 4: Verifica** — `test_asis_bridge.py`, `test_ctx_pilot_golden.py`, `test_ctx_workflows.py` e poi la suite completa verdi senza toccarne una riga; `bridge.py` e `bridge_common.py` sotto le 800 righe.
- [ ] **Step 5: Commit** — `refactor(sdlc-asis): ponte LLM diviso in parte comune e fase 3`

### Task 7: Ledger «dopo la fase 3» dal replay del pilota

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase3-llm/workflow-result.json` (copia di `.superpowers/context-parallel/pilot-workflow-result.json` nel repo MP: 100 regole, 2 verdetti, `prompt_version` 1.1), `plugins/sdlc-suite/scripts/tests/sdlc_asis/post_phase3.py`
- Modify: `plugins/sdlc-suite/scripts/tests/context/conftest.py` (fixture di sessione `post_phase3_project`), `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/REVIEW.md` (una riga `phase3-llm/workflow-result.json` in coda, `reviewed`, perché è il risultato già approvato il 2026-12-22), `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/README.md` (una riga nella sezione Golden)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_post_phase3.py`

**Interfaces:**
- Consumes: `regen_golden.run_pipeline(out_dir)`, la CLI `backend-prepare` / `backend-ingest` / `apply` (Task 6 non deve averne cambiato il comportamento).
- Produces: `post_phase3.build(out_dir: Path) -> Path` (restituisce la radice `of-specs` con il ledger dopo `apply --accept all --by pilot --date 2026-12-22`); fixture `post_phase3_project` (sessione, `tmp_path_factory`). È l'ingresso dei piani 04d, 04e e 05.

- [ ] **Step 1: Test che falliscono**
  - `test_replay_counts_are_pinned`: il replay stampa i conteggi `created`, `revised`, `rejected` che si ottengono oggi (lanciarlo una volta e scrivere nel test i valori osservati; quelli del pilota erano 100 / 2 / 2: se differiscono, annotare nel report del task la causa, per esempio un cambio del filtro egress dopo il pilota).
  - `test_replayed_ledger_validates`: `validate` sul progetto rigiocato stampa `OK`.
  - `test_replayed_rules_render`: `as-is/be/rules.jsonl` ha tante righe quante le regole create.
  - `test_replay_is_deterministic`: due replay in cartelle diverse danno `claims.jsonl` ed `evidence.ndjson` identici byte per byte, una volta tolti i campi con data o ora, se ce ne sono.
- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** `post_phase3.build` sopra `regen_golden.run_pipeline` (stesso caricamento con `dont_write_bytecode` già usato dagli altri helper).
- [ ] **Step 4: Verifica** — suite completa verde; il golden deterministico di fase 1 e 3 non cambia.
- [ ] **Step 5: Commit** — `test(dataset): ledger dopo la fase 3 rigiocato dal pilota, ingresso dei piani 04-05`

### Task 8: Documento dei contratti fra le corsie

**Files:**
- Create: `docs/superpowers/specs/2026-12-22-context-contratti.md`

Vincolante per i piani 03-07. Solo ciò che passa da una corsia all'altra; ogni piano può decidere il resto da solo. In italiano, una sezione per punto, ciascuna con la regola e un esempio sul demo:

- [ ] **Step 1: Scrivi il documento** con queste decisioni (copiale; dove la spec dà già un valore, citala):
  1. **Id dei nodi nuovi:** `COL:<TABELLA>.<COLONNA>`; `SC:@<repo>/<path>` per una pagina e `SC:<repo>:<route>` per una route di SPA; `M:@<repo>/<path>#<funzione>/<arità>` per una funzione client; `IF:<id>` con l'id di `landscape.yaml` o, se manca, lo slug `<tipo>-<controparte>-<nome>`; nodo capability con id `CAP-L<n>-NN`, `kind capability`; nodo regola `RULE:<claim_id>`. `TBL:<NOME>` resta com'è (golden intatto): lo schema del DB è un attributo in `db/schema.json`, e due tabelle omonime in schemi diversi si segnalano in `extraction-report.json` invece di fondersi.
  2. **Archi:** direzione di ogni `rel` (sorgente = chi agisce: chi chiama, chi legge, chi espone, chi consuma, la pagina che naviga, il job che schedula, il contenitore che contiene); `confidence` sempre nell'insieme chiuso `1.0 · 0.9 · 0.6 · 0.5 · 0.2`. L'appartenenza a una capability è un arco `CONTAINS` da `CAP-…` al membro, solo nello strato `capabilities`. Una foreign key accettata non è un arco: vive in `as-is/db/relations.accepted.yaml`, e la fase 6 può leggerla come segnale.
  3. **L'impact (piano 05) attraversa tutti gli strati tranne `capabilities`**, compresi gli archi a 0.2: altrimenti un nodo capability collega fra loro tutti i suoi membri e ogni raggio esplode.
  4. **Frontiera:** ogni fase che lascia nodi non risolti scrive `graph/layers/<strato>.frontier.csv` con colonne `node, reason, evidence`; `reason` ∈ `unresolved-call, reflection-unresolved, dynamic-sql, partial-parse, language-inventory-only:<lingua>, layer-missing:<strato>, asset-not-granted, out-of-scope, dangling-target, unscanned-repo`. La legge il piano 05.
  5. **Sottocomandi e cartelle:** `discovery-*`, `db-extract`, `frontend-extract`, `integrations-extract`, `capabilities-build`, `spec-questions`, `spec-render`, `spec-import`, `impact`, `status`; le metà LLM aggiungono `<fase>-prepare` e `<fase>-ingest` sopra `bridge_common`. Cartella di lavoro `as-is/.work/<fase>/`; le uscite di ciascuna fase sono quelle della tabella delle fasi della spec (§4.2), sotto la cartella che la spec indica.
  6. **Proprietà dei file.** Corsia A: gli schemi `claim`, `evidence`, `landscape`, `manifest`; `graph.py`, `rules.py`, `writer.py`, `backend*.py`, `egress.py`, `inventory.py`, `importgraph.py`, `bridge.py`, `bridge_common.py`, `regen_golden.py` e i golden di fase 1 e 3. Corsia B: i moduli nuovi dei piani 04b, 04d, 04e, 06 e `phase.schema.json` (dal piano 06). Una modifica a un file dell'altra corsia è un commit a sé, con prefisso `core:` e il consenso dell'altra corsia.
  7. **Proprietà dei verdetti:** la fase 3 giudica i claim senza `scope.interfaces` né `scope.jobs`; la fase 5 quelli che li hanno.
  8. **Atterraggio:** branch brevi `ctx/a-<piano>-<n>` e `ctx/b-<piano>-<n>`, rebase su `feat/context-phase` e fast-forward, almeno due volte al giorno; il primo commit di ogni piano è lo scheletro del Task 4; dopo ogni atterraggio la corsia A replica i commit nuovi su `claude-flow`, uno alla volta e nell'ordine (`git rev-list --reverse <prima>..<dopo>`).
  9. **Demo e golden:** il demo è congelato; ogni piano scrive solo `expected/golden/<fase>/` e le proprie righe di `REVIEW.md`; la revisione umana dei golden è di Davide.
- [ ] **Step 2: Rileggi** il documento contro la spec (§4.1 grafo e id, §4.2 tabella delle fasi, invarianti 3 e 7): nessuna contraddizione; dove la spec tace, il documento lo dice.
- [ ] **Step 3: Commit** — `docs(context): contratti fra le corsie dei piani 03-07`

### Task 9: Guida d'ingresso e corsie nell'indice

**Files:**
- Create: `docs/superpowers/context-guida-ingresso.md`
- Modify: `docs/superpowers/plans/2026-12-19-context-00-indice.md` (riga del piano 02b e colonna «Corsia»: A per 03, 04a, 04c, 05, 07; B per 04b, 04d, 04e, 06)

- [ ] **Step 1: Scrivi la guida** (italiano, per chi non ha visto i piani 01-02), con:
  - **setup:** clone del marketplace, branch `feat/context-phase`, Python 3.12 con `pytest`, `jsonschema`, `pyyaml`, Node per l'harness dei workflow; i test si lanciano da `plugins/sdlc-suite` con `python -m pytest scripts/tests -q`;
  - **mappa del pacchetto `sdlc_asis`:** un paragrafo per modulo, e i tre principi (ledger con un solo scrittore, `apply`; filtro egress su tutto ciò che va al modello; grafo a strati con render);
  - **processo:** un piano per volta con superpowers (`writing-plans`, poi `subagent-driven-development` con sottoagenti Sonnet), registro in `.superpowers/sdd/<piano>/progress.md`;
  - **regole delle corsie:** rimando al documento del Task 8, scheletro con `new-asis-skill.py` come primo commit, proprietà dei file, atterraggio;
  - **cosa non fare mai:** `python -I`; scrivere nei checkout o nel demo; `dualize-paths.py`, `inject-orchestration.py --replace`, `sync-installed.sh --apply`; toccare `solaria-agents/` e gli schemi del contratto AFU;
  - **`claude-flow`:** il collega non ci lavora; dopo ogni atterraggio la corsia A replica i suoi commit.
- [ ] **Step 2: Aggiorna l'indice** come sopra.
- [ ] **Step 3: Commit** — `docs(context): guida d'ingresso al lavoro in due corsie`

---

## Note per l'esecuzione (orchestratore)

- Esecuzione `subagent-driven-development`, sottoagenti Sonnet per implementazione e revisione, revisione finale compresa; registro in `.superpowers/sdd/2026-12-22-context-02b-preludio-parallelo/progress.md`.
- I Task 1-4 sono in sequenza (ognuno usa il precedente). I Task 5, 6 e 8 sono indipendenti fra loro e dai Task 1-4. Il 7 viene dopo il 6, il 9 dopo l'8. Un solo implementatore alla volta.
- Dopo ogni task approvato: replica su `claude-flow` con `mirror_commit.sh`. Il push dei due branch è autorizzato dall'utente a fine piano.
- Il collega della corsia B può cominciare a leggere la guida e la spec appena atterra il Task 9, e a scrivere il piano 04d appena atterrano i Task 4 e 7.
