// Rif. ultima modifica: OF-1988
package it.demo.of.export.formatters;

import it.demo.of.clienti.Customer;
import it.demo.of.common.AppConfig;
import it.demo.of.common.DateUtil;
import it.demo.of.common.StringUtil;
import it.demo.of.export.ExportFormatter;
import it.demo.of.fatturazione.Invoice;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Date;

/**
 * Tracciato a lunghezza fissa per lo studio contabile: record di 120 caratteri.
 *
 * H  intestazione: tipo(1) data generazione AAAAMMGG(8) destinatario(16), il resto spazi
 * D  fattura: tipo(1) numero(14) data emissione AAAAMMGG(8) partita IVA(11) ragione sociale(30)
 *    imponibile(12) IVA(12) totale(12) sconto(12), importi in centesimi con zeri a sinistra, 8 spazi finali
 * T  chiusura: tipo(1) numero record(6) totale fatture in centesimi(15), il resto spazi
 */
public class FixedWidthFormatter implements ExportFormatter {

    private static final int LUNGHEZZA_RECORD = 120;
    private static final String DESTINATARIO_PREDEFINITO = "STUDIO-CONTABILE";

    public String estensione() {
        return "txt";
    }

    public String intestazione(Date generazione) {
        StringBuilder sb = new StringBuilder();
        sb.append('H');
        sb.append(DateUtil.format(generazione, "yyyyMMdd"));
        sb.append(StringUtil.padRight(AppConfig.get("export.destinatario", DESTINATARIO_PREDEFINITO), 16));
        return completa(sb);
    }

    public String formatta(Invoice fattura, Customer cliente) {
        StringBuilder sb = new StringBuilder();
        sb.append('D');
        sb.append(StringUtil.padRight(fattura.getNumFattura(), 14));
        sb.append(DateUtil.format(fattura.getIssueDate(), "yyyyMMdd"));
        sb.append(StringUtil.padRight(cliente.getPartitaIva(), 11));
        sb.append(StringUtil.padRight(cliente.getCompanyName(), 30));
        sb.append(centesimi(fattura.getImponibile(), 12));
        sb.append(centesimi(fattura.getImportoIva(), 12));
        sb.append(centesimi(fattura.getTotale(), 12));
        sb.append(centesimi(fattura.getImportoSconto(), 12));
        return completa(sb);
    }

    public String chiusura(int numeroRecord, BigDecimal totale) {
        StringBuilder sb = new StringBuilder();
        sb.append('T');
        sb.append(StringUtil.padLeft(Integer.toString(numeroRecord), 6, '0'));
        sb.append(centesimi(totale, 15));
        return completa(sb);
    }

    private static String centesimi(BigDecimal importo, int larghezza) {
        long c = importo == null ? 0L : importo.movePointRight(2).setScale(0, RoundingMode.HALF_UP).longValue();
        if (c < 0) {
            throw new IllegalArgumentException("Il tracciato non ammette importi negativi: " + importo);
        }
        return StringUtil.padLeft(Long.toString(c), larghezza, '0');
    }

    private static String completa(StringBuilder sb) {
        if (sb.length() > LUNGHEZZA_RECORD) {
            throw new IllegalStateException("Record di " + sb.length() + " caratteri, il tracciato ne ammette " + LUNGHEZZA_RECORD);
        }
        while (sb.length() < LUNGHEZZA_RECORD) {
            sb.append(' ');
        }
        return sb.toString();
    }
}
