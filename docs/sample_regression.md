# Engine-only sample regression

Agreement: **37/37 exact** on placement/amount mappings and unallocated budget. Allocation order is not significant.

Reproduction: `python -m pytest code` (Python 3.10; no LLM calls). This test regenerates this report from the request CSVs, eight read-only SQLite databases, and `dataset/sample_output.csv`.

All 96 sample allocation/unallocated amounts are whole dollars: **True**. This does not imply a whole-dollar minimum. Greedy allocations floor to cents so they never exceed a cap or leave a usable dollar fraction behind. The writer displays Decimal values to two decimal places.

## Assumptions and interface resolutions

- D-007: eligible NULL scope cap means no scope cap. The alternative is observable by setting `engine.allocate.NULL_SCOPE_CAP_MEANS_UNBOOKABLE = True`; both interpretations are tested. Samples contain no eligible NULL-cap scope and cannot resolve this assumption.
- Ad limits are keyed by `(scope_id, ad_id)`. Spending for the same pair is accumulated across bundle items; scope caps are shared across all ads. The plan's `test_shared_ad_cap_across_scopes` exercises separate recorded limits for the same ad across scopes. No global ad cap can be represented by the frozen contract; no such cap is inferred.
- Positive `remaining_capacity` is informational because B9 leaves its conversion to spend open. Explicit zero capacity blocks spend. Hypothetical capacity × historical cost-per-outcome bindings in these sample allocations: 0.
- Budget validation resolves `case_id` against `config.DATA_DIR` request CSVs (scored first, samples second); neither frozen Plan nor the official CSV carries budget. Unknown IDs fail closed.
- A completed comparison needs at least two visible arms. Metrics pool only visible deliveries and latest visible reports, preserving pending status. Every arm's recorded design description is preserved.
- Dependencies and frozen contracts remain unchanged. The engine consumes typed policies; policy extraction and span validation belong to the separate agent work order.

## Sample results

| Case | Agreement | Allocated USD | Unallocated USD |
|---|---|---:|---:|
| case_01 | exact | 165.00 | 15.00 |
| case_02 | exact | 154.00 | 17.00 |
| case_03 | exact | 73.00 | 112.00 |
| case_04 | exact | 81.00 | 84.00 |
| case_05 | exact | 161.00 | 21.00 |
| case_06 | exact | 160.00 | 0.00 |
| case_07 | exact | 143.00 | 57.00 |
| case_08 | exact | 82.00 | 49.00 |
| case_09 | exact | 164.00 | 36.00 |
| case_10 | exact | 177.00 | 0.00 |
| case_11 | exact | 144.00 | 56.00 |
| case_12 | exact | 125.00 | 0.00 |
| case_13 | exact | 0 | 200.0 |
| case_14 | exact | 157.00 | 3.00 |
| case_15 | exact | 70.00 | 101.00 |
| case_16 | exact | 164.00 | 36.00 |
| case_17 | exact | 128.00 | 0.00 |
| case_18 | exact | 146.00 | 54.00 |
| case_19 | exact | 81.00 | 101.00 |
| case_20 | exact | 168.00 | 23.00 |
| case_21 | exact | 154.00 | 0.00 |
| case_22 | exact | 156.00 | 44.00 |
| case_23 | exact | 77.00 | 60.00 |
| case_24 | exact | 177.00 | 0.00 |
| case_25 | exact | 65.00 | 106.00 |
| case_26 | exact | 162.00 | 0.00 |
| case_27 | exact | 170.00 | 27.00 |
| case_28 | exact | 154.00 | 23.00 |
| case_29 | exact | 96.00 | 49.00 |
| case_30 | exact | 152.00 | 36.00 |
| case_31 | exact | 151.00 | 0.00 |
| case_32 | exact | 40.00 | 0.00 |
| case_33 | exact | 50.00 | 0.00 |
| case_34 | exact | 0 | 0 |
| case_35 | exact | 50.00 | 20.00 |
| case_636 | exact | 90.00 | 60.00 |
| case_637 | exact | 120.00 | 30.00 |

## Mismatches

None. All 37 samples agree without case-specific rules.

## Capacity sensitivity

No sample allocation exceeds the hypothetical remaining-capacity × historical-cost-per-outcome bound. This does not settle B9 for other requests.
