"""Dataset demo `ordini-fatturazione-brownfield`: ancore delle trappole e intestazioni di churn (piano 01).

`expected/traps.yaml` e' il ledger delle risposte: ogni voce ha una regex che deve
trovare la trappola (o, con `absent: true`, non trovarla) nel file indicato. Se un
ritocco al dataset cancella una trappola per sbaglio, fallisce un test invece di
passare inosservato. Formato di una voce:

    {id, phase, description, file, pattern, absent?, only_in?, expect}

`file` e `only_in` sono percorsi POSIX relativi alla cartella del dataset; `pattern`
e' una regex Python cercata con `re.M`; con `only_in` il pattern puo' comparire solo
in quei file sotto `code/`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft7Validator

from ctx_helpers import DATASET, PLUGIN_ROOT
from sdlc_asis.rules import check_project
from sdlc_asis.spans import normalize_text, parse_locator

TRAPS_FILE = DATASET / "expected" / "traps.yaml"
CODE = DATASET / "code"
SEED_CLIENTI = CODE / "db" / "seed" / "02_clienti.sql"

TRAPS: list[dict] = (
    yaml.safe_load(TRAPS_FILE.read_text("utf-8")) if TRAPS_FILE.exists() else []
)

REQUIRED_KEYS = {"id", "phase", "description", "file", "pattern", "expect"}
OPTIONAL_KEYS = {"absent", "only_in"}

# Prima riga dei file che entrano nella storia di churn: commento di apertura e di
# chiusura nella sintassi del file. `crontab` e' riconosciuto per nome, non per estensione.
HEADER_SYNTAX = {
    ".java": ("//", ""),
    ".js": ("//", ""),
    ".jsp": ("<%--", "--%>"),
    ".sql": ("--", ""),
    ".sh": ("#", ""),
    ".properties": ("#", ""),
}
CRONTAB_SYNTAX = ("#", "")


def _trap_id(trap: dict) -> str:
    return str(trap.get("id", "?"))


@lru_cache(maxsize=None)
def _code_files() -> tuple[tuple[str, str], ...]:
    """Coppie (percorso relativo al dataset in POSIX, testo) di ogni file sotto `code/`."""
    return tuple(
        (path.relative_to(DATASET).as_posix(), path.read_text("utf-8", errors="replace"))
        for path in sorted(CODE.rglob("*"))
        if path.is_file()
    )


def test_traps_file_exists():
    assert TRAPS_FILE.is_file()


def test_trap_ids_are_unique():
    ids = [_trap_id(t) for t in TRAPS]
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})


@pytest.mark.parametrize("trap", TRAPS, ids=_trap_id)
def test_trap_entry_is_well_formed(trap):
    keys = set(trap)
    assert REQUIRED_KEYS <= keys, (_trap_id(trap), sorted(REQUIRED_KEYS - keys))
    # Una chiave scritta male (es. `only-in`) spegnerebbe in silenzio un controllo.
    assert keys <= REQUIRED_KEYS | OPTIONAL_KEYS, (_trap_id(trap), sorted(keys - REQUIRED_KEYS - OPTIONAL_KEYS))
    assert isinstance(trap["expect"], dict) and trap["expect"], _trap_id(trap)
    assert (DATASET / trap["file"]).is_file(), (_trap_id(trap), trap["file"])
    for path in trap.get("only_in", []):
        assert (DATASET / path).is_file(), (_trap_id(trap), path)
    re.compile(trap["pattern"])


@pytest.mark.parametrize("trap", TRAPS, ids=_trap_id)
def test_trap_anchor(trap):
    pattern = trap["pattern"]
    text = (DATASET / trap["file"]).read_text("utf-8")
    found = re.search(pattern, text, re.M) is not None
    assert found != trap.get("absent", False), trap["id"]

    only_in = trap.get("only_in")
    if only_in:
        stray = [
            rel for rel, body in _code_files()
            if rel not in only_in and re.search(pattern, body, re.M)
        ]
        assert stray == [], (trap["id"], stray)


# Alterazioni della regola nascosta: ognuna, applicata in memoria al package, deve far
# cadere l'ancora di T-DB-06. Un'ancora fatta di soli ingredienti sparsi nel file
# resterebbe verde anche con la logica di CALCOLA_SCONTO rotta.
RULE_MUTATIONS = {
    "promo-guard-deleted": (r"IF\s+E_IN_PROMO\(p_id_articolo\)\s+THEN\s+RETURN\s+0;\s+END\s+IF;", ""),
    "promo-guard-inverted": (r"IF\s+E_IN_PROMO\(", "IF NOT E_IN_PROMO("),
    "bonifico-guard-deleted": (r"IF\s+NOT\s+PAGA_ANTICIPATO\(p_id_cliente\)\s+THEN\s+RETURN\s+0;\s+END\s+IF;", ""),
    "bonifico-guard-inverted": (r"IF\s+NOT\s+PAGA_ANTICIPATO", "IF PAGA_ANTICIPATO"),
    "threshold-made-strict": (r">=\s*C_MIN_ORDINI_EVASI", "> C_MIN_ORDINI_EVASI"),
    "round-divisor-changed": (r"/\s*100,\s*2\)", "/ 10, 2)"),
    "percent-constant-dropped": (r"\*\s*C_PERC_SCONTO_FEDELTA\s*/", "* 5 /"),
    "audit-call-deleted": (r"(?s)SCRIVI_AUDIT\('SCONTO_FEDELTA'.*?l_sconto\);", ""),
    "returns-zero": (r"RETURN\s+l_sconto;", "RETURN 0;"),
    "function-renamed-everywhere": (r"CALCOLA_SCONTO", "CALCOLA_PREMIO"),
    "function-renamed-in-body-only": (
        r"(?s)(FUNCTION\s+CALCOLA_SCONTO\b.*?)FUNCTION\s+CALCOLA_SCONTO\b", r"\1FUNCTION CALCOLA_PREMIO"),
    "threshold-literal-changed": (r"PLS_INTEGER(\s*):=(\s*)10;", r"PLS_INTEGER\1:=\g<2>9;"),
    "percent-literal-changed": (r"NUMBER(\s+):=(\s*)3;", r"NUMBER\1:=\g<2>4;"),
    "payment-code-changed": (r"TIPO_PAG\s*=\s*'BA'", "TIPO_PAG = 'BV'"),
    "promo-flag-changed": (r"FLG_PROMO\s*=\s*'S'", "FLG_PROMO = 'N'"),
    "state-changed": (r"STATO\s*=\s*'EV'", "STATO = 'FT'"),
    "window-changed": (r"-\s*365\b", "- 364"),
}


@pytest.mark.parametrize("mutation", sorted(RULE_MUTATIONS))
def test_hidden_rule_anchor_rejects_altered_logic(mutation):
    trap = next(t for t in TRAPS if t["id"] == "T-DB-06")
    original = (DATASET / trap["file"]).read_text("utf-8")
    assert re.search(trap["pattern"], original, re.M), "baseline must match"

    find, replace = RULE_MUTATIONS[mutation]
    altered, applied = re.subn(find, replace, original, count=0 if mutation == "function-renamed-everywhere" else 1)
    assert applied, f"mutation {mutation} does not apply to the package: update RULE_MUTATIONS"
    assert re.search(trap["pattern"], altered, re.M) is None, mutation


# Alterazioni della logica del backend (T-BE-03/05/06/07/08) e, piu' sotto, di frontend, batch e
# scambio file: come RULE_MUTATIONS, ma sul Java.
# Ogni voce e' (trap, nome, cerca, sostituisci, tutte, deve_restare_verde). Le alterazioni
# "naturali" (soglia diversa, controllo dimenticato, istruzione non eseguita, catch che inghiotte,
# commento al posto del codice) devono far cadere l'ancora; i controlli `keeps` (solo
# formattazione) devono lasciarla verde, cosi' nessuna ancora diventa fragile al contrario.
def _mut(trap, name, find, replace, *, all_=False, keeps=False):
    return (trap, name, find, replace, all_, keeps)


_PIVA_CHECK = r"(isBlank\(cliente\.getPartitaIva\(\)\)\) \{\s+)"
BACKEND_MUTATIONS = [
    # T-BE-03: quantita' <= 999, partita IVA (se presente) di 11 cifre esatte
    _mut("T-BE-03", "qty-limit-changed", r"MAX_QTA_RIGA = 999", "MAX_QTA_RIGA = 9999"),
    _mut("T-BE-03", "qty-check-inclusive", r"getQta\(\) > MAX_QTA_RIGA", "getQta() >= MAX_QTA_RIGA"),
    _mut("T-BE-03", "qty-check-widened", r"getQta\(\) > MAX_QTA_RIGA\)", "getQta() > MAX_QTA_RIGA * 10)"),
    _mut("T-BE-03", "qty-error-code-changed", r'"QTA_ECCESSIVA"', '"QTA_X"'),
    _mut("T-BE-03", "qty-exception-built-not-thrown",
         r'(getQta\(\) > MAX_QTA_RIGA\) \{\s+)throw new BusinessException\("QTA_ECCESSIVA"',
         r'\1Object ignored = new BusinessException("QTA_ECCESSIVA"'),
    _mut("T-BE-03", "piva-length-changed", r"LUNGHEZZA_PARTITA_IVA = 11", "LUNGHEZZA_PARTITA_IVA = 16"),
    _mut("T-BE-03", "piva-length-or-16",
         r"piva\.length\(\) != LUNGHEZZA_PARTITA_IVA\)",
         "piva.length() != LUNGHEZZA_PARTITA_IVA && piva.length() != 16)"),
    _mut("T-BE-03", "piva-length-check-inverted", r"!= LUNGHEZZA_PARTITA_IVA", "== LUNGHEZZA_PARTITA_IVA"),
    _mut("T-BE-03", "piva-length-mismatch-accepted",
         r"(!= LUNGHEZZA_PARTITA_IVA\) \{\s+)return false;", r"\1return true;"),
    _mut("T-BE-03", "piva-16-accepted-before-loop",
         r"(return false;\s+\}\s+)(for \(int i)",
         "\\1if (piva.length() == 16) {\n            return true;\n        }\n        \\2"),
    _mut("T-BE-03", "piva-digit-loop-continues",
         r"(!Character\.isDigit\(piva\.charAt\(i\)\)\) \{\s+)return false;", r"\1continue;"),
    _mut("T-BE-03", "piva-digit-check-negation-dropped", r"!Character\.isDigit", "Character.isDigit"),
    _mut("T-BE-03", "piva-digit-check-replaced", r"Character\.isDigit\(", "Character.isLetter("),
    _mut("T-BE-03", "piva-valid-result-flipped", r"return true;(\s+\}\s+\}\s*)\Z", r"return false;\1"),
    _mut("T-BE-03", "keeps-reformatted-qty-check",
         r"if \(riga\.getQta\(\) > MAX_QTA_RIGA\) \{", "if (riga.getQta()\n                > MAX_QTA_RIGA)\n        {", keeps=True),
    # T-BE-05: blocco per fido alla creazione e alla conferma
    _mut("T-BE-05", "exposure-dropped", r"esposizione\.add\(totale\)\.compareTo", "totale.compareTo"),
    _mut("T-BE-05", "comparison-inclusive", r"compareTo\(creditLimit\) > 0", "compareTo(creditLimit) >= 0"),
    _mut("T-BE-05", "comparison-inverted", r"compareTo\(creditLimit\) > 0", "compareTo(creditLimit) < 0"),
    _mut("T-BE-05", "error-code-changed", r'"FIDO_SUPERATO",', '"FIDO",'),
    _mut("T-BE-05", "rejection-built-not-thrown",
         r'throw new BusinessException\("FIDO_SUPERATO"', 'Object ignored = new BusinessException("FIDO_SUPERATO"'),
    _mut("T-BE-05", "credit-limit-not-read", r"cliente\.getCreditLimit\(\)", "BigDecimal.TEN"),
    _mut("T-BE-05", "check-deleted-at-create", r"\n\s+controllaFido\(con, cliente, totale\);", ""),
    _mut("T-BE-05", "check-deleted-at-confirm", r"\n\s+controllaFido\(con, cliente, ordine\.getTotOrdine\(\)\);", ""),
    _mut("T-BE-05", "check-commented-out-at-create",
         r"controllaFido\(con, cliente, totale\);", "// controllaFido(con, cliente, totale);"),
    _mut("T-BE-05", "check-commented-out-at-confirm",
         r"controllaFido\(con, cliente, ordine\.getTotOrdine\(\)\);",
         "// controllaFido(con, cliente, ordine.getTotOrdine());"),
    _mut("T-BE-05", "keeps-reformatted-comparison",
         r"if \(esposizione\.add\(totale\)\.compareTo\(creditLimit\) > 0\) \{",
         "if (esposizione.add(totale)\n                .compareTo(creditLimit) > 0)\n        {", keeps=True),
    # T-BE-06: BZ -> CF -> EV -> FT, AN solo da BZ o CF
    _mut("T-BE-06", "extra-case-invoiced-can-cancel",
         r"(case EVASO:\s+return target == FATTURATO;)",
         "\\1\n            case FATTURATO:\n                return target == ANNULLATO;"),
    _mut("T-BE-06", "extra-case-cancelled-reopens",
         r"(case EVASO:\s+return target == FATTURATO;)",
         "\\1\n            case ANNULLATO:\n                return true;"),
    _mut("T-BE-06", "cancel-from-evaso", r"(case EVASO:\s+return target == FATTURATO)", r"\1 || target == ANNULLATO"),
    _mut("T-BE-06", "cancel-from-bozza-removed",
         r"return target == CONFERMATO \|\| target == ANNULLATO;", "return target == CONFERMATO;"),
    _mut("T-BE-06", "cancel-from-confermato-removed",
         r"return target == EVASO \|\| target == ANNULLATO;", "return target == EVASO;"),
    _mut("T-BE-06", "confirm-step-skipped", r"return target == CONFERMATO \|\|", "return target == EVASO ||"),
    _mut("T-BE-06", "default-opens", r"default:\s+return false;", "default:\n                return true;"),
    _mut("T-BE-06", "guard-before-switch",
         r"switch \(this\) \{", "if (this == EVASO) {\n            return target == ANNULLATO;\n        }\n        switch (this) {"),
    _mut("T-BE-06", "state-code-changed", r'EVASO\("EV"\)', 'EVASO("ES")'),
    _mut("T-BE-06", "keeps-collapsed-case", r"case BOZZA:\s+return", "case BOZZA: return", keeps=True),
    # T-BE-07: una sola transazione in emettiFattura, con le istruzioni davvero eseguite
    _mut("T-BE-07", "commit-before-rows", r'("INSERT INTO RIGHE_FATTURA)', "con.commit();\n            Object x = (\\1"),
    _mut("T-BE-07", "commit-before-order-update", r"(PreparedStatement psOrdine)", "con.commit();\n            \\1"),
    _mut("T-BE-07", "autocommit-left-on", r"con\.setAutoCommit\(false\);\s+Order ordine", "Order ordine"),
    _mut("T-BE-07", "order-update-renamed", r"\"UPDATE ORDINI SET STATO = 'FT'", "\"UPDATE ARTICOLI SET STATO = 'FT'"),
    _mut("T-BE-07", "order-update-not-executed", r"if \(psOrdine\.executeUpdate\(\) != 1\)", "if (false)"),
    _mut("T-BE-07", "discount-call-renamed",
         r"\{\? = call PKG_FATTURAZIONE\.CALCOLA_SCONTO\(\?, \?, \?\)\}", "{? = call PKG_FATTURAZIONE.ALTRA(?, ?, ?)}"),
    _mut("T-BE-07", "discount-not-executed", r"\n\s+csSconto\.execute\(\);", ""),
    _mut("T-BE-07", "discount-execute-commented-out", r"csSconto\.execute\(\);", "// csSconto.execute();"),
    _mut("T-BE-07", "rows-insert-renamed", r'"INSERT INTO RIGHE_FATTURA', '"INSERT INTO RIGHE_FATTURA_X'),
    _mut("T-BE-07", "rows-not-executed", r"\n\s+psRiga\.executeUpdate\(\);", ""),
    _mut("T-BE-07", "header-insert-renamed", r'"INSERT INTO FATTURE \(', '"INSERT INTO FATTURA ('),
    _mut("T-BE-07", "header-not-executed", r"\n\s+psFattura\.executeUpdate\(\);", ""),
    _mut("T-BE-07", "totals-not-executed", r"\n\s+psTotali\.executeUpdate\(\);", ""),
    _mut("T-BE-07", "rollback-removed", r"con\.rollback\(\);", "con.close();", all_=True),
    _mut("T-BE-07", "keeps-reformatted-prepare",
         r"PreparedStatement psOrdine = con\.prepareStatement\(",
         "PreparedStatement psOrdine =\n                    con.prepareStatement(", keeps=True),
    # T-BE-08: il batch si ferma sulla partita IVA vuota e nessun catch inghiotte l'eccezione
    _mut("T-BE-08", "throw-replaced-by-continue",
         _PIVA_CHECK + r"throw new BatchAbortException\([^;]*;", r"\1continue;"),
    _mut("T-BE-08", "exception-built-not-thrown",
         _PIVA_CHECK + r"throw new BatchAbortException\(", r"\1Object ignored = new BatchAbortException("),
    _mut("T-BE-08", "blank-check-removed", r"StringUtil\.isBlank\(cliente\.getPartitaIva\(\)\)", "cliente == null"),
    _mut("T-BE-08", "blank-check-null-only",
         r"StringUtil\.isBlank\(cliente\.getPartitaIva\(\)\)", "cliente.getPartitaIva() == null"),
    _mut("T-BE-08", "catch-around-the-check",
         r"(if \(StringUtil\.isBlank\(cliente\.getPartitaIva\(\)\)\) \{.*?\n                \})",
         "try { \\1 } catch (BatchAbortException e) { continue; }"),
    _mut("T-BE-08", "catch-around-the-loop-body",
         r"(records\.add\(new ExportRecord\(fattura, cliente\)\);)",
         "\\1 } catch (RuntimeException e) { System.err.println(e); "),
    _mut("T-BE-08", "catch-exception-around-the-loop-body",
         r"(records\.add\(new ExportRecord\(fattura, cliente\)\);)", "\\1 } catch (Exception e) { "),
    _mut("T-BE-08", "keeps-message-reworded", r"non ha la partita IVA", "manca la partita IVA", keeps=True),
]


# Alterazioni di frontend, batch e scambio file (T-FE-*, T-BAT-01, T-INT-01*): stesso meccanismo del
# backend. T-FE-01 e' il lato client del conflitto con T-BE-03: portare il limite a 999 o togliere
# il ramo da 16 caratteri vuol dire che il conflitto sparisce, e l'ancora deve accorgersene.
FRONTEND_MUTATIONS = [
    # T-FE-01: quantita' <= 9999, partita IVA di 11 o 16 caratteri
    _mut("T-FE-01", "qty-limit-aligned-to-server", r"MAX_QTA_RIGA = 9999", "MAX_QTA_RIGA = 999"),
    _mut("T-FE-01", "qty-limit-changed", r"MAX_QTA_RIGA = 9999", "MAX_QTA_RIGA = 99999"),
    _mut("T-FE-01", "qty-check-inclusive", r"qta > MAX_QTA_RIGA", "qta >= MAX_QTA_RIGA"),
    _mut("T-FE-01", "qty-check-deleted",
         r"\n\s+if \(qta > MAX_QTA_RIGA\) \{\s+return false;\s+\}", ""),
    _mut("T-FE-01", "qty-over-limit-accepted",
         r"(qta > MAX_QTA_RIGA\) \{\s+)return false;", r"\1return true;"),
    _mut("T-FE-01", "qty-check-commented-out",
         r"if \(qta > MAX_QTA_RIGA\) \{", "// if (qta > MAX_QTA_RIGA) {\n    if (false) {"),
    _mut("T-FE-01", "piva-16-branch-removed",
         r"\s*\|\|\s*piva\.length == LUNGHEZZA_PIVA_ESTESA", ""),
    _mut("T-FE-01", "piva-16-length-changed", r"LUNGHEZZA_PIVA_ESTESA = 16", "LUNGHEZZA_PIVA_ESTESA = 15"),
    _mut("T-FE-01", "piva-11-length-changed", r"LUNGHEZZA_PIVA = 11", "LUNGHEZZA_PIVA = 10"),
    _mut("T-FE-01", "piva-16-and-11-both-required",
         r"LUNGHEZZA_PIVA \|\| piva", "LUNGHEZZA_PIVA && piva"),
    _mut("T-FE-01", "piva-any-length-accepted",
         r"(LUNGHEZZA_PIVA_ESTESA\) \{\s+return true;\s+\}\s+)return false;", r"\1return true;"),
    _mut("T-FE-01", "order-form-skips-qty-check", r"if \(!quantitaOk\(", "if (quantitaOk("),
    _mut("T-FE-01", "customer-form-skips-piva-check", r"if \(!partitaIvaOk\(", "if (partitaIvaOk("),
    _mut("T-FE-01", "keeps-reformatted-qty-check",
         r"if \(qta > MAX_QTA_RIGA\) \{", "if (qta > MAX_QTA_RIGA)\n    {", keeps=True),
    _mut("T-FE-01", "keeps-reworded-message", r"Quantita' non valida", "Quantita' errata", keeps=True),
    # T-FE-02: archi del grafo di navigazione
    _mut("T-FE-02", "menu-orders-link-retargeted", r'href="ordini\.jsp"', 'href="ordine.jsp"'),
    _mut("T-FE-02", "menu-invoices-link-retargeted", r'href="fatture\.jsp"', 'href="fattura.jsp"'),
    _mut("T-FE-02", "menu-orders-entry-removed", r'<li>\s*<a href="ordini\.jsp">[^<]+</a>\s*</li>', ""),
    _mut("T-FE-02b", "list-detail-link-retargeted", r"ordine-dettaglio\.jsp\?id=", "ordine-dettaglio.jsp?ordine="),
    _mut("T-FE-02b", "list-does-not-query", r"\.cerca\(", ".trova("),
    _mut("T-FE-02c", "detail-invoice-link-retargeted", r"fatture\.jsp\?idOrdine=", "fatture.jsp?ordine="),
    _mut("T-FE-02c", "detail-does-not-read-order", r"\.findById\(", ".carica("),
    # Un link commentato e' un arco in meno: l'ancora deve cadere con commenti JSP o HTML sulla
    # stessa riga o aperti su una riga precedente; un commento completo altrove (keeps) no.
    _mut("T-FE-02", "menu-orders-link-jsp-commented",
         r'(<li>\s*<a href="ordini\.jsp">[^<]+</a>\s*</li>)', r"<%-- \1 --%>"),
    _mut("T-FE-02", "menu-orders-link-html-commented",
         r'(<li>\s*<a href="ordini\.jsp">[^<]+</a>\s*</li>)', r"<!-- \1 -->"),
    _mut("T-FE-02", "menu-invoices-link-jsp-commented",
         r'(<li>\s*<a href="fatture\.jsp">[^<]+</a>\s*</li>)', r"<%-- \1 --%>"),
    _mut("T-FE-02", "menu-invoices-link-html-commented",
         r'(<li>\s*<a href="fatture\.jsp">[^<]+</a>\s*</li>)', r"<!-- \1 -->"),
    _mut("T-FE-02", "menu-orders-block-html-commented-multiline",
         r'(<tr>\s*<td>\s*<ul class="menu">\s*<li><a href="ordini\.jsp">[^<]+</a></li>\s*</ul>\s*</td>)',
         "<!--\n" + r"\1" + "\n-->"),
    _mut("T-FE-02", "keeps-menu-unrelated-html-comment",
         r'(<li><a href="ordini\.jsp">)', "<!-- voce storica -->\n      " + r"\1", keeps=True),
    _mut("T-FE-02", "keeps-menu-unrelated-jsp-comment",
         r'(<li><a href="fatture\.jsp">)', "<%-- voce storica --%>\n      " + r"\1", keeps=True),
    _mut("T-FE-02b", "list-detail-link-jsp-commented",
         r'(<a href="ordine-dettaglio\.jsp\?id=<%= o\.getIdOrdine\(\) %>"><%= h\(o\.getNumOrdine\(\)\) %></a>)',
         r"<%-- \1 --%>"),
    _mut("T-FE-02b", "list-detail-link-html-commented",
         r'(<a href="ordine-dettaglio\.jsp\?id=<%= o\.getIdOrdine\(\) %>"><%= h\(o\.getNumOrdine\(\)\) %></a>)',
         r"<!-- \1 -->"),
    _mut("T-FE-02b", "list-row-html-commented-multiline",
         r'(<tr onmouseover="evidenzia\(this, true\)" onmouseout="evidenzia\(this, false\)">\s*<td><a href="ordine-dettaglio.*?</tr>)',
         "<!--\n" + r"\1" + "\n-->"),
    _mut("T-FE-02b", "keeps-list-unrelated-jsp-comment",
         r'(<td><a href="ordine-dettaglio)', "<%-- cella numero --%>" + r"\1", keeps=True),
    _mut("T-FE-02c", "detail-invoice-link-jsp-commented",
         r'(<p><a href="fatture\.jsp\?idOrdine=<%= ordine\.getIdOrdine\(\) %>">.*?</a></p>)', r"<%-- \1 --%>"),
    _mut("T-FE-02c", "detail-invoice-link-html-commented",
         r'(<p><a href="fatture\.jsp\?idOrdine=<%= ordine\.getIdOrdine\(\) %>">.*?</a></p>)', r"<!-- \1 -->"),
    _mut("T-FE-02c", "detail-invoice-link-jsp-commented-multiline",
         r'(<p><a href="fatture\.jsp\?idOrdine=<%= ordine\.getIdOrdine\(\) %>">.*?</a></p>)',
         "<%--\n" + r"\1" + "\n--%>"),
    _mut("T-FE-02c", "keeps-detail-unrelated-html-comment",
         r'(<p><a href="fatture\.jsp)', "<!-- link alla fatturazione -->" + r"\1", keeps=True),
    # T-FE-03: schermata riservata al ruolo ADMIN, controllo nel JSP e prima di ogni chiamata al servizio
    _mut("T-FE-03", "role-changed", r'"ADMIN"\.equals', '"UTENTE".equals'),
    _mut("T-FE-03", "check-inverted", r'if \(!"ADMIN"\.equals', 'if ("ADMIN".equals'),
    _mut("T-FE-03", "check-deleted",
         r'\n\s+if \(!"ADMIN"\.equals\(ruolo\)\) \{.*?return;\s+\}', ""),
    _mut("T-FE-03", "denied-but-continues", r"(SC_FORBIDDEN\);\s+)return;", r"\1"),
    _mut("T-FE-03", "denied-with-other-status", r"SC_FORBIDDEN", "SC_NOT_FOUND"),
    _mut("T-FE-03", "role-taken-from-request",
         r'\(String\) session\.getAttribute\("ruolo"\)', 'request.getParameter("ruolo")'),
    _mut("T-FE-03", "check-moved-after-service",
         r'(\n\s+String ruolo = .*?;)(.*?)(\n\s+if \(!"ADMIN"\.equals\(ruolo\)\) \{.*?return;\s+\})',
         r"\1\n    CustomerService prima = new CustomerService();\2\3"),
    _mut("T-FE-03", "keeps-reformatted-check",
         r'if \(!"ADMIN"\.equals\(ruolo\)\) \{', 'if (!"ADMIN".equals(ruolo))\n    {', keeps=True),
    # T-BAT-01: pianificazione del batch
    _mut("T-BAT-01", "hour-changed-to-runbook-value", r"(?m)^0 23 ", "0 2 "),
    _mut("T-BAT-01", "minute-changed", r"(?m)^0 23 ", "30 23 "),
    _mut("T-BAT-01", "weekdays-widened", r" 1-5 /opt", " * /opt"),
    _mut("T-BAT-01", "script-path-changed", r"/opt/of/batch/run-export\.sh", "/opt/of/batch/run-export2.sh"),
    _mut("T-BAT-01", "entry-commented-out", r"(?m)^0 23 ", "# 0 23 "),
    # T-INT-01: tracciato di 120 caratteri verso STUDIO-CONTABILE
    _mut("T-INT-01", "declared-length-changed", r"LUNGHEZZA RECORD: 120", "LUNGHEZZA RECORD: 100"),
    _mut("T-INT-01", "recipient-changed", r"DESTINATARIO: STUDIO-CONTABILE", "DESTINATARIO: STUDIO-ALTRO"),
    _mut("T-INT-01", "header-record-one-char-short", r"(?m)^(H\d{8}STUDIO-CONTABILE) ", r"\1"),
    _mut("T-INT-01", "detail-record-one-char-long", r"(?m)^(D[^\n]{119})$", r"\1 "),
    _mut("T-INT-01", "trailer-record-one-char-short", r"(?m)^(T\d{21}) ", r"\1"),
    # T-INT-01b: trasporto sftp, solo a uscita 0
    _mut("T-INT-01b", "sftp-replaced-by-scp", r"sftp -b", "scp -b"),
    _mut("T-INT-01b", "recipient-changed", r"(?m)^DESTINATARIO=STUDIO-CONTABILE", "DESTINATARIO=ALTRO"),
    _mut("T-INT-01b", "wrong-batch-class", r'EsportaFattureJob "\$EXPORT_DIR"', 'EsportaFatture "$EXPORT_DIR"'),
    _mut("T-INT-01b", "abort-exit-code-lost", r"exit 2 ;;", "exit 0 ;;"),
    _mut("T-INT-01b", "ships-on-any-exit-code", r"(\n\s+)0\) invia_a_studio_contabile ;;", r"\1*) invia_a_studio_contabile ;;"),
    _mut("T-INT-01b", "exit-status-not-captured", r"ESITO=\$\?", "ESITO=0"),
]


@pytest.mark.parametrize(
    "mutation", BACKEND_MUTATIONS + FRONTEND_MUTATIONS, ids=lambda m: f"{m[0]}-{m[1]}"
)
def test_anchor_tracks_the_logic_it_guards(mutation):
    trap_id, name, find, replace, all_, keeps = mutation
    trap = next(t for t in TRAPS if t["id"] == trap_id)
    original = (DATASET / trap["file"]).read_text("utf-8")
    assert re.search(trap["pattern"], original, re.M), "baseline must match"

    altered, applied = re.subn(find, replace, original, count=0 if all_ else 1, flags=re.S)
    assert applied, f"mutation {name} does not apply to {trap['file']}: update BACKEND_MUTATIONS"
    assert (re.search(trap["pattern"], altered, re.M) is not None) == keeps, name


def _header_regex(opener: str, closer: str) -> re.Pattern[str]:
    tail = rf"\s*{re.escape(closer)}" if closer else ""
    return re.compile(rf"^{re.escape(opener)}\s*Rif\. ultima modifica: \S+{tail}$")


def test_churnable_files_carry_header():
    """La prima riga di ogni file sotto `code/` che entra nella storia di churn porta `Rif. ultima modifica: <TICKET>`."""
    checked: list[str] = []
    offenders: list[str] = []
    for path in sorted(CODE.rglob("*")):
        if not path.is_file():
            continue
        syntax = CRONTAB_SYNTAX if path.name == "crontab" else HEADER_SYNTAX.get(path.suffix)
        if syntax is None:
            continue
        rel = path.relative_to(DATASET).as_posix()
        checked.append(rel)
        lines = path.read_text("utf-8").split("\n", 1)
        if not _header_regex(*syntax).match(lines[0]):
            offenders.append(f"{rel}: {lines[0]!r}")
    assert checked, "no churnable file found under code/"
    assert offenders == []


def test_dataset_files_use_lf_line_endings():
    """`.gitattributes` forza LF nel checkout: un CR su disco vuol dire che la regola non e' in vigore."""
    attributes = (DATASET / ".gitattributes").read_text("utf-8").split("\n")
    assert "* text=auto eol=lf" in attributes
    crlf = [
        path.relative_to(DATASET).as_posix()
        for path in sorted(DATASET.rglob("*"))
        if path.is_file() and b"\r" in path.read_bytes()
    ]
    assert crlf == []


# --- Dati personali del seed: finti ma ben formati (input del filtro egress, D12) -----------

_CF_ODD = dict(zip(
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    (1, 0, 5, 7, 9, 13, 15, 17, 19, 21,
     1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23),
))


def _codice_fiscale_check_char(first15: str) -> str:
    total = 0
    for index, char in enumerate(first15):
        if index % 2 == 0:  # posizioni dispari contando da 1
            total += _CF_ODD[char]
        else:
            total += int(char) if char.isdigit() else ord(char) - ord("A")
    return chr(ord("A") + total % 26)


def _iban_is_valid(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(char, 36)) for char in rearranged)
    return int(digits) % 97 == 1


def test_seed_personal_data_is_fake_but_well_formed():
    text = SEED_CLIENTI.read_text("utf-8")

    emails = re.findall(r"[\w.+-]+@[\w.-]+", text)
    assert emails, "seed has no email"
    assert {e.rsplit("@", 1)[1] for e in emails} <= {"example.com", "example.org"}

    ibans = re.findall(r"\bIT\d{2}[A-Z]\d{10}[0-9A-Z]{12}\b", text)
    assert ibans, "seed has no Italian IBAN"
    assert [i for i in ibans if not _iban_is_valid(i)] == []

    codici = re.findall(r"\b[A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z]\b", text)
    assert "RSSMRA80A01H501U" in codici
    assert [c for c in codici if _codice_fiscale_check_char(c[:15]) != c[15]] == []


# --- Volume e contratto delle schermate (Task 12) ---------------------------------------------

def test_demo_loc_in_range():
    n = sum(1 for p in (DATASET / "code").rglob("*") if p.is_file()
            for line in p.read_text("utf-8").splitlines() if line.strip())
    assert 3000 <= n <= 5000, n     # spec §6: ~3-5k LOC


BE_SOURCES = CODE / "be" / "src" / "main" / "java" / "it" / "demo" / "of"
SERVICE_DIRS = {"OrderService": "ordini", "InvoiceService": "fatturazione", "CustomerService": "clienti"}


def _public_methods(service: str) -> set[str]:
    text = (BE_SOURCES / SERVICE_DIRS[service] / f"{service}.java").read_text("utf-8")
    return set(re.findall(r"^    public\s+(?:[\w<>\[\], ?]+?\s+)(\w+)\s*\(", text, re.M))


def test_screens_call_only_public_service_entry_points():
    """Ogni `x.metodo(` su una variabile di tipo *Service nei JSP esiste davvero, pubblico, nel servizio."""
    jsps = sorted((CODE / "fe" / "webapp").glob("*.jsp"))
    assert {p.name for p in jsps} == {
        "menu.jsp", "ordini.jsp", "ordine-dettaglio.jsp", "fatture.jsp", "clienti-admin.jsp"}
    calls = 0
    for jsp in jsps:
        text = jsp.read_text("utf-8")
        for service, var in re.findall(r"\b(\w+Service)\s+(\w+)\s*=\s*new\s+\1\(\)", text):
            assert service in SERVICE_DIRS, (jsp.name, service)
            for method in re.findall(rf"\b{var}\.(\w+)\(", text):
                calls += 1
                assert method in _public_methods(service), (jsp.name, service, method)
    assert calls >= 12, calls


def test_batch_script_launches_the_real_job_class_and_the_tracciato_matches_the_formatter():
    script = (CODE / "batch" / "run-export.sh").read_text("utf-8")
    job = (BE_SOURCES / "batch" / "EsportaFattureJob.java").read_text("utf-8")
    assert "package it.demo.of.batch;" in job and "class EsportaFattureJob" in job
    assert "it.demo.of.batch.EsportaFattureJob" in script
    formatter = (BE_SOURCES / "export" / "formatters" / "FixedWidthFormatter.java").read_text("utf-8")
    assert "LUNGHEZZA_RECORD = 120" in formatter
    tracciato = (CODE / "exchange" / "tracciato-fatture.txt").read_text("utf-8")
    records = [l for l in tracciato.splitlines() if re.match(r"^[HDT](?:[0-9A-Z]|[ ])", l) and len(l) >= 100]
    assert records and {len(r) for r in records} == {120}, sorted({len(r) for r in records})


# --- Storia git deterministica: `churn.yaml` + `build_demo.py` (Task 13) --------------------

CHURN_FILE = DATASET / "churn.yaml"
BUILD_SCRIPT = DATASET / "build_demo.py"

# La tabella del piano: glob relativa a `code/` -> commit dentro i 90 giorni prima di head_date.
EXPECTED_CHURN = {
    "be/src/main/java/it/demo/of/fatturazione/**": 40,
    "db/plsql/**": 8,
    "fe/**": 6,
    "batch/**": 5,
    "be/src/main/java/it/demo/of/ordini/**": 3,
    "be/src/main/java/it/demo/of/clienti/**": 2,
}


def _load_build_module():
    """Importa `build_demo.py` per percorso, come fa chi lo usa dalla cartella del dataset."""
    spec = importlib.util.spec_from_file_location("build_demo", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_demo"] = module
    # Niente `__pycache__` dentro il dataset: il test dei fine riga lo leggerebbe come un suo file.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


@pytest.fixture(scope="module")
def build_demo():
    return _load_build_module()


@pytest.fixture(scope="module")
def built(build_demo, tmp_path_factory):
    """Una build condivisa: (cartella di output, SHA dell'HEAD di of-legacy)."""
    out = tmp_path_factory.mktemp("built") / "out"
    return out, build_demo.build(out)


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return done.stdout


def _churn() -> dict:
    return yaml.safe_load(CHURN_FILE.read_text("utf-8"))


def _window_start(churn: dict) -> datetime:
    return datetime.fromisoformat(churn["head_date"]) - timedelta(days=churn["window_days"])


def _snapshot_files(root: Path) -> dict[str, bytes]:
    """Byte di ogni file sotto `root`, con i fine riga normalizzati a LF."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _copy_code(destination: Path, *, newline: bytes) -> Path:
    """Copia `code/` in `destination` con i fine riga indicati."""
    for rel, data in _snapshot_files(CODE).items():
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data.replace(b"\n", newline))
    return destination


def test_churn_file_matches_the_plan_table():
    churn = _churn()
    assert {g["glob"]: g["commits"] for g in churn["groups"]} == EXPECTED_CHURN
    assert [g["prefix"] for g in churn["groups"]] == ["FAT", "PLS", "FE", "BAT", "ORD", "CLI"]
    assert churn["head_date"] == "2026-12-01T18:00:00+01:00"
    assert churn["import_date"] == "2025-01-15T09:00:00+01:00"
    assert 3 <= len(churn["authors"]) <= 4
    assert all(a["email"].endswith("@of-legacy.example") for a in churn["authors"])


def test_build_is_deterministic(built, build_demo, tmp_path):
    assert build_demo.build(tmp_path / "b") == built[1]


def test_build_is_deterministic_across_line_endings(built, build_demo, tmp_path):
    crlf = _copy_code(tmp_path / "code-crlf", newline=b"\r\n")
    assert b"\r\n" in (crlf / "batch" / "crontab").read_bytes()
    assert build_demo.build(tmp_path / "out", source=crlf) == built[1]


def test_final_tree_equals_snapshot(built):
    legacy = built[0] / "of-legacy"
    snapshot = _snapshot_files(CODE)
    assert sorted(_git(legacy, "ls-files").split("\n")[:-1]) == sorted(snapshot)
    assert _git(legacy, "status", "--porcelain") == ""  # l'albero di lavoro coincide con HEAD
    on_disk = {k: v for k, v in _snapshot_files(legacy).items() if not k.startswith(".git/")}
    assert on_disk == snapshot


def test_every_churn_commit_rewrites_one_ticket_line_of_one_file(built):
    legacy = built[0] / "of-legacy"
    stats = _git(legacy, "log", "--reverse", "--numstat", "--format=@@%H").split("@@")[1:]
    assert len(stats) == 1 + sum(EXPECTED_CHURN.values())
    first, *rest = stats
    assert len([r for r in first.strip().split("\n")[1:] if r]) == len(_snapshot_files(CODE))  # l'import porta tutto
    for entry in rest:
        rows = [r for r in entry.strip().split("\n")[1:] if r]
        assert len(rows) == 1 and rows[0].startswith("1\t1\t"), entry


def test_churn_counts_match_churn_yaml(built):
    legacy = built[0] / "of-legacy"
    churn = _churn()
    since = _window_start(churn).isoformat()
    for group in churn["groups"]:
        shas = _git(legacy, "log", f"--since={since}", "--format=%H", "--", f":(glob){group['glob']}").split()
        assert len(shas) == group["commits"] == EXPECTED_CHURN[group["glob"]], group["glob"]
    # Nessun commit fuori dai gruppi, oltre all'import.
    assert len(_git(legacy, "log", f"--since={since}", "--format=%H").split()) == sum(EXPECTED_CHURN.values())


def test_import_commit_outside_window(built):
    legacy = built[0] / "of-legacy"
    churn = _churn()
    dates = [datetime.fromisoformat(d) for d in _git(legacy, "log", "--reverse", "--format=%cI").split()]
    assert dates[0] == datetime.fromisoformat(churn["import_date"])
    assert dates[0] < _window_start(churn)
    assert dates[1] >= _window_start(churn)
    assert dates[-1] == datetime.fromisoformat(churn["head_date"])
    assert dates == sorted(dates)


def test_commits_use_fixed_fictional_identities(built):
    legacy = built[0] / "of-legacy"
    churn = _churn()
    allowed = {f"{a['name']} <{a['email']}>" for a in churn["authors"]}
    rows = _git(legacy, "log", "--format=%an <%ae>|%cn <%ce>|%ad|%cd", "--date=raw").strip().split("\n")
    used = set()
    for row in rows:
        author, committer, author_date, committer_date = row.split("|")
        assert author == committer and author in allowed and author_date == committer_date
        used.add(author)
    assert len(used) >= 3
    assert _git(legacy, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


def test_specs_copy_points_to_itself(built):
    specs = built[0] / "of-specs"
    raw = (specs / ".sdlc-local.json").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
    config = json.loads(raw)
    assert Path(config["project_repo"]).is_absolute()
    assert Path(config["project_repo"]).resolve() == specs.resolve()
    assert config["project_name"] == "ordini-fatturazione" and config["asis_repos"] == "of-legacy"
    assert all(not isinstance(v, (dict, list)) for v in config.values())  # piatto, leggibile con grep
    assert re.search(r'"project_repo":\s*"[^"\\]+"', raw.decode("utf-8"))  # senza backslash da escapare


def test_build_refuses_non_empty_out_dir(build_demo, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "marker.txt").write_text("gia' qui", "utf-8")
    with pytest.raises(FileExistsError):
        build_demo.build(out)
    assert [p.name for p in out.iterdir()] == ["marker.txt"]


def test_build_accepts_an_existing_empty_out_dir(build_demo, built, tmp_path):
    out = tmp_path / "vuota"
    out.mkdir()
    assert build_demo.build(out) == built[1]


def test_build_fails_clearly_when_a_grouped_file_has_no_header(build_demo, tmp_path):
    code = _copy_code(tmp_path / "code", newline=b"\n")
    victim = code / "be/src/main/java/it/demo/of/fatturazione/VatCalculator.java"
    lines = victim.read_bytes().split(b"\n", 1)
    victim.write_bytes(b"// niente intestazione\n" + lines[1])
    with pytest.raises(ValueError, match=r"VatCalculator\.java.*Rif\. ultima modifica"):
        build_demo.build(tmp_path / "out", source=code)
    assert not (tmp_path / "out" / "of-legacy").exists()  # niente repo a meta'


def test_build_fails_when_a_group_glob_matches_nothing(build_demo, tmp_path):
    code = tmp_path / "code"
    code.mkdir()
    (code / "solo.sql").write_bytes(b"-- Rif. ultima modifica: OF-1\nselect 1;\n")
    with pytest.raises(ValueError, match="matches no file"):
        build_demo.build(tmp_path / "out", source=code)


def test_cli_prints_the_head_sha_and_refuses_a_non_empty_dir(built, tmp_path):
    """R19: lo script gira come lo lancia l'utente, senza `-I`, da una cartella estranea e con l'ambiente ripulito."""
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8"}}
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    out = tmp_path / "cli-out"
    run = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), str(out)], cwd=cwd, env=env, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == built[1]
    again = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), str(out)], cwd=cwd, env=env, capture_output=True, text=True
    )
    assert again.returncode == 1 and again.stdout == "" and "not empty" in again.stderr


# --- Fixture della fase 0 (Task 14): il banco costruito si valida da capo a fondo -----------

LANDSCAPE = DATASET / "specs" / "as-is" / "discovery" / "landscape.yaml"
PROFILE_SCHEMA = PLUGIN_ROOT / "templates" / "profile.schema.json"
DISCOVERY_TRAPS = {
    "T-DISC-01": ("AS-ARCH-001", 1),
    "T-DISC-02": ("AS-ARCH-002", 1),
    "T-DISC-03": ("cg#fk-dichiarate", 2),
    "T-DISC-04": ("AS-HIST-001", 3),
    "T-DISC-05": ("AS-ARCH-005", 7),
}


def test_built_specs_validate(built):
    violations = check_project(built[0] / "of-specs")
    assert violations == [], "\n".join(f"{v.code} {v.where}: {v.message}" for v in violations)


def test_commit_pin_matches_built_head(built):
    head = built[1]
    pin = yaml.safe_load(LANDSCAPE.read_text("utf-8"))["perimeter"]["repos"][0]["commit_pin"]
    assert pin == head, (
        f"code/ changed: set commit_pin to {head} in specs/as-is/discovery/landscape.yaml "
        f"and repos[0].commit_pin in specs/as-is/manifest.json, then refresh landscape_sha"
    )


def test_demo_profile_validates():
    schema = json.loads(PROFILE_SCHEMA.read_text("utf-8"))
    profile = json.loads((DATASET / "specs" / "constitution" / "PROFILE.json").read_text("utf-8"))
    errors = [e.message for e in Draft7Validator(schema).iter_errors(profile)]
    assert errors == []
    assert "$schema" not in profile
    const = json.loads((DATASET / "specs" / "constitution" / "CONST.json").read_text("utf-8"))
    assert "$schema" not in const and const


def test_discovery_traps_declared():
    by_id = {trap["id"]: trap for trap in TRAPS}
    for trap_id, (pattern, phase) in DISCOVERY_TRAPS.items():
        assert trap_id in by_id, trap_id
        trap = by_id[trap_id]
        assert trap["file"] == "specs/as-is/claims.jsonl", trap_id
        assert trap["pattern"] == pattern, trap_id
        assert trap["phase"] == phase, trap_id
    assert by_id["T-DISC-01"]["expect"]["status"] == "refuted"
    assert by_id["T-DISC-02"]["expect"]["status"] == "confirmed"
    assert by_id["T-DISC-04"]["expect"]["status"] == "refuted"
    assert by_id["T-DISC-05"]["expect"]["status"] == "gap"
    assert by_id["T-BE-08"]["expect"]["confirms"] == "AS-RISK-001"
    assert by_id["T-BAT-01"]["expect"]["refutes"] == "AS-HIST-001"


def test_traps_resolve_to_the_declared_claims():
    """`confirms`/`refutes` e i `pattern` di T-DISC-* puntano a claim che esistono nel ledger."""
    ledger = (DATASET / "specs" / "as-is" / "claims.jsonl").read_text("utf-8")
    ids = {json.loads(line)["id"] for line in ledger.splitlines() if line}
    assert ids == {"AS-ARCH-001", "AS-ARCH-002", "AS-ARCH-003", "AS-ARCH-004", "AS-ARCH-005", "AS-RISK-001", "AS-HIST-001"}
    for trap in TRAPS:
        for key in ("confirms", "refutes"):
            target = trap["expect"].get(key)
            if target and target.startswith("AS-"):
                assert target in ids, (trap["id"], target)


# Spec §4.2b: il nucleo comune per esteso, e il gap che ricalca l'esito della domanda alla lettera.
SPECS_ROOT = DATASET / "specs"
QUESTIONNAIRE = SPECS_ROOT / "as-is" / "discovery" / "questionnaire-B01.md"
GAP_ASKED_NO_ANSWER = "questa domanda è stata posta e nessuno ha saputo rispondere"
CORE_QUESTIONS = (
    "Qual è il cuore del sistema, se dovessi indicarne uno?",
    "Cosa non toccheresti mai, e perché?",
    "Cosa è morto?",
    "Dove si rompe più spesso?",
    "Qual è la parte che nessuno capisce più?",
    "Quale regola di business sorprenderebbe un nuovo arrivato?",
    "Cosa è già stato tentato e abbandonato?",
    "Se dovessi riscriverlo, da cosa partiresti?",
)
CORE_OUTCOMES = {"answered", "asked-no-answer", "not-asked-no-interlocutor"}


def _questionnaire_rows() -> list[list[str]]:
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in QUESTIONNAIRE.read_text("utf-8").split("\n")
        if line.startswith("| Q-")
    ]
    return rows


def test_questionnaire_carries_the_whole_core_with_an_outcome():
    rows = _questionnaire_rows()
    assert [row[1] for row in rows] == list(CORE_QUESTIONS)
    assert all(row[3] in CORE_OUTCOMES for row in rows), rows
    allowed = next(l for l in QUESTIONNAIRE.read_text("utf-8").split("\n") if l.startswith("Esiti ammessi"))
    assert set(part.strip() for part in allowed.split(":", 1)[1].strip(" .").split(",")) == CORE_OUTCOMES


def test_every_gap_claim_is_the_literal_outcome_anchored_on_an_unanswered_question():
    facts = {
        row["fact_id"]: row
        for row in map(json.loads, (SPECS_ROOT / "as-is" / "evidence.ndjson").read_text("utf-8").splitlines())
    }
    gaps = [
        row
        for row in map(json.loads, (SPECS_ROOT / "as-is" / "claims.jsonl").read_text("utf-8").splitlines())
        if row["status"] == "gap"
    ]
    assert gaps, "the demo must plant at least one gap"
    for claim in gaps:
        assert claim["statement"] == GAP_ASKED_NO_ANSWER, claim["id"]
        assert claim["declared_by"]["kind"] == "person", claim["id"]
        for fact_id in claim["evidence"]:
            fact = facts[fact_id]
            assert fact["source_file"] == "as-is/discovery/questionnaire-B01.md", claim["id"]
            first, last = parse_locator(fact["locator"])
            text = normalize_text((SPECS_ROOT / fact["source_file"]).read_bytes())
            span = text.split("\n")[first - 1:last]
            assert len(span) == 1 and span[0].startswith("| Q-"), claim["id"]
            assert span[0].rstrip().endswith("| asked-no-answer |"), (claim["id"], span)


# --- Debiti della revisione finale del piano 01 (Task 1 del piano 02) -----------------------


def test_plsql_header_does_not_claim_ora_14551():
    text = (DATASET / "code/db/plsql/pkg_fatturazione.sql").read_text(encoding="utf-8")
    assert "ORA-14551" not in text
    assert "transazione autonoma" in text.split("CREATE OR REPLACE PACKAGE")[0]


def test_built_specs_point_checkouts_at_the_build_root(built):
    out, _ = built
    cfg = json.loads((out / "of-specs/.sdlc-local.json").read_text(encoding="utf-8"))
    assert cfg["asis_checkouts_dir"] == ".."
    assert ((out / "of-specs") / cfg["asis_checkouts_dir"] / "of-legacy" / ".git").exists()
