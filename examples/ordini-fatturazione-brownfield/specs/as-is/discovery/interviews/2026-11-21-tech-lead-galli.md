---
role: tech-lead
name: Sara Galli
date: 2026-11-21
contaminated: []
---

# Intervista alla tech lead: Sara Galli

Sessione del 21 novembre 2026, in videochiamata, circa 40 minuti. Le domande (D) sono del team di analisi.

D: Qual è il modulo più importante?
Galli: Per come lavoriamo noi, la Fatturazione. È il modulo che tocchiamo di continuo: regole IVA, numerazione, esportazione. Gli Ordini sono stabili da anni.

D: Il database ha chiavi esterne?
Galli: Nel database non c'è nessuna chiave esterna. Le relazioni le tiene il codice: ogni DAO sa quale colonna punta a quale tabella.

D: C'è qualcosa che ti preoccupa del batch notturno?
Galli: Sì. Con una partita IVA vuota il batch notturno si ferma: il primo cliente senza partita IVA interrompe l'esportazione di tutte le fatture che vengono dopo.

D: Chi usa ancora il formato CSV legacy dell'esportazione?
Galli: Non so risponderti. Da quando sono qui nessuno me l'ha mai chiesto.
