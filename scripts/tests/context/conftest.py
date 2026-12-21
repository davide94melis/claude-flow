"""Fixture condivise dei test della fase CONTEXT."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Callable

import pytest

from ctx_helpers import DATASET, PLUGIN_ROOT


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
