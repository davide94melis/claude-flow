# ordini-fatturazione-brownfield

Dataset demo delle skill as-is (fase CONTEXT, spec §6): la codebase sintetica di un
sistema di **gestione ordini e fatturazione di un distributore all'ingrosso**, scritta
**deliberatamente legacy** (SQL Oracle senza chiavi esterne, nomi italiani nel DB e misti
nel codice, un modulo raggiungibile solo per reflection, validazioni duplicate fra client
e server, un batch e uno scambio file a lunghezza fissa). Il dominio e' neutro: non
appartiene a nessun cliente reale. Tutti i dati personali del seed (nomi, email,
IBAN, codici fiscali, partite IVA) sono **inventati ma ben formati**, e servono da
input al filtro egress.

## Cartelle

| Percorso | Che cos'e' |
|---|---|
| `code/` | il **repo legacy**: lo snapshot finale della codebase (`db/`, `be/`, `fe/`, `batch/`, `exchange/`). In ogni file che entra nella storia di churn la prima riga e' un commento `Rif. ultima modifica: <TICKET>` |
| `specs/` | il **`project_repo`**: `.sdlc-local.json`, `constitution/` e `as-is/` con gli input della fase 0 scritti a mano |
| `expected/` | il **ledger delle risposte**: `traps.yaml` elenca le trappole piantate, con la regex che le ancora e l'esito che ogni fase deve produrre |
| `churn.yaml` | la storia git da costruire: autori, date e numero di commit per gruppo di file |
| `build_demo.py` | costruisce da `code/` e `specs/` i due repo che le skill vedono davvero |
| `.gitattributes` | forza i fine riga LF: gli hash di file e di span non devono dipendere dal checkout |

## Regole d'uso

- **Le skill vedono solo la copia costruita da `build_demo.py`**: un repo git `of-legacy`
  con la storia, piu' `of-specs`. Mai questa cartella direttamente.
- **`expected/` non va mai dato alle skill.** E' il ledger delle risposte: se una skill lo
  legge, la prova non misura piu' nulla. `build_demo.py` non lo copia.
- **La storia nasce da `churn.yaml` e dall'intestazione `Rif. ultima modifica`**: il
  builder legge il ticket dalla prima riga di ogni file e distribuisce i commit nel tempo.
- **Il churn a 90 giorni si conta dalla data del commit HEAD**, non dall'orologio:
  `head_date` in `churn.yaml` ferma il tempo, e il risultato non cambia con i giorni che passano.

## Golden

`expected/golden/` e' il **golden deterministico** delle fasi 0, 1 e 3 sul demo (DP21): le uscite
di `sdlc-asis.py scan`, `backend-extract` e dei comandi `discovery-*` che non dipendono dal modello, congelate byte per byte.
Anche questa cartella **non va mai data alle skill**.

| Cartella | Contenuto |
|---|---|
| `phase1/` | `inventory.jsonl`, `graph/layers/scan.{nodes,edges}.csv`, `scan/of-legacy/<pin>-1.0.tsv`, `slice-plan.md` (del secondo scan), `proposals.json` (del primo scan: i due verdetti AS-ARCH-001/002) |
| `phase3/` | `be/{symbols.jsonl,tx-boundaries.json,jobs.json,dead-code-candidates.csv,extraction-report.json}`, `graph/layers/backend.{nodes,edges}.csv`, `graph/{nodes,edges}.csv` |
| `phase3-llm/` | `rules.candidate.jsonl` (le 100 regole del pilota con il modello, dopo `apply`), `compare-report.md` (il confronto con le trappole) e `workflow-result.json`: il risultato grezzo del workflow del pilota del 2026-12-22, ingresso del replay di `post_phase3.build`; non si rigenera, perche' il modello non e' deterministico |
| `phase0/` | la fase 0 rigenerata dalle trascrizioni del demo con `regen_golden_discovery.py`: `claims.jsonl`, `evidence.ndjson`, `manifest.json`, `proposals.json`, `decisions.md` (qui e' golden, a differenza delle altre fasi, perche' `--by` e `--date` sono argomenti della corsa e non c'e' orologio) e `discovery/{landscape.yaml,assessment.md,assessment.en.md,risks.md,answers-P01.md}` piu' `discovery/sources/verbale-avvio-2019.md` (redatto). Non c'e' `egress-log.jsonl`: porta l'ora. I 7 claim del demo tornano byte per byte e il landscape generato e' uguale a quello scritto a mano |
| `phase0-input/` | gli ingressi inventati della fase 0, scritti a mano e mai rigenerati: `answers-P01.filled.md` (il modulo di perimetro compilato con i quattro asset del demo), `items-golden.json` (i 7 item del ledger del demo, il perimetro fuori scope e il gruppo `cg#fk-dichiarate`) e `verbale-avvio-2019.md` (un verbale stantio con un'email e un telefono inventati) |
| `phase6/` | `capability-map.csv`, `capabilities.yaml`, `traceability.csv`, `service-map.mmd`, `graph/layers/capabilities.{nodes,edges,frontier}.csv`, `graph/{nodes,edges}.csv`: le uscite deterministiche di `capabilities-build` dopo il replay del pilota, senza nomi del modello; si rigenerano con `regen_golden_capabilities.py` |
| `phase4/` | `fe/{screens,navigation}.json`, `fe/navigation.graphml`, `fe/fields.csv`, `fe/validation-rules.json`, `fe/extraction-report.json`, `graph/layers/frontend.{nodes,edges,frontier}.csv`, `graph/{nodes,edges}.csv`: le uscite deterministiche di `frontend-extract` sul progetto «dopo la fase 3», solo analisi statica e nessun modello; si rigenerano con `regen_golden_frontend.py` |
| `REVIEW.md` | una riga per file golden: lo stato della revisione umana (`pending-human-review` finche' nessuno lo ha letto) |

Fuori dal golden, per natura (path di macchina o date): `.work/`, `egress-log.jsonl`, `cost-log.jsonl`,
`decisions.md` (salvo in `phase0/`), `slice-selection.json`. Le regole prodotte dal modello (fase 3, ponte LLM) stanno in `phase3-llm/`
ma non sono deterministiche e non si confrontano byte per byte: sono un insieme candidato, confrontato con le
trappole da `golden.compare_rules`. Il risultato grezzo del workflow, rigiocato dal test
`scripts/tests/context/test_ctx_post_phase3.py`, e' l'ingresso del ledger «dopo la fase 3».

**Rigenerare** (dalla radice del repo; sequenza e comandi nell'intestazione dello script):

```
python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py
```

Lo script costruisce il demo in una cartella temporanea e lancia `scan`, `apply --accept all --by golden
--date 2026-12-01`, di nuovo `scan`, `select` (le slice `ordini`, `fatturazione`, `batch`, `export`, ranking B)
e `backend-extract`, ognuno come sottoprocesso del launcher (nessun `-I`, cwd temporanea, senza `PYTHON*`).
Una rigenerazione conserva le righe gia' registrate di `REVIEW.md`: rileggi a mano ogni file il cui
contenuto e' cambiato prima di marcarlo `reviewed`.

La fase 0 ha il proprio script, che scrive solo `phase0/` e le righe `phase0/` di `REVIEW.md` (`regen_golden.py`
rigenera `phase1/` e `phase3/`):

```
python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_discovery.py
```

Toglie dal demo costruito il ledger, il manifest e il landscape scritti a mano e li riscrive con i comandi
`discovery-*` dalle trascrizioni del demo e dagli ingressi di `phase0-input/` (scritti a mano, mai rigenerati);
la sequenza sta nell'intestazione dello script.

**Cosa verifica il test** (`scripts/tests/context/test_ctx_pilot_golden.py` per le fasi 1 e 3,
`scripts/tests/context/test_ctx_discovery_golden.py` per la fase 0): ogni file golden e' uguale a quello di una
corsa fresca (se differisce, il messaggio stampa la prima riga diversa e il comando qui sopra), e le trappole
semantiche reggono sulle uscite fresche: il churn a 90 giorni (Fatturazione 40, Ordini 3) e i verdetti T-DISC-01/02,
Ordini che sale di 2 posti nel ranking B, `LegacyCsvFormatter` unico candidato dead code con rischio di riflessione
alto (T-BE-02), `emettiFattura` in un'unica transazione (T-BE-07), il job `run-export.sh` a `0 23 * * 1-5`
(T-BAT-01), il grafo senza archi pendenti, `validate` a OK e la copia nascosta di T-BE-09 redatta nel payload.

Per la fase 0, `test_ctx_discovery_golden.py` verifica anche che i 7 claim del demo tornino byte per byte, che il
landscape generato sia uguale a quello scritto a mano, che `validate` sia a OK e che l'`exit` del contratto della
fase sia onesto.

Nota di lettura: `extraction-report.json` riporta `calls.unresolved: 1`; e' il `Class.forName(DRIVER)` di
`DbConnectionFactory` (il driver JDBC, una classe di libreria, non del progetto) ed e' irrisolto per costruzione:
l'argomento e' un identificatore di costante, non un letterale ne' la lettura di una property, e il motore non segue le costanti.

## Verifica

Dalla radice del repo:

```
python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q
```

Il test controlla che ogni trappola di `expected/traps.yaml` sia ancora ancorata al suo file,
che i file di `code/` abbiano l'intestazione di churn e che i dati personali del seed siano
finti e ben formati.
