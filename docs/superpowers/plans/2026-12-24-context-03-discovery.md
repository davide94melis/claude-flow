# `sdlc-asis-discovery`, fase 0 AS-IS MAP (fase CONTEXT) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** costruire la fase 0 del motore as-is: la skill che raccoglie perimetro, accessi e architettura dichiarata (intervista, documentazione legacy o censimento esterno), li scrive nel ledger come claim `declared` ancorati, e da quei claim **genera** `landscape.yaml`, `assessment.md` e `risks.md`, con il gate che apre la catena 1-7; più la bonifica dei riferimenti a `const-schema.json`.

**Architecture:** il codice deterministico vive in moduli `sdlc_asis/discovery_*.py` richiamati da `cli_discovery.py`; ogni comando scrive solo file sotto `as-is/discovery/` (ancore: questionari, trascrizioni, risposte, documenti) o sotto `as-is/.work/discovery/` (file di lavoro). La skill (il main loop, cioè il modello) conduce l'intervista e normalizza le risposte in un **file di item** validato da uno schema; `discovery-propose` lo trasforma in proposte, e il ledger lo scrive solo `apply`. Dopo `apply` il renderer della fase rende `landscape.yaml` (proiezione dei claim `topic: perimeter`), `assessment.md`, `assessment.en.md` e `risks.md`, e rinfresca il manifest. Nessuna rete e nessuna chiamata a un modello nel pacchetto; `pandoc` e la rete del gradino ③ stanno solo nella skill.

**Tech Stack:** Python 3.12 (CI su 3.11), stdlib + jsonschema + pyyaml, pytest; JSON Schema draft-07 senza `$ref`/`oneOf`; lettura DOCX con `zipfile` + `xml.etree` (stdlib).

**Spec:** `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4.1): §4.1 (forma del claim, `scope`, `declared_by`, `conflict_group`, confidence delle fonti non-codice, immutabilità dello span), §4.2b (fase 0 per intero), §4.3 (stato iniziale del conductor), §6 (fixture della fase 0), §8 (fixture che devono fallire o passare), §9 (tempo degli intervistati, segreti). Vincolanti anche i [contratti fra le corsie](../specs/2026-12-22-context-contratti.md) (§5 sottocomandi, §6 proprietà, §8 atterraggio, §9 golden) e l'[estratto delle decisioni](../context-decisioni-vincolanti.md).

## Global Constraints

Valgono i Global Constraints dei piani 01, 02 e 02b e l'estratto delle decisioni R1-R95. In particolare:

- **Branch e atterraggio:** il piano si lavora su branch brevi `ctx/a-03-<n>` da `feat/context-phase` aggiornato; si atterra con rebase, suite completa verde (3.12, e 3.11 prima di ogni push), `git merge --ff-only`, push. La replica su `claude-flow` la fa l'orchestratore della corsia A dopo ogni atterraggio, con la CI verde, un commit alla volta (`mirror_commit.sh`).
- **Commit:** `<tipo>(<ambito>): <descrizione>`, chiuso dalla riga `Co-Authored-By: Claude <noreply@anthropic.com>`; `git add <percorsi>`, mai `-A`.
- **Nessun `python -I`** e nessun path in stile `/c/Users/...` passato a Python. I test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cwd temporanea con `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` tolti (R19). Mai `rm -rf` di una cartella non creata dal test.
- **Testo del pacchetto in inglese** (messaggi, docstring, statement generati, `landscape.yaml`, `risks.md`); `SKILL.md`, documenti, domande del questionario e `assessment.md` nella lingua d'interazione (`it` o `en`), con copia `assessment.en.md`.
- **Scrittura:** ogni file si scrive con `write_bytes(text.encode("utf-8"))`, LF, a capo finale; append solo con `writer.append_lines`. **Nessun orologio** in un file confrontato dai golden: le date vengono da argomenti `--date`, dai claim o dai front matter.
- **File toccati sotto le 800 righe**, con due eccezioni dichiarate: `egress.py` (923 righe) **non si modifica** (si usano solo `redact` e `build_payload`, pubbliche); le skill `sdlc-analyzer`, `sdlc-debug`, `sdlc-executor` (oltre 800) si toccano solo nel Task 2, con modifica a saldo zero di una riga. La `SKILL.md` della fase 0 resta **sotto le 400 righe** (`ctx_helpers.MAX_LINES`).
- **Il pacchetto non fa rete e non chiama `pandoc`.** I test che userebbero `pandoc` lo saltano con `shutil.which("pandoc") is None` (in CI non c'è). Nessun token in un file, in `argv` stampato, in un payload o in una proposta.
- **Demo congelato:** niente modifiche sotto `examples/ordini-fatturazione-brownfield/code/` e `specs/`, né a `expected/traps.yaml`, `regen_golden.py`, `run_pipeline` e ai golden `phase1/`, `phase3/`, `phase3-llm/`. Il `validate` del demo resta `OK`.
- **Proprietà:** tutti i file toccati sono della corsia A (contratti §6); `bridge.py` e `bridge_common.py` non si toccano.
- **Nessun nome di cliente e nessun path assoluto** nei file (il codice si replica byte per byte su `claude-flow`, pubblico). I nomi nelle fixture sono inventati.
- **Sottoagenti su Sonnet**, revisione finale compresa (R4).

### Decisioni di piano

Numerate per piano (R87). «La spec tace, deciso qui» vuol dire che la spec non dà la regola.

| # | Decisione | Perché |
|---|---|---|
| DP03-1 | Il claim guadagna la proprietà opzionale **`asset`**, ammessa e obbligatoria solo con `topic: perimeter` (`if/then/else` come `criticality`). Oggetto chiuso: `section` ∈ `repos, databases, interfaces, batch, out_of_scope` e `id` obbligatori; opzionali `access` (`granted, pending, denied, unknown`), `probe_allowed` (booleano) e le stringhe `owner, blocker, url, commit_pin, language, engine, env, kind, protocol, direction, counterparty, scheduler, declared_cadence, reason`. Quali campi valgono per quale sezione lo dice `landscape.schema.json`, che valida la proiezione. Un claim di perimetro ha `scope: {}` (R12): nessuna fase 1-7 lo tocca. `access_evidence` e `out_of_scope[].evidence` non stanno nell'asset: si ricavano dai fatti del claim | la spec vuole `landscape.yaml` come proiezione dei claim, con access, blocker e owner presi dal claim (§4.2b), ma il claim è chiuso e non ha dove portarli. Uno `scope` vuoto evita che i claim di perimetro entrino nelle selezioni delle fasi 3 e 5 (contratti §7) |
| DP03-2 | `writer.refresh_manifest` tollera un `landscape.yaml` assente: omette il blocco `discovery` (lo schema del manifest non lo richiede) invece di sollevare. Il renderer della fase 0 riscrive i suoi file e rifà `refresh_manifest(root, repos=<repo con pin del landscape>, card_hashes=…)` | oggi il primo `apply` di un progetto senza landscape fallisce, e il landscape è proprio il render dei claim che quell'`apply` scrive |
| DP03-3 | `landscape.yaml` si rende **se e solo se** esiste almeno un claim `topic: perimeter`; altrimenti il file non si tocca, e il landscape scritto a mano del demo resta l'eccezione dichiarata della spec. Intestazione (la spec tace, deciso qui): `discovery_mode` = `interview` se un fatto di un claim di perimetro ha `extractor: interview`, altrimenti `legacy-doc` se uno ha `legacy-doc`, altrimenti `degraded-3`; `declared_by` = proiezione `{kind, role, date}` del claim `person` con la data più vecchia (a parità, id minore), `{kind, title, doc_date}` del `document` più vecchio, oppure `{kind: none, reason: no-interlocutor}` in `degraded-3`; `revalidated_at` = la data più recente fra i `declared_by.date`/`doc_date` dei claim di perimetro. `access_evidence` = il primo fatto del claim con `source_file` sotto `as-is/discovery/authorizations/` (obbligatorio per `access: granted`, altrimenti la proiezione **rifiuta**); `out_of_scope[].evidence` = il primo fatto del claim. Asset ordinati per `id`, chiavi nell'ordine delle proprietà dello schema del landscape; ogni stringa emessa fra doppi apici in stile JSON (emettitore scritto a mano, indipendente dalla versione di PyYAML). Nuova regola del validatore `LANDSCAPE_STALE` (`where` = `as-is/discovery/landscape.yaml`), attiva solo con almeno un claim di perimetro e landscape leggibile: il testo del landscape diverso dal suo render. `writer._write_accepted` esclude **solo** `LANDSCAPE_STALE` dal confronto prima/dopo, perché il renderer lo rigenera subito dopo `apply` | una proiezione deterministica è byte-stabile e `landscape_sha` riproducibile; senza l'esclusione ogni `apply` di perimetro dopo il primo verrebbe annullato. Se il renderer fallisce, `validate` e il gate di `scan` (`where` = landscape) bloccano finché `discovery-render` non va a buon fine |
| DP03-4 | L'unico ingresso di `discovery-propose` sono i **file di item** `as-is/.work/discovery/items-<nome>.json`, validati da `templates/asis/discovery-items.schema.json` (schema `discovery-items`, registrato in `schemas.py`). Il modello scrive gli item delle interviste e dei documenti; `discovery-answers`, `discovery-outcomes` e `discovery-census` scrivono i propri. `declared_by`, `extractor`, `method` e `confidence` si ricavano dal file dell'ancora (tabella sotto), mai dal modello. `said` → confidence con la mappa chiusa `written 0.9 · read 0.7 · told 0.5 · believe 0.3`; `said` assente = `0.3` con `note: "unqualified answer"`. Area dell'id: `criticality, architecture → ARCH`, `risk → RISK`, `history → HIST`, `perimeter → PERIM`, con `area` facoltativo che prevale. L'id della proposta è il `key` dell'item. Un item il cui claim esiste già nel ledger (stesso `statement` e stesso primo fatto) si salta. Un item di perimetro con la stessa coppia `(section, id)` di un claim di perimetro esistente diventa un `revise` (nuovo `asset`, `evidence` = i fatti nuovi), oppure si salta se identico. Lo statement di un claim di perimetro lo genera il codice (`"Repo <id> is in the perimeter (access: <access>)."`, e così `Database`, `Interface`, `Batch`; `"<id> is out of scope: <reason>"`) | un solo formato d'ingresso tiene deterministici ancoraggio, attribuzione e confidence, e rende la propose idempotente: rilanciarla dopo un `apply` non duplica nulla |
| DP03-5 | I claim `gap` hanno `statement` uguale alla frase della spec, alla lettera: `questa domanda è stata posta e nessuno ha saputo rispondere` (`asked-no-answer`) o `questa domanda non è stata posta: nessun interlocutore disponibile` (`not-asked-no-interlocutor`). Hanno `topic` = il `gap_topic` della domanda nel questionario, **mai** `criticality`: un gap di criticità farebbe risultare «calcolabile» il ranking B. L'ancora è la riga della domanda in `questionnaire-<batch>.md`, il cui esito deve coincidere con quello dell'item. `asked-no-answer` ha `declared_by` = la persona della trascrizione `session` e un fatto `interview`/`stakeholder-declared`/`0.3` (come `AS-ARCH-005` del demo). `not-asked-no-interlocutor` (la spec tace, deciso qui) ha `declared_by: {kind: none, reason: no-interlocutor}` e un fatto `census`/`static-read`/`1.0`: il fatto è sul nostro questionario, non su una dichiarazione | spec §4.2b «Come si ancora un gap»; il fatto di una domanda mai posta non può fingersi un'intervista |
| DP03-6 | `conflict_group`: `discovery-conflicts` elenca le **coppie candidate** fra claim `declared` (ultime revisioni) e item nuovi, cioè con `scope` che si interseca su una delle 8 chiavi (confronto `casefold`), `declared_by` diverso e non già nello stesso gruppo. Il modello giudica l'incompatibilità e scrive i gruppi nel file di item (`groups: [{group, members}]`); l'operatore conferma al gate. `discovery-propose` accetta un gruppo solo se ha almeno 2 membri, ognuno candidato con almeno un altro membro, e lo slug rispetta `cg#[a-z0-9][a-z0-9-]*`; un membro nuovo nasce col campo, un claim esistente riceve un `revise`. La skill passa ad `apply` tutti i membri di un gruppo o nessuno | spec §4.1: l'LLM propone su scope intersecante e asserzioni incompatibili, l'operatore conferma; la parte decidibile (lo scope) la fa il codice |
| DP03-7 | La trascrizione ha un solo scrittore, `discovery-session-*`. All'apertura scrive un front matter di righe fisse (`role`, `name` fra doppi apici, `date`, `contaminated` come lista JSON, `["*"]` per «tutto»), un titolo e una riga vuota; ogni turno si **appende** come righe intere (`D: <domanda>`, `<interlocutore>: <risposta>`, riga vuota), con ogni sequenza di spazi ridotta a uno e il testo passato da `egress.redact(language=None)` prima della scrittura; la chiusura è una riga in coda `<!-- session closed: <n> min -->`, dopo la quale ogni append è rifiutato. Il nome del file è `<data>-<ruolo>-<slug dell'ultima parola del nome>.md`, ed è il `declared_by.session`. `contaminated` si fissa all'apertura e non cambia. La chat dell'intervista arriva al modello così com'è (il main loop è il modello): la skill avverte l'intervistato, all'apertura, di non dettare dati personali di clienti finali né segreti | i locator sono numeri di riga e uno span citato è immutabile (spec §4.1): si può solo appendere in coda. La redazione ripulisce ciò che si committa e si rilegge, e l'avvertenza copre la parte che nessun filtro può coprire: è il modo in cui il D12 arriva anche alle sessioni di lavoro (memoria del 22/12). I nomi di persona restano in chiaro perché lo schema li richiede |
| DP03-8 | Un questionario è **un file per batch**, generato con esito `pending` su ogni riga e committato prima della sessione (git lo versiona e ne tiene l'hash). `discovery-outcomes` scrive esiti e destinatari al posto di `pending`, senza cambiare il numero di righe, e **rifiuta** se un fatto di `evidence.ndjson` cita già il file o se non resta nessun `pending`. Un batch chiuso è immutabile; un giro nuovo (follow-up, delta di perimetro) è un batch nuovo | spec §4.2b «Il questionario esiste sempre come file»; il formato di riga è quello del fixture `questionnaire-B01.md` |
| DP03-9 | Blocco 1: il pacchetto legge e scrive solo `.md`. Il questionario di perimetro è una tabella per sezione con le colonne dei campi del landscape più `authorization` (`<slug>#L<n>` di un file in `authorizations/`) e `said`. `pandoc` produce il DOCX nella skill, se presente (altrimenti il canale si riduce al MD, e la skill lo dichiara). Il DOCX compilato lo legge `docx_text.py` (stdlib, con limiti: archivio ≤ 10 MB, al più 500 membri, `word/document.xml` ≤ 20 MB decompresso, nessun `<!DOCTYPE`; le cancellazioni tracciate si scartano, gli inserimenti si tengono, i paragrafi di una cella si uniscono con uno spazio). L'ancora è `answers-<batch>.md` canonico, con lo sha256 della sorgente nel front matter; `declared_by.session` = `answers-<batch>` | CLARIFY è solo prosa più `pandoc`, che in CI non c'è e che sul DOCX compilato non dà righe stabili; un lettore stdlib è deterministico e testabile costruendo il DOCX in memoria |
| DP03-10 | Gradino ② e autorizzazioni: `discovery-source` salva in `as-is/discovery/sources/<slug>.md` (o in `authorizations/<slug>.md` con `--kind authorization`) un'intestazione fissa (`# <titolo>`, riga vuota, `Documento: <slug>` solo per i documenti legacy, `Data: <data>`, riga vuota) seguita dal testo **redatto** con `egress.redact(language=None)`. Per un documento legacy costruisce anche il payload con `egress.build_payload` (ruolo `doc`, linguaggio `None`, prompt `discovery-legacy-doc`, versione `1`), che lascia la riga in `as-is/egress-log.jsonl`; `EgressBlocked` → nulla si scrive, rc 1. Un item ancorato a un documento legacy deve portare una `quote` contenuta nello span (spazi normalizzati); confidence fissa `0.3` | il repo `as-is/` si committa: per un documento del cliente l'originale non deve entrarci. Il modello legge solo il payload (invariante 3) |
| DP03-11 | Gradino ③: la rete la fa solo la skill, dopo conferma, con `gh api` e un token preso dalla variabile d'ambiente il cui **nome** sta in `.sdlc-local.json` (`asis_census_token_env`), organizzazione in `asis_census_org_url`; le due chiavi le legge solo la skill (`grep -oP`), mai il pacchetto. `discovery-census` normalizza offline l'export (lista JSON di oggetti con `name` e `clone_url` o `html_url` come l'API REST di GitHub, oppure con `id` e `url`; solo i campi `id, url, language, archived`), rifiuta un URL con credenziali (`user:…@`), scrive `sources/census-<fonte>.md` e un item di perimetro per riga (`access: unknown`, `owner: unknown`). I claim del censimento hanno `declared_by: {kind: document, title: "Census: <fonte>", doc_date, slug: census-<fonte>}` e fatti `census`/`static-read`/`0.3` (la spec tace, deciso qui) | un token in `.sdlc-local.json` finirebbe nel commit (sette skill fanno `git add .`); i test restano offline |
| DP03-12 | Il gate della fase è `discovery-gate`: blocca sugli stessi criteri di `scan` (ogni violazione con `where` = landscape o `.sdlc-local.json`, quindi anche `LANDSCAPE_STALE` e `REPO_SET_DIVERGENCE`), sull'assenza di `landscape.yaml` e, **solo qui**, sull'assenza di `asis_repos`, stampando la riga esatta da aggiungere. La scrive la skill, dopo `AskUserQuestion`; `validate` resta com'è (assenza = nota) | spec §4.2b «un perimetro ambiguo è peggio di un perimetro assente»; oggi un `asis_repos` assente salta il controllo |
| DP03-13 | Render deterministici, zero LLM: `assessment.md` (lingua d'interazione, `it` o `en`; un'altra lingua fa rifiutare il render nominando la chiave), `assessment.en.md` e `risks.md` (`kind = declared AND topic = risk`, in inglese). In ogni render, per ogni claim: `status`, `kind`, `confidence` del primo fatto, attribuzione con data; banner `COPERTURA RIDOTTA` (in `en`: `REDUCED COVERAGE`) in testa se `discovery_mode` è `degraded-3`; elenco dei `conflict_group` con i membri e dei gap. Ogni render (landscape compreso) entra in `manifest.card_hashes` con `writer.card_hash(<claim mostrati>, "discovery-render-1")`. Il `.docx` dell'assessment lo fa `pandoc` nella skill | invariante 5 e spec §11 («status e confidence in prima pagina»); uno stale-check deterministico chiede che il render dipenda solo dai claim e da una versione |
| DP03-14 | Sottocomandi (contratti §5, suffissi scelti qui): `discovery-questionnaire`, `discovery-session-open`, `discovery-session-append`, `discovery-session-close`, `discovery-outcomes`, `discovery-answers`, `discovery-source`, `discovery-census`, `discovery-conflicts`, `discovery-propose`, `discovery-render`, `discovery-gate`; `RENDERERS = {"discovery": render_discovery}`. Contratto: `commands` = `discovery-questionnaire, discovery-source, discovery-answers, discovery-session-open, discovery-session-append, discovery-session-close, discovery-outcomes, discovery-census, discovery-conflicts, discovery-propose, validate, apply, discovery-render, discovery-gate`; `entry: []` (al primo giro non serve nulla); `exit` = `as-is/discovery/landscape.yaml`, `as-is/discovery/assessment.md`, `as-is/discovery/assessment.en.md`, `as-is/discovery/risks.md`, `as-is/claims.jsonl`, `as-is/evidence.ndjson`, `as-is/decisions.md`, `as-is/egress-log.jsonl`, `as-is/manifest.json`; `gate: true`; `graph_layer: null` | ogni comando del contratto deve essere registrato e citato nella skill; il conductor (piano 06) leggerà il contratto |
| DP03-15 | Golden in `expected/golden/phase0/`, generato da `regen_golden_discovery.py` in una copia temporanea del demo, con ingressi in `expected/golden/phase0-input/` (cartella sorella che non si rigenera, come `phase3-llm/workflow-result.json`). La corsa toglie `claims.jsonl`, `evidence.ndjson`, `manifest.json` e `landscape.yaml` dalla copia, poi rigenera tutto dalle trascrizioni del demo e dagli ingressi. Le righe di `REVIEW.md` con prefisso `phase0/` le aggiorna una funzione propria (mai `regen_golden._review_text`, che cancellerebbe le righe di `phase1/` e `phase3/`) | contratti §9; il demo non ha claim di perimetro né un documento del blocco 1, e `specs/` è congelato |
| DP03-16 | Bonifica: in 8 `SKILL.md` (`sdlc-analyzer, clarify, debug, estimator, executor, progress-report, reviewer, updater`) e in `scripts/dualize-paths.py:106` il testo `oppure crearlo a mano partendo da \`const-schema.json\`` diventa `oppure crearlo a mano partendo dal template \`${CLAUDE_PLUGIN_ROOT}/skills/sdlc-profile-setup/_const-template.json\`` (in `dualize-paths.py` senza `${CLAUDE_PLUGIN_ROOT}/`, come il resto della sua riga). Sostituzione a livello di byte che conserva il CRLF; le righe stanno fuori dal blocco «Risoluzione Path» e dal blocco iniettato | lo schema della constitution non è mai esistito; il template esiste ed è quello che usano `migrate-profile-split.py` e `sdlc-profile-setup` |
| DP03-17 | `declared_claims` e `unverified_declared` del manifest contano anche i claim di perimetro, che nessuna fase 1-7 tocca e restano `declared`. Limite dichiarato: la «precisione dell'intervista» del piano 07 (`COVERAGE.md`) dovrà escludere `topic: perimeter` | cambiare il conteggio toccherebbe validatore, `refresh_manifest` e i loro test per un numero che oggi nessuno pubblica |
| DP03-18 | Fuori da questo piano: un workflow `.js` per il gradino ② (lo fa il main loop; si aggiunge se servirà leggere molti documenti), il pre-fill di `sdlc-profile-setup` da `landscape.yaml` (spec D7, §4.4: nessun piano lo possedeva; **assegnato al piano 05**, che aggancia le skill esistenti, decisione del 2026-12-24) e `COVERAGE.md` con la scadenza per età dei claim `declared` (piano 07) | tengono il piano sulla fase 0 |

**Ancore → attribuzione e fatti** (DP03-4, DP03-5, DP03-10, DP03-11). `extractor_version` è sempre `"1"`, `human_verified` sempre `false`.

| Ancora dell'item | `declared_by` | `extractor` / `method` | `confidence` |
|---|---|---|---|
| `as-is/discovery/interviews/<s>.md` | `{kind: person, role, name, date}` dal front matter, `session: <s>` | `interview` / `stakeholder-declared` | da `said` |
| `as-is/discovery/answers-<b>.md` | `{kind: person, role, name, date}` dal front matter, `session: answers-<b>` | `interview` / `stakeholder-declared` | da `said` |
| `authorization` di un item di perimetro (`authorizations/<slug>.md`) | — (secondo fatto del claim) | `interview` / `stakeholder-declared` | `0.9` (R3, R11) |
| `questionnaire-<b>.md`, `asked-no-answer` | persona della trascrizione `session` | `interview` / `stakeholder-declared` | `0.3` |
| `questionnaire-<b>.md`, `not-asked-no-interlocutor` | `{kind: none, reason: no-interlocutor}` | `census` / `static-read` | `1.0` |
| `as-is/discovery/sources/census-<f>.md` | `{kind: document, title: "Census: <f>", doc_date, slug: census-<f>}` | `census` / `static-read` | `0.3` |
| `as-is/discovery/sources/<slug>.md` | `{kind: document, title, doc_date, slug}` dall'intestazione (`# <titolo>`, `Data:`) | `legacy-doc` / `legacy-doc` | `0.3` |

`declared_by` si scrive con le chiavi in quest'ordine: `kind, role, name, date, session` · `kind, title, doc_date, slug` · `kind, reason` (l'ordine del ledger del demo).

## Review Focus

1. **Un append dopo che un fatto ha citato la trascrizione** non deve cambiare nessuna riga sopra: lo span citato resta con lo stesso hash e `validate` resta pulito; dopo la chiusura ogni append è rifiutato senza toccare il file. Test nel Task 6.
2. **Il primo `apply` su un progetto senza `landscape.yaml`, e un secondo giro che aggiunge un asset:** entrambi riescono, il landscape esce rigenerato, `validate` è `OK` (niente `LANDSCAPE_SHA_MISMATCH` né `LANDSCAPE_STALE`). Test nel Task 11.
3. **Il demo, con il suo landscape scritto a mano e nessun claim di perimetro:** un `apply` di claim non di perimetro con il render della fase 0 non riscrive `landscape.yaml`, e `validate` resta `OK`. Test nel Task 10.
4. **Un DOCX compilato dal cliente con una cella di due paragrafi, una riga cancellata con le revisioni attive, un valore fuori dall'enum o una tabella mancante:** il risultato è un `answers-<batch>.md` canonico oppure un rifiuto che nomina riga e colonna, **mai** una riga persa in silenzio; uno zip troppo grande o con `<!DOCTYPE` è rifiutato. Test nel Task 8.
5. **`access: granted` senza autorizzazione, o un URL di censimento con credenziali:** rifiutati prima di scrivere qualunque proposta o file, con un messaggio che nomina l'asset. Test nei Task 7 e 9.

---

### Task 1: Scheletro della fase 0

**Files:**
- Create (dal generatore): `plugins/sdlc-suite/skills/sdlc-asis-discovery/SKILL.md`, `plugins/sdlc-suite/templates/asis/phases/discovery.json`, `plugins/sdlc-suite/scripts/sdlc_asis/cli_discovery.py`

**Interfaces:**
- Produces: la skill, il contratto (`phase: discovery`, `number: 0`, `label: "fase 0 as-is"`, `commands: ["validate"]`, `entry: []`, `exit: []`, `gate: false`, `graph_layer: null`) e `cli_discovery.register` che restituisce `{}`. I Task 11 e 12 li riempiono.

- [ ] **Step 1:** dalla radice del plugin, `python scripts/new-asis-skill.py discovery` (senza `--plugin-root`, senza `-I`, **con nessuna suite pytest in corso**). Atteso: tre file scritti, `inject-asis-common.py` con la sola skill nuova modificata (le altre SKIP).
- [ ] **Step 2:** `git status --short` mostra solo i tre file nuovi.
- [ ] **Step 3:** suite completa verde (`python -m pytest scripts/tests -q` dalla radice del plugin).
- [ ] **Step 4:** commit `feat(sdlc-asis): scheletro della fase 0 (sdlc-asis-discovery)`.

### Task 2: Bonifica dei riferimenti a `const-schema.json`

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-{analyzer,clarify,debug,estimator,executor,progress-report,reviewer,updater}/SKILL.md` (una riga ciascuna: analyzer:153, clarify:155, debug:138, estimator:135, executor:166, progress-report:146, reviewer:149, updater:142), `plugins/sdlc-suite/scripts/dualize-paths.py:106`
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_bonifica.py`

**Interfaces:** nessuna.

- [ ] **Step 1: test che fallisce** — `test_no_reference_to_the_missing_const_schema`: nessun file sotto `skills/`, `templates/`, `agents/`, `workflows/` e `scripts/` (esclusi `scripts/tests/`, `__pycache__`, `.pytest_cache`) contiene la stringa, costruita a pezzi nel test (`"const-" + "schema.json"`); e `test_const_rows_point_to_the_template`: ognuno dei 9 file contiene `_const-template.json` sulla riga `CONST.json\` manca`.
- [ ] **Step 2:** lancialo: FAIL con i 9 file nominati.
- [ ] **Step 3:** sostituzione DP03-16 con uno script di sola sostituzione a byte (`read_bytes`/`replace`/`write_bytes`, nessuna normalizzazione dei fine riga). **Mai eseguire `dualize-paths.py`**: si modifica il testo, non si lancia.
- [ ] **Step 4:** verifica — il test passa; per ogni file il numero di `\r\n` prima e dopo è uguale; `python scripts/inject-asis-common.py --check` esce 0; suite completa verde.
- [ ] **Step 5:** commit `fix(skills): la riga «CONST.json manca» punta al template, non a uno schema mai esistito`.

### Task 3: Contratti dati della fase 0

**Files:**
- Modify: `plugins/sdlc-suite/templates/asis/claim.schema.json` (proprietà `asset`, DP03-1), `plugins/sdlc-suite/scripts/sdlc_asis/writer.py` (`CLAIM_KEY_ORDER` con `asset` dopo `criticality`; `refresh_manifest` tollerante, DP03-2; `_write_accepted` esclude `LANDSCAPE_STALE`, DP03-3), `plugins/sdlc-suite/scripts/sdlc_asis/schemas.py` (`SCHEMA_NAMES` + `"discovery-items"`), `plugins/sdlc-suite/scripts/sdlc_asis/rules.py` (solo la costante `LANDSCAPE_STALE = "LANDSCAPE_STALE"` e il docstring dei codici: la regola arriva nel Task 4)
- Create: `plugins/sdlc-suite/templates/asis/discovery-items.schema.json`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_claim_evidence_schema.py`, `test_asis_writer.py`, `test_asis_discovery_items_schema.py` (nuovo)

**Interfaces:**
- Produces: lo schema `discovery-items` (validabile con `schemas.validate_document("discovery-items", doc)`): radice `{items: [ITEM], groups?: [{group, members: [string, …]}]}`, `additionalProperties: false`. ITEM, chiuso: `key` (`^[a-z0-9][a-z0-9-]*$`), `topic` (enum dei 5 topic), `status` (`declared` | `gap`, default `declared`), `statement` (obbligatorio salvo `topic: perimeter` o `status: gap`), `scope` (stesse chiavi dello scope del claim), `criticality` (0-3, obbligatorio se e solo se `topic: criticality`), `anchor` `{file, locator}` (obbligatorio; `file` relativo, sotto `as-is/discovery/`), `said` (`written, read, told, believe`), `quote`, `area` (`^[A-Z][A-Z0-9]*$`), `asset` (come nel claim; obbligatorio se e solo se `topic: perimeter`), `authorization` `{file, locator}`, `outcome` (`asked-no-answer`, `not-asked-no-interlocutor`; obbligatorio se e solo se `status: gap`), `session`. Pattern ancorati con `$(?!\n)` e cifre `[0-9]` (R13). `writer.RENDERED_AFTER_APPLY: frozenset[str] = frozenset({LANDSCAPE_STALE})`.

- [ ] **Step 1: test che falliscono**
  - schema del claim: `asset` con `topic: perimeter` valido; `topic: perimeter` senza `asset` rifiutato; `asset` su `topic: risk` o su un claim non `declared` rifiutato; `asset.section` fuori enum, `asset.access` fuori enum, campo sconosciuto in `asset` rifiutati; i 7 claim del demo restano validi.
  - `test_key_orders_cover_exactly_the_schema_properties` resta verde con `asset` in `CLAIM_KEY_ORDER`.
  - schema degli item: un item di intervista minimo valido; `gap` senza `outcome`, `criticality` senza `topic: criticality`, perimetro senza `asset`, `key` con maiuscole, `said: "maybe"` rifiutati; `key` `"a\n"` rifiutato (R13).
  - `refresh_manifest` su un progetto senza landscape: restituisce e scrive un manifest **senza** `discovery` (il caso `"no landscape"` di `test_refresh_manifest_reports_unreadable_inputs_as_value_errors` esce dal parametro e diventa un test proprio); un manifest esistente perde il blocco `discovery` quando il landscape sparisce.
  - `apply` non viene annullato quando l'unica violazione nuova è `LANDSCAPE_STALE` (si costruisce il caso scrivendo un landscape diverso dal render: con la sola costante, la regola si simula con un monkeypatch di `check_project_report` che aggiunge la violazione dopo l'append).
- [ ] **Step 2:** lanciali: FAIL.
- [ ] **Step 3:** implementa schema, `CLAIM_KEY_ORDER`, `SCHEMA_NAMES`, la tolleranza (con landscape assente: niente `discovery`, `repos` presi dal manifest esistente o `[]`) e il filtro in `_write_accepted` (`added` senza i codici di `RENDERED_AFTER_APPLY`).
- [ ] **Step 4:** i file nuovi e la suite completa verdi; nessun golden cambiato (`git diff --stat -- plugins/sdlc-suite/examples` vuoto).
- [ ] **Step 5:** commit `feat(sdlc-asis): contratti della fase 0 — asset di perimetro nei claim, file di item, manifest senza landscape`.

### Task 4: Proiezione di `landscape.yaml` e regola `LANDSCAPE_STALE`

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_landscape.py`
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/rules.py` (la regola; il file resta sotto le 800 righe)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_landscape.py`, `test_asis_rules_cli.py`

**Interfaces:**
- Consumes: `asset` e `LANDSCAPE_STALE` (Task 3); `rules._LandscapeLoader` (R15) solo nei test di andata e ritorno.
- Produces: `PERIMETER_SECTIONS: tuple[str, ...] = ("repos", "databases", "interfaces", "batch", "out_of_scope")`; `AUTHORIZATIONS_PREFIX = "as-is/discovery/authorizations/"`; `class LandscapeError(ValueError)`; `project_landscape(claims: Iterable[dict], facts: Mapping[str, dict]) -> dict | None` (claim = ultime revisioni; `None` senza claim di perimetro; solleva `LandscapeError` per un `granted` senza fatto di autorizzazione, per due claim con la stessa coppia `(section, id)` o per un documento che non passa `landscape.schema.json`, con gli errori nel messaggio); `dump_landscape(document: dict) -> str`; `render_landscape_text(claims, facts) -> str | None`; `stale_reason(landscape_text: str, claims, facts) -> str | None` (`None` senza claim di perimetro o con testo uguale al render, a meno dei fine riga).

- [ ] **Step 1: test che falliscono**
  - `test_projection_reproduces_the_demo_landscape`: claim di perimetro costruiti a mano per i quattro asset e l'`out_of_scope` del demo (valori di `specs/as-is/discovery/landscape.yaml`), più i fatti (autorizzazione su `authorizations/accesso-repo-of-legacy.md#L6`) → `project_landscape` riletto col loader R15 è uguale al landscape del demo letto allo stesso modo.
  - intestazione: con un fatto `interview` → `interview` e `declared_by` della persona più vecchia; solo `legacy-doc` → `legacy-doc`; solo `census` → `degraded-3` con `{kind: none, reason: no-interlocutor}`; `revalidated_at` = data più recente.
  - `granted` senza autorizzazione → `LandscapeError` che nomina l'asset; due claim `repos/of-legacy` → `LandscapeError`.
  - `dump_landscape`: due chiamate danno gli stessi byte; LF e a capo finale; un id `"yes"` o `"null"` resta stringa riletto con il loader R15; testo con `:` e `#` regge l'andata e ritorno.
  - regola: progetto con un claim di perimetro e un landscape modificato a mano → `LANDSCAPE_STALE` su `as-is/discovery/landscape.yaml`; landscape uguale al render → nessuna violazione; il demo (nessun claim di perimetro) → `validate` `OK`.
- [ ] **Step 2:** lanciali: FAIL.
- [ ] **Step 3:** implementa il modulo (DP03-3) e in `rules.check_project_report` una chiamata a `stale_reason` sulle ultime revisioni e sui fatti indicizzati, solo con landscape leggibile. `discovery_landscape` non importa `rules` né `writer` (`rules` importa lui).
- [ ] **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): landscape.yaml come proiezione dei claim di perimetro, regola LANDSCAPE_STALE`.

### Task 5: Questionario del nucleo comune

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_questionnaire.py`, `plugins/sdlc-suite/templates/asis/discovery/questions.json`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_questionnaire.py`

**Interfaces:**
- Consumes: schema `discovery-items` (Task 3).
- Produces: `OUTCOMES = ("answered", "asked-no-answer", "not-asked-no-interlocutor")`; `PENDING = "pending"`; `GAP_STATEMENTS: dict[str, str]` (DP03-5, alla lettera); `class QuestionnaireError(ValueError)`; `@dataclass(frozen=True) Question(id: str, it: str, en: str, gap_topic: str, minutes: int)`; `load_bank(templates_dir: Path) -> tuple[tuple[Question, ...], dict[str, tuple[Question, ...]]]` (nucleo, appendici per ruolo); `questionnaire_path(batch: str) -> str` (`as-is/discovery/questionnaire-<batch>.md`; `batch` `^[A-Z][A-Z0-9]*$`); `render_core(core, appendices, *, batch: str, date: str, to: str, roles: Sequence[str] = (), language: str = "it") -> str`; `@dataclass(frozen=True) QuestionRow(line: int, qid: str, question: str, to: str, outcome: str)`; `parse_rows(text: str) -> list[QuestionRow]`; `@dataclass(frozen=True) Outcome(to: str, outcome: str, session: str | None = None, scope: dict | None = None)`; `close_outcomes(text: str, outcomes: Mapping[str, Outcome]) -> str`; `gap_items(batch: str, closed_text: str, outcomes: Mapping[str, Outcome], core, appendices) -> list[dict]` (un item `gap` per ogni domanda non `answered`, `key` `gap-<batch>-<qid in minuscolo>`, ancora sulla riga, `topic` = `gap_topic`, `scope` = `Outcome.scope or {}`, `session` per `asked-no-answer`).

`questions.json`: `{"core": [...], "appendices": {"architect": [...], "tech-lead": [...], "sme": [...], "operations": [...]}}`, ogni domanda `{id, it, en, gap_topic, minutes}`, `minutes: 3`. Contenuto esatto:

| id | it | en | gap_topic |
|---|---|---|---|
| Q-01 | Qual è il cuore del sistema, se dovessi indicarne uno? | If you had to pick one, what is the heart of the system? | architecture |
| Q-02 | Cosa non toccheresti mai, e perché? | What would you never touch, and why? | architecture |
| Q-03 | Cosa è morto? | What is dead? | architecture |
| Q-04 | Dove si rompe più spesso? | Where does it break most often? | risk |
| Q-05 | Qual è la parte che nessuno capisce più? | Which part does nobody understand any more? | architecture |
| Q-06 | Quale regola di business sorprenderebbe un nuovo arrivato? | Which business rule would surprise a newcomer? | architecture |
| Q-07 | Cosa è già stato tentato e abbandonato? | What has already been tried and abandoned? | history |
| Q-08 | Se dovessi riscriverlo, da cosa partiresti? | If you had to rewrite it, where would you start? | architecture |
| Q-A1 | Come è diviso il sistema in strati, e dove passano i confini? | How is the system split into layers, and where are the boundaries? | architecture |
| Q-A2 | Dove si potrebbe tagliare il sistema senza rompere tutto? | Where could the system be cut without breaking everything? | architecture |
| Q-A3 | Con quali sistemi esterni parla, in che direzione e con quale protocollo? | Which external systems does it talk to, in which direction and over which protocol? | architecture |
| Q-A4 | Quali decisioni del passato pesano ancora oggi? | Which past decisions still weigh on it today? | history |
| Q-T1 | Dove è sepolto il debito tecnico? | Where is the technical debt buried? | risk |
| Q-T2 | Quali moduli conosce una persona sola? | Which modules does only one person know? | risk |
| Q-S1 | Perché esiste la regola che sorprende di più? | Why does the most surprising rule exist? | architecture |
| Q-S2 | Quali casi limite deve gestire, e quasi nessuno li ricorda? | Which edge cases must it handle that almost nobody remembers? | risk |
| Q-S3 | Quali vincoli normativi passano dal sistema? | Which regulatory constraints go through the system? | architecture |
| Q-E1 | Cosa gira di notte, e a che ora? | What runs at night, and at what time? | architecture |
| Q-E2 | Cosa si rompe, e come ve ne accorgete? | What breaks, and how do you notice? | risk |
| Q-E3 | Quali incident si ripetono? | Which incidents keep coming back? | risk |

(Q-A* architect, Q-T* tech-lead, Q-S* sme, Q-E* operations.)

Forma del file (italiano; in `en` stesse righe tradotte): `# Questionario <batch>: nucleo comune`, riga vuota, `Inviato il <date> a <to>. Tempo stimato: <somma dei minuti> minuti.`, riga vuota, `Esiti ammessi: answered, asked-no-answer, not-asked-no-interlocutor.`, riga vuota, intestazione `| id | domanda | a chi | esito |`, `|---|---|---|---|`, una riga per domanda (nucleo, poi appendici dei `roles` nell'ordine dato) con `a chi` = `<to>` ed esito `pending`.

- [ ] **Step 1: test che falliscono**
  - `test_core_is_the_spec_text`: le 8 domande `it` del nucleo uguali a quelle di `specs/as-is/discovery/questionnaire-B01.md` del demo.
  - `render_core` di B02 senza ruoli: 8 righe `pending`, «Tempo stimato: 24 minuti»; con `roles=("architect",)`: 12 righe; `parse_rows` restituisce numero di riga, id, destinatari ed esito.
  - `parse_rows` sul B01 del demo trova le 8 righe con gli esiti del fixture.
  - `close_outcomes`: scrive esiti e destinatari, stesso numero di righe; rifiuta un id sconosciuto, un esito fuori da `OUTCOMES`, una domanda lasciata `pending`, un testo senza `pending`.
  - `gap_items`: per `Q-05 asked-no-answer` con `session` → item con `outcome`, `topic: architecture`, statement assente (lo mette la propose), ancora `L<riga>`; `asked-no-answer` senza `session` → `QuestionnaireError`; ogni item valida contro lo schema `discovery-items`.
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): questionario del nucleo comune, esiti e gap`.

### Task 6: Trascrizione incrementale

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_transcript.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_transcript.py`

**Interfaces:**
- Consumes: `egress.redact` (pubblica, non si modifica `egress.py`); `rules._LandscapeLoader` per leggere il front matter.
- Produces: `INTERVIEWS_DIR = "as-is/discovery/interviews"`; `CLOSE_PREFIX = "<!-- session closed:"`; `class TranscriptError(ValueError)`; `session_id(date: str, role: str, name: str) -> str`; `open_session(root: Path, *, role: str, name: str, date: str, contaminated: Sequence[str] = ()) -> str`; `@dataclass(frozen=True) Turn(question: str, answer: str, redactions: dict[str, int])` (locator `L<n>`); `append_turn(root: Path, session: str, *, question: str, answer: str, speaker: str | None = None) -> Turn` (interlocutore di default: l'ultima parola di `name`); `close_session(root: Path, session: str, *, minutes: int) -> None`; `read_front_matter(path: Path) -> dict` (`role`, `name`, `date`, `contaminated`; `TranscriptError` se manca un campo).

`role` `^[a-z][a-z0-9-]*$`; `date` `AAAA-MM-GG`; slug: NFKD, solo `[a-z0-9]`, il resto `-`. Forma, DP03-7.

- [ ] **Step 1: test che falliscono**
  - `open_session` su `2026-12-01`, `architect`, `Anna Verdi` → `interviews/2026-12-01-architect-verdi.md` con front matter riletto da `read_front_matter`, `contaminated == []`; con `["*"]` riletto come `["*"]`; un `name` con `:` regge.
  - `append_turn` restituisce i locator delle due righe scritte; un'email e un IBAN nella risposta diventano `‹EMAIL#1›` e `‹IBAN#1›` nel file e in `redactions`; spazi e a capo multipli ridotti a uno; risposta vuota → `TranscriptError`.
  - **Review Focus 1:** dopo un append, `spans.span_sha256` della riga di risposta; due append dopo, lo stesso hash; `close_session` aggiunge una riga in coda; un append successivo → `TranscriptError` e il file resta byte per byte uguale.
  - `open_session` su un file esistente → `TranscriptError`, file intatto.
  - `scan` legge la sessione: una trascrizione aperta con questo modulo e un claim di criticità con quel `session` entrano nel ranking B (test su un progetto minimo con `slices` come in `test_asis_slices.py`).
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): trascrizione incrementale con span immutabili e redazione`.

### Task 7: Proposte della fase 0

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_propose.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_propose.py`

**Interfaces:**
- Consumes: Task 3 (schema), Task 4 (`project_landscape` per validare in anticipo gli asset), Task 5 (`parse_rows`, `GAP_STATEMENTS`), Task 6 (`read_front_matter`); `writer.make_fact`, `next_claim_id`, `revise`, `Proposal`, `write_proposals`, `ledger_sha256`; `ledger.read_jsonl`, `project_last_rev`; `spans.span_sha256`, `span_text`.
- Produces: `PROPOSALS_PATH = "as-is/.work/discovery/proposals.json"`; `ITEMS_GLOB = "as-is/.work/discovery/items-*.json"`; `EXTRACTOR_VERSION = "1"`; `SAID_CONFIDENCE: dict[str, float]`; `TOPIC_AREA: dict[str, str]`; `class ProposeError(ValueError)`; `@dataclass(frozen=True) Candidate(a: str, b: str, shared: tuple[str, ...])` (`a`, `b` = id di claim o `key` di item); `conflict_candidates(records: Sequence[dict]) -> list[Candidate]`; `load_items(root: Path, paths: Sequence[Path] | None = None) -> tuple[list[dict], list[dict]]` (item e gruppi, nell'ordine dei file dati; senza `paths`, i file di `ITEMS_GLOB` in ordine di nome); `@dataclass ProposalPlan(proposals: list[Proposal], skipped: list[tuple[str, str]])`; `build_proposals(root: Path, paths: Sequence[Path] | None = None) -> ProposalPlan`; `propose(root: Path, paths: Sequence[Path] | None = None) -> ProposalPlan` (scrive `PROPOSALS_PATH` con `phase="discovery"` e `claims_sha256` del ledger corrente; niente file se non c'è nulla da proporre).

Regole: tabella delle ancore e DP03-4/5/6. `build_proposals` controlla, prima di restituire: ogni ancora esiste ed è nel range; `interviews/` e `answers-` hanno un front matter valido; un documento sotto `sources/` ha la riga `# <titolo>` e una riga `Data: AAAA-MM-GG` (la `doc_date` è obbligatoria, spec §4.1); un `gap` è ancorato a una riga di questionario con lo stesso esito; un documento legacy ha `quote` contenuta nello span; ogni `key` è unica fra tutti i file; i claim di perimetro vecchi e nuovi passano `project_landscape`. Un errore → `ProposeError` che nomina file e `key`, e nessun file scritto.

- [ ] **Step 1: test che falliscono** (progetto in `tmp_path` con le cartelle `as-is/discovery/` copiate da `examples/ordini-fatturazione-brownfield/specs/as-is/discovery/` e ledger vuoto)
  - `test_items_rebuild_the_demo_ledger`: un file di item con i 7 claim del demo, nell'ordine del ledger (`said: written` per Neri, `read` per Galli, `area: "HIST"` per il runbook, il gap Q-05 con `session` di Neri e `scope {repos: [of-legacy]}`, il gruppo `cg#fk-dichiarate` sui due claim delle chiavi esterne) → applicando le proposte (`writer.apply_proposals`, `accept=None`) le righe di `claims.jsonl` sono **byte per byte** quelle di `specs/as-is/claims.jsonl` e le righe di `evidence.ndjson` sono un sottoinsieme di quelle del demo.
  - confidence: `said` assente → `0.3` con `note: "unqualified answer"`; `said: told` → `0.5`.
  - idempotenza: `build_proposals` dopo l'`apply` non propone nulla e mette ogni item in `skipped`.
  - perimetro: un item `repos/of-legacy` `granted` con `authorization` → claim `AS-PERIM-001` con statement generato, `scope: {}`, `evidence` = `[fatto della riga, fatto dell'autorizzazione]`; lo stesso asset con `access: pending` in un giro successivo → `revise` a `rev: 2`. **Review Focus 5:** `granted` senza `authorization` → `ProposeError` che nomina l'asset e nessun file scritto.
  - gruppi: un gruppo di un solo membro, o con due membri dagli scope disgiunti (come `AS-ARCH-001`/`002`), o con slug `cg#Bad` → `ProposeError`; `conflict_candidates` sui claim del demo restituisce la coppia `AS-ARCH-003`/`004` con `shared` che contiene `tables:CLIENTI` e **non** `AS-ARCH-001`/`002`.
  - gap: ancora su una riga con esito diverso da quello dell'item → `ProposeError`; `not-asked-no-interlocutor` → `declared_by {kind: none, reason: no-interlocutor}`, fatto `census`/`static-read`/`1.0`.
  - legacy-doc: `quote` che non sta nello span → `ProposeError`.
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): proposte della fase 0 da file di item, gruppi di conflitto, gap`.

### Task 8: Blocco 1 — modulo di perimetro, risposte e lettore DOCX

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_answers.py`, `plugins/sdlc-suite/scripts/sdlc_asis/docx_text.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_answers.py`, `test_asis_docx_text.py`

**Interfaces:**
- Consumes: schema `discovery-items` (Task 3); `PERIMETER_SECTIONS` (Task 4).
- Produces:
  - `docx_text.py`: `MAX_ARCHIVE_BYTES = 10 * 1024 * 1024`; `MAX_MEMBERS = 500`; `MAX_DOCUMENT_BYTES = 20 * 1024 * 1024`; `class DocxError(ValueError)`; `@dataclass(frozen=True) Block(kind: str, text: str = "", rows: tuple[tuple[str, ...], ...] = ())` (`kind` ∈ `heading`, `paragraph`, `table`); `docx_blocks(path: Path) -> list[Block]`. Un modulo autonomo, usabile anche dalla fase 7 (04e, corsia B).
  - `discovery_answers.py`: `FORM_COLUMNS: dict[str, tuple[str, ...]]` = `repos: id, url, commit_pin, language, owner, access, probe_allowed, blocker, authorization, said` · `databases: id, engine, env, owner, access, probe_allowed, blocker, authorization, said` · `interfaces: id, kind, protocol, direction, counterparty, env, owner, access, probe_allowed, blocker, authorization, said` · `batch: id, scheduler, declared_cadence, owner, access, probe_allowed, blocker, authorization, said` · `out_of_scope: id, reason, said` · `domande: id, domanda, risposta, said`; `class AnswersError(ValueError)`; `render_form(*, batch: str, date: str, to: str, language: str = "it") -> str` (il questionario di perimetro: titolo `# Questionario <batch>: perimetro e accessi`, riga «Inviato il …», istruzioni con i valori ammessi, poi `## <sezione>` con intestazione e separatore per ognuna di `FORM_COLUMNS`, le domande di perimetro in `## domande` con `risposta` vuota: `Q-P1` «Quali vincoli valgono (on-prem, finestre di rilascio, change control)?», `Q-P2` «Chi firma le autorizzazioni di accesso, e per quali asset?»); `@dataclass(frozen=True) FormRow(section: str, line: int, cells: dict[str, str])`; `parse_form(text: str) -> list[FormRow]`; `form_from_docx(path: Path) -> str` (i blocchi resi come testo del modulo: `## ` per le intestazioni, tabelle a pipe con `|` nelle celle scritto `\|`); `render_answers(rows: Sequence[FormRow], *, batch: str, role: str, name: str, date: str, source_sha256: str) -> str` (front matter `batch`, `role`, `name` fra doppi apici, `date`, `source_sha256`; titolo `# Risposte <batch>: perimetro e accessi`; solo le sezioni con righe); `answer_items(canonical_text: str, batch: str) -> list[dict]` (un item di perimetro per riga di asset, `key` = `p-<batch>-<sezione>-<id>` in minuscolo con ogni carattere fuori da `[a-z0-9-]` sostituito da `-` (quindi `out_of_scope` → `out-of-scope`), ancora `as-is/discovery/answers-<batch>.md#L<riga>`, `authorization` da `<slug>#L<n>` → `as-is/discovery/authorizations/<slug>.md`, `probe_allowed` assente = `false`; le righe di `domande` non diventano item).

Validazione di `parse_form`: sezione o colonna sconosciuta, `access` fuori dall'enum del landscape, `probe_allowed` non `true`/`false`, `said` fuori mappa, `authorization` senza `#L<n>`, id ripetuto in una sezione, riga con un numero di celle diverso dall'intestazione → `AnswersError` con sezione, riga e colonna. Una riga del tutto vuota si ignora.

- [ ] **Step 1: test che falliscono**
  - `render_form` → `parse_form` di un modulo compilato a mano (i quattro asset del demo) → 4 `FormRow` con i valori; `render_answers` e poi `answer_items` → 4 item validi contro lo schema; `render_answers` è stabile (stessi byte due volte).
  - DOCX costruito in memoria con `zipfile` (un `word/document.xml` minimale con `w:p` di stile `Heading2` e `w:tbl`), letto con `docx_blocks` e `form_from_docx`: **Review Focus 4** — una cella con due `w:p` → un valore con le parole unite da uno spazio; una riga con `w:del`/`w:delText` → testo cancellato assente; `w:ins` → testo presente; `access: forse` → `AnswersError` che nomina sezione, riga e colonna; la tabella `repos` mancante → nessuna riga di repo, senza errore, e `answer_items` vuoto per quella sezione; un archivio oltre `MAX_ARCHIVE_BYTES` (si abbassa il limite con monkeypatch), un `document.xml` con `<!DOCTYPE` o senza `word/document.xml` → `DocxError`.
  - (facoltativo, `skipif(shutil.which("pandoc") is None)`) `pandoc` sul modulo reso → DOCX → `form_from_docx` restituisce le stesse righe.
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): blocco 1 della fase 0 — modulo di perimetro, risposte canoniche, lettore DOCX stdlib`.

### Task 9: Documenti legacy, autorizzazioni e censimento

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_sources.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_sources.py`

**Interfaces:**
- Consumes: `egress.redact`, `egress.build_payload`, `egress.PayloadSource`, `egress.EgressBlocked`, `egress.EGRESS_LOG`; schema `discovery-items` (Task 3).
- Produces: `SOURCES_DIR = "as-is/discovery/sources"`; `AUTHORIZATIONS_DIR = "as-is/discovery/authorizations"`; `LEGACY_PROMPT = "discovery-legacy-doc"`; `class SourceError(ValueError)`; `@dataclass(frozen=True) StoredSource(path: str, payload_path: str | None, redactions: dict[str, int])`; `store_document(root: Path, *, kind: str, slug: str, title: str, doc_date: str, text: str, now: Callable[[], datetime]) -> StoredSource` (`kind` ∈ `legacy`, `authorization`; payload in `as-is/.work/discovery/payload-<slug>.txt` solo per `legacy`; `slug` `^[a-z0-9][a-z0-9-]*$`, mai `census-…`; file esistente → `SourceError`); `@dataclass(frozen=True) CensusRow(id: str, url: str, language: str, archived: str)`; `normalize_census(export: Any) -> list[CensusRow]`; `render_census(rows: Sequence[CensusRow], *, source: str, date: str) -> str` (`# Census: <source>`, riga vuota, `Documento: census-<source>`, `Data: <date>`, riga vuota, tabella `| id | url | language | archived |`, righe ordinate per id); `census_items(text: str, source: str) -> list[dict]` (un item di perimetro `repos` per riga, `access: unknown`, `owner: unknown`, `language` se presente, `key` = `c-<source>-<id>` normalizzata come in `answer_items`). `source` segue `^[a-z0-9][a-z0-9-]*$`.

- [ ] **Step 1: test che falliscono**
  - `store_document(kind="legacy")` con un testo che contiene un'email e un numero di telefono → il file salvato ha l'intestazione fissa, le righe redatte con lo stesso numero di righe dell'originale, `redactions == {"EMAIL": 1, "PHONE": 1}`; il payload esiste e `as-is/egress-log.jsonl` ha una riga senza contenuto; un testo con un segreto che sopravvive (monkeypatch di `build_payload` che solleva `EgressBlocked`) → `SourceError`, nessun file scritto.
  - `kind="authorization"` → file sotto `authorizations/`, nessun payload, nessuna riga di log.
  - `normalize_census` su `[{"name": "of-legacy", "clone_url": "https://git.example/of-legacy.git", "language": "Java", "archived": false, "description": "…"}]` → una `CensusRow` senza `description`; sulla forma `{id, url}` → idem; **Review Focus 5:** un URL `https://user:tok@git.example/x.git` → `SourceError` che nomina il repo; una lista vuota o un oggetto senza `name`/`id` → `SourceError`.
  - `census_items` → item validi; propose + `apply` + `project_landscape` di quei soli claim → `discovery_mode: degraded-3`, `declared_by {kind: none, reason: no-interlocutor}`, nessun `granted`.
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): gradini 2 e 3 della fase 0 — documenti redatti, autorizzazioni, censimento offline`.

### Task 10: Render della fase 0

**Files:**
- Create: `plugins/sdlc-suite/scripts/sdlc_asis/discovery_render.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_render.py`

**Interfaces:**
- Consumes: Task 4 (`render_landscape_text`, `LandscapeError`); `writer.refresh_manifest`, `writer.card_hash`; `config.read_sdlc_local`, `config.interaction_language`; `scan.ScanRefused`.
- Produces: `ASSESSMENT = "as-is/discovery/assessment.md"`; `ASSESSMENT_EN = "as-is/discovery/assessment.en.md"`; `RISKS = "as-is/discovery/risks.md"`; `RENDER_PROMPT_VERSION = "discovery-render-1"`; `render_assessment(claims: Sequence[dict], facts: Mapping[str, dict], *, language: str, mode: str | None) -> str`; `render_risks(claims, facts) -> str`; `render_discovery(root: Path) -> list[str]` (il renderer: landscape se ci sono claim di perimetro, poi i tre render, scritti solo se cambiano; `refresh_manifest(root, repos=…, card_hashes=…)`; `LandscapeError` o `ValueError` → `ScanRefused`; restituisce i path relativi scritti).

Contenuto (DP03-13): `assessment.md` ha titolo, modalità, `revalidated_at`, banner se `degraded-3`, conteggi (dichiarati, non verificati, gap), una tabella per topic (`id | statement | status | kind | confidence | attribuzione`, con titolo e `doc_date` per i documenti), i gruppi di conflitto (`cg#… : id, id`) e i gap. `mode` = `discovery_mode` del landscape se esiste, altrimenti `None` (riga «perimetro non ancora raccolto»). `risks.md`: `# Declared risks`, una riga per rischio con `source_file:locator` del primo fatto.

- [ ] **Step 1: test che falliscono**
  - sui 7 claim del demo: `render_risks` contiene `AS-RISK-001` con `as-is/discovery/interviews/2026-11-21-tech-lead-galli.md:L19`; `render_assessment(language="it")` contiene `cg#fk-dichiarate`, `AS-ARCH-005`, la `doc_date` `2017-03-14`; con `mode="degraded-3"` la prima riga dopo il titolo è il banner `COPERTURA RIDOTTA` (in `en`, `REDUCED COVERAGE`); due chiamate danno gli stessi byte; `language="fr"` → `render_discovery` solleva `ScanRefused` che nomina `interaction_language`.
  - **Review Focus 3:** una copia del demo (in `tmp_path`, mai sotto `examples/`) + `render_discovery` → `landscape.yaml` invariato byte per byte, `assessment.md`, `assessment.en.md` e `risks.md` scritti, `validate` `OK` (incluso `LANDSCAPE_SHA_MISMATCH` assente).
  - con claim di perimetro e landscape assente: `render_discovery` scrive il landscape, il manifest ha il blocco `discovery` con lo sha del nuovo landscape, `repos` con il pin e `card_hashes` per i quattro render.
- [ ] **Step 2:** FAIL. **Step 3:** implementa. **Step 4:** file nuovi e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): render della fase 0 — landscape, assessment, rischi`.

### Task 11: Comandi `discovery-*` e contratto della fase

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/cli_discovery.py`, `plugins/sdlc-suite/templates/asis/phases/discovery.json` (DP03-14), `plugins/sdlc-suite/skills/sdlc-asis-discovery/SKILL.md` (solo un blocco bash nei Passi che cita ogni comando del contratto: la prosa arriva nel Task 12)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_cli.py`

**Interfaces:**
- Consumes: i Task 4-10; `cliutil` (`add_project_arguments`, `date_arg`, `paths`, `not_a_directory`, `EXIT_*`).
- Produces: i 12 comandi, ognuno con `project_root` come primo argomento (`--sdlc-local` solo per `discovery-questionnaire` e `discovery-gate`; nessuno legge i checkout), rc 0 a successo, 1 a rifiuto (messaggio `error: …` su stderr, nessun file scritto), 2 per uso sbagliato; `RENDERERS = {"discovery": render_discovery}`. Argomenti:
  - `discovery-questionnaire ROOT --batch B --block {core,perimeter} --date D --to TEXT [--roles R,R] [--language {it,en}]` (default lingua: `interaction_language`);
  - `discovery-session-open ROOT --role R --name N --date D [--contaminated A,A|*]` (stampa la sessione);
  - `discovery-session-append ROOT --session S --question TEXT --answer TEXT [--speaker X]` (stampa JSON `{"question": "L<n>", "answer": "L<m>", "redactions": {…}}`);
  - `discovery-session-close ROOT --session S --minutes N`;
  - `discovery-outcomes ROOT --batch B --outcomes FILE.json` (FILE: `{"Q-01": {"to": "Neri, Galli", "outcome": "answered"}, "Q-05": {"to": "Neri", "outcome": "asked-no-answer", "session": "<sessione>", "scope": {…}}}`, una voce per ogni riga `pending`; scrive gli esiti e `as-is/.work/discovery/items-gaps-<batch>.json`; rifiuta se un fatto cita già il questionario);
  - `discovery-answers ROOT --batch B (--docx FILE | --md FILE) --role R --name N --date D` (scrive `answers-<batch>.md` e `items-answers-<batch>.json`; rifiuta se il primo esiste);
  - `discovery-source ROOT --kind {legacy,authorization} --slug S --title T --date D --file FILE` (stampa conteggi di redazione e, per `legacy`, il path **assoluto** del payload, R53);
  - `discovery-census ROOT --source S --export FILE.json --date D`;
  - `discovery-conflicts ROOT [--items FILE …]` (stampa JSON delle coppie candidate);
  - `discovery-propose ROOT [--items FILE …]` (stampa una riga per proposta e per item saltato);
  - `discovery-render ROOT`;
  - `discovery-gate ROOT [--sdlc-local PATH]` (DP03-12: `OK` e rc 0, oppure le violazioni e, se manca `asis_repos`, la riga `"asis_repos": "<id,id>"` da aggiungere, rc 1).

- [ ] **Step 1: test che falliscono** (CLI come sottoprocesso, R19)
  - `--help` elenca i 12 comandi dopo gli otto storici (R63) e `test_every_contract_names_a_layer_and_commands_the_code_knows` passa con il contratto nuovo.
  - **Review Focus 2:** progetto senza landscape e senza ledger → `discovery-answers --md` (modulo compilato con un repo `granted` e un'autorizzazione salvata con `discovery-source --kind authorization`) → `discovery-propose` → `apply --accept all` → stampa `wrote as-is/discovery/landscape.yaml`, `validate` `OK`; secondo giro con un database `pending` (batch P02) → `apply` riesce, landscape con due asset, `validate` `OK`.
  - `discovery-gate`: senza landscape → rc 1; con landscape valido ma senza `asis_repos` → rc 1 e la riga da aggiungere; con `asis_repos` uguale → rc 0; con un landscape modificato a mano → rc 1 con `LANDSCAPE_STALE`.
  - `discovery-session-*` di seguito: open, due append, close; un terzo append → rc 1.
  - `discovery-outcomes` su un questionario già citato da un fatto → rc 1, file intatto.
  - `apply` di sole proposte `discovery` respinte (`--accept none`) → il renderer gira comunque, rc 0.
- [ ] **Step 2:** FAIL. **Step 3:** implementa; nel contratto `gate: true`. **Step 4:** file nuovi, `test_ctx_asis_skills.py`, `test_asis_phases.py` e suite completa verdi.
- [ ] **Step 5:** commit `feat(sdlc-asis): comandi discovery-* e contratto della fase 0`.

### Task 12: La skill `sdlc-asis-discovery`

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-asis-discovery/SKILL.md` (sotto le 400 righe)
- Create: `plugins/sdlc-suite/templates/asis/discovery/conduzione.md` (in italiano: copione dell'intervista, domanda di confidenza, rilettura della criticità, formato del file di item con un esempio per tipo, comandi `pandoc`, censimento con `gh`)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_discovery_skill.py`

**Interfaces:**
- Consumes: i comandi del Task 11.

Contenuto della skill, sullo stampo di `sdlc-asis-scan` e `sdlc-asis-backend` (sette sezioni, le quattro frasi di regola alla lettera, un solo blocco di commit con `git -C "$CTX_ROOT" add`, mai la grafia `python -I`). I Passi, ognuno con i suoi comandi in un blocco bash:
1. **Scelta del gradino** con `AskUserQuestion` (① c'è un interlocutore · ② c'è solo documentazione · ③ nessuno dei due).
2. **Regola dell'intervista alla cieca:** mai mostrare all'intervistato `inventory.jsonl`, `slice-plan.md` o altri dati misurati; se li ha già visti, `--contaminated` con le aree (o `*`) all'apertura. Il blocco 1 di perimetro non è mai contaminato. All'apertura, l'avvertenza di DP03-7 (niente dati personali di clienti finali né segreti a voce).
3. **Blocco 1:** `discovery-questionnaire --block perimeter`; DOCX con `pandoc` se presente (altrimenti si dichiara il canale ridotto al MD); autorizzazioni con `discovery-source --kind authorization`; al ritorno `discovery-answers`.
4. **Blocco 2:** `discovery-questionnaire --block core` e **commit prima della sessione**; `discovery-session-open`; per ogni domanda `discovery-session-append`, la domanda di confidenza («L'hai visto o te l'hanno detto?» → `said`) e, per Q-01 e Q-02, la rilettura di moduli e criticità all'intervistato prima di scrivere l'item; gli item in `as-is/.work/discovery/items-<sessione>.json` dopo ogni risposta (scrittura incrementale: il contesto può perdersi, l'ancora no); `discovery-session-close`; `discovery-outcomes`.
5. **Gradino ②:** `discovery-source --kind legacy`, lettura del solo payload, item con `quote`.
6. **Gradino ③:** conferma esplicita; nome della variabile del token e organizzazione da `.sdlc-local.json` (`grep -oP`); `gh api` in sola lettura con l'export sotto `as-is/.work/discovery/`; `discovery-census`; questionario del nucleo con tutti gli esiti `not-asked-no-interlocutor`.
7. **Conflitti:** `discovery-conflicts`, giudizio, gruppi nel file di item.
8. **⏸ Gate delle proposte:** `discovery-propose`, poi `AskUserQuestion` su claim e gruppi (un gruppo si accetta o si respinge per intero); `apply --proposals as-is/.work/discovery/proposals.json --by <nome> --accept <id,…>` oppure `--accept none` (ogni rifiuto lascia la sua riga); se il render dopo `apply` fallisce, `discovery-render`.
9. **⏸ Gate del perimetro:** `discovery-gate`; se manca `asis_repos`, `AskUserQuestion` e poi la riga in `.sdlc-local.json` del progetto; `pandoc` per `assessment.docx` se presente; stima e consuntivo in **minuti** dell'intervistato (questionario e riga di chiusura della sessione).
10. **Commit** degli artefatti sotto `as-is/` (mai `as-is/.work/`).

La tabella Gate elenca i due ⏸ e il gate del perimetro come condizione d'avvio della catena 1-7 (spec §4.3).

- [ ] **Step 1: test che falliscono** — `test_ctx_discovery_skill.py`: la skill passa tutti i `ctx_helpers.check_*` (già nella famiglia dei test delle skill as-is); ogni comando citato in un blocco bash di `templates/asis/discovery/conduzione.md` è nell'`--help` (`check_cited_commands`); la skill nomina `contaminated`, `COPERTURA RIDOTTA`, `asis_repos`, `asis_census_token_env` e la frase «mai mostrare all'intervistato»; `conduzione.md` contiene le quattro voci di `said` con le loro frasi.
- [ ] **Step 2:** FAIL. **Step 3:** scrivi skill e `conduzione.md`. **Step 4:** test nuovi, `test_ctx_asis_skills.py`, `inject-asis-common.py --check` e suite completa verdi.
- [ ] **Step 5:** commit `feat(skills): sdlc-asis-discovery — conduzione, blocchi, degrado, gate`.

### Task 13: Golden della fase 0

**Files:**
- Create: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_discovery.py`, `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase0-input/{answers-P01.filled.md,items-golden.json,verbale-avvio-2019.md}`, `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase0/**`
- Modify: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/REVIEW.md` (righe `phase0/` in coda, `pending-human-review`), `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/README.md` (una riga nella tabella «Cartella | Contenuto»)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_discovery_golden.py`

**Interfaces:**
- Consumes: i comandi del Task 11; `build_demo.build` caricato per percorso con `sys.dont_write_bytecode = True` (come `regen_golden._load_build_demo`).
- Produces: `regen_golden_discovery.run_discovery(out_dir: Path) -> Path` (restituisce `of-specs`); `main(argv) -> int` che scrive solo `phase0/` e le righe `phase0/` di `REVIEW.md`.

Ingressi (`phase0-input/`, nomi inventati, nessun dato reale):
- `answers-P01.filled.md`: il modulo di perimetro compilato con i quattro asset del demo, valori uguali a `specs/as-is/discovery/landscape.yaml` (repo `of-legacy` `granted`, `authorization: accesso-repo-of-legacy#L6`, `commit_pin` del demo; `OF_ORA`, `IF_FATT_OUT`, `JOB_EXPORT_FATTURE` `pending` con i loro `blocker`), compilato da `tech-lead` `Sara Galli` il `2026-11-21`, `said: read`;
- `items-golden.json`: i 7 item del test `test_items_rebuild_the_demo_ledger` (Task 7), più l'item di perimetro `out_of_scope` `MAGAZZINO_AS400` ancorato a `interviews/2026-11-20-architetto-neri.md#L34` con `said: written`, e il gruppo `cg#fk-dichiarate`;
- `verbale-avvio-2019.md`: un breve verbale stantio con un indirizzo email e un telefono inventati.

Corsa: `build_demo.build(out_dir)`; in `of-specs/as-is/` si tolgono `claims.jsonl`, `evidence.ndjson`, `manifest.json` e `discovery/landscape.yaml`; `discovery-source --kind legacy --slug verbale-avvio-2019 --title "Verbale di avvio" --date 2019-05-06 --file <ingresso>`; `discovery-answers --batch P01 --md <ingresso> --role tech-lead --name "Sara Galli" --date 2026-11-21`; copia di `items-golden.json` in `as-is/.work/discovery/`; `discovery-propose --items <items-golden> --items <items-answers-P01>`; `apply --proposals as-is/.work/discovery/proposals.json --accept all --by golden --date 2026-11-21`; `discovery-gate` (rc 0). Golden: `phase0/claims.jsonl`, `phase0/evidence.ndjson`, `phase0/manifest.json`, `phase0/decisions.md`, `phase0/proposals.json`, `phase0/discovery/{landscape.yaml,assessment.md,assessment.en.md,risks.md,answers-P01.md}`, `phase0/discovery/sources/verbale-avvio-2019.md` (`egress-log.jsonl` no: porta un'ora).

- [ ] **Step 1: test che falliscono**
  - `test_fresh_run_matches_the_golden`: una corsa in `tmp_path` dà gli stessi byte di ogni file di `phase0/`.
  - `test_the_demo_claims_come_back_byte_for_byte`: le righe di `phase0/claims.jsonl` con id non `AS-PERIM-…` sono, nell'ordine, quelle di `specs/as-is/claims.jsonl`; ogni riga di `specs/as-is/evidence.ndjson` è in `phase0/evidence.ndjson`.
  - `test_generated_landscape_equals_the_hand_written_one`: `phase0/discovery/landscape.yaml` e `specs/as-is/discovery/landscape.yaml` riletti col loader R15 sono uguali.
  - `test_discovery_exit_is_honest`: ogni file di `exit` del contratto `discovery.json` esiste dopo la corsa, e ogni file a percorso fisso scritto sotto `as-is/` (esclusi `.work/` e i file a nome variabile sotto `discovery/`) sta in un contratto (gemello del controllo (b) di `test_ctx_phase_outputs.py`).
  - il verbale salvato contiene `‹EMAIL#1›` e `‹PHONE#1›` e non l'indirizzo inventato; ogni riga `phase0/` di `REVIEW.md` è `pending-human-review` e nomina un file esistente; le righe `phase1/` e `phase3/` sono invariate.
- [ ] **Step 2:** FAIL. **Step 3:** scrivi ingressi e script, lancia `python examples/ordini-fatturazione-brownfield/regen_golden_discovery.py` dalla radice del plugin.
- [ ] **Step 4:** test nuovi e suite completa verdi; `git diff --stat` tocca solo `phase0/`, `phase0-input/`, lo script, `REVIEW.md` e `README.md` del demo.
- [ ] **Step 5:** commit `test(dataset): golden della fase 0 rigenerato dalle trascrizioni del demo`.

### Task 14: Documenti

**Files:**
- Modify: `docs/superpowers/plans/2026-12-19-context-00-indice.md` (riga 03: link al piano e stato; riga 05: in coda al contenuto, «il pre-fill di `sdlc-profile-setup` (Step 2-6) da `discovery/landscape.yaml`, spec D7 e §4.4»), `docs/superpowers/context-decisioni-vincolanti.md` (nuova sezione «Piano 03» con le DP03 e gli R03 che vincolano i piani successivi: asset di perimetro e `scope: {}`, `LANDSCAPE_STALE` escluso dal controllo di `apply`, file di item, gruppi, `docx_text.py` riusabile, chiavi del censimento lette solo dalla skill, limite di DP03-17), `docs/superpowers/specs/2026-12-22-context-contratti.md` (§5: riga 03 con i 12 comandi e la nota su `docx_text.py`, disponibile anche alla fase 7), `docs/superpowers/context-guida-ingresso.md` (§2: i moduli `discovery_*`, `docx_text.py` e `cli_discovery.py`)

- [ ] **Step 1:** scrivi le righe e passa ogni file toccato dal filtro dei nomi di cliente della procedura di replica su `claude-flow` (lo applica l'orchestratore della corsia A; nessuna riga deve uscire). Il filtro non si copia in un documento, perché elenca proprio quei nomi.
- [ ] **Step 2:** suite completa verde (i test che leggono i documenti).
- [ ] **Step 3:** commit `docs(context): piano 03 — indice, decisioni vincolanti, contratti §5, guida`.

---

## Ordine e parallelismo

- Task 1, poi Task 2 in parallelo a tutto il resto (file disgiunti).
- Task 3 prima di 4, 5, 6, 7, 8, 9. Dopo il 3 possono andare in parallelo **5, 6, 9** e **4**; l'**8** dopo il 4 (usa `PERIMETER_SECTIONS`); il **7** dopo 4, 5 e 6; il **10** dopo il 4.
- Il **11** dopo 7, 8, 9 e 10; il **12** dopo l'11; il **13** dopo l'11 (rigioca i comandi: non parte mentre un altro task modifica il codice dei comandi, R85); il **14** per ultimo.
