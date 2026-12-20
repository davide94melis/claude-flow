---
role: solution-architect
name: Paolo Neri
date: 2026-11-20
contaminated: []
---

# Intervista all'architetto: Paolo Neri

Sessione del 20 novembre 2026, in videochiamata, circa 50 minuti. Le domande (D) sono del team di analisi; quelle del nucleo comune sono le stesse del questionario B01.

D: Ci descrivi il sistema in due righe.
Neri: È il sistema di ordini e fatturazione del distributore. Un solo repository di codice, of-legacy, e un database Oracle, OF_ORA. Gli ordini entrano dalle maschere web; le fatture le produce un batch notturno, che le spedisce allo studio contabile.

D: Qual è il cuore del sistema, se dovessi indicarne uno?
Neri: Il cuore del sistema è il modulo Ordini. Tutto parte da lì: la fatturazione è una conseguenza e, senza ordini, non ha niente da fare.

D: Cosa non toccheresti mai, e perché?
Neri: La numerazione delle fatture. Un progressivo sbagliato lo vede subito la contabilità, e correggerlo a mano è un incubo.

D: Qual è la parte che nessuno capisce più?
Neri: Questo non lo so. Non saprei indicarti una parte che nessuno capisce più, e non so a chi altro chiederlo.

D: Cosa è già stato tentato e abbandonato?
Neri: Il passaggio dell'esportazione a un formato XML: lo studio contabile non l'ha voluto e siamo rimasti sul tracciato a lunghezza fissa.

D: Se dovessi riscriverlo, da cosa partiresti?
Neri: Dagli ordini, che sono la base di tutto; la fatturazione verrebbe dopo.

D: Com'è fatto il database?
Neri: Tutte le relazioni fra le tabelle sono chiavi esterne dichiarate. Lo schema è sempre stato curato così, fin dall'inizio.

D: Che cosa è fuori dal perimetro dell'analisi?
Neri: Il magazzino, MAGAZZINO_AS400, è fuori perimetro: lo gestisce un altro fornitore e non va né letto né toccato.

D: Grazie. Per il codice sentiamo Sara Galli, la tech lead.
