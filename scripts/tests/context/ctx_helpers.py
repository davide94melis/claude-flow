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

# Le 12 skill del plugin, in ordine alfabetico.
SKILLS: tuple[str, ...] = (
    "sdlc-analyzer",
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
