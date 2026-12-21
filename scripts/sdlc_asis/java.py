"""Java parser of the deterministic ``regex`` engine (DP17): structure of one source file.

``parse_java(path, text)`` is a pure function (no git, no I/O) that lists the types, methods and
fields of a Java file, with exact line ranges and the character offsets of method bodies. It reads
the MASKED text (``lexing.mask``: comments and string/character literals blanked, same offsets) to
find structure (braces, parentheses, declarations) and the RAW text, at the same offsets, to read what
a literal says (an annotation argument, the value of a string constant). No ctags, no tree-sitter.

Conventions, fixed here because Phase 3 builds on them:

* **Lines** are 1-based and counted on ``\\n``. ``line_start`` of a type or a method is the line of its
  FIRST token: the first annotation or modifier when there is one, else the first token of the
  declaration; a Javadoc or comment never counts. ``line_end`` is the line of the closing brace, or of
  the ``;`` of a method without body. A field's ``line`` is the line of its NAME (so that each declarator
  of ``int a,\\n b;`` has its own line).
* **Offsets** ``body = (open, close)`` are the offsets of the two braces, both inclusive:
  ``text[body[0]:body[1] + 1]`` is the whole body. ``body`` is ``None`` for a method without body
  (abstract, interface, annotation element).
* **Names.** ``JavaType.fqn`` is ``<package>.<Outer>.<Inner>`` (no package prefix in the default
  package) and ``name`` the simple name. ``JavaMethod.type_fqn`` and ``JavaField.type_fqn`` name the
  owner. A constructor has ``name = "<init>"``, ``return_type = None`` and ``is_constructor = True``.
  ``params`` are ``(type, name)`` pairs; ``arity = len(params)`` (commas at depth zero of ``<>``, ``()``,
  ``[]`` and ``{}``); varargs and arrays are one parameter, written ``int...`` and ``String[]``. A type is
  written with its whitespace collapsed (``Map<String, List<X>>``).
* **Supertypes.** ``extends`` is the superclass of a class or enum (``None`` when absent) and
  ``implements`` the implemented interfaces. For an INTERFACE the interfaces of its ``extends`` clause are
  listed in ``implements`` and ``extends`` is ``None``, so ``[extends] + implements`` is the list of direct
  supertypes whatever the kind. Type arguments are dropped (``Cmp<T, String>`` is ``Cmp``); a
  qualified name stays qualified; ``permits`` is ignored.
* **Annotations** are ``(name, first_string_literal_or_None)`` pairs, in source order: the name as
  written (``javax.annotation.Resource``) and the content of the FIRST string literal of the argument
  list (``@WebServlet("/x")``, ``@RequestMapping(value = "/x", method = ...)`` and
  ``@SuppressWarnings({"a", "b"})`` give ``"/x"``, ``"/x"`` and ``"a"``). An argument list without a string
  literal (``@Transactional(readOnly = true)``) gives ``None``.
* **Imports** are written without whitespace, in source order: ``a.b.C``, ``a.b.*``, ``static a.b.C.m``,
  ``static a.b.C.*``.
* **``string_value``** of a field is the value of an initializer made ONLY of string literals joined by
  ``+`` (comments between the parts are allowed); anything else, a constant reference or a call included,
  gives ``None``. Valid escapes are resolved (the same goes for an annotation's string argument); an
  invalid one (``\\8``, ``\\u12``) is kept as written; a surrogate pair is one character and a lone surrogate
  is U+FFFD, so a value can always be encoded as UTF-8. Text blocks are not constants here.
* **Not members**: initializer blocks (``static { }``, ``{ }``), enum constants and their bodies, the
  members of anonymous classes, and local classes (declared inside a method body, which is skipped
  whole), so none of them appears in ``types``, ``methods`` or ``fields``. A record is a ``class``; its
  components are not listed; its compact constructor is not listed.

Robustness policy: ``parse_java`` NEVER raises. On unbalanced braces or on a construct it cannot read it
returns what it could parse and sets ``JavaFile.complete = False``; the callers (Task 11's extraction
report) list such a file as partial. A brace that is never closed ends its declaration at the end of the
text (``line_end`` is the last line, ``body`` ends at the last character); a stray closing brace is
ignored; an unreadable member is skipped; nesting deeper than the interpreter's recursion limit is cut.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import NamedTuple

from .lexing import mask

_NAME = r"[A-Za-z_$][\w$]*"
_QUALIFIED = rf"{_NAME}(?:\s*\.\s*{_NAME})*"
_PACKAGE_RE = re.compile(rf"(?<![\w$.])package\s+(?P<name>{_QUALIFIED})\s*;")
_IMPORT_RE = re.compile(
    rf"(?<![\w$.])import\s+(?P<static>static\s+)?(?P<name>{_QUALIFIED})(?P<star>\s*\.\s*\*)?\s*;"
)
_DIRECTIVE = re.compile(r"(?:package|import)(?![\w$])")

_SPACES = re.compile(r"\s+")
_WS = re.compile(r"\s*")
_BLANK = re.compile(r"[\s;]*")
_WORD = re.compile(r"non-sealed|[A-Za-z_$][\w$]*")
_MODIFIERS = frozenset(
    {
        "public", "protected", "private", "static", "final", "abstract", "native", "synchronized",
        "transient", "volatile", "strictfp", "default", "sealed", "non-sealed",
    }
)  # fmt: skip
_ANNOTATION = re.compile(rf"@\s*(?!interface(?![\w$]))(?P<name>{_QUALIFIED})")
_TYPE_HEADER = re.compile(rf"(?P<kw>class|interface|enum|record|@\s*interface)\s+(?P<name>{_NAME})")
_RECORD_FOLLOW = re.compile(r"\s*[(<]")
_CLAUSE_KEYWORD = re.compile(r"(?<![\w$])(extends|implements|permits)(?![\w$])")
_DEFAULT_VALUE = re.compile(r"default(?![\w$])")

_BRACES = re.compile(r"[{}]")
_PARENS = re.compile(r"[()]")
_ANGLES = re.compile(r"[<>]")
_HEAD_STOP = re.compile(r"[<>(={};,]")
_SEMICOLON_OR_BRACE = re.compile(r"[;{]")
_INITIALIZER_STOP = re.compile(r"[({\[)\]};,<]")
# What a generic argument list can hold; a `<` followed by anything else (`a < b ? 1 : 2`) is a comparison.
_GENERIC_CHARACTER = re.compile(r"[\w$.\s,?\[\]@]")
_ENUM_STOP = re.compile(r"[(){;]")
_AFTER_PARAMETERS = re.compile(r"(?:\s|\[\s*\])*")

# `Type name`, `name` (a constructor) or `Type name[]`: the last identifier is the name.
_HEAD = re.compile(rf"(?P<type>.*?)\s*(?<![\w$])(?P<name>{_NAME})\s*(?P<dims>(?:\[\s*\]\s*)*)\Z", re.DOTALL)
# The next declarator of `int a = 1, b[] = ...;`; the lookahead keeps `Integer>()` of a generic out.
_DECLARATOR = re.compile(rf"\s*(?P<name>{_NAME})\s*(?P<dims>(?:\[\s*\]\s*)*)(?=[=,;])")
_TYPE_PUNCTUATION = re.compile(r"\s*([<>\[\].])\s*")
_TYPE_COMMA = re.compile(r"\s*,\s*")
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")

# One token of a constant made of string literals: whitespace, a comment, a literal, a plus.
_CONSTANT_TOKEN = re.compile(
    r'\s+|//[^\n]*|/\*.*?\*/|"(?P<text>(?:\\.|[^"\\\n])*)"|(?P<plus>\+)', re.DOTALL
)
# Comments and literals of an annotation's arguments; only a double-quoted string has ``text``.
_ARGUMENT_TOKEN = re.compile(
    r'//[^\n]*|/\*.*?\*/|\'(?:\\.|[^\'\\\n])*\'|"(?P<text>(?:\\.|[^"\\\n])*)"', re.DOTALL
)
# Only a VALID escape matches (ASCII digits only, exactly four hex digits after `u`): `\8`, `\u12`, `\x`
# or a non-ASCII digit are left as written, so decoding a literal can never raise.
_ESCAPE = re.compile(
    r"\\(?:(?P<unicode>u+[0-9a-fA-F]{4})|(?P<octal>[0-3][0-7]{0,2}|[4-7][0-7]?)|(?P<simple>[ntrbfs\"'\\]))"
)
_SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "s": " ", '"': '"', "'": "'", "\\": "\\"}


@dataclass(frozen=True)
class JavaType:
    """A type declared by the file (a local or anonymous class is not one)."""

    fqn: str
    name: str
    kind: str  # class | interface | enum | annotation
    line_start: int
    line_end: int
    extends: str | None
    implements: tuple[str, ...]
    modifiers: tuple[str, ...]
    annotations: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class JavaMethod:
    """A method or constructor of a type; ``body`` holds the offsets of its two braces."""

    type_fqn: str
    name: str
    arity: int
    params: tuple[tuple[str, str], ...]  # (type, name)
    return_type: str | None
    line_start: int
    line_end: int
    body: tuple[int, int] | None
    modifiers: tuple[str, ...]
    annotations: tuple[tuple[str, str | None], ...]
    is_constructor: bool


@dataclass(frozen=True)
class JavaField:
    """A field of a type; ``string_value`` is set for an initializer of only string literals."""

    type_fqn: str
    name: str
    field_type: str
    line: int
    modifiers: tuple[str, ...]
    string_value: str | None


@dataclass(frozen=True)
class JavaFile:
    """What ``parse_java`` found; ``complete`` is False when the file was only partly parsed."""

    path: str
    package: str
    imports: tuple[str, ...]
    types: tuple[JavaType, ...]
    methods: tuple[JavaMethod, ...]
    fields: tuple[JavaField, ...]
    text: str
    masked: str
    complete: bool = True


class _Prefix(NamedTuple):
    """Annotations, modifiers and type parameters ahead of a declaration."""

    start: int  # offset of the first token (the declaration's first token when the prefix is empty)
    end: int  # offset right after the prefix
    modifiers: tuple[str, ...]
    annotations: tuple[tuple[str, str | None], ...]


# -- pure helpers -------------------------------------------------------------------------------


def declared_package(masked: str) -> str:
    """The package declared by a (masked) Java source, ``""`` for the default package."""
    found = _PACKAGE_RE.search(masked)
    return _SPACES.sub("", found.group("name")) if found is not None else ""


def _match_braces(masked: str) -> tuple[dict[int, int], bool]:
    """Offset of each ``{`` to the offset of its ``}``, and whether every brace is paired."""
    closers: dict[int, int] = {}
    stack: list[int] = []
    balanced = True
    for found in _BRACES.finditer(masked):
        if found.group() == "{":
            stack.append(found.start())
        elif stack:
            closers[stack.pop()] = found.start()
        else:
            balanced = False
    return closers, balanced and not stack


def _normalize_type(text: str) -> str:
    """A type with its whitespace normalized: ``Map < String,List<X> >`` is ``Map<String, List<X>>``."""
    collapsed = _TYPE_PUNCTUATION.sub(r"\1", _SPACES.sub(" ", text.strip()))
    return _TYPE_COMMA.sub(", ", collapsed)


def _dimensions(dims: str) -> str:
    return "[]" * dims.count("[")


def _split_commas(text: str) -> list[str]:
    """``text`` cut at the commas of depth zero of ``<>``, ``()``, ``[]`` and ``{}``; empty text is no piece."""
    if not text.strip():
        return []
    pieces: list[str] = []
    angle = nest = start = 0
    for index, char in enumerate(text):
        if char in "([{":
            nest += 1
        elif char in ")]}":
            nest = max(nest - 1, 0)
        elif nest == 0:
            if char == "<":
                angle += 1
            elif char == ">":
                angle = max(angle - 1, 0)
            elif char == "," and angle == 0:
                pieces.append(text[start:index])
                start = index + 1
    pieces.append(text[start:])
    return [piece.strip() for piece in pieces]


def _strip_annotations(text: str) -> str:
    """``text`` (masked) without its annotations and their argument lists."""
    parts: list[str] = []
    pos = 0
    while True:
        found = _ANNOTATION.search(text, pos)
        if found is None:
            parts.append(text[pos:])
            return "".join(parts)
        parts.append(text[pos : found.start()])
        pos = _WS.match(text, found.end()).end()
        if text[pos : pos + 1] != "(":
            pos = found.end()
            continue
        depth = 0
        for paren in _PARENS.finditer(text, pos):
            depth += 1 if paren.group() == "(" else -1
            if depth == 0:
                pos = paren.end()
                break
        else:
            return "".join(parts)


def _parse_parameters(masked_params: str) -> tuple[tuple[str, str], ...]:
    params: list[tuple[str, str]] = []
    for piece in _split_commas(masked_params):
        cleaned = re.sub(r"(?<![\w$])final(?![\w$])", " ", _strip_annotations(piece))
        found = _HEAD.match(cleaned.strip())
        if found is None:
            params.append((_normalize_type(cleaned), ""))
        else:
            params.append((_normalize_type(found.group("type")) + _dimensions(found.group("dims")), found.group("name")))
    return tuple(params)


def _blank_type_arguments(text: str) -> str:
    """``text`` with every balanced ``<...>`` group (nested ones included) replaced by spaces."""
    while True:
        text, count = _TYPE_ARGUMENTS.subn(lambda found: " " * len(found.group()), text)
        if count == 0:
            return text


def _type_names(segment: str) -> list[str]:
    names: list[str] = []
    for piece in _split_commas(segment):
        erased = piece
        while True:
            erased, count = _TYPE_ARGUMENTS.subn("", erased)
            if count == 0:
                break
        name = _SPACES.sub("", erased)
        if name:
            names.append(name)
    return names


def _supertypes(clause: str, kind: str) -> tuple[str | None, tuple[str, ...]]:
    """``(extends, implements)`` of the header text between the type name and its ``{``."""
    extends: list[str] = []
    implements: list[str] = []
    # `? extends C` or `? super E` inside a type argument is no clause: look for the keywords with every
    # balanced `<...>` group blanked (same length, so the offsets are those of ``clause``).
    marks = list(_CLAUSE_KEYWORD.finditer(_blank_type_arguments(clause)))
    for index, mark in enumerate(marks):
        stop = marks[index + 1].start() if index + 1 < len(marks) else len(clause)
        names = _type_names(clause[mark.end() : stop])
        if mark.group(1) == "extends":
            extends.extend(names)
        elif mark.group(1) == "implements":
            implements.extend(names)
    if kind == "interface":
        return None, tuple(extends)
    return (extends[0] if extends else None), tuple(implements)


def _unescape(literal: str) -> str:
    """``literal`` (the text between the quotes) with its valid escapes resolved; an invalid one stays as written.

    A surrogate pair written as two ``\\u`` escapes becomes one character and a lone surrogate becomes
    U+FFFD, so that the value can always be encoded as UTF-8.
    """

    def replace(found: re.Match[str]) -> str:
        if found.group("unicode") is not None:
            return chr(int(found.group("unicode").lstrip("u"), 16))
        if found.group("octal") is not None:
            return chr(int(found.group("octal"), 8))
        return _SIMPLE_ESCAPES[found.group("simple")]

    return _ESCAPE.sub(replace, literal).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _string_constant(raw: str) -> str | None:
    """The value of ``raw`` when it is only string literals joined by ``+``, else ``None``."""
    parts: list[str] = []
    expect_literal = True
    pos = 0
    while pos < len(raw):
        found = _CONSTANT_TOKEN.match(raw, pos)
        if found is None:
            return None
        pos = found.end()
        if found.group("text") is not None:
            if not expect_literal:
                return None
            parts.append(_unescape(found.group("text")))
            expect_literal = False
        elif found.group("plus") is not None:
            if expect_literal:
                return None
            expect_literal = True
    return "".join(parts) if parts and not expect_literal else None


def _first_string(raw: str) -> str | None:
    """The content of the first double-quoted string literal of ``raw`` (an annotation's arguments)."""
    for found in _ARGUMENT_TOKEN.finditer(raw):
        if found.group("text") is not None:
            return _unescape(found.group("text"))
    return None


# -- the parser -----------------------------------------------------------------------------------


class _Parser:
    """One pass over the masked text; every method that scans takes an exclusive end offset."""

    def __init__(self, path: str, text: str) -> None:
        self._path = path
        self._text = text
        self._masked = mask(text, "java")
        self._length = len(text)
        self._closers, self._balanced = _match_braces(self._masked)
        self._line_starts = [0] + [found.end() for found in re.finditer("\n", text)]
        self._package = declared_package(self._masked)
        self._partial = False
        self._types: list[JavaType] = []
        self._methods: list[JavaMethod] = []
        self._fields: list[JavaField] = []

    def parse(self) -> JavaFile:
        pos = 0
        try:
            while pos < self._length:
                pos = self._top_level(pos)
        except RecursionError:  # nesting deeper than the interpreter allows: keep what was listed
            self._partial = True
        imports = tuple(
            ("static " if found.group("static") else "")
            + _SPACES.sub("", found.group("name"))
            + (".*" if found.group("star") else "")
            for found in _IMPORT_RE.finditer(self._masked)
        )
        return JavaFile(
            path=self._path,
            package=self._package,
            imports=imports,
            types=tuple(self._types),
            methods=tuple(self._methods),
            fields=tuple(self._fields),
            text=self._text,
            masked=self._masked,
            complete=self._balanced and not self._partial,
        )

    # -- offsets and lines ------------------------------------------------------------------------

    def _line(self, offset: int) -> int:
        return bisect.bisect_right(self._line_starts, max(offset, 0))

    def _last(self, offset: int) -> int:
        """``offset`` clamped to the last character of the text."""
        return max(min(offset, self._length - 1), 0)

    def _close_of(self, open_pos: int) -> int:
        """Offset of the brace closing the one at ``open_pos``; the text's length if it never closes."""
        return self._closers.get(open_pos, self._length)

    def _skip_blank(self, pos: int, end: int) -> int:
        return min(_BLANK.match(self._masked, pos, end).end(), end)

    def _match_paren(self, open_pos: int, end: int) -> int:
        """Offset of the ``)`` closing the ``(`` at ``open_pos``, or ``-1``."""
        depth = 0
        for found in _PARENS.finditer(self._masked, open_pos, end):
            depth += 1 if found.group() == "(" else -1
            if depth == 0:
                return found.start()
        return -1

    def _skip_angles(self, open_pos: int, end: int) -> int:
        """Offset right after the ``>`` closing the ``<`` at ``open_pos``."""
        depth = 0
        for found in _ANGLES.finditer(self._masked, open_pos, end):
            depth += 1 if found.group() == "<" else -1
            if depth == 0:
                return found.end()
        self._partial = True
        return end

    def _skip_member(self, pos: int, end: int) -> int:
        """Past the next ``;`` or the next balanced ``{ }`` block: the way out of a member that cannot be read."""
        found = _SEMICOLON_OR_BRACE.search(self._masked, pos, end)
        if found is None:
            return end
        return found.end() if found.group() == ";" else self._close_of(found.start()) + 1

    # -- top level and members ----------------------------------------------------------------------

    def _top_level(self, pos: int) -> int:
        masked = self._masked
        pos = self._skip_blank(pos, self._length)
        if pos >= self._length:
            return self._length
        if masked[pos] == "}":  # stray closer: the brace table already flags the file
            return pos + 1
        prefix = self._prefix(pos, self._length)
        if _DIRECTIVE.match(masked, prefix.end):  # `package` and `import` statements (a package may be annotated)
            found = masked.find(";", prefix.end)
            return self._length if found < 0 else found + 1
        header = self._type_header(prefix.end)
        if header is None:
            self._partial = True
            return self._skip_member(pos, self._length)
        return self._type(self._package, prefix, header, self._length)

    def _type_header(self, pos: int) -> re.Match[str] | None:
        header = _TYPE_HEADER.match(self._masked, pos)
        if header is not None and header.group("kw") == "record" and not _RECORD_FOLLOW.match(self._masked, header.end()):
            return None
        return header

    def _members(self, fqn: str, kind: str, start: int, end: int) -> None:
        pos = self._skip_enum_constants(start, end) if kind == "enum" else start
        while pos < end:
            pos = self._member(fqn, pos, end)

    def _skip_enum_constants(self, pos: int, end: int) -> int:
        """Offset after the constants of an enum body: past the ``;`` that ends them, or ``end``."""
        depth = 0
        while pos < end:
            found = _ENUM_STOP.search(self._masked, pos, end)
            if found is None:
                return end
            char = found.group()
            pos = found.end()
            if char == "{":  # the body of a constant
                pos = self._close_of(found.start()) + 1
            elif char == "(":
                depth += 1
            elif char == ")":
                depth = max(depth - 1, 0)
            elif char == ";" and depth == 0:
                return pos
        return end

    def _member(self, fqn: str, pos: int, end: int) -> int:
        masked = self._masked
        pos = self._skip_blank(pos, end)
        if pos >= end:
            return end
        prefix = self._prefix(pos, end)
        pos = prefix.end
        if pos >= end:  # annotations or modifiers with nothing after them
            self._partial = True
            return end
        if masked[pos] == "{":  # an initializer block
            return self._close_of(pos) + 1
        header = self._type_header(pos)
        if header is not None:
            return self._type(fqn, prefix, header, end)
        stop = self._head_end(pos, end)
        char = masked[stop] if stop < end else ""
        if char == "(":
            return self._callable(fqn, prefix, pos, stop, end)
        if char in ("=", ";", ","):
            return self._declarators(fqn, prefix, pos, stop, end)
        if not (char == "{" and re.fullmatch(_NAME, masked[pos:stop].strip())):  # a compact record constructor is skipped silently
            self._partial = True
        return self._skip_member(pos, end)

    def _head_end(self, pos: int, end: int) -> int:
        """Offset of the first ``( = ; { } ,`` outside ``<>`` after ``pos``: the end of ``Type name``."""
        depth = 0
        for found in _HEAD_STOP.finditer(self._masked, pos, end):
            char = found.group()
            if char == "<":
                depth += 1
            elif char == ">":
                depth = max(depth - 1, 0)
            elif depth == 0:
                return found.start()
        return end

    # -- annotations, modifiers --------------------------------------------------------------------

    def _prefix(self, pos: int, end: int) -> _Prefix:
        masked = self._masked
        pos = _WS.match(masked, pos, end).end()
        first: int | None = None
        modifiers: list[str] = []
        annotations: list[tuple[str, str | None]] = []
        while pos < end:
            token = pos
            if masked[pos] == "@":
                found = _ANNOTATION.match(masked, pos)
                if found is None:
                    break
                annotation, pos = self._annotation(found, end)
                annotations.append(annotation)
            elif masked[pos] == "<":  # type parameters of a generic method or constructor
                pos = self._skip_angles(pos, end)
            else:
                found = _WORD.match(masked, pos)
                if found is None or found.group() not in _MODIFIERS:
                    break
                modifiers.append(found.group())
                pos = found.end()
            first = token if first is None else first
            pos = _WS.match(masked, pos, end).end()
        return _Prefix(pos if first is None else first, pos, tuple(modifiers), tuple(annotations))

    def _annotation(self, found: re.Match[str], end: int) -> tuple[tuple[str, str | None], int]:
        name = _SPACES.sub("", found.group("name"))
        after = _WS.match(self._masked, found.end(), end).end()
        if after >= end or self._masked[after] != "(":
            return (name, None), found.end()
        close = self._match_paren(after, end)
        if close < 0:
            self._partial = True
            return (name, None), end
        return (name, _first_string(self._text[after + 1 : close])), close + 1

    # -- types -----------------------------------------------------------------------------------------

    def _type(self, owner: str, prefix: _Prefix, header: re.Match[str], end: int) -> int:
        masked = self._masked
        keyword = _SPACES.sub("", header.group("kw"))
        kind = {"@interface": "annotation", "record": "class"}.get(keyword, keyword)
        name = header.group("name")
        pos = _WS.match(masked, header.end(), end).end()
        if pos < end and masked[pos] == "<":
            pos = _WS.match(masked, self._skip_angles(pos, end), end).end()
        if keyword == "record" and pos < end and masked[pos] == "(":
            close = self._match_paren(pos, end)
            pos = end if close < 0 else close + 1
        brace = masked.find("{", pos, end)
        if brace < 0:  # a header that never reaches its body
            self._partial = True
            return end
        extends, implements = _supertypes(masked[pos:brace], kind)
        close = self._close_of(brace)
        fqn = f"{owner}.{name}" if owner else name
        self._types.append(
            JavaType(
                fqn=fqn,
                name=name,
                kind=kind,
                line_start=self._line(prefix.start),
                line_end=self._line(self._last(close)),
                extends=extends,
                implements=implements,
                modifiers=prefix.modifiers,
                annotations=prefix.annotations,
            )
        )
        self._members(fqn, kind, brace + 1, close)
        return close + 1

    # -- methods and constructors ---------------------------------------------------------------------

    def _callable(self, fqn: str, prefix: _Prefix, pos: int, paren: int, end: int) -> int:
        head = _HEAD.match(self._masked[pos:paren])
        close = self._match_paren(paren, end)
        if head is None or close < 0:
            self._partial = True
            return self._skip_member(pos, end)
        return_type = _normalize_type(head.group("type"))
        params = _parse_parameters(self._masked[paren + 1 : close])
        body, last, after = self._method_tail(close + 1, end)
        constructor = not return_type
        self._methods.append(
            JavaMethod(
                type_fqn=fqn,
                name="<init>" if constructor else head.group("name"),
                arity=len(params),
                params=params,
                return_type=None if constructor else return_type,
                line_start=self._line(prefix.start),
                line_end=self._line(last),
                body=body,
                modifiers=prefix.modifiers,
                annotations=prefix.annotations,
                is_constructor=constructor,
            )
        )
        return after

    def _method_tail(self, pos: int, end: int) -> tuple[tuple[int, int] | None, int, int]:
        """``(body, offset of the last character, offset after the method)`` of what follows the ``)``."""
        masked = self._masked
        pos = _AFTER_PARAMETERS.match(masked, pos, end).end()
        if _DEFAULT_VALUE.match(masked, pos, end):  # an annotation element: `default <value>;`, braces allowed in the value
            while True:
                found = _SEMICOLON_OR_BRACE.search(masked, pos, end)
                if found is None:
                    break
                if found.group() == ";":
                    return None, found.start(), found.end()
                pos = self._close_of(found.start()) + 1
        else:
            found = _SEMICOLON_OR_BRACE.search(masked, pos, end)  # a `throws` clause holds neither
            if found is not None and found.group() == ";":
                return None, found.start(), found.end()
            if found is not None:
                close = self._close_of(found.start())
                return (found.start(), self._last(close)), self._last(close), close + 1
        self._partial = True
        return None, self._last(end - 1), end

    # -- fields -----------------------------------------------------------------------------------------

    def _declarators(self, fqn: str, prefix: _Prefix, pos: int, stop: int, end: int) -> int:
        masked = self._masked
        head = _HEAD.match(masked[pos:stop])
        if head is None or not head.group("type").strip():
            self._partial = True
            return self._skip_member(pos, end)
        base_type = _normalize_type(head.group("type"))
        name, dims, name_pos = head.group("name"), head.group("dims"), pos + head.start("name")
        at = stop
        while True:
            char = masked[at] if at < end else ""
            value = None
            if char == "=":
                init_end, char = self._initializer_end(at + 1, end)
                value = _string_constant(self._text[at + 1 : init_end])
                at = init_end
            self._fields.append(
                JavaField(
                    type_fqn=fqn,
                    name=name,
                    field_type=base_type + _dimensions(dims),
                    line=self._line(name_pos),
                    modifiers=prefix.modifiers,
                    string_value=value,
                )
            )
            if char == ";":
                return at + 1
            nxt = _DECLARATOR.match(masked, at + 1, end) if char == "," else None
            if nxt is None:  # no terminator, or a comma that starts no declarator
                self._partial = True
                return self._skip_member(at, end) if char else end
            name, dims, name_pos, at = nxt.group("name"), nxt.group("dims"), nxt.start("name"), nxt.end()

    def _generic_end(self, open_pos: int, end: int) -> int:
        """Offset after the ``>`` closing the generic argument list opened at ``open_pos``; 0 for a comparison."""
        masked = self._masked
        depth = 0
        for index in range(open_pos, end):
            char = masked[index]
            if char == "<":
                depth += 1
            elif char == ">":
                depth -= 1
                if depth == 0:
                    return index + 1
            elif _GENERIC_CHARACTER.match(char) is None:
                return 0
        return 0

    def _initializer_end(self, pos: int, end: int) -> tuple[int, str]:
        """``(offset, char)`` of the ``;`` or declarator-starting ``,`` that ends an initializer."""
        masked = self._masked
        depth = 0
        while True:
            found = _INITIALIZER_STOP.search(masked, pos, end)
            if found is None:
                return end, ""
            char = found.group()
            pos = found.end()
            if char == "{":  # an array initializer, a lambda or an anonymous class: skipped whole
                pos = self._close_of(found.start()) + 1
            elif char == "<":  # `new Triple<A, B, C>()`, `Foo.<A, B, C>make()`: the commas are not declarators
                pos = self._generic_end(found.start(), end) or pos
            elif char in "([":
                depth += 1
            elif char in ")]":
                depth = max(depth - 1, 0)
            elif depth == 0 and char == ";":
                return found.start(), ";"
            elif depth == 0 and char == "," and _DECLARATOR.match(masked, pos, end):
                return found.start(), ","


def parse_java(path: str, text: str) -> JavaFile:
    """Parse one Java source file; never raises (see the module docstring for the conventions).

    Args:
        path: the path of the file, carried into the result and used for nothing else.
        text: the source, LF-normalized.

    Returns:
        The package, imports, types, methods and fields of the file, in source order, with
        ``complete = False`` when the file could be only partly parsed.
    """
    return _Parser(path, text).parse()
