# Decisioni e ruling vincolanti per i piani 03-07

> Fase CONTEXT · piano 02b, ruling R88 · 2026-12-22.
> Estratto versionato di ciò che i registri dei piani tengono in locale (`.superpowers/`, non nel repo). Una riga per voce: **id · regola · dove vive**. Accompagna la [guida d'ingresso](context-guida-ingresso.md) e non sostituisce la [spec](specs/2026-09-15-brownfield-asis-design.md), il [documento dei contratti](specs/2026-12-22-context-contratti.md) né i piani.

## Come si legge

- **`DP<n>`** è una *decisione di piano*, dichiarata nel piano stesso (tabelle «Decisioni di piano» dei piani [01](plans/2026-12-19-context-01-base.md), [02](plans/2026-12-21-context-02-pilota.md) e [02b](plans/2026-12-22-context-02b-preludio-parallelo.md)): sono già nel repo. **`R<n>`** è un *ruling* del controllore, preso durante l'esecuzione di un piano per sciogliere un punto che il piano lasciava aperto o sbagliava. Un ruling lega i piani seguenti quanto una decisione, ma sta solo nel registro, e per questo è qui.
- Entrano le voci che **vincolano ancora** il lavoro dei piani 03-07. Restano fuori l'ordine di esecuzione, i ritocchi a un test e ciò che il codice ha già assorbito senza lasciare una regola.
- **Piani 01 e 02b**: dal registro originale. **Piano 02**: il registro non esiste più, quindi ogni riga riporta ciò che dice il codice (intestazione di modulo, commento o test) che cita il numero, e nient'altro. Il resto lo dice la spec Rev. 4.1; dove il codice non basta, la riga lo dichiara.
- **Numerazione (R87).** Da piano 03 in poi decisioni e ruling si qualificano con il piano: `DP<piano>-<n>` e `R<piano>-<n>` (`DP04d-1`, `R04d-3`; il piano 03 usa `DP03-1`). I numeri qui sotto non cambiano; una citazione di un altro piano lo nomina se è ambigua («DP26 del piano 02b»). Regola nei [contratti](specs/2026-12-22-context-contratti.md) §8.
- I ruling dei piani 03-07 che legano i piani seguenti si aggiungono a questo file, in una sezione per piano, nello stesso commit che li prende. Ogni corsia tocca **solo la sezione del proprio piano** (contratti §6); le sezioni dei piani 01-02b sono della corsia A.

## 1. Processo (valgono per tutti i piani)

| Id | Regola | Dove vive |
|---|---|---|
| R87 | Numerazione per piano, vedi sopra | contratti §8; guida §3 e §4 |
| R88 | Questo estratto esiste perché i registri non sono nel repo | questo file |
| R89 | Il mirror su `claude-flow` copre ogni file sotto `docs/superpowers/`, guida ed estratto compresi, passando dal neutralizzatore dei nomi di cliente: nei documenti non si scrive nessun nome di cliente | processo della corsia A (`mirror_commit.sh`, fuori dal repo); guida §5 e §6 |
| R4 | Ogni sottoagente, revisione finale compresa, gira su Sonnet (preferenza di Davide, per velocità e contenimento della spesa) | processo; guida §3 |
| R5 | La replica su `claude-flow` la fa il controllore, dopo che la revisione del task è passata, copiando i file secondo la mappatura e con lo stesso messaggio | guida §6; contratti §8 |
| Sicurezza (incidente del Task 2 del piano 01) | Mai eseguire `dualize-paths.py`, `inject-orchestration.py --replace`, `sync-installed.sh --apply`: scrivono fuori dal repo o fanno regredire le skill. `claude-flow` lo replica solo il controllore | guida §5 |
| Global Constraints del piano 01, ancora generali | `.sdlc-local.json` piatto, leggibile con `grep -oP` (niente chiavi annidate, niente `jq`); nomi tecnici invariati (`as-is/`, `as-is/discovery/`, `discovery{}`, `discovery_mode`, prefisso `sdlc-asis-`); nessuna modifica a `solaria-agents/union-agents/`, `solaria-agents/agents/` né agli schemi del contratto AFU | `sdlc_asis/config.py`; guida §5 |

## 2. Piano 01 (dal registro originale)

| Id | Regola | Dove vive |
|---|---|---|
| R3, R11 | I fatti che ancorano un documento di `as-is/discovery/authorizations/` usano `method: stakeholder-declared`, `extractor: interview`, `confidence: 0.9`. Per `stakeholder-declared` la mappa chiusa delle confidence è `{0.9, 0.7, 0.5, 0.3}`: l'esempio di intervista della spec con `0.6` è stato corretto, vale la regola. Vincola il piano 03 | `templates/asis/evidence.schema.json`; fixture del demo (`examples/ordini-fatturazione-brownfield/specs/as-is/`) |
| R12 | `scope: {}` resta valido su un claim `declared`: un claim `gap` (domanda centrale senza risposta) può non avere artefatto a cui puntare | `templates/asis/claim.schema.json` |
| R13 | Ogni pattern ancorato degli schemi finisce con `$(?!\n)` (in Python `$` combacia prima di un a capo finale: un id `AS-X-001\n` sfuggirebbe alla proiezione dell'ultima revisione); le cifre sono `[0-9]`, mai `\d` | tutti gli schemi di `templates/asis/`; `test_asis_claim_evidence_schema.py`, `test_asis_landscape_manifest_schema.py`, `test_asis_phases.py` |
| R14 | L'abbinamento è a doppio senso: `extractor: interview` ⇔ `method: stakeholder-declared`, `extractor: legacy-doc` ⇔ `method: legacy-doc`. `census` resta libero | `templates/asis/evidence.schema.json`; `test_asis_claim_evidence_schema.py` |
| R15, R20 | `landscape.yaml` si legge con una sottoclasse di `yaml.SafeLoader` che risolve in modo implicito solo booleani e null: ogni altro scalare resta stringa (date e pin compresi). Un tag esplicito (`!!int`, `!!timestamp`) dà una violazione YAML, mai un traceback; un campo che non si codifica in UTF-8 (surrogato isolato) è una violazione `SCHEMA` | `rules._LandscapeLoader`; `writer.py` lo riusa; un campo numerico aggiunto a `landscape.yaml` va tipizzato nel loader |
| R16, R17 | `ledger.read_jsonl` riporta come errore `(riga, messaggio)` ogni riga che non è JSON standard (`NaN`, `Infinity`, interi enormi) e non solleva; solleva ancora `UnicodeDecodeError` e `FileNotFoundError` per un file non UTF-8 o assente, e il validatore li converte in violazioni `JSON` e `MISSING_FILE`, mai in un traceback. Un `rev` float intero (`2.0`) si ordina come `2` e `revision_errors` lo segnala | `ledger.py`; `test_asis_spans_ledger.py` |
| (senza numero, Task 9 del piano 01) | Il `source_file` di un fatto si risolve contro la radice del progetto, e un percorso che ne esce (assoluto, lettera di unità, UNC, `..`) è una violazione `SPAN_FILE_MISSING`, mai letto. Gli span si hashano con `spans.span_sha256` (normalizza), mai con `span_text` su testo grezzo | `rules.py`; `spans.py` |
| R18 | Un file vuoto ha 0 righe: nessun locator è nel range (corregge la lettura letterale di DP2) | `spans.py` |
| R19 | Nessun launcher aggiunge percorsi oltre la propria cartella `scripts/` (`sys.path.insert(0, <cartella>)`). I test di CLI lanciano `[sys.executable, LAUNCHER, ...]` **senza `-I`**, da una cartella temporanea, con `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` tolti dall'ambiente: l'interprete locale ignora già `PYTHONPATH` per il suo `._pth` ma tiene il *user site*, dove sta PyYAML, e `-I` lo nasconderebbe. Vale anche per `build_demo.py` e per ogni comando documentato | `ctx_helpers.clean_env`; `scripts/sdlc-asis.py`; `regen_golden.py`; `post_phase3.py`; `test_ctx_asis_skills.py` |
| R21 | `PKG_FATTURAZIONE.CALCOLA_SCONTO` conta solo `STATO='EV'` di proposito: è la trappola «golden master» T-DB-06, un candidato difetto che l'esperto decide («comportamento voluto» o «difetto, preservare e flaggare», spec §4.2). Rimando: la stessa scelta la chiede la spec per ogni scenario di parity della fase 7 (§4.2, «Golden master e bug canonizzati»; piano 04e) | `expected/traps.yaml` (T-DB-06); `code/db/plsql/pkg_fatturazione.sql` (demo congelato) |

## 3. Piano 02 (dal codice: il registro non esiste più)

Le righe `R` riportano ciò che dice il codice che cita il numero. Le righe `DP` sono già nei piani; qui si dice solo dove il codice le cita.

**Filtro egress**

| Id | Che cosa dice il codice | Citato da |
|---|---|---|
| R40 | `SECRET` è: chiave AWS, blocco di chiave privata, JWT, e il solo **valore** di un'assegnazione `<chiave> <:\|=\|:=\|+=> <valore>` dove la chiave contiene `password`, `passwd`, `pwd`, `secret`, `token` o `api_key` in qualunque maiuscolo/minuscolo | `egress.py`; `test_asis_egress.py` |
| R41 | Un blocco di dati scritto nel codice entra solo come forma: una tupla `INSERT … VALUES (…)`, in qualunque linguaggio, diventa `‹VALUES›` se contiene una stringa tra apici di almeno 4 caratteri o un numero di almeno 5 cifre (invariante 3, punto c) | `egress.py`; `test_asis_egress.py` |
| R42 | Nomi di file, sovrapposizioni, segnaposto e linguaggi per sorgente (l'intestazione di `egress.py` lo cita con R40 e R41; il codice non ne dice di più) | `egress.py`; `test_asis_egress.py` (sezione «R42») |
| R47 | Una tupla letta in due modi (apici raddoppiati, e anche apici con backslash) non lascia fuori nessun carattere di nessuna delle due letture: se la chiudono in punti diversi si segue la lista da entrambi i lati e si forma la chiusura più lunga | `egress.py`; `test_asis_egress.py` |
| R51, R51b | L'estensione di uno span si ferma all'istruzione successiva; un letterale conta in una qualunque delle due letture; uno span che inghiotte la parola `INSERT` e finisce prima di `VALUES` lascia comunque formare le tuple che seguono | `test_asis_egress.py` |
| R60 | Un file con estensione dati (`.csv`, `.tsv`, `.dat`, `.dsv`) non entra mai nel corpo di un payload, qualunque ne sia il ruolo: diventa `‹VALUES›` sulla prima riga e righe vuote dopo (stesso numero di righe). Dietro il formatore, `build_payload` rilegge ogni sorgente redatta e blocca il payload se una tupla contiene ancora un letterale di dato | `egress._DATA_EXTENSIONS`; `test_asis_egress.py` |
| R62 | Limite noto, da chiudere nel piano 04: in un testo con escape a backslash e più istruzioni, una tupla che la lettura standard chiude dentro l'istruzione successiva lascia in chiaro il resto di quella (circa il 6% su un fuzz di letterali avversari, nessun caso su corpora realistici) | `egress.py` (intestazione); spec §4.1 invariante 3 |
| DP16 | Insieme chiuso di rilevatori: `EMAIL`, `IBAN` (forma, senza checksum), `CF`, `CARD` (13-19 cifre, Luhn), `PHONE`, `SECRET`, `VALUES`. Le forme sono larghe di proposito: un falso positivo costa un segnaposto, un falso negativo costa una fuga | `egress.py` |

**Ponte LLM e scrittura del ledger**

| Id | Che cosa dice il codice | Citato da |
|---|---|---|
| DP19 | Il ledger si scrive solo con `apply` su un file di proposte | `writer.py` |
| DP20 | Il modello legge payload e nient'altro; ogni citazione del risultato si verifica contro la sorgente | `bridge.py`; `bridge_common.py` |
| R22 | `args.json` porta due chiavi oltre il contratto del workflow, `skipped` e `estimates`; il workflow le ignora | `bridge.py`; `test_asis_bridge.py`; `test_ctx_workflows.py` |
| R25 | I caratteri della stima dei costi sono quelli delle sorgenti **prima** della redazione | `bridge.py` |
| R53 | `payload_path` in `args.json` è **assoluto**: i sottoagenti del workflow non girano nella radice del progetto | `bridge.py`; `test_asis_bridge.py` |
| R23 | `declared_by` precede `criticality` nell'ordine delle chiavi di un claim, come nel ledger del demo | `writer.CLAIM_KEY_ORDER`; `test_asis_writer.py` |
| R24 | `claims_sha256` di un file di proposte è l'hash del testo normalizzato di `claims.jsonl` | `writer.ledger_sha256` |
| DP21 | I golden deterministici si confrontano byte per byte; le regole del modello sono un insieme candidato, e una regola che non corrisponde a nessuna trappola è «non elencata», non un falso positivo | `golden.py` |

**Fase 1, scan e slice**

| Id | Che cosa dice il codice | Citato da |
|---|---|---|
| DP9, R28, R39 | Il codice si legge al commit pin dagli oggetti git, mai dall'albero di lavoro; un clone shallow è rifiutato; da un clone parziale non si scarica mai un blob mancante: lo si riporta mancante; il chiamante agisce su `RepoError.kind`, mai sul messaggio | `repos.py`; `test_asis_repos.py` |
| DP10 | `inventory.jsonl` è una fotografia riscritta intera da ogni scan, non un log; le misure per pin sono file immutabili | `inventory.py`; `slices.py` |
| DP11, R30a | La slice è il modulo (il package Java, altrimenti la cartella); la regola sul nome che decide il `role` non vale per i linguaggi di programmazione, che restano `code` ovunque stiano | `inventory.py`; `test_asis_inventory.py` |
| DP12, DP13, DP14 | Percentile a rango medio in `Fraction` (mai float); criticità di una slice = la più alta dichiarata su di essa, qualunque sia lo status del claim; i verdetti proposti riguardano i claim dichiarati con criticità 3 | `slices.py` |
| R33 | `contaminated: [*]` (la grafia della spec, che in YAML sarebbe un alias) si legge come `["*"]`; ogni altra riga è lasciata com'è | `slices._quote_literal_star` |
| R34 | La regola della sessione contaminata considera anche `scope.repos`, non solo `scope.modules`: chi ha visto la misura di un intero repo non può essere cieco su un claim che lo riguarda | `slices._claim_areas` |
| R36 | Si leggono solo i repo con `access: granted` **e** un commit pin; gli altri il piano di slice li dichiara non letti | `skills/sdlc-asis-scan/SKILL.md`; `skills/sdlc-asis-backend/SKILL.md` |
| R31, R32a, R32b | Il nome pienamente qualificato di un tipo del repo usato in linea nel codice Java è una dipendenza di compilazione forte come un import (1.0), anche dentro un scriptlet JSP (compilato: R32b). Un percorso su una riga interamente commentata (`#`) di un file `shell` o `crontab` è una menzione, mai un arco forte (R32a) | `importgraph.py` |
| R29 | I test costruiscono **un** repo per modulo di test, perché una chiamata a git costa circa 0,4 s | `tests/sdlc_asis/conftest.py` (`make_backend_project`); `test_asis_backend.py`, `test_asis_bridge.py`, `test_asis_graph.py`, `test_asis_inventory.py` |
| DP15 | Il grafo vive a strati: ogni fase scrive solo il proprio strato, e `graph/nodes.csv`/`edges.csv` sono il render dell'unione | `graph.py`; `backend.py`; `backend_jobs.py` |
| DP4, DP8 | `asis_repos` di `.sdlc-local.json`, se c'è, deve coincidere con i repo di `perimeter.repos` (`REPO_SET_DIVERGENCE`); un fatto sul codice ha `source_file = @<repo>/<path>` | `rules.py`; `spans.py` |
| DP1, DP2 | L'id di un fatto deriva dall'ancora, quindi è stabile attraverso i refresh; lo span è il testo normalizzato con **un** a capo finale tolto, spezzato su `\n` | `spans.py`; `egress.py` |

**Fase 3, backend**

| Id | Che cosa dice il codice | Citato da |
|---|---|---|
| DP17 | Motore deterministico a espressioni regolari, tarato sulla recall; le chiamate si risolvono a livelli di `confidence` | `java.py`; `backend.py`; `backend_calls.py`; `backend_sql.py`; `backend_jobs.py`; `backend_reflection.py` |
| DP18 | I candidati di codice morto portano colonne di evidenza e la decisione resta umana | `backend_dead.py`; `backend_reflection.py` |
| R44, R50 | Un arco `IMPLEMENTS` da tipo a supertipo per ogni `extends`/`implements` fra tipi del repo, interfacce comprese (1.0) | `backend.py` |
| R48 | Le routine di database hanno id `M:<PACKAGE>.<ROUTINE>` oppure `M:<ROUTINE>`, in maiuscolo e senza arità | `graph.py`; `backend_sql.py`; `test_asis_backend.py` |
| R49 | Il codice di inizializzatori di campo e blocchi di inizializzazione non appartiene a nessun metodo: i suoi `CALLS`, `READS` e `WRITES` partono dal nodo del tipo `T:<fqn>`; l'inizializzatore di una costante stringa non è SQL letto lì, lo legge il metodo che nomina la costante | `backend.py`; `backend_dead.py` |
| R52 | Emenda DP18 e R50: nella raggiungibilità larga del codice morto il dispatch di interfaccia è un passo debole, come un arco a 0.5 | `backend_dead.py`; `test_asis_backend.py` |

## 4. Piano 02b (dal registro originale)

| Id | Regola | Dove vive |
|---|---|---|
| R63 | `--help`, usage, `metavar` e gli errori di no-arg e scelta sbagliata dei comandi esistenti restano identici byte per byte (vincolo del 02b, che era un refactor): `__main__` tiene una tupla congelata `_HELP_ORDER` degli otto comandi storici e `cli_registry.arrange` mette prima quelli, poi i nuovi in ordine di scoperta e registrazione; la `metavar` si costruisce dai nomi registrati | `__main__._HELP_ORDER`; `cli_registry.arrange`; `test_asis_cli_registry.py` |
| R64 | `discover()` salta `cli_registry` e richiede `register` a ogni altro modulo `cli_*` (altrimenti `RegistryError` che lo nomina). Gli helper comuni stanno in `cliutil.py`, che non combacia con `cli_*`; un `cli_*` non importa mai `__main__` (rieseguirebbe sotto `python -m`) | `cli_registry.py`; `cliutil.py` |
| R65 | Un renderer restituisce i percorsi relativi che ha scritto; `cli_backend` registra `RENDERERS = {"backend": _render_rules}`; `_render_after_apply` stampa `wrote <path>` per ognuno o `error: …` (rc 1); una fase senza renderer non stampa nulla | `cli_backend._render_rules`; `__main__._render_after_apply` |
| R66 | Un piano nuovo non modifica mai `sdlc-asis.py`: il suo docstring rimanda a `--help` | `scripts/sdlc-asis.py`; `test_the_launcher_docstring_points_to_help` in `test_asis_rules_cli.py` |
| R67 | Un modulo che non si importa, un comando duplicato, una chiave di handler o di renderer in conflitto fermano il parser con `error: <messaggio>` su stderr e rc 2; un `register` che restituisce `{}` è valido; i `RENDERERS` sono opzionali | `cli_registry.discover` e `build`; `__main__._build`; `test_asis_cli_registry.py` |
| R68 | L'elenco delle skill è quello delle cartelle di `skills/` con `SKILL.md`, in ordine alfabetico (DP23): nessun conteggio scritto a mano in test, commenti o docstring; `inject-asis-common.py` itera `skills_on_disk` e con zero skill esce con rc 1 | `inject-asis-common.py`; `ctx_helpers`; `test_no_literal_skill_count` |
| R69, R79, R80 | Ogni fase ha un contratto `templates/asis/phases/<fase>.json` (DP24). `load_contracts(templates_dir)` legge `phases/*.json` in ordine di nome; `validate_contract(contract, name)` è pubblico e controlla anche che `skill`, `slash`, `label` e `work_dir` derivino dal nome della fase. **`exit` elenca ogni file a percorso fisso che i comandi della fase scrivono, `apply` compreso** (`claims.jsonl`, `evidence.ndjson`, `decisions.md`, …), non i file a nome variabile; **`entry` è ciò che il codice richiede davvero** (emenda «entry dalla sezione Prerequisiti»). `work_dir` tiene la barra finale. I piani 04-06 copiano questo precedente | `sdlc_asis/phases.py`; `templates/asis/phase.schema.json`; `templates/asis/phases/{scan,backend}.json`; `test_asis_phases.py`; `test_ctx_phase_contracts.py` |
| R70, R71, R84 | `new-asis-skill.py <fase>` scrive `SKILL.md`, contratto e `cli_<fase>.py` in UTF-8 con LF (JSON con `ensure_ascii=False`, `indent=2` e a capo finale), risolve stampo, schema, `phases/` e script di iniezione dalla radice indicata da `--plugin-root` (default: il plugin dello script) e lancia `inject-asis-common.py` come sottoprocesso, propagandone l'esito. **Tutti i controlli stanno prima della prima scrittura**: i tre file mancano, il pacchetto si importa, lo stampo non ha token residui, c'è lo script di iniezione, il contratto passa lo schema; un errore dà rc 2 senza scrivere. Lo scheletro soddisfa tutti i controlli strutturali di `ctx_helpers.check_*` | `scripts/new-asis-skill.py`; `templates/asis/skill-stub.md`; `test_ctx_new_asis_skill.py`; `ctx_helpers.py` |
| R72 | `claim.scope` guadagna `interfaces` e `jobs` (array di stringhe, DP26); `writer.py` non ordina le chiavi dello scope; la forma dello scope nella spec (§4.1) le elenca | `templates/asis/claim.schema.json`; `test_asis_claim_evidence_schema.py` (`SCOPE_KEYS`) |
| R73 | `PhaseBridge` ha tutti i campi obbligatori (`phase`, `work_dir`, `prompt_name`, `prompt_version`, `rules_path`, `extractor`, `extractor_version`, `method`, `area_of`) e `work_dir` si normalizza senza barra finale. Il lato `prepare` resta in `bridge.py`; `bridge_common` non chiama mai `build_payload` e **non contiene** `backend`, `as-is/be/`, `FALLBACK_AREA`, `DECLARED_TOPICS`, `PROMPT_NAME`, `RULES_PATH`, `WORK_DIR`, `phase 3`. `bridge.ingest` legge `BACKEND` al momento della chiamata | `sdlc_asis/bridge_common.py`; `sdlc_asis/bridge.py`; `test_asis_bridge_common.py` |
| R74 | Il ledger «dopo la fase 3» si ottiene rigiocando il pilota: `post_phase3.build(out_dir)` esegue `regen_golden.run_pipeline`, `backend-prepare`, `backend-ingest --result <workflow-result.json>` e `apply --accept all --by pilot --date 2026-12-22`. Vive in `scripts/tests/context/` (non `tests/sdlc_asis/`: non si importerebbe dal conftest di `context/`), e lì stanno i test dei piani 04d, 04e e 05 che lo usano. I conteggi sono fissati a **100 regole create, 2 verdetti, 2 citazioni rifiutate** | `scripts/tests/context/post_phase3.py`; fixture `post_phase3_project` in `scripts/tests/context/conftest.py`; `test_ctx_post_phase3.py`; `expected/golden/phase3-llm/workflow-result.json` |
| R76, R83 | Il [documento dei contratti](specs/2026-12-22-context-contratti.md) è vincolante per i piani 03-07: dove la spec tace lo dichiara («la spec tace, deciso qui»), dove la restringe cita la riga (§7). Un punto sbagliato si cambia lì, con il consenso dell'altra corsia, prima di scriverlo nel codice | `docs/superpowers/specs/2026-12-22-context-contratti.md` |
| DP22 | I sottocomandi si registrano da moduli `cli_<nome>.py` scoperti da soli | `cli_registry.py` |
| DP25 | `new-asis-skill.py` crea lo scheletro di una fase (`SKILL.md`, contratto, `cli_<fase>.py` con un `register` che non registra niente), poi lancia `inject-asis-common.py` senza `--replace`; rifiuta senza scrivere nulla se uno dei tre file esiste già | `scripts/new-asis-skill.py`; `test_ctx_new_asis_skill.py` |
| DP27 | Il ponte LLM si divide in `bridge_common.py` (indipendente dalla fase) e `bridge.py` (fase 3); le funzioni pubbliche di `bridge.py` e le loro uscite non cambiano | `bridge.py`; `bridge_common.py` |
| DP28 | Il ledger dopo la fase 3 si ottiene rigiocando il pilota, senza regole scritte a mano | `post_phase3.py` |
