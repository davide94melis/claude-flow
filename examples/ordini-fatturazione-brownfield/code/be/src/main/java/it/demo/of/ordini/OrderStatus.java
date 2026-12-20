// Rif. ultima modifica: OF-0877
package it.demo.of.ordini;

/**
 * Stati dell'ordine. I codici sono quelli di STATI_ORDINE (seed/01_stati_ordine.sql).
 * Il flusso normale e' BZ, CF, EV, FT; l'annullamento e' ammesso solo prima dell'evasione.
 */
public enum OrderStatus {

    BOZZA("BZ"), CONFERMATO("CF"), EVASO("EV"), FATTURATO("FT"), ANNULLATO("AN");

    private final String codice;

    OrderStatus(String codice) {
        this.codice = codice;
    }

    public String getCodice() {
        return codice;
    }

    public static OrderStatus fromCodice(String codice) {
        for (OrderStatus s : values()) {
            if (s.codice.equals(codice)) {
                return s;
            }
        }
        throw new IllegalArgumentException("Codice stato sconosciuto: " + codice);
    }

    /** Transizioni ammesse; FT e AN sono stati finali. */
    public boolean canMoveTo(OrderStatus target) {
        switch (this) {
            case BOZZA:
                return target == CONFERMATO || target == ANNULLATO;
            case CONFERMATO:
                return target == EVASO || target == ANNULLATO;
            case EVASO:
                return target == FATTURATO;
            default:
                return false;
        }
    }
}
