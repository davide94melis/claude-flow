"""Golden deterministico delle fasi 1 e 3 sul codebase demo (Task 16, DP21).

Le uscite deterministiche di `scan` (fase 1) e `backend-extract` (fase 3) sul demo si
confrontano byte per byte con `expected/golden/`; le trappole semantiche di
`expected/traps.yaml` (T-DISC-01/02, T-BE-02, T-BE-07, T-BAT-01, T-BE-09) si verificano sulle
uscite fresche. La sequenza e' quella di `regen_golden.py`, lanciata una volta per sessione dalla
fixture `pilot_run` (conftest): ogni comando e' un sottoprocesso del launcher, senza `-i`, da una
cwd temporanea e senza `PYTHON*` nell'ambiente (R19).
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from ctx_helpers import DATASET, SCRIPTS

LAUNCHER = SCRIPTS / "sdlc-asis.py"
GOLDEN = DATASET / "expected" / "golden"
REVIEW = GOLDEN / "REVIEW.md"
PIN = "11c42e5c51b73770ab26d39bc08ffcb94642c618"
REGEN_HINT = "python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py"
_REMOVED_ENV = ("PYTHONPATH", "PYTHONIOENCODING", "PYTHONUTF8")

# Il golden: tutto cio' che e' deterministico (nessun path di macchina, nessuna data di esecuzione).
PHASE1_FILES = (
    "phase1/inventory.jsonl",
    "phase1/graph/layers/scan.nodes.csv",
    "phase1/graph/layers/scan.edges.csv",
    f"phase1/scan/of-legacy/{PIN}-1.0.tsv",
    "phase1/slice-plan.md",
    "phase1/proposals.json",
)
PHASE3_FILES = (
    "phase3/be/symbols.jsonl",
    "phase3/be/tx-boundaries.json",
    "phase3/be/jobs.json",
    "phase3/be/dead-code-candidates.csv",
    "phase3/be/extraction-report.json",
    "phase3/graph/layers/backend.nodes.csv",
    "phase3/graph/layers/backend.edges.csv",
    "phase3/graph/nodes.csv",
    "phase3/graph/edges.csv",
)
GOLDEN_FILES = PHASE1_FILES + PHASE3_FILES

REVIEW_HEADER = "| File | Status | Reviewer | Date | Notes |"
REVIEW_STATUSES = ("pending-human-review", "reviewed")
# Il golden deterministico sta sotto queste due cartelle. Il resto di `golden/` (per esempio `phase3-llm/`, l'insieme
# candidato del pilota con il modello) non si rigenera e non si confronta byte per byte.
GENERATED_PREFIXES = ("phase1/", "phase3/")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")

FATTURAZIONE = "of-legacy:it.demo.of.fatturazione"
ORDINI = "of-legacy:it.demo.of.ordini"
EMETTI_FATTURA = "M:it.demo.of.fatturazione.InvoiceService#emettiFattura/3"
JOB_MAIN = "M:it.demo.of.batch.EsportaFattureJob#main/1"
LEGACY_FORMATTER = "T:it.demo.of.export.formatters.LegacyCsvFormatter"


def _run_cli(*args: str | Path) -> subprocess.CompletedProcess:
    """Il launcher come e' documentato (niente `-I`), da una cartella temporanea, senza override PYTHON*."""
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)], capture_output=True, env=env, cwd=scratch, check=False
        )


def _asis(of_specs: Path) -> Path:
    return of_specs / "as-is"


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _csv_rows(path: Path, delimiter: str = ",") -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in _read(path).split("\n") if line]


def _first_difference(golden: bytes, fresh: bytes) -> str:
    golden_lines = golden.decode("utf-8").split("\n")
    fresh_lines = fresh.decode("utf-8").split("\n")
    for number, (left, right) in enumerate(zip(golden_lines, fresh_lines), start=1):
        if left != right:
            return f"line {number}\n  golden: {left[:200]}\n  fresh:  {right[:200]}"
    return f"one file is a prefix of the other ({len(golden_lines)} golden lines, {len(fresh_lines)} fresh lines)"


def _table_rows(section: str) -> list[list[str]]:
    """Le righe dati della prima tabella Markdown di `section`, a celle ripulite."""
    lines = [line for line in section.split("\n") if line.startswith("|")]
    return [[cell.strip() for cell in _UNESCAPED_PIPE.split(line.strip().strip("|"))] for line in lines[2:]]


# --- Il golden e' quello di una corsa fresca -------------------------------------------------


@pytest.mark.parametrize("rel", GOLDEN_FILES)
def test_golden_matches_a_fresh_run(pilot_run, regen_golden, rel):
    out_dir, of_specs = pilot_run
    sources = regen_golden.golden_sources(out_dir, of_specs)
    assert rel in sources, f"regen_golden does not produce {rel}"
    golden_file = GOLDEN / rel
    assert golden_file.is_file(), f"missing golden file {rel}: run `{REGEN_HINT}`"
    golden, fresh = golden_file.read_bytes(), sources[rel].read_bytes()
    assert golden == fresh, (
        f"{rel} differs from a fresh run, first difference at {_first_difference(golden, fresh)}\n"
        f"If the change is intended, regenerate with `{REGEN_HINT}` and review the diff."
    )


def test_golden_folder_holds_exactly_the_listed_files(regen_golden):
    on_disk = {path.relative_to(GOLDEN).as_posix() for path in GOLDEN.rglob("*") if path.is_file()}
    generated = {rel for rel in on_disk if rel.startswith(GENERATED_PREFIXES)}
    assert generated == set(GOLDEN_FILES), f"run `{REGEN_HINT}`"
    assert "REVIEW.md" in on_disk


def test_regen_golden_produces_exactly_the_listed_files(pilot_run, regen_golden):
    out_dir, of_specs = pilot_run
    assert set(regen_golden.golden_sources(out_dir, of_specs)) == set(GOLDEN_FILES)


def test_golden_files_have_no_machine_specific_content():
    forbidden = (re.compile(r"[A-Za-z]:[\\/]"), re.compile(r"/Users/|/home/|/tmp/"))
    for rel in GOLDEN_FILES:
        text = _read(GOLDEN / rel)
        assert "\r" not in text, f"{rel}: CR in a golden file"
        assert text.endswith("\n"), f"{rel}: no final newline"
        for pattern in forbidden:
            assert not pattern.search(text), f"{rel}: machine path matching {pattern.pattern}"


def test_write_golden_copies_the_sources_and_the_review_table(pilot_run, regen_golden, tmp_path):
    out_dir, of_specs = pilot_run
    target = tmp_path / "golden"
    regen_golden.write_golden(out_dir, of_specs, target)
    written = {path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()}
    assert written == set(GOLDEN_FILES) | {"REVIEW.md"}
    for rel, source in regen_golden.golden_sources(out_dir, of_specs).items():
        assert (target / rel).read_bytes() == source.read_bytes(), rel


def test_write_golden_keeps_a_recorded_review_and_drops_stale_generated_files(pilot_run, regen_golden, tmp_path):
    out_dir, of_specs = pilot_run
    target = tmp_path / "golden"
    regen_golden.write_golden(out_dir, of_specs, target)
    review = target / "REVIEW.md"
    first = "phase3/be/jobs.json"
    edited = _read(review).replace(
        f"| {first} | pending-human-review |  |  |  |", f"| {first} | reviewed | Jane | 2026-12-22 | ok |"
    )
    assert edited != _read(review)
    review.write_bytes((edited + "| phase3/be/stale.txt | reviewed | X | 2026-12-22 | gone |\n").encode("utf-8"))
    (target / "phase1" / "stale.txt").write_text("x", encoding="utf-8")
    regen_golden.write_golden(out_dir, of_specs, target)
    text = _read(review)
    assert f"| {first} | reviewed | Jane | 2026-12-22 | ok |" in text
    assert "stale" not in text
    assert not (target / "phase1" / "stale.txt").exists()


def test_write_golden_keeps_what_lives_outside_phase1_and_phase3(pilot_run, regen_golden, tmp_path):
    out_dir, of_specs = pilot_run
    target = tmp_path / "golden"
    regen_golden.write_golden(out_dir, of_specs, target)
    # `phase3-llm/` starts with `phase3` but it is not `phase3/`: the pilot with the model lives there.
    candidate = target / "phase3-llm" / "rules.candidate.jsonl"
    candidate.parent.mkdir()
    candidate.write_bytes(b'{"id": "OF-ORD-001"}\n')
    other = target / "notes" / "x.md"
    other.parent.mkdir()
    other.write_bytes(b"x\n")
    row = r"| phase3-llm/rules.candidate.jsonl | pending-human-review |  |  | recall 4/6 \| unlisted 3 |"
    other_row = "| notes/x.md | reviewed | Jane | 2026-12-22 | ok |"
    review = target / "REVIEW.md"
    review.write_bytes((_read(review) + row + "\n" + other_row + "\n").encode("utf-8"))

    regen_golden.write_golden(out_dir, of_specs, target)

    assert candidate.read_bytes() == b'{"id": "OF-ORD-001"}\n'
    assert other.read_bytes() == b"x\n"
    text = _read(review)
    assert row in text.split("\n") and other_row in text.split("\n")
    files = [cells[0] for cells in _table_rows(text)]
    assert files[: len(GOLDEN_FILES)] == sorted(GOLDEN_FILES), "the regenerated rows come first, sorted"
    assert files[len(GOLDEN_FILES):] == ["phase3-llm/rules.candidate.jsonl", "notes/x.md"], "the others keep their order"
    regen_golden.write_golden(out_dir, of_specs, target)
    assert _read(review) == text, "a second regeneration changes nothing"


def test_read_review_skips_a_line_with_no_file_cell(regen_golden, tmp_path):
    review = tmp_path / "REVIEW.md"
    review.write_bytes(
        (
            "| File | Status | Reviewer | Date | Notes |\n"
            "| --- | --- | --- | --- | --- |\n"
            "| a/real.txt | reviewed | Jane | 2026-12-22 | ok |\n"
            "|\n"
            "| | pending-human-review | | | orphan |\n"
            "|  |  |  |  |  |\n"
        ).encode("utf-8")
    )

    recorded = regen_golden._read_review(review)

    assert list(recorded) == ["a/real.txt"], "a stray pipe line must not become a phantom row"
    assert "|  |" not in regen_golden._review_text([], recorded).split("| --- | --- | --- | --- | --- |")[1]


def test_read_review_keeps_a_row_whose_notes_contain_pipes(regen_golden, tmp_path):
    review = tmp_path / "REVIEW.md"
    review.write_bytes(
        (
            "| File | Status | Reviewer | Date | Notes |\n"
            "| --- | --- | --- | --- | --- |\n"
            r"| a/escaped.txt | reviewed | Jane | 2026-12-22 | one \| two |" "\n"
            "| a/loose.txt | reviewed | Jane | 2026-12-22 | one | two | three |\n"
            "| a/short.txt | pending-human-review |\n"
        ).encode("utf-8")
    )

    recorded = regen_golden._read_review(review)

    assert set(recorded) == {"a/escaped.txt", "a/loose.txt", "a/short.txt"}, "the header and the rule row are not rows"
    assert recorded["a/escaped.txt"] == ["a/escaped.txt", "reviewed", "Jane", "2026-12-22", r"one \| two"]
    assert recorded["a/loose.txt"] == ["a/loose.txt", "reviewed", "Jane", "2026-12-22", r"one \| two \| three"]
    assert recorded["a/short.txt"] == ["a/short.txt", "pending-human-review", "", "", ""]
    text = regen_golden._review_text(["phase1/new.txt"], recorded)
    assert r"| a/loose.txt | reviewed | Jane | 2026-12-22 | one \| two \| three |" in text.split("\n")
    assert [cells[0] for cells in _table_rows(text)] == ["phase1/new.txt", "a/escaped.txt", "a/loose.txt", "a/short.txt"]


# --- REVIEW.md: lo stato della revisione umana (DP21) ------------------------------------------


def test_review_md_has_one_pending_row_per_golden_file():
    text = _read(REVIEW)
    assert REVIEW_HEADER in text.split("\n")
    rows = _table_rows(text)
    assert {row[0] for row in rows if row[0].startswith(GENERATED_PREFIXES)} == set(GOLDEN_FILES), (
        "REVIEW.md rows of phase1/ and phase3/ must be the golden files"
    )
    assert all(len(row) == 5 for row in rows)
    assert all((GOLDEN / row[0]).is_file() for row in rows), "every REVIEW.md row names a file of the golden folder"
    for file, status, reviewer, date, _notes in rows:
        assert status in REVIEW_STATUSES, f"{file}: status {status!r}"
        if status == "pending-human-review":
            assert reviewer == date == "", f"{file}: a pending row has no reviewer or date"
        else:
            assert reviewer and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date), f"{file}: reviewed without who/when"


# --- Fase 1: churn e divergenza (T-DISC-01, T-DISC-02) -------------------------------------------


def test_churn_hot_spot_is_fatturazione(pilot_run):
    _out, of_specs = pilot_run
    rows = _csv_rows(_asis(of_specs) / "scan" / "of-legacy" / f"{PIN}-1.0.tsv", "\t")
    churn = {row["module"]: int(row["churn_90d"]) for row in rows}
    assert churn["it.demo.of.fatturazione"] == 40
    assert churn["it.demo.of.ordini"] == 3
    assert max(churn, key=churn.get) == "it.demo.of.fatturazione"
    assert sorted(churn.values())[-2] < 40, "fatturazione is the only hot spot"


def test_discovery_traps_t_disc_01_02(pilot_run, regen_golden):
    out_dir, of_specs = pilot_run
    proposals = json.loads(_read(regen_golden.golden_sources(out_dir, of_specs)["phase1/proposals.json"]))
    verdicts = {item["id"]: item["claim"] for item in proposals["proposals"]}
    assert set(verdicts) == {"AS-ARCH-001", "AS-ARCH-002"}
    assert verdicts["AS-ARCH-001"]["status"] == "refuted"
    assert verdicts["AS-ARCH-001"]["refuted_by"], "a refutation cites the facts of the metric rows"
    assert "40 commits" in verdicts["AS-ARCH-001"]["refutation"] and "= 3 commits" in verdicts["AS-ARCH-001"]["refutation"]
    assert verdicts["AS-ARCH-002"]["status"] == "confirmed"
    confirmed = next(item for item in proposals["proposals"] if item["id"] == "AS-ARCH-002")
    assert {fact["fact_id"] for fact in confirmed["facts"]} <= set(verdicts["AS-ARCH-002"]["evidence"]), (
        "the churn fact joins the evidence of the confirmed claim"
    )
    # dopo `apply` il ledger porta i due verdetti all'ultima revisione
    last = {}
    for claim in _jsonl(_asis(of_specs) / "claims.jsonl"):
        last[claim["id"]] = claim
    assert last["AS-ARCH-001"]["status"] == "refuted"
    assert last["AS-ARCH-002"]["status"] == "confirmed"


def test_ordini_moves_up_in_ranking_b(pilot_run):
    _out, of_specs = pilot_run
    text = _read(_asis(of_specs) / "slice-plan.md")
    section = text.split("## Ranking B", 1)[1].split("\n## ", 1)[0]
    rows = {row[1]: row for row in _table_rows(section)}
    rank_b, _slice, _criticality, _score, rank_a, delta = rows[ORDINI]
    assert int(delta) > 0, f"ordini delta rank {delta}"
    assert int(rank_b) < int(rank_a)
    assert int(rows[FATTURAZIONE][0]) == 1


# --- Fase 3: riflessione, transazione, schedulazione (T-BE-02, T-BE-07, T-BAT-01) ----------------


def test_reflection_trap_t_be_02(pilot_run):
    _out, of_specs = pilot_run
    asis = _asis(of_specs)
    rows = _csv_rows(asis / "be" / "dead-code-candidates.csv")
    assert [row["symbol"] for row in rows] == [LEGACY_FORMATTER], "LegacyCsvFormatter is the only candidate"
    row = rows[0]
    assert row["reflection_risk"] == "high"
    assert row["static_referrers"] == ""
    assert row["statically_reachable_from"] == JOB_MAIN
    assert "ExportService.java" in row["reflection_evidence"] and "application.properties" in row["reflection_evidence"]
    # l'unico arco che lo raggiunge e' debole (riflessione, 0.5) e parte dal punto di Class.forName
    edges = _csv_rows(asis / "graph" / "edges.csv")
    own = f"M:{LEGACY_FORMATTER[2:]}#"  # its own methods call each other: not a way in
    reaching = [
        edge for edge in edges if edge["rel"] == "CALLS" and edge["dst"].startswith(own) and not edge["src"].startswith(own)
    ]
    assert [(edge["src"], edge["dst"], edge["confidence"]) for edge in reaching] == [
        ("M:it.demo.of.export.ExportService#caricaFormatter/1", f"{own}<init>/0", "0.5")
    ], "the only way in is the 0.5 reflection edge from the Class.forName site to the constructor"


def test_transaction_trap_t_be_07(pilot_run):
    _out, of_specs = pilot_run
    rows = json.loads(_read(_asis(of_specs) / "be" / "tx-boundaries.json"))
    boundary = next(row for row in rows if row["method"] == EMETTI_FATTURA)
    assert {"FATTURE", "RIGHE_FATTURA", "ORDINI"} <= set(boundary["writes"])
    assert boundary["calls"] == ["PKG_FATTURAZIONE.CALCOLA_SCONTO"]
    assert boundary["single_transaction"] is True
    assert len(boundary["commit_lines"]) == 1, "one commit"
    assert boundary["rollback_lines"], "rollback in the catch"
    assert boundary["nested_boundaries"] == []


def test_schedule_trap_t_bat_01(pilot_run):
    _out, of_specs = pilot_run
    asis = _asis(of_specs)
    jobs = json.loads(_read(asis / "be" / "jobs.json"))
    job = next(item for item in jobs["jobs"] if item["id"] == "JOB:cron:run-export.sh")
    assert job["schedule"] == "0 23 * * 1-5"
    assert job["command"] == "/opt/of/batch/run-export.sh"
    assert job["launches"] == ["it.demo.of.batch.EsportaFattureJob"]
    entry = next(item for item in jobs["entry_points"] if item["type"] == "it.demo.of.batch.EsportaFattureJob")
    assert entry["method"] == JOB_MAIN and entry["launched_by"] == ["JOB:cron:run-export.sh"]
    nodes = {row["id"]: row for row in _csv_rows(asis / "graph" / "nodes.csv")}
    assert nodes["JOB:cron:run-export.sh"]["kind"] == "job"


# --- Il grafo e il progetto ----------------------------------------------------------------------


def test_graph_is_complete(pilot_run):
    from sdlc_asis.graph import dangling_targets, read_layer

    _out, of_specs = pilot_run
    asis = _asis(of_specs)
    nodes, edges = [], []
    for layer in ("scan", "backend"):
        layer_nodes, layer_edges = read_layer(asis, layer)
        nodes += layer_nodes
        edges += layer_edges
    assert dangling_targets(nodes, edges) == []
    rendered_ids = {row["id"] for row in _csv_rows(asis / "graph" / "nodes.csv")}
    symbols = _jsonl(asis / "be" / "symbols.jsonl")
    assert {symbol["id"] for symbol in symbols} <= rendered_ids, "every symbol has a node"
    rendered_edges = _csv_rows(asis / "graph" / "edges.csv")
    assert {end for edge in rendered_edges for end in (edge["src"], edge["dst"])} <= rendered_ids


def test_pilot_project_validates(pilot_run):
    _out, of_specs = pilot_run
    result = _run_cli("validate", of_specs)
    assert result.returncode == 0, result.stdout.decode("utf-8") + result.stderr.decode("utf-8")
    assert result.stdout.decode("utf-8").startswith("OK")


# --- Egress: la copia nascosta di T-BE-09 non esce (T-BE-09) -------------------------------------


def test_demo_common_payload_redacts_hidden_bcc(pilot_run):
    _out, of_specs = pilot_run
    source = DATASET / "code" / "be" / "src" / "main" / "java" / "it" / "demo" / "of" / "common" / "NotificationService.java"
    email = re.search(r'COPIA_NASCOSTA\s*=\s*"([^"]+@[^"]+)"', _read(source)).group(1)
    result = _run_cli("backend-prepare", of_specs, "--slices", "of-legacy:it.demo.of.common")
    assert result.returncode == 0, result.stderr.decode("utf-8")
    work = _asis(of_specs) / ".work" / "backend"
    suffix = hashlib.sha256(b"of-legacy:it.demo.of.common").hexdigest()[:8]  # the file name carries a hash of the slice id
    payload = _read(work / f"of-legacy_it.demo.of.common-{suffix}.payload.md")
    assert email not in payload
    assert "‹EMAIL#1›" in payload
    assert "Bcc:" in payload, "the redaction keeps the line, only the value goes"
    assert email not in _read(work / "args.json")


# --- Lo script documentato, da riga di comando (R19) ---------------------------------------------


def test_regen_golden_script_writes_the_golden_layout(regen_golden, tmp_path):
    env = {key: value for key, value in os.environ.items() if key not in _REMOVED_ENV}
    target = tmp_path / "golden"
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(
            [sys.executable, str(DATASET / "regen_golden.py"), str(target)],
            capture_output=True,
            env=env,
            cwd=scratch,
            check=False,
        )
    assert result.returncode == 0, result.stderr.decode("utf-8")
    for rel in GOLDEN_FILES:
        assert (target / rel).read_bytes() == (GOLDEN / rel).read_bytes(), rel
    assert (target / "REVIEW.md").is_file()
