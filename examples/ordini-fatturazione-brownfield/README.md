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

## Verifica

Dalla radice del repo:

```
python -m pytest plugins/sdlc-suite/scripts/tests/context/test_ctx_demo_dataset.py -q
```

Il test controlla che ogni trappola di `expected/traps.yaml` sia ancora ancorata al suo file,
che i file di `code/` abbiano l'intestazione di churn e che i dati personali del seed siano
finti e ben formati.
