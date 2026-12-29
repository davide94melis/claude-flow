"""Golden della fase 0 sul codebase demo (Task 13 del piano 03, DP03-15; R03-81 .. R03-85).

`regen_golden_discovery.py` costruisce il demo in una cartella temporanea, toglie dal progetto il ledger, il manifest e
il landscape scritti a mano, e rigenera tutto con i comandi `discovery-*` veri dalle trascrizioni del demo piu' tre
ingressi inventati (`expected/golden/phase0-input/`). Le uscite stanno congelate in `expected/golden/phase0/`.

Le due asserzioni di bandiera: i 7 claim del demo tornano byte per byte (e le loro 9 evidenze stanno nel nuovo
`evidence.ndjson`), e il landscape generato e' uguale a quello scritto a mano. La corsa si lancia UNA volta per sessione
(fixture `discovery_of_specs`); `discovery` non entra in `REPLAYED_PHASES`: la sua prova di onesta' sta qui (R03-83).
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from ctx_helpers import DATASET, _load_example_module
from sdlc_asis.rules import _LandscapeLoader
from test_ctx_phase_outputs import CONTRACTS, declared_paths, missing_exits, written_files
from test_ctx_pilot_golden import REVIEW_HEADER, REVIEW_STATUSES, _first_difference, _read, _table_rows

GOLDEN = DATASET / "expected" / "golden"
REVIEW = GOLDEN / "REVIEW.md"
INPUT = GOLDEN / "phase0-input"
DEMO_ASIS = DATASET / "specs" / "as-is"
SCRIPT = DATASET / "regen_golden_discovery.py"
REGEN_HINT = "python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden_discovery.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

PHASE0 = "phase0/"
GOLDEN_FILES = (
    "phase0/claims.jsonl",
    "phase0/evidence.ndjson",
    "phase0/manifest.json",
    "phase0/decisions.md",
    "phase0/proposals.json",
    "phase0/discovery/landscape.yaml",
    "phase0/discovery/assessment.md",
    "phase0/discovery/assessment.en.md",
    "phase0/discovery/risks.md",
    "phase0/discovery/answers-P01.md",
    "phase0/discovery/sources/verbale-avvio-2019.md",
)
INPUT_FILES = ("answers-P01.filled.md", "items-golden.json", "verbale-avvio-2019.md")

# I file di `as-is/discovery/` che hanno un nome o una cartella variabili: non stanno in nessun contratto (R03-83).
VARIABLE = re.compile(
    r"^as-is/discovery/(interviews/|authorizations/|sources/|questionnaire-[A-Z][A-Z0-9]*\.md$|answers-[A-Z][A-Z0-9]*\.md$)"
)
INVENTED_EMAIL = "m.bruni@example.com"
INVENTED_PHONE = "0655501234"


# --- La corsa, una volta per sessione ------------------------------------------------------------------------


@pytest.fixture(scope="session")
def regen_discovery() -> ModuleType:
    """Il modulo `regen_golden_discovery.py` del dataset demo."""
    return _load_example_module("regen_golden_discovery")


@pytest.fixture(scope="session")
def discovery_of_specs(regen_discovery: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """La corsa di `run_discovery` in una cartella temporanea: restituisce `of-specs`, che resta in sola lettura."""
    return regen_discovery.run_discovery(tmp_path_factory.mktemp("discovery"))


def _raw_lines(path: Path) -> list[bytes]:
    data = path.read_bytes()
    assert b"\r" not in data, f"{path.name}: CR in a file of the demo or of the golden"
    return data.split(b"\n")[:-1] if data.endswith(b"\n") else data.split(b"\n")


def _landscape(path: Path) -> dict:
    """`landscape.yaml` riletto col loader della validazione (R15): le date restano stringhe."""
    return yaml.load(path.read_bytes().decode("utf-8"), Loader=_LandscapeLoader)  # noqa: S506 - a SafeLoader subclass


# --- Il golden e' quello di una corsa fresca -----------------------------------------------------------------


@pytest.mark.parametrize("rel", GOLDEN_FILES)
def test_fresh_run_matches_the_golden(discovery_of_specs, regen_discovery, rel):
    sources = regen_discovery.golden_sources(discovery_of_specs)
    assert rel in sources, f"regen_golden_discovery does not produce {rel}"
    golden_file = GOLDEN / rel
    assert golden_file.is_file(), f"missing golden file {rel}: run `{REGEN_HINT}`"
    golden, fresh = golden_file.read_bytes(), sources[rel].read_bytes()
    assert golden == fresh, (
        f"{rel} differs from a fresh run, first difference at {_first_difference(golden, fresh)}\n"
        f"If the change is intended, regenerate with `{REGEN_HINT}` and review the diff."
    )


def test_the_golden_holds_exactly_the_eleven_files(discovery_of_specs, regen_discovery):
    on_disk = {path.relative_to(GOLDEN).as_posix() for path in (GOLDEN / "phase0").rglob("*") if path.is_file()}
    assert on_disk == set(GOLDEN_FILES), f"run `{REGEN_HINT}`"
    assert set(regen_discovery.golden_sources(discovery_of_specs)) == set(GOLDEN_FILES)
    assert "phase0/egress-log.jsonl" not in on_disk, "the egress log carries the hour: it is not golden"


def test_the_inputs_are_the_three_files_of_the_brief():
    on_disk = {path.name for path in INPUT.rglob("*") if path.is_file()}
    assert on_disk == set(INPUT_FILES)


def test_golden_files_have_no_machine_specific_content():
    forbidden = (re.compile(r"[A-Za-z]:[\\/]"), re.compile(r"/Users/|/home/|/tmp/"))
    for rel in GOLDEN_FILES:
        text = _read(GOLDEN / rel)
        assert "\r" not in text, f"{rel}: CR in a golden file"
        assert text.endswith("\n"), f"{rel}: no final newline"
        for pattern in forbidden:
            assert not pattern.search(text), f"{rel}: machine path matching {pattern.pattern}"


def test_loading_the_script_leaves_no_bytecode_in_the_dataset(discovery_of_specs):
    leftovers = [path.relative_to(DATASET).as_posix() for path in DATASET.rglob("__pycache__")]
    assert leftovers == [], "the script loads build_demo and regen_golden by path without writing bytecode (R03-81)"


# --- Le due asserzioni di bandiera ------------------------------------------------------------------------------


@pytest.fixture(params=("golden", "fresh"))
def phase0_root(request, discovery_of_specs) -> Path:
    """Dove stanno `claims.jsonl`, `evidence.ndjson` e `discovery/landscape.yaml`: il golden e la corsa fresca."""
    return GOLDEN / "phase0" if request.param == "golden" else discovery_of_specs / "as-is"


def test_the_demo_claims_come_back_byte_for_byte(phase0_root):
    produced = _raw_lines(phase0_root / "claims.jsonl")
    demo_claims = _raw_lines(DEMO_ASIS / "claims.jsonl")
    assert len(demo_claims) == 7
    assert [line for line in produced if not json.loads(line)["id"].startswith("AS-PERIM-")] == demo_claims
    perimeter = [json.loads(line) for line in produced if json.loads(line)["id"].startswith("AS-PERIM-")]
    assert {claim["asset"]["id"] for claim in perimeter} == {
        "of-legacy", "OF_ORA", "IF_FATT_OUT", "JOB_EXPORT_FATTURE", "MAGAZZINO_AS400",
    }, "the form gives four assets and the interview the perimeter left out"
    evidence = set(_raw_lines(phase0_root / "evidence.ndjson"))
    missing = [line for line in _raw_lines(DEMO_ASIS / "evidence.ndjson") if line not in evidence]
    assert missing == [], "every fact of the hand-written ledger (the authorization and the out-of-scope line too) is back"


def test_generated_landscape_equals_the_hand_written_one(phase0_root):
    generated = _landscape(phase0_root / "discovery" / "landscape.yaml")
    hand_written = _landscape(DEMO_ASIS / "discovery" / "landscape.yaml")
    assert generated == hand_written
    assert hand_written["perimeter"]["discovery_mode"] == "interview"
    assert [repo["id"] for repo in generated["perimeter"]["repos"]] == ["of-legacy"]


# --- L'uscita onesta: ogni file scritto sta in un contratto (R03-83) ---------------------------------------------


def _stray_files(root: Path, contracts: dict[str, dict]) -> list[str]:
    """I file a percorso fisso sotto `as-is/` che nessun contratto nomina (`undeclared_files` esenta tutto `discovery/`)."""
    declared = declared_paths(contracts)
    return sorted(
        path
        for path in written_files(root)
        if path not in declared and not path.startswith("as-is/.work/") and not VARIABLE.match(path)
    )


def test_discovery_exit_is_honest(discovery_of_specs):
    assert missing_exits(discovery_of_specs, CONTRACTS["discovery"]) == [], "(b) every exit of the contract is written"
    assert _stray_files(discovery_of_specs, CONTRACTS) == [], "(a) every file of a fixed path is in a contract"


def test_a_file_missing_from_the_exit_list_is_seen(discovery_of_specs):
    """Prova negativa di (a): togliendo da `exit` un file che la corsa scrive, il controllo lo nomina."""
    altered = copy.deepcopy(CONTRACTS)
    altered["discovery"]["exit"].remove("as-is/discovery/risks.md")
    assert "as-is/discovery/risks.md" not in declared_paths(altered)
    assert _stray_files(discovery_of_specs, altered) == ["as-is/discovery/risks.md"]
    ledger = copy.deepcopy(CONTRACTS["discovery"])
    ledger["exit"].append("as-is/never-written.json")
    assert missing_exits(discovery_of_specs, ledger) == ["as-is/never-written.json"]


def test_the_generated_project_validates(discovery_of_specs):
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    launcher = DATASET.parents[1] / "scripts" / "sdlc-asis.py"
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(
            [sys.executable, str(launcher), "validate", str(discovery_of_specs)],
            capture_output=True, env=env, cwd=scratch, check=False,
        )
    assert result.returncode == 0, result.stdout.decode("utf-8") + result.stderr.decode("utf-8")
    assert result.stdout.decode("utf-8").startswith("OK")


# --- Il documento legacy stantio: i dati personali non escono ---------------------------------------------------


def test_the_stored_verbale_is_redacted():
    original = _read(INPUT / "verbale-avvio-2019.md")
    assert INVENTED_EMAIL in original and INVENTED_PHONE in original, "the input carries the invented contacts"
    stored = _read(GOLDEN / "phase0" / "discovery" / "sources" / "verbale-avvio-2019.md")
    assert "‹EMAIL#1›" in stored and "‹PHONE#1›" in stored
    assert INVENTED_EMAIL not in stored and INVENTED_PHONE not in stored


# --- REVIEW.md: le righe di phase0/ (R03-82) -------------------------------------------------------------------


def test_review_md_has_a_valid_row_per_phase0_file():
    text = _read(REVIEW)
    assert REVIEW_HEADER in text.split("\n")
    rows = _table_rows(text)
    at = [index for index, row in enumerate(rows) if row[0].startswith(PHASE0)]
    phase0 = [rows[index] for index in at]
    assert [row[0] for row in phase0] == sorted(GOLDEN_FILES), "one row per file of phase0/, sorted"
    # Not necessarily the last ones: the plans that come after append their rows at the end (contratti §9).
    assert at == list(range(at[0], at[0] + len(at))), "the rows of phase0/ are one contiguous block"
    assert all(len(row) == 5 for row in rows)
    for file, status, reviewer, date, _notes in phase0:
        assert (GOLDEN / file).is_file(), f"{file}: a row of REVIEW.md names a file that does not exist"
        assert status in REVIEW_STATUSES, f"{file}: status {status!r}"
        if status == "pending-human-review":
            assert reviewer == date == "", f"{file}: a pending row has no reviewer or date"
        else:
            assert reviewer and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date), f"{file}: reviewed without who/when"


def test_write_golden_leaves_the_committed_review_as_it_is(discovery_of_specs, regen_discovery, tmp_path):
    """Una rigenerazione sul golden vero non cambia `REVIEW.md`: ne' le righe di phase1/ e phase3/, ne' quelle registrate."""
    target = tmp_path / "golden"
    target.mkdir()
    (target / "REVIEW.md").write_bytes(REVIEW.read_bytes())

    regen_discovery.write_golden(discovery_of_specs, target)

    assert (target / "REVIEW.md").read_bytes() == REVIEW.read_bytes()
    written = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert written == set(GOLDEN_FILES) | {"REVIEW.md"}, "only phase0/ and REVIEW.md"
    for rel in GOLDEN_FILES:
        assert (target / rel).read_bytes() == (GOLDEN / rel).read_bytes(), rel


def test_write_golden_keeps_recorded_rows_drops_stale_ones_and_leaves_the_rest(discovery_of_specs, regen_discovery, tmp_path):
    target = tmp_path / "golden"
    other_rows = [
        "| phase1/inventory.jsonl | reviewed | Jane | 2026-12-22 | ok |",
        "| phase3/be/jobs.json | pending-human-review |  |  |  |",
        "| phase3-llm/compare-report.md | reviewed | Jane | 2026-12-22 | recall 4/6 \\| unlisted 3 |",
        "| notes/x.md | reviewed | Jane | 2026-12-22 | ok |",
    ]
    kept = "| phase0/decisions.md | reviewed | Jane | 2026-12-25 | read by hand |"
    stale = "| phase0/discovery/gone.md | reviewed | Jane | 2026-12-25 | no longer produced |"
    head = ["# Golden review", "", "Some intro.", "", REVIEW_HEADER, "| --- | --- | --- | --- | --- |"]
    (target / "phase0" / "discovery").mkdir(parents=True)
    (target / "phase0" / "discovery" / "gone.md").write_bytes(b"old\n")
    (target / "phase1").mkdir()
    (target / "phase1" / "inventory.jsonl").write_bytes(b"{}\n")
    (target / "REVIEW.md").write_bytes(("\n".join([*head, *other_rows, kept, stale]) + "\n").encode("utf-8"))

    regen_discovery.write_golden(discovery_of_specs, target)

    text = _read(target / "REVIEW.md")
    lines = text.split("\n")
    assert lines[: len(head) + len(other_rows)] == [*head, *other_rows], "the other rows stay identical and in order"
    phase0_rows = lines[len(head) + len(other_rows):-1]
    assert [row.split(" | ")[0].removeprefix("| ") for row in phase0_rows] == sorted(GOLDEN_FILES)
    assert kept in phase0_rows, "the recorded row of a file that is still produced is kept"
    assert phase0_rows.count("| phase0/claims.jsonl | pending-human-review |  |  |  |") == 1, "a new file starts pending"
    assert "gone.md" not in text, "the row of a file that is no longer produced goes"
    assert not (target / "phase0" / "discovery" / "gone.md").exists(), "and so does the file"
    assert (target / "phase1" / "inventory.jsonl").read_bytes() == b"{}\n", "phase1/ is not this script's"
    regen_discovery.write_golden(discovery_of_specs, target)
    assert _read(target / "REVIEW.md") == text, "a second regeneration changes nothing"


_REVIEW_HEAD = ["# Golden review", "", "Some intro.", "", REVIEW_HEADER, "| --- | --- | --- | --- | --- |"]
_DECISIONS_ROW = "| phase0/decisions.md | reviewed | Jane | 2026-12-25 | read by hand |"
_MANIFEST_ROW = "| phase0/manifest.json | reviewed | Jane | 2026-12-26 | ok |"
_STALE_ROW = "| phase0/discovery/gone.md | reviewed | Jane | 2026-12-25 | no longer produced |"


def _pending(file: str) -> str:
    return f"| {file} | pending-human-review |  |  |  |"


def _phase0_block(recorded: dict[str, str]) -> list[str]:
    """Le righe attese per phase0/: una per file, ordinate, con la riga registrata dove c'e'."""
    return [recorded.get(file) or _pending(file) for file in sorted(GOLDEN_FILES)]


def _write_review(target: Path, rows: list[str]) -> None:
    target.mkdir(parents=True, exist_ok=True)
    (target / "REVIEW.md").write_bytes(("\n".join([*_REVIEW_HEAD, *rows]) + "\n").encode("utf-8"))


def test_write_golden_leaves_phase0_rows_where_they_are_when_other_plans_appended_after_them(
    discovery_of_specs, regen_discovery, tmp_path
):
    """Gli altri piani aggiungono le loro righe in coda (contratti §9): il blocco di phase0/ non va in fondo."""
    target = tmp_path / "golden"
    before = [
        "| phase1/inventory.jsonl | reviewed | Jane | 2026-12-22 | ok |",
        "| phase3/be/jobs.json | pending-human-review |  |  |  |",
    ]
    after = [
        "| phase2/db/relations.yaml | pending-human-review |  |  |  |",
        "| phase6/capabilities.yaml | pending-human-review |  |  |  |",
        "| phase6/graph/nodes.csv | reviewed | Jane | 2026-12-27 | recall 4/6 \\| unlisted 3 |",
    ]
    old_block = [row for row in _phase0_block({"phase0/decisions.md": _DECISIONS_ROW}) if "claims.jsonl" not in row]
    old_block.insert(len(old_block) // 2, _STALE_ROW)  # una riga stantia in mezzo al blocco; claims.jsonl non c'e' ancora
    _write_review(target, [*before, *old_block, *after])

    regen_discovery.write_golden(discovery_of_specs, target)

    text = _read(target / "REVIEW.md")
    new_block = _phase0_block({"phase0/decisions.md": _DECISIONS_ROW})
    assert text == "\n".join([*_REVIEW_HEAD, *before, *new_block, *after]) + "\n", (
        "the block stays between the rows before and after it; the rows after it are identical and still after it; "
        "the recorded row is kept, the stale one goes, the new file starts pending"
    )
    regen_discovery.write_golden(discovery_of_specs, target)
    assert _read(target / "REVIEW.md") == text, "a second regeneration changes nothing"


def test_write_golden_gathers_scattered_phase0_rows_at_the_place_of_the_first_one(
    discovery_of_specs, regen_discovery, tmp_path
):
    target = tmp_path / "golden"
    first = "| phase1/inventory.jsonl | reviewed | Jane | 2026-12-22 | ok |"
    between = [
        "| phase2/db/relations.yaml | pending-human-review |  |  |  |",
        "| phase6/capabilities.yaml | pending-human-review |  |  |  |",
    ]
    last = "| notes/x.md | reviewed | Jane | 2026-12-22 | ok |"
    _write_review(target, [first, _DECISIONS_ROW, between[0], _STALE_ROW, between[1], _MANIFEST_ROW, last])

    regen_discovery.write_golden(discovery_of_specs, target)

    new_block = _phase0_block({"phase0/decisions.md": _DECISIONS_ROW, "phase0/manifest.json": _MANIFEST_ROW})
    assert _read(target / "REVIEW.md") == "\n".join([*_REVIEW_HEAD, first, *new_block, *between, last]) + "\n"


def test_write_golden_appends_phase0_rows_after_the_table_when_there_are_none(
    discovery_of_specs, regen_discovery, tmp_path
):
    target = tmp_path / "golden"
    rows = [
        "| phase1/inventory.jsonl | reviewed | Jane | 2026-12-22 | ok |",
        "| phase6/capabilities.yaml | pending-human-review |  |  |  |",
    ]
    _write_review(target, rows)

    regen_discovery.write_golden(discovery_of_specs, target)

    assert _read(target / "REVIEW.md") == "\n".join([*_REVIEW_HEAD, *rows, *_phase0_block({})]) + "\n"


def test_write_golden_starts_a_review_when_there_is_none(discovery_of_specs, regen_discovery, tmp_path):
    target = tmp_path / "golden"
    regen_discovery.write_golden(discovery_of_specs, target)
    rows = _table_rows(_read(target / "REVIEW.md"))
    assert [row[0] for row in rows] == sorted(GOLDEN_FILES)
    assert {row[1] for row in rows} == {"pending-human-review"}


# --- Lo script documentato, da riga di comando (R19) ---------------------------------------------------------------


def test_regen_golden_discovery_script_writes_only_phase0(discovery_of_specs, tmp_path):
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    target = tmp_path / "golden"
    target.mkdir()
    (target / "REVIEW.md").write_bytes(REVIEW.read_bytes())
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(target)], capture_output=True, env=env, cwd=scratch, check=False
        )
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout.decode("utf-8").startswith("golden written to")
    for rel in GOLDEN_FILES:
        assert (target / rel).read_bytes() == (GOLDEN / rel).read_bytes(), rel
    assert (target / "REVIEW.md").read_bytes() == REVIEW.read_bytes()
    assert {path.name for path in target.iterdir()} == {"phase0", "REVIEW.md"}


# --- Il README del demo ----------------------------------------------------------------------------------------


def test_the_demo_readme_lists_the_two_new_folders():
    rows = [line for line in _read(DATASET / "README.md").split("\n") if line.startswith("| `phase0")]
    assert [row.split("|")[1].strip() for row in rows] == ["`phase0/`", "`phase0-input/`"]
    assert "decisions.md" in rows[0] and "--by" in rows[0], "phase0/ says why decisions.md is golden here"
