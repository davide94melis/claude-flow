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
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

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


def _load_example_module(name: str) -> ModuleType:
    """Importa `<dataset>/<name>.py` per percorso, come fa chi lo lancia dalla cartella del dataset."""
    spec = importlib.util.spec_from_file_location(name, DATASET / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    # Niente `__pycache__` dentro il dataset: il test dei fine riga lo leggerebbe come un suo file.
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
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


# --- controlli strutturali di una skill as-is ---------------------------------------------------------------
# Li usano `test_ctx_asis_skills.py` (sulle skill del plugin vero) e `test_ctx_new_asis_skill.py` (sullo scheletro
# generato in una copia temporanea). Ogni `check_*` solleva `AssertionError` e non legge nulla dal plugin vero:
# testo, nome, slash command, comandi e scelte del launcher arrivano come parametri.

MAX_LINES = 400

SECTIONS = (
    "## Risoluzione Path",
    "## Contesto as-is",
    "## Modalità di orchestrazione",
    "## Prerequisiti",
    "## Passi",
    "## Gate",
    "## Regole fondamentali",
)

RULES = (
    "mai leggere i sorgenti del cliente nel passo LLM: solo i payload",
    "mai scrivere nei checkout né nei repo di codice",
    "il ledger si scrive solo con `apply`",
    "nessun dato letto da un DB o da un file di dati entra in un prompt",
)

# La frase che dice che la skill di fase la lancia il conduttore, non l'utente.
CONDUCTOR_PHRASE = "normalmente la invoca `sdlc-conductor`"

# Frasi che appartengono ad altre skill: una skill as-is non le usa come trigger.
BROAD_TRIGGERS = ("rivedi il br", "nuovo br", "analizza l'AFU", "lavora il task", "ci sono dei bug")


def clean_env() -> dict[str, str]:
    """L'ambiente di un test CLI: senza `PYTHONPATH`, `PYTHONIOENCODING` e `PYTHONUTF8` (R19)."""
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8"):
        env.pop(key, None)
    return env


def frontmatter(text: str) -> dict[str, str]:
    """I campi `chiave: valore` del frontmatter, uno per riga (nessuna validazione YAML)."""
    assert text.startswith("---\n"), "SKILL.md must start with a frontmatter"
    end = text.index("\n---\n", 4)
    fields: dict[str, str] = {}
    for line in text[4:end].split("\n"):
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def bash_blocks(text: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)```", text, re.S)


def passi(text: str) -> str:
    """La sezione `## Passi`, fino alla `## ` successiva (esclusa): ce ne vuole una."""
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.startswith("## Passi")), None)
    assert start is not None, "no '## Passi' section"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), None)
    assert end is not None, "no '## ' heading after '## Passi'"
    return "\n".join(lines[start:end])


def cli_choices(launcher: Path, cwd: Path) -> set[str]:
    """I sottocomandi che `<launcher> --help` elenca (lanciato da `cwd`, con l'ambiente pulito)."""
    out = subprocess.run(
        [sys.executable, str(launcher), "--help"],
        capture_output=True, text=True, cwd=cwd, env=clean_env(), encoding="utf-8",
    )
    assert out.returncode == 0, out.stderr
    match = re.search(r"\{([a-z\-,]+)\}", out.stdout)
    assert match, out.stdout
    return set(match.group(1).split(","))


def cited_commands(text: str) -> list[str]:
    """I comandi di `sdlc-asis.py` citati nei blocchi bash, nell'ordine in cui compaiono."""
    cited: list[str] = []
    for block in bash_blocks(text):
        cited += re.findall(r"sdlc-asis\.py\"?\s+([a-z][a-z\-]*)", block)
    return cited


def check_frontmatter(text: str, name: str, slash: str, label: str) -> None:
    """Nome uguale alla cartella; la description cita lo slash command e l'etichetta di fase, dice che normalmente
    la invoca il conduttore e non contiene trigger che sono di altre skill."""
    fm = frontmatter(text)
    assert fm["name"] == name, (fm["name"], name)
    desc = fm["description"]
    assert slash in desc, f"the description does not name {slash}"
    assert label in desc, f"the description does not name {label!r}"
    assert CONDUCTOR_PHRASE in desc, f"the description lacks {CONDUCTOR_PHRASE!r}"
    for broad in BROAD_TRIGGERS:
        assert broad.lower() not in desc.lower(), broad


def check_max_lines(text: str) -> None:
    assert len(text.split("\n")) < MAX_LINES, f"more than {MAX_LINES} lines"


def check_cited_commands(text: str, commands: list[str] | tuple[str, ...], choices: set[str]) -> None:
    """Almeno un comando citato; tutti esistono nel `--help` (`choices`); ci sono tutti quelli del contratto
    (`commands`); mai `python -I` (R19)."""
    cited = cited_commands(text)
    assert cited, "the skill must cite at least one sdlc-asis.py command"
    assert set(cited) <= choices, set(cited) - choices
    assert set(commands) <= set(cited), set(commands) - set(cited)
    assert not re.search(r"python3?\s+-I\b", text)


def check_sections_and_rules(text: str) -> None:
    """Le sette sezioni compaiono una volta sola e nell'ordine voluto; le quattro frasi di regola ci sono."""
    lines = [ln for ln in text.split("\n") if ln.startswith("## ")]
    positions = []
    for section in SECTIONS:
        hits = [i for i, ln in enumerate(lines) if ln.startswith(section)]
        assert len(hits) == 1, section
        positions.append(hits[0])
    assert positions == sorted(positions)
    for rule in RULES:
        assert rule in text, rule


def check_commit_snippet(text: str) -> None:
    """Un solo blocco bash con `git -C "$CTX_ROOT" add`, e quel blocco esclude i checkout configurati e `.work`."""
    commits = [b for b in bash_blocks(text) if 'git -C "$CTX_ROOT" add' in b]
    assert len(commits) == 1
    block = commits[0]
    for needle in ("asis_checkouts_dir", ":(exclude)as-is/.work", ":(exclude)$CHK", "as-is/.checkouts"):
        assert needle in block, needle


def check_apply_reject_all(text: str) -> None:
    """Il passo di `apply` offre anche il rifiuto di tutto (`--accept none`) e dice che ogni rifiuto lascia una riga."""
    steps = passi(text)
    assert "--accept none" in steps and "ogni rifiuto lascia la sua riga" in steps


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
