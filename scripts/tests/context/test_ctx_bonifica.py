"""Bonifica dei difetti della fase CONTEXT (piano 01)."""
from __future__ import annotations


def test_no_skill_reads_manifest_under_requirements(skills_dir):
    hits = [f"{p.parent.name}:{n}" for p in sorted(skills_dir.glob("*/SKILL.md"))
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if "requirements/afu-manifest.json" in line]
    assert hits == [], f"manifest read under requirements/ (B1): {hits}"
