-- Rif. ultima modifica: OF-1466
-- ============================================================================
--  02_clienti.sql
--  Clienti di prova per gli ambienti di collaudo e di demo
--
--  I dati sono INVENTATI: nomi, codici fiscali, partite IVA, IBAN ed email non
--  appartengono a nessuna persona o societa' reale (domini example.com / example.org).
--  Non caricare mai questo file in produzione.
--
--  Le ditte individuali hanno codice fiscale personale (16 caratteri), le societa'
--  hanno codice fiscale = partita IVA. I due privati in coda alla lista non hanno
--  partita IVA.
-- ============================================================================

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1001, 'Ferramenta Rossi di Mario Rossi', 'RSSMRA80A01H501U', '31007400018', 'Mario Rossi',
        'mario.rossi@example.com', 'IT62B0503402413656532974532',
        'Via Appia Nuova 120', '00183', 'Roma', 'RM', 'BA', 15000, TO_DATE('2008-03-14', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1002, 'Edilizia Moderna S.r.l.', '31069380017', '31069380017', 'Giorgio Neri',
        'acquisti.ediliziamoderna@example.com', 'IT32W0638503313118970875072',
        'Via dell''Industria 14', '00071', 'Pomezia', 'RM', 'RB', 80000, TO_DATE('2006-02-10', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1003, 'Termoidraulica Nord S.r.l.', '31072730018', '31072730018', 'Silvia Marchi',
        'ordini.termonord@example.org', 'IT56A0542802636349801378448',
        'Via Bergamo 102', '24121', 'Bergamo', 'BG', 'BV', 45000, TO_DATE('2007-09-18', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1004, 'Verdi Giulia - Colori e Vernici', 'VRDGLI84S63L219I', '31016040011', 'Giulia Verdi',
        'giulia.verdi@example.com', 'IT93Y0200803159350087719068',
        'Corso Francia 48', '10138', 'Torino', 'TO', 'BA', 12000, TO_DATE('2011-09-02', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1005, 'Elettroforniture Adriatica S.p.A.', '31079780016', '31079780016', 'Roberto Lombardi',
        'amministrazione.elettroadriatica@example.com', 'IT61G0303201325092187922029',
        'Via Flaminia 310', '60126', 'Ancona', 'AN', 'RB', 120000, TO_DATE('2006-07-04', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1006, 'Colorificio Bianchi S.n.c.', '31083930011', '31083930011', 'Anna Bianchi',
        'info.colorificiobianchi@example.org', 'IT94R0306903537350114491856',
        'Via San Vitale 55', '40125', 'Bologna', 'BO', 'BA', 20000, TO_DATE('2009-01-27', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1007, 'Ferrari Luca Utensileria', 'FRRLCU77C08F205P', '31022950013', 'Luca Ferrari',
        'luca.ferrari@example.org', 'IT79K0311101640681550400345',
        'Via Padova 215', '20132', 'Milano', 'MI', 'RB', 30000, TO_DATE('2007-05-21', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1008, 'Utensili & Ricambi S.r.l.', '31091060017', '31091060017', 'Fabio Serra',
        'ordini.utensiliricambi@example.com', 'IT97C0503403672596267202322',
        'Via Pisana 410', '50143', 'Firenze', 'FI', 'RB', 35000, TO_DATE('2008-10-13', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1009, 'Agrimeccanica Padana S.r.l.', '31098580017', '31098580017', 'Cristina Valli',
        'acquisti.agripadana@example.org', 'IT11W0200803758504058822961',
        'Strada Provinciale 12', '46100', 'Mantova', 'MN', 'BV', 60000, TO_DATE('2010-04-06', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1010, 'Romano Paola Casalinghi', 'RMNPLA69P70F839M', '31026130018', 'Paola Romano',
        'paola.romano@example.org', 'IT03L0103001839521292236066',
        'Via Toledo 77', '80134', 'Napoli', 'NA', 'RD', 0, TO_DATE('2012-01-17', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1011, 'Sicurezza Lavoro Italia S.r.l.', '31108020012', '31108020012', 'Stefano Pellegrini',
        'commerciale.sicurezzalavoro@example.com', 'IT16E0311101035584791026508',
        'Via Tiburtina 880', '00159', 'Roma', 'RM', 'BA', 25000, TO_DATE('2013-03-19', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1012, 'Idrosanitari Tirreno S.r.l.', '31110210015', '31110210015', 'Monica Fabbri',
        'ordini.idrotirreno@example.org', 'IT69V0103001305947895087779',
        'Via Aurelia 1500', '00166', 'Roma', 'RM', 'RB', 70000, TO_DATE('2007-11-22', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1013, 'Colombo Davide Impianti', 'CLMDVD88L14A944V', '31029100018', 'Davide Colombo',
        'davide.colombo@example.com', 'IT12C0638502871616324022244',
        'Via Emilia Levante 90', '40139', 'Bologna', 'BO', 'BA', 18000, TO_DATE('2016-10-05', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1014, 'Casa e Giardino 2000 S.r.l.', '31111960014', '31111960014', 'Paolo Damico',
        'info.casagiardino2000@example.com', 'IT81F0638503596717369332041',
        'Via Trento 29', '25128', 'Brescia', 'BS', 'BV', 30000, TO_DATE('2012-06-12', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1015, 'Fornitura Officine Lombarde S.p.A.', '31119500010', '31119500010', 'Valentina Rizzo',
        'acquisti.officinelombarde@example.org', 'IT93I0542801280058866944438',
        'Via Gramsci 71', '20099', 'Sesto San Giovanni', 'MI', 'RB', 150000, TO_DATE('2006-05-30', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1016, 'Ricci Elena Giardinaggio', 'RCCLNE91B59D612S', '31036700016', 'Elena Ricci',
        'elena.ricci@example.com', 'IT25F0542801451204058527821',
        'Viale Europa 33', '50126', 'Firenze', 'FI', 'BV', 9000, TO_DATE('2019-04-11', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1017, 'Vetreria Alpina S.r.l.', '31125120019', '31125120019', 'Enrico Sala',
        'ordini.vetreriaalpina@example.com', 'IT86P0303201809515653027551',
        'Via Brennero 244', '38121', 'Trento', 'TN', 'BA', 18000, TO_DATE('2018-01-15', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1018, 'Plastiche Emiliane S.r.l.', '31129530015', '31129530015', 'Federica Gentile',
        'amministrazione.plasticheemiliane@example.org', 'IT90L0306902656412446352493',
        'Via Modena 66', '42124', 'Reggio Emilia', 'RE', 'RB', 40000, TO_DATE('2011-12-01', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1019, 'Gallo Marco Serramenti', 'GLLMRC73T05D969U', '31046220013', 'Marco Gallo',
        'marco.gallo@example.org', 'IT49E0303202586254584075360',
        'Via Cantore 61', '16149', 'Genova', 'GE', 'RB', 25000, TO_DATE('2009-06-30', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1020, 'Cartotecnica Sud S.r.l.', '31136990012', '31136990012', 'Gianni Testa',
        'ordini.cartotecnicasud@example.com', 'IT90Z0503401567303742974433',
        'Via Appia 520', '81100', 'Caserta', 'CE', 'RD', 0, TO_DATE('2014-09-09', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1021, 'Motori e Pompe Ligure S.r.l.', '31141160015', '31141160015', 'Daniela Orlando',
        'acquisti.motoripompe@example.org', 'IT94F0200801057535426794050',
        'Via Cornigliano 7', '16152', 'Genova', 'GE', 'BV', 22000, TO_DATE('2015-03-24', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1022, 'Conti Sara Illuminazione', 'CNTSRA86H67L781D', '31052270019', 'Sara Conti',
        'sara.conti@example.com', 'IT66R0306902263991948589154',
        'Via Mameli 8', '37126', 'Verona', 'VR', 'BA', 7500, TO_DATE('2014-02-25', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1025, 'Greco Andrea Idraulica', 'GRCNDR79D16A662T', '31057330016', 'Andrea Greco',
        'andrea.greco@example.org', 'IT10A0503403415253911847188',
        'Via Napoli 140', '70123', 'Bari', 'BA', 'RB', 20000, TO_DATE('2010-11-09', 'YYYY-MM-DD'), 'N');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1028, 'Moretti Chiara Edilizia Leggera', 'MRTCHR82R42G273S', '31063670017', 'Chiara Moretti',
        'chiara.moretti@example.com', 'IT06Q0200801917810791664963',
        'Via Liberta 212', '90143', 'Palermo', 'PA', 'BV', 14000, TO_DATE('2017-08-22', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1031, 'Barbieri Franco', 'BRBFNC65M21G224C', NULL, 'Franco Barbieri',
        'franco.barbieri@example.org', 'IT28X0311102931764910136151',
        'Via Roma 5', '35122', 'Padova', 'PD', 'RD', 0, TO_DATE('2015-12-03', 'YYYY-MM-DD'), 'S');

INSERT INTO CLIENTI (ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN,
                     INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO)
VALUES (1032, 'Fontana Laura', 'FNTLRA90A71L424P', NULL, 'Laura Fontana',
        'laura.fontana@example.com', 'IT50F0103001086007870633305',
        'Via Carducci 17', '34122', 'Trieste', 'TS', 'BA', 0, TO_DATE('2021-05-18', 'YYYY-MM-DD'), 'S');

COMMIT;
