---
name: sdlc-asis-discovery
description: Fase 0 as-is della mappa del codice esistente (brownfield) - raccolta guidata del perimetro e del modello mentale prima di ogni misura - questionario di perimetro (blocco 1), intervista alla cieca con trascrizione redatta e incrementale (blocco 2), documentazione legacy (gradino ②) o censimento da fonti esterne (gradino ③, con banner COPERTURA RIDOTTA), conflitti fra dichiarazioni, gate delle proposte e gate del perimetro. Non blocca mai - senza interlocutore degrada e ciò che non si raccoglie diventa un gap. Usa questa skill SOLO quando l'utente scrive `/sdlc-asis-discovery` o dice "fase 0 as-is", "discovery as-is", "intervista as-is", "perimetro as-is"; normalmente la invoca `sdlc-conductor`, non l'utente.
---

# SDLC As-is Discovery — fase 0 (perimetro, interviste, degrado)

Raccoglie ciò che nel codice non c'è: **dove guardare** (repo, database, interfacce, batch, accessi, cosa è fuori perimetro) e **cosa conta** (il cuore del sistema, ciò che non si tocca, i rischi, la storia). Gira **prima** di ogni misura. Una dichiarazione qui è un'ipotesi ancorata e falsificabile, non un fatto: le fasi 1-7 la confermeranno o la smentiranno.

> **Il passo LLM sei tu, in conversazione con una persona.** `sdlc-asis.py` scrive i file, redige, ancora e valida; tu conduci l'intervista, estrai gli item e raccogli le decisioni umane. Copione, forma dei file di item e degli esiti, comandi `pandoc` e chiamata `gh` stanno in `${CLAUDE_PLUGIN_ROOT}/templates/asis/discovery/conduzione.md`: **leggilo per intero prima del passo 3**.

---

## Risoluzione Path

Come nelle altre skill SDLC:

1. **Profilo:** risolvi `SDLC_CFG` cercando `.sdlc-local.json` (fallback `.br-local.json`) in cwd e nelle sottocartelle (maxdepth 2). Su più progetti distinti (`MULTI`) chiedi all'utente con `AskUserQuestion`.
2. **Radice del progetto:** `CTX_ROOT` = `project_repo` (o `profiles_repo/profilo` in modalità legacy). È la `project_root` di ogni comando `sdlc-asis.py`.
3. **Lingua:** l'interazione, i questionari e `assessment.md` seguono `interaction_language` (`it`|`en`); i render la leggono **solo** da `<radice del progetto>/.sdlc-local.json` (mai da un `SDLC_CFG` altrove: un valore diverso da `it`|`en` fa rifiutare il render, nominando la chiave). I documenti generati dal pacchetto (messaggi, `decisions.md`, `landscape.yaml`, `risks.md`) restano in inglese.
4. **Launcher:** `python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" <comando> "$CTX_ROOT" …`. Mai la modalità isolata di Python: il launcher ha bisogno del proprio `sys.path`.

---

## Contesto as-is

<!-- Generato da scripts/inject-asis-common.py: non modificarlo a mano, riesegui lo script con --replace. -->

La mappa as-is (fase CONTEXT, solo brownfield) vive accanto ai piani, nella cartella `as-is/`. I path valgono in entrambe le modalità. Se la mappa non esiste, la skill procede esattamente come prima: nessun errore, nessuna cartella creata.

```bash
CTX_CFG="${SDLC_CFG:-}"
[ -z "$CTX_CFG" ] && { [ -f .sdlc-local.json ] && CTX_CFG=.sdlc-local.json || CTX_CFG=.br-local.json; }
CTX_ROOT=$(grep -oP '"project_repo"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null)
if [ -z "$CTX_ROOT" ] && grep -q '"profiles_repo"' "$CTX_CFG" 2>/dev/null; then
  CTX_ROOT="$(grep -oP '"profiles_repo"\s*:\s*"\K[^"]+' "$CTX_CFG")/$(grep -oP '"profilo"\s*:\s*"\K[^"]+' "$CTX_CFG")"
fi
ASIS_PATH="$CTX_ROOT/as-is"                          # mappa as-is (tech-owned)
LANDSCAPE_PATH="$ASIS_PATH/discovery/landscape.yaml" # perimetro dichiarato (fase 0)
ASIS_MANIFEST="$ASIS_PATH/manifest.json"             # freschezza e rinvio a discovery{}
REFS_PATH="$CTX_ROOT/references"                     # estratti curati: codice gold-standard, template
if [ -n "$CTX_ROOT" ] && [ -f "$ASIS_MANIFEST" ]; then ASIS_PRESENT=yes; else ASIS_PRESENT=no; fi
echo "ASIS_PRESENT=$ASIS_PRESENT"
```

Se `ASIS_PRESENT=yes`, da `$ASIS_MANIFEST` leggi solo `repos[].commit_pin` e il blocco `discovery` (`discovery_mode`, `unverified_declared`): bastano per sapere se la mappa c'è e quanto vale. Apri `$LANDSCAPE_PATH` solo quando un passo della skill lo chiede esplicitamente.

---

## Modalità di orchestrazione

nessuna: fase interattiva, la conduce il loop principale. Non si risolve `classic|deep` e non si lancia nessun Workflow o sottoagente: un'intervista è una conversazione con una persona e la domanda N+1 dipende dalla risposta N. Per questo la fase **non si concatena**: si ferma a ogni attesa dell'umano e riparte da ciò che sta su disco.

---

## Prerequisiti

- `CTX_ROOT` risolto, con il suo `.sdlc-local.json`. **Non** condizionare nulla a `ASIS_PRESENT`: al primo giro `as-is/` non esiste. Attenzione al contrario: un `apply` che accetta solo item senza perimetro (per esempio solo gap o dichiarazioni) lascia un `manifest.json` **senza il blocco `discovery`**, e per tutte le altre skill `ASIS_PRESENT=yes` senza che esista un perimetro (un primo `apply` totalmente respinto, su un progetto nuovo, non scrive nessun manifest). Per questo i passi mettono prima il perimetro (blocco 1, o il gradino ② o ③) e solo dopo un `apply`.
- Nessun file di `entry`: al primo giro non serve nulla. I batch chiusi sono immutabili: un giro nuovo (follow-up, delta di perimetro) è un batch nuovo (`B02`, `P02`).
- Facoltativi: `pandoc` per i DOCX (senza, il canale si riduce al Markdown e lo dichiari); `gh` e un token read-only, solo per il gradino ③.
- Un interlocutore (gradino ①), oppure documentazione (②), oppure nessuno dei due (③): il passo 1 lo chiede. La fase non si ferma mai per mancanza di interlocutori.

---

## Passi

Esegui i passi nell'ordine. Ogni comando termina con exit 0 (ok), 1 (rifiutato) o 2 (ambiente/argomenti): su 1 e 2 **fermati**, riporta il messaggio `error:` così com'è e non ritentare in silenzio. Il gradino ① esegue i passi 2-4, il ② il 5, il ③ il 6; i passi 7-10 valgono per tutti.

**1. Scelta del gradino.** Chiedi con `AskUserQuestion`: **①** c'è un interlocutore (intervista, più il questionario di perimetro) · **②** non c'è nessuno ma c'è documentazione (wiki, vecchi BR, runbook) · **③** né l'uno né l'altra (sistema orfano, autore in pensione). Spiega la conseguenza: ① dà dichiarazioni con confidenza dichiarata (fino a 0.9); ② ingerisce documenti già vecchi con confidenza 0.3; ③ censisce da fonti esterne al codice, il blocco 2 si salta, e il banner **COPERTURA RIDOTTA** compare in testa all'assessment. Se `ASIS_PRESENT=yes` ed esiste già il blocco `discovery`, è un giro successivo: dillo.

**2. Regola dell'intervista alla cieca.** La fase 0 non mostra all'intervistato alcun dato misurato: **mai mostrare all'intervistato** `inventory.jsonl`, `slice-plan.md`, ranking, metriche (nemmeno a voce). Il criterio è ciò che gli è stato mostrato, non ciò che esiste su disco: se ha già visto dati misurati, all'apertura passi `--contaminated` con le aree viste, o `"*"` per tutto (sempre fra doppi apici: un asterisco nudo lo espande la shell). L'elenco si fissa all'apertura e non cambia; un claim nato in un'area contaminata resta nel ledger ma esce dal calcolo della divergenza. Il blocco 1 di perimetro non è mai contaminato: è fattuale. All'apertura di ogni sessione avverti l'intervistato (testo in `conduzione.md`): **niente dati personali di clienti finali né segreti a voce**. La redazione ripulisce ciò che si committa, non ciò che hai già letto in chat.

**3. Blocco 1: il questionario di perimetro.** Fattuale e asincrono: il cliente deve andare a cercare le risposte.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-questionnaire "$CTX_ROOT" --batch P01 --block perimeter --date <YYYY-MM-DD> --to "<destinatari>"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-source "$CTX_ROOT" --kind authorization --slug <slug> --title "<titolo>" --date <YYYY-MM-DD> --file <autorizzazione.txt>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-answers "$CTX_ROOT" --batch P01 --md <questionario-compilato.md> --role <ruolo> --name "<nome>" --date <YYYY-MM-DD>
```

Il batch di un questionario di perimetro inizia per `P`. Se c'è `pandoc` produci il DOCX come in `conduzione.md` (punto 7) e consegna quello; altrimenti dichiara che il canale si riduce al Markdown. Avverti chi compila che le colonne di testo libero (`url`, `language`, `owner`, `blocker`, `reason`, `engine`, `env`, `kind`, `protocol`, `counterparty`, `scheduler`, `declared_cadence`, `risposta`) **non sono redatte**: niente dati personali né segreti lì dentro, e l'`url` di un repo senza credenziali, query né frammento (attenzione all'output di `git remote -v`). `discovery-answers` **rifiuta**, non ripulisce, il modulo con una cella che contiene email, IBAN, codice fiscale, carta o un segreto: nomina sezione, riga e colonna e mai il valore; un numero che sembra un telefono passa. Ogni asset `granted` richiede una riga di autorizzazione: salva l'email o il verbale con `discovery-source --kind authorization` (prima di ricevere il questionario compilato), apri il file salvato, trova la riga della frase che concede l'accesso e passa al referente il riferimento `<slug>#L<n>` (`conduzione.md`, punto 7). Al ritorno del questionario lancia `discovery-answers` (`--docx <file>` per il Word compilato); se rifiuta, riporta la sezione, la riga e la colonna che nomina, il cliente corregge e si rilancia (nessun file era stato scritto). Le risposte alle `domande` del questionario non diventano claim: riprendile in intervista. Una **correzione di perimetro** (commit pin, owner, accesso) richiede una **nuova riga d'ancora**: un nuovo batch `P02`, o una nuova riga di trascrizione; una ri-estrazione dalla stessa riga è saltata come già nel ledger.

**4. Blocco 2: questionario e sessione.** Sincrono e adattivo. Genera il questionario del nucleo comune, con l'appendice dei ruoli che intervisti:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-questionnaire "$CTX_ROOT" --batch B01 --block core --date <YYYY-MM-DD> --to "<destinatari>" --roles <architect,tech-lead,sme,operations>
```

**Committalo prima della sessione**: esegui qui il blocco di commit del passo 10, con messaggio `docs(as-is): questionario <B> inviato` (conferma esplicita; git ne tiene l'hash). Poi apri la sessione (aggiungi `--contaminated <aree>`, o `--contaminated "*"` per tutto, se l'intervistato ha visto dati misurati, passo 2; il comando stampa l'id, annotalo; segna l'ora con `date +%s`) e per **ogni domanda**:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-open "$CTX_ROOT" --role <ruolo> --name "<nome>" --date <YYYY-MM-DD>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-append "$CTX_ROOT" --session <sessione> --question-file "$CTX_ROOT/as-is/.work/discovery/turno-<n>-domanda.txt" --answer-file "$CTX_ROOT/as-is/.work/discovery/turno-<n>-risposta.txt"
```

- **Il testo che scrivi tu è controllato.** `discovery-propose` rifiuta, senza ripetere il testo, un item il cui `statement`, `quote` o campo di testo dell'asset contiene email, IBAN, codice fiscale, carta o un segreto: riscrivilo guardando la riga della trascrizione, senza il dato.
- **Il testo del turno si scrive con il tool Write** in due file sotto `$CTX_ROOT/as-is/.work/discovery/` (percorso assoluto) e si passa con `--question-file`/`--answer-file` (oppure un heredoc con apici, `<<'EOF'`, verso quel file). Mai il testo dell'intervistato in un argomento fra doppi apici: la shell lo interpreta.
- La trascrizione è redatta a ogni turno. La redazione è **prudenziale** e può scattare in falso su frasi comuni («password: cambia ogni 90 giorni», un numero che sembra un telefono): si accetta. I segnaposto (`‹EMAIL#1›`) si numerano **per turno**: lo stesso numero in due turni può essere due cose diverse. `statement` e `quote` si scrivono guardando la riga della trascrizione, non la chat.
- Dopo ogni risposta chiedi la confidenza («L'hai visto o te l'hanno detto?») e mappala su `said` (`written`, `read`, `told`, `believe`; tabella in `conduzione.md`, punto 3). La domanda è un turno anch'essa.
- Per **Q-01** e **Q-02** estrai moduli e tabelle (`scope`), proponi la `criticality` 0-3 e **rileggila all'intervistato prima di scrivere l'item** (`conduzione.md`, punto 4). La criticità si chiede **solo in intervista**: un item `criticality` ancorato a qualunque altro file (un questionario di perimetro compilato `answers-<B>.md`, un documento legacy, un censimento) è rifiutato da `discovery-propose`.
- **Dopo ogni risposta** aggiorna `$CTX_ROOT/as-is/.work/discovery/items-<sessione>.json` (forma ed esempi in `conduzione.md`, punto 5): scrittura incrementale, il contesto può perdersi, l'ancora no. L'ancora è il locator `answer` che il comando stampa. Non inventare e non completare a memoria.

A fine intervista chiudi la sessione (nient'altro si appende dopo) e chiudi il questionario con l'esito di **ogni** domanda (`answered`, `asked-no-answer`, `not-asked-no-interlocutor`; formato in `conduzione.md`, punto 6). `discovery-outcomes` scrive anche gli item dei gap; va lanciato prima di ogni `apply` che citi il questionario.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-close "$CTX_ROOT" --session <sessione> --minutes <minuti>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-outcomes "$CTX_ROOT" --batch B01 --outcomes "$CTX_ROOT/as-is/.work/discovery/outcomes-B01.json"
```

**5. Gradino ②: documentazione legacy.** Il comando salva il testo **redatto** sotto `as-is/discovery/sources/<slug>.md` (lo `slug` ha almeno una lettera, l'originale non entra nel repo) e stampa il percorso del `payload`: **leggi solo quel file**, mai l'originale. Se la guardia di egress blocca, la sorgente non viene scritta (resta solo la riga di audit nel log di egress): riporta il conteggio e non aggirarla. La data è quella del documento: finisce in prima pagina in ogni render.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-source "$CTX_ROOT" --kind legacy --slug <slug> --title "<titolo>" --date <YYYY-MM-DD> --file <documento.txt>
```

Gli item si ancorano alle righe del documento salvato e portano una `quote` contenuta in quelle righe (obbligatoria); niente `said`: la confidenza è fissa 0.3. Un documento stantio è proprio ciò che le fasi 1-7 devono falsificare. Il perimetro serve comunque: manda il questionario di perimetro del passo 3 a chi può compilarlo, o scrivi un item `perimeter` ancorato a una riga del documento che nomina repo, database o interfacce.

**6. Gradino ③: censimento da fonti esterne.** Nessuno da intervistare e nessun documento: si censisce attorno al codice, **mai dentro** (la fase 0 non apre i file dei repo). La rete la fai solo tu, in sola lettura, **dopo una conferma esplicita** (`AskUserQuestion`: ⏸ Rete). Le due chiavi `asis_census_org_url` (organizzazione) e `asis_census_token_env` (il **nome** della variabile d'ambiente col token, mai il token) le legge il blocco di `conduzione.md` da `.sdlc-local.json` con `grep -oP`; il pacchetto non le legge. Se mancano, chiedile all'umano; un token non si scrive in nessun file né si stampa, e il blocco non ripete mai il valore di `asis_census_token_env` (se è un token incollato per errore lo rifiuta senza stamparlo). Il blocco fissa da sé `LC_ALL=C.UTF-8` per i suoi `grep -P`; un `CTX_ROOT` vuoto nel blocco «Contesto as-is» può venire da `grep -P` che fallisce con un locale vuoto (Git Bash con `LANG` vuoto): `export LC_ALL=C.UTF-8` e rilancia. Per l'export lancia **il blocco unico del punto 8 di `conduzione.md`**, in una sola chiamata di shell (ogni chiamata è una shell a sé: leggere le chiavi, costruire il percorso e chiamare `gh` non si dividono). Scrive `$CTX_ROOT/as-is/.work/discovery/census-<organizzazione>.json`; poi il censimento, con l'organizzazione come fonte:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-census "$CTX_ROOT" --source <organizzazione> --export "$CTX_ROOT/as-is/.work/discovery/census-<organizzazione>.json" --date <YYYY-MM-DD>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-questionnaire "$CTX_ROOT" --batch B01 --block core --date <YYYY-MM-DD> --to "nessun interlocutore"
```

I repo con un nome che non è un id valido (tipico `.github`) sono saltati e il comando li elenca su stderr: riportali. Il questionario del nucleo si genera comunque. **Prima del comando che segue** scrivi con il tool Write `$CTX_ROOT/as-is/.work/discovery/outcomes-B01.json`: una voce per ogni id di domanda del questionario appena generato (apri `as-is/discovery/questionnaire-B01.md`: `Q-01`…`Q-08`), tutte con `"outcome": "not-asked-no-interlocutor"` (forma in `conduzione.md`, punto 6). Poi:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-outcomes "$CTX_ROOT" --batch B01 --outcomes "$CTX_ROOT/as-is/.work/discovery/outcomes-B01.json"
```

**Ogni** domanda chiude con `not-asked-no-interlocutor`: ciascuna diventa un gap che la fase 7 porterà all'esperto quando qualcuno comparirà. Il perimetro che ne esce ha `owner: unknown` e `access: unknown` ovunque: prima di leggere un repo servono accesso e commit pin, cioè un nuovo giro di perimetro (`P02`) quando c'è un referente. Su un censimento lungo, al gate chiedi per ambiti, non repo per repo.

**7. Conflitti.** Una coppia candidata non è ancora un conflitto: il codice trova solo gli scope che si intersecano con attribuzioni diverse, il giudizio è tuo.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-conflicts "$CTX_ROOT"
```

Stampa un JSON di coppie `{a, b, shared}` (item nuovi per `key`, claim del ledger per id). Per ogni coppia di asserzioni **incompatibili** («chiavi esterne dichiarate» contro «nessuna chiave esterna») scrivi un gruppo `cg#<nome>` con almeno due membri nel file `items-conflitti.json` (`conduzione.md`, punto 5). L'operatore li conferma al gate.

**8. ⏸ Gate delle proposte.** `discovery-propose` legge tutti gli `items-*.json` e scrive `$CTX_ROOT/as-is/.work/discovery/proposals.json`, con una riga per proposta e per item saltato (già nel ledger). Se rifiuta (exit 1), il messaggio nomina file e `key`: correggi l'item e rilancia; un file di proposte vecchio viene rimosso.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-propose "$CTX_ROOT"
```

Mostra le proposte per tipo (perimetro; dichiarazioni con confidenza e citazione; gap; gruppi di conflitto) e chiedi con `AskUserQuestion` quali accettare. **Un gruppo si accetta o si respinge per intero**: passa ad `apply` tutti i membri o nessuno. Dì prima che ciò che non accetti non entra nel ledger: lascia solo la sua riga in `as-is/decisions.md` (quella sì è permanente), ma `discovery-propose` può riproporlo al giro dopo, finché l'item è nei file. Poi applica **solo** le accettate (`--by` è il nome della persona che decide):

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" apply "$CTX_ROOT" --proposals "$CTX_ROOT/as-is/.work/discovery/proposals.json" --by "<chi decide>" --accept <all|none|ID,ID>
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-render "$CTX_ROOT"
```

`--accept all` solo se li accetta tutti; `--accept none` se li respinge tutti: il ledger resta com'è e ogni rifiuto lascia la sua riga in `as-is/decisions.md`. Dopo ogni `apply` di questa fase il render (landscape, assessment, rischi) parte da solo; `discovery-render` serve solo se quel render è fallito (per esempio perché `interaction_language` non è `it`|`en`), dopo averne tolto la causa. Un `apply` che accetta solo item senza perimetro lascia un manifest senza `discovery`, e uno totalmente respinto su un progetto nuovo non scrive nessun manifest: in entrambi i casi non c'è un perimetro, riparti dal passo 3, 5 o 6.

**9. ⏸ Gate del perimetro.** Prima `validate`: **deve stampare `OK`**. Prima del primo `apply` un `validate` con `MISSING_FILE` su landscape e manifest è atteso e non è un errore della fase: un `validate` a inizio corsa non può passare su un progetto nuovo, per questo non è nei passi iniziali. Poi il gate.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" validate "$CTX_ROOT"
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-gate "$CTX_ROOT"
```

`discovery-gate` stampa `OK` (exit 0) o le violazioni (exit 1): un landscape non aggiornato (`LANDSCAPE_STALE`), un insieme di repo che diverge da `asis_repos`, oppure un `asis_repos` assente. **I motivi stanno su stdout** (le violazioni e, se manca o diverge `asis_repos`, la riga esatta `"asis_repos": "<id,id>"` da aggiungere, o il cui valore sostituire): leggi lo stdout per intero, non solo la riga `error:` su stderr (un riepilogo), e riportalo com'è. **Un'eccezione:** se manca `landscape.yaml` lo stdout è vuoto e l'unico motivo è la riga `error:` su stderr; vuol dire che nessun `apply` ha prodotto il perimetro (o `discovery-render` non è andato), torna al passo 8. Se manca `asis_repos`, mostra la riga all'umano, chiedi conferma dell'insieme dei repo con `AskUserQuestion` e solo allora aggiungila a `.sdlc-local.json` **del progetto** (oggetto JSON piatto, che resta valido); rilancia il gate. Se `asis_repos` c'è già e il gate dice `REPO_SET_DIVERGENCE`, chiedi all'umano se è sbagliato il perimetro o `asis_repos`: nel secondo caso **sostituisci** il valore che c'è, nello stesso punto (mai una seconda chiave `asis_repos`); nel primo serve un giro di perimetro (`P02`). Se la riga stampata è `"asis_repos": ""`, o in `as-is/manifest.json` `repos` è vuoto (nessun repo `granted` con un commit pin), **non** far confermare un insieme vuoto e **non** annunciare `sdlc-asis-scan`: prima serve un giro di perimetro (`P02`, accesso e commit pin con un referente), come al passo 6. Senza un gate in `OK` la catena 1-7 non parte.

Poi mostra l'assessment (`as-is/discovery/assessment.md`: `status` e confidenza di ogni claim in prima pagina, il banner **COPERTURA RIDOTTA** se la modalità è `degraded-3`, gruppi di conflitto e gap) e, se c'è `pandoc`, producine il DOCX come in `conduzione.md` (punto 7). Riporta **stima e consuntivo in minuti** dell'intervistato: la stima è `Tempo stimato: N minuti` in testa a `questionnaire-<B>.md`, il consuntivo la riga `<!-- session closed: N min -->` in coda alla trascrizione. Per il blocco 1 chiedi a chi ha compilato quanto ci ha messo.

**10. Commit.** Proponi il commit della **sola** cartella `as-is/` nel `project_repo`, **senza** i checkout (`asis_checkouts_dir` di `.sdlc-local.json`, default `as-is/.checkouts`, quando sta sotto `as-is/`) e senza i file intermedi (`as-is/.work`: item, esiti, proposte, DOCX); mostra `git status` prima e committa solo su conferma. Il push è una conferma separata. Il passo 4 riusa questo blocco con il suo messaggio.

```bash
CHK=$(grep -oP '"asis_checkouts_dir"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null); CHK="${CHK:-as-is/.checkouts}"; CHK="${CHK#./}"; CHK="${CHK%/}"
EXCL=(':(exclude)as-is/.work')
case "$CHK" in as-is/*) EXCL+=(":(exclude)$CHK") ;; esac   # i checkout, se stanno sotto as-is/
git -C "$CTX_ROOT" add -- as-is "${EXCL[@]}"
git -C "$CTX_ROOT" commit -m "docs(as-is): fase 0 - perimetro e modello mentale dichiarati"
```

Chiudi indicando il passo successivo: con il gate del perimetro in `OK` **e** almeno un repo `granted` con un commit pin, `sdlc-asis-scan` (fase 1); senza, un giro di perimetro (`P02`). Se la fase si è fermata a un'attesa dell'umano, di' da dove riprendere.

---

## Gate

| Gate | Quando | Come | Cosa sblocca |
|---|---|---|---|
| ⏸ Proposte | dopo `discovery-propose`, prima di `apply` | `AskUserQuestion` su claim e gruppi (un gruppo per intero) | scrittura nel ledger, solo con `apply --accept` |
| ⏸ Perimetro | dopo `apply` e `discovery-render`, con `validate` in `OK` | `discovery-gate` (motivi su stdout; landscape assente solo su stderr); `AskUserQuestion` per la riga `asis_repos` | condizione d'avvio della catena 1-7: senza landscape valido e `asis_repos` confermato non parte (spec §4.3) |
| ⏸ Rete | prima del `gh api` del gradino ③ | conferma esplicita | l'export del censimento |
| ⏸ Commit | prima della sessione (questionario) e a fine fase | conferma esplicita | commit di `as-is/` |

---

## Regole fondamentali

1. mai leggere i sorgenti del cliente nel passo LLM: solo i payload. In questa fase non apri mai i file dei repo di codice, nemmeno al gradino ③; il testo del cliente che leggi è redatto (la trascrizione, i documenti e le autorizzazioni salvati da `discovery-source`, il `payload` che stampa) oppure controllato e rifiutato se contiene dati personali o segreti, senza redazione (`answers-<B>.md`, le celle libere del questionario di perimetro). I file di item che scrivi tu non sono né l'uno né l'altro: li controlla `discovery-propose`.
2. mai scrivere nei checkout né nei repo di codice. Scrivi solo sotto `as-is/` del `project_repo` (i file di lavoro sotto `as-is/.work/discovery/`) e, dopo conferma, `asis_repos` in `.sdlc-local.json`.
3. il ledger si scrive solo con `apply`. Mai modificare a mano `claims.jsonl`, `evidence.ndjson`, `decisions.md` né una trascrizione già scritta (la scrive solo `discovery-session-*`), mai riscrivere `proposals.json`. I file di item e di esiti sono lavoro tuo, ma dicono solo ciò che è stato detto.
4. nessun dato letto da un DB o da un file di dati entra in un prompt. Se l'intervistato incolla o detta righe di una tabella, record di un cliente o un segreto, non entrano in una domanda né in un item: avvertilo e prosegui.
5. mai mostrare all'intervistato un dato misurato (`inventory.jsonl`, `slice-plan.md`, ranking, metriche): se li ha visti, `--contaminated` all'apertura.
6. il testo di un turno non passa mai in un argomento fra doppi apici: tool Write e `--question-file`/`--answer-file`.
7. ogni decisione umana passa da `AskUserQuestion`; il nome in `--by` è quello della persona che decide, non il tuo.
8. un exit 1 o 2 si riporta com'è e ci si ferma: niente aggiramenti, niente ritentativi automatici, niente `--force`. Il gate in exit 1 si riporta con il suo stdout e con la riga `error:`.
9. la fase non blocca mai: senza interlocutore degrada (② poi ③) e ciò che non si raccoglie diventa un `gap`, mai un'invenzione. Una risposta senza qualifica vale 0.3 e resta tale.
