"""Plan 03, Task 8 - the stdlib reader of a DOCX file (``docx_text``: DP03-9, R03-48, R03-49).

Every DOCX of these tests is built in memory with ``zipfile`` and a minimal ``word/document.xml``: no Word, no
``pandoc``, no ``python-docx``. The module is standalone (phase 7 of another lane may reuse it), so one test
reads its imports and refuses anything that is not the standard library.
"""
from __future__ import annotations

import ast
import dataclasses
import sys
import zipfile
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from sdlc_asis import docx_text
from sdlc_asis.docx_text import (
    MAX_ARCHIVE_BYTES,
    MAX_DOCUMENT_BYTES,
    MAX_MEMBERS,
    Block,
    DocxError,
    docx_blocks,
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


# ---------------------------------------------------------------------------------------------- builders


def run(text: str) -> str:
    return "<w:r><w:t>" + escape(text) + "</w:t></w:r>"


def para(text: str = "", *, style: str | None = None, outline: int | str | None = None, runs: str | None = None) -> str:
    ppr = ""
    if style is not None:
        ppr += '<w:pStyle w:val="' + style + '"/>'
    if outline is not None:
        ppr += '<w:outlineLvl w:val="' + str(outline) + '"/>'
    if ppr:
        ppr = "<w:pPr>" + ppr + "</w:pPr>"
    content = runs if runs is not None else (run(text) if text else "")
    return "<w:p>" + ppr + content + "</w:p>"


def cell(*paragraphs: str, span: int | str | None = None) -> str:
    tcpr = '<w:tcPr><w:gridSpan w:val="' + str(span) + '"/></w:tcPr>' if span is not None else ""
    return "<w:tc>" + tcpr + "".join(paragraphs) + "</w:tc>"


def row(*cells: str, deleted: bool = False) -> str:
    trpr = '<w:trPr><w:del w:id="9" w:author="x" w:date="2026-12-01T00:00:00Z"/></w:trPr>' if deleted else ""
    return "<w:tr>" + trpr + "".join(cells) + "</w:tr>"


def table(*rows: str) -> str:
    return "<w:tbl><w:tblPr/><w:tblGrid/>" + "".join(rows) + "</w:tbl>"


def simple_row(*texts: str) -> str:
    return row(*(cell(para(text)) for text in texts))


def deleted_run(text: str) -> str:
    return '<w:del w:id="1" w:author="x" w:date="2026-12-01T00:00:00Z"><w:r><w:delText>' + escape(text) + "</w:delText></w:r></w:del>"


def inserted_run(text: str) -> str:
    return '<w:ins w:id="2" w:author="x" w:date="2026-12-01T00:00:00Z">' + run(text) + "</w:ins>"


def document_xml(body: str) -> bytes:
    return (DECLARATION + '<w:document xmlns:w="' + W_NS + '"><w:body>' + body + "</w:body></w:document>").encode("utf-8")


def styles_xml(*styles: str) -> bytes:
    return (DECLARATION + '<w:styles xmlns:w="' + W_NS + '">' + "".join(styles) + "</w:styles>").encode("utf-8")


def style(style_id: str, name: str, *, based_on: str | None = None, outline: int | str | None = None) -> str:
    out = '<w:style w:type="paragraph" w:styleId="' + style_id + '"><w:name w:val="' + name + '"/>'
    if based_on is not None:
        out += '<w:basedOn w:val="' + based_on + '"/>'
    if outline is not None:
        out += '<w:pPr><w:outlineLvl w:val="' + str(outline) + '"/></w:pPr>'
    return out + "</w:style>"


def build(
    tmp_path: Path,
    body: str = "",
    *,
    styles: bytes | None = None,
    document: bytes | None = None,
    members: dict[str, bytes] | None = None,
    name: str = "form.docx",
) -> Path:
    path = tmp_path / name
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("word/document.xml", document if document is not None else document_xml(body))
        if styles is not None:
            archive.writestr("word/styles.xml", styles)
        for member, data in (members or {}).items():
            archive.writestr(member, data)
    return path


# ---------------------------------------------------------------------------------------------- the blocks


def test_reads_headings_paragraphs_and_tables_in_document_order(tmp_path):
    body = (
        para("Questionnaire P01", style="Title")
        + para("repos", style="Heading2")
        + para("Fill in one row per repository.")
        + table(simple_row("id", "url"), simple_row("of-legacy", "../of-legacy"))
    )

    blocks = docx_blocks(build(tmp_path, body))

    assert blocks == [
        Block("paragraph", "Questionnaire P01"),
        Block("heading", "repos"),
        Block("paragraph", "Fill in one row per repository."),
        Block("table", rows=(("id", "url"), ("of-legacy", "../of-legacy"))),
    ]
    assert [block.kind for block in blocks] == ["paragraph", "heading", "paragraph", "table"]
    assert blocks[1].level == 2


def test_block_is_a_frozen_dataclass_with_the_documented_defaults():
    block = Block("heading", "repos")

    assert (block.text, block.rows) == ("repos", ())
    assert Block("table").rows == () and Block("paragraph").text == ""
    with pytest.raises(dataclasses.FrozenInstanceError):
        block.text = "other"  # type: ignore[misc]
    assert Block("heading", "repos", level=3) == Block("heading", "repos")  # the level is information, not identity


def test_empty_paragraphs_and_empty_tables_make_no_block(tmp_path):
    body = para() + para("   ") + "<w:tbl><w:tblPr/><w:tblGrid/></w:tbl>" + para("kept")

    assert docx_blocks(build(tmp_path, body)) == [Block("paragraph", "kept")]


def test_accepts_a_path_given_as_text(tmp_path):
    path = build(tmp_path, para("kept"))

    assert docx_blocks(str(path)) == [Block("paragraph", "kept")]  # type: ignore[arg-type]


# ---------------------------------------------------------------------------------------------- headings (R03-48a)


@pytest.mark.parametrize(
    ("style_id", "styles", "level"),
    [
        ("Heading2", None, 2),
        ("heading4", None, 4),
        ("Titolo2", styles_xml(style("Titolo2", "heading 2")), 2),
        ("Titolo3", styles_xml(style("Titolo3", "Heading 3")), 3),
        ("Custom", styles_xml(style("Custom", "Form section", outline=2)), 3),
        ("Derived", styles_xml(style("Derived", "Derived", based_on="Titolo2"), style("Titolo2", "heading 2")), 2),
        ("Normale", styles_xml(style("Normale", "Normal")), 0),
        ("Unknown", None, 0),
        ("Loop", styles_xml(style("Loop", "Loop", based_on="Back"), style("Back", "Back", based_on="Loop")), 0),
    ],
)
def test_a_paragraph_is_a_heading_by_style_id_style_name_or_outline_level(tmp_path, style_id, styles, level):
    blocks = docx_blocks(build(tmp_path, para("repos", style=style_id), styles=styles))

    assert blocks[0].kind == ("heading" if level else "paragraph")
    assert blocks[0].level == level


def test_an_outline_level_on_the_paragraph_itself_wins_over_its_style(tmp_path):
    as_heading = para("repos", style="Normal", outline=1)
    as_body = para("note", style="Heading2", outline=9)  # outline level 9 is body text, even in a heading style

    blocks = docx_blocks(build(tmp_path, as_heading + as_body))

    assert [(block.kind, block.level) for block in blocks] == [("heading", 2), ("paragraph", 0)]


# ---------------------------------------------------------------------------------------------- cells (R03-49)


def test_a_cell_with_two_paragraphs_is_one_value_with_the_words_joined_by_a_space(tmp_path):
    body = table(simple_row("blocker"), row(cell(para("Read-only account"), para(""), para("not yet released"))))

    blocks = docx_blocks(build(tmp_path, body))

    assert blocks[0].rows[1] == ("Read-only account not yet released",)


def test_breaks_tabs_and_runs_of_blanks_become_single_spaces(tmp_path):
    runs = run("one") + "<w:r><w:br/><w:t>two</w:t></w:r>" + "<w:r><w:tab/><w:cr/><w:t>   three \n four</w:t></w:r>"
    body = table(row(cell(para(runs=runs))))

    assert docx_blocks(build(tmp_path, body))[0].rows == (("one two three four",),)


def test_a_cell_spanning_columns_keeps_the_columns_aligned(tmp_path):
    body = table(simple_row("id", "access", "owner"), row(cell(para("a")), cell(para("granted"), span=2)))

    assert docx_blocks(build(tmp_path, body))[0].rows[1] == ("a", "granted", "")


def test_a_nested_table_in_a_cell_is_read_into_the_text_of_the_cell(tmp_path):
    inner = table(simple_row("x", "y"))
    body = table(row(cell(para("outer"), inner)))

    assert docx_blocks(build(tmp_path, body))[0].rows == (("outer x y",),)


# ---------------------------------------------------------------------------------------------- tracked changes


def test_a_tracked_deletion_is_dropped_and_a_tracked_insertion_is_kept(tmp_path):
    paragraph = para(runs=run("access: ") + deleted_run("granted") + inserted_run("pending"))
    moved = para(
        runs='<w:moveFrom w:id="3" w:author="x" w:date="2026-12-01T00:00:00Z">'
        + run("old place")
        + '</w:moveFrom><w:moveTo w:id="4" w:author="x" w:date="2026-12-01T00:00:00Z">'
        + run("new place")
        + "</w:moveTo>"
    )

    blocks = docx_blocks(build(tmp_path, paragraph + moved))

    assert [block.text for block in blocks] == ["access: pending", "new place"]


def test_a_row_deleted_with_a_tracked_change_is_not_a_row(tmp_path):
    gone = row(cell(para(runs=deleted_run("ghost"))), cell(para(runs=deleted_run("granted"))), deleted=True)
    body = table(simple_row("id", "access"), gone, simple_row("real", "pending"))

    assert docx_blocks(build(tmp_path, body))[0].rows == (("id", "access"), ("real", "pending"))


# ---------------------------------------------------------------------------------------------- walker (R03-48c)


def test_content_controls_hyperlinks_smart_tags_and_insertions_are_transparent(tmp_path):
    sdt_block = "<w:sdt><w:sdtPr/><w:sdtContent>" + para("inside a control", style="Heading2") + "</w:sdtContent></w:sdt>"
    sdt_table = "<w:sdt><w:sdtPr/><w:sdtContent>" + table(simple_row("a", "b")) + "</w:sdtContent></w:sdt>"
    inserted_paragraph = '<w:ins w:id="5" w:author="x" w:date="2026-12-01T00:00:00Z">' + para("inserted paragraph") + "</w:ins>"
    deleted_paragraph = '<w:del w:id="6" w:author="x" w:date="2026-12-01T00:00:00Z">' + para("deleted paragraph") + "</w:del>"
    wrapped_runs = (
        "<w:hyperlink>" + run("link ") + "</w:hyperlink>"
        + "<w:smartTag>" + run("smart ") + "</w:smartTag>"
        + "<w:sdt><w:sdtPr/><w:sdtContent>" + run("control") + "</w:sdtContent></w:sdt>"
    )
    body = sdt_block + sdt_table + inserted_paragraph + deleted_paragraph + para(runs=wrapped_runs)

    blocks = docx_blocks(build(tmp_path, body))

    assert blocks == [
        Block("heading", "inside a control"),
        Block("table", rows=(("a", "b"),)),
        Block("paragraph", "inserted paragraph"),
        Block("paragraph", "link smart control"),
    ]


def test_rows_and_cells_inside_content_controls_are_read(tmp_path):
    wrapped_row = "<w:sdt><w:sdtContent>" + simple_row("in", "control") + "</w:sdtContent></w:sdt>"
    wrapped_cell = row("<w:sdt><w:sdtContent>" + cell(para("wrapped")) + "</w:sdtContent></w:sdt>")

    blocks = docx_blocks(build(tmp_path, table(simple_row("h1", "h2"), wrapped_row, wrapped_cell)))

    assert blocks[0].rows == (("h1", "h2"), ("in", "control"), ("wrapped",))


def test_a_content_control_that_still_shows_its_placeholder_has_no_value(tmp_path):
    placeholder = (
        "<w:sdt><w:sdtPr><w:showingPlcHdr/></w:sdtPr><w:sdtContent>"
        + run("Click here to enter text.")
        + "</w:sdtContent></w:sdt>"
    )
    filled = "<w:sdt><w:sdtPr/><w:sdtContent>" + run("granted") + "</w:sdtContent></w:sdt>"
    body = table(row(cell(para(runs=placeholder)), cell(para(runs=filled))))

    assert docx_blocks(build(tmp_path, body))[0].rows == (("", "granted"),)


def test_an_unknown_body_element_that_holds_text_is_refused_not_skipped(tmp_path):
    body = para("kept") + "<w:textFrame><w:r><w:t>hidden answer</w:t></w:r></w:textFrame>"
    path = build(tmp_path, body)

    with pytest.raises(DocxError, match=r"form\.docx.*textFrame"):
        docx_blocks(path)


def test_unknown_elements_without_text_are_ignored(tmp_path):
    body = '<w:bookmarkStart w:id="0" w:name="x"/>' + para("kept") + "<w:sectPr/>" + '<w:bookmarkEnd w:id="0"/>'

    assert docx_blocks(build(tmp_path, body)) == [Block("paragraph", "kept")]


def test_an_unknown_element_with_text_inside_a_table_is_refused(tmp_path):
    body = "<w:tbl><w:tblPr/><w:tbl2><w:t>lost</w:t></w:tbl2></w:tbl>"

    with pytest.raises(DocxError, match=r"form\.docx"):
        docx_blocks(build(tmp_path, body))


# ---------------------------------------------------------------------------------------------- limits and hardening


def test_the_limits_are_the_documented_ones():
    assert (MAX_ARCHIVE_BYTES, MAX_MEMBERS, MAX_DOCUMENT_BYTES) == (10 * 1024 * 1024, 500, 20 * 1024 * 1024)
    assert issubclass(DocxError, ValueError)


def test_an_archive_over_the_limit_is_refused(tmp_path, monkeypatch):
    path = build(tmp_path, para("kept"))
    monkeypatch.setattr(docx_text, "MAX_ARCHIVE_BYTES", path.stat().st_size - 1)

    with pytest.raises(DocxError, match=r"form\.docx.*archive"):
        docx_blocks(path)


def test_an_archive_at_the_limit_is_read(tmp_path, monkeypatch):
    path = build(tmp_path, para("kept"))
    monkeypatch.setattr(docx_text, "MAX_ARCHIVE_BYTES", path.stat().st_size)

    assert docx_blocks(path) == [Block("paragraph", "kept")]


def test_too_many_members_are_refused(tmp_path, monkeypatch):
    path = build(tmp_path, para("kept"), members={"word/extra" + str(n) + ".xml": b"<x/>" for n in range(5)})
    monkeypatch.setattr(docx_text, "MAX_MEMBERS", 4)

    with pytest.raises(DocxError, match=r"form\.docx.*members"):
        docx_blocks(path)


def test_a_document_over_the_limit_is_refused_by_its_declared_and_by_its_real_size(tmp_path, monkeypatch):
    path = build(tmp_path, para("a" * 200))
    monkeypatch.setattr(docx_text, "MAX_DOCUMENT_BYTES", 100)

    with pytest.raises(DocxError, match=r"form\.docx.*document\.xml.*100"):
        docx_blocks(path)


def test_the_document_is_read_with_a_bounded_read_whatever_the_zip_declares(tmp_path, monkeypatch):
    path = build(tmp_path, para("kept"))
    monkeypatch.setattr(docx_text, "MAX_DOCUMENT_BYTES", 10_000)
    asked: list[int] = []

    class Endless:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            asked.append(size)
            return b"<" + b"x" * (size if size > 0 else 10**6)

    monkeypatch.setattr(zipfile.ZipFile, "open", lambda self, *args, **kwargs: Endless())

    with pytest.raises(DocxError, match=r"form\.docx.*document\.xml.*10000"):
        docx_blocks(path)
    assert asked == [10_001]


@pytest.mark.parametrize(
    "xml",
    [
        b'<!DOCTYPE foo [<!ENTITY x "y">]>',
        b"<!DOCTYPE foo>",
        b"<!doctype foo>",
        b'<!ENTITY lol "lol">',
    ],
)
def test_a_document_type_or_entity_declaration_is_refused(tmp_path, xml):
    document = DECLARATION.encode("utf-8") + xml + document_xml(para("kept"))[len(DECLARATION):]

    with pytest.raises(DocxError, match=r"form\.docx.*(?i:document type|entity)"):
        docx_blocks(build(tmp_path, document=document))


def test_a_billion_laughs_document_is_refused_before_it_is_parsed(tmp_path):
    lol = (
        DECLARATION
        + '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>'
        + '<w:document xmlns:w="' + W_NS + '"><w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>'
    ).encode("utf-8")

    with pytest.raises(DocxError, match=r"form\.docx"):
        docx_blocks(build(tmp_path, document=lol))


@pytest.mark.parametrize(
    "document",
    [
        document_xml(para("x")).decode("utf-8").encode("utf-16"),  # UTF-16 with a BOM
        document_xml(para("x")).decode("utf-8").encode("utf-16-le"),  # UTF-16 without a BOM
        document_xml(para("x")).decode("utf-8").encode("utf-32"),
        document_xml(para("x")).replace(b'encoding="UTF-8"', b'encoding="ISO-8859-1"'),
        document_xml(para("x")).replace(b'encoding="UTF-8"', b'encoding="utf-16"'),
    ],
    ids=["utf-16-bom", "utf-16-no-bom", "utf-32", "latin-1-declared", "utf-16-declared"],
)
def test_a_document_that_is_not_utf_8_is_refused(tmp_path, document):
    with pytest.raises(DocxError, match=r"form\.docx.*UTF-8"):
        docx_blocks(build(tmp_path, document=document))


def test_a_utf_8_document_with_a_byte_order_mark_is_read(tmp_path):
    document = b"\xef\xbb\xbf" + document_xml(para("kept"))

    assert docx_blocks(build(tmp_path, document=document)) == [Block("paragraph", "kept")]


def test_a_missing_word_document_is_refused(tmp_path):
    path = tmp_path / "form.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/other.xml", b"<x/>")

    with pytest.raises(DocxError, match=r"form\.docx.*word/document\.xml"):
        docx_blocks(path)


def test_a_document_that_is_not_word_is_refused(tmp_path):
    not_word = (DECLARATION + "<root><body/></root>").encode("utf-8")
    no_body = (DECLARATION + '<w:document xmlns:w="' + W_NS + '"/>').encode("utf-8")

    with pytest.raises(DocxError, match=r"form\.docx.*WordprocessingML"):
        docx_blocks(build(tmp_path, document=not_word))
    with pytest.raises(DocxError, match=r"form\.docx.*body"):
        docx_blocks(build(tmp_path, document=no_body))


def test_malformed_xml_is_a_docx_error_that_names_the_file(tmp_path):
    with pytest.raises(DocxError, match=r"form\.docx.*document\.xml"):
        docx_blocks(build(tmp_path, document=b"<w:document><w:body></w:document>"))


def test_malformed_styles_are_a_docx_error_that_names_the_file(tmp_path):
    with pytest.raises(DocxError, match=r"form\.docx.*styles\.xml"):
        docx_blocks(build(tmp_path, para("x"), styles=b"<w:styles>"))


def test_a_file_that_is_not_a_zip_is_a_docx_error(tmp_path):
    path = tmp_path / "form.docx"
    path.write_bytes(b"not a zip at all")

    with pytest.raises(DocxError, match=r"form\.docx"):
        docx_blocks(path)


def test_a_missing_file_and_a_folder_are_docx_errors(tmp_path):
    with pytest.raises(DocxError, match=r"absent\.docx"):
        docx_blocks(tmp_path / "absent.docx")
    folder = tmp_path / "folder.docx"
    folder.mkdir()
    with pytest.raises(DocxError, match=r"folder\.docx"):
        docx_blocks(folder)


@pytest.mark.parametrize("error", [RuntimeError, NotImplementedError, zlib.error, EOFError, zipfile.BadZipFile, OSError])
def test_every_failure_of_zipfile_is_mapped_to_a_docx_error(tmp_path, monkeypatch, error):
    path = build(tmp_path, para("kept"))

    def boom(self, *args, **kwargs):
        raise error("boom")

    monkeypatch.setattr(zipfile.ZipFile, "open", boom)

    with pytest.raises(DocxError, match=r"form\.docx"):
        docx_blocks(path)


def test_a_corrupted_compressed_stream_is_a_docx_error(tmp_path):
    path = build(tmp_path, para("kept " * 200))
    data = bytearray(path.read_bytes())
    start = data.index(b"word/document.xml") + len(b"word/document.xml") + 4
    for offset in range(start, start + 12):
        data[offset] ^= 0xFF
    path.write_bytes(bytes(data))

    with pytest.raises(DocxError, match=r"form\.docx"):
        docx_blocks(path)


def test_a_deeply_nested_document_is_a_docx_error_not_a_recursion_error(tmp_path):
    depth = 6000
    nested = "<w:ins>" * depth + run("deep") + "</w:ins>" * depth

    with pytest.raises(DocxError, match=r"form\.docx.*(?i:deep|nest)"):
        docx_blocks(build(tmp_path, "<w:p>" + nested + "</w:p>"))


def test_a_grid_span_that_would_allocate_a_huge_row_is_refused(tmp_path):
    body = table(row(cell(para("a"), span=1000)))

    with pytest.raises(DocxError, match=r"form\.docx.*spans 1000 columns"):
        docx_blocks(build(tmp_path, body))


# A number that Word never writes for these attributes: str.isdigit() is true for the first two, and int() of
# the third hits the limit of Python on the length of a number made of digits.
GARBLED_NUMBERS = [
    pytest.param("²", id="superscript-two"),
    pytest.param("٣", id="arabic-indic-three"),
    pytest.param("9" * 5000, id="five-thousand-digits"),
    pytest.param("12345", id="five-digits"),
    pytest.param("-1", id="negative"),
    pytest.param("1.5", id="decimal"),
    pytest.param("two", id="word"),
    pytest.param("", id="empty"),
]


@pytest.mark.parametrize("value", GARBLED_NUMBERS)
def test_a_garbled_outline_level_on_a_paragraph_is_a_docx_error_that_names_the_file(tmp_path, value):
    path = build(tmp_path, para("repos", outline=value))

    with pytest.raises(DocxError, match=r"form\.docx.*w:outlineLvl") as caught:
        docx_blocks(path)

    assert str(caught.value).count("form.docx") == 1 and len(str(caught.value)) < 300


@pytest.mark.parametrize("value", GARBLED_NUMBERS)
def test_a_garbled_outline_level_in_a_style_is_a_docx_error_that_names_the_file(tmp_path, value):
    path = build(tmp_path, para("repos", style="Custom"), styles=styles_xml(style("Custom", "Form section", outline=value)))

    with pytest.raises(DocxError, match=r"form\.docx.*w:outlineLvl") as caught:
        docx_blocks(path)

    assert str(caught.value).count("form.docx") == 1 and len(str(caught.value)) < 300


@pytest.mark.parametrize("value", GARBLED_NUMBERS)
def test_a_garbled_grid_span_is_a_docx_error_that_names_the_file(tmp_path, value):
    path = build(tmp_path, table(row(cell(para("a"), span=value))))

    with pytest.raises(DocxError, match=r"form\.docx.*w:gridSpan") as caught:
        docx_blocks(path)

    assert str(caught.value).count("form.docx") == 1 and len(str(caught.value)) < 300


def test_numbers_written_with_ascii_digits_are_still_read(tmp_path):
    body = para("repos", outline="01") + table(row(cell(para("a"), span="02"), cell(para("b"))))

    blocks = docx_blocks(build(tmp_path, body))

    assert blocks[0] == Block("heading", "repos") and blocks[0].level == 2
    assert blocks[1].rows == (("a", "", "b"),)


def test_a_docx_error_is_not_wrapped_a_second_time(tmp_path):
    hidden_text = build(tmp_path, para("kept") + "<w:textFrame><w:r><w:t>x</w:t></w:r></w:textFrame>", name="hidden.docx")
    doctype = build(tmp_path, document=DECLARATION.encode("utf-8") + b"<!DOCTYPE a><a/>", name="doctype.docx")

    for path in (hidden_text, doctype):
        with pytest.raises(DocxError) as caught:
            docx_blocks(path)
        assert str(caught.value).count(path.name) == 1 and "DocxError" not in str(caught.value)


def test_a_value_error_that_nothing_foresaw_is_still_a_docx_error(tmp_path, monkeypatch):
    path = build(tmp_path, para("kept"))

    def boom(paragraph):
        raise ValueError("boom")

    monkeypatch.setattr(docx_text, "_paragraph_text", boom)

    with pytest.raises(DocxError, match=r"form\.docx.*boom") as caught:
        docx_blocks(path)

    assert str(caught.value).count("form.docx") == 1


# ---------------------------------------------------------------------------------------------- standalone module


def test_the_module_imports_only_the_standard_library():
    source = Path(docx_text.__file__).read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import ties the module to the package"
            imported.add((node.module or "").split(".")[0])

    assert imported <= set(sys.stdlib_module_names) | {"__future__"}, sorted(imported - set(sys.stdlib_module_names))


def test_the_module_stays_under_the_size_limit():
    assert len(Path(docx_text.__file__).read_text(encoding="utf-8").splitlines()) < 800
