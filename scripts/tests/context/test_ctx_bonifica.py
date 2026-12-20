"""Bonifica dei difetti della fase CONTEXT (piano 01)."""
from __future__ import annotations

import subprocess
import sys

from ctx_helpers import DUALIZED, SCRIPTS, path_core


def test_no_skill_reads_manifest_under_requirements(skills_dir):
    hits = [f"{p.parent.name}:{n}" for p in sorted(skills_dir.glob("*/SKILL.md"))
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if "requirements/afu-manifest.json" in line]
    assert hits == [], f"manifest read under requirements/ (B1): {hits}"


def test_dataset_path_removed_from_skills(skills_dir):
    hits = [p.parent.name for p in skills_dir.glob("*/SKILL.md")
            if "DATASET_PATH" in p.read_text(encoding="utf-8")]
    assert hits == [], f"DATASET_PATH still assigned (B4, DP5): {sorted(hits)}"


def test_dualized_path_core_identical(skill_text):
    cores = {name: path_core(skill_text(name)) for name in DUALIZED}
    assert len(set(cores.values())) == 1, "the path core diverged across the 7 dualized skills"


def test_dualize_paths_refuses_to_run():
    r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "dualize-paths.py")],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "retired" in r.stderr


def test_executor_passes_curated_references(skill_text):
    text = skill_text("sdlc-executor")
    section = text[text.index("File di riferimento"):][:1500]
    assert "$REFS_PATH" in section
    # l'istruzione (non solo la voce del template) sta fra l'intestazione e il template
    rule = text[text.index("#### Come istruire un sottoagente"):text.index("File di riferimento")]
    assert '[ -n "$CTX_ROOT" ]' in rule and "$REFS_PATH" in rule, "guard on empty CTX_ROOT missing"
    assert "file_riferimento" in rule, "deep path (file_riferimento) missing"
    assert "assolut" in rule, "sub-agents need absolute, already-expanded paths"


def test_profile_setup_copies_references_per_mode(skill_text):
    text = skill_text("sdlc-profile-setup")
    step7 = text.split("Verranno copiati", 1)[1][:1200]
    assert "<project_repo>/references" in step7          # standalone
    assert "<profiles_repo>/<nome>/references" in step7  # legacy
    # ogni path sta nel proprio ramo di MODE, in questo ordine
    step7 = text.split("Verranno copiati", 1)[1].split("## Step 8", 1)[0]
    marks = ["MODE=standalone", "<project_repo>/references", "MODE=legacy",
             "<profiles_repo>/<nome>/references"]
    pos = [step7.find(m) for m in marks]
    assert -1 not in pos and pos == sorted(pos), f"Step 7 branches out of order: {pos}"
