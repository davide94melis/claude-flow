-- Rif. ultima modifica: OF-0877
-- ============================================================================
--  01_stati_ordine.sql
--  Caricamento iniziale della tabella STATI_ORDINE
--  Da lanciare una sola volta, dopo 01_tabelle.sql
--
--  ORDINE_FLUSSO e' solo l'ordine di visualizzazione nelle maschere
--  FLG_FINALE = 'S' per gli stati da cui l'ordine non si muove piu'
-- ============================================================================

INSERT INTO STATI_ORDINE (COD_STATO, DESCRIZIONE, ORDINE_FLUSSO, FLG_FINALE)
VALUES ('BZ', 'Bozza', 10, 'N');

INSERT INTO STATI_ORDINE (COD_STATO, DESCRIZIONE, ORDINE_FLUSSO, FLG_FINALE)
VALUES ('CF', 'Confermato', 20, 'N');

INSERT INTO STATI_ORDINE (COD_STATO, DESCRIZIONE, ORDINE_FLUSSO, FLG_FINALE)
VALUES ('EV', 'Evaso', 30, 'N');

INSERT INTO STATI_ORDINE (COD_STATO, DESCRIZIONE, ORDINE_FLUSSO, FLG_FINALE)
VALUES ('FT', 'Fatturato', 40, 'S');

INSERT INTO STATI_ORDINE (COD_STATO, DESCRIZIONE, ORDINE_FLUSSO, FLG_FINALE)
VALUES ('AN', 'Annullato', 90, 'S');

COMMIT;
