// Rif. ultima modifica: OF-0912
package it.demo.of.common;

/**
 * Violazione di una regola di business. Il codice (FIDO_SUPERATO, QTA_ECCESSIVA, ...)
 * serve alle maschere per scegliere il messaggio da mostrare.
 */
public class BusinessException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final String codice;

    public BusinessException(String codice, String messaggio) {
        super(messaggio);
        this.codice = codice;
    }

    public String getCodice() {
        return codice;
    }
}
