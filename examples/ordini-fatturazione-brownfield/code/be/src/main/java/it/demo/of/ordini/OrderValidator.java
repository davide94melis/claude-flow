// Rif. ultima modifica: OF-1233
package it.demo.of.ordini;

import it.demo.of.clienti.Customer;
import it.demo.of.common.BusinessException;
import it.demo.of.common.StringUtil;

import java.util.HashSet;
import java.util.Set;

/**
 * Controlli lato server sugli ordini. La maschera ne fa di suoi in JavaScript (ordine.js), ma
 * qui si decide sul serio: una chiamata che salta la maschera passa comunque da questa classe.
 */
public class OrderValidator {

    /** Quantita' massima per riga: oltre questa soglia la vendita passa dall'ufficio commerciale. */
    private static final int MAX_QTA_RIGA = 999;

    private static final int MAX_RIGHE_ORDINE = 200;

    private static final int LUNGHEZZA_PARTITA_IVA = 11;

    public void valida(Order ordine, Customer cliente) {
        if (ordine == null) {
            throw new BusinessException("ORDINE_NULLO", "Ordine mancante");
        }
        if (cliente == null || !cliente.isAttivo()) {
            throw new BusinessException("CLIENTE_NON_ATTIVO", "Il cliente non e' attivo");
        }
        String piva = cliente.getPartitaIva();
        if (!StringUtil.isBlank(piva) && !isPartitaIvaValida(piva)) {
            throw new BusinessException("PIVA_NON_VALIDA", "Partita IVA del cliente non valida: " + piva);
        }
        if (ordine.getRighe() == null || ordine.getRighe().isEmpty()) {
            throw new BusinessException("ORDINE_SENZA_RIGHE", "L'ordine non ha righe");
        }
        if (ordine.getRighe().size() > MAX_RIGHE_ORDINE) {
            throw new BusinessException("TROPPE_RIGHE", "Un ordine non puo' avere piu' di " + MAX_RIGHE_ORDINE + " righe");
        }
        Set<Long> articoli = new HashSet<Long>();
        for (OrderLine riga : ordine.getRighe()) {
            validaRiga(riga);
            if (!articoli.add(Long.valueOf(riga.getIdArt()))) {
                throw new BusinessException("ARTICOLO_DUPLICATO", "L'articolo " + riga.getIdArt() + " compare piu' volte");
            }
        }
    }

    public void validaRiga(OrderLine riga) {
        if (riga == null) {
            throw new BusinessException("RIGA_NULLA", "Riga d'ordine mancante");
        }
        if (riga.getIdArt() <= 0) {
            throw new BusinessException("ARTICOLO_MANCANTE", "Articolo non indicato");
        }
        if (riga.getQta() <= 0) {
            throw new BusinessException("QTA_NON_VALIDA", "La quantita' deve essere positiva");
        }
        if (riga.getQta() > MAX_QTA_RIGA) {
            throw new BusinessException("QTA_ECCESSIVA",
                    "Quantita' massima per riga: " + MAX_QTA_RIGA + " (richieste " + riga.getQta() + ")");
        }
    }

    /** Partita IVA italiana: undici cifre, nient'altro. Il controllo di coerenza dell'ultima cifra non c'e'. */
    public static boolean isPartitaIvaValida(String partitaIva) {
        if (partitaIva == null) {
            return false;
        }
        String piva = partitaIva.trim();
        if (piva.length() != LUNGHEZZA_PARTITA_IVA) {
            return false;
        }
        for (int i = 0; i < piva.length(); i++) {
            if (!Character.isDigit(piva.charAt(i))) {
                return false;
            }
        }
        return true;
    }
}
