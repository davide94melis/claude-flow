"""Phase 2, the candidate foreign keys and the probes as the files ``db_extract`` writes (plan 04a, Task 12; R04a-78).

``relation_files`` joins the pure parts: ``candidates`` (``db_candidates``) and the probes (``db_probes``). In order:

1. the ids of the candidates come from ``candidates(..., probes={})``; the ones with a name outside the grammar of a claim are
   left out and counted (``candidates_skipped``);
2. the results already stored in ``relations.probes.csv`` (its ``done`` rows) are read, and the ones whose candidate is gone are
   dropped with a warning; the import of ``--probes`` (with ``--date``) is read and checked against those ids and against the
   status of their databases: a refusal is a ``ProbeError``, raised before ``db_extract`` writes anything;
3. the stored and the imported results (the import wins) go back into ``candidates``, which scores them; the probe statuses and
   the text of ``probes.sql`` follow (an empty text means: no file).

The files are ``relations.candidates.jsonl`` (all the candidates, no cap), ``relations.probes.csv`` (a row for each candidate
that has a database or a result, ordered by id) and the report counts ``candidates``, ``candidates_skipped``,
``candidates_capped`` (the lookups of the name indexes cut by the cap, with a warning) and ``probes``.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .db_candidate_index import MAX_SHARED_KEYS
from .db_candidates import Candidate, candidates_text, candidates_with_cuts, in_claim_grammar
from .db_outputs import CANDIDATES_PATH, PROBES_PATH
from .db_probes import import_blocks, plan_probes, probes_csv, read_probe_results, read_stored_results

if TYPE_CHECKING:
    from .db_code import JoinEvidence
    from .db_ddl import DdlResult
    from .db_landscape import DatabaseAsset
    from .db_model import SchemaModel
    from .db_orm_model import OrmRelation

__all__ = ["RelationFiles", "relation_files"]


@dataclass(frozen=True)
class RelationFiles:
    """``texts``: path to text; ``script``: the text of ``probes.sql`` (``""``: the file is not needed); ``report``: the
    ``candidates``, ``candidates_skipped``, ``candidates_capped`` and ``probes`` entries of the extraction report; ``warnings``."""

    texts: dict[str, str]
    script: str
    report: dict
    warnings: list[str]


def relation_files(
    root: Path,
    assets: Sequence[DatabaseAsset],
    schema: SchemaModel,
    ddl: DdlResult,
    joins: Iterable[JoinEvidence],
    orm: Iterable[OrmRelation],
    probes: Path | None,
    date: str | None,
) -> RelationFiles:
    """The files of the candidates and of the probes (module docstring).

    Raises:
        ProbeError: the import is refused, or a stored ``done`` row cannot be read; nothing is written by this function.
    """
    joins, orm = list(joins), list(orm)
    default = assets[0].id if len(assets) == 1 else ""
    by_id = {asset.id: {"access": asset.access, "probe_allowed": asset.probe_allowed, "env": asset.env} for asset in assets}
    schema_of = {name: table.schema for name, table in schema.tables.items() if table.schema}

    def build(results: dict) -> tuple[list[Candidate], int]:
        return candidates_with_cuts(
            schema, ddl.comment_blocks, joins, orm, results, default_database=default, ddl_schema=ddl.schema
        )

    everything, capped = build({})
    first = [item for item in everything if in_claim_grammar(item)]
    skipped = len(everything) - len(first)
    ids = {item.id for item in first}
    warnings: list[str] = []
    if capped:
        warnings.append(
            f"{capped} lookup(s) of parent keys found more than {MAX_SHARED_KEYS} keys of one name and kept only those whose "
            "table name agrees with the column: some candidate foreign keys may be missing"
        )
    stored = read_stored_results(root / PROBES_PATH)
    kept = {ident: found for ident, found in stored.items() if ident in ids}
    if len(kept) < len(stored):
        warnings.append(
            f"{len(stored) - len(kept)} stored probe result(s) dropped: their candidate is no longer in the schema"
        )
    imported = (
        read_probe_results(Path(probes), ids, date=date, blocked=import_blocks(first, by_id)) if probes is not None else {}
    )
    merged = {**kept, **imported}
    final = [item for item in build(merged)[0] if in_claim_grammar(item)] if merged else first
    plan = plan_probes(final, by_id, merged, schema_of)
    texts = {CANDIDATES_PATH: candidates_text(final), PROBES_PATH: probes_csv(final, plan.statuses, plan.results)}
    report = {"candidates": len(final), "candidates_skipped": skipped, "candidates_capped": capped, "probes": plan.counts()}
    return RelationFiles(texts, plan.script, report, warnings)
