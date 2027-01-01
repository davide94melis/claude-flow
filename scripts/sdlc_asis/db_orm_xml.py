"""``hbm.xml`` mappings and MyBatis mappers (plan 04a, Task 10).

A file is told by its ROOT element, found with a cheap scan of the prolog before any parsing: ``hibernate-mapping`` (read) or
``mapper`` (MyBatis: only reported as ``unsupported``). Any other file is ignored, with no problem, whatever its DOCTYPE. A
file of those two roots whose DOCTYPE has an internal subset (``<!DOCTYPE x [ .. ]>``: entity declarations, the way of
an expansion bomb) is a problem and is not read. The parser is a SAX one over a string: it loads no external DTD and no
external entity and never opens the network. A file that is not well-formed is a problem too. A DOCTYPE that never ends (a
quote, a comment or a processing instruction left open) is not scanned further: its NAME is the root, so an ``hbm`` or a mapper
is never skipped in silence (the scan of the prolog is linear in the size of the file, whatever it holds).

In ``hibernate-mapping`` (names are local, a prefix or a default namespace do not matter; ``package`` qualifies the
class names): ``<class name table>`` is an entity (no ``table``, no entity), ``<id>`` and ``<property>`` with a ``column``
attribute or ``<column name>`` children are mappings, ``<many-to-one name class column>`` is a relation to the primary key of
the table of ``class`` (an entity of the mapping or a JPA one of the repo). Collections, components and subclasses are not read.
"""
from __future__ import annotations

import io
import re
import xml.sax
import xml.sax.expatreader
import xml.sax.handler
from typing import NamedTuple

from .db_model import SchemaModel
from .db_orm_model import ColumnMapping, OrmRelation, match_of, normalize_name, parent_columns

HBM_ROOT, MAPPER_ROOT = "hibernate-mapping", "mapper"
PROBLEM_SUBSET = "XML with an internal DOCTYPE subset is not read"
PROBLEM_MALFORMED = "hbm file is not well-formed XML"
_MARKUP = re.compile(r"<(?:(?P<pi>\?)|(?P<comment>!--)|(?P<doctype>!DOCTYPE)|(?P<name>[A-Za-z_:][\w:.-]*))")
_DOCTYPE_TOKEN = re.compile(r"<!--|<\?|\"[^\"]*\"|'[^']*'|\[|\]|>")
_HIDING = {"<!--": "-->", "<?": "?>"}  # a comment or a PI hides its marks; its end is found with ``find``, never with a lazy regex
_DOCTYPE_NAME = re.compile(r"\s+([^\s\[>]+)")


class _Node(NamedTuple):
    tag: str
    attrs: dict[str, str]
    line: int
    children: list["_Node"]


class HbmProperty(NamedTuple):
    field: str
    columns: tuple[str, ...]
    line: int


class HbmLink(NamedTuple):
    field: str
    target: str
    columns: tuple[str, ...]
    line: int
    by_key: bool  # False when the link names a ``property-ref``: the parent column is not the primary key


class HbmClass(NamedTuple):
    name: str
    table: str
    path: str
    properties: tuple[HbmProperty, ...]
    links: tuple[HbmLink, ...]


class XmlScan(NamedTuple):
    classes: list[HbmClass]
    mybatis: bool
    problems: list[tuple[str, str, int, str]]
    files: int  # the files whose root is ``hibernate-mapping`` or ``mapper``


def _doctype_end(text: str, at: int) -> tuple[int | None, bool]:
    """``(offset after the DOCTYPE that starts at at, whether it has an internal subset)``; the offset is ``None`` when the
    DOCTYPE never ends (a quote, a comment or a PI that is never closed: the scan stops there, in linear time)."""
    subset = inside = False
    cursor = at
    while (token := _DOCTYPE_TOKEN.search(text, cursor)) is not None:
        mark, cursor = token.group(), token.end()
        if mark in _HIDING:
            closing = text.find(_HIDING[mark], cursor)
            if closing < 0:
                return None, subset
            cursor = closing + len(_HIDING[mark])
        elif mark == "[":
            subset = inside = True
        elif mark == "]":
            inside = False
        elif mark == ">" and not inside:
            return cursor, subset
    return None, subset


def _prolog(text: str) -> tuple[str | None, int | None]:
    """``(local name of the root element, line of its DOCTYPE when that has an internal subset)``, else ``None`` for both."""
    root, offset = _prolog_scan(text)
    return root, (None if offset is None else text.count("\n", 0, offset) + 1)  # one count, however many DOCTYPEs there are


def _prolog_scan(text: str) -> tuple[str | None, int | None]:
    """``(local name of the root element, offset of the last DOCTYPE that has an internal subset)``."""
    cursor, doctype = 1 if text.startswith("\ufeff") else 0, None
    while True:
        found = _MARKUP.search(text, cursor)
        if found is None:
            return None, doctype
        if found.group("name"):
            return found.group("name").rsplit(":", 1)[-1], doctype
        if found.group("pi"):
            end = text.find("?>", found.end())
            cursor = len(text) if end < 0 else end + 2
        elif found.group("comment"):
            end = text.find("-->", found.end())
            cursor = len(text) if end < 0 else end + 3
        else:
            end, subset = _doctype_end(text, found.end())
            if subset:
                doctype = found.start()
            if end is None:  # the DOCTYPE never ends, so no element can be found: its name is the root, never a silent skip
                named = _DOCTYPE_NAME.match(text, found.end())
                return (named.group(1).rsplit(":", 1)[-1] if named else None), doctype
            cursor = end


class _Builder(xml.sax.handler.ContentHandler):
    def __init__(self) -> None:
        super().__init__()
        self.roots: list[_Node] = []
        self._stack: list[_Node] = []
        self._locator: xml.sax.xmlreader.Locator | None = None

    def setDocumentLocator(self, locator: xml.sax.xmlreader.Locator) -> None:
        self._locator = locator

    def startElement(self, name: str, attrs) -> None:
        line = self._locator.getLineNumber() if self._locator is not None else 0
        node = _Node(name.rsplit(":", 1)[-1], dict(attrs.items()), line, [])
        (self._stack[-1].children if self._stack else self.roots).append(node)
        self._stack.append(node)

    def endElement(self, name: str) -> None:
        self._stack.pop()


def _parse(text: str) -> _Node | None:
    builder = _Builder()
    reader = xml.sax.expatreader.create_parser()  # not make_parser(): that one reads the environment for another module
    reader.setContentHandler(builder)
    reader.setFeature(xml.sax.handler.feature_external_ges, False)
    reader.setFeature(xml.sax.handler.feature_external_pes, False)
    source = xml.sax.xmlreader.InputSource()
    source.setCharacterStream(io.StringIO(text[1:] if text.startswith("\ufeff") else text))
    reader.parse(source)
    return builder.roots[0] if builder.roots else None


def _columns(node: _Node) -> tuple[str, ...]:
    named = [node.attrs["column"]] if node.attrs.get("column") else []
    named += [child.attrs["name"] for child in node.children if child.tag == "column" and child.attrs.get("name")]
    return tuple(normalize_name(name) for name in named)


def _qualified(name: str, package: str) -> str:
    return name if "." in name or not package else f"{package}.{name}"


def _classes_of(root: _Node, path: str) -> list[HbmClass]:
    package = root.attrs.get("package", "").strip()
    found: list[HbmClass] = []
    for node in root.children:
        name, table = node.attrs.get("name", "").strip(), node.attrs.get("table", "").strip()
        if node.tag != "class" or not name or not table:
            continue
        properties = tuple(
            HbmProperty(child.attrs["name"], columns, child.line)
            for child in node.children
            if child.tag in ("id", "property") and child.attrs.get("name") and (columns := _columns(child))
        )
        links = tuple(
            HbmLink(child.attrs["name"], _qualified(child.attrs["class"].strip(), package), columns, child.line, "property-ref" not in child.attrs)
            for child in node.children
            if child.tag == "many-to-one" and child.attrs.get("name") and child.attrs.get("class") and (columns := _columns(child))
        )
        found.append(HbmClass(_qualified(name, package), normalize_name(table), path, properties, links))
    return found


def read_xml(xml_files: list[tuple[str, str]], repo: str) -> XmlScan:
    """Classify the XML files of one repo and read the ``hibernate-mapping`` ones."""
    classes: list[HbmClass] = []
    problems: list[tuple[str, str, int, str]] = []
    mybatis, files = False, 0
    for path, text in sorted(xml_files):
        root, doctype_line = _prolog(text)
        if root not in (HBM_ROOT, MAPPER_ROOT):
            continue
        files += 1
        mybatis = mybatis or root == MAPPER_ROOT
        if doctype_line is not None:
            problems.append((repo, path, doctype_line, PROBLEM_SUBSET))
        elif root == HBM_ROOT:
            try:
                parsed = _parse(text)
            except (xml.sax.SAXException, ValueError, LookupError) as error:
                line = error.getLineNumber() if isinstance(error, xml.sax.SAXParseException) else 1
                problems.append((repo, path, max(1, line or 1), PROBLEM_MALFORMED))
                continue
            if parsed is not None and parsed.tag == HBM_ROOT:
                classes.extend(_classes_of(parsed, path))
    return XmlScan(classes, mybatis, problems, files)


def hbm_rows(
    classes: list[HbmClass], schema: SchemaModel, repo: str, other_entities: dict[str, str]
) -> tuple[dict[str, str], list[ColumnMapping], list[OrmRelation]]:
    """The entities, mappings and relations of the classes read; a relation may point at an entity of ``other_entities``."""
    entities = {entity.name: entity.table for entity in classes}
    known = {**other_entities, **entities}
    mappings: list[ColumnMapping] = []
    relations: list[OrmRelation] = []
    for entity in classes:
        for member in entity.properties:
            mappings.extend(
                ColumnMapping(entity.table, column, entity.name, member.field, match_of(column, member.field), "hbm", repo, entity.path, member.line)
                for column in member.columns
            )
        for link in entity.links:
            parent = known.get(link.target)
            if parent is not None:
                keys = parent_columns(schema, parent, (), len(link.columns)) if link.by_key else ()
                relations.append(OrmRelation(entity.table, link.columns, parent, keys, repo, entity.path, link.line, "hbm"))
    return entities, mappings, relations
