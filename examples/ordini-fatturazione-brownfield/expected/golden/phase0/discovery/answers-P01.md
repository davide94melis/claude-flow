---
batch: P01
role: tech-lead
name: "Sara Galli"
date: 2026-11-21
contaminated: []
source_sha256: e6339bfc674ae683fb9be89fd832168239c07c5312c3b367852ffcd7119fe641
---

# Risposte P01: perimetro e accessi

## repos
| id | url | commit_pin | language | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|---|
| of-legacy | ../of-legacy | 11c42e5c51b73770ab26d39bc08ffcb94642c618 | java | team-ordini-fatturazione | granted | false |  | accesso-repo-of-legacy#L6 | read |

## databases
| id | engine | env | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|
| OF_ORA | oracle | produzione | team-dba | pending | false | L'utenza di sola lettura sul catalogo Oracle non è ancora stata rilasciata: la richiesta è aperta presso il DBA. |  | read |

## interfaces
| id | kind | protocol | direction | counterparty | env | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|---|---|---|
| IF_FATT_OUT | file-exchange | sftp-fixed-width | outbound | STUDIO-CONTABILE | produzione | team-ordini-fatturazione | pending |  | Nessun contatto ancora con lo studio contabile: il tracciato è noto solo dal codice. |  | read |

## batch
| id | scheduler | declared_cadence | owner | access | probe_allowed | blocker | authorization | said |
|---|---|---|---|---|---|---|---|---|
| JOB_EXPORT_FATTURE | cron | 02:00 ogni notte (dal runbook del 2017) | team-ordini-fatturazione | pending |  | Il crontab di produzione non è stato ancora letto: la cadenza viene solo dal runbook. |  | read |

## domande
| id | domanda | risposta | said |
|---|---|---|---|
| Q-P1 | Quali vincoli valgono (on-prem, finestre di rilascio, change control)? | Tutto on-prem. I rilasci seguono una finestra mensile con change control. | told |
| Q-P2 | Chi firma le autorizzazioni di accesso, e per quali asset? | Per ora solo l'accesso in lettura al repo of-legacy, firmato dalla tech lead. Per gli altri asset la richiesta non è ancora partita. | told |
