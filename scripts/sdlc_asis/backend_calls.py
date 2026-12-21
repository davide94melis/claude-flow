"""Call resolution of the backend extractor: a type index over every parsed Java file of a repo, and the call
sites of a method body resolved by tiers (DP17).

Confidence of a ``CALLS`` edge: ``Type.m()`` and ``new T()`` 1.0 (a static import counts as static); ``this.m()``,
``m()``, and a receiver whose type is declared (a field, a parameter, a local) 0.9; a receiver of unknown type
whose method name and arity are unique in the repo 0.6; two to five candidates 0.2 each; more than five, no edge
and the site counts as unresolved. A receiver whose declared type is not a project type (``Connection``,
``List``) is external: it gives no edge, and it never falls back to the name-and-arity tier. Limits: scopes are
approximated by "the nearest declaration above the call", the code of field initializers and initializer
blocks belongs to no method and is not read, and calls across repos are not resolved.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass

from .java import JavaFile, JavaMethod, JavaType

STRONG = "1.0"
DECLARED = "0.9"
UNIQUE_NAME = "0.6"
AMBIGUOUS = "0.2"
MAX_CANDIDATES = 5
_NAME = r"[A-Za-z_$][\w$]*"
_QUALIFIED = rf"{_NAME}(?:\s*\.\s*{_NAME})*"
_GENERIC = re.compile(r"<[\w$.,\s?\[\]<>&@]*>")
_TYPE_ARGUMENTS = re.compile(r"<[^<>]*>")
_PRIMITIVES = "int|long|short|byte|char|boolean|float|double"
_LOCAL = re.compile(
    rf"(?<![\w$.])(?P<type>(?:[A-Z][\w$]*|{_PRIMITIVES}|var)(?:\s*\.\s*{_NAME})*"
    rf"(?:\s*<[\w$.,\s?\[\]<>&@]*>)?(?:\s*\[\s*\])*)\s+(?P<name>{_NAME})\s*(?=[=;,:)])"
)
_VAR_INIT = re.compile(rf"\s*=\s*new\s+(?P<type>{_QUALIFIED})")
_NEW = re.compile(rf"(?<![\w$.])new\s+(?P<type>{_QUALIFIED})\s*(?:<[\w$.,\s?\[\]<>&@]*>)?\s*\(")
_CALL = re.compile(rf"(?<![\w$])(?P<name>{_NAME})\s*\(")
_CHAIN_BACK = re.compile(rf"((?:{_NAME}\s*\.\s*)*{_NAME})\Z")
_WORD_BACK = re.compile(r"([\w$]+)\Z")
_ARGUMENT_TOKEN = re.compile(r"[()\[\]{},<]")
_NOT_CALLS = frozenset({
    "if", "for", "while", "switch", "catch", "synchronized", "return", "throw", "new", "super", "this",
    "assert", "else", "do", "try", "instanceof", "case", "yield", "await",
})
_EXPRESSION_WORDS = frozenset({"return", "throw", "else", "case", "assert", "yield", "do", "instanceof", "await"})
_WINDOW = 300


@dataclass(frozen=True)
class CallSite:
    """One call site: ``confidence`` is ``None`` when it stays unresolved (``dsts`` is then empty)."""

    src: str
    dsts: tuple[str, ...]
    confidence: str | None
    line: int


def method_id(method: JavaMethod) -> str:
    return f"M:{method.type_fqn}#{method.name}/{method.arity}"


def implicit_constructor_id(fqn: str) -> str:
    return f"M:{fqn}#<init>/0"


def _accepts(method: JavaMethod, arity: int) -> bool:
    if method.arity == arity:
        return True
    return bool(method.params) and method.params[-1][0].endswith("...") and arity >= method.arity - 1


def _strip_type(text: str) -> str:
    previous = None
    while previous != text:
        previous, text = text, _TYPE_ARGUMENTS.sub("", text)
    return re.sub(r"\s+", "", text.replace("[]", "").replace("...", ""))


class LineMap:
    """Line number (1-based) of an offset of one text."""

    def __init__(self, text: str) -> None:
        self._starts = [0] + [found.end() for found in re.finditer("\n", text)]
        self._length = len(text)

    def line(self, offset: int) -> int:
        return bisect_right(self._starts, offset)

    def offset(self, line: int) -> int:
        """Offset of the first character of ``line`` (the end of the text for a line past the last one)."""
        return self._starts[line - 1] if line <= len(self._starts) else self._length


class CodeIndex:
    """Types, methods and fields of every parsed file of one repo, with the lookups a call needs."""

    def __init__(self, files: list[JavaFile]) -> None:
        self.types: dict[str, JavaType] = {}
        self.file_of: dict[str, JavaFile] = {}
        self.methods_of: dict[str, list[JavaMethod]] = {}
        self.fields_of: dict[str, dict[str, tuple[str, str]]] = {}
        self.by_name_arity: dict[tuple[str, int], set[str]] = {}
        for file in files:
            for jtype in file.types:
                if jtype.fqn not in self.types:
                    self.types[jtype.fqn] = jtype
                    self.file_of[jtype.fqn] = file
            for method in file.methods:
                self.methods_of.setdefault(method.type_fqn, []).append(method)
                if not method.is_constructor:
                    self.by_name_arity.setdefault((method.name, method.arity), set()).add(method_id(method))
            for field in file.fields:
                self.fields_of.setdefault(field.type_fqn, {}).setdefault(field.name, (field.field_type, field.type_fqn))
        self._supers: dict[str, list[str]] = {}

    def has_constructor(self, fqn: str) -> bool:
        return any(method.is_constructor for method in self.methods_of.get(fqn, ()))

    def has_implicit_constructor(self, fqn: str) -> bool:
        return self.types[fqn].kind == "class" and not self.has_constructor(fqn)

    def parent_of(self, fqn: str) -> str | None:
        outer = fqn.rsplit(".", 1)[0] if "." in fqn else None
        return outer if outer in self.types else None

    def resolve_type(self, name: str, file: JavaFile, owner: str | None) -> str | None:
        """FQCN of the project type that ``name`` designates in ``file`` (inside type ``owner``), else ``None``."""
        name = _strip_type(name)
        if not name:
            return None
        if "." in name:
            if name in self.types:
                return name
            head, _, rest = name.partition(".")
            outer = self.resolve_type(head, file, owner)
            return outer + "." + rest if outer is not None and outer + "." + rest in self.types else None
        cursor = owner
        while cursor is not None:
            if cursor + "." + name in self.types:
                return cursor + "." + name
            if self.types[cursor].name == name:
                return cursor
            cursor = self.parent_of(cursor)
        for imported in file.imports:
            if not imported.startswith("static ") and not imported.endswith(".*") and imported.endswith("." + name):
                return imported if imported in self.types else None
        prefix = file.package + "." if file.package else ""
        if prefix + name in self.types:
            return prefix + name
        for imported in file.imports:
            if not imported.startswith("static ") and imported.endswith(".*") and imported[:-1] + name in self.types:
                return imported[:-1] + name
        return None

    def supertypes(self, fqn: str) -> list[str]:
        if fqn not in self._supers:
            jtype, file = self.types[fqn], self.file_of[fqn]
            names = ([jtype.extends] if jtype.extends else []) + list(jtype.implements)
            resolved = (self.resolve_type(name, file, self.parent_of(fqn) or fqn) for name in names)
            self._supers[fqn] = [found for found in resolved if found is not None]
        return self._supers[fqn]

    def superclass(self, fqn: str) -> str | None:
        jtype = self.types[fqn]
        if not jtype.extends:
            return None
        return self.resolve_type(jtype.extends, self.file_of[fqn], self.parent_of(fqn) or fqn)

    def find_methods(self, fqn: str, name: str, arity: int, seen: set[str] | None = None) -> list[JavaMethod]:
        """The methods called ``name`` that take ``arity`` arguments in ``fqn``, else in its nearest supertypes."""
        seen = set() if seen is None else seen
        if fqn in seen or fqn not in self.types:
            return []
        seen.add(fqn)
        own = [m for m in self.methods_of.get(fqn, ()) if not m.is_constructor and m.name == name and _accepts(m, arity)]
        if own:
            return own
        for parent in self.supertypes(fqn):
            found = self.find_methods(parent, name, arity, seen)
            if found:
                return found
        return []

    def field_type(self, fqn: str, name: str, seen: set[str] | None = None) -> tuple[str, str] | None:
        """``(declared type text, declaring type)`` of the field ``name`` of ``fqn`` or of a supertype."""
        seen = set() if seen is None else seen
        if fqn in seen or fqn not in self.types:
            return None
        seen.add(fqn)
        found = self.fields_of.get(fqn, {}).get(name)
        if found is not None:
            return found
        for parent in self.supertypes(fqn):
            found = self.field_type(parent, name, seen)
            if found is not None:
                return found
        return None


def _arity(masked: str, open_paren: int, end: int) -> int:
    """Number of arguments of the call whose ``(`` is at ``open_paren`` (0 when the parentheses are unbalanced)."""
    depth = commas = 0
    skip_until = -1
    for token in _ARGUMENT_TOKEN.finditer(masked, open_paren + 1, end):
        at, char = token.start(), token.group()
        if at < skip_until:
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                return commas + 1 if masked[open_paren + 1 : at].strip() else 0
            depth -= 1
        elif char == "<":
            generic = _GENERIC.match(masked, at)
            if generic is not None and (masked[at - 1].isalnum() or masked[at - 1] in "_$"):
                skip_until = generic.end()
        elif char == "," and depth == 0:
            commas += 1
    return 0


def _tier(ids: list[str], confidence: str) -> tuple[tuple[str, ...], str | None]:
    """``ids`` found by a precise rule: one candidate keeps ``confidence``, several are ambiguous."""
    return _fan_out(ids) if len(ids) > 1 else (tuple(ids), confidence)


def _fan_out(ids: list[str]) -> tuple[tuple[str, ...], str | None]:
    if len(ids) > MAX_CANDIDATES:
        return (), None
    return tuple(ids), AMBIGUOUS


class _Body:
    """The facts a call inside one method needs: its owner type, parameters and local declarations."""

    def __init__(
        self, index: CodeIndex, file: JavaFile, masked: str, owner: str, params, start: int, end: int
    ) -> None:
        self.index, self.file, self.owner = index, file, owner
        self.params = {name: type_ for type_, name in params if name}
        self.locals: dict[str, list[tuple[int, str | None]]] = {}
        for found in _LOCAL.finditer(masked, start, end):
            type_ = found.group("type")
            if type_ == "var":
                init = _VAR_INIT.match(masked, found.end())
                type_ = init.group("type") if init is not None else None
            self.locals.setdefault(found.group("name"), []).append((found.start(), type_))

    def declared(self, name: str, pos: int) -> tuple[str | None, str] | None:
        """``(type text or None, type whose file resolves it)`` of the variable ``name`` at ``pos``, else ``None``."""
        for offset, type_ in reversed(self.locals.get(name, [])):
            if offset <= pos:
                return type_, self.owner
        if name in self.params:
            return self.params[name], self.owner
        cursor: str | None = self.owner
        while cursor is not None:
            found = self.index.field_type(cursor, name)
            if found is not None:
                return found
            cursor = self.index.parent_of(cursor)
        return None

    def receiver(self, parts: list[str], pos: int) -> tuple[str, str | None]:
        """``(kind, fqn)``: ``static``/``instance`` of a project type, ``external``, or ``unknown``."""
        index, head = self.index, parts[0]
        rest = parts[1:]
        if head == "this":
            state: tuple[str, str | None] = ("instance", self.owner)
        elif head == "super":
            parent = index.superclass(self.owner)
            state = ("instance", parent) if parent is not None else ("external", None)
        else:
            declared = self.declared(head, pos)
            if declared is not None:
                type_, holder = declared
                fqn = index.resolve_type(type_, index.file_of[holder], holder) if type_ else None
                state = ("instance", fqn) if fqn is not None else ("external" if type_ else "unknown", None)
            else:
                state = ("unknown", None)
                for size in range(len(parts), 0, -1):
                    fqn = index.resolve_type(".".join(parts[:size]), self.file, self.owner)
                    if fqn is not None:
                        state, rest = ("static", fqn), parts[size:]
                        break
                else:
                    if head[0].isupper():
                        return "external", None
        for part in rest:
            kind, fqn = state
            if fqn is None:
                return state
            found = index.field_type(fqn, part)
            if found is None:
                nested = fqn + "." + part
                state = ("static", nested) if nested in index.types else ("unknown", None)
                continue
            text, holder = found
            sub = index.resolve_type(text, index.file_of[holder], holder)
            state = ("instance", sub) if sub is not None else ("external", None)
        return state

    def by_name(self, name: str, arity: int) -> tuple[tuple[str, ...], str | None] | None:
        ids = sorted(self.index.by_name_arity.get((name, arity), ()))
        if not ids:
            return None
        return ((ids[0],), UNIQUE_NAME) if len(ids) == 1 else _fan_out(ids)

    def unqualified(self, name: str, arity: int) -> tuple[tuple[str, ...], str | None] | None:
        cursor: str | None = self.owner
        while cursor is not None:
            found = self.index.find_methods(cursor, name, arity)
            if found:
                return _tier(sorted({method_id(m) for m in found}), DECLARED)
            cursor = self.index.parent_of(cursor)
        for imported in self.file.imports:
            if imported.startswith("static "):
                holder, _, member = imported[len("static "):].rpartition(".")
                if member in (name, "*"):
                    owner = self.index.resolve_type(holder, self.file, None)
                    found = self.index.find_methods(owner, name, arity) if owner else []
                    if found:
                        return _tier(sorted({method_id(m) for m in found}), STRONG)
        return self.by_name(name, arity)

    def call(self, parts: list[str] | None, name: str, arity: int, pos: int):
        if parts is None:
            return self.unqualified(name, arity)
        kind, fqn = self.receiver(parts, pos)
        if kind == "external":
            return None
        if fqn is None:
            return self.by_name(name, arity)
        found = self.index.find_methods(fqn, name, arity)
        if not found:
            return None
        return _tier(sorted({method_id(m) for m in found}), STRONG if kind == "static" else DECLARED)

    def constructor(self, type_text: str, arity: int):
        index = self.index
        fqn = index.resolve_type(type_text, self.file, self.owner)
        if fqn is None or index.types[fqn].kind == "interface":
            return None  # an external type, or an anonymous implementation of an interface
        ids = sorted({
            method_id(m) for m in index.methods_of.get(fqn, ()) if m.is_constructor and _accepts(m, arity)
        })
        if ids:
            return _tier(ids, STRONG)
        if arity == 0 and index.has_implicit_constructor(fqn):
            return (implicit_constructor_id(fqn),), STRONG
        return (), None


def _receiver_of(masked: str, found: re.Match[str], lower: int) -> tuple[bool, list[str] | None]:
    """``(qualified, chain)`` of the call ``found``: the dotted chain before the dot, ``None`` for a complex one.

    ``(False, None)`` is a call that is not an expression (a declaration, ``new``): the caller skips it.
    """
    before = masked[max(lower, found.start() - _WINDOW) : found.start()].rstrip()
    if before.endswith("."):
        chain = _CHAIN_BACK.search(before[:-1].rstrip())
        if chain is None or before[: chain.start()].rstrip().endswith((".", ")", "]")):
            return True, None
        return True, [part.strip() for part in chain.group(1).split(".")]
    if before.endswith("@"):
        return False, None  # an annotation
    word = _WORD_BACK.search(before)
    if word is not None and word.group(1) not in _EXPRESSION_WORDS:
        return False, None
    return False, []


def resolve_calls(
    index: CodeIndex, file: JavaFile, method: JavaMethod, lines: LineMap
) -> list[CallSite]:
    """Every call site of the body of ``method``, resolved or not (a method without body has none)."""
    if method.body is None:
        return []
    return resolve_region(
        index, file, file.masked, method.type_fqn, method_id(method), method.params,
        method.body[0] + 1, method.body[1], lines,
    )


def resolve_region(
    index: CodeIndex, file: JavaFile, masked: str, owner: str, src: str, params, start: int, end: int, lines: LineMap
) -> list[CallSite]:
    """Every call site of ``masked[start:end]``, read as code of type ``owner``, from the node ``src``.

    ``masked`` is the masked text of the file, possibly with the stretches that belong to other nodes blanked.
    """
    body = _Body(index, file, masked, owner, params, start, end)
    sites: list[CallSite] = []

    def add(outcome, offset: int) -> None:
        if outcome is not None:
            dsts, confidence = outcome
            sites.append(CallSite(src, dsts, confidence, lines.line(offset)))

    for found in _NEW.finditer(masked, start, end):
        arity = _arity(masked, found.end() - 1, end)
        add(body.constructor(found.group("type"), arity), found.start())
    for found in _CALL.finditer(masked, start, end):
        name = found.group("name")
        if name in _NOT_CALLS:
            continue
        qualified, chain = _receiver_of(masked, found, start)
        if not qualified and chain is None:
            continue  # a declaration, an annotation, or the constructor of a `new`
        arity = _arity(masked, found.end() - 1, end)
        if qualified and chain is None:  # a receiver that is no plain name: its type is unknown
            add(body.by_name(name, arity), found.start())
        else:
            add(body.call(chain if qualified else None, name, arity, found.start()), found.start())
    return sites
