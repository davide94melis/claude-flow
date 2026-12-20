// Rif. ultima modifica: OF-2204
package it.demo.of.fatturazione;

import it.demo.of.clienti.Customer;
import it.demo.of.clienti.CustomerDao;
import it.demo.of.common.BusinessException;
import it.demo.of.common.DaoException;
import it.demo.of.common.DateUtil;
import it.demo.of.common.DbConnectionFactory;
import it.demo.of.common.JdbcUtil;
import it.demo.of.common.NotificationService;
import it.demo.of.common.SequenceUtil;
import it.demo.of.ordini.Order;
import it.demo.of.ordini.OrderDao;
import it.demo.of.ordini.OrderLine;
import it.demo.of.ordini.OrderStatus;

import java.math.BigDecimal;
import java.sql.CallableStatement;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.sql.Types;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;

/** Fatturazione: emissione della fattura da un ordine evaso e registrazione dei pagamenti. */
public class InvoiceService {

    private final OrderDao orderDao = new OrderDao();
    private final CustomerDao customerDao = new CustomerDao();
    private final InvoiceDao invoiceDao = new InvoiceDao();
    private final NotificationService notificationService = new NotificationService();

    /**
     * Emette la fattura di un ordine evaso. Testata, righe, sconti e passaggio dell'ordine a FT
     * stanno in una sola transazione: o c'e' tutto o non c'e' niente.
     */
    public Invoice emettiFattura(long idOrdine, Date dataEmissione, String utente) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            con.setAutoCommit(false);

            Order ordine = orderDao.findById(con, idOrdine);
            if (ordine == null) {
                throw new BusinessException("ORDINE_INESISTENTE", "Ordine " + idOrdine + " inesistente");
            }
            if (!ordine.getStato().canMoveTo(OrderStatus.FATTURATO)) {
                throw new BusinessException("ORDINE_NON_FATTURABILE",
                        "L'ordine " + ordine.getNumOrdine() + " e' in stato " + ordine.getStato().getCodice());
            }
            if (invoiceDao.esisteFatturaPerOrdine(con, idOrdine)) {
                throw new BusinessException("FATTURA_GIA_EMESSA", "L'ordine " + ordine.getNumOrdine() + " ha gia' una fattura");
            }
            Customer cliente = customerDao.findById(con, ordine.getCodCli());
            if (cliente == null || !cliente.isAttivo()) {
                throw new BusinessException("CLIENTE_NON_FATTURABILE", "Cliente " + ordine.getCodCli() + " assente o non attivo");
            }
            List<OrderLine> righeOrdine = orderDao.loadRighe(con, idOrdine);
            if (righeOrdine.isEmpty()) {
                throw new BusinessException("ORDINE_SENZA_RIGHE", "L'ordine " + ordine.getNumOrdine() + " non ha righe");
            }

            Date emissione = dataEmissione == null ? DateUtil.today() : dataEmissione;
            Invoice fattura = new Invoice();
            fattura.setIdFattura(SequenceUtil.nextVal(con, "SEQ_FATTURE"));
            fattura.setNumFattura(InvoiceNumbering.next(con, DateUtil.year(emissione)));
            fattura.setIssueDate(emissione);
            fattura.setIdCliente(cliente.getIdCliente());
            fattura.setIdOrdine(idOrdine);
            fattura.setDtScadenza(PaymentTerms.calcolaScadenza(cliente.getTipoPag(), emissione));

            PreparedStatement psFattura = con.prepareStatement(
                    "INSERT INTO FATTURE (ID_FATTURA, NUM_FATTURA, DT_EMIS, ID_CLIENTE, ID_ORDINE, "
                    + "IMPONIBILE, IMPORTO_IVA, IMPORTO_SCONTO, TOTALE, DT_SCADENZA, STATO_PAG, FLG_ESPORTATA) "
                    + "VALUES (?, ?, ?, ?, ?, 0, 0, 0, 0, ?, 'A', 'N')");
            try {
                psFattura.setLong(1, fattura.getIdFattura());
                psFattura.setString(2, fattura.getNumFattura());
                psFattura.setTimestamp(3, DateUtil.toTimestamp(emissione));
                psFattura.setLong(4, fattura.getIdCliente());
                psFattura.setLong(5, idOrdine);
                psFattura.setTimestamp(6, DateUtil.toTimestamp(fattura.getDtScadenza()));
                psFattura.executeUpdate();
            } finally {
                JdbcUtil.closeQuietly(psFattura);
            }

            // Lo sconto fedelta' lo calcola il package PKG_FATTURAZIONE: restituisce l'importo in euro.
            CallableStatement csSconto = con.prepareCall("{? = call PKG_FATTURAZIONE.CALCOLA_SCONTO(?, ?, ?)}");
            PreparedStatement psRiga = con.prepareStatement(
                    "INSERT INTO RIGHE_FATTURA (ID_RIGA_FAT, ID_FATTURA, NUM_RIGA, ID_ARTICOLO, DESCRIZIONE, QTA, "
                    + "PREZZO_UNIT, SCONTO, IMPONIBILE_RIGA, ALIQ_IVA) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
            List<InvoiceLine> righe = new ArrayList<InvoiceLine>();
            try {
                csSconto.registerOutParameter(1, Types.NUMERIC);
                for (OrderLine ro : righeOrdine) {
                    InvoiceLine riga = new InvoiceLine();
                    riga.setIdRigaFat(SequenceUtil.nextVal(con, "SEQ_RIGHE_FATTURA"));
                    riga.setIdFattura(fattura.getIdFattura());
                    riga.setNumRiga(ro.getNumRiga());
                    riga.setIdArticolo(ro.getIdArt());
                    riga.setQta(ro.getQta());
                    riga.setPrezzoUnit(ro.getPrezzoUnit());
                    invoiceDao.completaDaArticolo(con, riga);
                    if (riga.getAliqIva() == null) {
                        throw new BusinessException("ARTICOLO_INESISTENTE", "Articolo " + ro.getIdArt() + " non piu' in anagrafica");
                    }

                    csSconto.setLong(2, cliente.getIdCliente());
                    csSconto.setLong(3, ro.getIdArt());
                    csSconto.setBigDecimal(4, ro.getImporto());
                    csSconto.execute();
                    BigDecimal sconto = csSconto.getBigDecimal(1);
                    riga.setSconto(sconto == null ? BigDecimal.ZERO : sconto);
                    riga.setImponibileRiga(VatCalculator.imponibileRiga(riga.getQta(), riga.getPrezzoUnit(), riga.getSconto()));

                    psRiga.setLong(1, riga.getIdRigaFat());
                    psRiga.setLong(2, riga.getIdFattura());
                    psRiga.setInt(3, riga.getNumRiga());
                    psRiga.setLong(4, riga.getIdArticolo());
                    psRiga.setString(5, riga.getDescrizione());
                    psRiga.setInt(6, riga.getQta());
                    psRiga.setBigDecimal(7, riga.getPrezzoUnit());
                    psRiga.setBigDecimal(8, riga.getSconto());
                    psRiga.setBigDecimal(9, riga.getImponibileRiga());
                    psRiga.setBigDecimal(10, riga.getAliqIva());
                    psRiga.executeUpdate();
                    righe.add(riga);
                }
            } finally {
                JdbcUtil.closeQuietly(psRiga);
                JdbcUtil.closeQuietly(csSconto);
            }

            BigDecimal imponibile = VatCalculator.totaleImponibile(righe);
            BigDecimal iva = VatCalculator.calcolaIva(righe);
            fattura.setImponibile(imponibile);
            fattura.setImportoIva(iva);
            fattura.setImportoSconto(VatCalculator.totaleSconto(righe));
            fattura.setTotale(imponibile.add(iva));
            fattura.setRighe(righe);
            InvoiceConsistency.verifica(fattura);

            PreparedStatement psTotali = con.prepareStatement(
                    "UPDATE FATTURE SET IMPONIBILE = ?, IMPORTO_IVA = ?, IMPORTO_SCONTO = ?, TOTALE = ? WHERE ID_FATTURA = ?");
            try {
                psTotali.setBigDecimal(1, fattura.getImponibile());
                psTotali.setBigDecimal(2, fattura.getImportoIva());
                psTotali.setBigDecimal(3, fattura.getImportoSconto());
                psTotali.setBigDecimal(4, fattura.getTotale());
                psTotali.setLong(5, fattura.getIdFattura());
                psTotali.executeUpdate();
            } finally {
                JdbcUtil.closeQuietly(psTotali);
            }

            PreparedStatement psOrdine = con.prepareStatement("UPDATE ORDINI SET STATO = 'FT' WHERE ID_ORDINE = ? AND STATO = 'EV'");
            try {
                psOrdine.setLong(1, idOrdine);
                if (psOrdine.executeUpdate() != 1) {
                    throw new BusinessException("ORDINE_MODIFICATO", "L'ordine " + ordine.getNumOrdine() + " e' stato modificato da un altro utente");
                }
            } finally {
                JdbcUtil.closeQuietly(psOrdine);
            }

            con.commit();
            System.out.println("Fattura " + fattura.getNumFattura() + " emessa da " + utente + " per l'ordine " + ordine.getNumOrdine());
            notificationService.inviaFatturaEmessa(cliente.getEmail(), fattura.getNumFattura(), fattura.getTotale());
            return fattura;
        } catch (SQLException e) {
            try {
                if (con != null) {
                    con.rollback();
                }
            } catch (SQLException e2) {
                System.err.println("InvoiceService: rollback fallito: " + e2.getMessage());
            }
            throw new DaoException("Emissione della fattura per l'ordine " + idOrdine + " fallita", e);
        } catch (RuntimeException e) {
            try {
                if (con != null) {
                    con.rollback();
                }
            } catch (SQLException e2) {
                System.err.println("InvoiceService: rollback fallito: " + e2.getMessage());
            }
            throw e;
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    /** Emette le fatture di tutti gli ordini evasi; un ordine che non si puo' fatturare non ferma gli altri. */
    public List<Invoice> emettiTutte(Date dataEmissione, String utente) {
        List<Invoice> emesse = new ArrayList<Invoice>();
        for (Order ordine : ordiniDaFatturare()) {
            try {
                emesse.add(emettiFattura(ordine.getIdOrdine(), dataEmissione, utente));
            } catch (BusinessException e) {
                System.err.println("Ordine " + ordine.getNumOrdine() + " saltato: " + e.getCodice());
            }
        }
        return emesse;
    }

    /** Ordini evasi in attesa di fattura (maschera "Fatture da emettere"). */
    public List<Order> ordiniDaFatturare() {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            return orderDao.search(con, null, OrderStatus.EVASO, null, null);
        } catch (SQLException e) {
            throw new DaoException("Lettura degli ordini da fatturare fallita", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    public Invoice findById(long idFattura) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            Invoice fattura = invoiceDao.findById(con, idFattura);
            if (fattura == null) {
                throw new BusinessException("FATTURA_INESISTENTE", "Fattura " + idFattura + " inesistente");
            }
            return fattura;
        } catch (SQLException e) {
            throw new DaoException("Lettura della fattura " + idFattura + " fallita", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    public void registraPagamento(long idFattura) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            Invoice fattura = invoiceDao.findById(con, idFattura);
            if (fattura == null) {
                throw new BusinessException("FATTURA_INESISTENTE", "Fattura " + idFattura + " inesistente");
            }
            if (!fattura.isAperta()) {
                throw new BusinessException("FATTURA_GIA_PAGATA", "La fattura " + fattura.getNumFattura() + " risulta gia' pagata");
            }
            if (invoiceDao.segnaPagata(con, idFattura) != 1) {
                throw new BusinessException("FATTURA_MODIFICATA", "La fattura " + fattura.getNumFattura() + " e' stata modificata da un altro utente");
            }
        } catch (SQLException e) {
            throw new DaoException("Registrazione del pagamento fallita per la fattura " + idFattura, e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }
}
