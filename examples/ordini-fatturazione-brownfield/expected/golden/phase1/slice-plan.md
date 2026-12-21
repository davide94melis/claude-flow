# Slice plan

Phase 1 of the as-is map: the measured skeleton of the perimeter and the two rankings on which a person chooses the slices to buy. Written by `sdlc-asis.py scan`; do not edit.

## Perimeter

| Repo      | Pin                                      | Commit date |
| --------- | ---------------------------------------- | ----------- |
| of-legacy | 11c42e5c51b73770ab26d39bc08ffcb94642c618 | 2026-12-01  |

All declared repos were scanned.

## Ranking A — measured

Score A is the product of the percentiles of churn (commits of the last 90 days), complexity and coupling, taken over the purchasable slices.

| Rank | Slice                                  | Files | LOC | Complexity | Churn 90d | Coupling |  Score | Est. tokens in/out | Est. USD |
| ---: | -------------------------------------- | ----: | --: | ---------: | --------: | -------: | -----: | -----------------: | -------: |
|    1 | of-legacy:it.demo.of.fatturazione      |     8 | 837 |         78 |        40 |        7 | 0.8264 |     18,342 / 4,586 |     0.12 |
|    2 | of-legacy:fe/webapp                    |     7 | 925 |        127 |         6 |        4 | 0.3347 |     18,676 / 4,669 |     0.13 |
|    3 | of-legacy:it.demo.of.clienti           |     3 | 349 |         18 |         2 |        7 | 0.3156 |      6,798 / 1,700 |     0.05 |
|    4 | of-legacy:it.demo.of.ordini            |     6 | 638 |         49 |         3 |        4 | 0.2130 |     12,750 / 3,188 |     0.09 |
|    5 | of-legacy:it.demo.of.common            |     9 | 333 |         30 |         0 |        7 | 0.1803 |      6,430 / 1,608 |     0.04 |
|    6 | of-legacy:it.demo.of.export            |     3 | 123 |         12 |         0 |        5 | 0.0868 |        2,642 / 661 |     0.02 |
|    7 | of-legacy:it.demo.of.batch             |     2 | 102 |          9 |         0 |        5 | 0.0631 |        2,276 / 569 |     0.02 |
|    8 | of-legacy:db/plsql                     |     1 | 140 |         12 |         8 |        0 | 0.0620 |        2,920 / 730 |     0.02 |
|    9 | of-legacy:batch                        |     2 |  89 |          6 |         5 |        2 | 0.0541 |        1,594 / 399 |     0.01 |
|   10 | of-legacy:it.demo.of.export.formatters |     2 | 119 |          5 |         0 |        5 | 0.0316 |        2,682 / 671 |     0.02 |
|   11 | of-legacy:db/ddl                       |     1 | 210 |          0 |         0 |        0 | 0.0034 |      5,242 / 1,311 |     0.04 |

*The estimate is indicative, not a quote: 2 reading passes over the code files of the slice at 4 characters per token, the output a quarter of the input, at 3 USD (input) and 15 USD (output) per million tokens.*

## Ranking B — weighted by declared criticality

Score B is score A × (1 + w × criticality), with w = 0.5 and the criticality (0 to 3) that a person declared on the slice.

| Rank B | Slice                                  | Criticality | Score B | Rank A | Δ rank |
| -----: | -------------------------------------- | ----------: | ------: | -----: | -----: |
|      1 | of-legacy:it.demo.of.fatturazione      |           3 |  2.0661 |      1 |      0 |
|      2 | of-legacy:it.demo.of.ordini            |           3 |  0.5325 |      4 |     +2 |
|      3 | of-legacy:fe/webapp                    |           0 |  0.3347 |      2 |     -1 |
|      4 | of-legacy:it.demo.of.clienti           |           0 |  0.3156 |      3 |     -1 |
|      5 | of-legacy:it.demo.of.common            |           0 |  0.1803 |      5 |      0 |
|      6 | of-legacy:it.demo.of.export            |           0 |  0.0868 |      6 |      0 |
|      7 | of-legacy:it.demo.of.batch             |           0 |  0.0631 |      7 |      0 |
|      8 | of-legacy:db/plsql                     |           0 |  0.0620 |      8 |      0 |
|      9 | of-legacy:batch                        |           0 |  0.0541 |      9 |      0 |
|     10 | of-legacy:it.demo.of.export.formatters |           0 |  0.0316 |     10 |      0 |
|     11 | of-legacy:db/ddl                       |           0 |  0.0034 |     11 |      0 |

## Divergence — declared vs measured

### Refuted declared claims

- AS-ARCH-001: Il cuore del sistema è il modulo Ordini.
  Refutation: churn 90d of of-legacy:it.demo.of.ordini = 3 commits; measured hot spot is of-legacy:it.demo.of.fatturazione (40 commits)

### Largest rank shifts

| Slice                        | Rank A | Rank B | Δ rank |
| ---------------------------- | -----: | -----: | -----: |
| of-legacy:it.demo.of.ordini  |      4 |      2 |     +2 |
| of-legacy:fe/webapp          |      2 |      3 |     -1 |
| of-legacy:it.demo.of.clienti |      3 |      4 |     -1 |

### Proposed verdicts

No verdict is proposed.

`sdlc-asis.py apply <root> --proposals as-is/.work/scan/proposals.json --by <name>`

## Not purchasable

These slices have no file with role code: they are not ranked and cannot be selected.

| Slice              | Files | Roles     |
| ------------------ | ----: | --------- |
| of-legacy:be       |     1 | build: 1  |
| of-legacy:be/src   |     1 | config: 1 |
| of-legacy:db/seed  |     2 | data: 2   |
| of-legacy:exchange |     1 | data: 1   |

## Skeleton coverage

| Role   | Files |
| ------ | ----: |
| code   |    43 |
| data   |     3 |
| config |     2 |
| build  |     1 |

| Language   | Files |
| ---------- | ----: |
| java       |    33 |
| jsp        |     5 |
| sql        |     4 |
| javascript |     2 |
| crontab    |     1 |
| properties |     1 |
| shell      |     1 |
| text       |     1 |
| xml        |     1 |

Dangling edge targets: 0
