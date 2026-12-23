"""Le liste `entry` ed `exit` dei contratti di fase contro i file che il replay scrive davvero (R79).

Il contratto di una fase (`templates/asis/phases/<fase>.json`) dice quali file la fase scrive in percorsi fissi
(`exit`); il conductor del piano 06 leggera' quelle liste. Una lista non aggiornata non romperebbe niente oggi, e
nessun test se ne accorgerebbe: `test_asis_phases.py` confronta `exit` con costanti del codice elencate a mano, quindi
un nuovo file scritto dal codice ma non nominato lassu' passa in silenzio. Qui l'oracolo e' il progetto rigiocato dal
pilota (`post_phase3_project`, in sola lettura):

- (a) ogni file sotto `as-is/` appartiene all'unione di `entry` ed `exit` di tutti i contratti, tranne tre famiglie
  che non sono uscite fisse di una fase: `as-is/.work/**` (scratch), `as-is/discovery/**` (ingressi scritti dalle
  persone) e le misure per repo `as-is/scan/<repo>/<pin>-<versione>.tsv` (il nome cambia con il commit);
- (b) ogni `exit` dei contratti di scan e backend esiste dopo il replay.

Ogni fase nuova tiene verde questo test: le sue uscite devono comparire nel replay (si aggiunge il suo passo a
`post_phase3.build`, o si estende `REPLAYED_PHASES` quando il replay la include) oppure in una corsa golden propria,
con un test gemello di (b). Le funzioni `undeclared_files` e `missing_exits` si provano anche su liste alterate di
proposito: se smettessero di vedere un'omissione, la prova fallirebbe qui e non in silenzio.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest

from ctx_helpers import PLUGIN_ROOT
from sdlc_asis.phases import load_contracts

CONTRACTS = load_contracts(PLUGIN_ROOT / "templates" / "asis")

# Le fasi che il replay di `post_phase3.build` esegue davvero: di queste ogni `exit` deve esistere dopo il replay.
REPLAYED_PHASES = ("scan", "backend")

AS_IS = "as-is/"
# Famiglie di file sotto `as-is/` che non sono uscite fisse di una fase (vedi la docstring del modulo).
_UNLISTED_PREFIXES = ("as-is/.work/", "as-is/discovery/")
_MEASUREMENT_FILE = re.compile(r"^as-is/scan/[^/]+/[^/]+\.tsv$")


def declared_paths(contracts: dict[str, dict]) -> set[str]:
    """L'unione di `entry` ed `exit` di tutti i contratti."""
    return {path for contract in contracts.values() for path in (*contract["entry"], *contract["exit"])}


def written_files(root: Path) -> set[str]:
    """Ogni file sotto `<root>/as-is/`, come percorso relativo alla radice con `/`."""
    return {path.relative_to(root).as_posix() for path in (root / "as-is").rglob("*") if path.is_file()}


def undeclared_files(root: Path, contracts: dict[str, dict]) -> list[str]:
    """I file di `as-is/` che nessun contratto nomina e che non stanno in una famiglia esente, in ordine."""
    declared = declared_paths(contracts)
    return sorted(
        path
        for path in written_files(root)
        if path not in declared
        and not path.startswith(_UNLISTED_PREFIXES)
        and not _MEASUREMENT_FILE.match(path)
    )


def missing_exits(root: Path, contract: dict) -> list[str]:
    """Le voci di `exit` del contratto che non sono un file sotto `root`."""
    return [path for path in contract["exit"] if not (root / path).is_file()]


def test_every_file_the_replay_writes_is_in_a_contract(post_phase3_project):
    stray = undeclared_files(post_phase3_project, CONTRACTS)
    assert not stray, (
        f"files written under as-is/ that no phase contract lists in entry or exit: {stray}. "
        "Add them to the `exit` of the phase that writes them (templates/asis/phases/<phase>.json, ruling R79), "
        "or, if they are scratch, write them under the work_dir of the phase."
    )


@pytest.mark.parametrize("phase", REPLAYED_PHASES)
def test_every_exit_of_a_replayed_phase_exists_after_the_replay(phase, post_phase3_project):
    gone = missing_exits(post_phase3_project, CONTRACTS[phase])
    assert not gone, (
        f"the `exit` of the {phase} contract lists files the replay did not write: {gone}. "
        "Remove them from the contract, or fix the phase that should write them."
    )


def test_the_replayed_phases_have_a_contract():
    assert set(REPLAYED_PHASES) <= set(CONTRACTS), "a replayed phase must have its contract"


def test_the_replay_is_checked_against_something(post_phase3_project):
    """Il controllo non e' vuoto: il replay scrive file di `as-is/` e i contratti ne dichiarano."""
    written = written_files(post_phase3_project)
    assert len(written) > 10 and len(declared_paths(CONTRACTS)) > 10
    assert written & declared_paths(CONTRACTS), "no file of the replay is in a contract"


def test_a_file_missing_from_an_exit_list_is_seen(post_phase3_project):
    """Prova negativa di (a): togliendo da `exit` un file che il replay scrive, il controllo lo nomina."""
    for phase, path in (("backend", "as-is/be/jobs.json"), ("scan", "as-is/slice-plan.md")):
        assert (post_phase3_project / path).is_file(), path
        altered = copy.deepcopy(CONTRACTS)
        altered[phase]["exit"].remove(path)
        assert path not in declared_paths(altered), f"{path} is named by a second contract: pick another file"
        assert path in undeclared_files(post_phase3_project, altered), (phase, path)


def test_an_exit_the_replay_does_not_write_is_seen(post_phase3_project):
    """Prova negativa di (b): una voce di `exit` che nessuna fase scrive viene nominata."""
    altered = copy.deepcopy(CONTRACTS["backend"])
    altered["exit"].append("as-is/be/never-written.json")
    assert missing_exits(post_phase3_project, altered) == ["as-is/be/never-written.json"]


def test_the_families_that_are_not_fixed_exits_stay_out_of_the_check(tmp_path):
    """Scratch, ingressi delle persone e misure per repo non sono uscite fisse; ogni altro file senza contratto si'."""
    for rel in (
        "as-is/.work/scan/proposals.json",
        "as-is/discovery/landscape.yaml",
        "as-is/scan/of-legacy/0123abc-1.0.tsv",
        "as-is/listed.json",
        "as-is/forgotten.json",
        "as-is/be/forgotten-too.json",
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x\n")
    contracts = {"scan": {"entry": [], "exit": ["as-is/listed.json"]}}
    assert undeclared_files(tmp_path, contracts) == ["as-is/be/forgotten-too.json", "as-is/forgotten.json"]
