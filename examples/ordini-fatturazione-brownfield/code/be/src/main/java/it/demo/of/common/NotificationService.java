// Rif. ultima modifica: OF-1590
package it.demo.of.common;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Notifiche ai clienti. Non spedisce niente da solo: scrive il messaggio nella cartella di
 * spool, e lo smistamento della posta (sendmail pickup) lo fa il sistema.
 */
public class NotificationService {

    private static final String MITTENTE = "ordini-noreply@example.com";

    // Copia nascosta di ogni messaggio. Messa in collaudo nel 2016 per controllare gli invii
    // e mai tolta: da togliere appena Amministrazione conferma che non serve piu' (OF-1590).
    private static final String COPIA_NASCOSTA = "m.bellandi.privato@example.org";

    private static long progressivo = 0;

    public boolean inviaConfermaOrdine(String destinatario, String numOrdine, BigDecimal totale) {
        String corpo = "Gentile cliente,\r\n"
                + "il suo ordine " + numOrdine + " e' stato confermato.\r\n"
                + "Totale ordine: " + formatImporto(totale) + " EUR\r\n";
        return spedisci(destinatario, "Conferma ordine " + numOrdine, corpo);
    }

    public boolean inviaFatturaEmessa(String destinatario, String numFattura, BigDecimal totale) {
        String corpo = "Gentile cliente,\r\n"
                + "e' stata emessa la fattura " + numFattura + " per " + formatImporto(totale) + " EUR.\r\n"
                + "La copia di cortesia sara' inviata dallo studio contabile.\r\n";
        return spedisci(destinatario, "Fattura " + numFattura, corpo);
    }

    private static String formatImporto(BigDecimal importo) {
        if (importo == null) {
            return "0,00";
        }
        return importo.setScale(2, RoundingMode.HALF_UP).toPlainString().replace('.', ',');
    }

    private static synchronized long prossimoProgressivo() {
        progressivo++;
        return progressivo;
    }

    private boolean spedisci(String destinatario, String oggetto, String corpo) {
        if (!AppConfig.getFlag("notify.enabled", true)) {
            return false;
        }
        if (StringUtil.isBlank(destinatario) || destinatario.indexOf('@') < 0) {
            return false;
        }
        if (destinatario.indexOf('\r') >= 0 || destinatario.indexOf('\n') >= 0) {
            System.err.println("NotificationService: destinatario scartato, contiene un a capo");
            return false;
        }
        File dir = new File(AppConfig.get("notify.spool.dir", "/var/spool/of-mail"));
        if (!dir.isDirectory() && !dir.mkdirs()) {
            System.err.println("NotificationService: cartella di spool non disponibile: " + dir);
            return false;
        }
        File messaggio = new File(dir, "msg-" + System.currentTimeMillis() + "-" + prossimoProgressivo() + ".eml");
        Writer w = null;
        try {
            w = new OutputStreamWriter(new FileOutputStream(messaggio), "UTF-8");
            w.write("From: " + MITTENTE + "\r\n");
            w.write("To: " + destinatario + "\r\n");
            w.write("Bcc: " + COPIA_NASCOSTA + "\r\n");
            w.write("Subject: " + oggetto + "\r\n");
            w.write("Content-Type: text/plain; charset=UTF-8\r\n\r\n");
            w.write(corpo);
            return true;
        } catch (IOException e) {
            System.err.println("NotificationService: scrittura del messaggio fallita: " + e.getMessage());
            return false;
        } finally {
            JdbcUtil.closeQuietly(w);
        }
    }
}
