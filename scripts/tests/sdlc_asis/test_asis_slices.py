"""Task 7 (plan 02) - per-slice metrics, ranking A and B, churn verdicts, cost estimate.

Everything in ``slices.py`` is pure: the tests build rows, edges and claims in memory. The only I/O is
the read of an interview transcript (``session_contamination``), done on ``tmp_path``.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest

from sdlc_asis.graph import Edge, evidence_ref, file_node_id
from sdlc_asis.schemas import validate_document
from sdlc_asis.slices import (
    METRICS_HEADER,
    AGENT_CONTEXT_TOKENS,
    AGENTS_PER_SLICE,
    OUTPUT_RATIO,
    PASSES,
    Criticality,
    Estimate,
    Ranked,
    SliceMetrics,
    delta_ranks,
    estimate_cost,
    hot_spots,
    metrics_line_of,
    metrics_path,
    metrics_tsv,
    midrank_percentiles,
    ranking_a,
    ranking_b,
    scope_intersects,
    tokens_with_agent_context,
    session_contamination,
    slice_criticality,
    slice_metrics,
    verdict_proposals,
)
from sdlc_asis.spans import span_sha256_of_text

REPO = "of-legacy"
SESSION = "2026-11-20-architetto-neri"
ORDINI = "it.demo.of.ordini"
FATTURAZIONE = "it.demo.of.fatturazione"
STAR_FRONT_MATTER = '---\ncontaminated: ["*"]\n---\n'


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------


def _row(repo: str, path: str, module: str, *, role: str = "code", loc: int | None = 10, cx: int | None = 1) -> dict:
    return {
        "repo": repo, "path": path, "module": module, "language": "java", "role": role, "content": "text",
        "blob_sha": "0" * 40, "loc": loc, "complexity": cx, "churn_90d": 0,
    }


def _import(src: tuple[str, str], dst: tuple[str, str], rel: str = "IMPORTS") -> Edge:
    return Edge(file_node_id(*src), file_node_id(*dst), rel, "1.0", evidence_ref(src[0], src[1], 1))


def _sm(
    module: str, *, repo: str = REPO, churn: int = 0, cx: int = 0, coupling: int = 0, purchasable: bool = True,
) -> SliceMetrics:
    return SliceMetrics(
        slice_id=f"{repo}:{module}", repo=repo, module=module, files=1, loc=10, complexity=cx, churn_90d=churn,
        fan_in=0, fan_out=coupling, coupling=coupling, purchasable=purchasable,
    )


def _claim(
    claim_id: str, modules: list[str], level: int, *, status: str = "declared", session: str | None = SESSION,
    scope: dict | None = None,
) -> dict:
    declared_by = (
        {"kind": "person", "role": "solution-architect", "name": "Neri", "date": "2026-11-20", "session": session}
        if session is not None
        else {"kind": "none", "reason": "no-interlocutor"}
    )
    return {
        "id": claim_id, "rev": 1, "statement": f"{modules} is critical", "kind": "declared", "status": status,
        "evidence": ["f#00000001"], "scope": scope if scope is not None else {"modules": modules},
        "topic": "criticality", "declared_by": declared_by, "criticality": level,
    }


def _transcript(asis_dir: Path, name: str, front_matter: str | None, *, folder: str = "interviews") -> Path:
    """Write ``as-is/discovery/<folder>/<name>.md``; ``front_matter`` is the text between the two ``---`` lines."""
    target = asis_dir / "discovery" / folder / f"{name}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    head = "" if front_matter is None else f"---\n{front_matter}\n---\n"
    target.write_text(head + "# Intervista\n\nNeri: il modulo ordini e' il cuore.\n", encoding="utf-8")
    return target


@pytest.fixture
def asis_dir(tmp_path: Path) -> Path:
    path = tmp_path / "as-is"
    path.mkdir()
    return path


# ---------------------------------------------------------------------------
# slice_metrics
# ---------------------------------------------------------------------------


def test_slice_metrics_sum_distinct_commits_and_distinct_neighbour_slices():
    rows = [
        _row("r", "src/A1.java", "it.a", loc=10, cx=3),
        _row("r", "src/A2.java", "it.a", loc=None, cx=None),  # not readable as text: counts as 0
        _row("r", "src/B.java", "it.b", loc=5, cx=2),
        _row("r", "README.md", "docs", role="doc", loc=4, cx=None),
        _row("s", "lib/L.java", "lib", loc=7, cx=1),
        _row("s", "src/A1.java", "it.a", loc=1, cx=0),  # same module name in another repo: another slice
    ]
    edges = [
        _import(("r", "src/A1.java"), ("r", "src/B.java")),
        _import(("r", "src/A2.java"), ("r", "src/B.java")),  # second edge between the same two slices
        _import(("r", "src/B.java"), ("r", "src/A1.java")),
        _import(("r", "src/A1.java"), ("r", "src/A2.java")),  # inside a slice: no coupling
        _import(("r", "src/A1.java"), ("s", "lib/L.java")),  # across repos
        _import(("r", "src/A1.java"), ("r", "src/Missing.java")),  # an unknown file node is ignored
        _import(("r", "src/B.java"), ("s", "lib/L.java"), rel="CALLS"),  # only IMPORTS edges count
    ]
    commits = {
        "r": {
            "src/A1.java": frozenset({"c1", "c2"}),
            "src/A2.java": frozenset({"c2", "c3"}),  # c2 touches two files of the slice: counted once
            "src/B.java": frozenset({"c1"}),
            "README.md": frozenset({"c9"}),
            "src/Gone.java": frozenset({"c8"}),  # deleted since: not in the inventory, not counted
        },
        "s": {},
    }

    metrics = slice_metrics(rows, edges, commits)

    assert [m.slice_id for m in metrics] == ["r:docs", "r:it.a", "r:it.b", "s:it.a", "s:lib"]
    by_id = {m.slice_id: m for m in metrics}
    a = by_id["r:it.a"]
    assert (a.repo, a.module, a.files, a.loc, a.complexity, a.churn_90d) == ("r", "it.a", 2, 10, 3, 3)
    assert (a.fan_in, a.fan_out, a.coupling, a.purchasable) == (1, 2, 2, True)
    b = by_id["r:it.b"]
    assert (b.files, b.loc, b.complexity, b.churn_90d) == (1, 5, 2, 1)
    assert (b.fan_in, b.fan_out, b.coupling) == (1, 1, 1)  # one slice on each side: coupling is the union
    lib = by_id["s:lib"]
    assert (lib.fan_in, lib.fan_out, lib.coupling) == (1, 0, 1)
    docs = by_id["r:docs"]
    assert (docs.purchasable, docs.loc, docs.churn_90d, docs.coupling) == (False, 4, 1, 0)
    assert by_id["s:it.a"].churn_90d == 0  # a repo with no history entry


def test_slice_metrics_is_deterministic_whatever_the_input_order():
    rows = [_row("r", f"src/{name}.java", module) for name, module in (("A", "it.z"), ("B", "it.a"), ("C", "it.m"))]
    edges = [_import(("r", "src/A.java"), ("r", "src/B.java")), _import(("r", "src/B.java"), ("r", "src/C.java"))]
    first = slice_metrics(rows, edges, {})
    second = slice_metrics(list(reversed(rows)), list(reversed(edges)), {})
    assert first == second
    assert [m.slice_id for m in first] == ["r:it.a", "r:it.m", "r:it.z"]


# ---------------------------------------------------------------------------
# metrics file
# ---------------------------------------------------------------------------


def test_metrics_path_and_header():
    assert metrics_path("of-legacy", "7f3a91c") == "as-is/scan/of-legacy/7f3a91c-1.0.tsv"
    assert METRICS_HEADER == "module\tfiles\tloc\tcomplexity\tchurn_90d\tfan_in\tfan_out\tpurchasable"


def test_metrics_tsv_bytes():
    metrics = [
        SliceMetrics("r:it.b", "r", "it.b", 2, 20, 4, 3, 1, 0, 1, True),
        SliceMetrics("r:docs", "r", "docs", 1, 5, 0, 0, 0, 0, 0, False),
    ]
    assert metrics_tsv(metrics) == (
        "module\tfiles\tloc\tcomplexity\tchurn_90d\tfan_in\tfan_out\tpurchasable\n"
        "docs\t1\t5\t0\t0\t0\t0\tno\n"
        "it.b\t2\t20\t4\t3\t1\t0\tyes\n"
    )
    assert metrics_tsv([]) == METRICS_HEADER + "\n"


def test_metrics_tsv_refuses_what_it_cannot_write_as_one_line():
    with pytest.raises(ValueError, match="tab"):
        metrics_tsv([SliceMetrics("r:a\tb", "r", "a\tb", 1, 1, 1, 1, 0, 0, 0, True)])
    with pytest.raises(ValueError, match="repo"):
        metrics_tsv([_sm("a", repo="r"), _sm("b", repo="s")])


def test_metrics_line_of_counts_the_header():
    tsv = metrics_tsv([_sm("a"), _sm("b"), _sm("c")])
    assert [metrics_line_of(module, tsv) for module in ("a", "b", "c")] == ["L2", "L3", "L4"]
    with pytest.raises(ValueError, match="nope"):
        metrics_line_of("nope", tsv)


# ---------------------------------------------------------------------------
# percentiles and ranking A
# ---------------------------------------------------------------------------


def test_midrank_percentiles_with_ties():
    assert midrank_percentiles({"a": 1, "b": 2, "c": 2, "d": 5}) == {
        "a": Fraction(1, 4), "b": Fraction(5, 8), "c": Fraction(5, 8), "d": Fraction(1),
    }
    assert midrank_percentiles({}) == {}
    assert midrank_percentiles({"x": 7}) == {"x": Fraction(1)}
    assert midrank_percentiles({"x": 0, "y": 0}) == {"x": Fraction(3, 4), "y": Fraction(3, 4)}


def test_ranking_a_orders_by_score_then_id():
    metrics = [
        _sm("x", churn=1, cx=1, coupling=1),
        _sm("z", churn=3, cx=3, coupling=3),
        _sm("y", churn=2, cx=2, coupling=2),
        _sm("tie-b", churn=3, cx=3, coupling=3),
    ]
    ranked = ranking_a(metrics)
    # churn/complexity/coupling percentiles over 4 slices: 1 -> 1/4, 2 -> 1/2, 3 (twice) -> 7/8
    assert ranked == [
        Ranked(f"{REPO}:tie-b", Fraction(7, 8) ** 3, 1),
        Ranked(f"{REPO}:z", Fraction(7, 8) ** 3, 2),
        Ranked(f"{REPO}:y", Fraction(1, 8), 3),
        Ranked(f"{REPO}:x", Fraction(1, 64), 4),
    ]
    assert all(isinstance(item.score, Fraction) for item in ranked)


def test_slices_without_code_are_not_ranked():
    code = [_sm("a", churn=1, cx=1, coupling=1), _sm("b", churn=2, cx=2, coupling=2)]
    noise = _sm("docs", churn=99, cx=99, coupling=99, purchasable=False)
    assert ranking_a(code + [noise]) == ranking_a(code)  # not even as a term of the percentile
    assert [item.slice_id for item in ranking_a(code + [noise])] == [f"{REPO}:b", f"{REPO}:a"]
    assert ranking_a([noise]) == []


# ---------------------------------------------------------------------------
# scope_intersects
# ---------------------------------------------------------------------------


def test_scope_intersects_by_last_segment_case_insensitive():
    assert scope_intersects({"modules": ["Ordini"]}, REPO, ORDINI)  # last segment, any case
    assert scope_intersects({"modules": ["it.demo.of.ORDINI"]}, REPO, ORDINI)  # the whole module
    assert scope_intersects({"modules": ["webapp"]}, REPO, "fe/webapp")  # directory modules use "/"
    assert scope_intersects({"modules": ["fe/webapp"]}, REPO, "fe/webapp")
    assert scope_intersects({"repos": [REPO]}, REPO, ORDINI)  # the whole repo
    assert not scope_intersects({"repos": ["other"]}, REPO, ORDINI)
    assert not scope_intersects({"modules": ["fatturazione"]}, REPO, ORDINI)
    assert not scope_intersects({"modules": ["of"]}, REPO, ORDINI)  # a middle segment is not enough
    assert not scope_intersects({"tables": ["ORDINI"], "endpoints": ["ordini"]}, REPO, ORDINI)  # only repos, modules
    assert not scope_intersects({"modules": [""]}, REPO, ".")  # an empty entry matches nothing
    assert not scope_intersects({}, REPO, ORDINI)
    assert not scope_intersects(None, REPO, ORDINI)  # type: ignore[arg-type]  # a claim with no scope


# ---------------------------------------------------------------------------
# session_contamination
# ---------------------------------------------------------------------------


def test_session_contamination_reads_the_front_matter(asis_dir):
    target = _transcript(asis_dir, SESSION, "role: solution-architect\ncontaminated: [ordini, fatturazione]")
    areas, where = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3))
    assert areas == ["ordini", "fatturazione"]
    assert where == f"as-is/discovery/interviews/{target.name}"


def test_session_contamination_defaults_to_clean_and_to_the_second_location(asis_dir):
    _transcript(asis_dir, SESSION, "role: solution-architect", folder="")  # as-is/discovery/<session>.md
    areas, where = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session=SESSION + ".md"))
    assert areas == []
    assert where == f"as-is/discovery/{SESSION}.md"
    _transcript(asis_dir, "no-front-matter", None)
    assert session_contamination(asis_dir, _claim("AS-ARCH-002", ["x"], 1, session="no-front-matter"))[0] == []


def test_session_contamination_prefers_the_interviews_folder(asis_dir):
    _transcript(asis_dir, "x", "contaminated: []")  # as-is/discovery/interviews/x.md
    (asis_dir / "discovery" / "x").write_text(STAR_FRONT_MATTER, encoding="utf-8")  # as-is/discovery/x
    areas, where = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session="x"))
    assert (areas, where) == ([], "as-is/discovery/interviews/x.md")
    (asis_dir / "discovery" / "interviews" / "x.md").unlink()
    areas, where = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session="x"))
    assert (areas, where) == (["*"], "as-is/discovery/x")


def test_session_contamination_never_raises_on_a_bad_transcript(asis_dir):
    claim = _claim("AS-ARCH-001", ["ordini"], 3)
    assert session_contamination(asis_dir, claim) == (
        None,
        "transcript of session 2026-11-20-architetto-neri not found "
        "(looked for as-is/discovery/interviews/2026-11-20-architetto-neri.md and "
        "as-is/discovery/2026-11-20-architetto-neri)",
    )
    for front_matter in ("contaminated: [ordini", "- just\n- a list", "contaminated: ordini", "contaminated: [1, 2]"):
        _transcript(asis_dir, SESSION, front_matter)
        areas, reason = session_contamination(asis_dir, claim)
        assert areas is None
        assert "front matter" in reason and SESSION in reason
    (asis_dir / "discovery" / "interviews" / f"{SESSION}.md").write_text("---\ncontaminated: []\n", encoding="utf-8")
    areas, reason = session_contamination(asis_dir, claim)  # never closed
    assert areas is None and "front matter" in reason
    (asis_dir / "discovery" / "interviews" / f"{SESSION}.md").write_bytes(b"---\n\xff\xfe\n---\n")
    areas, reason = session_contamination(asis_dir, claim)  # not UTF-8
    assert areas is None and SESSION in reason


@pytest.mark.parametrize("spelling", ["[*]", "[ * ]", "[*]  ", '["*"]', "['*']"])
def test_session_contamination_reads_the_star_as_the_spec_writes_it(asis_dir, spelling):
    # `[*]` is the spelling of spec 4.2b but not YAML (an alias): ruling R33 reads that exact line as ["*"]
    _transcript(asis_dir, SESSION, f"role: solution-architect\ncontaminated: {spelling}\ndate: 2026-11-20")
    areas, where = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3))
    assert areas == ["*"]
    assert where == f"as-is/discovery/interviews/{SESSION}.md"


def test_only_the_whole_star_line_is_rewritten_the_rest_stays_yaml(asis_dir):
    # the text is inside a value, not a `contaminated:` line of its own: no rewrite, no star
    _transcript(asis_dir, SESSION, 'role: solution-architect\nnote: "contaminated: [*]"')
    assert session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3))[0] == []
    malformed = (
        "contaminated: [*, ordini]", "contaminated: [*] # all", "  contaminated: [*]", "note: x\ncontaminated: *",
    )
    for front_matter in malformed:
        _transcript(asis_dir, SESSION, front_matter)
        areas, reason = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3))
        assert areas is None, front_matter  # still malformed: the claim is excluded, with a reason
        assert "front matter" in reason and SESSION in reason
    _transcript(asis_dir, SESSION, "contaminated: [*, ordini]")
    assert '["*"]' in session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3))[1]  # the hint stays
    result = slice_criticality(SLICES, {"AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3)}, asis_dir)
    assert result.status == "ok"  # excluded, but not for `*`
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001"]


def test_session_contamination_has_nothing_to_read_for_a_claim_without_a_session(asis_dir):
    assert session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session=None))[0] == []
    document = _claim("AS-ARCH-002", ["ordini"], 3)
    document["declared_by"] = {"kind": "document", "title": "Runbook", "doc_date": "2017-03-14", "slug": "runbook"}
    assert session_contamination(asis_dir, document)[0] == []


@pytest.mark.parametrize("session", ["../outside", "interviews/../../outside", "..\\outside", "..", "a\\b", "", "C:/x"])
def test_session_contamination_does_not_leave_the_discovery_folder(asis_dir, session):
    # `as-is/outside` is what both candidate paths of "../outside" would reach if the name were not checked
    (asis_dir / "outside").write_text(STAR_FRONT_MATTER, encoding="utf-8")
    areas, reason = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session=session))
    assert areas is None
    assert "not found" in reason


def test_session_contamination_refuses_an_absolute_path(asis_dir, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text(STAR_FRONT_MATTER, encoding="utf-8")
    for session in (str(elsewhere), elsewhere.as_posix()):
        areas, reason = session_contamination(asis_dir, _claim("AS-ARCH-001", ["ordini"], 3, session=session))
        assert areas is None
        assert "not found" in reason


# ---------------------------------------------------------------------------
# slice_criticality
# ---------------------------------------------------------------------------

SLICES = [_sm(ORDINI), _sm(FATTURAZIONE), _sm("batch"), _sm("docs", purchasable=False)]


def test_no_criticality_declared(asis_dir):
    not_a_criticality = {**_claim("AS-ARCH-009", ["ordini"], 3), "topic": "risk"}
    del not_a_criticality["criticality"]
    result = slice_criticality(SLICES, {"AS-ARCH-009": not_a_criticality}, asis_dir)
    assert result.status == "none-declared"
    assert result.excluded == []
    assert result.by_slice == {metric.slice_id: 0 for metric in SLICES}
    assert slice_criticality(SLICES, {}, asis_dir).status == "none-declared"


def test_criticality_is_the_max_over_any_status(asis_dir):
    _transcript(asis_dir, SESSION, "contaminated: []")
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 2),
        # a refuted claim still weighs on B (DP13)
        "AS-ARCH-002": _claim("AS-ARCH-002", ["Ordini"], 3, status="refuted"),
        "AS-ARCH-003": _claim("AS-ARCH-003", ["fatturazione"], 1, status="confirmed"),
        "AS-ARCH-004": _claim("AS-ARCH-004", ["tabella-che-non-esiste"], 3),
        "AS-ARCH-005": _claim("AS-ARCH-005", [], 2, scope={"tables": ["ORDINI"]}),  # tables are ignored
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result == Criticality(
        by_slice={f"{REPO}:{ORDINI}": 3, f"{REPO}:{FATTURAZIONE}": 1, f"{REPO}:batch": 0, f"{REPO}:docs": 0},
        status="ok",
        excluded=[],
    )


@pytest.mark.parametrize("spelling", ["[*]", "[ * ]", '["*"]'])  # the spec's `[*]` and the quoted form
def test_contaminated_star_makes_b_equal_a(asis_dir, spelling):
    _transcript(asis_dir, SESSION, f"contaminated: {spelling}")
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3),
        "AS-ARCH-002": _claim("AS-ARCH-002", ["fatturazione"], 3),
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result.status == "contaminated"
    assert set(result.by_slice.values()) == {0}
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001", "AS-ARCH-002"]
    assert all(SESSION in reason and "[*]" in reason for _, reason in result.excluded)

    ranked = ranking_a([_sm(ORDINI, churn=1, cx=1, coupling=1), _sm(FATTURAZIONE, churn=2, cx=2, coupling=2)])
    assert ranking_b(ranked, result, Fraction(1, 2)) == ranked
    assert set(delta_ranks(ranked, ranking_b(ranked, result, Fraction(1, 2))).values()) == {0}


def test_star_is_contaminated_only_when_every_criticality_claim_is_excluded_for_it(asis_dir):
    _transcript(asis_dir, "session-star", 'contaminated: ["*"]')
    _transcript(asis_dir, "session-clean", "contaminated: []")
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3, session="session-star"),
        "AS-ARCH-002": _claim("AS-ARCH-002", ["fatturazione"], 2, session="session-clean"),
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result.status == "ok"  # the clean claim still stands: B is computed on it
    assert result.by_slice[f"{REPO}:{ORDINI}"] == 0
    assert result.by_slice[f"{REPO}:{FATTURAZIONE}"] == 2
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001"]

    lost = {"AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3, session="nobody")}
    only_missing = slice_criticality(SLICES, lost, asis_dir)
    assert only_missing.status == "ok"  # excluded, but not for `*`: the status does not say contaminated


def test_contamination_on_a_module_excludes_only_the_claims_of_that_module(asis_dir):
    _transcript(asis_dir, SESSION, "contaminated: [Ordini]")
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3),
        "AS-ARCH-002": _claim("AS-ARCH-002", ["fatturazione"], 3),
        "AS-ARCH-003": _claim("AS-ARCH-003", ["batch", "ordini"], 3),  # one of its modules is contaminated: out
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result.status == "ok"
    assert result.by_slice == {
        f"{REPO}:{ORDINI}": 0, f"{REPO}:{FATTURAZIONE}": 3, f"{REPO}:batch": 0, f"{REPO}:docs": 0,
    }
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001", "AS-ARCH-003"]
    assert all("ordini" in reason.lower() for _, reason in result.excluded)


def test_missing_transcript_excludes_the_claim_with_reason(asis_dir):
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3, session="2026-12-01-ghost"),
        "AS-ARCH-002": _claim("AS-ARCH-002", ["batch"], 2, session=None),
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result.status == "ok"
    assert result.by_slice[f"{REPO}:{ORDINI}"] == 0
    assert result.by_slice[f"{REPO}:batch"] == 2  # a gap with no interlocutor has no session to be contaminated
    assert result.excluded == [
        ("AS-ARCH-001", "transcript of session 2026-12-01-ghost not found "
                 "(looked for as-is/discovery/interviews/2026-12-01-ghost.md and as-is/discovery/2026-12-01-ghost)"),
    ]


def test_malformed_front_matter_excludes_the_claim_with_reason(asis_dir):
    _transcript(asis_dir, SESSION, "contaminated: [ordini")
    result = slice_criticality(SLICES, {"AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3)}, asis_dir)
    assert result.status == "ok"
    assert result.by_slice[f"{REPO}:{ORDINI}"] == 0
    assert len(result.excluded) == 1 and result.excluded[0][0] == "AS-ARCH-001"
    assert "front matter" in result.excluded[0][1]


def test_an_unusable_criticality_value_is_excluded_not_crashed(asis_dir):
    _transcript(asis_dir, SESSION, "contaminated: []")
    claims = {
        "AS-ARCH-001": {**_claim("AS-ARCH-001", ["ordini"], 3), "criticality": "high"},
        "AS-ARCH-002": _claim("AS-ARCH-002", ["batch"], 1),
    }
    result = slice_criticality(SLICES, claims, asis_dir)
    assert result.by_slice[f"{REPO}:{ORDINI}"] == 0 and result.by_slice[f"{REPO}:batch"] == 1
    assert [claim_id for claim_id, _ in result.excluded] == ["AS-ARCH-001"]
    assert "criticality" in result.excluded[0][1]


# ---------------------------------------------------------------------------
# ranking B and delta
# ---------------------------------------------------------------------------


def _ok(by_slice: dict[str, int]) -> Criticality:
    return Criticality(by_slice=by_slice, status="ok", excluded=[])


def test_ranking_b_weight():
    ranked = [Ranked("s:a", Fraction(1, 2), 1)]
    crit = _ok({"s:a": 3})
    assert ranking_b(ranked, crit, Fraction(1, 2))[0].score == Fraction(1, 2) * Fraction(5, 2)
    assert ranking_b(ranked, crit, Fraction(1))[0].score == Fraction(1, 2) * 4
    assert ranking_b(ranked, crit, Fraction(0))[0].score == Fraction(1, 2)
    assert ranking_b(ranked, _ok({}), Fraction(1, 2))[0].score == Fraction(1, 2)  # no criticality: x1
    with pytest.raises(ValueError, match="weight"):
        ranking_b(ranked, crit, Fraction(-1, 2))


def test_ranking_b_reorders_and_breaks_ties_by_id():
    ranked = [Ranked("s:a", Fraction(4), 1), Ranked("s:b", Fraction(3), 2), Ranked("s:c", Fraction(3), 3)]
    ranked_b = ranking_b(ranked, _ok({"s:c": 2}), Fraction(1, 2))  # c: 3 x 2 = 6
    assert ranked_b == [Ranked("s:c", Fraction(6), 1), Ranked("s:a", Fraction(4), 2), Ranked("s:b", Fraction(3), 3)]


@pytest.mark.parametrize("status", ["none-declared", "contaminated"])
def test_ranking_b_is_a_when_the_status_is_not_ok(status):
    ranked = [Ranked("s:a", Fraction(4), 1), Ranked("s:b", Fraction(3), 2)]
    crit = Criticality(by_slice={"s:b": 3}, status=status, excluded=[])
    assert ranking_b(ranked, crit, Fraction(1)) == ranked


def test_delta_ranks_sign():
    ranked_a = [Ranked("s:a", Fraction(4), 1), Ranked("s:b", Fraction(3), 2), Ranked("s:c", Fraction(2), 3)]
    ranked_b = ranking_b(ranked_a, _ok({"s:c": 3}), Fraction(1))  # c: 2 x 4 = 8 -> first
    assert [item.slice_id for item in ranked_b] == ["s:c", "s:a", "s:b"]
    assert delta_ranks(ranked_a, ranked_b) == {"s:a": -1, "s:b": -1, "s:c": 2}  # climbing in B is positive
    with pytest.raises(ValueError, match="same slices"):
        delta_ranks(ranked_a, ranked_b[:2])


# ---------------------------------------------------------------------------
# hot spots and verdicts
# ---------------------------------------------------------------------------


def test_hot_spots_are_the_max_churn_among_the_purchasable_ties_included():
    metrics = [
        _sm("b", churn=40), _sm("a", churn=40), _sm("c", churn=3),
        _sm("docs", churn=99, purchasable=False),
    ]
    assert hot_spots(metrics) == [f"{REPO}:a", f"{REPO}:b"]
    assert hot_spots([]) == []
    assert hot_spots([_sm("docs", churn=5, purchasable=False)]) == []
    assert hot_spots([_sm("a"), _sm("b")]) == []  # no commit at all: there is nothing hot


def _verdict_fixture(asis_dir: Path):
    metrics = [
        _sm(ORDINI, churn=3, cx=2, coupling=1),
        _sm(FATTURAZIONE, churn=40, cx=5, coupling=2),
        _sm("batch", churn=1),
    ]
    tsv = metrics_tsv(metrics)
    metrics_files = {REPO: (metrics_path(REPO, "7f3a91c"), tsv)}
    _transcript(asis_dir, SESSION, "contaminated: []")
    claims = {
        "AS-ARCH-001": _claim("AS-ARCH-001", ["ordini"], 3),
        "AS-ARCH-002": _claim("AS-ARCH-002", ["fatturazione"], 3),
        "AS-ARCH-003": _claim("AS-ARCH-003", ["ordini"], 2),  # criticality 2: no verdict
        "AS-ARCH-004": _claim("AS-ARCH-004", ["ordini"], 3, status="refuted"),  # already judged: no verdict
        "AS-ARCH-005": _claim("AS-ARCH-005", ["ordini"], 3, status="confirmed"),
        "AS-ARCH-006": _claim("AS-ARCH-006", ["not-in-the-perimeter"], 3),  # intersects no slice
        # not a criticality claim
        "AS-ARCH-007": {**_claim("AS-ARCH-007", ["x"], 1), "topic": "risk", "criticality": None},
    }
    del claims["AS-ARCH-007"]["criticality"]
    return metrics, claims, metrics_files, tsv


def test_verdicts_follow_the_hot_spot(asis_dir):
    metrics, claims, metrics_files, tsv = _verdict_fixture(asis_dir)
    criticality = slice_criticality(metrics, claims, asis_dir)

    proposals = verdict_proposals(metrics, claims, criticality, metrics_files)

    assert [(p.id, p.action, p.summary) for p in proposals] == [
        ("AS-ARCH-001", "revise", "AS-ARCH-001: refuted by churn"),
        ("AS-ARCH-002", "revise", "AS-ARCH-002: confirmed by churn"),
    ]
    path = metrics_path(REPO, "7f3a91c")
    ordini_line, fatturazione_line = metrics_line_of(ORDINI, tsv), metrics_line_of(FATTURAZIONE, tsv)

    refuted = proposals[0]
    assert refuted.claim["status"] == "refuted" and refuted.claim["rev"] == 2
    assert refuted.claim["refutation"] == (
        f"churn 90d of {REPO}:{ORDINI} = 3 commits; measured hot spot is {REPO}:{FATTURAZIONE} (40 commits)"
    )
    assert len(refuted.facts) == 2 and len(refuted.claim["refuted_by"]) == 2
    assert refuted.claim["refuted_by"] == [fact["fact_id"] for fact in refuted.facts]
    assert [(fact["source_file"], fact["locator"]) for fact in refuted.facts] == [
        (path, ordini_line), (path, fatturazione_line),
    ]
    assert refuted.claim["evidence"] == ["f#00000001"]  # what the interview said stays

    confirmed = proposals[1]
    assert confirmed.claim["status"] == "confirmed" and confirmed.claim["rev"] == 2
    assert "refuted_by" not in confirmed.claim and "refutation" not in confirmed.claim
    assert len(confirmed.facts) == 1
    assert confirmed.claim["evidence"] == ["f#00000001", confirmed.facts[0]["fact_id"]]
    assert (confirmed.facts[0]["source_file"], confirmed.facts[0]["locator"]) == (path, fatturazione_line)

    for proposal in proposals:
        for fact in proposal.facts:
            assert (fact["extractor"], fact["extractor_version"], fact["method"]) == ("inventory", "1.0", "static-read")
            assert fact["confidence"] == 1.0 and fact["human_verified"] is False
            assert fact["span_sha256"] == span_sha256_of_text(tsv, fact["locator"])
        assert validate_document("claim", proposal.claim) == []
        assert all(validate_document("evidence", fact) == [] for fact in proposal.facts)
    assert claims["AS-ARCH-001"]["status"] == "declared"  # the input is not touched


def test_a_verdict_cites_the_busiest_of_the_intersected_slices(asis_dir):
    metrics = [_sm("it.x.core", churn=2), _sm("it.y.core", churn=7), _sm("hot", churn=50)]
    tsv = metrics_tsv(metrics)
    claim = _claim("AS-ARCH-001", [], 3, scope={"repos": [REPO]})  # the whole repo: three slices intersect
    _transcript(asis_dir, SESSION, "contaminated: []")
    claims = {"AS-ARCH-001": claim}
    criticality = slice_criticality(metrics, claims, asis_dir)
    # `hot` is a hot spot and is in the scope: the claim is confirmed, on the slice that is hot
    [confirmed] = verdict_proposals(metrics, claims, criticality, {REPO: ("as-is/scan/p.tsv", tsv)})
    assert confirmed.claim["status"] == "confirmed"
    assert confirmed.facts[0]["locator"] == metrics_line_of("hot", tsv)

    narrower = _claim("AS-ARCH-002", ["core"], 3)  # last segment `core`: it.x.core and it.y.core, neither is hot
    [refuted] = verdict_proposals(metrics, {"AS-ARCH-002": narrower}, criticality, {REPO: ("as-is/scan/p.tsv", tsv)})
    assert refuted.claim["refutation"] == (
        f"churn 90d of {REPO}:it.y.core = 7 commits; measured hot spot is {REPO}:hot (50 commits)"
    )


def test_ties_for_the_hot_spot_pick_the_first_id(asis_dir):
    metrics = [_sm("b", churn=9), _sm("a", churn=9), _sm("low", churn=1)]
    tsv = metrics_tsv(metrics)
    _transcript(asis_dir, SESSION, "contaminated: []")
    claims = {"AS-ARCH-001": _claim("AS-ARCH-001", ["low"], 3), "AS-ARCH-002": _claim("AS-ARCH-002", ["b"], 3)}
    criticality = slice_criticality(metrics, claims, asis_dir)
    by_id = {p.id: p for p in verdict_proposals(metrics, claims, criticality, {REPO: ("as-is/scan/p.tsv", tsv)})}
    assert by_id["AS-ARCH-001"].claim["refutation"].endswith(f"measured hot spot is {REPO}:a (9 commits)")
    assert by_id["AS-ARCH-002"].claim["status"] == "confirmed"  # b is one of the two hot spots


def test_no_verdict_for_an_excluded_claim_or_without_a_hot_spot(asis_dir):
    metrics, claims, metrics_files, _tsv = _verdict_fixture(asis_dir)
    _transcript(asis_dir, "2026-11-21-contaminated", 'contaminated: ["*"]')
    claims["AS-ARCH-008"] = _claim("AS-ARCH-008", ["ordini"], 3, session="2026-11-21-contaminated")
    criticality = slice_criticality(metrics, claims, asis_dir)
    assert "AS-ARCH-008" in [claim_id for claim_id, _ in criticality.excluded]
    assert "AS-ARCH-008" not in [p.id for p in verdict_proposals(metrics, claims, criticality, metrics_files)]

    still = [_sm(ORDINI), _sm(FATTURAZIONE)]  # no commit anywhere
    quiet = slice_criticality(still, {"AS-ARCH-001": claims["AS-ARCH-001"]}, asis_dir)
    assert verdict_proposals(still, {"AS-ARCH-001": claims["AS-ARCH-001"]}, quiet, metrics_files) == []


def test_a_verdict_needs_the_metrics_file_of_the_repo(asis_dir):
    metrics, claims, _files, _tsv = _verdict_fixture(asis_dir)
    criticality = slice_criticality(metrics, claims, asis_dir)
    with pytest.raises(ValueError, match=REPO):
        verdict_proposals(metrics, claims, criticality, {})


# ---------------------------------------------------------------------------
# cost estimate
# ---------------------------------------------------------------------------


def test_estimate_cost_is_exact():
    assert (PASSES, OUTPUT_RATIO) == (2, Fraction(1, 4))
    result = estimate_cost({"r:b": 4000, "r:a": 4001, "r:empty": 0}, Fraction(3), Fraction(15))
    assert list(result) == ["r:a", "r:b", "r:empty"]
    assert result["r:b"] == Estimate(2000, 500, Fraction(2000 * 3 + 500 * 15, 10**6))
    assert result["r:b"].usd == Fraction(27, 2000)  # $0.0135 and not a float that looks like it
    assert result["r:a"] == Estimate(2002, 501, Fraction(2002 * 3 + 501 * 15, 10**6))  # ceil, then ceil again
    assert result["r:empty"] == Estimate(0, 0, Fraction(0))
    assert isinstance(result["r:b"].usd, Fraction)


def test_estimate_cost_refuses_a_negative_size():
    with pytest.raises(ValueError, match="r:a"):
        estimate_cost({"r:a": -1}, Fraction(3), Fraction(15))


def test_the_agent_context_term_is_the_pilot_calibration():
    # pilot: 858,996 tokens over 8 agents against a payload estimate of 37,800 + 9,452 -> about 101k per agent call
    assert (AGENT_CONTEXT_TOKENS, AGENTS_PER_SLICE) == (100_000, 2)
    assert round((858_996 - (37_800 + 9_452)) / 8, -3) == 101_000
    assert tokens_with_agent_context(Estimate(2000, 500, Fraction(0))) == 2000 + 500 + 2 * 100_000
    assert tokens_with_agent_context(Estimate(0, 0, Fraction(0)), agents=3) == 300_000
