// Rif. ultima modifica: OF-1874
// comune.js - funzioni di servizio condivise da tutte le pagine (nessuna libreria).
// Scritto per Internet Explorer 6 e Firefox 1.5: niente classList, niente querySelector.

var COLORE_ERRORE = "#ffd6d6";
var COLORE_NORMALE = "#ffffff";
var FINESTRA_LARGHEZZA = 640;
var FINESTRA_ALTEZZA = 480;

function trim(s) {
    if (s == null) {
        return "";
    }
    return String(s).replace(/^\s+/, "").replace(/\s+$/, "");
}

function isVuoto(s) {
    return trim(s) == "";
}

function cerca(id) {
    return document.getElementById(id);
}

function leggi(form, nome) {
    var campo = form.elements[nome];
    if (campo == null) {
        return "";
    }
    return trim(campo.value);
}

// Segna il campo in errore e mostra il messaggio nella cella accanto (id = nome + "_err").
function mostraErrore(campo, messaggio) {
    campo.style.backgroundColor = COLORE_ERRORE;
    var cella = cerca(campo.name + "_err");
    if (cella != null) {
        cella.innerHTML = messaggio;
    } else {
        alert(messaggio);
    }
    try {
        campo.focus();
    } catch (e) {
        // il campo puo' essere nascosto: l'errore e' gia' stato mostrato
    }
}

function ripulisciErrori(form) {
    for (var i = 0; i < form.elements.length; i++) {
        var campo = form.elements[i];
        if (campo.style) {
            campo.style.backgroundColor = COLORE_NORMALE;
        }
        var cella = cerca(campo.name + "_err");
        if (cella != null) {
            cella.innerHTML = "";
        }
    }
}

function confermaAzione(messaggio) {
    return window.confirm(messaggio);
}

// Importo con due decimali e virgola, senza separatore delle migliaia: "1234,50".
function formattaImporto(n) {
    var valore = Math.round(parseFloat(n) * 100) / 100;
    if (isNaN(valore)) {
        return "0,00";
    }
    var testo = valore.toFixed(2);
    return testo.replace(".", ",");
}

function leggiImporto(testo) {
    var pulito = trim(testo).replace(",", ".");
    return parseFloat(pulito);
}

function soloCifre(s) {
    return /^[0-9]+$/.test(s);
}

// Data nel formato gg/mm/aaaa; ritorna true se esiste davvero in calendario.
function dataOk(testo) {
    var m = /^([0-9]{2})\/([0-9]{2})\/([0-9]{4})$/.exec(trim(testo));
    if (m == null) {
        return false;
    }
    var giorno = parseInt(m[1], 10);
    var mese = parseInt(m[2], 10);
    var anno = parseInt(m[3], 10);
    var d = new Date(anno, mese - 1, giorno);
    return d.getFullYear() == anno && d.getMonth() == mese - 1 && d.getDate() == giorno;
}

function apriFinestra(url, nome, larghezza, altezza) {
    var l = larghezza ? larghezza : FINESTRA_LARGHEZZA;
    var a = altezza ? altezza : FINESTRA_ALTEZZA;
    var opzioni = "width=" + l + ",height=" + a + ",scrollbars=yes,resizable=yes";
    var w = window.open(url, nome, opzioni);
    if (w != null) {
        w.focus();
    }
    return false;
}

// Evidenzia la riga della tabella sotto il mouse (onmouseover / onmouseout).
function evidenzia(riga, acceso) {
    riga.style.backgroundColor = acceso ? "#eef3fb" : "";
}

// Doppio click: il pulsante di invio si disabilita per non spedire due volte lo stesso form.
var invioInCorso = false;

function bloccaDoppioInvio(form) {
    if (invioInCorso) {
        alert("Operazione in corso, attendere.");
        return false;
    }
    invioInCorso = true;
    for (var i = 0; i < form.elements.length; i++) {
        if (form.elements[i].type == "submit") {
            form.elements[i].disabled = true;
        }
    }
    return true;
}

function aggiornaPagina() {
    window.location.href = window.location.href;
}
