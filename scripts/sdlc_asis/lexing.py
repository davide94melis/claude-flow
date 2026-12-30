"""Comment and literal masking: the lexical foundation of every as-is extractor.

``mask(text, language)`` returns ``text`` with every comment and every string or character
literal replaced by spaces. The result has the SAME LENGTH as the input and keeps every line
break (``\\n`` and ``\\r``), so a line number or a character offset found in the masked text is
valid in the original text: the import graph, the Java parser and the complexity indicator all
read the masked text and go back to the original, at the same offset, for what a literal says.
Delimiters are blanked with their content: ``"a//b"`` becomes six spaces.

The text is scanned once, left to right, by one regular expression per language whose
alternatives are the openers of a comment or a literal; a match is blanked and the scan goes on
after it, so a comment marker inside a string, or a quote inside a comment, is never an opener.
``literal_spans(text, language)`` gives the spans of the literals alone, from the same scan; ``mask_and_spans`` gives the
masked text and every span, and ``literals_of`` keeps the literals among them, for a caller that looks at the masked text
first and needs the literals only if it goes on (``egress_embedded``).

Languages and rules (every other language, ``None`` included, comes back unchanged):

* ``java`` and ``csharp``: ``//``, ``/* */``, ``"..."`` and ``'.'`` with backslash escapes, text
  blocks ``\"\"\"..\"\"\"`` (C# verbatim ``@"..."`` and interpolated ``$"..."`` strings are lexed as
  plain ones).
* ``javascript`` and ``typescript``: the same without text blocks, plus template literals
  (backticks, nested ``${ }`` expressions included, all of it blanked as one literal).
* ``jsp``: ``<%-- --%>`` and ``<!-- -->``, then the Java rules over the whole file (no text blocks).
  An apostrophe in HTML text opens a character literal that ends with its line.
* ``sql``: ``--``, ``/* */``, ``'...'`` with ``''`` inside (strings span lines) and Oracle
  alternative quoting ``q'[...]'``.
* ``shell`` and ``crontab``: ``#`` where a word starts, ``'...'`` and ``"..."`` (both span lines);
  a backslash-escaped character is never an opener.
* ``properties``: ``#`` where a token starts, and ``!`` at the start of a line (quotes are literal).

A string or character literal that is not closed ends at the end of its line (Java, JavaScript,
JSP); an unterminated comment, text block, SQL string or template ends at the end of the text. Known
limits: regular expression literals in JavaScript are not recognised (a quote inside one blanks
the rest of its line), and shell here-documents are lexed as ordinary shell.
"""
from __future__ import annotations

import re
from typing import Callable

_NOT_A_BREAK = re.compile(r"[^\r\n]")

# Token regexes: each alternative starts at the opener of a comment or literal. Every alternative
# consumes at least its opener, so a scan always moves forward.
_LINE_COMMENT = r"//[^\n]*"
_BLOCK_COMMENT = r"/\*.*?(?:\*/|\Z)"
_DOUBLE_QUOTED = r'"(?:\\[^\n]?|[^"\\\n])*(?:"|(?=\n)|\Z)'
_SINGLE_QUOTED = r"'(?:\\[^\n]?|[^'\\\n])*(?:'|(?=\n)|\Z)"
_TEXT_BLOCK = r'"""(?:\\.?|(?!""")[^\\])*(?:"""|\Z)'
_C_LIKE = (_LINE_COMMENT, _BLOCK_COMMENT, _DOUBLE_QUOTED, _SINGLE_QUOTED)

_JAVA = re.compile("|".join((_LINE_COMMENT, _BLOCK_COMMENT, _TEXT_BLOCK, _DOUBLE_QUOTED, _SINGLE_QUOTED)), re.DOTALL)
_JSP = re.compile("|".join((r"<%--.*?(?:--%>|\Z)", r"<!--.*?(?:-->|\Z)", *_C_LIKE)), re.DOTALL)
_JS = re.compile("|".join((*_C_LIKE, r"(?P<tpl>`)")), re.DOTALL)
# Inside a `${ ... }` of a template: the same tokens, and the braces that close the expression.
_JS_EXPRESSION = re.compile("|".join((*_C_LIKE, r"(?P<tpl>`)", r"(?P<open>\{)", r"(?P<close>\})")), re.DOTALL)
_TEMPLATE_TEXT = re.compile(r"\\.?|`|\$\{", re.DOTALL)

# `q'[ ... ]'`, `Q'# ... #'`, `nq'< ... >'`: the closing mark depends on the delimiter after the quote.
_SQL = re.compile(
    r"--[^\n]*"
    r"|/\*.*?(?:\*/|\Z)"
    r"|(?<![\w$#])[nN]?[qQ]'(?P<qdelim>[^\s'])"
    r"|'(?:''|[^'])*(?:'|\Z)",
    re.DOTALL,
)
_SQL_CLOSERS = {"[": "]", "(": ")", "{": "}", "<": ">"}

# `keep` is an escaped character: consumed so that it opens nothing, and left as it is.
_SHELL = re.compile(
    r"(?<![^\s;&|()])#[^\n]*"
    r"|(?P<keep>\\.?)"
    r"|'[^']*(?:'|\Z)"
    r'|"(?:\\.?|[^"\\])*(?:"|\Z)',
    re.DOTALL,
)
_PROPERTIES = re.compile(r"(?<!\S)#[^\n]*|^[ \t]*![^\n]*", re.MULTILINE)

_EndOf = Callable[[str, "re.Match[str]"], int]


def _template_end(text: str, start: int) -> int:
    """End offset of the template literal whose opening backtick sits just before ``start``.

    Iterative, with a stack: ``None`` is template text, an integer is the brace depth inside a
    ``${ ... }`` expression, where strings, comments and nested templates are skipped whole.
    """
    stack: list[int | None] = [None]
    pos = start
    while stack:
        if stack[-1] is None:
            found = _TEMPLATE_TEXT.search(text, pos)
            if found is None:
                return len(text)
            pos = found.end()
            if found.group() == "`":
                stack.pop()
            elif found.group() == "${":
                stack.append(0)
            continue
        found = _JS_EXPRESSION.search(text, pos)
        if found is None:
            return len(text)
        pos = found.end()
        if found.lastgroup == "tpl":
            stack.append(None)
        elif found.lastgroup == "open":
            stack[-1] += 1
        elif found.lastgroup == "close":
            if stack[-1] == 0:
                stack.pop()
            else:
                stack[-1] -= 1
    return pos


def _js_end(text: str, found: re.Match[str]) -> int:
    return _template_end(text, found.end()) if found.lastgroup == "tpl" else found.end()


def _sql_end(text: str, found: re.Match[str]) -> int:
    if found.lastgroup != "qdelim":
        return found.end()
    delimiter = found.group("qdelim")
    end = text.find(_SQL_CLOSERS.get(delimiter, delimiter) + "'", found.end())
    return len(text) if end < 0 else end + 2


# language -> (token regex, function giving the end of a match when it is not the match's own end)
_SCANNERS: dict[str, tuple[re.Pattern[str], _EndOf | None]] = {
    "java": (_JAVA, None),
    "jsp": (_JSP, None),
    "javascript": (_JS, _js_end),
    "typescript": (_JS, _js_end),
    "csharp": (_JAVA, None),
    "sql": (_SQL, _sql_end),
    "shell": (_SHELL, None),
    "crontab": (_SHELL, None),
    "properties": (_PROPERTIES, None),
}


def _spans(text: str, pattern: re.Pattern[str], end_of: _EndOf | None) -> list[tuple[int, int]]:
    """The ``(start, end)`` of every comment and literal of ``text``, in order and disjoint."""
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = pattern.search(text, pos)
        if found is None:
            return spans
        if found.lastgroup == "keep":
            pos = found.end()
            continue
        end = end_of(text, found) if end_of is not None else found.end()
        spans.append((found.start(), end))
        pos = end


def _scan(text: str, language: str | None) -> list[tuple[int, int]] | None:
    """The comment and literal spans of ``text``, or ``None`` for a language with no scanner."""
    scanner = _SCANNERS.get(language) if language is not None else None
    return None if scanner is None else _spans(text, *scanner)


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with each span replaced by spaces, line breaks kept."""
    parts: list[str] = []
    pos = 0
    for start, end in spans:
        parts.append(text[pos:start])
        piece = text[start:end]
        parts.append(_NOT_A_BREAK.sub(" ", piece) if "\n" in piece or "\r" in piece else " " * (end - start))
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


def mask(text: str, language: str | None) -> str:
    """``text`` with comments and string/character literals replaced by spaces.

    Same length, every ``\\n`` and ``\\r`` kept, and every other character either unchanged or a
    space. Any input is accepted: an unterminated comment or literal is closed at the end of its
    line or of the text (see the module docstring).

    Args:
        text: the text of a source file (LF-normalized, but any line break is kept as it is).
        language: ``java``, ``csharp``, ``javascript``, ``typescript``, ``jsp``, ``sql``, ``shell``,
            ``crontab`` or ``properties``; anything else, ``None`` included, returns ``text`` unchanged.
    """
    spans = _scan(text, language)
    return _blank(text, spans) if spans else text


# A comment opens with one of these, and a string or character literal (`"`, `'`, a backtick, SQL `q'`) with none of
# them: the spans of a scan that do not start so are the literals, in every language.
_COMMENT_START = re.compile(r"//|/\*|--|#|[ \t]*!|<%--|<!--")  # `properties`: the `!` may be indented


def literals_of(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The string and character literals among ``spans`` (as :func:`mask_and_spans` gives them), comments left out."""
    return [span for span in spans if _COMMENT_START.match(text, span[0]) is None]


def literal_spans(text: str, language: str | None) -> list[tuple[int, int]]:
    """The ``(start, end)`` of every string or character literal of ``text``, delimiters included.

    The spans come from the scanner of :func:`mask`, so they agree with it to the character: a quote inside a
    comment opens nothing and a comment marker inside a literal is part of it. Comments are left out, in
    order and disjoint. A language with no string syntax (``properties``, where quotes are literal), an unknown
    one and ``None`` give ``[]``.
    """
    spans = _scan(text, language)
    return literals_of(text, spans) if spans else []


def mask_and_spans(text: str, language: str | None) -> tuple[str, list[tuple[int, int]]]:
    """``(mask(text, language), every comment and literal span)`` from ONE scan of ``text``.

    The spans are in order and disjoint; :func:`literals_of` keeps the literals among them, for a caller that
    needs them only after a look at the masked text.
    """
    spans = _scan(text, language)
    if not spans:
        return text, []
    return _blank(text, spans), spans


def mask_with_literals(text: str, language: str | None) -> tuple[str, list[tuple[int, int]]]:
    """``(mask(text, language), literal_spans(text, language))`` from ONE scan of ``text``."""
    masked, spans = mask_and_spans(text, language)
    return masked, literals_of(text, spans)
