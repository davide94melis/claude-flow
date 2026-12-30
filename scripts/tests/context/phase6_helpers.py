"""Helper condivisi dai test della fase 6 (`test_ctx_capabilities_*.py`, piano 04d).

Il progetto della fixture di sessione `post_phase3_project` non si scrive mai: ogni test che scrive lavora su una
copia (`copy_project`). `asis_checkouts_dir` e' `..`, quindi si copia la cartella che contiene `of-specs` e `of-legacy`.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ctx_helpers import DATASET, SCRIPTS, clean_env

LAUNCHER = SCRIPTS / "sdlc-asis.py"
MAP = "as-is/capability-map.csv"


def run_cli(*args: str | Path) -> subprocess.CompletedProcess:
    """Il launcher come e' documentato (niente `-I`), da una cartella temporanea, senza override PYTHON*."""
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run(
            [sys.executable, str(LAUNCHER), *map(str, args)],
            capture_output=True, env=clean_env(), cwd=scratch, check=False,
        )


def copy_project(of_specs: Path, dest: Path) -> Path:
    """Copia la cartella che contiene `of-specs` e `of-legacy` in `dest` e restituisce la copia di `of-specs`."""
    shutil.copytree(of_specs.parent, dest, dirs_exist_ok=True)
    return dest / of_specs.name


def built_copy(post_phase3: Path, dest: Path) -> Path:
    """Una copia di `post_phase3` dopo `capabilities-build`; `RuntimeError` con l'uscita se il comando fallisce."""
    root = copy_project(post_phase3, dest)
    done = run_cli("capabilities-build", root)
    if done.returncode != 0:
        raise RuntimeError(
            f"capabilities-build exited {done.returncode}: "
            f"{done.stdout.decode('utf-8', 'replace')}{done.stderr.decode('utf-8', 'replace')}"
        )
    return root


def map_rows(of_specs: Path) -> list[dict]:
    with (of_specs / MAP).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def capability_of(of_specs: Path, unit: str, level: int) -> str:
    """La capability di livello `level` (1-3) che contiene l'unita' `unit` (un nodo, per esempio `TBL:ORDINI`)."""
    rows = map_rows(of_specs)
    cap = next(r["capability"] for r in rows if r["member"] == unit and r["level"] == "3")
    while int(cap.split("-")[1][1:]) > level:
        cap = next(r["capability"] for r in rows if r["member"] == cap and r["member_kind"] == "capability")
    return cap


def code_line(path_in_repo: str, number: int) -> str:
    """La riga `number` (da 1) di un file sotto `examples/.../code/`, il contenuto del repo al pin."""
    text = (DATASET / "code" / path_in_repo).read_bytes().decode("utf-8").replace("\r\n", "\n")
    return text.split("\n")[number - 1]


def citation(path_in_repo: str, start: int, end: int | None = None) -> dict:
    """Una citazione valida sul codice del repo `of-legacy`: la `quote` e' la prima riga dello span, senza spazi ai bordi."""
    locator = f"L{start}" if end is None else f"L{start}-L{end}"
    return {
        "source_file": f"@of-legacy/{path_in_repo}", "locator": locator,
        "quote": code_line(path_in_repo, start).strip(),
    }


def synthetic_result(of_specs: Path, names: list[dict], verdicts: list[dict]) -> dict:
    """Un risultato del workflow dei nomi: aggiunge `tree` a ogni voce (l'albero che contiene la sua `capability`, letto da
    `args.json`; il primo albero se nessuno la contiene), e `partial`, `prompt_version` e `meta_run`."""
    args = json.loads((of_specs / "as-is/.work/capabilities/args.json").read_text("utf-8"))
    trees = {t["tree"]: {c["id"] for c in t["capabilities"]} for t in args["trees"]}

    def with_tree(entry: dict) -> dict:
        if "tree" in entry:
            return dict(entry)
        tree = next((name for name, caps in trees.items() if entry.get("capability") in caps), next(iter(trees)))
        return {"tree": tree, **entry}

    return {
        "partial": True, "prompt_version": args["prompt_version"],
        "names": [with_tree(e) for e in names], "verdicts": [with_tree(e) for e in verdicts],
        "meta_run": {"trees": len(trees), "failed": [], "named": len(names), "output_tokens": 1234},
    }
