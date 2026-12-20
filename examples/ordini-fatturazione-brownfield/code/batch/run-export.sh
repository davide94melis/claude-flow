# Rif. ultima modifica: OF-2027
#!/bin/sh
# run-export.sh - esportazione notturna delle fatture verso lo STUDIO-CONTABILE.
# Lanciato da cron (vedi crontab) dal lunedi al venerdi. Fa tre cose:
#   1. lancia la classe Java EsportaFattureJob, che scrive FATTURE_<data>.txt (tracciato a
#      lunghezza fissa di 120 caratteri, vedi exchange/tracciato-fatture.txt) e la copia .csv
#   2. se l'esportazione e' riuscita, spedisce il .txt allo studio contabile con sftp
#   3. se il job si ferma, avvisa il CED e NON spedisce nulla
#
# Codici di uscita di EsportaFattureJob:
#   0  esportazione riuscita (anche quando non c'era nulla da esportare)
#   2  dati da correggere (cliente senza partita IVA): nessun file prodotto
#   1  errore tecnico (database, disco, configurazione)

OF_HOME=/opt/of
EXPORT_DIR=/var/of/export
LOG_DIR=/var/log/of
TMP_DIR=/tmp
LOG=$LOG_DIR/run-export.log

CLASSPATH=$OF_HOME/lib/ordini-fatturazione.jar:$OF_HOME/lib/ojdbc8.jar
export CLASSPATH

DATA=`date +%Y%m%d`
FILE_TXT=$EXPORT_DIR/FATTURE_$DATA.txt
FILE_CSV=$EXPORT_DIR/FATTURE_$DATA.csv

# Sistema esterno che riceve il tracciato a lunghezza fissa.
DESTINATARIO=STUDIO-CONTABILE
SFTP_HOST=sftp.studiocontabile.example.com
SFTP_UTENTE=ofexport
SFTP_CHIAVE=$OF_HOME/conf/id_studio_contabile
SFTP_DIR_REMOTA=/incoming/fatture
LOTTO_SFTP=$TMP_DIR/sftp-fatture.$$

# La copia .csv resta a disposizione di Amministrazione su questa cartella.
COPIA_AMMINISTRAZIONE=/srv/amministrazione/fatture
CED_MAIL=ced-ordini@example.com

log() {
    echo "`date '+%Y-%m-%d %H:%M:%S'` run-export: $1" >> "$LOG"
}

avvisa() {
    echo "$1" | mailx -s "[OF] esportazione fatture: $1" "$CED_MAIL"
}

# La password del database non sta negli script: la mette in ambiente il file of-env.sh,
# leggibile solo dall'utente ofbatch.
if [ -f "$OF_HOME/conf/of-env.sh" ]; then
    . "$OF_HOME/conf/of-env.sh"
fi
if [ -z "$OF_DB_PASSWORD" ]; then
    log "variabile OF_DB_PASSWORD non impostata: esportazione non avviata"
    avvisa "OF_DB_PASSWORD non impostata"
    exit 1
fi

invia_a_studio_contabile() {
    if [ ! -f "$FILE_TXT" ]; then
        log "nessun file $FILE_TXT: niente da spedire"
        return 0
    fi
    echo "put $FILE_TXT $SFTP_DIR_REMOTA/FATTURE_$DATA.txt" > "$LOTTO_SFTP"
    echo "bye" >> "$LOTTO_SFTP"
    sftp -b "$LOTTO_SFTP" -i "$SFTP_CHIAVE" "$SFTP_UTENTE@$SFTP_HOST" >> "$LOG" 2>&1
    RC=$?
    rm -f "$LOTTO_SFTP"
    if [ $RC -ne 0 ]; then
        log "sftp verso $DESTINATARIO fallito (codice $RC)"
        avvisa "sftp verso $DESTINATARIO fallito"
        exit 1
    fi
    log "file $FILE_TXT spedito a $DESTINATARIO"
    if [ -f "$FILE_CSV" ]; then
        cp "$FILE_CSV" "$COPIA_AMMINISTRAZIONE/" >> "$LOG" 2>&1
    fi
}

mkdir -p "$EXPORT_DIR" "$LOG_DIR"
log "avvio esportazione fatture del $DATA"

java -cp "$CLASSPATH" it.demo.of.batch.EsportaFattureJob "$EXPORT_DIR" >> "$LOG" 2>&1
ESITO=$?

case "$ESITO" in
    0) invia_a_studio_contabile ;;
    2) log "job interrotto: dati da correggere (codice 2)" ; avvisa "job interrotto, dati da correggere" ; exit 2 ;;
    *) log "job fallito con codice $ESITO" ; avvisa "job fallito, codice $ESITO" ; exit 1 ;;
esac

log "esportazione conclusa"
exit 0
