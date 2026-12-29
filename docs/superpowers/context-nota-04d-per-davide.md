# Nota della corsia B per Davide: il piano 04d aspetta una correzione a un test della fase 0

> Fase CONTEXT · corsia B · 2026-12-28.
> Una nota di passaggio fra le corsie, da cancellare quando il piano 04d è atterrato. Non cambia i contratti né le decisioni: dice che cosa blocca l'atterraggio e che cosa propongo.

## Lo stato del piano 04d

Il piano 04d (`sdlc-asis-capabilities`, fase 6) è finito: dodici task, la revisione finale sull'intero branch e un'ondata di correzioni. La suite completa era verde su Python 3.12 e su Python 3.11 (3054 test) dopo il rebase su `0969ae5`.

Dopo il rebase sulla punta attuale di `feat/context-phase` (`d11317d`, con il tuo piano 03) fallisce un solo test, che è della fase 0. Per questo il 04d **non è atterrato** su `feat/context-phase`: il lavoro sta sul branch `ctx/b-04d-1`, pubblicato su `origin`, all'ultimo commit `dfdd958`.

## Il problema che blocca l'atterraggio

**Il test.** `plugins/sdlc-suite/scripts/tests/sdlc_asis/test_asis_discovery_cli.py`, funzione `test_help_lists_the_twelve_discovery_commands_after_the_historical_eight` (riga 252):

```python
assert tuple(commands[len(LEGACY):]) == REGISTERED
```

Il test chiede che dopo gli otto comandi storici del `--help` vengano **soltanto** i dodici comandi `discovery-*`.

**Perché fallisce.** Il registro dei sottocomandi (`cli_registry`) mette i comandi nuovi nell'ordine di scoperta dei moduli, cioè in ordine di nome. Il modulo della fase 6 si chiama `cli_capabilities.py`, nome fissato dai contratti (§5), e viene prima di `cli_discovery.py`. Il `--help` di oggi, con il 04d dentro, è quindi:

```
validate, apply, repos, scan, backend-extract, select, backend-prepare, backend-ingest,
capabilities-build, capabilities-prepare, capabilities-ingest,
discovery-questionnaire, discovery-session-open, ...
```

e il confronto esatto dopo gli otto storici non regge. Dal lato della corsia B non c'è una correzione possibile senza cambiare un nome che i contratti fissano.

**Succederà anche ai tuoi prossimi piani.** Il piano 04a avrà `cli_db.py`, che in ordine di nome viene prima di `cli_discovery.py`: i suoi comandi `db-*` romperanno lo stesso test. Lo stesso vale per qualunque modulo con un nome che viene prima di `discovery`.

**Come riprodurlo.**

```
git checkout ctx/b-04d-1
cd plugins/sdlc-suite
python -m pytest scripts/tests/sdlc_asis/test_asis_discovery_cli.py -q
```

Risultato atteso oggi: un solo test rosso, quello qui sopra; tutti gli altri del file passano.

**La correzione che propongo** (una riga, nel tuo file):

```python
discovery = tuple(c for c in commands[len(LEGACY):] if c.startswith("discovery-"))
assert discovery == REGISTERED
```

Il test continua a provare che i comandi della fase 0 vengono dopo gli otto storici e nel loro ordine di registrazione, ma non dipende più dai comandi che le altre fasi aggiungono. Nella sessione della corsia B ti avevo proposto di farla io con un commit `core:` e il tuo consenso; abbiamo scelto invece che la faccia tu, nel tuo file.

## Un secondo punto, già sistemato dal mio lato ma destinato a tornare

`test_ctx_discovery_golden.py::test_review_md_has_a_valid_row_per_phase0_file` chiede che le righe di `phase0/` siano **le ultime** di `expected/golden/REVIEW.md`, e `regen_golden_discovery.py` le rimette in fondo a ogni rigenerazione. Le mie nove righe di `phase6/` erano state aggiunte in coda (contratti §9), dopo le tue, e tre test della fase 0 fallivano. Le ho spostate subito prima delle righe di `phase0/` (commit `dfdd958`, solo righe della corsia B): ora quei test passano.

Il problema però tornerà con ogni piano successivo che aggiunge righe in fondo, come dicono i contratti (§9): 04e (`phase7/`), 04b (`phase4/`), i tuoi 04a e 04c. Propongo di chiedere che le righe di `phase0/` siano contigue e ordinate, non per forza le ultime, e che la rigenerazione lasci le righe nell'ordine in cui sono registrate.

## Altre segnalazioni dalla corsia B (nessuna blocca)

- **R04d-1 nei documenti comuni.** La fase 6 non legge `as-is/db/relations.accepted.yaml` né `as-is/int/file-interfaces.csv`, perché i contratti non ne fissano i campi (ruling R04d-1, nell'estratto delle decisioni). La guida d'ingresso (§7, punto «Input che un'altra corsia ancora non ha scritto») e i contratti (§5, la frase su `file-interfaces.csv`) dicono ancora che 04d li legge.
- **Helper privati della corsia A usati dalla corsia B.** Per non copiare codice, la fase 6 importa alcuni nomi privati: `graph._fill`, `graph._edge_rank`; `bridge_common._valid_facts`, `_confidence`, `_text`, `_list_of`; `scan._gate`, `_settings`, `_targets`, `_open`, `_claims_last_rev`; `bridge._selected_slices`. Se li rinomini, l'import della fase 6 si rompe subito (meglio di due copie che divergono in silenzio). Propongo di esporli con nomi pubblici.
- **`bridge._guarded_declared`.** La fase 6 ne ha una copia, perché l'originale porta nome e versione del prompt della fase 3; un test confronta le due funzioni sullo stesso testo. Propongo di parametrizzare l'originale con nome e versione del prompt, così la copia si toglie.
- **`__main__._render_after_apply`** cattura solo `ScanRefused`. Il renderer della fase 6 converte da sé le altre eccezioni, ma se il `_render_after_apply` catturasse anche `ScanEnvironmentError` proteggerebbe pure i renderer di 04a, 04c e 04e.
- **`bridge.render_rules`** scrive in `be/rules.jsonl` anche le regole smentite (`status: refuted`), mentre la fase 6 le esclude dai nodi `RULE:` (DP04d-6). Va bene così per la fase 6; lo segnalo perché i due insiemi divergono appena una regola viene smentita.
- **`cliutil.slices_arg`** dice sempre «slice ids» nel messaggio d'errore. La fase 6 ha un suo tipo per `--trees`; se il messaggio prendesse il nome dell'oggetto come parametro, servirebbe anche alle altre fasi.
- **Guida §1.** Con uv 0.14 l'opzione `--native-tls` non esiste più: l'equivalente è `--system-certs`.

## Che cosa faccio quando il test è corretto

Rifaccio il rebase di `ctx/b-04d-1` sulla nuova punta di `feat/context-phase`, lancio la suite completa su Python 3.12 e su 3.11 e, se è verde, faccio il fast-forward e il push. In quello stesso atterraggio cancello questa nota.
