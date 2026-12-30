"""Task 2 (plan 04d) - integer-gain Louvain, three levels, stable capability ids.

Everything in ``communities.py`` is pure: the tests build weights and partitions in memory.
"""
from __future__ import annotations

import pytest

from sdlc_asis import communities
from sdlc_asis.communities import (
    CAP_ID_RE,
    MAX_SWEEPS,
    assign_ids,
    cap_id,
    communities_of,
    louvain_passes,
    parse_cap_id,
    three_levels,
)

TRIANGLES = {
    ("a", "b"): 10, ("a", "c"): 10, ("b", "c"): 10,
    ("d", "e"): 10, ("d", "f"): 10, ("e", "f"): 10,
    ("c", "d"): 2,
}


def test_two_triangles_bridged_by_a_weak_edge_are_two_communities():
    assert louvain_passes(dict(TRIANGLES)) == [
        {"a": "a", "b": "a", "c": "a", "d": "d", "e": "d", "f": "d"}
    ]


def test_a_single_edge_is_one_community():
    assert louvain_passes({("a", "b"): 9}) == [{"a": "a", "b": "a"}]


def test_no_edge_no_partition():
    assert louvain_passes({}) == []


def test_result_does_not_depend_on_input_order():
    forward = dict(TRIANGLES)
    backward = dict(reversed(list(TRIANGLES.items())))
    assert louvain_passes(forward) == louvain_passes(backward)


def _ring_weights():
    w = {}
    for i in range(40):
        j = (7 * i + 3) % 40
        assert i != j
        pair = (f"u{min(i, j):02d}", f"u{max(i, j):02d}")
        w[pair] = w.get(pair, 0) + 1 + 4 * (i % 3)
    return w


def test_each_pass_is_coarser_and_keys_are_the_smallest_unit():
    w = _ring_weights()
    assert len(w) == 36
    passes = louvain_passes(w)
    assert passes
    units = {u for pair in w for u in pair}
    for part in passes:
        assert set(part) == units
        for key, members in communities_of(part).items():
            assert key == min(members)
    for finer, coarser in zip(passes, passes[1:]):
        fine = communities_of(finer)
        coarse = communities_of(coarser)
        assert len(coarse) < len(fine)
        for members in fine.values():
            assert len({coarser[u] for u in members}) == 1


@pytest.mark.parametrize("bad", [
    {("b", "a"): 1},
    {("a", "a"): 1},
    {("a", "b"): 0},
    {("a", "b"): -3},
    {("a", "b"): 1.5},
    {("a", "b"): True},
])
def test_weights_must_be_positive_integers_on_ordered_pairs(bad):
    with pytest.raises(ValueError) as err:
        louvain_passes(bad)
    assert str(next(iter(bad))) in str(err.value)


def test_a_large_graph_converges():
    w = {}
    for i in range(2000):
        j = (31 * i + 17) % 2000
        if i == j:
            continue
        pair = (f"u{min(i, j):04d}", f"u{max(i, j):04d}")
        w[pair] = w.get(pair, 0) + 1
    passes = louvain_passes(w)
    units = {u for pair in w for u in pair}
    assert passes
    assert set(passes[0]) == units


def test_the_sweep_cap_raises_instead_of_looping(monkeypatch):
    monkeypatch.setattr(communities, "MAX_SWEEPS", 1)
    with pytest.raises(RuntimeError, match="sweeps"):
        louvain_passes(dict(TRIANGLES))


def test_max_sweeps_default():
    assert MAX_SWEEPS == 1000


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_three_levels_takes_l3_first_l1_last(k):
    passes = [{"a": f"p{n}"} for n in range(1, k + 1)]
    l1, l2, l3 = three_levels(passes)
    assert l3 is passes[0]
    assert l2 is (passes[1] if k >= 3 else passes[0])
    assert l1 is passes[-1]


def test_three_levels_of_nothing_is_an_error():
    with pytest.raises(ValueError):
        three_levels([])


def test_communities_of_groups_units_by_key():
    assert communities_of({"a": "a", "b": "a", "c": "c"}) == {
        "a": frozenset("ab"), "c": frozenset("c"),
    }


def test_assign_ids_first_run_orders_by_size_then_smallest_unit():
    got = assign_ids(3, [frozenset("a"), frozenset("bcd"), frozenset("ef")], {}, [])
    assert got == {
        "CAP-L3-01": frozenset("bcd"),
        "CAP-L3-02": frozenset("ef"),
        "CAP-L3-03": frozenset("a"),
    }


def test_assign_ids_inherits_by_majority():
    prev = {"CAP-L3-01": frozenset("abc"), "CAP-L3-02": frozenset("de")}
    got = assign_ids(3, [frozenset("abx"), frozenset("cde")], prev, [])
    assert got == {"CAP-L3-01": frozenset("abx"), "CAP-L3-02": frozenset("cde")}


def test_assign_ids_two_old_ids_on_one_community_keeps_the_larger_overlap():
    prev = {"CAP-L3-01": frozenset("ab"), "CAP-L3-02": frozenset("cde")}
    got = assign_ids(3, [frozenset("abcde")], prev, [])
    assert got == {"CAP-L3-02": frozenset("abcde")}


def test_assign_ids_minority_overlap_does_not_inherit():
    prev = {"CAP-L3-01": frozenset("abcd")}
    got = assign_ids(3, [frozenset("ab"), frozenset("c"), frozenset("d")], prev, [])
    assert got == {
        "CAP-L3-02": frozenset("ab"),
        "CAP-L3-03": frozenset("c"),
        "CAP-L3-04": frozenset("d"),
    }


def test_assign_ids_never_reuses_a_used_number():
    used = [f"CAP-L3-{n:02d}" for n in range(1, 8)]
    got = assign_ids(3, [frozenset("ab")], {}, used)
    assert got == {"CAP-L3-08": frozenset("ab")}


def test_assign_ids_counts_previous_keys_as_used():
    prev = {"CAP-L2-04": frozenset("xyz")}
    got = assign_ids(2, [frozenset("ab")], prev, [])
    assert got == {"CAP-L2-05": frozenset("ab")}


def test_cap_id_formats_and_parses():
    assert cap_id(1, 7) == "CAP-L1-07"
    assert cap_id(3, 123) == "CAP-L3-123"
    assert parse_cap_id("CAP-L2-05") == (2, 5)
    assert parse_cap_id("CAP-L4-01") is None
    assert parse_cap_id("CAP-L2-05x") is None
    assert parse_cap_id("CAP-L2-5") is None
    assert CAP_ID_RE.fullmatch("CAP-L1-01")


def test_cap_key_orders_numbers_as_numbers():
    from sdlc_asis.communities import cap_key

    ids = ["CAP-L3-100", "CAP-L3-99", "CAP-L2-01", "CAP-L1-02", "odd"]
    assert sorted(ids, key=cap_key) == ["CAP-L1-02", "CAP-L2-01", "CAP-L3-99", "CAP-L3-100", "odd"]
