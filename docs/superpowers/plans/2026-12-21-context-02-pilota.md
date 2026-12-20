# CONTEXT 02 — Pilota: `sdlc-asis-scan` + `sdlc-asis-backend` — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Le prime due skill della fase CONTEXT, provate sul codebase demo. La fase 1 (`sdlc-asis-scan`, zero LLM) produce inventario, grafo grezzo, `slice-plan.md` con ranking A/B e Divergenza. La fase 3 (`sdlc-asis-backend`) produce simboli, grafo, transazioni, job e dead code in modo deterministico, poi le regole di business con un workflow che riceve solo payload filtrati da `egress_guard`.

**Architecture:** Tutto il lavoro deterministico vive nel pacchetto `sdlc_asis` ed è raggiunto da sottocomandi di `sdlc-asis.py`; le `SKILL.md` orchestrano quei comandi e i gate umani. Il codice del cliente si legge solo dagli oggetti git al commit pin (`RepoSnapshot`). Il ledger si scrive in un solo modo, `apply` su un file di proposte, dopo il gate. Il modello vede solo payload costruiti da `egress_guard`, e ogni sua citazione viene ricontrollata sul sorgente prima di diventare un fatto.

**Tech Stack:** Python 3.11 (CI) / 3.12 embeddable isolato (locale), `jsonschema`, `pyyaml`, `pytest`, `git` (plumbing: `ls-tree`, `cat-file --batch`, `log`), Node ≥ 18 per l'harness dei workflow (locale v22, `ubuntu-latest` in CI), Workflow tool di Claude Code.

**Spec:** `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4). Indice: `docs/superpowers/plans/2026-12-19-context-00-indice.md`. Piano precedente, da cui vengono nomi e firme: `docs/superpowers/plans/2026-12-19-context-01-base.md`; registro dell'esecuzione: `.superpowers/sdd/2026-12-19-context-01-base/progress.md` (git-ignored), con le decisioni R1-R21.

## Global Constraints

Valgono **tutti** i Global Constraints del piano 01 (branch, formato dei commit, dipendenze ammesse, stile degli schemi, lingua, `.sdlc-local.json` piatto, hashing LF, file fuori perimetro, replica su `claude-flow` con la tabella di mappatura, path dei test dalla radice del plugin) e le decisioni vincolanti **R13-R21**. In particolare R19: nessun `python -I`; i test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cwd temporanea con `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` tolti dall'ambiente. In più:

- **Lettura del codice solo via `RepoSnapshot`** (Task 2): oggetti git al commit pin, mai il working tree. Nessun comando che scrive nei checkout (`checkout`, `reset`, `clean`, `commit`) né nei repo di codice del cliente (invariante 4).
- **Uscite deterministiche byte per byte:** righe ordinate, fine riga LF, newline finale, nessun timestamp. Fanno eccezione, per natura, solo `as-is/egress-log.jsonl`, `as-is/cost-log.jsonl`, `as-is/decisions.md` e `as-is/slice-selection.json`.
- **Chiavi nuove di `.sdlc-local.json`**, tutte piatte e stringa: `asis_checkouts_dir` (default `as-is/.checkouts`, relativo alla radice del progetto), `asis_criticality_weight` (default `"0.5"`), `asis_usd_per_mtok_in` (default `"3"`), `asis_usd_per_mtok_out` (default `"15"`). `interaction_language` esiste già nella suite.
- **Testo generato dal pacchetto** (slice plan, messaggi, testi di smentita, `decisions.md`) **in inglese**; prompt dei workflow e `SKILL.md` **in italiano** (spec §9).
- **I workflow `.js` non fanno I/O e ritornano proposte con `partial: true`** (spec §9). Gli schemi dei sottoagenti stanno nello script.
- **Script da non eseguire mai:** `dualize-paths.py` (ritirato, scrive nel clone di `claude-flow`), `inject-orchestration.py --replace` (fa regredire 9 skill), `sync-installed.sh --apply` (scrive in `~/.claude`). `inject-asis-common.py` **senza** `--replace` è ammesso (Task 15).
- **Specchio su `claude-flow`:** `workflows/README.md` diverge di proposito fra i due repo. La riga che il Task 13 aggiunge va riportata a mano nella copia di `claude-flow`, senza sovrascrivere il file.

### Decisioni di piano (la spec le lascia aperte; il revisore le vede qui)

Continuano la numerazione del piano 01 (DP1-DP7).

| # | Decisione | Perché |
|---|---|---|
| DP8 | Un fatto ancorato al codice ha `source_file = "@<repo_id>/<path nel repo>"` (POSIX). I path che non iniziano con `@` restano relativi alla radice del progetto | il codice sta in un repo diverso dal `project_repo` (D3) e il validatore del piano 01 rifiuta i path che escono dal progetto; `@` non collide con lettere di unità né con i path di `as-is/` |
| DP9 | Il checkout di un repo sta in `<asis_checkouts_dir>/<repo_id>`, e lo si legge al `commit_pin` di `landscape.yaml` con `git ls-tree` e `git cat-file --batch`, mai dal working tree. Il clone lo fa la skill (comando `repos`), non il pacchetto | un working tree sporco o convertito in CRLF non deve poter cambiare un hash; `ls-tree` dà il `blob_sha` di DP3 senza calcoli; il pacchetto resta senza rete e testabile |
| DP10 | `inventory.jsonl` è la **fotografia** del perimetro ai commit pin, riscritta da ogni scan (una riga per file, ordinata per repo e path). Le misure che un fatto può citare stanno in file immutabili per pin: `as-is/scan/<repo_id>/<commit_pin>-<extractor_version>.tsv` | un inventario in append obbligherebbe ogni lettore a proiettare per scan; un fatto che cita una riga dell'inventario diventerebbe falso al primo rescan. La storia per commit la tiene già git, e il file per pin dà a ogni fatto di churn un'ancora che non cambia più |
| DP11 | La **slice** è il modulo: per un file `.java` con dichiarazione `package`, il package; per ogni altro file, i primi due segmenti di directory del path (`fe/webapp`, `db/plsql`), oppure l'unica directory (`batch`), oppure `.`. Id della slice: `<repo_id>:<modulo>`. Una slice senza file di ruolo `code` non è acquistabile | i package sono i seam dichiarati del linguaggio. Per i file non Java la directory è un'approssimazione, dichiarata: su quei file il grafo grezzo ha pochi archi su cui tagliare. La community detection è della fase 6 |
| DP12 | Percentile di rango = rango medio / n, con `rango medio = L + (E + 1) / 2` (L valori minori, E valori uguali compreso il proprio), in `fractions.Fraction`. Score A = prodotto dei percentili di churn, complessità e accoppiamento; score B = A × (1 + w × criticità); ordine decrescente, a parità di score per id crescente; Δ rank = rango A − rango B. Churn di una slice = commit distinti che toccano almeno un suo file nella finestra; accoppiamento = numero di slice distinte collegate da almeno un arco `IMPORTS`, in entrata o in uscita | la spec fissa la forma («rank-percentile», moltiplicatore `1 + criticità/2`), non la gestione dei pari merito né l'aritmetica; `Fraction` rende il ranking identico su ogni macchina |
| DP13 | La criticità di una slice è il massimo fra i claim *last-rev* `kind: declared, topic: criticality` il cui `scope` la interseca, **qualunque sia il loro status**. Intersezione: `scope.repos` contiene il repo della slice, oppure una voce di `scope.modules` coincide, senza badare a maiuscole, con il modulo o con il suo ultimo segmento (separatori `.` e `/`). Un claim è escluso se la sua sessione è contaminata su `*` o su uno dei suoi moduli. La sessione si risolve come `as-is/discovery/interviews/<session>.md`, poi come `as-is/discovery/<session>`; se non si trova, il claim è escluso e lo slice plan lo dice | B rappresenta il modello mentale dichiarato: togliere un claim smentito cancellerebbe proprio la divergenza che si vuole mostrare. Nel demo `declared_by.session` è uno slug, non un path (minor del piano 01) |
| DP14 | La fase 1 propone verdetti solo sui claim `topic: criticality` con `criticality: 3` e `status: declared`, non contaminati. Se una delle slice intersecate è un **hot spot** (churn massimo sull'intero perimetro, pari merito compresi), propone `confirmed`. Altrimenti propone `refuted`, con `refuted_by` sui due fatti delle righe di metrica (la slice intersecata con più churn e il primo hot spot) e `refutation` = `churn 90d of <slice> = <n> commits; measured hot spot is <hot> (<m> commits)`. I verdetti entrano nel ledger solo con `apply` | la spec vuole la divergenza come query su claim `refuted` (§4.2b) e le fixture T-DISC-01/02 la attendono dalla fase 1. Il gate umano protegge dal caso «cosa non toccheresti mai», dove il churn basso è atteso |
| DP15 | Il grafo vive a strati: ogni fase scrive solo `as-is/graph/layers/<strato>.{nodes,edges}.csv`, e `graph/nodes.csv` / `graph/edges.csv` sono il **render** della loro unione. `rel` guadagna **`IMPORTS`** (fase 1, estrattore `import-graph`). Id dei nodi: `F:@<repo>/<path>` file · `T:<fqn>` tipo · `M:<fqn>#<nome>/<arità>` metodo · `M:<PACKAGE>.<ROUTINE>` routine di DB (maiuscolo, senza arità) · `TBL:<NOME>` · `EP:<METODO> <path>` · `JOB:<scheduler>:<nome>`. La colonna `evidence` di un arco è un puntatore `<source_file>#L<n>`, **non** un fatto. `confidence` ha un insieme chiuso: `1.0 · 0.9 · 0.6 · 0.5 · 0.2`; **≥ 0.6 è evidenza forte**, `0.5` è riservato a riflessione e menzioni testuali | single-writer per strato; l'enum della spec non ha un arco di import, e la fase 1 deve crearlo (invariante 7). Un fatto per arco gonfierebbe `evidence.ndjson` di centinaia di migliaia di righe su un prodotto da milioni di righe: i fatti restano proporzionali ai claim |
| DP16 | `egress_guard` riconosce un insieme chiuso: `EMAIL`, `IBAN` (forma, senza checksum), `CF`, `CARD` (13-19 cifre che passano Luhn), `PHONE`, `SECRET` (chiavi AWS, blocchi di chiave privata, JWT, valori di `password|passwd|pwd|secret|token|api_key` assegnati). La redazione **conserva il numero di righe**. I file di ruolo `data` sono rifiutati in blocco; nei `.sql` ogni tupla di `INSERT … VALUES` diventa `‹VALUES›`. Il segnaposto è `‹TIPO#n›`, con `n` per valore distinto dentro il payload | la spec elenca le categorie (invariante 3, punto b). La forma senza checksum sbaglia per eccesso, il che è sicuro; conservare le righe è ciò che permette di riportare le citazioni del modello sul sorgente |
| DP17 | Le uscite della fase 3 stanno sotto `as-is/be/`: `symbols.jsonl` (tipi e metodi), `tx-boundaries.json`, `jobs.json`, `dead-code-candidates.csv`, `extraction-report.json` (la matrice di copertura per linguaggio di §9), `rules.jsonl` (render). Il motore è `regex` (versione `1.0`), su codice con commenti e stringhe mascherati. Le call si risolvono per livelli: statica/`new` `1.0`; `this`, chiamata non qualificata, ricevitore con tipo dichiarato `0.9`; nome+arità unico nel codebase `0.6`; ambiguo fra 2 e 5 candidati `0.2` ciascuno; oltre i 5 nessun arco (si conta come irrisolto). `Class.forName(props.getProperty("<k>"))`, con `<k>=<fqn>` in un `.properties`, dà un arco `0.5` al costruttore senza argomenti | ctags e tree-sitter non sono dipendenze ammesse. I livelli evitano l'errore di graphify (call risolte per nome nudo, §2.3) senza perdere recall: sullo scheletro conta la recall (invariante 7) |
| DP18 | Dead code: è **candidato** un tipo Java che nessun entry point raggiunge con archi forti (≥ 0.6). Gli entry point sono i `main`, i file JSP e i metodi esposti. `statically_reachable_from` elenca gli entry point che lo raggiungono anche con gli archi deboli, altrimenti `none`. `reflection_risk` vale `high` se il percorso usa un arco `0.5` o se il FQCN compare in un file non Java, `medium` se nel repo c'è un `Class.forName` non risolto, `low` negli altri casi. `runtime_hits_90d = n/a` (D8: niente strato runtime) | così la colonna che la spec chiede (§4.2) porta un'informazione, e T-BE-02 (raggiungibile solo per riflessione) esce come candidato con l'evidenza che lo salva |
| DP19 | Il ledger si scrive **solo** con `sdlc-asis.py apply` su un file di proposte (`as-is/.work/<fase>/proposals.json`), che porta lo sha256 di `claims.jsonl` al momento della generazione. Se il ledger è cambiato nel frattempo, `apply` rifiuta. Se l'applicazione produce violazioni nuove, `apply` ripristina i file. Ogni decisione (accettata o respinta) lascia una riga in `as-is/decisions.md` | invariante della suite: single-writer. I numeri di `rev` e gli id assegnati in fase di proposta restano validi solo sullo stesso ledger |
| DP20 | Ponte LLM della fase 3. Il modello legge solo payload; nel payload di una slice entrano i suoi file Java e i file di schedulazione dei job che lanciano un suo tipo. Ogni citazione deve: (1) nominare un sorgente del payload; (2) avere un locator nel file al pin; (3) portare una `quote` che, con spazi compressi e segnaposti normalizzati a `‹TIPO›`, compare nello span **redatto**. Una regola senza citazioni valide è scartata. Ai verdetti vanno solo i claim `declared` last-rev con `status: declared` e `topic ∈ {architecture, risk, history}`, con `scope` per repo o moduli; a parità di claim, `refuted` vince e `refuted_by` unisce i fatti di entrambi (spec §4.1) | la precision è il nemico (§2.3): la verifica deterministica della citazione è il filtro più economico che ci sia. Criticità (fase 1), tabelle (fase 2) e `gap` (fase 7) non sono della fase 3 |
| DP21 | Golden: le uscite **deterministiche** di fase 1 e fase 3 si confrontano byte per byte con `expected/golden/`. Le regole prodotte dal modello sono un **insieme candidato**, confrontato con le trappole da `golden.compare_rules`: una regola che non corrisponde a nessuna trappola è `unlisted — needs human verdict`, non un falso positivo. Lo stato di revisione umana sta in `expected/golden/REVIEW.md` | la precision senza etichetta umana non si calcola: contarla come errore la falserebbe. Chiude il punto «comparator decision on unlisted facts» della revisione finale del piano 01 |

## Review Focus

1. **Sorgenti non UTF-8 o binari** (Java legacy in ISO-8859-1 con commenti accentati: frequente). Nessuna traceback. Il file resta nell'inventario con `content: non-utf8`. Il motore Java lo salta **dichiarandolo** in `extraction-report.json`, e il file non entra mai in un payload: una copertura che si perde in silenzio è peggio di una copertura bassa. Test: `test_non_utf8_file_is_inventoried_not_dropped` (Task 5), `test_extract_reports_non_utf8_files` (Task 11).
2. **Checkout assente, commit non scaricato, `git` mancante.** `scan` esce con 2 e un messaggio che nomina il repo e il comando da lanciare, **senza scrivere nulla**. `validate` dà **una** violazione per repo, non una per fatto. Test: `test_scan_missing_checkout_writes_nothing` (Task 8), `test_unavailable_checkout_is_one_violation_per_repo` (Task 3).
3. **Doppia esecuzione.** Un secondo `scan` produce file identici byte per byte e non riscrive le misure del pin. Un secondo `apply` dello stesso file di proposte è rifiutato senza duplicare fatti. Test: `test_scan_is_idempotent` (Task 8), `test_apply_refuses_when_ledger_changed` (Task 4).
4. **Risultato del workflow con citazioni allucinate.** Riga oltre la fine del file, `quote` assente dallo span, file fuori dalla slice, locator malformato, claim non inviato. Ognuna è scartata con il suo motivo, mai scritta, mai una traceback. Test: `test_ingest_rejects_each_bad_citation_with_reason` (Task 14).
5. **Dati personali e segreti nel codice che va al modello** (email costante in `NotificationService`, T-BE-09). Nel payload ci sono solo segnaposti; nel log ci sono hash, sorgenti e conteggi, mai il contenuto. Un payload che dopo la redazione ha ancora un match non parte. Test: `test_log_line_has_no_content`, `test_payload_still_matching_is_blocked` (Task 9), `test_demo_common_payload_redacts_hidden_bcc` (Task 16).

---

## File Structure

```
.github/workflows/verify.yml                              (invariato: l'harness gira dentro lo step pytest)
plugins/sdlc-suite/
  examples/ordini-fatturazione-brownfield/
    code/db/plsql/pkg_fatturazione.sql                    MODIFY  commento ORA-14551 (T1)
    specs/.sdlc-local.json                                MODIFY  + asis_checkouts_dir (T1)
    specs/as-is/discovery/landscape.yaml · manifest.json  MODIFY  nuovo pin (T1)
    regen_golden.py                                       CREATE  (T16)
    expected/golden/{phase1,phase3,phase3-llm}/** · REVIEW.md   CREATE (T16, T17)
  templates/asis/evidence.schema.json · landscape.schema.json   MODIFY (T3)
  scripts/sdlc_asis/
    config.py · repos.py                                  CREATE  (T2)
    spans.py · rules.py · __main__.py                     MODIFY  (T3, poi un sottocomando per task)
    writer.py                                             CREATE  (T4)
    lexing.py · inventory.py                              CREATE  (T5)
    graph.py · importgraph.py                             CREATE  (T6)
    slices.py                                             CREATE  (T7)
    scan.py                                               CREATE  (T8)
    egress.py                                             CREATE  (T9)
    java.py                                               CREATE  (T10)
    backend.py                                            CREATE  (T11, T12)
    bridge.py                                             CREATE  (T14)
    golden.py                                             CREATE  (T17)
  scripts/workflow-harness.mjs                            CREATE  (T13)
  scripts/inject-asis-common.py                           MODIFY  14 skill (T15)
  workflows/sdlc-asis-backend-rules.js · README.md        CREATE / MODIFY (T13)
  skills/sdlc-asis-scan/SKILL.md · skills/sdlc-asis-backend/SKILL.md   CREATE (T15)
  scripts/tests/sdlc_asis/conftest.py                     MODIFY  + git_repo_factory (T2)
  scripts/tests/sdlc_asis/test_asis_{repos,writer,inventory,graph,slices,scan,egress,java,backend,bridge,golden}.py   CREATE
  scripts/tests/context/{conftest,ctx_helpers}.py         MODIFY  built_demo, SKILLS a 14
  scripts/tests/context/test_ctx_{workflows,asis_skills,pilot_golden}.py   CREATE
docs/superpowers/specs/2026-09-15-brownfield-asis-design.md · plans/2026-12-19-context-00-indice.md   MODIFY (T18)
```

Sottocomandi finali di `sdlc-asis.py`: `validate`, `repos`, `scan`, `select`, `apply`, `backend-extract`, `backend-prepare`, `backend-ingest`. Exit: 0 riuscito; 1 violazioni, gate rifiutato o proposte respinte; 2 uso sbagliato o ambiente mancante (checkout, git, file).

---

### Task 1: Demo — commento ORA-14551, cartella dei checkout, pin rigenerato

Chiude un debito della revisione finale del piano 01 prima che il golden congeli lo SHA.

**Files:**
- Modify: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/code/db/plsql/pkg_fatturazione.sql` (le due righe `ATTENZIONE: … ORA-14551 …`, ~:15-16)
- Modify: `…/specs/.sdlc-local.json`, `…/specs/as-is/discovery/landscape.yaml`, `…/specs/as-is/manifest.json`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py`

**Interfaces:**
- Consumes: `build_demo.build(out_dir) -> str`, `sdlc_asis.spans.file_sha256(path)`.
- Produces: il nuovo `commit_pin` di `of-legacy` (lo stampa `build_demo.py`); `specs/.sdlc-local.json` con `"asis_checkouts_dir": ".."`, così in un demo costruito `of-specs/..` è la cartella che contiene `of-legacy`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_plsql_header_does_not_claim_ora_14551():
    text = (DATASET / "code/db/plsql/pkg_fatturazione.sql").read_text(encoding="utf-8")
    assert "ORA-14551" not in text
    assert "transazione autonoma" in text.split("CREATE OR REPLACE PACKAGE")[0]

def test_built_specs_point_checkouts_at_the_build_root(built):
    out, _ = built
    cfg = json.loads((out / "of-specs/.sdlc-local.json").read_text(encoding="utf-8"))
    assert cfg["asis_checkouts_dir"] == ".."
    assert ((out / "of-specs") / cfg["asis_checkouts_dir"] / "of-legacy" / ".git").exists()
```

- [ ] **Step 2: Lanciali e verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q -k "ora_14551 or checkouts"`
Expected: 2 failed.

- [ ] **Step 3: Correggi il commento e aggiungi la chiave**

Le due righe diventano, **sempre due righe**, così le righe sotto non si spostano: `--  NB: CALCOLA_SCONTO scrive l'audit in una transazione autonoma, quindi si puo'` / `--  chiamare anche da una SELECT. Dal programma si chiama come funzione PL/SQL.`. In `specs/.sdlc-local.json` aggiungi `"asis_checkouts_dir": ".."` dopo `asis_repos`. Prima di modificare, cerca `ORA-14551` in tutto il dataset (anche in `expected/traps.yaml`): se una voce lo cita, aggiornala.

- [ ] **Step 4: Rigenera il pin e verifica**

Run: `python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/build_demo.py <cartella temporanea vuota>` → nuovo SHA. Scrivilo in `landscape.yaml` (`repos[0].commit_pin`) e in `manifest.json` (`repos[0].commit_pin`); ricalcola `discovery.landscape_sha` con `file_sha256`. Poi `python -m pytest plugins/sdlc-suite/scripts/tests -q`.
Expected: tutto verde, compresi `test_commit_pin_matches_built_head` e `test_built_specs_validate`.

- [ ] **Step 5: Commit**

```bash
git add plugins/sdlc-suite/examples/ordini-fatturazione-brownfield plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py
git commit -m "fix(dataset): commento ORA-14551 corretto, cartella dei checkout, pin rigenerato"
```

---

### Task 2: Lettura dei repo al commit pin — `repos.py` e `config.py`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/config.py`, `plugins/sdlc-suite/scripts/sdlc_asis/repos.py`
- Modify: `plugins/sdlc-suite/scripts/tests/sdlc_asis/conftest.py` (fixture `git_repo_factory`)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_repos.py`

**Interfaces:**
- Produces (`config.py`):
  - `read_sdlc_local(project_root: Path, explicit: Path | None = None) -> dict[str, str]`: le sole chiavi stringa; `{}` se il file di default manca; `ValueError` se il file non è un oggetto JSON o se un `explicit` manca.
  - `checkouts_dir(project_root: Path, cfg: dict[str, str]) -> Path` (`asis_checkouts_dir`, default `as-is/.checkouts`; un valore relativo si unisce a `project_root`).
  - `criticality_weight(cfg) -> Fraction` (default `"0.5"`, formato `^[0-9]+(\.[0-9]+)?$`, altrimenti `ValueError` che nomina la chiave).
  - `usd_per_mtok(cfg) -> tuple[Fraction, Fraction]` (default `"3"`, `"15"`, stesso formato).
  - `interaction_language(cfg) -> str` (default `"it"`).
- Produces (`repos.py`):
  - `class RepoError(Exception)`.
  - `@dataclass(frozen=True) class TreeEntry: path: str; blob_sha: str; mode: str`.
  - `class RepoSnapshot` (context manager): `__init__(checkout: Path, commit: str)` risolve un pin corto allo SHA intero e solleva `RepoError` se `git` manca, se la cartella non è un repo o se il commit non c'è. Attributi `checkout`, `commit` (40 hex), `commit_time` (epoch del committer). Metodi:
    - `entries() -> list[TreeEntry]`, ordinata per path, sottomoduli compresi;
    - `read_bytes(path) -> bytes`, con `KeyError` se il path non è nell'albero;
    - `classify(path) -> str`, uno fra `text | non-utf8 | binary | link | submodule` (`binary` = un byte NUL nei primi 8000);
    - `read_text(path) -> str | None` (`normalize_text` per `text`, altrimenti `None`);
    - `commits_by_path(window_days: int = 90) -> dict[str, frozenset[str]]`: commit non di merge raggiungibili dal pin, con committer time in `(commit_time − window_days·86400, commit_time]`, `--no-renames`;
    - `close()`.
  - `snapshot_for(project_root: Path, repo_id: str, commit_pin: str, cfg: dict[str, str]) -> RepoSnapshot`.
- Ogni chiamata `git` gira con ambiente isolato: `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=<os.devnull>`, `GIT_TERMINAL_PROMPT=0`, `LC_ALL=C`, più `-c core.quotepath=off`. Il contenuto si legge da **un solo** processo `git cat-file --batch` per snapshot.
- Fixture `git_repo_factory(commits: list[tuple[str, dict[str, bytes | None]]]) -> tuple[Path, list[str]]`: un repo in `tmp_path`. Ogni commit ha una data ISO, usata per autore e committer, e una mappa `path → contenuto`, dove `None` cancella il file. Restituisce la cartella e gli SHA in ordine.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_entries_carry_the_blob_sha_of_each_file(git_repo_factory): ...       # blob_sha == `git hash-object` del contenuto
def test_reads_the_pinned_commit_not_the_worktree(git_repo_factory): ...      # file ritoccato nel working tree: read_bytes resta quello del commit
def test_classify_text_non_utf8_binary(git_repo_factory): ...                 # b"caff\xe8" -> non-utf8; b"a\x00b" -> binary; read_text None su entrambi
def test_commits_by_path_window_is_open_at_start(git_repo_factory): ...
    # commit a pin-100g, pin-90g esatti, pin-50g, pin-1g, pin -> {pin-50g, pin-1g, pin}
def test_commits_after_the_pin_are_ignored(git_repo_factory): ...
def test_short_pin_resolves_to_full_sha(git_repo_factory): ...
def test_unknown_commit_and_non_repo_raise_repo_error(tmp_path, git_repo_factory): ...
def test_hostile_git_config_does_not_change_results(git_repo_factory, tmp_path, monkeypatch): ...
    # GIT_CONFIG_GLOBAL -> file con core.autocrlf=true e diff.renames=copies: entries/read_bytes/commits_by_path identici
def test_config_defaults_and_bad_values(tmp_path): ...                        # weight "abc" -> ValueError con "asis_criticality_weight"
def test_checkouts_dir_relative_to_project_root(tmp_path): ...
```

- [ ] **Step 2: Lanciali e verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_repos.py -q`
Expected: errore di import (`sdlc_asis.repos` non esiste).

- [ ] **Step 3: Implementa `config.py` e `repos.py`** come da Interfaces. `entries` usa `git ls-tree -r -z --full-tree <commit>`; `commits_by_path` usa `git log --no-merges --no-renames -z --format=%x01%H%x00%ct --name-only <commit>`, con un `--since` largo un giorno in più e il filtro esatto della finestra fatto in Python.

- [ ] **Step 4: Verifica**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_repos.py -q`
Expected: PASS.

- [ ] **Step 5: Commit** — `feat(sdlc-asis): lettura dei repo al commit pin e chiavi di configurazione`

---

### Task 3: Ancore sul codice (`@<repo>/`) nel validatore

**Files:**
- Modify: `plugins/sdlc-suite/templates/asis/evidence.schema.json` (`source_file`), `…/templates/asis/landscape.schema.json` (`probe_allowed` nelle quattro sezioni di asset)
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/spans.py`, `rules.py`, `__main__.py`
- Test: `…/tests/sdlc_asis/test_asis_claim_evidence_schema.py`, `…/tests/sdlc_asis/test_asis_rules_cli.py`, `…/tests/sdlc_asis/test_asis_landscape_manifest_schema.py`

**Interfaces:**
- Consumes: `RepoSnapshot`, `snapshot_for`, `read_sdlc_local`, `checkouts_dir` (Task 2).
- Produces:
  - `spans.repo_source(repo_id: str, path: str) -> str` → `"@<repo_id>/<path>"`;
  - `spans.split_repo_source(source_file: str) -> tuple[str, str] | None`;
  - `spans.span_sha256_of_text(text: str, locator: str) -> str` (`text` già normalizzato);
  - `rules.CHECKOUT_UNAVAILABLE = "CHECKOUT_UNAVAILABLE"`;
  - `rules.check_project(project_root, sdlc_local=None, checkouts_dir=None) -> list[Violation]` (firma estesa, compatibile);
  - `@dataclass(frozen=True) class Report: violations: list[Violation]; notes: list[str]`;
  - `rules.check_project_report(project_root, sdlc_local=None, checkouts_dir=None) -> Report`;
  - CLI: `validate <root> [--sdlc-local P] [--checkouts-dir D]`, con le note su **stderr** nella forma `note: <testo>`.
- Schema: `source_file` diventa `anyOf` di `^(?![@/])(?![A-Za-z]:)(?!.*\.\.)[^\r\n]+$(?!\n)` e `^@[A-Za-z0-9][A-Za-z0-9_.-]*/(?!/)(?!.*\.\.)[^\r\n]+$(?!\n)` (R13). Il `\r` finale, minor rinviato del piano 01, così cade. `probe_allowed` guadagna `"default": false` e la descrizione *«Never true for production: invariant 4 (spec §4.1)»*.
- Regole:
  - un fatto `@<repo>/…` si verifica sul blob al `commit_pin` di quel repo in `landscape.yaml`;
  - repo assente dal perimetro → `SPAN_FILE_MISSING` su quel fatto;
  - checkout assente o commit mancante → **una** `CHECKOUT_UNAVAILABLE` per repo, con `where = as-is/evidence.ndjson` e messaggio `repo '<id>': <motivo>; <n> fact(s) not verified`; i fatti di quel repo si saltano;
  - path assente al pin → `SPAN_FILE_MISSING`;
  - `landscape.yaml` illeggibile → i fatti `@` si saltano senza violazioni proprie: il problema è già segnalato da `YAML` o `SCHEMA`, e una riga illeggibile non deve produrre una valanga di violazioni.
- Nota (DP4, minor della revisione finale): quando `asis_repos` manca, `notes` contiene `asis_repos is not set in .sdlc-local.json: the repo-set comparison was skipped`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
@pytest.mark.parametrize("value, ok", [
    ("@of-legacy/be/src/A.java", True), ("as-is/discovery/x.md", True),
    ("@/abs", False), ("@r/../x", False), ("@r", False), ("@r/a\r", False), ("@-r/a", False),
])
def test_evidence_source_file_forms(value, ok): ...

def test_code_fact_verifies_against_the_pinned_blob(make_code_project): ...   # validate -> []
def test_code_fact_ignores_a_dirty_worktree(make_code_project): ...
def test_code_fact_on_repo_outside_perimeter(make_code_project): ...          # SPAN_FILE_MISSING
def test_code_fact_path_missing_at_pin(make_code_project): ...                # SPAN_FILE_MISSING
def test_code_fact_span_altered(make_code_project): ...                       # SPAN_MISMATCH
def test_unavailable_checkout_is_one_violation_per_repo(make_code_project): ...
    # 3 fatti sul repo, checkout cancellato -> esattamente 1 CHECKOUT_UNAVAILABLE, 0 SPAN_*
def test_checkouts_dir_flag_overrides_config(make_code_project, tmp_path): ...
def test_cli_prints_asis_repos_note_on_stderr(make_project): ...              # stdout termina con "OK", stderr contiene "note: asis_repos is not set"
def test_probe_allowed_defaults_to_false_in_every_asset_section(): ...
```

`make_code_project` è una fixture nuova di `conftest.py`. Costruisce il progetto valido di `make_project`, crea con `git_repo_factory` un repo `app` in `<root>/as-is/.checkouts/app` e lo aggiunge a `perimeter.repos` con il suo pin. Aggiunge un fatto `@app/src/A.java` e un claim che lo cita, poi aggiorna pin e hash del manifest.

- [ ] **Step 2: Lanciali e verifica che falliscano**

Run: `python -m pytest plugins/sdlc-suite/scripts/tests/sdlc_asis -q -k "source_file or code_fact or checkout or note or probe"`
Expected: FAIL.

- [ ] **Step 3: Implementa** schema, helper di `spans` e il ramo `@` di `_span_problem`, con una cache di `RepoSnapshot` per repo dentro `check_project_report`, chiusa a fine giro. `check_project` diventa `check_project_report(...).violations`.

- [ ] **Step 4: Verifica** — `python -m pytest plugins/sdlc-suite/scripts/tests -q` → tutto verde (i 1330 test del piano 01 compresi).

- [ ] **Step 5: Commit** — `feat(sdlc-asis): fatti ancorati al codice dei repo del perimetro`

---

### Task 4: Scrittura del ledger — proposte, `apply`, manifest

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/writer.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py` (sottocomando `apply`)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_writer.py`

**Interfaces:**
- Consumes: `fact_id_for`, `validate_document`, `read_jsonl`, `project_last_rev`, `check_project_report`, `file_sha256`.
- Produces:
  - `CLAIM_KEY_ORDER = ("id","rev","statement","kind","status","evidence","refuted_by","refutation","scope","topic","criticality","declared_by","conflict_group","liveness","behavior","verification","review")`
  - `FACT_KEY_ORDER = ("fact_id","source_file","locator","span_sha256","extractor","extractor_version","method","confidence","human_verified","note")`
  - `dumps_line(record: dict, order: tuple[str, ...]) -> str`: `json.dumps(…, ensure_ascii=False)` con i separatori di default, chiavi nell'ordine dato e poi le altre in ordine alfabetico; senza newline.
  - `append_lines(path: Path, lines: list[str]) -> None`: LF; se il file non termina con `\n`, lo aggiunge prima; crea le cartelle mancanti.
  - `make_fact(source_file, locator, span_sha, *, extractor, extractor_version, method, confidence, human_verified=False, note=None) -> dict`: calcola `fact_id`; `ValueError` con gli errori di schema.
  - `next_claim_id(existing_ids: Iterable[str], area: str) -> str`: `AS-<AREA>-NNN`, max + 1, da `001`; `ValueError` se `area` non è `^[A-Z][A-Z0-9]*$` o se supera `999`.
  - `revise(last: dict, **changes) -> dict`: copia con `rev + 1`; `ValueError` se cambia `id` o `kind`.
  - `@dataclass(frozen=True) class Proposal: id: str; action: str; claim: dict; facts: tuple[dict, ...]; summary: str` (`action ∈ create | revise`).
  - `@dataclass(frozen=True) class ProposalSet: phase: str; claims_sha256: str; proposals: tuple[Proposal, ...]; extra: dict`.
  - `write_proposals(path, *, phase, proposals, claims_sha256, extra=None) -> None` (JSON con `indent=2`, LF) e `load_proposals(path) -> ProposalSet`.
  - `class ApplyError(Exception)`; `@dataclass class ApplyResult: applied: list[str]; rejected: list[str]`.
  - `apply_proposals(project_root, proposals_path, *, accept: set[str] | None, decided_by: str, date: str, checkouts_dir=None) -> ApplyResult` (`accept=None` vuol dire tutte).
  - `refresh_manifest(project_root, *, repos=None, inventory_sha256=None, extractor_versions=None, prompt_versions=None, card_hashes=None) -> dict`: crea il manifest se manca; ricalcola sempre `discovery` da `landscape.yaml` e dal ledger (`landscape_sha`, `discovery_mode`, `declared_claims`, `unverified_declared`); le mappe passate si **uniscono** a quelle presenti; valida con lo schema prima di scrivere (`indent=2`, LF, newline finale).
  - `card_hash(claims: list[dict], prompt_version: str) -> str` = sha256 di `json.dumps({"claims": <ordinati per id>, "prompt_version": v}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`.
  - CLI: `apply <root> --proposals PATH --by NAME [--accept all|ID,ID] [--date YYYY-MM-DD] [--checkouts-dir D]`. Exit 0 se applica, 1 se `ApplyError`.
- `apply_proposals` procede così:
  1. confronta lo sha256 di `claims.jsonl` con `claims_sha256` → `ApplyError("the ledger changed since the proposals were generated; re-run the phase")`;
  2. salva una copia in memoria di `claims.jsonl`, `evidence.ndjson` e `manifest.json`, e misura le violazioni di partenza;
  3. aggiunge i fatti accettati che mancano (dedup per `fact_id`) e poi i claim accettati;
  4. chiama `refresh_manifest`;
  5. se `check_project_report` mostra violazioni che prima non c'erano, ripristina i file e solleva `ApplyError` con l'elenco;
  6. per ogni proposta aggiunge a `as-is/decisions.md` la riga `- <date> · <phase> · <id> · accepted|rejected · <decided_by> · <summary>`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_dumps_line_reproduces_the_demo_ledger_bytes():
    for rel, order in (("claims.jsonl", CLAIM_KEY_ORDER), ("evidence.ndjson", FACT_KEY_ORDER)):
        for line in (DEMO_ASIS / rel).read_text(encoding="utf-8").splitlines():
            assert dumps_line(json.loads(line), order) == line
def test_append_lines_adds_a_missing_final_newline(tmp_path): ...
def test_make_fact_derives_the_id_and_rejects_invalid(): ...      # interview + 0.6 -> ValueError
def test_next_claim_id(): ...                                     # [] -> AS-ORDINI-001; [..-007] -> ..-008; area "ordini" -> ValueError; 999 -> ValueError
def test_revise_increments_rev_and_keeps_kind(): ...
def test_apply_appends_accepted_and_logs_every_decision(make_project): ...
def test_apply_refuses_when_ledger_changed(make_project): ...     # e i file restano identici byte per byte
def test_apply_is_atomic_when_it_would_add_a_violation(make_project): ...   # span_sha256 sbagliato -> ApplyError, file intatti
def test_apply_skips_facts_already_in_the_ledger(make_project): ...
def test_refresh_manifest_recomputes_declared_counts(make_project): ...     # revisione declared -> refuted: unverified_declared - 1
def test_refresh_manifest_creates_a_missing_manifest(make_project): ...
def test_cli_apply_exit_codes(make_project, tmp_path): ...
```

- [ ] **Step 2: Lanciali e verifica che falliscano** — `python -m pytest …/test_asis_writer.py -q` → errore di import.
- [ ] **Step 3: Implementa** `writer.py` e il sottocomando.
- [ ] **Step 4: Verifica** — test del file verdi, suite intera verde.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): proposte e apply, unico scrittore del ledger`

---

### Task 5: Inventario — linguaggio, ruolo, modulo, LOC, complessità, churn

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/lexing.py`, `plugins/sdlc-suite/scripts/sdlc_asis/inventory.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_inventory.py`

**Interfaces:**
- Consumes: `RepoSnapshot`.
- Produces:
  - `lexing.mask(text: str, language: str | None) -> str`: commenti e letterali stringa/carattere sostituiti da spazi, stessa lunghezza, newline conservati. Linguaggi: `java`, `javascript`, `jsp` (commenti `<%-- --%>` e `<!-- -->` più le regole Java), `sql` (`--`, `/* */`, `'…''…'`), `shell` e `crontab` e `properties` (`#` a inizio token); gli altri tornano invariati.
  - `inventory.INVENTORY_PATH = "as-is/inventory.jsonl"`, `EXTRACTOR = "inventory"`, `EXTRACTOR_VERSION = "1.0"`.
  - `language_of(path: str) -> str | None`: tabella per estensione (`.java` java, `.jsp` jsp, `.js` javascript, `.ts` typescript, `.sql`/`.pks`/`.pkb`/`.pls` sql, `.sh` shell, `.properties` properties, `.xml` xml, `.yml`/`.yaml` yaml, `.json` json, `.html` html, `.css` css, `.md` markdown, `.txt` text, `.py` python, `.cs` csharp, `.cbl`/`.cob` cobol, `.cpy` copybook); per nome: `crontab` crontab, `Makefile` make, `Dockerfile` docker.
  - `role_of(path: str, language: str | None, content: str) -> str` ∈ `code | config | data | build | doc | binary | link | submodule`, in quest'ordine di precedenza:
    1. `content` (`binary`, `link`, `submodule`);
    2. `data`: un segmento di path in `{seed, seeds, fixture, fixtures, testdata, test-data, sample-data, samples, data, exchange}` oppure estensione `.csv`/`.tsv`/`.dat`/`.dump`;
    3. `build`: `pom.xml`, `build.gradle`, `*.gradle`, `package.json`, `Makefile`;
    4. `config`: `properties`, `yaml`, `xml`, `crontab`, `.ini`, `.conf`, `.env`;
    5. `doc`: `markdown`, `text`;
    6. `code`: un linguaggio riconosciuto;
    7. `doc` per tutto il resto.
  - `module_of(path: str, text: str | None) -> str` (DP11).
  - `complexity(masked: str, language: str | None) -> int | None`: per `java`, `javascript`, `jsp`, `typescript`, `csharp` conta `\b(if|for|while|case|catch)\b|&&|\|\|`; per `sql`, senza distinguere maiuscole, `\b(IF|ELSIF|LOOP|WHEN|EXCEPTION)\b`; per `shell`, `\b(if|elif|for|while|case)\b|&&|\|\|`; altrimenti `None`. È un indicatore di punti di decisione, **non** McCabe, e la docstring lo dice.
  - `inventory_rows(snapshot: RepoSnapshot, repo_id: str, churn: dict[str, int]) -> list[dict]`. Chiavi nell'ordine `repo, path, module, language, role, content, blob_sha, loc, complexity, churn_90d`; `loc` = righe non vuote, `None` se il contenuto non è `text`; `complexity` calcolata sul testo mascherato; righe ordinate per path.
  - `write_inventory(project_root: Path, rows: list[dict]) -> str`: scrive `inventory.jsonl` (una riga `json.dumps(…, ensure_ascii=False)` per file, LF) e ne restituisce lo sha256.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_mask_keeps_length_and_newlines(): ...           # java: '"a//b"' non è un commento; /* ...\n... */; '"' come carattere
def test_mask_sql_and_jsp_comments(): ...                # 'it''s' resta mascherato per intero; <%-- if --%> sparisce
def test_complexity_ignores_comments_and_strings(): ...  # "if" in un commento o in una stringa non conta
def test_module_of(): ...
    # be/src/main/java/it/x/A.java con "package it.x;" -> "it.x"; fe/webapp/js/a.js -> "fe/webapp"; batch/crontab -> "batch"; pom.xml -> "."
def test_role_of(): ...                                  # db/seed/a.sql -> data; exchange/t.txt -> data; pom.xml -> build; crontab -> config
def test_non_utf8_file_is_inventoried_not_dropped(git_repo_factory): ...
    # riga presente: content "non-utf8", role "code", loc None, complexity None
def test_rows_sorted_and_written_with_lf(git_repo_factory, tmp_path): ...   # sha restituito == sha256 del file scritto
```

- [ ] **Step 2: Lanciali e verifica che falliscano**
- [ ] **Step 3: Implementa** `lexing.py` (scanner a stati, un ciclo sul testo) e `inventory.py`.
- [ ] **Step 4: Verifica** — test verdi.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): inventario del perimetro al commit pin`

---

### Task 6: Grafo a strati e grafo grezzo delle dipendenze

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/graph.py`, `plugins/sdlc-suite/scripts/sdlc_asis/importgraph.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_graph.py`

**Interfaces:**
- Consumes: `RepoSnapshot`, `inventory_rows` (la riga di inventario: `repo`, `path`, `language`, `role`, `content`, `loc`), `lexing.mask`, `spans.repo_source`.
- Produces (`graph.py`):
  - `NODE_COLUMNS = ("id","kind","name","repo","path","line","loc")`, `EDGE_COLUMNS = ("src","dst","rel","confidence","evidence")`;
  - `NODE_KINDS` = i 11 della spec; `EDGE_RELS` = i 9 della spec + `"IMPORTS"`; `CONFIDENCES = ("1.0","0.9","0.6","0.5","0.2")`; `LAYER_ORDER = ("scan","db","backend","frontend","integrations","capabilities")`;
  - `@dataclass(frozen=True) class Node: id: str; kind: str; name: str; repo: str = ""; path: str = ""; line: int | None = None; loc: int | None = None`;
  - `@dataclass(frozen=True) class Edge: src: str; dst: str; rel: str; confidence: str; evidence: str` (`__post_init__` rifiuta `kind`, `rel` e `confidence` fuori dagli insiemi);
  - `file_node_id(repo, path) -> str` = `"F:" + repo_source(repo, path)`; `evidence_ref(repo, path, line) -> str` = `f"{repo_source(repo, path)}#L{line}"`;
  - `write_layer(asis_dir: Path, layer: str, nodes, edges) -> None`: CSV con intestazione, `lineterminator="\n"`, nodi ordinati per id, archi per `(src, dst, rel, evidence)`; `read_layer(asis_dir, layer) -> tuple[list[Node], list[Edge]]`;
  - `merge_layers(asis_dir: Path) -> tuple[int, int]`: scrive `graph/nodes.csv` e `graph/edges.csv`. Per un nodo con lo stesso id, ogni campo prende il primo valore non vuoto **nell'ordine inverso** di `LAYER_ORDER` (lo strato più specifico vince). Per un arco con la stessa `(src, dst, rel)`: confidenza massima, poi `evidence` lessicograficamente minima;
  - `dangling_targets(nodes, edges) -> list[str]`: estremi degli archi senza riga di nodo, ordinati.
- Produces (`importgraph.py`):
  - `EXTRACTOR = "import-graph"`, `EXTRACTOR_VERSION = "1.0"`;
  - `raw_graph(snapshot: RepoSnapshot, repo_id: str, rows: list[dict]) -> tuple[list[Node], list[Edge]]`: un nodo `file` per **ogni** riga di inventario (nome = basename; `loc` dall'inventario), più archi file→file `IMPORTS`:
    - `import a.b.C;` o `import static a.b.C.m;` risolto su un file Java che dichiara `C` nel package `a.b` → `1.0`;
    - `import a.b.*;` → `0.9` verso i file del package il cui nome semplice compare come token;
    - riferimento per nome semplice a un tipo di un altro file **dello stesso package**, sul testo mascherato → `0.9`;
    - JSP: `<%@ page import="…" %>` (anche più classi separate da virgola) → `1.0`; `<%@ include file="…" %>`, `<jsp:include page="…"/>`, `<script src="…">`, risolti rispetto alla cartella del JSP → `1.0`;
    - in `shell` e `crontab`, un path che termina con almeno **due** segmenti del path di un file del repo → `0.6`;
    - FQCN di un tipo del repo citato in un file non Java (`properties`, `xml`, `shell`, `crontab`, JSP fuori da `page import`) → `0.5`.
  - Nessun arco verso sé stessi né verso tipi esterni al repo. `evidence` = `evidence_ref` della riga che contiene l'import o la menzione.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_layer_round_trip_is_sorted_and_lf(tmp_path): ...
def test_merge_prefers_the_most_specific_layer_and_max_confidence(tmp_path): ...
def test_dangling_targets(): ...
def test_edge_rejects_values_outside_the_closed_sets(): ...
def test_java_import_edge(git_repo_factory): ...                     # 1.0, evidence "@r/src/a/A.java#L3"
def test_same_package_reference_ignores_comments(git_repo_factory): ...  # B nominato solo in un commento: nessun arco
def test_fqcn_in_properties_is_a_weak_edge(git_repo_factory): ...    # 0.5
def test_jsp_page_import_include_and_script(git_repo_factory): ...
def test_crontab_path_suffix_needs_two_segments(git_repo_factory): ...   # /opt/x/batch/run.sh -> batch/run.sh (0.6); solo run.sh -> nessun arco
def test_every_inventory_row_has_a_file_node(git_repo_factory): ...  # anche data, binary, non-utf8
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): grafo a strati e grafo grezzo delle dipendenze`

---

### Task 7: Metriche per slice, ranking A e B, verdetti proposti, costo stimato

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/slices.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_slices.py`

**Interfaces:**
- Consumes: righe di inventario (Task 5), `Edge` (Task 6), `RepoSnapshot.commits_by_path`, `writer.make_fact`, `writer.revise`, `writer.Proposal`, `spans.span_sha256_of_text`.
- Produces:
  - `@dataclass(frozen=True) class SliceMetrics: slice_id: str; repo: str; module: str; files: int; loc: int; complexity: int; churn_90d: int; fan_in: int; fan_out: int; coupling: int; purchasable: bool`;
  - `slice_metrics(rows, edges, commits_by_path_per_repo: dict[str, dict[str, frozenset[str]]]) -> list[SliceMetrics]`, ordinata per `slice_id`. Le somme di `loc` e `complexity` trattano `None` come 0; `fan_in` e `fan_out` contano slice distinte; `coupling = |in ∪ out|`;
  - `METRICS_HEADER = "module\tfiles\tloc\tcomplexity\tchurn_90d\tfan_in\tfan_out\tpurchasable"`;
  - `metrics_path(repo_id: str, commit_pin: str) -> str` = `f"as-is/scan/{repo_id}/{commit_pin}-1.0.tsv"`;
  - `metrics_tsv(metrics_of_one_repo) -> str`: intestazione + una riga per slice ordinata per modulo, `purchasable` come `yes|no`, LF e newline finale;
  - `metrics_line_of(module: str, tsv: str) -> str` → `"L<n>"`;
  - `midrank_percentiles(values: dict[str, int]) -> dict[str, Fraction]`;
  - `@dataclass(frozen=True) class Ranked: slice_id: str; score: Fraction; rank: int`;
  - `ranking_a(metrics) -> list[Ranked]`: solo le slice acquistabili;
  - `scope_intersects(scope: dict, repo: str, module: str) -> bool` (DP13);
  - `@dataclass(frozen=True) class Criticality: by_slice: dict[str, int]; status: str; excluded: list[tuple[str, str]]`, con `status ∈ ok | none-declared | contaminated` ed `excluded` = coppie (id del claim, motivo);
  - `session_contamination(asis_dir: Path, claim: dict) -> tuple[list[str] | None, str]`: aree contaminate (`None` se il transcript non si trova) e path o motivo;
  - `slice_criticality(metrics, claims_last_rev: dict[str, dict], asis_dir: Path) -> Criticality`. `contaminated` vale solo quando **tutti** i claim di criticità sono esclusi per `*`;
  - `ranking_b(ranked_a, criticality: Criticality, weight: Fraction) -> list[Ranked]` (con `status ≠ ok`, B ≡ A);
  - `delta_ranks(ranked_a, ranked_b) -> dict[str, int]`;
  - `hot_spots(metrics) -> list[str]` (churn massimo fra le acquistabili, pari merito compresi, ordinati);
  - `verdict_proposals(metrics, claims_last_rev, criticality, metrics_files: dict[str, tuple[str, str]]) -> list[Proposal]` (DP14). `metrics_files` mappa il repo sulla coppia (path relativo del tsv, testo). I fatti hanno `extractor="inventory"`, `extractor_version="1.0"`, `method="static-read"`, `confidence=1.0`. Una conferma aggiunge a `evidence` il fatto della riga della slice; una smentita imposta `refuted_by` e `refutation`. `summary` = `"<id>: confirmed|refuted by churn"`;
  - `PASSES = 2`, `OUTPUT_RATIO = Fraction(1, 4)`; `@dataclass(frozen=True) class Estimate: tokens_in: int; tokens_out: int; usd: Fraction`;
  - `estimate_cost(chars_by_slice: dict[str, int], usd_in: Fraction, usd_out: Fraction) -> dict[str, Estimate]`, con `tokens_in = ceil(chars / 4) × PASSES`, `tokens_out = ceil(tokens_in × OUTPUT_RATIO)`, `usd = tokens_in/1e6 × usd_in + tokens_out/1e6 × usd_out`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_midrank_percentiles_with_ties():
    assert midrank_percentiles({"a": 1, "b": 2, "c": 2, "d": 5}) == {
        "a": Fraction(1, 4), "b": Fraction(5, 8), "c": Fraction(5, 8), "d": Fraction(1)}
def test_ranking_a_orders_by_score_then_id(): ...
def test_slices_without_code_are_not_ranked(): ...
def test_scope_intersects_by_last_segment_case_insensitive(): ...   # "Ordini" ~ "it.demo.of.ordini"; tables ignorate
def test_criticality_is_the_max_over_any_status(tmp_path): ...       # anche un claim gia' refuted pesa su B
def test_contaminated_star_makes_b_equal_a(tmp_path): ...
def test_missing_transcript_excludes_the_claim_with_reason(tmp_path): ...
def test_ranking_b_weight(): ...                                     # crit 3, w 0.5 -> x 5/2; w 1 -> x 4
def test_delta_ranks_sign(): ...                                     # salire in B -> delta positivo
def test_verdicts_follow_the_hot_spot(tmp_path): ...
    # ordini churn 3, fatturazione 40: AS-A (ordini, 3) -> refuted con refutation esatta e 2 refuted_by;
    # AS-B (fatturazione, 3) -> confirmed; crit 2 -> nessuna proposta; status refuted -> nessuna proposta
def test_estimate_cost_is_exact(): ...                               # 4000 char -> 2000 in, 500 out
def test_metrics_tsv_bytes(): ...
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): metriche per slice, doppio ranking e verdetti di churn`

---

### Task 8: `scan` — orchestrazione della fase 1, `slice-plan.md`, `repos`, `select`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/scan.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_scan.py`

**Interfaces:**
- Consumes: tutto ciò che producono i Task 2-7.
- Produces:
  - `class ScanRefused(Exception)` (gate del perimetro) e `class ScanEnvironmentError(Exception)` (checkout o git);
  - `@dataclass class ScanResult: written: list[str]; slices: int; proposals: int; warnings: list[str]`;
  - `scan(project_root: Path, *, sdlc_local: Path | None = None, checkouts_dir: Path | None = None) -> ScanResult`;
  - `repo_status(project_root, *, sdlc_local=None, checkouts_dir=None) -> list[tuple[str, str, str, str, str]]` → `(id, url, commit_pin, checkout_path, status)` con `status ∈ ok | missing | commit-missing | git-missing`;
  - `select(project_root, slices: list[str], *, decided_by: str, ranking: str, date: str) -> Path`: scrive `as-is/slice-selection.json` = `{"slices": [...], "ranking": "A"|"B", "decided_by": ..., "date": ..., "metrics": [<path dei tsv>]}`. `ValueError` se una slice non esiste o non è acquistabile;
  - `render_slice_plan(...) -> str`.
  - CLI:
    - `repos <root>` stampa una riga TSV per repo ed esce sempre con 0;
    - `scan <root> [--sdlc-local P] [--checkouts-dir D]` esce con 0, con 1 (`ScanRefused`) o con 2 (`ScanEnvironmentError`);
    - `select <root> --slices ID[,ID] --by NAME [--ranking B] [--date YYYY-MM-DD]` esce con 0 o con 1.
- `scan` procede così:
  1. `check_project_report`. Se c'è una violazione con `where` = `as-is/discovery/landscape.yaml` o che termina con `.sdlc-local.json`, solleva `ScanRefused` con l'elenco. Le altre violazioni diventano `warnings`;
  2. apre uno snapshot per ogni repo di `perimeter.repos`; il primo `RepoError` diventa `ScanEnvironmentError` che nomina il repo e il comando `git clone --no-checkout <url> <checkout>`;
  3. calcola tutto in memoria: inventario, grafo grezzo, metriche, ranking, verdetti, e la stima di costo per slice, con `chars` = somma dei caratteri del testo normalizzato dei file `role: code` della slice e le tariffe di `usd_per_mtok`;
  4. se un tsv del pin esiste e differisce, solleva `ScanRefused("measurement file changed for the same pin and extractor version: …")`;
  5. solo a quel punto scrive: `inventory.jsonl`, lo strato `scan` con `merge_layers`, i tsv, `as-is/.work/scan/proposals.json` (sempre, anche vuoto), `slice-plan.md`, `refresh_manifest(repos=<pin del landscape>, inventory_sha256=…, extractor_versions={"inventory": "1.0", "import-graph": "1.0"})`, e `as-is/.gitignore` se manca (righe `.checkouts/`, `.work/`, `index.duckdb`).
- `slice-plan.md` (inglese, nessun timestamp) ha queste intestazioni, esatte e in quest'ordine:
  - `# Slice plan`;
  - `## Perimeter`: repo, pin, data del commit;
  - `## Ranking A — measured`: tabella `| Rank | Slice | Files | LOC | Complexity | Churn 90d | Coupling | Score | Est. tokens in/out | Est. USD |`, con lo score a 4 decimali e la nota *indicative*;
  - `## Ranking B — weighted by declared criticality`: tabella `| Rank B | Slice | Criticality | Score B | Rank A | Δ rank |`, **oppure** la riga esatta `Not computable — no declared criticality.`, **oppure** `Not computable — the interview is contaminated (contaminated: [*]): <sessioni>.`; sotto, i claim esclusi con il loro motivo;
  - `## Divergence — declared vs measured`, con tre sottosezioni:
    - `### Refuted declared claims`: query sul ledger, `kind=declared AND status=refuted`, con statement e `refutation`;
    - `### Largest rank shifts`: le 5 slice con il |Δ rank| maggiore e diverso da zero;
    - `### Proposed verdicts`, che finisce con il comando `sdlc-asis.py apply <root> --proposals as-is/.work/scan/proposals.json --by <name>`;
  - `## Not purchasable`;
  - `## Skeleton coverage`: file per ruolo e per linguaggio, numero di `dangling_targets`.

- [ ] **Step 1: Scrivi i test che falliscono**

`make_scan_project` (fixture nuova) unisce `make_code_project` a un repo con due package e una storia di churn nota (5 commit su `a`, 1 su `b`) e a due claim di criticità 3, uno su `a` e uno su `b`.

```python
def test_scan_writes_the_phase1_artifacts(make_scan_project): ...
    # inventory.jsonl, graph/layers/scan.*, graph/nodes.csv, tsv del pin, slice-plan.md, proposals.json; validate OK
def test_scan_is_idempotent(make_scan_project): ...              # secondo scan: ogni file identico byte per byte
def test_scan_refuses_an_invalid_landscape_and_writes_nothing(make_scan_project): ...
def test_scan_missing_checkout_writes_nothing(make_scan_project): ...   # CLI exit 2, messaggio con "git clone --no-checkout"
def test_scan_refuses_a_changed_measurement_file(make_scan_project): ...
def test_slice_plan_sections_and_divergence(make_scan_project): ...  # intestazioni esatte; proposta refuted per il claim su b
def test_after_apply_the_refuted_claim_is_listed_and_not_proposed(make_scan_project): ...
def test_slice_plan_says_why_b_is_missing(make_scan_project): ...    # senza claim di criticita': riga esatta "Not computable — no declared criticality."
def test_repos_reports_status(make_scan_project): ...
def test_select_validates_slices(make_scan_project): ...             # slice sconosciuta o non acquistabile -> exit 1
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica (anche la suite intera).
- [ ] **Step 5: Commit** — `feat(sdlc-asis): fase 1 — scan, slice plan con doppio ranking e divergenza`

---

### Task 9: `egress_guard` — filtro deterministico dei payload (invariante 3, D12)

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/egress.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_egress.py`

**Interfaces:**
- Produces:
  - `TYPES = ("EMAIL","IBAN","CF","CARD","PHONE","SECRET","VALUES")`;
  - `class EgressBlocked(Exception)` con `findings: dict[str, int]`; `class EgressRefused(Exception)`;
  - `@dataclass(frozen=True) class Redaction: text: str; counts: dict[str, int]`;
  - `redact(text: str, *, language: str | None = None) -> Redaction`: conserva il numero di righe; segnaposto `‹TIPO#n›` (U+2039/U+203A), con `n` stabile per valore distinto nell'ordine di apparizione; con `language == "sql"` ogni tupla di `INSERT … VALUES (…)`, anche multi-riga e multi-tupla, diventa `‹VALUES›` sulla prima riga e vuota sulle successive;
  - `findings(text: str) -> dict[str, int]`: gli stessi rilevatori, con i segnaposti esclusi;
  - `@dataclass(frozen=True) class PayloadSource: source_file: str; text: str; role: str; language: str | None`;
  - `@dataclass(frozen=True) class Payload: text: str; sha256: str; sources: tuple[str, ...]; redactions: dict[str, int]`;
  - `build_payload(sources: list[PayloadSource], *, prompt: str, prompt_version: str, log_path: Path, now: Callable[[], datetime]) -> Payload`;
  - `EGRESS_LOG = "as-is/egress-log.jsonl"`.
- Rilevatori (DP16):
  - `EMAIL`: `[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}`;
  - `IBAN`: `\b[A-Z]{2}[0-9]{2}(?:[ ]?[A-Z0-9]){11,30}\b`;
  - `CF`: `\b[A-Z]{6}[0-9LMNPQRSTUV]{2}[A-EHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]\b`, senza distinguere maiuscole;
  - `CARD`: 13-19 cifre, con spazi o trattini fra i gruppi, che superano Luhn;
  - `PHONE`: `(?:\+|00)[1-9][0-9 ]{7,14}[0-9]` oppure `\b(?:3[0-9]{2}|0[0-9]{1,3})[ ./-]?[0-9]{6,8}\b`;
  - `SECRET`: `AKIA[0-9A-Z]{16}`, `-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----`, `eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+`, e il **solo valore** in `(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\s*[:=]\s*["']?([^"'\s;]{4,})`.
- `build_payload` procede così:
  1. una sorgente di ruolo `data` → `EgressRefused`, che nomina il file;
  2. redige ogni sorgente e la rende in blocchi `=== <source_file> ===` seguiti da `<n>| <riga>`, con i numeri di riga del sorgente;
  3. esegue `findings` sul testo assemblato, **escluse** le righe che iniziano con `=== `; se trova qualcosa, scrive nel log una riga con `blocked: true` e solleva `EgressBlocked`;
  4. scrive nel log la riga `{"at": <ISO UTC a secondi>, "prompt", "prompt_version", "payload_sha256", "sources": [...], "redactions": {...}, "blocked": false}`, **mai** il testo.

- [ ] **Step 1: Scrivi i test che falliscono** (le fixture di spec §8)

```python
JAVA = ('String a = "mario.rossi@example.com";\nString b = "IT60X0542811101000000123456";\n'
        'String c = "RSSMRA85T10A562S";\nString d = "4111 1111 1111 1111";\n')
def test_personal_literals_are_redacted_with_typed_placeholders():
    r = redact(JAVA, language="java")
    assert "‹EMAIL#1›" in r.text and "‹IBAN#1›" in r.text and "‹CF#1›" in r.text and "‹CARD#1›" in r.text
    assert r.counts == {"EMAIL": 1, "IBAN": 1, "CF": 1, "CARD": 1}
    assert r.text.count("\n") == JAVA.count("\n")
def test_same_value_same_placeholder(): ...
def test_luhn_invalid_digits_are_not_a_card(): ...
def test_secret_value_only_is_redacted(): ...                    # db.password=Segreto123 -> db.password=‹SECRET#1›
def test_sql_insert_values_lose_their_values(): ...              # INSERT multi-riga: nessun letterale sopravvive, righe identiche in numero
def test_data_role_is_refused(tmp_path): ...
def test_payload_keeps_original_line_numbers(tmp_path): ...
def test_log_line_has_no_content(tmp_path): ...                  # nessuna riga del sorgente e nessun valore redatto nel log
def test_payload_still_matching_is_blocked(tmp_path, monkeypatch): ...
    # monkeypatch di egress.redact a identita' -> EgressBlocked, log con "blocked": true
def test_paths_and_annotations_are_not_emails(): ...             # "=== @of-legacy/x.java ===" e "@Override" -> findings vuoto
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): egress_guard, redazione dei dati personali e log senza contenuto`

---

### Task 10: Parser Java del motore `regex`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/java.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_java.py`

**Interfaces:**
- Consumes: `lexing.mask`.
- Produces:
  - `@dataclass(frozen=True) class JavaType: fqn: str; name: str; kind: str; line_start: int; line_end: int; extends: str | None; implements: tuple[str, ...]; modifiers: tuple[str, ...]; annotations: tuple[tuple[str, str | None], ...]`, con `kind ∈ class | interface | enum | annotation` e le annotazioni come coppie (nome, primo argomento letterale o `None`);
  - `@dataclass(frozen=True) class JavaMethod: type_fqn: str; name: str; arity: int; params: tuple[tuple[str, str], ...]; return_type: str | None; line_start: int; line_end: int; body: tuple[int, int] | None; modifiers: tuple[str, ...]; annotations: tuple[tuple[str, str | None], ...]; is_constructor: bool`, con `body` = offset di carattere delle graffe;
  - `@dataclass(frozen=True) class JavaField: type_fqn: str; name: str; field_type: str; line: int; modifiers: tuple[str, ...]; string_value: str | None`, dove `string_value` è il valore di un inizializzatore fatto solo di letterali stringa concatenati con `+`;
  - `@dataclass(frozen=True) class JavaFile: path: str; package: str; imports: tuple[str, ...]; types: tuple[JavaType, ...]; methods: tuple[JavaMethod, ...]; fields: tuple[JavaField, ...]; text: str; masked: str`;
  - `parse_java(path: str, text: str) -> JavaFile`.
  - Tipi annidati `Outer.Inner`; le classi anonime non sono tipi e i loro metodi non si elencano; il costruttore ha `name = "<init>"`. L'arità conta le virgole a profondità zero di `<>` e `()`; varargs e array contano come un parametro.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_types_methods_and_line_ranges(): ...      # classe con metodo su 12 righe: line_start/line_end esatti
def test_braces_inside_strings_and_comments_do_not_count(): ...   # "{", '}', // }, /* { */
def test_generic_parameters_arity(): ...           # m(Map<String, List<X>> a, int... b) -> arity 2
def test_nested_enum_interface_and_anonymous(): ...  # Outer.Inner si', new Runnable(){...} no
def test_constructor_is_init(): ...
def test_string_constant_concatenation(): ...      # SQL = "SELECT * " + "FROM T"; -> string_value "SELECT * FROM T"
def test_annotations_with_values(): ...            # @WebServlet("/x") -> ("WebServlet", "/x")
def test_package_and_imports(): ...
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): parser Java del motore regex`

---

### Task 11: Strato backend del grafo — simboli, CALLS, READS/WRITES, EXPOSES

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/backend.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py` (`backend-extract`)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_backend.py`

**Interfaces:**
- Consumes: `parse_java`, `Node`, `Edge`, `write_layer`, `merge_layers`, `file_node_id`, `evidence_ref`, `inventory_rows`, `snapshot_for`.
- Produces:
  - `EXTRACTOR = "regex"`, `EXTRACTOR_VERSION = "1.0"`;
  - `@dataclass class BackendResult: symbols: list[dict]; nodes: list[Node]; edges: list[Edge]; report: dict; tx: list[dict]; jobs: dict; dead: list[dict]` (`tx`, `jobs` e `dead` li riempie il Task 12);
  - `extract_backend(snapshot: RepoSnapshot, repo_id: str, rows: list[dict]) -> BackendResult`: lavora su **tutti** i file Java del perimetro (invariante 7);
  - `write_backend(project_root: Path, results: list[BackendResult]) -> list[str]`: scrive `as-is/be/symbols.jsonl`, lo strato `backend`, `as-is/be/extraction-report.json`, poi `merge_layers`; aggiorna il manifest con `extractor_versions={"regex": "1.0"}`;
  - CLI `backend-extract <root> [--sdlc-local P] [--checkouts-dir D]`, exit 0 o 2.
- Riga di `symbols.jsonl`, ordinata per id: `{"id", "kind": "type"|"method", "name", "repo", "path", "line_start", "line_end", "signature", "modifiers"}`, con id `T:<fqn>` o `M:<fqn>#<nome>/<arità>`.
- Archi:
  - `CONTAINS`: `F→T` e `T→M`, `1.0`;
  - `CALLS` per livelli (DP17);
  - `READS`/`WRITES` `M→TBL` dai letterali SQL del corpo e dai `string_value` dei campi del tipo nominati nel corpo: `FROM`/`JOIN` → `READS`; `INSERT INTO`, `UPDATE`, `DELETE FROM`, `MERGE INTO` → `WRITES`; nome maiuscolo, senza schema, `DUAL` escluso; `0.9`;
  - `{call PKG.ROUTINE(…)}` o `BEGIN ? := PKG.ROUTINE(…)` → `CALLS M:PKG.ROUTINE`, `0.9`, con un nodo stub senza path;
  - `EXPOSES` `M→EP` per `@WebServlet`, `@RequestMapping`/`@GetMapping`/`@PostMapping`/`@PutMapping`/`@DeleteMapping`/`@PatchMapping` e `@Path`, `1.0`.
- Le tabelle si aggiungono come nodi stub `TBL:<NOME>` (kind `table`). La `evidence` di ogni arco punta alla riga della chiamata o del letterale.
- `extraction-report.json`: `{"engine": "regex", "engine_version": "1.0", "languages": {<lingua>: {"files": n, "fidelity": "symbols+calls" | "phase 2" | "phase 4" | "scheduling only" | "inventory only"}}, "skipped": [{"path", "reason"}], "calls": {"total": n, "by_confidence": {...}, "unresolved": n}}`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_call_resolution_tiers(git_repo_factory): ...
    # Static.m() 1.0; new T() -> M:T#<init>/0 1.0; this.m()/m() 0.9; campo con tipo dichiarato 0.9;
    # nome+arita' unico 0.6; 3 candidati -> 0.2 ciascuno; 6 candidati -> nessun arco, unresolved += 1
def test_reads_and_writes_from_literals_and_constants(git_repo_factory): ...
def test_stored_procedure_call_creates_a_stub_routine(git_repo_factory): ...
def test_exposes_from_annotations(git_repo_factory): ...
def test_every_symbol_has_a_graph_node(git_repo_factory, tmp_path): ...    # spec §8, completezza del grafo
def test_extract_reports_non_utf8_files(git_repo_factory): ...             # skipped: reason "non-utf8"
def test_backend_extract_cli_writes_and_validates(make_scan_project): ...
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): fase 3 deterministica — simboli e strato backend del grafo`

---

### Task 12: Confini di transazione, job, candidati dead code

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/backend.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_backend.py`

**Interfaces:**
- Consumes: Task 11.
- Produces (riempiti da `extract_backend`, scritti da `write_backend` sotto `as-is/be/`):
  - **`tx-boundaries.json`**: lista, ordinata per metodo, dei metodi che contengono `setAutoCommit(false)`, `.commit(` o `.rollback(`. Ogni voce è `{"method", "path", "begin_line" | null, "commit_lines", "rollback_lines", "writes", "reads", "calls", "single_transaction"}`; `single_transaction` è vero quando c'è un solo commit dopo l'apertura e nessun commit intermedio.
  - **`jobs.json`**: `{"jobs": [...], "entry_points": [...]}`.
    - Un job nasce da ogni riga non commentata di un file `crontab`: `{"id": "JOB:cron:<basename del comando>", "scheduler": "cron", "schedule": "<5 campi>", "command", "line", "source": "@<repo>/<path>", "script": "@<repo>/<path>" | null, "launches": [<fqn>]}`.
    - `script` si risolve con la regola dei due segmenti del Task 6.
    - `launches` elenca i FQCN di tipi del repo con un `main` citati nel testo **grezzo** dello script.
    - Un entry point è `{"type", "method": "M:<fqn>#main/1", "launched_by": [<job id>]}`.
  - Archi in più: `SCHEDULES JOB→F:script` `1.0`; `CALLS F:script→M:<fqn>#main/1` `0.9`; riflessione DP17 `0.5`. Nodo `JOB:…` di kind `job` con path del crontab e riga.
  - **`dead-code-candidates.csv`**: colonne `symbol,kind,path,static_referrers,statically_reachable_from,runtime_hits_90d,reflection_risk,reflection_evidence`, righe ordinate per simbolo (DP18). I campi lista sono separati da `;`. `reflection_evidence` porta i puntatori `<source_file>#L<n>` delle menzioni nei file di configurazione e del `Class.forName`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_tx_boundary_single_commit_with_writes(git_repo_factory): ...
def test_tx_boundary_flags_an_intermediate_commit(git_repo_factory): ...
def test_cron_job_launches_the_main_through_the_script(git_repo_factory): ...
def test_reflection_via_properties_reaches_the_class(git_repo_factory): ...
    # Class.forName(props.getProperty("k")) e "k=a.B" in .properties: arco 0.5; B candidato,
    # reachable_from = il main, reflection_risk "high"
def test_unresolvable_forname_gives_medium_risk(git_repo_factory): ...
def test_entry_points_and_strongly_reached_types_are_not_candidates(git_repo_factory): ...
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): transazioni, job e candidati dead code con evidenza`

---

### Task 13: Harness dei workflow e workflow `sdlc-asis-backend-rules.js`

**Files:**
- Create: `plugins/sdlc-suite/scripts/workflow-harness.mjs`, `plugins/sdlc-suite/workflows/sdlc-asis-backend-rules.js`
- Modify: `plugins/sdlc-suite/workflows/README.md` (riga nella tabella degli script)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_workflows.py`

**Interfaces:**
- Produces (harness, Node senza dipendenze):
  - `node workflow-harness.mjs check <file…>`: il primo `export const meta` diventa `const meta` e il corpo si compila con `new AsyncFunction("args","agent","parallel","pipeline","phase","log","budget","workflow", body)`, **senza eseguirlo**. Stampa `OK <file>` o `FAIL <file>: <messaggio>`; exit 1 se un file fallisce. `node --check` non basta: i workflow hanno `return` al livello più alto.
  - `node workflow-harness.mjs dry-run <file> --args <json> --responses <json>`: esegue il corpo con stub.
    - `responses` è `{"responses": [{"match": "<regex sull'etichetta>", "value": ...}]}`; vince la prima corrispondenza, altrimenti l'agente restituisce `null`.
    - `parallel` è `Promise.all` con `null` sui thunk che falliscono; `pipeline` è sequenziale per item e un'eccezione porta l'item a `null`.
    - `budget = {total: null, spent: () => 1234, remaining: () => Infinity}`.
    - Stampa su stdout il JSON del valore restituito.
- Produces (contratto del workflow, lo stesso che usa il Task 14):
  - **`args`** = `{"prompt_version": "1.0", "language": "it", "model": null, "slices": [{"slice", "payload_path", "payload_sha256", "sources": [...]}], "declared": [{"id", "statement", "slices": [...]}]}`. Se `model` non è `null`, lo script lo passa come `model` a ogni `agent()`.
  - **return** = `{"partial": true, "prompt_version", "rules": [{"slice", "statement", "given", "when", "then", "confidence", "citations": [{"source_file", "locator", "quote"}]}], "dropped": [{"slice", "statement", "reason"}], "verdicts": [{"slice", "claim_id", "verdict": "confirmed"|"refuted", "rationale", "citations": [...]}], "meta_run": {"slices", "failed", "extracted", "kept", "output_tokens"}}`, con `output_tokens = budget.spent()`.
  - Fasi `Extract` (un agente per slice, schema `RULES_SCHEMA` con `rules` e `verdicts`) e `Critique` (un agente per slice, schema `{reviews: [{index, keep, reason}]}`), collegate con `pipeline()`. Prompt in italiano. Il prompt di estrazione dice di leggere **solo** `payload_path` e di non aprire altri file; chiede `statement` in forma EARS (`WHEN … THE SYSTEM SHALL …`) nella lingua `language`, citazioni con i numeri di riga mostrati nel payload e una `quote` copiata alla lettera; elenca i claim dichiarati della slice da confermare o smentire, **solo** con citazioni. Un agente che restituisce `null` mette la slice in `meta_run.failed`.
- README: riga `| sdlc-asis-backend-rules.js | sdlc-asis-backend | ✅ creato (piano CONTEXT 02) |`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
NODE = shutil.which("node")
def _need_node():
    if NODE is None:
        if os.environ.get("CI"):
            pytest.fail("node is required in CI")
        pytest.skip("node not installed")
def test_all_workflows_compile(): ...                       # check su workflows/*.js -> rc 0, una riga OK per file
def test_harness_rejects_a_syntax_error(tmp_path): ...      # rc 1, "FAIL"
def test_backend_rules_dry_run_returns_partial_proposals(tmp_path): ...
    # 1 slice, extract -> 2 regole, critique tiene la 0 -> partial True, len(rules)==1, len(dropped)==1, output_tokens 1234
def test_backend_rules_survives_a_dead_agent(tmp_path): ...  # extract null -> meta_run.failed == [slice], nessuna eccezione
def test_backend_rules_passes_the_model_override(tmp_path): ...  # args.model "sonnet" -> lo stub registra opts.model
def test_backend_rules_does_no_io(): ...                    # nessun "require(", "import ", "fs." nel testo dello script
```

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica (`python -m pytest …/test_ctx_workflows.py -q`).
- [ ] **Step 5: Commit** — `feat(workflows): harness di compilazione e dry-run, workflow delle regole backend`

---

### Task 14: Ponte LLM della fase 3 — `backend-prepare`, `backend-ingest`, render delle regole

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/bridge.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/__main__.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_bridge.py`

**Interfaces:**
- Consumes:
  - `egress.build_payload`, `egress.redact`;
  - `slices.scope_intersects` e `slice-selection.json`;
  - `inventory.jsonl`, `be/jobs.json`;
  - `writer.*`, `spans.*`, `snapshot_for`;
  - il contratto del Task 13.
- Produces:
  - `PROMPT_NAME = "backend-rules"`, `PROMPT_VERSION = "1.0"`, `WORK_DIR = "as-is/.work/backend"`;
  - `prepare(project_root, *, slices: list[str] | None = None, sdlc_local=None, checkouts_dir=None, now=None) -> Path`, che restituisce il path di `args.json`:
    - le slice vengono da `slices` o da `slice-selection.json`; restano solo quelle con file Java, le altre finiscono in `args.json` sotto `"skipped"` con il motivo;
    - per ogni slice: i file Java (ruolo `code`) più i file di schedulazione dei job di `be/jobs.json` che lanciano un tipo della slice;
    - payload in `<WORK_DIR>/<slice con ":" e "/" sostituiti da "_">.payload.md`;
    - `declared` filtrato come in DP20;
    - `estimates` per slice, con la stessa formula del Task 7;
  - `@dataclass class IngestResult: proposals_path: Path; created: int; revised: int; rejected: list[tuple[str, str]]`, dove `rejected` sono coppie (descrizione, motivo);
  - `ingest(project_root, result_path: Path, *, sdlc_local=None, checkouts_dir=None, now=None) -> IngestResult`:
    - legge il risultato del workflow e `<WORK_DIR>/args.json`;
    - verifica ogni citazione come in DP20;
    - una regola valida diventa una proposta `create` di un claim `{kind: design-recovery, status: inferred, statement, behavior: {given, when, then}, scope: {repos: [repo], modules: [modulo]}, evidence}`, con id `next_claim_id(…, area)`, dove `area` è l'ultimo segmento del modulo in maiuscolo con i soli caratteri `A-Z0-9`, al massimo 12;
    - i fatti hanno `extractor="regex+llm"`, `extractor_version="1.0"`, `method="static-read"`, `confidence` = quella del modello limitata a [0,1] e arrotondata a 2 decimali, `human_verified=False`;
    - i verdetti diventano proposte `revise`, e su uno stesso claim `refuted` vince;
    - scrive `<WORK_DIR>/proposals.json` con `phase="backend"` e una riga in `as-is/cost-log.jsonl`: `{"at", "phase": "backend", "slices", "estimated_tokens_in", "estimated_tokens_out", "output_tokens"}`;
  - `render_rules(project_root) -> int`: `as-is/be/rules.jsonl` con i claim last-rev `kind: design-recovery` che hanno `behavior.given`, ordinati per id; aggiorna `card_hashes["as-is/be/rules.jsonl"]` con `card_hash` e `prompt_versions={"backend-rules": "1.0"}`;
  - CLI:
    - `backend-prepare <root> [--slices ID,ID] [--sdlc-local P] [--checkouts-dir D]` stampa il path di `args.json`, la stima e le slice saltate; exit 0, oppure 2 se manca la selezione o il checkout, oppure 1 se `EgressBlocked`;
    - `backend-ingest <root> --result PATH` esce con 0 (1 se ogni regola è scartata);
    - `apply` con `phase == "backend"` chiama `render_rules` dopo aver scritto.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
def test_prepare_builds_payloads_for_java_slices_only(make_backend_project): ...
def test_prepare_payload_has_no_personal_data_and_logs(make_backend_project): ...
def test_prepare_adds_the_scheduler_files_of_launched_jobs(make_backend_project): ...
def test_prepare_filters_declared_claims(make_backend_project): ...
    # criticality, gap e solo-tables esclusi; topic risk con moduli intersecanti incluso
def test_args_match_the_workflow_contract(make_backend_project): ...        # chiavi esatte del Task 13
def test_ingest_turns_a_valid_rule_into_a_create_proposal(make_backend_project): ...
def test_ingest_rejects_each_bad_citation_with_reason(make_backend_project): ...
    # file fuori slice | locator oltre EOF | locator malformato | quote assente | nessuna citazione valida | claim non inviato
def test_quote_matches_across_placeholder_numbering(make_backend_project): ...
def test_conflicting_verdicts_refuted_wins_with_both_fact_sets(make_backend_project): ...
def test_apply_then_render_rules_and_card_hash(make_backend_project): ...   # validate OK, rules.jsonl ordinato, card_hash coerente
```

`make_backend_project` = `make_scan_project` dopo `scan`, `apply` di tutto, `select` di una slice e `backend-extract`. Il repo contiene un file Java con un'email costante e un `crontab` con il suo script.

- [ ] **Step 2-4:** fai fallire i test, implementa, verifica.
- [ ] **Step 5: Commit** — `feat(sdlc-asis): ponte LLM della fase 3 con citazioni verificate`

---

### Task 15: Le skill `sdlc-asis-scan` e `sdlc-asis-backend`

**Files:**
- Create: `plugins/sdlc-suite/skills/sdlc-asis-scan/SKILL.md`, `plugins/sdlc-suite/skills/sdlc-asis-backend/SKILL.md`
- Modify: `plugins/sdlc-suite/scripts/inject-asis-common.py` (`SKILLS` a 14, testi «12» → «14»), `plugins/sdlc-suite/scripts/tests/context/ctx_helpers.py` (`SKILLS` a 14, più `ASIS_SKILLS = ("sdlc-asis-backend", "sdlc-asis-scan")`)
- Modify: i test di `tests/context/` che contano 12 skill
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_asis_skills.py`

**Interfaces:**
- Consumes: i sottocomandi di `sdlc-asis.py` (Task 3, 4, 8, 11, 14) e il workflow del Task 13.
- Contenuto obbligato di ciascuna `SKILL.md` (italiano, meno di 400 righe):
  - **frontmatter**: `name` = nome della cartella; `description` con trigger **stretti**, comprese le stringhe `/sdlc-asis-scan` o `/sdlc-asis-backend` e «fase 1 as-is» o «fase 3 as-is», più la frase «normalmente la invoca `sdlc-conductor`» (§7);
  - **sezioni, in quest'ordine**:
    - `## Risoluzione Path`: `SDLC_CFG` come nelle altre skill;
    - `## Contesto as-is`: iniettato da `inject-asis-common.py`, mai a mano;
    - `## Modalità di orchestrazione`: per scan, «nessuna: fase deterministica, zero LLM»; per backend, cascata `classic|deep` come nelle skill esistenti, con fallback rumoroso;
    - `## Prerequisiti`;
    - `## Passi`;
    - `## Gate`;
    - `## Regole fondamentali`.
  - **Passi di `sdlc-asis-scan`**:
    1. `validate`;
    2. `repos`, e per ogni repo non `ok` propone `git clone --no-checkout <url> <checkout>` o `git -C <checkout> fetch`, su conferma;
    3. `scan`;
    4. mostra le sezioni Ranking A, Ranking B, Divergence e Proposed verdicts di `slice-plan.md`;
    5. ⏸ `AskUserQuestion` sui verdetti → `apply --proposals as-is/.work/scan/proposals.json --by <nome> --accept …`;
    6. di nuovo `scan`;
    7. ⏸ `AskUserQuestion` «quali slice», con la divergenza sotto gli occhi → `select`;
    8. `validate`;
    9. propone il commit della sola cartella `as-is/` nel `project_repo`.
  - **Passi di `sdlc-asis-backend`**:
    1. `validate`;
    2. `backend-extract` (su tutto il perimetro: si dice esplicitamente che non è limitato alle slice);
    3. `backend-prepare`;
    4. mostra la stima di costo, ⏸ conferma;
    5. in `deep`, Workflow tool con `scriptPath: ${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js` e `args` = il contenuto di `args.json`; in `classic`, il main loop legge **un payload alla volta** e produce lo stesso JSON;
    6. salva il risultato in `as-is/.work/backend/result.json`;
    7. `backend-ingest`;
    8. ⏸ `AskUserQuestion` sulle proposte (regole create, scarti con motivo, verdetti) → `apply`;
    9. `validate`;
    10. costo stimato contro costo effettivo, da `cost-log.jsonl`;
    11. propone il commit di `as-is/`.
  - **Regole fondamentali, frasi che il test cerca**:
    - «mai leggere i sorgenti del cliente nel passo LLM: solo i payload»;
    - «mai scrivere nei checkout né nei repo di codice»;
    - «il ledger si scrive solo con `apply`»;
    - «nessun dato letto da un DB o da un file di dati entra in un prompt».
- `inject-asis-common.py` (lanciato **senza** `--replace`) stampa `INIETTATO` per le 2 skill nuove; poi `--check` stampa 14 `INVARIATO`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_frontmatter_and_narrow_triggers(skill_text, name): ...
@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_cited_commands_exist(skill_text, name): ...
    # ogni "sdlc-asis.py <cmd>" dei blocchi ```bash e' fra le scelte del parser di __main__
@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_sections_in_order_and_rules(skill_text, name): ...
def test_backend_skill_names_an_existing_workflow(skill_text): ...
def test_gates_use_askuserquestion_before_apply_and_select(skill_text): ...
def test_inject_check_reports_14_unchanged(): ...
```

- [ ] **Step 2-4:** fai fallire i test, scrivi le due skill, esegui `python plugins/sdlc-suite/scripts/inject-asis-common.py` e poi `--check`, verifica (suite intera).
- [ ] **Step 5: Commit** — `feat(skills): sdlc-asis-scan e sdlc-asis-backend`

---

### Task 16: Golden deterministico della fase 1 e della fase 3 sul codebase demo

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py`, `…/expected/golden/phase1/**`, `…/expected/golden/phase3/**`, `…/expected/golden/REVIEW.md`
- Modify: `plugins/sdlc-suite/scripts/tests/context/conftest.py` (fixture di sessione `pilot_run`), `…/examples/ordini-fatturazione-brownfield/README.md` (sezione Golden)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_pilot_golden.py`

**Interfaces:**
- Consumes: `build_demo.build`, la CLI `sdlc-asis.py` (sottoprocesso, R19).
- Produces:
  - `regen_golden.py <out_dir>` esegue, ognuno come sottoprocesso di `sdlc-asis.py`:
    1. build del demo in una cartella temporanea;
    2. `scan`, e copia di `.work/scan/proposals.json`;
    3. `apply --accept all --by golden --date 2026-12-01`;
    4. di nuovo `scan`;
    5. `select --slices of-legacy:it.demo.of.ordini,of-legacy:it.demo.of.fatturazione,of-legacy:it.demo.of.batch,of-legacy:it.demo.of.export --ranking B --by golden --date 2026-12-01`;
    6. `backend-extract`;
    7. copia dei file golden in `<out_dir>`, per default `expected/golden`.
  - Contenuto del golden:
    - `phase1/` = `inventory.jsonl`, `graph/layers/scan.{nodes,edges}.csv`, `scan/of-legacy/<pin>-1.0.tsv`, `slice-plan.md` (quella del secondo scan), `proposals.json` (quella del primo scan);
    - `phase3/` = `be/symbols.jsonl`, `be/tx-boundaries.json`, `be/jobs.json`, `be/dead-code-candidates.csv`, `be/extraction-report.json`, `graph/layers/backend.{nodes,edges}.csv`, `graph/nodes.csv`, `graph/edges.csv`.
  - `REVIEW.md` = una tabella `| File | Status | Reviewer | Date | Notes |` con ogni riga a `pending-human-review`.
  - Fixture `pilot_run`, con scope di sessione: esegue in `tmp_path_factory` la stessa sequenza di `regen_golden` e restituisce `(out_dir, of_specs)`.

- [ ] **Step 1: Scrivi i test che falliscono**

```python
@pytest.mark.parametrize("rel", GOLDEN_FILES)
def test_golden_matches_a_fresh_run(pilot_run, rel): ...
    # byte per byte; in caso di differenza il messaggio stampa la prima riga diversa e
    # "python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py"
def test_churn_hot_spot_is_fatturazione(pilot_run): ...    # tsv: fatturazione 40, ordini 3
def test_discovery_traps_t_disc_01_02(pilot_run): ...       # proposals: AS-ARCH-001 refuted, AS-ARCH-002 confirmed
def test_ordini_moves_up_in_ranking_b(pilot_run): ...       # delta rank di it.demo.of.ordini > 0
def test_reflection_trap_t_be_02(pilot_run): ...            # LegacyCsvFormatter candidato, reflection_risk high, raggiunto via riflessione da EsportaFattureJob#main/1
def test_transaction_trap_t_be_07(pilot_run): ...           # emettiFattura: writes FATTURE, RIGHE_FATTURA, ORDINI; calls PKG_FATTURAZIONE.CALCOLA_SCONTO; single_transaction
def test_schedule_trap_t_bat_01(pilot_run): ...             # JOB:cron:run-export.sh, "0 23 * * 1-5", launches EsportaFattureJob
def test_graph_is_complete(pilot_run): ...                  # ogni simbolo ha un nodo; dangling_targets == []
def test_pilot_project_validates(pilot_run): ...            # validate -> OK, exit 0
def test_demo_common_payload_redacts_hidden_bcc(pilot_run): ...
    # backend-prepare --slices of-legacy:it.demo.of.common: il payload non contiene l'email di T-BE-09, contiene "‹EMAIL#1›"
```

- [ ] **Step 2-4:** fai fallire i test, scrivi `regen_golden.py`, genera il golden, **leggilo** (non congelare alla cieca: ogni file deve dire ciò che le trappole attendono), verifica.
- [ ] **Step 5: Commit** — `test(dataset): golden deterministico delle fasi 1 e 3 sul demo`

---

### Task 17: Pilota con il modello sul demo e confronto con le trappole (orchestratore)

Lo esegue l'orchestratore: il Workflow tool sta nel main loop.

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/golden.py`, `…/expected/golden/phase3-llm/{rules.candidate.jsonl,compare-report.md}`
- Modify: `…/expected/golden/REVIEW.md`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_golden.py`

**Interfaces:**
- Produces:
  - `@dataclass class CompareReport: hits: list[tuple[str, str]]; misses: list[str]; unlisted: list[str]`, con `hits` come coppie (id della trappola, id del claim);
  - `compare_rules(traps: list[dict], rules: list[dict], *, dataset_root: Path) -> CompareReport`. Una trappola di `phase: 3` con `expect.kind ∈ {business-rule, state-machine, transaction-boundary, failure-mode}` è colpita da una regola che cita lo stesso file (`code/<x>` ↔ `@of-legacy/<x>`) con un intervallo di righe che si sovrappone allo span di `re.search(pattern, testo, re.M)` nel file. Una regola che non colpisce nessuna trappola è `unlisted`.
  - `render_compare(report) -> str`: markdown con recall sulle trappole e la lista `unlisted — needs human verdict`.

- [ ] **Step 1: Test sintetici di `compare_rules`**: colpo per sovrapposizione, mancato, regola fuori dalle trappole → `unlisted`, file diverso → nessun colpo. Fai fallire, implementa, verifica, poi committa come `feat(sdlc-asis): confronto delle regole estratte con le trappole`.
- [ ] **Step 2: Run reale.** Build del demo in una cartella temporanea, poi la stessa sequenza di `regen_golden` fino a `backend-extract`, poi `backend-prepare`. Invoca il Workflow tool con `scriptPath` = `plugins/sdlc-suite/workflows/sdlc-asis-backend-rules.js` e `args` = `args.json` con `"model": "sonnet"` (richiesta dell'utente: non spendere troppo). Salva il risultato, poi `backend-ingest`, `apply --accept all --by pilot`, `validate` (atteso `OK`).
- [ ] **Step 3: Confronto.** Copia `as-is/be/rules.jsonl` in `phase3-llm/rules.candidate.jsonl`, scrivi `compare-report.md` con `compare_rules`, e aggiorna `REVIEW.md` riportando per la fase 3 LLM recall, `unlisted`, costo stimato contro effettivo e lo stato `pending-human-review`. Se la recall sulle trappole è sotto 4 su 6 (T-BE-03, 04, 05, 06, 07, 08), registra la causa nel report invece di ritoccare i prompt alla cieca.
- [ ] **Step 4: Commit** — `test(dataset): pilota della fase 3 con il modello, candidati e confronto con le trappole`

---

### Task 18: Documenti — spec, indice, README del dataset

**Files:**
- Modify: `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md`, `docs/superpowers/plans/2026-12-19-context-00-indice.md`

- [ ] **Step 1: Spec, solo dove era incompleta o è cambiata.**
  - §4.1, grafo: `rel` guadagna `IMPORTS`; la colonna `evidence` di un arco è un puntatore `<source_file>#L<n>`; i nodi hanno la grammatica di DP15.
  - §4.1, fatti: `source_file` ammette `@<repo>/<path>` per il codice (DP8).
  - §4.1, `inventory.jsonl`: è la fotografia per pin; le misure citabili stanno in `as-is/scan/` (DP10).
  - §4.2, tabella delle fasi: le uscite della fase 3 stanno sotto `be/`.
  - Riga in testa: `Rev. 4.1 2026-12-2x: allineamenti dal piano 02 (DP8, DP10, DP15)`.
- [ ] **Step 2: Indice.** Piano 02 → «eseguito il <data> (`<primo>..<ultimo>`, <n> test)», con il link al file. Il punto «const-schema.json in 8 skill» della revisione finale del piano 01 passa al piano 03.
- [ ] **Step 3: Commit** — `docs(context): piano 02 eseguito, spec allineata alle decisioni del pilota`

---

## Note per l'esecuzione (orchestratore)

- **Replica su `claude-flow` dopo ogni task approvato:** `bash ~/Documents/handoff-scripts/2026-12-19/mirror_commit.sh <sha_MP>`. I documenti passano da `neutralize_client.py`. La riga del README dei workflow va riportata a mano (vedi Global Constraints).
- **Push.** L'utente ha autorizzato, il 2026-12-21, commit e push in autonomia per questo piano: push di entrambi i branch `feat/context-phase` a fine piano, dopo la revisione finale, senza aprire PR.
- **Sottoagenti tutti su Sonnet**, revisione finale compresa (R4).
- **Registro:** `.superpowers/sdd/2026-12-21-context-02-pilota/progress.md`, con lo stesso formato del piano 01.
