"""Fixture condivise dei test della fase CONTEXT."""
from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Callable

import pytest

from ctx_helpers import PLUGIN_ROOT, _load_example_module
from post_phase3 import build


@pytest.fixture
def skills_dir() -> Path:
    """Cartella `skills/` del plugin."""
    return PLUGIN_ROOT / "skills"


@pytest.fixture
def skill_text(skills_dir: Path) -> Callable[[str], str]:
    """Legge `skills/<name>/SKILL.md` in UTF-8, con fine riga normalizzati a LF."""

    def _read(name: str) -> str:
        raw = (skills_dir / name / "SKILL.md").read_bytes().decode("utf-8")
        return raw.replace("\r\n", "\n").replace("\r", "\n")

    return _read


@pytest.fixture(scope="session")
def regen_golden() -> ModuleType:
    """Il modulo `regen_golden.py` del dataset demo (la sequenza che produce il golden)."""
    return _load_example_module("regen_golden")


@pytest.fixture(scope="session")
def pilot_run(regen_golden: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Esegue UNA volta per sessione la sequenza di `regen_golden` (build, scan, apply, scan, select,
    backend-extract) in una cartella temporanea; restituisce `(out_dir, of_specs)`.

    `out_dir` contiene `of-legacy/`, `of-specs/` e la copia delle proposte del primo scan.
    """
    out_dir = tmp_path_factory.mktemp("pilot")
    return out_dir, regen_golden.run_pipeline(out_dir)


@pytest.fixture(scope="session")
def post_phase3_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Il ledger «dopo la fase 3»: il pilota del 2026-12-22 rigiocato UNA volta per sessione (DP28).

    Restituisce la radice `of-specs` del progetto, con `apply --accept all` gia' fatto. Non e' il progetto di
    `pilot_run`: quello si ferma a `backend-extract`, e i test del golden ci lanciano `backend-prepare`.
    I test che usano il ledger rigiocato stanno in `tests/context/`, vicino a questa fixture.
    """
    return build(tmp_path_factory.mktemp("post_phase3"))
