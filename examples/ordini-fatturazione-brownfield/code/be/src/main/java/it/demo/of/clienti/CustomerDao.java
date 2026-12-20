// Rif. ultima modifica: OF-1590
package it.demo.of.clienti;

import it.demo.of.common.JdbcUtil;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

/** Accesso a CLIENTI. Il mapping colonne/campi sta tutto in map() e in bind(). */
public class CustomerDao {

    private static final String SELECT_CLIENTE =
            "SELECT ID_CLIENTE, RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN, "
            + "INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, DT_INSERIMENTO, FLG_ATTIVO, NOTE "
            + "FROM CLIENTI ";

    public Customer findById(Connection con, long idCliente) throws SQLException {
        PreparedStatement ps = con.prepareStatement(SELECT_CLIENTE + "WHERE ID_CLIENTE = ?");
        try {
            ps.setLong(1, idCliente);
            ResultSet rs = ps.executeQuery();
            try {
                return rs.next() ? map(rs) : null;
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public List<Customer> findAttivi(Connection con) throws SQLException {
        List<Customer> clienti = new ArrayList<Customer>();
        PreparedStatement ps = con.prepareStatement(SELECT_CLIENTE + "WHERE FLG_ATTIVO = 'S' ORDER BY RAG_SOC");
        try {
            ResultSet rs = ps.executeQuery();
            try {
                while (rs.next()) {
                    clienti.add(map(rs));
                }
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
        return clienti;
    }

    public void insert(Connection con, Customer c) throws SQLException {
        PreparedStatement ps = con.prepareStatement(
                "INSERT INTO CLIENTI (RAG_SOC, COD_FISCALE, PARTITA_IVA, REFERENTE, EMAIL, IBAN, "
                + "INDIRIZZO, CAP, CITTA, PROV, TIPO_PAG, FIDO, FLG_ATTIVO, NOTE, ID_CLIENTE) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
        try {
            int next = bind(ps, c);
            ps.setLong(next, c.getIdCliente());
            ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public int update(Connection con, Customer c) throws SQLException {
        PreparedStatement ps = con.prepareStatement(
                "UPDATE CLIENTI SET RAG_SOC = ?, COD_FISCALE = ?, PARTITA_IVA = ?, REFERENTE = ?, EMAIL = ?, "
                + "IBAN = ?, INDIRIZZO = ?, CAP = ?, CITTA = ?, PROV = ?, TIPO_PAG = ?, FIDO = ?, "
                + "FLG_ATTIVO = ?, NOTE = ? WHERE ID_CLIENTE = ?");
        try {
            int next = bind(ps, c);
            ps.setLong(next, c.getIdCliente());
            return ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    /** Totale delle fatture aperte (STATO_PAG = 'A'): la parte "gia' fatturato" dell'esposizione. */
    public BigDecimal sommaFattureAperte(Connection con, long idCliente) throws SQLException {
        return somma(con, "SELECT NVL(SUM(TOTALE), 0) FROM FATTURE WHERE ID_CLIENTE = ? AND STATO_PAG = 'A'", idCliente);
    }

    /** Ordini confermati o evasi e non ancora fatturati: la parte "in corso" dell'esposizione. */
    public BigDecimal sommaOrdiniInCorso(Connection con, long idCliente) throws SQLException {
        return somma(con, "SELECT NVL(SUM(TOT_ORDINE), 0) FROM ORDINI WHERE COD_CLI = ? AND STATO IN ('CF', 'EV')", idCliente);
    }

    private BigDecimal somma(Connection con, String sql, long idCliente) throws SQLException {
        PreparedStatement ps = con.prepareStatement(sql);
        try {
            ps.setLong(1, idCliente);
            ResultSet rs = ps.executeQuery();
            try {
                rs.next();
                BigDecimal totale = rs.getBigDecimal(1);
                return totale == null ? BigDecimal.ZERO : totale;
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    private Customer map(ResultSet rs) throws SQLException {
        Customer c = new Customer();
        c.setIdCliente(rs.getLong("ID_CLIENTE"));
        c.setCompanyName(rs.getString("RAG_SOC"));
        c.setCodFiscale(rs.getString("COD_FISCALE"));
        c.setPartitaIva(rs.getString("PARTITA_IVA"));
        c.setReferente(rs.getString("REFERENTE"));
        c.setEmail(rs.getString("EMAIL"));
        c.setIban(rs.getString("IBAN"));
        c.setIndirizzo(rs.getString("INDIRIZZO"));
        c.setCap(rs.getString("CAP"));
        c.setCitta(rs.getString("CITTA"));
        c.setProv(rs.getString("PROV"));
        c.setTipoPag(rs.getString("TIPO_PAG"));
        BigDecimal fido = rs.getBigDecimal("FIDO");
        c.setCreditLimit(fido == null ? BigDecimal.ZERO : fido);
        c.setDtInserimento(rs.getTimestamp("DT_INSERIMENTO"));
        c.setFlgAttivo(rs.getString("FLG_ATTIVO"));
        c.setNote(rs.getString("NOTE"));
        return c;
    }

    /** Lega i quattordici campi comuni a insert e update; restituisce l'indice del prossimo parametro. */
    private int bind(PreparedStatement ps, Customer c) throws SQLException {
        ps.setString(1, c.getCompanyName());
        ps.setString(2, c.getCodFiscale());
        ps.setString(3, c.getPartitaIva());
        ps.setString(4, c.getReferente());
        ps.setString(5, c.getEmail());
        ps.setString(6, c.getIban());
        ps.setString(7, c.getIndirizzo());
        ps.setString(8, c.getCap());
        ps.setString(9, c.getCitta());
        ps.setString(10, c.getProv());
        ps.setString(11, c.getTipoPag());
        ps.setBigDecimal(12, c.getCreditLimit());
        ps.setString(13, c.getFlgAttivo());
        ps.setString(14, c.getNote());
        return 15;
    }
}
