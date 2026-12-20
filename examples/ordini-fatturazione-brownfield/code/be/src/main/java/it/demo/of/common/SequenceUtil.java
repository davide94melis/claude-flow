// Rif. ultima modifica: OF-0912
package it.demo.of.common;

import java.sql.Connection;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;

/** Prossimo valore di una sequenza Oracle (SEQ_ORDINI, SEQ_FATTURE, ...). */
public final class SequenceUtil {

    private SequenceUtil() {
    }

    public static long nextVal(Connection con, String sequenza) throws SQLException {
        // il nome finisce nella query: si accettano solo i nomi del nostro schema
        if (sequenza == null || !sequenza.matches("SEQ_[A-Z_]+")) {
            throw new IllegalArgumentException("Nome di sequenza non ammesso: " + sequenza);
        }
        Statement st = con.createStatement();
        try {
            ResultSet rs = st.executeQuery("SELECT " + sequenza + ".NEXTVAL FROM DUAL");
            try {
                rs.next();
                return rs.getLong(1);
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(st);
        }
    }
}
