"""Plan 03, Task 9 - steps 2 and 3 of phase 0: stored documents, authorizations and the offline census.

A legacy document is stored redacted, with the payload the model will read and one line in the egress log;
an authorization is stored redacted and nothing else (DP03-10). A census export is normalized offline into
rows, stored as ``sources/census-<source>.md`` and turned into one perimeter item per row (DP03-11). The last
test follows the census claims through propose, apply and the landscape projection: with nobody to ask,
the perimeter is ``degraded-3`` and nothing is granted.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from sdlc_asis import discovery_answers, discovery_sources, rules
from sdlc_asis.discovery_landscape import project_landscape
from sdlc_asis.discovery_propose import ITEMS_GLOB, PROPOSALS_PATH, build_proposals, propose
from sdlc_asis.discovery_sources import (
    AUTHORIZATIONS_DIR,
    LEGACY_PROMPT,
    SOURCES_DIR,
    CensusRow,
    SourceError,
    StoredSource,
    census_items,
    load_census_export,
    normalize_census,
    render_census,
    store_census,
    store_document,
)
from sdlc_asis.egress import EGRESS_LOG, EgressBlocked, Redaction
from sdlc_asis.ledger import project_last_rev, read_jsonl
from sdlc_asis.schemas import load_schema, validate_document
from sdlc_asis.spans import span_text
from sdlc_asis.writer import apply_proposals

DATE = "2026-12-01"
SOURCE = "gh-2026"
CENSUS_PATH = f"{SOURCES_DIR}/census-{SOURCE}.md"
PAYLOAD_DIR = "as-is/.work/discovery"
EMAIL = "mario.verdi@example.com"
PHONE = "0612345678"


def fixed_now() -> datetime:
    return datetime(2026, 12, 24, 10, 30, tzinfo=timezone.utc)


def never_called() -> datetime:
    raise AssertionError("the clock is not read for this call")


LEGACY_TEXT = (
    "Verbale di avvio\n"
    f"Referente: {EMAIL}\n"
    f"Telefono: {PHONE}\n"
    "Il batch di fatturazione gira ogni notte.\n"
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    return project


def legacy(root: Path, **overrides) -> StoredSource:
    arguments = {
        "kind": "legacy", "slug": "verbale-avvio-2019", "title": "Verbale di avvio 2019", "doc_date": "2019-05-06",
        "text": LEGACY_TEXT, "now": fixed_now,
    }
    arguments.update(overrides)
    return store_document(root, **arguments)


def text_of(root: Path, rel: str) -> str:
    return (root / rel).read_bytes().decode("utf-8")


def tree(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def log_entries(root: Path) -> list[dict]:
    path = root / EGRESS_LOG
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_bytes().decode("utf-8").split("\n") if line]


def lines_of(text: str) -> list[str]:
    return text[:-1].split("\n") if text.endswith("\n") else text.split("\n")


# ---------------------------------------------------------------------------
# a legacy document
# ---------------------------------------------------------------------------


def test_a_legacy_document_is_stored_redacted_under_a_fixed_header(root: Path) -> None:
    stored = legacy(root)

    assert stored == StoredSource(
        path=f"{SOURCES_DIR}/verbale-avvio-2019.md",
        payload_path=f"{PAYLOAD_DIR}/payload-verbale-avvio-2019.txt",
        redactions={"EMAIL": 1, "PHONE": 1},
    )
    raw = (root / stored.path).read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")
    lines = lines_of(raw.decode("utf-8"))
    assert lines[:5] == ["# Verbale di avvio 2019", "", "Documento: verbale-avvio-2019", "Data: 2019-05-06", ""]
    original = lines_of(LEGACY_TEXT)
    assert len(lines) == 5 + len(original)
    assert lines[5] == original[0]
    assert EMAIL not in raw.decode("utf-8") and PHONE not in raw.decode("utf-8")
    assert "‹EMAIL#1›" in lines[6] and "‹PHONE#1›" in lines[7]


def test_the_payload_is_the_stored_file_under_its_real_path_so_the_citations_agree(root: Path) -> None:
    stored = legacy(root)

    file_lines = lines_of(text_of(root, stored.path))
    payload = text_of(root, stored.payload_path)
    payload_lines = payload.split("\n")
    assert payload_lines[0] == f"=== {stored.path} ==="
    assert payload_lines[1:-1] == [f"{number}| {line}" for number, line in enumerate(file_lines, start=1)]
    assert f"6| {file_lines[5]}" in payload_lines  # R03-56: the line cited as L6 is line 6 of the file
    assert EMAIL not in payload and PHONE not in payload


def test_the_egress_log_gets_one_line_and_never_the_content(root: Path) -> None:
    stored = legacy(root)

    (entry,) = log_entries(root)
    assert entry["prompt"] == LEGACY_PROMPT == "discovery-legacy-doc"
    assert entry["prompt_version"] == "1"
    assert entry["at"] == "2026-12-24T10:30:00Z"
    assert entry["sources"] == [stored.path]
    assert entry["blocked"] is False
    assert entry["payload_sha256"] == hashlib.sha256((root / stored.payload_path).read_bytes()).hexdigest()
    log = text_of(root, EGRESS_LOG)
    assert EMAIL not in log and PHONE not in log and "Referente" not in log
    assert tree(root) == sorted([stored.path, stored.payload_path, EGRESS_LOG])


def test_the_text_is_normalized_before_it_is_redacted(root: Path) -> None:
    stored = legacy(root, text="\ufeffriga uno\r\nriga due\rriga tre")

    lines = lines_of(text_of(root, stored.path))
    assert lines[5:] == ["riga uno", "riga due", "riga tre"]
    assert (root / stored.path).read_bytes().endswith(b"riga tre\n")


def test_store_document_keeps_lines_with_multiline_redactions(root: Path) -> None:
    source = (
        "Dati di esempio\n"
        "INSERT INTO clienti (nome, email) VALUES\n"
        "  ('Mario Rossi', 'mario.rossi@example.org'),\n"
        "  ('Anna Verdi', 'anna.verdi@example.org');\n"
        "Chiave di servizio:\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n"
        "KUpRKfFLfRYC9AIKjbJTWit+CqvjWYzvQwECAwEAAQJAIJLixBy2qpFoS4DSmoEm\n"
        "-----END RSA PRIVATE KEY-----\n"
        "Fine del documento\n"
    )

    stored = legacy(root, text=source)

    body = lines_of(text_of(root, stored.path))[5:]
    assert len(body) == len(lines_of(source)), body
    assert "mario.rossi" not in "\n".join(body) and "MIIBOgIBAAJB" not in "\n".join(body)
    assert body[0] == "Dati di esempio" and body[-1] == "Fine del documento"


def test_the_whole_stored_text_is_redacted_the_title_too(root: Path) -> None:
    stored = legacy(root, title=f"Contatti {EMAIL}")

    first = lines_of(text_of(root, stored.path))[0]
    assert EMAIL not in first and "‹EMAIL#" in first
    assert stored.redactions["EMAIL"] == 2  # the title and the line of the referent


def test_a_stored_document_is_read_by_propose_as_a_legacy_document(root: Path) -> None:
    stored = legacy(root)
    item = {
        "key": "arch-verbale-batch", "topic": "architecture",
        "statement": "Il batch di fatturazione gira ogni notte.",
        "anchor": {"file": stored.path, "locator": "L9"}, "quote": "gira ogni notte",
    }
    items = root / ITEMS_GLOB.replace("*", "verbale")
    items.parent.mkdir(parents=True, exist_ok=True)
    items.write_bytes(json.dumps({"items": [item]}).encode("utf-8"))

    plan = build_proposals(root)

    (proposal,) = plan.proposals
    assert proposal.claim["declared_by"] == {
        "kind": "document", "title": "Verbale di avvio 2019", "doc_date": "2019-05-06", "slug": "verbale-avvio-2019",
    }
    (fact,) = proposal.facts
    assert (fact["extractor"], fact["method"], fact["confidence"]) == ("legacy-doc", "legacy-doc", 0.3)


def test_a_blocked_payload_writes_nothing_and_says_which_document(root: Path, monkeypatch) -> None:
    def blocked(*args, **kwargs):
        raise EgressBlocked({"SECRET": 1})

    monkeypatch.setattr(discovery_sources, "build_payload", blocked)

    with pytest.raises(SourceError) as raised:
        legacy(root)

    assert "verbale-avvio-2019" in str(raised.value) and "SECRET=1" in str(raised.value)
    assert not any(root.rglob("*"))  # not even a folder


def test_a_real_block_on_the_name_keeps_the_audit_line_and_stores_nothing(root: Path) -> None:
    slug = f"verbale-{PHONE}"

    with pytest.raises(SourceError) as raised:
        legacy(root, slug=slug, text="Una riga senza dati.\n")

    message = str(raised.value)
    assert slug in message and "file name" in message and "PHONE=1" in message
    (entry,) = log_entries(root)
    assert entry["blocked"] is True and entry["prompt"] == LEGACY_PROMPT
    assert PHONE not in text_of(root, EGRESS_LOG)
    assert tree(root) == [EGRESS_LOG]  # no source, no payload: only the trace of the attempt


def test_an_unwritable_egress_log_is_a_source_error(root: Path) -> None:
    (root / "as-is").mkdir()
    (root / "as-is" / "egress-log.jsonl").mkdir()  # a folder where the log should be

    with pytest.raises(SourceError, match="egress log"):
        legacy(root)

    assert tree(root) == []


def test_a_stored_document_is_never_overwritten(root: Path) -> None:
    stored = legacy(root)
    before = {rel: (root / rel).read_bytes() for rel in tree(root)}

    with pytest.raises(SourceError, match="already exists"):
        legacy(root, text="Un altro testo.\n")

    assert {rel: (root / rel).read_bytes() for rel in tree(root)} == before  # no second log line either
    assert (root / stored.path).is_file()


# ---------------------------------------------------------------------------
# an authorization
# ---------------------------------------------------------------------------


def authorization(root: Path, **overrides) -> StoredSource:
    arguments = {
        "kind": "authorization", "slug": "accesso-repo-of-legacy", "title": "Accesso in sola lettura",
        "doc_date": "2026-11-18", "text": f"Il responsabile ({EMAIL}) autorizza la lettura del sorgente.\n",
        "now": never_called,
    }
    arguments.update(overrides)
    return store_document(root, **arguments)


def test_an_authorization_is_stored_redacted_with_no_payload_and_no_log(root: Path) -> None:
    stored = authorization(root)

    assert stored == StoredSource(
        path="as-is/discovery/authorizations/accesso-repo-of-legacy.md", payload_path=None, redactions={"EMAIL": 1},
    )
    lines = lines_of(text_of(root, stored.path))
    assert lines[:4] == ["# Accesso in sola lettura", "", "Data: 2026-11-18", ""]  # no 'Documento:' line
    assert len(lines) == 5 and EMAIL not in lines[4]
    assert tree(root) == [stored.path]  # no payload, no .work, no log


def test_the_authorizations_folder_is_the_one_of_the_rules() -> None:
    assert AUTHORIZATIONS_DIR is rules.AUTHORIZATIONS_DIR  # imported, not spelled again (R03-60)
    assert discovery_sources.item_key is discovery_answers.item_key  # one key helper for every producer (R03-52)


def test_an_authorization_that_still_matches_after_redaction_is_not_stored(root: Path, monkeypatch) -> None:
    monkeypatch.setattr(discovery_sources, "redact", lambda text, *, language=None: Redaction(text, {}))

    with pytest.raises(SourceError, match="accesso-repo-of-legacy.*EMAIL=1"):
        authorization(root)

    assert not any(root.rglob("*"))


def test_an_existing_authorization_is_never_overwritten(root: Path) -> None:
    stored = authorization(root)
    before = (root / stored.path).read_bytes()

    with pytest.raises(SourceError, match="already exists"):
        authorization(root, text="Altro.\n")

    assert (root / stored.path).read_bytes() == before


# ---------------------------------------------------------------------------
# what store_document refuses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"kind": "census"}, "kind"),
        ({"slug": "Verbale"}, "slug"),
        ({"slug": "-verbale"}, "slug"),
        ({"slug": "verbale avvio"}, "slug"),
        ({"slug": "a/b"}, "slug"),
        ({"slug": "../x"}, "slug"),
        ({"slug": "verbale\n"}, "slug"),
        ({"slug": ""}, "slug"),
        ({"slug": "2019"}, "letter"),
        ({"slug": "3331234567"}, "letter"),
        ({"slug": "census-q1"}, "census"),
        ({"title": ""}, "title"),
        ({"title": "   "}, "title"),
        ({"title": "uno\ndue"}, "title"),
        ({"title": "uno\u2028due"}, "title"),
        ({"doc_date": "2019-02-30"}, "date"),
        ({"doc_date": "19-5-6"}, "date"),
        ({"text": ""}, "empty"),
        ({"text": " \n\n"}, "empty"),
        ({"text": "ok \ud800"}, "UTF-8"),
        ({"text": b"bytes"}, "string"),
    ],
)
def test_store_document_refuses_a_bad_argument_and_writes_nothing(root: Path, overrides: dict, needle: str) -> None:
    with pytest.raises(SourceError) as raised:
        legacy(root, **overrides)

    assert needle in str(raised.value), ascii(str(raised.value))
    assert not any(root.rglob("*"))


def test_a_census_slug_is_refused_for_an_authorization_too(root: Path) -> None:
    with pytest.raises(SourceError, match="census"):
        authorization(root, slug="census-accessi")


@pytest.mark.parametrize("make", [legacy, authorization])
def test_a_lone_surrogate_in_the_title_is_refused_and_leaves_nothing_behind(root: Path, make) -> None:
    with pytest.raises(SourceError, match="title.*UTF-8"):
        make(root, title="Verbale \ud800")

    assert not any(root.rglob("*"))  # no empty file, no folder: the same call can be made again
    assert make(root).path.endswith(".md")


def test_the_writer_encodes_before_it_creates_anything(root: Path) -> None:
    with pytest.raises(SourceError, match="as-is/new/doc.md.*UTF-8"):
        discovery_sources._write(root, "as-is/new/doc.md", "riga \ud800\n", replace=False)
    with pytest.raises(SourceError, match="UTF-8"):
        discovery_sources._write(root, "as-is/new/doc.md", "riga \ud800\n", replace=True)

    assert not any(root.rglob("*"))


# ---------------------------------------------------------------------------
# the census export
# ---------------------------------------------------------------------------

REST_REPO = {
    "name": "of-legacy", "clone_url": "https://git.example/of-legacy.git", "language": "Java", "archived": False,
    "description": "Ordini e fatturazione", "private": True, "id": 123456,
}


def test_a_rest_repository_becomes_a_census_row_without_the_description() -> None:
    rows, skipped = normalize_census([REST_REPO])

    assert rows == [CensusRow("of-legacy", "https://git.example/of-legacy.git", "Java", "false")]
    assert skipped == []


def test_the_id_and_url_form_is_read_when_there_is_no_name() -> None:
    rows, skipped = normalize_census([{"id": "billing", "url": "https://git.example/billing.git"}])

    assert rows == [CensusRow("billing", "https://git.example/billing.git", "", "")]
    assert skipped == []


def test_name_wins_over_id_and_clone_url_over_html_url_over_url() -> None:
    entry = {
        "id": 99, "name": "billing", "url": "https://api.example/repos/billing",
        "html_url": "https://git.example/billing", "clone_url": "https://git.example/billing.git",
    }

    assert normalize_census([entry])[0][0].url == "https://git.example/billing.git"
    del entry["clone_url"]
    assert normalize_census([entry])[0][0].url == "https://git.example/billing"
    del entry["html_url"]
    assert normalize_census([entry])[0][0].url == "https://api.example/repos/billing"
    assert normalize_census([entry])[0][0].id == "billing"


@pytest.mark.parametrize(("archived", "cell"), [(True, "true"), (False, "false"), (None, "")])
def test_archived_is_a_word_or_empty(archived: object, cell: str) -> None:
    entry = {"name": "x1", "clone_url": "https://git.example/x1.git", "archived": archived}

    assert normalize_census([entry])[0][0].archived == cell


def test_a_list_of_lists_is_flattened_one_level() -> None:
    pages = [
        [{"name": "a1", "clone_url": "https://git.example/a1.git"}],
        [{"name": "b2", "clone_url": "https://git.example/b2.git"}, {"name": "c3", "html_url": "https://git.example/c3"}],
    ]

    rows, _ = normalize_census(pages)

    assert [row.id for row in rows] == ["a1", "b2", "c3"]


def test_a_name_outside_the_asset_grammar_is_skipped_with_its_reason() -> None:
    export = [
        {"name": ".github", "clone_url": "https://git.example/.github.git"},
        {"name": "billing", "clone_url": "https://git.example/billing.git"},
        {"id": "-bad id", "url": "https://git.example/x"},
        {"name": "esc\x1b[2Jape", "clone_url": "https://git.example/esc.git"},
    ]

    rows, skipped = normalize_census(export)

    assert [row.id for row in rows] == ["billing"]
    assert skipped[:2] == [(".github", "not a valid asset id"), ("-bad id", "not a valid asset id")]
    assert skipped[2] == (ascii("esc\x1b[2Jape"), "not a valid asset id")  # safe to print
    assert len(skipped) == 3


def test_an_export_with_only_skipped_names_is_refused() -> None:
    with pytest.raises(SourceError, match="no repository"):
        normalize_census([{"name": ".github", "clone_url": "https://git.example/.github.git"}])


@pytest.mark.parametrize(
    ("export", "needles"),
    [
        ([], ("empty",)),
        ([[]], ("empty",)),
        ({"name": "x"}, ("list",)),
        (["of-legacy"], ("entry 1", "not an object")),
        ([{"clone_url": "https://git.example/x.git"}], ("entry 1", "no 'name'")),
        ([{"id": 7, "url": "https://git.example/x.git"}], ("entry 1", "no 'name'")),
        ([{"name": 7, "clone_url": "https://git.example/x.git"}], ("entry 1", "'name' must be a string")),
        ([{"name": "of-legacy"}], ("of-legacy", "clone_url")),
        ([{"name": "of-legacy", "clone_url": 7}], ("of-legacy", "'clone_url' must be a string")),
        ([{"name": "of-legacy", "clone_url": "https://user:tok@git.example/x.git"}], ("of-legacy", "credentials")),
        ([{"name": "of-legacy", "clone_url": "https://tok@git.example/x.git"}], ("of-legacy", "credentials")),
        # the scp form has no netloc for urlsplit: its user:password is still a credential (L45)
        ([{"name": "of-legacy", "clone_url": "user:pw@host.example:org/repo.git"}], ("of-legacy", "credentials")),
        ([{"name": "of-legacy", "clone_url": "deploy:hunter2@host.example:org/repo"}], ("of-legacy", "credentials")),
        (
            [{"name": "of-legacy", "clone_url": "https://git.example/x.git?private_token=abcdef123456"}],
            ("of-legacy", "query string or a fragment"),
        ),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git?ref=main"}], ("of-legacy", "query string")),
        (
            [{"name": "of-legacy", "clone_url": "https://git.example/x.git#access_token=abcdef123456"}],
            ("of-legacy", "query string or a fragment"),
        ),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git#readme"}], ("of-legacy", "fragment")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/token=abcdef123456/x.git"}], ("of-legacy", "SECRET=1")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git;token=abcdef123456"}], ("of-legacy", "SECRET=1")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/AKIAABCDEFGHIJKLMNOP/x.git"}], ("of-legacy", "SECRET=1")),
        (
            [{"name": "of-legacy", "clone_url": "https://git.example/eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk/x.git"}],
            ("of-legacy", "SECRET=1"),
        ),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x\ud800.git"}], ("of-legacy", "UTF-8")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git", "language": "J\ud800"}], ("of-legacy", "UTF-8")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/a b.git"}], ("of-legacy", "url")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/a|b.git"}], ("of-legacy", "url")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git", "archived": "yes"}], ("of-legacy", "archived")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git", "language": 5}], ("of-legacy", "language")),
        ([{"name": "of-legacy", "clone_url": "https://git.example/x.git", "language": "a|b"}], ("of-legacy", "language")),
        (
            [{"name": "billing", "clone_url": "https://git.example/1.git"}, {"name": "billing", "clone_url": "https://git.example/2.git"}],
            ("billing", "twice"),
        ),
        (
            [{"name": "a_b", "clone_url": "https://git.example/1.git"}, {"name": "A-B", "clone_url": "https://git.example/2.git"}],
            ("a_b", "A-B", "same item key"),
        ),
    ],
)
def test_normalize_census_refuses_what_would_not_survive_the_landscape(export: object, needles: tuple) -> None:
    with pytest.raises(SourceError) as raised:
        normalize_census(export)

    for needle in needles:
        assert needle in str(raised.value), ascii(str(raised.value))
    assert "tok" not in str(raised.value)  # a credential is never echoed


@pytest.mark.parametrize(
    ("url", "secret"),
    [
        ("https://git.example/x.git?private_token=abcdef123456", "abcdef123456"),
        ("https://git.example/x.git#access_token=abcdef123456", "abcdef123456"),
        ("https://git.example/token=abcdef123456/x.git", "abcdef123456"),
        ("https://git.example/AKIAABCDEFGHIJKLMNOP/x.git", "AKIAABCDEFGHIJKLMNOP"),
        ("https://user:hunter2xyz@git.example/x.git", "hunter2xyz"),
        ("deploy:hunter2xyz@host.example:org/repo", "hunter2xyz"),
    ],
)
def test_a_url_with_a_secret_is_refused_naming_the_repo_and_never_repeated(url: str, secret: str) -> None:
    with pytest.raises(SourceError) as raised:
        normalize_census([{"name": "of-legacy", "clone_url": url}])

    message = str(raised.value)
    assert message.startswith("of-legacy:")
    assert secret not in message and url not in message and "git.example" not in message


ACCEPTED_URLS = [
    "https://git.example/org/a1.git",
    "../b2",
    "https://github.com/org/repo-0123456789.git",  # a digit run that looks like a phone number is not a secret
    "https://git.example/org/repo-12345678901.git",
    "https://git.example/img@2x.png",  # an `@` in a path is not a secret either
    "git@github.com:org/repo.git",  # scp-style: not a url with userinfo, and a clone url all the same
]


def test_a_plain_clone_url_a_relative_path_and_the_scp_form_are_taken_and_read_back() -> None:
    export = [{"name": f"r{number}", "clone_url": url} for number, url in enumerate(ACCEPTED_URLS)]

    rows, skipped = normalize_census(export)

    assert [row.url for row in rows] == ACCEPTED_URLS and skipped == []
    items = census_items(render_census(rows, source=SOURCE, date=DATE), SOURCE)
    assert sorted(item["asset"]["url"] for item in items) == sorted(ACCEPTED_URLS)  # the file round-trips them


def test_a_cell_with_a_lone_surrogate_is_refused_and_no_census_file_is_left_behind(root: Path) -> None:
    bad = CensusRow("x1", "https://git.example/x\ud800.git", "", "")
    with pytest.raises(SourceError, match="x1.*UTF-8"):
        render_census([bad], source=SOURCE, date=DATE)
    with pytest.raises(SourceError, match="x1.*UTF-8"):
        store_census(root, source=SOURCE, date=DATE, rows=[ROWS[0], bad])
    with pytest.raises(SourceError, match="x1.*UTF-8"):
        store_census(root, source=SOURCE, date=DATE, rows=[CensusRow("x1", "https://git.example/x.git", "J\ud800", "")])

    assert not any(root.rglob("*"))
    assert store_census(root, source=SOURCE, date=DATE, rows=ROWS).path == CENSUS_PATH  # the same source can be used again


def test_a_url_with_a_query_or_a_secret_cannot_be_rendered_into_a_census_file(root: Path) -> None:
    for url in ("https://git.example/x.git?private_token=abcdef123456", "https://git.example/token=abcdef123456/x.git"):
        with pytest.raises(SourceError, match="x1"):
            store_census(root, source=SOURCE, date=DATE, rows=[CensusRow("x1", url, "", "")])

    assert not any(root.rglob("*"))


def test_the_asset_grammar_is_the_one_of_the_landscape() -> None:
    pattern = load_schema("landscape")["properties"]["perimeter"]["properties"]["repos"]["items"]["properties"]["id"]["pattern"]

    assert pattern == "^" + discovery_sources._ASSET_ID.pattern + "$(?!\\n)"


# ---------------------------------------------------------------------------
# reading the export as the text it comes in
# ---------------------------------------------------------------------------

PAGE_ONE = [{"name": "a1", "clone_url": "https://git.example/a1.git"}, {"name": "b2", "clone_url": "https://git.example/b2.git"}]
PAGE_TWO = [{"name": "c3", "clone_url": "https://git.example/c3.git"}]


def test_one_json_list_is_read_as_it_is() -> None:
    assert load_census_export(json.dumps(PAGE_ONE)) == PAGE_ONE


def test_concatenated_pages_are_read_with_or_without_a_separator() -> None:
    glued = json.dumps(PAGE_ONE) + json.dumps(PAGE_TWO)
    spaced = json.dumps(PAGE_ONE, indent=2) + "\n" + json.dumps(PAGE_TWO, indent=2) + "\n"

    for text in (glued, spaced):
        assert load_census_export(text) == [PAGE_ONE, PAGE_TWO]
        assert [row.id for row in normalize_census(load_census_export(text))[0]] == ["a1", "b2", "c3"]


def test_ndjson_is_read_one_object_per_line() -> None:
    text = "\n".join(json.dumps(entry) for entry in PAGE_ONE + PAGE_TWO) + "\n"

    assert load_census_export(text) == PAGE_ONE + PAGE_TWO
    assert [row.id for row in normalize_census(load_census_export(text))[0]] == ["a1", "b2", "c3"]


def test_a_byte_order_mark_and_a_single_object_are_tolerated() -> None:
    assert load_census_export("\ufeff" + json.dumps(PAGE_TWO[0])) == PAGE_TWO


def test_an_empty_export_is_an_empty_list_and_normalize_refuses_it() -> None:
    assert load_census_export("  \n") == []
    with pytest.raises(SourceError, match="empty"):
        normalize_census(load_census_export(""))


def test_a_text_that_is_not_json_is_refused_with_its_place_and_without_its_content() -> None:
    with pytest.raises(SourceError) as raised:
        load_census_export('[{"name": "a1"}]\n{"name": oops-a-secret}')

    assert "line 2" in str(raised.value) and "oops-a-secret" not in str(raised.value)
    with pytest.raises(SourceError):
        load_census_export("[" * 100000)  # nesting deep enough to exhaust the parser


# ---------------------------------------------------------------------------
# the census file
# ---------------------------------------------------------------------------

ROWS = [
    CensusRow("of-legacy", "https://git.example/of-legacy.git", "Java", "false"),
    CensusRow("billing", "https://git.example/billing.git", "", ""),
    CensusRow("Zeta", "https://git.example/zeta.git", "C++", "true"),
]


def test_the_census_text_has_the_fixed_header_and_the_rows_sorted_by_id() -> None:
    text = render_census(ROWS, source=SOURCE, date=DATE)

    assert text == (
        "# Census: gh-2026\n"
        "\n"
        "Documento: census-gh-2026\n"
        "Data: 2026-12-01\n"
        "\n"
        "| id | url | language | archived |\n"
        "|---|---|---|---|\n"
        "| Zeta | https://git.example/zeta.git | C++ | true |\n"
        "| billing | https://git.example/billing.git |  |  |\n"
        "| of-legacy | https://git.example/of-legacy.git | Java | false |\n"
    )


@pytest.mark.parametrize(
    ("overrides", "needle"),
    [
        ({"source": "Q1"}, "source"),
        ({"source": ""}, "source"),
        ({"source": "gh 2026"}, "source"),
        ({"date": "2026-13-01"}, "date"),
        ({"rows": []}, "no repository"),
        ({"rows": [ROWS[0], ROWS[0]]}, "twice"),
        ({"rows": [CensusRow("of-legacy", "https://u:p@git.example/x.git", "", "")]}, "credentials"),
        ({"rows": [CensusRow(".github", "https://git.example/x.git", "", "")]}, "asset id"),
        ({"rows": [CensusRow("x1", "https://git.example/x.git", "a\nb", "")]}, "language"),
        ({"rows": [CensusRow("x1", "https://git.example/x.git", "", "maybe")]}, "archived"),
    ],
)
def test_render_census_refuses_a_bad_argument(overrides: dict, needle: str) -> None:
    arguments = {"source": SOURCE, "date": DATE, "rows": ROWS}
    arguments.update(overrides)
    rows = arguments.pop("rows")

    with pytest.raises(SourceError) as raised:
        render_census(rows, **arguments)

    assert needle in str(raised.value), ascii(str(raised.value))


def test_store_census_writes_lf_bytes_and_nothing_else(root: Path, monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("a census is neither redacted nor sent to the model")

    monkeypatch.setattr(discovery_sources, "redact", forbidden)
    monkeypatch.setattr(discovery_sources, "build_payload", forbidden)

    stored = store_census(root, source=SOURCE, date=DATE, rows=ROWS)

    assert stored == StoredSource(path=CENSUS_PATH, payload_path=None, redactions={})
    raw = (root / CENSUS_PATH).read_bytes()
    assert raw == render_census(ROWS, source=SOURCE, date=DATE).encode("utf-8") and b"\r" not in raw
    assert tree(root) == [CENSUS_PATH]  # no payload, no log, no .work


def test_a_census_is_never_overwritten_and_a_later_one_is_a_new_source(root: Path) -> None:
    store_census(root, source=SOURCE, date=DATE, rows=ROWS)
    before = (root / CENSUS_PATH).read_bytes()

    with pytest.raises(SourceError, match="already exists"):
        store_census(root, source=SOURCE, date="2027-01-15", rows=ROWS[:1])
    store_census(root, source="gh-2027", date="2027-01-15", rows=ROWS[:1])

    assert (root / CENSUS_PATH).read_bytes() == before
    assert tree(root) == [CENSUS_PATH, f"{SOURCES_DIR}/census-gh-2027.md"]


def test_store_census_refuses_a_bad_argument_and_writes_nothing(root: Path) -> None:
    with pytest.raises(SourceError):
        store_census(root, source="Q1", date=DATE, rows=ROWS)
    with pytest.raises(SourceError):
        store_census(root, source=SOURCE, date=DATE, rows=[])

    assert not any(root.rglob("*"))


@pytest.mark.parametrize("url", ["user:pw@git.example:org/repo.git", "deploy:hunter2@host.example:org/repo"])
def test_store_census_refuses_an_scp_url_with_credentials_and_writes_nothing(root: Path, url: str) -> None:
    with pytest.raises(SourceError, match="of-legacy: the url carries credentials") as raised:
        store_census(root, source=SOURCE, date=DATE, rows=[ROWS[0], CensusRow("of-legacy", url, "", "")])

    assert "hunter2" not in str(raised.value) and "pw@" not in str(raised.value)
    assert not any(root.rglob("*"))


# ---------------------------------------------------------------------------
# the perimeter items of a census
# ---------------------------------------------------------------------------


def test_census_items_are_one_perimeter_repo_per_row_anchored_on_its_line() -> None:
    text = render_census(ROWS, source=SOURCE, date=DATE)

    items = census_items(text, SOURCE)

    assert [item["key"] for item in items] == ["c-gh-2026-zeta", "c-gh-2026-billing", "c-gh-2026-of-legacy"]
    assert items[0] == {
        "key": "c-gh-2026-zeta", "topic": "perimeter",
        "asset": {
            "section": "repos", "id": "Zeta", "access": "unknown", "owner": "unknown", "probe_allowed": False,
            "url": "https://git.example/zeta.git", "language": "C++",
        },
        "anchor": {"file": CENSUS_PATH, "locator": "L8"},
    }
    assert "language" not in items[1]["asset"]  # an empty cell is left out
    assert [item["anchor"]["locator"] for item in items] == ["L8", "L9", "L10"]
    for item in items:
        assert "said" not in item and "statement" not in item and "scope" not in item
        assert item["asset"]["probe_allowed"] is False
        assert span_text(text, item["anchor"]["locator"]).startswith(f"| {item['asset']['id']} |")
    assert validate_document("discovery-items", {"items": items}) == []


def test_the_key_is_normalized_with_the_shared_helper() -> None:
    rows = [CensusRow("Of_Legacy.v2", "https://git.example/x.git", "", "")]

    (item,) = census_items(render_census(rows, source=SOURCE, date=DATE), SOURCE)

    assert item["key"] == discovery_answers.item_key("c", SOURCE, "Of_Legacy.v2") == "c-gh-2026-of-legacy-v2"
    assert item["asset"]["id"] == "Of_Legacy.v2"  # the id itself is never touched


HEADER = "# Census: gh-2026\n\nDocumento: census-gh-2026\nData: 2026-12-01\n\n"
TABLE = "| id | url | language | archived |\n|---|---|---|---|\n"


@pytest.mark.parametrize(
    ("text", "needles"),
    [
        (HEADER.replace("gh-2026\n", "gh-2025\n", 1) + TABLE + "| a1 | https://x.example/a | | |\n", ("gh-2026",)),
        (HEADER + "| a1 | https://x.example/a | | |\n", ("table",)),
        (HEADER + TABLE.replace("|---|---|---|---|", "| a | b |"), ("line 7", "separator")),
        (HEADER + TABLE, ("no rows",)),
        (HEADER + TABLE + "| a1 | https://x.example/a | |\n", ("line 8", "4 cells")),
        (HEADER + TABLE + "| a1 | https://x.example/a | | |\nnot a row\n", ("line 9", "row")),
        (HEADER + TABLE + "| a1 | https://u:p@x.example/a | | |\n", ("line 8", "credentials")),
        (HEADER + TABLE + "| a1 | u:p@x.example:org/a.git | | |\n", ("line 8", "credentials")),
        (HEADER + TABLE + "| a1 | https://x.example/a.git?private_token=abcdef123456 | | |\n", ("line 8", "query string")),
        (HEADER + TABLE + "| a1 | https://x.example/token=abcdef123456/a.git | | |\n", ("line 8", "SECRET=1")),
        (HEADER + TABLE + "| .github | https://x.example/a | | |\n", ("line 8", "asset id")),
        (HEADER + TABLE + "| a_b | https://x.example/a | | |\n| A-b | https://x.example/b | | |\n", ("line 9", "line 8", "same item key")),
        (HEADER + TABLE + "| a1 | https://x.example/a | | |\n| a1 | https://x.example/b | | |\n", ("line 9", "twice")),
    ],
)
def test_census_items_refuses_a_text_that_is_not_the_census_it_was_given(text: str, needles: tuple) -> None:
    with pytest.raises(SourceError) as raised:
        census_items(text, SOURCE)

    for needle in needles:
        assert needle in str(raised.value), ascii(str(raised.value))


def test_census_items_reads_a_checkout_with_crlf() -> None:
    text = render_census(ROWS, source=SOURCE, date=DATE).replace("\n", "\r\n")

    assert [item["anchor"]["locator"] for item in census_items(text, SOURCE)] == ["L8", "L9", "L10"]


def test_census_items_refuses_a_bad_source() -> None:
    with pytest.raises(SourceError, match="source"):
        census_items(render_census(ROWS, source=SOURCE, date=DATE), "GH 2026")


# ---------------------------------------------------------------------------
# a census with nobody to ask: propose, apply, project
# ---------------------------------------------------------------------------


def test_census_claims_project_a_degraded_perimeter_with_nothing_granted(root: Path) -> None:
    store_census(root, source=SOURCE, date=DATE, rows=ROWS)
    items = census_items(text_of(root, CENSUS_PATH), SOURCE)
    path = root / ITEMS_GLOB.replace("*", "census")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps({"items": items}).encode("utf-8"))

    plan = propose(root)
    apply_proposals(root, root / PROPOSALS_PATH, accept=None, decided_by="test", date="2026-12-24")

    assert len(plan.proposals) == 3 and plan.skipped == []
    claims, errors = read_jsonl(root / "as-is" / "claims.jsonl")
    facts, fact_errors = read_jsonl(root / "as-is" / "evidence.ndjson")
    assert errors == [] and fact_errors == []
    last = project_last_rev(claims)
    declared_by = {"kind": "document", "title": f"Census: {SOURCE}", "doc_date": DATE, "slug": f"census-{SOURCE}"}
    assert [claim["declared_by"] for claim in last.values()] == [declared_by] * 3
    assert all(claim["topic"] == "perimeter" and claim["status"] == "declared" for claim in last.values())
    by_id = {row.data["fact_id"]: row.data for row in facts}
    for claim in last.values():
        (fact,) = (by_id[fact_id] for fact_id in claim["evidence"])
        assert (fact["extractor"], fact["method"], fact["confidence"]) == ("census", "static-read", 0.3)
        assert fact["source_file"] == CENSUS_PATH

    document = project_landscape(last.values(), by_id)

    perimeter = document["perimeter"]
    assert perimeter["discovery_mode"] == "degraded-3"
    assert perimeter["declared_by"] == {"kind": "none", "reason": "no-interlocutor"}
    assert perimeter["revalidated_at"] == DATE
    assert [repo["id"] for repo in perimeter["repos"]] == ["Zeta", "billing", "of-legacy"]
    for repo in perimeter["repos"]:
        assert repo["access"] == "unknown" and repo["owner"] == "unknown" and repo["probe_allowed"] is False
        assert "access_evidence" not in repo and "commit_pin" not in repo
    assert not any(repo["access"] == "granted" for repo in perimeter["repos"])
    assert build_proposals(root).proposals == []  # the same items again: everything is already in the ledger
