"""The contract of an as-is phase: ``templates/asis/phases/<phase>.json`` (plan 02b, decision DP24).

Every phase declares one JSON file, validated by ``templates/asis/phase.schema.json``, that says what the phase
is called, which ``sdlc-asis.py`` commands drive it, which scratch folder it uses, which files it needs before it
starts (``entry``) and which it leaves for the next phases (``exit``). The skill tests read the contracts today;
the conductor and the skeleton generator read them next, so a phase is described in ONE place.

:func:`load_contracts` validates each file against the schema and then checks the rules draft-07 cannot state
without a block per phase: the file is named after ``phase``, ``number`` is the position of the phase in
:data:`PHASE_ORDER`, and ``skill``, ``slash``, ``label`` and ``work_dir`` are the ones the phase name implies.
"""
from __future__ import annotations

import json
from pathlib import Path

from .schemas import validate_document

# The order of the spec (section 4.2): a contract's ``number`` is its index here.
PHASE_ORDER = ("discovery", "scan", "db", "backend", "frontend", "integrations", "capabilities", "spec")

PHASES_DIRNAME = "phases"
SCHEMA_NAME = "phase"


def load_contracts(templates_dir: Path | str) -> dict[str, dict]:
    """Read every ``<templates_dir>/phases/*.json`` and return the contracts keyed by phase, in file-name order.

    ``templates_dir`` is the ``templates/asis`` folder (the one that holds ``phase.schema.json``): the plugin's
    own, or the one of a copy of the plugin. Anything in ``phases/`` that is not a ``.json`` file is ignored.

    Raises:
        FileNotFoundError: there is no ``phases`` folder under ``templates_dir`` (a broken install).
        ValueError: a file is not UTF-8 JSON, fails the schema, is not named after its ``phase``, carries a
            ``number`` that is not the index of its phase in :data:`PHASE_ORDER`, or carries a ``skill``,
            ``slash``, ``label`` or ``work_dir`` that does not follow from the phase. The message starts with the
            file name.
    """
    folder = Path(templates_dir) / PHASES_DIRNAME
    if not folder.is_dir():
        raise FileNotFoundError(f"no {PHASES_DIRNAME} folder with the phase contracts in {Path(templates_dir)}")
    contracts: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")):
        contract = _load_one(path)
        contracts[contract["phase"]] = contract
    return contracts


def contract_for_skill(contracts: dict[str, dict], skill: str) -> dict | None:
    """The contract whose ``skill`` is ``skill``, or ``None`` when the skill has none."""
    return next((contract for contract in contracts.values() if contract["skill"] == skill), None)


def _load_one(path: Path) -> dict:
    name = path.name
    try:
        contract = json.loads(path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"{name}: not UTF-8 text ({exc})") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name}: not valid JSON ({exc})") from exc
    errors = validate_document(SCHEMA_NAME, contract)
    if errors:
        raise ValueError(f"{name}: not a valid phase contract: {'; '.join(errors)}")
    _check_implied_fields(path, contract)
    return contract


def _check_implied_fields(path: Path, contract: dict) -> None:
    """Raise ``ValueError`` unless ``phase`` is the file's and ``number`` and the names follow from the phase."""
    phase = contract["phase"]
    skill = f"sdlc-asis-{phase}"
    implied = (
        ("phase", path.stem, "the name of the file"),
        ("number", PHASE_ORDER.index(phase), "the position of the phase in the order of the spec"),
        ("skill", skill, "the skill of the phase"),
        ("slash", f"/{skill}", "the slash command of the skill"),
        ("label", f"fase {contract['number']} as-is", "the label of the phase number"),
        ("work_dir", f"as-is/.work/{phase}/", "the scratch folder of the phase"),
    )
    for field, expected, because in implied:
        if contract[field] != expected:
            raise ValueError(f"{path.name}: {field!r} is {contract[field]!r}, expected {expected!r} ({because})")
