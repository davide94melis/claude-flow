"""Plan 02b, task 3 - the contract of an as-is phase: ``templates/asis/phases/<phase>.json``.

Every phase declares ONE JSON file (validated by ``templates/asis/phase.schema.json``) that says what the phase
is called, which commands drive it, what it reads and writes. The skill tests read it today; the conductor and
the skeleton generator read it later. This file pins the schema, the loader (``sdlc_asis.phases``) and the two
real contracts (``scan`` and ``backend``) against the code constants they restate, so that none of them can drift
silently. The tests that need ``ctx_helpers`` (the skills on disk) live in
``tests/context/test_ctx_phase_contracts.py``.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from sdlc_asis import backend, bridge, egress, inventory, rules, scan, writer
from sdlc_asis.__main__ import _build
from sdlc_asis.graph import LAYER_ORDER
from sdlc_asis.phases import PHASE_ORDER, contract_for_skill, load_contracts, validate_contract
from sdlc_asis.rules import LANDSCAPE_PATH
from sdlc_asis.schemas import SCHEMAS_DIR, load_schema, validate_document

FORBIDDEN_KEYWORDS = {"$ref", "definitions", "oneOf"}
REQUIRED_FIELDS = (
    "phase", "number", "skill", "slash", "label", "commands", "work_dir", "entry", "exit", "gate", "graph_layer",
)
MANIFEST_PATH = "as-is/manifest.json"


def make_contract(phase: str, /, **overrides: Any) -> dict:
    """A contract that is valid and consistent for ``phase`` (the shape the skeleton generator writes)."""
    number = PHASE_ORDER.index(phase)
    skill = f"sdlc-asis-{phase}"
    contract: dict[str, Any] = {
        "phase": phase,
        "number": number,
        "skill": skill,
        "slash": f"/{skill}",
        "label": f"fase {number} as-is",
        "commands": ["validate"],
        "work_dir": f"as-is/.work/{phase}/",
        "entry": [],
        "exit": [],
        "gate": False,
        "graph_layer": phase if phase in LAYER_ORDER else None,
    }
    contract.update(overrides)
    return contract


def write_contract(templates_dir: Path, name: str, contract: Any) -> Path:
    """Write ``<templates_dir>/phases/<name>.json`` (LF) and return its path."""
    path = templates_dir / "phases" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(contract, indent=2) + "\n").encode("utf-8"))
    return path


def real_contracts() -> dict[str, dict]:
    return load_contracts(SCHEMAS_DIR)


def _keys(node: Any) -> set[str]:
    """Every dict key found anywhere inside a JSON-like value."""
    if isinstance(node, dict):
        return set(node) | {key for child in node.values() for key in _keys(child)}
    if isinstance(node, list):
        return {key for child in node for key in _keys(child)}
    return set()


def _patterns(node: Any) -> list[str]:
    """Every `pattern` string found anywhere inside a schema."""
    found: list[str] = []
    if isinstance(node, dict):
        found += [value for key, value in node.items() if key == "pattern" and isinstance(value, str)]
        found += [pattern for child in node.values() for pattern in _patterns(child)]
    elif isinstance(node, list):
        found += [pattern for child in node for pattern in _patterns(child)]
    return found


# ---------------------------------------------------------------------------------------------------------------
# The order of the phases and the shape of the schema
# ---------------------------------------------------------------------------------------------------------------


def test_phase_order_is_the_eight_phases_of_the_spec() -> None:
    assert PHASE_ORDER == (
        "discovery", "scan", "db", "backend", "frontend", "integrations", "capabilities", "spec",
    )


def test_schema_is_draft07_closed_and_in_house_style() -> None:
    schema = load_schema("phase")
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(REQUIRED_FIELDS)
    assert set(schema["properties"]) == set(REQUIRED_FIELDS)
    assert not (_keys(schema) & FORBIDDEN_KEYWORDS)


def test_every_pattern_is_newline_safe_and_ascii_only() -> None:
    patterns = _patterns(load_schema("phase"))
    assert patterns, "the schema should carry anchored patterns"
    for pattern in patterns:
        assert pattern.startswith("^"), pattern
        assert pattern.endswith("$(?!\\n)"), pattern  # ruling R13: the regex text ends with $(?!\n)
        assert "\\d" not in pattern, pattern


def test_schema_enums_follow_the_code() -> None:
    properties = load_schema("phase")["properties"]
    assert properties["phase"]["enum"] == list(PHASE_ORDER)
    assert properties["graph_layer"]["enum"] == [*LAYER_ORDER, None]
    assert properties["number"]["minimum"] == 0
    assert properties["number"]["maximum"] == len(PHASE_ORDER) - 1


# ---------------------------------------------------------------------------------------------------------------
# The schema, case by case
# ---------------------------------------------------------------------------------------------------------------

Case = tuple[str, Callable[[], Any], str | None]


def ok(label: str, build: Callable[[], Any]) -> Case:
    return (label, build, None)


def bad(label: str, build: Callable[[], Any], needle: str) -> Case:
    return (label, build, needle)


def _without(field: str) -> Callable[[], Any]:
    def build() -> dict:
        contract = make_contract("scan")
        del contract[field]
        return contract

    return build


def _scan(**overrides: Any) -> Callable[[], Any]:
    return lambda: make_contract("scan", **overrides)


SCHEMA_CASES: list[Case] = [
    ok("a skeleton of a phase with a layer", lambda: make_contract("db")),
    ok("a skeleton of discovery (no layer)", lambda: make_contract("discovery")),
    ok("a skeleton of spec (no layer)", lambda: make_contract("spec")),
    ok("a contract with entry, exit and gate", _scan(
        gate=True,
        entry=["as-is/discovery/landscape.yaml"],
        exit=["as-is/inventory.jsonl", "as-is/.work/scan/proposals.json", "a/b-c_d.e/f.csv", "x"],
    )),
    ok("a dotted file name that is not a dot segment", _scan(exit=["a..b", ".gitignore", "as-is/.gitignore"])),
    bad("the root is not an object", lambda: [], "at '<root>':"),
    *[bad(f"missing {field}", _without(field), f"'{field}' is a required property") for field in REQUIRED_FIELDS],
    bad("an unknown key", _scan(extra=1), "Additional properties are not allowed"),
    bad("an unknown phase", _scan(phase="deploy"), "at 'phase':"),
    bad("number above the last phase", _scan(number=8), "at 'number':"),
    bad("a negative number", _scan(number=-1), "at 'number':"),
    bad("a number that is a string", _scan(number="1"), "at 'number':"),
    bad("a boolean number", _scan(number=True), "at 'number':"),
    bad("a skill without the prefix", _scan(skill="sdlc-scan"), "at 'skill':"),
    bad("a skill with an upper-case letter", _scan(skill="sdlc-asis-Scan"), "at 'skill':"),
    bad("a slash without the leading /", _scan(slash="sdlc-asis-scan"), "at 'slash':"),
    bad("a label that is not 'fase <n> as-is'", _scan(label="fase 1"), "at 'label':"),
    bad("a label with an upper-case F", _scan(label="Fase 1 as-is"), "at 'label':"),
    bad("a label with a two-digit number", _scan(label="fase 10 as-is"), "at 'label':"),
    bad("no command", _scan(commands=[]), "at 'commands':"),
    bad("a command that is not an array", _scan(commands="validate"), "at 'commands':"),
    bad("an upper-case command", _scan(commands=["Validate"]), "at 'commands/0':"),
    bad("a command with an underscore", _scan(commands=["backend_extract"]), "at 'commands/0':"),
    bad("a command ending with a newline", _scan(commands=["validate\n"]), "at 'commands/0':"),
    bad("a repeated command", _scan(commands=["validate", "validate"]), "at 'commands':"),
    bad("a work_dir without the trailing slash", _scan(work_dir="as-is/.work/scan"), "at 'work_dir':"),
    bad("an absolute work_dir", _scan(work_dir="/as-is/.work/scan/"), "at 'work_dir':"),
    bad("an entry that is not an array", _scan(entry="as-is/x"), "at 'entry':"),
    bad("an absolute entry path", _scan(entry=["/etc/passwd"]), "at 'entry/0':"),
    bad("an entry path that climbs out", _scan(entry=["../x"]), "at 'entry/0':"),
    bad("an exit path that climbs out in the middle", _scan(exit=["a/../b"]), "at 'exit/0':"),
    bad("an exit path that is a dot segment", _scan(exit=["a/./b"]), "at 'exit/0':"),
    bad("an exit path with a backslash", _scan(exit=["a\\b"]), "at 'exit/0':"),
    bad("an exit path with an empty segment", _scan(exit=["a//b"]), "at 'exit/0':"),
    bad("an empty exit path", _scan(exit=[""]), "at 'exit/0':"),
    bad("an exit path ending with a slash", _scan(exit=["as-is/"]), "at 'exit/0':"),
    bad("an exit path ending with a newline", _scan(exit=["as-is/x\n"]), "at 'exit/0':"),
    bad("an exit path with a space", _scan(exit=["as-is/a b"]), "at 'exit/0':"),
    bad("a repeated exit path", _scan(exit=["as-is/x", "as-is/x"]), "at 'exit':"),
    bad("a repeated entry path", _scan(entry=["as-is/x", "as-is/x"]), "at 'entry':"),
    bad("a gate that is a string", _scan(gate="true"), "at 'gate':"),
    bad("a gate that is null", _scan(gate=None), "at 'gate':"),
    bad("a layer the graph does not know", _scan(graph_layer="spec"), "at 'graph_layer':"),
    bad("a layer in the wrong case", _scan(graph_layer="Scan"), "at 'graph_layer':"),
]


@pytest.mark.parametrize("label, build, needle", SCHEMA_CASES, ids=[case[0] for case in SCHEMA_CASES])
def test_phase_schema(label: str, build: Callable[[], Any], needle: str | None) -> None:
    errors = validate_document("phase", build())
    if needle is None:
        assert errors == [], label
    else:
        assert any(needle in error for error in errors), (label, errors)


# ---------------------------------------------------------------------------------------------------------------
# The two real contracts
# ---------------------------------------------------------------------------------------------------------------


def test_contracts_validate() -> None:
    folder = SCHEMAS_DIR / "phases"
    files = sorted(folder.glob("*.json"))
    assert {"scan", "backend"} <= {path.stem for path in files}
    for path in files:
        document = json.loads(path.read_text(encoding="utf-8"))
        assert validate_document("phase", document) == [], path.name
    contracts = real_contracts()
    assert {"scan", "backend"} <= set(contracts)
    assert set(contracts) == {path.stem for path in files}


def test_scan_and_backend_values() -> None:
    contracts = real_contracts()
    scan_contract, backend_contract = contracts["scan"], contracts["backend"]
    assert (scan_contract["number"], scan_contract["skill"], scan_contract["slash"], scan_contract["label"]) == (
        1, "sdlc-asis-scan", "/sdlc-asis-scan", "fase 1 as-is",
    )
    assert (
        backend_contract["number"], backend_contract["skill"], backend_contract["slash"], backend_contract["label"]
    ) == (3, "sdlc-asis-backend", "/sdlc-asis-backend", "fase 3 as-is")
    assert scan_contract["commands"] == ["validate", "repos", "scan", "apply", "select"]
    assert backend_contract["commands"] == ["validate", "backend-extract", "backend-prepare", "backend-ingest", "apply"]
    assert scan_contract["work_dir"] == "as-is/.work/scan/"
    assert backend_contract["work_dir"] == "as-is/.work/backend/"
    assert scan_contract["gate"] is True and backend_contract["gate"] is True


def _graph_paths(layer: str) -> set[str]:
    """The files of the graph a phase writes: its own layer and the merged render (see ``graph.write_layer``)."""
    return {
        f"as-is/graph/layers/{layer}.nodes.csv", f"as-is/graph/layers/{layer}.edges.csv",
        "as-is/graph/nodes.csv", "as-is/graph/edges.csv",
    }


def test_scan_and_backend_follow_the_code_constants() -> None:
    contracts = real_contracts()
    scan_contract, backend_contract = contracts["scan"], contracts["backend"]
    # the layer each phase writes is the phase name the code writes it under
    assert scan_contract["graph_layer"] == scan.SCAN_PHASE
    assert backend_contract["graph_layer"] == bridge.PHASE
    # work folders: the code keeps them without the trailing slash, the contract with it
    assert scan.PROPOSALS_PATH.startswith(scan_contract["work_dir"])
    assert bridge.WORK_DIR + "/" == backend_contract["work_dir"]
    assert bridge.PROPOSALS_PATH.startswith(backend_contract["work_dir"])
    # what the phases read: the backend needs the selection, the inventory ("run `scan` first") and the landscape
    # (the gate of backend-extract and backend-prepare), in this order
    assert scan_contract["entry"] == [LANDSCAPE_PATH]
    assert backend_contract["entry"] == [scan.SELECTION_PATH, inventory.INVENTORY_PATH, LANDSCAPE_PATH]
    # what the phases write at a fixed path: the whole list, not a sample, so that an omission fails as well
    assert backend.MANIFEST_PATH == MANIFEST_PATH == rules.MANIFEST_PATH
    ledger = {rules.CLAIMS_PATH, rules.EVIDENCE_PATH, writer.DECISIONS_PATH}  # `apply` in both phases
    assert set(scan_contract["exit"]) == ledger | {
        inventory.INVENTORY_PATH, *_graph_paths("scan"), scan.SLICE_PLAN_PATH, scan.SELECTION_PATH,
        scan.GITIGNORE_PATH, MANIFEST_PATH,
    }
    assert set(backend_contract["exit"]) == ledger | {
        backend.SYMBOLS_PATH, backend.TX_PATH, backend.JOBS_PATH, backend.DEAD_PATH, backend.REPORT_PATH,
        bridge.RULES_PATH, *_graph_paths("backend"), egress.EGRESS_LOG, bridge.COST_LOG_PATH, MANIFEST_PATH,
    }
    # the work folder holds scratch files, never an output the next phase reads: ``validate_contract`` refuses it for
    # every contract (see ``test_validate_contract_refuses_a_scratch_file_in_exit``); here the ones on disk, restated
    for contract in contracts.values():
        assert not any(path.startswith(contract["work_dir"]) for path in contract["exit"]), contract["phase"]


def test_every_contract_names_a_layer_and_commands_the_code_knows() -> None:
    handlers = _build()[1]
    for phase, contract in real_contracts().items():
        assert contract["graph_layer"] is None or contract["graph_layer"] in LAYER_ORDER, phase
        assert set(contract["commands"]) <= set(handlers), (phase, set(contract["commands"]) - set(handlers))


# ---------------------------------------------------------------------------------------------------------------
# load_contracts
# ---------------------------------------------------------------------------------------------------------------


def test_load_contracts_reads_every_file_keyed_by_phase(tmp_path: Path) -> None:
    write_contract(tmp_path, "scan", make_contract("scan", gate=True))
    write_contract(tmp_path, "db", make_contract("db"))
    (tmp_path / "phases" / "notes.txt").write_text("not a contract", encoding="utf-8")
    contracts = load_contracts(tmp_path)
    assert list(contracts) == ["db", "scan"]  # sorted by file name
    assert contracts["scan"] == make_contract("scan", gate=True)


def test_load_contracts_keeps_file_name_order_whatever_order_the_folder_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # os.scandir order is arbitrary: a folder that lists the files in reverse must not change the result
    for phase in ("scan", "backend", "db"):
        write_contract(tmp_path, phase, make_contract(phase))
    real_glob = Path.glob

    def reversed_glob(self: Path, pattern: str, *args: Any, **kwargs: Any):
        return iter(sorted(real_glob(self, pattern, *args, **kwargs), reverse=True))

    monkeypatch.setattr(Path, "glob", reversed_glob)
    assert [path.name for path in (tmp_path / "phases").glob("*.json")] == ["scan.json", "db.json", "backend.json"]
    assert list(load_contracts(tmp_path)) == ["backend", "db", "scan"]


def test_load_contracts_accepts_a_str_path(tmp_path: Path) -> None:
    write_contract(tmp_path, "spec", make_contract("spec"))
    assert set(load_contracts(str(tmp_path))) == {"spec"}


def test_load_contracts_of_an_empty_folder_is_empty(tmp_path: Path) -> None:
    (tmp_path / "phases").mkdir()
    assert load_contracts(tmp_path) == {}


def test_load_contracts_without_the_phases_folder_is_a_broken_install(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="phases"):
        load_contracts(tmp_path)


def test_load_contracts_returns_independent_dicts(tmp_path: Path) -> None:
    write_contract(tmp_path, "scan", make_contract("scan"))
    first = load_contracts(tmp_path)
    first["scan"]["commands"].append("scan")
    assert load_contracts(tmp_path)["scan"]["commands"] == ["validate"]


def test_a_file_that_is_not_json_is_refused_with_its_name(tmp_path: Path) -> None:
    path = write_contract(tmp_path, "scan", make_contract("scan"))
    path.write_bytes(b"{not json")
    with pytest.raises(ValueError, match=r"scan\.json.*JSON"):
        load_contracts(tmp_path)


def test_a_file_that_is_not_utf8_is_refused_with_its_name(tmp_path: Path) -> None:
    path = write_contract(tmp_path, "scan", make_contract("scan"))
    path.write_bytes(b"\xff\xfe{}")
    with pytest.raises(ValueError, match=r"scan\.json.*UTF-8"):
        load_contracts(tmp_path)


def test_a_file_with_a_bom_is_refused_with_its_name(tmp_path: Path) -> None:
    path = write_contract(tmp_path, "scan", make_contract("scan"))
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    with pytest.raises(ValueError, match=r"scan\.json"):
        load_contracts(tmp_path)


def test_a_file_with_crlf_line_ends_loads_like_one_with_lf(tmp_path: Path) -> None:
    # a checkout with core.autocrlf turns the LF of the repository into CRLF: the contract must not care
    path = write_contract(tmp_path, "scan", make_contract("scan"))
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert load_contracts(tmp_path)["scan"] == make_contract("scan")


def test_a_file_that_fails_the_schema_is_refused_with_its_name(tmp_path: Path) -> None:
    write_contract(tmp_path, "scan", make_contract("scan"))
    contract = make_contract("db")
    del contract["commands"]
    write_contract(tmp_path, "db", contract)
    with pytest.raises(ValueError) as info:
        load_contracts(tmp_path)
    assert "db.json" in str(info.value)
    assert "commands" in str(info.value)
    assert "scan.json" not in str(info.value)


def test_contract_name_and_number_must_match(tmp_path: Path) -> None:
    # a db.json that says it is the scan phase
    write_contract(tmp_path, "db", make_contract("scan"))
    with pytest.raises(ValueError) as info:
        load_contracts(tmp_path)
    assert "db.json" in str(info.value)
    assert "'phase'" in str(info.value)

    # a db.json that is db in everything but its number (db is number 2)
    write_contract(tmp_path, "db", make_contract("db", number=5, label="fase 5 as-is"))
    with pytest.raises(ValueError) as info:
        load_contracts(tmp_path)
    assert "db.json" in str(info.value)
    assert "'number'" in str(info.value)

    # the same file, consistent again
    write_contract(tmp_path, "db", make_contract("db"))
    assert set(load_contracts(tmp_path)) == {"db"}


@pytest.mark.parametrize(
    "field, value",
    [
        ("skill", "sdlc-asis-scan"),
        ("slash", "/sdlc-asis-scan"),
        ("label", "fase 1 as-is"),
        ("work_dir", "as-is/.work/scan/"),
    ],
)
def test_derived_fields_must_follow_the_phase(tmp_path: Path, field: str, value: str) -> None:
    # every one of these is valid for the schema (it is scan's value) and wrong for a contract named db
    write_contract(tmp_path, "db", make_contract("db", **{field: value}))
    with pytest.raises(ValueError) as info:
        load_contracts(tmp_path)
    assert "db.json" in str(info.value)
    assert f"'{field}'" in str(info.value)


def test_load_contracts_validates_a_copy_of_the_real_ones(tmp_path: Path) -> None:
    for name, contract in real_contracts().items():
        write_contract(tmp_path, name, copy.deepcopy(contract))
    assert load_contracts(tmp_path) == real_contracts()


# ---------------------------------------------------------------------------------------------------------------
# validate_contract: what load_contracts runs on every file, public so that the generator can check a contract
# it is about to write
# ---------------------------------------------------------------------------------------------------------------


def test_validate_contract_accepts_a_consistent_contract() -> None:
    assert validate_contract(make_contract("db"), "db.json") is None
    for phase, contract in real_contracts().items():
        assert validate_contract(contract, f"{phase}.json") is None, phase


def test_validate_contract_starts_the_message_with_the_name_it_is_given() -> None:
    # the schema fails first
    broken = make_contract("db")
    del broken["gate"]
    with pytest.raises(ValueError) as info:
        validate_contract(broken, "phases/db.json")
    assert str(info.value).startswith("phases/db.json: ")
    assert "gate" in str(info.value)
    # a root that is not an object is a schema failure too, not a TypeError
    with pytest.raises(ValueError, match=r"^db\.json: .*<root>"):
        validate_contract([], "db.json")  # type: ignore[arg-type]


def test_validate_contract_checks_the_fields_the_phase_implies() -> None:
    # the name of the file decides the phase; a directory in front of it does not matter
    with pytest.raises(ValueError) as info:
        validate_contract(make_contract("scan"), "plugin/templates/asis/phases/db.json")
    assert str(info.value).startswith("plugin/templates/asis/phases/db.json: 'phase' is 'scan', expected 'db'")
    assert validate_contract(make_contract("db"), "plugin/templates/asis/phases/db.json") is None
    # number, then the names that follow from it
    with pytest.raises(ValueError, match=r"^db\.json: 'number' is 5, expected 2"):
        validate_contract(make_contract("db", number=5), "db.json")
    with pytest.raises(ValueError, match=r"^db\.json: 'label' is 'fase 1 as-is', expected 'fase 2 as-is'"):
        validate_contract(make_contract("db", label="fase 1 as-is"), "db.json")


@pytest.mark.parametrize("phase", PHASE_ORDER)
def test_validate_contract_refuses_a_scratch_file_in_exit(phase: str) -> None:
    # the work folder holds scratch files, never an output: this holds for every phase, not only for the two
    # contracts on disk today, so a contract written later (by a person or by new-asis-skill.py) is held to it too
    scratch = f"as-is/.work/{phase}/proposals.json"
    contract = make_contract(phase, exit=["as-is/claims.jsonl", scratch, "as-is/manifest.json"])
    with pytest.raises(ValueError) as info:
        validate_contract(contract, f"{phase}.json")
    message = str(info.value)
    assert message.startswith(f"{phase}.json: 'exit' lists {scratch!r}"), message
    assert f"as-is/.work/{phase}/" in message
    # the same contract without the scratch file is fine
    fine = make_contract(phase, exit=["as-is/claims.jsonl", "as-is/manifest.json"])
    assert validate_contract(fine, f"{phase}.json") is None


def test_the_work_folder_check_is_about_the_folder_not_about_a_name_prefix() -> None:
    # `as-is/.work/db/` is the folder; a file whose name merely starts like it is an ordinary output
    contract = make_contract("db", exit=["as-is/.work/db.json", "as-is/.work/dbx/a.json"])
    assert validate_contract(contract, "db.json") is None


def test_load_contracts_refuses_a_scratch_file_in_exit_with_the_file_name(tmp_path: Path) -> None:
    write_contract(tmp_path, "scan", make_contract("scan"))
    write_contract(tmp_path, "db", make_contract("db", exit=["as-is/.work/db/payload.json"]))
    with pytest.raises(ValueError) as info:
        load_contracts(tmp_path)
    assert str(info.value).startswith("db.json: 'exit' lists 'as-is/.work/db/payload.json'")


def test_validate_contract_leaves_the_contract_untouched() -> None:
    contract = make_contract("db", commands=["validate", "apply"])
    before = copy.deepcopy(contract)
    validate_contract(contract, "db.json")
    assert contract == before


# ---------------------------------------------------------------------------------------------------------------
# contract_for_skill
# ---------------------------------------------------------------------------------------------------------------


def test_contract_for_skill() -> None:
    contracts = real_contracts()
    assert contract_for_skill(contracts, "sdlc-asis-scan") is contracts["scan"]
    assert contract_for_skill(contracts, "sdlc-asis-backend") is contracts["backend"]
    # a name that can never be a phase skill: `new-asis-skill.py` adds sdlc-asis-db & c. without editing this test
    assert contract_for_skill(contracts, "sdlc-asis-no-such-phase") is None
    assert contract_for_skill(contracts, "sdlc-analyzer") is None
    assert contract_for_skill({}, "sdlc-asis-scan") is None
