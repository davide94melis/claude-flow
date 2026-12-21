-- Rif. ultima modifica: OF-2204
-- ============================================================================
--  pkg_fatturazione.sql
--  Package PKG_FATTURAZIONE - regole di fatturazione lato database
--  Compilare come OFOWNER, dopo 01_tabelle.sql
--
--  Storico:
--   2010-04  prima versione: sconto fedelta' sulle righe di fattura (A.Conti)
--   2011-09  gli sconti concessi finiscono su AUDIT_EVENTI, in transazione
--            autonoma (A.Conti)
--   2013-01  rivista l'esclusione per articolo (M.Ferri)
--   2015-06  ritoccata la soglia (M.Ferri)
--   2019-02  finestra mobile al posto dell'anno solare (R.Villa)
--
--  NB: CALCOLA_SCONTO scrive l'audit in una transazione autonoma, quindi si puo'
--  chiamare anche da una SELECT. Dal programma si chiama come funzione PL/SQL.
-- ============================================================================

CREATE OR REPLACE PACKAGE PKG_FATTURAZIONE AS

    C_VERSIONE              CONSTANT VARCHAR2(10) := '2.3';
    C_MIN_ORDINI_EVASI      CONSTANT PLS_INTEGER  := 10;
    C_PERC_SCONTO_FEDELTA   CONSTANT NUMBER       := 3;

    -- Sconto fedelta' su una riga di fattura.
    -- Restituisce l'IMPORTO dello sconto in euro (non la percentuale), 0 se non spetta.
    FUNCTION CALCOLA_SCONTO (
        p_id_cliente   IN NUMBER,
        p_id_articolo  IN NUMBER,
        p_importo_riga IN NUMBER
    ) RETURN NUMBER;

END PKG_FATTURAZIONE;
/

CREATE OR REPLACE PACKAGE BODY PKG_FATTURAZIONE AS

    -- ------------------------------------------------------------------------
    --  Scrive su AUDIT_EVENTI in transazione autonoma: la riga resta anche se la
    --  transazione chiamante (emissione fattura) va in rollback.
    -- ------------------------------------------------------------------------
    PROCEDURE SCRIVI_AUDIT (
        p_tipo       IN VARCHAR2,
        p_entita     IN VARCHAR2,
        p_id_entita  IN NUMBER,
        p_dettaglio  IN VARCHAR2
    ) IS
        PRAGMA AUTONOMOUS_TRANSACTION;
    BEGIN
        INSERT INTO AUDIT_EVENTI (ID_EVENTO, TS_EVENTO, TIPO_EVENTO, ENTITA, ID_ENTITA, UTENTE, DETTAGLIO)
        VALUES (SEQ_AUDIT.NEXTVAL, SYSTIMESTAMP, p_tipo, p_entita, p_id_entita,
                SUBSTR(USER, 1, 30), SUBSTR(p_dettaglio, 1, 400));
        COMMIT;
    EXCEPTION
        WHEN OTHERS THEN
            -- l'audit non deve mai bloccare la fatturazione
            ROLLBACK;
    END SCRIVI_AUDIT;

    -- ------------------------------------------------------------------------
    --  TRUE se l'articolo e' in promozione
    -- ------------------------------------------------------------------------
    FUNCTION E_IN_PROMO (p_id_articolo IN NUMBER) RETURN BOOLEAN IS
        l_n PLS_INTEGER;
    BEGIN
        SELECT COUNT(*)
          INTO l_n
          FROM ARTICOLI
         WHERE ID_ARTICOLO = p_id_articolo
           AND FLG_PROMO = 'S';
        RETURN l_n > 0;
    END E_IN_PROMO;

    -- ------------------------------------------------------------------------
    --  TRUE se il cliente paga con bonifico anticipato
    -- ------------------------------------------------------------------------
    FUNCTION PAGA_ANTICIPATO (p_id_cliente IN NUMBER) RETURN BOOLEAN IS
        l_n PLS_INTEGER;
    BEGIN
        SELECT COUNT(*)
          INTO l_n
          FROM CLIENTI
         WHERE ID_CLIENTE = p_id_cliente
           AND TIPO_PAG = 'BA';
        RETURN l_n > 0;
    END PAGA_ANTICIPATO;

    -- ------------------------------------------------------------------------
    --  Ordini del cliente evasi negli ultimi 365 giorni (finestra mobile)
    -- ------------------------------------------------------------------------
    FUNCTION ORDINI_EVASI_ULTIMO_ANNO (p_id_cliente IN NUMBER) RETURN PLS_INTEGER IS
        l_n PLS_INTEGER;
    BEGIN
        SELECT COUNT(*)
          INTO l_n
          FROM ORDINI
         WHERE COD_CLI = p_id_cliente
           AND STATO = 'EV'
           AND DT_EVASIONE >= TRUNC(SYSDATE) - 365;
        RETURN l_n;
    END ORDINI_EVASI_ULTIMO_ANNO;

    -- ------------------------------------------------------------------------
    --  Sconto fedelta'
    -- ------------------------------------------------------------------------
    FUNCTION CALCOLA_SCONTO (
        p_id_cliente   IN NUMBER,
        p_id_articolo  IN NUMBER,
        p_importo_riga IN NUMBER
    ) RETURN NUMBER IS
        l_sconto NUMBER := 0;
    BEGIN
        IF p_importo_riga IS NULL OR p_importo_riga <= 0 THEN
            RETURN 0;
        END IF;

        -- gli articoli in promozione non hanno mai lo sconto
        IF E_IN_PROMO(p_id_articolo) THEN
            RETURN 0;
        END IF;

        -- lo sconto spetta solo a chi paga in anticipo
        IF NOT PAGA_ANTICIPATO(p_id_cliente) THEN
            RETURN 0;
        END IF;

        IF ORDINI_EVASI_ULTIMO_ANNO(p_id_cliente) >= C_MIN_ORDINI_EVASI THEN
            l_sconto := ROUND(p_importo_riga * C_PERC_SCONTO_FEDELTA / 100, 2);
            SCRIVI_AUDIT('SCONTO_FEDELTA', 'CLIENTE', p_id_cliente,
                         'articolo=' || p_id_articolo || ' importo=' || p_importo_riga
                         || ' sconto=' || l_sconto);
        END IF;

        RETURN l_sconto;
    EXCEPTION
        WHEN OTHERS THEN
            SCRIVI_AUDIT('ERRORE_SCONTO', 'CLIENTE', p_id_cliente, SQLERRM);
            RETURN 0;
    END CALCOLA_SCONTO;

END PKG_FATTURAZIONE;
/

GRANT EXECUTE ON PKG_FATTURAZIONE TO OFAPP;

-- ----------------------------------------------------------------------------
--  Prova manuale in collaudo (SQL*Plus):
--
--    SET SERVEROUTPUT ON
--    DECLARE
--        l_sconto NUMBER;
--    BEGIN
--        l_sconto := PKG_FATTURAZIONE.CALCOLA_SCONTO(1001, 5001, 250);
--        DBMS_OUTPUT.PUT_LINE('sconto = ' || l_sconto);
--    END;
--    /
-- ----------------------------------------------------------------------------
