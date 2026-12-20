// Rif. ultima modifica: OF-1988
package it.demo.of.export;

import it.demo.of.clienti.Customer;
import it.demo.of.fatturazione.Invoice;

import java.math.BigDecimal;
import java.util.Date;

/**
 * Formato di un file di esportazione fatture. Intestazione e chiusura possono restituire null:
 * in quel caso il file non ha la riga corrispondente.
 */
public interface ExportFormatter {

    /** Estensione del file, senza il punto. */
    String estensione();

    String intestazione(Date generazione);

    String formatta(Invoice fattura, Customer cliente);

    String chiusura(int numeroRecord, BigDecimal totale);
}
