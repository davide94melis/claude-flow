# Conduzione della fase 0 as-is — copione, item, esiti, DOCX e censimento

Lo legge chi conduce la fase 0 (la skill `sdlc-asis-discovery`) prima del passo 3. Le frasi fra «» sono da dire nella lingua d'interazione (`interaction_language`); qui sono in italiano. I comandi stanno su **una riga ciascuno**, col launcher scritto per esteso: `python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" <comando> "$CTX_ROOT" …`. Ogni blocco `bash` è una chiamata di shell a sé: le variabili `CTX_CFG` e `CTX_ROOT` del blocco «Contesto as-is» della skill vanno definite di nuovo in testa a ciascuna chiamata.

Una dichiarazione è un'ipotesi ancorata e falsificabile, non un fatto: il tuo compito è metterla per iscritto **com'è stata detta**, con la riga che la prova, non migliorarla né completarla.

## 1. Apertura della sessione

Prima di aprire la sessione chiedi, e registra la risposta:

- «Hai già visto report, metriche o classifiche sul codice di questo sistema (churn, complessità, un'analisi di qualcuno)?» Se sì, su quali aree: vanno in `--contaminated` (o `"*"`, fra doppi apici perché un asterisco nudo la shell lo espande, se ha visto tutto). Se no, non si passa niente. L'elenco non cambia dopo l'apertura.
- Il nome e il ruolo (`architect`, `tech-lead`, `sme`, `operations`: è anche l'appendice del questionario). Il nome va fra doppi apici e senza apici dentro.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-open "$CTX_ROOT" --role architect --name "Anna Verdi" --date 2026-12-01
```

Il comando stampa l'id della sessione (`<data>-<ruolo>-<ultima parola del nome>`): annotalo, serve a ogni comando dopo. Se l'intervistato ha visto dati misurati, aggiungi `--contaminated` con le aree (per esempio `--contaminated ordini,fatturazione`) o `--contaminated "*"` per tutto.

Poi di' all'intervistato, con parole tue ma senza togliere niente:

> Grazie del tempo. Ti faccio qualche domanda sul sistema com'è oggi, per costruirne una mappa. Non è un esame: «non lo so» è una risposta valida e preziosa, e non la riempio io. Due avvertenze: non dettarmi **dati personali di clienti finali** (nomi, codici fiscali, IBAN, telefoni, mail) né **segreti** (password, token, chiavi): non servono e non devono finire in chat. E io non ti mostro niente di misurato sul codice: voglio il tuo modello mentale, non una conferma dei numeri.

Segna l'ora di apertura (`date +%s` in bash): a fine sessione servono i minuti veri. Se hai dubbi, chiedili all'intervistato.

## 2. Conduzione: ordine, approfondimenti, cosa non fare

- Il questionario del batch (`questionnaire-<B>.md`) è il canovaccio: il nucleo comune (Q-01…Q-08) e l'appendice del ruolo. L'**ordine è adattivo**: la domanda N+1 dipende dalla risposta N, ma ogni domanda del file va posta; una che non si riesce a porre si chiude con un esito (punto 6).
- **Una domanda per volta.** Poi approfondisci con le domande più corte: «quale modulo?», «quali tabelle?», «chi lo sa?», «mi fai un esempio?». Non suggerire la risposta e non completarla tu.
- Il nome di un modulo, di una tabella o di un job lo scrivi **come lo dice lui**; la grafia di una tabella (`CLIENTI`) si conserva.
- Regola alla cieca: **mai mostrare all'intervistato** `inventory.jsonl`, `slice-plan.md`, ranking, metriche o altri dati misurati, nemmeno a voce («quel modulo ha molto churn»). Mai riportargli ciò che ha detto un altro intervistato: i conflitti si giudicano dopo, non in sala.
- Se risponde «non lo so» o «non so a chi chiedere»: è la risposta, registrala (turno completo) e vai avanti. Una domanda posta senza risposta diventa un gap `asked-no-answer`; non inventare, non «interpretare».
- Se detta dati personali di clienti finali o un segreto, interrompilo con garbo e ripeti l'avvertenza; non ricopiare quei dati in nessun file (la redazione toglie ciò che si committa, ma non ciò che hai già letto).
- Se dice che qualcosa è **fuori perimetro** («il magazzino lo gestisce un altro fornitore»), è un item `perimeter` di sezione `out_of_scope`, con la ragione e chi l'ha detto (esempio al punto 5).
- Prima di chiudere: «C'è qualcosa che non ti ho chiesto e che dovrei sapere?» (anche questa è un turno). Poi lancia `discovery-session-close` con i minuti veri.

Ogni turno si scrive così: tool Write per due file sotto `$CTX_ROOT/as-is/.work/discovery/` (`turno-<n>-domanda.txt`, `turno-<n>-risposta.txt`), poi:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-session-append "$CTX_ROOT" --session 2026-12-01-architect-verdi --question-file "$CTX_ROOT/as-is/.work/discovery/turno-1-domanda.txt" --answer-file "$CTX_ROOT/as-is/.work/discovery/turno-1-risposta.txt"
```

Mai il testo del turno in un argomento fra doppi apici: la shell lo interpreta (`$(…)`, apici, a capo). L'alternativa ammessa è un heredoc con apici (`<<'EOF'`) che scrive il file. Il comando stampa i locator, per esempio `{"question": "L10", "answer": "L11", "redactions": {"EMAIL": 1}}`: quelli dell'**answer** sono le ancore degli item.

La trascrizione è redatta a ogni turno: telefoni, mail, IBAN, codici fiscali e segreti diventano segnaposto (`‹EMAIL#1›`). La redazione è **prudenziale** e può scattare in falso su frasi comuni («password: cambia ogni 90 giorni» diventa «password: ‹SECRET#1› ogni 90 giorni»; un numero che sembra un telefono): si accetta. I segnaposto si numerano **per turno**: `‹EMAIL#1›` di due turni può essere due indirizzi diversi. Per `statement` e `quote` guarda la riga della trascrizione, non la chat.

## 3. La domanda di confidenza (`said`)

Dopo ogni risposta sostanziale chiedi, come turno a sé (si appende anche questo): «L'hai visto o te l'hanno detto?» Rimappa ciò che risponde sulle quattro voci chiuse, e solo su quelle:

| chiave | frase dell'intervistato | confidenza |
|---|---|---|
| `written` | «l'ho scritto/implementato io» | 0.9 |
| `read` | «l'ho letto in un artefatto» | 0.7 |
| `told` | «me l'hanno detto» | 0.5 |
| `believe` | «credo, ricordo» | 0.3 |

Se la risposta non è nessuna delle quattro, richiedi una volta. Se resta vaga, **ometti** `said`: la confidenza è 0.3 con la nota «unqualified answer». `said` vale solo per gli item ancorati a una trascrizione (`interviews/`) o a un questionario di perimetro compilato (`answers-<B>.md`): su un documento, un censimento o un gap la confidenza è fissa e un `said` lì viene rifiutato.

## 4. Rilettura di moduli e criticità (Q-01 e Q-02)

Le prime due domande del nucleo («il cuore», «cosa non toccheresti mai») danno la `criticality`. Da ciascuna risposta estrai i moduli o le tabelle citati (`scope`) e proponi un livello sull'ordinale:

| livello | significato |
|---|---|
| 0 | non citato |
| 1 | marginale |
| 2 | rilevante |
| 3 | cuore del sistema |

**Rileggilo all'intervistato e fatti dare la conferma prima di scrivere l'item** (è un turno: si appende): «Ricapitolo: il modulo ordini è il cuore del sistema, livello 3 su 0-3. È così?» Non è una stima tua: è una risposta umana normalizzata, e l'intervistato l'ha vista. Se corregge («no, per me è 2»), l'item porta il valore corretto e si ancora alla riga della correzione. Se non conferma, non si scrive nessun item `criticality`.

La criticità si chiede **solo in intervista**: un item `criticality` ancorato a qualunque altro file (un questionario di perimetro compilato `answers-<B>.md`, un documento legacy, un censimento) è rifiutato da `discovery-propose`: è una risposta umana che l'intervistato ha visto, e solo una trascrizione la prova.

## 5. Il file di item

`$CTX_ROOT/as-is/.work/discovery/items-<sessione>.json`, scritto con Write **dopo ogni risposta** (scrittura incrementale: il contesto può perdersi, l'ancora no). Un item è **una cosa detta**, con la riga che la dice. Dall'ancora il codice ricava `declared_by`, estrattore, metodo e confidenza: non vanno nel file. Il file è JSON UTF-8, senza chiavi fuori da questo elenco (un campo in più fa rifiutare `discovery-propose`, col nome del file e dell'item).

- `key`: slug minuscolo (`^[a-z0-9][a-z0-9-]*$`), unico in tutta la corsa. I prefissi `p-`, `c-` e `gap-` sono dei comandi.
- `topic`: `architecture`, `criticality`, `risk`, `history` o `perimeter`.
- `statement`: ciò che è stato detto, nella lingua d'interazione, senza dati personali né segreti. Non c'è per un item di perimetro né per un gap. `discovery-propose` **rifiuta** un item il cui `statement`, `quote` o campo di testo dell'asset (`owner`, `blocker`, `url`, `reason`…) contiene email, IBAN, codice fiscale, carta o un segreto: il messaggio nomina file, item, campo e rilevatore, mai il testo. Riscrivilo dalla riga della trascrizione, senza il dato.
- `scope`: gli artefatti di cui parla, con le chiavi `repos`, `modules`, `tables`, `endpoints`, `screens`, `capabilities`, `interfaces`, `jobs`.
- `anchor`: `{file, locator}`, un file sotto `as-is/discovery/` e `L<n>` o `L<a>-L<b>` (1-based). Per un'intervista è la riga della **risposta**.
- `said`, `quote`, `criticality` (solo per `criticality`), `asset` e `authorization` (solo per `perimeter`).
- `area`: facoltativa. Il claim prende l'area dal `topic` (`ARCH` per architettura e criticità, `RISK`, `HIST`, `PERIM`): si scrive solo quando quella di default è sbagliata, o per spartire un censimento molto lungo (un'area tiene 999 claim). Un cron di un runbook è un'architettura, non storia: niente `area`.
- `status`, `outcome`, `session`: solo per un gap (esempio più sotto). `status` è `declared` di default; per un gap è `gap`, con `outcome` (`asked-no-answer` o `not-asked-no-interlocutor`) e, solo per `asked-no-answer`, la `session` in cui la domanda è stata posta. Li scrive `discovery-outcomes`: a mano non servono.

Un esempio per tipo. L'intervista di partenza (i numeri sono le righe del file di trascrizione):

```text
L10  D: Qual è il cuore del sistema, se dovessi indicarne uno?
L11  Verdi: Il modulo ordini: tutto parte da lì.
L12
L13  D: L'hai visto o te l'hanno detto?
L14  Verdi: Lo so perché l'ho implementato io.
L15
L16  D: Ricapitolo: il modulo ordini è il cuore del sistema, livello 3 su 0-3. È così?
L17  Verdi: Sì.
```

**Criticità** (Q-01; ancora alla risposta, o alla correzione se la rilettura l'ha cambiata):

```json
{
  "items": [
    {
      "key": "crit-verdi-ordini",
      "topic": "criticality",
      "statement": "Il cuore del sistema è il modulo ordini.",
      "scope": { "modules": ["ordini"] },
      "criticality": 3,
      "said": "written",
      "quote": "Il modulo ordini: tutto parte da lì.",
      "anchor": { "file": "as-is/discovery/interviews/2026-12-01-architect-verdi.md", "locator": "L11" }
    }
  ]
}
```

**Architettura** (qualunque domanda sul com'è fatto):

```json
{
  "items": [
    {
      "key": "arch-verdi-fk",
      "topic": "architecture",
      "statement": "Le relazioni fra le tabelle sono chiavi esterne dichiarate nel database.",
      "scope": { "tables": ["CLIENTI", "ORDINI", "FATTURE"] },
      "said": "told",
      "anchor": { "file": "as-is/discovery/interviews/2026-12-01-architect-verdi.md", "locator": "L26" }
    }
  ]
}
```

**Rischio** (Q-04, appendici di tech lead e operations):

```json
{
  "items": [
    {
      "key": "risk-verdi-iva",
      "topic": "risk",
      "statement": "Con una partita IVA vuota il batch notturno si ferma.",
      "scope": { "modules": ["batch"], "jobs": ["esportazione-fatture"] },
      "said": "read",
      "anchor": { "file": "as-is/discovery/interviews/2026-12-01-architect-verdi.md", "locator": "L32" }
    }
  ]
}
```

**Storia** (Q-07, decisioni del passato):

```json
{
  "items": [
    {
      "key": "hist-verdi-xml",
      "topic": "history",
      "statement": "Il passaggio dell'esportazione al formato XML è stato tentato e abbandonato: lo studio contabile non l'ha accettato.",
      "scope": { "capabilities": ["esportazione-fatture"] },
      "said": "believe",
      "anchor": { "file": "as-is/discovery/interviews/2026-12-01-architect-verdi.md", "locator": "L38" }
    }
  ]
}
```

**Perimetro detto in intervista** (qui un fuori perimetro: la ragione e chi l'ha detto; senza `statement` e senza `scope`, li scrive il codice):

```json
{
  "items": [
    {
      "key": "perim-verdi-magazzino",
      "topic": "perimeter",
      "asset": { "section": "out_of_scope", "id": "MAGAZZINO_AS400", "reason": "gestito da un altro fornitore" },
      "said": "told",
      "anchor": { "file": "as-is/discovery/interviews/2026-12-01-architect-verdi.md", "locator": "L44" }
    }
  ]
}
```

**Documento legacy** (gradino ②: l'ancora è la riga del documento salvato da `discovery-source`, la `quote` è **obbligatoria** e deve stare nelle righe citate; niente `said`, la confidenza è 0.3):

```json
{
  "items": [
    {
      "key": "hist-runbook-cron",
      "topic": "architecture",
      "statement": "L'esportazione fatture gira alle 02:00.",
      "scope": { "modules": ["batch"], "capabilities": ["esportazione-fatture"] },
      "quote": "gira alle 02:00 di ogni notte",
      "anchor": { "file": "as-is/discovery/sources/runbook-esportazione-fatture.md", "locator": "L9" }
    }
  ]
}
```

**Gap** — non si scrive a mano: lo produce `discovery-outcomes` in `items-gaps-<B>.json`, ancorato alla riga della domanda nel questionario. Lo mostriamo per riconoscerlo, nelle due forme:

```json
{
  "items": [
    {
      "key": "gap-b01-q-05",
      "topic": "architecture",
      "status": "gap",
      "outcome": "asked-no-answer",
      "session": "2026-12-01-architect-verdi",
      "anchor": { "file": "as-is/discovery/questionnaire-B01.md", "locator": "L13" }
    },
    {
      "key": "gap-b01-q-06",
      "topic": "architecture",
      "status": "gap",
      "outcome": "not-asked-no-interlocutor",
      "anchor": { "file": "as-is/discovery/questionnaire-B01.md", "locator": "L14" }
    }
  ]
}
```

I questionari di perimetro compilati e il censimento producono i loro item (`p-…`, `c-…`) con `discovery-answers` e `discovery-census`: nemmeno quelli si scrivono a mano.

**Conflitti.** Dopo `discovery-conflicts`, un gruppo per ogni coppia che hai giudicato incompatibile (slug `cg#<nome>`, almeno due membri: le `key` degli item nuovi o gli id dei claim già nel ledger). Va in un file a parte, `items-conflitti.json`:

```json
{
  "items": [],
  "groups": [
    { "group": "cg#fk-dichiarate", "members": ["arch-verdi-fk", "arch-galli-fk"] }
  ]
}
```

## 6. Il file degli esiti

`$CTX_ROOT/as-is/.work/discovery/outcomes-<B>.json`: **una voce per ogni domanda `pending`** del questionario, anche quelle dell'appendice (il comando rifiuta se ne resta una). `to` è chi era il destinatario; `session` c'è **solo** per `asked-no-answer` (la sessione in cui la domanda è stata posta); `scope` è facoltativo.

Dopo un'intervista (estratto: nel file vero c'è una voce per ogni domanda):

```json
{
  "Q-01": { "to": "Verdi", "outcome": "answered" },
  "Q-02": { "to": "Verdi", "outcome": "answered" },
  "Q-05": { "to": "Verdi", "outcome": "asked-no-answer", "session": "2026-12-01-architect-verdi", "scope": { "repos": ["ordini-web"] } }
}
```

Al gradino ③, dove nessuno ha risposto (estratto):

```json
{
  "Q-01": { "to": "nessuno", "outcome": "not-asked-no-interlocutor" },
  "Q-02": { "to": "nessuno", "outcome": "not-asked-no-interlocutor" }
}
```

`not-asked-no-interlocutor` si usa solo quando non c'è nessuno a cui chiedere: se l'interlocutore c'è ancora, riprendi in una nuova sessione sullo stesso batch prima di chiudere. Un batch chiuso è immutabile: un giro nuovo è un batch nuovo.

## 7. Il questionario di perimetro e i DOCX con pandoc

Il pacchetto legge e scrive solo `.md` (e legge il DOCX compilato con la sola libreria standard); `pandoc`, se c'è, lo lanci tu. Il DOCX del questionario e quello dell'assessment stanno sotto `as-is/.work/discovery/` (non si committano: si rigenerano dal Markdown).

```bash
mkdir -p "$CTX_ROOT/as-is/.work/discovery"
if command -v pandoc >/dev/null; then pandoc "$CTX_ROOT/as-is/discovery/questionnaire-P01.md" -o "$CTX_ROOT/as-is/.work/discovery/questionnaire-P01.docx"; else echo "pandoc assente: canale ridotto al Markdown"; fi
```

Senza `pandoc` il canale si riduce al Markdown: dillo all'umano e consegna il `.md`. Lo stesso vale per l'assessment, a fine fase:

```bash
if command -v pandoc >/dev/null; then pandoc "$CTX_ROOT/as-is/discovery/assessment.md" -o "$CTX_ROOT/as-is/.work/discovery/assessment.docx"; else echo "pandoc assente: assessment consegnato in Markdown"; fi
```

Cosa dire a chi compila il questionario:

- Una riga per asset, una colonna per campo; lascia vuota la cella che non conosci. Le risposte alle `domande` in fondo non diventano claim: se servono si riprendono in intervista.
- `access` ∈ `granted`, `pending`, `denied`, `unknown`; `probe_allowed` resta `false` (mai profiling su produzione).
- Un asset `granted` richiede `authorization` = `<slug>#L<riga>` di un'autorizzazione salvata con `discovery-source --kind authorization`, e un repo `granted` anche il `commit_pin`.
- Le colonne di testo libero (`url`, `language`, `owner`, `blocker`, `reason`, `engine`, `env`, `kind`, `protocol`, `counterparty`, `scheduler`, `declared_cadence`, `risposta`) **non vengono redatte**: niente dati personali né segreti lì dentro (email, IBAN, codice fiscale, carta, password, token). `discovery-answers` **rifiuta** il modulo che ne contiene uno, nominando sezione, riga e colonna ma non il valore, senza scrivere niente: non ripulisce, si corregge la cella e si rilancia. L'`url` di un repo è senza credenziali, query né frammento (l'output di `git remote -v` ne porta spesso). Un numero che sembra un telefono non è rifiutato.

Salvare un'autorizzazione:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-source "$CTX_ROOT" --kind authorization --slug accesso-ordini-web --title "Autorizzazione di accesso a ordini-web" --date 2026-12-20 --file "$CTX_ROOT/as-is/.work/discovery/autorizzazione.txt"
```

Il comando stampa il file scritto (`as-is/discovery/authorizations/<slug>.md`, già redatto). Apri quel file, trova il numero di riga della frase che concede l'accesso (la numerazione parte dall'intestazione che il comando ha aggiunto, e va da 1) e comunicalo al referente come `<slug>#L<n>`, per esempio `accesso-ordini-web#L5`: è ciò che scrive nella colonna `authorization`. Salva le autorizzazioni prima di ricevere il questionario compilato, così il riferimento esiste quando `discovery-answers` lo controlla.

## 8. Censimento con gh (gradino ③)

Il gradino ③ non apre mai i file dei repo: censisce da fonti **attorno** al codice. La rete la fa solo la skill, dopo una conferma esplicita, in **sola lettura** (nessun `-X`, nessun campo, nessun corpo) e con un token read-only. Il pacchetto non fa rete e non legge queste due chiavi di `.sdlc-local.json`:

- `asis_census_org_url`: l'URL dell'organizzazione, per esempio `https://github.com/acme`.
- `asis_census_token_env`: il **nome** della variabile d'ambiente che contiene il token, mai il token. Un token in un file finirebbe in un commit; non chiederlo in chat, non stamparlo, non metterlo in un argomento visibile.

Se una delle due chiavi manca, dillo e chiedi di aggiungerla (il nome della variabile, non il suo valore); non inventarla.

Un **solo blocco**: ogni chiamata della skill è una shell a sé e le variabili non passano da un blocco al successivo, quindi leggere le chiavi, costruire il percorso e chiamare `gh` stanno insieme. Lancialo in una sola chiamata, con in testa le righe di «Contesto as-is» che definiscono `CTX_CFG` e `CTX_ROOT`. Il blocco ferma tutto (exit 1, con il motivo su stderr) se l'URL non porta l'organizzazione, se il valore di `asis_census_token_env` non è il nome di una variabile (un valore che comincia come un token, `ghp_`, `github_pat_`, `glpat-`, `xoxb-`, o più lungo di 64 caratteri è un token incollato per errore: lo rifiuta senza ripeterlo) o se la variabile non è impostata; crea la cartella di lavoro; prende il token dalla variabile **il cui nome** sta in `asis_census_token_env` e lo passa a `gh` solo per ambiente (`GH_TOKEN` per github.com, `GH_ENTERPRISE_TOKEN` per gli altri host): il token non compare in nessun argomento né in nessun output, e il blocco non stampa nemmeno il nome della variabile. I suoi `grep -P` girano con `LC_ALL=C.UTF-8`: con `LANG` vuoto (Git Bash) `grep -P` si rifiuta di girare e l'URL verrebbe accusato a torto. Lo stesso vale per il blocco «Contesto as-is», che qui non si tocca: se `CTX_ROOT` risulta vuoto senza una ragione, può essere `grep -P` che fallisce con un locale vuoto, e `export LC_ALL=C.UTF-8` prima del blocco lo risolve.

```bash
: "${CTX_CFG:?definisci CTX_CFG e CTX_ROOT come nel blocco Contesto as-is}" "${CTX_ROOT:?definisci CTX_ROOT come nel blocco Contesto as-is}"
ORG_URL=$(LC_ALL=C.UTF-8 grep -oP '"asis_census_org_url"\s*:\s*"\K[^"]+' "$CTX_CFG")
TOKEN_ENV=$(LC_ALL=C.UTF-8 grep -oP '"asis_census_token_env"\s*:\s*"\K[^"]+' "$CTX_CFG")
REST="${ORG_URL#*://}"; HOST="${REST%%/*}"; ORG="${REST#*/}"; ORG="${ORG%%/*}"
[ -n "$ORG" ] && [ "$ORG" != "$HOST" ] || { echo "asis_census_org_url non contiene l'organizzazione" >&2; exit 1; }
TOKEN_LIKE='^(gh[pousr]_|github_pat_|glpat-|xox[abeprs]-)'
[[ "$TOKEN_ENV" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && [ "${#TOKEN_ENV}" -le 64 ] && ! [[ "$TOKEN_ENV" =~ $TOKEN_LIKE ]] || { echo "asis_census_token_env: il valore indicato non è il nome di una variabile d'ambiente" >&2; exit 1; }
[ -n "${!TOKEN_ENV}" ] || { echo "la variabile indicata da asis_census_token_env non è impostata nell'ambiente" >&2; exit 1; }
echo "host=$HOST org=$ORG"
mkdir -p "$CTX_ROOT/as-is/.work/discovery"
EXPORT="$CTX_ROOT/as-is/.work/discovery/census-$ORG.json"
if [ "$HOST" = github.com ]; then export GH_TOKEN="${!TOKEN_ENV}"; else export GH_ENTERPRISE_TOKEN="${!TOKEN_ENV}"; fi
gh api --hostname "$HOST" --paginate "orgs/$ORG/repos?per_page=100&type=all" > "$EXPORT" || { rm -f "$EXPORT"; echo "gh api non è riuscito: nessun export scritto" >&2; exit 1; }
echo "export: $EXPORT"
```

La mappatura dell'URL sul percorso dell'API:

| `asis_census_org_url` | host | organizzazione | percorso dell'API |
|---|---|---|---|
| `https://github.com/acme` | `github.com` | `acme` | `orgs/acme/repos` |
| `https://git.example.com/acme/` | `git.example.com` (GitHub Enterprise) | `acme` | `orgs/acme/repos` con `--hostname git.example.com` |

Per un account personale al posto di un'organizzazione il percorso è `users/<utente>/repos`: cambia quella parte della riga di `gh`. Se `gh` risponde 401 il token non è valido per quell'host: fermati e riportalo all'umano; non cercare un token altrove. Il nome del file di export è `census-<organizzazione>.json`, e l'organizzazione è la `--source` del passo dopo. Con `--paginate` `gh` stampa **una lista per pagina, una dopo l'altra**: è una delle forme che `discovery-census` accetta (una lista; una lista di liste, con `--slurp`; valori JSON concatenati; NDJSON). Non serve `jq`. Ogni oggetto ha `name` e `clone_url` (o `html_url`), come l'API REST di GitHub; da altre fonti (GitLab, una CMDB) va bene un oggetto con `id` e `url` se `name` manca.

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/sdlc-asis.py" discovery-census "$CTX_ROOT" --source acme --export "$CTX_ROOT/as-is/.work/discovery/census-acme.json" --date 2026-12-01
```

I nomi che non sono un id valido del perimetro (tipico: `.github`) si saltano e il comando li elenca su stderr come `skipped <nome>: not a valid asset id`: riportali all'umano. Duplicati, URL con credenziali (anche nella forma `utente:password@host:percorso`), query o frammento, o un export vuoto, fanno rifiutare il comando, col nome del repo. Un item del censimento per un asset che il ledger ha già (per esempio un repo `granted` del questionario di perimetro) è **saltato** da `discovery-propose`, con il motivo: il censimento è la fonte più debole e non rivede un perimetro dichiarato; per correggerlo serve una nuova riga di risposta (`P02`). Un censimento non si sovrascrive: uno successivo è una `--source` nuova.
