"""
inject-asis-common.py

Fase CONTEXT, piano 01 (Task 3).

Inietta in modo IDEMPOTENTE il blocco condiviso "## Contesto as-is" in tutte le
SKILL.md SDLC. Le skill sono le cartelle di `skills/` che contengono un SKILL.md, in ordine
alfabetico (`skills_on_disk`): aggiungerne una non richiede di toccare nessun elenco.
Il blocco calcola i path della mappa as-is (ASIS_PATH, LANDSCAPE_PATH,
ASIS_MANIFEST, REFS_PATH) e il flag ASIS_PRESENT. E' AUTONOMO: non dipende da BASE_PATH
(che debug, merge, verifier, profile-setup e brandkit non hanno), quindi e' identico byte
per byte in tutte le skill.

Punto di iniezione: subito prima della PRIMA riga che inizia con ANCHOR
("## Modalita' di orchestrazione", presente in tutte, anche nelle varianti
"(classic | deep)"), seguito da una riga vuota.

Modellato su inject-orchestration.py (stessi stati, stesso exit 1 sugli errori). Se ne
discosta su questi punti:
  - `--replace`/`--force` sostituisce dalla riga ASIS_HEADING alla prima riga `---` che
    la segue, senza uscire dal blocco;
  - i fine riga si preservano: si legge in binario, si rileva CRLF o LF, si scrive con lo
    stesso terminatore; un file con terminatori misti e' un errore, non si normalizza;
  - si scrive solo se il contenuto cambia;
  - `--skills-dir PATH` sposta il bersaglio (i test girano su una copia temporanea);
  - `--check` esce con 1 se almeno una skill cambierebbe (guardia V5 in CI), senza scrivere;
  - `--dry-run` riporta senza scrivere.

Uso:
  python -I scripts/inject-asis-common.py                 # inietta dove assente (idempotente)
  python -I scripts/inject-asis-common.py --replace       # ri-sincronizza anche dove presente
  python -I scripts/inject-asis-common.py --check         # exit 1 se il repo diverge dal canonico
  python -I scripts/inject-asis-common.py --dry-run       # mostra cosa farebbe, non scrive

Stati per skill: INIETTATO, SKIP, REIMPOSTATO, INVARIATO, ERRORE.

Nessuna dipendenza esterna.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"

# Entrambe confrontate con `line.startswith` (match ancorato a inizio riga, mai substring
# in prosa): l'ancora esiste anche nelle varianti "(classic | deep)".
ASIS_HEADING = "## Contesto as-is"
ANCHOR = "## Modalità di orchestrazione"

# Riga che chiude il blocco (e ogni sezione `## ` delle skill).
CLOSING_RULE = "---"


def skills_on_disk(skills_dir: Path) -> tuple[str, ...]:
    """Nomi delle skill in `skills_dir`: le cartelle che contengono un `SKILL.md`, in ordine alfabetico.

    Una cartella senza `SKILL.md` e un file sciolto non sono skill. Solleva OSError se
    `skills_dir` non esiste o non e' una cartella.
    """
    return tuple(
        sorted(
            entry.name
            for entry in skills_dir.iterdir()
            if entry.is_dir() and (entry / "SKILL.md").is_file()
        )
    )


_CHANGING = ("INIETTATO", "REIMPOSTATO")

# ---------------------------------------------------------------------------
# Corpo del blocco, sotto la riga d'intestazione. Stringa RAW: '\s' e '\K' devono
# arrivare tali e quali al markdown finale (sono parte dei grep -oP).
# NON modificare a mano le SKILL.md: cambia qui e rilancia con --replace.
# ---------------------------------------------------------------------------
_BLOCK_BODY = r"""<!-- Generato da scripts/inject-asis-common.py: non modificarlo a mano, riesegui lo script con --replace. -->

La mappa as-is (fase CONTEXT, solo brownfield) vive accanto ai piani, nella cartella `as-is/`. I path valgono in entrambe le modalità. Se la mappa non esiste, la skill procede esattamente come prima: nessun errore, nessuna cartella creata.

```bash
CTX_CFG="${SDLC_CFG:-}"
[ -z "$CTX_CFG" ] && { [ -f .sdlc-local.json ] && CTX_CFG=.sdlc-local.json || CTX_CFG=.br-local.json; }
CTX_ROOT=$(grep -oP '"project_repo"\s*:\s*"\K[^"]+' "$CTX_CFG" 2>/dev/null)
if [ -z "$CTX_ROOT" ] && grep -q '"profiles_repo"' "$CTX_CFG" 2>/dev/null; then
  CTX_ROOT="$(grep -oP '"profiles_repo"\s*:\s*"\K[^"]+' "$CTX_CFG")/$(grep -oP '"profilo"\s*:\s*"\K[^"]+' "$CTX_CFG")"
fi
ASIS_PATH="$CTX_ROOT/as-is"                          # mappa as-is (tech-owned)
LANDSCAPE_PATH="$ASIS_PATH/discovery/landscape.yaml" # perimetro dichiarato (fase 0)
ASIS_MANIFEST="$ASIS_PATH/manifest.json"             # freschezza e rinvio a discovery{}
REFS_PATH="$CTX_ROOT/references"                     # estratti curati: codice gold-standard, template
if [ -n "$CTX_ROOT" ] && [ -f "$ASIS_MANIFEST" ]; then ASIS_PRESENT=yes; else ASIS_PRESENT=no; fi
echo "ASIS_PRESENT=$ASIS_PRESENT"
```

Se `ASIS_PRESENT=yes`, da `$ASIS_MANIFEST` leggi solo `repos[].commit_pin` e il blocco `discovery` (`discovery_mode`, `unverified_declared`): bastano per sapere se la mappa c'è e quanto vale. Apri `$LANDSCAPE_PATH` solo quando un passo della skill lo chiede esplicitamente.

---"""


def build_block() -> str:
    """Blocco completo, dall'intestazione al '---' di chiusura incluso, in LF.

    Senza riga vuota finale: l'inserimento aggiunge una sola riga vuota dopo.
    """
    return f"{ASIS_HEADING}\n\n{_BLOCK_BODY}"


def _split_eol(text: str) -> tuple[str, str]:
    """(testo normalizzato a LF, terminatore originale).

    Solleva ValueError se i terminatori sono misti (CRLF e LF) o se compare un CR isolato:
    normalizzare in silenzio cambierebbe righe che lo script non deve toccare.
    """
    crlf = text.count("\r\n")
    if crlf and crlf != text.count("\n"):
        raise ValueError("terminatori di riga misti (CRLF e LF): normalizza il file a mano")
    normalized = text.replace("\r\n", "\n")
    if "\r" in normalized:
        raise ValueError("fine riga CR isolato non supportato")
    return normalized, "\r\n" if crlf else "\n"


def _closing_rule_index(lines: list[str], start: int) -> int:
    """Indice della prima riga '---' dopo `start`, senza uscire dal blocco.

    Il blocco finisce alla prossima heading '## ': trovarla prima del '---' vuol dire che
    il blocco esistente e' danneggiato, e sostituire fino a un '---' lontano mangerebbe
    contenuto della skill.
    """
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            break
        if lines[i].strip() == CLOSING_RULE:
            return i
    raise ValueError(
        f"blocco '{ASIS_HEADING}' esistente senza '---' di chiusura prima della heading successiva"
    )


def inject_text(text: str, *, replace: bool) -> tuple[str, str]:
    """Inietta (o, con replace=True, ri-sincronizza) il blocco as-is in `text`.

    Ritorna (nuovo_testo, stato) con stato in INIETTATO, SKIP, REIMPOSTATO, INVARIATO.
    I fine riga di `text` (CRLF o LF) si preservano. Solleva ValueError se manca ANCHOR
    (e il blocco non c'e'), se il blocco compare piu' di una volta o e' danneggiato, o se i
    fine riga sono misti.
    """
    normalized, eol = _split_eol(text)
    lines = normalized.split("\n")
    block_lines = build_block().split("\n")

    heads = [i for i, line in enumerate(lines) if line.startswith(ASIS_HEADING)]
    if len(heads) > 1:
        raise ValueError(f"'{ASIS_HEADING}' compare {len(heads)} volte (al massimo 1)")

    if heads:
        if not replace:
            return text, "SKIP"
        start = heads[0]
        end = _closing_rule_index(lines, start)
        # lines[end + 1:] inizia con la riga vuota gia' presente dopo il '---'
        new_normalized = "\n".join(lines[:start] + block_lines + lines[end + 1:])
        if new_normalized == normalized:
            return text, "INVARIATO"
        return new_normalized.replace("\n", eol), "REIMPOSTATO"

    anchor = next((i for i, line in enumerate(lines) if line.startswith(ANCHOR)), None)
    if anchor is None:
        raise ValueError(f"ancora '{ANCHOR}' non trovata")
    new_normalized = "\n".join(lines[:anchor] + block_lines + [""] + lines[anchor:])
    return new_normalized.replace("\n", eol), "INIETTATO"


def process_skill(path: Path, *, replace: bool, write: bool) -> str:
    """Applica `inject_text` al file `path`. Scrive solo se `write` e il contenuto cambia.

    Ritorna lo stato, oppure 'ERRORE: <motivo>'.
    """
    if not path.is_file():
        return f"ERRORE: {path} non esiste"
    try:
        src = path.read_bytes().decode("utf-8")
        new, status = inject_text(src, replace=replace)
        if write and new != src:
            path.write_bytes(new.encode("utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return f"ERRORE: {exc}"
    return status


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="inject-asis-common.py",
        description=f"Inietta il blocco '{ASIS_HEADING}' nelle SKILL.md SDLC.",
    )
    ap.add_argument(
        "--replace", "--force", dest="replace", action="store_true",
        help="ri-sincronizza il blocco anche dove e' gia' presente",
    )
    ap.add_argument(
        "--check", action="store_true",
        help="exit 1 se almeno una skill cambierebbe (implica il confronto --replace); non scrive",
    )
    ap.add_argument("--dry-run", dest="dry_run", action="store_true", help="riporta, non scrive")
    ap.add_argument(
        "--skills-dir", type=Path, default=SKILLS_DIR,
        help=f"cartella con <skill>/SKILL.md (default: {SKILLS_DIR})",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    # --check confronta con il canonico anche dove il blocco c'e' gia': un blocco
    # ritoccato a mano e' proprio la deriva da intercettare.
    replace = args.replace or args.check
    write = not (args.check or args.dry_run)
    mode = "CHECK" if args.check else ("DRY-RUN" if args.dry_run else ("REPLACE" if replace else "INJECT"))
    print(f"inject-asis-common.py [{mode}] - target: {args.skills_dir}\n")

    if not args.skills_dir.is_dir():
        print(f"ERRORE: {args.skills_dir} non e' una cartella", file=sys.stderr)
        return 1

    names = skills_on_disk(args.skills_dir)
    if not names:
        print(f"ERRORE: nessuna skill (cartella con SKILL.md) in {args.skills_dir}", file=sys.stderr)
        return 1

    counts: dict[str, int] = {}
    for name in names:
        status = process_skill(args.skills_dir / name / "SKILL.md", replace=replace, write=write)
        print(f"  {name:22s} -> {status}")
        key = status.split(":", 1)[0]
        counts[key] = counts.get(key, 0) + 1
    print("\nRiepilogo: " + ", ".join(f"{v} {k}" for k, v in sorted(counts.items())))

    if counts.get("ERRORE"):
        return 1
    drift = sum(counts.get(s, 0) for s in _CHANGING)
    if args.check and drift:
        print(f"DRIFT: {drift} skill divergono dal blocco canonico (rilancia senza --check, con --replace)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
