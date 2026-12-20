// Rif. ultima modifica: OF-1874
package it.demo.of.fatturazione;

import it.demo.of.common.BusinessException;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/** Imponibili e IVA di una fattura. L'IVA si calcola per aliquota sul totale imponibile, non riga per riga. */
public final class VatCalculator {

    private static final BigDecimal CENTO = new BigDecimal("100");

    private VatCalculator() {
    }

    /** Imponibile di riga: quantita' per prezzo meno lo sconto, mai sotto zero, a due decimali. */
    public static BigDecimal imponibileRiga(int qta, BigDecimal prezzoUnit, BigDecimal sconto) {
        if (prezzoUnit == null || qta <= 0) {
            return BigDecimal.ZERO;
        }
        BigDecimal netto = prezzoUnit.multiply(BigDecimal.valueOf(qta));
        if (sconto != null) {
            netto = netto.subtract(sconto);
        }
        if (netto.signum() < 0) {
            netto = BigDecimal.ZERO;
        }
        return netto.setScale(2, RoundingMode.HALF_UP);
    }

    /** Aliquote in uso: 22, 10, 5 e 4 per cento, piu' lo zero per le operazioni esenti. */
    public static boolean aliquotaAmmessa(BigDecimal aliquota) {
        if (aliquota == null) {
            return false;
        }
        return aliquota.compareTo(BigDecimal.ZERO) == 0
                || aliquota.compareTo(new BigDecimal("4")) == 0
                || aliquota.compareTo(new BigDecimal("5")) == 0
                || aliquota.compareTo(new BigDecimal("10")) == 0
                || aliquota.compareTo(new BigDecimal("22")) == 0;
    }

    public static BigDecimal totaleImponibile(List<InvoiceLine> righe) {
        BigDecimal totale = BigDecimal.ZERO;
        for (InvoiceLine riga : righe) {
            if (riga.getImponibileRiga() != null) {
                totale = totale.add(riga.getImponibileRiga());
            }
        }
        return totale;
    }

    public static BigDecimal totaleSconto(List<InvoiceLine> righe) {
        BigDecimal totale = BigDecimal.ZERO;
        for (InvoiceLine riga : righe) {
            if (riga.getSconto() != null) {
                totale = totale.add(riga.getSconto());
            }
        }
        return totale;
    }

    /** IVA dovuta: raggruppa gli imponibili per aliquota e arrotonda una volta per gruppo. */
    public static BigDecimal calcolaIva(List<InvoiceLine> righe) {
        Map<BigDecimal, BigDecimal> perAliquota = new TreeMap<BigDecimal, BigDecimal>();
        for (InvoiceLine riga : righe) {
            BigDecimal aliquota = riga.getAliqIva();
            if (!aliquotaAmmessa(aliquota)) {
                throw new BusinessException("ALIQUOTA_NON_AMMESSA",
                        "Aliquota IVA non ammessa sulla riga " + riga.getNumRiga() + ": " + aliquota);
            }
            BigDecimal gia = perAliquota.get(aliquota);
            BigDecimal imponibile = riga.getImponibileRiga() == null ? BigDecimal.ZERO : riga.getImponibileRiga();
            perAliquota.put(aliquota, gia == null ? imponibile : gia.add(imponibile));
        }
        BigDecimal iva = BigDecimal.ZERO;
        for (Map.Entry<BigDecimal, BigDecimal> gruppo : perAliquota.entrySet()) {
            if (gruppo.getKey().signum() == 0) {
                continue;       // operazioni esenti: nessuna imposta
            }
            iva = iva.add(gruppo.getValue().multiply(gruppo.getKey()).divide(CENTO, 2, RoundingMode.HALF_UP));
        }
        return iva;
    }
}
