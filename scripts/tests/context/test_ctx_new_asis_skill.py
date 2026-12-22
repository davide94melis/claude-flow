"""Piano 02b, task 4 - `scripts/new-asis-skill.py <fase>`: lo scheletro di una fase as-is (DP25).

Il generatore scrive `skills/sdlc-asis-<fase>/SKILL.md`, `templates/asis/phases/<fase>.json` e
`scripts/sdlc_asis/cli_<fase>.py`, poi lancia `inject-asis-common.py` (senza `--replace`). Qui lo si prova SOLO su una
copia temporanea del plugin, con lo script DELLA COPIA lanciato in un sottoprocesso: il plugin vero non riceve mai una
skill nuova, e il pacchetto `sdlc_asis` della copia non si importa nel processo di pytest (collide con quello vero).

La copia parte da `_fresh_copy(tmp_path, fase)`, che ne TOGLIE i tre file della fase: quando i piani 04-06 porteranno
nel plugin vero `sdlc-asis-db` & c., i test continuano a generarla da zero. Le fasi sono parametrizzate su `db`
(con strato di grafo), `discovery` e `spec` (senza).

I controlli strutturali sono quelli di `test_ctx_asis_skills.py`: stanno in `ctx_helpers.check_*` e qui si applicano
allo scheletro generato.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from ctx_helpers import (
    PLUGIN_ROOT, bash_blocks, check_apply_reject_all, check_cited_commands, check_commit_snippet,
    check_frontmatter, check_max_lines, check_sections_and_rules, cited_commands, clean_env, cli_choices,
    contract_views,
)
from sdlc_asis.phases import PHASE_ORDER, load_contracts

STUB = PLUGIN_ROOT / "templates" / "asis" / "skill-stub.md"
TOKENS = ("@@PHASE@@", "@@NUMBER@@", "@@SKILL@@", "@@LABEL@@")
SKELETON_LINE = "scheletro: la fase non è ancora operativa"

# (fase, strato del grafo nel contratto): `discovery` e `spec` non scrivono nessuno strato.
PHASE_CASES = (("db", "db"), ("discovery", None), ("spec", None))

FILE_KINDS = ("skill", "contract", "cli")


def _artifacts(root: Path, phase: str) -> dict[str, Path]:
    """I tre file che il generatore scrive per `phase`, sotto la radice di un plugin."""
    return {
        "skill": root / "skills" / f"sdlc-asis-{phase}" / "SKILL.md",
        "contract": root / "templates" / "asis" / "phases" / f"{phase}.json",
        "cli": root / "scripts" / "sdlc_asis" / f"cli_{phase}.py",
    }


def _fresh_copy(tmp_path: Path, phase: str | None, name: str = "plugin") -> Path:
    """Una copia del plugin (`scripts/` senza test, `skills/`, `templates/`) priva dei tre file di `phase`."""
    copy = tmp_path / name
    shutil.copytree(
        PLUGIN_ROOT / "scripts", copy / "scripts",
        ignore=shutil.ignore_patterns("__pycache__", "tests", "fidelity-diff", "node_modules", "*.pyc"),
    )
    shutil.copytree(PLUGIN_ROOT / "skills", copy / "skills")
    shutil.copytree(PLUGIN_ROOT / "templates", copy / "templates", ignore=shutil.ignore_patterns("*.xlsx"))
    if phase is not None:
        files = _artifacts(copy, phase)
        shutil.rmtree(files["skill"].parent, ignore_errors=True)
        files["contract"].unlink(missing_ok=True)
        files["cli"].unlink(missing_ok=True)
    return copy


def _env() -> dict[str, str]:
    env = clean_env()
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # niente `__pycache__` dentro la copia: gli snapshot la confronterebbero
    return env


def _cwd(copy: Path) -> Path:
    cwd = copy.parent / "cwd"
    cwd.mkdir(exist_ok=True)
    return cwd


def _run(copy: Path, *args: str) -> subprocess.CompletedProcess:
    """Lancia lo script DELLA COPIA da una cartella temporanea, senza `-I` e con l'ambiente pulito.

    `errors="replace"`: l'uscita di `inject-asis-common.py` (che il generatore lascia passare) nomina l'ancora con la
    `à` nella codifica della console, che con `PYTHONIOENCODING` tolto non e' UTF-8.
    """
    return subprocess.run(
        [sys.executable, str(copy / "scripts" / "new-asis-skill.py"), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=_cwd(copy), env=_env(),
    )


def _help(copy: Path) -> bytes:
    out = subprocess.run(
        [sys.executable, str(copy / "scripts" / "sdlc-asis.py"), "--help"],
        capture_output=True, cwd=_cwd(copy), env=_env(),
    )
    assert out.returncode == 0, out.stderr
    return out.stdout


def _snapshot(root: Path) -> dict[str, str | None]:
    """Ogni cartella (`None`) e ogni file (sha256) sotto `root`: un file o una cartella in piu' si vede."""
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        for path in sorted(root.rglob("*"))
    }


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


class Generated(NamedTuple):
    """Una copia del plugin in cui il generatore e' girato una volta: la copia, la sua uscita, l'`--help` di prima."""

    copy: Path
    out: subprocess.CompletedProcess
    help_before: bytes


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    """`generated(fase)`: il generatore gira UNA volta per fase in tutto il modulo (ogni avvio di Python costa).

    I test che la usano leggono soltanto: quelli che cambiano la copia o ne verificano i rifiuti ne fanno una propria
    con `_fresh_copy`.
    """
    cache: dict[str, Generated] = {}

    def get(phase: str) -> Generated:
        if phase not in cache:
            copy = _fresh_copy(tmp_path_factory.mktemp(f"generated-{phase}"), phase)
            help_before = _help(copy)
            out = _run(copy, phase)
            assert out.returncode == 0, out.stdout + out.stderr
            cache[phase] = Generated(copy, out, help_before)
        return cache[phase]

    return get


def _expected_contract(phase: str, layer: str | None) -> dict:
    number = PHASE_ORDER.index(phase)
    return {
        "phase": phase,
        "number": number,
        "skill": f"sdlc-asis-{phase}",
        "slash": f"/sdlc-asis-{phase}",
        "label": f"fase {number} as-is",
        "commands": ["validate"],
        "work_dir": f"as-is/.work/{phase}/",
        "entry": [],
        "exit": [],
        "gate": False,
        "graph_layer": layer,
    }


def _commit_block(text: str) -> str:
    return next(block for block in bash_blocks(text) if 'git -C "$CTX_ROOT" add' in block)


# --- lo scheletro passa i controlli strutturali delle skill as-is ---------------------------------------------


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_stub_passes_the_structural_skill_tests(generated, phase, layer):
    copy = generated(phase).copy
    name = f"sdlc-asis-{phase}"
    text = _read(_artifacts(copy, phase)["skill"])
    slash, label, commands = contract_views({phase: json.loads(_read(_artifacts(copy, phase)["contract"]))})

    check_frontmatter(text, name, slash[name], label[name])
    check_max_lines(text)
    check_cited_commands(text, commands[name], cli_choices(copy / "scripts" / "sdlc-asis.py", _cwd(copy)))
    check_sections_and_rules(text)
    check_commit_snippet(text)
    check_apply_reject_all(text)

    # il blocco as-is e' stato iniettato e `--check` lo da' invariato, come per ogni skill del plugin
    check = subprocess.run(
        [sys.executable, str(copy / "scripts" / "inject-asis-common.py"), "--check",
         "--skills-dir", str(copy / "skills")],
        capture_output=True, text=True, encoding="utf-8", cwd=_cwd(copy), env=_env(),
    )
    assert check.returncode == 0, check.stdout + check.stderr
    assert re.search(rf"^\s*{name}\s+-> INVARIATO$", check.stdout, re.M), check.stdout


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_stub_is_a_marked_skeleton_that_only_validates(generated, phase, layer):
    copy = generated(phase).copy
    text = _read(_artifacts(copy, phase)["skill"])
    assert any(SKELETON_LINE in line for line in text.split("\n")), SKELETON_LINE
    assert set(cited_commands(text)) == {"validate"}
    # il minimo che le scansioni di tutte le SKILL.md pretendono (test_ctx_bonifica.py)
    assert "requirements/afu-manifest.json" not in text and "DATASET_PATH" not in text
    # nessun segnaposto rimasto
    assert "@@" not in text


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_stub_commit_block_is_the_one_of_scan_with_its_own_message(generated, skill_text, phase, layer):
    copy = generated(phase).copy
    stub = _commit_block(_read(_artifacts(copy, phase)["skill"])).split("\n")
    scan = _commit_block(skill_text("sdlc-asis-scan")).split("\n")
    # CHK=, EXCL=, case, git add: identiche byte per byte (la prova in bash dei primi tre sta nel test di scan)
    assert stub[:4] == scan[:4]
    assert stub[4].startswith('git -C "$CTX_ROOT" commit -m "docs(as-is): fase ')
    assert f"fase {PHASE_ORDER.index(phase)} " in stub[4]


def test_the_inject_step_touches_only_the_new_skill(generated):
    copy, out, _ = generated("db")
    statuses = dict(re.findall(r"^\s*(\S+)\s+-> (\S+)$", out.stdout, re.M))
    assert statuses["sdlc-asis-db"] == "INIETTATO"
    assert {status for name, status in statuses.items() if name != "sdlc-asis-db"} == {"SKIP"}
    assert set(statuses) == set(_skills_in(copy))  # tutte le skill della copia, e nessun'altra


def _skills_in(copy: Path) -> list[str]:
    return sorted(entry.name for entry in (copy / "skills").iterdir() if (entry / "SKILL.md").is_file())


# --- il contratto e il modulo della CLI ------------------------------------------------------------------------


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_generated_contract_is_valid_and_has_the_skeleton_values(generated, phase, layer):
    copy = generated(phase).copy
    path = _artifacts(copy, phase)["contract"]
    expected = _expected_contract(phase, layer)
    # il loader vero (schema + regole tra campi) legge i contratti della copia, quello nuovo compreso
    assert load_contracts(copy / "templates" / "asis")[phase] == expected
    raw = path.read_bytes()
    assert raw.decode("utf-8") == json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_generated_cli_module_registers_nothing_and_leaves_help_alone(generated, phase, layer):
    copy, _, help_before = generated(phase)
    # il registro dei comandi (Task 1) importa `cli_<fase>`, lo accetta e `--help` non cambia di un byte
    assert _help(copy) == help_before
    path = _artifacts(copy, phase)["cli"]
    raw = path.read_bytes()
    text = raw.decode("ascii")  # il testo del pacchetto e' inglese
    assert b"\r" not in raw
    assert text.startswith('"""The commands of phase ') and "def register(" in text
    probe = (
        "import importlib, sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "module = importlib.import_module('sdlc_asis.cli_' + sys.argv[2])\n"
        "print(module.register(None), hasattr(module, 'RENDERERS'))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe, str(copy / "scripts"), phase],
        capture_output=True, text=True, encoding="utf-8", cwd=_cwd(copy), env=_env(),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "{} False"


# --- file, fine riga e codifica --------------------------------------------------------------------------------


def test_the_stub_in_the_plugin_has_exactly_the_four_tokens():
    text = STUB.read_bytes().decode("utf-8")
    found = set(re.findall(r"@@[A-Z]+@@", text))
    assert found == set(TOKENS), found ^ set(TOKENS)


@pytest.mark.parametrize(("phase", "layer"), PHASE_CASES)
def test_skill_is_utf8_lf_with_precomposed_accents(generated, phase, layer):
    copy = generated(phase).copy
    raw = _artifacts(copy, phase)["skill"].read_bytes()
    text = raw.decode("utf-8")
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    assert "## Modalità di orchestrazione" in text  # `à` precomposta: e' l'ancora di `inject`
    assert "\u0300" not in text  # nessun accento combinante


def test_a_crlf_stub_gives_the_same_skill(tmp_path, generated):
    lf = generated("db").copy
    crlf = _fresh_copy(tmp_path, "db")
    stub = crlf / "templates" / "asis" / "skill-stub.md"
    stub.write_bytes(stub.read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    assert b"\r\n" in stub.read_bytes()
    out = _run(crlf, "db")
    assert out.returncode == 0, out.stdout + out.stderr
    for kind in FILE_KINDS:
        assert _artifacts(lf, "db")[kind].read_bytes() == _artifacts(crlf, "db")[kind].read_bytes(), kind


# --- rifiuti: niente si scrive ----------------------------------------------------------------------------------


def test_second_run_changes_nothing(tmp_path):
    copy = _fresh_copy(tmp_path, "db")
    first = _run(copy, "db")
    assert first.returncode == 0, first.stdout + first.stderr
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 1, out.stdout + out.stderr
    assert _snapshot(copy) == before
    for path in _artifacts(copy, "db").values():
        assert path.relative_to(copy).as_posix() in out.stderr.replace("\\", "/"), path.name


@pytest.mark.parametrize("kind", FILE_KINDS)
def test_refuses_for_each_existing_file(tmp_path, kind):
    copy = _fresh_copy(tmp_path, "db")
    files = _artifacts(copy, "db")
    files[kind].parent.mkdir(parents=True, exist_ok=True)
    files[kind].write_bytes(b"sentinel\n")
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 1, out.stdout + out.stderr
    assert out.stdout == ""
    assert out.stderr.startswith("error:")
    assert files[kind].relative_to(copy).as_posix() in out.stderr.replace("\\", "/")
    # i due file mancanti NON sono stati creati, e quello che c'era non e' stato toccato
    assert [name for name, path in files.items() if path.exists()] == [kind]
    assert files[kind].read_bytes() == b"sentinel\n"
    assert _snapshot(copy) == before


@pytest.mark.parametrize("phase", ["scan", "backend"])
def test_refuses_existing_phases(tmp_path, phase):
    copy = _fresh_copy(tmp_path, None)
    before = _snapshot(copy)
    out = _run(copy, phase)
    assert out.returncode == 1, out.stdout + out.stderr
    assert _snapshot(copy) == before


@pytest.mark.parametrize("phase", ["frontendx", "SCAN", "../escape"])
def test_unknown_phase_is_a_usage_error(tmp_path, phase):
    copy = _fresh_copy(tmp_path, None)
    before = _snapshot(copy)
    out = _run(copy, phase)
    assert out.returncode == 2, out.stdout + out.stderr
    assert "invalid choice" in out.stderr
    assert _snapshot(copy) == before


def test_no_phase_is_a_usage_error(tmp_path):
    copy = _fresh_copy(tmp_path, None)
    out = _run(copy)
    assert out.returncode == 2, out.stdout + out.stderr
    assert "usage:" in out.stderr


def _require_zzz(copy: Path) -> None:
    """Lo schema della copia pretende un campo `zzz` che il contratto generato non ha: lo respinge."""
    schema_path = copy / "templates" / "asis" / "phase.schema.json"
    schema = json.loads(_read(schema_path))
    schema["required"].append("zzz")
    schema["properties"]["zzz"] = {"type": "string"}
    schema_path.write_bytes(json.dumps(schema).encode("utf-8"))


def test_an_invalid_contract_is_refused_before_the_first_write(tmp_path):
    copy = _fresh_copy(tmp_path, "db")
    _require_zzz(copy)
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 2, out.stdout + out.stderr
    assert out.stderr.startswith("error:") and "zzz" in out.stderr  # il motivo e' quello dello schema
    assert _snapshot(copy) == before


def test_a_missing_stub_is_refused_before_the_first_write(tmp_path):
    copy = _fresh_copy(tmp_path, "db")
    (copy / "templates" / "asis" / "skill-stub.md").unlink()
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 2, out.stdout + out.stderr
    assert "skill-stub.md" in out.stderr
    assert _snapshot(copy) == before


def test_a_missing_inject_script_is_refused_before_the_first_write(tmp_path):
    copy = _fresh_copy(tmp_path, "db")
    (copy / "scripts" / "inject-asis-common.py").unlink()
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 2, out.stdout + out.stderr
    assert out.stderr.startswith("error:") and "inject-asis-common.py" in out.stderr
    assert _snapshot(copy) == before


@pytest.mark.parametrize(
    ("breakage", "reason"),
    [("missing-schema", "FileNotFoundError"), ("malformed-schema", "Expecting value"), ("syntax-error", "SyntaxError")],
)
def test_a_root_with_a_broken_package_or_schema_is_refused_before_the_first_write(tmp_path, breakage, reason):
    copy = _fresh_copy(tmp_path, "db")
    schema = copy / "templates" / "asis" / "phase.schema.json"
    if breakage == "missing-schema":
        schema.unlink()
    elif breakage == "malformed-schema":
        schema.write_bytes(b"not json\n")
    else:
        (copy / "scripts" / "sdlc_asis" / "phases.py").write_bytes(b"def broken(:\n")
    before = _snapshot(copy)
    out = _run(copy, "db")
    assert out.returncode == 2, out.stdout + out.stderr
    assert out.stderr.startswith("error:") and reason in out.stderr
    assert "Traceback" not in out.stderr
    assert _snapshot(copy) == before


# --- --plugin-root e inject che fallisce -------------------------------------------------------------------------


def test_plugin_root_supplies_the_stub_and_the_inject_script_and_receives_the_files(tmp_path):
    runner = _fresh_copy(tmp_path, "db", name="runner")
    target = _fresh_copy(tmp_path, "db", name="target")
    # i due alberi DIFFERISCONO: cosa esce dice quale dei due ha dato lo stub e lo script di inject
    stub = target / "templates" / "asis" / "skill-stub.md"
    stub.write_bytes(stub.read_bytes() + b"\nTARGET-STUB-MARKER\n")
    (target / "scripts" / "inject-asis-common.py").write_bytes(b"print('TARGET-INJECT-RAN')\n")
    runner_before = _snapshot(runner)
    out = _run(runner, "db", "--plugin-root", str(target))
    assert out.returncode == 0, out.stdout + out.stderr
    assert "TARGET-INJECT-RAN" in out.stdout
    assert "TARGET-STUB-MARKER" in _read(_artifacts(target, "db")["skill"])
    assert all(path.is_file() for path in _artifacts(target, "db").values())
    assert not any(path.exists() for path in _artifacts(runner, "db").values())
    assert _snapshot(runner) == runner_before


def test_plugin_root_supplies_the_package_and_the_schema_that_validate_the_contract(tmp_path):
    runner = _fresh_copy(tmp_path, "db", name="runner")
    target = _fresh_copy(tmp_path, "db", name="target")
    _require_zzz(target)  # solo il bersaglio: se il pacchetto fosse quello dell'esecutore il contratto passerebbe
    runner_before, target_before = _snapshot(runner), _snapshot(target)
    out = _run(runner, "db", "--plugin-root", str(target))
    assert out.returncode == 2, out.stdout + out.stderr
    assert out.stderr.startswith("error:") and "zzz" in out.stderr
    assert (_snapshot(runner), _snapshot(target)) == (runner_before, target_before)


def test_a_folder_that_is_not_a_plugin_root_is_a_usage_error(tmp_path):
    runner = _fresh_copy(tmp_path, "db")
    empty = tmp_path / "empty"
    empty.mkdir()
    out = _run(runner, "db", "--plugin-root", str(empty))
    assert out.returncode == 2, out.stdout + out.stderr
    assert out.stderr.startswith("error:")
    assert list(empty.iterdir()) == []


def test_a_failing_inject_is_reported_with_the_files_already_written(tmp_path):
    copy = _fresh_copy(tmp_path, "db")
    broken = copy / "skills" / "zz-without-anchor" / "SKILL.md"
    broken.parent.mkdir()
    broken.write_bytes(b"---\nname: zz-without-anchor\n---\n\n# no anchor heading here\n")
    out = _run(copy, "db")
    assert out.returncode == 1, out.stdout + out.stderr
    assert "ERRORE" in out.stdout  # l'uscita di inject passa
    err = out.stderr.replace("\\", "/")
    assert "inject-asis-common.py" in err
    for path in _artifacts(copy, "db").values():
        assert path.is_file()
        assert path.relative_to(copy).as_posix() in err


# --- il plugin vero resta com'e' -----------------------------------------------------------------------------------


def _real_listing() -> tuple[list[str], list[str], list[str]]:
    return (
        sorted(entry.name for entry in (PLUGIN_ROOT / "skills").iterdir()),
        sorted(path.name for path in (PLUGIN_ROOT / "templates" / "asis" / "phases").iterdir()),
        sorted(path.name for path in (PLUGIN_ROOT / "scripts" / "sdlc_asis").glob("cli_*.py")),
    )


REAL_LISTING_AT_COLLECTION = _real_listing()


def test_the_real_plugin_gains_no_skill_phase_or_cli_module():
    # il generatore gira solo su copie: dall'import di questo modulo a qui il plugin vero non e' cambiato
    assert _real_listing() == REAL_LISTING_AT_COLLECTION
