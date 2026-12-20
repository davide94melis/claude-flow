// Rif. ultima modifica: OF-0912
package it.demo.of.common;

/** Errore tecnico di accesso ai dati (SQL, connessione, driver). Non e' mai un errore di business. */
public class DaoException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public DaoException(String messaggio, Throwable causa) {
        super(messaggio, causa);
    }
}
