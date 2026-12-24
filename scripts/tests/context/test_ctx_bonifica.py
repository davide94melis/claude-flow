"""Bonifica dei difetti della fase CONTEXT (piano 01)."""
from __future__ import annotations

import subprocess
import sys

from ctx_helpers import DUALIZED, PLUGIN_ROOT, SCRIPTS, path_core

# Lo schema della constitution non e' mai esistito: il nome si costruisce a pezzi, cosi' questo
# file non contiene la stringa che il test cerca altrove. Si lavora a byte: nell'albero ci sono
# file binari e l'interprete locale e' isolato (decodifica di default cp1252).
MISSING_SCHEMA = b"const-" + b"schema.json"
SCANNED_TOP_LEVEL = ("skills", "templates", "agents", "workflows", "scripts")
SKIPPED_DIR_NAMES = ("__pycache__", ".pytest_cache")
CONST_ROW_MARKER = "`CONST.json` manca"
CONST_TEMPLATE = "_const-template.json"
CONST_ROW_SKILLS = ("sdlc-analyzer", "sdlc-clarify", "sdlc-debug", "sdlc-estimator",
                    "sdlc-executor", "sdlc-progress-report", "sdlc-reviewer", "sdlc-updater")
CONST_ROW_NEW_TEXT = ("partendo dal template "
                      "`${CLAUDE_PLUGIN_ROOT}/skills/sdlc-profile-setup/_const-template.json`")


def _scanned_files():
    """File sotto le cartelle del plugin che il test della bonifica deve leggere."""
    tests_dir = PLUGIN_ROOT / "scripts" / "tests"
    for top in SCANNED_TOP_LEVEL:
        # una cartella assente (mirror `claude-flow`) non produce file: il test resta valido
        for path in sorted((PLUGIN_ROOT / top).rglob("*")):
            relative_parts = path.relative_to(PLUGIN_ROOT).parts
            if not path.is_file() or tests_dir in path.parents:
                continue
            if any(part in SKIPPED_DIR_NAMES for part in relative_parts):
                continue
            yield path


def _const_rows(path):
    text = path.read_bytes().decode("utf-8")
    return [line for line in text.splitlines() if CONST_ROW_MARKER in line]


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


def test_no_reference_to_the_missing_const_schema():
    hits = [path.relative_to(PLUGIN_ROOT).as_posix() for path in _scanned_files()
            if MISSING_SCHEMA in path.read_bytes()]
    assert hits == [], f"{len(hits)} file(s) still point to a schema that never existed: {hits}"


def test_const_rows_point_to_the_template():
    template = PLUGIN_ROOT / "skills" / "sdlc-profile-setup" / CONST_TEMPLATE
    assert template.is_file(), f"the template the rows point to is missing: {template}"
    problems = []
    for name in CONST_ROW_SKILLS:
        path = PLUGIN_ROOT / "skills" / name / "SKILL.md"
        rows = _const_rows(path)
        if len(rows) != 1:
            problems.append(f"{name}/SKILL.md: expected 1 row with {CONST_ROW_MARKER}, found {len(rows)}")
        elif CONST_ROW_NEW_TEXT not in rows[0]:
            problems.append(f"{name}/SKILL.md: the row does not contain the full new text")
    dualize = PLUGIN_ROOT / "scripts" / "dualize-paths.py"
    rows = _const_rows(dualize)
    if len(rows) != 1:
        problems.append(f"scripts/dualize-paths.py: expected 1 row with {CONST_ROW_MARKER}, found {len(rows)}")
    elif CONST_TEMPLATE not in rows[0]:
        problems.append(f"scripts/dualize-paths.py: the row does not mention {CONST_TEMPLATE}")
    assert problems == [], "; ".join(problems)
