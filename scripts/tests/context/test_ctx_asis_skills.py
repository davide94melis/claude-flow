"""Test delle skill as-is (`sdlc-asis-*`), oggi `sdlc-asis-scan` (fase 1) e `sdlc-asis-backend` (fase 3).

Cosa si verifica: frontmatter con trigger stretti, sezioni nell'ordine voluto, comandi
citati che esistono davvero nel parser del CLI, workflow che esiste, gate umani
(`AskUserQuestion`) prima di `apply` e `select`, frasi di regola, blocco condiviso invariato.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys

import pytest

from ctx_helpers import ASIS_SKILLS, PLUGIN_ROOT, SCRIPTS, SKILLS, contract_views
from sdlc_asis.phases import load_contracts

LAUNCHER = SCRIPTS / "sdlc-asis.py"
INJECT = SCRIPTS / "inject-asis-common.py"
MAX_LINES = 400

SECTIONS = (
    "## Risoluzione Path",
    "## Contesto as-is",
    "## Modalità di orchestrazione",
    "## Prerequisiti",
    "## Passi",
    "## Gate",
    "## Regole fondamentali",
)

RULES = (
    "mai leggere i sorgenti del cliente nel passo LLM: solo i payload",
    "mai scrivere nei checkout né nei repo di codice",
    "il ledger si scrive solo con `apply`",
    "nessun dato letto da un DB o da un file di dati entra in un prompt",
)

# Slash command, etichetta di fase e comandi che ogni skill deve usare (nell'ordine dei passi) si leggono dal
# contratto di fase `templates/asis/phases/<fase>.json`, indicizzati per nome di skill.
# Li importa anche `test_ctx_phase_contracts.py`: tenere esportati questi tre nomi.
SLASH, PHASE, COMMANDS = contract_views(load_contracts(PLUGIN_ROOT / "templates" / "asis"))


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8"):
        env.pop(key, None)
    return env


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md must start with a frontmatter"
    end = text.index("\n---\n", 4)
    fields: dict[str, str] = {}
    for line in text[4:end].split("\n"):
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)```", text, re.S)


def _cli_choices(tmp_path) -> set[str]:
    out = subprocess.run(
        [sys.executable, str(LAUNCHER), "--help"],
        capture_output=True, text=True, cwd=tmp_path, env=_clean_env(), encoding="utf-8",
    )
    assert out.returncode == 0, out.stderr
    match = re.search(r"\{([a-z\-,]+)\}", out.stdout)
    assert match, out.stdout
    return set(match.group(1).split(","))


def _passi(text: str) -> str:
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("## Passi"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("## "))
    return "\n".join(lines[start:end])


def test_asis_skills_are_plugin_skills():
    assert set(ASIS_SKILLS) <= set(SKILLS)
    assert {"sdlc-asis-backend", "sdlc-asis-scan"} <= set(ASIS_SKILLS)
    assert all(name.startswith("sdlc-asis-") for name in ASIS_SKILLS)


@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_frontmatter_and_narrow_triggers(skill_text, name):
    text = skill_text(name)
    fm = _frontmatter(text)
    assert fm["name"] == name
    desc = fm["description"]
    assert SLASH[name] in desc
    assert PHASE[name] in desc
    assert "normalmente la invoca `sdlc-conductor`" in desc
    # trigger stretti: niente frasi generiche che appartengono ad altre skill
    for broad in ("rivedi il br", "nuovo br", "analizza l'AFU", "lavora il task", "ci sono dei bug"):
        assert broad not in desc.lower(), broad
    assert len(text.split("\n")) < MAX_LINES


@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_cited_commands_exist(skill_text, tmp_path, name):
    text = skill_text(name)
    choices = _cli_choices(tmp_path)
    cited: list[str] = []
    for block in _bash_blocks(text):
        cited += re.findall(r"sdlc-asis\.py\"?\s+([a-z][a-z\-]*)", block)
    assert cited, "the skill must cite at least one sdlc-asis.py command"
    assert set(cited) <= choices, set(cited) - choices
    assert set(COMMANDS[name]) <= set(cited), set(COMMANDS[name]) - set(cited)
    # mai `python -I` (R19)
    assert not re.search(r"python3?\s+-I\b", text)


@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_sections_in_order_and_rules(skill_text, name):
    text = skill_text(name)
    lines = [ln for ln in text.split("\n") if ln.startswith("## ")]
    positions = []
    for section in SECTIONS:
        hits = [i for i, ln in enumerate(lines) if ln.startswith(section)]
        assert len(hits) == 1, section
        positions.append(hits[0])
    assert positions == sorted(positions)
    for rule in RULES:
        assert rule in text, rule


def test_scan_skill_is_deterministic_and_shows_the_plan_sections(skill_text):
    text = skill_text("sdlc-asis-scan")
    assert "nessuna: fase deterministica, zero LLM" in text
    steps = _passi(text)
    for needle in ("Ranking A", "Ranking B", "Divergence", "Proposed verdicts", "slice-plan.md"):
        assert needle in steps, needle
    for needle in ("git clone --no-checkout", "git -C", "fetch", "--unshallow", "as-is/.work/scan/proposals.json"):
        assert needle in text, needle
    for status in ("missing", "commit-missing", "shallow", "not-a-repo", "git-missing"):
        assert status in text, status


def test_backend_skill_names_an_existing_workflow(skill_text):
    text = skill_text("sdlc-asis-backend")
    path = "${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js"
    assert f"scriptPath: {path}" in text
    assert (PLUGIN_ROOT / "workflows" / "sdlc-asis-backend-rules.js").is_file()
    for needle in (
        "as-is/.work/backend/args.json",
        "as-is/.work/backend/result.json",
        "as-is/.work/backend/proposals.json",
        "cost-log.jsonl",
        "un payload alla volta",
        "COPERTURA RIDOTTA",
        "tutto il perimetro",
    ):
        assert needle in text, needle
    assert "classic" in text and "deep" in text


def _first_command_line(steps: str, command: str) -> int:
    pattern = re.compile(rf"sdlc-asis\.py\"?\s+{re.escape(command)}\b")
    for i, line in enumerate(steps.split("\n")):
        if pattern.search(line):
            return i
    raise AssertionError(f"no `{command}` command in the steps")


def _ask_lines(steps: str) -> list[int]:
    return [i for i, line in enumerate(steps.split("\n")) if "AskUserQuestion" in line]


def test_gates_use_askuserquestion_before_apply_and_select(skill_text):
    scan = _passi(skill_text("sdlc-asis-scan"))
    ask = _ask_lines(scan)
    assert len(ask) >= 2
    apply_at, select_at = _first_command_line(scan, "apply"), _first_command_line(scan, "select")
    assert any(i < apply_at for i in ask)
    assert any(apply_at < i < select_at for i in ask)

    backend = _passi(skill_text("sdlc-asis-backend"))
    ask = _ask_lines(backend)
    prepare_at = _first_command_line(backend, "backend-prepare")
    ingest_at = _first_command_line(backend, "backend-ingest")
    apply_at = _first_command_line(backend, "apply")
    workflow_at = next(i for i, line in enumerate(backend.splitlines()) if "scriptPath" in line)
    assert any(prepare_at < i < workflow_at for i in ask), "cost gate between prepare and the LLM step"
    assert any(ingest_at < i < apply_at for i in ask), "proposals gate between ingest and apply"


def test_inject_check_reports_every_skill_unchanged():
    out = subprocess.run(
        [sys.executable, "-I", str(INJECT), "--check"], capture_output=True, text=True, encoding="utf-8"
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert len(re.findall(r"-> INVARIATO$", out.stdout, re.M)) == len(SKILLS), out.stdout
    for name in ASIS_SKILLS:
        assert re.search(rf"^\s*{name}\s+-> INVARIATO$", out.stdout, re.M), name


# --- fix round 1: path ancorati al progetto, classic completa, gate dello scan ------------------


def _section(text: str, heading: str) -> str:
    lines = text.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith(heading))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def test_work_paths_are_anchored_to_the_project_root(skill_text):
    backend = skill_text("sdlc-asis-backend")
    assert not re.search(r"(?<!\$CTX_ROOT/)as-is/\.work/backend/", backend), "bare relative backend work path"
    blocks = "\n".join(_bash_blocks(backend))
    assert '--result "$CTX_ROOT/as-is/.work/backend/result.json"' in blocks
    assert '--proposals "$CTX_ROOT/as-is/.work/backend/proposals.json"' in blocks
    assert '"$CTX_ROOT/as-is/.work/backend/args.json"' in backend
    scan = skill_text("sdlc-asis-scan")
    assert not re.search(r"(?<!\$CTX_ROOT/)as-is/\.work/scan/", scan), "bare relative scan work path"
    assert '--proposals "$CTX_ROOT/as-is/.work/scan/proposals.json"' in "\n".join(_bash_blocks(scan))


def test_classic_mode_is_complete(skill_text):
    steps = _passi(skill_text("sdlc-asis-backend"))
    start = steps.index("- **`classic`**")
    classic = steps[start:steps.index("Il formato di una regola")]
    for needle in (
        "args.json",
        "`declared`",
        "`language`",
        "${CLAUDE_PLUGIN_ROOT}/workflows/sdlc-asis-backend-rules.js",
        "sola lettura",
        "un payload alla volta",
        "result.json",
        '"partial": true',
        "prompt_version",
        '"rules"',
        '"dropped"',
        '"verdicts"',
        '"meta_run"',
        '"output_tokens": 0',
        "n/d",
    ):
        assert needle in classic, needle


@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_commit_snippet_excludes_configured_checkouts_and_work(skill_text, name):
    commits = [b for b in _bash_blocks(skill_text(name)) if 'git -C "$CTX_ROOT" add' in b]
    assert len(commits) == 1
    block = commits[0]
    for needle in ("asis_checkouts_dir", ":(exclude)as-is/.work", ':(exclude)$CHK', "as-is/.checkouts"):
        assert needle in block, needle


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_commit_snippet_exclusions_resolve_in_bash(skill_text, tmp_path):
    block = next(b for b in _bash_blocks(skill_text("sdlc-asis-scan")) if 'git -C "$CTX_ROOT" add' in b)
    setup = "\n".join(block.split("\n")[:3])  # CHK=..., EXCL=(...), case ...
    cases = {
        '{"asis_checkouts_dir": "as-is/clones/"}': ":(exclude)as-is/.work :(exclude)as-is/clones",
        "{}": ":(exclude)as-is/.work :(exclude)as-is/.checkouts",
        '{"asis_checkouts_dir": "/elsewhere/checkouts"}': ":(exclude)as-is/.work",
    }
    for content, expected in cases.items():
        cfg = tmp_path / "cfg.json"
        cfg.write_text(content, encoding="utf-8")
        script = f'CTX_CFG="{cfg.as_posix()}"\n{setup}\necho "${{EXCL[*]}}"'
        env = {**os.environ, "LC_ALL": "C.UTF-8"}  # `grep -P` vuole un locale UTF-8
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, encoding="utf-8", env=env)
        assert out.returncode == 0, out.stderr
        assert out.stdout.strip() == expected, (content, out.stdout)


def test_scan_gates_on_landscape_and_records_the_ranking(skill_text):
    text = skill_text("sdlc-asis-scan")
    prereq = _section(text, "## Prerequisiti")
    assert "$LANDSCAPE_PATH" in prereq and "ASIS_PRESENT" in prereq
    assert "Non** condizionare a `ASIS_PRESENT`" in prereq
    steps = _passi(text)
    assert "--ranking <A|B>" in steps and "--ranking B" not in steps
    assert "nessuna riga" in steps
    assert "in modo permanente" in steps


def test_backend_apply_warns_that_unaccepted_proposals_are_rejected(skill_text):
    steps = _passi(skill_text("sdlc-asis-backend"))
    assert "lasciate fuori da `--accept`" in steps and "in modo permanente" in steps


@pytest.mark.parametrize("name", ASIS_SKILLS)
def test_apply_step_offers_a_reject_all(skill_text, name):
    steps = _passi(skill_text(name))
    assert "--accept none" in steps and "ogni rifiuto lascia la sua riga" in steps


def test_backend_cost_gate_shows_both_estimates_and_says_the_usd_is_payload_only(skill_text):
    steps = _passi(skill_text("sdlc-asis-backend"))
    gate = steps[steps.index("**4. ⏸ Stima di costo.**"):steps.index("**5. Passo LLM**")]
    assert "with agent context" in gate and "entrambe" in gate
    assert "i dollari coprono solo il payload" in gate and "100.000 token" in gate and "2 agenti" in gate


def test_scan_clone_command_quotes_the_url_and_ends_the_options(skill_text):
    steps = _passi(skill_text("sdlc-asis-scan"))
    assert 'git clone --no-checkout -- "<url>" "<checkout>"' in steps
    assert "git clone --no-checkout <url>" not in steps
    assert "inizia con `-` o contiene `::`" in steps
