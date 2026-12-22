"""Piano 02b, task 3 - i contratti di fase (`templates/asis/phases/<fase>.json`) e le skill as-is.

Qui stanno i controlli che hanno bisogno delle skill sul disco (`ctx_helpers`), che da `tests/sdlc_asis/`
non e' importabile: ogni skill `sdlc-asis-*` ha UN contratto, ogni contratto ha la sua skill, e i dizionari
`SLASH`, `PHASE`, `COMMANDS` di `test_ctx_asis_skills.py` sono viste dei contratti (non piu' tre liste scritte
a mano). Lo schema, il loader e i valori dei contratti sono provati in `tests/sdlc_asis/test_asis_phases.py`.
"""
from __future__ import annotations

import pytest

from ctx_helpers import ASIS_SKILLS, PLUGIN_ROOT, SKILLS, contract_views
from sdlc_asis.phases import PHASE_ORDER, contract_for_skill, load_contracts
from test_ctx_asis_skills import COMMANDS, PHASE, SLASH

TEMPLATES = PLUGIN_ROOT / "templates" / "asis"
CONTRACTS = load_contracts(TEMPLATES)


def test_every_asis_skill_has_one_contract():
    for name in ASIS_SKILLS:
        found = [phase for phase, contract in CONTRACTS.items() if contract["skill"] == name]
        assert found, f"{name} has no phase contract: add templates/asis/phases/<phase>.json with skill {name!r}"
        assert len(found) == 1, f"{name} has {len(found)} phase contracts: {sorted(found)}"
        assert contract_for_skill(CONTRACTS, name) is CONTRACTS[found[0]]


def test_every_contract_belongs_to_a_skill_on_disk():
    for phase, contract in CONTRACTS.items():
        assert contract["skill"] in SKILLS, (
            f"the contract of {phase!r} names the skill {contract['skill']!r}, which is not in skills/"
        )
        assert contract["skill"] in ASIS_SKILLS, phase
        assert phase in PHASE_ORDER, phase


def test_skill_tests_read_the_contracts():
    assert ASIS_SKILLS, "there must be as-is skills to check"
    for name in ASIS_SKILLS:
        contract = contract_for_skill(CONTRACTS, name)
        assert contract is not None, f"{name} has no phase contract"
        assert SLASH[name] == contract["slash"], name
        assert PHASE[name] == contract["label"], name
        assert COMMANDS[name] == contract["commands"], name


def test_the_views_cover_exactly_the_contracts():
    expected = {contract["skill"] for contract in CONTRACTS.values()}
    assert set(SLASH) == set(PHASE) == set(COMMANDS) == expected


def test_contract_views_are_keyed_by_skill_in_contract_order():
    contracts = {
        "scan": {"skill": "sdlc-asis-scan", "slash": "/sdlc-asis-scan", "label": "fase 1 as-is",
                 "commands": ["validate", "repos", "scan"]},
        "db": {"skill": "sdlc-asis-db", "slash": "/sdlc-asis-db", "label": "fase 2 as-is",
               "commands": ["validate"]},
    }
    slash, phase, commands = contract_views(contracts)
    assert slash == {"sdlc-asis-scan": "/sdlc-asis-scan", "sdlc-asis-db": "/sdlc-asis-db"}
    assert phase == {"sdlc-asis-scan": "fase 1 as-is", "sdlc-asis-db": "fase 2 as-is"}
    assert commands == {"sdlc-asis-scan": ["validate", "repos", "scan"], "sdlc-asis-db": ["validate"]}
    assert list(slash) == list(phase) == list(commands) == ["sdlc-asis-scan", "sdlc-asis-db"]


def test_contract_views_do_not_share_lists_with_the_contracts():
    contracts = {"scan": {"skill": "s", "slash": "/s", "label": "l", "commands": ["validate"]}}
    commands = contract_views(contracts)[2]
    commands["s"].append("scan")
    assert contracts["scan"]["commands"] == ["validate"]


def test_contract_views_of_nothing_are_empty():
    assert contract_views({}) == ({}, {}, {})


def test_a_skill_without_a_contract_is_named(monkeypatch):
    # the message the maintainer reads when a new skill/sdlc-asis-<phase> has no contract yet
    monkeypatch.delitem(CONTRACTS, "scan")
    with pytest.raises(AssertionError, match="sdlc-asis-scan has no phase contract"):
        test_every_asis_skill_has_one_contract()
