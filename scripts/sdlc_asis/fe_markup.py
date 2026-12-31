"""Reader of the JSP and HTML pages of phase 4 (plan 04b, DP04b-4, DP04b-7).

``read_page(text, language)`` turns the text of one page into a :class:`Page`: the title, the forms, the
links that navigate (``<a href>``, ``<form action>``, ``response.sendRedirect``, ``<jsp:forward>``), the script
includes and the inline scripts, the named controls of the forms and the ``sendError`` responses. It is a pure
function: it reads no file and writes nothing.

The reader does NOT mask the whole page with ``lexing.mask(text, "jsp")``: that blanks the value of every
attribute (``href="x.jsp"`` becomes spaces) and takes an apostrophe of the HTML text for a literal that hides the
rest of the line. It has its own tokenizer, in two phases like a JSP container:

1. The JSP phase finds the ``<%-- --%>`` comments and the ``<% %>``, ``<%= %>``, ``<%! %>`` and ``<%@ %>``
   elements. From them it builds three views of the page, all with the SAME LENGTH as the text and with every
   line break kept (as ``importgraph._blank`` does), so that an offset or a line found in a view is valid in the
   text: the text for the body of a ``<script>`` (a JSP comment is blank, any other element a run of NUL characters,
   which the reader of the script does not take for white space), the HTML view (a scriptlet or
   an ``${...}`` expression is a run of placeholder characters, so that a ``>`` or a quote inside it cannot cut a
   tag), and the Java view (only the code of the scriptlets, all of it, across the template text).
2. The HTML phase scans the HTML view for tags and attributes. A comment ``<!-- -->`` is skipped; the body of
   ``<script>``, ``<style>`` and ``<title>`` is raw text up to its closing tag. Pages in ``html`` go through the
   same two phases.

The Java view goes through ``lexing.mask(..., "java")`` and is used only for ``sendRedirect`` and ``sendError``
(and, for the latter, the condition of the ``if`` that holds it), so a commented-out call or a call inside a
string is never read.

What a JSP expression becomes: in the title, in the name of a field, in the target of a link and in the other
attribute values read here, every JSP element (``<%= %>``, ``<% %>``) and every ``${...}`` expression is replaced
by ``*`` (adjacent ones give one ``*``): ``art_<%= i %>`` is ``art_*``, ``dettaglio.jsp?id=<%= x %>`` is
``dettaglio.jsp?id=*``. Only ``Form.onsubmit`` is the raw text of the attribute.

A page that does not close a tag, a scriptlet, a comment or the body of a ``<script>``, ``<style>`` or ``<title>``
raises :class:`PageParseError`: the caller reports the file as partially parsed (invariant 7).

Known limits: an unbraced ``else`` gives the call it holds no condition; a braced one gives the negation of every
condition of its chain (``!(a) && !(b)``), and the block of an ``else if`` gives its own condition, not the negation
of the earlier ones; ``<c:redirect>``, ``<frame src>``, ``<iframe src>``, ``<meta http-equiv="refresh">`` and the
handlers other than ``onsubmit`` are not read (a navigation that they would make is neither an edge nor a row of the
frontier); a markup tag inside a conditional comment (``<!--[if IE]> ... <![endif]-->``) is a comment.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import NamedTuple

from .lexing import mask

__all__ = [
    "ErrorResponse",
    "Field",
    "Form",
    "InlineScript",
    "Link",
    "Page",
    "PageParseError",
    "ScriptRef",
    "read_page",
]

_LANGUAGES = ("jsp", "html")
_DYNAMIC = "\x00"  # a JSP element or an EL expression, in the HTML view
_DYNAMIC_BREAK = "\x01"  # a line break inside one of them (the real line breaks stay in the text only)

_NOT_A_BREAK = re.compile(r"[^\n]")
_ANY_CHAR = re.compile(r".", re.DOTALL)
_EL = re.compile(r"[$#]\{[^}]*\}")
_DYNAMIC_RUN = re.compile(r"[\x00\x01]+")

_TAG_OPEN = re.compile(r"<(?:!--|[!?]|/?[A-Za-z])")
_TAG_NAME = re.compile(r"<(/?)([A-Za-z][^\s/>\x00\x01]*)")
_SKIP = re.compile(r"[\s\x00\x01]*")
_ATTRIBUTE_NAME = re.compile(r"""[^\s"'=<>/\x00\x01]+""")
_EQUALS = re.compile(r"\s*=\s*")
_UNQUOTED = re.compile(r"[^\s>]*")
# A quoted value may hold a custom action such as `<c:url value="/x.jsp"/>`: a JSP element, so its quotes and `>`
# do not end the value. An action is a whole tag (`<prefix:name`, attributes with their own quotes, `>`): a `<` and a
# word and a colon in the text of a value (`title="a<b:c"`, `onclick="if (i<max:2) go()"`) is not one.
_ACTION = (
    r"<[A-Za-z][\w.-]*:[A-Za-z][\w.-]*(?=[\s/>])"
    r"""(?:\s+[^\s"'=/<>]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'<>]+))?)*"""
    r"\s*/?>"
)
_QUOTED = {
    '"': re.compile(rf'"((?:{_ACTION}|[^"])*+)"'),
    "'": re.compile(rf"'((?:{_ACTION}|[^'])*+)'"),
}
_CUSTOM_ACTION = re.compile(rf"{_ACTION}|</[A-Za-z][\w.-]*:[A-Za-z][\w.-]*\s*>")  # an opening or a closing tag

_SMALL_NUMBER = re.compile(r"[0-9]{1,9}")  # a bound on the digits: no ValueError for a long or a non-ASCII number

_LEGACY_OPEN = re.compile(r"^[ \t]*<!--[^\n]*", re.MULTILINE)
_LEGACY_CLOSE = re.compile(r"^[ \t]*-->[^\n]*", re.MULTILINE)

_CALL = re.compile(r"(?<![\w$])(sendRedirect|sendError)\s*\(")
_PAREN = re.compile(r"[()]")
_BRACE = re.compile(r"[{}]")
_RECEIVER = re.compile(r"(?:[\w$]+\s*\.\s*)+$")
_IF_KEYWORD = re.compile(r"(?<![\w$])if$")
_ELSE_KEYWORD = re.compile(r"(?<![\w$])else$")
_ENCODE_CALL = re.compile(r"(?:[\w$]+\s*\.\s*)*encode(?:Redirect)?URL\s*\(")
_STRING_LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
_STATUS_CONSTANT = re.compile(r"(?:[\w$]+\s*\.\s*)*SC_([A-Z_]+)")

# The constants of HttpServletResponse that a page is likely to use (name without the `SC_` prefix).
_STATUS_CODES = {
    "OK": 200, "CREATED": 201, "ACCEPTED": 202, "NO_CONTENT": 204,
    "MOVED_PERMANENTLY": 301, "MOVED_TEMPORARILY": 302, "FOUND": 302, "SEE_OTHER": 303,
    "NOT_MODIFIED": 304, "TEMPORARY_REDIRECT": 307,
    "BAD_REQUEST": 400, "UNAUTHORIZED": 401, "PAYMENT_REQUIRED": 402, "FORBIDDEN": 403, "NOT_FOUND": 404,
    "METHOD_NOT_ALLOWED": 405, "NOT_ACCEPTABLE": 406, "REQUEST_TIMEOUT": 408, "CONFLICT": 409, "GONE": 410,
    "LENGTH_REQUIRED": 411, "PRECONDITION_FAILED": 412, "REQUEST_ENTITY_TOO_LARGE": 413,
    "UNSUPPORTED_MEDIA_TYPE": 415,
    "INTERNAL_SERVER_ERROR": 500, "NOT_IMPLEMENTED": 501, "BAD_GATEWAY": 502, "SERVICE_UNAVAILABLE": 503,
    "GATEWAY_TIMEOUT": 504,
}  # fmt: skip


class PageParseError(ValueError):
    """A tag, a scriptlet, a comment or a raw-text body of the page is not closed."""


@dataclass(frozen=True)
class Form:
    """A ``<form>``: ``key`` is the ``name``, or ``form@L<line>`` when it has none (``#2``, ``#3``... on a clash)."""

    key: str
    name: str | None
    action: str | None
    method: str
    onsubmit: str | None  # the raw text of the attribute, JSP elements included
    line: int


@dataclass(frozen=True)
class Link:
    """A navigation: ``kind`` is ``href``, ``action``, ``redirect`` or ``forward``; ``offset`` orders a line."""

    target: str
    kind: str
    method: str | None  # GET for href, the method of the form for action, None for redirect and forward
    line: int
    offset: int


@dataclass(frozen=True)
class ScriptRef:
    """A ``<script src="...">``."""

    src: str
    line: int


@dataclass(frozen=True)
class Field:
    """A named control (``input``, ``select``, ``textarea``, ``button``); ``form`` is a form key or ``None``."""

    form: str | None
    name: str
    type: str
    required: bool
    maxlength: int | None
    pattern: str | None
    line: int


@dataclass(frozen=True)
class InlineScript:
    """The body of a ``<script>`` without ``src``, with the same length and line breaks as in the page.

    A JSP comment and the ``<!--`` and ``-->`` lines that hide a script from old browsers are blanked; any other JSP
    element (``<%= %>``, ``<% %>``) is a run of NUL characters, one per character and the line breaks kept, which is
    neither white space nor part of a word: ``var x = <%= y %>`` has a value that is not known. ``first_line`` is the
    line of the first character of ``text``: the line where the ``<script>`` tag ends.
    """

    text: str
    first_line: int


@dataclass(frozen=True)
class ErrorResponse:
    """A ``response.sendError(status)``; ``condition`` is the text of the ``if`` that holds it, or ``None``."""

    status: int | str  # a number, or the text of the argument when it is not a literal or a known SC_ constant
    condition: str | None
    line: int


@dataclass(frozen=True)
class Page:
    title: str | None
    forms: tuple[Form, ...]
    links: tuple[Link, ...]  # sorted by (line, offset)
    scripts: tuple[ScriptRef, ...]
    inline_scripts: tuple[InlineScript, ...]
    fields: tuple[Field, ...]  # every occurrence, in the order of the page
    errors: tuple[ErrorResponse, ...]


# -- text, lines, views ------------------------------------------------------------------------------------------


class _Source:
    """The LF-normalized text of a page and its table of line starts."""

    def __init__(self, text: str) -> None:
        self.text = text
        self._starts = [0] + [found.end() for found in re.finditer("\n", text)]

    def line_at(self, offset: int) -> int:
        return bisect.bisect_right(self._starts, offset)


def _blank(text: str) -> str:
    """``text`` with the same length and line breaks, every other character a space."""
    return _NOT_A_BREAK.sub(" ", text)


def _placeholder(text: str) -> str:
    return _ANY_CHAR.sub(lambda found: _DYNAMIC_BREAK if found.group() == "\n" else _DYNAMIC, text)


def _dynamic(text: str) -> str:
    """``text`` with the same length and line breaks, every other character ``_DYNAMIC``: not white space."""
    return _NOT_A_BREAK.sub(_DYNAMIC, text)


class _Element(NamedTuple):
    start: int
    end: int
    kind: str  # "--" comment, "@" directive, "=" expression, "!" declaration, "" scriptlet
    code_start: int
    code_end: int


def _jsp_elements(src: _Source) -> list[_Element]:
    text = src.text
    elements: list[_Element] = []
    pos = 0
    while True:
        start = text.find("<%", pos)
        if start < 0:
            return elements
        if text.startswith("<%--", start):
            close = text.find("--%>", start + 4)
            if close < 0:
                raise PageParseError(f"unclosed JSP comment at line {src.line_at(start)}")
            elements.append(_Element(start, close + 4, "--", start + 4, close))
            pos = close + 4
            continue
        close = text.find("%>", start + 2)
        if close < 0:
            raise PageParseError(f"unclosed JSP element at line {src.line_at(start)}")
        kind = text[start + 2] if text[start + 2 : start + 3] in ("@", "=", "!") else ""
        elements.append(_Element(start, close + 2, kind, start + 2 + len(kind), close))
        pos = close + 2


def _views(text: str, elements: list[_Element]) -> tuple[str, str]:
    """``(text for the body of a script, HTML view)``, both with the length of ``text``.

    In the first a JSP comment is blank and any other JSP element is a run of ``_DYNAMIC`` (NUL), so that the reader
    of the script knows that something stood there that it cannot read, and does not take it for white space.
    """
    plain: list[str] = []
    html: list[str] = []
    pos = 0
    for element in elements:
        gap = text[pos : element.start]
        span = text[element.start : element.end]
        plain.extend((gap, _blank(span) if element.kind == "--" else _dynamic(span)))
        html.extend((gap, _blank(span) if element.kind == "--" else _placeholder(span)))
        pos = element.end
    plain.append(text[pos:])
    html.append(text[pos:])
    return "".join(plain), _EL.sub(lambda found: _placeholder(found.group()), "".join(html))


def _java_view(text: str, elements: list[_Element]) -> str:
    """Only the code of the scriptlets (declarations and expressions too), the rest blank; the length of ``text``."""
    parts: list[str] = []
    pos = 0
    for element in elements:
        parts.append(_blank(text[pos : element.start]))
        if element.kind in ("--", "@"):
            parts.append(_blank(text[element.start : element.end]))
        else:
            parts.append(_blank(text[element.start : element.code_start]))
            parts.append(text[element.code_start : element.code_end])
            parts.append("\n ")  # the end mark `%>`: a `//` comment of the code stops here
        pos = element.end
    parts.append(_blank(text[pos:]))
    return "".join(parts)


# -- HTML phase --------------------------------------------------------------------------------------------------


class _Attr(NamedTuple):
    value: str | None  # in the HTML view; None for an attribute without value
    start: int  # offset of the value (of the name when there is no value)


class _Tag(NamedTuple):
    name: str
    closing: bool
    attrs: dict[str, _Attr]  # the first occurrence of each name
    start: int
    end: int
    self_closing: bool


def _parse_tag(src: _Source, view: str, start: int) -> _Tag:
    found = _TAG_NAME.match(view, start)
    assert found is not None
    name = found.group(2).lower()
    attrs: dict[str, _Attr] = {}
    self_closing = False
    pos = found.end()

    def unclosed() -> PageParseError:
        return PageParseError(f"unclosed tag <{name}> at line {src.line_at(start)}")

    while True:
        pos = _SKIP.match(view, pos).end()
        if pos >= len(view):
            raise unclosed()
        char = view[pos]
        if char == ">":
            return _Tag(name, bool(found.group(1)), attrs, start, pos + 1, self_closing)
        if char == "/":
            self_closing = view[pos + 1 : pos + 2] == ">"
            pos += 1
            continue
        attr_name = _ATTRIBUTE_NAME.match(view, pos)
        if attr_name is None:  # a stray quote, `=` or `<`
            pos += 1
            continue
        pos = attr_name.end()
        key = attr_name.group().lower()
        equals = _EQUALS.match(view, pos)
        if equals is None:
            attrs.setdefault(key, _Attr(None, attr_name.start()))
            continue
        pos = equals.end()
        if pos >= len(view):
            raise unclosed()
        if view[pos] in "\"'":
            quoted = _QUOTED[view[pos]].match(view, pos)
            if quoted is None:
                raise unclosed()
            attrs.setdefault(key, _Attr(quoted.group(1), pos + 1))
            pos = quoted.end()
        else:
            value = _UNQUOTED.match(view, pos)
            attrs.setdefault(key, _Attr(value.group(), pos))
            pos = value.end()


def _custom_actions(text: str) -> str:
    """``text`` with every custom action (``<c:out .../>``, ``</fmt:message>``) replaced by one ``_DYNAMIC``."""
    return _CUSTOM_ACTION.sub(_DYNAMIC, text)


def _value(tag: _Tag, name: str) -> str | None:
    """The value of an attribute with every JSP element replaced by ``*``; ``None`` if absent or without value."""
    attr = tag.attrs.get(name)
    if attr is None or attr.value is None:
        return None
    return _DYNAMIC_RUN.sub("*", _custom_actions(attr.value)).strip()


def _line_of(src: _Source, tag: _Tag, name: str) -> int:
    return src.line_at(tag.attrs[name].start)


def _link(src: _Source, tag: _Tag, attribute: str, kind: str, method: str | None) -> Link:
    """The link made by the value of ``attribute``; its line and offset are those of the value."""
    return Link(_value(tag, attribute) or "", kind, method, _line_of(src, tag, attribute), tag.attrs[attribute].start)


def _is_javascript(tag: _Tag) -> bool:
    kind = (_value(tag, "type") or "").lower()
    if kind:
        return "javascript" in kind or "ecmascript" in kind or kind == "module"
    language = (_value(tag, "language") or "").lower()
    if language:
        return any(word in language for word in ("javascript", "jscript", "ecmascript"))
    return True


def _blank_match(found: re.Match[str]) -> str:
    return _blank(found.group())


def _close_of(src: _Source, view: str, tag: _Tag) -> int:
    """Offset of the closing tag of a raw-text element (``script``, ``style``, ``title``)."""
    closing = re.compile(rf"</{tag.name}(?=[\s/>])", re.IGNORECASE).search(view, tag.end)
    if closing is None:
        raise PageParseError(f"unclosed <{tag.name}> at line {src.line_at(tag.start)}")
    return closing.start()


class _Markup:
    """What the HTML phase collects."""

    def __init__(self) -> None:
        self.title: str | None = None
        self.forms: list[Form] = []
        self.links: list[Link] = []
        self.scripts: list[ScriptRef] = []
        self.inline: list[InlineScript] = []
        self.fields: list[Field] = []


def _read_markup(src: _Source, view: str, plain: str) -> _Markup:
    out = _Markup()
    keys: set[str] = set()
    current: str | None = None
    pos = 0
    while True:
        opener = _TAG_OPEN.search(view, pos)
        if opener is None:
            return out
        start = opener.start()
        token = opener.group()
        if token == "<!--":
            close = view.find("-->", start + 4)
            if close < 0:
                raise PageParseError(f"unclosed comment at line {src.line_at(start)}")
            pos = close + 3
            continue
        if token in ("<!", "<?"):
            close = view.find(">", start)
            if close < 0:
                raise PageParseError(f"unclosed declaration at line {src.line_at(start)}")
            pos = close + 1
            continue
        tag = _parse_tag(src, view, start)
        pos = tag.end
        if tag.closing:
            if tag.name == "form":
                current = None
            continue
        if tag.name == "form":
            current = _read_form(src, tag, keys, out)
        elif tag.name == "a" and _value(tag, "href") is not None:
            out.links.append(_link(src, tag, "href", "href", "GET"))
        elif tag.name == "jsp:forward" and _value(tag, "page") is not None:
            out.links.append(_link(src, tag, "page", "forward", None))
        elif tag.name in ("input", "select", "textarea", "button"):
            _read_field(src, tag, current, out)
        elif tag.name == "script" and tag.self_closing:
            _read_script(src, tag, "", out)
        elif tag.name in ("script", "style", "title") and not tag.self_closing:
            close = _close_of(src, view, tag)
            if tag.name == "title":
                if out.title is None:
                    out.title = " ".join(_DYNAMIC_RUN.sub("*", _custom_actions(view[tag.end : close])).split())
            elif tag.name == "script":
                _read_script(src, tag, plain[tag.end : close], out)
            pos = close


def _read_form(src: _Source, tag: _Tag, keys: set[str], out: _Markup) -> str:
    line = src.line_at(tag.start)
    name = _value(tag, "name") or None
    base = name or f"form@L{line}"
    key, count = base, 1
    while key in keys:
        count += 1
        key = f"{base}#{count}"
    keys.add(key)
    action = _value(tag, "action")
    method = (_value(tag, "method") or "GET").upper()
    onsubmit = tag.attrs.get("onsubmit")
    raw = src.text[onsubmit.start : onsubmit.start + len(onsubmit.value)] if onsubmit and onsubmit.value else None
    out.forms.append(Form(key, name, action, method, raw if raw and raw.strip() else None, line))
    if action is not None:
        out.links.append(_link(src, tag, "action", "action", method))
    return key


def _read_field(src: _Source, tag: _Tag, form: str | None, out: _Markup) -> None:
    name = _value(tag, "name")
    if not name:
        return
    declared = (_value(tag, "type") or "").lower()
    default = "submit" if tag.name == "button" else "text"
    kind = {"select": "select", "textarea": "textarea"}.get(tag.name) or declared or default
    maxlength = _value(tag, "maxlength") or ""
    out.fields.append(
        Field(
            form,
            name,
            kind,
            "required" in tag.attrs,
            int(maxlength) if _SMALL_NUMBER.fullmatch(maxlength) else None,
            _value(tag, "pattern") or None,
            src.line_at(tag.start),
        )
    )


def _read_script(src: _Source, tag: _Tag, body: str, out: _Markup) -> None:
    source = _value(tag, "src")
    if source is not None:
        if source:
            out.scripts.append(ScriptRef(source, _line_of(src, tag, "src")))
        return
    if not _is_javascript(tag):
        return
    body = _LEGACY_CLOSE.sub(_blank_match, _LEGACY_OPEN.sub(_blank_match, body))
    if body.strip():
        out.inline.append(InlineScript(body, src.line_at(tag.end)))


# -- Java phase: sendRedirect and sendError ----------------------------------------------------------------------


def _matching_paren(masked: str, open_at: int) -> int:
    depth = 0
    for found in _PAREN.finditer(masked, open_at):
        depth += 1 if found.group() == "(" else -1
        if depth == 0:
            return found.start()
    return -1


def _split_top(masked: str, start: int, end: int, separator: str) -> list[tuple[int, int]]:
    """The spans of ``masked[start:end]`` between the ``separator`` characters that are not inside brackets."""
    spans: list[tuple[int, int]] = []
    depth = 0
    begin = start
    for index in range(start, end):
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == separator and depth == 0:
            spans.append((begin, index))
            begin = index + 1
    spans.append((begin, end))
    return spans


def _java_text(raw: str, masked: str, start: int, end: int, nesting: int = 0) -> str:
    """The text a Java string expression (literals joined by ``+``) produces, ``*`` for what is not a literal."""
    while start < end and raw[start].isspace():
        start += 1
    while end > start and raw[end - 1].isspace():
        end -= 1
    wrapper = _ENCODE_CALL.match(raw, start, end)
    if wrapper is not None and nesting < 3 and _matching_paren(masked, wrapper.end() - 1) == end - 1:
        return _java_text(raw, masked, wrapper.end(), end - 1, nesting + 1)
    parts = []
    for begin, finish in _split_top(masked, start, end, "+"):
        # `masked` is blank where a piece is only a literal (and comments): anything else is an expression
        literal = None if masked[begin:finish].strip() else _STRING_LITERAL.search(raw, begin, finish)
        parts.append(re.sub(r"\\(.)", r"\1", literal.group(1)) if literal else _DYNAMIC)
    return _DYNAMIC_RUN.sub("*", "".join(parts))


def _status_of(argument: str) -> int | str:
    argument = argument.strip()
    if _SMALL_NUMBER.fullmatch(argument):
        return int(argument)
    constant = _STATUS_CONSTANT.fullmatch(argument)
    if constant is not None and constant.group(1) in _STATUS_CODES:
        return _STATUS_CODES[constant.group(1)]
    return " ".join(argument.split())


def _skip_back(text: str, end: int) -> int:
    """``end`` moved back over the white space before it."""
    while end > 0 and text[end - 1].isspace():
        end -= 1
    return end


def _open_paren_before(masked: str, close_at: int) -> int:
    depth = 0
    for index in range(close_at, -1, -1):
        if masked[index] == ")":
            depth += 1
        elif masked[index] == "(":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _if_header(raw: str, masked: str, before: int) -> tuple[str, int] | None:
    """``(condition, offset of the if keyword)`` of the ``if (...)`` whose header ends at ``before``, or ``None``."""
    end = _skip_back(masked, before)
    if not end or masked[end - 1] != ")":
        return None
    open_at = _open_paren_before(masked, end - 1)
    if open_at < 0:
        return None
    keyword = _IF_KEYWORD.search(masked, max(0, open_at - 8), _skip_back(masked, open_at))
    if keyword is None:
        return None
    return " ".join(raw[open_at + 1 : end - 1].split()), keyword.start()


def _block_before_else(masked: str, before: int) -> int:
    """The offset of the ``{`` of the block that closes just before the ``else`` that ends at ``before``; ``-1`` if
    what stands before ``before`` is not ``} else``."""
    end = _skip_back(masked, before)
    keyword = _ELSE_KEYWORD.search(masked, max(0, end - 8), end)
    if keyword is None:
        return -1
    previous = _skip_back(masked, keyword.start())
    if previous == 0 or masked[previous - 1] != "}":
        return -1
    depth = 0
    for index in range(previous - 1, -1, -1):
        depth += {"}": 1, "{": -1}.get(masked[index], 0)
        if depth == 0:
            return index
    return -1


def _block_condition(raw: str, masked: str, before: int) -> str | None:
    """The condition of the ``if`` (or ``else if``) whose header ends at ``before``, or of the ``else`` after it.

    An ``else`` that follows a chain gives the negation of every condition of the chain, in the order of the text
    (``!(a) && !(b)`` for ``if (a) {..} else if (b) {..} else {..}``). It is read in a loop, one block back at a
    time, never by recursion. ``None`` when what stands before is not a chain of ``if`` and ``else if`` (a second
    ``else``, a loop, a bare block).
    """
    header = _if_header(raw, masked, before)
    if header is not None:
        return header[0]
    negations: list[str] = []
    brace = _block_before_else(masked, before)
    while brace >= 0:
        header = _if_header(raw, masked, brace)
        if header is None:
            return None
        negations.append(f"!({header[0]})")
        brace = _block_before_else(masked, header[1])  # an `else if`: go on to the block before that `else`
    return " && ".join(reversed(negations)) if negations else None


def _condition_of(raw: str, masked: str, call_at: int, opened: list[int]) -> str | None:
    """The condition of the ``if`` that holds the call at ``call_at``: unbraced, or the innermost block.

    ``opened`` holds the offsets of the ``{`` still open at ``call_at``.
    """
    end = _skip_back(masked, call_at)
    receiver = _RECEIVER.search(masked, max(0, end - 200), end)
    if receiver is not None:
        end = _skip_back(masked, receiver.start())
    if end and masked[end - 1] == ")":
        condition = _block_condition(raw, masked, end)
        if condition is not None:
            return condition
    for brace in reversed(opened):
        condition = _block_condition(raw, masked, brace)
        if condition is not None:
            return condition
    return None


def _read_java(src: _Source, raw: str) -> tuple[list[Link], list[ErrorResponse]]:
    masked = mask(raw, "java")
    links: list[Link] = []
    errors: list[ErrorResponse] = []
    opened: list[int] = []
    scanned = 0
    for call in _CALL.finditer(masked):
        at = call.start(1)
        open_at = call.end() - 1
        close_at = _matching_paren(masked, open_at)
        if close_at < 0:
            raise PageParseError(f"unclosed call to {call.group(1)} at line {src.line_at(at)}")
        for brace in _BRACE.finditer(masked, scanned, at):
            if brace.group() == "{":
                opened.append(brace.start())
            elif opened:
                opened.pop()
        scanned = at
        arguments = [span for span in _split_top(masked, open_at + 1, close_at, ",") if raw[span[0] : span[1]].strip()]
        line = src.line_at(at)
        if call.group(1) == "sendRedirect":
            target = _java_text(raw, masked, *arguments[0]) if arguments else "*"
            links.append(Link(target, "redirect", None, line, at))
        else:
            status = _status_of(raw[arguments[0][0] : arguments[0][1]]) if arguments else ""
            errors.append(ErrorResponse(status, _condition_of(raw, masked, at, opened), line))
    return links, errors


# -- entry point -------------------------------------------------------------------------------------------------


def read_page(text: str, language: str) -> Page:
    """Read one JSP or HTML page.

    Args:
        text: the text of the page; ``\\r\\n`` and ``\\r`` are read as ``\\n``.
        language: ``jsp`` or ``html`` (both go through the same tokenizer).

    Raises:
        PageParseError: a tag, a scriptlet, a comment or the body of a ``<script>``, ``<style>`` or ``<title>``
            is not closed, or a ``sendRedirect`` or ``sendError`` call is.
        ValueError: ``language`` is not ``jsp`` or ``html``.
    """
    if language not in _LANGUAGES:
        raise ValueError(f"read_page reads pages in {' or '.join(_LANGUAGES)}, not language {language!r}")
    src = _Source(text.replace("\r\n", "\n").replace("\r", "\n"))
    elements = _jsp_elements(src)
    plain, view = _views(src.text, elements)
    markup = _read_markup(src, view, plain)
    redirects, errors = _read_java(src, _java_view(src.text, elements))
    links = sorted(markup.links + redirects, key=lambda link: (link.line, link.offset))
    return Page(
        markup.title,
        tuple(markup.forms),
        tuple(links),
        tuple(markup.scripts),
        tuple(markup.inline),
        tuple(markup.fields),
        tuple(errors),
    )
