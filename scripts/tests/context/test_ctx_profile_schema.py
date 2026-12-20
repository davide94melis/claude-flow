"""B2 — `PROFILE.json` ha uno schema vero (draft-07) nel plugin e nessun `$schema` pendente.

Lo schema sta in `templates/profile.schema.json`. Le istanze (`PROFILE.json`,
`CONST.json`) non portano `$schema` (DP6): un path relativo dal repo del cliente al
plugin non puo' risolversi, quindi si validano da qui.

Perimetro dei file letti:
- profili dei dataset: solo i file TRACCIATI da git (i dataset non tracciati sul
  disco dell'utente non si scansionano ne' si toccano); lista vuota in `claude-flow`,
  dove `solaria-agents/` non esiste;
- `skills/**` e `scripts/tests/fixtures/`: sempre, a partire dalla radice del plugin.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Callable

import pytest
from jsonschema import Draft7Validator

from ctx_helpers import MARKETPLACE_ROOT, PLUGIN_ROOT

SCHEMA_PATH = PLUGIN_ROOT / "templates" / "profile.schema.json"
DRAFT_07 = "http://json-schema.org/draft-07/schema#"

# I profili tracciati su origin/main: la lista non deve svuotarsi in silenzio.
EXPECTED_TRACKED = {
    "creditiva-brownfield",
    "greenfield",
    "nogo-creditiva-brownfield",
    "nogo-gestione-ferie",
}


def _git_tracked(pathspec: str) -> list[Path]:
    """File tracciati da git nel marketplace che corrispondono a `pathspec` (glob git).

    Lista vuota se il plugin non sta sotto `plugins/` (mirror `claude-flow`) o se git
    non e' disponibile: in quei casi i test che ne dipendono si saltano.
    """
    if MARKETPLACE_ROOT is None:
        return []
    try:
        out = subprocess.run(
            ["git", "-C", str(MARKETPLACE_ROOT), "ls-files", "-z", "--", f":(glob){pathspec}"],
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    return sorted(
        MARKETPLACE_ROOT / rel for rel in out.decode("utf-8").split("\0") if rel
    )


TRACKED_PROFILES = _git_tracked("solaria-agents/datasets/*/constitution/PROFILE.json")
TRACKED_CONSTITUTION_JSON = _git_tracked("solaria-agents/datasets/*/constitution/**/*.json")


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text("utf-8"))


@pytest.fixture(scope="module")
def validator(schema: dict[str, Any]) -> Draft7Validator:
    return Draft7Validator(schema)


def _errors(validator: Draft7Validator, instance: Any) -> list[str]:
    return [e.message for e in sorted(validator.iter_errors(instance), key=str)]


# --- lo schema in se' --------------------------------------------------------------


def test_schema_exists_and_is_draft_07(schema: dict[str, Any]) -> None:
    assert schema["$schema"] == DRAFT_07
    Draft7Validator.check_schema(schema)
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False


def test_schema_follows_house_style(schema: dict[str, Any]) -> None:
    """Niente `$ref`, `definitions`, `oneOf`: stile di casa (global constraints)."""
    banned = {"$ref", "definitions", "oneOf"}
    found: list[str] = []

    def walk(node: Any, where: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                # "properties" mappa nomi di campo -> sotto-schemi: un campo puo' chiamarsi come una keyword
                if key in banned and where != "properties":
                    found.append(key)
                walk(value, key)
        elif isinstance(node, list):
            for item in node:
                walk(item, where)

    walk(schema, "")
    assert not found, f"keyword non ammesse nello schema: {sorted(set(found))}"


def test_schema_accepts_minimal_profile(validator: Draft7Validator) -> None:
    assert _errors(validator, {"project": {"name": "demo"}, "tech_stack": {}}) == []


@pytest.mark.parametrize(
    ("instance", "needle"),
    [
        ({"tech_stack": {}}, "project"),
        ({"project": {"name": "demo"}}, "tech_stack"),
        ({"project": {}, "tech_stack": {}}, "name"),
        ({"project": {"name": "demo", "type": "yellowfield"}, "tech_stack": {}}, "yellowfield"),
        ({"project": {"name": "demo"}, "tech_stack": {}, "$schema": "x.json"}, "$schema"),
        ({"project": {"name": "demo"}, "tech_stack": {}, "unknown_root": 1}, "unknown_root"),
        (
            {"project": {"name": "demo"}, "tech_stack": {"repositories": [{"path": "p", "type": "backend"}]}},
            "sigla",
        ),
        (
            {"project": {"name": "demo"}, "tech_stack": {"repositories": [{"sigla": "BE", "path": "p"}]}},
            "type",
        ),
        (
            {
                "project": {"name": "demo"},
                "tech_stack": {"repositories": [{"sigla": "BE", "path": "p", "type": "desktop"}]},
            },
            "desktop",
        ),
        (
            {"project": {"name": "demo"}, "tech_stack": {}, "progress_report_template": {"mode": "fancy"}},
            "fancy",
        ),
    ],
)
def test_schema_rejects(validator: Draft7Validator, instance: dict[str, Any], needle: str) -> None:
    errors = _errors(validator, instance)
    assert errors, "l'istanza doveva essere rifiutata"
    assert any(needle in message for message in errors), errors


def test_schema_accepts_full_profile(validator: Draft7Validator) -> None:
    instance = {
        "project": {
            "name": "demo",
            "client": "c",
            "description": "d",
            "domain": "dom",
            "type": "brownfield",
        },
        "tech_stack": {
            "repositories": [
                {
                    "sigla": "BE",
                    "path": "C:/p/be",
                    "type": "backend",
                    "language": "Java 21",
                    "framework": "Spring Boot",
                    "build_tool": "Maven",
                    "test_framework": "JUnit 5",
                },
                {"sigla": "FE", "type": "frontend"},
            ],
            "backend": {"language": "Java"},
            "frontend": {"language": "TypeScript"},
            "languages": ["Java", "TypeScript"],
            "infrastructure": {"database": "PostgreSQL"},
            "services": [{"name": "svc"}],
        },
        "architecture": {
            "style": "layered",
            "auth": "OIDC",
            "integration_patterns": ["REST"],
            "deployment": "docker",
        },
        "conventions": {"anything": {"goes": True}},
        "design_system": {},
        "domain": {},
        "custom_agents": [],
        "progress_report_template": {
            "mode": "custom",
            "path": "constitution/m.json",
            "confirmed_at": "2026-12-20",
            "confirmed_by": "TL",
        },
    }
    assert _errors(validator, instance) == []


def test_schema_accepts_null_progress_template_fields(validator: Draft7Validator) -> None:
    instance = {
        "project": {"name": "demo"},
        "tech_stack": {},
        "progress_report_template": {
            "mode": "official",
            "path": None,
            "confirmed_at": None,
            "confirmed_by": None,
        },
    }
    assert _errors(validator, instance) == []


# --- le istanze tracciate ----------------------------------------------------------


def test_tracked_profiles_are_found() -> None:
    """Se la scansione git si svuota, `test_tracked_profiles_validate` non gira: meglio saperlo."""
    if MARKETPLACE_ROOT is None:
        pytest.skip("plugin fuori da un marketplace (claude-flow): nessun dataset da validare")
    if not TRACKED_PROFILES:
        pytest.skip("git non disponibile o repo non tracciato")
    found = {p.parts[-3] for p in TRACKED_PROFILES}
    assert EXPECTED_TRACKED <= found, f"profili tracciati mancanti: {sorted(EXPECTED_TRACKED - found)}"


@pytest.mark.parametrize("path", TRACKED_PROFILES, ids=lambda p: p.parts[-3])
def test_tracked_profiles_validate(path: Path, validator: Draft7Validator) -> None:
    errors = _errors(validator, json.loads(path.read_text("utf-8")))
    assert not errors, errors


# --- Step 8.2 di sdlc-profile-setup ------------------------------------------------


def _step_8_2_block(text: str) -> dict[str, Any]:
    match = re.search(r"Struttura del JSON:\s*\n+```json\n(.*?)\n```", text, re.DOTALL)
    assert match, "blocco ```json dopo 'Struttura del JSON:' non trovato"
    return json.loads(match.group(1))


def test_step_8_2_template_validates(
    skill_text: Callable[[str], str], validator: Draft7Validator
) -> None:
    block = _step_8_2_block(skill_text("sdlc-profile-setup"))
    assert _errors(validator, block) == []


def test_step_8_2_template_declares_repositories(skill_text: Callable[[str], str]) -> None:
    """Sigla e path dello Step 3 arrivano nel JSON: `tech_stack.repositories[]` non e' vuoto."""
    block = _step_8_2_block(skill_text("sdlc-profile-setup"))
    assert "$schema" not in block
    repositories = block["tech_stack"]["repositories"]
    assert repositories, "lo Step 8.2 deve mostrare almeno una voce di repositories[]"
    assert {"sigla", "path", "type"} <= set(repositories[0])


def test_profile_setup_points_to_plugin_schema(skill_text: Callable[[str], str]) -> None:
    text = skill_text("sdlc-profile-setup")
    assert "${CLAUDE_PLUGIN_ROOT}/templates/profile.schema.json" in text
    assert "profile-schema.json" not in text


# --- nessun `$schema` pendente -----------------------------------------------------


def _json_files_to_scan() -> list[Path]:
    files = sorted((PLUGIN_ROOT / "skills").rglob("*.json"))
    files += sorted((PLUGIN_ROOT / "scripts" / "tests" / "fixtures").rglob("*.json"))
    files += TRACKED_CONSTITUTION_JSON
    return files


def _schema_refs(node: Any) -> list[str]:
    """Valori stringa delle chiavi `$schema`, a qualunque profondita'.

    Un `$schema` il cui valore non e' una stringa (es. la proprieta' `$schema` dentro
    un altro schema) non e' un riferimento.
    """
    refs: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$schema" and isinstance(value, str):
                refs.append(value)
            refs.extend(_schema_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.extend(_schema_refs(item))
    return refs


def test_no_dangling_schema_refs() -> None:
    files = _json_files_to_scan()
    assert files, "nessun JSON da scansionare"
    dangling: list[str] = []
    for path in files:
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue  # non e' JSON valido: non porta un `$schema` verificabile
        for ref in _schema_refs(data):
            if ref.startswith(("http://", "https://")):
                continue
            if not (path.parent / ref).resolve().is_file():
                dangling.append(f"{path}: {ref}")
    assert not dangling, "\n".join(dangling)
