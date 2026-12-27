"""Piano 03, task 12 - la skill `sdlc-asis-discovery` (fase 0) e il copione `templates/asis/discovery/conduzione.md`.

Cosa si verifica:

* la skill passa tutti i `ctx_helpers.check_*` (sezioni, quattro frasi di regola, meno di 400 righe, description
  stretta, un solo blocco di commit, `--accept none`, comandi del contratto citati) e non e' piu' uno scheletro;
* i passi stanno nell'ordine della fase (perimetro prima di ogni `apply`, questionario committato prima della
  sessione, `validate` dopo `apply` e prima di `discovery-gate`) e il testo di un turno non passa mai da un
  argomento fra doppi apici (R03-71, R03-74, R03-77, R03-78);
* i rilievi del pre-flight che toccano il testo della skill ci sono (redazione prudenziale, celle libere non
  redatte, correzione di perimetro = nuova riga d'ancora, criticita' solo in intervista, lingua del render);
* `conduzione.md`: ogni comando citato esiste nell'`--help` (R03-79), le quattro voci di `said` con le frasi della
  spec e la domanda di confidenza (R03-80), gli esempi JSON del file di item validano contro lo schema, la
  mappatura di `asis_census_org_url` sul percorso dell'API gira davvero in bash (R03-75).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from ctx_helpers import (
    PLUGIN_ROOT, SCRIPTS, bash_blocks, check_apply_reject_all, check_cited_commands, check_commit_snippet,
    check_frontmatter, check_max_lines, check_sections_and_rules, cli_choices, passi,
)
from sdlc_asis.schemas import validate_document
from test_ctx_asis_skills import COMMANDS, PHASE, SLASH

NAME = "sdlc-asis-discovery"
LAUNCHER = SCRIPTS / "sdlc-asis.py"
CONDUZIONE = PLUGIN_ROOT / "templates" / "asis" / "discovery" / "conduzione.md"
CONDUZIONE_REF = "templates/asis/discovery/conduzione.md"


@pytest.fixture
def text(skill_text) -> str:
    return skill_text(NAME)


@pytest.fixture
def conduzione() -> str:
    """`conduzione.md` letto dai byte, decodificato UTF-8 e con i fine riga a LF (R03-79)."""
    raw = CONDUZIONE.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def _section(body: str, heading: str) -> str:
    lines = body.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith(heading))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


def _command_line(steps: str, command: str, *, containing: str = "") -> int:
    """Indice della prima riga che lancia `command` (e, se dato, contiene `containing`)."""
    pattern = re.compile(rf"sdlc-asis\.py\"?\s+{re.escape(command)}\b")
    for i, line in enumerate(steps.split("\n")):
        if pattern.search(line) and containing in line:
            return i
    raise AssertionError(f"no `{command}` line containing {containing!r}")


def _last_command_line(steps: str, command: str) -> int:
    pattern = re.compile(rf"sdlc-asis\.py\"?\s+{re.escape(command)}\b")
    hits = [i for i, line in enumerate(steps.split("\n")) if pattern.search(line)]
    assert hits, command
    return hits[-1]


def _line_of(steps: str, needle: str, after: int = -1) -> int:
    for i, line in enumerate(steps.split("\n")):
        if i > after and needle in line:
            return i
    raise AssertionError(f"{needle!r} not found after line {after}")


# --- la skill: controlli strutturali ----------------------------------------------------------------------


def test_the_skill_passes_every_structural_check(text, tmp_path):
    check_frontmatter(text, NAME, SLASH[NAME], PHASE[NAME])
    check_max_lines(text)
    check_sections_and_rules(text)
    check_commit_snippet(text)
    check_apply_reject_all(text)
    check_cited_commands(text, COMMANDS[NAME], cli_choices(LAUNCHER, tmp_path))


def test_the_skill_is_no_longer_a_skeleton(text):
    assert "> scheletro:" not in text
    assert "non è ancora operativa" not in text
    assert "Chiudi dicendo all'umano che la fase è ancora uno scheletro" not in text
    assert "nessuna: scheletro senza passo LLM" not in text


def test_the_skill_names_its_keys_and_the_blind_rule(text):
    for needle in (
        "contaminated", "COPERTURA RIDOTTA", "asis_repos", "asis_census_token_env", "asis_census_org_url",
        "mai mostrare all'intervistato", "inventory.jsonl", "slice-plan.md", "--contaminated",
        CONDUZIONE_REF, "AskUserQuestion", "pandoc", "interaction_language",
    ):
        assert needle in text, needle


def test_the_skill_never_names_the_isolated_mode_of_python(text):
    assert not re.search(r"python3?\s+-I\b", text)


def test_no_code_block_has_a_second_level_heading(text, conduzione):
    for body in (text, conduzione):
        for block in re.findall(r"```[a-z]*\n(.*?)```", body, re.S):
            assert not re.search(r"^## ", block, re.M), block


# --- la skill: l'ordine dei passi ---------------------------------------------------------------------------


def test_the_ten_steps_are_numbered_in_order(text):
    steps = passi(text)
    positions = [steps.find(f"**{n}. ") for n in range(1, 11)]
    assert -1 not in positions, positions
    assert positions == sorted(positions)
    assert "⏸" in steps[positions[7]:positions[8]]   # 8. gate delle proposte
    assert "⏸" in steps[positions[8]:positions[9]]   # 9. gate del perimetro
    assert "AskUserQuestion" in steps[positions[0]:positions[1]]  # 1. scelta del gradino
    for rung in ("①", "②", "③"):
        assert rung in steps[positions[0]:positions[1]], rung


def test_the_perimeter_comes_before_the_interview_and_before_every_apply(text):
    steps = passi(text)
    perimeter = _command_line(steps, "discovery-questionnaire", containing="--block perimeter")
    core = _command_line(steps, "discovery-questionnaire", containing="--block core")
    opened = _command_line(steps, "discovery-session-open")
    first_apply = _command_line(steps, "apply")
    assert perimeter < core < opened < first_apply
    # R03-74: un primo `apply` vuoto o respinto lascia un manifest senza `discovery` e `ASIS_PRESENT=yes`
    assert "senza il blocco `discovery`" in text and "ASIS_PRESENT=yes" in text


def test_the_questionnaire_is_committed_before_the_session_with_the_one_commit_block(text):
    steps = passi(text)
    asking = _line_of(steps, "docs(as-is): questionario <B> inviato")
    assert _command_line(steps, "discovery-questionnaire", containing="--block core") < asking
    assert asking < _command_line(steps, "discovery-session-open")
    assert "blocco di commit del passo 10" in steps
    # R03-78: un solo blocco con `git ... add`, e le prime quattro righe sono quelle di sdlc-asis-scan
    commits = [b for b in bash_blocks(text) if 'git -C "$CTX_ROOT" add' in b]
    assert len(commits) == 1
    assert not [b for b in bash_blocks(text) if re.search(r"\bgit\b.*\badd\b", b) and b not in commits]


def test_the_scan_commit_block_opens_the_same_four_lines(text, skill_text):
    def head(body: str) -> list[str]:
        block = next(b for b in bash_blocks(body) if 'git -C "$CTX_ROOT" add' in b)
        return block.split("\n")[:4]

    assert head(text) == head(skill_text("sdlc-asis-scan"))


def test_the_text_of_a_turn_never_goes_through_a_double_quoted_argument(text):
    blocks = "\n".join(bash_blocks(text))
    append = next(line for line in blocks.split("\n") if "discovery-session-append" in line)
    assert "--question-file" in append and "--answer-file" in append
    for forbidden in ('--question "', '--answer "', "--question=", "--answer=", "--question '", "--answer '"):
        assert forbidden not in blocks, forbidden
    steps = passi(text)
    assert "tool Write" in steps and "as-is/.work/discovery/" in steps
    assert "<<'EOF'" in steps  # l'alternativa ammessa: heredoc con apici


def test_validate_runs_after_apply_and_render_and_before_the_gate(text):
    steps = passi(text)
    apply_at = _command_line(steps, "apply")
    render_at = _command_line(steps, "discovery-render")
    validate_at = _command_line(steps, "validate")
    gate_at = _command_line(steps, "discovery-gate")
    assert apply_at < render_at < validate_at < gate_at
    # R03-77: prima del primo `apply` un `validate` con MISSING_FILE e' atteso, non e' un errore della fase
    assert "MISSING_FILE" in steps and "non è un errore" in steps
    assert "deve stampare `OK`" in steps


def test_the_proposals_gate_asks_between_propose_and_apply(text):
    steps = passi(text)
    propose_at = _command_line(steps, "discovery-propose")
    apply_at = _command_line(steps, "apply")
    assert propose_at < _line_of(steps, "AskUserQuestion", propose_at) < apply_at
    assert "un gruppo" in steps and "per intero" in steps
    assert "--proposals" in steps and "$CTX_ROOT/as-is/.work/discovery/proposals.json" in steps


def test_the_gate_step_tells_to_read_stdout_for_the_reasons(text):
    steps = passi(text)
    gate_step = steps[steps.index("**9. "):steps.index("**10. ")]
    assert "stdout" in gate_step
    assert '"asis_repos"' in gate_step and ".sdlc-local.json" in gate_step
    assert "AskUserQuestion" in gate_step


def test_the_gate_table_lists_the_pauses_and_the_start_condition_of_the_chain(text):
    gate = _section(text, "## Gate")
    for needle in ("⏸ Proposte", "⏸ Perimetro", "⏸ Commit", "catena 1-7", "`apply --accept`"):
        assert needle in gate, needle


def test_the_skill_points_to_the_script_and_the_script_exists(text):
    assert CONDUZIONE_REF in text
    assert CONDUZIONE.is_file()


# --- la skill: i rilievi del pre-flight e del controllore -----------------------------------------------------


@pytest.mark.parametrize(
    "needle",
    (
        # R03-31: la redazione scatta anche in falso, ed e' prudenziale; i segnaposto ripartono a ogni turno
        "password:", "prudenzial", "per turno",
        # le celle libere del modulo non sono redatte (Task 8)
        "non sono redatte", "`blocker`", "`owner`", "`reason`", "`risposta`",
        # una correzione di perimetro ha bisogno di una riga d'ancora nuova (Task 7)
        "nuova riga d'ancora", "`P02`",
        # la criticita' si chiede solo in intervista (R03-54)
        "solo in intervista",
        # `render_discovery` legge la lingua solo dal file della radice del progetto (Task 10)
        "<radice del progetto>/.sdlc-local.json",
        # l'avvertenza di apertura di DP03-7
        "dati personali di clienti finali",
        # i minuti dell'intervistato: stima del questionario e consuntivo della sessione
        "minuti", "Tempo stimato", "session closed",
        # le quattro risposte del gradino ② e ③
        "`quote`", "not-asked-no-interlocutor", "asked-no-answer",
        # ogni decisione umana: --by e' la persona che decide
        "`--by`",
    ),
)
def test_the_skill_carries_the_preflight_warnings(text, needle):
    assert needle in text, needle


def test_the_skill_says_the_phase_never_blocks_and_degrades(text):
    assert "non blocca mai" in text or "non si ferma mai" in text
    assert "gap" in text and "degrad" in text


# --- conduzione.md --------------------------------------------------------------------------------------------


def test_conduzione_cites_only_commands_the_launcher_knows(conduzione, tmp_path):
    # R03-79: `commands=()` (il copione non deve citarli tutti), ma almeno uno, tutti esistenti, mai `python -I`
    check_cited_commands(conduzione, (), cli_choices(LAUNCHER, tmp_path))


def test_conduzione_has_no_absolute_path_and_no_isolated_python(conduzione, text):
    for body in (conduzione, text):
        assert "C:/Users" not in body and "/c/Users" not in body and "C:\\Users" not in body
        assert not re.search(r"python3?\s+-I\b", body)


SAID = (
    ("written", "l'ho scritto/implementato io", "0.9"),
    ("read", "l'ho letto in un artefatto", "0.7"),
    ("told", "me l'hanno detto", "0.5"),
    ("believe", "credo, ricordo", "0.3"),
)


@pytest.mark.parametrize(("key", "phrase", "confidence"), SAID)
def test_conduzione_maps_each_said_phrase_to_its_key_and_confidence(conduzione, key, phrase, confidence):
    rows = [line for line in conduzione.split("\n") if f"`{key}`" in line]
    assert rows, key
    assert any(f"«{phrase}»" in row and confidence in row for row in rows), (key, rows)


def test_conduzione_has_the_confidence_question_and_exactly_four_said_keys(conduzione):
    assert "«L'hai visto o te l'hanno detto?»" in conduzione
    table = _section(conduzione, "## 3.")
    keys = re.findall(r"^\| `(written|read|told|believe)` \|", table, re.M)
    assert keys == ["written", "read", "told", "believe"]


def test_conduzione_has_the_opening_warning_and_the_blind_rule(conduzione):
    assert "dati personali di clienti finali" in conduzione
    assert "mai mostrare all'intervistato" in conduzione
    assert "«non lo so»" in conduzione  # una risposta valida: da' un gap, non un'invenzione


def test_conduzione_rereads_modules_and_criticality_for_q01_and_q02(conduzione):
    section = _section(conduzione, "## 4.")
    for needle in ("Q-01", "Q-02", "0", "1", "2", "3", "conferma", "criticality"):
        assert needle in section, needle


def _json_documents(body: str) -> list[dict]:
    documents = []
    for block in re.findall(r"```json\n(.*?)```", body, re.S):
        value = json.loads(block)
        if isinstance(value, dict) and "items" in value:
            documents.append(value)
    return documents


def test_conduzione_json_examples_validate_against_the_items_schema(conduzione):
    documents = _json_documents(conduzione)
    assert documents, "no items example in conduzione.md"
    for document in documents:
        assert validate_document("discovery-items", document) == [], document


def test_conduzione_has_one_items_example_per_type(conduzione):
    items = [item for document in _json_documents(conduzione) for item in document["items"]]
    topics = {item["topic"] for item in items if item.get("status", "declared") == "declared"}
    assert {"criticality", "architecture", "risk", "history", "perimeter"} <= topics, topics
    assert any(item.get("status") == "gap" and item.get("outcome") for item in items)
    assert any("quote" in item and "said" not in item for item in items), "a legacy-document example with a quote"
    assert any(item.get("said") for item in items)
    assert any(item["topic"] == "perimeter" and item["asset"]["section"] == "out_of_scope" for item in items)
    assert any(document.get("groups") for document in _json_documents(conduzione)), "a conflict group example"
    kinds = set()
    for item in items:
        part = item["anchor"]["file"].split("/")[2]  # as-is/discovery/<part>[/...]
        kinds.add("questionnaire" if part.startswith("questionnaire-") else part)
    assert {"interviews", "sources", "questionnaire"} <= kinds, kinds


def test_conduzione_items_in_examples_are_anchored_under_discovery(conduzione):
    for document in _json_documents(conduzione):
        for item in document["items"]:
            assert item["anchor"]["file"].startswith("as-is/discovery/"), item["key"]


def test_conduzione_outcomes_examples_use_the_closed_vocabulary(conduzione):
    parsed = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", conduzione, re.S)]
    outcomes = [
        document for document in parsed
        if isinstance(document, dict) and document and all(key.startswith("Q-") for key in document)
    ]
    assert len(outcomes) >= 2, "an outcomes example for the interview and one for the census"
    for document in outcomes:
        for qid, entry in document.items():
            assert re.fullmatch(r"Q-[A-Z0-9]+", qid), qid
            assert set(entry) <= {"to", "outcome", "session", "scope"}, entry
            assert entry["outcome"] in ("answered", "asked-no-answer", "not-asked-no-interlocutor"), entry
            assert ("session" in entry) == (entry["outcome"] == "asked-no-answer"), entry


def test_conduzione_documents_pandoc_for_the_form_and_the_assessment(conduzione):
    blocks = "\n".join(bash_blocks(conduzione))
    assert "command -v pandoc" in blocks
    assert re.search(r'pandoc "\$CTX_ROOT/as-is/discovery/questionnaire-P01\.md" -o ', blocks)
    assert re.search(r'pandoc "\$CTX_ROOT/as-is/discovery/assessment\.md" -o ', blocks)
    assert "canale ridotto al Markdown" in conduzione


def test_conduzione_documents_the_census_call(conduzione):
    blocks = "\n".join(bash_blocks(conduzione))
    for needle in ("gh api", "--paginate", "orgs/$ORG/repos", "asis_census_org_url", "asis_census_token_env"):
        assert needle in blocks, needle
    # sola lettura: nessun metodo che scrive, mai un token scritto in chiaro o stampato
    assert not re.search(r"gh api[^\n]*(-X|--method|-f |-F |--field|--input)", blocks)
    assert "mai" in conduzione and "token" in conduzione
    for shape in ("lista", "lista di liste", "NDJSON"):
        assert shape in conduzione, shape


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize(
    ("org_url", "expected"),
    (
        ("https://github.com/acme", "host=github.com org=acme token_env=CENSUS_TOKEN"),
        ("https://git.example.com/acme/", "host=git.example.com org=acme token_env=CENSUS_TOKEN"),
    ),
)
def test_conduzione_maps_the_org_url_onto_the_api_path_in_bash(conduzione, tmp_path, org_url, expected):
    block = next(b for b in bash_blocks(conduzione) if "asis_census_org_url" in b and "grep -oP" in b)
    cfg = tmp_path / "sdlc-local.json"
    cfg.write_text(
        json.dumps({"asis_census_org_url": org_url, "asis_census_token_env": "CENSUS_TOKEN"}), encoding="utf-8",
    )
    script = f'CTX_CFG="{cfg.as_posix()}"\n{block}'
    env = {**os.environ, "LC_ALL": "C.UTF-8"}  # `grep -P` vuole un locale UTF-8
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, encoding="utf-8", env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == expected, out.stdout
    assert "CENSUS_TOKEN=" not in out.stdout  # il nome della variabile si stampa, il suo valore mai
