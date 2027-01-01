"""The fixed content of the phase-2 project (``make_db_project`` of conftest.py) that tests refer to.

Tests import it with ``from db_data import ...`` (in prepend mode pytest puts this folder on ``sys.path``, as it does for
``backend_data`` and ``catalog_data``). Every name is invented. The repo is the one ``backend_data.REPO`` names: the churn
repo of the scan fixtures plus one commit with the files below.
"""
from __future__ import annotations

from backend_data import REPO

DDL_PATH = "db/ddl/01_tables.sql"
PACKAGE_PATH = "db/plsql/pkg_billing.sql"
SEED_PATH = "db/seed/10_seed.sql"
LEGACY_PATH = "db/legacy/old_orders.sql"  # cp1252: not UTF-8, and outside every ``seed/`` or ``data/`` folder
DAO_PATH = "src/main/java/it/demo/dao/ClientDao.java"
BEAN_PATH = "src/main/java/it/demo/dao/Client.java"
POM_PATH = "pom.xml"
EMAIL = "mario.rossi@example.com"

DDL_SRC = """-- Customers of the billing application.
CREATE TABLE CLIENTI (
    ID_CLIENTE      NUMBER(10)   NOT NULL,
    RAGIONE_SOCIALE VARCHAR2(80) NOT NULL,
    STATO           VARCHAR2(2)  DEFAULT 'AT' NOT NULL,
    CONSTRAINT PK_CLIENTI PRIMARY KEY (ID_CLIENTE)
);

CREATE TABLE ORDINI (
    ID_ORDINE  NUMBER(10) NOT NULL,
    ID_CLIENTE NUMBER(10) NOT NULL,
    TOTALE     NUMBER(12,2),
    CONSTRAINT PK_ORDINI PRIMARY KEY (ID_ORDINE),
    CONSTRAINT FK_ORDINI_CLIENTI FOREIGN KEY (ID_CLIENTE) REFERENCES CLIENTI (ID_CLIENTE)
);

CREATE TABLE STATI (
    COD_STATO   VARCHAR2(2) NOT NULL,
    DESCRIZIONE VARCHAR2(40),
    CONSTRAINT PK_STATI PRIMARY KEY (COD_STATO)
);

CREATE SEQUENCE SEQ_ORDINI START WITH 1;

CREATE VIEW V_ORDINI_STORICO AS
    SELECT O.ID_ORDINE, O.TOTALE FROM ORDINI O JOIN ESTERNO_STORICO S ON S.ID_ORDINE = O.ID_ORDINE;

COMMENT ON TABLE CLIENTI IS 'Customer master';

GRANT SELECT, INSERT ON CLIENTI TO APPUSER;
GRANT SELECT ON SEQ_ORDINI TO APPUSER;
"""

PACKAGE_SRC = """CREATE OR REPLACE PACKAGE PKG_BILLING AS
    PROCEDURE CHIUDI_ORDINE(p_id NUMBER);
    PROCEDURE ESEGUI_DINAMICO(p_sql VARCHAR2);
    FUNCTION LEGGI_STATO(p_id NUMBER) RETURN VARCHAR2;
END PKG_BILLING;
/

CREATE OR REPLACE PACKAGE BODY PKG_BILLING AS
    PROCEDURE CHIUDI_ORDINE(p_id NUMBER) IS
    BEGIN
        UPDATE ORDINI SET TOTALE = 0 WHERE ID_ORDINE = p_id;
        INSERT INTO ESTERNO_LOG (ID_ORDINE) VALUES (p_id);
    END CHIUDI_ORDINE;

    PROCEDURE ESEGUI_DINAMICO(p_sql VARCHAR2) IS
    BEGIN
        EXECUTE IMMEDIATE p_sql;
    END ESEGUI_DINAMICO;

    FUNCTION LEGGI_STATO(p_id NUMBER) RETURN VARCHAR2 IS
        v_stato VARCHAR2(2);
    BEGIN
        SELECT STATO INTO v_stato FROM CLIENTI WHERE ID_CLIENTE = p_id;
        CHIUDI_ORDINE(p_id);
        PKG_ALTRO.NOTIFICA(p_id);
        RETURN v_stato;
    END LEGGI_STATO;
END PKG_BILLING;
/

GRANT EXECUTE ON PKG_BILLING TO APPUSER;
"""

SEED_SRC = f"""INSERT INTO CLIENTI (ID_CLIENTE, RAGIONE_SOCIALE, STATO) VALUES (1, '{EMAIL}', 'AT');
INSERT INTO STATI (COD_STATO, DESCRIZIONE) VALUES ('AT', 'Active');
"""

LEGACY_SRC = b"-- citt\xe0 e perch\xe8\nCREATE TABLE LEGACY_ORDINI (ID NUMBER);\n"

BEAN_SRC = """package it.demo.dao;

import javax.persistence.Column;
import javax.persistence.Entity;
import javax.persistence.Table;

@Entity
@Table(name = "CLIENTI")
public class Client {
    @Column(name = "RAGIONE_SOCIALE")
    private String name;

    public void setName(String name) { this.name = name; }
}
"""

DAO_SRC = """package it.demo.dao;

import java.sql.Connection;
import java.sql.ResultSet;

public class ClientDao {
    public Client load(Connection con, long id) throws Exception {
        ResultSet rs = con.prepareStatement(
            "SELECT c.RAGIONE_SOCIALE, o.TOTALE FROM CLIENTI c JOIN ORDINI o ON c.ID_CLIENTE = o.ID_CLIENTE").executeQuery();
        Client client = new Client();
        client.setName(rs.getString("RAGIONE_SOCIALE"));
        return client;
    }

    public Client reload(Connection con, long id) throws Exception {
        ResultSet rs = con.prepareStatement("UPDATE ORDINI SET TOTALE = 0 WHERE ID_ORDINE = ?").executeQuery();
        Client client = new Client();
        client.setName(rs.getString("RAGIONE_SOCIALE"));
        con.prepareCall("{call PKG_BILLING.CHIUDI_ORDINE(?)}");
        log("reloaded");
        return client;
    }

    public Client identity(ResultSet rs) throws Exception {
        Client client = new Client();
        client.setName(rs.getString("ID_CLIENTE"));
        client.setName(rs.getString("ALIAS_TOT"));
        return client;
    }

    private void log(String text) { }
}
"""

POM_SRC = "<project>\n  <modelVersion>4.0.0</modelVersion>\n</project>\n"

REPO_FILES: dict[str, bytes] = {
    DDL_PATH: DDL_SRC.encode("utf-8"),
    PACKAGE_PATH: PACKAGE_SRC.encode("utf-8"),
    SEED_PATH: SEED_SRC.encode("utf-8"),
    LEGACY_PATH: LEGACY_SRC,
    DAO_PATH: DAO_SRC.encode("utf-8"),
    BEAN_PATH: BEAN_SRC.encode("utf-8"),
    POM_PATH: POM_SRC.encode("utf-8"),
}

PENDING_DB = "ORA_PENDING"
GRANTED_DB = "ORA_GRANTED"


def databases_block(authorization_fact_id: str) -> str:
    """The ``databases:`` section the fixtures append LAST to ``landscape.yaml``: one pending, one granted database."""
    return (
        "  databases:\n"
        f"    - id: {PENDING_DB}\n"
        "      access: pending\n"
        "      owner: team-dba\n"
        "      blocker: the read-only account is not released yet\n"
        "      probe_allowed: false\n"
        "      engine: oracle\n"
        "      env: test\n"
        f"    - id: {GRANTED_DB}\n"
        "      access: granted\n"
        "      owner: team-dba\n"
        "      probe_allowed: false\n"
        f"      access_evidence: {authorization_fact_id}\n"
        "      engine: oracle\n"
        "      env: test\n"
    )

DEMO_DATABASES = (
    "  databases:\n"
    '    - id: "OF_ORA"\n'
    '      access: "pending"\n'
    '      owner: "team-dba"\n'
    '      blocker: "The read-only account is not released yet."\n'
    "      probe_allowed: false\n"
    '      engine: "oracle"\n'
    '      env: "produzione"\n'
)
