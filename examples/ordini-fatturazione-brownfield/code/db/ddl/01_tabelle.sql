-- Rif. ultima modifica: OF-1187
-- ============================================================================
--  01_tabelle.sql
--  Schema ordini e fatturazione - distribuzione all'ingrosso
--  Oracle 11gR2 - schema applicativo OFAPP
--
--  Da eseguire come OFOWNER, in quest'ordine: tabelle, sequenze, indici, grant.
--  Poi i seed (db/seed) e il package (db/plsql).
--
--  Storico:
--   2006-02  prima versione: CLIENTI, ORDINI, RIGHE_ORDINE, ARTICOLI
--   2008-11  FATTURE e RIGHE_FATTURA
--   2010-04  STATI_ORDINE al posto dei codici stato cablati nel codice
--   2010-09  ORD_STORICO_2009: riversamento degli ordini 2009
--   2011-09  AUDIT_EVENTI
--   2013-01  CLIENTI.TIPO_PAG e ARTICOLI.FLG_PROMO
--   2016-03  CLIENTI.FIDO (prima il fido stava in un foglio Excel di Amministrazione)
--   2019-10  FATTURE.FLG_ESPORTATA per l'esportazione notturna
-- ============================================================================

-- ----------------------------------------------------------------------------
--  Anagrafica clienti
--  COD_FISCALE: 16 caratteri per ditte individuali e privati, 11 cifre per le societa'
--  TIPO_PAG: BA bonifico anticipato, BV bonifico 30 gg, RB ricevuta bancaria, RD rimessa diretta
-- ----------------------------------------------------------------------------
CREATE TABLE CLIENTI (
    ID_CLIENTE      NUMBER(10)     NOT NULL,
    RAG_SOC         VARCHAR2(80)   NOT NULL,
    COD_FISCALE     VARCHAR2(16),
    PARTITA_IVA     VARCHAR2(11),
    REFERENTE       VARCHAR2(60),
    EMAIL           VARCHAR2(80),
    IBAN            VARCHAR2(27),
    INDIRIZZO       VARCHAR2(80),
    CAP             VARCHAR2(5),
    CITTA           VARCHAR2(40),
    PROV            CHAR(2),
    TIPO_PAG        VARCHAR2(2)    DEFAULT 'RB' NOT NULL,
    FIDO            NUMBER(12,2)   DEFAULT 0,
    DT_INSERIMENTO  DATE           DEFAULT SYSDATE NOT NULL,
    FLG_ATTIVO      CHAR(1)        DEFAULT 'S' NOT NULL,
    NOTE            VARCHAR2(400),
    CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE),
    CONSTRAINT CK_CLIENTI_ATTIVO CHECK (FLG_ATTIVO IN ('S', 'N'))
);

-- ----------------------------------------------------------------------------
--  Catalogo articoli
-- ----------------------------------------------------------------------------
CREATE TABLE ARTICOLI (
    ID_ARTICOLO     NUMBER(10)     NOT NULL,
    COD_ART         VARCHAR2(20)   NOT NULL,
    DESCRIZIONE     VARCHAR2(100)  NOT NULL,
    UM              CHAR(2)        DEFAULT 'PZ' NOT NULL,
    PREZZO_LISTINO  NUMBER(12,4)   NOT NULL,
    ALIQ_IVA        NUMBER(4,2)    DEFAULT 22 NOT NULL,
    FLG_PROMO       CHAR(1)        DEFAULT 'N' NOT NULL,
    GIACENZA        NUMBER(10)     DEFAULT 0,
    FLG_ATTIVO      CHAR(1)        DEFAULT 'S' NOT NULL,
    CONSTRAINT PK_ARTICOLI PRIMARY KEY (ID_ARTICOLO),
    CONSTRAINT CK_ARTICOLI_PROMO CHECK (FLG_PROMO IN ('S', 'N'))
);

-- ----------------------------------------------------------------------------
--  Decodifica degli stati d'ordine (caricata da seed/01_stati_ordine.sql)
-- ----------------------------------------------------------------------------
CREATE TABLE STATI_ORDINE (
    COD_STATO       VARCHAR2(2)    NOT NULL,
    DESCRIZIONE     VARCHAR2(40)   NOT NULL,
    ORDINE_FLUSSO   NUMBER(2)      NOT NULL,
    FLG_FINALE      CHAR(1)        DEFAULT 'N' NOT NULL,
    CONSTRAINT PK_STATI_ORDINE PRIMARY KEY (COD_STATO)
);

-- ----------------------------------------------------------------------------
--  Testata ordine
--  STATO contiene un COD_STATO di STATI_ORDINE
-- ----------------------------------------------------------------------------
CREATE TABLE ORDINI (
    ID_ORDINE       NUMBER(12)     NOT NULL,
    NUM_ORDINE      VARCHAR2(20),
    COD_CLI         NUMBER(10)     NOT NULL,
    DT_ORDINE       DATE           DEFAULT SYSDATE NOT NULL,
    DT_CONFERMA     DATE,
    DT_EVASIONE     DATE,
    STATO           VARCHAR2(2)    DEFAULT 'BZ' NOT NULL,
    TOT_ORDINE      NUMBER(14,2)   DEFAULT 0,
    NOTE            VARCHAR2(400),
    UTENTE_INS      VARCHAR2(30),
    CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE)
);

CREATE TABLE RIGHE_ORDINE (
    ID_RIGA         NUMBER(12)     NOT NULL,
    ID_ORDINE       NUMBER(12)     NOT NULL,
    NUM_RIGA        NUMBER(4)      NOT NULL,
    ID_ART          NUMBER(10)     NOT NULL,
    QTA             NUMBER(8)      NOT NULL,
    PREZZO_UNIT     NUMBER(12,4)   NOT NULL,
    IMPORTO         NUMBER(14,2)   NOT NULL,
    CONSTRAINT PK_RIGHE_ORDINE PRIMARY KEY (ID_RIGA)
);

-- ----------------------------------------------------------------------------
--  Fatture
--  STATO_PAG: A aperta, P pagata
-- ----------------------------------------------------------------------------
CREATE TABLE FATTURE (
    ID_FATTURA      NUMBER(12)     NOT NULL,
    NUM_FATTURA     VARCHAR2(20)   NOT NULL,
    DT_EMIS         DATE           NOT NULL,
    ID_CLIENTE      NUMBER(10)     NOT NULL,
    ID_ORDINE       NUMBER(12),
    IMPONIBILE      NUMBER(14,2)   DEFAULT 0,
    IMPORTO_IVA     NUMBER(14,2)   DEFAULT 0,
    IMPORTO_SCONTO  NUMBER(14,2)   DEFAULT 0,
    TOTALE          NUMBER(14,2)   DEFAULT 0,
    DT_SCADENZA     DATE,
    STATO_PAG       CHAR(1)        DEFAULT 'A' NOT NULL,
    FLG_ESPORTATA   CHAR(1)        DEFAULT 'N' NOT NULL,
    CONSTRAINT PK_FATTURE PRIMARY KEY (ID_FATTURA)
);

CREATE TABLE RIGHE_FATTURA (
    ID_RIGA_FAT     NUMBER(12)     NOT NULL,
    ID_FATTURA      NUMBER(12)     NOT NULL,
    NUM_RIGA        NUMBER(4)      NOT NULL,
    ID_ARTICOLO     NUMBER(10)     NOT NULL,
    DESCRIZIONE     VARCHAR2(100),
    QTA             NUMBER(8)      NOT NULL,
    PREZZO_UNIT     NUMBER(12,4)   NOT NULL,
    SCONTO          NUMBER(12,2)   DEFAULT 0,
    IMPONIBILE_RIGA NUMBER(14,2)   NOT NULL,
    ALIQ_IVA        NUMBER(4,2)    NOT NULL,
    CONSTRAINT PK_RIGHE_FATTURA PRIMARY KEY (ID_RIGA_FAT)
);

-- ----------------------------------------------------------------------------
--  Registro eventi di fatturazione
-- ----------------------------------------------------------------------------
CREATE TABLE AUDIT_EVENTI (
    ID_EVENTO       NUMBER(12)     NOT NULL,
    TS_EVENTO       TIMESTAMP      DEFAULT SYSTIMESTAMP NOT NULL,
    TIPO_EVENTO     VARCHAR2(30)   NOT NULL,
    ENTITA          VARCHAR2(30),
    ID_ENTITA       NUMBER(12),
    UTENTE          VARCHAR2(30),
    DETTAGLIO       VARCHAR2(400),
    CONSTRAINT PK_AUDIT_EVENTI PRIMARY KEY (ID_EVENTO)
);

-- ----------------------------------------------------------------------------
--  Riversamento ordini 2009 (migrazione dal gestionale precedente)
-- ----------------------------------------------------------------------------
CREATE TABLE ORD_STORICO_2009 (
    ID_ORDINE       NUMBER(12)     NOT NULL,
    COD_CLI         NUMBER(10),
    DT_ORDINE       DATE,
    STATO           VARCHAR2(2),
    TOT_ORDINE      NUMBER(14,2),
    NUM_RIGHE       NUMBER(4),
    NOTE            VARCHAR2(400),
    CONSTRAINT PK_ORD_STORICO_2009 PRIMARY KEY (ID_ORDINE)
);

-- ----------------------------------------------------------------------------
--  Sequenze
-- ----------------------------------------------------------------------------
CREATE SEQUENCE SEQ_CLIENTI       START WITH 2000   INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE SEQ_ARTICOLI      START WITH 5000   INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE SEQ_ORDINI        START WITH 100000 INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE SEQ_RIGHE_ORDINE  START WITH 500000 INCREMENT BY 1 CACHE 20;
CREATE SEQUENCE SEQ_FATTURE       START WITH 50000  INCREMENT BY 1 NOCACHE;
CREATE SEQUENCE SEQ_RIGHE_FATTURA START WITH 250000 INCREMENT BY 1 CACHE 20;
CREATE SEQUENCE SEQ_AUDIT         START WITH 1      INCREMENT BY 1 CACHE 100;

-- ----------------------------------------------------------------------------
--  Indici
-- ----------------------------------------------------------------------------
CREATE UNIQUE INDEX UQ_ARTICOLI_COD       ON ARTICOLI (COD_ART);
CREATE INDEX IDX_CLIENTI_PIVA             ON CLIENTI (PARTITA_IVA);
CREATE UNIQUE INDEX UQ_ORDINI_NUM         ON ORDINI (NUM_ORDINE);
CREATE INDEX IDX_ORDINI_COD_CLI           ON ORDINI (COD_CLI);
CREATE INDEX IDX_ORDINI_STATO             ON ORDINI (STATO, DT_EVASIONE);
CREATE INDEX IDX_RIGHE_ORD_ORDINE         ON RIGHE_ORDINE (ID_ORDINE);
CREATE INDEX IDX_RIGHE_ORD_ART            ON RIGHE_ORDINE (ID_ART);
CREATE UNIQUE INDEX UQ_FATTURE_NUM        ON FATTURE (NUM_FATTURA);
CREATE INDEX IDX_FATTURE_CLIENTE          ON FATTURE (ID_CLIENTE, DT_EMIS);
CREATE INDEX IDX_FATTURE_ORDINE           ON FATTURE (ID_ORDINE);
CREATE INDEX IDX_RIGHE_FAT_FATTURA        ON RIGHE_FATTURA (ID_FATTURA);
CREATE INDEX IDX_AUDIT_ENTITA             ON AUDIT_EVENTI (ENTITA, ID_ENTITA);

-- ----------------------------------------------------------------------------
--  Commenti
-- ----------------------------------------------------------------------------
COMMENT ON TABLE CLIENTI           IS 'Anagrafica clienti';
COMMENT ON TABLE ORDINI            IS 'Testata ordini di vendita';
COMMENT ON TABLE FATTURE           IS 'Fatture emesse';
COMMENT ON TABLE ORD_STORICO_2009  IS 'Riversamento ordini 2009';
COMMENT ON COLUMN CLIENTI.RAG_SOC  IS 'Ragione sociale o cognome e nome';
COMMENT ON COLUMN CLIENTI.FIDO     IS 'Fido concesso in euro, 0 = nessun fido';
COMMENT ON COLUMN CLIENTI.TIPO_PAG IS 'Modalita'' di pagamento abituale';
COMMENT ON COLUMN ORDINI.COD_CLI   IS 'Codice cliente';
COMMENT ON COLUMN ORDINI.STATO     IS 'Stato dell''ordine';
COMMENT ON COLUMN FATTURE.DT_EMIS  IS 'Data di emissione';
COMMENT ON COLUMN ARTICOLI.FLG_PROMO IS 'S se l''articolo e'' in promozione';

-- ----------------------------------------------------------------------------
--  Grant all'utente applicativo
-- ----------------------------------------------------------------------------
GRANT SELECT, INSERT, UPDATE ON CLIENTI        TO OFAPP;
GRANT SELECT, INSERT, UPDATE ON ARTICOLI       TO OFAPP;
GRANT SELECT                 ON STATI_ORDINE   TO OFAPP;
GRANT SELECT, INSERT, UPDATE ON ORDINI         TO OFAPP;
GRANT SELECT, INSERT, UPDATE, DELETE ON RIGHE_ORDINE TO OFAPP;
GRANT SELECT, INSERT, UPDATE ON FATTURE        TO OFAPP;
GRANT SELECT, INSERT         ON RIGHE_FATTURA  TO OFAPP;
GRANT SELECT ON SEQ_CLIENTI       TO OFAPP;
GRANT SELECT ON SEQ_ARTICOLI      TO OFAPP;
GRANT SELECT ON SEQ_ORDINI        TO OFAPP;
GRANT SELECT ON SEQ_RIGHE_ORDINE  TO OFAPP;
GRANT SELECT ON SEQ_FATTURE       TO OFAPP;
GRANT SELECT ON SEQ_RIGHE_FATTURA TO OFAPP;
