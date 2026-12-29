"""What a free text of phase 0 may hold before it reaches a committed file (plan 03: DP03-7, DP03-9, DP03-11).

Two checks, in one place because three producers share them: the cells of the perimeter form
(``discovery_answers``), the census of the repositories (``discovery_sources``) and the items the model writes
(``discovery_propose``). The transcripts and the stored documents are *redacted*; a cell, a url or a statement is
not redacted, it is **refused**, so that nobody has to guess what was kept. Neither check ever repeats the value
it refused: a message names the place and the detector, never the text.

* :func:`personal_data`: the detectors of personal data and secrets that match a text. ``PHONE`` is not one of
  them: a run of digits in a ticket number or a date reads like a phone number far more often than not.
* :func:`url_problem`: why a text cannot be the url of a repository in a committed file (user information, a query
  string, a fragment, a secret, the credentials of the ``user:password@host:path`` form).
* :func:`item_text_problem`: the same two checks on what the model writes into an item of ``discovery-propose``
  (``statement``, ``quote``, the free fields of an asset and the values of ``scope``).

The module reads no file and no clock; it imports only the detectors of ``egress``.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from .egress import findings

# SECRET first: it is the one that must never be committed; the others are personal data of a person.
REFUSED_DETECTORS: tuple[str, ...] = ("SECRET", "EMAIL", "IBAN", "CF", "CARD")
_URL_UNSAFE = re.compile(r"[\s\x00-\x1f\x7f|]")
# The fields of an asset that are not free text: a grammar, an enum or a boolean (the schema checks them).
_ASSET_CLOSED_FIELDS = frozenset(("section", "id", "access", "commit_pin", "direction", "probe_allowed"))


def personal_data(text: str) -> dict[str, int]:
    """The detectors of :data:`REFUSED_DETECTORS` that match ``text``, with the number of matches of each.

    The detectors of ``egress`` are run without a language (the strictest reading of ``password=``), so what is
    refused here is what ``redact`` would have hidden. An empty result means the text may be written.
    """
    found = findings(text, language=None)
    return {kind: found[kind] for kind in REFUSED_DETECTORS if found.get(kind)}


def detector_list(found: Mapping[str, int]) -> str:
    """``EMAIL=1, SECRET=2``: the detectors of a refusal, as a message says them."""
    return ", ".join(f"{kind}={count}" for kind, count in found.items())


def _scp_credentials(url: str, netloc: str) -> bool:
    """The scp form of git, ``user:password@host:path``: urlsplit sees no netloc in it, so it sees no password."""
    # `git@host:org/repo.git` has no password and is a clone url; with a colon before the `@` it is not.
    return not netloc and "@" in url and ":" in url.split("@", 1)[0]


def url_problem(url: str) -> str | None:
    """Why ``url`` cannot be written to a committed file, or ``None`` when it can.

    The reason never repeats the url or a part of it: the caller puts the name of the repository or the column in
    front of it. A clone url has no user information, no query string and no fragment (either can carry a token),
    and does not match the ``SECRET`` detector; a relative path and the scp form without a password are accepted.
    Only ``SECRET`` is checked among the detectors: an ``EMAIL`` match would refuse ``git@github.com:org/repo.git``.
    """
    if not url or _URL_UNSAFE.search(url):
        return "the url is empty or holds a space, a control character or '|'"
    try:
        parts = urlsplit(url)
        credentials = parts.username is not None or parts.password is not None
    except ValueError:  # the error of urlsplit may quote the netloc, so it is not repeated
        return "the url cannot be parsed"
    if credentials or _scp_credentials(url, parts.netloc):
        return "the url carries credentials: use the url without user information"
    if parts.query or parts.fragment:
        return "the url has a query string or a fragment: a clone url has neither, and either can carry a secret"
    secrets = findings(url, language=None).get("SECRET", 0)
    if secrets:
        return f"the url matches a secret detector (SECRET={secrets}); it is not repeated"
    return None


def _free_texts(item: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(field, text)`` of what the model wrote in an item: ``statement``, ``quote``, the free fields of its asset and the values of its ``scope``."""
    texts = [(name, item[name]) for name in ("statement", "quote") if isinstance(item.get(name), str)]
    asset = item.get("asset")
    if isinstance(asset, Mapping):
        texts += [
            (f"asset.{name}", value) for name, value in asset.items()
            if name not in _ASSET_CLOSED_FIELDS and isinstance(value, str)
        ]
    scope = item.get("scope")
    if isinstance(scope, Mapping):  # the values of the scope are copied into the committed ledger as they are
        texts += [
            (f"scope.{key}", value) for key, values in scope.items() if isinstance(values, list)
            for value in values if isinstance(value, str)
        ]
    return texts


def item_text_problem(item: Mapping[str, Any]) -> str | None:
    """Why an item of ``discovery-propose`` cannot go into the ledger as written, or ``None``; the text is never repeated.

    The transcripts and the stored documents are redacted, but what the model writes into an item goes into
    ``proposals.json`` and, once applied, into the committed ledger as it is. The reason names the field
    (``statement``, ``quote``, ``asset.owner``…) and the detector. A url is checked as the census checks it, so that
    ``git@host.tld:org/repo.git`` is not taken for an email.
    """
    for field, text in _free_texts(item):
        if field == "asset.url":
            problem = url_problem(text)
            if problem is not None:
                return f"'{field}': {problem}"
            continue
        found = personal_data(text)
        if found:
            return (
                f"'{field}' matches a detector of personal data or secrets ({detector_list(found)}); it is not "
                "repeated: write it from the line of the transcript, without the data"
            )
    return None
