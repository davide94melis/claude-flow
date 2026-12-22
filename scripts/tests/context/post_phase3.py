"""Il ledger «dopo la fase 3», ottenuto rigiocando il pilota del 2026-12-22 (DP28).

Nessuna regola e' scritta a mano. La sequenza, ogni comando un sottoprocesso del launcher come lo documenta
`regen_golden` (nessun `-I`, cwd temporanea, senza `PYTHON*` nell'ambiente, R19):

1. `regen_golden.run_pipeline`: build del demo, `scan`, `apply`, `scan`, `select`, `backend-extract`;
2. `backend-prepare`: i payload redatti dal filtro egress di oggi;
3. `backend-ingest` sul risultato del workflow del pilota, `expected/golden/phase3-llm/workflow-result.json`:
   ogni citazione si ricontrolla contro il testo redatto *di oggi*, e `as-is/.work/backend/proposals.json`
   dice quante regole nascono, quanti verdetti ci sono e quante citazioni cadono;
4. `apply --accept all --by pilot --date 2026-12-22`: il ledger riceve le proposte e `be/rules.jsonl` si rende.

Il file del pilota non si rigenera: il modello non e' deterministico. Quello che deve restare deterministico e'
il replay, e se una modifica del filtro egress o del ponte fa perdere una citazione i conteggi cambiano.

E' qui, in `tests/context/`, e non in `tests/sdlc_asis/`, perche' la fixture `post_phase3_project` sta nel
`conftest` di questa cartella e i test dei piani 04d, 04e e 05 che partono dal ledger rigiocato vivono accanto.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType

from ctx_helpers import DATASET, _load_example_module

# Il risultato grezzo del workflow del pilota: 100 regole, 2 verdetti, `prompt_version` 1.1.
WORKFLOW_RESULT: Path = DATASET / "expected" / "golden" / "phase3-llm" / "workflow-result.json"

PROPOSALS = "as-is/.work/backend/proposals.json"
DECIDED_BY = "pilot"
DECISION_DATE = "2026-12-22"


def _regen_golden() -> ModuleType:
    """Il modulo `regen_golden.py` del dataset, caricato per percorso come fa la fixture `regen_golden`."""
    return _load_example_module("regen_golden")


def build(out_dir: Path) -> Path:
    """Rigioca il pilota in `out_dir` (nuova o vuota) e restituisce la radice `of-specs` con il ledger dopo `apply`.

    Solleva `RuntimeError`, con l'uscita del comando, se un passo esce con un codice diverso da zero.
    """
    regen = _regen_golden()
    of_specs = regen.run_pipeline(Path(out_dir))
    regen._run_cli("backend-prepare", of_specs)
    # La cwd del sottoprocesso e' temporanea: `--result` vuole un path assoluto.
    regen._run_cli("backend-ingest", of_specs, "--result", WORKFLOW_RESULT.resolve())
    regen._run_cli(
        "apply", of_specs, "--proposals", PROPOSALS, "--by", DECIDED_BY, "--accept", "all", "--date", DECISION_DATE
    )
    return of_specs


def replay_counts(of_specs: Path) -> dict[str, int]:
    """Quante regole sono nate (`created`), quanti verdetti (`revised`) e quante voci l'ingest ha rifiutato.

    Si leggono dal file delle proposte di `backend-ingest`: `apply` non lo riscrive (tocca solo claims, evidence,
    manifest e decisions), quindi i numeri sono quelli di prima dell'`apply`.
    """
    document = json.loads((Path(of_specs) / PROPOSALS).read_bytes().decode("utf-8"))
    actions = [proposal["action"] for proposal in document["proposals"]]
    return {
        "created": actions.count("create"),
        "revised": actions.count("revise"),
        "rejected": len(document["extra"]["rejected"]),
    }
