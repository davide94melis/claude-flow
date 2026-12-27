"""A reader of the text of a ``.docx`` file that needs nothing but the standard library (plan 03: DP03-9).

:func:`docx_blocks` returns the headings, the paragraphs and the tables of the document in reading order, so
that a form filled in Word can be read back (block 1 of phase 0), and so that another phase can read a Word
document without ``python-docx``. The module is standalone on purpose: it imports only the standard library.

What the reader does with the file (R03-48, R03-49):

* The archive is bounded before anything is parsed: at most :data:`MAX_ARCHIVE_BYTES` on disk, at most
  :data:`MAX_MEMBERS` members, and ``word/document.xml`` (and ``word/styles.xml``) at most
  :data:`MAX_DOCUMENT_BYTES` once decompressed, by the size the zip declares and by a bounded read. The limits
  are module globals read at call time, so a test can lower them.
* The XML must be UTF-8 and must not hold a document type declaration or an entity declaration: no entity can
  be expanded, so the parser of ``xml.etree`` has nothing to be tricked with.
* Every failure of ``zipfile``, ``zlib`` or the XML parser, and every ``OSError``, is a :class:`DocxError` that
  names the file; nothing else escapes. The numbers the reader takes from the file (an outline level, a grid span)
  are one to four ASCII digits or the file is refused, and a ``ValueError`` that nothing foresaw is a
  :class:`DocxError` too.
* Tracked changes: ``w:del`` and ``w:moveFrom`` are dropped, ``w:ins`` and ``w:moveTo`` are kept, a row deleted
  with a tracked change is not a row. Content controls (``w:sdt``), hyperlinks, smart tags and the like are
  transparent; a content control that still shows its placeholder has no value. A body element that the reader
  does not know and that holds text is refused, never skipped: an answer must not get lost in silence.
* A paragraph is a heading when its style id is ``HeadingN``, when its style (or a style it is based on) is
  named ``heading N`` in ``word/styles.xml``, or when it has an outline level (the paragraph's own wins).
* The text of a cell is its non-empty paragraphs joined by one space; a break, a tab or a carriage return is a
  space; runs of blanks become one space. A cell that spans columns is followed by empty cells, so every row of
  a well-formed table has one value per grid column.
"""
from __future__ import annotations

import re
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_MEMBERS = 500
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024

DOCUMENT_MEMBER = "word/document.xml"
STYLES_MEMBER = "word/styles.xml"

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_P, _R, _T, _TBL, _TR, _TC = (_W + name for name in ("p", "r", "t", "tbl", "tr", "tc"))
_BODY, _DOCUMENT, _SDT, _SDT_CONTENT, _SDT_PR = (_W + n for n in ("body", "document", "sdt", "sdtContent", "sdtPr"))
_PPR, _PSTYLE, _OUTLINE, _VAL = (_W + name for name in ("pPr", "pStyle", "outlineLvl", "val"))
_TRPR, _TCPR, _GRID_SPAN, _DEL = (_W + name for name in ("trPr", "tcPr", "gridSpan", "del"))
_STYLE, _NAME, _BASED_ON, _STYLE_ID = (_W + name for name in ("style", "name", "basedOn", "styleId"))
_PLACEHOLDER = _W + "showingPlcHdr"
_DROPPED = frozenset({_DEL, _W + "moveFrom"})  # a tracked deletion, and the place a text was moved away from
_TRANSPARENT = frozenset(_W + name for name in ("hyperlink", "smartTag", "ins", "moveTo", "customXml", "fldSimple", "dir", "bdo"))
_BREAKS = frozenset(_W + name for name in ("tab", "br", "cr", "ptab"))  # each one is a space in the text
_NO_BREAK_HYPHEN = _W + "noBreakHyphen"

_HEADING_ID = re.compile(r"heading([1-9])", re.IGNORECASE)
_HEADING_NAME = re.compile(r"heading ([1-9])")  # matched on the lower-cased name: built-in names are stored in English
_BODY_TEXT_LEVEL = 9  # w:outlineLvl 9 means "body text"
_MAX_STYLE_HOPS = 20
_MAX_GRID_SPAN = 100
_SMALL_NUMBER = re.compile(r"[0-9]{1,4}")  # ASCII digits only, and bounded: Word writes 0..9 and a few columns
_UTF_16_32_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
_XML_DECLARATION = re.compile(rb"(?:\xef\xbb\xbf)?<\?xml\b[^>]*>")
_DECLARED_ENCODING = re.compile(rb"""encoding\s*=\s*(["'])(.*?)\1""")
_DTD = re.compile(rb"<!(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_READ_ERRORS = (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error, EOFError, ET.ParseError, OSError)


class DocxError(ValueError):
    """The file is not a DOCX the reader accepts: unreadable, over a limit, not UTF-8, or it hides text."""


class _Malformed(Exception):
    """A value of the untrusted document that the reader cannot use; ``docx_blocks`` makes a DocxError of it."""


@dataclass(frozen=True)
class Block:
    """One block of the document: ``kind`` is ``heading``, ``paragraph`` or ``table``.

    A heading or a paragraph has its ``text``; a table has its ``rows``, each a tuple of cell texts, the first
    row being the header. ``level`` is the level of a heading (1 is the highest, 0 when it does not apply); it is
    information about the heading, not part of its identity, so it does not count in a comparison.
    """

    kind: str
    text: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    level: int = field(default=0, compare=False)


# ---------------------------------------------------------------------------
# the archive
# ---------------------------------------------------------------------------


def _member(archive: zipfile.ZipFile, name: str, label: str, *, required: bool) -> bytes | None:
    """The bytes of the member ``name``, under :data:`MAX_DOCUMENT_BYTES`, or ``None`` if it is optional and absent."""
    infos = [info for info in archive.infolist() if info.filename == name]
    if not infos:
        if required:
            raise DocxError(f"{label}: the archive has no {name}: it is not a Word document")
        return None
    if len(infos) > 1:
        raise DocxError(f"{label}: the archive has {len(infos)} members named {name}")
    limit = MAX_DOCUMENT_BYTES
    if infos[0].file_size > limit:
        raise DocxError(f"{label}: {name} is {infos[0].file_size} bytes decompressed, over the limit of {limit}")
    with archive.open(infos[0]) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise DocxError(f"{label}: {name} is over the limit of {limit} bytes decompressed")
    return data


def _read_parts(path: Path, label: str) -> tuple[bytes, bytes | None]:
    size = path.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        raise DocxError(f"{label}: the archive is {size} bytes, over the limit of {MAX_ARCHIVE_BYTES}")
    with zipfile.ZipFile(path) as archive:
        members = len(archive.infolist())
        if members > MAX_MEMBERS:
            raise DocxError(f"{label}: the archive has {members} members, over the limit of {MAX_MEMBERS}")
        document = _member(archive, DOCUMENT_MEMBER, label, required=True)
        styles = _member(archive, STYLES_MEMBER, label, required=False)
    return document or b"", styles


def _parse(data: bytes, label: str, name: str) -> ET.Element:
    """The root of the XML ``data`` after the checks that make the parser safe: UTF-8 only, no DTD, no entity."""
    declaration = _XML_DECLARATION.match(data)
    declared = _DECLARED_ENCODING.search(declaration.group()) if declaration else None
    not_utf_8 = data.startswith(_UTF_16_32_BOMS) or b"\x00" in data
    if not_utf_8 or (declared is not None and declared.group(2).lower() != b"utf-8"):
        raise DocxError(f"{label}: {name} is not UTF-8 (UTF-16, UTF-32 and other encodings are not supported)")
    if _DTD.search(data):
        raise DocxError(f"{label}: {name} has a document type or entity declaration: it is not accepted")
    try:
        return ET.fromstring(data)  # no DTD, no entity: nothing to expand
    except ET.ParseError as exc:
        raise DocxError(f"{label}: {name} is not well-formed XML ({exc})") from exc


# ---------------------------------------------------------------------------
# styles: which paragraph styles are headings
# ---------------------------------------------------------------------------


def _attribute_number(element: ET.Element | None, what: str) -> int | None:
    """The ``w:val`` of ``element`` as a number, ``None`` if there is no element or no value.

    The value comes from an untrusted file: only one to four ASCII digits are a number (``str.isdigit`` accepts
    other scripts and superscripts, and ``int`` refuses a very long string of digits with a ``ValueError``).

    Raises:
        _Malformed: the value is anything else.
    """
    value = element.get(_VAL) if element is not None else None
    if value is None:
        return None
    if _SMALL_NUMBER.fullmatch(value) is None:
        raise _Malformed(f"{what} has the value {value[:20]!r}, which is not a number of at most four ASCII digits")
    return int(value)


def _outline_level(properties: ET.Element | None) -> int | None:
    """The heading level an ``outlineLvl`` of ``properties`` gives (0: body text), or ``None`` if it has none."""
    number = _attribute_number(properties.find(_OUTLINE) if properties is not None else None, "w:outlineLvl")
    if number is None:
        return None
    return number + 1 if number < _BODY_TEXT_LEVEL else 0


def _style_table(root: ET.Element | None) -> dict[str, tuple[str, str | None, int | None]]:
    """``styleId -> (name, basedOn, outline level)`` of the paragraph styles of ``word/styles.xml``."""
    table: dict[str, tuple[str, str | None, int | None]] = {}
    for style in root.iter(_STYLE) if root is not None else ():
        style_id = style.get(_STYLE_ID)
        if style_id is None:
            continue
        name, based_on = style.find(_NAME), style.find(_BASED_ON)
        table[style_id] = (
            (name.get(_VAL) or "") if name is not None else "",
            based_on.get(_VAL) if based_on is not None else None,
            _outline_level(style.find(_PPR)),
        )
    return table


def _style_level(style_id: str | None, styles: dict[str, tuple[str, str | None, int | None]]) -> int:
    """The heading level of a style: by its id, its outline level or its name, then by the style it is based on."""
    seen: set[str] = set()
    for _ in range(_MAX_STYLE_HOPS):
        if style_id is None or style_id in seen:
            return 0
        seen.add(style_id)
        by_id = _HEADING_ID.fullmatch(style_id)
        if by_id:
            return int(by_id.group(1))
        name, based_on, outline = styles.get(style_id, ("", None, None))
        by_name = _HEADING_NAME.fullmatch(name.lower())
        if outline is not None:
            return outline
        if by_name:
            return int(by_name.group(1))
        style_id = based_on
    return 0


# ---------------------------------------------------------------------------
# the blocks
# ---------------------------------------------------------------------------


def _flatten(parent: ET.Element) -> Iterator[ET.Element]:
    """The children of ``parent`` with transparent containers opened and tracked deletions dropped."""
    for child in parent:
        if child.tag in _DROPPED:
            continue
        if child.tag == _SDT:
            properties = child.find(_SDT_PR)
            content = child.find(_SDT_CONTENT)
            if content is not None and not (properties is not None and properties.find(_PLACEHOLDER) is not None):
                yield from _flatten(content)
        elif child.tag in _TRANSPARENT:
            yield from _flatten(child)
        else:
            yield child


def _has_text(element: ET.Element) -> bool:
    return any(node.tag == _T and (node.text or "").strip() for node in element.iter())


def _run_text(run: ET.Element) -> Iterator[str]:
    for child in run:
        if child.tag == _T:
            yield child.text or ""
        elif child.tag in _BREAKS:
            yield " "
        elif child.tag == _NO_BREAK_HYPHEN:
            yield "-"


def _paragraph_text(paragraph: ET.Element) -> str:
    parts = [text for run in _flatten(paragraph) if run.tag == _R for text in _run_text(run)]
    return " ".join("".join(parts).split())


class _Reader:
    """The walk over one document: it knows the file (for the messages) and the styles (for the headings)."""

    def __init__(self, label: str, styles: dict[str, tuple[str, str | None, int | None]]) -> None:
        self._label = label
        self._styles = styles

    def blocks(self, body: ET.Element) -> list[Block]:
        found: list[Block] = []
        for child in _flatten(body):
            if child.tag == _P:
                text = _paragraph_text(child)
                level = self._heading_level(child) if text else 0
                if text:
                    found.append(Block("heading", text, level=level) if level else Block("paragraph", text))
            elif child.tag == _TBL:
                rows = self._table(child)
                if rows:
                    found.append(Block("table", rows=rows))
            else:
                self._refuse_text(child, "the body")
        return found

    def _heading_level(self, paragraph: ET.Element) -> int:
        properties = paragraph.find(_PPR)
        own = _outline_level(properties)
        if own is not None:
            return own
        style = properties.find(_PSTYLE) if properties is not None else None
        return _style_level(style.get(_VAL) if style is not None else None, self._styles)

    def _refuse_text(self, element: ET.Element, where: str) -> None:
        if _has_text(element):
            tag = element.tag.rsplit("}", 1)[-1]
            raise DocxError(f"{self._label}: {where} has a <{tag}> element with text that the reader cannot place")

    def _table(self, table: ET.Element) -> tuple[tuple[str, ...], ...]:
        rows: list[tuple[str, ...]] = []
        for child in _flatten(table):
            if child.tag != _TR:
                self._refuse_text(child, "a table")
            elif not self._is_deleted(child):
                rows.append(self._cells(child))
        return tuple(rows)

    @staticmethod
    def _is_deleted(row: ET.Element) -> bool:
        properties = row.find(_TRPR)
        return properties is not None and properties.find(_DEL) is not None

    def _cells(self, row: ET.Element) -> tuple[str, ...]:
        cells: list[str] = []
        for child in _flatten(row):
            if child.tag != _TC:
                self._refuse_text(child, "a table row")
                continue
            cells.append(self._cell_text(child))
            cells.extend([""] * (self._span(child) - 1))
        return tuple(cells)

    def _span(self, cell: ET.Element) -> int:
        properties = cell.find(_TCPR)
        number = _attribute_number(properties.find(_GRID_SPAN) if properties is not None else None, "w:gridSpan")
        span = number if number else 1
        if span > _MAX_GRID_SPAN:
            raise DocxError(f"{self._label}: a cell spans {span} columns, over the limit of {_MAX_GRID_SPAN}")
        return span

    def _cell_text(self, cell: ET.Element) -> str:
        texts: list[str] = []
        for child in _flatten(cell):
            if child.tag == _P:
                texts.append(_paragraph_text(child))
            elif child.tag == _TBL:
                texts.extend(text for row in self._table(child) for text in row)
            else:
                self._refuse_text(child, "a table cell")
        return " ".join(" ".join(text for text in texts if text).split())


def docx_blocks(path: Path) -> list[Block]:
    """The headings, paragraphs and tables of the DOCX file at ``path``, in reading order.

    Empty paragraphs and tables without rows give no block. See the module documentation for what is dropped,
    what is kept and the limits that apply.

    Raises:
        DocxError: the file cannot be read as a DOCX, is over a limit, is not UTF-8 or is not WordprocessingML,
            has a document type or entity declaration, is nested too deeply, has an outline level or a grid span
            that is not a small number, or has an element with text that the reader cannot place. The message names
            the file.
    """
    target = Path(path)
    label = target.name
    try:
        document, styles_data = _read_parts(target, label)
        root = _parse(document, label, DOCUMENT_MEMBER)
        if root.tag != _DOCUMENT:
            raise DocxError(f"{label}: {DOCUMENT_MEMBER} is not a WordprocessingML document (root element {root.tag})")
        body = root.find(_BODY)
        if body is None:
            raise DocxError(f"{label}: {DOCUMENT_MEMBER} has no body")
        styles = _style_table(_parse(styles_data, label, STYLES_MEMBER) if styles_data is not None else None)
        return _Reader(label, styles).blocks(body)
    except DocxError:
        raise
    except _Malformed as exc:
        raise DocxError(f"{label}: {exc}") from exc
    except RecursionError as exc:  # before _READ_ERRORS: it is a RuntimeError too
        raise DocxError(f"{label}: the document is nested too deeply to be read") from exc
    except _READ_ERRORS as exc:
        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        raise DocxError(f"{label}: cannot be read as a DOCX file ({type(exc).__name__}: {detail})") from exc
    except ValueError as exc:  # whatever else a value of the untrusted file makes the standard library refuse
        raise DocxError(f"{label}: the document has a value that cannot be read ({type(exc).__name__}: {str(exc)[:100]})") from exc
