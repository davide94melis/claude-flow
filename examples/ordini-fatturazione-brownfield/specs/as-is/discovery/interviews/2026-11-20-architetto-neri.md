---
role: solution-architect
name: Paolo Neri
date: 2026-11-20
contaminated: []
---

# Intervista all'architetto: Paolo Neri

Sessione del 20 novembre 2026, in videochiamata, circa 50 minuti. Le domande (D) sono del team di analisi.

D: Ci descrivi il sistema in due righe.
Neri: È il sistema di ordini e fatturazione del distributore. Un solo repository di codice, of-legacy, e un database Oracle, OF_ORA. Gli ordini entrano dalle maschere web; le fatture le produce un batch notturno, che le spedisce allo studio contabile.

D: Qual è il modulo più importante?
Neri: Il cuore del sistema è il modulo Ordini. Tutto parte da lì: la fatturazione è una conseguenza e, senza ordini, non ha niente da fare.

D: Com'è fatto il database?
Neri: Tutte le relazioni fra le tabelle sono chiavi esterne dichiarate. Lo schema è sempre stato curato così, fin dall'inizio.

D: Che cosa è fuori dal perimetro dell'analisi?
Neri: Il magazzino, MAGAZZINO_AS400, è fuori perimetro: lo gestisce un altro fornitore e non va né letto né toccato.

D: Chi usa ancora il formato CSV legacy dell'esportazione?
Neri: Questo non lo so. Non saprei dire se qualcuno lo usi ancora, e non so a chi chiederlo.

D: Grazie. Per il codice sentiamo Sara Galli, la tech lead.
