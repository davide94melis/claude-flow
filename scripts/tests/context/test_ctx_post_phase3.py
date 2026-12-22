"""Il ledger «dopo la fase 3», rigiocato dal pilota del 2026-12-22 (DP28).

`post_phase3.build` ripete la sequenza deterministica di `regen_golden`, poi `backend-prepare`,
`backend-ingest` sul risultato del workflow salvato in `expected/golden/phase3-llm/workflow-result.json`
e `apply --accept all`: nessuna regola scritta a mano. Il progetto che ne esce e' l'ingresso dei piani 04d,
04e e 05, quindi i conteggi sono fissati qui: un cambio del filtro egress o del ponte che fa perdere una
citazione fa fallire il test con i conteggi nuovi, e non passa in silenzio.

Il replay percorre la sequenza completa (circa un minuto): la fixture di sessione `post_phase3_project` lo
esegue una volta sola; solo il test di determinismo ne lancia un secondo, in un'altra cartella.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from ctx_helpers import SCRIPTS, clean_env
from post_phase3 import build, replay_counts

LAUNCHER = SCRIPTS / "sdlc-asis.py"

# Quello che il pilota del 2026-12-22 ottenne e che il replay ottiene ancora oggi (verificato con due replay
# indipendenti): 100 regole create, 2 verdetti (AS-HIST-001 confutato, AS-RISK-001 confermato), 2 citazioni rifiutate
# per «quote too short» nello slice `batch`.
PINNED_COUNTS = {"created": 100, "revised": 2, "rejected": 2}

# Le uscite che dipendono solo dal contenuto del replay. Fuori restano `args.json` (path assoluto del payload),
# `egress-log.jsonl` e `cost-log.jsonl` (campo `at`): portano l'orologio o la cartella della corsa.
DETERMINISTIC_FILES = (
    "as-is/claims.jsonl",
    "as-is/evidence.ndjson",
    "as-is/manifest.json",
    "as-is/decisions.md",
    "as-is/be/rules.jsonl",
    "as-is/.work/backend/proposals.json",
)


def _validate(of_specs: Path) -> subprocess.CompletedProcess:
    """`validate` come e' documentato (niente `-I`), da una cartella temporanea, senza override PYTHON* (R19)."""
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), "validate", str(of_specs)],
            capture_output=True, env=clean_env(), cwd=scratch, check=False,
        )


def test_replay_counts_are_pinned(post_phase3_project):
    counts = replay_counts(post_phase3_project)
    assert counts == PINNED_COUNTS, (
        f"the replay of the pilot now gives {counts}, pinned {PINNED_COUNTS}: a citation was lost or gained. "
        "Look at the egress filter and the bridge before changing the pin."
    )


def test_replayed_ledger_validates(post_phase3_project):
    result = _validate(post_phase3_project)
    out = result.stdout.decode("utf-8")
    assert result.returncode == 0, out + result.stderr.decode("utf-8")
    assert out.startswith("OK"), out


def test_replayed_rules_render(post_phase3_project):
    rules = (post_phase3_project / "as-is" / "be" / "rules.jsonl").read_bytes().decode("utf-8")
    lines = [line for line in rules.split("\n") if line]
    assert len(lines) == replay_counts(post_phase3_project)["created"], "one line per rule created"
    assert rules.endswith("\n")


def test_replay_is_deterministic(post_phase3_project, tmp_path):
    second = build(tmp_path / "replay")
    assert second != post_phase3_project
    for rel in DETERMINISTIC_FILES:
        first_bytes = (post_phase3_project / rel).read_bytes()
        second_bytes = (second / rel).read_bytes()
        assert first_bytes, f"{rel} is empty"
        assert first_bytes == second_bytes, f"{rel} differs between two replays in different folders"
