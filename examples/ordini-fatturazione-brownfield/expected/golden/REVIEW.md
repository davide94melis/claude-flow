# Golden review

Human review of the golden of phases 1 and 3 on the demo codebase. The deterministic outputs are
compared byte for byte by `test_ctx_pilot_golden.py`; this table records whether a person read
each file and found it correct. `pending-human-review` means nobody has yet.
Regenerate with `python plugins/sdlc-suite/examples/ordini-fatturazione-brownfield/regen_golden.py`:
recorded rows are kept, so re-review by hand any file whose content changed.

| File | Status | Reviewer | Date | Notes |
| --- | --- | --- | --- | --- |
| phase1/graph/layers/scan.edges.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase1/graph/layers/scan.nodes.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase1/inventory.jsonl | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase1/proposals.json | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase1/scan/of-legacy/11c42e5c51b73770ab26d39bc08ffcb94642c618-1.0.tsv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase1/slice-plan.md | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/be/dead-code-candidates.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/be/extraction-report.json | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/be/jobs.json | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/be/symbols.jsonl | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/be/tx-boundaries.json | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/graph/edges.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/graph/layers/backend.edges.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/graph/layers/backend.nodes.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3/graph/nodes.csv | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione |
| phase3-llm/compare-report.md | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione; LLM phase 3 (sonnet, prompt 1.1): recall 6/8, focus T-BE-03..08 6/6 (2/2 span-level, 4/6 file-level = upper bound), 47 unlisted need a human verdict; cost estimated 0.26 USD (47,252 tokens) vs actual 858,996 tokens — see Run notes |
| phase3-llm/rules.candidate.jsonl | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione; 100 candidate rules from the LLM run (not deterministic: a rerun differs; not compared byte for byte) |
| phase3-llm/workflow-result.json | reviewed | Davide Melis | 2026-12-22 | ok dell'utente, revisione globale in sessione; raw workflow result of the run behind rules.candidate.jsonl (prompt 1.1: 100 rules, 2 verdicts); input of the replay of post_phase3.build (not deterministic: not regenerated, not compared byte for byte) |
| phase6/capabilities.yaml | pending-human-review |  |  |  |
| phase6/capability-map.csv | pending-human-review |  |  |  |
| phase6/graph/edges.csv | pending-human-review |  |  |  |
| phase6/graph/layers/capabilities.edges.csv | pending-human-review |  |  |  |
| phase6/graph/layers/capabilities.frontier.csv | pending-human-review |  |  |  |
| phase6/graph/layers/capabilities.nodes.csv | pending-human-review |  |  |  |
| phase6/graph/nodes.csv | pending-human-review |  |  |  |
| phase6/service-map.mmd | pending-human-review |  |  |  |
| phase6/traceability.csv | pending-human-review |  |  |  |
| phase0/claims.jsonl | pending-human-review |  |  |  |
| phase0/decisions.md | pending-human-review |  |  |  |
| phase0/discovery/answers-P01.md | pending-human-review |  |  |  |
| phase0/discovery/assessment.en.md | pending-human-review |  |  |  |
| phase0/discovery/assessment.md | pending-human-review |  |  |  |
| phase0/discovery/landscape.yaml | pending-human-review |  |  |  |
| phase0/discovery/risks.md | pending-human-review |  |  |  |
| phase0/discovery/sources/verbale-avvio-2019.md | pending-human-review |  |  |  |
| phase0/evidence.ndjson | pending-human-review |  |  |  |
| phase0/manifest.json | pending-human-review |  |  |  |
| phase0/proposals.json | pending-human-review |  |  |  |
| phase4/fe/extraction-report.json | pending-human-review |  |  |  |
| phase4/fe/fields.csv | pending-human-review |  |  |  |
| phase4/fe/navigation.graphml | pending-human-review |  |  |  |
| phase4/fe/navigation.json | pending-human-review |  |  |  |
| phase4/fe/screens.json | pending-human-review |  |  |  |
| phase4/fe/validation-rules.json | pending-human-review |  |  |  |
| phase4/graph/edges.csv | pending-human-review |  |  |  |
| phase4/graph/layers/frontend.edges.csv | pending-human-review |  |  |  |
| phase4/graph/layers/frontend.frontier.csv | pending-human-review |  |  |  |
| phase4/graph/layers/frontend.nodes.csv | pending-human-review |  |  |  |
| phase4/graph/nodes.csv | pending-human-review |  |  |  |
