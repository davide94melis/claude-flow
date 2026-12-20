"""Fixture condivise dei test della fase CONTEXT."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pytest

from ctx_helpers import PLUGIN_ROOT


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
