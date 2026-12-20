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

import re
from functools import lru_cache

import pytest
import yaml

from ctx_helpers import DATASET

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


# Alterazioni della logica del backend (T-BE-03/05/06/07/08): come RULE_MUTATIONS, ma sul Java.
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


@pytest.mark.parametrize("mutation", BACKEND_MUTATIONS, ids=lambda m: f"{m[0]}-{m[1]}")
def test_backend_anchor_tracks_the_rule_it_guards(mutation):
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
