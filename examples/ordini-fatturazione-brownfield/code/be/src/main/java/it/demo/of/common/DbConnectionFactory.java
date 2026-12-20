// Rif. ultima modifica: OF-1733
package it.demo.of.common;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.Properties;

/**
 * Apre le connessioni JDBC verso lo schema OFAPP. Niente pool: ogni servizio apre
 * la sua connessione e la chiude nel finally.
 */
public final class DbConnectionFactory {

    private static final String DRIVER = "oracle.jdbc.OracleDriver";

    private DbConnectionFactory() {
    }

    public static Connection open() throws SQLException {
        Properties props = AppConfig.load();
        try {
            Class.forName(DRIVER);
        } catch (ClassNotFoundException e) {
            throw new DaoException("Driver Oracle non trovato nel classpath", e);
        }
        String nomeVariabile = props.getProperty("db.password.env", "OF_DB_PASSWORD");
        String password = System.getenv(nomeVariabile);
        if (password == null) {
            throw new DaoException("Password del database non impostata: manca la variabile " + nomeVariabile, null);
        }
        Connection con = DriverManager.getConnection(props.getProperty("db.url"), props.getProperty("db.user"), password);
        con.setAutoCommit(true);
        return con;
    }
}
