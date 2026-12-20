// Rif. ultima modifica: OF-1988
package it.demo.of.export;

import it.demo.of.common.AppConfig;
import it.demo.of.common.DateUtil;
import it.demo.of.common.JdbcUtil;
import it.demo.of.common.StringUtil;
import it.demo.of.export.formatters.FixedWidthFormatter;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Properties;

/**
 * Scrive i file di esportazione delle fatture. Il tracciato per lo studio contabile e' sempre
 * quello a lunghezza fissa; la copia per Amministrazione usa il formatter indicato nelle
 * properties (chiave export.formatter), che si carica per nome all'avvio dell'esportazione.
 */
public class ExportService {

    private static final String CODIFICA = "ISO-8859-1";

    /** Restituisce i file prodotti: sempre il tracciato, in piu' la copia se il formatter e' configurato. */
    public List<File> esporta(List<ExportRecord> records, File dir) {
        if (records == null || records.isEmpty()) {
            throw new IllegalArgumentException("Nessuna fattura da esportare");
        }
        if (!dir.isDirectory() && !dir.mkdirs()) {
            throw new IllegalStateException("Cartella di esportazione non disponibile: " + dir);
        }
        Properties props = AppConfig.load();
        Date generazione = new Date();
        String giorno = DateUtil.format(generazione, "yyyyMMdd");
        List<File> prodotti = new ArrayList<File>();

        ExportFormatter tracciato = new FixedWidthFormatter();
        File fileTracciato = new File(dir, "FATTURE_" + giorno + "." + tracciato.estensione());
        scrivi(tracciato, records, fileTracciato, generazione);
        prodotti.add(fileTracciato);

        if (!StringUtil.isBlank(props.getProperty("export.formatter"))) {
            ExportFormatter copia = caricaFormatter(props);
            File fileCopia = new File(dir, "FATTURE_" + giorno + "." + copia.estensione());
            scrivi(copia, records, fileCopia, generazione);
            prodotti.add(fileCopia);
        }
        return prodotti;
    }

    private ExportFormatter caricaFormatter(Properties props) {
        try {
            Class<?> classe = Class.forName(props.getProperty("export.formatter"));
            return (ExportFormatter) classe.newInstance();
        } catch (ClassNotFoundException e) {
            throw new IllegalStateException("Formatter di esportazione non trovato: " + props.getProperty("export.formatter"), e);
        } catch (InstantiationException e) {
            throw new IllegalStateException("Formatter di esportazione non istanziabile", e);
        } catch (IllegalAccessException e) {
            throw new IllegalStateException("Formatter di esportazione senza costruttore pubblico", e);
        } catch (ClassCastException e) {
            throw new IllegalStateException("La classe indicata in export.formatter non e' un ExportFormatter", e);
        }
    }

    private void scrivi(ExportFormatter formatter, List<ExportRecord> records, File file, Date generazione) {
        Writer w = null;
        try {
            w = new OutputStreamWriter(new FileOutputStream(file), CODIFICA);
            riga(w, formatter.intestazione(generazione));
            BigDecimal totale = BigDecimal.ZERO;
            for (ExportRecord r : records) {
                riga(w, formatter.formatta(r.getFattura(), r.getCliente()));
                totale = totale.add(r.getFattura().getTotale());
            }
            riga(w, formatter.chiusura(records.size(), totale));
            w.flush();
        } catch (IOException e) {
            throw new IllegalStateException("Scrittura del file " + file + " fallita", e);
        } finally {
            JdbcUtil.closeQuietly(w);
        }
    }

    private void riga(Writer w, String contenuto) throws IOException {
        if (contenuto != null) {
            w.write(contenuto);
            w.write("\r\n");
        }
    }
}
