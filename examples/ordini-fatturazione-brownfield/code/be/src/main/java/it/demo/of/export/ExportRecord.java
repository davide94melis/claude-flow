// Rif. ultima modifica: OF-1988
package it.demo.of.export;

import it.demo.of.clienti.Customer;
import it.demo.of.fatturazione.Invoice;

/** Una fattura con il suo cliente, pronta per essere scritta su file. */
public class ExportRecord {

    private final Invoice fattura;
    private final Customer cliente;

    public ExportRecord(Invoice fattura, Customer cliente) {
        this.fattura = fattura;
        this.cliente = cliente;
    }

    public Invoice getFattura() {
        return fattura;
    }

    public Customer getCliente() {
        return cliente;
    }
}
