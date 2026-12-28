"""Plan 03, final fix - the two checks that every free text of phase 0 goes through (``discovery_screen``).

The cells of the perimeter form, the census and the items of the model share them, so what is refused here is what
``discovery-answers``, ``discovery-census`` and ``discovery-propose`` refuse, and the reason never repeats the text.
"""
from __future__ import annotations

import pytest

from sdlc_asis.discovery_screen import REFUSED_DETECTORS, detector_list, personal_data, url_problem


@pytest.mark.parametrize(
    ("text", "detector"),
    [
        ("scrivere a mario.rossi@example.org", "EMAIL"),
        ("il batch usa password=Sup3rS3cret!x", "SECRET"),
        ("token=ghp_abcdefghijklmnopqrstuvwxyz0123456789", "SECRET"),
        ("IT60X0542811101000000123456", "IBAN"),
        ("RSSMRA85T10A562S", "CF"),
        ("carta 4111 1111 1111 1111", "CARD"),
    ],
)
def test_personal_data_names_the_detectors_that_match(text: str, detector: str) -> None:
    assert personal_data(text) == {detector: 1}


@pytest.mark.parametrize(
    "text",
    [
        "Nessun dato personale, solo prosa.",
        "ticket 02 1234 5678, o il 339 123 4567",  # PHONE is not refused: prose and ticket numbers look like it
        "riunione il 2026-12-01 alle 10:30",
        "",
    ],
)
def test_personal_data_lets_prose_and_phone_like_numbers_through(text: str) -> None:
    assert personal_data(text) == {}
    assert "PHONE" not in REFUSED_DETECTORS


def test_detector_list_says_the_counts_in_the_order_given() -> None:
    assert detector_list({"SECRET": 2, "EMAIL": 1}) == "SECRET=2, EMAIL=1"


@pytest.mark.parametrize(
    "url",
    [
        "https://git.example.org/acme/x.git",
        "../of-legacy",
        "git@github.com:org/repo.git",  # the scp form without a password is a clone url, and `@host.tld:` is not an email
        "https://git.example/img@2x.png",
        "https://github.com/org/repo-0123456789.git",
    ],
)
def test_a_clone_url_is_accepted(url: str) -> None:
    assert url_problem(url) is None


@pytest.mark.parametrize(
    ("url", "needle"),
    [
        ("", "empty"),
        ("https://git.example/a b.git", "space"),
        ("https://git.example/a|b.git", "'|'"),
        ("https://user:tok@git.example/x.git", "credentials"),
        ("https://tok@git.example/x.git", "credentials"),
        ("user:pw@host.example:org/repo.git", "credentials"),
        ("deploy:hunter2@host.example:org/repo", "credentials"),
        ("https://git.example/x.git?ref=main", "query string"),
        ("https://git.example/x.git#readme", "fragment"),
        ("https://git.example/token=abcdef123456/x.git", "SECRET=1"),
        ("https://[::1/x.git", "cannot be parsed"),
    ],
)
def test_a_url_that_must_not_be_committed_gets_a_reason_that_does_not_repeat_it(url: str, needle: str) -> None:
    problem = url_problem(url)

    assert problem is not None and needle in problem
    for part in ("tok", "pw@", "hunter2", "abcdef123456", "git.example", "host.example", "ref=main"):
        assert part not in problem
