"""Reader of the JavaScript of phase 4 (plan 04b, DP04b-3, DP04b-5, DP04b-7).

``read_script(text, first_line)`` turns the text of one script (a ``.js`` file, or the body of an inline
``<script>``) into a :class:`Script`: the top-level functions with their arity, lines, conditions, calls and
identifiers, the top-level constants, and the HTTP calls of the client. It is a pure function: it reads no file
and writes nothing. ``handler_function(attribute)`` gives the function that the text of an inline handler
(``onsubmit="return f(this)"``) calls.

How it reads. The reader first blanks comments and literals, with the same length and the same line breaks as
the text (so an offset or a line found in the blanked text is valid in the text), and then matches brackets and
finds the declarations on the blanked text. A comment becomes spaces. A string, a template and a regular
expression become runs of a placeholder character (NUL): a literal is not white space, so a declaration
that follows one without a ``;`` (``var S = "x"`` and a ``function`` on the next line) is a declaration, not the
value of ``S``. The text is read as ``lexing.mask(text, "javascript")`` reads it (same rules for comments,
strings and templates; a template is delimited by ``lexing._template_end``; a test compares the two), with two
differences, which are why ``mask`` alone is not enough: it does not know regular expression literals (a quote
or a ``//`` inside one blanks the rest of the line, and a ``{`` or ``)`` inside one stays visible and spoils the
bracket count), and it ends an unterminated string at the end of its line without a word, which would lose code
in silence (invariant 7). Here a ``/`` opens a regular expression after one of ``( , = : [ ! & | ? { } ;``, after
an operator (``+ - * % < > ~ ^``, but not after a postfix ``++`` or ``--``), at the start of the text, and after
one of the words ``return typeof case throw in of else do void delete new instanceof yield await``; anywhere
else it divides. A string, a template or a block comment that is not closed raises :class:`ScriptParseError`.

A JSP element in an inline script. ``read_page`` gives the body of an inline ``<script>`` with every JSP element
(``<%= %>``, ``<% %>``) turned into a run of NUL characters: the same character as a literal in the blanked text, so
it is not white space and not a word. ``var ctx = <%= x %>`` followed by a ``function`` is not an assignment of the
function to ``ctx``, a string that holds one is not a literal (its value is not known), and in the text of a
condition a run of them is ``*``. A string that holds ``<%`` is not a literal either (a ``.js`` file has no such
elements, but a text with them is not read as if it had a value).

What is a node. A top-level function is ``function f(...) { }`` (also ``async`` and generators) or
``var|let|const f = function [name](...) { }``; "top level" means outside every ``(...)``, ``[...]`` and
``{...}``. A function nested in another one, an arrow function, a method of an object literal and anything inside
an IIFE are not nodes: the body of a nested function belongs to the top-level function that holds it. A
``var|let|const x = function (...) { }`` that the closing brace follows with ``(``, ``.`` or ``[`` (a call that
makes the module, ``}(window)``, or ``}.constructor``) is not a node either: ``x`` is the result, not a function,
and the HTTP calls in its body stay at the top level of the file. Two functions with the same name and arity are
the same id: the first one stays.

What a constant is. A top-level ``var|let|const NAME = <literal>`` where the literal is a number (decimal,
hexadecimal, with a sign) or a string; booleans, ``null`` and every other expression are not constants. A
declaration list (``var a = 1, b = "x";``) is read declarator by declarator. ``Function.constants_used`` holds
the constants of THIS script that the body names (a parameter, or a name that the body declares, hides the constant).
``Function.identifiers`` holds every name that the body reads (not after a dot, not a keyword, not a parameter, not a
name that the body declares: a ``var``, ``let`` or ``const``, the parameter of a ``catch``, a nested function and its
parameters), so that a caller resolves a constant that another script of the page declares: the intersection of the
identifiers with the constants of all the scripts of the page.

What a call is. ``Function.calls`` holds the names called as ``name(...)`` (not ``obj.name(...)``, not a
keyword, not the declaration of a nested function). ``Function.conditions`` holds the text of every ``if (...)``
(``else if`` included) with the line of its ``if``, spaces collapsed. The HTTP calls are ``fetch(...)``,
``<xhr>.open(<method>, <url>)`` and ``$.ajax``, ``$.get``, ``$.post``, ``$.getJSON`` (also ``jQuery.``); the url
and the method are read when they are literals and are ``None`` otherwise; a key of an options object
(``method``, ``type``, ``url``) is looked for among its own members, never in an object nested in it.
``window.open(url, ...)`` is not an HTTP call. ``HttpCall.function`` and ``HttpCall.arity`` are the id of the
function that holds the call.

Known limits: the code inside a ``${ }`` of a template is not read at all: a name there is not in ``calls``,
``identifiers`` or ``constants_used`` (a limit used only in a message built with a template is not seen); an
arrow function is not a node; a function in a declaration list (``var a = 1, f = function () {}``)
is not a node, and the constants after a declarator without a value (``var a, b = 1``) are lost; a name with a
character that is not ASCII (``function été()``) is not read; a regular expression after ``)`` is read as a
division, and a regular expression inside a ``${ }`` of a template is not recognised; ``.open`` is an HTTP call
only when its first argument is an HTTP method or its receiver is named like an ``XMLHttpRequest``; a function
of the script called ``fetch`` counts as an HTTP call; a name is hidden in the whole function once the body declares it
anywhere (a ``let`` in a nested block hides it outside the block too), and a destructuring declaration or the
parameter of an arrow function hides nothing; a ``<method>`` given by a variable gives ``None``; a navigation by
``location.href``, ``window.location``, ``document.location``, ``location.assign`` or ``location.replace`` is not
read, and ``window.open`` is not an HTTP call: they give neither an edge nor a row of the frontier.
"""
from __future__ import annotations

import bisect
import html
import math
import re
from dataclasses import dataclass

from .lexing import _template_end

__all__ = [
    "Condition",
    "Constant",
    "Function",
    "HttpCall",
    "Script",
    "ScriptParseError",
    "handler_function",
    "read_script",
]

_NOT_A_BREAK = re.compile(r"[^\n]")
# In the blanked text a literal is a run of this character: not white space, not a word character, not an operator.
_PLACEHOLDER = "\x00"
_OPERAND = "\x01"  # what stands before the cursor when the last token was a literal: a `/` after it divides

# The opener of a comment or of a literal. `/` alone may be a division or the start of a regular expression.
_OPENER = re.compile(r"//[^\n]*|/\*|[\"'`]|/")
_STRING = {
    '"': re.compile(r'"(?:\\(?:\r\n|.)|[^"\\\n])*"', re.DOTALL),
    "'": re.compile(r"'(?:\\(?:\r\n|.)|[^'\\\n])*'", re.DOTALL),
}
_TRAILING_WORD = re.compile(r"[\w$]+$")

# A `/` after one of these characters, or after one of these words, opens a regular expression. The arithmetic and
# comparison operators are in the set (`x + /a/.source`, `x => /a/.test(x)`); a postfix `++` or `--` is not one.
_REGEX_AFTER_CHAR = frozenset("(,=:[!&|?{};+-*%<>~^")
_REGEX_AFTER_WORD = frozenset(
    {"return", "typeof", "case", "throw", "in", "of", "else", "do", "void", "delete", "new", "instanceof", "yield",
     "await"}
)  # fmt: skip

_BRACKET = re.compile(r"[()\[\]{}]")
_OPENING = {")": "(", "]": "[", "}": "{"}

_NAME = r"[A-Za-z_$][\w$]*"
_FUNCTION = re.compile(rf"(?<![\w$.])(?:async\s+)?function\b\s*\*?\s*(?P<name>{_NAME})\s*\(")
_ASSIGNED = re.compile(
    rf"(?<![\w$.])(?:var|let|const)\s+(?P<name>{_NAME})\s*="
    rf"\s*(?:async\s+)?function\b\s*\*?\s*(?:{_NAME})?\s*\("
)
_DECLARATION = re.compile(r"(?<![\w$.])(?:var|let|const)\s+")
_DECLARATOR = re.compile(rf"\s*(?P<name>{_NAME})\s*=")
_LOCAL_DECLARATOR = re.compile(rf"\s*(?P<name>{_NAME})")  # a name that a body declares, with or without a value
_CATCH = re.compile(rf"(?<![\w$.])catch\s*\(\s*(?P<name>{_NAME})")
_NESTED_FUNCTION = re.compile(rf"(?<![\w$.])function\b\s*\*?\s*(?P<name>{_NAME})?\s*\(")
_SPACE = re.compile(r"\s*")
_EXPRESSION_BEFORE = frozenset("=,:?&|+-*/%<>~^!")
_PLACEHOLDER_RUN = re.compile(r"\x00+")  # a literal, or a JSP element that read_page turned into NUL characters

_IF = re.compile(r"(?<![\w$.])if\s*\(")
_CALL = re.compile(rf"(?<![\w$.])(?:function\b\s*\*?\s*(?:{_NAME})?|(?P<name>{_NAME}))\s*\(")
_IDENTIFIER = re.compile(rf"(?<![\w$.]){_NAME}")
_NOT_A_CALL = frozenset(
    {
        "if", "for", "while", "switch", "catch", "function", "return", "typeof", "void", "delete", "with", "case",
        "throw", "in", "of", "new", "await", "yield", "else", "do", "instanceof",
    }
)  # fmt: skip
_KEYWORDS = _NOT_A_CALL | frozenset(
    {
        "var", "let", "const", "break", "continue", "default", "try", "finally", "class", "extends", "super",
        "import", "export", "debugger", "this", "null", "true", "false",
    }
)  # fmt: skip
# The dialogs of the browser: a handler that calls one of them and then a validator is the validator's.
_BROWSER_DIALOGS = frozenset({"confirm", "alert", "prompt"})

_FETCH = re.compile(r"(?<![\w$.])(?:window\s*\.\s*)?fetch\s*\(")
_OPEN = re.compile(rf"(?<![\w$])(?P<receiver>{_NAME})\s*\.\s*open\s*\(")
_JQUERY = re.compile(r"(?<![\w$.])(?:\$|jQuery)\s*\.\s*(?P<verb>ajax|getJSON|get|post)\s*\(")
_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"})
_XHR_LIKE = re.compile(r"xhr|xmlhttp|request|req|http|ajax", re.IGNORECASE)
_NOT_AN_XHR = frozenset({"window", "document", "top", "parent", "self", "this", "opener"})
_MEMBER = re.compile(r"""\s*(?:"([\w$]+)"|'([\w$]+)'|([\w$]+))\s*:\s*""")
_METHOD_KEYS = frozenset({"method"})
_TYPE_KEYS = frozenset({"type", "method"})
_URL_KEYS = frozenset({"url"})

_INTEGER = re.compile(r"[+-]?\d+")
_HEXADECIMAL = re.compile(r"([+-]?)0[xX]([0-9a-fA-F]+)")
_DECIMAL = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")
_MAX_INTEGER_BITS = 64  # an integer constant wider than this is not a Constant (plan 04b, task 10, N1)
_MAX_NUMBER = 2.0**_MAX_INTEGER_BITS  # the same cap for a number with a point or an exponent: below 2**64 stays
_ESCAPE = re.compile(r"\\(?:u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|(\r\n|.))", re.DOTALL)
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}

_JSP_ELEMENT = re.compile(r"<%.*?(?:%>|\Z)", re.DOTALL)


class ScriptParseError(ValueError):
    """A bracket, a string, a template or a comment of the script is not closed (or a function has no body)."""


@dataclass(frozen=True)
class Constant:
    """A top-level ``var|let|const NAME = <number or string>``; ``line`` is the line of the name."""

    name: str
    value: int | float | str
    line: int


@dataclass(frozen=True)
class Condition:
    """The text of an ``if (...)`` condition, white space collapsed, and the line of its ``if``."""

    text: str
    line: int


@dataclass(frozen=True)
class Function:
    """A top-level function. ``calls``, ``constants_used`` and ``identifiers`` are sorted tuples of distinct names.

    ``constants_used`` holds the constants of the SAME script that the body names. ``identifiers`` holds every
    name that the body reads, so that a caller can resolve a constant declared in ANOTHER script of the page: the
    names after a dot (``obj.name``), the keywords and the parameters are not in it.
    """

    name: str
    arity: int
    line: int
    end_line: int
    calls: tuple[str, ...]
    conditions: tuple[Condition, ...]
    constants_used: tuple[str, ...]
    identifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class HttpCall:
    """A call to the server; ``method`` and ``url`` are ``None`` when they are not literals.

    ``function`` and ``arity`` are the name and the arity of the top-level function that holds the call (together
    they are the id of its node), both ``None`` at the top level. A call inside a duplicate that ``read_script``
    dropped (same name and arity as an earlier function) stays, on the id of the function that survived.
    """

    method: str | None
    url: str | None
    line: int
    function: str | None
    arity: int | None = None


@dataclass(frozen=True)
class Script:
    functions: tuple[Function, ...]  # in the order of the text, one per (name, arity)
    constants: tuple[Constant, ...]  # in the order of the text
    http_calls: tuple[HttpCall, ...]  # in the order of the text


# -- lines and the blanked text ----------------------------------------------------------------------------------


class _Lines:
    """The table of line starts of a text whose first line is ``first_line``."""

    def __init__(self, text: str, first_line: int) -> None:
        self._first = first_line
        self._starts = [0] + [found.end() for found in re.finditer("\n", text)]

    def line_at(self, offset: int) -> int:
        return self._first + bisect.bisect_right(self._starts, offset) - 1


def _blank(text: str, fill: str = " ") -> str:
    """``text`` with every character but the line breaks replaced by ``fill``."""
    return _NOT_A_BREAK.sub(fill, text)


def _regex_end(text: str, start: int) -> int:
    """The offset after the regular expression literal (flags included) that opens at ``start``; ``-1`` if none."""
    pos = start + 1
    in_class = False
    while pos < len(text):
        char = text[pos]
        if char == "\n":
            return -1
        if char == "\\":
            if text[pos + 1 : pos + 2] in ("", "\n"):
                return -1
            pos += 2
            continue
        if in_class:
            in_class = char != "]"
        elif char == "[":
            in_class = True
        elif char == "/":
            pos += 1
            while pos < len(text) and text[pos].isalpha():
                pos += 1
            return pos
        pos += 1
    return -1


def _last_token(gap: str, previous: str) -> str:
    """The last significant token (a word or a character) of the code ``gap``, or ``previous`` if it is blank."""
    stripped = gap.rstrip()
    if not stripped:
        return previous
    if stripped[-2:] in ("++", "--"):
        return "++"  # a postfix operator ends an operand: a division follows
    word = _TRAILING_WORD.search(stripped[-32:])
    return word.group() if word else stripped[-1]


def _regex_allowed(previous: str) -> bool:
    return previous == "" or previous in _REGEX_AFTER_CHAR or previous in _REGEX_AFTER_WORD


def _clean(text: str, lines: _Lines) -> str:
    """``text`` with comments, strings, templates and regular expressions blanked; the same length and lines.

    A comment becomes spaces. A literal (a string, a template, a regular expression) becomes ``_PLACEHOLDER``
    characters: it is not white space, so a literal is never mistaken for the gap between two tokens.
    """
    pieces: list[str] = []
    copied = 0  # text[:copied] is in `pieces`
    scan = 0
    previous = ""  # the last significant token before the cursor
    # `_template_end` answers `len(text)` for a template that is not closed, and for one that the last character
    # closes: the line break of the sentinel tells them apart (a closed template ends inside `text`).
    sentinel = text + "\n"
    while True:
        found = _OPENER.search(text, scan)
        if found is None:
            pieces.append(text[copied:])
            return "".join(pieces)
        start = found.start()
        previous = _last_token(text[scan:start], previous)
        opener = found.group()
        literal = True
        if opener.startswith("//"):
            end, literal = found.end(), False
        elif opener == "/*":
            close = text.find("*/", start + 2)
            if close < 0:
                raise ScriptParseError(f"unterminated comment at line {lines.line_at(start)}")
            end, literal = close + 2, False
        elif opener == "/":
            end = _regex_end(text, start) if _regex_allowed(previous) else -1
            if end < 0:  # a division
                previous = "/"
                scan = start + 1
                continue
        elif opener == "`":
            end = _template_end(sentinel, start + 1)
            if end > len(text):
                raise ScriptParseError(f"unterminated template literal at line {lines.line_at(start)}")
        else:
            string = _STRING[opener].match(text, start)
            if string is None:
                raise ScriptParseError(f"unterminated string at line {lines.line_at(start)}")
            end = string.end()
        if literal:
            previous = _OPERAND
        pieces.append(text[copied:start])
        pieces.append(_blank(text[start:end], _PLACEHOLDER if literal else " "))
        copied = scan = end


def _unescape(body: str) -> str | None:
    """The value of the text of a string literal, escapes read; ``None`` if it has no value (a lone surrogate)."""

    def one(found: re.Match[str]) -> str:
        digits = found.group(1) or found.group(2) or found.group(3)
        if digits:
            return chr(int(digits, 16))  # ValueError beyond U+10FFFF
        char = found.group(4)
        return "" if char in ("\n", "\r\n") else _SIMPLE_ESCAPES.get(char, char)

    try:
        # a pair of surrogate escapes (`\ud83d\ude00`) is one character; a surrogate left alone cannot be encoded
        return _ESCAPE.sub(one, body).encode("utf-16", "surrogatepass").decode("utf-16")
    except ValueError:  # UnicodeError is one
        return None


def _number(token: str) -> int | float | None:
    """The value of a numeric literal, or ``None`` if a document cannot hold it: an integer (decimal or hexadecimal)
    of more than ``_MAX_INTEGER_BITS`` bits, or a float that is not finite or whose absolute value is 2**64 or more.
    A constant that large is no limit of a form, and a hexadecimal of thousands of digits would not survive
    ``json.dumps``."""
    try:
        integer: int | None = None
        if _INTEGER.fullmatch(token):
            integer = int(token)  # ValueError beyond the limit of digits of an int
        else:
            hexadecimal = _HEXADECIMAL.fullmatch(token)
            if hexadecimal is not None:
                integer = int(hexadecimal.group(1) + hexadecimal.group(2), 16)
        if integer is not None:
            return integer if integer.bit_length() <= _MAX_INTEGER_BITS else None
    except ValueError:
        return None
    if _DECIMAL.fullmatch(token):
        number = float(token)
        return number if math.isfinite(number) and abs(number) < _MAX_NUMBER else None
    return None


# -- the source: text, blanked text, brackets --------------------------------------------------------------------


class _Source:
    """A script text, its blanked view, and the match of every bracket (the brackets must balance)."""

    def __init__(self, text: str, first_line: int) -> None:
        self.text = text
        self.lines = _Lines(text, first_line)
        self.clean = _clean(text, self.lines)
        self.close_of: dict[int, int] = {}
        self._top: list[tuple[int, int]] = []  # the outermost bracket pairs, in order
        self._top_starts: list[int] = []
        stack: list[int] = []
        for found in _BRACKET.finditer(self.clean):
            char, at = found.group(), found.start()
            if char in "([{":
                stack.append(at)
                continue
            if not stack:
                raise ScriptParseError(f"unbalanced '{char}' at line {self.lines.line_at(at)}")
            opened = stack.pop()
            if self.clean[opened] != _OPENING[char]:
                raise ScriptParseError(
                    f"'{self.clean[opened]}' at line {self.lines.line_at(opened)} is closed by '{char}'"
                    f" at line {self.lines.line_at(at)}"
                )
            self.close_of[opened] = at
            if not stack:
                self._top.append((opened, at))
                self._top_starts.append(opened)
        if stack:
            raise ScriptParseError(f"'{self.clean[stack[-1]]}' at line {self.lines.line_at(stack[-1])} is never closed")

    def at_top(self, offset: int) -> bool:
        """``True`` if ``offset`` is outside every bracket pair."""
        index = bisect.bisect_right(self._top_starts, offset) - 1
        return index < 0 or offset > self._top[index][1]

    def after_operator(self, offset: int) -> bool:
        """``True`` if the code before ``offset`` ends with an operator: the text there is an expression."""
        pos = offset - 1
        while pos >= 0 and self.clean[pos].isspace():
            pos -= 1
        if pos < 0 or self.clean[pos] not in _EXPRESSION_BEFORE:
            return False
        return self.clean[max(pos - 1, 0) : pos + 1] not in ("++", "--")  # a postfix operator ends an operand

    def args(self, open_at: int) -> list[tuple[int, int]]:
        """The ``(start, end)`` of each argument of the call whose ``(`` is at ``open_at``."""
        close = self.close_of[open_at]
        spans: list[tuple[int, int]] = []
        begin = pos = open_at + 1
        while pos < close:
            char = self.clean[pos]
            if char in "([{":
                pos = self.close_of[pos]
            elif char == ",":
                spans.append((begin, pos))
                begin = pos + 1
            pos += 1
        spans.append((begin, close))
        if not self.text[spans[-1][0] : spans[-1][1]].strip():  # a trailing comma, or no argument at all
            spans.pop()
        return spans

    def literal(self, start: int, end: int) -> str | None:
        """The value of ``text[start:end]`` if it is exactly one string literal (a template without ``${``).

        Comments around the literal do not matter. A string with a ``<%`` in it is not a literal, and neither is
        one with a NUL character (a JSP element that ``read_page`` turned into NUL characters): its value is not
        known. Nor is a string with an unpaired surrogate escape.
        """
        part = self.clean[start:end]
        inner = part.strip()
        if not inner or inner.strip(_PLACEHOLDER):  # nothing, or something else than one literal
            return None
        first = start + len(part) - len(part.lstrip())
        raw = self.text[first : first + len(inner)]
        if len(raw) < 2 or raw[0] != raw[-1] or "<%" in raw or _PLACEHOLDER in raw:
            return None
        if raw[0] in _STRING:
            return _unescape(raw[1:-1]) if _STRING[raw[0]].fullmatch(raw) else None
        # a template: closed by its last character (the sentinel line break tells it from one that is not closed)
        if raw[0] == "`" and "${" not in raw and _template_end(raw + "\n", 1) == len(raw):
            return _unescape(raw[1:-1])
        return None

    def is_object(self, span: tuple[int, int]) -> bool:
        return self.clean[span[0] : span[1]].strip().startswith("{")

    def object_property(self, span: tuple[int, int], keys: frozenset[str]) -> tuple[bool, str | None]:
        """``(a key of keys is there, its value)`` among the members of the object literal at ``span``.

        Only the members of the object itself are read, never those of an object nested in it. The value is
        ``None`` unless it is a string literal.
        """
        if not self.is_object(span):
            return False, None
        part = self.clean[span[0] : span[1]]
        for begin, end in self.args(span[0] + len(part) - len(part.lstrip())):
            begin = _SPACE.match(self.clean, begin, end).end()  # the comments are spaces in `clean`
            head = _MEMBER.match(self.text, begin, end)
            if head is not None and (head.group(1) or head.group(2) or head.group(3)) in keys:
                return True, self.literal(head.end(), end)
        return False, None


# -- declarations ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Header:
    name: str
    start: int  # the first character of the declaration
    open_paren: int


def _is_called(src: _Source, close: int) -> bool:
    """``True`` if the code after the closing brace at ``close`` calls or reads the function: ``(``, ``.`` or ``[``."""
    after = _SPACE.match(src.clean, close + 1).end()
    return src.clean[after : after + 1] in ("(", ".", "[")


def _headers(src: _Source) -> list[_Header]:
    """The top-level function declarations, in the order of the text."""
    headers: list[_Header] = []
    for found in _FUNCTION.finditer(src.clean):
        if src.at_top(found.start()) and not src.after_operator(found.start()):
            headers.append(_Header(found.group("name"), found.start(), found.end() - 1))
    for found in _ASSIGNED.finditer(src.clean):
        if src.at_top(found.start()):
            header = _Header(found.group("name"), found.start(), found.end() - 1)
            if not _is_called(src, _body_of(src, header)[1]):  # `var x = function () {}(...)` is a result, not a node
                headers.append(header)
    return sorted(headers, key=lambda header: header.start)


def _arity(src: _Source, open_paren: int) -> tuple[int, frozenset[str]]:
    """The number of parameters and their names (a destructured parameter has no name)."""
    spans = src.args(open_paren)
    names = set()
    for begin, end in spans:
        found = re.match(rf"\s*(?:\.\.\.\s*)?({_NAME})", src.clean[begin:end])
        if found is not None:
            names.add(found.group(1))
    return len(spans), frozenset(names)


def _value_end(src: _Source, start: int) -> int:
    """The end of the initializer that starts at ``start``: the first ``;``, ``,`` or line break outside brackets."""
    pos = start
    while pos < len(src.clean):
        char = src.clean[pos]
        if char in ";,\n":
            return pos
        if char in "([{":
            pos = src.close_of[pos]
        pos += 1
    return pos


def _constants(src: _Source) -> list[Constant]:
    found_constants: list[Constant] = []
    for declaration in _DECLARATION.finditer(src.clean):
        if not src.at_top(declaration.start()):
            continue
        pos = declaration.end()
        while True:
            head = _DECLARATOR.match(src.clean, pos)
            if head is None:
                break
            begin = _SPACE.match(src.text, head.end()).end()  # in the text, to find a string that opens the value
            end = _value_end(src, begin)
            value: int | float | str | None = src.literal(begin, end)
            if value is None:
                value = _number(src.clean[begin:end].strip())
            if value is not None:
                found_constants.append(Constant(head.group("name"), value, src.lines.line_at(head.start("name"))))
            if end >= len(src.clean) or src.clean[end] != ",":
                break
            pos = end + 1
    return found_constants


def _declared_names(src: _Source, begin: int, end: int) -> set[str]:
    """The names that the body between ``begin`` and ``end`` declares itself: every declarator of a ``var``, ``let`` or
    ``const`` (a list, a loop head, with or without a value), the parameter of a ``catch``, a nested function and the
    parameters of the nested functions. They hide a constant of the same name; a destructuring declaration
    (``var {a} = o``) declares nothing here."""
    names: set[str] = set()
    for declaration in _DECLARATION.finditer(src.clean, begin, end):
        pos = declaration.end()
        while True:
            head = _LOCAL_DECLARATOR.match(src.clean, pos, end)
            if head is None:
                break
            names.add(head.group("name"))
            after = _SPACE.match(src.clean, head.end()).end()
            stop = _value_end(src, after + 1) if src.clean[after : after + 1] == "=" else after
            if stop >= end or src.clean[stop] != ",":
                break
            pos = stop + 1
    names.update(found.group("name") for found in _CATCH.finditer(src.clean, begin, end))
    for found in _NESTED_FUNCTION.finditer(src.clean, begin, end):
        if found.group("name"):
            names.add(found.group("name"))
        names |= _arity(src, found.end() - 1)[1]
    return names


def _collapse(text: str) -> str:
    """``text`` with the white space collapsed and every run of NUL characters (a JSP element) a ``*``."""
    return " ".join(_PLACEHOLDER_RUN.sub("*", text).split())


def _function(src: _Source, header: _Header, body: tuple[int, int], constants: frozenset[str]) -> Function:
    brace, close = body
    arity, parameters = _arity(src, header.open_paren)
    calls = {
        found.group("name")
        for found in _CALL.finditer(src.clean, brace, close)
        if found.group("name") and found.group("name") not in _NOT_A_CALL
    }
    conditions = tuple(
        Condition(_collapse(src.text[found.end() : src.close_of[found.end() - 1]]), src.lines.line_at(found.start()))
        for found in _IF.finditer(src.clean, brace, close)
    )
    read = {found.group() for found in _IDENTIFIER.finditer(src.clean, brace, close)}
    named = read - _KEYWORDS - parameters - _declared_names(src, brace, close)
    return Function(
        header.name,
        arity,
        src.lines.line_at(header.start),
        src.lines.line_at(close),
        tuple(sorted(calls)),
        conditions,
        tuple(sorted(named & constants)),
        tuple(sorted(named)),
    )


def _body_of(src: _Source, header: _Header) -> tuple[int, int]:
    """``(offset of the opening brace, offset of the closing brace)`` of the function that ``header`` opens."""
    after = _SPACE.match(src.clean, src.close_of[header.open_paren] + 1).end()
    if src.clean[after : after + 1] != "{":
        raise ScriptParseError(f"function {header.name} at line {src.lines.line_at(header.start)} has no body")
    return after, src.close_of[after]


# -- HTTP calls --------------------------------------------------------------------------------------------------


def _verb(value: str | None) -> str | None:
    return value.upper() if value is not None and value.upper() in _METHODS else None


def _fetch(src: _Source, open_at: int) -> tuple[str | None, str | None]:
    args = src.args(open_at)
    url = src.literal(*args[0]) if args else None
    if len(args) < 2:
        return "GET", url
    found, value = src.object_property(args[1], _METHOD_KEYS)
    if found:
        return _verb(value), url
    return ("GET" if src.is_object(args[1]) else None), url


def _jquery(src: _Source, verb: str, open_at: int) -> tuple[str | None, str | None]:
    args = src.args(open_at)
    options = next((span for span in args[:2] if src.is_object(span)), None)
    if args and not src.is_object(args[0]):
        url = src.literal(*args[0])
    else:
        url = src.object_property(options, _URL_KEYS)[1] if options is not None else None
    if verb in ("get", "getJSON"):
        return "GET", url
    if verb == "post":
        return "POST", url
    if options is None:
        return ("GET" if len(args) < 2 else None), url
    found, value = src.object_property(options, _TYPE_KEYS)
    return (_verb(value) if found else "GET"), url


def _http_calls(src: _Source) -> list[tuple[int, str | None, str | None]]:
    """``(offset, method, url)`` of every HTTP call, in the order of the text."""
    calls: list[tuple[int, str | None, str | None]] = []
    for found in _FETCH.finditer(src.clean):
        calls.append((found.start(), *_fetch(src, found.end() - 1)))
    for found in _JQUERY.finditer(src.clean):
        calls.append((found.start(), *_jquery(src, found.group("verb"), found.end() - 1)))
    for found in _OPEN.finditer(src.clean):
        receiver = found.group("receiver")
        args = src.args(found.end() - 1)
        method = _verb(src.literal(*args[0])) if args else None
        if receiver in _NOT_AN_XHR or (method is None and not _XHR_LIKE.search(receiver)):
            continue
        calls.append((found.start(), method, src.literal(*args[1]) if len(args) > 1 else None))
    return sorted(calls, key=lambda call: call[0])


# -- entry points ------------------------------------------------------------------------------------------------


def read_script(text: str, first_line: int = 1) -> Script:
    """Read one script.

    Args:
        text: the text of a ``.js`` file or of an inline ``<script>`` body; ``\\r\\n`` and ``\\r`` are read as ``\\n``.
        first_line: the line of the first character of ``text`` in the file (the line where the ``<script>`` tag
            ends, for an inline script): every line of the result is a line of the file.

    Raises:
        ScriptParseError: a string, a template literal or a comment is not closed, the brackets do not balance, or
            a function declaration has no body. The message says the line. Never an ``IndexError``.
    """
    src = _Source(text.replace("\r\n", "\n").replace("\r", "\n"), first_line)
    constants = _constants(src)
    names = frozenset(constant.name for constant in constants)
    spans: list[tuple[int, int, str, int]] = []  # (offset of the declaration, of the closing brace, name, arity)
    functions: list[Function] = []
    seen: set[tuple[str, int]] = set()
    for header in _headers(src):
        body = _body_of(src, header)
        function = _function(src, header, body, names)
        spans.append((header.start, body[1], header.name, function.arity))
        if (function.name, function.arity) not in seen:
            seen.add((function.name, function.arity))
            functions.append(function)
    starts = [span[0] for span in spans]
    http_calls: list[HttpCall] = []
    for offset, method, url in _http_calls(src):
        index = bisect.bisect_right(starts, offset) - 1
        inside = index >= 0 and offset < spans[index][1]
        holder = spans[index][2:] if inside else (None, None)
        http_calls.append(HttpCall(method, url, src.lines.line_at(offset), *holder))
    return Script(tuple(functions), tuple(constants), tuple(http_calls))


def handler_function(attribute: str | None) -> str | None:
    """The name of the first function that the text of an inline handler calls, or ``None``.

    ``return controllaOrdine(this)`` gives ``controllaOrdine``. The text is the raw attribute: a JSP element
    in it is ignored, an HTML entity is decoded, a string may hold escaped quotes (``'l\\'ordine'``). A method
    call (``this.form.check()``) is not a function of the script, and neither are the dialogs of the browser
    (``confirm``, ``alert``, ``prompt``): ``if (!confirm('x')) return false; return controllaOrdine(this);`` gives
    ``controllaOrdine``. ``None`` means no function: no attribute, no call (``return false``), only dialogs, or a
    text that does not read (an unterminated string); a caller that must tell them apart counts a non-empty
    attribute that gives ``None`` and is not a plain ``return false`` as unreadable.
    """
    if not attribute:
        return None
    text = html.unescape(_JSP_ELEMENT.sub(lambda found: _blank(found.group()), attribute))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    try:
        clean = _clean(text, _Lines(text, 1))
    except ScriptParseError:
        return None
    for found in _CALL.finditer(clean):
        name = found.group("name")
        if name and name not in _NOT_A_CALL and name not in _BROWSER_DIALOGS:
            return name
    return None
