// Rif. ultima modifica: OF-1590
package it.demo.of.clienti;

import java.math.BigDecimal;
import java.util.Date;

/** Anagrafica cliente: un campo per ogni colonna di CLIENTI. */
public class Customer {

    private long idCliente;         // CLIENTI.ID_CLIENTE
    private String companyName;     // CLIENTI.RAG_SOC
    private String codFiscale;      // CLIENTI.COD_FISCALE
    private String partitaIva;      // CLIENTI.PARTITA_IVA
    private String referente;       // CLIENTI.REFERENTE
    private String email;           // CLIENTI.EMAIL
    private String iban;            // CLIENTI.IBAN
    private String indirizzo;       // CLIENTI.INDIRIZZO
    private String cap;             // CLIENTI.CAP
    private String citta;           // CLIENTI.CITTA
    private String prov;            // CLIENTI.PROV
    private String tipoPag;         // CLIENTI.TIPO_PAG
    private BigDecimal creditLimit; // CLIENTI.FIDO
    private Date dtInserimento;     // CLIENTI.DT_INSERIMENTO
    private String flgAttivo;       // CLIENTI.FLG_ATTIVO
    private String note;            // CLIENTI.NOTE

    public boolean isAttivo() {
        return "S".equals(flgAttivo);
    }

    public long getIdCliente() {
        return idCliente;
    }

    public void setIdCliente(long idCliente) {
        this.idCliente = idCliente;
    }

    public String getCompanyName() {
        return companyName;
    }

    public void setCompanyName(String companyName) {
        this.companyName = companyName;
    }

    public String getCodFiscale() {
        return codFiscale;
    }

    public void setCodFiscale(String codFiscale) {
        this.codFiscale = codFiscale;
    }

    public String getPartitaIva() {
        return partitaIva;
    }

    public void setPartitaIva(String partitaIva) {
        this.partitaIva = partitaIva;
    }

    public String getReferente() {
        return referente;
    }

    public void setReferente(String referente) {
        this.referente = referente;
    }

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public String getIban() {
        return iban;
    }

    public void setIban(String iban) {
        this.iban = iban;
    }

    public String getIndirizzo() {
        return indirizzo;
    }

    public void setIndirizzo(String indirizzo) {
        this.indirizzo = indirizzo;
    }

    public String getCap() {
        return cap;
    }

    public void setCap(String cap) {
        this.cap = cap;
    }

    public String getCitta() {
        return citta;
    }

    public void setCitta(String citta) {
        this.citta = citta;
    }

    public String getProv() {
        return prov;
    }

    public void setProv(String prov) {
        this.prov = prov;
    }

    public String getTipoPag() {
        return tipoPag;
    }

    public void setTipoPag(String tipoPag) {
        this.tipoPag = tipoPag;
    }

    public BigDecimal getCreditLimit() {
        return creditLimit;
    }

    public void setCreditLimit(BigDecimal creditLimit) {
        this.creditLimit = creditLimit;
    }

    public Date getDtInserimento() {
        return dtInserimento;
    }

    public void setDtInserimento(Date dtInserimento) {
        this.dtInserimento = dtInserimento;
    }

    public String getFlgAttivo() {
        return flgAttivo;
    }

    public void setFlgAttivo(String flgAttivo) {
        this.flgAttivo = flgAttivo;
    }

    public String getNote() {
        return note;
    }

    public void setNote(String note) {
        this.note = note;
    }
}
