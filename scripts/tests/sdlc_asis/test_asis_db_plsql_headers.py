"""Plan 04a, Task 7 (fix round 2) - routine headers without ``IS``/``AS`` and ``DECLARE`` blocks in ``db_plsql``.

A header with closed parentheses and no ``IS``/``AS`` is no forward declaration when a ``BEGIN`` or ``END`` comes before its
``;``: the scan of the package body stops there with a ``Problem`` instead of losing the routines after it in silence. The
variables of a ``DECLARE .. BEGIN .. END;`` block in a routine body are declared names of that routine.
"""
from __future__ import annotations

import pytest

from sdlc_asis.db_ddl import DdlFile, parse_ddl
from sdlc_asis.db_plsql import PlsqlResult, parse_plsql
from sdlc_asis.db_sql import Problem

HEADER_PROBLEM = "PL/SQL unit not read: routine header"


def run(*texts: str) -> PlsqlResult:
    files = [DdlFile("r", f"f{i:02d}.sql", text, "code") for i, text in enumerate(texts)]
    return parse_plsql(parse_ddl(files).statements)


def body(*routines: str, name: str = "PKG_T") -> str:
    return f"CREATE OR REPLACE PACKAGE BODY {name} AS\n" + "\n".join(routines) + f"\nEND {name};\n/\n"


def line_of(text: str, marker: str) -> int:
    return text.count("\n", 0, text.index(marker)) + 1


def ids(result: PlsqlResult) -> list[str]:
    return [routine.id for routine in result.routines]


ROUTINE_A = "PROCEDURE A IS\nBEGIN\n  NULL;\nEND A;"
ROUTINE_C = "PROCEDURE C IS\nBEGIN\n  DELETE FROM FATTURE;\nEND C;"
ROUTINE_D = "PROCEDURE D IS\nBEGIN\n  NULL;\nEND D;"


@pytest.mark.parametrize(
    "header",
    [
        "PROCEDURE B (p NUMBER)\nBEGIN\n  DELETE FROM ORDINI;\nEND B;",
        "PROCEDURE B\nBEGIN\n  log_it(1);\nEND B;",
        "PROCEDURE B (p NUMBER)\nBEGIN\n  NULL;\n  log_it(1);\nEND B;",
        "FUNCTION B (p NUMBER) RETURN NUMBER\nBEGIN\n  RETURN p;\nEND B;",
        "PROCEDURE B (p NUMBER)\nEND B;",
    ],
)
def test_a_header_without_is_is_a_problem_and_stops_the_scan_instead_of_losing_the_routines_after_it(header: str) -> None:
    src = body(ROUTINE_A, header, ROUTINE_C, ROUTINE_D)
    result = run(src)
    assert ids(result) == ["M:PKG_T.A"]
    assert [problem for _, problem in result.problems] == [Problem(line_of(src, header.split("\n")[0]), HEADER_PROBLEM)]


def test_a_stand_alone_routine_header_without_is_is_a_problem() -> None:
    src = "CREATE OR REPLACE PROCEDURE B (p NUMBER)\nBEGIN\n  DELETE FROM ORDINI;\nEND B;\n/\n"
    result = run(src)
    assert result.routines == []
    assert [problem for _, problem in result.problems] == [Problem(1, HEADER_PROBLEM)]


def test_forward_declarations_are_still_accepted_and_change_neither_the_routines_nor_the_calls() -> None:
    with_forward = body(
        "PROCEDURE FWD (p NUMBER);\nFUNCTION FWDF (x NUMBER) RETURN NUMBER;",
        "PROCEDURE FWD (p NUMBER) IS\nBEGIN\n  UPDATE ORDINI SET STATO = 'X';\nEND FWD;",
        "FUNCTION FWDF (x NUMBER) RETURN NUMBER IS\nBEGIN\n  FWD(x);\n  RETURN x;\nEND FWDF;",
        "PROCEDURE A IS\nBEGIN\n  FWD(1);\n  FWDF(2);\nEND A;",
        ROUTINE_C,
    )
    result = run(with_forward)
    assert ids(result) == ["M:PKG_T.FWD", "M:PKG_T.FWDF", "M:PKG_T.A", "M:PKG_T.C"]
    assert result.problems == []
    assert [(c.src, c.dst) for c in result.calls] == [
        ("M:PKG_T.FWDF", "M:PKG_T.FWD"),
        ("M:PKG_T.A", "M:PKG_T.FWD"),
        ("M:PKG_T.A", "M:PKG_T.FWDF"),
    ]
    assert [(a.routine_id, a.table) for a in result.accesses] == [("M:PKG_T.FWD", "ORDINI"), ("M:PKG_T.C", "FATTURE")]


def test_a_forward_declaration_in_front_of_a_header_without_is_does_not_hide_the_problem() -> None:
    src = body(
        "PROCEDURE FWD (p NUMBER);",
        ROUTINE_A,
        "PROCEDURE B (p NUMBER)\nBEGIN\n  NULL;\nEND B;",
        ROUTINE_C,
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.A"]
    assert [problem for _, problem in result.problems] == [Problem(line_of(src, "PROCEDURE B"), HEADER_PROBLEM)]


def test_the_variables_of_a_declare_block_in_a_routine_body_are_declared_names() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  DECLARE\n    blk_var T_OBJ;\n  BEGIN\n    blk_var.method(1);\n    blk_var.method2;\n  END;\n"
        "  other.run(2);\nEND A;",
        ROUTINE_C,
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.A", "M:PKG_T.C"]
    assert result.problems == []
    assert result.calls == []
    assert result.unresolved == [("M:PKG_T.A", "M:OTHER.RUN", line_of(src, "other.run"))]  # only the real package


def test_a_declare_block_does_not_end_the_routine_and_its_nested_subprogram_is_read() -> None:
    src = body(
        "PROCEDURE A IS\nBEGIN\n  DECLARE\n    cnt NUMBER;\n    PROCEDURE INNER IS\n    BEGIN\n      NULL;\n    END INNER;\n  BEGIN\n"
        "    INNER;\n    UPDATE ORDINI SET STATO = 'X';\n  END;\n  DELETE FROM CLIENTI;\nEND A;",
        ROUTINE_C,
    )
    result = run(src)
    assert ids(result) == ["M:PKG_T.A", "M:PKG_T.C"]
    assert result.problems == []
    assert [(a.routine_id, a.table) for a in result.accesses] == [
        ("M:PKG_T.A", "ORDINI"), ("M:PKG_T.A", "CLIENTI"), ("M:PKG_T.C", "FATTURE"),
    ]
