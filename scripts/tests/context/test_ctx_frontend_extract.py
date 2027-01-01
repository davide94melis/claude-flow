"""`frontend-extract` sul demo reale «dopo la fase 3» (Task 5 del piano 04b).

La fixture di modulo `extracted4` e' la copia di `post_phase3_project` dopo il comando: dopo l'estrazione e' di sola
lettura. Ogni test che scrive, tocca un file o asserisce l'assenza di un file lavora su `copy_project(...)`.
I numeri del demo (schermate, funzioni, archi) sono fissati qui in breve; i casi della navigazione e delle costanti
della trappola T-FE-01 li prova il Task 6.
"""
from __future__ import annotations

import csv
import io
import json
import xml.etree.ElementTree as ET

import pytest

from phase4_helpers import (
    FIELDS, FRONTIER, GRAPHML, WRITTEN, as_is_snapshot, copy_project, extracted_copy, field_rows, navigation, report,
    run_cli, screens, text_of, validation,
)
from sdlc_asis.graph import dangling_targets, read_layer
from test_ctx_phase_outputs import CONTRACTS, missing_exits, undeclared_files

_NOT_COMPARED = ("as-is/decisions.md", "as-is/egress-log.jsonl", "as-is/cost-log.jsonl")


@pytest.fixture(scope="module")
def extracted4(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("extracted4"))


@pytest.fixture(scope="module")
def extract_output(post_phase3_project, tmp_path_factory):
    """Una copia a parte, per guardare l'uscita del comando (stdout e stderr) senza toccare `extracted4`."""
    root = copy_project(post_phase3_project, tmp_path_factory.mktemp("extract_output"))
    return root, run_cli("frontend-extract", root)


def test_extract_writes_the_layer_the_files_and_the_report(extract_output):
    root, done = extract_output
    assert done.returncode == 0, done.stderr.decode("utf-8")
    lines = done.stdout.decode("utf-8").splitlines()
    assert lines[: len(WRITTEN)] == [f"wrote {path}" for path in WRITTEN]
    assert len(lines) == len(WRITTEN) + 1
    assert lines[-1].startswith("frontend: 5 screens, 27 functions; 11 NAVIGATES, 0 CONSUMES;")
    assert "Traceback" not in done.stderr.decode("utf-8")
    for path in WRITTEN:
        assert (root / path).is_file(), path
    # the layer: 5 screens and 27 functions, 11 NAVIGATES and nothing else, an empty frontier
    nodes, edges = read_layer(root / "as-is", "frontend")
    assert sorted((node.kind for node in nodes)) == ["method"] * 27 + ["screen"] * 5
    assert {edge.rel for edge in edges} == {"NAVIGATES"} and len(edges) == 11
    assert all(node.repo == "of-legacy" and node.path.startswith("fe/webapp/") for node in nodes)
    assert text_of(root / FRONTIER) == "node,reason,evidence\n"
    # the files of as-is/fe/
    assert [screen["path"] for screen in screens(root)["screens"]] == [
        "fe/webapp/clienti-admin.jsp", "fe/webapp/fatture.jsp", "fe/webapp/menu.jsp",
        "fe/webapp/ordine-dettaglio.jsp", "fe/webapp/ordini.jsp",
    ]
    assert all(screen["states"] == [] and screen["read_error"] is None for screen in screens(root)["screens"])
    assert len(navigation(root)["edges"]) == 11 and len(navigation(root)["screens"]) == 5
    assert len(ET.fromstring((root / GRAPHML).read_bytes()).findall(".//{*}edge")) == 11
    rows = field_rows(root)
    assert rows and list(rows[0]) == ["screen", "form", "field", "type", "required", "maxlength", "pattern", "line"]
    assert any(row["field"] == "art_*" for row in rows)  # a name with a JSP expression is a pattern
    assert {entry["handler"]["name"] for entry in validation(root)["forms"]} >= {"controllaOrdine", "controllaCliente"}
    done_report = report(root)
    assert done_report["files"] == {"javascript": 2, "jsp": 5}
    assert (done_report["screens"], done_report["functions"], done_report["navigates"], done_report["consumes"]) == (
        5, 27, 11, 0,
    )
    assert done_report["edges"] == len(edges) == 11
    assert done_report["self_links"] == 9 and done_report["unresolved_calls"] == 0
    assert done_report["unresolved_handlers"] == 0  # the six forms with an `onsubmit` find their function
    assert done_report["not_produced"] == ["as-is/fe/aria/", "as-is/fe/tokens.json"]
    assert done_report["runtime_layer"] == "not run: static analysis only"
    # nothing from the runtime half of the spec
    assert not (root / "as-is/fe/aria").exists() and not (root / "as-is/fe/tokens.json").exists()


def test_extract_prints_no_warning_when_every_layer_is_there(extract_output):
    _root, done = extract_output
    assert done.returncode == 0, done.stderr.decode("utf-8")
    assert "layer of the graph is missing" not in done.stderr.decode("utf-8")


def test_extract_is_byte_stable(post_phase3_project, extracted4, tmp_path):
    again = copy_project(extracted4, tmp_path / "again")  # a second run over the first one
    done = run_cli("frontend-extract", again)
    assert done.returncode == 0, done.stderr.decode("utf-8")
    fresh = extracted_copy(post_phase3_project, tmp_path / "fresh")  # and a run over a project that never had one
    for root in (again, fresh):
        for path in (*WRITTEN, "as-is/manifest.json"):
            assert (root / path).read_bytes() == (extracted4 / path).read_bytes(), path
    first, second = as_is_snapshot(extracted4), as_is_snapshot(again)
    assert set(first) == set(second)
    for rel, data in first.items():
        if rel not in _NOT_COMPARED:
            assert second[rel] == data, rel


def test_extract_leaves_the_other_layers_and_the_ledger_alone(post_phase3_project, extracted4):
    for rel in (
        "as-is/graph/layers/scan.nodes.csv", "as-is/graph/layers/scan.edges.csv",
        "as-is/graph/layers/backend.nodes.csv", "as-is/graph/layers/backend.edges.csv",
        "as-is/claims.jsonl", "as-is/evidence.ndjson", "as-is/inventory.jsonl", "as-is/be/symbols.jsonl",
        "as-is/decisions.md", "as-is/egress-log.jsonl", "as-is/cost-log.jsonl",
    ):
        assert (extracted4 / rel).read_bytes() == (post_phase3_project / rel).read_bytes(), rel


def test_the_layer_has_no_dangling_target_and_a_screen_has_the_loc_of_its_file(extracted4):
    nodes, edges = [], []
    for layer in ("scan", "backend", "frontend"):
        layer_nodes, layer_edges = read_layer(extracted4 / "as-is", layer)
        nodes += layer_nodes
        edges += layer_edges
    assert dangling_targets(nodes, edges) == []
    loc_of_file = {node.id: node.loc for node in nodes if node.kind == "file"}
    screens_found = [node for node in nodes if node.kind == "screen"]
    assert len(screens_found) == 5
    for node in screens_found:
        assert node.id == f"SC:@{node.repo}/{node.path}" and node.line == 1
        assert node.loc == loc_of_file[f"F:@{node.repo}/{node.path}"], node.id


def test_the_merged_graph_holds_the_layer_and_the_manifest_the_engine(extracted4):
    asis = extracted4 / "as-is"
    layer_nodes, layer_edges = read_layer(asis, "frontend")
    with (asis / "graph/nodes.csv").open(encoding="utf-8", newline="") as handle:
        merged_nodes = {row["id"]: row for row in csv.DictReader(handle)}
    with (asis / "graph/edges.csv").open(encoding="utf-8", newline="") as handle:
        merged_edges = list(csv.DictReader(handle))
    assert sum(1 for id_ in merged_nodes if id_.startswith("SC:@")) == 5
    assert sum(1 for id_ in merged_nodes if id_.startswith("M:@")) == 27
    assert {node.id for node in layer_nodes} <= set(merged_nodes)
    assert all(merged_nodes[node.id]["kind"] == node.kind and merged_nodes[node.id]["path"] == node.path for node in layer_nodes)
    navigates = [row for row in merged_edges if row["rel"] == "NAVIGATES"]
    assert sorted((row["src"], row["dst"], row["evidence"]) for row in navigates) == sorted(
        (edge.src, edge.dst, edge.evidence) for edge in layer_edges
    )
    assert len(navigates) == 11
    assert any(row["id"].startswith("T:") for row in merged_nodes.values())  # the layers of the earlier phases stay
    manifest = json.loads((asis / "manifest.json").read_bytes().decode("utf-8"))
    assert manifest["extractor_versions"]["frontend-static"] == "1.0"


def test_extract_records_the_engine_in_the_manifest_with_one_refresh(post_phase3_project, tmp_path, monkeypatch):
    from sdlc_asis import fe_outputs

    root = copy_project(post_phase3_project, tmp_path / "once")
    real = fe_outputs.refresh_manifest
    calls: list[dict] = []

    def counting(project_root, **kwargs):
        calls.append(kwargs)
        return real(project_root, **kwargs)

    monkeypatch.setattr(fe_outputs, "refresh_manifest", counting)
    run = fe_outputs.extract(root, checkouts_dir=root.parent)
    assert len(calls) == 1 and calls[0]["extractor_versions"] == {"frontend-static": "1.0"}
    assert run.written == list(WRITTEN)
    manifest = json.loads((root / "as-is/manifest.json").read_bytes().decode("utf-8"))
    assert manifest["extractor_versions"]["frontend-static"] == "1.0"
    assert manifest["extractor_versions"]["regex"] == "1.0"  # what the earlier phases wrote stays


def test_extract_without_the_scan_layer_exits_2_and_writes_nothing(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "noscan")
    layers = root / "as-is/graph/layers"
    (layers / "scan.nodes.csv").unlink()
    (layers / "scan.edges.csv").unlink()
    before = as_is_snapshot(root)
    done = run_cli("frontend-extract", root)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 2, err
    assert "the scan layer of the graph is missing: run `scan` first" in err and "Traceback" not in err
    assert as_is_snapshot(root) == before


def test_extract_without_the_backend_layer_warns(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "nobe")
    layers = root / "as-is/graph/layers"
    (layers / "backend.nodes.csv").unlink()
    (layers / "backend.edges.csv").unlink()
    done = run_cli("frontend-extract", root)
    assert done.returncode == 0, done.stderr.decode("utf-8")
    err = done.stderr.decode("utf-8")
    assert "warning: the backend layer of the graph is missing: every call of the client goes to the frontier" in err
    assert "`backend-extract`" in err
    assert (root / "as-is/graph/layers/frontend.nodes.csv").is_file()
    assert report(root)["consumes"] == 0


@pytest.mark.parametrize("rel, damage", [
    ("as-is/graph/layers/backend.edges.csv", "bad header\n"),
    ("as-is/graph/layers/backend.nodes.csv", "id,kind,name,repo,path,line,loc\nonly,one,row\n"),
    ("as-is/graph/layers/scan.nodes.csv", "id,kind,name,repo,path,line,loc\nF:x,file,x,r,x,notanumber,\n"),
    ("as-is/graph/layers/scan.edges.csv", "src,dst,rel,confidence,evidence\na,b,NOPE,1.0,x#L1\n"),
    # a layer of another phase that this command does not use: the merge would stop on it after the first write
    ("as-is/graph/layers/integrations.nodes.csv", "id,kind,name,repo,path,line,loc\n"),  # no edges file: incomplete
])
def test_extract_refuses_a_malformed_layer_and_writes_nothing(post_phase3_project, tmp_path, rel, damage):
    root = copy_project(post_phase3_project, tmp_path / "broken")
    (root / rel).write_bytes(damage.encode("utf-8"))
    before = as_is_snapshot(root)
    done = run_cli("frontend-extract", root)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 1, err
    assert "Traceback" not in err and "error: " in err
    assert as_is_snapshot(root) == before
    assert not (root / "as-is/fe").exists()


def test_extract_refuses_a_layer_with_only_one_of_its_files(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "half")
    (root / "as-is/graph/layers/backend.edges.csv").unlink()
    before = as_is_snapshot(root)
    done = run_cli("frontend-extract", root)
    assert done.returncode == 1, done.stderr.decode("utf-8")
    assert "incomplete" in done.stderr.decode("utf-8")
    assert as_is_snapshot(root) == before


def test_extract_refuses_a_project_that_fails_the_gate_and_writes_nothing(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "gate")
    (root / "as-is/discovery/landscape.yaml").write_bytes(b"perimeter: [this is not a landscape\n")
    before = as_is_snapshot(root)
    done = run_cli("frontend-extract", root)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 1, err
    assert "Traceback" not in err and "error: " in err
    assert as_is_snapshot(root) == before


def test_extract_without_the_checkouts_exits_2_and_writes_nothing(post_phase3_project, tmp_path):
    root = copy_project(post_phase3_project, tmp_path / "nocheckout")
    empty = tmp_path / "empty-checkouts"
    empty.mkdir()
    before = as_is_snapshot(root)
    done = run_cli("frontend-extract", root, "--checkouts-dir", empty)
    err = done.stderr.decode("utf-8")
    assert done.returncode == 2, err
    assert "of-legacy" in err and "Traceback" not in err
    assert as_is_snapshot(root) == before


def test_extract_on_something_that_is_not_a_folder_exits_2(tmp_path):
    missing = tmp_path / "nothing-here"
    done = run_cli("frontend-extract", missing)
    assert done.returncode == 2
    assert "not a directory" in done.stderr.decode("utf-8") and not missing.exists()


def test_the_command_is_listed_and_documents_its_options():
    listed = run_cli("--help")
    assert listed.returncode == 0 and "frontend-extract" in listed.stdout.decode("utf-8")
    helped = run_cli("frontend-extract", "--help")
    text = helped.stdout.decode("utf-8")
    assert helped.returncode == 0 and "project_root" in text and "--sdlc-local" in text and "--checkouts-dir" in text


def test_every_file_of_the_extract_is_in_the_contract(extracted4):
    assert undeclared_files(extracted4, CONTRACTS) == []


def test_every_exit_of_frontend_exists_after_the_extract(extracted4):
    assert missing_exits(extracted4, CONTRACTS["frontend"]) == []
    exits = CONTRACTS["frontend"]["exit"]
    assert all(path in exits for path in (*WRITTEN, "as-is/manifest.json"))


def test_the_entry_of_frontend_is_what_the_phase_needs_and_exists(extracted4):
    # `frontend-extract` needs the landscape, the inventory and the scan layer; the half with the model adds the selection
    # of the slices (`frontend-prepare`) and the ledger (the server rules it reads, the claims `apply` writes)
    entry = CONTRACTS["frontend"]["entry"]
    assert entry == [
        "as-is/discovery/landscape.yaml", "as-is/inventory.jsonl", "as-is/slice-selection.json",
        "as-is/graph/layers/scan.nodes.csv", "as-is/graph/layers/scan.edges.csv", "as-is/claims.jsonl",
    ]
    assert all((extracted4 / path).is_file() for path in entry)


def test_validate_is_ok_after_the_extract(extracted4):
    done = run_cli("validate", extracted4)
    assert done.returncode == 0, done.stdout.decode("utf-8") + done.stderr.decode("utf-8")
    assert "OK" in done.stdout.decode("utf-8")


def test_the_fields_of_fatture_have_one_row_per_form_and_field(extracted4):
    rows = [row for row in field_rows(extracted4) if row["screen"].endswith("/fatture.jsp")]
    keys = {row["form"] for row in rows}
    assert keys and all(key.startswith("form@L") for key in keys)  # no form of fatture.jsp has a name
    assert len({(row["form"], row["field"]) for row in rows}) == len(rows)
    parsed = list(csv.reader(io.StringIO(text_of(extracted4 / FIELDS), newline="")))
    assert len(parsed) == len(field_rows(extracted4)) + 1
