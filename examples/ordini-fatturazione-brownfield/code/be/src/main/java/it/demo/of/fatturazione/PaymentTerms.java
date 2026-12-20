// Rif. ultima modifica: OF-1612
package it.demo.of.fatturazione;

import it.demo.of.common.BusinessException;
import it.demo.of.common.DateUtil;

import java.util.Calendar;
import java.util.Date;

/**
 * Scadenza delle fatture in base alla modalita' di pagamento del cliente (CLIENTI.TIPO_PAG):
 * BA e RD scadono il giorno stesso, BV a 30 giorni, RB a fine mese piu' 30 giorni.
 * Le scadenze a termine non cadono mai di sabato, di domenica o in un giorno festivo.
 */
public final class PaymentTerms {

    /** Festivita' fisse nazionali come {mese, giorno}; Pasquetta si calcola a parte. */
    private static final int[][] FESTIVITA_FISSE = {
        {1, 1}, {1, 6}, {4, 25}, {5, 1}, {6, 2}, {8, 15}, {11, 1}, {12, 8}, {12, 25}, {12, 26}
    };

    private PaymentTerms() {
    }

    public static Date calcolaScadenza(String tipoPag, Date emissione) {
        if (emissione == null) {
            throw new IllegalArgumentException("Data di emissione mancante");
        }
        String tipo = tipoPag == null ? "RB" : tipoPag.trim().toUpperCase();
        Date base;
        if ("BA".equals(tipo) || "RD".equals(tipo)) {
            return emissione;
        } else if ("BV".equals(tipo)) {
            base = DateUtil.addDays(emissione, 30);
        } else if ("RB".equals(tipo)) {
            base = DateUtil.addDays(DateUtil.endOfMonth(emissione), 30);
        } else {
            throw new BusinessException("TIPO_PAG_SCONOSCIUTO", "Modalita' di pagamento sconosciuta: " + tipoPag);
        }
        return primoGiornoLavorativo(base);
    }

    static Date primoGiornoLavorativo(Date data) {
        Date corrente = data;
        while (DateUtil.isWeekend(corrente) || isFestivo(corrente)) {
            corrente = DateUtil.addDays(corrente, 1);
        }
        return corrente;
    }

    static boolean isFestivo(Date data) {
        Calendar c = Calendar.getInstance();
        c.setTime(data);
        int mese = c.get(Calendar.MONTH) + 1;
        int giorno = c.get(Calendar.DAY_OF_MONTH);
        for (int[] festa : FESTIVITA_FISSE) {
            if (festa[0] == mese && festa[1] == giorno) {
                return true;
            }
        }
        return DateUtil.sameDay(data, pasquetta(c.get(Calendar.YEAR)));
    }

    /** Lunedi' dell'Angelo: Pasqua con l'algoritmo gregoriano anonimo, piu' un giorno. */
    private static Date pasquetta(int anno) {
        int a = anno % 19;
        int b = anno / 100;
        int c = anno % 100;
        int d = b / 4;
        int e = b % 4;
        int f = (b + 8) / 25;
        int g = (b - f + 1) / 3;
        int h = (19 * a + b - d - g + 15) % 30;
        int i = c / 4;
        int k = c % 4;
        int l = (32 + 2 * e + 2 * i - h - k) % 7;
        int m = (a + 11 * h + 22 * l) / 451;
        int mese = (h + l - 7 * m + 114) / 31;
        int giorno = ((h + l - 7 * m + 114) % 31) + 1;
        Calendar cal = Calendar.getInstance();
        cal.clear();
        cal.set(anno, mese - 1, giorno);
        cal.add(Calendar.DAY_OF_MONTH, 1);
        return cal.getTime();
    }
}
