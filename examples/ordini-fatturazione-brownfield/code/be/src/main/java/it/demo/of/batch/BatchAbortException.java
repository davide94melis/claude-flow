// Rif. ultima modifica: OF-2031
package it.demo.of.batch;

/** Interrompe l'intero batch: chi la lancia non deve provare a proseguire con i dati successivi. */
public class BatchAbortException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public BatchAbortException(String messaggio) {
        super(messaggio);
    }
}
