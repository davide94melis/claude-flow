// Rif. ultima modifica: OF-2031
package it.demo.of.batch;

import it.demo.of.clienti.Customer;
import it.demo.of.clienti.CustomerDao;
import it.demo.of.common.AppConfig;
import it.demo.of.common.DbConnectionFactory;
import it.demo.of.common.JdbcUtil;
import it.demo.of.common.StringUtil;
import it.demo.of.export.ExportRecord;
import it.demo.of.export.ExportService;
import it.demo.of.fatturazione.Invoice;
import it.demo.of.fatturazione.InvoiceDao;

import java.io.File;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

/**
 * Esportazione notturna delle fatture non ancora passate allo studio contabile.
 * Lanciata da cron tramite run-export.sh; il codice di uscita dice come e' andata:
 * 0 tutto bene (o niente da esportare), 2 dati da correggere, 1 errore tecnico.
 */
public class EsportaFattureJob {

    private static final int USCITA_OK = 0;
    private static final int USCITA_ERRORE = 1;
    private static final int USCITA_DATI_DA_CORREGGERE = 2;

    private final InvoiceDao invoiceDao = new InvoiceDao();
    private final CustomerDao customerDao = new CustomerDao();
    private final ExportService exportService = new ExportService();

    public static void main(String[] args) {
        int uscita = USCITA_OK;
        try {
            String dir = args.length > 0 ? args[0] : AppConfig.get("export.dir", "/var/of/export");
            new EsportaFattureJob().run(new File(dir));
        } catch (BatchAbortException e) {
            System.err.println("EsportaFattureJob INTERROTTO: " + e.getMessage());
            uscita = USCITA_DATI_DA_CORREGGERE;
        } catch (RuntimeException e) {
            System.err.println("EsportaFattureJob fallito: " + e);
            uscita = USCITA_ERRORE;
        }
        System.exit(uscita);
    }

    /** Esporta tutte le fatture con FLG_ESPORTATA = 'N'; restituisce quante ne ha segnate. */
    public int run(File dir) {
        Connection con = null;
        try {
            con = DbConnectionFactory.open();
            List<Invoice> fatture = invoiceDao.findDaEsportare(con);
            if (fatture.isEmpty()) {
                System.out.println("EsportaFattureJob: nessuna fattura da esportare");
                return 0;
            }

            // Prima si controlla tutto il giro, poi si scrive: un cliente senza partita IVA
            // fa fermare il batch prima che esca qualunque file.
            List<ExportRecord> records = new ArrayList<ExportRecord>();
            for (Invoice fattura : fatture) {
                Customer cliente = customerDao.findById(con, fattura.getIdCliente());
                if (cliente == null) {
                    throw new BatchAbortException("Fattura " + fattura.getNumFattura()
                            + ": il cliente " + fattura.getIdCliente() + " non esiste");
                }
                if (StringUtil.isBlank(cliente.getPartitaIva())) {
                    throw new BatchAbortException("Fattura " + fattura.getNumFattura()
                            + ": il cliente " + cliente.getIdCliente() + " non ha la partita IVA");
                }
                records.add(new ExportRecord(fattura, cliente));
            }

            List<File> prodotti = exportService.esporta(records, dir);
            int segnate = segnaEsportate(con, fatture);
            System.out.println("EsportaFattureJob: " + segnate + " fatture esportate in " + prodotti.size() + " file");
            return segnate;
        } catch (SQLException e) {
            throw new IllegalStateException("Errore di accesso al database durante l'esportazione", e);
        } finally {
            JdbcUtil.closeQuietly(con);
        }
    }

    private int segnaEsportate(Connection con, List<Invoice> fatture) throws SQLException {
        con.setAutoCommit(false);
        int segnate = 0;
        try {
            for (Invoice fattura : fatture) {
                segnate += invoiceDao.segnaEsportata(con, fattura.getIdFattura());
            }
            con.commit();
        } catch (SQLException e) {
            JdbcUtil.rollbackQuietly(con);
            throw e;
        }
        return segnate;
    }
}
