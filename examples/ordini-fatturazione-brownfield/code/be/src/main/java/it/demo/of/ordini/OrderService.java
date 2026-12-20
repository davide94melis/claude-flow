// Rif. ultima modifica: OF-1733
package it.demo.of.ordini;

import it.demo.of.clienti.Customer;
import it.demo.of.clienti.CustomerService;
import it.demo.of.common.BusinessException;
import it.demo.of.common.DaoException;
import it.demo.of.common.DateUtil;
import it.demo.of.common.DbConnectionFactory;
import it.demo.of.common.JdbcUtil;
import it.demo.of.common.NotificationService;
import it.demo.of.common.SequenceUtil;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.Date;
import java.util.List;

/** Ciclo di vita dell'ordine: creazione, conferma, evasione, annullamento. */
public class OrderService {

    private final OrderDao orderDao = new OrderDao();
    private final CustomerService customerService = new CustomerService();
    private final OrderValidator validator = new OrderValidator();
    private final NotificationService notificationService = new NotificationService();

    public Order creaOrdine(long codCli, List<OrderLine> righe, String utente) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            con.setAutoCommit(false);

            Customer cliente = customerService.findById(con, codCli);
            Order ordine = new Order();
            ordine.setCodCli(codCli);
            ordine.setUtenteIns(utente);
            ordine.setDtOrdine(new Date());
            ordine.setStato(OrderStatus.BOZZA);
            ordine.setRighe(righe);
            validator.valida(ordine, cliente);

            BigDecimal totale = BigDecimal.ZERO;
            int numRiga = 1;
            for (OrderLine riga : righe) {
                BigDecimal prezzo = orderDao.prezzoListino(con, riga.getIdArt());
                if (prezzo == null) {
                    throw new BusinessException("ARTICOLO_NON_VENDIBILE",
                            "L'articolo " + riga.getIdArt() + " non esiste o non e' piu' in vendita");
                }
                riga.setNumRiga(numRiga++);
                riga.setPrezzoUnit(prezzo);
                riga.setImporto(prezzo.multiply(BigDecimal.valueOf(riga.getQta())).setScale(2, RoundingMode.HALF_UP));
                totale = totale.add(riga.getImporto());
            }
            ordine.setTotOrdine(totale);
            controllaFido(con, cliente, totale);

            ordine.setIdOrdine(SequenceUtil.nextVal(con, "SEQ_ORDINI"));
            ordine.setNumOrdine("OR" + DateUtil.year(ordine.getDtOrdine()) + "-" + ordine.getIdOrdine());
            orderDao.insert(con, ordine);
            for (OrderLine riga : righe) {
                riga.setIdRiga(SequenceUtil.nextVal(con, "SEQ_RIGHE_ORDINE"));
                riga.setIdOrdine(ordine.getIdOrdine());
                orderDao.insertRiga(con, riga);
            }
            con.commit();
            return ordine;
        } catch (SQLException e) {
            JdbcUtil.rollbackQuietly(con);
            throw new DaoException("Creazione dell'ordine fallita per il cliente " + codCli, e);
        } catch (RuntimeException e) {
            JdbcUtil.rollbackQuietly(con);
            throw e;
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    /**
     * BZ -> CF. Il fido si controlla di nuovo: fra la creazione e la conferma il cliente puo' aver
     * confermato altri ordini. L'ordine e' ancora in bozza, quindi non e' gia' nell'esposizione.
     */
    public void conferma(long idOrdine) {
        Connection con = null;
        Order ordine = null;
        Customer cliente = null;
        try {
            con = DbConnectionFactory.open();
            con.setAutoCommit(false);
            ordine = caricaOrdine(con, idOrdine);
            verificaTransizione(ordine, OrderStatus.CONFERMATO);
            cliente = customerService.findById(con, ordine.getCodCli());
            controllaFido(con, cliente, ordine.getTotOrdine());
            muovi(con, ordine, OrderStatus.CONFERMATO);
            con.commit();
        } catch (SQLException e) {
            JdbcUtil.rollbackQuietly(con);
            throw new DaoException("Conferma dell'ordine " + idOrdine + " fallita", e);
        } catch (RuntimeException e) {
            JdbcUtil.rollbackQuietly(con);
            throw e;
        } finally {
            JdbcUtil.closeQuietly(con);
        }
        notificationService.inviaConfermaOrdine(cliente.getEmail(), ordine.getNumOrdine(), ordine.getTotOrdine());
    }

    /** CF -> EV: la merce e' partita dal magazzino. */
    public void evadi(long idOrdine) {
        cambiaStato(idOrdine, OrderStatus.EVASO);
    }

    /** BZ o CF -> AN. Da EV in poi l'annullamento non e' ammesso: serve una nota di credito. */
    public void annulla(long idOrdine) {
        cambiaStato(idOrdine, OrderStatus.ANNULLATO);
    }

    public Order findById(long idOrdine) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            Order ordine = caricaOrdine(con, idOrdine);
            ordine.setRighe(orderDao.loadRighe(con, idOrdine));
            return ordine;
        } catch (SQLException e) {
            throw new DaoException("Lettura dell'ordine " + idOrdine + " fallita", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    public List<Order> cerca(Long codCli, OrderStatus stato, Date dal, Date al) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            return orderDao.search(con, codCli, stato, dal, al);
        } catch (SQLException e) {
            throw new DaoException("Ricerca ordini fallita", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    private void cambiaStato(long idOrdine, OrderStatus nuovo) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            con.setAutoCommit(false);
            Order ordine = caricaOrdine(con, idOrdine);
            verificaTransizione(ordine, nuovo);
            muovi(con, ordine, nuovo);
            con.commit();
        } catch (SQLException e) {
            JdbcUtil.rollbackQuietly(con);
            throw new DaoException("Cambio di stato dell'ordine " + idOrdine + " fallito", e);
        } catch (RuntimeException e) {
            JdbcUtil.rollbackQuietly(con);
            throw e;
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    private Order caricaOrdine(Connection con, long idOrdine) throws SQLException {
        Order ordine = orderDao.findById(con, idOrdine);
        if (ordine == null) {
            throw new BusinessException("ORDINE_INESISTENTE", "Ordine " + idOrdine + " inesistente");
        }
        return ordine;
    }

    private void verificaTransizione(Order ordine, OrderStatus nuovo) {
        if (!ordine.getStato().canMoveTo(nuovo)) {
            throw new BusinessException("TRANSIZIONE_NON_AMMESSA",
                    "L'ordine " + ordine.getNumOrdine() + " non puo' passare da "
                    + ordine.getStato().getCodice() + " a " + nuovo.getCodice());
        }
    }

    private void muovi(Connection con, Order ordine, OrderStatus nuovo) throws SQLException {
        if (orderDao.updateStato(con, ordine.getIdOrdine(), ordine.getStato(), nuovo) != 1) {
            throw new BusinessException("ORDINE_MODIFICATO",
                    "L'ordine " + ordine.getNumOrdine() + " e' stato modificato da un altro utente");
        }
    }

    /**
     * Rifiuta l'ordine se l'esposizione del cliente piu' il totale supera il fido.
     * Un fido a zero vuol dire "nessun fido": ogni ordine con importo viene rifiutato.
     */
    private void controllaFido(Connection con, Customer cliente, BigDecimal totale) throws SQLException {
        BigDecimal creditLimit = cliente.getCreditLimit();
        BigDecimal esposizione = customerService.calcolaEsposizione(con, cliente.getIdCliente());
        if (esposizione.add(totale).compareTo(creditLimit) > 0) {
            throw new BusinessException("FIDO_SUPERATO",
                    "Fido superato per " + cliente.getCompanyName() + ": esposizione " + esposizione
                    + " piu' ordine " + totale + " contro un fido di " + creditLimit);
        }
    }
}
