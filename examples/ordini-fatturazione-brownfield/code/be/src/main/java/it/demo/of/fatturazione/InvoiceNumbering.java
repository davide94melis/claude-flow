// Rif. ultima modifica: OF-0951
package it.demo.of.fatturazione;

import it.demo.of.common.JdbcUtil;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;

/**
 * Numerazione delle fatture: FT/<anno>/<progressivo a sei cifre>, per esempio FT/2024/000123.
 * Il progressivo riparte da 1 a ogni anno: il massimo si cerca solo fra i numeri dell'anno
 * di emissione, quindi la prima fattura del 2025 e' FT/2025/000001.
 */
public final class InvoiceNumbering {

    private static final String PREFISSO = "FT";

    // SUBSTR parte dalla nona posizione: "FT/2024/" sono otto caratteri.
    private static final String SQL_ULTIMO = "SELECT MAX(TO_NUMBER(SUBSTR(NUM_FATTURA, 9))) FROM FATTURE WHERE NUM_FATTURA LIKE ?";

    private static final Object LOCK = new Object();

    private InvoiceNumbering() {
    }

    /**
     * Prossimo numero libero per l'anno indicato. Va chiamata dentro la transazione di emissione:
     * il numero non e' riservato fino al commit, il lock protegge solo i thread di questa JVM.
     */
    public static String next(Connection con, int anno) throws SQLException {
        if (anno < 2000 || anno > 2099) {
            throw new IllegalArgumentException("Anno di emissione fuori intervallo: " + anno);
        }
        synchronized (LOCK) {
            PreparedStatement ps = con.prepareStatement(SQL_ULTIMO);
            try {
                ps.setString(1, PREFISSO + "/" + anno + "/%");
                ResultSet rs = ps.executeQuery();
                try {
                    long ultimo = 0;
                    if (rs.next()) {
                        ultimo = rs.getLong(1);     // su NULL (nessuna fattura quest'anno) getLong da' 0
                    }
                    return String.format("%s/%d/%06d", PREFISSO, anno, ultimo + 1);
                } finally {
                    JdbcUtil.closeQuietly(rs);
                }
            } finally {
                JdbcUtil.closeQuietly(ps);
            }
        }
    }
}
