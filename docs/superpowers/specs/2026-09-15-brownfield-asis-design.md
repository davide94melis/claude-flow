# Design Spec — Brownfield: dal codice alle specifiche (as-is knowledge base)

**Data:** 2026-09-15 · **Rev. 2** 2026-09-15: aggiunta la fase **`DISCOVERY`** a monte di `SCAN` (§3 D10-D11, §4.2b, rinumerazione delle fasi 0..7) · **Rev. 3** 2026-09-16: **invariante 7** — lo scheletro deterministico copre l'intero perimetro, solo la semantica si affetta (§4.1, §4.2, §4.5 11° termine, §8, §11) · **Rev. 4** 2026-12-19: la fase si chiama **CONTEXT** e la fase 0 **AS-IS MAP** (§0 punto 6, nomi tecnici invariati); chiuso il buco egress/dati personali (invariante 3, D12); corretti quattro difetti di redazione (`card_hashes`, enum di `extractor`, §4.4, Step di `sdlc-profile-setup`) · **Rev. 4.1** 2026-12-22: allineamenti dal piano 02 (DP8, DP10, DP15, R48; stima di costo con il contesto degli agenti; rifiuto totale con `apply --accept none`; file di dati fuori dai payload e limite dei dati incorporati nel codice; dal piano 02b: `scope` guadagna le chiavi `interfaces` e `jobs` (DP26, §4.1) e i due limiti noti del filtro egress, che dicevano «piano 04», diventano «piano 04a» (R93, §4.1 invariante 3)) · **Stato:** design approvato; piano in `docs/superpowers/plans/2026-12-19-context-00-indice.md` · **Branch:** `feat/context-phase` (da `origin/main`, che contiene `feat/brownfield-asis` dalla PR #13).

**Ambito:** 10 skill nuove nel plugin `sdlc-suite` · estensione del contratto AFU (`solaria-agents/`, cross-team) · bonifica di 4 difetti preesistenti · dataset demo brownfield.

> Questo documento è **self-contained**: pensato per essere eseguito in una sessione pulita con **CWD = radice di questo repo**. Non serve rileggere la conversazione di analisi.

---

## 0. Come usare questo spec

1. CWD = radice repo. Branch di lavoro: `feat/brownfield-asis` (già creato).
2. I numeri di riga sono **anchor indicativi** verificati il 2026-09-15: **greppa il testo citato**, non fidarti della riga esatta.
3. Regola d'oro del repo: per gli agenti Solaria l'**MD è la single source of truth**; ogni modifica ai prompt va ricompilata in `solaria-agents/agents/json/*.json` con `scripts/generate-agent-json.py`, e la parità MD↔JSON deve restare byte-identica.
4. Per gli agenti post-fusione la precedenza è dichiarata in `solaria-agents/union-agents/_CONTRACT.md` §0: quel file **viene prima** degli schemi e dei prompt. Ogni modifica al contratto AFU va scritta **lì**, non solo nei prompt.
5. Ordine di esecuzione: §7. Non saltare il passo 1 (bonifica): il difetto B1 blocca l'aggiunta di `baseline{}` e il B2 blocca il pre-fill del PROFILE.
6. **Nomi (Rev. 4).** Cambiano solo i nomi visualizzati; i nomi tecnici restano quelli già mostrati nel mazzo del 2026-12-17 (*Context phase — Skills build plan*).

   | Nome | Che cosa indica | Dove si usa |
   |---|---|---|
   | **CONTEXT** | la fase del flusso SDLC che porta dal codice alle specifiche: le fasi 0-7 di questo documento. Prima si chiamava FOUNDATION, e su alcune slide DISCOVERY | slide, guide, `docs/Fasi-New-way-of-working.md`, trigger del conductor |
   | **AS-IS MAP** | nome visualizzato della fase 0 (l'intervista: perimetro, accessi, architettura dichiarata). Nella Rev. 2 si chiamava `DISCOVERY` | slide, render, testo di questo documento |
   | `sdlc-asis-*` · `as-is/` · `as-is/discovery/` · `discovery{}` · `discovery_mode` | nomi tecnici di skill, cartelle e chiavi | **invariati** |

---

## 1. Problema e obiettivo

**Problema.** L'intero flusso AFU→SDLC presuppone il greenfield. La parola *brownfield* compare **4 volte** in tutto il corpus delle 12 skill, tutte in `sdlc-reviewer` §3.4; *as-is* e *reverse engineering* compaiono **zero** volte in `plugins/`, `solaria-agents/` e `docs/`. Non esiste alcun artefatto che rappresenti il sistema esistente. Su un cliente con un estate legacy questo significa tre cose:

- `sdlc-analyzer` **ri-esplora i codebase da zero a ogni Piano** (§3.2, `:515`), quindi il costo *cresce* con la dimensione della codebase invece di ammortizzarsi; la skill stessa dichiara a `:528` che il fan-out per repo×layer serve *"per ridurre i falsi «Mancante»"* — cioè conosce il proprio failure mode e non ha modo di eliminarlo.
- L'AFU non sa esprimere un **delta**: ogni `### F-NN` è implicitamente new-build, e il gate di `merge-functional-gate` (overall ≥85, ogni sezione ≥70, `ui_contract` ≥80 **hard**) manda in NO-GO un requisito backend-only *per la ragione sbagliata*.
- Nessuna conoscenza sopravvive tra un Piano e il successivo.

**Obiettivo.** Un motore as-is a fasi che porta **dal codice alle specifiche**, produce artefatti consultabili dalle skill SDLC esistenti, e chiude il loop: `perimetro dichiarato → as-is → AFU come delta → piano limitato al perimetro → codice → verifica di conformità e non-regressione`.

**Allineamento esterno.** La struttura risponde 1:1 agli use case che un cliente del wealth management ha messo per iscritto nella propria strategia di adozione dell'AI: Legacy Code Understanding, Architecture Discovery, Dependency Mapping, **Reverse Engineering Requirements**, Documentation Generation, API Analysis, Automated Impact Analysis, e l'inferenza delle relazioni tra entità in un data model **senza FK dichiarate** (un loro progetto interno). Il design però resta **agnostico**: nessuna fase presuppone quel cliente, quello stack o quel dominio.

---

## 2. Contesto verificato

### 2.1 Cosa esiste e funziona (da riusare, non reinventare)

| Asset | Dove | Perché conta qui |
|---|---|---|
| Contratto a **file-passing** con un solo marker di config e una sola cartella Piano | `.sdlc-local.json` + `plans/{draft,todo,in-progress,done}/` | la as-is ci si innesta senza inventare convenzioni |
| **Blocco condiviso iniettato** in modo idempotente in tutte le SKILL.md | `scripts/dualize-paths.py`, `scripts/inject-orchestration.py` (con `--replace`) | è il pattern — già collaudato — per la macchina condivisa fra N skill; neutralizza il rischio **V5** (divergenza silenziosa) dichiarato in `docs/ORCHESTRATION_INTEGRATION_DESIGN.md` |
| **Opzione C** dell'orchestrazione: la SKILL.md istruisce Claude a invocare il **Workflow tool** | `ORCHESTRATION_INTEGRATION_DESIGN.md` §3-§4 (D1) | è il modo supportato per avere fan-out deterministico da dentro una skill |
| Loop **CLARIFY bidirezionale** con round-trip DOCX | `sdlc-reviewer` → `CLARIFY.md` → `sdlc-clarify` | il canale SME esiste, è collaudato e il funzionale lo conosce: **si riusa tale e quale** |
| Motore di **delta per-ID** | `sdlc-updater` §2.2/§2.3 su `feature_index`/`rule_index` | ci si appende il drift as-is |
| `legal_baseline.items[].status = already_present` | `afu-manifest.schema.json` | è l'**unico** meccanismo delta-aware esistente nel contratto: è il prototipo di `disposition` |
| Pipeline di reverse engineering **reale e funzionante** | `sdlc-brandkit` (detect → token → componenti → screenshot → PNG-diff) | miglior precedente in-repo. **E monito**: il suo output non è letto da nessuna delle 12 skill |
| Gate CI | `.github/workflows/verify.yml` (introdotto dalla fix-wave) | dove vanno le fixture di validazione dei nuovi schemi |

### 2.2 Cosa manca

- Nessun artefatto che rappresenti il sistema esistente. Nessuna cache né invalidazione dell'esplorazione: l'unica leva di scala offerta oggi è *più agenti*.
- Nessun artefatto registra il **perimetro dichiarato** (quali repo, DB, interfacce e batch esistono, chi li possiede, cosa è stato dichiarato *fuori* perimetro e da chi) né lo **stato delle autorizzazioni** — benché §9 imponga che accessi, copie DB e finestre di crawling siano concordati **per iscritto prima del giorno 1**. Oggi quella conversazione vive in una casella di posta.
- Nessun canale per la conoscenza che **esiste solo nella testa di qualcuno** e non è derivabile dal codice: quale modulo è il cuore del business, cosa è stato tentato e abbandonato, cosa si rompe di notte.
- Nessun `project_type` (greenfield/brownfield) persistito: il flag esiste nell'onboarding Solaria ma **muore all'handoff** — non è nel manifest né in `.sdlc-local.json`. Nessun commit pin su `repos.read_sources`.
- Nessun modello di **evidenza / confidence / provenance** da nessuna parte.
- Nessuna **metrica di copertura dell'esplorazione**: `meta_run.explore_ok` conta agenti riusciti, non codice aperto.
- Nessuna introspezione DB, nessuna ingestion OpenAPI/WSDL/copybook, nessuna misura di test coverage, nessuna evidenza runtime.
- Nessuno slot di fase in `docs/Fasi-New-way-of-working.md` (esistono solo 1a/1b/1c e 2a/2b/2c). Lo slot da aggiungere si chiama **CONTEXT** (Rev. 4).
- Nessun test automatico su `workflows/*.js`; il golden-test `classic` vs `deep` **non è mai stato eseguito** (saltato per costo token; il design doc lo dichiara *"la verifica raccomandata prima di affidarsi alla modalità deep in produzione"*).

### 2.3 Misure che hanno cambiato il design

| Misura | Valore | Conseguenza |
|---|---|---|
| Costo di estrazione LLM | **$5–18 per scenario da ~250 LOC / 12-15 regole** | l'estrapolazione ingenua a 1 MLOC è 3.000-4.000×: **mai offrire un run di interpretazione LLM non limitato**. ⚠️ Il vincolo nasce da **questa riga e solo da questa**: in tutta §2.3 non esiste una misura di costo dell'estrazione *deterministica*, e generalizzarlo all'intero motore è l'errore che l'invariante 7 corregge |
| Precision dell'estrazione su scenari reali | **48%–90%** | il nemico è la *precision*, non la recall: va **campionata e misurata**, non dichiarata |
| `graphify` su `app-back-end` | 10.807 nodi / 22.372 link, ma **1 solo** `file_type`, **3** relazioni, non orientato, non multigrafo; call risolte per nome nudo → **28,7% delle edge su 25 target** (`.getId()` 701, `.save()` 190); nessun `.sql/.xml/.yml`; HTML saltato sopra 5000 nodi; non installato | **buon contenitore e layer di retrieval, estrattore inadatto** |

---

## 3. Decisioni (con motivazione)

| # | Decisione | Scelta | Perché |
|---|---|---|---|
| D1 | **Profondità del deliverable** | **Claim ledger con evidenza obbligatoria** | senza ancora `file:riga` + hash non si distingue una non-conformità reale da un'estrazione sbagliata, e il risultato non è difendibile davanti a un cliente regolamentato. Costa ~2×: accettato |
| D2 | **Rappresentazione del delta** | **Estendere il contratto AFU** (`disposition` + `as_is_ref` + rubrica di gate delta-scoped) | è l'unico modo perché un delta chirurgico passi il gate. Un solo contratto per greenfield e brownfield invece di due. **Cross-team con Solaria** |
| D3 | **Dove vive la as-is** | **`<project_repo>/as-is/`**, tech-owned, sibling di `dataset/` e `constitution/` | versionata col codice, diffabile, il commit pin dà la freschezza gratis. Solaria la legge via `githubtool` **read-only** — canale già abilitato su `[afu]` in `merge-functional-author` per il grounding brownfield |
| D4 | **Packaging** | **Una skill per fase + `sdlc-conductor`** | le SKILL.md esistenti sono già 963/925/878 righe (executor/debug/analyzer), **oltre il tetto di 800**: una skill monolitica a 8 fasi ne varrebbe 2000+. Le fasi divergono su tooling, prerequisiti d'accesso, cadenza e failure mode. La macchina condivisa non deriva perché si usa `inject-asis-common.py` |
| D5 | **Autorità del conductor** | **Concatena le fasi as-is 1-7, instrada il resto; la fase 0 è interattiva e non si concatena (§4.3)** | una SKILL.md è markdown iniettato nel **main-loop** (`ORCHESTRATION_INTEGRATION_DESIGN.md:81`), non un processo separato come le foglie Agent-as-Tool di Solaria: concatenare le 7 skill mutanti elencate in §4.3 satura il contesto **e** viola l'invariante **V6** (*"tutti i gate di conferma utente"*, *"mai auto-commit sulle repo di codice"*). La fase 0 è l'eccezione opposta: non muta nulla, ma non può partire senza un interlocutore |
| D6 | **Substrato grafo** | **`nodes.csv`/`edges.csv` + DuckDB come indice**, rese Mermaid/GraphML per il cliente | zero server, zero licenze, gira on-prem senza autorizzazioni. Di `graphify` si **porta l'algoritmo** di `seedAndExpand` (BFS bidirezionale) e `applyBudget` (drop per tier di confidence fino al budget token) — sono la primitiva che serve per interrogare un grafo enorme da dentro una context window. **Non** si prende una dipendenza dal pacchetto: non è installato e il suo estrattore è inadatto (§2.3) |
| D7 | **Rapporto con `PROFILE.json`** | **Parallela, ma pre-compila le domande** di `sdlc-profile-setup` | `PROFILE.json` è già fragile (tre shape incompatibili, `$schema` rotti) e `profile-setup:110` dichiara che *"un PROFILE errato viene ereditato da TUTTE le altre skill"*: non ci si addentra |
| D8 | **Postura runtime** | **Statico di default, runtime come strato opzionale** | si parte senza attendere autorizzazioni; la mancanza è **dichiarata per iscritto** riusando il banner *COPERTURA RIDOTTA* (decisione D4 dell'orchestrazione). Gli accessi, quando arrivano, promuovono i claim `inferred → confirmed` senza buttare il ledger |
| D9 | **Perimetro del giro** | nucleo + **bonifica preesistente** + **dataset demo**; ponte R19 **fuori** | vedi §5, §6, §10 |
| D10 | **Fase a monte di `SCAN`** | **fase 0, `AS-IS MAP`** (nella Rev. 2 `DISCOVERY`): due blocchi (perimetro/accessi asincrono + architettura in chat adattiva), **interamente prima** di `SCAN` e deliberatamente **alla cieca** | `SCAN` non può sapere *dove guardare*: non trova il repo che nessuno ha nominato né scopre di non avere accesso al DB finché non ci prova. E l'intervista va tenuta **incontaminata dai dati**: un modello mentale raccolto prima della misura è falsificabile, uno raccolto dopo è solo una conferma. La **divergenza dichiarato/misurato** al gate di `SCAN` è il vero deliverable. Dettaglio in **§4.2b** |
| D11 | **Status dei fatti detti a voce** | **stesso ledger**: `kind: declared` + `status: refuted`, con ancora sulla **trascrizione versionata e hashata** | l'invariante 1 non si indebolisce, si **generalizza**: l'ancora non è «una riga di codice», è *un punto verificabile in un documento immutabile*. Una trascrizione lo è quanto un sorgente. Conseguenza: la divergenza è una **query**, non un report scritto a mano, e la precision dell'intervista si misura come quella del modello (invariante 6). Costo: `evidence.ndjson` guadagna due valori di `method` e due di `extractor`, e il claim sei campi (§4.1) — ma nessuna delle due forme cambia |
| D12 | **Dati personali dentro il codice** (Rev. 4) | **filtro deterministico obbligatorio su ogni payload** (invariante 3, punti a-d) | l'invariante ammetteva «nomi e snippet SQL»: un nome scritto nel codice, un IBAN in una fixture o un `INSERT` di seed passavano il filtro. Il cliente lo chiede per iscritto (GDPR). Il prezzo è che una regola che dipende da un letterale sensibile arriva al modello col segnaposto: la regola resta leggibile (`‹IBAN#1›` è un IBAN), il valore no |

---

## 4. Architettura

### 4.1 Contratti dati

Tre file sono la sorgente: `claims.jsonl` ed `evidence.ndjson` sono append-only; `inventory.jsonl` è la **fotografia** del perimetro ai commit pin e si riscrive a ogni scan (Rev. 4.1, DP10: la storia per commit la tiene git, le misure che un fatto può citare stanno sotto `scan/`). **Tutto il resto è un render**: se un artefatto non si rigenera dal ledger, è un bug.

```
<project_repo>/as-is/
  manifest.json        freschezza: commit pin · blob_sha map · extractor_version
                       · prompt_version · card_hashes · discovery{} (rinvio, §4.4)
  claims.jsonl    ◆    IL LEDGER — un fatto per riga
  evidence.ndjson ◆    le ancore, append-only, hash-verificate
  inventory.jsonl ◆    denominatore di copertura (zero LLM) · FOTOGRAFIA ai commit pin,
                       riscritta da ogni scan: una riga per file, ordinata per repo e path
  scan/<repo_id>/<commit_pin>-<extractor_version>.tsv
                       le misure per pin che un fatto può citare, una riga per slice (file, LOC,
                       complessità, churn 90gg, fan-in/out) · immutabili: un rescan ne scrive
                       un altro, non riscrive questo
  coverage.json + COVERAGE.md
  discovery/           fase 0 — vedi §4.2b
    landscape.yaml         perimetro machine-readable · CONSUMATO DA `asis-scan`
    assessment.md (+ .en.md, .docx)   render narrativo dei claim `declared`
    risks.md               SOLO rischi dichiarati, ognuno con la sua ancora
    questionnaire-<batch>.md · answers-<batch>.{docx,md}
    interviews/<data>-<ruolo>-<slug-nome>.md   trascrizioni versionate e hashate
    sources/<slug>.md                 documentazione legacy ingerita (gradino ②)
    authorizations/<slug>.md          l'ancora di ogni `access: granted`
  slice-plan.md        slice costate, ranked, allineate ai seam
  graph/nodes.csv · graph/edges.csv
  index.duckdb         DERIVATO → .gitignore
  db/ be/ fe/ int/     i deliverable per strato (vedi §4.2)
  capabilities.yaml · capability-map.csv · traceability.csv
  AFU-ASIS-<slice>.md (+ .en.md, .docx)
  parity/<capability>.feature
  questions-<batch>.md · decisions.md
```

**`card_hashes`** (Rev. 4: prima era citato e mai definito). Mappa `percorso del render → sha256 dei suoi input`, dove gli input sono la proiezione *last-rev* dei claim che quel render mostra più la `prompt_version` usata. Un render è stale quando l'hash calcolato oggi sugli stessi input è diverso da quello registrato. Così lo staleness dei render è deterministico quanto quello dei claim (invariante 2).

**Forma di un claim** (`claims.jsonl`):

```json
{ "id": "AS-DIV-007",
  "statement": "WHEN un dividendo è in valuta estera THE SYSTEM SHALL applicare
                il fixing BCE del giorno di record date, non di payment date",
  "kind": "design-recovery",
  "status": "confirmed",
  "liveness": { "source": "apm-90d", "hits": 12410 },
  "evidence": ["f#a91c", "f#b03e"],
  "behavior": { "pre": "...", "post": "...", "inv": "..." },
  "verification": { "test_ref": "parity/dividends.feature:41" },
  "review": { "sme": "<nome>", "verdict": "voluto", "date": "2026-09-20" } }
```

`kind ∈ redocumentation | design-recovery | data-derived | config-derived | declared` ·
`status ∈ confirmed | inferred | declared | refuted | gap`

**Sei campi si aggiungono alla forma del claim** con la fase 0 (§4.2b). Tre valgono per qualunque claim, tre solo per `kind: declared`:

```json
{ "id": "AS-ARCH-002", "rev": 3,
  "statement": "Il cuore del sistema è il modulo Posizioni: tutto il resto ci gira attorno",
  "kind": "declared",
  "status": "refuted",
  "topic": "criticality",
  "criticality": 3,
  "scope": { "repos": ["app-back-end"], "modules": ["it.x.posizioni"], "tables": ["POSIZ"] },
  "declared_by": { "kind": "person", "role": "solution-architect", "name": "<nome>",
                   "date": "2026-09-20", "session": "interviews/2026-09-20-architetto-rossi.md" },
  "conflict_group": "cg#modulo-core",
  "evidence": ["f#7d21"],
  "refuted_by": ["f#c410"],
  "refutation": "churn 90gg = 3 commit; l'hot spot misurato è Fatturazione (412 commit)" }
```

| Campo | Su quali claim | A cosa serve |
|---|---|---|
| `rev` | tutti | numero di revisione crescente — vedi *«append-only e mutazione»* sotto |
| `scope` | tutti i `kind: declared`, opzionale altrove | l'insieme di artefatti di cui il claim parla: `{repos, modules, tables, endpoints, screens, capabilities, interfaces, jobs}`. È ciò che rende **decidibile** quando una fase «tocca» il claim |
| `refuted_by` / `refutation` | **obbligatori** quando `status: refuted`, per qualunque `kind` | un ribaltamento senza il fatto che lo giustifica è il claim orfano che l'invariante 1 vieta |
| `topic` | solo `kind: declared` | `perimeter \| architecture \| criticality \| risk \| history`. Ogni render della fase 0 è una **query** su questo campo: `risks.md` = `kind=declared AND topic=risk` |
| `criticality` | solo `topic: criticality` | ordinale chiuso **0-3**: `0` non menzionato · `1` marginale · `2` rilevante · `3` cuore del sistema. È il numero che alimenta il ranking B (§4.2b) |
| `declared_by` | solo `kind: declared`, **obbligatorio** | **polimorfo**, discriminato da `kind`: `{kind: person, role, name, date, session}` oppure `{kind: document, title, doc_date, slug}` oppure `{kind: none, reason}` per i `gap` del gradino ③. Senza attribuzione un claim dichiarato non vale niente |
| `conflict_group` | qualunque claim | vedi sotto |

**`conflict_group`.** Raggruppa claim **mutuamente contraddittori**, non solo dichiarati: il disaccordo fra due intervistati e la validazione client/server divergente della fase 4 (§6) sono lo stesso fenomeno e vanno nello stesso meccanismo. Id `cg#<slug-del-bersaglio>`, stabile attraverso i refresh. **Chi lo assegna:** l'LLM *propone* il gruppo quando due claim hanno `scope` intersecante e asserzioni normalizzate incompatibili; l'operatore **conferma** prima della persistenza. **Conseguenza:** i membri restano tutti nel loro stato, il gruppo è elencato in `assessment.md` ed entra nel batch CLARIFY della fase 7. Un `conflict_group` non si risolve da solo.

**Append-only e mutazione.** Il ciclo di vita sotto richiede di cambiare lo `status` di un claim, ma il ledger è append-only. Le due cose si conciliano perché **`claims.jsonl` è append-only a eventi**: ogni riga è una *revisione* (`id` + `rev` crescente), lo stato corrente è l'ultima revisione, e ogni query o render legge la proiezione *last-rev*. Nulla si riscrive, la storia di come un claim è stato ribaltato resta leggibile.

**Ciclo di vita di un claim `declared`.** Nasce `status: declared` (detto, non verificato). Ogni fase 1-7 che lo **tocca** ne emette una nuova revisione con `status: confirmed` o `refuted`. Se **nessuna fase ha potuto toccarlo**, resta `declared` — e `COVERAGE.md` lo conta come *dichiarato non verificato*, la metrica che dice al cliente quanta parte della sua analisi poggia su una parola invece che su una riga di codice. Il `kind` **non cambia mai**: un claim dichiarato e poi confermato resta `kind: declared` con `status: confirmed`. Ciò che si promuove è la fiducia, non l'origine.

> **Quando una fase «tocca» un claim.** Regola, non giudizio: *una fase tocca un claim se il suo run ha prodotto ≥1 evidenza su un artefatto che interseca lo `scope` del claim.* Scrive la transizione la fase stessa, al termine del proprio run. Se due fasi arrivano a verdetti opposti, **`refuted` vince** e `refuted_by` conserva entrambi i fatti: una contraddizione fra misure è un'informazione, non un pareggio da arrotondare.

**Forma di un fatto** (`evidence.ndjson`, append-only):

```json
{ "fact_id": "f#a91c", "source_file": "@app-back-end/src/div/FxResolver.java",
  "locator": "L88-L104", "span_sha256": "9f2c…",
  "extractor": "ctags+llm", "extractor_version": "2.1",
  "method": "static-read", "confidence": 0.82, "human_verified": true }
```

**`source_file` di un fatto sul codice** (Rev. 4.1, DP8). Il codice sta in un repo diverso dal `project_repo`, e un path che esce dal progetto non può essere un path relativo: l'ancora è `@<repo_id>/<path nel repo>` (POSIX). I path che non iniziano con `@` restano relativi alla radice del progetto: trascrizioni, documenti legacy, misure sotto `as-is/scan/`. Il prefisso `@` non collide con lettere di unità né con i path di `as-is/`; il validatore ne controlla la grammatica (repo nominato, path non vuoto, né assoluto né con `..`).

`evidence.ndjson` **non cambia forma** per la fase 0: guadagna due valori di `method` e due di `extractor`. `source_file` punta alla trascrizione o al documento legacy invece che a un sorgente, `locator` al range di righe, `span_sha256` all'hash dello span. L'invariante 1 regge alla lettera.

```json
{ "fact_id": "f#7d21", "source_file": "as-is/discovery/interviews/2026-09-20-architetto-rossi.md",
  "locator": "L88-L104", "span_sha256": "c40a…",
  "extractor": "interview", "extractor_version": "1.0",
  "method": "stakeholder-declared", "confidence": 0.7, "human_verified": true }
```

`method ∈ static-read | dynamic-probe | stakeholder-declared | legacy-doc` ·
`extractor` guadagna `interview` e `legacy-doc`.

**Enum completo di `extractor`** (Rev. 4: prima non era mai scritto per esteso). Il valore è `<strumento>`, oppure `<strumento>+llm` quando un modello ha interpretato l'output dello strumento, con `strumento ∈ inventory | import-graph | ddl | catalog | orm | ctags | tree-sitter | regex | config | crawl | census | interview | legacy-doc`. I valori `interview`, `legacy-doc` e `census` non ammettono il suffisso: la loro evidenza è il documento stesso, non un'interpretazione. Aggiungere uno strumento richiede di alzare la versione dello schema.

**`confidence` per le fonti non-codice** — regole applicabili da uno schema, non buone intenzioni:

- `method: stakeholder-declared` → la `confidence` **si chiede all'intervistato** e si registra la sua risposta, mai una stima del modello. Mappa chiusa: *l'ho scritto/implementato io* = `0.9` · *l'ho letto in un artefatto* = `0.7` · *me l'hanno detto* = `0.5` · *credo, ricordo* = `0.3` · risposta non qualificata = `0.3` con nota.
- `method: legacy-doc` → `confidence` assegnata `0.3`, **massimo consentito `0.4`**, validato dallo schema di `evidence.ndjson`; superarlo richiede `human_verified: true` più una nota. `doc_date` è **obbligatorio**, così *«data del documento in prima pagina»* (§11) è una regola verificabile da una macchina e non una raccomandazione.

**Immutabilità dello span.** La trascrizione si scrive **in modo incrementale mentre l'intervista è in corso** (§4.2b), quindi il file cresce sotto i piedi dell'hash. Regola: `span_sha256` = sha256 dei byte UTF-8 del range indicato da `locator`, dopo normalizzazione dei fine-riga a LF (negli esempi l'hash è troncato per leggibilità; sul file è esadecimale intero). **Uno span diventa immutabile nel momento in cui un fatto lo cita**: le aggiunte successive vanno *sotto*, e una correzione non riscrive lo span ma crea un nuovo span più un fatto che supera il precedente.

**Freschezza delle fonti non-codice.** L'invariante 2 chiude su `{blob_sha, extractor_version, prompt_version}`, che per un'intervista non significa nulla: non c'è blob che cambi. Per `method ∈ {stakeholder-declared, legacy-doc}` la chiave di freschezza è **`{span_sha256, extractor_version, prompt_version}`**, e allo staleness si aggiunge una **scadenza per età**: un claim `declared` più vecchio di `declared_by.date + N mesi` (default 12) è riportato *stale* in `COVERAGE.md`. `landscape.yaml` porta un proprio `revalidated_at`; se il perimetro o un `access` cambia, si riapre il **solo blocco 1** della fase 0 con un questionario di delta. `sdlc-updater` (§4.4) rileva questo drift come rileva quello del codice.

**Grammatiche di ID** — stabili attraverso i refresh, perché sono ciò che l'AFU citerà:

| ID | Cosa |
|---|---|
| `AS-<AREA>-NNN` | claim |
| `CAP-L<n>-NN` | capability (3 livelli) |
| `f#<hash8>` | fatto / evidenza |
| `cg#<slug>` | gruppo di claim contraddittori — lo slug deriva dal bersaglio condiviso nello `scope` |
| `F:` `T:` `TBL:` `COL:` `EP:` `M:` `SC:` `JOB:` `IF:` `RULE:` | nodi del grafo (grammatica sotto, *Id dei nodi*) |

**Grafo** — `nodes.csv`: `id, kind, name, repo, path, line, loc` con
`kind ∈ file|type|method|endpoint|job|table|column|screen|interface|rule|capability`.
`edges.csv`: `src, dst, rel, confidence, evidence` con
`rel ∈ CONTAINS|CALLS|READS|WRITES|EXPOSES|CONSUMES|NAVIGATES|IMPLEMENTS|SCHEDULES|IMPORTS`
(Rev. 4.1, DP15: `IMPORTS` è l'arco di dipendenza fra file creato dalla fase 1, estrattore `import-graph`; i nove valori precedenti non ne avevano uno).
Orientato, tipizzato, multigrafo, con **confidence ed evidenza su ogni edge**.

**Id dei nodi** (Rev. 4.1, DP15 + R48): `F:@<repo>/<path>` file · `T:<fqn>` tipo · `M:<fqn>#<nome>/<arità>` metodo · `M:<PACKAGE>.<ROUTINE>` routine di DB in un package, oppure `M:<ROUTINE>` fuori da un package (in entrambi i casi maiuscolo e senza arità) · `TBL:<NOME>` · `EP:<METODO> <path>` · `JOB:<scheduler>:<nome>`, con `#L<n>` in coda se due righe dello stesso crontab hanno lo stesso nome.

**`evidence` di un arco** non è un fatto di `evidence.ndjson`: è un puntatore `<source_file>#L<n>` (`@<repo>/<path>#L<riga>` per il codice). Un fatto per arco gonfierebbe il file di centinaia di migliaia di righe su un prodotto da milioni di righe; i fatti restano proporzionali ai claim. **`confidence`** ha un insieme chiuso, `1.0 · 0.9 · 0.6 · 0.5 · 0.2`: da `0.6` in su è evidenza forte, `0.5` è riservato a riflessione e menzioni testuali.

**Strati.** Ogni fase scrive solo il proprio strato, `graph/layers/<strato>.{nodes,edges}.csv`; `graph/nodes.csv` e `graph/edges.csv` sono il **render** della loro unione, mai modificati a mano.

#### Sette invarianti non negoziabili

1. **Nessun claim senza ancora.** Ogni statement cita ≥1 `fact_id`; un claim orfano non entra nel ledger.
2. **Freschezza deterministica.** Chiave `{blob_sha, extractor_version, prompt_version}` — non il solo `blob_sha`, altrimenti migliaia di card stale *sembrano* fresche. Lo staleness **non si chiede mai a un modello**.
3. **Egress.** Nei prompt entrano **solo codice e metadati derivati** (nomi, conteggi, hash, frammenti di codice e di SQL). **Mai righe di dati.** Lo impone il builder dei prompt (`egress_guard`), non una convenzione (Rev. 4, D12): (a) nessun valore letto da un DB o da un file di dati entra nel builder, e le sonde restituiscono solo conteggi; (b) nei frammenti di codice e di SQL, i letterali che hanno la forma di un dato personale o di un segreto (email, IBAN, codice fiscale, numero di carta che supera il controllo di Luhn, telefono, chiavi e token) vengono sostituiti da segnaposto tipizzati come `‹EMAIL#1›` prima dell'invio; (c) i blocchi di dati scritti dentro il codice (`INSERT … VALUES`, seed, fixture, CSV incorporati) entrano solo come forma, senza valori (Rev. 4.1, R60: un file con estensione dati — `.csv`, `.tsv`, `.dat`, `.dsv` — non entra mai nel corpo di un payload, resta un segnaposto con lo stesso numero di righe; sono forma solo gli `INSERT … VALUES`, mentre seed in array e CSV incorporati dentro il codice sono un limite noto del pilota, da chiudere nel piano 04a, e restano comunque sotto i rilevatori di dati personali e segreti; è un limite noto anche la lettura degli `INSERT … VALUES` nei testi con escape a backslash e più statement: una tupla del primo che la lettura standard chiude dentro il secondo lascia in chiaro il resto del secondo, circa il 6% su un fuzz di letterali avversari e nessun caso sui corpora realistici, anch'esso per il piano 04a); (d) ogni prompt lascia una riga in `as-is/egress-log.jsonl` con l'hash del payload, le sorgenti e il numero di redazioni per tipo, **mai il contenuto**. Se dopo la redazione il payload contiene ancora un match, **non parte**.
4. **Read-only assoluto** su codice e dati del cliente. Mai profiling su produzione.
5. **Deterministico prima, LLM dopo.** Lo scheletro (inventario, simboli, schema, grafo) si estrae senza modello; l'LLM interpreta solo la semantica. È ciò che rende il costo governabile.
6. **La precision si misura.** 20-30 claim campionati per slice, validati da umano; la precision accettata si registra **separatamente** dalla self-confidence del modello. Tasso di accettazione SME vicino al 100% = rubber-stamping, va segnalato come tale.
7. **Lo scheletro copre tutto; solo la semantica si compra a fette.** L'estrazione **deterministica** — inventario, simboli, schema, **grafo delle dipendenze**, interfacce, schermate — si esegue sull'**intero perimetro dichiarato** in `landscape.yaml` fin dal primo run. Le slice limitano **esclusivamente** l'interpretazione LLM. Non è una preferenza: è correttezza.

> **Perché l'invariante 7 esiste** (aggiunto dopo una verifica del 2026-09-16, che ha trovato la regola implicita e mai scritta). Un grafo limitato alle slice fa **sotto-riportare il blast radius in silenzio**: un arco assente non ha una riga in `edges.csv`, quindi non ha una `confidence`, quindi nessuna query può segnalarlo come incerto — la BFS raggiunge solo ciò che è nel grafo. E §4.5 rende il perimetro di **non-regressione una funzione del blast radius**: un chiamante che vive in un modulo non analizzato esce dallo scope dei test *mentre il piano continua a stampare «Non-regressione obbligatoria»*. `sdlc-impact` è consumata **solo da macchine** (§4.4): il suo silenzio è indistinguibile da un via libera. Un grafo parziale è più pericoloso di nessun grafo.
>
> **Corollario che ribalta §2.3 per questo solo strato.** La misura *«il nemico è la precision, non la recall»* vale per i **claim**, dove un falso positivo costa la fiducia del cliente. Per il **grafo** vale l'opposto: un falso negativo è una regressione non testata. Sullo scheletro si ottimizza la **recall**.
>
> **E il costo lo consente, per una ragione migliore di «costa poco»:** i costi dello scheletro sono **fissi** (build dell'indice, copia del DB, autorizzazioni), non per-slice, ed è già previsto un *full re-index periodico* (§9). Il vincolo *«mai offrire un run non limitato»* nasce in §2.3 dalla **sola** riga di costo dell'estrazione LLM: in §2.3 non esiste alcuna misura di costo dell'estrazione deterministica.
>
> **Due eccezioni dichiarate, dove il confine non sta al bordo della fase** — vedi le righe corrispondenti in §4.2: la **fase 2** (la generazione dei candidati FK è super-lineare: la similarità nomi è O(colonne²), e le candidate sopravvissute saturano la coda umana a 20-40 per batch) e la **fase 4** (il crawl e i computed style richiedono l'app in esecuzione, che D8 dichiara opzionale). In entrambe la generazione resta whole-perimeter; **aggiudicazione e crawl** si limitano.

### 4.2 Le fasi

**Dalla fase 2 alla 6** lo schema è sempre lo stesso: estrazione deterministica → interpretazione LLM sulla slice → claim con evidenza → render.

> **Leggere bene dove cade «sulla slice».** Qualifica l'**interpretazione LLM**, non l'estrazione deterministica. Detto per esteso, perché la posizione di due parole in una frase non è un contratto: **la colonna «Estrazione deterministica» di ogni fase si esegue sull'intero perimetro dichiarato; la colonna «Interpretazione LLM» si esegue solo sulle slice comprate al gate della fase 1.** È l'invariante 7, con le sue due eccezioni (fasi 2 e 4).

Le eccezioni allo schema sono tre, e sono le due estremità più il raccordo:

- **fase 0** — nessuna estrazione dal codice: la sorgente è una persona (§4.2b);
- **fase 1** — puramente deterministica, **zero LLM**, non produce claim: produce l'inventario e il piano di spesa;
- **fase 7** — non estrae nulla: rende il ledger.

Ogni fase dichiara **costo stimato prima** e **costo effettivo dopo**. La fase 0 lo dichiara in **minuti dell'intervistato**, non in token: è l'unica in cui la risorsa scarsa è il tempo di qualcuno. Nelle fasi LLM la stima conta **solo il testo del payload**; il contesto fisso di ciascun agente (system prompt, istruzioni di progetto, definizioni degli strumenti) si somma e si vede solo nel costo effettivo: sul pilota, una stima di 37.800 token in / 9.452 out contro 858.996 token effettivi su 8 agenti (Rev. 4.1). Per questo il gate mostra due righe: i dollari **sul solo payload** e, a parte, i token con il contesto degli agenti (circa 100.000 per chiamata, 2 agenti per slice nella modalità `deep`; per lo più input in cache, quindi senza dollari).

| | Skill | Estrazione deterministica | Interpretazione LLM | Output chiave | Gate |
|---|---|---|---|---|---|
| **0** | `sdlc-asis-discovery` | *nessuna dal codice.* Al solo gradino ③ del degrado, censimento da fonti **esterne alla codebase**: listing dell'organizzazione Git, CMDB, console di scheduler ed ESB, ticketing | conduce l'intervista adattiva, normalizza le risposte in claim `declared`, **propone** i `conflict_group` | `discovery/landscape.yaml` · `assessment.md` (+`.en`,`.docx`) · `risks.md` · `interviews/*` | ⏸ **`landscape.yaml` valida**, altrimenti la catena non parte |
| **1** | `sdlc-asis-scan` | `landscape.yaml` → cosa clonare e a che commit; inventario file/LOC/complessità/churn 90gg/`blob_sha`, rilevamento stack; **grafo grezzo delle dipendenze a livello di import/modulo**, da cui si ricavano `accoppiamento` e i **seam** — la fase 3 lo raffina, non lo crea | *nessuna* | `inventory.jsonl` · `slice-plan.md` costato con ranking **A** (misurato); ranking **B** e sezione **Divergenza** **solo se** esistono claim `topic: criticality` e la sessione non è `contaminated` (§4.2b) | ⏸ **umano: quali slice** — con la divergenza sotto gli occhi quando è calcolabile |
| **2** | `sdlc-asis-db` | schema da DDL/catalogo/ORM **su tutto lo schema**; segnali di relazione (similarità nomi, inclusion dependency, join minati dal codice, ORM dichiarato); sonda anti-join. ⚠️ **eccezione all'invariante 7**: la similarità nomi è O(colonne²) e l'inclusion dependency è righe × colonne² — su uno schema grande i candidati vanno **potati e ranked** prima dell'aggiudicazione, non prodotti tutti | aggiudica le FK candidate **sulle sole slice comprate** (la coda umana satura a 20-40 per batch, §9); classifica le tabelle | `db/schema.json` · `relations.candidates.jsonl` → `relations.accepted.yaml` · `relations.probes.csv` · `table-classification.csv` · `crud-matrix.csv` · `erd.mmd` | ⏸ umano sulle FK inferite |
| **3** | `sdlc-asis-backend` | ctags/tree-sitter → simboli; grafo `CONTAINS/CALLS/READS/WRITES/EXPOSES/IMPLEMENTS/SCHEDULES`; confini di transazione; job e scheduler | **estrae le regole di business** in Given/When/Then con citazioni | `be/symbols.jsonl` · `graph/*.csv` · `be/rules.jsonl` · `be/tx-boundaries.json` · `be/jobs.json` · `be/dead-code-candidates.csv` · `be/extraction-report.json` | — |
| **4** | `sdlc-asis-frontend` | **statico, su tutto il FE**: inventario schermate, rotte, grafo di navigazione, campi e validazioni. ⚠️ **eccezione all'invariante 7**: i token dai computed style e `ariaSnapshot()` richiedono un DOM renderizzato — app in esecuzione, credenziali, sign-off di change control (§9). Sono lo **strato runtime opzionale** di D8, non il default, e si limitano alle slice comprate | riconcilia statico vs crawl; nomina gli stati | `fe/screens.json` · `navigation.json`+`.graphml` · `fields.csv` · `validation-rules.json` · `aria/<screen>.yaml` · `tokens.json` (DTCG) | — |
| **5** | `sdlc-asis-integrations` | triangolazione: statico + broker + scheduler + DB link | classifica direzione, criticità, controparte | `int/interfaces.yaml` · `int/contracts/*` · `file-interfaces.csv` | — |
| **6** | `sdlc-asis-capabilities` | community detection sul grafo di traceability | nomina le capability (verbo-nome), 3 livelli | `capabilities.yaml` · `capability-map.csv` · `traceability.csv` · `service-map.mmd` | — |
| **7** | `sdlc-asis-spec` | render dal ledger | frasi EARS, callout sui gap, ranking delle domande | `AFU-ASIS-<slice>.md` (+`.en`,`.docx`) · `parity/*.feature` · `questions-<batch>.md` | ⏸ **SME via CLARIFY** |

**Tre scelte interne, dichiarate:**

- **Le FK inferite non diventano MAI DDL reale.** Solo un frammento di config (`relations.accepted.yaml`, formato tbls + attributes file SchemaCrawler) che rigenera ERD e documentazione. Crearle davvero romperebbe i batch che dipendono dall'ordine di insert, il soft delete e le righe storiche deliberatamente orfane.
- **Il dead code non ha mai un verdetto secco.** `dead-code-candidates.csv` porta *colonne di evidenza* — `statically_reachable_from`, `runtime_hits_90d`, `reflection_risk` — e la decisione resta umana.
- **La fase 7 non scrive prosa a mano**: rende il ledger, e riusa **tale e quale** il canale `CLARIFY.md` → DOCX → `sdlc-clarify`, con batch da 20-40 item ranked per bloccante × impatto, ognuno con estratto di codice, risposta proposta e opzione esplicita *"non lo so"*. **L'SME non legge mai la spec intera.**

**Golden master e bug canonizzati.** Ogni scenario di parity approvato richiede la scelta esplicita *"comportamento voluto"* vs *"difetto, preservare e flaggare"*, registrata in `decisions.md`. Un golden master non validato canonizza i bug.

### 4.2b Fase 0 — `sdlc-asis-discovery`

**Perché esiste.** `SCAN` è potente ma cieco su due cose che non stanno nel codice: **dove guardare** (non trova il repo che nessuno ha nominato, non sa che il sistema di record vero è un AS/400 fuori dalla lista, non scopre di non avere accesso al DB finché non ci prova) e **cosa conta** (churn e complessità si misurano; *«questo modulo è il cuore del business»* no). Oggi il ranking delle slice è churn × complessità travestito da criticità.

**Il rischio da non ricreare.** Una fase che produce un documento di architettura scritto a memoria è esattamente la pratica che questo motore sostituisce. Ciò che la distingue non è il contenuto ma lo **statuto epistemico** di ciò che raccoglie: qui una dichiarazione è un'**ipotesi ancorata e falsificabile**, non un fatto.

#### I due blocchi

| | Blocco 1 — perimetro e accessi | Blocco 2 — architettura |
|---|---|---|
| **Canale** | asincrono: `questionnaire-<batch>.md` → DOCX → reimport, sul canale `CLARIFY` già collaudato | sincrono: sessione chat adattiva, la domanda N+1 dipende dalla risposta N |
| **Perché quello** | sono domande **fattuali** a cui il cliente deve andare a cercare la risposta (URL dei repo, nomi dei DB, chi firma cosa): una sessione sincrona diventerebbe un «ti faccio sapere» | sono domande **esplorative**: ciò che scopri dipende da cosa ti hanno appena detto |
| **Contenuto** | repo con URL e commit, DB con engine e ambiente, interfacce, batch, owner per asset, stato autorizzazioni, vincoli (on-prem, finestre, change control), **cosa è fuori perimetro e chi l'ha deciso** | nucleo comune + appendice per ruolo (sotto) |
| **Output** | `landscape.yaml` + claim `declared` con `topic: perimeter` | `interviews/<data>-<ruolo>-<slug-nome>.md` + claim `declared` con `topic ∈ architecture, criticality, risk, history` |
| **Gate** | `landscape.yaml` **deve validare**: senza, la catena 1-7 non parte | nessun gate: ciò che non si raccoglie diventa `status: gap` |

> **Chi possiede il round-trip.** Del canale CLARIFY si riusa il **formato** — generazione MD → DOCX → reimport, che il funzionale già conosce — non la skill: generazione e reimport del questionario di perimetro appartengono a `sdlc-asis-discovery`, che lavora sotto `as-is/discovery/` e non su una cartella Piano. `sdlc-clarify` resta intatta (§4.4).
>
> Il nome della trascrizione include lo slug del nome perché **è la chiave `declared_by.session`**: due architetti intervistati lo stesso giorno collidevano. Un file di sessione non si appende più dopo la chiusura della sessione.

#### `landscape.yaml`

Machine-readable perché `asis-scan` lo consuma; `.sdlc-local.json` resta flat e grep-parsabile per contratto, quindi un estate annidato non ci sta. **Ogni asset porta owner e stato di accesso**: è l'artefatto che §9 richiede e che oggi non esiste.

```yaml
perimeter:
  discovery_mode: interview        # interview | legacy-doc | degraded-3
  revalidated_at: 2026-09-20
  declared_by: { kind: person, role: solution-architect, date: 2026-09-20 }
  repos:
    - { id: app-back-end, url: …, commit_pin: 7f3a91c, language: java,
        owner: <team>, access: granted, access_evidence: f#3b8e }
  databases:
    - { id: CORE_ORA, engine: oracle-19c, env: pre-prod, owner: <team>,
        access: pending, probe_allowed: false,
        blocker: "DPA non firmato — richiesto a <nome> il 2026-09-18" }
  interfaces:
    - { id: IF_MIFID_OUT, kind: file-exchange, protocol: sftp-fixed-width,
        direction: outbound, counterparty: "<ente>", env: pre-prod,
        owner: <team>, access: unknown }
  batch:
    - { id: JOB_NAV_EOD, scheduler: control-m, declared_cadence: "23:00 gg lavorativi",
        owner: <team>, access: pending, blocker: "console Control-M non concessa" }
  out_of_scope:
    - { id: AS400_LEGACY, reason: "dichiarato fuori perimetro da <ruolo>", evidence: f#8c02 }
```

`access ∈ granted | pending | denied | unknown` · `probe_allowed` è **false di default** (invariante 4: mai profiling su produzione) · `access_evidence` è **obbligatorio solo per `access: granted`** e deve ancorare uno span che asserisce *l'autorizzazione stessa* — l'email o il verbale che la concede, versionato in `discovery/authorizations/<slug>.md` con la stessa regola di hashing delle trascrizioni. Un `granted` senza quello span è un `unknown` che si sta raccontando una storia.

**`out_of_scope` non è un dettaglio:** registra *ciò che ti hanno detto di non guardare, e chi te l'ha detto*. È la riga che serve quando a fine progetto salta fuori che il sistema di record era lì.

**È una proiezione, non una quarta sorgente.** L'invariante *«tutto è un render del ledger»* vale anche qui: `landscape.yaml` si **genera** dai claim `topic: perimeter`, un asset per claim, e i campi `access`/`blocker`/`owner` vengono dal claim corrispondente. L'unica copia scritta a mano ammessa è quella del **dataset demo** (§6, §7 passo 2), ed è un'eccezione dichiarata proprio perché lì i claim non esistono ancora.

**Precedenza su `.sdlc-local.json`.** Da oggi due file nominano i repo. La regola: `landscape.yaml` è **autoritativo** su identità, URL e commit pin dei repo; `.sdlc-local.json` conserva solo i marker piatti e la scelta dell'engine per tipo di repo (§9). Se i due insiemi divergono, il gate della fase 0 **fallisce** indicando la differenza: un perimetro ambiguo è peggio di un perimetro assente.

**Forma degradata (gradino ③).** Perché *«non blocca mai»* non sia una promessa vuota, il validatore accetta un documento con `discovery_mode: degraded-3`, `owner: unknown`, `access: unknown` ovunque, `declared_by: { kind: none, reason: no-interlocutor }` e nessun `access_evidence` — che infatti non serve, non essendoci alcun `granted`. Quel flag è ciò che fa comparire il banner **COPERTURA RIDOTTA** in testa a `assessment.md`: il degrado è registrato nel dato, non affidato alla memoria di chi legge.

#### Il questionario

**Nucleo comune, identico per chiunque** — è ciò che rende misurabile il disaccordo e genera i `conflict_group`:

> Qual è il cuore del sistema, se dovessi indicarne uno? · Cosa non toccheresti mai, e perché? · Cosa è morto? · Dove si rompe più spesso? · Qual è la parte che nessuno capisce più? · Quale regola di business sorprenderebbe un nuovo arrivato? · Cosa è già stato tentato e abbandonato? · Se dovessi riscriverlo, da cosa partiresti?

**Appendici per ruolo** — architetto: strati, seam, integrazioni, decisioni storiche · TL: dove è sepolto il debito, moduli a un solo autore · SME funzionale: perché esiste quella regola, casi limite, vincoli normativi · esercizio: cosa gira di notte, cosa si rompe, incident ricorrenti.

Per ogni risposta la skill chiede la **confidenza dichiarata** (*«l'hai visto o te l'hanno detto?»*) → `evidence.confidence`, sulla mappa chiusa di §4.1. E scrive la trascrizione **incrementalmente**: se il contesto si satura a metà sessione non si perde nulla, e l'ancora esiste già mentre la conversazione è in corso.

**Come si ricava la criticità.** Le prime due domande del nucleo (*«il cuore»*, *«cosa non toccheresti mai»*) sono lì apposta: da ciascuna risposta la skill estrae i moduli o le tabelle citati, li scrive nello `scope` del claim e assegna `criticality` sull'ordinale 0-3 di §4.1, **leggendolo all'intervistato per conferma** prima di persistere. Non è una stima del modello: è una risposta umana normalizzata, e l'intervistato l'ha vista.

**Il questionario esiste sempre come file.** Anche nel blocco 2, che è una chat, e anche al gradino ③, dove non lo compila nessuno: `questionnaire-<batch>.md` è versionato e hashato **prima** della sessione, con il nucleo comune per esteso, e ogni domanda porta a fine corsa un esito `answered | asked-no-answer | not-asked-no-interlocutor`. Senza questo file i `gap` non avrebbero un'ancora.

#### Regola dell'intervista alla cieca

La fase 0 (`AS-IS MAP`) gira **prima** di `SCAN` e non mostra all'intervistato alcun dato misurato. Non è pigrizia: un modello mentale raccolto prima della misura è falsificabile, uno raccolto dopo è una conferma del già noto.

Il criterio però è **cosa è stato mostrato**, non *cosa esiste su disco*: legarlo all'esistenza di `inventory.jsonl` renderebbe contaminata per sempre ogni intervista successiva alla prima scansione, e un sistema si intervista più di una volta.

> **Operativamente.** Il front-matter della trascrizione porta `contaminated: [<aree>]` — l'elenco delle aree su cui all'intervistato **sono stati mostrati dati misurati**, vuoto per default. Un claim nato in un'area contaminata è escluso dal calcolo della divergenza; tutti gli altri restano validi, e la divergenza si calcola su quelli. Se l'intervista avviene a scansione già fatta e l'intervistato ha visto il report, si dichiara `contaminated: [*]` e `slice-plan.md` scrive *perché* il secondo ranking manca invece di ometterlo in silenzio.
>
> Il **re-run di perimetro** non è mai contaminato: è il solo blocco 1, è fattuale (quali repo, quali accessi) e non c'è alcun modello mentale da proteggere.

#### Scala di degrado — la fase non blocca mai

| | Condizione | Comportamento |
|---|---|---|
| **①** | c'è un umano | intervista; `extractor: interview`, `method: stakeholder-declared` |
| **②** | nessun umano, c'è documentazione (wiki, vecchi BR, runbook) | la si ingerisce in `sources/` come `kind: declared` con `declared_by: { kind: document, title, doc_date, slug }`, `extractor: legacy-doc`, `method: legacy-doc`, `confidence 0.3` (max 0.4). Una documentazione stantia è precisamente ciò che le fasi 1-7 devono falsificare: *«il runbook dice che il batch gira alle 2; il crontab dice alle 23»* |
| **③** | né l'uno né l'altra (sistema orfano, autore in pensione) | censimento da fonti **esterne alla codebase** — listing dell'organizzazione Git, CMDB, console di scheduler ed ESB, ticketing — a partire dall'URL dell'organizzazione e da un token read-only presi da `.sdlc-local.json`; `landscape.yaml` in forma degradata; blocco 2 saltato; banner **COPERTURA RIDOTTA**; ogni domanda del nucleo rimasta scoperta diventa un claim `status: gap` che la **fase 7** porterà all'SME via CLARIFY quando qualcuno salterà fuori |

> **Il gradino ③ non legge il codice.** Le sue fonti stanno *attorno* al codice, non dentro: **la fase 0 non apre mai i file del repo** (le fasi 1-6 sì, ciascuna per la sua parte). Se un dato si ricava da un file di configurazione nel repo, quello **non** è un claim `declared` ma `kind: config-derived`, `method: static-read` — e in quanto misura, non è coperto dalla regola dell'intervista alla cieca, che protegge un modello mentale che al gradino ③ non esiste.

> **Come si ancora un `gap`.** Un claim `status: gap` della fase 0 è `kind: declared` con l'evidenza sulla domanda in `questionnaire-<batch>.md`, e il suo `statement` **ricalca l'esito della domanda alla lettera**: *«questa domanda è stata posta e nessuno ha saputo rispondere»* (`asked-no-answer`) oppure *«questa domanda non è stata posta: nessun interlocutore disponibile»* (`not-asked-no-interlocutor`). La distinzione non è pedanteria — la prima dice qualcosa sull'organizzazione, la seconda solo su di noi. `declared_by` è `{kind: person, …}` nel primo caso e `{kind: none, reason: no-interlocutor}` nel secondo. L'invariante 1 non si piega nemmeno per i buchi.

Il gradino ② è il più delicato: ingerire documentazione vecchia può riempire il ledger di finzione. Mitigazione dichiarata, non implicita — `declared ≠ confirmed`, confidence bassa per default, data in prima pagina in ogni render (§11).

#### Cosa consegna a `SCAN`

`slice-plan.md` guadagna due ranking e una sezione:

- **ranking A** — `churn × complessità × accoppiamento`, ciascun fattore normalizzato a **rank-percentile sulle slice** prima del prodotto, così nessuna unità di misura domina le altre. È il ranking **solo misurato**.
- **criticità di una slice** — `max(criticality)` fra i claim `topic: criticality` il cui `scope` interseca la slice. Nessuna intersezione ⇒ `0`.
- **ranking B** — `A × (1 + criticità/2)`, cioè un moltiplicatore `1.0 · 1.5 · 2.0 · 2.5` per i quattro livelli. Il coefficiente è il default, dichiarato e regolabile in `.sdlc-local.json`; ciò che non è negoziabile è che sia **scritto**, non a discrezione del run.
- **Δ rank** per slice, e la sezione **Divergenza dichiarato/misurato**: la query `kind=declared AND status=refuted` più le slice con `|Δ rank|` maggiore.

**Quando i due ranking non esistono.** Se non c'è alcun claim `topic: criticality` (gradino ③, o un'intervista che non ha toccato l'argomento), allora `B ≡ A`, tutti i `Δ rank` sono zero e la sezione Divergenza è sostituita da un blocco esplicito *«non calcolabile — nessuna criticità dichiarata»*. Stessa cosa, con la motivazione diversa, quando la sessione è `contaminated: [*]`. Il gate umano deve vedere **perché** manca il secondo ranking, non trovarne uno solo e dedurre che sia l'unico possibile.

Le slice che si spostano di più fra i due ranking sono, per costruzione, i punti in cui il modello mentale dell'architetto diverge dalla misura. Al gate umano — il momento in cui si decide cosa comprare — la divergenza smette di essere un paragrafo e diventa una riga di budget.

### 4.3 `sdlc-conductor`

Macchina a stati sul filesystem, senza logica di dominio. Legge `.sdlc-local.json`, `as-is/discovery/landscape.yaml`, `as-is/manifest.json`, `plans/{draft,todo,in-progress,done}/`, `CHANGELOG.md`, `PROGRESS.md`, `BUG_REPORT.md` e risponde *dove siamo · cosa manca · cosa conviene fare adesso*.

| Regime | Skill | Autorità |
|---|---|---|
| **Interattiva, umano nel loop** | `asis-discovery` (fase 0) | **prepara e instrada**: genera il questionario del blocco 1, verifica che `landscape.yaml` validi, apre la sessione del blocco 2. **Non concatena** — un'intervista si ferma per definizione |
| **Read-only, gate solo di contenuto** | le fasi as-is **1-7** | **concatena** davvero, *attraverso* i gate: le fasi 1, 2 e 7 hanno un ⏸ (quali slice · FK inferite · SME via CLARIFY), ma sono pause su **cosa scegliere**, non sull'avvio, e il conductor rientra da solo quando l'umano ha risposto (Rev. 4.1: ogni proposta, accettata o respinta, lascia la sua riga in `decisions.md`, e `apply --accept none` registra un rifiuto totale lasciando il ledger com'è). Il lavoro pesante avviene nei Workflow (sottoagenti, contesti separati), il corpo della skill vive poco, nessuna scrittura sul codice |
| **Mutanti, con gate umano** | `analyzer` · `executor` · `debug` · `merge` · `verifier` · `clarify` · `updater` | **solo instradare**: legge lo stato, propone il passo, invoca **su conferma** |

**Stato iniziale della macchina:** se `as-is/discovery/landscape.yaml` non esiste o non valida, il conductor instrada alla fase 0 e **la catena 1-7 non parte** — non ha il perimetro, non sa cosa clonare né a che commit.

Conosce tutte e 22 le skill; **agisce** solo dove non c'è nulla da rompere.

> Il **primo** regime è un'**eccezione dichiarata a D5**, non una svista. D5 stabilisce che le fasi as-is si concatenano perché read-only. La fase 0 (`AS-IS MAP`) è una fase as-is e non si concatena, e la ragione non è ciò che scrive — non scrive codice — né il suo gate: le fasi 1, 2 e 7 hanno gate e si concatenano lo stesso, perché il conductor le rientra. La fase 0 **non può essere avviata affatto** senza un interlocutore dall'altra parte, e questo nessun rientro automatico lo risolve. La mitigazione contro la saturazione del contesto è la scrittura incrementale della trascrizione (§4.2b): il contesto può perdersi, l'ancora no.

### 4.4 Aggancio alle 12 skill esistenti (e all'agente `sdlc-codebase-explorer`)

Un solo meccanismo: **`scripts/inject-asis-common.py`**, sullo stampo esatto di `inject-orchestration.py` — idempotente, con `--replace` per ri-sincronizzare ed evitare la divergenza silenziosa (rischio V5). Inietta `ASIS_PATH` e `LANDSCAPE_PATH` nel blocco path condiviso, più il lettore di `as-is/manifest.json`.

> Perché due path e non uno: il lettore iniettato apre il **manifest**, non l'albero. Senza un aggancio esplicito, una skill che deve conoscere il perimetro non lo raggiunge. Il manifest guadagna quindi anche un blocco di rinvio — `"discovery": { "landscape": "as-is/discovery/landscape.yaml", "landscape_sha": "…", "discovery_mode": "interview", "declared_claims": 47, "unverified_declared": 12 }` — così le skill che vogliono solo *sapere se c'è e quanto vale* non aprono lo YAML, e quelle che devono leggerlo hanno il path. Le uniche che lo leggono davvero sono `sdlc-profile-setup` (pre-fill) e `sdlc-analyzer` via `sdlc-impact`.

> ⚠️ **`sdlc-debug` hardcoda i path legacy nei corpi di fase (`:106`, `:475`).** Un reader aggiunto al blocco condiviso **non lo raggiunge**: quei due punti vanno toccati a mano.

| Skill | Cosa cambia | Guadagno |
|---|---|---|
| **`sdlc-analyzer` §3.2** (`:515`, `:528`) ⭐ | gli explorer **verificano un delta** invece di scoprire da zero; il fan-out `ultracode` si scopa ai soli layer che l'AFU tocca; PLAN.md guadagna *Perimetro toccato · Già presente (non implementare) · Non-regressione obbligatoria* da `sdlc-impact` | unica leva che fa **scendere** il costo al crescere della codebase; crolla il falso *"Mancante"* |
| **`sdlc-codebase-explorer`** | nuova **Modalità 3 — con mappa as-is** accanto alle due esistenti | Tabella 1 "Riepilogo Struttura" → lookup; Tabella 3 "Discrepanze Terminologiche" → deterministica |
| **`sdlc-profile-setup`** Step 6 | pre-compila glossario, stati entità e dominio dai fatti misurati; **repo, stack, owner e ambienti arrivano già da `discovery/landscape.yaml`** | gli Step 3-5 (codebase, auto-detect, conferma dello stack) partono da repo, stack e owner già noti, e lo Step 6 (dominio: glossario, regole, stati) diventa la conferma di una bozza invece di un'intervista a freddo — e le domande di perimetro non si fanno due volte alla stessa persona. *(Rev. 4: prima diceva «lo Step 5 diventa conferma», ma lo Step 5 conferma lo stack, non il dominio)* |
| **`sdlc-reviewer`** §3.3/§3.4 | il *"check leggero contro il codice"* diventa diff preciso su entità/enum/endpoint/state machine; i 9 cluster legali si chiudono con `already_present` da inventario | tabella D-XXX precisa a costo token ridotto; popola `legal_baseline.items[].status` invece di aprire OPEN_QUESTION inutili |
| **`sdlc-verifier`** | **L1**: il test inventory rende affidabile AC→test sul legacy. **L2**: il runbook as-is (boot, auth, rotte, ambienti, seed) è l'input mancante che oggi forza il fallback. I `parity/*.feature` sono taggati `@claim:AS-XXX-NNN` | il tag è la **join key**: un parity test rosso inietta `T-VER-NN` ancorato al claim violato |
| **`sdlc-estimator`** | l'historian smette di applicare `1.0x` quando `plans/done/` è vuoto: moltiplicatore da segnali legacy reali (LOC/modulo, coupling, coverage attuale, dead code) | oggi il primo Piano su un legacy si stima **come greenfield** |
| **`sdlc-debug`** | localizzazione per lookup `feature→modulo→file`; routing per-modulo | oggi c'è **un solo** `tech_stack.backend.framework` per progetto |
| **`sdlc-merge`** | ordine impact-aware e conflitti semantici alimentati dal grafo di ownership | è l'input che li rende trattabili su un core legacy condiviso |
| **`sdlc-updater`** | due nuovi delta: **drift as-is** (*"il codice si è mosso sotto di noi?"*) e **drift di perimetro** (*"è comparso un repo, è cambiato un accesso, `landscape.yaml` è scaduto?"*, che riapre il solo blocco 1 della fase 0 con un questionario di delta); §2.3 si riduce a re-scan dei soli moduli toccati | riusa il motore di delta per-ID esistente |
| **`sdlc-brandkit`** | `fe/tokens.json` (DTCG) sostituisce il `brand.md` scritto a mano | design contract **misurato** invece che dichiarato |

**`sdlc-impact`** è la superficie di query. Input: un'AFU, una feature, una tabella, un endpoint, un range di commit. Output: blast radius (moduli · tabelle · endpoint · schermate · interfacce · batch), il set di test di non-regressione, la lista *già presente*. La invocano `analyzer`, `estimator`, `merge`, `debug` — non l'umano.

### 4.5 Estensione del contratto AFU (cross-team)

Nel front-matter dell'AFU e su ogni `### F-NN`:

```yaml
baseline: { asis_manifest: as-is/manifest.json, commit: 7f3a91c }
```
```
### F-01 — Calcolo dividendi esteri
disposition: modified          # new | modified | unchanged | removed
as_is_ref: [AS-DIV-007, AS-DIV-011]
```

Nel manifest, due chiavi nuove. **La root è `additionalProperties: false`**: lo schema va toccato **prima**, altrimenti `ajv` blocca alla Domanda 0 di `sdlc-reviewer`.

```json
"baseline": { "asis_manifest": "as-is/manifest.json",
              "commit": "7f3a91c", "coverage_at_capture": 68 },
"disposition_index": { "F-01": "modified", "F-02": "unchanged", "F-03": "new" }
```

`disposition_index` sta nel manifest perché a valle si legge **senza parsare il markdown** — stessa ragione per cui esiste `feature_index`. Le due chiavi sono opzionali ma **obbligatorie insieme**: `baseline` senza `disposition_index` è un manifest malformato.

**Rubrica di gate delta-scoped** — la congiunzione GO passa da 8 a **11** termini nel ramo brownfield:

| Cambia | Come |
|---|---|
| copertura | calcolata **solo** su `F-NN` con `disposition ∈ {new, modified}` |
| `ui_contract` hard-gate ≥80 | **sospeso** quando lo `screen_index` del delta è vuoto |
| +9° termine | ogni feature `modified`/`unchanged` porta ≥1 `as_is_ref` **risolvibile nel ledger** *e* con `status ∈ {confirmed, inferred}` → token `baseline:unresolved-ref` se non risolve, `baseline:declared-ref` se risolve a un claim solo **dichiarato** (warning: si sta costruendo su una parola), `baseline:refuted-ref` se risolve a un claim **`refuted`** — e quello è **NO-GO duro**: un'AFU che cita come baseline un fatto che la misura ha smentito è sbagliata alla radice |
| +10° termine | freschezza: se il commit pin è dietro HEAD sui moduli toccati → token `baseline:stale` |
| +11° termine | **copertura**: `baseline.coverage_at_capture` esiste nel manifest ma **oggi non lo legge nessun termine del gate** — un'AFU brownfield costruita su una baseline al 40% passa pulita. Diventa un termine: sotto una soglia dichiarata in `.sdlc-local.json` (default **80%**) → token `baseline:low-coverage`; e se il blast radius calcolato tocca il **confine della regione non analizzata** → `baseline:truncated-radius`, **NO-GO duro** perché il perimetro di non-regressione non è calcolabile |

> **Sfumatura che conta.** `unchanged` significa *"non lo costruisco"*, **non** *"non lo testo"*. Se una feature `unchanged` cade nel blast radius entra nel perimetro di **non-regressione** pur restando fuori da quello di implementazione. Sono due perimetri distinti e il piano deve tenerli separati.

**Superficie toccata lato Solaria:** `merge-functional-author` (output contract ramo `[afu]`), `merge-functional-gate` (decision rule), `Super SDLC Orchestrator` §7 (chiavi del manifest), i due template `afu-feature-first-template{,.en}.md`, `plugins/sdlc-suite/templates/afu-manifest.schema.json` (+ mirror), e **`union-agents/_CONTRACT.md` §2/§3/§5**. Fixture di validazione in `.github/workflows/verify.yml`. Per portare le AFU esistenti al nuovo formato si riusa il protocollo **MIGRATE-TO-FEATURE-FIRST**, già precedente di migrazione strutturale.

---

## 5. Bonifica preesistente (prerequisito)

| # | Difetto | Evidenza (verificata 2026-09-15) | Fix |
|---|---|---|---|
| **B1** | path del manifest: plan root ovunque, ma `requirements/afu-manifest.json` nella **modalità standalone** dell'analyzer | glob su plan root: `analyzer:280`, `reviewer:276`, `updater:263`; produttore: `00-afu-orchestrator:478` (*"at the plan root"*). Anomalia: `analyzer:380`, `:594`, `:595` | si fissa **plan root**; si correggono le 3 righe dell'analyzer. **Prima** di aggiungere `baseline{}` |
| **B2** | `PROFILE.json`: tre shape incompatibili, `$schema` verso file inesistenti | brownfield / greenfield / quella documentata nello Step 8.2 | schema vero + riconciliazione. **Prerequisito** del pre-fill dello Step 6 |
| **B3** | `references/` scritto e mai letto | scrittura: `profile-setup:324`, `:330`. Nessun lettore (il *"File di riferimento"* di `executor:636` punta a file di codice, non a quella cartella) | gli si dà un lettore: diventa la landing zone degli estratti as-is curati che l'executor passa ai sottoagenti |
| **B4** | `DATASET_PATH` assegnato in **7 skill** e mai dereferenziato | `analyzer:87`, `clarify:99`, `estimator:79`, `executor:77`, `progress-report:75`, `reviewer:93`, `updater:77` (solo assegnazioni, zero usi) | `inject-asis-common.py` gli mette accanto `ASIS_PATH` **e** decide la sorte di `DATASET_PATH`: o si usa o si toglie |

> **Non è un difetto** (verificato, contrariamente a quanto emerso in analisi): `mockup-coherence-report.md` e `a11y-report.md` **hanno** un lettore — `sdlc-analyzer:474` e `sdlc-reviewer:334` li escludono esplicitamente dal set dei requisiti e li ammettono come evidenza di supporto.

---

## 6. Dataset demo brownfield

`solaria-agents/datasets/creditiva-brownfield/` esiste ma è **solo documenti di input**: non c'è codice su cui far girare le fasi. Serve la gemella di `note-spese-trasferte` (la demo greenfield del flusso fuso), con una codebase vera.

**Scelta: sintetizzarne una piccola e deliberatamente legacy** (~3-5k LOC), non vendorare un progetto open source (licenze, rumore, e non controlleremmo i difetti). Deve contenere di proposito:

- un DB **senza FK dichiarate**, con una tabella di lookup, una di audit e **una morta**;
- una regola di business nascosta in una **stored procedure** (il caso che l'analisi del solo codice applicativo non vede);
- un modulo BE raggiungibile solo per **reflection** (il falso positivo del dead code);
- un FE datato con validazioni duplicate client/server **in conflitto** (il caso `conflict_group`);
- un **batch** schedulato e uno **scambio file a lunghezza fissa** verso un sistema esterno;
- naming incoerente fra DB e codice (il caso della Tabella 3 "Discrepanze Terminologiche").

**Per esercitare anche la fase 0** servono, scritti a mano, gli input che nella realtà verrebbero da una persona:

- un `discovery/landscape.yaml` con almeno un asset `access: pending` e una voce `out_of_scope`;
- una **trascrizione seminata** con due claim `topic: criticality` — uno che la codebase conferma e **uno che smentisce** (il caso «mi hai detto Ordini, il churn dice Fatturazione»), così il ribaltamento `declared → refuted` ha una regressione;
- due claim `declared` **in contraddizione fra loro**, per far nascere un `conflict_group`;
- un **documento legacy stantio** che il codice contraddice — il caso «il runbook dice 02:00, il crontab dice 23:00» — per il gradino ②;
- una domanda del nucleo lasciata senza risposta, per il claim `status: gap`.

Accanto, l'**output atteso** (golden): ledger, coverage, capability map, e per la fase 1 uno `slice-plan.md` con **entrambi i ranking**, i `Δ rank` e la sezione Divergenza. Così ogni modifica alle fasi ha una regressione misurabile invece di un giudizio a occhio.

---

## 7. Ordine di costruzione

Stesso schema che ha funzionato per l'orchestrazione (`docs/ORCHESTRATION_INTEGRATION_DESIGN.md` §11: *valida prima su una skill, poi moltiplica*).

| | Passo | Perché lì |
|---|---|---|
| 1 | **Bonifica** B1-B4 | prerequisito: B1 blocca `baseline{}`, B2 blocca il pre-fill |
| 2 | **Contratti dati** — schemi `claims`/`evidence`/`manifest` **+ `landscape.yaml`** + `inject-asis-common.py` | spina dorsale: tutto ci si appoggia. Lo *schema* di `landscape.yaml` entra qui perché `asis-scan` lo consuma. Qui entrano anche le **fixture scritte a mano** del dataset demo (§6): `landscape.yaml` più i claim `declared` seminati, senza i quali il pilota non può esercitare il ranking B |
| 3 | **Pilota: fase 1 + fase 3** (`asis-scan` + `asis-backend`) sul dataset demo | la fase BE è la più difficile (estrazione delle regole): se il modello di ledger ed evidenza regge lì, regge ovunque. Con le fixture del passo 2 il pilota copre **entrambi** i ranking e la sezione Divergenza; ciò che resta al passo 5b è solo la *raccolta* dei claim dichiarati, non il loro uso |
| 4 | **`sdlc-impact` + aggancio a `sdlc-analyzer` §3.2** | ROI più alto ed **è misurabile**: `scripts/golden-compare-gap.py` esiste già |
| 5 | Le altre fasi: **db · fe · int · capabilities · spec** | in parallelo, sullo stampo del pilota |
| **5b** | **`sdlc-asis-discovery`** (la skill: questionario, conduzione, degrado) | **fuori dal pilota di proposito.** Non ha dipendenze tecniche da validare — è un questionario più una conduzione — e il suo valore si misura solo su un cliente vero, non su un dataset sintetico. Ciò che *sì* serve presto è il suo schema, ed è già al passo 2 |
| 6 | **`sdlc-conductor`** | ha senso solo quando c'è qualcosa da orchestrare |
| 7 | **Estensione contratto AFU + gate delta** | per ultimo: va **negoziato con l'altro team**, e a quel punto avremo `AS-ID` veri da citare |

**Rev. 4: ordine effettivo e piani.** Il mazzo del 2026-12-17 (*Context phase — Skills build plan*, traguardo 11 gennaio) divide il lavoro in **nove attività** e sposta `sdlc-impact` **dopo** le cinque fasi, perché il blast radius ha senso solo su un grafo che contiene già db, fe e int. La corrispondenza con la tabella qui sopra: attività 1 = passo 1 · 2 = passo 2 · 3 = §6 (dataset demo) · 4 = passo 3 · 5 = passo 5b · 6 = passo 5 · 7 = passo 4 · 8 = passo 6 · 9 = §8. Il passo 7 (contratto AFU) **resta fuori da questa finestra**, come dice il mazzo. Il piano è diviso per attività: indice in `docs/superpowers/plans/2026-12-19-context-00-indice.md`.

**Roster finale: 12 → 22 skill.**

```
sdlc-conductor          orchestratore/router, trigger larghi, macchina a stati
sdlc-asis-discovery     fase 0   perimetro + accessi + architettura dichiarata (umano)
sdlc-asis-scan          fase 1   inventory + slice plan costato, doppio ranking (zero LLM)
sdlc-asis-db            fase 2   schema, FK inferite, CRUD matrix
sdlc-asis-backend       fase 3   simboli, grafo, regole di business, tx, job
sdlc-asis-frontend      fase 4   schermate, navigazione, campi, token
sdlc-asis-integrations  fase 5   catalogo interfacce, contratti, file exchange
sdlc-asis-capabilities  fase 6   capability map + traceability
sdlc-asis-spec          fase 7   render AFU-ASIS + domande all'SME (via CLARIFY)
sdlc-impact             query    blast radius + test di non-regressione
```

I **trigger larghi in linguaggio naturale** li possiede il conductor; le skill di fase hanno trigger **stretti ed espliciti** (`/sdlc-asis-db`) e sono normalmente invocate da lui. Meno collisioni di adesso, non di più.

---

## 8. Verifica

- **Golden test, il debito da saldare.** Il golden test `classic` vs `deep` dell'orchestrazione **fu saltato** per costo token, e il design doc lo dichiara *"la verifica raccomandata prima di affidarsi alla modalità deep in produzione"*. Qui si esegue, nella variante che conta: **con as-is vs senza**, su `sdlc-analyzer`, misurando i falsi *"Mancante"*. Strumento: `scripts/golden-compare-gap.py` (esistente).
- **Fixture di schema** nel gate CI `.github/workflows/verify.yml`: manifest con e senza `baseline{}`, `disposition_index` coerente e incoerente, claim orfano (deve fallire), gate delta-scoped GO e NO-GO. Per la fase 0, **deve fallire**: claim `kind: declared` senza `declared_by`; claim `status: refuted` senza `refuted_by`; `access: granted` senza `access_evidence`; `method: legacy-doc` con `confidence > 0.4` e `human_verified` assente; `landscape.yaml` il cui insieme di repo diverge da `.sdlc-local.json`. **Deve passare**: `landscape.yaml` valido minimo; `landscape.yaml` in forma `discovery_mode: degraded-3` (tutti `unknown`, nessun `access_evidence`); un claim con due revisioni, di cui la proiezione *last-rev* è l'unica che conta. Per il gate delta (§4.5): `as_is_ref` verso un claim `refuted` → **NO-GO**, verso un claim `declared` → GO con token `baseline:declared-ref`.
- **Precision campionata**: 20-30 claim per slice validati a mano sul dataset demo; precision accettata registrata separatamente dalla self-confidence.
- **Precision dell'intervista** — la metrica nuova che la fase 0 rende possibile: quota di claim `kind: declared` che le fasi 1-7 promuovono a `confirmed` sul totale di quelli che *hanno potuto* toccare. Si pubblica in `COVERAGE.md` accanto alla precision del modello, e si legge come indice di affidabilità della fonte umana — non come voto sulla persona. I `declared` che nessuna fase ha potuto toccare si contano a parte come *dichiarato non verificato*.
- **Workflow `.js`**: oggi **non hanno nessun test**. Minimo: `node --check` in CI + un dry-run con agent stub.
- **Egress dry-run**: eseguire una fase completa con egress bloccato, per scoprire le dipendenze nascoste (plugin da Maven Central, regole Semgrep `--config auto`, telemetria, embedding hosted).
- **Filtro dei dati personali (invariante 3, Rev. 4).** Fixture che **devono** uscire redatte: un letterale email, un IBAN, un codice fiscale e un numero di carta valido per Luhn dentro un frammento di codice; un `INSERT … VALUES` di seed, che deve arrivare senza valori. Fixture che **deve** essere bloccata: un payload che dopo la redazione contiene ancora un match. Per ogni prompt, una riga in `as-is/egress-log.jsonl` senza contenuto.
- **Completezza del grafo (invariante 7).** È l'unica verifica che protegge dal fallimento *silenzioso* di `sdlc-impact`. Sul dataset demo, con un arco noto rimosso a mano da `edges.csv`: `sdlc-impact` **deve** segnalare il radius come troncato, **non** restituire un risultato pulito. In CI: un test che confronta i simboli in `be/symbols.jsonl` con i nodi in `graph/nodes.csv` e fallisce se un simbolo dell'inventario non ha un nodo. E la definizione mancante — *cosa conta come «coperto»* (file aperto? simbolo estratto? claim emesso?) — va fissata qui, altrimenti `COVERAGE.md` pubblica un numero senza semantica.

---

## 9. Vincoli duri

**Egress / on-prem.** Il codice non lascia il perimetro: nessun SaaS di modernizzazione è utilizzabile. Nei prompt entrano solo metadati derivati, con log. Profiling DB con hashing salato in uscita dalla DB zone (le inclusion dependency si conservano sotto trasformazione iniettiva; si perdono le feature basate su distribuzione/ordinamento).

**Licenze e governance.** CodeQL su repo privati richiede licenza GitHub Code Security → default a strumenti liberi. Oracle AWR/ASH richiede Diagnostics Pack. Mai profiling su produzione: copia ripristinata / standby / job di estrazione con resource governor, concordato **per iscritto** prima del giorno 1. PL/Scope richiede una finestra di ricompilazione e spazio SYSAUX, e non vede unità WRAPped. Crawling e scraping solo su non-prod, con account read-only e sign-off di change control. **Secret scanning obbligatorio** su DB link, config ESB, netmap MFT e job scheduler prima di committare qualunque artefatto. Lo **stato di ogni autorizzazione** vive in `as-is/discovery/landscape.yaml` (`access`, `blocker`, `probe_allowed`), non in una casella di posta: è l'unico punto in cui *«concordato per iscritto prima del giorno 1»* diventa verificabile da una macchina.

**Capacità di review SME.** Batch cap 20-40 item ranked, con estratto di codice, risposta proposta e opzione *"non lo so"*. Riusare il canale CLARIFY/DOCX che il funzionale già conosce. Misurare il tasso di accettazione.

**Tempo degli intervistati.** Per la fase 0 la risorsa scarsa non sono i token: è il tempo di una persona che ha un altro lavoro. Il budget si dichiara in **minuti**, il blocco 1 è asincrono apposta per non consumarli, il nucleo comune resta a 8-10 domande e le appendici per ruolo sono opzionali. Una fase 0 che chiede mezza giornata all'architetto non verrà eseguita due volte.

**Scala.** Mai offrire un run di **interpretazione LLM** non limitato: il primo output è `inventory` + `slice-plan` **costato**, con gate umano. Lo **scheletro deterministico**, invece, si esegue sull'intero perimetro dichiarato fin dal primo run (invariante 7) — l'inventario non è la cosa da limitare, è lo strumento che *rende possibile* limitare. Le slice si tagliano sui **seam**, non sulle directory. Context window: progettare dall'inizio per retrieval su grafo + chunking per slice — retrofittarlo dopo è una riscrittura.

**Stack legacy misti.** Matrice di copertura per linguaggio **esplicita**, con dichiarazione di dove la fedeltà scende a "solo simboli". Un solo engine per tipo di repo, dichiarato in `.sdlc-local.json`, così i run sono riproducibili e i workflow non si ramificano su tooling ad hoc.

**Freschezza.** Chiave `{blob_sha, extractor_version, prompt_version}`. Il refresh solo-diff perde l'analisi cross-file: schedulare un **full re-index periodico** e diffarlo contro lo stato incrementale.

**Invarianti della suite da non rompere.** Single-writer sugli artefatti; niente auto-commit sulle repo di codice; explorer strettamente read-only; `.sdlc-local.json` flat e grep-parsabile (`grep -oP`, no `jq`), Git Bash su Windows; artefatti dev-facing EN, prompt IT, CLARIFY bilingue; i workflow `.js` non fanno I/O e ritornano **proposte**, mai scritture, sempre `partial: true`; root del manifest AFU `additionalProperties:false`; `dataset/` è Solaria-owned e read-only per il tech.

---

## 10. Fuori perimetro (lavoro successivo)

- **Ponte R19** — `functional-manifest.json` (flusso STANDARD dell'altro team) → `afu-manifest.json` (plan root). Oggi **nessuna skill sa ingerire un pacchetto STANDARD**: `sdlc-analyzer` fa glob su `plans/todo/*/afu-manifest.json`, mentre un run STANDARD produce `functional-manifest.json` sotto `SDLC/{PROJECT}_{ts}/` e, dopo il Publisher, `docs/functional-specification/` in root. Aggravante: il Publisher vieta il push diretto e apre una sola PR, quindi il pacchetto è invisibile finché un umano non merga. Fonte: `solaria-agents/FUSION-GAP-REPORT.md` §9.2 e R19.
- **Fusione as-is ↔ `PROFILE.json`** in un artefatto unico (D7 la rimanda esplicitamente).
- **Strato runtime** oltre l'arricchimento base: correlazione log/tracce/deploy per l'incident investigation.

---

## 11. Rischi noti

| Rischio | Mitigazione |
|---|---|
| **Precision bassa** dell'estrazione delle regole (48-90% in letteratura) | claim `inferred` di default, promozione solo con evidenza o validazione SME; precision campionata e pubblicata in `COVERAGE.md` |
| **Costo fuori controllo** su estate grandi | fase 1 (`asis-scan`) obbligatoria con slice plan costato e gate umano; costo effettivo registrato per slice |
| **Analisi che marcisce** | freschezza deterministica su tripla chiave + `sdlc-updater` che rileva il drift + full re-index periodico. Per le fonti non-codice, dove nessun blob cambia: chiave su `span_sha256` e **scadenza per età** dei claim `declared` (default 12 mesi), più `revalidated_at` su `landscape.yaml` (§4.1) |
| **Rubber-stamping dell'SME** | tasso di accettazione misurato; vicino al 100% = segnale di allarme, non di qualità |
| **Il cliente legge il ledger come verità assoluta** | `status` e `confidence` sono in prima pagina in ogni render; il banner *COPERTURA RIDOTTA* dichiara per iscritto cosa non è stato verificato |
| **Negoziazione col team Solaria sul contratto AFU** | è il passo 7 apposta: si arriva con `AS-ID` reali e un dataset demo funzionante, non con una proposta astratta |
| **Documentazione legacy ingerita come se fosse un fatto** (gradino ② del degrado) | il `kind` resta `declared` **per sempre**, anche dopo la conferma: ciò che si promuove è lo `status`, mai l'origine, quindi in ogni render resta leggibile che quel fatto è nato da una wiki. `confidence 0.3` (max 0.4, imposto dallo schema), `doc_date` obbligatorio e in prima pagina; le fasi 1-7 la falsificano alla prima occasione. Una wiki di sei anni fa è una fonte, non una verità |
| **Nessuno da intervistare** (sistema orfano, autore in pensione) | la fase 0 **non blocca mai**: scala di degrado a tre gradini (§4.2b). Il debito di conoscenza diventa claim `status: gap` espliciti, non silenzio |
| **Il prior dell'architetto sposta la spesa nella direzione sbagliata** | al gate di `SCAN` si mostrano **due ranking**, misurato e pesato, con il `Δ rank`: chi compra vede esattamente quanto l'opinione ha mosso il budget |
| **Intervista contaminata** dai dati già misurati | se `inventory.jsonl` esiste quando la fase 0 parte, la sessione si marca `contaminated: true` e **la divergenza non si calcola**: meglio non misurarla che pubblicarne una falsa |
| **Il claim `declared` letto come misura** | `kind` e `status` sono in prima pagina in ogni render, come per gli altri claim; `COVERAGE.md` pubblica a parte il conteggio *dichiarato non verificato* |
| **Grafo parziale che sotto-riporta il blast radius in silenzio** ⭐ | il rischio più grave del design, e fino al 2026-09-16 non era scritto: un arco assente non ha riga, quindi non ha `confidence`, quindi nessuna query lo segnala. Mitigazione: **invariante 7** (scheletro whole-perimeter), il termine `baseline:truncated-radius` come NO-GO duro (§4.5), e il test di completezza del grafo in §8. Sullo scheletro si ottimizza la **recall**, non la precision |
| **22 skill: collisione di trigger** | trigger larghi solo al conductor, trigger stretti ed espliciti alle fasi |

---

## 12. Provenienza

Il design poggia su una mappatura del repo e una ricerca eseguite il 2026-09-15 con un workflow a 11 agenti (643 tool call, ~2M token): 6 agenti di mappatura (le 12 skill, i 7+15 agenti Solaria, i doc di integrazione, lo stato brownfield attuale, la house style dei workflow, gli asset grafo) e 4 di ricerca (data layer, backend, frontend+integrazioni, metodologia code-to-spec), più una sintesi.

**Le affermazioni della sintesi sono state ri-verificate a mano prima di entrare in questo documento.** Due non hanno retto e sono state corrette: (a) i report coherence/a11y **hanno** un lettore (`analyzer:474`, `reviewer:334`); (b) l'incoerenza sul path del manifest è confinata alla modalità standalone dell'analyzer, non è un conflitto di contratto. Chi esegue questo spec applichi lo stesso criterio: **greppa il testo citato**.

Materiale esterno usato come sorgente di idee, non come vincolo: una presentazione interna (il flusso spec-driven brownfield: CONST/PROFILE derivati, riepilogo funzionale as-is, requisiti come delta, piano limitato al perimetro, test di non-regressione), e due documenti del cliente sulla strategia e sui casi d'uso dell'AI.

**Rev. 2 — la fase `DISCOVERY`** (2026-09-15). Origine: il team, lavorando a una presentazione interna, ha aggiunto alla slide *«Foundation: from code to specifications»* una colonna `DISCOVERY` con tre deliverable proposti (`landscape.yaml`, `assessment.md`, `risks.md`), una banda *Assessment* e il livello di automazione più basso del mazzo. Quella proposta è stata trattata come **input, non come decisione**, e messa alla prova in una sessione di brainstorming che ha prodotto **otto decisioni**: (1) due blocchi in una fase; (2) interamente prima di `SCAN`, deliberatamente alla cieca; (3) i fatti dichiarati nello **stesso** ledger; (4) blocco 1 asincrono su DOCX, blocco 2 in chat adattiva; (5) tre output, con gli accessi di prima classe dentro `landscape.yaml`; (6) scala di degrado a tre gradini, mai bloccante; (7) la criticità dichiarata pesa sul ranking, ma al gate si vedono due ranking affiancati; (8) nucleo comune più appendici per ruolo. I tre deliverable proposti dal team sono **sopravvissuti alla revisione**, ridefiniti: `landscape.yaml` da render a *configurazione consumata da `SCAN`*, `risks.md` ristretto ai soli rischi **dichiarati**, `assessment.md` invariato.

**Rev. 3 — l'invariante 7** (2026-09-16). Origine: una bozza di slide per il cliente affermava *«You never analyse everything: only the part you are about to change»*. L'utente ha obiettato che lo scopo dovrebbe essere analizzare **tutto** il sistema, almeno al primo run. Una verifica a quattro lenti (testo della spec, costo a scala, intento del cliente, impatto a valle) ha dato ragione a lui **e torto a entrambe le letture iniziali**:

- il cliente non chiede solo copertura totale, **senza di essa quattro dei suoi casi d'uso sono impossibili** — §5.1 *Automated Impact Analysis* («before any change … affected services») definisce un insieme che sta **fuori** dalla parte che si sta cambiando, §5.9 (dead code, duplicati) e §5.11 (*documentation coverage*) sono predicati globali per costruzione, e la *Strategic Vision* ripete **otto volte** la parola «every»;
- ma **la spec non diceva quello che si credeva dicesse**: l'invariante 5 non contiene alcuna parola di scope, e lo split era portato soltanto dalla posizione di due parole in §4.2 (`interpretazione LLM **sulla slice**`), dal layout a due colonne della tabella e dal letterale *«nessuna»* nella colonna LLM della fase 1. Per le fasi 2-6 era **genuinamente indeciso**, e l'ordine delle fasi remava contro (il gate «quali slice» sta a valle della fase 1, a monte del grafo della fase 3);
- il vincolo *«mai offrire un run non limitato»* era **già sovra-generalizzato dentro la spec**: asserito due volte, giustificato una sola, dalla riga di costo dell'**LLM**. Di costo deterministico §2.3 non ha mai avuto una misura.

Da qui l'invariante 7 e le sue conseguenze: due eccezioni dichiarate (fase 2 combinatoria, fase 4 runtime), il grafo grezzo spostato in fase 1 per chiudere la circolarità dell'`accoppiamento`, l'11° termine del gate delta che finalmente legge `coverage_at_capture`, e il test di completezza del grafo in §8. Corretto anche un errore di redazione della Rev. 2 (*«la fase 1 resta l'unica che apre i file»*, §4.2b).

**Rev. 4 — CONTEXT** (2026-12-19). Origine: il mazzo del 2026-12-17 (*Context phase — Skills build plan* e *Plan to 11 Jan*) chiama la fase **Context** e la fase 0 **As-is map**, e lascia invariati i nomi tecnici delle skill (`sdlc-asis-*`). La revisione allinea i nomi (§0 punto 6) senza toccare cartelle, chiavi o skill. Chiude anche i punti che l'handoff del 2026-09-17 lasciava aperti prima del piano: il buco dell'invariante 3, che ammetteva snippet SQL e quindi i dati personali scritti nel codice (D12); `card_hashes`, citato e mai definito; l'enum di `extractor`, mai scritto per esteso; il titolo di §4.4, che contava un agente fra le 12 skill. Corregge infine l'esempio di evidenza dell'intervista in §4.1, che usava `confidence 0.6`, un valore fuori dalla mappa chiusa scritta subito sotto. Fissa infine l'ordine effettivo di costruzione sulle nove attività del mazzo (§7).
