// Rif. ultima modifica: OF-2204
package it.demo.of.fatturazione;

import it.demo.of.common.JdbcUtil;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

/**
 * Letture e piccoli aggiornamenti su FATTURE e RIGHE_FATTURA. L'emissione (insert di testata e
 * righe) non passa di qui: la scrive InvoiceService dentro la sua transazione.
 */
public class InvoiceDao {

    private static final String SELECT_FATTURA =
            "SELECT ID_FATTURA, NUM_FATTURA, DT_EMIS, ID_CLIENTE, ID_ORDINE, IMPONIBILE, IMPORTO_IVA, "
            + "IMPORTO_SCONTO, TOTALE, DT_SCADENZA, STATO_PAG, FLG_ESPORTATA FROM FATTURE ";

    public Invoice findById(Connection con, long idFattura) throws SQLException {
        PreparedStatement ps = con.prepareStatement(SELECT_FATTURA + "WHERE ID_FATTURA = ?");
        try {
            ps.setLong(1, idFattura);
            ResultSet rs = ps.executeQuery();
            try {
                if (!rs.next()) {
                    return null;
                }
                Invoice fattura = map(rs);
                fattura.setRighe(loadRighe(con, idFattura));
                return fattura;
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    /** Fatture non ancora passate allo studio contabile, in ordine di emissione. */
    public List<Invoice> findDaEsportare(Connection con) throws SQLException {
        List<Invoice> fatture = new ArrayList<Invoice>();
        PreparedStatement ps = con.prepareStatement(SELECT_FATTURA + "WHERE FLG_ESPORTATA = 'N' ORDER BY DT_EMIS, ID_FATTURA");
        try {
            ResultSet rs = ps.executeQuery();
            try {
                while (rs.next()) {
                    fatture.add(map(rs));
                }
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
        return fatture;
    }

    public boolean esisteFatturaPerOrdine(Connection con, long idOrdine) throws SQLException {
        PreparedStatement ps = con.prepareStatement("SELECT COUNT(*) FROM FATTURE WHERE ID_ORDINE = ?");
        try {
            ps.setLong(1, idOrdine);
            ResultSet rs = ps.executeQuery();
            try {
                rs.next();
                return rs.getInt(1) > 0;
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    /** Descrizione e aliquota IVA correnti dell'articolo, da copiare sulla riga di fattura. */
    public void completaDaArticolo(Connection con, InvoiceLine riga) throws SQLException {
        PreparedStatement ps = con.prepareStatement("SELECT DESCRIZIONE, ALIQ_IVA FROM ARTICOLI WHERE ID_ARTICOLO = ?");
        try {
            ps.setLong(1, riga.getIdArticolo());
            ResultSet rs = ps.executeQuery();
            try {
                if (rs.next()) {
                    riga.setDescrizione(rs.getString("DESCRIZIONE"));
                    riga.setAliqIva(rs.getBigDecimal("ALIQ_IVA"));
                }
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public int segnaPagata(Connection con, long idFattura) throws SQLException {
        PreparedStatement ps = con.prepareStatement("UPDATE FATTURE SET STATO_PAG = 'P' WHERE ID_FATTURA = ? AND STATO_PAG = 'A'");
        try {
            ps.setLong(1, idFattura);
            return ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public int segnaEsportata(Connection con, long idFattura) throws SQLException {
        PreparedStatement ps = con.prepareStatement("UPDATE FATTURE SET FLG_ESPORTATA = 'S' WHERE ID_FATTURA = ? AND FLG_ESPORTATA = 'N'");
        try {
            ps.setLong(1, idFattura);
            return ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    private List<InvoiceLine> loadRighe(Connection con, long idFattura) throws SQLException {
        List<InvoiceLine> righe = new ArrayList<InvoiceLine>();
        PreparedStatement ps = con.prepareStatement(
                "SELECT ID_RIGA_FAT, ID_FATTURA, NUM_RIGA, ID_ARTICOLO, DESCRIZIONE, QTA, PREZZO_UNIT, "
                + "SCONTO, IMPONIBILE_RIGA, ALIQ_IVA FROM RIGHE_FATTURA WHERE ID_FATTURA = ? ORDER BY NUM_RIGA");
        try {
            ps.setLong(1, idFattura);
            ResultSet rs = ps.executeQuery();
            try {
                while (rs.next()) {
                    InvoiceLine riga = new InvoiceLine();
                    riga.setIdRigaFat(rs.getLong("ID_RIGA_FAT"));
                    riga.setIdFattura(rs.getLong("ID_FATTURA"));
                    riga.setNumRiga(rs.getInt("NUM_RIGA"));
                    riga.setIdArticolo(rs.getLong("ID_ARTICOLO"));
                    riga.setDescrizione(rs.getString("DESCRIZIONE"));
                    riga.setQta(rs.getInt("QTA"));
                    riga.setPrezzoUnit(rs.getBigDecimal("PREZZO_UNIT"));
                    riga.setSconto(rs.getBigDecimal("SCONTO"));
                    riga.setImponibileRiga(rs.getBigDecimal("IMPONIBILE_RIGA"));
                    riga.setAliqIva(rs.getBigDecimal("ALIQ_IVA"));
                    righe.add(riga);
                }
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
        return righe;
    }

    private Invoice map(ResultSet rs) throws SQLException {
        Invoice f = new Invoice();
        f.setIdFattura(rs.getLong("ID_FATTURA"));
        f.setNumFattura(rs.getString("NUM_FATTURA"));
        f.setIssueDate(rs.getTimestamp("DT_EMIS"));
        f.setIdCliente(rs.getLong("ID_CLIENTE"));
        f.setIdOrdine(rs.getLong("ID_ORDINE"));
        f.setImponibile(nonNullo(rs.getBigDecimal("IMPONIBILE")));
        f.setImportoIva(nonNullo(rs.getBigDecimal("IMPORTO_IVA")));
        f.setImportoSconto(nonNullo(rs.getBigDecimal("IMPORTO_SCONTO")));
        f.setTotale(nonNullo(rs.getBigDecimal("TOTALE")));
        f.setDtScadenza(rs.getTimestamp("DT_SCADENZA"));
        f.setStatoPag(rs.getString("STATO_PAG"));
        f.setFlgEsportata(rs.getString("FLG_ESPORTATA"));
        return f;
    }

    private static BigDecimal nonNullo(BigDecimal valore) {
        return valore == null ? BigDecimal.ZERO : valore;
    }
}
