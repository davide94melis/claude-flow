"""The databases of the landscape, as phase 2 reads them (plan 04a, Task 11; DP04a-16, R04a-68).

``read_databases`` loads ``as-is/discovery/landscape.yaml`` with the loader of ``rules`` and returns one
:class:`DatabaseAsset` per item of ``perimeter.databases`` that has an ``id``, in landscape order, with the line of its
``- id:`` row: the evidence of an ``asset-not-granted`` frontier row. The line comes from ``yaml.compose`` on the same
text, looking only inside the ``databases`` section, so that an id the discovery writes between double quotes
(``- id: "OF_ORA"``), or one that another section repeats, is found all the same. A line that cannot be found is ``0``.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .rules import LANDSCAPE_PATH, _items, _Layout, _load_landscape, _perimeter, _UNREADABLE
from .scan import ScanRefused
from .spans import normalize_text

__all__ = ["DatabaseAsset", "LANDSCAPE_PATH", "database_lines", "read_databases"]


@dataclass(frozen=True)
class DatabaseAsset:
    """A database of the landscape. ``line`` is the line of its ``- id:`` row (``0`` when unknown)."""

    id: str
    access: str
    engine: str
    env: str
    probe_allowed: bool
    line: int


def _mapping_value(node: yaml.Node, key: str) -> yaml.Node | None:
    if not isinstance(node, yaml.MappingNode):
        return None
    for key_node, value_node in node.value:
        if isinstance(key_node, yaml.ScalarNode) and key_node.value == key:
            return value_node
    return None


def database_lines(text: str) -> dict[str, int]:
    """The line of the ``id`` row of each item of ``perimeter.databases`` in ``text`` (the first one for a repeated id);
    ``{}`` when the text is not YAML or has no such section."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return {}
    section = _mapping_value(_mapping_value(root, "perimeter") if root is not None else None, "databases")
    if not isinstance(section, yaml.SequenceNode):
        return {}
    lines: dict[str, int] = {}
    for item in section.value:
        key_node = next(
            (k for k, _v in item.value if isinstance(k, yaml.ScalarNode) and k.value == "id"), None
        ) if isinstance(item, yaml.MappingNode) else None
        value = _mapping_value(item, "id")
        if key_node is not None and isinstance(value, yaml.ScalarNode):
            lines.setdefault(value.value, key_node.start_mark.line + 1)
    return lines


def _text(item: dict, key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""


def read_databases(project_root: Path) -> list[DatabaseAsset]:
    """The databases of the landscape of ``project_root``, in order.

    Raises:
        ScanRefused: the landscape cannot be read (the same refusal as the scan, see ``scan._targets``).
    """
    layout = _Layout.of(project_root)
    landscape, problems = _load_landscape(layout)
    if landscape is _UNREADABLE:
        raise ScanRefused("; ".join(f"{violation.code} {violation.where}: {violation.message}" for violation in problems))
    try:
        lines = database_lines(normalize_text((layout.root / LANDSCAPE_PATH).read_bytes()))
    except (OSError, ValueError):
        lines = {}
    assets: list[DatabaseAsset] = []
    for item in _items(_perimeter(landscape), "databases"):
        ident = item.get("id")
        if not isinstance(ident, str):
            continue
        assets.append(DatabaseAsset(
            ident, _text(item, "access"), _text(item, "engine"), _text(item, "env"),
            item.get("probe_allowed") is True, lines.get(ident, 0),
        ))
    return assets
