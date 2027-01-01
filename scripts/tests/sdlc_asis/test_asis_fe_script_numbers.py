"""Task 10 (plan 04b, N1) - which numeric literals of a script are a ``Constant`` (``sdlc_asis.fe_script``).

A constant is a limit of a form that a document can hold: an integer (decimal or hexadecimal) of at most 64 bits and a
float whose absolute value is below 2**64. A bigger number is not a constant and is not an error: it is left out. The
huge hexadecimal that used to break ``frontend-extract`` through ``json`` is also tried on the documents, in
``test_asis_fe_outputs.py``.
"""
from __future__ import annotations

from sdlc_asis.fe_script import read_script


def _constants(text: str) -> list[tuple[str, int | float | str]]:
    return [(constant.name, constant.value) for constant in read_script(text).constants]


def test_a_number_with_too_many_digits_is_not_a_constant_and_not_an_error():
    script = read_script("var HUGE = " + "9" * 5000 + ";\nvar OK = 12;\nvar SMALL = 0x" + "f" * 5000 + ";\n")
    assert [constant.name for constant in script.constants] == ["OK"]


def test_an_integer_over_64_bits_is_not_a_constant_in_either_base():
    """The cap is on the value (``bit_length() > 64``), not on the digits: 2**64-1 stays, 2**64 goes, in every base."""
    found = _constants(
        "var TOP = 18446744073709551615;\nvar OVER = 18446744073709551616;\n"
        "var HTOP = 0xFFFFFFFFFFFFFFFF;\nvar HOVER = 0x10000000000000000;\n"
        "var NEG = -18446744073709551616;\nvar NEGOK = -0xFFFFFFFFFFFFFFFF;\n"
    )
    assert found == [("TOP", 2**64 - 1), ("HTOP", 2**64 - 1), ("NEGOK", -(2**64 - 1))]


def test_a_float_of_2_to_the_64_or_more_is_not_a_constant():
    """The same cap for a number with a point or an exponent: below 2**64 stays, from 2**64 up goes, in either sign."""
    found = _constants(
        "var OK = 1.5e19;\nvar SMALL = 0.25;\nvar NEGOK = -1.8e19;\n"
        "var EDGE = 18446744073709551616.0;\nvar BIG = 1.5e300;\nvar NEGBIG = -2e30;\nvar INF = 1e999;\n"
    )
    assert found == [("OK", 1.5e19), ("SMALL", 0.25), ("NEGOK", -1.8e19)]
