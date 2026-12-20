# Runbook: esportazione fatture

Documento: runbook-esportazione-fatture
Data: 2017-03-14
Redatto da: ufficio sistemi (server batch01, dismesso)

## Pianificazione

L'esportazione fatture gira alle 02:00 di ogni notte, tutti i giorni, lanciata da cron sul server batch01.

## Controlli del mattino

Alle 08:30 l'operatore verifica che nella cartella di uscita ci sia il file del giorno.

## In caso di errore

Rilanciare a mano /opt/of/batch/export.sh e avvisare il responsabile della contabilità.
