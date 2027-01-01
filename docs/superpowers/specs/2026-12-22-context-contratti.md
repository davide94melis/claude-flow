# Contratti fra le corsie dei piani 03-07

> Fase CONTEXT · piano 02b, Task 8 · 2026-12-22.
> Spec: `docs/superpowers/specs/2026-09-15-brownfield-asis-design.md` (Rev. 4.1). Confini dei piani: `docs/superpowers/plans/2026-12-19-context-00-indice.md`.

**Questo documento è vincolante** per i piani 03, 04a-e, 05, 06 e 07, in entrambe le corsie. Fissa solo ciò che passa da una corsia all'altra (id, archi, formati, nomi, proprietà dei file, consegna): tutto il resto lo decide ogni piano da solo. Non modifica la spec e non la contraddice; dove la restringe, lo dice.

## Come si legge

- **[spec]**: il valore lo dà la spec. La citazione ha la forma «spec §4.1, riga 242»: sezione e riga. **I numeri di riga sono quelli della spec al commit `ab609cb`**; se la spec cambia, fa fede la sezione e i numeri si rileggono.
- **[la spec tace, deciso qui]**: la spec non dice nulla su quel punto; la decisione è di questo documento e vincola come il resto.
- **Restringe**: il documento limita una regola della spec (succede una volta sola, al §7) e cita la riga.
- **Interpretazione**: il documento sceglie una lettura precisa di un passo ambiguo della spec (una volta sola, il test di completezza del §8, trattato nel §4) e lo dichiara.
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

Le fasi 0, 1 e 3 (`sdlc-asis-discovery`, `sdlc-asis-scan`, `sdlc-asis-backend`) sono già costruite (la 0 dal piano 03, la 1 e la 3 dal piano 02) e restano in corsia A. La corsia A è di Davide; la B è del collega.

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

**Nuovi** [la spec tace, deciso qui]. La spec elenca i prefissi `COL:` `SC:` `IF:` `RULE:` e l'id `CAP-L<n>-NN` (§4.1, righe 229-233), ma dà la grammatica solo dei sei sopra (§4.1, riga 242). Le grammatiche dei nuovi sono queste:

| Id | `kind` | Lo crea | Grammatica | Esempio sul demo |
|---|---|---|---|---|
| `COL:` | `column` | 04a, strato `db` | `COL:<TABELLA>.<COLONNA>`; `<TABELLA>` e `<COLONNA>` normalizzate come `TBL:` (senza prefisso di schema, maiuscolo) | `COL:CLIENTI.PARTITA_IVA` (`db/ddl/01_tabelle.sql`, riga 30) |
| `SC:` | `screen` | 04b, strato `frontend` | pagina: `SC:@<repo>/<path>`; route di una SPA: `SC:<repo>:<route>` | pagina: `SC:@of-legacy/fe/webapp/ordini.jsp`. Route di SPA: nessun esempio sul demo (il FE è JSP e JS) |
| `M:@` | `method` | 04b, strato `frontend` | funzione client: `M:@<repo>/<path>#<funzione>/<arità>` | `M:@of-legacy/fe/webapp/js/ordine.js#partitaIvaOk/1` (`ordine.js`, riga 24) |
| `IF:` | `interface` | 04c, strato `integrations` | `IF:<id>`, con `<id>` l'id dell'interfaccia in `landscape.yaml`; se manca, lo slug `<tipo>-<controparte>-<nome>` | `IF:IF_FATT_OUT` (`landscape.yaml`, riga 26). Slug: nessun esempio sul demo |
| `CAP-` | `capability` | 04d, strato `capabilities` | `CAP-L<n>-NN`: `<n>` è il livello (1-3), `NN` un progressivo di almeno due cifre | nessun esempio sul demo (il golden non ha capability) |
| `RULE:` | `rule` | 04d, strato `capabilities` | `RULE:<claim_id>`, con l'id `AS-<AREA>-NNN` del claim come in `claims.jsonl`, senza revisione | `RULE:AS-ORDINI-003` (la regola sulla partita IVA). Oggi il claim è solo in `expected/golden/phase3-llm/rules.candidate.jsonl`; entra in un ledger solo nel rigioco post-fase-3 (`post_phase3.build`, Task 7 del piano 02b). Il nodo `RULE:` non esiste ancora: lo creerà 04d |

Precisazioni, tutte [la spec tace, deciso qui]:

- **`M:@...` estende** la grammatica `M:<fqn>#<nome>/<arità>` della spec. Si distingue dalla forma Java per la `@` dopo `M:` (un fqn non comincia mai con `@`). Il codice che spezza un id di metodo deve gestire entrambe.
- **`CAP-L<n>-NN` è prefissa solo di nome**: è l'unico id senza `<PREFISSO>:`, di proposito, come la spec lo scrive (§4.1, riga 230). Chi spezza un id su `:` deve trattarlo a parte.
- **`RULE:` lo crea solo il piano 04d**, nello strato `capabilities`. Prima di quel piano nessuno scrive nodi `rule`; nessun altro piano li crea. Gli archi che li toccano stanno anch'essi nello strato `capabilities` (§2, §3).
- **`SC:` e `F:` sono nodi diversi**: la pagina `ordini.jsp` è `F:@of-legacy/fe/webapp/ordini.jsp` per la fase 1 e `SC:@of-legacy/fe/webapp/ordini.jsp` per la fase 4.
- **Ogni nodo che ha un file sorgente lo dichiara.** Uno strato che scrive un nodo con un file sorgente riempie `repo` e `path` (e `line` quando la conosce), anche se l'id non è `F:`: vale per `SC:`, `M:@…`, `COL:`, per il `TBL:` che lo strato `db` completa (il file DDL che lo dichiara) e per `JOB:` (il crontab). `impact` porta un file cambiato ai nodi per `(repo, path)` e non solo per l'id `F:`: senza questa giunzione un range di commit, che è un input di `sdlc-impact` (spec §4.4, riga 444), non raggiungerebbe schermate né tabelle. Esempio sul demo: `M:@of-legacy/fe/webapp/js/ordine.js#partitaIvaOk/1` porta `repo` `of-legacy`, `path` `fe/webapp/js/ordine.js`, `line` 24, e una modifica a `ordine.js` lo raggiunge per quella coppia. Il golden ha già la forma: `JOB:cron:run-export.sh,job,run-export.sh,of-legacy,batch/crontab,9,`.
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
| `CALLS` | `M:`, `T:` o `F:` (uno script) → `M:` | backend, db (routine PL/SQL) | 1.0 · 0.9 · 0.6 · 0.5 · 0.2 |
| `CALLS` | `JOB:` → `M:` (il comando del crontab nomina direttamente una classe con `main`, senza script) | backend | 0.9 |
| `CALLS` | `M:` → `T:` (caricamento riflessivo di un tipo senza costruttore senza argomenti: ripiego sul nodo del tipo) | backend | 0.5 |
| `READS` / `WRITES` | `M:` → `TBL:`; `T:` → `TBL:` (SQL negli inizializzatori di campo e nei blocchi di inizializzazione del tipo) | backend, db (routine PL/SQL) | 0.9 |
| `READS` | `TBL:` (vista) → `TBL:` (tabella base) | db | 0.9 |
| `EXPOSES` | `M:` → `EP:` | backend | 1.0 |
| `EXPOSES` | `M:` o `F:` che offre l'interfaccia → `IF:` (direzione `inbound`) | integrations | a scelta di 04c |
| `CONSUMES` | `SC:` o `M:@…` (client) → `EP:` | frontend | a scelta di 04b |
| `CONSUMES` | `M:`, `F:` o `JOB:` che usa l'interfaccia in uscita → `IF:` (direzione `outbound`) | integrations | a scelta di 04c |
| `NAVIGATES` | `SC:` → `SC:` | frontend | a scelta di 04b |
| `IMPLEMENTS` | `T:` che implementa → `T:` interfaccia o tipo implementato | backend | 1.0 |
| `SCHEDULES` | `JOB:` → `F:` (il file che il job lancia; manca se il comando nomina direttamente una classe) | backend | 1.0 |
| `IMPORTS` | `F:` che importa → `F:` importato | scan | 1.0 · 0.9 · 0.6 · 0.5 |

Sono tutte le dieci `rel` di `graph.EDGE_RELS`.

- **La tabella deve descrivere ogni arco che il codice scrive e ogni riga dei golden**: è verificata su `backend*.py` e su `phase1/` e `phase3/` al commit `ab609cb`. I golden non contengono archi `JOB:` → `M:`, `M:` → `T:` e `T:` → `TBL:`, ma il codice li scrive. Un piano che introduce una coppia nuova aggiorna questa tabella nello stesso commit.
- Il verso fissato qui è quello **di scrittura**: l'attraversamento per `rel` lo decide il piano 05.
- La spec non dice nulla delle righe nuove, e le decide questo documento: `TBL:` → `COL:` a `1.0`, `CAP-…` → membro a `0.6` e gli archi verso `IF:` (sotto). Le confidence «a scelta» le decide il piano che scrive lo strato, dentro l'insieme chiuso.

**Archi verso `IF:`** [la spec tace, deciso qui]. La `rel` è quella della risorsa: chi offre l'interfaccia la `EXPOSES`, chi la usa la `CONSUMES`, e l'`IF:` è sempre la destinazione.

- La `rel` si deduce da evidenza **deterministica**: la `direction` dichiarata in `landscape.yaml`, oppure il ruolo del codice che tocca l'interfaccia. **Mai dalla classificazione LLM** della fase 5 (spec §4.2, riga 287): gli archi coprono l'intero perimetro (invariante 7), l'LLM solo le slice comprate.
- `bidirectional` scrive entrambi gli archi.
- Lettura di `CONSUMES` per un'uscita: `IF_FATT_OUT` è un feed in uscita, e il codice che emette il tracciato la **usa**, quindi la `CONSUMES` dal lato di chi produce. Non vuol dire «legge il file».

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

### Una foreign key non è un arco

Una foreign key inferita e accettata da un umano **non è un arco del grafo**: vive in `as-is/db/relations.accepted.yaml` [spec §4.2, righe 284 e 293: frammento di config in formato tbls + attributes SchemaCrawler, mai DDL reale].

- **Il motivo**: l'insieme delle `rel` è chiuso e nessuna delle dieci è una FK (spec §4.1, righe 238-239).
- La fase 6 (04d) può leggere il file come segnale. La spec non ne fissa i campi: li fissa DP04a-9 del piano 04a, con le quattordici chiavi di ogni voce (`id`, `table`, `columns`, `parentTable`, `parentColumns`, `def`, `schema`, `parentSchema`, `database`, `claim`, `status`, `confidence`, `signals`, `evidence`), e 04d li legge da lì. Il file è il render del ledger e non si scrive a mano: le fixture si ottengono da `render_relations` sui claim, e si legge con `yaml.safe_load`, non con `_LandscapeLoader` (che lascia `0.9` una stringa).
- Le FK dichiarate nel DDL non sono archi neppure loro [la spec tace, deciso qui]: restano un attributo di `db/schema.json`.
- **Limite dichiarato**: `impact` non attraversa le dipendenze fra tabelle per FK, e **lo scrive nel proprio output**, invece di tacere.
- Nessun arco `READS` o `WRITES` punta a un `COL:` nella finestra dei piani 03-07: la colonna si raggiunge solo con il `CONTAINS` della sua tabella.

### Nessun arco pendente

Un arco con un estremo senza nodo è un arco pendente. **La completezza si verifica sull'unione degli strati**, non per strato (`graph.dangling_targets` sulle righe di tutti gli strati; il golden test «grafo senza archi pendenti» fa così).

- Uno strato scrive i nodi di cui è proprietario e **non riscrive un estremo che appartiene a un altro strato**, salvo le eccezioni qui sotto: il frontend non scrive `EP:`, la capability non riscrive i nodi dei suoi membri.
- **Eccezioni, già nei golden `phase3/`** (il retrofit del piano 05 non le toglie: un piano che le togliesse cambierebbe il golden per niente). Lo strato `backend` scrive:
  - un nodo `F:` per ogni file che legge, con `repo` e `path` e senza `loc` (34 sul demo, tutti già nello strato `scan`: `merge_layers` li fonde): è la sorgente dei `CONTAINS` e lo script dei `SCHEDULES`;
  - uno stub `TBL:` (`id`, `kind`, `name`) per ogni tabella che legge (6 sul demo), perché la fase 2 può non aver girato; lo strato `db` completa la riga (`merge_layers`);
  - uno stub `M:<PACKAGE>.<ROUTINE>` (`id`, `kind`, `name`, senza `path`) per ogni routine di DB che chiama (1 sul demo: `M:PKG_FATTURAZIONE.CALCOLA_SCONTO`); lo strato `db` completa la riga (`merge_layers`).

---

## 3. Che cosa attraversa l'impact

**`sdlc-impact` (piano 05) attraversa tutti gli strati tranne `capabilities`**, **compresi gli archi a `0.2`**.

- **Gli archi a `0.2`** (da due a cinque candidati di una chiamata ambigua, `backend_calls.py`) restano dentro. Sullo scheletro del grafo si ottimizza la recall, non la precision: un falso negativo è una regressione non testata [spec §4.1, invariante 7 e suo corollario, righe 256-262; rischio in §11, riga 615]. Esempio sul demo: `M:it.demo.of.fatturazione.InvoiceService#emettiFattura/3` → `M:it.demo.of.common.BusinessException#getCodice/0`, `CALLS` a `0.2`: se un cambio a `getCodice/0` ha effetto su `emettiFattura/3`, lo dice solo quell'arco, e `impact` lo segue.
- **`capabilities` resta fuori** [la spec tace, deciso qui: la spec (§4.4, riga 444) elenca l'output di `impact` e non dice nulla degli strati che attraversa] perché un nodo `CAP-…` contiene tutti i suoi membri: attraversarlo li collegherebbe tutti fra loro, e ogni raggio esploderebbe fino a coprire tutta la capability. L'appartenenza non è una dipendenza.
- **Conseguenza pratica**: il render `graph/edges.csv` è l'unione di tutti gli strati e non dice da quale strato viene un arco. `impact` legge quindi i cinque strati `scan`, `db`, `backend`, `frontend`, `integrations` uno per uno (`graph.read_layer`), non il render.

Il documento non decide il resto di `impact`: verso di attraversamento per `rel`, profondità, forma dell'output sono del piano 05. Esempio sul demo: nessun esempio di strato `capabilities` (lo scrive 04d).

---

## 4. Frontiera

**Nuovo, la spec tace.** La spec non definisce nessun file di frontiera. Serve perché `sdlc-impact` possa dire «qui il grafo non arriva», invece di tacere (spec §4.1, invariante 7, riga 258; §4.5, riga 477: `baseline:truncated-radius` scatta quando il raggio tocca il confine della regione non analizzata).

**Il file.**

- Ogni fase che ha uno strato scrive `as-is/graph/layers/<strato>.frontier.csv`, accanto ai file dello strato, con colonne `node, reason, evidence`. La regola è uniforme: la scrive anche chi non ha nulla di irrisolto, come `capabilities`, e in quel caso il file ha la sola intestazione. Le fasi senza strato (0 e 7) non lo scrivono.
- Forma come per gli strati del grafo: riga di intestazione, UTF-8 senza BOM, fine riga LF, righe ordinate per `(node, reason, evidence)`, una riga data due volte si scrive una volta. `read_layer` e `merge_layers` non toccano questi file.
- L'assenza del file significa «fase non girata, oppure precedente a questo contratto»: `impact` la tratta come `layer-missing:<strato>`.
- **`node`**: l'id di un nodo; se il nodo non esiste, l'id dell'asset di `landscape.yaml` oppure `@<repo>`.
- **`evidence`**: lo stesso puntatore degli archi (`<source_file>#L<n>`).

**`reason`, e chi la scrive.** Otto motivi li scrive uno strato; due li calcola `impact` e **nessuno strato li scrive**.

| `reason` | Significato | `node` | Chi la scrive | Esempio sul demo |
|---|---|---|---|---|
| `unresolved-call` | punto di chiamata senza destinatario risolvibile; per il frontend anche la chiamata del client senza `EP:` corrispondente | `M:` o `F:` chiamante | lo strato che ha estratto la chiamata (`backend`, `frontend`) | nessun esempio sul demo |
| `reflection-unresolved` | caricamento riflessivo il cui bersaglio non è un letterale né una property | `M:` che contiene la chiamata | `backend` | `M:it.demo.of.common.DbConnectionFactory#open/0`, `Class.forName(DRIVER)` alla riga 23: è l'unico `calls.unresolved` del report della fase 3 (README del demo) |
| `dynamic-sql` | SQL composto a runtime: le tabelle toccate non sono determinabili | `M:` | lo strato che ha letto lo SQL (`backend`, `db`) | nessun esempio sul demo |
| `partial-parse` | file o corpo letto solo in parte (errore di parsing, costrutto non supportato) | `F:` | lo strato che ha letto il file | nessun esempio sul demo |
| `language-inventory-only:<lingua>` | linguaggio di cui il motore fa solo l'inventario (nessun simbolo, nessun arco) | `F:` di ogni file in quella lingua | lo strato che legge il file senza saper leggere la lingua | nessun esempio sul demo |
| `asset-not-granted` | asset del landscape con `access` diverso da `granted`: la fase non ha potuto leggerlo | id dell'asset | lo strato del tipo di asset: `db` per i database, `integrations` per le interfacce, `backend` per i batch | `OF_ORA` (database, strato `db`), `as-is/discovery/landscape.yaml#L18` |
| `out-of-scope` | asset che il landscape dichiara fuori perimetro | id dell'asset | `scan` | `MAGAZZINO_AS400`, `as-is/discovery/landscape.yaml#L45` |
| `unscanned-repo` | repo del landscape non analizzato (non clonato o senza pin) | `@<repo>` | `scan` | nessun esempio sul demo |
| `layer-missing:<strato>` | il nodo rimanda a uno strato che nessuna fase ha scritto | il nodo che rimanda | **`impact`**, all'uso | nessun esempio sul demo |
| `dangling-target` | un arco punta a un id che nessuno strato scrive | l'id mancante | **`impact`**, sull'unione degli strati | nessun esempio sul demo |

`layer-missing` e `dangling-target` si vedono solo sull'unione degli strati, quindi nessuno strato può scriverle. Non contraddicono il §2 («nessun arco pendente»): lì un arco pendente è un difetto che il golden test fa fallire; qui è ciò che `impact` fa se ne trova uno comunque, invece di fidarsi del grafo.

**Chi legge.** Il piano 05. Un raggio che raggiunge un nodo di frontiera non è pulito; come lo riporta (token, dettaglio per `reason`) lo decide 05, con il vincolo della spec: il token è `baseline:truncated-radius` (§4.5, riga 477).

**Secondo contratto: il conteggio degli archi.** La frontiera elenca ciò che l'estrattore *sapeva* irrisolto; un arco tolto a mano non è tra quei nodi. Il test di completezza della spec (§8, riga 568) chiede che, con un arco noto rimosso, `impact` segnali il radius come troncato. Quindi:

- il report di estrazione di ogni strato porta il numero di archi scritti, in un campo intero `edges` (le righe di dati di `graph/layers/<strato>.edges.csv`);
- se `impact` legge nello strato meno righe di `edges`, oppure lo strato ha il file degli archi ma il report manca o non ha `edges`, non restituisce un raggio pulito: lo riporta troncato;
- i report sono: `as-is/scan/extraction-report.json` (fase 1, nuovo), `as-is/db/extraction-report.json` (fase 2, nuovo), `as-is/be/extraction-report.json` (fase 3, esiste), `as-is/fe/extraction-report.json` (fase 4, nuovo), `as-is/int/extraction-report.json` (fase 5, nuovo);
- lo strato `capabilities` non ne ha bisogno: `impact` non lo attraversa (§3).

**Come si legge il §8 della spec** [interpretazione]. La spec parla di un arco tolto a mano «da `edges.csv`» senza dire quale file. Qui è il **file dello strato** (`graph/layers/<strato>.edges.csv`), perché `impact` legge gli strati (§3) e il render `graph/edges.csv` si rigenera dall'unione e non si modifica a mano (spec §4.1, riga 246). Il test del piano 07 toglie la riga dal file dello strato.

- Una modifica a mano del render `graph/edges.csv` **non è rilevata, per costruzione**.
- Un indice DuckDB (D6, spec §3; `index.duckdb` è derivato), se costruito, è per strato o ha una colonna `layer`: costruito sul render, riporterebbe le capability nel raggio.

**Chi scrive frontiera ed `edges`.**

- Le fasi nuove (2, 4, 5) li scrivono **dal primo commit che scrive lo strato** (04a, 04b, 04c): lo scheletro del primo commit (§8) non scrive nessuno strato. `capabilities` (04d) scrive il file di frontiera con la sola intestazione.
- Il **retrofit delle fasi 1 e 3** (frontiera, `edges`, e i file nuovi qui sopra) è del **piano 05**, corsia A: cambia i golden byte per byte `phase1/` e `phase3/`, quindi segue la regola del §9 (rigenerare con `regen_golden.py`, rileggere a mano i file cambiati).

**Perimetro intero.** L'invariante 7 vale anche qui. Estrazione, strati e frontiere coprono l'**intero perimetro** dichiarato in `landscape.yaml`; le slice limitano solo le metà LLM [spec §4.1, riga 256; le due eccezioni, fase 2 e fase 4, sono alle righe 284 e 286 di §4.2].

---

## 5. Sottocomandi e cartelle

**Registro.** Un sottocomando si aggiunge con **un file**, `sdlc_asis/cli_<nome>.py`, scoperto da solo; nessuna riga di `__main__.py` cambia. Il modulo espone `register(commands) -> dict[str, Handler]` e, se la sua fase scrive file dopo `apply`, `RENDERERS: dict[fase, Callable[[Path], list[str]]]` (un render rifiuta alzando `ScanRefused` e restituisce i path relativi scritti). Gli helper comuni stanno in `sdlc_asis/cliutil.py`. `validate` e `apply` restano in `__main__.py` e nessun modulo può registrarli. Ogni fase dichiara il proprio contratto in `templates/asis/phases/<fase>.json` (validato da `phase.schema.json`, caricato da `sdlc_asis/phases.py`).

**Nomi** [la spec tace: non dà nessun nome di sottocomando; si segue il precedente `backend-extract` / `backend-prepare` / `backend-ingest`, deciso qui]:

| Piano | Modulo | Sottocomandi | Cartella di lavoro |
|---|---|---|---|
| (02) fase 1 | `cli_scan.py` | `repos`, `scan`, `select` | `as-is/.work/scan/` |
| (02) fase 3 | `cli_backend.py` | `backend-extract`, `backend-prepare`, `backend-ingest` | `as-is/.work/backend/` |
| 03 | `cli_discovery.py` | `discovery-questionnaire`, `discovery-session-open`, `discovery-session-append`, `discovery-session-close`, `discovery-outcomes`, `discovery-answers`, `discovery-source`, `discovery-census`, `discovery-conflicts`, `discovery-propose`, `discovery-render`, `discovery-gate` | `as-is/.work/discovery/` |
| 04a | `cli_db.py` | `db-extract` (+ `db-prepare`, `db-ingest`) | `as-is/.work/db/` |
| 04b | `cli_frontend.py` | `frontend-extract` (+ `frontend-prepare`, `frontend-ingest`) | `as-is/.work/frontend/` |
| 04c | `cli_integrations.py` | `integrations-extract` (+ `integrations-prepare`, `integrations-ingest`) | `as-is/.work/integrations/` |
| 04d | `cli_capabilities.py` | `capabilities-build` (+ `capabilities-prepare`, `capabilities-ingest`) | `as-is/.work/capabilities/` |
| 04e | `cli_spec.py` | `spec-questions`, `spec-render`, `spec-import` (+ `spec-prepare`, `spec-ingest` se la fase ha una metà LLM) | `as-is/.work/spec/` |
| 05 | `cli_impact.py` | `impact` | nessuna |
| 06 | `cli_status.py` | `status` | nessuna |

- **La fase 0 è costruita** (piano 03). I dodici `discovery-*` sono quelli della tabella, e `RENDERERS["discovery"]` rende `landscape.yaml`, `assessment.md`, `assessment.en.md` e `risks.md` dopo ogni `apply` della fase. Non ha una metà LLM: l'intervista la conduce la skill, e il codice scrive solo ciò che si rigioca. Che cosa trovano nel ledger e nei file le altre fasi:
  - **Il claim di perimetro** [la spec tace, deciso qui; DP03-1]. La spec vuole `landscape.yaml` come proiezione dei claim (§4.2b), con access, blocker e owner presi dal claim, ma il claim è chiuso e non ha dove portarli. Un claim con `topic: perimeter` porta quindi la proprietà `asset` (`section` fra `repos, databases, interfaces, batch, out_of_scope`, `id`, e i campi del landscape), ammessa e obbligatoria solo con quel topic; `asset.id` è l'etichetta del landscape (§1), e `access_evidence` ed `evidence` di un `out_of_scope` si ricavano dai fatti del claim. Ha sempre `scope: {}`, che `discovery-propose` garantisce (lo schema del claim no). **Per chi legge il ledger (04d, 04e)**: un claim di perimetro non interseca nessuna slice né nessun artefatto, nessuna fase lo giudica e resta `declared`; per sapere che cosa è nel perimetro si legge `asset` (o `landscape.yaml`), non lo `scope`. Gli altri claim `declared` della fase 0 (`architecture`, `criticality`, `risk`, `history`) portano lo `scope` che l'item dichiara, e lo `scope` di un item è facoltativo: anche un claim `declared` che non è di perimetro può avere `scope: {}` (un gap può non avere un artefatto a cui puntare, R12). Un claim di perimetro quindi si riconosce da `topic`, non da uno `scope` vuoto.
  - **L'intestazione di `landscape.yaml`** [la spec tace, deciso qui; DP03-3]. Con almeno un claim di perimetro il file lo rende il codice dai claim: `discovery_mode` è `interview` se un fatto di un claim di perimetro ha estrattore `interview`, altrimenti `legacy-doc`, altrimenti `degraded-3` (i fatti di un'autorizzazione sotto `as-is/discovery/authorizations/` non contano); `declared_by` è la proiezione del claim `person` più vecchio, o del `document` più vecchio, o `{kind: none, reason: no-interlocutor}` in `degraded-3`; `revalidated_at` è la data più recente fra quelle dei claim di perimetro. Una modifica a mano è la violazione `LANDSCAPE_STALE`, che `validate` e `scan` riportano; `apply` la esclude dal confronto prima/dopo (`writer.RENDERED_AFTER_APPLY`), perché il renderer la rigenera subito dopo. Senza claim di perimetro il file non si tocca: il landscape scritto a mano del demo resta com'è.
  - **Un gap mai posto** [la spec tace, deciso qui; DP03-5]. La spec dà la frase e l'ancora (la riga della domanda in `questionnaire-<batch>.md`), non quale fatto regge una domanda che nessuno ha fatto. Un gap `not-asked-no-interlocutor` ha `declared_by: {kind: none, reason: no-interlocutor}` e un fatto `census`/`static-read`/`1.0`; un `asked-no-answer` ha la persona della sessione e un fatto `interview`/`stakeholder-declared`/`0.3`. Il `topic` del gap è quello della domanda e mai `criticality`, che farebbe risultare «calcolabile» il ranking B. Sono le domande che la fase 7 porta all'esperto.
  - **Le chiavi del censimento** [la spec tace, deciso qui; DP03-11]. Il gradino ③ ha bisogno dell'organizzazione e di un token: stanno in `.sdlc-local.json` come `asis_census_org_url` e `asis_census_token_env` (il **nome** della variabile d'ambiente, mai il token), e **le legge solo la skill** (`grep -oP`), mai un modulo del pacchetto.
  - **Testo libero nel ledger** [la spec tace, deciso nella revisione finale del piano 03; DP03-4, DP03-9, DP03-11]. Il cliente e il modello scrivono testo che arriva nei file committati. Una cella libera del modulo di perimetro (`url`, `owner`, `blocker`, `reason`, `risposta`…) **non è redatta**: `discovery-answers` la rifiuta se contiene `SECRET`, `EMAIL`, `IBAN`, `CF` o `CARD` (non `PHONE`), e `discovery-propose` rifiuta con gli stessi rilevatori `statement`, `quote` e i campi liberi dell'asset di un item; il rifiuto nomina il posto e il rilevatore e mai il testo. Ciò che passa arriva così com'è in `answers-<batch>.md`, nel ledger e in `landscape.yaml`: **un prompt che includa campi del landscape o testo del ledger passa comunque da `egress`**. Un item del censimento per un asset che il ledger ha già è saltato da `discovery-propose` e non lo rivede (il censimento è la fonte più debole), e `refresh_manifest(drop_repos=…)` toglie dal manifest il pin di un repo che il landscape non pina più.
  - **`docx_text.py`** [R03-87]. `sdlc_asis/docx_text.py` legge un `.docx` con la sola libreria standard (`docx_blocks`: titoli, paragrafi e tabelle in ordine di lettura) e solleva `DocxError` nominando il file se l'archivio è guasto o fuori dai limiti. Limite noto: legge solo i `w:t` dei run diretti di un paragrafo, quindi non vede, e non lo segnala, il testo di caselle di testo, `mc:AlternateContent` e ruby; le cancellazioni tracciate le scarta di proposito. **È disponibile** alla fase 7 (04e), per rileggere un DOCX compilato da un esperto sul canale CLARIFY; **non è richiesto** da nessun contratto. Se un piano lo rende un requisito di 04e, è un punto di questo documento da cambiare, con il consenso della corsia B e la riga `Consenso: <chi>, <data>` (§6).
- **Le metà LLM** delle fasi 2-7 aggiungono `<fase>-prepare` e `<fase>-ingest` sopra `sdlc_asis/bridge_common.py`:
  - il modulo espone `PhaseBridge` (la configurazione immutabile della fase), `read_args`, `check_citation`, `CitedSources`, `ingest_document` e `log_cost` (nomi fissati dal Task 6 del piano 02b); `bridge.py`, la fase 3, è il consumatore di riferimento;
  - **che cosa è comune e che cosa no** [ruling R91 del piano 02b]. Le primitive (`PhaseBridge`, `read_args`, `check_citation`, `CitedSources`, `log_cost`) servono a ogni metà LLM. `ingest_document` no: è il percorso **a forma di regola**. Del risultato legge solo `rules` (given/when/then) e `verdicts`, e crea sempre claim `kind: design-recovery`, `status: inferred`, con `scope {repos, modules}` e un blocco `behavior`; `PhaseBridge` non ha un campo per cambiare nulla di questo (`area_of` dà solo l'area dell'id del claim). Una metà LLM che nomina stati o capability, classifica interfacce o scrive frasi EARS non produce regole citate dal codice: scrive il proprio `<fase>-ingest` sopra le primitive, con un proprio costruttore di claim (e le proprie chiavi di `scope`: `screens`, `interfaces`, `capabilities`);
  - **`render_rules` filtra per fase** [piano 04b, DP04b-11]. `bridge.render_rules` scrive in `as-is/be/rules.jsonl` i claim `design-recovery` con `behavior.given` dell'intero ledger, ma **salta** quelli il cui `behavior.phase` è una stringa diversa da `"backend"`; un claim senza `phase`, o con una `phase` che non è una stringa, resta della fase 3. Una fase che scrive regole con `behavior.given` porta `behavior.phase` con il proprio nome (la fase `frontend`: `"frontend"`), altrimenti la sua regola finirebbe in `be/rules.jsonl` al `backend-*` successivo. La fase 6 (`capabilities.rule_claims`) non filtra e continua a prendere ogni regola. Il test è `test_render_rules_skips_rules_of_another_phase`;
  - **le chiavi di `args.json`** che `ingest_document` legge (le scrive il `<fase>-prepare` in `<work_dir>/args.json`; si leggono con `read_args`): `slices[]`, ciascuna con `slice` (`<repo>:<modulo>`) e `sources` (le sorgenti mandate al modello, `@<repo>/<percorso>`: una citazione vale solo se la sua sorgente è lì); `declared[]`, ciascuno con `id` (il claim dichiarato) e `slices` (le slice a cui è stato mandato); `estimates[<slice>]` con `tokens_in` e `tokens_out`, che serve solo a `log_cost`. Del risultato del workflow: `rules[]` (`slice`, `statement`, `given`, `when`, `then`, `confidence`, `citations[]`), `verdicts[]` (`claim_id`, `verdict`, `slice`, `citations[]`, `rationale`) e `meta_run.output_tokens`; ogni citazione ha `source_file`, `locator` e `quote`;
  - `prepare` costruisce il payload **solo** attraverso il builder di `egress.py` (il filtro `egress_guard`, invariante 3: mai righe di dati, mai un prompt composto a mano; spec §4.1, riga 252); `ingest` è l'unico comando che legge il risultato del modello;
  - come nella fase 3 (DP19 del piano 02), nessuna metà LLM scrive nel ledger: produce `as-is/.work/<fase>/proposals.json`, e solo `apply` lo applica (spec §4.3, riga 414). La transizione di un claim che la spec attribuisce alla fase (spec §4.1, riga 189) entra quindi nel ledger con l'`apply` di quella fase;
  - la fase 0 sceglie da sé i suoi `discovery-*`.
- **L'estrazione deterministica** (`<fase>-extract`, `capabilities-build`) non chiama mai un modello e lavora sull'intero perimetro (§4, «Perimetro intero»).
- **Tre nomi per fase, da non confondere**: il nome della fase (`discovery, scan, db, backend, frontend, integrations, capabilities, spec`) dà la cartella di lavoro e il nome del contratto; il nome dello **strato** del grafo (`graph.LAYER_ORDER`: `scan, db, backend, frontend, integrations, capabilities`; `null` per fase 0 e 7) dà i file di `graph/layers/`; la **cartella dei deliverable** è breve (`db/`, `be/`, `fe/`, `int/`). Esempio sul demo: la fase `backend` lavora in `as-is/.work/backend/`, scrive lo strato `backend` e deposita in `as-is/be/`.

**Uscite di ciascuna fase.** I file sono quelli della tabella delle fasi (spec §4.2, righe 282-289) e dell'albero di §4.1: non si ricopiano qui. Si fissano le cartelle e le aggiunte.

| Fase | Cartella sotto `as-is/` | Aggiunte a ciò che dice la spec |
|---|---|---|
| 0 | `discovery/` | i `.docx` del questionario e dell'assessment (`pandoc`, solo nella skill) stanno sotto `as-is/.work/discovery/` e non si committano: derivano dai `.md` |
| 1 | radice (`inventory.jsonl`, `slice-plan.md`) e `scan/<repo_id>/` | `scan/extraction-report.json` e `graph/layers/scan.frontier.csv` (§4) |
| 2 | `db/` | `db/extraction-report.json` (§1, §4) e `graph/layers/db.frontier.csv` (§4) |
| 3 | `be/`, e `graph/` per i CSV del grafo | `edges` nel report di estrazione (che esiste già) e `graph/layers/backend.frontier.csv` (§4) |
| 4 | `fe/` | `fe/extraction-report.json` e `graph/layers/frontend.frontier.csv` (§4) |
| 5 | `int/` | `int/extraction-report.json` e `graph/layers/integrations.frontier.csv` (§4) |
| 6 | radice | `graph/layers/capabilities.frontier.csv`, con la sola intestazione (§4) |
| 7 | radice, e `parity/` | nessuna (la fase 7 non ha strato: niente file di frontiera) |

Ogni fase che ha uno strato (1-6) scrive il proprio `graph/layers/<strato>.frontier.csv`; la 6 lo scrive con la sola intestazione, perché non ha nulla di irrisolto da dire.

[la spec tace, deciso qui] Dove la riga della spec scrive il prefisso di cartella solo su alcuni file (fasi 2, 4 e 5), i file senza prefisso stanno nella stessa cartella. In particolare `file-interfaces.csv` sta sotto `int/` (lo scrive 04c, lo leggono 04d e 04e). Per la fase 6 la spec non dà nessuna cartella: i quattro file, `service-map.mmd` compreso, stanno nella radice di `as-is/`, dove §4.1 mette già gli altri tre.

Il ledger (`claims.jsonl`, `evidence.ndjson`), `manifest.json`, `decisions.md` e i render del grafo non li scrive nessun piano a mano: li scrive il codice comune (`apply`, `writer.py`, `graph.merge_layers`), che è della corsia A (§6).

---

## 6. Proprietà dei file

**Regola di default**: un file appartiene alla corsia del piano che lo **crea**; **ogni file non elencato qui sotto e non creato da un piano appartiene alla corsia A**. Una modifica a un file dell'altra corsia è un **commit a sé**, con soggetto che comincia per `core:` (ad esempio `core: fix(sdlc-asis): ...`), con il **consenso dell'altra corsia** prima di atterrare e una riga `Consenso: <chi>, <data>` nel corpo. Non si mescola mai con altro lavoro.

| Corsia | File |
|---|---|
| **A** | gli schemi `templates/asis/{claim,evidence,landscape,manifest}.schema.json` e `sdlc_asis/schemas.py` (che li elenca) |
| **A** | `graph.py`, `rules.py`, `writer.py`, `ledger.py`, `backend.py` e gli altri `backend_*.py`, `egress.py`, `inventory.py`, `importgraph.py`, `bridge.py`, `bridge_common.py`, `scan.py`, `slices.py`, `spans.py`, `repos.py`, `config.py`, `lexing.py`, `java.py`, `render_slices.py`, `golden.py` |
| **A** | l'infrastruttura comune: `__main__.py`, `cli_registry.py`, `cliutil.py`, `phases.py`, `cli_scan.py`, `cli_backend.py`, `scripts/new-asis-skill.py`, `scripts/inject-asis-common.py` |
| **A** | il demo e i test comuni: `regen_golden.py`, `expected/traps.yaml`, i golden `phase1/`, `phase3/` e `phase3-llm/`, `scripts/tests/context/conftest.py`, `ctx_helpers.py`, `post_phase3.py` e i test che esistono oggi |
| **A** | i file nuovi dei piani 03, 04a, 04c, 05, 07 |
| **B** | i file nuovi dei piani 04b, 04d, 04e, 06: moduli `cli_<fase>.py` e i motori delle fasi 4, 6 e 7, `cli_status.py`, le cartelle `skills/sdlc-asis-{frontend,capabilities,spec}/` e `skills/sdlc-conductor/`, i contratti `templates/asis/phases/{frontend,capabilities,spec}.json`, i test e i golden nuovi (`phase4/`, `phase6/`, `phase7/`) |
| **B** | `templates/asis/phase.schema.json`, dal piano 06 (che è l'unico a estenderlo): ma lo **consumano** file della corsia A (`phases.py` con `validate_contract`, `scripts/new-asis-skill.py`, i contratti `scan.json`, `backend.json` e quelli di 03, 04a e 04c). Ogni modifica allo schema (è chiuso, `additionalProperties: false`, e ogni campo è obbligatorio: un campo nuovo obbligatorio invalida ogni contratto esistente e lo scheletro che il generatore scrive) è un commit `core:` **coordinato con la corsia A**, che tiene verdi insieme il generatore e `validate_contract`; la via più semplice è aggiungere solo proprietà opzionali |
| entrambe | `docs/superpowers/plans/2026-12-19-context-00-indice.md`, `expected/golden/REVIEW.md`, il README del demo, `docs/superpowers/context-decisioni-vincolanti.md` e `workflows/README.md`: ciascuna corsia tocca **solo le proprie righe** (nell'estratto delle decisioni vincolanti, **solo la sezione del proprio piano**; le sezioni dei piani 01-02b sono della corsia A). `workflows/README.md` diverge di proposito fra marketplace e `claude-flow`: la riga di un workflow della corsia B la porta a mano la corsia A |

Esempio sul demo: i golden `expected/golden/phase3/` sono di A, `expected/golden/phase4/` (che scriverà 04b) sarà di B; se 04b ha bisogno di una trappola nuova in `expected/traps.yaml`, o di un valore nuovo in `NODE_KINDS` di `graph.py`, fa un commit `core:` con il consenso di A.

Punti dove un commit `core:` della corsia B è **prevedibile**, da chiedere presto: `bridge_common.py` (tre dei cinque consumatori, 04b, 04d e 04e se ha una metà LLM, sono in B; il perché, §5); `phase.schema.json` con `phases.py` e `new-asis-skill.py` quando il piano 06 lo estende (riga qui sopra); `regen_golden.py` (§9); `conftest.py` e `ctx_helpers.py` in `scripts/tests/context/` (fixture condivisi). I test e gli helper propri di un piano stanno in file nuovi, del piano.

---

## 7. Proprietà dei verdetti

**Politica di instradamento che restringe di proposito la spec.** La spec (§4.1, riga 189) dice che una fase «tocca» un claim se il suo run ha prodotto almeno un'evidenza su un artefatto che interseca lo `scope` del claim, e che se due fasi arrivano a verdetti opposti `refuted` vince. **Non ripartisce i claim fra le fasi.** Questo documento aggiunge una ripartizione, limitata a `scope.interfaces`:

- **La fase 5 giudica i claim con `scope.interfaces` non vuoto; la fase 3 non li manda al modello.** Un claim su un'interfaccia ha bisogno della triangolazione (statico, broker, scheduler, DB link: spec §4.2, riga 287) che la fase 3 non ha: affidarlo al solo codice darebbe un `confirmed` su una prova parziale.
- **I claim con `scope.jobs` restano alla fase 3**, che possiede i nodi `JOB:` (spec §4.2, riga 285: «job e scheduler», `be/jobs.json`). Non vale quindi «la fase 5 giudica anche i claim con `scope.jobs`»: sarebbe in contrasto con la riga 285 della spec (§4.2), che mette i job nella fase 3.
- **Resta valida la regola della spec**: se una fase giudica comunque un claim che non era suo (ad esempio la fase 5 produce evidenza su un job), i verdetti opposti si risolvono con `refuted` che vince e `refuted_by` conserva entrambi i fatti.

**Chi la implementa**: il piano 04c (corsia A). Oggi nulla lo fa: `slices.scope_intersects` legge solo `scope.repos` e `scope.modules`, quindi `scope.interfaces` e `scope.jobs` (aggiunti allo schema dal Task 5 del piano 02b) non decidono ancora l'appartenenza di un claim a una slice. 04c fa tre cose:

- aggiunge il filtro a `_declared_for` di `bridge.py`: la fase 3 salta i claim con `scope.interfaces`;
- costruisce la selezione della fase 5, che legge `scope.interfaces`;
- fa leggere `scope.jobs` alla selezione della fase 3, con i nodi `JOB:` delle slice. Senza questo, un claim con **solo** `scope.jobs` (senza `repos` né `modules`) non interseca nessuna slice, nessuna fase lo giudica e resta `declared`, contato in `COVERAGE.md` come dichiarato non verificato (spec §4.1, riga 187).

**Le altre chiavi di `scope`.** I claim con solo `tables`, `endpoints`, `screens` o `capabilities` seguono la regola generica della spec (§4.1, riga 189): ogni fase costruisce la propria selezione leggendo la chiave che le compete. Sono 04a per `tables`, 04b per `screens` ed `endpoints`, 04d per `capabilities`. Oggi nessuna fase le legge e quei claim restano `declared`.

**I claim di perimetro** (`topic: perimeter`, fase 0, §5) hanno `scope: {}` e non rientrano in nessuna selezione di questo paragrafo: restano `declared`, ma il manifest li conta fra i `declared_claims` e gli `unverified_declared` (DP03-17), e la «precisione dell'intervista» di `COVERAGE.md` (piano 07) deve escludere `topic: perimeter`.

Esempi sul demo: `AS-ARCH-003` e `AS-ARCH-004` hanno `scope.tables` e basta, quindi spettano alla selezione di 04a. Nessun claim del demo ha `scope.interfaces` né `scope.jobs` (i sette claim di `specs/as-is/claims.jsonl` hanno `modules`, `tables`, `repos` o `capabilities`), quindi nulla cambia per loro. Esempio costruito, non nel demo: un claim con `scope: {interfaces: ["IF_FATT_OUT"]}` va alla fase 5; uno con `scope: {jobs: ["cron:run-export.sh"]}` resta alla fase 3.

---

## 8. Atterraggio

- **Branch brevi**: `ctx/a-<piano>-<n>` per la corsia A, `ctx/b-<piano>-<n>` per la B (esempi: `ctx/a-03-1`, `ctx/b-04b-2`).
- **Come si atterra**: rebase del branch breve su `feat/context-phase` aggiornato, suite completa verde dalla radice del plugin, fast-forward di `feat/context-phase` (`git merge --ff-only`), push. **Almeno due volte al giorno**, ciascuna corsia: due corsie che non atterrano divergono, e i `core:` (§6) si pagano il doppio.
- **Il primo commit di ogni piano è lo scheletro** generato da `scripts/new-asis-skill.py <fase>`, che scrive `skills/sdlc-asis-<fase>/SKILL.md`, `templates/asis/phases/<fase>.json` e `sdlc_asis/cli_<fase>.py`, con la suite verde. Vale per i **piani 03 e 04a-e**, che costruiscono una fase. I piani **05 e 06 non costruiscono una fase** (`sdlc-impact` e `sdlc-conductor` non stanno in `PHASE_ORDER`): scrivono a mano `cli_impact.py` e `cli_status.py` con lo stesso contratto `register()` / `RENDERERS` (§5). Il piano 07 non ha scheletro.
- **Replica su `claude-flow`**: la fa **solo la corsia A**, dopo ogni atterraggio, un commit gemello alla volta e nell'ordine di atterraggio, con `mirror_commit.sh` (`git rev-list --reverse <prima>..<dopo>`, dove `<prima>` è la punta di `feat/context-phase` prima dell'atterraggio e `<dopo>` quella di dopo). `workflows/README.md` diverge di proposito fra i due repo: le righe nuove si portano a mano, e quelle dei workflow della corsia B le porta la corsia A. Il collega della corsia B non ha accesso a `claude-flow`. Conseguenza per entrambe le corsie: i commit devono potersi replicare tali e quali, quindi **nessun percorso assoluto** (i test calcolano i path dalla radice del plugin) e **nessun nome di cliente** nei file: `claude-flow` è pubblico.
- **Push** [da confermare con Davide]: ogni corsia fa il push dei propri atterraggi su `feat/context-phase` del marketplace, ed è ciò che li rende visibili all'altra corsia. La replica su `claude-flow` e il suo push li fa la corsia A, su conferma di Davide (indice dei piani: «push solo su conferma»).
- **Numerazione delle decisioni** [la spec tace, deciso qui]: da piano 03 in poi ogni piano qualifica le proprie decisioni e i propri ruling con il proprio id, `DP<piano>-<n>` e `R<piano>-<n>` (esempi: `DP04d-1`, `R04d-3`; il piano 03 usa `DP03-1`), così le due corsie non coniano lo stesso numero. I `DP1`-`DP28` e gli `R` esistenti conservano i loro numeri; una citazione di una decisione di un altro piano nomina il piano quando è ambigua («DP26 del piano 02b»).

Esempio sul demo: il piano 04b (corsia B) lavora su `ctx/b-04b-1`; il suo primo commit scrive `skills/sdlc-asis-frontend/SKILL.md`, `templates/asis/phases/frontend.json` e `sdlc_asis/cli_frontend.py`, nessuno dei quali esiste oggi.

---

## 9. Demo e golden

- **`code/` e `specs/` del demo sono congelati**: nessun piano li modifica. Le skill vedono solo la copia che costruisce `build_demo.py`.
- **Ogni piano scrive solo**: la propria cartella `expected/golden/phase<n>/` (`phase0` per la discovery, `phase2` per il db, `phase4` per il frontend, `phase5`, `phase6`, `phase7`; il nome segue la convenzione già in uso, `phase1`, `phase3`, `phase3-llm`), le **proprie righe** di `expected/golden/REVIEW.md` e la **propria riga** del README del demo (la tabella «Cartella | Contenuto»). I piani che non sono una fase (05, 06) scelgono un nome di cartella che non comincia per `phase` e lo scrivono nel proprio piano. **`expected/traps.yaml` si estende solo con un commit `core:`.**
- **Rigenerazione**: ogni piano aggiunge **il proprio script** `regen_golden_<nome>.py` accanto a `regen_golden.py`; lo script importa direttamente `regen_golden.run_pipeline` (sta nella stessa cartella) oppure ripete la stessa sequenza di comandi del CLI, e scrive solo la cartella del piano. **Non importa `post_phase3`**: vive in `scripts/tests/context/`, importa `ctx_helpers` (che carica `inject-asis-common` all'import) e da uno script del demo non si raggiunge. Un piano che parte dal ledger dopo la fase 3 (04d, 04e, 05) ripete sopra `run_pipeline` i tre passi che `post_phase3.build` aggiunge: `backend-prepare`, `backend-ingest --result <workflow-result.json>` e `apply --proposals as-is/.work/backend/proposals.json --accept all --by pilot --date 2026-12-22`. In alternativa, il piano estende `regen_golden.py` con un commit `core:`. Non si modifica `regen_golden.py` di passaggio: oggi genera solo `phase1/` e `phase3/` e mantiene le righe di `REVIEW.md` degli altri file. Sotto la cartella di un piano la struttura ricalca quella di `as-is/` (`phase3/be/jobs.json`, `phase3/graph/layers/backend.nodes.csv`).
- **`REVIEW.md`**: una riga per file golden, `| File | Status | Reviewer | Date | Notes |`. Un piano aggiunge le sue righe in fondo con `pending-human-review` e `Reviewer` e `Date` vuoti. **La revisione umana dei golden è di Davide**: solo lui le porta a `reviewed` (con nome e data ISO). Un piano non marca mai `reviewed` un file suo. Se due corsie aggiungono righe in coda e il rebase va in conflitto, **si tengono entrambe le righe**.
- **I golden deterministici** si confrontano byte per byte; quelli del modello (`phase3-llm/`) sono un insieme candidato, non si rigenerano e non si confrontano.
- **Il ledger «dopo la fase 3»** per i piani 04d, 04e e 05 si ottiene rigiocando il pilota (`expected/golden/phase3-llm/workflow-result.json`, le 100 regole) con `scripts/tests/context/post_phase3.py` `build(out_dir)` e il fixture di sessione `post_phase3_project` di `scripts/tests/context/conftest.py` (Task 7 del piano 02b). **I test che lo consumano stanno in `scripts/tests/context/`** (`test_ctx_*.py`): un fixture di `context/conftest.py` non è visibile dai test sotto `scripts/tests/sdlc_asis/`, e `post_phase3` non vi si può importare.

Esempio sul demo: la riga attesa per il primo file del piano 04a è `| phase2/db/schema.json | pending-human-review | | | ... |`, in coda a `expected/golden/REVIEW.md`; la riga `phase3/be/jobs.json`, già `reviewed | Davide Melis | 2026-12-22`, non si tocca.

---

## Riepilogo: dove la spec tace

Per chi vuole riverificare il documento contro la spec senza rileggerlo tutto.

| Punto | Che cosa la spec non dice | Dove |
|---|---|---|
| Grammatica di `COL:`, `SC:`, `M:@…`, `IF:`, `CAP-`, `RULE:` | i prefissi sono elencati (§4.1, righe 229-233), la grammatica no (§4.1, riga 242) | §1 |
| Omonimia di tabelle fra schemi | nessun trattamento | §1 |
| Etichette del landscape contro id dei nodi | nessun abbinamento | §1 |
| Verso degli archi | solo «orientato, tipizzato» (§4.1, riga 240) | §2 |
| Chiave `EP:` oltre `EP:<METODO> <path>` | nessuna regola di normalizzazione | §2 |
| `confidence` ed `evidence` dell'appartenenza a una capability | arco non previsto | §2 |
| Archi verso `IF:` | nessuno | §2 |
| Giunzione file cambiato -> nodi | `impact` accetta un range di commit (§4.4, riga 444) ma non dice come arrivare ai nodi | §1 |
| Foreign key come archi | dice solo che le FK inferite non diventano DDL (§4.2, riga 293), non se sono archi | §2 |
| Quali strati attraversa `impact` | §4.4, riga 444, elenca l'output (moduli, tabelle, endpoint, schermate, interfacce, batch) e non dice nulla degli strati: `capabilities` resta fuori | §3 |
| File di frontiera e conteggio degli archi | non esistono; la spec chiede solo che il radius troncato si segnali (§8, riga 568) | §4 |
| Cartella di `file-interfaces.csv` e `service-map.mmd` | la riga di §4.2 non scrive il prefisso | §5 |
| Quale `edges.csv` del test di §8 | non qualifica il file: il documento lo **interpreta** come il file dello strato | §4 |
| Nomi dei sottocomandi, `<fase>-prepare` / `<fase>-ingest` | nessun nome di sottocomando | §5 |
| Cartelle di lavoro `as-is/.work/<fase>/` | non previste | §5 |
| Campi di un asset di perimetro nel claim | la spec vuole `landscape.yaml` come proiezione dei claim (§4.2b), con access, blocker e owner presi dal claim, ma il claim è chiuso e non ha dove portarli | §5 |
| Intestazione di `landscape.yaml` ricavata dai claim | la spec dà i valori di `discovery_mode` e `declared_by`, non come ricavarli dai claim di perimetro | §5 |
| Fatto di un gap mai posto | la spec dà la frase e l'ancora (la riga della domanda), non quale fatto regge una domanda che nessuno ha fatto | §5 |
| Dove stanno organizzazione e token del censimento | il gradino ③ dice solo «fonti esterne alla codebase» (§4.2, riga 282), non dove stanno le chiavi né chi le legge | §5 |
| Ripartizione dei claim fra le fasi | la riga 189 (§4.1) non ripartisce: il §7 **restringe** | §7 |
| Corsie, atterraggio, golden, `REVIEW.md` | processo del team, fuori dalla spec | §6, §8, §9 |
