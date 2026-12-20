---
role: tech-lead
name: Sara Galli
date: 2026-11-21
contaminated: []
---

# Intervista alla tech lead: Sara Galli

Sessione del 21 novembre 2026, in videochiamata, circa 40 minuti. Le domande (D) sono del team di analisi; quelle del nucleo comune sono le stesse del questionario B01.

D: Qual è il cuore del sistema, se dovessi indicarne uno?
Galli: Per come lavoriamo noi, la Fatturazione. È il modulo che tocchiamo di continuo: regole IVA, numerazione, esportazione. Gli Ordini sono stabili da anni.

D: Cosa è morto?
Galli: Qualche tabella di storico, vecchia di anni, che credo nessuno legga più. Ma non saprei elencartele.

D: Dove si rompe più spesso?
Galli: Il batch notturno. Con una partita IVA vuota il batch notturno si ferma: il primo cliente senza partita IVA interrompe l'esportazione di tutte le fatture che vengono dopo.

D: Qual è la parte che nessuno capisce più?
Galli: Non lo so, non saprei indicarti una parte che nessuno capisce più. Da quando sono qui nessuno me ne ha mai parlato.

D: Quale regola di business sorprenderebbe un nuovo arrivato?
Galli: Che il progressivo delle fatture riparte da 1 a ogni anno: chi arriva dalla contabilità non se lo aspetta.

D: Il database ha chiavi esterne?
Galli: Nel database non c'è nessuna chiave esterna. Le relazioni le tiene il codice: ogni DAO sa quale colonna punta a quale tabella.
