# Golden review

Human review of the golden of phases 1 and 3 on the demo codebase. The deterministic outputs are
compared byte for byte by `test_ctx_pilot_golden.py`; this table records whether a person read
each file and found it correct. `pending-human-review` means nobody has yet.
Regenerate with `python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py`:
recorded rows are kept, so re-review by hand any file whose content changed.

| File | Status | Reviewer | Date | Notes |
| --- | --- | --- | --- | --- |
| phase1/graph/layers/scan.edges.csv | pending-human-review |  |  |  |
| phase1/graph/layers/scan.nodes.csv | pending-human-review |  |  |  |
| phase1/inventory.jsonl | pending-human-review |  |  |  |
| phase1/proposals.json | pending-human-review |  |  |  |
| phase1/scan/of-legacy/11c42e5c51b73770ab26d39bc08ffcb94642c618-1.0.tsv | pending-human-review |  |  |  |
| phase1/slice-plan.md | pending-human-review |  |  |  |
| phase3/be/dead-code-candidates.csv | pending-human-review |  |  |  |
| phase3/be/extraction-report.json | pending-human-review |  |  |  |
| phase3/be/jobs.json | pending-human-review |  |  |  |
| phase3/be/symbols.jsonl | pending-human-review |  |  |  |
| phase3/be/tx-boundaries.json | pending-human-review |  |  |  |
| phase3/graph/edges.csv | pending-human-review |  |  |  |
| phase3/graph/layers/backend.edges.csv | pending-human-review |  |  |  |
| phase3/graph/layers/backend.nodes.csv | pending-human-review |  |  |  |
| phase3/graph/nodes.csv | pending-human-review |  |  |  |
| phase3-llm/compare-report.md | pending-human-review |  |  | LLM phase 3 (sonnet, prompt 1.1): recall 6/8, focus T-BE-03..08 6/6 (2/2 span-level, 4/6 file-level = upper bound), 47 unlisted need a human verdict; cost estimated 0.26 USD (47,252 tokens) vs actual 858,996 tokens — see Run notes |
| phase3-llm/rules.candidate.jsonl | pending-human-review |  |  | 100 candidate rules from the LLM run (not deterministic: a rerun differs; not compared byte for byte) |
