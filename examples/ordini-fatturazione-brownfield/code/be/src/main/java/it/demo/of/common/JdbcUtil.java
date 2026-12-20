// Rif. ultima modifica: OF-0912
package it.demo.of.common;

import java.sql.Connection;
import java.sql.SQLException;

/** Chiusure "silenziose" per i finally: un errore in chiusura non deve coprire quello vero. */
public final class JdbcUtil {

    private JdbcUtil() {
    }

    public static void closeQuietly(AutoCloseable risorsa) {
        if (risorsa == null) {
            return;
        }
        try {
            risorsa.close();
        } catch (Exception e) {
            System.err.println("JdbcUtil: chiusura fallita: " + e.getMessage());
        }
    }

    public static void rollbackQuietly(Connection con) {
        if (con == null) {
            return;
        }
        try {
            con.rollback();
        } catch (SQLException e) {
            System.err.println("JdbcUtil: rollback fallito: " + e.getMessage());
        }
    }
}
