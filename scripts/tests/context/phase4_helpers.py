"""Helper condivisi dai test della fase 4 (`test_ctx_frontend_*.py`, piano 04b).

Il progetto della fixture di sessione `post_phase3_project` non si scrive mai: ogni test che scrive lavora su una
copia (`copy_project`, da `phase6_helpers`). `frontend-extract` non scrive il ledger: dopo il comando la copia e'
di sola lettura per i test che si limitano a leggere i file di `as-is/fe/`.
"""
from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path

from phase6_helpers import copy_project, run_cli

__all__ = [
    "FE_FILES", "FIELDS", "FRONTIER", "GRAPHML", "LAYER_FILES", "NAVIGATION", "REPORT", "SCREENS", "VALIDATION",
    "WRITTEN", "append_lines", "as_is_snapshot", "commit_to_code", "copy_project", "extract", "extracted_copy",
    "field_rows", "git", "inventory_row", "navigation", "report", "run_cli", "screens", "text_of", "validation",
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


def git(repo: Path, *args: str) -> str:
    """Un comando git nella copia di un repo di codice, con un'identita' fissa e senza conversione dei fine riga."""
    done = subprocess.run(
        ["git", "-c", "user.email=t@example.org", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=repo, capture_output=True, check=True,
    )
    return done.stdout.decode("utf-8").strip()


def commit_to_code(root: Path, files: dict[str, bytes], *, append: bool = False) -> None:
    """Fa un commit di `files` (percorso -> byte) nella copia del repo di codice `of-legacy`, file nuovi o, con `append`,
    aggiunti in coda a quelli che ci sono; sposta i pin della copia sul commit nuovo."""
    repo = root.parent / "of-legacy"
    old_pin = git(repo, "rev-parse", "HEAD")
    for rel, data in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((target.read_bytes() if append else b"") + data)
    git(repo, "add", "--", *files)
    git(repo, "commit", "-q", "-m", "change", "--", *files)
    new_pin = git(repo, "rev-parse", "HEAD")
    assert new_pin != old_pin
    for name in ("as-is/discovery/landscape.yaml", "as-is/manifest.json"):
        path = root / name
        path.write_bytes(path.read_bytes().replace(old_pin.encode(), new_pin.encode()))


def inventory_row(
    path: str, language: str, *, module: str | None = None, role: str = "code", content: str = "text"
) -> str:
    """Una riga di `as-is/inventory.jsonl` per un file di `of-legacy` (il modulo e' la cartella del file se manca)."""
    row = {
        "repo": "of-legacy", "path": path, "module": module or path.rsplit("/", 1)[0], "language": language,
        "role": role, "content": content, "blob_sha": "0" * 40, "loc": 1, "complexity": 0, "churn_90d": 0,
    }
    return json.dumps(row)


def append_lines(path: Path, lines: list[str]) -> None:
    """Aggiunge righe a un ledger o a un file di strato di una copia (LF, l'a capo finale mancante viene aggiunto)."""
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        data += b"\n"
    path.write_bytes(data + "".join(line + "\n" for line in lines).encode("utf-8"))


def extract(root: Path) -> None:
    """`frontend-extract` sulla copia; `AssertionError` con l'errore se il comando fallisce."""
    done = run_cli("frontend-extract", root)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
