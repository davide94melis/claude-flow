# Assessment of phase 0 (AS-IS MAP)

- Mode: `interview`
- Perimeter revalidated on: 2026-11-21
- Declared claims: 12
- Unverified: 11
- Gaps: 1

## Perimeter

| id | statement | status | kind | confidence | attribution |
| --- | --- | --- | --- | --- | --- |
| AS-PERIM-001 | MAGAZZINO_AS400 is out of scope: Gestito da un altro fornitore: il cliente ha chiesto di non leggerlo né toccarlo. | declared | declared | 0.90 | Paolo Neri (solution-architect), 2026-11-20 |
| AS-PERIM-002 | Repo of-legacy is in the perimeter (access: granted). | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |
| AS-PERIM-003 | Database OF_ORA is in the perimeter (access: pending). | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |
| AS-PERIM-004 | Interface IF_FATT_OUT is in the perimeter (access: pending). | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |
| AS-PERIM-005 | Batch JOB_EXPORT_FATTURE is in the perimeter (access: pending). | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |

## Architecture

| id | statement | status | kind | confidence | attribution |
| --- | --- | --- | --- | --- | --- |
| AS-ARCH-003 | Tutte le relazioni fra le tabelle sono chiavi esterne dichiarate. | declared | declared | 0.90 | Paolo Neri (solution-architect), 2026-11-20 |
| AS-ARCH-004 | Nel database non c'è nessuna chiave esterna: le relazioni le tiene il codice. | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |
| AS-ARCH-005 | questa domanda è stata posta e nessuno ha saputo rispondere | gap | declared | 0.30 | Paolo Neri (solution-architect), 2026-11-20 |
| AS-HIST-001 | L'esportazione fatture gira alle 02:00. | declared | declared | 0.30 | document: Runbook: esportazione fatture, 2017-03-14 |

## Criticality

| id | statement | status | kind | confidence | attribution |
| --- | --- | --- | --- | --- | --- |
| AS-ARCH-001 | Il cuore del sistema è il modulo Ordini. | declared | declared | 0.90 | Paolo Neri (solution-architect), 2026-11-20 |
| AS-ARCH-002 | Il cuore del sistema è la Fatturazione. | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |

## Risks

| id | statement | status | kind | confidence | attribution |
| --- | --- | --- | --- | --- | --- |
| AS-RISK-001 | Con una partita IVA vuota il batch notturno si ferma. | declared | declared | 0.70 | Sara Galli (tech-lead), 2026-11-21 |

## Conflict groups

- cg#fk-dichiarate: AS-ARCH-003, AS-ARCH-004

## Gaps

| id | statement | anchor |
| --- | --- | --- |
| AS-ARCH-005 | questa domanda è stata posta e nessuno ha saputo rispondere | as-is/discovery/questionnaire-B01.md:L13 |
