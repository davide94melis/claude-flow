"""Test di `inject-asis-common.py`: blocco "## Contesto as-is" identico in ogni skill del plugin."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ctx_helpers import SCRIPTS, SKILLS

SCRIPT = SCRIPTS / "inject-asis-common.py"


def _load_script():
    # il nome del file ha un trattino: `import` non puo', serve importlib
    spec = importlib.util.spec_from_file_location("inject_asis_common", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inj = _load_script()
ASIS_HEADING = inj.ASIS_HEADING
ANCHOR = inj.ANCHOR

STUB = (
    "# Stub\n\n"
    "## Caricamento contesto progetto\n\ntesto\n\n---\n\n"
    f"{ANCHOR}\n\ncorpo\n"
)

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


@pytest.fixture
def stub_skills(tmp_path: Path) -> Path:
    """Una SKILL.md minimale per skill (CRLF come nel working tree), senza il blocco as-is."""
    root = tmp_path / "skills"
    for name in SKILLS:
        (root / name).mkdir(parents=True)
        (root / name / "SKILL.md").write_bytes(STUB.replace("\n", "\r\n").encode("utf-8"))
    return root


def _run_script(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args], capture_output=True, text=True
    )


def _count(r: subprocess.CompletedProcess, status: str) -> int:
    """Righe per-skill `<nome> -> <stato>` con quello stato (il riepilogo non conta)."""
    return len(re.findall(rf"-> {status}$", r.stdout, re.M))


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(root.glob("*/SKILL.md"))}


# --- il plugin vero --------------------------------------------------------------


def test_block_injected_once_in_every_skill(skill_text):
    for name in SKILLS:
        lines = skill_text(name).split("\n")
        idx = [i for i, l in enumerate(lines) if l.startswith(ASIS_HEADING)]
        assert len(idx) == 1, name
        nxt = next(l for l in lines[idx[0] + 1:] if l.startswith("## "))
        assert nxt.startswith(ANCHOR), name


def test_check_passes_on_repo():
    r = _run_script("--check")
    assert r.returncode == 0, r.stdout + r.stderr


# --- inject_text -----------------------------------------------------------------


def test_inject_places_block_right_before_anchor():
    out, status = inj.inject_text(STUB, replace=False)
    assert status == "INIETTATO"
    expected = STUB.replace(f"{ANCHOR}\n", f"{inj.build_block()}\n\n{ANCHOR}\n")
    assert out == expected


def test_inject_is_idempotent():
    once, s1 = inj.inject_text(STUB, replace=False)
    twice, s2 = inj.inject_text(once, replace=False)
    assert (s1, s2) == ("INIETTATO", "SKIP")
    assert twice == once
    resynced, s3 = inj.inject_text(once, replace=True)
    assert (s3, resynced) == ("INVARIATO", once)


def test_replace_restores_hand_edited_block():
    once, _ = inj.inject_text(STUB, replace=False)
    edited = once.replace("ASIS_PRESENT=yes", "ASIS_PRESENT=si", 1)
    assert edited != once
    assert inj.inject_text(edited, replace=False) == (edited, "SKIP")
    fixed, status = inj.inject_text(edited, replace=True)
    assert status == "REIMPOSTATO"
    assert fixed == once


def test_replace_stays_inside_the_block():
    once, _ = inj.inject_text(STUB, replace=False)
    # contenuto con '---' e sezioni dopo il blocco: non si tocca
    tail = f"\n{ANCHOR} (classic | deep)\n\nx\n\n---\n\n## Altro\n\ny\n"
    edited = once.replace("ASIS_PRESENT=yes", "ASIS_PRESENT=si", 1) + tail
    fixed, status = inj.inject_text(edited, replace=True)
    assert status == "REIMPOSTATO"
    assert fixed == once + tail


def test_replace_refuses_block_without_closing_rule():
    broken = f"{ASIS_HEADING}\n\ntesto\n\n{ANCHOR}\n\ncorpo\n"
    with pytest.raises(ValueError):
        inj.inject_text(broken, replace=True)


def test_duplicate_block_raises():
    once, _ = inj.inject_text(STUB, replace=False)
    with pytest.raises(ValueError):
        inj.inject_text(once + "\n" + inj.build_block() + "\n", replace=False)


def test_crlf_preserved():
    crlf = STUB.replace("\n", "\r\n")
    out, status = inj.inject_text(crlf, replace=False)
    assert status == "INIETTATO"
    assert out.count("\r\n") == out.count("\n"), "bare LF in CRLF output"
    assert "\r" not in out.replace("\r\n", "")
    assert out.replace("\r\n", "\n") == inj.inject_text(STUB, replace=False)[0]
    # anche il ramo --replace tiene il CRLF
    fixed, s2 = inj.inject_text(out.replace("ASIS_PRESENT=yes", "X", 1), replace=True)
    assert (s2, fixed) == ("REIMPOSTATO", out)


def test_lf_stays_lf():
    out, _ = inj.inject_text(STUB, replace=False)
    assert "\r" not in out


@pytest.mark.parametrize("text", ["a\r\nb\nc\n", "a\rb\n"])
def test_mixed_or_bare_cr_line_endings_raise(text):
    with pytest.raises(ValueError):
        inj.inject_text(text, replace=False)


def test_missing_anchor_raises():
    with pytest.raises(ValueError):
        inj.inject_text("# Stub\n\n## Altro\n\ncorpo\n", replace=False)


@pytest.mark.parametrize("variant", ["", " (classic | deep)"])
def test_anchor_variants_use_first_match(variant):
    text = f"# S\n\n{ANCHOR}{variant}\n\nuno\n\n{ANCHOR}\n\ndue\n"
    out, _ = inj.inject_text(text, replace=False)
    lines = out.split("\n")
    head = next(i for i, l in enumerate(lines) if l.startswith(ASIS_HEADING))
    assert next(l for l in lines[head + 1:] if l.startswith("## ")) == f"{ANCHOR}{variant}"
    assert out.count(ASIS_HEADING) == 1


# --- CLI -------------------------------------------------------------------------


def test_cli_injects_then_skips_and_preserves_crlf(stub_skills):
    r1 = _run_script("--skills-dir", str(stub_skills))
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert _count(r1, "INIETTATO") == len(SKILLS)
    after_first = _snapshot(stub_skills)
    for name, raw in after_first.items():
        assert raw.count(b"\r\n") == raw.count(b"\n"), f"{name}: bare LF written"
        assert raw.decode("utf-8").count(ASIS_HEADING) == 1

    r2 = _run_script("--skills-dir", str(stub_skills))
    assert r2.returncode == 0
    assert _count(r2, "SKIP") == len(SKILLS)
    assert _snapshot(stub_skills) == after_first

    assert _run_script("--check", "--skills-dir", str(stub_skills)).returncode == 0


def test_cli_dry_run_writes_nothing(stub_skills):
    before = _snapshot(stub_skills)
    r = _run_script("--dry-run", "--skills-dir", str(stub_skills))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _count(r, "INIETTATO") == len(SKILLS)
    assert _snapshot(stub_skills) == before


def test_cli_check_fails_without_writing_when_blocks_missing(stub_skills):
    before = _snapshot(stub_skills)
    r = _run_script("--check", "--skills-dir", str(stub_skills))
    assert r.returncode == 1
    assert _snapshot(stub_skills) == before


def test_cli_error_exits_1_but_processes_the_rest(stub_skills):
    broken = stub_skills / SKILLS[0] / "SKILL.md"
    broken.write_bytes(b"# no anchor here\r\n")
    r = _run_script("--skills-dir", str(stub_skills))
    assert r.returncode == 1
    assert "ERRORE" in r.stdout
    assert broken.read_bytes() == b"# no anchor here\r\n"
    assert _count(r, "INIETTATO") == len(SKILLS) - 1


def test_cli_missing_skills_dir_exits_1(tmp_path):
    r = _run_script("--skills-dir", str(tmp_path / "nope"))
    assert r.returncode == 1


# --- le skill sono le cartelle con SKILL.md -------------------------------------------


def test_skills_are_the_folders_with_a_skill_md(tmp_path):
    for name in ("b", "a"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    (tmp_path / "c").mkdir()  # nessun SKILL.md: non e' una skill
    (tmp_path / "loose.txt").write_text("x", encoding="utf-8")  # un file non e' una cartella
    assert inj.skills_on_disk(tmp_path) == ("a", "b")


def test_skills_on_disk_are_alphabetical_whatever_the_directory_order(tmp_path, monkeypatch):
    # L'ordine di `iterdir()` dipende dal filesystem (NTFS: alfabetico, ext4: arbitrario):
    # lo si inverte a mano, cosi' l'ordine del risultato non puo' venire dal disco.
    for name in ("b", "a", "c"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    real_iterdir = Path.iterdir

    def reversed_iterdir(self):
        return iter(sorted(real_iterdir(self), key=lambda entry: entry.name, reverse=True))

    monkeypatch.setattr(Path, "iterdir", reversed_iterdir)
    assert [entry.name for entry in tmp_path.iterdir()] == ["c", "b", "a"]  # il finto ordine e' in vigore
    assert inj.skills_on_disk(tmp_path) == ("a", "b", "c")


def test_cli_processes_only_the_folders_with_a_skill_md(tmp_path):
    root = tmp_path / "skills"
    (root / "one").mkdir(parents=True)
    (root / "one" / "SKILL.md").write_bytes(STUB.encode("utf-8"))
    (root / "not-a-skill").mkdir()
    r = _run_script("--skills-dir", str(root))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _count(r, "INIETTATO") == 1
    assert "not-a-skill" not in r.stdout
    assert "ERRORE" not in r.stdout


def test_cli_dir_without_any_skill_exits_1(tmp_path):
    (tmp_path / "folder-without-skill-md").mkdir()
    r = _run_script("--check", "--skills-dir", str(tmp_path))
    assert r.returncode == 1
    assert f"ERRORE: nessuna skill (cartella con SKILL.md) in {tmp_path}" in r.stderr
    assert "Riepilogo" not in r.stdout


# DP23: l'elenco viene dal disco, mai da un numero scritto a mano.
_LITERAL_SKILL_COUNT = (re.compile(r"==\s*14\b"), re.compile(r"\b14\s+skill", re.IGNORECASE))


def test_no_literal_skill_count():
    sources = [SCRIPT, *sorted(Path(__file__).resolve().parent.rglob("*.py"))]
    hits = [
        f"{path.name}:{number}: {line.strip()}"
        for path in sources
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if any(rx.search(line) for rx in _LITERAL_SKILL_COUNT)
    ]
    assert not hits, "\n".join(hits)


def test_check_flag_detects_drift(tmp_path, skills_dir):
    # copia delle SKILL.md vere: il test non dipende dallo stato del repo
    work = tmp_path / "skills"
    for name in SKILLS:
        (work / name).mkdir(parents=True)
        shutil.copyfile(skills_dir / name / "SKILL.md", work / name / "SKILL.md")
    assert _run_script("--replace", "--skills-dir", str(work)).returncode == 0
    assert _run_script("--check", "--skills-dir", str(work)).returncode == 0

    victim = work / "sdlc-merge" / "SKILL.md"
    raw = victim.read_bytes()
    edited = raw.replace(b"ASIS_PRESENT=yes", b"ASIS_PRESENT=si", 1)
    assert edited != raw
    victim.write_bytes(edited)

    r = _run_script("--check", "--skills-dir", str(work))
    assert r.returncode == 1, r.stdout + r.stderr
    assert re.search(r"sdlc-merge\s+-> REIMPOSTATO$", r.stdout, re.M)
    assert victim.read_bytes() == edited, "--check must not write"

    r = _run_script("--force", "--skills-dir", str(work))
    assert r.returncode == 0 and _count(r, "REIMPOSTATO") == 1
    assert victim.read_bytes() == raw
    assert _run_script("--check", "--skills-dir", str(work)).returncode == 0


# --- il blocco bash, eseguito davvero ---------------------------------------------


def _bash_code() -> str:
    m = re.search(r"```bash\n(.*?)\n```", inj.build_block(), re.S)
    assert m, "no ```bash fence in the block"
    return m.group(1)


def _run_block(cwd: Path, extra: str = "", **env_extra: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "LC_ALL": "C.UTF-8", **env_extra}  # `grep -P` vuole un locale UTF-8
    if "SDLC_CFG" not in env_extra:
        env.pop("SDLC_CFG", None)
    return subprocess.run(
        ["bash", "-c", _bash_code() + "\n" + extra],
        cwd=cwd, capture_output=True, text=True, env=env,
    )


def _tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def _write_cfg(path: Path, **keys: str) -> None:
    path.write_text(json.dumps(keys), encoding="utf-8")


@needs_bash
def test_block_runs_without_config(tmp_path):
    before = _tree(tmp_path)
    r = _run_block(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ASIS_PRESENT=no"
    assert _tree(tmp_path) == before == [], "the block must not create anything"


@needs_bash
def test_block_detects_standalone_asis(tmp_path):
    repo = tmp_path / "proj"
    (repo / "as-is").mkdir(parents=True)
    (repo / "as-is" / "manifest.json").write_text("{}", encoding="utf-8")
    _write_cfg(tmp_path / ".sdlc-local.json", project_repo=repo.as_posix())
    before = _tree(tmp_path)

    r = _run_block(tmp_path, 'echo "ASIS_PATH=$ASIS_PATH"')
    assert r.returncode == 0, r.stderr
    assert "ASIS_PRESENT=yes" in r.stdout.splitlines()
    assert f"ASIS_PATH={repo.as_posix()}/as-is" in r.stdout.splitlines()
    assert _tree(tmp_path) == before


@needs_bash
def test_block_standalone_without_manifest_is_absent(tmp_path):
    repo = tmp_path / "proj"
    (repo / "as-is").mkdir(parents=True)  # cartella c'e', manifest no
    _write_cfg(tmp_path / ".sdlc-local.json", project_repo=repo.as_posix())
    before = _tree(tmp_path)

    r = _run_block(tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ASIS_PRESENT=no"
    assert _tree(tmp_path) == before


@needs_bash
def test_block_legacy_paths(tmp_path):
    profiles = tmp_path / "deloitte-profiles"
    (profiles / "acme" / "as-is").mkdir(parents=True)
    _write_cfg(tmp_path / ".sdlc-local.json", profiles_repo=profiles.as_posix(), profilo="acme")
    before = _tree(tmp_path)
    root = f"{profiles.as_posix()}/acme"

    echo = (
        'echo "ASIS_PATH=$ASIS_PATH"\n'
        'echo "LANDSCAPE_PATH=$LANDSCAPE_PATH"\n'
        'echo "ASIS_MANIFEST=$ASIS_MANIFEST"\n'
        'echo "REFS_PATH=$REFS_PATH"'
    )
    r = _run_block(tmp_path, echo)
    assert r.returncode == 0, r.stderr
    out = r.stdout.splitlines()
    assert f"ASIS_PATH={root}/as-is" in out
    assert f"LANDSCAPE_PATH={root}/as-is/discovery/landscape.yaml" in out
    assert f"ASIS_MANIFEST={root}/as-is/manifest.json" in out
    assert f"REFS_PATH={root}/references" in out
    assert "ASIS_PRESENT=no" in out  # nessun manifest: la cartella da sola non basta

    (profiles / "acme" / "as-is" / "manifest.json").write_text("{}", encoding="utf-8")
    assert "ASIS_PRESENT=yes" in _run_block(tmp_path).stdout.splitlines()
    assert _tree(tmp_path) == sorted(before + ["deloitte-profiles/acme/as-is/manifest.json"])


@needs_bash
def test_block_project_repo_wins_over_legacy_keys(tmp_path):
    _write_cfg(
        tmp_path / ".sdlc-local.json",
        project_repo="standalone", profiles_repo="legacy", profilo="acme",
    )
    r = _run_block(tmp_path, 'echo "ASIS_PATH=$ASIS_PATH"')
    assert "ASIS_PATH=standalone/as-is" in r.stdout.splitlines()


@needs_bash
def test_block_config_resolution_order(tmp_path):
    (tmp_path / "br" / "as-is").mkdir(parents=True)
    (tmp_path / "br" / "as-is" / "manifest.json").write_text("{}", encoding="utf-8")
    _write_cfg(tmp_path / ".br-local.json", project_repo="br")

    # solo il file legacy: e' quello che si legge
    r = _run_block(tmp_path, 'echo "ASIS_PATH=$ASIS_PATH"')
    assert "ASIS_PRESENT=yes" in r.stdout.splitlines()
    assert "ASIS_PATH=br/as-is" in r.stdout.splitlines()

    # .sdlc-local.json vince su .br-local.json
    _write_cfg(tmp_path / ".sdlc-local.json", project_repo="sdlc")
    r = _run_block(tmp_path, 'echo "ASIS_PATH=$ASIS_PATH"')
    assert "ASIS_PATH=sdlc/as-is" in r.stdout.splitlines()

    # SDLC_CFG vince su tutti
    _write_cfg(tmp_path / "custom.json", project_repo="custom")
    r = _run_block(tmp_path, 'echo "ASIS_PATH=$ASIS_PATH"', SDLC_CFG="custom.json")
    assert "ASIS_PATH=custom/as-is" in r.stdout.splitlines()
