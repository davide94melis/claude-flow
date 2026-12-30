# CONTEXT 04d, seguito — le chiavi esterne accettate nel raggruppamento delle capability — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** quando la fase 2 ha accettato delle chiavi esterne (relazioni fra tabelle), la fase 6 le usa come segnale in più per raggruppare le unità in capability: le due tabelle di ogni relazione accettata risultano più legate fra loro.

**Architecture:** il piano 04d aveva deciso (R04d-1) di non leggere le chiavi esterne accettate finché il piano 04a non ne avesse fissato i campi. DP04a-9 li ha fissati e i contratti (§2) ora rimandano lì. La fase 6 prende le relazioni accettate dal ledger con la funzione pubblica `db_relations.accepted_relations` del 04a, le stesse voci che `relations.accepted.yaml` rende, e aggiunge un peso fra le due unità `TBL:` di ogni relazione nel grafo delle unità che il Louvain raggruppa. Nessun arco nuovo nel grafo: una chiave esterna non è un arco (contratti §2).

**Tech Stack:** Python 3.11 (CI) / 3.12, stdlib + `jsonschema` + `pyyaml`, `pytest`.

**Spec e vincoli:** spec `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (§4.2, riga della fase 6: «community detection sul grafo di traceability»); contratti `docs/superpowers/specs/2026-12-22-context-contratti.md` §2 («Una foreign key non è un arco»: la fase 6 può leggere le relazioni accettate come segnale, campi di DP04a-9); piano 04d `docs/superpowers/plans/2026-12-24-context-04d-capabilities.md` (DP04d-1..15, R04d-1); piano 04a `docs/superpowers/plans/2026-12-28-context-04a-db.md` (DP04a-8, DP04a-9). Registro: `.superpowers/sdd/2026-12-29-context-04d-relazioni/progress.md` (locale).

## Global Constraints

Valgono tutti i Global Constraints del piano 04d. In particolare: uscite deterministiche byte per byte, aritmetica solo intera nel raggruppamento (DP04d-2); nessun `python -I`; nessun file della corsia A modificato (`db_relations.py`, `graph.py`, `scan.py` e gli altri si **importano**, non si toccano); file nuovi in UTF-8 e LF; commit con `git add` di percorsi espliciti e la riga `Co-Authored-By: Claude <noreply@anthropic.com>`; suite completa verde prima di ogni commit. Sul demo il ledger non ha claim di relazione: i golden di `phase6/` cambiano solo in `capabilities.yaml` (le chiavi di DP04d-19).

### Decisioni di piano

Continuano la numerazione del piano 04d.

| # | Decisione | Perché |
|---|---|---|
| DP04d-16 | **Da dove vengono le relazioni.** Da `db_relations.accepted_relations(<ultime revisioni dei claim>, <fatti per id>)`: le voci con i campi di DP04a-9 (`table`, `parentTable`, `status`, …) dei claim di relazione `inferred` o `confirmed`. Il file `as-is/db/relations.accepted.yaml` non si legge: è il render di quella stessa funzione. Un `RelationsError` diventa `ScanRefused` con il messaggio della funzione, che nomina il claim (come DP04d-15a: non si costruisce sopra un ledger rotto) | il ledger è la fonte; il file potrebbe essere indietro rispetto al ledger (regola `RELATIONS_STALE`), e la fase 6 non deve dipendere dalla sua freschezza; la funzione è pubblica, quindi nessun parser nuovo e nessun nome privato |
| DP04d-17 | **Il segnale.** Per ogni voce, la coppia di unità `TBL:<table>` e `TBL:<parentTable>`: se entrambe sono unità del grafo (valori di `capabilities.unit_map`) e sono diverse, la coppia riceve un peso `FK_WEIGHT = 9`, che si somma ai pesi degli archi del codice; due voci sulla stessa coppia sommano i loro pesi. Una voce con una tabella che non è un'unità (fase 2 non girata per quella tabella, tabella fuori dal grafo) non pesa e si conta come saltata. La `confidence` della voce non si usa | 9 è il peso di una lettura o scrittura SQL nel codice (`0.9 × 10`, DP04d-2): una dipendenza fra dati accettata da una persona vale quanto un accesso SQL, meno di una chiamata compilata (10); la confidence è un numero reale e romperebbe l'aritmetica intera |
| DP04d-18 | **Nessun arco nuovo.** Il peso entra solo nel grafo interno delle unità che il Louvain raggruppa: nessuno strato cambia forma, la mappa, lo strato `capabilities` e `traceability.csv` restano come sono; può cambiare solo la composizione dei gruppi, e gli id restano stabili secondo DP04d-5 | contratti §2: una chiave esterna non è un arco e nessuna delle dieci `rel` la rappresenta |
| DP04d-19 | **`capabilities.yaml`.** `not_read` elenca solo `as-is/int/file-interfaces.csv`. Due chiavi nuove subito dopo `not_read`: `relations_used` (voci che hanno aggiunto peso) e `relations_skipped` (voci saltate), interi | chi legge la mappa deve vedere se il segnale delle chiavi esterne c'è stato e quanto ha contato |
| DP04d-20 | **R04d-1 emendato.** La fase 6 usa le chiavi esterne accettate (DP04d-16..19); `as-is/int/file-interfaces.csv` resta non letto finché il piano 04c non ne fissa le colonne | i campi di DP04a-9 esistono; quelli del 04c non ancora |

## Review Focus

1. **Un claim di relazione malformato nel ledger** (per esempio colonne di lunghezza diversa): `capabilities-build` esce con 1 e nomina il claim, senza scrivere nulla. Test: `test_malformed_relation_claim_is_refused_naming_it` (Task 1).
2. **Una relazione verso una tabella che non è nel grafo** (lo strato `db` non c'è e il backend non legge quella tabella): nessun peso, contata in `relations_skipped`, nessun errore. Test: `test_relation_to_a_table_outside_the_graph_is_skipped_and_counted` (Task 1).
3. **Una relazione smentita** (`status: refuted`): non pesa (la esclude già `accepted_relations`). Test: `test_refuted_relation_is_ignored` (Task 1).
4. **Nessun claim di relazione**: le righe della mappa e ogni file del render sono identici a prima, salvo le chiavi di DP04d-19. Test: `test_no_relation_claims_leaves_the_rows_unchanged` (Task 1) e il golden (Task 2).

---

### Task 1: Le relazioni accettate nel grafo delle unità

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/capabilities.py`, `plugins/sdlc-suite/scripts/sdlc_asis/render_capabilities.py`
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_capabilities.py`, `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_render_capabilities.py`

**Interfaces:**
- Consumes: `db_relations.accepted_relations(claims: Iterable[dict], facts: Mapping[str, dict]) -> list[dict]` e `db_relations.RelationsError` (corsia A, sola importazione).
- Produces, in `capabilities.py`:
  - `FK_WEIGHT = 9`; `NOT_READ = ("as-is/int/file-interfaces.csv",)`;
  - `accepted_relation_entries(claims: Mapping[str, dict], facts: Mapping[str, dict]) -> list[dict]` (le voci di DP04d-16; `ScanRefused` per un `RelationsError`);
  - `relation_weights(entries: list[dict], units: set[str]) -> tuple[Weights, int, int]` (pesi delle coppie ordinate `(a, b)` con `a < b`, voci usate, voci saltate; DP04d-17);
  - `compute_rows(...)` somma i pesi di `relation_weights` a quelli di `unit_weights` prima del Louvain (stessa firma di oggi: le voci si calcolano da `claims` e `facts` che riceve già).
- Produces, in `render_capabilities.py`: `capabilities_document` riceve `relations_used` e `relations_skipped` e li scrive dopo `not_read` (DP04d-19); `render_outputs` li ricalcola con le stesse due funzioni.

- [ ] **Step 1: Test che falliscono** (claim e fatti in memoria: un claim di relazione ha `kind: design-recovery`, `status: inferred`, `relation: {table, columns, parent_table, parent_columns}` in maiuscolo, ed `evidence` con id di fatti presenti nel dizionario dei fatti, come vuole `accepted_relations`)

```python
def test_accepted_relation_ties_two_table_units(): ...
    # due tabelle in comunità diverse senza la relazione; con la relazione il peso della coppia cresce di 9
    # (relation_weights) e, sul grafo di prova scelto apposta, le due tabelle finiscono nella stessa L3
def test_relation_to_a_table_outside_the_graph_is_skipped_and_counted(): ...   # used 0, skipped 1, nessun peso
def test_repeated_relation_pairs_add_up(): ...         # due relazioni ORDINI→CLIENTI su colonne diverse -> peso 18
def test_refuted_relation_is_ignored(): ...            # status refuted -> nessuna voce, nessun peso
def test_malformed_relation_claim_is_refused_naming_it(): ...   # columns e parent_columns di lunghezza diversa -> ScanRefused con l'id del claim
def test_no_relation_claims_leaves_the_rows_unchanged(): ...    # compute_rows identico a prima, used 0, skipped 0
def test_yaml_lists_only_file_interfaces_as_not_read_and_counts_relations(): ...   # chiavi in ordine: ..., not_read, relations_used, relations_skipped, capabilities, ...
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** come da Interfaces; i pesi delle relazioni si sommano a quelli degli archi con le stesse coppie ordinate di `unit_weights`.
- [ ] **Step 4: Verifica** — i due file di test e la suite completa verdi; il golden `phase6/` cambia solo in `capabilities.yaml` (lo rigenera il Task 2: in questo task il test del golden può fallire solo su quel file, e va detto nel report).
- [ ] **Step 5: Commit** — `feat(sdlc-asis): le chiavi esterne accettate pesano nel raggruppamento delle capability`

### Task 2: Prova sul demo e golden

**Files:**
- Modify: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase6/capabilities.yaml` (rigenerato con `regen_golden_capabilities.py`, mai a mano)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_capabilities_build.py`

**Interfaces:**
- Consumes: `phase6_helpers.copy_project`, `built_copy`; `db_relations.render_relations`; `writer.make_fact`, `spans.span_sha256_of_text`.

- [ ] **Step 1: Test che fallisce** — `test_accepted_foreign_key_is_used_on_the_demo(post_phase3_project, tmp_path)`: su una copia, accoda a `claims.jsonl` un claim di relazione `AS-DBORDINI-001` (`kind: design-recovery`, `status: inferred`, `relation`: `table ORDINI`, `columns [ID_CLIENTE]`, `parent_table CLIENTI`, `parent_columns [ID_CLIENTE]`) e a `evidence.ndjson` il suo fatto su `@of-legacy/db/ddl/01_tabelle.sql`, riga 112 (hash dello span calcolato sul testo del file al pin, cioè `examples/ordini-fatturazione-brownfield/code/db/ddl/01_tabelle.sql`); scrive `as-is/db/relations.accepted.yaml` con `render_relations` sugli stessi claim e fatti (così `validate` non segnala `RELATIONS_STALE`); lancia `capabilities-build`: exit 0, `capabilities.yaml` con `relations_used: 1` e `relations_skipped: 0`, e `validate` stampa `OK`.
- [ ] **Step 2: Verifica che fallisce.**
- [ ] **Step 3: Rigenera il golden** dalla radice del plugin: `python examples/ordini-fatturazione-brownfield/regen_golden_capabilities.py`. Deve cambiare solo `phase6/capabilities.yaml` (`not_read` con un solo file, `relations_used: 0`, `relations_skipped: 0`); se cambia altro, fermati e riporta. La riga di `REVIEW.md` resta com'è (`pending-human-review`).
- [ ] **Step 4: Verifica** — `test_ctx_capabilities_build.py`, `test_ctx_capabilities_golden.py` e la suite completa verdi; `git diff --stat` mostra solo il test e `capabilities.yaml`.
- [ ] **Step 5: Commit** — `test(dataset): chiave esterna accettata sul demo, golden della fase 6 aggiornato`

### Task 3: Documenti

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-asis-capabilities/SKILL.md` (Prerequisiti), `docs/superpowers/context-decisioni-vincolanti.md` (solo la sezione «6. Piano 04d (corsia B)»), `docs/superpowers/plans/2026-12-24-context-04d-capabilities.md` (nota di emenda su DP04d-12), `docs/superpowers/plans/2026-12-19-context-00-indice.md` (solo la riga 04d)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_capabilities_skill.py`

- [ ] **Step 1: Test che fallisce** — `test_skill_states_the_limit_of_r04d_1` diventa: la sezione Prerequisiti nomina `file-interfaces.csv` come non letto e dice che le chiavi esterne accettate della fase 2 si usano come segnale (cerca `relations_used` o «chiavi esterne accettate»); non dice più che `relations.accepted.yaml` non si legge.
- [ ] **Step 2: Verifica che fallisce.**
- [ ] **Step 3: Scrivi**, in frasi italiane piene:
  - **SKILL.md, Prerequisiti:** le chiavi esterne accettate dalla fase 2 (claim di relazione) pesano nel raggruppamento quando ci sono; `capabilities.yaml` dice quante ne sono state usate e saltate; `file-interfaces.csv` resta non letto finché il piano 04c non ne fissa le colonne. Il blocco «Contesto as-is» resta identico byte per byte; sotto le 400 righe.
  - **Estratto, sezione 6:** la riga R04d-1 emendata come in DP04d-20; righe nuove per DP04d-16 (fonte: il ledger, non il file), DP04d-17 (peso 9, coppie di unità `TBL:`, voci saltate), DP04d-18 (nessun arco nuovo), DP04d-19 (`relations_used`, `relations_skipped`, `not_read`). Non toccare le altre sezioni.
  - **Piano 04d:** in coda alla riga DP04d-12 la nota «*(Emendata dal seguito sulle relazioni, piano `2026-12-29-context-04d-relazioni.md`: le chiavi esterne accettate si usano, DP04d-16..20; `file-interfaces.csv` resta non letto.)*».
  - **Indice, riga 04d:** in coda alla colonna «Stato» «; seguito sulle chiavi esterne accettate: [piano](2026-12-29-context-04d-relazioni.md), eseguito il <data>»; nella colonna «Contenuto» la frase su FK e interfacce diventa «usa anche le chiavi esterne accettate dalla fase 2; le interfacce a file (04c) entreranno quando quel piano ne fisserà i campi».
- [ ] **Step 4: Verifica** — il test della skill, `test_ctx_asis_skills.py`, `python scripts/inject-asis-common.py --check` (tutto `INVARIATO`) e la suite completa verdi; nessun nome di cliente né percorso assoluto.
- [ ] **Step 5: Commit** — `docs(context): seguito del 04d, chiavi esterne accettate nella skill, nell'estratto e nell'indice`

---

## Note per l'esecuzione (orchestratore)

- `superpowers:subagent-driven-development`, ogni sottoagente con `model: "sonnet"` esplicito; registro in `.superpowers/sdd/2026-12-29-context-04d-relazioni/progress.md`, decisioni in corsa nella forma «Ruling: <cosa> — <perché> — <costo se sbagliata>».
- Task in sequenza: 1 → 2 → 3. Revisione del Task 1 con due revisori; Task 2 e 3 con un revisore ciascuno (piccoli); revisione finale con la forma dei tre revisori più lo smistatore dei minori, al più un'ondata di correzioni.
- Atterraggio: rebase su `feat/context-phase` aggiornato, suite completa su 3.12 e 3.11, `git merge --ff-only`, push (autorizzato; se il terminale dà 403, il push lo fa l'utente da VS Code).
