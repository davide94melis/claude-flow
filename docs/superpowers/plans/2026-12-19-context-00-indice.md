# Fase CONTEXT (brownfield, dal codice alle specifiche) — indice dei piani

**Spec:** `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4.1).
**Branch:** `feat/context-phase`, da `origin/main` (`904696f`), che contiene la spec dalla PR #13.
**Traguardo:** 11 gennaio 2027. In quella data devono esistere le 10 skill nuove (22 in totale), provate sul codebase demo. Fonte: mazzo `20261217_Context phase_Skills build plan_v1.pptx`.

Ogni piano corrisponde a una o più delle nove attività del mazzo e produce software che si prova da solo. I piani dal 02 in poi si scrivono **quando le loro dipendenze (colonna «Dipende da») sono chiuse**, perché citano nomi, campi e firme che i piani precedenti fissano: scriverli prima vorrebbe dire inventarli.

| # | Piano | Attività del mazzo | Contenuto | Dipende da | Corsia | Traguardo del mazzo | Stato |
|---|---|---|---|---|---|---|---|
| 01 | [Base: bonifica, contratti, codebase demo](2026-12-19-context-01-base.md) | 1 · 2 · 3 | B1-B4; schemi `claim`/`evidence`/`manifest`/`landscape` con validatore; `inject-asis-common.py`; dataset `ordini-fatturazione-brownfield` con storia git deterministica, fixture della fase 0 e trappole | — | — | 23 dic, *base pronta* | **eseguito** il 2026-12-20 (`510a793..e430e7a`, 1330 test; ogni commit replicato su claude-flow) |
| 02 | [Pilota: `sdlc-asis-scan` + `sdlc-asis-backend`](2026-12-21-context-02-pilota.md) | 4 | inventario, grafo grezzo, `slice-plan.md` con ranking A/B e Divergenza; simboli, grafo, regole; `egress_guard` (invariante 3, D12); primo workflow `.js` con `node --check` in CI; golden della fase 1 e della fase 3 congelati dopo revisione umana | 01 | — | 28 dic, *pilota validato* | **eseguito** il 2026-12-22 (`8198fa1..00eda43`, 2392 test all'ultima suite completa su `3539748`, più gli 8 nuovi di `00eda43`); golden e candidati LLM approvati da revisione umana il 2026-12-22 (`expected/golden/REVIEW.md`) |
| 02b | [Preludio al lavoro in parallelo](2026-12-22-context-02b-preludio-parallelo.md) | — | registro dei sottocomandi (`cli_<nome>.py` scoperti da soli); elenco delle skill ricavato dal disco; contratto di fase `templates/asis/phases/<fase>.json`; generatore dello scheletro `new-asis-skill.py`; `scope.interfaces` e `scope.jobs` nei claim; ponte LLM comune `bridge_common.py`; ledger «dopo la fase 3» rigiocato dal pilota; [documento dei contratti fra le corsie](../specs/2026-12-22-context-contratti.md); [guida d'ingresso](../context-guida-ingresso.md) | 02 | — | — | **eseguito** il 2026-12-22/23 (da `bb71647`; 9 task + revisione finale; suite verde su Python 3.12 e 3.11) |
| 03 | [`sdlc-asis-discovery` (fase 0, AS-IS MAP)](2026-12-24-context-03-discovery.md) | 5 | questionario, conduzione, trascrizione incrementale, degrado a tre gradini, generazione di `landscape.yaml` dai claim `topic: perimeter`; in più, dalla revisione finale del piano 01, i riferimenti a `const-schema.json` (file mai esistito) in 8 skill | 01, 02b | A | 29 dic | **eseguito** il 2026-12-24/25 (da `e79833a`; 14 task) |
| 04a | `sdlc-asis-db` (fase 2) | 6 | schema da DDL, catalogo e ORM, segnali di relazione e chiavi esterne candidate aggiudicate sulle slice comprate, classificazione delle tabelle, matrice CRUD; strato `db` del grafo; sullo stampo del pilota. **In più chiude i due limiti noti del filtro egress** (`egress.py` è della corsia A; ruling R93): i dati incorporati nel codice che non sono `INSERT … VALUES` (array di nomi, testo CSV) e le tuple `VALUES` di più istruzioni con escape a backslash (circa il 6% su un fuzz avversario, che sfuggono anche al controllo residuo) | 02, 02b | A | 4 gen, *tutte le skill costruite* | da scrivere |
| 04b | `sdlc-asis-frontend` (fase 4) | 6 | schermate, rotte, grafo di navigazione, campi e validazioni (statico su tutto il frontend, crawl opzionale sulle slice comprate); strato `frontend` del grafo; sullo stampo del pilota. **La metà LLM** (payload di file JS e JSP con dati incorporati) parte solo dopo che 04a ha chiuso i limiti del filtro egress (R93); la parte deterministica no | 02, 02b; 04a per la metà LLM | B | 4 gen, *tutte le skill costruite* | da scrivere |
| 04c | `sdlc-asis-integrations` (fase 5) | 6 | triangolazione statico, broker, scheduler e DB link; direzione, criticità e controparte delle interfacce; strato `integrations` del grafo e filtro dei claim con `scope.interfaces` (contratti §7); sullo stampo del pilota | 02, 02b | A | 4 gen, *tutte le skill costruite* | da scrivere |
| 04d | `sdlc-asis-capabilities` (fase 6) | 6 | community detection sul grafo, capability su tre livelli, `service-map.mmd`; strato `capabilities` del grafo. Parte dal ledger dopo la fase 3 e legge file che fissano 04a e 04c (contratti §2, §5); sullo stampo del pilota | 02, 02b | B | 4 gen, *tutte le skill costruite* | da scrivere |
| 04e | `sdlc-asis-spec` (fase 7) | 6 | AFU as-is e scenari di parity resi dal ledger, domande agli esperti sul canale CLARIFY (lo riusa); legge un file che fissa 04c (contratti §5); sullo stampo del pilota | 02, 02b | B | 4 gen, *tutte le skill costruite* | da scrivere |
| 05 | `sdlc-impact` + aggancio a `sdlc-analyzer` §3.2 | 7 | blast radius, set di non-regressione, `baseline:truncated-radius`; Modalità 3 di `sdlc-codebase-explorer`; i due punti di `sdlc-debug` che hardcodano i path legacy; **il retrofit delle fasi 1 e 3** (contratti §4): file di frontiera `<strato>.frontier.csv`, campo `edges` nei report di estrazione, nuovo `scan/extraction-report.json`; i golden `phase1/` e `phase3/` cambiano byte per byte; il pre-fill di `sdlc-profile-setup` (Step 3-6) da `discovery/landscape.yaml`, spec D7 e §4.4 | 04a-e | A | 7 gen | da scrivere |
| 06 | `sdlc-conductor` | 8 | macchina a stati sul filesystem, i tre regimi di §4.3, trigger larghi | 05 | B | 8 gen | da scrivere |
| 07 | Verifica e documentazione | 9 | golden test con e senza mappa (`golden-compare-gap.py`), run con egress bloccato, completezza del grafo; slot **CONTEXT** in `docs/Fasi-New-way-of-working.md`; conteggi 12 → 22 in README, guida HTML e `plugin.json` | 06 | A | 11 gen, *tutto verificato* | da scrivere |

**Corsie.** Dal piano 03 in poi il lavoro si divide in due corsie che atterrano su `feat/context-phase`: la **A** (Davide) costruisce 03, 04a, 04c, 05 e 07; la **B** (un collega) costruisce 04b, 04d, 04e e 06, nell'ordine 04d, 04e, 04b, 06. La replica su `claude-flow` resta della corsia A. Da piano 03 in poi decisioni e ruling si numerano per piano (`DP<piano>-<n>`, `R<piano>-<n>`: contratti §8).

- Chi arriva comincia dalla [guida d'ingresso](../context-guida-ingresso.md): setup, mappa del pacchetto `sdlc_asis`, processo, cose da non fare mai.
- Le regole che passano da una corsia all'altra (id dei nodi, archi, frontiera, sottocomandi, proprietà dei file, atterraggio, golden) sono nel [documento dei contratti](../specs/2026-12-22-context-contratti.md), vincolante per i piani 03-07.
- Le decisioni e i ruling che vincolano i piani 03-07, con il punto del codice dove vivono, sono nell'[estratto delle decisioni vincolanti](../context-decisioni-vincolanti.md).

## Fuori da questa finestra

- **Contratto AFU e gate delta** (§4.5, passo 7 della spec): va concordato con il team che possiede il contratto. Il mazzo lo esclude esplicitamente.
- **Adattamento al sistema del cliente** (profilo dello stack, configurazione a più livelli): sta nel piano interno del cliente, non nella spec, che resta agnostica per scelta dell'utente. Diventa un piano a sé quando arrivano gli accessi.
- **Ponte R19**, fusione as-is ↔ `PROFILE.json`, strato runtime: §10 della spec.

## Regole che valgono per tutti i piani

- **Dove si costruisce, e `claude-flow`.** Le skill e gli script vivono in `plugins/sdlc-suite/`. **Ogni modifica si replica anche su `claude-flow`** (richiesta dell'utente, 2026-12-19), riclonato il 2026-12-19 in `C:/Users/davmelis/Documents/MyGitHub/claude-flow` e lavorato sul branch `feat/context-phase`:
  - un commit gemello per ogni task, con lo stesso messaggio, dopo che la revisione del task è passata;
  - mappatura `plugins/sdlc-suite/X` ↔ `claude-flow/X`, con la tabella completa nelle Global Constraints del piano 01;
  - `claude-flow` è **pubblico**, il marketplace è interno: spec e piani vi arrivano con i nomi del cliente resi generici (scelta dell'utente), mentre il codice è identico;
  - push solo su conferma.
- **Dataset demo** in `plugins/sdlc-suite/examples/` (DP7 del piano 01), così ha la sua controparte in `claude-flow/examples/`.
- **Base dei test.** Su `origin/main` non ci sono né `scripts/tests/conftest.py` né lo step pytest della CI: stanno sul `main` locale (la dashboard, non pushata). Il piano 01 li ricrea **identici byte per byte**, così il merge con la dashboard resta pulito. Nel merge, `verify.yml` andrà in conflitto sulla numerazione degli step: la risoluzione è l'unione dei due elenchi.
- **Sottoagenti su Sonnet** (preferenza dell'utente, 2026-10-02): implementazione e revisione per task con `model: sonnet`.
