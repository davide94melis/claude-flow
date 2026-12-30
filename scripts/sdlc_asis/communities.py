"""Community detection for the phase-6 capability map: integer-gain Louvain, three levels, stable ids (plan 04d).

Everything here is a pure function of its arguments, in integer arithmetic only (no float, no ``Fraction``),
so the same graph gives the same groups on every machine.

- **Louvain with integer gains** (DP04d-3). Nodes are visited in id order. The gain of moving node ``i`` into
  community ``C`` is ``links(i, C) * 2m - k_i * tot(C)``: the exact form of the modularity change multiplied by
  ``2 m^2``. On a tie ``i`` stays where it is; among different communities the one opened by the node with the
  lowest index wins (at the start of a pass the nodes are in key order). A pass aggregates the communities into nodes and starts again; the
  algorithm stops when a pass does not reduce the number of nodes. More than ``MAX_SWEEPS`` sweeps inside one
  pass raise ``RuntimeError``: a defect becomes a visible error, never an endless loop.
- **Three levels** (DP04d-4). With the passes ``P1..Pk``: ``L3 = P1``, ``L2 = P2`` when ``k >= 3`` else ``P1``,
  ``L1 = Pk``. L1 is the widest level.
- **Stable ids** (DP04d-5). An id of the previous map goes to the new community that holds *more than half* of
  its units; the remaining communities get fresh numbers above the highest number ever *used* at that level,
  so an id that a claim cites is never reused. Format ``CAP-L<n>-NN``, at least two digits.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

Weights = dict[tuple[str, str], int]
Partition = dict[str, str]

MAX_SWEEPS = 1000
CAP_ID_RE = re.compile(r"CAP-L([1-3])-([0-9]{2,})")


def _validate(weights: Weights) -> None:
    for pair, weight in weights.items():
        ok = (
            isinstance(pair, tuple) and len(pair) == 2
            and isinstance(pair[0], str) and isinstance(pair[1], str)
            and pair[0] < pair[1]
            and isinstance(weight, int) and not isinstance(weight, bool) and weight > 0
        )
        if not ok:
            raise ValueError(
                f"invalid weight for pair {pair!r}: expected an ordered pair (a < b), "
                f"no self loop, and a positive integer weight, got {weight!r}"
            )


def _local_moving(w: list[dict[int, int]], self_w: list[int]) -> list[int]:
    """One local-moving pass over nodes 0..n-1; returns the community index of each node."""
    n = len(w)
    k = [sum(x for j, x in w[i].items() if j != i) + 2 * self_w[i] for i in range(n)]
    two_m = sum(k)
    comm = list(range(n))
    tot = k[:]
    sweeps = MAX_SWEEPS  # read at call time, so a test can lower it
    for _sweep in range(1, sweeps + 1):
        moved = False
        for i in range(n):
            c0 = comm[i]
            tot[c0] -= k[i]
            links: dict[int, int] = {}
            for j, x in w[i].items():
                if j != i:
                    links[comm[j]] = links.get(comm[j], 0) + x
            best, best_gain = c0, links.get(c0, 0) * two_m - k[i] * tot[c0]
            for c in sorted(links):
                gain = links[c] * two_m - k[i] * tot[c]
                if gain > best_gain:
                    best, best_gain = c, gain
            comm[i] = best
            tot[best] += k[i]
            moved |= best != c0
        if not moved:
            return comm
    raise RuntimeError(f"no convergence after {sweeps} sweeps")


def louvain_passes(weights: Weights) -> list[Partition]:
    """The partitions ``P1..Pk`` of the units in ``weights``, one per pass that reduced the number of nodes."""
    _validate(weights)
    if not weights:
        return []
    names = sorted({u for pair in weights for u in pair})
    index = {u: i for i, u in enumerate(names)}
    w: list[dict[int, int]] = [{} for _ in names]
    for (a, b), x in weights.items():
        i, j = index[a], index[b]
        w[i][j] = w[i].get(j, 0) + x
        w[j][i] = w[j].get(i, 0) + x
    self_w = [0] * len(names)
    # node -> the original units it stands for; nodes are kept in key order (key = smallest unit)
    members: list[list[str]] = [[u] for u in names]
    passes: list[Partition] = []
    while True:
        comm = _local_moving(w, self_w)
        groups: dict[int, list[int]] = {}
        for node, c in enumerate(comm):
            groups.setdefault(c, []).append(node)
        if len(groups) == len(w):
            return passes
        # nodes are in key order, so the smallest node index of a group holds its smallest unit
        ordered = sorted(groups.values(), key=lambda g: g[0])
        new_members = [sorted(u for node in g for u in members[node]) for g in ordered]
        passes.append({u: m[0] for m in new_members for u in m})
        new_of = {node: n for n, g in enumerate(ordered) for node in g}
        new_w: list[dict[int, int]] = [{} for _ in ordered]
        new_self = [sum(self_w[node] for node in g) for g in ordered]
        for i in range(len(w)):
            for j, x in w[i].items():
                if j == i:
                    continue
                a, b = new_of[i], new_of[j]
                if a == b:
                    if i < j:
                        new_self[a] += x
                else:
                    new_w[a][b] = new_w[a].get(b, 0) + x
        w, self_w, members = new_w, new_self, new_members


def three_levels(passes: list[Partition]) -> tuple[Partition, Partition, Partition]:
    """``(L1, L2, L3)`` from the passes (DP04d-4)."""
    if not passes:
        raise ValueError("no passes: nothing to take levels from")
    l3 = passes[0]
    l2 = passes[1] if len(passes) >= 3 else passes[0]
    l1 = passes[-1]
    return l1, l2, l3


def communities_of(partition: Partition) -> dict[str, frozenset[str]]:
    """Community key -> its units."""
    groups: dict[str, set[str]] = {}
    for unit, key in partition.items():
        groups.setdefault(key, set()).add(unit)
    return {key: frozenset(units) for key, units in groups.items()}


def cap_id(level: int, number: int) -> str:
    """The id ``CAP-L<level>-NN`` (at least two digits)."""
    return f"CAP-L{level}-{number:02d}"


def parse_cap_id(text: str) -> tuple[int, int] | None:
    """``(level, number)`` of a capability id, ``None`` when ``text`` is not one."""
    m = CAP_ID_RE.fullmatch(text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def cap_key(cap: str) -> tuple[int, int, str]:
    """Sort key of a capability id: level, then number as a number (``CAP-L3-99`` before ``CAP-L3-100``)."""
    parsed = parse_cap_id(cap)
    return (parsed[0], parsed[1], cap) if parsed else (9, 0, cap)


def assign_ids(
    level: int,
    communities: Iterable[frozenset[str]],
    previous: Mapping[str, frozenset[str]],
    used: Iterable[str],
) -> dict[str, frozenset[str]]:
    """Stable ids for the communities of one level (DP04d-5)."""
    comms = list(communities)
    numbers: set[int] = set()
    for text in [*used, *previous]:
        parsed = parse_cap_id(text)
        if parsed and parsed[0] == level:
            numbers.add(parsed[1])
    old = sorted(
        (parsed[1], text)
        for text in previous
        if (parsed := parse_cap_id(text)) and parsed[0] == level
    )
    # new community index -> [(overlap, number, old id)] of the old ids that point at it
    claims: dict[int, list[tuple[int, int, str]]] = {}
    for number, old_id in old:
        units = previous[old_id]
        for idx, comm in enumerate(comms):
            overlap = len(units & comm)
            if 2 * overlap > len(units):
                claims.setdefault(idx, []).append((overlap, number, old_id))
                break
    result: dict[str, frozenset[str]] = {}
    taken: set[int] = set()
    for idx, options in claims.items():
        _overlap, _number, old_id = min(options, key=lambda o: (-o[0], o[1]))
        result[old_id] = comms[idx]
        taken.add(idx)
    rest = sorted(
        (i for i in range(len(comms)) if i not in taken),
        key=lambda i: (-len(comms[i]), min(comms[i])),
    )
    nxt = max(numbers, default=0)
    for i in rest:
        nxt += 1
        result[cap_id(level, nxt)] = comms[i]
    return dict(sorted(result.items()))
