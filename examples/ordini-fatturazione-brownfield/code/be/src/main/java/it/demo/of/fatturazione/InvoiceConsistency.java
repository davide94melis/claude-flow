// Rif. ultima modifica: OF-2204
package it.demo.of.fatturazione;

import it.demo.of.common.BusinessException;

import java.math.BigDecimal;

/** Controlli di coerenza sulla fattura appena composta, prima del commit: righe e totali devono quadrare. */
public final class InvoiceConsistency {

    private static final BigDecimal TOLLERANZA = new BigDecimal("0.01");

    private InvoiceConsistency() {
    }

    public static void verifica(Invoice fattura) {
        if (fattura == null || fattura.getRighe() == null || fattura.getRighe().isEmpty()) {
            throw incoerente("fattura senza righe");
        }
        String numero = fattura.getNumFattura();
        if (numero == null || !numero.matches("FT/\\d{4}/\\d{6}")) {
            throw incoerente("numero non conforme: " + numero);
        }
        if (fattura.getDtScadenza() != null && fattura.getDtScadenza().before(fattura.getIssueDate())) {
            throw incoerente("scadenza precedente alla data di emissione");
        }
        BigDecimal sommaRighe = BigDecimal.ZERO;
        for (InvoiceLine riga : fattura.getRighe()) {
            if (riga.getQta() <= 0 || riga.getPrezzoUnit() == null || riga.getPrezzoUnit().signum() < 0) {
                throw incoerente("riga " + riga.getNumRiga() + " con quantita' o prezzo non validi");
            }
            if (riga.getSconto() == null || riga.getSconto().signum() < 0) {
                throw incoerente("riga " + riga.getNumRiga() + " con sconto mancante o negativo");
            }
            BigDecimal lordo = riga.getPrezzoUnit().multiply(BigDecimal.valueOf(riga.getQta()));
            if (riga.getSconto().compareTo(lordo) > 0) {
                throw incoerente("riga " + riga.getNumRiga() + ": lo sconto supera l'importo");
            }
            BigDecimal atteso = VatCalculator.imponibileRiga(riga.getQta(), riga.getPrezzoUnit(), riga.getSconto());
            if (riga.getImponibileRiga() == null || differisce(atteso, riga.getImponibileRiga())) {
                throw incoerente("riga " + riga.getNumRiga() + ": imponibile diverso da quantita' per prezzo meno sconto");
            }
            if (!VatCalculator.aliquotaAmmessa(riga.getAliqIva())) {
                throw incoerente("riga " + riga.getNumRiga() + ": aliquota IVA non ammessa");
            }
            sommaRighe = sommaRighe.add(riga.getImponibileRiga());
        }
        if (differisce(sommaRighe, fattura.getImponibile())) {
            throw incoerente("l'imponibile di testata non e' la somma delle righe");
        }
        if (differisce(fattura.getImponibile().add(fattura.getImportoIva()), fattura.getTotale())) {
            throw incoerente("il totale non e' imponibile piu' IVA");
        }
        if (fattura.getTotale().signum() < 0) {
            throw incoerente("totale negativo");
        }
    }

    private static boolean differisce(BigDecimal a, BigDecimal b) {
        return a.subtract(b).abs().compareTo(TOLLERANZA) > 0;
    }

    private static BusinessException incoerente(String dettaglio) {
        return new BusinessException("FATTURA_INCOERENTE", "Fattura incoerente: " + dettaglio);
    }
}
