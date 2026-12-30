# CONTEXT 04d, seguito — le chiavi esterne accettate nel raggruppamento delle capability — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** quando la fase 2 ha accettato delle chiavi esterne (relazioni fra tabelle), la fase 6 le usa come segnale in più per raggruppare le unità in capability: le due tabelle di ogni relazione accettata risultano più legate fra loro.

**Architecture:** il piano 04d aveva deciso (R04d-1) di non leggere le chiavi esterne accettate finché il piano 04a non ne avesse fissato i campi. DP04a-9 li ha fissati e i contratti (§2) ora rimandano lì. La fase 6 prende le relazioni accettate dal ledger con la funzione pubblica `db_relations.accepted_relations` del 04a, le stesse voci che `relations.accepted.yaml` rende, e aggiunge un peso fra le due unità `TBL:` di ogni relazione nel grafo delle unità che il Louvain raggruppa. Nessun arco nuovo nel grafo: una chiave esterna non è un arco (contratti §2).

**Tech Stack:** Python 3.11 (CI) / 3.12, stdlib + `jsonschema` + `pyyaml`, `pytest`.

**Spec e vincoli:** spec `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (§4.2, riga della fase 6: «community detection sul grafo di traceability»); contratti `docs/superpowers/specs/2026-12-22-context-contratti.md` §2 («Una foreign key non è un arco»: la fase 6 può leggere le relazioni accettate come segnale, campi di DP04a-9); piano 04d `docs/superpowers/plans/2026-12-24-context-04d-capabilities.md` (DP04d-1..15, R04d-1); piano 04a `docs/superpowers/plans/2026-12-28-context-04a-db.md` (DP04a-8, DP04a-9, statement fissi alla riga «Statement: per `accept` e `reject`…»). Registro: `.superpowers/sdd/2026-12-29-context-04d-relazioni/progress.md` (locale; contiene la tabella del pre-flight e i ruling).

## Global Constraints

Valgono tutti i Global Constraints del piano 04d. In particolare: uscite deterministiche byte per byte, aritmetica solo intera nel raggruppamento (DP04d-2); nessun `python -I`; nessun file della corsia A modificato (`db_relations.py`, `graph.py`, `scan.py`, i contratti, la guida d'ingresso e gli altri si **importano** o si leggono, non si toccano); file nuovi in UTF-8 e LF, e nei file esistenti le righe modificate conservano i terminatori del file (CRLF nel working tree, con `core.autocrlf=true`); commit con `git add` di percorsi espliciti e la riga `Co-Authored-By: Claude <noreply@anthropic.com>`; **suite completa verde prima di ogni commit**, senza eccezioni. Sul demo il ledger non ha claim di relazione: i golden di `phase6/` cambiano solo in `capabilities.yaml` (le chiavi di DP04d-19), e li rigenera il Task 1 che le introduce.

### Decisioni di piano

Continuano la numerazione del piano 04d.

| # | Decisione | Perché |
|---|---|---|
| DP04d-16 | **Da dove vengono le relazioni.** Da `db_relations.accepted_relations(<ultime revisioni dei claim>.values(), <fatti per id>)`: le voci con i campi di DP04a-9 (`table`, `parentTable`, `status`, …) dei claim di relazione `inferred` o `confirmed`. Il file `as-is/db/relations.accepted.yaml` non si legge: è il render di quella stessa funzione. Un `RelationsError` diventa `ScanRefused` con il messaggio della funzione, che nomina il claim (come DP04d-15a: non si costruisce sopra un ledger rotto): `capabilities-build` e il render dopo `apply` escono con 1 | il ledger è la fonte; il file potrebbe essere indietro rispetto al ledger (regola `RELATIONS_STALE`), e la fase 6 non deve dipendere dalla sua freschezza; la funzione è pubblica, quindi nessun parser nuovo e nessun nome privato |
| DP04d-17 | **Il segnale.** Per ogni voce, la coppia di unità `TBL:<table>` e `TBL:<parentTable>` (i nomi sono quelli normalizzati dallo schema del claim: maiuscoli, senza schema). Se entrambe sono unità del grafo (valori di `capabilities.unit_map`) e sono diverse, la coppia riceve un peso `FK_WEIGHT = 9`, che si somma ai pesi degli archi del codice, e la voce è **usata**; due voci sulla stessa coppia sommano i loro pesi. Ogni altra voce non pesa ed è **saltata**: una tabella che non è un'unità (fase 2 non girata per quella tabella, tabella fuori dal grafo, nome che non combacia con un id), oppure le due unità coincidono (chiave esterna su sé stessa, o due schemi che collassano nello stesso `TBL:`, contratti §2). Usate più saltate fanno sempre il numero delle voci. La `confidence` della voce non si usa | 9 è il peso di una lettura o scrittura SQL nel codice (`0.9 × 10`, DP04d-2): una dipendenza fra dati accettata da una persona vale quanto un accesso SQL, meno di una chiamata compilata (10); la confidence è un numero reale e romperebbe l'aritmetica intera; una chiave su sé stessa non lega due unità |
| DP04d-18 | **Nessun arco nuovo.** Il peso entra solo nel grafo interno delle unità che il Louvain raggruppa: nessuno strato cambia forma e nessuna colonna della mappa, dello strato `capabilities` o di `traceability.csv` cambia. Cambia invece il risultato del raggruppamento: la composizione dei gruppi, il numero delle capability e `unassigned_units`, perché una tabella senza archi di codice legata da una chiave esterna accettata entra in una capability. Possono nascere capability di livello 3 fatte di sole tabelle: il modello non le nomina (DP04d-9 vuole un file comprato fra le unità), quindi restano con l'etichetta provvisoria (DP04d-8c). Gli id restano stabili secondo DP04d-5 | contratti §2: una chiave esterna non è un arco e nessuna delle dieci `rel` la rappresenta; che una tabella legata a un'altra entri in un gruppo è l'effetto voluto del segnale |
| DP04d-19 | **`capabilities.yaml`.** `not_read` elenca solo `as-is/int/file-interfaces.csv`. Due chiavi nuove subito dopo `not_read`: `relations_used` (voci usate) e `relations_skipped` (voci saltate), interi. Si ricalcolano dal ledger a ogni render, anche dopo `apply`, come `stale_rules`: se dopo `capabilities-build` la fase 2 accetta altre chiavi esterne, i due numeri descrivono il ledger di oggi mentre i gruppi restano quelli della costruzione, finché non si rilancia `capabilities-build` | chi legge la mappa deve vedere se il segnale delle chiavi esterne c'è stato e quanto ha contato; salvare i conteggi della costruzione vorrebbe dire cambiare il formato della mappa |
| DP04d-20 | **R04d-1 emendato.** La fase 6 usa le chiavi esterne accettate (DP04d-16..19); `as-is/int/file-interfaces.csv` resta non letto finché il piano 04c non ne fissa le colonne. I contratti §2 e la guida d'ingresso, che sono della corsia A, restano formulati sul file `relations.accepted.yaml`: le voci sono le stesse; l'orchestratore lo segnala a Davide | i campi di DP04a-9 esistono; quelli del 04c non ancora |

## Review Focus

1. **Un claim di relazione malformato nel ledger** (per esempio colonne di lunghezza diversa): `capabilities-build` esce con 1 e nomina il claim, senza scrivere nulla; anche il render dopo `apply` rifiuta nominandolo. Test: `test_malformed_relation_claim_is_refused_naming_it` e `test_render_outputs_refuses_a_malformed_relation_claim` (Task 1), `test_build_refuses_a_malformed_relation_claim_and_writes_nothing` (Task 2).
2. **Una relazione verso una tabella che non è nel grafo, o su sé stessa**: nessun peso, contata in `relations_skipped`, nessun errore. Test: `test_relation_to_a_table_outside_the_graph_is_skipped_and_counted`, `test_self_referencing_relation_is_skipped_and_counted` (Task 1).
3. **Una relazione smentita** (`status: refuted`): non pesa (la esclude già `accepted_relations`). Test: `test_refuted_relation_is_ignored` (Task 1).
4. **Nessun claim di relazione**: le righe della mappa e ogni file del render sono identici a prima, salvo le chiavi di DP04d-19. Test: `test_no_relation_claims_leaves_the_rows_unchanged` (Task 1) e il golden (rigenerato nel Task 1: cambia solo `capabilities.yaml`).
5. **Una tabella senza archi di codice** legata da una chiave esterna accettata entra in una capability e lascia `unassigned_units`. Test: `test_isolated_table_joins_a_capability_through_a_relation` (Task 1).

---

### Task 1: Le relazioni accettate nel grafo delle unità

**Files:**
- Modify: `plugins/sdlc-suite/scripts/sdlc_asis/capabilities.py`, `plugins/sdlc-suite/scripts/sdlc_asis/render_capabilities.py`, `plugins/sdlc-suite/scripts/sdlc_asis/cli_capabilities.py` (solo la docstring del modulo: tra le cause dell'exit 1 di `capabilities-build`, anche un claim di relazione malformato)
- Modify: `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/expected/golden/phase6/capabilities.yaml` (rigenerato con `regen_golden_capabilities.py`, mai a mano)
- Test: `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_capabilities.py`, `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_render_capabilities.py`

**Interfaces:**
- Consumes: `db_relations.accepted_relations(claims: Iterable[dict], facts: Mapping[str, dict]) -> list[dict]` e `db_relations.RelationsError` (corsia A, sola importazione). La funzione vuole, per ogni fatto citato da un claim di relazione, `source_file` (stringa), `locator` leggibile, `extractor` (stringa) e `confidence` (numero finito, non bool): l'helper `_fact` dei test esistenti non basta.
- Produces, in `capabilities.py`:
  - `FK_WEIGHT = 9`; `NOT_READ = ("as-is/int/file-interfaces.csv",)`;
  - `accepted_relation_entries(claims: Mapping[str, dict], facts: Mapping[str, dict]) -> list[dict]`: chiama `accepted_relations(claims.values(), facts)`; un `RelationsError` diventa `ScanRefused` con lo stesso messaggio (DP04d-16);
  - `relation_weights(entries: list[dict], units: set[str]) -> tuple[Weights, int, int]`: pesi delle coppie ordinate `(a, b)` con `a < b` (le stesse chiavi di `unit_weights`), voci usate, voci saltate (DP04d-17); `units` è `set(unit_map(union).values())`;
  - `compute_rows(...)` somma i pesi di `relation_weights` a quelli di `unit_weights` prima del Louvain (stessa firma di oggi: le voci si calcolano da `claims` e `facts` che riceve già);
  - la docstring di `capabilities_build` (in `render_capabilities.py`) nomina il nuovo rifiuto fra i casi di `ScanRefused`.
- Produces, in `render_capabilities.py`: `capabilities_document(..., stale_rules=(), *, relations_used: int = 0, relations_skipped: int = 0)` scrive le due chiavi subito dopo `not_read` (DP04d-19); `render_outputs` le calcola con `accepted_relation_entries` e `relation_weights` sul ledger che legge già e le passa per nome.

- [ ] **Step 1: Test che falliscono.** Claim e fatti in memoria. Un claim di relazione ha `kind: design-recovery`, `status: inferred`, `relation: {table, columns, parent_table, parent_columns}` in maiuscolo ed `evidence` con id di fatti presenti nel dizionario dei fatti; i fatti dei claim di relazione hanno anche `extractor` (per esempio `"ddl+llm"`) e `confidence` (per esempio `1.0`): aggiungi nel file dei test un helper apposta (per esempio `_relation_fact`) o estendi `_fact` con parametri opzionali. Il grafo di prova può partire da `_two_cluster_union` (contiene già la tabella isolata `TBL:LONE`), aggiungendo le tabelle che servono.

```python
def test_accepted_relation_ties_two_table_units(): ...
    # due tabelle in comunità diverse senza la relazione; con la relazione il peso della coppia cresce di 9
    # (relation_weights) e, sul grafo di prova scelto apposta, le due tabelle finiscono nella stessa L3
    # (il test asserisce anche gli altri membri di quella L3)
def test_isolated_table_joins_a_capability_through_a_relation(): ...
    # TBL:LONE, senza archi, è in unassigned_units; con una relazione verso una tabella di un gruppo entra nella sua L3
def test_relation_to_a_table_outside_the_graph_is_skipped_and_counted(): ...   # used 0, skipped 1, nessun peso
def test_self_referencing_relation_is_skipped_and_counted(): ...   # table == parent_table -> used 0, skipped 1, nessun peso
def test_repeated_relation_pairs_add_up(): ...         # due relazioni sulla stessa coppia su colonne diverse -> peso 18, used 2
def test_refuted_relation_is_ignored(): ...            # status refuted -> nessuna voce, nessun peso
def test_relation_weight_adds_to_the_code_weight_of_the_same_pair(monkeypatch): ...
    # un arco di codice (READS, confidence 0.5, peso 5) e una relazione sulla stessa coppia: il peso passato a Louvain è 5 + 9
def test_malformed_relation_claim_is_refused_naming_it(tmp_path): ...
    # columns e parent_columns di lunghezza diversa, scritti in claims.jsonl ed evidence.ndjson di un progetto di prova
    # (come _project): cap.build_map solleva ScanRefused con l'id del claim
def test_no_relation_claims_leaves_the_rows_unchanged(): ...
    # riferimento: le righe di compute_rows sul grafo di prova scritte a mano nel test (o già fissate da un test
    # esistente sullo stesso grafo); senza claim di relazione compute_rows le dà identiche; relation_weights([], units)
    # == ({}, 0, 0)
```

In `test_asis_render_capabilities.py`:

```python
def test_yaml_document_has_the_keys_in_order_and_is_stable(): ...
    # il test esistente si aggiorna: chiavi in ordine ..., not_read, relations_used, relations_skipped, capabilities, ...;
    # not_read == ["as-is/int/file-interfaces.csv"]; senza i due argomenti valgono 0
def test_yaml_counts_the_relations_used_and_skipped(): ...   # capabilities_document con relations_used=2, relations_skipped=1
def test_render_outputs_refuses_a_malformed_relation_claim(tmp_path): ...
    # come test_render_outputs_refuses_a_malformed_line_in_any_file_it_reads: _project_with_map, poi un claim di
    # relazione malformato nel ledger -> ScanRefused con l'id del claim
def test_render_outputs_counts_the_relations_of_the_ledger_of_today(tmp_path): ...
    # la mappa è quella di una costruzione senza relazioni (0 usate, 0 saltate); poi la fase 2 accetta altre relazioni nel
    # ledger: i conteggi di render_outputs sono quelli di oggi (usate e saltate), i gruppi restano quelli della costruzione
```

- [ ] **Step 2: Verifica che falliscono.**
- [ ] **Step 3: Implementa** come da Interfaces; i pesi delle relazioni si sommano a quelli degli archi con le stesse coppie ordinate di `unit_weights`. Aggiorna le due docstring (modulo `cli_capabilities.py`, funzione `capabilities_build`).
- [ ] **Step 4: Rigenera il golden** dalla radice del plugin: `python examples/ordini-fatturazione-brownfield/regen_golden_capabilities.py`. Deve cambiare solo `phase6/capabilities.yaml` (`not_read` con un solo file, `relations_used: 0`, `relations_skipped: 0` dopo `not_read`); se cambia altro, fermati e riporta. La riga di `REVIEW.md` resta com'è (`pending-human-review`).
- [ ] **Step 5: Verifica** — i due file di test, `test_ctx_capabilities_golden.py` e la suite completa verdi; `git diff --stat` mostra solo i file di questo task.
- [ ] **Step 6: Commit** — `feat(sdlc-asis): le chiavi esterne accettate pesano nel raggruppamento delle capability`

### Task 2: Prova sul demo

**Files:**
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_capabilities_build.py`

**Interfaces:**
- Consumes: `phase6_helpers.copy_project`, `run_cli` (già importato nel file); `db_relations.render_relations`; `writer.make_fact`, `writer.dumps_line`, `writer.append_lines`, `writer.CLAIM_KEY_ORDER`, `writer.FACT_KEY_ORDER`; `spans.span_sha256` (o `spans.normalize_text` + `spans.span_sha256_of_text`: quest'ultima vuole testo già normalizzato).

- [ ] **Step 1: Test di caratterizzazione** — passano già dopo il Task 1 (il rosso del Task 1 era il golden, ormai rigenerato): lo Step 2 lo verifica, e il report lo dice.
  - `test_accepted_foreign_key_is_used_on_the_demo(post_phase3_project, tmp_path)`: con `copy_project` (non `built_copy`, che copia e costruisce insieme), accoda a `claims.jsonl` un claim di relazione `AS-DBORDINI-001` con `kind: design-recovery`, `status: inferred`, `relation`: `table ORDINI`, `columns [COD_CLI]`, `parent_table CLIENTI`, `parent_columns [ID_CLIENTE]`, statement fisso del 04a `"ORDINI.COD_CLI references CLIENTI.ID_CLIENTE; the schema does not declare this foreign key."`, `scope: {"tables": ["ORDINI", "CLIENTI"]}`; accoda a `evidence.ndjson` il suo fatto su `@of-legacy/db/ddl/01_tabelle.sql`, locator `L82` (la colonna `COD_CLI` di `ORDINI`), con `extractor="ddl+llm"`, `extractor_version="1"`, `method="static-read"`, `confidence=1.0` e l'hash dello span calcolato sul file del dataset `examples/ordini-fatturazione-brownfield/code/db/ddl/01_tabelle.sql` (identico al blob al pin); crea `as-is/db/` (`mkdir(parents=True)`) e scrive `as-is/db/relations.accepted.yaml` con `render_relations` sugli stessi claim e fatti (così `validate` non segnala `RELATIONS_STALE`); lancia `capabilities-build`: exit 0, `capabilities.yaml` con `relations_used: 1` e `relations_skipped: 0`, e `validate` stampa `OK`. Usa `dumps_line` con `CLAIM_KEY_ORDER` e `FACT_KEY_ORDER` e `append_lines` per accodare.
  - `test_build_refuses_a_malformed_relation_claim_and_writes_nothing(post_phase3_project, tmp_path)`: come sopra, ma con `parent_columns` di due colonne e senza scrivere `relations.accepted.yaml` (`render_relations` solleva sul claim malformato: così il test prova che il rifiuto viene dal ledger); `capabilities-build` esce con 1, il messaggio nomina `AS-DBORDINI-001`, e `as-is/capability-map.csv` non esiste.
- [ ] **Step 2: Verifica** che passano subito e riportalo.
- [ ] **Step 3: Verifica** — `test_ctx_capabilities_build.py` e la suite completa verdi; `git diff --stat` mostra solo il file di test.
- [ ] **Step 4: Commit** — `test(dataset): chiave esterna accettata sul demo della fase 6`

### Task 3: Documenti

**Files:**
- Modify: `plugins/sdlc-suite/skills/sdlc-asis-capabilities/SKILL.md` (Prerequisiti e passo 2), `docs/superpowers/context-decisioni-vincolanti.md` (solo la sezione «6. Piano 04d (corsia B)»), `docs/superpowers/plans/2026-12-24-context-04d-capabilities.md` (nota di emenda su DP04d-12), `docs/superpowers/plans/2026-12-19-context-00-indice.md` (solo la riga 04d)
- Test: `plugins/sdlc-suite/scripts/tests/context/test_ctx_capabilities_skill.py`

Le righe modificate conservano i terminatori dei file (CRLF nel working tree); `inject-asis-common.py --check` fa da rete.

- [ ] **Step 1: Test che fallisce** — `test_skill_states_the_limit_of_r04d_1` diventa: isola la sezione da `## Prerequisiti` alla `## ` successiva (una fetta locale nel test: non c'è un helper condiviso); nella fetta richiede `relations_used`, `relations_skipped`, `as-is/int/file-interfaces.csv` e «non letto»; vieta `relations.accepted.yaml`. Sul testo attuale è rosso (le due chiavi non ci sono).
- [ ] **Step 2: Verifica che fallisce.**
- [ ] **Step 3: Scrivi**, in frasi italiane piene:
  - **SKILL.md, Prerequisiti:** il punto «Limite noto (R04d-1)» si riscrive: le chiavi esterne accettate dalla fase 2 (claim di relazione) pesano nel raggruppamento quando ci sono; `capabilities.yaml` dice in `relations_used` quante ne sono state usate e in `relations_skipped` quante saltate (tabella fuori dal grafo o chiave su sé stessa); i due numeri si ricalcolano dal ledger anche dopo `apply`, quindi se si accettano chiavi esterne nella fase 2 dopo la costruzione si rilancia `capabilities-build`; `as-is/int/file-interfaces.csv` resta non letto finché la fase 5 (`sdlc-asis-integrations`) non ne fissa le colonne, e `capabilities.yaml` lo scrive in `not_read`.
  - **SKILL.md, passo 2:** fra le cause dell'exit 1 anche «un claim di relazione malformato (il messaggio ne riporta l'id)».
  - Il blocco «Contesto as-is» resta identico byte per byte; la skill resta sotto le 400 righe; nessun «piano 0x» nella skill.
  - **Estratto, sezione 6:**
    - la frase di apertura «Le decisioni `DP04d-*` sono scritte per esteso nel piano `plans/2026-12-24-context-04d-capabilities.md`» aggiunge «; quelle dalla DP04d-16 alla DP04d-20 nel piano del seguito `plans/2026-12-29-context-04d-relazioni.md`»;
    - la riga R04d-1 si riscrive come in DP04d-20, con Id «R04d-1 (emendato da DP04d-20)»;
    - riga DP04d-2: in coda alla cella «Regola» «*(Emendata da DP04d-18: una tabella senza archi entra in una capability se una chiave esterna accettata la lega a un'altra unità.)*»;
    - riga DP04d-8a: in coda alla cella «Regola» «*(Emendata da DP04d-19: dopo `not_read` vengono `relations_used` e `relations_skipped`.)*»;
    - righe nuove, dopo DP04d-15f, per DP04d-16 (fonte: il ledger, non il file; il rifiuto di un claim rotto), DP04d-17 (peso 9, coppie di unità `TBL:`, usate e saltate), DP04d-18 (nessun arco nuovo; cambiano gruppi e `unassigned_units`; L3 di sole tabelle con l'etichetta provvisoria), DP04d-19 (`not_read`, `relations_used`, `relations_skipped`, ricalcolati a ogni render). «Dove vive»: `capabilities.FK_WEIGHT`, `accepted_relation_entries`, `relation_weights`, `compute_rows`; `render_capabilities.capabilities_document`, `render_outputs`.
    - Non toccare le altre sezioni.
  - **Piano 04d, riga DP04d-12:** dentro l'ultima cella, prima del `|` finale, dopo «li fisseranno 04a e 04c», la nota « *(Emendata dal seguito sulle relazioni, piano `2026-12-29-context-04d-relazioni.md`: le chiavi esterne accettate si usano, DP04d-16..20; `file-interfaces.csv` resta non letto.)*».
  - **Indice, riga 04d:** nella colonna «Contenuto» la frase «e legge solo gli strati del grafo e il ledger; le FK accettate (04a) e le interfacce a file (04c) entreranno quando quei piani ne fisseranno i campi (R04d-1)» diventa «e legge gli strati del grafo e il ledger, comprese le chiavi esterne accettate dalla fase 2; le interfacce a file (04c) entreranno quando quel piano ne fisserà i campi (R04d-1, emendato da DP04d-20)»; nella colonna «Stato», dentro l'ultima cella e prima del `|` finale, «; seguito sulle chiavi esterne accettate ([piano](2026-12-29-context-04d-relazioni.md)) eseguito il 2026-12-29, 3 task». Solo fatti già veri: l'atterraggio si scrive dopo.
- [ ] **Step 4: Verifica** — il test della skill, `test_ctx_asis_skills.py`, `python scripts/inject-asis-common.py --check` (tutto `INVARIATO`) e la suite completa verdi; nessun nome di cliente né percorso assoluto.
- [ ] **Step 5: Commit** — `docs(context): seguito del 04d, chiavi esterne accettate nella skill, nell'estratto e nell'indice`

---

## Note per l'esecuzione (orchestratore)

- `superpowers:subagent-driven-development`, ogni sottoagente con `model: "sonnet"` esplicito; registro in `.superpowers/sdd/2026-12-29-context-04d-relazioni/progress.md`, decisioni in corsa nella forma «Ruling: <cosa> — <perché> — <costo se sbagliata>».
- Task in sequenza: 1 → 2 → 3. Revisione del Task 1 con due revisori; Task 2 e 3 con un revisore ciascuno (piccoli); revisione finale con la forma dei tre revisori più lo smistatore dei minori, al più un'ondata di correzioni.
- Atterraggio: rebase su `feat/context-phase` aggiornato, suite completa su 3.12 e 3.11, `git merge --ff-only`, push (autorizzato; se il terminale dà 403, il push lo fa l'utente da VS Code). Dopo l'atterraggio un commit `docs(context)` completa la riga 04d dell'indice con «atterrato il <data>, suite verde su 3.12 e 3.11, N test».
- Da segnalare a Davide (corsia A, nessuna modifica nostra): la guida d'ingresso (riga ~233, «04d legge `relations.accepted.yaml` (lo fissa 04a)») e i contratti §2 («04d li legge da lì») descrivono la lettura del file, mentre la fase 6 legge le stesse voci dal ledger con `db_relations.accepted_relations`; se un campo di `ENTRY_KEYS` cambia nome, i test del Task 1 lo rendono visibile al rebase.
