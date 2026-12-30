"""SQL inside Java string literals: the tables a statement reads and writes, the stored routines it calls.

``string_groups`` finds the literals of a stretch of Java source (a run of literals joined with ``+`` is one
statement); ``sql_uses`` reads one statement. Both are regular-expression engines (DP17) tuned for recall:

* ``FROM`` / ``JOIN`` are reads, but only in a text that holds ``SELECT`` (so prose such as ``"read from STDIN"``
  gives nothing); ``INSERT INTO``, ``UPDATE .. SET``, ``DELETE FROM`` and ``MERGE INTO`` are writes. Keywords
  and table names may be in any case; the table name is upper-cased and loses its schema prefix, and SQL words
  (``_NOT_TABLES``: ``DUAL``, ``SELECT``, ``WHERE``, ``VALUES``, ...) are never tables.
* ``{call [PKG.]ROUTINE(..)}``, ``{? = call ..}`` and ``BEGIN ? := [PKG.]ROUTINE(..)`` name a stored routine
  (upper-cased): ``M:PKG.ROUTINE`` or, outside a package, ``M:ROUTINE`` (R48).
* Literals of one statement are joined when ADJACENT: by ``+`` (also through plain operands: ``"a" + x + "b"``), by
  ``.append(..)`` / ``.concat(..)`` chains, by consecutive ``sb.append(..);`` statements and by ``s += ..`` /
  ``s = s + ..`` (the last three only when the statements name the same variable: ``sb.append(..); log.append(..)``
  is two statements). A statement spread over unrelated code is not rebuilt.

``sql_verbs`` (phase 2) adds the verb to the tables ``sql_uses`` finds: it is built on top of it and changes none of its
patterns or stop-words, so the phase-3 graph (which knows only reads and writes) is untouched.
"""
from __future__ import annotations

import re

_IDENT = r"[A-Za-z_][\w$#]*"
_TABLE = r"[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)?"
# SQL words (and a few English ones that follow `from`/`into` in prose) that are never a table name.
_NOT_TABLES = frozenset(
    "DUAL TABLE UNNEST LATERAL SELECT ONLY SET VALUES WHERE FROM JOIN ON AND OR NOT NULL AS IN EXISTS UNION ALL "
    "DISTINCT INTO BY GROUP ORDER HAVING USING WHEN THEN ELSE END CASE WITH LIKE BETWEEN IS LEFT RIGHT INNER OUTER "
    "CROSS FULL NATURAL DEFAULT CURRENT SYSDATE ROWNUM THE A AN THIS THAT IT".split()
)
_NOT_ROUTINES = frozenset(
    "IF FOR WHILE LOOP SELECT INSERT UPDATE DELETE MERGE DECLARE NULL RETURN CASE EXECUTE RAISE OPEN FETCH CLOSE "
    "COMMIT ROLLBACK EXIT".split()
)

_WRITE = re.compile(
    rf"(?<![\w$])(?i:DELETE\s+FROM|MERGE\s+INTO)\s+(?:(?i:ONLY)\s+)?(?P<t>{_TABLE})(?![\w$#.])"
)
_INSERT = re.compile(  # what follows the table must look like SQL, so that prose ("insert into the list") is not read
    rf"(?<![\w$])(?i:INSERT\s+(?:INTO|OVERWRITE))\s+(?:(?i:ONLY)\s+)?(?P<t>{_TABLE})(?![\w$#.])"
    r"(?=\s*(?:\(|;|\Z)|\s+(?i:VALUES|SELECT|DEFAULT|SET|PARTITION)\b)"
)
_UPDATE = re.compile(
    rf"(?<![\w$])(?i:UPDATE)\s+(?:(?i:ONLY)\s+)?(?P<t>{_TABLE})(?![\w$#.])(?=\s+(?:[\w$#]+\s+)?(?i:SET)\b)"
)
_USING = re.compile(rf"(?<![\w$])(?i:USING)\s+(?P<t>{_TABLE})(?![\w$#.(])")
_FROM = re.compile(r"(?<![\w$])(?i:FROM)\s+")
_FROM_STOP = re.compile(
    r"(?<![\w$])(?i:WHERE|GROUP|ORDER|HAVING|UNION|CONNECT|START|FETCH|LIMIT|FOR|MINUS|INTERSECT|SET|ON|USING|JOIN|"
    r"LEFT|RIGHT|INNER|OUTER|CROSS|FULL|NATURAL|INSERT|UPDATE|DELETE|MERGE)(?![\w$])|[;)]"
)
_FROM_ITEM = re.compile(rf"\s*(?P<t>{_TABLE})(?![\w$#.]|\s*\()")
_BEFORE_FROM = re.compile(r"(?<![\w$])(?i:YEAR|MONTH|DAY|HOUR|MINUTE|SECOND|BOTH|LEADING|TRAILING)\s+\Z")
_JOIN = re.compile(rf"(?<![\w$])(?i:JOIN)\s+(?P<t>{_TABLE})(?![\w$#.]|\s*\()")
_SELECT = re.compile(r"(?<![\w$])(?i:SELECT)(?![\w$])")
_CALL = re.compile(
    rf"\{{\s*(?:\?\s*=\s*)?(?i:call)\s+(?P<r>{_IDENT}(?:\s*\.\s*{_IDENT})?)\s*(?:\(|\}})"
)
_BEGIN = re.compile(rf"(?<![\w$])(?i:BEGIN)\s+(?:\?\s*:=\s*)?(?P<r>{_IDENT}(?:\.{_IDENT})?)\s*\(")

_TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|\"\"\"(?P<block>.*?)\"\"\"|"(?P<str>(?:[^"\\\n]|\\.)*)"|'(?:[^'\\\n]|\\.)*'""", re.DOTALL
)
_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_ESCAPED_SPACE = {"n": " ", "t": " ", "r": " "}
_WHITESPACE = re.compile(r"\s+")
_OPERAND = r"[\w$.]+(?:\(\s*\))?\s*"
_APPEND = r"\.\s*(?:append|concat)\s*\("
_JOINER = re.compile(  # what may stand between two literals of ONE statement (comments are blank in ``masked``)
    rf"\s*(?:\+\s*(?:{_OPERAND}\+\s*)*"
    r"|\.\s*concat\s*\(\s*"
    rf"|\)\s*{_APPEND}\s*(?:{_OPERAND}\)\s*{_APPEND}\s*)*"
    # the three forms that cross a `;` name their receiver: it must be the one of the first literal of the group
    rf"|\)\s*;\s*(?P<appended>[\w$.]+)\s*{_APPEND}\s*"
    r"|;\s*(?P<extended>[\w$.]+)\s*\+=\s*"
    r"|;\s*(?P<assigned>[\w$.]+)\s*=\s*(?P=assigned)\s*\+\s*)"
)
# What stands before the first literal of a group: `sb.append(`, `q = `, `q += `, `q = prefix + ` or
# `sb = new StringBuilder(`. Its group `r` is the receiver the later statements must name to extend the group.
_RECEIVER_BEFORE = re.compile(
    r"(?<![\w$.])(?P<r>[\w$.]+)\s*(?:(?:\.\s*(?:append|concat)\s*\(|\+?=)\s*(?:[\w$.]+\s*\+\s*)?"
    r"|=\s*new\s+String(?:Builder|Buffer)\s*\(\s*)\Z"
)
_RECEIVER_WINDOW = 120


def _unescape(value: str) -> str:
    return _ESCAPE.sub(lambda found: _ESCAPED_SPACE.get(found.group(1), found.group(1)), value)


def _same_receiver(masked: str, start: int, first_literal: int, joiner: re.Match[str]) -> bool:
    """Whether the ``joiner`` that crosses a ``;`` names the receiver of the group that begins at ``first_literal``.

    A joiner with no ``;`` is one expression, so it always joins. With one, ``sb.append("a"); log.append("b")`` is
    two statements that happen to be adjacent, and only ``sb.append("a"); sb.append("b")`` is one: the receiver is
    the identifier before the first literal of the group (``sb.append(``, ``q =``, ``q +=``, ``new StringBuilder(``).
    A group whose first literal has no such receiver (an argument of another call) is not extended across a ``;``.
    """
    named = joiner.group("appended") or joiner.group("extended") or joiner.group("assigned")
    if named is None:
        return True
    before = _RECEIVER_BEFORE.search(masked, max(start, first_literal - _RECEIVER_WINDOW), first_literal)
    return before is not None and before.group("r") == named


def string_groups(text: str, masked: str, start: int, end: int) -> list[tuple[int, str]]:
    """``(offset of the first literal, joined value)`` of each run of string literals of ``text[start:end]``.

    ``start`` must be a code position (a method's opening brace). Literals separated only by ``+`` (and
    blanks or comments, which ``masked`` blanks) are one value; any other expression between two literals
    splits them. Comments and character literals are skipped. Across a ``;`` literals join only when the
    statements name the same receiver (``sb.append(..); sb.append(..)``, ``q = ..; q += ..``).
    """
    groups: list[tuple[int, str]] = []
    last_end = -1
    for found in _TOKEN.finditer(text, start, end):
        value = found.group("block") if found.group("block") is not None else found.group("str")
        if value is None:
            continue
        value = _unescape(value)
        joiner = _JOINER.fullmatch(masked, last_end, found.start()) if groups else None
        if joiner is not None and _same_receiver(masked, start, groups[-1][0], joiner):
            offset, joined = groups[-1]
            groups[-1] = (offset, joined + " " + value)  # a blank, so that two words never run together
        else:
            groups.append((found.start(), value))
        last_end = found.end()
    return groups


def _bare(name: str) -> str | None:
    """The table name without schema; ``None`` for a name that is no table."""
    table = name.rsplit(".", 1)[-1].upper()
    return None if table in _NOT_TABLES else table


def sql_uses(statement: str) -> tuple[list[str], list[str], list[str]]:
    """``(tables read, tables written, routines called)`` of one statement, each once, in order of appearance."""
    text = _WHITESPACE.sub(" ", statement)
    writes: dict[str, None] = {}
    write_starts: set[int] = set()
    for pattern in (_WRITE, _INSERT, _UPDATE):
        for found in pattern.finditer(text):
            table = _bare(found.group("t"))
            write_starts.add(found.start("t"))
            if table is not None:
                writes[table] = None
    reads: dict[str, None] = {}
    if _SELECT.search(text) is not None:
        for found in _FROM.finditer(text):
            if _BEFORE_FROM.search(text, 0, found.start()) is not None:
                continue
            stop = _FROM_STOP.search(text, found.end())
            clause = text[found.end() : stop.start() if stop else len(text)]
            offset = 0
            for item in clause.split(","):
                match = _FROM_ITEM.match(item)
                if match is not None and found.end() + offset + match.start("t") not in write_starts:
                    table = _bare(match.group("t"))
                    if table is not None:
                        reads[table] = None
                offset += len(item) + 1
        for found in _JOIN.finditer(text):
            table = _bare(found.group("t"))
            if table is not None:
                reads[table] = None
    for found in _USING.finditer(text):  # MERGE INTO t USING s
        table = _bare(found.group("t"))
        if table is not None and "MERGE" in text.upper():
            reads[table] = None
    routines: dict[str, None] = {}
    for pattern in (_CALL, _BEGIN):
        for found in pattern.finditer(text):
            routine = _WHITESPACE.sub("", found.group("r")).upper()
            if routine not in _NOT_ROUTINES:
                routines[routine] = None
    return list(reads), list(writes), list(routines)


def sql_verbs(statement: str) -> dict[str, frozenset[str]]:
    """The tables of one statement with what is done to them: a subset of ``C`` (insert), ``R`` (read), ``U`` (update),
    ``D`` (delete), in order of appearance (the tables read first, then the ones only written).

    The tables with ``R`` are the reads of :func:`sql_uses` (a ``MERGE .. USING t`` table is already one) and the tables
    with ``C``, ``U`` or ``D`` are exactly its writes; a second pass with the write patterns only decides the verb:
    ``INSERT`` is ``C``, ``UPDATE`` is ``U``, ``DELETE FROM`` is ``D`` and ``MERGE INTO`` is ``C`` and ``U``. A table that
    is both read and written has both (``UPDATE t SET x = (SELECT MAX(x) FROM t)`` is ``R`` and ``U``).
    """
    reads, writes, _ = sql_uses(statement)
    verbs: dict[str, set[str]] = {table: {"R"} for table in reads}
    written = set(writes)
    text = _WHITESPACE.sub(" ", statement)
    for pattern, letters in ((_INSERT, "C"), (_UPDATE, "U"), (_WRITE, None)):
        for found in pattern.finditer(text):
            table = _bare(found.group("t"))
            if table is None or table not in written:
                continue
            if letters is not None:
                kind = letters
            elif found.group().split(None, 1)[0].upper() == "DELETE":
                kind = "D"
            else:
                kind = "CU"  # MERGE INTO
            verbs.setdefault(table, set()).update(kind)
    return {table: frozenset(letters) for table, letters in verbs.items()}
