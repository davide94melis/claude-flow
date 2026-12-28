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
  spec e la domanda di confidenza (R03-80), gli esempi JSON del file di item validano contro lo schema, il blocco
  unico del censimento (R03-75) gira davvero in bash con un `gh` finto: il token passa per ambiente e non compare
  mai in argv, in output o nei file, e la chiamata e' di sola lettura.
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
    # un landscape assente e' l'unico motivo che non sta su stdout: solo la riga `error:` su stderr
    assert "se manca `landscape.yaml` lo stdout è vuoto" in gate_step
    assert "la riga `error:` su stderr" in gate_step
    assert "landscape assente solo su stderr" in _section(text, "## Gate")


def test_the_gate_table_lists_the_pauses_and_the_start_condition_of_the_chain(text):
    gate = _section(text, "## Gate")
    for needle in ("⏸ Proposte", "⏸ Perimetro", "⏸ Rete", "⏸ Commit", "catena 1-7", "`apply --accept`"):
        assert needle in gate, needle


def test_step_6_asks_for_an_explicit_confirmation_and_the_gate_table_has_the_network_gate(text):
    steps = passi(text)
    step = steps[steps.index("**6. "):steps.index("**7. ")]
    assert "conferma esplicita" in step and "AskUserQuestion" in step
    assert step.index("AskUserQuestion") < step.index("blocco unico")  # si chiede prima di lanciare la rete
    row = next(line for line in _section(text, "## Gate").split("\n") if line.startswith("| ⏸ Rete"))
    assert "gh api" in row and "conferma esplicita" in row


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
    # sola lettura: nessun metodo che scrive e nessun corpo (i test sotto lo provano anche su argv)
    assert not re.search(r"gh api[^\n>|]*(-X|--method|-f |-F |--field|--raw-field|--input)", blocks)  # fino al redirect
    for shape in ("lista", "lista di liste", "NDJSON"):
        assert shape in conduzione, shape


def test_the_census_is_one_self_contained_block_and_step_6_says_so(conduzione, text):
    # ogni chiamata della skill e' una shell a se': leggere le chiavi, costruire il percorso e chiamare `gh` stanno
    # nello stesso blocco, e la cartella di lavoro si crea prima del redirect dell'export
    with_gh = [b for b in bash_blocks(conduzione) if "gh api" in b]
    assert len(with_gh) == 1
    block = with_gh[0]
    for needle in ("asis_census_org_url", "asis_census_token_env", "grep -oP", "GH_TOKEN", "GH_ENTERPRISE_TOKEN"):
        assert needle in block, needle
    assert block.index('mkdir -p "$CTX_ROOT/as-is/.work/discovery"') < block.index('> "$EXPORT"')
    others = [b for b in bash_blocks(conduzione) if b != block]
    assert not [b for b in others if re.search(r"\$(HOST|ORG|TOKEN_ENV)\b", b)]
    assert "blocco unico del punto 8" in passi(text)


# Il blocco del censimento gira in bash con un `gh` finto in testa al PATH. Si salta se manca `bash`, o se il suo
# `grep` non ha `-P` (PCRE: il blocco legge `.sdlc-local.json` con `grep -oP`, come il blocco «Contesto as-is»).
def _bash_can_grep_pcre() -> bool:
    if shutil.which("bash") is None:
        return False
    probe = subprocess.run(
        ["bash", "-c", "echo ab | grep -oP 'a\\Kb'"], capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "LC_ALL": "C.UTF-8"},
    )
    return probe.returncode == 0 and probe.stdout.strip() == "b"


SENTINEL = "ghp_SENTINEL0123456789abcdefTOKEN"
STUB_GH = """#!/bin/sh
printf '%s\\n' "$@" > "$STUB_DIR/argv.txt"
if [ "$GH_TOKEN" = "$STUB_SENTINEL" ]; then echo GH_TOKEN > "$STUB_DIR/token-var.txt"
elif [ "$GH_ENTERPRISE_TOKEN" = "$STUB_SENTINEL" ]; then echo GH_ENTERPRISE_TOKEN > "$STUB_DIR/token-var.txt"
else echo none > "$STUB_DIR/token-var.txt"; fi
[ -n "$STUB_FAIL" ] && exit 1
echo '[{"name": "ordini-web", "clone_url": "https://git.example.com/acme/ordini-web.git"}]'
echo '[{"name": "fatture-batch", "clone_url": "https://git.example.com/acme/fatture-batch.git"}]'
"""
WRITING_FLAGS = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input")
EXPORT_REL = ("as-is", ".work", "discovery", "census-acme.json")
needs_bash = pytest.mark.skipif(not _bash_can_grep_pcre(), reason="bash with a grep that has -P is not available")


def _run_census_block(
    conduzione, tmp_path, *, org_url, token_env="CENSUS_TOKEN", token=SENTINEL, fail=False, locale="C.UTF-8",
):
    """Il blocco di `gh api` in un progetto vuoto, con un `gh` finto davanti a ogni altro: `(esito, progetto, stub)`.

    `locale=None` toglie dall'ambiente ogni variabile di locale: e' la shell di Git Bash con `LANG` vuoto, dove
    `grep -P` si rifiuta di girare se il blocco non fissa il suo locale (C7).
    """
    block = next(b for b in bash_blocks(conduzione) if "gh api" in b)
    project = tmp_path / "project"
    project.mkdir()
    stub = tmp_path / "stub"
    (stub / "bin").mkdir(parents=True)
    gh = stub / "bin" / "gh"
    gh.write_bytes(STUB_GH.encode("utf-8"))  # LF anche su Windows
    gh.chmod(0o755)
    cfg = project / ".sdlc-local.json"
    cfg.write_bytes(json.dumps({"asis_census_org_url": org_url, "asis_census_token_env": token_env}).encode("utf-8"))
    dropped = ("GH_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_TOKEN", "CENSUS_TOKEN")
    if locale is None:
        dropped += ("LC_ALL", "LC_CTYPE", "LANG", "LANGUAGE")
    env = {key: value for key, value in os.environ.items() if key not in dropped}
    env.update(PATH=f"{stub / 'bin'}{os.pathsep}{os.environ['PATH']}", STUB_DIR=stub.as_posix(), STUB_SENTINEL=SENTINEL)
    if locale is not None:
        env["LC_ALL"] = locale
    if token is not None:
        env["CENSUS_TOKEN"] = token
    if fail:
        env["STUB_FAIL"] = "1"
    script = f'CTX_CFG="{cfg.as_posix()}"\nCTX_ROOT="{project.as_posix()}"\n{block}'
    out = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, encoding="utf-8", env=env, cwd=tmp_path,
    )
    return out, project, stub


def _tree_text(root) -> str:
    return "\n".join(
        path.read_bytes().decode("utf-8", "replace") for path in sorted(root.rglob("*")) if path.is_file()
    )


@needs_bash
@pytest.mark.parametrize(
    ("org_url", "host", "token_var"),
    (
        ("https://github.com/acme", "github.com", "GH_TOKEN"),
        ("https://git.example.com/acme/", "git.example.com", "GH_ENTERPRISE_TOKEN"),
    ),
)
def test_the_census_block_is_read_only_and_never_leaks_the_token(conduzione, tmp_path, org_url, host, token_var):
    out, project, stub = _run_census_block(conduzione, tmp_path, org_url=org_url)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines()[0] == f"host={host} org=acme"  # the name of the token variable is never printed
    # un progetto di gradino ③: la cartella di lavoro non c'era e il blocco la crea
    export = project.joinpath(*EXPORT_REL)
    assert export.is_file(), "the export file was not written"
    assert "ordini-web" in export.read_bytes().decode("utf-8")
    # il token e' arrivato a `gh`, per ambiente e nella variabile giusta per l'host...
    assert (stub / "token-var.txt").read_text(encoding="utf-8").strip() == token_var
    # ...e non compare in stdout, stderr, argv, nell'export, ne' in nessun file del progetto
    argv = (stub / "argv.txt").read_bytes().decode("utf-8").splitlines()
    for seen in (out.stdout, out.stderr, "\n".join(argv), export.read_bytes().decode("utf-8"), _tree_text(project)):
        assert SENTINEL not in seen
    # sola lettura: `api --hostname <host> --paginate orgs/acme/repos?...`, senza metodo, campi o corpo
    assert argv[:3] == ["api", "--hostname", host], argv
    assert argv[3] == "--paginate" and argv[4].startswith("orgs/acme/repos?") and len(argv) == 5, argv
    assert not set(argv) & set(WRITING_FLAGS)


@needs_bash
def test_the_census_block_stops_when_the_token_variable_is_not_set(conduzione, tmp_path):
    out, project, stub = _run_census_block(conduzione, tmp_path, org_url="https://github.com/acme", token=None)
    assert out.returncode == 1
    assert "asis_census_token_env" in out.stderr and "non è impostata" in out.stderr
    assert "CENSUS_TOKEN" not in out.stderr + out.stdout  # E2: neither the name nor the value is ever echoed
    assert not (stub / "argv.txt").exists(), "gh must not be called without a token"
    assert not project.joinpath(*EXPORT_REL).exists()


@needs_bash
def test_the_census_block_refuses_a_token_variable_name_that_is_not_a_name(conduzione, tmp_path):
    out, project, stub = _run_census_block(
        conduzione, tmp_path, org_url="https://github.com/acme", token_env="A[$(touch PWNED)]",
    )
    assert out.returncode == 1 and "nome di una variabile" in out.stderr
    assert not (tmp_path / "PWNED").exists() and not (stub / "argv.txt").exists()


@needs_bash
@pytest.mark.parametrize(
    "pasted",
    (
        SENTINEL,  # a GitHub token pasted where the name of the variable goes: a valid identifier by shape
        "github_pat_11ABCDEFG0123456789abcdefghijklmnopqrstuv",
        "glpat-abcdefghijklmnopqrst",
        "xoxb-1234567890-abcdefghij",
        "A" * 65,  # longer than any name of a variable
    ),
)
def test_the_census_block_never_echoes_a_token_pasted_as_the_variable_name(conduzione, tmp_path, pasted):
    out, project, stub = _run_census_block(conduzione, tmp_path, org_url="https://github.com/acme", token_env=pasted)
    assert out.returncode == 1 and "non è il nome di una variabile" in out.stderr
    assert pasted not in out.stdout + out.stderr and SENTINEL not in out.stdout + out.stderr
    assert not (stub / "argv.txt").exists() and not project.joinpath(*EXPORT_REL).exists()


@needs_bash
def test_the_census_block_runs_with_an_empty_locale(conduzione, tmp_path):
    # Git Bash with an empty LANG: `grep -P` aborts unless the block sets its own locale, and the block then blames the url
    out, project, stub = _run_census_block(conduzione, tmp_path, org_url="https://github.com/acme", locale=None)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines()[0] == "host=github.com org=acme"
    assert project.joinpath(*EXPORT_REL).is_file() and (stub / "argv.txt").exists()


def test_the_census_greps_set_their_own_locale_and_the_prose_tells_what_an_empty_ctx_root_can_mean(conduzione, text):
    block = next(b for b in bash_blocks(conduzione) if "gh api" in b)
    greps = [line for line in block.split("\n") if "grep -oP" in line]
    assert len(greps) == 2 and all("LC_ALL=C.UTF-8 grep -oP" in line for line in greps)
    for body in (conduzione, passi(text)):
        assert "LC_ALL=C.UTF-8" in body and "CTX_ROOT" in body and "grep -P" in body


@needs_bash
@pytest.mark.parametrize("org_url", ("https://github.com", "https://github.com/"))
def test_the_census_block_needs_the_organization_in_the_url(conduzione, tmp_path, org_url):
    out, _, stub = _run_census_block(conduzione, tmp_path, org_url=org_url)
    assert out.returncode == 1 and "non contiene l'organizzazione" in out.stderr
    assert not (stub / "argv.txt").exists()


@needs_bash
def test_the_census_block_leaves_no_export_when_gh_fails(conduzione, tmp_path):
    out, project, _ = _run_census_block(conduzione, tmp_path, org_url="https://github.com/acme", fail=True)
    assert out.returncode == 1 and "nessun export scritto" in out.stderr
    assert not project.joinpath(*EXPORT_REL).exists()
    assert SENTINEL not in out.stdout + out.stderr


# --- la prosa allineata alla CLI (round 1 della revisione) --------------------------------------------------------


def test_a_rejected_proposal_is_not_said_to_be_permanent(text):
    steps = passi(text)
    # una proposta respinta non entra nel ledger e puo' tornare al `discovery-propose` dopo: e' permanente solo la riga
    assert "in modo permanente" not in steps
    assert "può riproporlo" in steps
    assert "(quella sì è permanente)" in steps and "`as-is/decisions.md`" in steps


def test_the_manifest_without_discovery_is_described_as_the_cli_behaves(text):
    # solo item senza perimetro: manifest senza `discovery`; primo apply tutto respinto: nessun manifest
    assert "solo item senza perimetro" in text
    assert "non scrive nessun manifest" in text
    assert "totalmente respinto su un progetto nuovo" in text


def test_the_star_of_contaminated_is_always_quoted(text, conduzione):
    for body in (text, conduzione):
        assert '--contaminated "*"' in body
        assert not re.search(r"--contaminated\s+\*", body)
        assert "<aree|*>" not in body
        assert not re.search(r"(?:o|in) `\*`", body)


def test_step_6_writes_the_outcomes_file_with_write_before_discovery_outcomes(text):
    steps = passi(text)
    step = steps[steps.index("**6. "):steps.index("**7. ")]
    assert step.index("tool Write") < step.index('sdlc-asis.py" discovery-outcomes')
    assert "outcomes-B01.json" in step and "Q-01" in step and "not-asked-no-interlocutor" in step
    assert step.index("discovery-questionnaire") < step.index("tool Write")  # gli id delle domande esistono dopo


def test_conduzione_documents_area_as_optional_and_the_gap_keys(conduzione):
    keys = _section(conduzione, "## 5.")
    assert "- `area`: facoltativa" in keys and "solo quando quella di default è sbagliata" in keys
    assert "- `status`, `outcome`, `session`:" in keys
    assert "`asked-no-answer`" in keys and "`not-asked-no-interlocutor`" in keys
    # nessun esempio sovrascrive l'area di default senza ragione (un cron non e' storia)
    for document in _json_documents(conduzione):
        assert all("area" not in item for item in document["items"]), document
