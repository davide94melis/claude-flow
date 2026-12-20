// Rif. ultima modifica: OF-2204
package it.demo.of.fatturazione;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;

/** Testata fattura: un campo per ogni colonna di FATTURE. */
public class Invoice {

    private long idFattura;             // FATTURE.ID_FATTURA
    private String numFattura;          // FATTURE.NUM_FATTURA
    private Date issueDate;             // FATTURE.DT_EMIS
    private long idCliente;             // FATTURE.ID_CLIENTE
    private long idOrdine;              // FATTURE.ID_ORDINE
    private BigDecimal imponibile;      // FATTURE.IMPONIBILE
    private BigDecimal importoIva;      // FATTURE.IMPORTO_IVA
    private BigDecimal importoSconto;   // FATTURE.IMPORTO_SCONTO
    private BigDecimal totale;          // FATTURE.TOTALE
    private Date dtScadenza;            // FATTURE.DT_SCADENZA
    private String statoPag;            // FATTURE.STATO_PAG
    private String flgEsportata;        // FATTURE.FLG_ESPORTATA
    private List<InvoiceLine> righe = new ArrayList<InvoiceLine>();

    public boolean isAperta() {
        return "A".equals(statoPag);
    }

    public long getIdFattura() {
        return idFattura;
    }

    public void setIdFattura(long idFattura) {
        this.idFattura = idFattura;
    }

    public String getNumFattura() {
        return numFattura;
    }

    public void setNumFattura(String numFattura) {
        this.numFattura = numFattura;
    }

    public Date getIssueDate() {
        return issueDate;
    }

    public void setIssueDate(Date issueDate) {
        this.issueDate = issueDate;
    }

    public long getIdCliente() {
        return idCliente;
    }

    public void setIdCliente(long idCliente) {
        this.idCliente = idCliente;
    }

    public long getIdOrdine() {
        return idOrdine;
    }

    public void setIdOrdine(long idOrdine) {
        this.idOrdine = idOrdine;
    }

    public BigDecimal getImponibile() {
        return imponibile;
    }

    public void setImponibile(BigDecimal imponibile) {
        this.imponibile = imponibile;
    }

    public BigDecimal getImportoIva() {
        return importoIva;
    }

    public void setImportoIva(BigDecimal importoIva) {
        this.importoIva = importoIva;
    }

    public BigDecimal getImportoSconto() {
        return importoSconto;
    }

    public void setImportoSconto(BigDecimal importoSconto) {
        this.importoSconto = importoSconto;
    }

    public BigDecimal getTotale() {
        return totale;
    }

    public void setTotale(BigDecimal totale) {
        this.totale = totale;
    }

    public Date getDtScadenza() {
        return dtScadenza;
    }

    public void setDtScadenza(Date dtScadenza) {
        this.dtScadenza = dtScadenza;
    }

    public String getStatoPag() {
        return statoPag;
    }

    public void setStatoPag(String statoPag) {
        this.statoPag = statoPag;
    }

    public String getFlgEsportata() {
        return flgEsportata;
    }

    public void setFlgEsportata(String flgEsportata) {
        this.flgEsportata = flgEsportata;
    }

    public List<InvoiceLine> getRighe() {
        return righe;
    }

    public void setRighe(List<InvoiceLine> righe) {
        this.righe = righe;
    }
}
