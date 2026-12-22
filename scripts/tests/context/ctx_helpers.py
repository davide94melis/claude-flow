"""Costanti condivise dai test della fase CONTEXT (`tests/context/`).

I test le importano con `from ctx_helpers import ...`: in modalita' prepend pytest
mette la cartella del test su `sys.path`. Stanno qui e non in `conftest.py` perche'
piu' `conftest` con lo stesso nome di modulo rendono fragile l'import.

Tutti i path partono dalla radice del plugin (la cartella che contiene `skills/` e
`scripts/`), mai dalla radice del repo git: nel mirror `claude-flow` la radice del
repo coincide con quella del plugin.
"""
from __future__ import annotations

import importlib.util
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


def _load_inject_asis_common():
    # il nome del file ha un trattino: `import` non puo', serve importlib
    spec = importlib.util.spec_from_file_location(
        "inject_asis_common", SCRIPTS / "inject-asis-common.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Le skill del plugin: le cartelle di `skills/` con un SKILL.md, in ordine alfabetico.
SKILLS: tuple[str, ...] = _load_inject_asis_common().skills_on_disk(PLUGIN_ROOT / "skills")

# Le skill as-is (prefisso `sdlc-asis-`): tooling `sdlc-asis.py`, nessuna dualizzazione.
ASIS_SKILLS: tuple[str, ...] = tuple(name for name in SKILLS if name.startswith("sdlc-asis-"))


def contract_views(
    contracts: dict[str, dict],
) -> tuple[dict[str, str], dict[str, str], dict[str, list[str]]]:
    """Le viste `(SLASH, PHASE, COMMANDS)` dei contratti di fase, ognuna indicizzata per nome di skill.

    `contracts` e' il risultato di `sdlc_asis.phases.load_contracts`: le viste si costruiscono sui contratti,
    non su `ASIS_SKILLS`, e `COMMANDS` tiene le liste dei contratti (copiate) nell'ordine dei passi. La funzione
    e' pura: si puo' chiamare anche su una copia temporanea del plugin.
    """
    contracts_in_order = list(contracts.values())
    slash = {contract["skill"]: contract["slash"] for contract in contracts_in_order}
    phase = {contract["skill"]: contract["label"] for contract in contracts_in_order}
    commands = {contract["skill"]: list(contract["commands"]) for contract in contracts_in_order}
    return slash, phase, commands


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
