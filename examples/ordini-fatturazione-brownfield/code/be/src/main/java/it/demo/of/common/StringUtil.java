// Rif. ultima modifica: OF-0912
package it.demo.of.common;

/** Utilita' sulle stringhe, scritte quando nel progetto non c'era ancora nessuna libreria. */
public final class StringUtil {

    private StringUtil() {
    }

    public static boolean isBlank(String s) {
        return s == null || s.trim().length() == 0;
    }

    public static String truncate(String s, int n) {
        if (s == null) {
            return "";
        }
        return s.length() > n ? s.substring(0, n) : s;
    }

    /** Allinea a sinistra e riempie di spazi: serve ai tracciati a lunghezza fissa. */
    public static String padRight(String s, int n) {
        StringBuilder sb = new StringBuilder(truncate(s, n));
        while (sb.length() < n) {
            sb.append(' ');
        }
        return sb.toString();
    }

    /** Allinea a destra con il carattere di riempimento indicato (gli importi usano lo zero). */
    public static String padLeft(String s, int n, char fill) {
        String t = truncate(s, n);
        StringBuilder sb = new StringBuilder();
        for (int i = t.length(); i < n; i++) {
            sb.append(fill);
        }
        return sb.append(t).toString();
    }
}
