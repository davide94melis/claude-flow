"""The contract of an as-is phase: ``templates/asis/phases/<phase>.json`` (plan 02b, decision DP24).

Every phase declares one JSON file, validated by ``templates/asis/phase.schema.json``, that says what the phase
is called, which ``sdlc-asis.py`` commands drive it, which scratch folder it uses, which files it needs before it
starts (``entry``) and which it writes (``exit``), both as paths relative to the project root. The skill tests
read the contracts today; the conductor and the skeleton generator read them next, so a phase is described in ONE
place.

:func:`validate_contract` checks one contract against the schema and then against the rules draft-07 cannot state
without a block per phase: the file is named after ``phase``, ``number`` is the position of the phase in
:data:`PHASE_ORDER`, ``skill``, ``slash``, ``label`` and ``work_dir`` are the ones the phase name implies, and
``exit`` lists no file of ``work_dir`` (the scratch folder is never an output). :func:`load_contracts` runs it on
every file of the ``phases`` folder, so a contract written later by a person or by ``new-asis-skill.py`` is held to
the same rules as the first two.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePath

from .schemas import validate_document

# The order of the spec (section 4.2): a contract's ``number`` is its index here.
PHASE_ORDER = ("discovery", "scan", "db", "backend", "frontend", "integrations", "capabilities", "spec")

PHASES_DIRNAME = "phases"
SCHEMA_NAME = "phase"


def load_contracts(templates_dir: Path | str) -> dict[str, dict]:
    """Read every ``<templates_dir>/phases/*.json`` and return the contracts keyed by phase, in file-name order.

    ``templates_dir`` is a ``templates/asis`` folder (the plugin's own, or the one of a copy of the plugin) and
    only selects where ``phases/`` is read from: the schema is always the one of the installed package
    (``schemas.SCHEMAS_DIR``), whatever folder the contracts come from. Anything in ``phases/`` that is not a
    ``.json`` file is ignored.

    Raises:
        FileNotFoundError: there is no ``phases`` folder under ``templates_dir`` (a broken install).
        ValueError: a file is not UTF-8 JSON, or :func:`validate_contract` refuses it. The message starts with the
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


def validate_contract(contract: dict, name: str) -> None:
    """Raise ``ValueError`` unless ``contract`` passes the schema and the rules that tie its fields to its phase.

    ``name`` is the file the contract is (or will be) in, with or without folders; its stem must be the ``phase``
    of the contract, and every message starts with it. The checks, in order: the schema; ``phase`` is the stem of
    ``name``; ``number`` is the index of the phase in :data:`PHASE_ORDER`; ``skill``, ``slash``, ``label`` and
    ``work_dir`` are the ones the phase implies; ``exit`` lists no file under ``work_dir`` (the message names the
    first one). Nothing is read or written and ``contract`` is not changed.
    """
    errors = validate_document(SCHEMA_NAME, contract)
    if errors:
        raise ValueError(f"{name}: not a valid phase contract: {'; '.join(errors)}")
    phase = contract["phase"]
    skill = f"sdlc-asis-{phase}"
    implied = (
        ("phase", PurePath(name).stem, "the name of the file"),
        ("number", PHASE_ORDER.index(phase), "the position of the phase in the order of the spec"),
        ("skill", skill, "the skill of the phase"),
        ("slash", f"/{skill}", "the slash command of the skill"),
        ("label", f"fase {contract['number']} as-is", "the label of the phase number"),
        ("work_dir", f"as-is/.work/{phase}/", "the scratch folder of the phase"),
    )
    for field, expected, because in implied:
        if contract[field] != expected:
            raise ValueError(f"{name}: {field!r} is {contract[field]!r}, expected {expected!r} ({because})")
    for path in contract["exit"]:
        if path.startswith(contract["work_dir"]):
            raise ValueError(
                f"{name}: 'exit' lists {path!r}, a scratch file of the work folder {contract['work_dir']!r}: "
                "the work folder is never an output of the phase"
            )


def _load_one(path: Path) -> dict:
    try:
        contract = json.loads(path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name}: not UTF-8 text ({exc})") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name}: not valid JSON ({exc})") from exc
    validate_contract(contract, path.name)
    return contract
