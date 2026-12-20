// Rif. ultima modifica: OF-1105
package it.demo.of.common;

import java.sql.Timestamp;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;

/** Date a mano con Calendar: la JVM di produzione e' una 1.8 ma il codice nasce nel 2006. */
public final class DateUtil {

    private DateUtil() {
    }

    public static int year(Date d) {
        Calendar c = Calendar.getInstance();
        c.setTime(d);
        return c.get(Calendar.YEAR);
    }

    public static Date today() {
        Calendar c = Calendar.getInstance();
        c.set(Calendar.HOUR_OF_DAY, 0);
        c.set(Calendar.MINUTE, 0);
        c.set(Calendar.SECOND, 0);
        c.set(Calendar.MILLISECOND, 0);
        return c.getTime();
    }

    public static Date addDays(Date d, int giorni) {
        Calendar c = Calendar.getInstance();
        c.setTime(d);
        c.add(Calendar.DAY_OF_MONTH, giorni);
        return c.getTime();
    }

    public static Date endOfMonth(Date d) {
        Calendar c = Calendar.getInstance();
        c.setTime(d);
        c.set(Calendar.DAY_OF_MONTH, c.getActualMaximum(Calendar.DAY_OF_MONTH));
        return c.getTime();
    }

    public static boolean isWeekend(Date d) {
        Calendar c = Calendar.getInstance();
        c.setTime(d);
        int giorno = c.get(Calendar.DAY_OF_WEEK);
        return giorno == Calendar.SATURDAY || giorno == Calendar.SUNDAY;
    }

    public static boolean sameDay(Date a, Date b) {
        Calendar ca = Calendar.getInstance();
        Calendar cb = Calendar.getInstance();
        ca.setTime(a);
        cb.setTime(b);
        return ca.get(Calendar.YEAR) == cb.get(Calendar.YEAR)
                && ca.get(Calendar.DAY_OF_YEAR) == cb.get(Calendar.DAY_OF_YEAR);
    }

    public static String format(Date d, String pattern) {
        if (d == null) {
            return "";
        }
        return new SimpleDateFormat(pattern).format(d);
    }

    public static Timestamp toTimestamp(Date d) {
        return d == null ? null : new Timestamp(d.getTime());
    }
}
