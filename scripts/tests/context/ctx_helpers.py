"""Costanti condivise dai test della fase CONTEXT (`tests/context/`).

I test le importano con `from ctx_helpers import ...`: in modalita' prepend pytest
mette la cartella del test su `sys.path`. Stanno qui e non in `conftest.py` perche'
piu' `conftest` con lo stesso nome di modulo rendono fragile l'import.

Tutti i path partono dalla radice del plugin (la cartella che contiene `skills/` e
`scripts/`), mai dalla radice del repo git: nel mirror `claude-flow` la radice del
repo coincide con quella del plugin.
"""
from __future__ import annotations

from pathlib import Path

# .../<plugin>/scripts/tests/context/ctx_helpers.py -> parents[3] = <plugin>
PLUGIN_ROOT: Path = Path(__file__).resolve().parents[3]
SCRIPTS: Path = PLUGIN_ROOT / "scripts"
# Radice del marketplace se il plugin sta sotto `plugins/`; None in `claude-flow`.
MARKETPLACE_ROOT: Path | None = (
    PLUGIN_ROOT.parents[1] if PLUGIN_ROOT.parent.name == "plugins" else None
)
# Codebase demo brownfield (ordini e fatturazione): banco di prova delle skill as-is (DP7).
DATASET: Path = PLUGIN_ROOT / "examples" / "ordini-fatturazione-brownfield"

# Le 14 skill del plugin, in ordine alfabetico.
SKILLS: tuple[str, ...] = (
    "sdlc-analyzer",
    "sdlc-asis-backend",
    "sdlc-asis-scan",
    "sdlc-brandkit",
    "sdlc-clarify",
    "sdlc-debug",
    "sdlc-estimator",
    "sdlc-executor",
    "sdlc-merge",
    "sdlc-profile-setup",
    "sdlc-progress-report",
    "sdlc-reviewer",
    "sdlc-updater",
    "sdlc-verifier",
)

# Le 2 skill as-is (fase 1 e fase 3): tooling `sdlc-asis.py`, nessuna dualizzazione.
ASIS_SKILLS: tuple[str, ...] = ("sdlc-asis-backend", "sdlc-asis-scan")

# Le 7 skill con il blocco "Risoluzione Path" duale (standalone | legacy).
DUALIZED: tuple[str, ...] = (
    "sdlc-analyzer",
    "sdlc-clarify",
    "sdlc-estimator",
    "sdlc-executor",
    "sdlc-progress-report",
    "sdlc-reviewer",
    "sdlc-updater",
)


def path_core(text: str) -> str:
    """Testo dalla riga `## Risoluzione Path` (inclusa) alla prima `### Sincronizzazione` (esclusa).

    Solleva `ValueError` se una delle due intestazioni manca: un blocco assente
    non deve passare per un blocco uguale agli altri.
    """
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## Risoluzione Path")), None)
    if start is None:
        raise ValueError("heading '## Risoluzione Path' not found")
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("### Sincronizzazione")),
        None,
    )
    if end is None:
        raise ValueError("heading '### Sincronizzazione' not found after '## Risoluzione Path'")
    return "\n".join(lines[start:end])
