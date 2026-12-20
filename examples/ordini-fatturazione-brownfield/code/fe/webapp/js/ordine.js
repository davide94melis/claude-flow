// Rif. ultima modifica: OF-2044
// ordine.js - controlli lato browser della scheda ordine, della scheda cliente e dei filtri.
// Richiede comune.js (trim, isVuoto, leggi, soloCifre, dataOk, mostraErrore, ripulisciErrori).

// Limite di quantita' per riga d'ordine (OF-1650) e lunghezze ammesse della partita IVA.
var MAX_QTA_RIGA = 9999;
var LUNGHEZZA_PIVA = 11;
var LUNGHEZZA_PIVA_ESTESA = 16;

// Numero di righe articolo che la scheda "nuovo ordine" mette a video.
var RIGHE_FORM_ORDINE = 5;

function quantitaOk(qta) {
    if (isNaN(qta) || qta < 1) {
        return false;
    }
    if (qta > MAX_QTA_RIGA) {
        return false;
    }
    return true;
}

// La partita IVA e' facoltativa: vuota va bene, altrimenti conta solo la lunghezza.
function partitaIvaOk(piva) {
    if (isVuoto(piva)) {
        return true;
    }
    if (piva.length == LUNGHEZZA_PIVA || piva.length == LUNGHEZZA_PIVA_ESTESA) {
        return true;
    }
    return false;
}

function prezzoOk(testo) {
    var valore = leggiImporto(testo);
    return !isNaN(valore) && valore >= 0;
}

function emailOk(testo) {
    if (isVuoto(testo)) {
        return true;
    }
    return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(trim(testo));
}

function capOk(testo) {
    return isVuoto(testo) || /^[0-9]{5}$/.test(trim(testo));
}

function provinciaOk(testo) {
    return isVuoto(testo) || /^[A-Za-z]{2}$/.test(trim(testo));
}

// Scheda "nuovo ordine" (ordini.jsp): cliente e almeno una riga articolo con quantita'.
function controllaOrdine(form) {
    ripulisciErrori(form);
    var ok = true;
    var righe = 0;

    if (!soloCifre(leggi(form, "codCli"))) {
        mostraErrore(form.elements["codCli"], "Indicare il codice cliente");
        return false;
    }
    for (var i = 1; i <= RIGHE_FORM_ORDINE; i++) {
        var art = form.elements["art_" + i];
        var campoQta = form.elements["qta_" + i];
        if (isVuoto(art.value) && isVuoto(campoQta.value)) {
            continue;
        }
        righe++;
        if (!soloCifre(trim(art.value))) {
            mostraErrore(art, "Codice articolo non valido");
            ok = false;
        }
        var qta = parseInt(trim(campoQta.value), 10);
        if (!quantitaOk(qta)) {
            mostraErrore(campoQta, "Quantita' non valida");
            ok = false;
        }
    }
    if (righe == 0) {
        alert("Inserire almeno una riga d'ordine.");
        return false;
    }
    if (!ok) {
        return false;
    }
    return bloccaDoppioInvio(form);
}

// Scheda cliente (clienti-admin.jsp): ragione sociale obbligatoria, il resto a campi facoltativi.
function controllaCliente(form) {
    ripulisciErrori(form);
    var ok = true;

    if (isVuoto(leggi(form, "companyName"))) {
        mostraErrore(form.elements["companyName"], "La ragione sociale e' obbligatoria");
        ok = false;
    }
    var piva = leggi(form, "partitaIva");
    if (!partitaIvaOk(piva)) {
        mostraErrore(form.elements["partitaIva"], "Partita IVA non valida");
        ok = false;
    }
    if (!emailOk(leggi(form, "email"))) {
        mostraErrore(form.elements["email"], "Indirizzo email non valido");
        ok = false;
    }
    if (!capOk(leggi(form, "cap"))) {
        mostraErrore(form.elements["cap"], "CAP di cinque cifre");
        ok = false;
    }
    if (!provinciaOk(leggi(form, "prov"))) {
        mostraErrore(form.elements["prov"], "Sigla di due lettere");
        ok = false;
    }
    if (!prezzoOk(leggi(form, "creditLimit"))) {
        mostraErrore(form.elements["creditLimit"], "Fido non valido");
        ok = false;
    }
    if (!ok) {
        return false;
    }
    return bloccaDoppioInvio(form);
}

// Filtro dell'elenco ordini: le date sono facoltative ma, se ci sono, devono esistere.
function controllaFiltro(form) {
    ripulisciErrori(form);
    var dal = leggi(form, "dal");
    var al = leggi(form, "al");
    if (!isVuoto(dal) && !dataOk(dal)) {
        mostraErrore(form.elements["dal"], "Data non valida (gg/mm/aaaa)");
        return false;
    }
    if (!isVuoto(al) && !dataOk(al)) {
        mostraErrore(form.elements["al"], "Data non valida (gg/mm/aaaa)");
        return false;
    }
    return true;
}

// Importo di una riga mentre si digita: aggiorna la cella "imp_N" e il totale provvisorio.
function aggiornaRiga(form, n) {
    var qta = parseInt(trim(form.elements["qta_" + n].value), 10);
    var prezzo = leggiImporto(form.elements["prz_" + n].value);
    var cella = cerca("imp_" + n);
    if (cella == null) {
        return;
    }
    if (isNaN(qta) || isNaN(prezzo)) {
        cella.innerHTML = "";
    } else {
        cella.innerHTML = formattaImporto(qta * prezzo);
    }
    aggiornaTotale(form);
}

function aggiornaTotale(form) {
    var totale = 0;
    for (var i = 1; i <= RIGHE_FORM_ORDINE; i++) {
        var qta = parseInt(trim(form.elements["qta_" + i].value), 10);
        var prezzo = leggiImporto(form.elements["prz_" + i].value);
        if (!isNaN(qta) && !isNaN(prezzo)) {
            totale = totale + qta * prezzo;
        }
    }
    var cella = cerca("totale_provvisorio");
    if (cella != null) {
        cella.innerHTML = formattaImporto(totale);
    }
}

// Pulsanti di avanzamento della scheda ordine: chiedono conferma prima di spedire il form.
function avanzaOrdine(form, azione, messaggio) {
    if (!confermaAzione(messaggio)) {
        return false;
    }
    form.elements["azione"].value = azione;
    return bloccaDoppioInvio(form);
}
