"""`frontend-prepare` and `frontend-ingest` on the demo: what a slice reaches, the tags that name a secret, the lines of the
command (the final wave of Part 2 of plan 04b).

The demo keeps its pages and its scripts in one module (`fe/webapp`). A real webapp often splits them (`webapp/jsp`,
`webapp/js`: for a file that is not Java the module is the first two folders). `split` moves the two scripts of the demo to
the module `fe/webapp/js`, so that the pages and the scripts are two slices; `extracted4` is read-only, every test that
writes works on `copy_project(...)`.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from phase4_helpers import (
    append_lines, commit_to_code, copy_project, extract, extracted_copy, inventory_row, run_cli, screens, validation,
)
from phase6_helpers import citation
from sdlc_asis import bridge_frontend as bf
from sdlc_asis.egress import EGRESS_LOG

AT = datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc)
PAGES_SLICE = "of-legacy:fe/webapp"
SCRIPTS_SLICE = "of-legacy:fe/webapp/js"
WORK = "as-is/.work/frontend"
ORDINI = "@of-legacy/fe/webapp/ordini.jsp"
JS = "fe/webapp/js/ordine.js"
SCRIPTS = ["@of-legacy/fe/webapp/js/comune.js", "@of-legacy/fe/webapp/js/ordine.js"]
OUTSIDE = "outside the bought slices"


@pytest.fixture(scope="module")
def extracted4(post_phase3_project, tmp_path_factory):
    return extracted_copy(post_phase3_project, tmp_path_factory.mktemp("extracted4"))


def _split(root: Path) -> None:
    path = root / "as-is/inventory.jsonl"
    rows = [json.loads(line) for line in path.read_bytes().decode("utf-8").splitlines() if line.strip()]
    for row in rows:
        if row["path"].startswith("fe/webapp/js/"):
            row["module"] = "fe/webapp/js"
    path.write_bytes("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8"))


@pytest.fixture(scope="module")
def split(extracted4, tmp_path_factory):
    """(root, the run of `prepare` for the pages and the scripts of the demo as two slices)."""
    root = copy_project(extracted4, tmp_path_factory.mktemp("split"))
    _split(root)
    return root, bf.prepare(root, slices=[PAGES_SLICE, SCRIPTS_SLICE], now=lambda: AT)


def _payload(entry: dict) -> str:
    return Path(entry["payload_path"]).read_bytes().decode("utf-8")


def _block(text: str, name: str) -> str:
    lines = text.splitlines()
    start = lines.index(f"=== {name} ===") + 1
    stop = next((number for number in range(start, len(lines)) if lines[number].startswith("=== ")), len(lines))
    return "\n".join(lines[start:stop])


def _validation_block(entry: dict) -> str:
    return _block(_payload(entry), f"as-is/fe/validation-rules.json#{entry['slice']}")


# -- a slice that holds only the scripts ----------------------------------------------------------------------------


def test_the_slice_of_the_scripts_reaches_the_screens_that_include_them_and_their_server_rules(split):
    root, run = split
    pages, scripts = run.args["slices"]
    assert (pages["slice"], scripts["slice"]) == (PAGES_SLICE, SCRIPTS_SLICE)
    assert scripts["sources"] == SCRIPTS  # the only files it may cite
    including = sorted(
        entry["id"][3:] for entry in screens(root)["screens"] if set(entry["scripts"]) & set(SCRIPTS)
    )
    assert including and len(including) < len(pages["screens"])  # menu.jsp includes none
    assert scripts["screens"] == including  # the pages of another slice, by their ids without SC:
    assert {"AS-ORDINI-004", "AS-ORDINI-011"} <= set(scripts["server_rules"])
    assert scripts["server_rules"] == sorted(scripts["server_rules"])


def test_the_validation_entries_of_the_scripts_slice_are_those_of_the_screens_it_reaches(split):
    _root, run = split
    _pages, scripts = run.args["slices"]
    block = _validation_block(scripts)
    for needle in ("controllaOrdine", "MAX_QTA_RIGA", "9999", "controllaCliente", "LUNGHEZZA_PIVA", "ordini.jsp"):
        assert needle in block, needle
    assert OUTSIDE not in block  # both scripts are in the slice
    headers = [line[4:-4] for line in _payload(scripts).splitlines() if line.startswith("=== ") and line.endswith(" ===")]
    assert headers == [f"as-is/fe/validation-rules.json#{SCRIPTS_SLICE}", bf.RULES_SOURCE, *SCRIPTS]


# -- a slice that holds only the pages ------------------------------------------------------------------------------


def test_the_pages_slice_carries_no_condition_and_no_constant_of_the_scripts_it_did_not_buy(split):
    _root, run = split
    pages, _scripts = run.args["slices"]
    assert pages["sources"] == [name for name in pages["screens"]] and len(pages["server_rules"]) == 80
    block = _validation_block(pages)
    assert OUTSIDE in block and "controllaOrdine" in block  # the function is there, by its id
    for needle in ("MAX_QTA_RIGA", "9999", "LUNGHEZZA_PIVA", "conditions", "constants"):
        assert needle not in block, needle


def test_with_one_module_the_pages_slice_shows_the_conditions_and_the_constants_as_before(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    run = bf.prepare(root, slices=[PAGES_SLICE], now=lambda: AT)
    (entry,) = run.args["slices"]
    block = _validation_block(entry)
    assert OUTSIDE not in block and "MAX_QTA_RIGA" in block and "9999" in block


# -- the ingest takes the screens that the slice reaches --------------------------------------------------------------


def test_ingest_takes_a_rule_and_a_state_of_a_screen_of_another_slice(split, tmp_path):
    root = copy_project(split[0], tmp_path)
    rule = {
        "slice": SCRIPTS_SLICE, "screens": [ORDINI],
        "statement": "WHEN the quantity of an order row is above 9999 THE SYSTEM SHALL refuse the form in the browser",
        "given": "the form of a new order", "when": "the quantity of a row is above 9999", "then": "the form is not sent",
        "confidence": 0.9, "citations": [citation(JS, 17)], "conflicts_with": ["AS-ORDINI-011"],
        "conflict_group": "quantity-limit",
    }
    state = {
        "slice": SCRIPTS_SLICE, "screen": "SC:" + ORDINI, "name": "Quantity above the limit",
        "description": "The row is marked and the form does not leave.", "citations": [citation(JS, 17)],
    }
    result = root / WORK / "result.json"
    result.write_text(json.dumps({"rules": [rule], "states": [state]}), "utf-8")
    outcome = bf.ingest(root, result, now=lambda: AT)
    assert (outcome.created, outcome.revised, outcome.rejected) == (2, 1, [])
    proposals = json.loads((root / WORK / "proposals.json").read_text("utf-8"))["proposals"]
    created = [item["claim"] for item in proposals if item["action"] == "create"]
    assert created[0]["scope"] == {"repos": ["of-legacy"], "modules": ["fe/webapp/js"], "screens": [ORDINI]}
    assert created[0]["conflict_group"] == "cg#quantity-limit" and created[1]["scope"]["screens"] == [ORDINI]


# -- a secret in a tag of a page ----------------------------------------------------------------------------------------


CONFIG_PAGE = """<%@ page contentType="text/html;charset=UTF-8" %>
<%@ taglib prefix="c" uri="http://java.sun.com/jsp/jstl/core" %>
<html><head><title>Configurazione</title>
<meta name="api-key" content="AKIAABCDEFGHIJKLMNOP">
</head><body>
<c:set var="dbPassword" value="hunter2xyz99"/>
<jsp:setProperty name="db" property="password" value="s3cr3tPwd"/>
<c:set var="titolo" value="Ordini"/>
</body></html>
"""
SECRETS = ("hunter2xyz99", "s3cr3tPwd", "AKIAABCDEFGHIJKLMNOP")


@pytest.fixture(scope="module")
def with_tags(extracted4, tmp_path_factory):
    """(root, the run, the lines the run added to the egress log): the demo plus a page with three secrets in tags."""
    root = copy_project(extracted4, tmp_path_factory.mktemp("with_tags"))
    commit_to_code(root, {"fe/webapp/cfg.jsp": CONFIG_PAGE.encode("utf-8")})
    append_lines(root / "as-is/inventory.jsonl", [inventory_row("fe/webapp/cfg.jsp", "jsp", module="fe/webapp")])
    extract(root)
    before = (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()
    run = bf.prepare(root, slices=[PAGES_SLICE], now=lambda: AT)
    after = (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()
    return root, run, [json.loads(line) for line in after[len(before):]]


def test_no_secret_of_a_tag_reaches_the_payload_or_args(with_tags):
    root, run, _added = with_tags
    text = _payload(run.args["slices"][0])
    for secret in SECRETS:
        assert secret not in text and secret not in run.path.read_bytes().decode("utf-8"), secret
        assert secret not in (root / EGRESS_LOG).read_bytes().decode("utf-8")
    assert text.count("‹SECRET#") == 3 and '<c:set var="titolo" value="Ordini"/>' in text
    assert '<meta name="api-key" content="‹SECRET#1›">' in text  # the numbers are in the order of the page
    assert '<c:set var="dbPassword" value="‹SECRET#2›"/>' in text
    assert '<jsp:setProperty name="db" property="password" value="‹SECRET#3›"/>' in text


def test_the_redaction_of_the_tags_is_counted_in_the_egress_log(with_tags):
    _root, run, added = with_tags
    payload_line, tags_line = added
    assert (payload_line["prompt"], payload_line["redactions"], payload_line["blocked"]) == (bf.PROMPT_NAME, {}, False)
    assert tags_line["prompt"] == bf.TAGS_PROMPT == f"{bf.PROMPT_NAME}:tags"
    assert tags_line["redactions"] == {"SECRET": 3} and tags_line["blocked"] is False
    assert tags_line["sources"] == ["@of-legacy/fe/webapp/cfg.jsp"]
    assert tags_line["payload_sha256"] == payload_line["payload_sha256"] == run.args["slices"][0]["payload_sha256"]


def test_prepare_says_how_many_secrets_of_tags_it_redacted(with_tags):
    _root, run, _added = with_tags
    assert run.notes == (
        f"note: {PAGES_SLICE}: 3 secret value(s) in JSP tags redacted before the egress filter (it does not read these tags)",
    )


def test_the_demo_has_no_tag_to_redact_and_adds_one_log_line(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    before = (root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()
    run = bf.prepare(root, slices=[PAGES_SLICE], now=lambda: AT)
    assert len((root / EGRESS_LOG).read_bytes().decode("utf-8").splitlines()) == len(before) + 1
    assert run.notes == () and run.warnings == ()


# -- the lines of frontend-prepare ----------------------------------------------------------------------------------------


def _out(done) -> list[str]:
    return done.stdout.decode("utf-8", "replace").splitlines()


def _err(done) -> list[str]:
    return done.stderr.decode("utf-8", "replace").splitlines()


def test_prepare_prints_the_number_of_server_rules_sent_for_each_slice(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    done = run_cli("frontend-prepare", root, "--slices", PAGES_SLICE)
    assert done.returncode == 0, done.stderr
    lines = _out(done)
    assert lines[0] == f"wrote {WORK}/args.json" and lines[1].startswith("estimate:") and lines[2].startswith("with agent")
    assert lines[3:] == [f"{PAGES_SLICE}: 80 server rule(s) sent"] and _err(done) == []


FORM_PAGE = """<html><head><title>Nota</title></head><body>
<form action="nota.jsp" method="post" onsubmit="return controllaNota(this)">
<input type="text" name="testo" value="">
</form>
<script>
function controllaNota(f) {
  if (f.testo.value.length > 200) { return false; }
  return true;
}
</script>
</body></html>
"""
PLAIN_PAGE = '<html><head><title>Info</title></head><body><a href="menu.jsp">menu</a></body></html>\n'


def test_a_slice_with_a_form_and_no_server_rule_gets_a_warning_and_one_without_a_form_does_not(extracted4, tmp_path):
    root = copy_project(extracted4, tmp_path)
    commit_to_code(root, {"fe/note/nota.jsp": FORM_PAGE.encode("utf-8"), "fe/plain/info.jsp": PLAIN_PAGE.encode("utf-8")})
    append_lines(root / "as-is/inventory.jsonl", [inventory_row("fe/note/nota.jsp", "jsp"), inventory_row("fe/plain/info.jsp", "jsp")])
    extract(root)
    assert any(form["screen"].endswith("fe/note/nota.jsp") for form in validation(root)["forms"])
    done = run_cli("frontend-prepare", root, "--slices", f"of-legacy:fe/note,of-legacy:fe/plain,{PAGES_SLICE}")
    assert done.returncode == 0, done.stderr
    assert _out(done)[3:] == [
        "of-legacy:fe/note: 0 server rule(s) sent", "of-legacy:fe/plain: 0 server rule(s) sent",
        f"{PAGES_SLICE}: 80 server rule(s) sent",
    ]
    assert _err(done) == ["warning: of-legacy:fe/note: no server rules reached (the pages import no Java class)"]


BARE_FORM_PAGE = """<html><head><title>Nota</title></head><body>
<form action="nota.jsp" method="post">
<input type="text" name="testo" maxlength="200" required>
</form>
</body></html>
"""


def test_the_warning_counts_the_forms_of_the_screens_with_or_without_onsubmit(extracted4, tmp_path):
    # a form with `maxlength` and `required` and no `onsubmit` has no entry in validation-rules.json, but the model can
    # still derive rules from its fields: a slice of such pages that reaches no server rule gets the warning too
    root = copy_project(extracted4, tmp_path)
    commit_to_code(root, {"fe/bare/nota.jsp": BARE_FORM_PAGE.encode("utf-8"), "fe/plain/info.jsp": PLAIN_PAGE.encode("utf-8")})
    append_lines(root / "as-is/inventory.jsonl", [inventory_row("fe/bare/nota.jsp", "jsp"), inventory_row("fe/plain/info.jsp", "jsp")])
    extract(root)
    assert not any(form["screen"].endswith("fe/bare/nota.jsp") for form in validation(root)["forms"])
    assert any(screen["forms"] for screen in screens(root)["screens"] if screen["path"] == "fe/bare/nota.jsp")
    done = run_cli("frontend-prepare", root, "--slices", "of-legacy:fe/bare,of-legacy:fe/plain")
    assert done.returncode == 0, done.stderr
    assert _out(done)[3:] == ["of-legacy:fe/bare: 0 server rule(s) sent", "of-legacy:fe/plain: 0 server rule(s) sent"]
    assert _err(done) == ["warning: of-legacy:fe/bare: no server rules reached (the pages import no Java class)"]
