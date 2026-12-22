# Contratti fra le corsie dei piani 03-07

> Fase CONTEXT · piano 02b, Task 8 · 2026-12-22.
> Spec: `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4.1). Confini dei piani: `docs/superpowers/plans/2026-12-19-context-00-indice.md`.

**Questo documento è vincolante** per i piani 03, 04a-e, 05, 06 e 07, in entrambe le corsie. Fissa solo ciò che passa da una corsia all'altra (id, archi, formati, nomi, proprietà dei file, consegna): tutto il resto lo decide ogni piano da solo. Non modifica la spec e non la contraddice; dove la restringe, lo dice.

## Come si legge

- **[spec]**: il valore lo dà la spec. La citazione ha la forma «spec §4.1, riga 242» (numeri di riga della Rev. 4.1).
- **[la spec tace, deciso qui]**: la spec non dice nulla su quel punto; la decisione è di questo documento e vincola come il resto.
- **Restringe**: il documento limita una regola della spec (succede una volta sola, al §7) e cita la riga.
- **Esempi**: sul demo `plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/` (repo `of-legacy`, golden in `expected/golden/`). Dove il demo non contiene il caso, c'è scritto «nessun esempio sul demo».
- **Cambiare un punto**: si cambia qui, in un commit `docs(context):`, con il consenso scritto dell'altra corsia, *prima* di scriverlo nel codice. Chi scopre che un punto è sbagliato non lo aggira in silenzio.

## Le due corsie

| Piano | Contenuto (indice dei piani) | Corsia |
|---|---|---|
| 03 | `sdlc-asis-discovery` (fase 0) | A |
| 04a | `sdlc-asis-db` (fase 2) | A |
| 04b | `sdlc-asis-frontend` (fase 4) | **B** |
| 04c | `sdlc-asis-integrations` (fase 5) | A |
| 04d | `sdlc-asis-capabilities` (fase 6) | **B** |
| 04e | `sdlc-asis-spec` (fase 7) | **B** |
| 05 | `sdlc-impact` | A |
| 06 | `sdlc-conductor` | **B** |
| 07 | verifica e documentazione | A |

Le fasi 1 e 3 (`sdlc-asis-scan`, `sdlc-asis-backend`) sono già costruite dal piano 02 e restano in corsia A. La corsia A è di Davide; la B è del collega.

---

## 1. Id dei nodi

L'id è la chiave di giunzione fra gli strati: lo stesso id in più strati è **una** riga del render, con ogni campo preso dallo strato più specifico che lo ha valorizzato (`graph.merge_layers`; spec §4.1, riga 246). Gli id sono stabili attraverso i refresh, perché l'AFU li cita (spec §4.1, riga 225).

**Già fissati dalla spec** [spec §4.1, riga 242]. Non cambiano.

| Prefisso | `kind` | Grammatica | Esempio sul demo |
|---|---|---|---|
| `F:` | `file` | `F:@<repo>/<path>` | `F:@of-legacy/batch/run-export.sh` |
| `T:` | `type` | `T:<fqn>` | `T:it.demo.of.export.ExportFormatter` |
| `M:` | `method` | `M:<fqn>#<nome>/<arità>`; routine di DB: `M:<PACKAGE>.<ROUTINE>` oppure `M:<ROUTINE>`, maiuscolo e senza arità | `M:it.demo.of.clienti.CustomerDao#findById/2` · `M:PKG_FATTURAZIONE.CALCOLA_SCONTO` |
| `TBL:` | `table` | `TBL:<NOME>` | `TBL:CLIENTI` |
| `EP:` | `endpoint` | `EP:<METODO> <path>`; la chiave esatta è nel §2 | nessun esempio sul demo |
| `JOB:` | `job` | `JOB:<scheduler>:<nome>`, con `#L<n>` in coda se due righe dello stesso crontab hanno lo stesso nome | `JOB:cron:run-export.sh` |

**Nuovi** [la spec tace, deciso qui]. La spec elenca i prefissi `COL:` `SC:` `IF:` `RULE:` e l'id `CAP-L<n>-NN` (§4.1, righe 229-233), ma dà la grammatica solo dei sei sopra (riga 242). Le grammatiche dei nuovi sono queste:

| Id | `kind` | Lo crea | Grammatica | Esempio sul demo |
|---|---|---|---|---|
| `COL:` | `column` | 04a, strato `db` | `COL:<TABELLA>.<COLONNA>`; `<TABELLA>` e `<COLONNA>` normalizzate come `TBL:` (senza prefisso di schema, maiuscolo) | `COL:CLIENTI.PARTITA_IVA` (`db/ddl/01_tabelle.sql`, riga 30) |
| `SC:` | `screen` | 04b, strato `frontend` | pagina: `SC:@<repo>/<path>`; route di una SPA: `SC:<repo>:<route>` | pagina: `SC:@of-legacy/fe/webapp/ordini.jsp`. Route di SPA: nessun esempio sul demo (il FE è JSP e JS) |
| `M:@` | `method` | 04b, strato `frontend` | funzione client: `M:@<repo>/<path>#<funzione>/<arità>` | `M:@of-legacy/fe/webapp/js/ordine.js#partitaIvaOk/1` (`ordine.js`, riga 24) |
| `IF:` | `interface` | 04c, strato `integrations` | `IF:<id>`, con `<id>` l'id dell'interfaccia in `landscape.yaml`; se manca, lo slug `<tipo>-<controparte>-<nome>` | `IF:IF_FATT_OUT` (`landscape.yaml`, riga 26). Slug: nessun esempio sul demo |
| `CAP-` | `capability` | 04d, strato `capabilities` | `CAP-L<n>-NN`: `<n>` è il livello (1-3), `NN` un progressivo di almeno due cifre | nessun esempio sul demo (il golden non ha capability) |
| `RULE:` | `rule` | 04d, strato `capabilities` | `RULE:<claim_id>`, con l'id `AS-<AREA>-NNN` del claim come in `claims.jsonl`, senza revisione | `RULE:AS-ORDINI-003` (la regola sulla partita IVA, in `expected/golden/phase3-llm/rules.candidate.jsonl`): il claim esiste nel ledger, il nodo non esiste ancora nel golden |

Precisazioni, tutte [la spec tace, deciso qui]:

- **`M:@...` estende** la grammatica `M:<fqn>#<nome>/<arità>` della spec. Si distingue dalla forma Java per la `@` dopo `M:` (un fqn non comincia mai con `@`). Il codice che spezza un id di metodo deve gestire entrambe.
- **`CAP-L<n>-NN` è prefissa solo di nome**: è l'unico id senza `<PREFISSO>:`, di proposito, come la spec lo scrive (riga 230). Chi spezza un id su `:` deve trattarlo a parte.
- **`RULE:` lo crea solo il piano 04d**, nello strato `capabilities`. Prima di quel piano nessuno scrive nodi `rule`; nessun altro piano li crea. Gli archi che li toccano stanno anch'essi nello strato `capabilities` (§2, §3).
- **`SC:` e `F:` sono nodi diversi**: la pagina `ordini.jsp` è `F:@of-legacy/fe/webapp/ordini.jsp` per la fase 1 e `SC:@of-legacy/fe/webapp/ordini.jsp` per la fase 4.
- **Gli id di `landscape.yaml` sono etichette, non id di nodo.** Per le interfacce l'etichetta entra nell'id (`IF:IF_FATT_OUT`); per i job no: il batch dichiarato `JOB_EXPORT_FATTURE` e il nodo `JOB:cron:run-export.sh` sono lo stesso job visto da due fonti, e li abbina la fase che li usa, non l'uguaglianza di stringa. `claim.scope.jobs` contiene l'id del nodo senza prefisso (`cron:run-export.sh`) e `claim.scope.interfaces` l'id dell'interfaccia (`IF_FATT_OUT`), come nella decisione DP26 del piano 02b. Le altre voci di `claim.scope` (`capabilities`, `screens`, `endpoints`, `tables`) sono etichette dichiarate: la fase che le usa le abbina ai nodi.

**`TBL:<NOME>` resta com'è** (il golden non cambia). Due tabelle omonime di schemi diversi **collassano in un solo nodo `TBL:<NOME>`**: è già così per costruzione, perché il backend toglie il prefisso di schema e porta il nome in maiuscolo (`backend_sql.py`, riga 131) e `graph.merge_layers` fonde in una riga i nodi con lo stesso id. Lo schema è un **attributo** della tabella in `as-is/db/schema.json`, non parte dell'id. La fase 2 usa la stessa normalizzazione e **elenca ogni collisione in `as-is/db/extraction-report.json`** (file nuovo, del piano 04a) invece di tentare di tenerle separate. Esempio sul demo: `TBL:CLIENTI`, unica; nessun esempio di collisione (il demo ha un solo schema).

---

## 2. Archi

`edges.csv`: `src, dst, rel, confidence, evidence` [spec §4.1, righe 237-240]. La spec dice solo che l'arco è orientato, tipizzato, con `confidence` ed `evidence` su ogni arco; **non dice in che verso va**. Il verso è deciso qui [la spec tace, deciso qui], in modo coerente con ciò che i golden di fase 1 e 3 già contengono: **la sorgente è chi agisce**: chi chiama, chi legge, chi espone, chi consuma, la pagina che naviga, il job che schedula, il contenitore che contiene, il tipo che implementa, il file che importa.

| `rel` | Sorgente → destinazione | Strato che lo scrive | `confidence` |
|---|---|---|---|
| `CONTAINS` | `F:` → `T:`; `T:` → `M:` | backend | 1.0 |
| `CONTAINS` | `TBL:` → `COL:` | db | 1.0 (colonna dichiarata nel DDL; `evidence` = riga del DDL) |
| `CONTAINS` | `CAP-…` → qualunque membro | capabilities | **0.6, fisso** (vedi sotto) |
| `CALLS` | `M:`, `T:` o `F:` (uno script) → `M:` | backend | 1.0 · 0.9 · 0.6 · 0.5 · 0.2 |
| `READS` / `WRITES` | `M:` → `TBL:` | backend | 0.9 |
| `EXPOSES` | `M:` → `EP:` | backend | 1.0 |
| `EXPOSES` | `M:` o `F:` che offre l'interfaccia → `IF:` (direzione `inbound`) | integrations | a scelta di 04c |
| `CONSUMES` | `SC:` o `M:@…` (client) → `EP:` | frontend | a scelta di 04b |
| `CONSUMES` | `M:`, `F:` o `JOB:` che usa l'interfaccia in uscita → `IF:` (direzione `outbound`) | integrations | a scelta di 04c |
| `NAVIGATES` | `SC:` → `SC:` | frontend | a scelta di 04b |
| `IMPLEMENTS` | `T:` che implementa → `T:` interfaccia o tipo implementato | backend | 1.0 |
| `SCHEDULES` | `JOB:` → `F:` (il file che il job lancia) | backend | 1.0 |
| `IMPORTS` | `F:` che importa → `F:` importato | scan | 1.0 · 0.9 · 0.6 · 0.5 |

Sono tutte le dieci `rel` di `graph.EDGE_RELS`. Il verso fissato qui è quello **di scrittura**: l'attraversamento per `rel` lo decide il piano 05. La spec non dice nulla delle righe nuove, e le decide questo documento: `TBL:` → `COL:` a `1.0`, `CAP-…` → membro a `0.6`, e gli archi verso `IF:`, dove la `rel` è quella della risorsa (chi offre l'interfaccia la `EXPOSES`, chi la usa la `CONSUMES`) e l'`IF:` è sempre la destinazione. Le confidence «a scelta» le decide il piano che scrive lo strato, dentro l'insieme chiuso.

Esempi sul demo (righe di `edges.csv` dei golden, `src,dst,rel,confidence,evidence`):

```
F:@of-legacy/be/src/main/java/it/demo/of/ordini/Order.java,T:it.demo.of.ordini.Order,CONTAINS,1.0,@of-legacy/be/src/main/java/it/demo/of/ordini/Order.java#L10
F:@of-legacy/batch/run-export.sh,M:it.demo.of.batch.EsportaFattureJob#main/1,CALLS,0.9,@of-legacy/batch/run-export.sh#L83
M:it.demo.of.ordini.OrderDao#search/5,TBL:ORDINI,READS,0.9,@of-legacy/be/src/main/java/it/demo/of/ordini/OrderDao.java#L45
M:it.demo.of.ordini.OrderDao#insert/2,TBL:ORDINI,WRITES,0.9,@of-legacy/be/src/main/java/it/demo/of/ordini/OrderDao.java#L135
T:it.demo.of.export.formatters.LegacyCsvFormatter,T:it.demo.of.export.ExportFormatter,IMPLEMENTS,1.0,@of-legacy/be/src/main/java/it/demo/of/export/formatters/LegacyCsvFormatter.java#L17
JOB:cron:run-export.sh,F:@of-legacy/batch/run-export.sh,SCHEDULES,1.0,@of-legacy/batch/crontab#L9
F:@of-legacy/batch/crontab,F:@of-legacy/batch/run-export.sh,IMPORTS,0.6,@of-legacy/batch/crontab#L9
```

Senza esempio nei golden attuali (li scriveranno le fasi 2, 4, 5 e 6): `CONTAINS` `TBL:CLIENTI` → `COL:CLIENTI.PARTITA_IVA` con `evidence` `@of-legacy/db/ddl/01_tabelle.sql#L30`; `NAVIGATES` `SC:@of-legacy/fe/webapp/ordini.jsp` → `SC:@of-legacy/fe/webapp/ordine-dettaglio.jsp` con `evidence` `@of-legacy/fe/webapp/ordini.jsp#L137`; `EXPOSES` e `CONSUMES` verso `EP:` o `IF:`: nessun esempio sul demo (il golden non ha nodi `EP:` né `IF:`, e il FE è fatto di JSP).

### Confidence ed evidenza

- `confidence` appartiene a un **insieme chiuso**, `1.0 · 0.9 · 0.6 · 0.5 · 0.2` [spec §4.1, riga 244; `graph.CONFIDENCES`, stringhe nel CSV]. Da `0.6` in su è evidenza forte; `0.5` è riservato a riflessione e menzioni testuali. Nessun altro valore passa `Edge`.
- `evidence` è un puntatore `<source_file>#L<n>`, `@<repo>/<path>#L<riga>` per il codice; un path che non comincia per `@` è relativo alla radice del progetto [spec §4.1, riga 244 e §4.1 «`source_file` di un fatto sul codice»].

### La chiave `EP:` (giunzione fra backend e frontend)

La spec dà `EP:<METODO> <path>` e nient'altro; la chiave esatta è quella che il backend costruisce oggi [la spec tace, deciso qui: si adotta il comportamento di `backend.py`, riga 211, `f"EP:{verb} {path}"`]:

- `<METODO>` in maiuscolo: `GET`, `POST`, `PUT`, `DELETE`, `PATCH`, `HEAD`, `OPTIONS`, `TRACE`, oppure `ANY` quando il backend non può stabilirlo (un `@RequestMapping` senza `RequestMethod`, il `service` di un servlet);
- `<path>` = il path di classe e quello di metodo, uniti con **un solo** `/` in mezzo, **come scritti** nelle annotazioni (il valore di `@WebServlet` così com'è; `/` se nessun livello scrive un path). Nessun context root dell'applicazione, nessuna query string, nessun cambio di maiuscole, i segnaposto (`{id}`) restano com'erano.

Il frontend (04b) **non conia chiavi `EP:`**. Un arco `CONSUMES` punta alla chiave di un nodo `EP:` che esiste nello strato `backend`; la chiamata del client che non trova corrispondenza non genera un arco pendente: va in `graph/layers/frontend.frontier.csv` come `unresolved-call` (§4). Come il piano 04b porta l'URL chiamato dal client nella forma di una chiave (togliere context root e query string, confrontare con i modelli di path del backend) è affar suo.

### Appartenenza a una capability

L'appartenenza a una capability è un arco `CONTAINS` da `CAP-L<n>-NN` al membro, scritto **solo nello strato `capabilities`**. È un arco derivato dalla community detection (spec §4.2, riga 288), non letto nel codice; ma `confidence` ed `evidence` sono obbligatori su ogni arco, quindi si fissano una volta per tutte [la spec tace, deciso qui]:

- `confidence` = **`0.6`**, sempre (la più bassa fra le forti: `0.5` è riservata a riflessione e menzioni testuali);
- `evidence` = `as-is/capability-map.csv#L<n>`, dove `<n>` è la riga del membro nel file `capability-map.csv` della fase 6 (il file che la spec nomina a §4.2, riga 288, e colloca nella radice di `as-is/` a §4.1). La riga 1 è l'intestazione. Il file ha una riga per coppia (capability, membro); le sue colonne le fissa 04d.

### Una foreign key accettata non è un arco

Una foreign key inferita e accettata da un umano **non è un arco del grafo**: vive in `as-is/db/relations.accepted.yaml` [spec §4.2, righe 284 e 293: frammento di config in formato tbls + attributes SchemaCrawler, mai DDL reale], e la fase 6 (04d) la può leggere come segnale. La spec non fissa i campi di quel file: li fissa il piano 04a nel proprio piano, e 04d li legge da lì. Le FK dichiarate nel DDL non sono archi neppure loro [la spec tace, deciso qui]: restano un attributo in `db/schema.json`. Nessun arco `READS` o `WRITES` punta a un `COL:` nella finestra dei piani 03-07: la colonna si raggiunge solo con il `CONTAINS` della sua tabella.

### Nessun arco pendente

Un arco con un estremo senza nodo è un arco pendente (`graph.dangling_targets` li elenca; il golden test «grafo senza archi pendenti» fallisce se ce ne sono). Per questo uno strato scrive anche il nodo di ogni estremo che introduce: il backend scrive `TBL:CLIENTI` con solo `id`, `kind` e `name`, e lo strato `db`, quando c'è, completa la riga (`merge_layers`).

---

## 3. Che cosa attraversa l'impact

**`sdlc-impact` (piano 05) attraversa tutti gli strati tranne `capabilities`**, **compresi gli archi a `0.2`**.

- **Gli archi a `0.2`** (da due a cinque candidati di una chiamata ambigua, `backend_calls.py`) restano dentro. Sullo scheletro del grafo si ottimizza la recall, non la precision: un falso negativo è una regressione non testata [spec §4.1, invariante 7 e suo corollario, righe 256-262; rischio a riga 615]. Esempio sul demo: `M:it.demo.of.fatturazione.InvoiceService#emettiFattura/3` → `M:it.demo.of.common.BusinessException#getCodice/0`, `CALLS` a `0.2`: se un cambio a `getCodice/0` ha effetto su `emettiFattura/3`, lo dice solo quell'arco, e `impact` lo segue.
- **`capabilities` resta fuori** perché un nodo `CAP-…` contiene tutti i suoi membri: attraversarlo li collegherebbe tutti fra loro, e ogni raggio esploderebbe fino a coprire tutta la capability. L'appartenenza non è una dipendenza.
- **Conseguenza pratica**: il render `graph/edges.csv` è l'unione di tutti gli strati e non dice da quale strato viene un arco. `impact` legge quindi i cinque strati `scan`, `db`, `backend`, `frontend`, `integrations` uno per uno (`graph.read_layer`), non il render.

Il documento non decide il resto di `impact`: verso di attraversamento per `rel`, profondità, forma dell'output sono del piano 05. Esempio sul demo: nessun esempio di strato `capabilities` (lo scrive 04d).

---

## 4. Frontiera

**Nuovo, la spec tace.** La spec non definisce nessun file di frontiera. Serve perché `sdlc-impact` possa dire «qui il grafo non arriva», invece di tacere (spec §4.1, invariante 7, riga 258; §4.5, riga 477: `baseline:truncated-radius` scatta quando il raggio tocca il confine della regione non analizzata).

**Il file.** Ogni fase che ha uno strato scrive anche `as-is/graph/layers/<strato>.frontier.csv`, accanto ai file dello strato, con colonne `node, reason, evidence`. Le fasi senza strato (0 e 7) non lo scrivono. Regole di forma come per gli strati del grafo: riga di intestazione, UTF-8 senza BOM, fine riga LF, righe ordinate per `(node, reason, evidence)`, una riga data due volte si scrive una volta. Una fase che ha girato e non lascia nulla di irrisolto scrive il file con la sola intestazione: l'assenza del file significa «fase non girata, oppure precedente a questo contratto» e `impact` la tratta come `layer-missing:<strato>`. `read_layer` e `merge_layers` non toccano questi file.

- **`node`**: l'id di un nodo; se il nodo non esiste, l'id dell'asset di `landscape.yaml` oppure `@<repo>`.
- **`evidence`**: lo stesso puntatore degli archi (`<source_file>#L<n>`).
- **`reason`**, uno dei seguenti:

| `reason` | Significato | `node` | Esempio sul demo |
|---|---|---|---|
| `unresolved-call` | punto di chiamata senza destinatario risolvibile; per il frontend anche la chiamata del client senza `EP:` corrispondente | `M:` o `F:` chiamante | nessun esempio sul demo |
| `reflection-unresolved` | caricamento riflessivo il cui bersaglio non è un letterale né una property | `M:` che contiene la chiamata | `M:it.demo.of.common.DbConnectionFactory#open/0`, `Class.forName(DRIVER)` alla riga 23: è l'unico `calls.unresolved` del report della fase 3 (README del demo) |
| `dynamic-sql` | SQL composto a runtime: le tabelle toccate non sono determinabili | `M:` | nessun esempio sul demo |
| `partial-parse` | file o corpo letto solo in parte (errore di parsing, costrutto non supportato) | `F:` | nessun esempio sul demo |
| `language-inventory-only:<lingua>` | linguaggio di cui il motore fa solo l'inventario (nessun simbolo, nessun arco) | `F:` di ogni file in quella lingua | nessun esempio sul demo |
| `layer-missing:<strato>` | il nodo rimanda a uno strato che nessuna fase ha ancora scritto | il nodo che rimanda | nessun esempio sul demo |
| `asset-not-granted` | asset del landscape con `access` diverso da `granted`: la fase non ha potuto leggerlo | id dell'asset | `OF_ORA`, `as-is/discovery/landscape.yaml#L18` |
| `out-of-scope` | asset che il landscape dichiara fuori perimetro | id dell'asset | `MAGAZZINO_AS400`, `as-is/discovery/landscape.yaml#L45` |
| `dangling-target` | un arco punta a un id che nessuno strato scrive | l'id mancante | nessun esempio sul demo |
| `unscanned-repo` | repo del landscape non analizzato (non clonato o senza pin) | `@<repo>` | nessun esempio sul demo |

**Chi legge.** Il piano 05. Un raggio che raggiunge un nodo di frontiera non è pulito; come lo riporta (token, dettaglio per `reason`) lo decide 05, con il vincolo della spec: il token è `baseline:truncated-radius` (§4.5, riga 477).

**Secondo contratto: il conteggio degli archi.** La frontiera elenca ciò che l'estrattore *sapeva* irrisolto; un arco tolto a mano non è tra quei nodi. Il test di completezza della spec (§8, riga 568: con un arco noto rimosso, `impact` deve segnalare il radius come troncato) richiede quindi anche questo: **il report di estrazione di ogni strato porta il numero di archi scritti**, in un campo intero `edges` (le righe di dati di `graph/layers/<strato>.edges.csv`). Se `impact` legge nello strato meno righe di `edges`, oppure lo strato ha il file degli archi ma il report manca o non ha `edges`, **non restituisce un raggio pulito**: lo riporta troncato. I report sono: `as-is/scan/extraction-report.json` (fase 1, nuovo), `as-is/db/extraction-report.json` (fase 2, nuovo), `as-is/be/extraction-report.json` (fase 3, esiste), `as-is/fe/extraction-report.json` (fase 4, nuovo), `as-is/int/extraction-report.json` (fase 5, nuovo). Lo strato `capabilities` non ne ha bisogno: `impact` non lo attraversa (§3). L'arco del test va tolto dal file dello strato, che è la sorgente: il render `graph/edges.csv` si rigenera dall'unione e non si modifica a mano (spec §4.1, riga 246).

**Chi lo scrive.** Le fasi nuove (2, 4, 5) scrivono frontiera e `edges` fin dal primo commit del loro piano (04a, 04b, 04c). Il **retrofit delle fasi 1 e 3** (frontiera, `edges`, e i file nuovi qui sopra) lo fa il **piano 05**, corsia A: cambia i golden byte per byte `phase1/` e `phase3/`, quindi segue la regola del §9 (rigenerare con `regen_golden.py`, rileggere a mano i file cambiati).

**Perimetro intero.** L'invariante 7 vale anche qui. Estrazione, strati e frontiere coprono l'**intero perimetro** dichiarato in `landscape.yaml`; le slice limitano solo le metà LLM [spec §4.1, riga 256; le due eccezioni, fase 2 e fase 4, sono alle righe 284 e 286].

---

## 5. Sottocomandi e cartelle

**Registro.** Un sottocomando si aggiunge con **un file**, `sdlc_asis/cli_<nome>.py`, scoperto da solo; nessuna riga di `__main__.py` cambia. Il modulo espone `register(commands) -> dict[str, Handler]` e, se la sua fase scrive file dopo `apply`, `RENDERERS: dict[fase, Callable[[Path], list[str]]]` (un render rifiuta alzando `ScanRefused` e restituisce i path relativi scritti). Gli helper comuni stanno in `sdlc_asis/cliutil.py`. `validate` e `apply` restano in `__main__.py` e nessun modulo può registrarli. Ogni fase dichiara il proprio contratto in `templates/asis/phases/<fase>.json` (validato da `phase.schema.json`, caricato da `sdlc_asis/phases.py`).

**Nomi** [la spec tace: non dà nessun nome di sottocomando; si segue il precedente `backend-extract` / `backend-prepare` / `backend-ingest`, deciso qui]:

| Piano | Modulo | Sottocomandi | Cartella di lavoro |
|---|---|---|---|
| (02) fase 1 | `cli_scan.py` | `repos`, `scan`, `select` | `as-is/.work/scan/` |
| (02) fase 3 | `cli_backend.py` | `backend-extract`, `backend-prepare`, `backend-ingest` | `as-is/.work/backend/` |
| 03 | `cli_discovery.py` | `discovery-*` (i suffissi li sceglie il piano 03) | `as-is/.work/discovery/` |
| 04a | `cli_db.py` | `db-extract` (+ `db-prepare`, `db-ingest`) | `as-is/.work/db/` |
| 04b | `cli_frontend.py` | `frontend-extract` (+ `frontend-prepare`, `frontend-ingest`) | `as-is/.work/frontend/` |
| 04c | `cli_integrations.py` | `integrations-extract` (+ `integrations-prepare`, `integrations-ingest`) | `as-is/.work/integrations/` |
| 04d | `cli_capabilities.py` | `capabilities-build` (+ `capabilities-prepare`, `capabilities-ingest`) | `as-is/.work/capabilities/` |
| 04e | `cli_spec.py` | `spec-questions`, `spec-render`, `spec-import` (+ `spec-prepare`, `spec-ingest` se la fase ha una metà LLM) | `as-is/.work/spec/` |
| 05 | `cli_impact.py` | `impact` | nessuna |
| 06 | `cli_status.py` | `status` | nessuna |

- **Le metà LLM** delle fasi 2-7 aggiungono `<fase>-prepare` e `<fase>-ingest` sopra `sdlc_asis/bridge_common.py`. `prepare` costruisce il payload **solo** attraverso il builder di `egress.py` (il filtro `egress_guard`, invariante 3: mai righe di dati, mai un prompt composto a mano; spec §4.1, riga 252); `ingest` è l'unico comando che legge il risultato del modello. Come nella fase 3 (DP19 del piano 02), nessuna metà LLM scrive nel ledger: produce `as-is/.work/<fase>/proposals.json`, e solo `apply` lo applica (spec §4.3, riga 414). La transizione di un claim che la spec attribuisce alla fase (riga 189) entra quindi nel ledger con l'`apply` di quella fase. La fase 0 sceglie da sé i suoi `discovery-*`.
- **L'estrazione deterministica** (`<fase>-extract`, `capabilities-build`) non chiama mai un modello e lavora sull'intero perimetro (§4, «Perimetro intero»).
- **Tre nomi per fase, da non confondere**: il nome della fase (`discovery, scan, db, backend, frontend, integrations, capabilities, spec`) dà la cartella di lavoro e il nome del contratto; il nome dello **strato** del grafo (`graph.LAYER_ORDER`: `scan, db, backend, frontend, integrations, capabilities`; `null` per fase 0 e 7) dà i file di `graph/layers/`; la **cartella dei deliverable** è breve (`db/`, `be/`, `fe/`, `int/`). Esempio sul demo: la fase `backend` lavora in `as-is/.work/backend/`, scrive lo strato `backend` e deposita in `as-is/be/`.

**Uscite di ciascuna fase** [spec §4.2, righe 282-289, sotto la cartella che la spec indica; §4.1 colloca `db/ be/ fe/ int/` come «i deliverable per strato». Nella tabella della spec il prefisso di cartella sta sul primo file di ogni riga e vale per tutta la riga]:

| Fase | Uscite | Cartella sotto `as-is/` |
|---|---|---|
| 0 | `landscape.yaml`, `assessment.md` (+`.en`, `.docx`), `risks.md`, `interviews/*` | `discovery/` |
| 1 | `inventory.jsonl`, `slice-plan.md`, misure per pin | radice, e `scan/<repo_id>/` |
| 2 | `schema.json`, `relations.candidates.jsonl` → `relations.accepted.yaml`, `relations.probes.csv`, `table-classification.csv`, `crud-matrix.csv`, `erd.mmd`; in più `extraction-report.json` (§1, §4) | `db/` |
| 3 | `symbols.jsonl`, `rules.jsonl`, `tx-boundaries.json`, `jobs.json`, `dead-code-candidates.csv`, `extraction-report.json` | `be/`; i CSV del grafo in `graph/` |
| 4 | `screens.json`, `navigation.json` + `.graphml`, `fields.csv`, `validation-rules.json`, `aria/<screen>.yaml`, `tokens.json`; in più `extraction-report.json` | `fe/` |
| 5 | `interfaces.yaml`, `contracts/*`, `file-interfaces.csv`; in più `extraction-report.json` | `int/` |
| 6 | `capabilities.yaml`, `capability-map.csv`, `traceability.csv`, `service-map.mmd` | radice |
| 7 | `AFU-ASIS-<slice>.md` (+`.en`, `.docx`), `parity/*.feature`, `questions-<batch>.md` | radice, e `parity/` |

Il ledger (`claims.jsonl`, `evidence.ndjson`), `manifest.json`, `decisions.md` e i render del grafo non li scrive nessun piano a mano: li scrive il codice comune (`apply`, `writer.py`, `graph.merge_layers`), che è della corsia A (§6).

---

## 6. Proprietà dei file

**Regola di default**: un file appartiene alla corsia del piano che lo **crea**; **ogni file non elencato qui sotto e non creato da un piano appartiene alla corsia A**. Una modifica a un file dell'altra corsia è un **commit a sé**, con soggetto che comincia per `core:` (ad esempio `core: fix(sdlc-asis): ...`), con il **consenso dell'altra corsia** prima di atterrare e una riga `Consenso: <chi>, <data>` nel corpo. Non si mescola mai con altro lavoro.

| Corsia | File |
|---|---|
| **A** | gli schemi `templates/asis/{claim,evidence,landscape,manifest}.schema.json` e `sdlc_asis/schemas.py` (che li elenca) |
| **A** | `graph.py`, `rules.py`, `writer.py`, `ledger.py`, `backend.py` e gli altri `backend_*.py`, `egress.py`, `inventory.py`, `importgraph.py`, `bridge.py`, `bridge_common.py`, `scan.py`, `slices.py`, `spans.py`, `repos.py`, `config.py`, `lexing.py`, `java.py`, `render_slices.py`, `golden.py` |
| **A** | l'infrastruttura comune: `__main__.py`, `cli_registry.py`, `cliutil.py`, `phases.py`, `cli_scan.py`, `cli_backend.py`, `scripts/new-asis-skill.py`, `scripts/inject-asis-common.py`, `workflows/README.md` |
| **A** | il demo e i test comuni: `regen_golden.py`, `expected/traps.yaml`, i golden `phase1/`, `phase3/` e `phase3-llm/`, `scripts/tests/context/conftest.py`, `ctx_helpers.py`, `post_phase3.py` e i test che esistono oggi |
| **A** | i file nuovi dei piani 03, 04a, 04c, 05, 07 |
| **B** | i file nuovi dei piani 04b, 04d, 04e, 06: moduli `cli_<fase>.py` e i motori delle fasi 4, 6 e 7, `cli_status.py`, le cartelle `skills/sdlc-asis-{frontend,capabilities,spec}/` e `skills/sdlc-conductor/`, i contratti `templates/asis/phases/{frontend,capabilities,spec}.json`, i test e i golden nuovi (`phase4/`, `phase6/`, `phase7/`) |
| **B** | `templates/asis/phase.schema.json`, dal piano 06 (che è l'unico a estenderlo) |
| entrambe | `docs/superpowers/plans/2026-12-19-context-00-indice.md`, `expected/golden/REVIEW.md` e il README del demo: ciascuna corsia tocca **solo le proprie righe** |

Esempio sul demo: i golden `expected/golden/phase3/` sono di A, `expected/golden/phase4/` (che scriverà 04b) sarà di B; se 04b ha bisogno di una trappola nuova in `expected/traps.yaml`, o di un valore nuovo in `NODE_KINDS` di `graph.py`, fa un commit `core:` con il consenso di A.

Punti dove un commit `core:` della corsia B è **prevedibile**, da chiedere presto: `bridge_common.py` (tre dei cinque consumatori, 04b, 04d e 04e, sono in B); `regen_golden.py` (§9); `conftest.py` e `ctx_helpers.py` in `scripts/tests/context/` (fixture condivisi). I test e gli helper propri di un piano stanno in file nuovi, del piano.

---

## 7. Proprietà dei verdetti

**Politica di instradamento che restringe di proposito la spec.** La spec (§4.1, riga 189) dice che una fase «tocca» un claim se il suo run ha prodotto almeno un'evidenza su un artefatto che interseca lo `scope` del claim, e che se due fasi arrivano a verdetti opposti `refuted` vince. **Non ripartisce i claim fra le fasi.** Questo documento aggiunge una ripartizione, limitata a `scope.interfaces`:

- **La fase 5 giudica i claim con `scope.interfaces` non vuoto; la fase 3 non li manda al modello.** Un claim su un'interfaccia ha bisogno della triangolazione (statico, broker, scheduler, DB link: spec §4.2, riga 287) che la fase 3 non ha: affidarlo al solo codice darebbe un `confirmed` su una prova parziale.
- **I claim con `scope.jobs` restano alla fase 3**, che possiede i nodi `JOB:` (spec §4.2, riga 285: «job e scheduler», `be/jobs.json`). Non vale quindi «la fase 5 giudica anche i claim con `scope.jobs`»: sarebbe in contrasto con la riga 285 della spec, che mette i job nella fase 3.
- **Resta valida la regola della spec**: se una fase giudica comunque un claim che non era suo (ad esempio la fase 5 produce evidenza su un job), i verdetti opposti si risolvono con `refuted` che vince e `refuted_by` conserva entrambi i fatti.

**Chi la implementa.** Il piano 04c (corsia A): aggiunge il filtro a `_declared_for` di `bridge.py` (la fase 3 salta i claim con `scope.interfaces`) e costruisce la selezione della fase 5. Oggi **nulla lo fa**: `slices.scope_intersects` legge solo `scope.repos` e `scope.modules`, quindi `scope.interfaces` e `scope.jobs` (aggiunti allo schema dal Task 5 del piano 02b) non decidono ancora l'appartenenza di un claim a una slice. Una conseguenza da chiudere nello stesso piano: un claim con **solo** `scope.jobs` (senza `repos` né `modules`) non interseca nessuna slice, quindi nessuna fase lo giudica e resta `declared`, contato in `COVERAGE.md` come dichiarato non verificato (spec §4.1, riga 187). Perché la fase 3 possa giudicarlo, 04c fa leggere `scope.jobs` a quella selezione, con i nodi `JOB:` delle slice.

Esempio sul demo: nessun claim del demo ha `scope.interfaces` né `scope.jobs` (i sette claim di `specs/as-is/claims.jsonl` hanno `modules`, `tables`, `repos` o `capabilities`), quindi nulla cambia per loro. Esempio costruito, non nel demo: un claim con `scope: {interfaces: ["IF_FATT_OUT"]}` va alla fase 5; uno con `scope: {jobs: ["cron:run-export.sh"]}` resta alla fase 3.

---

## 8. Atterraggio

- **Branch brevi**: `ctx/a-<piano>-<n>` per la corsia A, `ctx/b-<piano>-<n>` per la B (esempi: `ctx/a-03-1`, `ctx/b-04b-2`).
- **Come si atterra**: rebase del branch breve su `feat/context-phase` aggiornato, suite completa verde dalla radice del plugin, fast-forward di `feat/context-phase` (`git merge --ff-only`), push. **Almeno due volte al giorno**, ciascuna corsia: due corsie che non atterrano divergono, e i `core:` (§6) si pagano il doppio.
- **Il primo commit di ogni piano è lo scheletro** generato da `scripts/new-asis-skill.py <fase>`, che scrive `skills/sdlc-asis-<fase>/SKILL.md`, `templates/asis/phases/<fase>.json` e `sdlc_asis/cli_<fase>.py`, con la suite verde. Vale per i **piani 03 e 04a-e**, che costruiscono una fase. I piani **05 e 06 non costruiscono una fase** (`sdlc-impact` e `sdlc-conductor` non stanno in `PHASE_ORDER`): scrivono a mano `cli_impact.py` e `cli_status.py` con lo stesso contratto `register()` / `RENDERERS` (§5). Il piano 07 non ha scheletro.
- **Replica su `claude-flow`**: la fa **solo la corsia A**, dopo ogni atterraggio, un commit gemello alla volta e nell'ordine di atterraggio, con `mirror_commit.sh` (`git rev-list --reverse <prima>..<dopo>`, dove `<prima>` è la punta di `feat/context-phase` prima dell'atterraggio e `<dopo>` quella di dopo). Il collega della corsia B non ha accesso a `claude-flow`. Conseguenza per entrambe le corsie: i commit devono potersi replicare tali e quali, quindi **nessun percorso assoluto** (i test calcolano i path dalla radice del plugin) e **nessun nome di cliente** nei file: `claude-flow` è pubblico.
- **Push**: il push di `feat/context-phase` sul marketplace è ciò che rende un atterraggio visibile all'altra corsia, e lo fa chi atterra. Il push di `claude-flow` lo fa solo la corsia A e solo su conferma di Davide (indice dei piani: «push solo su conferma»).

Esempio sul demo: il piano 04b (corsia B) lavora su `ctx/b-04b-1`; il suo primo commit scrive `skills/sdlc-asis-frontend/SKILL.md`, `templates/asis/phases/frontend.json` e `sdlc_asis/cli_frontend.py`, nessuno dei quali esiste oggi.

---

## 9. Demo e golden

- **`code/` e `specs/` del demo sono congelati**: nessun piano li modifica. Le skill vedono solo la copia che costruisce `build_demo.py`.
- **Ogni piano scrive solo**: la propria cartella `expected/golden/phase<n>/` (`phase2` per il db, `phase4` per il frontend, `phase5`, `phase6`, `phase7`; il nome segue la convenzione già in uso, `phase1`, `phase3`, `phase3-llm`), le **proprie righe** di `expected/golden/REVIEW.md` e la **propria riga** del README del demo (la tabella «Cartella | Contenuto»). I piani che non sono una fase (05, 06) scelgono un nome di cartella che non comincia per `phase` e lo scrivono nel proprio piano. **`expected/traps.yaml` si estende solo con un commit `core:`.**
- **Rigenerazione**: ogni piano aggiunge **il proprio script** `regen_golden_<nome>.py` accanto a `regen_golden.py`; lo script parte da `regen_golden.run_pipeline` o da `post_phase3.build` e scrive solo la cartella del piano. In alternativa, il piano estende `regen_golden.py` con un commit `core:`. Non si modifica `regen_golden.py` di passaggio: oggi genera solo `phase1/` e `phase3/` e mantiene le righe di `REVIEW.md` degli altri file. Sotto la cartella di un piano la struttura ricalca quella di `as-is/` (`phase3/be/jobs.json`, `phase3/graph/layers/backend.nodes.csv`).
- **`REVIEW.md`**: una riga per file golden, `| File | Status | Reviewer | Date | Notes |`. Un piano aggiunge le sue righe in fondo con `pending-human-review` e `Reviewer` e `Date` vuoti. **La revisione umana dei golden è di Davide**: solo lui le porta a `reviewed` (con nome e data ISO). Un piano non marca mai `reviewed` un file suo. Se due corsie aggiungono righe in coda e il rebase va in conflitto, **si tengono entrambe le righe**.
- **I golden deterministici** si confrontano byte per byte; quelli del modello (`phase3-llm/`) sono un insieme candidato, non si rigenerano e non si confrontano.
- **Il ledger «dopo la fase 3»** per i piani 04d, 04e e 05 si ottiene rigiocando il pilota (`expected/golden/phase3-llm/workflow-result.json`, le 100 regole) con `scripts/tests/context/post_phase3.py` `build(out_dir)` e il fixture di sessione `post_phase3_project` di `scripts/tests/context/conftest.py` (Task 7 del piano 02b). **I test che lo consumano stanno in `scripts/tests/context/`** (`test_ctx_*.py`): un fixture di `context/conftest.py` non è visibile dai test sotto `scripts/tests/sdlc_asis/`, e `post_phase3` non vi si può importare.

Esempio sul demo: la riga attesa per il primo file del piano 04a è `| phase2/db/schema.json | pending-human-review | | | ... |`, in coda a `expected/golden/REVIEW.md`; la riga `phase3/be/jobs.json`, già `reviewed | Davide Melis | 2026-12-22`, non si tocca.

---

## Riepilogo: dove la spec tace

Per chi vuole riverificare il documento contro la spec senza rileggerlo tutto.

| Punto | Che cosa la spec non dice | Dove |
|---|---|---|
| Grammatica di `COL:`, `SC:`, `M:@…`, `IF:`, `CAP-`, `RULE:` | i prefissi sono elencati (righe 229-233), la grammatica no (riga 242) | §1 |
| Omonimia di tabelle fra schemi | nessun trattamento | §1 |
| Etichette del landscape contro id dei nodi | nessun abbinamento | §1 |
| Verso degli archi | solo «orientato, tipizzato» (riga 240) | §2 |
| Chiave `EP:` oltre `EP:<METODO> <path>` | nessuna regola di normalizzazione | §2 |
| `confidence` ed `evidence` dell'appartenenza a una capability | arco non previsto | §2 |
| Archi verso `IF:` | nessuno | §2 |
| Foreign key come archi | dice solo che le FK inferite non diventano DDL (riga 293), non se sono archi | §2 |
| File di frontiera e conteggio degli archi | non esistono; la spec chiede solo che il radius troncato si segnali (§8, riga 568) | §4 |
| Nomi dei sottocomandi, `<fase>-prepare` / `<fase>-ingest` | nessun nome di sottocomando | §5 |
| Cartelle di lavoro `as-is/.work/<fase>/` | non previste | §5 |
| Ripartizione dei claim fra le fasi | la riga 189 non ripartisce: il §7 **restringe** | §7 |
| Corsie, atterraggio, golden, `REVIEW.md` | processo del team, fuori dalla spec | §6, §8, §9 |
