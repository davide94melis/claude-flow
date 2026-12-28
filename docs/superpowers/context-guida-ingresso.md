# Guida d'ingresso alla fase CONTEXT — il lavoro in due corsie

> Fase CONTEXT · piano 02b · 2026-12-22.
> Per chi arriva e non ha visto i piani 01 e 02: è la prima cosa da leggere. Dice che cosa c'è, come si lavora e che cosa non si fa. Ogni regola che passa da una corsia all'altra sta nel [documento dei contratti](specs/2026-12-22-context-contratti.md) e qui non si ripete: si rimanda. Le decisioni e i ruling che vincolano i piani 03-07 sono nell'[estratto delle decisioni vincolanti](context-decisioni-vincolanti.md).

## Di che cosa si tratta

La fase CONTEXT costruisce un motore **brownfield «as-is»**: legge il codice di un sistema esistente e ne ricava specifiche verificabili. Il risultato sta in una cartella `as-is/` del repo del progetto ed è fatto di un registro di fatti ancorati al codice (il *ledger*), di un grafo delle dipendenze e di documenti che si rigenerano da quei due. Si costruisce come una skill per fase, `sdlc-asis-<fase>`, più due skill trasversali, `sdlc-impact` e `sdlc-conductor`.

- La spec è [`specs/2026-09-15-brownfield-asis-design.md`](specs/2026-09-15-brownfield-asis-design.md) (Rev. 4.1). Le sezioni che servono subito: §3 (le decisioni), §4.1 (i contratti dati e i sette invarianti), §4.2 (la tabella delle fasi).
- L'indice dei piani è [`plans/2026-12-19-context-00-indice.md`](plans/2026-12-19-context-00-indice.md): contenuto, dipendenze, corsia e stato di ogni piano.
- Già fatto: il piano 01 (base: schemi, validatore, codebase demo), il 02 (pilota: le fasi 1 e 3), il 02b (il preludio che rende possibili le due corsie, e di cui questa guida è l'ultimo pezzo) e il 03 (la fase 0, `sdlc-asis-discovery`). Da fare: i piani 04-07.

| Fase | Skill | Che cosa fa | Piano | Corsia |
|---|---|---|---|---|
| 0 | `sdlc-asis-discovery` | intervista e `landscape.yaml`, il perimetro | 03 (costruita) | A |
| 1 | `sdlc-asis-scan` | inventario, grafo grezzo, `slice-plan.md` | 02 (costruita) | A |
| 2 | `sdlc-asis-db` | schema, relazioni, matrice CRUD | 04a | A |
| 3 | `sdlc-asis-backend` | simboli, grafo, regole di business, job | 02 (costruita) | A |
| 4 | `sdlc-asis-frontend` | schermate, navigazione, campi | 04b | B |
| 5 | `sdlc-asis-integrations` | interfacce e contratti | 04c | A |
| 6 | `sdlc-asis-capabilities` | capability e mappa dei servizi | 04d | B |
| 7 | `sdlc-asis-spec` | AFU as-is, domande agli esperti, scenari di parity | 04e | B |
| — | `sdlc-impact` | blast radius e non-regressione | 05 | A |
| — | `sdlc-conductor` | macchina a stati che concatena le fasi | 06 | B |
| — | verifica e documentazione | golden test, completezza del grafo, conteggi | 07 | A |

La corsia A è di Davide; la B è del collega, che costruisce nell'ordine **04d, 04e, 04b, 06**. La tabella vincolante è quella dei contratti.

**Sei parole che servono.**

- **slice**: un modulo di un repo (id `<repo>:<modulo>`; il modulo è il package Java o la cartella). È l'unità che si «compra»: al gate della fase 1 una persona sceglie quali slice far interpretare dal modello, e una slice è *acquistabile* se ha almeno un file di codice.
- **pin**: il commit di un repo scritto in `landscape.yaml`. Il codice si legge sempre a quel commit, mai dall'albero di lavoro.
- **landscape** (`landscape.yaml`): il perimetro dichiarato (repo, database, interfacce, batch) con, per ogni asset, l'accesso (`access: granted` e simili). Lo scrive la fase 0, lo leggono tutte le altre.
- **gate**: il punto in cui la catena si ferma e decide una persona (fase 0: `landscape.yaml` valido e `asis_repos` confermato, `discovery-gate`; fase 1: quali slice; fase 2: le chiavi esterne inferite; fase 7: gli esperti, via CLARIFY).
- **golden**: l'uscita attesa di una fase sul demo, congelata in `expected/golden/` e confrontata byte per byte; quella del modello non è deterministica ed è solo un insieme candidato.
- **fatto e claim**: un *fatto* (`evidence.ndjson`) è l'ancoraggio a uno span di un file, con il suo hash; un *claim* (`claims.jsonl`) è un'affermazione del ledger che cita almeno un fatto.

## 1. Setup

1. **Clone** del repo del marketplace (`claude-marketplace-engineering-ped`) e checkout del branch `feat/context-phase`: chiedi l'accesso a Davide. Si lavora su branch brevi che atterrano lì (contratti §8).
2. **Python 3.11 (la versione della CI) o 3.12**, con `pytest`, `jsonschema` e `pyyaml`: `python -m pip install pytest jsonschema pyyaml`. Nient'altro: la libreria standard e questi tre sono le uniche dipendenze ammesse. La CI gira su Python 3.11: niente che esista solo in 3.12. Se lavori in 3.12, **prima di ogni atterraggio, una volta**, lancia la suite completa anche su 3.11 come fa la CI, con `uv`, dalla radice del plugin e senza `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` nell'ambiente:

   ```
   uv run --native-tls --no-project --python 3.11 --with pytest --with jsonschema --with pyyaml python -m pytest scripts/tests -q
   ```

   (`--native-tls` serve dietro un proxy aziendale; senza proxy si toglie.) Le due versioni non stampano lo stesso testo di argparse (3.11 mette fra apici le scelte di `invalid choice`): per questo i test di `--help` e degli errori di riga di comando si confrontano con un parser di riferimento costruito come a `bb71647`, mai con un letterale (R94).
3. **git ≥ 2.32** per il pacchetto (legge il codice dai repo con `git`, e `RepoSnapshot` isola `GIT_CONFIG_GLOBAL`, che esiste da quella versione) e **≥ 2.44** per la suite verde: il test del clone parziale usa `GIT_NO_LAZY_FETCH`.
4. **Node ≥ 18** (l'harness usa `structuredClone`), solo per i workflow `.js` (cartella `workflows/`, harness `scripts/workflow-harness.mjs`, che usa la sola libreria standard). Senza `node` i test dei workflow si saltano in locale e **falliscono** quando è impostata la variabile `CI`.
5. **Claude Code con il plugin `superpowers`**: il processo (§3) usa le sue skill.
6. **Prima prova**, dalla radice del plugin (`plugins/sdlc-suite`, la cartella che contiene `skills/` e `scripts/`):

   ```
   python -m pytest scripts/tests -q
   python scripts/sdlc-asis.py --help
   ```

   La suite impiega circa 7 minuti e deve essere verde; il numero dei test cresce a ogni piano, quindi l'unico criterio è «nessun fallimento». `--help` elenca i sottocomandi.

I percorsi si calcolano sempre dalla **radice del plugin**, mai dalla radice git: in `claude-flow` (§6) la radice del plugin *è* la radice del repo, e i test devono girare identici in entrambi. Da qui in poi i percorsi di questa guida partono dalla radice del plugin, salvo dove è scritto altrimenti.

**`PYTHONPATH` non conta.** L'interprete Python locale di Davide (la versione embeddable, con `python312._pth`) lo ignora. Per questo i test importano il pacchetto da `conftest.py` e i sottoprocessi passano da un launcher (`scripts/sdlc-asis.py`) che mette in testa a `sys.path` la propria cartella. Non appoggiarti a `PYTHONPATH`, né nei test né negli script.

## 2. Mappa del pacchetto `sdlc_asis`

Il pacchetto sta in `scripts/sdlc_asis/`; il launcher è `scripts/sdlc-asis.py`. Il testo che il pacchetto produce (messaggi, docstring, artefatti) è in inglese; `SKILL.md`, documenti e prompt sono in italiano.

### I tre principi

**1. Il ledger ha un solo scrittore: `apply`.** `claims.jsonl` ed `evidence.ndjson` sono append-only e li scrive solo `sdlc-asis.py apply` (`writer.apply_proposals`). Una fase non scrive nel ledger: calcola *proposte* (`as-is/.work/<fase>/proposals.json`, con l'hash del ledger su cui sono calcolate) e una persona le accetta o le rifiuta. `apply` è atomico (se il ledger scritto mostrasse una violazione nuova, ripristina ogni file) e lascia una riga per proposta in `decisions.md`. Un claim cita almeno un fatto, e un fatto è l'ancoraggio a uno span di un file con il suo hash: senza ancoraggio non entra (invariante 1). Tutto il resto è un render: un artefatto che non si rigenera dal ledger è un bug.

**2. Verso il modello esce solo ciò che passa dal filtro egress.** Ogni payload per un modello si costruisce con `egress.build_payload`. Il filtro sostituisce i dati personali e i segreti scritti nel codice con segnaposto tipizzati (`‹EMAIL#1›`), non lascia entrare righe di dati (un file `.csv`, `.tsv`, `.dat` o `.dsv` non entra mai nel corpo), scrive una riga in `as-is/egress-log.jsonl` (hash, sorgenti, conteggi: mai il contenuto) e **blocca** il payload se dopo la redazione resta un match. Un prompt composto a mano è un difetto. Il modello legge payload e nient'altro, e ciò che restituisce si verifica prima di diventare una proposta (ogni citazione si controlla contro la sorgente). Invariante 3 e decisione D12 della spec. **Il filtro ha due limiti noti, aperti finché il piano 04a non li chiude** (R62 e R93, nell'[estratto](context-decisioni-vincolanti.md)): un dato incorporato nel codice che non è un `INSERT … VALUES` (array di nomi, testo CSV dentro il codice) non si riduce a forma, e restano solo i rilevatori di dati personali e segreti; e in un testo con escape a backslash e più istruzioni una tupla che la lettura standard chiude dentro l'istruzione successiva lascia in chiaro il resto di quella, senza che il controllo residuo la veda (circa il 6% su un fuzz di letterali avversari). Il payload di un file JS, JSP o di seed con dati incorporati quindi non è garantito ridotto a forma: chi costruisce la metà LLM di 04b non lo dà per scontato, e quella metà parte dopo la chiusura di 04a.

**3. Il grafo è a strati, e il file che si legge è un render.** Ogni fase scrive solo il proprio strato, `as-is/graph/layers/<strato>.nodes.csv` ed `.edges.csv` (gli strati sono quelli di `graph.LAYER_ORDER`: `scan, db, backend, frontend, integrations, capabilities`). `graph/nodes.csv` e `graph/edges.csv` sono il render dell'unione, ricostruito intero da `graph.merge_layers`; nessuno li modifica a mano. Un nodo presente in più strati è una riga sola, con ogni campo preso dallo strato più specifico. Ogni arco ha una `confidence` (insieme chiuso `1.0 · 0.9 · 0.6 · 0.5 · 0.2`) e un'`evidence` (un puntatore `<file>#L<n>`, non un fatto del ledger). Id, versi degli archi e frontiera sono nei contratti §1, §2 e §4.

Due regole tengono insieme i tre. **Deterministico prima, modello dopo** (invariante 5): lo scheletro si estrae senza modello. E **lo scheletro copre l'intero perimetro** di `landscape.yaml`, mentre le slice limitano solo l'interpretazione del modello (invariante 7): è la regola che si viola per distrazione, perché un grafo limitato a una slice sotto-riporta in silenzio il blast radius.

### I moduli

Più `__init__.py`, che contiene solo la docstring del pacchetto. Ogni modulo ha in testa una docstring che dice di più: leggila prima di toccarlo. I numeri `DP` e `R` che le docstring citano (`R40`, `DP17`) sono spiegati nell'[estratto delle decisioni vincolanti](context-decisioni-vincolanti.md).

**Riga di comando e registro**

- `__main__.py` costruisce il parser e contiene i soli due comandi che non stanno in un `cli_<nome>.py`: `validate` (esegue le regole di `rules.py` e stampa le violazioni) e `apply`. Dopo un `apply` richiama il renderer registrato per la fase delle proposte.
- `cli_registry.py` è il registro dei sottocomandi: scopre i moduli `cli_*` in ordine di nome, lascia che ognuno si registri con `register(commands)` e raccoglie i loro `RENDERERS` opzionali (nome della fase → funzione che scrive i file dopo `apply` e restituisce i percorsi scritti). Un comando o una fase registrati due volte, un modulo che non si importa o senza `register` fermano il parser con un `RegistryError` che nomina il modulo. Aggiungere un comando è **un file nuovo**; nessuna riga di `__main__.py` cambia.
- `cliutil.py` raccoglie ciò che i moduli di comando hanno in comune (codici d'uscita `EXIT_*`, `add_project_arguments`, `date_arg`, `slices_arg`, `one_line`, `paths`, `not_a_directory`). Il suo nome non comincia per `cli_` di proposito, e un modulo di comando non importa mai `__main__`.
- `cli_scan.py` registra `repos`, `scan` e `select` (fase 1).
- `cli_backend.py` registra `backend-extract`, `backend-prepare` e `backend-ingest` (fase 3) ed espone `RENDERERS["backend"]`. È il modulo di comando di riferimento.
- `cli_discovery.py` registra i dodici comandi della fase 0 (`discovery-questionnaire`, `discovery-session-open`, `discovery-session-append`, `discovery-session-close`, `discovery-outcomes`, `discovery-answers`, `discovery-source`, `discovery-census`, `discovery-conflicts`, `discovery-propose`, `discovery-render` e `discovery-gate`) ed espone `RENDERERS["discovery"]`.
- `phases.py` carica e valida i contratti di fase `templates/asis/phases/<fase>.json`: `PHASE_ORDER`, `load_contracts`, `validate_contract`. Un contratto dice come si chiama la fase, quali comandi la guidano, la cartella di lavoro, i file di ingresso e di uscita, se ha un gate umano e quale strato del grafo scrive. I test delle skill lo leggono oggi; il conductor lo leggerà. `validate_contract` rifiuta anche un `exit` che elenca un file della cartella di lavoro (scratch, mai un'uscita), per ogni contratto. Il test `scripts/tests/context/test_ctx_phase_outputs.py` tiene onesti gli `exit`: ogni file che il replay del pilota scrive sotto `as-is/` deve stare in un contratto (tranne `.work/`, `discovery/` e le misure per repo `scan/<repo>/<pin>-<versione>.tsv`) e ogni `exit` delle fasi rigiocate (scan, backend) deve esistere dopo il replay. **Ogni fase nuova lo tiene verde**: le sue uscite compaiono nel replay (si aggiunge il suo passo a `post_phase3.build` e la fase a `REPLAYED_PHASES`) oppure in una corsa golden propria, con un test gemello del secondo controllo.

**Contratti dati e ledger**

- `schemas.py` carica gli schemi JSON di `templates/asis/` (`claim`, `evidence`, `landscape`, `manifest`, `phase`, `discovery-items`) e valida un documento (`validate_document`).
- `spans.py` normalizza il testo (UTF-8 senza BOM, fine riga LF), calcola l'hash di uno span e l'id di un fatto, che deriva dall'ancoraggio `source_file` + `locator` + `span_sha256`.
- `ledger.py` legge `claims.jsonl` e proietta l'ultima revisione di ogni claim; controlla che le revisioni vadano solo in avanti.
- `rules.py` è la validazione fra file di un progetto as-is (`check_project`): ogni claim cita solo fatti di `evidence.ndjson`, ogni fatto è ancorato a uno span che esiste e ha l'hash registrato, manifest e landscape sono coerenti. Un errore atteso diventa una violazione, non un'eccezione.
- `writer.py` è l'unico scrittore del ledger (principio 1): `write_proposals` / `load_proposals`, `apply_proposals`, i pezzi per costruire una proposta (`make_fact`, `next_claim_id`, `revise`) e `refresh_manifest`.
- `config.py` legge le chiavi piatte di `.sdlc-local.json` che il pacchetto usa (cartella dei checkout, peso della criticità, prezzi dei token, lingua), ognuna con il suo default e un errore che nomina la chiave.

**Lettura del codice**

- `repos.py` dà accesso in sola lettura al codice dei repo al commit pin: `RepoSnapshot` legge dagli oggetti git, mai dall'albero di lavoro, e non scrive nei checkout (il clone lo fa la skill). Un clone shallow è rifiutato.
- `lexing.py` maschera commenti e letterali (stessa lunghezza, stessi a capo), base di ogni estrattore.
- `java.py` è il parser Java del motore `regex`: tipi, metodi e campi di un file, con righe esatte.
- `inventory.py` costruisce l'inventario della fase 1: una riga per file del perimetro (linguaggio, ruolo, modulo, LOC, complessità, churn a 90 giorni).
- `importgraph.py` costruisce il grafo grezzo della fase 1: un nodo `file` per riga d'inventario e archi `IMPORTS` con `confidence`.

**Fase 0, discovery**

La skill è `skills/sdlc-asis-discovery/SKILL.md`; la guida alla conduzione dell'intervista è `templates/asis/discovery/conduzione.md`. Nessun modulo fa rete né chiama un modello.

- `discovery_landscape.py` rende `landscape.yaml` come **proiezione dei claim** `topic: perimeter` (`project_landscape`, e `dump_landscape` con un emettitore scritto a mano, quindi byte stabili) e ha la regola `LANDSCAPE_STALE` (`stale_reason`): il landscape deve essere il render dei claim. `apply` non confronta quella regola prima e dopo (`writer.RENDERED_AFTER_APPLY`), perché il renderer la rigenera subito dopo.
- `discovery_questionnaire.py` genera il questionario del nucleo comune (un file per batch, esiti `pending`), ne scrive gli esiti e produce gli item dei gap. Il banco delle domande è `templates/asis/discovery/questions.json`.
- `discovery_transcript.py` scrive la trascrizione di un'intervista: si appende soltanto, con domanda e risposta redatte, e la riga citata da un fatto non cambia mai.
- `discovery_answers.py` rende e legge il modulo di perimetro (blocco 1): `parse_form`, le risposte canoniche `answers-<batch>.md` e gli item di perimetro. Un DOCX compilato lo legge con `docx_text.py`.
- `docx_text.py` legge un `.docx` con la sola libreria standard (`docx_blocks`: titoli, paragrafi e tabelle in ordine di lettura), con limiti di dimensione. Limite noto: legge solo i `w:t` dei run diretti di un paragrafo, quindi non vede, e non lo segnala, il testo di caselle di testo, `mc:AlternateContent` e ruby; le cancellazioni tracciate le scarta di proposito. È autonomo e riusabile: è disponibile alle altre fasi, non è richiesto da nessuna (contratti §5).
- `discovery_sources.py` salva i documenti legacy e le autorizzazioni (il testo redatto, mai l'originale) e normalizza il censimento da un export; la rete la fa solo la skill.
- `discovery_propose.py` trasforma i file di item (`as-is/.work/discovery/items-*.json`, schema `discovery-items`) in proposte: è l'unico modo in cui la fase 0 arriva al ledger, poi `apply`.
- `discovery_conflicts.py` calcola le coppie candidate di un `conflict_group` (`conflict_candidates`); `discovery_propose.py` lo riesporta.
- `discovery_render.py` rende `assessment.md`, `assessment.en.md` e `risks.md`; `render_discovery` è il renderer che dopo ogni `apply` della fase riscrive anche `landscape.yaml` e rinfresca il manifest.

**Fase 1, scan**

- `scan.py` implementa `scan`, `repos` e `select`: legge l'intero perimetro ai pin, scrive inventario, strato `scan`, misure per repo, `slice-plan.md` e le proposte di verdetto sul churn. Calcola tutto in memoria e scrive solo alla fine, quindi un rifiuto lascia `as-is/` com'era.
- `slices.py` calcola metriche delle slice, ranking A (misurato) e B (con la criticità dichiarata), verdetti proposti e stima dei costi. Sono funzioni pure in aritmetica esatta (`Fraction`, mai float).
- `render_slices.py` rende `as-is/slice-plan.md`, il documento che la persona legge al gate della fase 1.

**Fase 3, backend**

- `backend.py` è il nucleo deterministico: legge ogni file Java di un repo al pin e scrive `symbols.jsonl`, lo strato `backend` del grafo e il report di estrazione.
- `backend_calls.py` risolve i punti di chiamata di un metodo, su un indice dei tipi del repo, a livelli: da `Type.m()` e `new T()` (`1.0`) fino al solo nome e arità (`0.6`) e ai candidati multipli (`0.2`).
- `backend_sql.py` legge l'SQL dentro i letterali Java: tabelle lette e scritte, routine chiamate.
- `backend_reflection.py` raccoglie le prove di riflessione (`Class.forName`, menzioni di un tipo nei file non Java) per i candidati di codice morto.
- `backend_jobs.py` trova i confini di transazione e i job schedulati (crontab).
- `backend_dead.py` produce i candidati di codice morto con le colonne di evidenza; la decisione resta umana.

**Grafo**

- `graph.py` definisce `Node` ed `Edge`, gli insiemi chiusi (`NODE_KINDS`, `EDGE_RELS`, `CONFIDENCES`, `LAYER_ORDER`) e le funzioni di lettura e scrittura degli strati: `write_layer`, `read_layer`, `merge_layers`, `dangling_targets`.

**Verso il modello**

- `egress.py` è il filtro del principio 2: `redact`, `findings` e `build_payload`. È della corsia A (contratti §6): una modifica è un commit `core:`.
- `bridge.py` è il ponte LLM della fase 3: `prepare` costruisce i payload filtrati e gli argomenti del workflow, `ingest` verifica ogni citazione del risultato e scrive le proposte, `render_rules` rende `be/rules.jsonl` dopo `apply`.
- `bridge_common.py` è la parte del ponte che non dipende dalla fase, parametrizzata da un `PhaseBridge` immutabile: le **primitive** (`read_args`, `check_citation`, `CitedSources`, `log_cost`) servono a ogni metà LLM. `ingest_document` no: è il percorso **a forma di regola**, legge solo `rules` (given/when/then) e `verdicts` e crea sempre claim `design-recovery`, `inferred`, con `scope {repos, modules}`. Le metà LLM che nominano stati o capability, classificano interfacce o scrivono frasi EARS (04b, 04d e, se ne ha una, 04e) riusano le primitive e scrivono il proprio `<fase>-ingest` con un proprio costruttore di claim. Attenzione: `bridge.render_rules` raccoglie **ogni** claim `design-recovery` con `behavior.given` dell'intero ledger e li scrive in `be/rules.jsonl`; una seconda fase che usa `ingest_document` aggiunge prima un filtro per fase (commit `core:` della corsia A). Le chiavi di `args.json` che `ingest_document` legge, e il resto, sono nei contratti §5. `bridge.py` è il consumatore di riferimento e costruisce il proprio `PhaseBridge`. Le fasi 2, 4, 5, 6 e 7 si appoggiano qui per le loro metà LLM (04b, 04d e 04e, se ha una metà LLM, sono della corsia B).

**Misura**

- `golden.py` confronta le regole estratte dal modello con le trappole piantate nel demo (`expected/traps.yaml`): una regola che non corrisponde a nessuna trappola è «non elencata», non un falso positivo.

### Fuori dal pacchetto

- `scripts/new-asis-skill.py <fase>` è il generatore dello scheletro di una fase (§4). `scripts/inject-asis-common.py` inietta in ogni `SKILL.md` il blocco condiviso «Contesto as-is».
- `templates/asis/` contiene gli schemi, `phases/<fase>.json` (i contratti di fase), `skill-stub.md` (lo stampo della `SKILL.md` generata) e `discovery/` (`questions.json`, il banco delle domande della fase 0, e `conduzione.md`, la guida alla conduzione dell'intervista).
- `workflows/` contiene gli script del Workflow tool; oggi `sdlc-asis-backend-rules.js` è quello della metà LLM della fase 3.
- `examples/ordini-fatturazione-brownfield/` è il codebase demo: `build_demo.py` costruisce i due repo che le skill vedono, `regen_golden.py` rigenera `phase1/` e `phase3/` e `regen_golden_discovery.py` rigenera `phase0/` (con gli ingressi scritti a mano in `phase0-input/`, che non si rigenerano mai), `expected/golden/` li contiene (`phase0/`, `phase1/`, `phase3/` deterministici, `phase3-llm/` insieme candidato del modello), `expected/traps.yaml` elenca le trappole. Il README del demo spiega le regole d'uso.
- I test stanno in `scripts/tests/`. In `sdlc_asis/` quelli unitari del pacchetto (un `test_asis_<area>.py` per area). In `context/` quelli della fase: struttura delle skill, contratti di fase, demo, golden, workflow, generatore, con le fixture condivise in `conftest.py` e gli helper in `ctx_helpers.py`.
- Il **ledger dopo la fase 3** si ottiene rigiocando il pilota del 2026-12-22. `scripts/tests/context/post_phase3.py` ha `build(out_dir)`, che esegue `regen_golden.run_pipeline`, `backend-prepare`, `backend-ingest` sul risultato del workflow salvato in `examples/ordini-fatturazione-brownfield/expected/golden/phase3-llm/workflow-result.json` e `apply --proposals as-is/.work/backend/proposals.json --accept all`, e restituisce la radice `of-specs` del progetto; `replay_counts(of_specs)` dice quante regole sono nate, quanti verdetti ci sono e quante citazioni sono state rifiutate. Il fixture di sessione `post_phase3_project`, in `scripts/tests/context/conftest.py`, esegue il replay **una volta per sessione**. Nessuna regola è scritta a mano. `test_ctx_post_phase3.py` fissa i conteggi (100 regole create, 2 verdetti, 2 citazioni rifiutate): se un cambio al filtro egress o al ponte ne fa perdere una, il test fallisce con i numeri nuovi. È l'ingresso dei piani 04d, 04e e 05. Il progetto restituito è condiviso da tutti i test della sessione: trattalo come sola lettura e copialo prima di scriverci. I test che lo usano stanno in `scripts/tests/context/` (un fixture di `context/conftest.py` non si vede dai test sotto `scripts/tests/sdlc_asis/`).

## 3. Il processo

**Un piano per volta, con superpowers.**

1. **`superpowers:writing-plans`** produce il piano in `docs/superpowers/plans/<data>-context-<piano>-<nome>.md` (dalla radice del repo), sullo stampo dei piani [01](plans/2026-12-19-context-01-base.md), [02](plans/2026-12-21-context-02-pilota.md) e [02b](plans/2026-12-22-context-02b-preludio-parallelo.md): obiettivo, architettura, Global Constraints, decisioni di piano numerate, punti di attenzione per la revisione, task in TDD con `Files`, `Interfaces` e passi. Un piano cita nomi, campi e firme che il precedente ha già fissato: si scrive **quando le sue dipendenze sono chiuse** (colonna «Dipende da» dell'indice).
   - **Numerazione.** Da piano 03 in poi decisioni e ruling si qualificano con il piano: `DP<piano>-<n>` e `R<piano>-<n>` (`DP04d-1`, `R04d-3`; il piano 03 usa `DP03-1`). I numeri esistenti (`DP1`-`DP28`, gli `R` già coniati) non cambiano; una citazione di un altro piano lo nomina quando è ambigua («DP26 del piano 02b»). È il ruling R87, scritto nei contratti §8.
2. **`superpowers:subagent-driven-development`** lo esegue: un sottoagente per task, implementazione e revisione con `model: sonnet` (preferenza di Davide, per velocità e contenimento della spesa), revisione finale compresa, **un solo implementatore alla volta**. Prima i test che falliscono, poi l'implementazione, poi la suite completa verde.
3. **Il registro** di un piano è `.superpowers/sdd/<piano>/progress.md`: stato di ogni task, commit, decisioni prese in corsa, rilievi della revisione. È una cartella locale e non è versionata: ogni corsia tiene il proprio. Ciò che un ruling decide e vincola i piani seguenti non può restare solo lì: va nell'[estratto delle decisioni vincolanti](context-decisioni-vincolanti.md), nello stesso commit, nella sezione del tuo piano: ogni corsia tocca solo la sezione del proprio piano (contratti §6).
4. **Ogni task chiude con la suite completa verde** dalla radice del plugin e con **un commit** che contiene solo i file del task (`git add <percorsi>`, mai `git add -A`: il repo ha molti file non tracciati che non sono tuoi). Messaggio `<tipo>(<ambito>): <descrizione>` (tipi `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `perf`, `ci`), chiuso dalla riga `Co-Authored-By: Claude <noreply@anthropic.com>`.

**Le regole di ogni piano.** I Global Constraints dei piani 01, 02 e 02b mescolano regole generali e vincoli del solo piano che li scrive (per esempio, il vincolo di «zero cambi di comportamento» del 02b valeva per il suo refactor). Le generali sono le sei qui sotto. Le **decisioni** (`DP<n>`) stanno nelle tabelle dei piani; i **ruling** del controllore (`R<n>`: punti che un piano lasciava aperti, sciolti durante l'esecuzione) stanno nell'[estratto delle decisioni vincolanti](context-decisioni-vincolanti.md), perché i registri originali sono locali. Leggilo prima di scrivere il primo piano, copia nei Global Constraints del tuo piano solo ciò che vale in generale, e cita il numero quando applichi una regola.

- gli schemi sono draft-07 senza `$ref`, `definitions` né `oneOf`; i pattern ancorati finiscono con `$(?!\n)` e le cifre sono `[0-9]`, mai `\d` (R13);
- le uscite sono deterministiche byte per byte: UTF-8 senza BOM, fine riga LF, hash su testo normalizzato;
- il codice si legge solo da `RepoSnapshot`;
- nessun file oltre le 800 righe fra quelli che un task tocca; una `SKILL.md` di fase resta sotto le 400 righe (lo verifica un test);
- una `SKILL.md` di fase ha le sette sezioni fisse e le quattro regole fondamentali: lo scheletro generato (§4) le ha già, e un test strutturale le controlla;
- i comandi esistenti conservano il testo di `--help`, i messaggi, i codici d'uscita e i golden, **salvo che il piano dichiari un cambio**. L'elenco dei sottocomandi invece cresce a ogni `cli_<nome>.py` nuovo, ed è previsto; l'unico cambio di golden già previsto è il retrofit di frontiera e conteggio degli archi sulle fasi 1 e 3, nel piano 05 (contratti §4). «Zero cambi di comportamento» era il vincolo del 02b, non una regola degli altri piani.

## 4. Le corsie

Le regole delle due corsie stanno nel [documento dei contratti](specs/2026-12-22-context-contratti.md), vincolante per i piani 03, 04a-e, 05, 06 e 07. Per trovare il punto giusto:

| Se devi… | Leggi |
|---|---|
| dare un id a un nodo, scrivere un arco, scegliere la `confidence` | §1, §2 |
| sapere che cosa attraversa `impact` | §3 |
| scrivere la frontiera e il conteggio degli archi nel report | §4 |
| aggiungere un sottocomando, scegliere nomi e cartelle, costruire una metà LLM | §5 |
| toccare un file che non è della tua corsia | §6 |
| sapere quale fase giudica un claim | §7 |
| atterrare, fare il push, numerare decisioni e ruling | §8 |
| scrivere golden, righe di `REVIEW.md`, il README del demo | §9 |

Cinque cose, in breve, perché si usano dal primo giorno:

- **Il primo commit di ogni piano che costruisce una fase è lo scheletro.** Per i piani 03 e 04a-e: `python scripts/new-asis-skill.py <fase>` dalla radice del plugin. Scrive `skills/sdlc-asis-<fase>/SKILL.md` (conforme ai test strutturali, lancia solo `validate`), `templates/asis/phases/<fase>.json` e `scripts/sdlc_asis/cli_<fase>.py` (un `register` che non registra niente), poi lancia `inject-asis-common.py` senza `--replace`. Rifiuta senza scrivere nulla se uno dei tre file esiste già. Il commit si fa con la suite verde, e da lì il piano riempie i tre file senza toccare nessun file comune. I piani 05 e 06 non costruiscono una fase e non hanno scheletro (contratti §8).
- **Proprietà dei file.** Un file è della corsia del piano che lo crea; ciò che nessun piano crea e i contratti non elencano è della A. Una modifica a un file dell'altra corsia è un **commit a sé**, con soggetto che comincia per `core:`, il consenso dell'altra corsia *prima* di atterrare e una riga `Consenso: <chi>, <data>` nel corpo (contratti §6). Per la B i punti prevedibili sono `bridge_common.py`, `regen_golden.py`, `scripts/tests/context/conftest.py` e `ctx_helpers.py`: chiedi presto.
- **Atterraggio.** Branch brevi `ctx/b-<piano>-<n>`; rebase su `feat/context-phase` aggiornato, suite completa verde dalla radice del plugin, `git merge --ff-only`, push; almeno due volte al giorno, perché due corsie che non atterrano divergono (contratti §8). Il push è uno dei punti che i contratti segnano «da confermare con Davide»: chiedi prima del primo.
- **Numerazione.** Decisioni e ruling del tuo piano si numerano `DP<piano>-<n>` e `R<piano>-<n>` (§3, R87): le due corsie non coniano mai lo stesso numero.
- **Un punto dei contratti che scopri sbagliato non si aggira in silenzio.** Si cambia il documento, in un commit `docs(context):`, con il consenso scritto dell'altra corsia, *prima* di scriverlo nel codice.

## 5. Cosa non fare mai

- **Lanciare qualcosa con `python -I`**: né i test, né `sdlc-asis.py`, né gli script del plugin. L'isolated mode nasconde i pacchetti utente, dove sta PyYAML, e l'interprete locale ignora già `PYTHONPATH`. I test di CLI lanciano `[sys.executable, LAUNCHER, ...]` da una cartella temporanea, con `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` tolti dall'ambiente (`ctx_helpers.clean_env`). Una cosa può confonderti: le righe d'uso in testa a `inject-asis-common.py` mostrano ancora `python -I`. Quello script usa solo la libreria standard e la cosa è tollerata, ma tu lanciane le opzioni senza `-I`; correggere quelle righe è un commit della corsia A.
- **Scrivere nei checkout** (dove sono clonati i repo di codice: `as-is/.checkouts/` per default) **o nel demo.** Sotto `examples/ordini-fatturazione-brownfield/`, `code/` e `specs/` sono congelati: le skill vedono solo la copia che costruisce `build_demo.py`. E `expected/` non si dà mai a una skill, o la prova non misura più nulla.
- **Lanciare** `dualize-paths.py`, `inject-orchestration.py --replace` o `sync-installed.sh --apply`: scrivono fuori dal repo o fanno regredire le skill. `inject-asis-common.py` si lancia solo **senza** `--replace` (con `--check` è sola lettura).
- **Toccare `solaria-agents/` e gli schemi del contratto AFU** (`templates/afu-manifest.schema.json`, `solaria-agents/contract/`). Sono di un altro team: l'estensione del contratto AFU è fuori da questa finestra (indice dei piani, «Fuori da questa finestra»).
- **Modificare a mano ciò che è un render o un golden:** `claims.jsonl`, `evidence.ndjson`, `graph/nodes.csv`, `graph/edges.csv`, i file sotto `expected/golden/` (tranne `REVIEW.md`, di cui ogni piano aggiunge a mano le proprie righe: contratti §9). I golden si rigenerano con lo script del piano e si rileggono a mano. Segnare `reviewed` una riga di `REVIEW.md` spetta solo a Davide (contratti §9).
- **Scrivere nomi di clienti o percorsi assoluti in un file versionato.** Spec, piani e questi documenti arrivano su un repo pubblico (§6): il codice è identico e i documenti hanno i nomi resi generici, quindi il modo sicuro è non scriverli.
- **Usare `git add -A`**, o fare il push di `claude-flow`: la replica e il suo push sono della corsia A, su conferma di Davide (§6).

## 6. `claude-flow`

`claude-flow` è il repo pubblico gemello del marketplace: lo stesso plugin, ma con la radice del plugin che è la radice del repo. **Il collega della corsia B non ci lavora** e non ha accesso. Dopo ogni atterraggio la **corsia A** replica su `claude-flow` i commit nuovi, **uno alla volta e nell'ordine di atterraggio** (`git rev-list --reverse <prima>..<dopo>`, con `mirror_commit.sh`), riporta a mano le righe di `workflows/README.md` (compresi i workflow della corsia B) e fa il push di `claude-flow` su conferma di Davide (contratti §8).

Per la B ne seguono tre cose:

- ogni commit si deve poter replicare **tale e quale**: nessun percorso assoluto, e i test calcolano i path dalla radice del plugin;
- un commit per task, ciascuno con la suite verde, perché viene replicato da solo e in ordine;
- i test che leggono `solaria-agents/` si saltano quando la cartella manca (in `claude-flow` non c'è).

## 7. Da dove cominciare (corsia B)

1. **Setup** (§1) e la prima prova: suite verde e `sdlc-asis.py --help`.
2. **Leggi**, in quest'ordine: questa guida; il [documento dei contratti](specs/2026-12-22-context-contratti.md) per intero; l'[estratto delle decisioni vincolanti](context-decisioni-vincolanti.md); la [spec](specs/2026-09-15-brownfield-asis-design.md) (§3, §4.1 con i sette invarianti, §4.2 e le sezioni delle tue fasi).
3. **Guarda lo stampo.** Il pilota è il modello di ogni fase: `skills/sdlc-asis-scan/SKILL.md` e `skills/sdlc-asis-backend/SKILL.md`, `scripts/sdlc_asis/cli_backend.py`, il README del demo e le cartelle `expected/golden/phase1/` e `phase3/`, che mostrano che cosa scrive una fase. Le fasi con una **metà LLM** (04b e 04d, e 04e se ne ha una: sono tutte tue) copiano in più:
   - `workflows/sdlc-asis-backend-rules.js`, lo script del Workflow tool, con `scripts/workflow-harness.mjs` e `scripts/tests/context/test_ctx_workflows.py`, che lo provano senza lanciare agenti veri;
   - `templates/asis/phases/backend.json`, un contratto con `entry` ed `exit` completi: i piani 04-06 lo prendono a precedente;
   - `scripts/sdlc_asis/bridge.py` e `scripts/sdlc_asis/bridge_common.py`: la parte di fase e la parte comune del ponte. Leggi prima il paragrafo di `bridge_common` in §2: `ingest_document` è a forma di regola, e le tue metà LLM riusano le primitive con un proprio costruttore di claim (contratti §5).
4. **Il tuo ordine** è 04d, 04e, 04b, 06, un piano per volta. Il piano **04d** si può scrivere subito: dipende dal piano 02b (registro dei sottocomandi, generatore dello scheletro, ledger dopo la fase 3), che c'è già, e le due corsie usano lo stesso fixture `post_phase3_project`; 04d e 04e partono da lì. Il piano **06** dipende dal 05, che è della corsia A: si scrive quando il 05 è chiuso.
   - **Input che un'altra corsia ancora non ha scritto.** 04d legge `as-is/db/relations.accepted.yaml` (lo fissa 04a) e 04d e 04e leggono `as-is/int/file-interfaces.csv` (lo fissa 04c): contratti §2 e §5. Prendi i campi da quel piano, oppure concordali con la corsia A con una modifica `docs(context)` ai contratti: non inventarli.
5. **Il primo commit** del tuo primo piano è lo scheletro (`python scripts/new-asis-skill.py capabilities`, §4).
