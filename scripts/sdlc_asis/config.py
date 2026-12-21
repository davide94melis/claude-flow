"""Typed reader of the flat keys of ``.sdlc-local.json`` that the as-is tooling uses.

The file stays flat (a JSON object of strings, readable with ``grep -oP``, no ``jq``). Each
accessor takes the dict returned by :func:`read_sdlc_local`, applies the default of its key and
checks the value, so a typo in the file fails with the name of the key instead of producing a
silent wrong number later.

Keys (all optional strings, with their default):

- ``asis_checkouts_dir`` (``as-is/.checkouts``): where the code repos are cloned.
- ``asis_criticality_weight`` (``0.5``): ``w`` of the criticality multiplier ``1 + w * criticality``.
- ``asis_usd_per_mtok_in`` (``3``) and ``asis_usd_per_mtok_out`` (``15``): USD per million tokens.
- ``interaction_language`` (``it``): language of the conversation with the user.

A key that is present but blank, or a number that is not ``[0-9]+(.[0-9]+)?``, is an error:
only an absent key takes its default.
"""
from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path

SDLC_LOCAL_NAME = ".sdlc-local.json"

CHECKOUTS_DIR_KEY = "asis_checkouts_dir"
CRITICALITY_WEIGHT_KEY = "asis_criticality_weight"
USD_PER_MTOK_IN_KEY = "asis_usd_per_mtok_in"
USD_PER_MTOK_OUT_KEY = "asis_usd_per_mtok_out"
INTERACTION_LANGUAGE_KEY = "interaction_language"

DEFAULT_CHECKOUTS_DIR = "as-is/.checkouts"
DEFAULT_CRITICALITY_WEIGHT = "0.5"
DEFAULT_USD_PER_MTOK_IN = "3"
DEFAULT_USD_PER_MTOK_OUT = "15"
DEFAULT_INTERACTION_LANGUAGE = "it"

# `[0-9]`, not `\d` (which accepts other scripts' digits), and `fullmatch`, not `$` (which
# accepts a trailing newline).
_DECIMAL_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def read_sdlc_local(project_root: Path, explicit: Path | None = None) -> dict[str, str]:
    """Read ``.sdlc-local.json`` and return its string-valued keys.

    Without ``explicit`` the file is ``<project_root>/.sdlc-local.json``, and a missing one
    gives ``{}``. With ``explicit`` that file is read instead and it must exist. Values that are
    not strings (numbers, booleans, null, lists, objects) are dropped: the file is flat by contract.
    A UTF-8 BOM is tolerated (Windows editors add it).

    Raises:
        ValueError: ``explicit`` does not exist, or the file cannot be read, is not valid UTF-8,
            is not valid JSON or is not a JSON object. The message names the file.
    """
    if explicit is not None:
        path = Path(explicit)
        if not path.exists():
            raise ValueError(f"{path}: file not found")
    else:
        path = Path(project_root) / SDLC_LOCAL_NAME
        if not path.exists():
            return {}
    try:
        document = json.loads(path.read_bytes().decode("utf-8-sig"))
    except OSError as exc:
        raise ValueError(f"{path}: cannot be read: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: not valid UTF-8: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"{path}: expected a JSON object, found {type(document).__name__}")
    return {key: value for key, value in document.items() if isinstance(value, str)}


def _non_blank(cfg: dict[str, str], key: str, default: str) -> str:
    value = cfg.get(key, default)
    if not value.strip():
        raise ValueError(f"{key} must not be blank")
    return value


def _decimal(cfg: dict[str, str], key: str, default: str) -> Fraction:
    value = cfg.get(key, default)
    if _DECIMAL_RE.fullmatch(value) is None:
        raise ValueError(f"{key} must be a non-negative decimal number such as '0.5' or '3', found {value!r}")
    return Fraction(value)


def checkouts_dir(project_root: Path, cfg: dict[str, str]) -> Path:
    """Folder that holds the clones of the code repos (``asis_checkouts_dir``).

    A relative value is joined to ``project_root``; an absolute one is kept as it is.

    Raises:
        ValueError: the key is present but blank.
    """
    path = Path(_non_blank(cfg, CHECKOUTS_DIR_KEY, DEFAULT_CHECKOUTS_DIR))
    return path if path.is_absolute() else Path(project_root) / path


def criticality_weight(cfg: dict[str, str]) -> Fraction:
    """``w`` of the criticality multiplier ``1 + w * criticality`` (``asis_criticality_weight``).

    Raises:
        ValueError: the value is not ``[0-9]+(.[0-9]+)?``; the message names the key.
    """
    return _decimal(cfg, CRITICALITY_WEIGHT_KEY, DEFAULT_CRITICALITY_WEIGHT)


def usd_per_mtok(cfg: dict[str, str]) -> tuple[Fraction, Fraction]:
    """``(input, output)`` price in USD per million tokens.

    Raises:
        ValueError: a value is not ``[0-9]+(.[0-9]+)?``; the message names the key.
    """
    return (
        _decimal(cfg, USD_PER_MTOK_IN_KEY, DEFAULT_USD_PER_MTOK_IN),
        _decimal(cfg, USD_PER_MTOK_OUT_KEY, DEFAULT_USD_PER_MTOK_OUT),
    )


def interaction_language(cfg: dict[str, str]) -> str:
    """Language of the conversation with the user (``interaction_language``, default ``it``).

    Raises:
        ValueError: the key is present but blank.
    """
    return _non_blank(cfg, INTERACTION_LANGUAGE_KEY, DEFAULT_INTERACTION_LANGUAGE)
