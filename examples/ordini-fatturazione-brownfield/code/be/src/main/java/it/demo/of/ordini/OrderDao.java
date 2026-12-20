// Rif. ultima modifica: OF-1466
package it.demo.of.ordini;

import it.demo.of.common.DateUtil;
import it.demo.of.common.JdbcUtil;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;

/**
 * Accesso a ORDINI e RIGHE_ORDINE. Tutti i metodi ricevono la connessione dal chiamante:
 * la transazione la decide il servizio, qui non si fa mai commit.
 */
public class OrderDao {

    // La testata legge anche la ragione sociale: in ORDINI c'e' solo il codice cliente.
    private static final String SELECT_TESTATA =
            "SELECT o.ID_ORDINE, o.NUM_ORDINE, o.COD_CLI, c.RAG_SOC, o.DT_ORDINE, o.DT_CONFERMA, "
            + "o.DT_EVASIONE, o.STATO, o.TOT_ORDINE, o.NOTE, o.UTENTE_INS "
            + "FROM ORDINI o JOIN CLIENTI c ON c.ID_CLIENTE = o.COD_CLI ";

    public Order findById(Connection con, long idOrdine) throws SQLException {
        PreparedStatement ps = con.prepareStatement(SELECT_TESTATA + "WHERE o.ID_ORDINE = ?");
        try {
            ps.setLong(1, idOrdine);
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

    /** Ricerca per la maschera elenco: ogni filtro e' facoltativo. */
    public List<Order> search(Connection con, Long codCli, OrderStatus stato, Date dal, Date al) throws SQLException {
        StringBuilder sql = new StringBuilder(SELECT_TESTATA);
        List<Object> params = new ArrayList<Object>();
        sql.append("WHERE 1 = 1 ");
        if (codCli != null) {
            sql.append("AND o.COD_CLI = ? ");
            params.add(codCli);
        }
        if (stato != null) {
            sql.append("AND o.STATO = ? ");
            params.add(stato.getCodice());
        }
        if (dal != null) {
            sql.append("AND o.DT_ORDINE >= ? ");
            params.add(DateUtil.toTimestamp(dal));
        }
        if (al != null) {
            // il giorno finale e' compreso: si arriva a mezzanotte del giorno dopo
            sql.append("AND o.DT_ORDINE < ? ");
            params.add(DateUtil.toTimestamp(DateUtil.addDays(al, 1)));
        }
        sql.append("ORDER BY o.DT_ORDINE DESC, o.ID_ORDINE DESC");

        List<Order> ordini = new ArrayList<Order>();
        PreparedStatement ps = con.prepareStatement(sql.toString());
        try {
            for (int i = 0; i < params.size(); i++) {
                ps.setObject(i + 1, params.get(i));
            }
            ResultSet rs = ps.executeQuery();
            try {
                while (rs.next()) {
                    ordini.add(map(rs));
                }
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
        return ordini;
    }

    public List<OrderLine> loadRighe(Connection con, long idOrdine) throws SQLException {
        List<OrderLine> righe = new ArrayList<OrderLine>();
        PreparedStatement ps = con.prepareStatement(
                "SELECT ID_RIGA, ID_ORDINE, NUM_RIGA, ID_ART, QTA, PREZZO_UNIT, IMPORTO "
                + "FROM RIGHE_ORDINE WHERE ID_ORDINE = ? ORDER BY NUM_RIGA");
        try {
            ps.setLong(1, idOrdine);
            ResultSet rs = ps.executeQuery();
            try {
                while (rs.next()) {
                    OrderLine riga = new OrderLine();
                    riga.setIdRiga(rs.getLong("ID_RIGA"));
                    riga.setIdOrdine(rs.getLong("ID_ORDINE"));
                    riga.setNumRiga(rs.getInt("NUM_RIGA"));
                    riga.setIdArt(rs.getLong("ID_ART"));
                    riga.setQta(rs.getInt("QTA"));
                    riga.setPrezzoUnit(rs.getBigDecimal("PREZZO_UNIT"));
                    riga.setImporto(rs.getBigDecimal("IMPORTO"));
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

    /** Prezzo di listino di un articolo attivo; null se l'articolo non esiste o non e' piu' venduto. */
    public BigDecimal prezzoListino(Connection con, long idArt) throws SQLException {
        PreparedStatement ps = con.prepareStatement(
                "SELECT PREZZO_LISTINO FROM ARTICOLI WHERE ID_ARTICOLO = ? AND FLG_ATTIVO = 'S'");
        try {
            ps.setLong(1, idArt);
            ResultSet rs = ps.executeQuery();
            try {
                return rs.next() ? rs.getBigDecimal(1) : null;
            } finally {
                JdbcUtil.closeQuietly(rs);
            }
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public void insert(Connection con, Order ordine) throws SQLException {
        PreparedStatement ps = con.prepareStatement(
                "INSERT INTO ORDINI (ID_ORDINE, NUM_ORDINE, COD_CLI, DT_ORDINE, STATO, TOT_ORDINE, NOTE, UTENTE_INS) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?, ?)");
        try {
            ps.setLong(1, ordine.getIdOrdine());
            ps.setString(2, ordine.getNumOrdine());
            ps.setLong(3, ordine.getCodCli());
            ps.setTimestamp(4, DateUtil.toTimestamp(ordine.getDtOrdine()));
            ps.setString(5, ordine.getStato().getCodice());
            ps.setBigDecimal(6, ordine.getTotOrdine());
            ps.setString(7, ordine.getNote());
            ps.setString(8, ordine.getUtenteIns());
            ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    public void insertRiga(Connection con, OrderLine riga) throws SQLException {
        PreparedStatement ps = con.prepareStatement(
                "INSERT INTO RIGHE_ORDINE (ID_RIGA, ID_ORDINE, NUM_RIGA, ID_ART, QTA, PREZZO_UNIT, IMPORTO) "
                + "VALUES (?, ?, ?, ?, ?, ?, ?)");
        try {
            ps.setLong(1, riga.getIdRiga());
            ps.setLong(2, riga.getIdOrdine());
            ps.setInt(3, riga.getNumRiga());
            ps.setLong(4, riga.getIdArt());
            ps.setInt(5, riga.getQta());
            ps.setBigDecimal(6, riga.getPrezzoUnit());
            ps.setBigDecimal(7, riga.getImporto());
            ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    /**
     * Cambia lo stato solo se l'ordine e' ancora in quello atteso (blocco ottimistico).
     * Restituisce le righe toccate: 0 vuol dire che qualcun altro l'ha gia' mosso.
     */
    public int updateStato(Connection con, long idOrdine, OrderStatus atteso, OrderStatus nuovo) throws SQLException {
        String sql = "UPDATE ORDINI SET STATO = ?";
        if (nuovo == OrderStatus.CONFERMATO) {
            sql += ", DT_CONFERMA = SYSDATE";
        } else if (nuovo == OrderStatus.EVASO) {
            sql += ", DT_EVASIONE = SYSDATE";
        }
        sql += " WHERE ID_ORDINE = ? AND STATO = ?";
        PreparedStatement ps = con.prepareStatement(sql);
        try {
            ps.setString(1, nuovo.getCodice());
            ps.setLong(2, idOrdine);
            ps.setString(3, atteso.getCodice());
            return ps.executeUpdate();
        } finally {
            JdbcUtil.closeQuietly(ps);
        }
    }

    private Order map(ResultSet rs) throws SQLException {
        Order o = new Order();
        o.setIdOrdine(rs.getLong("ID_ORDINE"));
        o.setNumOrdine(rs.getString("NUM_ORDINE"));
        o.setCodCli(rs.getLong("COD_CLI"));
        o.setCompanyName(rs.getString("RAG_SOC"));
        o.setDtOrdine(rs.getTimestamp("DT_ORDINE"));
        o.setDtConferma(rs.getTimestamp("DT_CONFERMA"));
        o.setDtEvasione(rs.getTimestamp("DT_EVASIONE"));
        o.setStato(OrderStatus.fromCodice(rs.getString("STATO")));
        BigDecimal totale = rs.getBigDecimal("TOT_ORDINE");
        o.setTotOrdine(totale == null ? BigDecimal.ZERO : totale);
        o.setNote(rs.getString("NOTE"));
        o.setUtenteIns(rs.getString("UTENTE_INS"));
        return o;
    }
}
