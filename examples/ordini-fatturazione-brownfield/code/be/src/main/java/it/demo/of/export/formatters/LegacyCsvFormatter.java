// Rif. ultima modifica: OF-0733
package it.demo.of.export.formatters;

import it.demo.of.clienti.Customer;
import it.demo.of.common.DateUtil;
import it.demo.of.export.ExportFormatter;
import it.demo.of.fatturazione.Invoice;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Date;

/**
 * Formato CSV della prima esportazione (2008), quando le fatture si passavano ad Amministrazione
 * in un foglio Excel. Separatore punto e virgola, decimali con la virgola, date GG/MM/AAAA.
 */
public class LegacyCsvFormatter implements ExportFormatter {

    private static final char SEPARATORE = ';';

    public String estensione() {
        return "csv";
    }

    public String intestazione(Date generazione) {
        return "NUMERO;DATA;CLIENTE;PARTITA IVA;IMPONIBILE;IVA;SCONTO;TOTALE";
    }

    public String formatta(Invoice fattura, Customer cliente) {
        StringBuilder sb = new StringBuilder();
        sb.append(campo(fattura.getNumFattura())).append(SEPARATORE);
        sb.append(DateUtil.format(fattura.getIssueDate(), "dd/MM/yyyy")).append(SEPARATORE);
        sb.append(campo(cliente.getCompanyName())).append(SEPARATORE);
        sb.append(campo(cliente.getPartitaIva())).append(SEPARATORE);
        sb.append(importo(fattura.getImponibile())).append(SEPARATORE);
        sb.append(importo(fattura.getImportoIva())).append(SEPARATORE);
        sb.append(importo(fattura.getImportoSconto())).append(SEPARATORE);
        sb.append(importo(fattura.getTotale()));
        return sb.toString();
    }

    public String chiusura(int numeroRecord, BigDecimal totale) {
        return null;    // il CSV non ha riga di chiusura: Excel la contava da solo
    }

    private static String campo(String valore) {
        if (valore == null) {
            return "";
        }
        String pulito = valore.replace('"', '\'');
        return pulito.indexOf(SEPARATORE) >= 0 ? "\"" + pulito + "\"" : pulito;
    }

    private static String importo(BigDecimal valore) {
        if (valore == null) {
            return "0,00";
        }
        return valore.setScale(2, RoundingMode.HALF_UP).toPlainString().replace('.', ',');
    }
}
