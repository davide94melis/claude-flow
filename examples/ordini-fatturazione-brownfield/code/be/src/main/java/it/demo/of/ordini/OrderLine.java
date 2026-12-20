// Rif. ultima modifica: OF-1466
package it.demo.of.ordini;

import java.math.BigDecimal;

/** Riga d'ordine: un campo per ogni colonna di RIGHE_ORDINE. */
public class OrderLine {

    private long idRiga;            // RIGHE_ORDINE.ID_RIGA
    private long idOrdine;          // RIGHE_ORDINE.ID_ORDINE
    private int numRiga;            // RIGHE_ORDINE.NUM_RIGA
    private long idArt;             // RIGHE_ORDINE.ID_ART
    private int qta;                // RIGHE_ORDINE.QTA
    private BigDecimal prezzoUnit;  // RIGHE_ORDINE.PREZZO_UNIT
    private BigDecimal importo;     // RIGHE_ORDINE.IMPORTO

    public long getIdRiga() {
        return idRiga;
    }

    public void setIdRiga(long idRiga) {
        this.idRiga = idRiga;
    }

    public long getIdOrdine() {
        return idOrdine;
    }

    public void setIdOrdine(long idOrdine) {
        this.idOrdine = idOrdine;
    }

    public int getNumRiga() {
        return numRiga;
    }

    public void setNumRiga(int numRiga) {
        this.numRiga = numRiga;
    }

    public long getIdArt() {
        return idArt;
    }

    public void setIdArt(long idArt) {
        this.idArt = idArt;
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

    public BigDecimal getImporto() {
        return importo;
    }

    public void setImporto(BigDecimal importo) {
        this.importo = importo;
    }
}
