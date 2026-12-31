"""Helper condivisi dai test della fase 4 (`test_ctx_frontend_*.py`, piano 04b).

Il progetto della fixture di sessione `post_phase3_project` non si scrive mai: ogni test che scrive lavora su una
copia (`copy_project`, da `phase6_helpers`). `frontend-extract` non scrive il ledger: dopo il comando la copia e'
di sola lettura per i test che si limitano a leggere i file di `as-is/fe/`.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from phase6_helpers import copy_project, run_cli

__all__ = [
    "FE_FILES", "FIELDS", "FRONTIER", "GRAPHML", "LAYER_FILES", "NAVIGATION", "REPORT", "SCREENS", "VALIDATION",
    "WRITTEN", "as_is_snapshot", "copy_project", "extracted_copy", "field_rows", "navigation", "report", "run_cli",
    "screens", "text_of", "validation",
]

SCREENS = "as-is/fe/screens.json"
NAVIGATION = "as-is/fe/navigation.json"
GRAPHML = "as-is/fe/navigation.graphml"
FIELDS = "as-is/fe/fields.csv"
VALIDATION = "as-is/fe/validation-rules.json"
REPORT = "as-is/fe/extraction-report.json"
FRONTIER = "as-is/graph/layers/frontend.frontier.csv"

FE_FILES = (SCREENS, NAVIGATION, GRAPHML, FIELDS, VALIDATION, REPORT)
LAYER_FILES = (
    "as-is/graph/layers/frontend.nodes.csv",
    "as-is/graph/layers/frontend.edges.csv",
    FRONTIER,
)
# I file che `frontend-extract` stampa (`wrote <path>`), nell'ordine in cui li scrive. Il manifest non c'e': il
# comando lo aggiorna ma non lo elenca, come `capabilities-build`.
WRITTEN = (*LAYER_FILES, *FE_FILES, "as-is/graph/nodes.csv", "as-is/graph/edges.csv")


def extracted_copy(post_phase3: Path, dest: Path) -> Path:
    """Una copia di `post_phase3` dopo `frontend-extract`; `RuntimeError` con l'uscita se il comando fallisce."""
    root = copy_project(post_phase3, dest)
    done = run_cli("frontend-extract", root)
    if done.returncode != 0:
        raise RuntimeError(
            f"frontend-extract exited {done.returncode}: "
            f"{done.stdout.decode('utf-8', 'replace')}{done.stderr.decode('utf-8', 'replace')}"
        )
    return root


def text_of(path: Path) -> str:
    """Il testo di un file in UTF-8, con i fine riga normalizzati a LF (il working tree puo' essere CRLF)."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _json(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_bytes().decode("utf-8"))


def screens(root: Path) -> dict:
    """`as-is/fe/screens.json`: `{"screens": [...]}`, una voce per pagina."""
    return _json(root, SCREENS)


def navigation(root: Path) -> dict:
    """`as-is/fe/navigation.json`: `{"screens": [...], "edges": [...]}`."""
    return _json(root, NAVIGATION)


def validation(root: Path) -> dict:
    """`as-is/fe/validation-rules.json`: `{"forms": [...]}`, una voce per form con gestore `onsubmit`."""
    return _json(root, VALIDATION)


def report(root: Path) -> dict:
    """`as-is/fe/extraction-report.json`."""
    return _json(root, REPORT)


def field_rows(root: Path) -> list[dict]:
    """Le righe di `as-is/fe/fields.csv` come dizionari (tutto testo)."""
    with (root / FIELDS).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def as_is_snapshot(root: Path) -> dict[str, bytes]:
    """Ogni file sotto `as-is/` come `{percorso relativo: byte}`, per provare che un comando non ha scritto nulla."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "as-is").rglob("*") if p.is_file()}
