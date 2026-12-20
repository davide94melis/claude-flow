// Rif. ultima modifica: OF-1590
package it.demo.of.clienti;

import it.demo.of.common.BusinessException;
import it.demo.of.common.DaoException;
import it.demo.of.common.DbConnectionFactory;
import it.demo.of.common.JdbcUtil;
import it.demo.of.common.SequenceUtil;
import it.demo.of.common.StringUtil;
import it.demo.of.ordini.OrderValidator;

import java.math.BigDecimal;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;

public class CustomerService {

    private final CustomerDao customerDao = new CustomerDao();

    public Customer findById(Connection con, long idCliente) throws SQLException {
        Customer cliente = customerDao.findById(con, idCliente);
        if (cliente == null) {
            throw new BusinessException("CLIENTE_INESISTENTE", "Cliente " + idCliente + " inesistente");
        }
        return cliente;
    }

    /** Clienti attivi per ragione sociale, per l'elenco della maschera di anagrafica. */
    public List<Customer> elencoAttivi() {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            return customerDao.findAttivi(con);
        } catch (SQLException e) {
            throw new DaoException("Lettura dei clienti fallita", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    /**
     * Esposizione del cliente: fatture aperte piu' ordini confermati o evasi non ancora fatturati.
     * Gli ordini in bozza non contano, e un ordine appena fatturato esce dalla seconda somma
     * proprio perche' passa a FT.
     */
    public BigDecimal calcolaEsposizione(Connection con, long idCliente) throws SQLException {
        BigDecimal fatture = customerDao.sommaFattureAperte(con, idCliente);
        BigDecimal ordini = customerDao.sommaOrdiniInCorso(con, idCliente);
        return fatture.add(ordini);
    }

    /** Inserisce o aggiorna un cliente (id = 0 vuol dire nuovo). */
    public Customer salva(Customer cliente) {
        valida(cliente);
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            con.setAutoCommit(false);
            if (cliente.getIdCliente() == 0) {
                cliente.setIdCliente(SequenceUtil.nextVal(con, "SEQ_CLIENTI"));
                if (StringUtil.isBlank(cliente.getFlgAttivo())) {
                    cliente.setFlgAttivo("S");
                }
                customerDao.insert(con, cliente);
            } else if (customerDao.update(con, cliente) != 1) {
                throw new BusinessException("CLIENTE_INESISTENTE", "Cliente " + cliente.getIdCliente() + " inesistente");
            }
            con.commit();
            return cliente;
        } catch (SQLException e) {
            JdbcUtil.rollbackQuietly(con);
            throw new DaoException("Salvataggio del cliente fallito", e);
        } catch (RuntimeException e) {
            JdbcUtil.rollbackQuietly(con);
            throw e;
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    private void valida(Customer cliente) {
        if (cliente == null || StringUtil.isBlank(cliente.getCompanyName())) {
            throw new BusinessException("RAG_SOC_OBBLIGATORIA", "La ragione sociale e' obbligatoria");
        }
        String piva = cliente.getPartitaIva();
        if (!StringUtil.isBlank(piva) && !OrderValidator.isPartitaIvaValida(piva)) {
            throw new BusinessException("PIVA_NON_VALIDA", "Partita IVA non valida: " + piva);
        }
        String tipoPag = cliente.getTipoPag();
        if (!"BA".equals(tipoPag) && !"BV".equals(tipoPag) && !"RB".equals(tipoPag) && !"RD".equals(tipoPag)) {
            throw new BusinessException("TIPO_PAG_NON_VALIDO", "Modalita' di pagamento non valida: " + tipoPag);
        }
        BigDecimal fido = cliente.getCreditLimit();
        if (fido != null && fido.signum() < 0) {
            throw new BusinessException("FIDO_NEGATIVO", "Il fido non puo' essere negativo");
        }
    }
}
