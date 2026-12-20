// Rif. ultima modifica: OF-2204
package it.demo.of.fatturazione;

import java.math.BigDecimal;

/** Riga di fattura: un campo per ogni colonna di RIGHE_FATTURA. */
public class InvoiceLine {

    private long idRigaFat;                 // RIGHE_FATTURA.ID_RIGA_FAT
    private long idFattura;                 // RIGHE_FATTURA.ID_FATTURA
    private int numRiga;                    // RIGHE_FATTURA.NUM_RIGA
    private long idArticolo;                // RIGHE_FATTURA.ID_ARTICOLO
    private String descrizione;             // RIGHE_FATTURA.DESCRIZIONE
    private int qta;                        // RIGHE_FATTURA.QTA
    private BigDecimal prezzoUnit;          // RIGHE_FATTURA.PREZZO_UNIT
    private BigDecimal sconto;              // RIGHE_FATTURA.SCONTO
    private BigDecimal imponibileRiga;      // RIGHE_FATTURA.IMPONIBILE_RIGA
    private BigDecimal aliqIva;             // RIGHE_FATTURA.ALIQ_IVA

    public long getIdRigaFat() {
        return idRigaFat;
    }

    public void setIdRigaFat(long idRigaFat) {
        this.idRigaFat = idRigaFat;
    }

    public long getIdFattura() {
        return idFattura;
    }

    public void setIdFattura(long idFattura) {
        this.idFattura = idFattura;
    }

    public int getNumRiga() {
        return numRiga;
    }

    public void setNumRiga(int numRiga) {
        this.numRiga = numRiga;
    }

    public long getIdArticolo() {
        return idArticolo;
    }

    public void setIdArticolo(long idArticolo) {
        this.idArticolo = idArticolo;
    }

    public String getDescrizione() {
        return descrizione;
    }

    public void setDescrizione(String descrizione) {
        this.descrizione = descrizione;
    }

    public int getQta() {
        return qta;
    }

    public void setQta(int qta) {
        this.qta = qta;
    }

    public BigDecimal getPrezzoUnit() {
        return prezzoUnit;
    }

    public void setPrezzoUnit(BigDecimal prezzoUnit) {
        this.prezzoUnit = prezzoUnit;
    }

    public BigDecimal getSconto() {
        return sconto;
    }

    public void setSconto(BigDecimal sconto) {
        this.sconto = sconto;
    }

    public BigDecimal getImponibileRiga() {
        return imponibileRiga;
    }

    public void setImponibileRiga(BigDecimal imponibileRiga) {
        this.imponibileRiga = imponibileRiga;
    }

    public BigDecimal getAliqIva() {
        return aliqIva;
    }

    public void setAliqIva(BigDecimal aliqIva) {
        this.aliqIva = aliqIva;
    }
}
