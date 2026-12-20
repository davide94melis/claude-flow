// Rif. ultima modifica: OF-1733
package it.demo.of.common;

import java.io.IOException;
import java.io.InputStream;
import java.util.Properties;

/**
 * Configurazione applicativa letta da application.properties (classpath).
 * Si carica una sola volta: per rileggere il file bisogna riavviare la JVM.
 */
public final class AppConfig {

    private static final String RISORSA = "/application.properties";
    private static Properties cache;

    private AppConfig() {
    }

    public static synchronized Properties load() {
        if (cache == null) {
            Properties p = new Properties();
            InputStream in = AppConfig.class.getResourceAsStream(RISORSA);
            if (in == null) {
                throw new IllegalStateException("Manca " + RISORSA + " nel classpath");
            }
            try {
                p.load(in);
            } catch (IOException e) {
                throw new IllegalStateException("Lettura di " + RISORSA + " fallita", e);
            } finally {
                try {
                    in.close();
                } catch (IOException e) {
                    System.err.println("AppConfig: chiusura properties fallita: " + e.getMessage());
                }
            }
            cache = p;
        }
        return cache;
    }

    public static String get(String chiave, String predefinito) {
        String valore = load().getProperty(chiave);
        return StringUtil.isBlank(valore) ? predefinito : valore.trim();
    }

    /** I flag del file sono S/N come nel database, ma qualcuno ha scritto anche true/false. */
    public static boolean getFlag(String chiave, boolean predefinito) {
        String valore = load().getProperty(chiave);
        if (StringUtil.isBlank(valore)) {
            return predefinito;
        }
        String v = valore.trim();
        return "S".equalsIgnoreCase(v) || "true".equalsIgnoreCase(v);
    }
}
