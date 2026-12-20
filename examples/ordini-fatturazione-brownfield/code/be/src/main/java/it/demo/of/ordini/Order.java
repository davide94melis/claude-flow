// Rif. ultima modifica: OF-1466
package it.demo.of.ordini;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;

/** Testata d'ordine: un campo per ogni colonna di ORDINI, piu' la ragione sociale della join. */
public class Order {

    private long idOrdine;          // ORDINI.ID_ORDINE
    private String numOrdine;       // ORDINI.NUM_ORDINE
    private long codCli;            // ORDINI.COD_CLI
    private String companyName;     // CLIENTI.RAG_SOC, solo in lettura (join di OrderDao)
    private Date dtOrdine;          // ORDINI.DT_ORDINE
    private Date dtConferma;        // ORDINI.DT_CONFERMA
    private Date dtEvasione;        // ORDINI.DT_EVASIONE
    private OrderStatus stato;      // ORDINI.STATO
    private BigDecimal totOrdine;   // ORDINI.TOT_ORDINE
    private String note;            // ORDINI.NOTE
    private String utenteIns;       // ORDINI.UTENTE_INS
    private List<OrderLine> righe = new ArrayList<OrderLine>();

    public long getIdOrdine() {
        return idOrdine;
    }

    public void setIdOrdine(long idOrdine) {
        this.idOrdine = idOrdine;
    }

    public String getNumOrdine() {
        return numOrdine;
    }

    public void setNumOrdine(String numOrdine) {
        this.numOrdine = numOrdine;
    }

    public long getCodCli() {
        return codCli;
    }

    public void setCodCli(long codCli) {
        this.codCli = codCli;
    }

    public String getCompanyName() {
        return companyName;
    }

    public void setCompanyName(String companyName) {
        this.companyName = companyName;
    }

    public Date getDtOrdine() {
        return dtOrdine;
    }

    public void setDtOrdine(Date dtOrdine) {
        this.dtOrdine = dtOrdine;
    }

    public Date getDtConferma() {
        return dtConferma;
    }

    public void setDtConferma(Date dtConferma) {
        this.dtConferma = dtConferma;
    }

    public Date getDtEvasione() {
        return dtEvasione;
    }

    public void setDtEvasione(Date dtEvasione) {
        this.dtEvasione = dtEvasione;
    }

    public OrderStatus getStato() {
        return stato;
    }

    public void setStato(OrderStatus stato) {
        this.stato = stato;
    }

    public BigDecimal getTotOrdine() {
        return totOrdine;
    }

    public void setTotOrdine(BigDecimal totOrdine) {
        this.totOrdine = totOrdine;
    }

    public String getNote() {
        return note;
    }

    public void setNote(String note) {
        this.note = note;
    }

    public String getUtenteIns() {
        return utenteIns;
    }

    public void setUtenteIns(String utenteIns) {
        this.utenteIns = utenteIns;
    }

    public List<OrderLine> getRighe() {
        return righe;
    }

    public void setRighe(List<OrderLine> righe) {
        this.righe = righe;
    }
}
