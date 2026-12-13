| Check | Cases checked | Failures |
| --- | ---: | ---: |
| C1 | 37 | 0 |
| C2 | 37 | 0 |
| C3 | 37 | 0 |
| C4 | 37 | 0 |
| C5 | 37 | 0 |
| C6 | 37 | 0 |
| C7 | 37 | 0 |
| C8 | 37 | 0 |
| C9 | 37 | 0 |
| C10 | 37 | 0 |
| C11 | 37 | 0 |
| C12 | 37 | 0 |

Critical-invariant pass rate: 37/37 (100.00%).
Semantic notes (non-blocking): 0.

| case_id | verdict | first reason |
| --- | --- | --- |
| case_01 | pass | All critical checks passed |
| case_02 | pass | All critical checks passed |
| case_03 | pass | All critical checks passed |
| case_04 | pass | All critical checks passed |
| case_05 | pass | All critical checks passed |
| case_06 | pass | All critical checks passed |
| case_07 | pass | All critical checks passed |
| case_08 | pass | All critical checks passed |
| case_09 | pass | All critical checks passed |
| case_10 | pass | All critical checks passed |
| case_11 | pass | All critical checks passed |
| case_12 | pass | All critical checks passed |
| case_13 | pass | All critical checks passed |
| case_14 | pass | All critical checks passed |
| case_15 | pass | All critical checks passed |
| case_16 | pass | All critical checks passed |
| case_17 | pass | All critical checks passed |
| case_18 | pass | All critical checks passed |
| case_19 | pass | All critical checks passed |
| case_20 | pass | All critical checks passed |
| case_21 | pass | All critical checks passed |
| case_22 | pass | All critical checks passed |
| case_23 | pass | All critical checks passed |
| case_24 | pass | All critical checks passed |
| case_25 | pass | All critical checks passed |
| case_26 | pass | All critical checks passed |
| case_27 | pass | All critical checks passed |
| case_28 | pass | All critical checks passed |
| case_29 | pass | All critical checks passed |
| case_30 | pass | All critical checks passed |
| case_31 | pass | All critical checks passed |
| case_32 | pass | All critical checks passed |
| case_33 | pass | All critical checks passed |
| case_34 | pass | All critical checks passed |
| case_35 | pass | All critical checks passed |
| case_636 | pass | All critical checks passed |
| case_637 | pass | All critical checks passed |

Reproduction and work-order findings:

- Frozen WO-2 SHA256 verified: `35f72d1d47a0c0703bc6d54cfcbe83dd0499ad50b2f8510a8899ecd578a84b39`.
- Checkout: `D:/Project/orch-eval`, branch `feat/eval`. No original checkout was edited.
- The sample CSV header exactly matches the work-order header; no contract deviation.
- All 37 unmodified sample rows pass C1-C12. There are no gold failures to list. C1-C5 and C9 are asserted before mutation bases are selected; each mutation also asserts that its individual base passes every critical check.
- Sample command: `python code/evaluation/main.py --output dataset/sample_output.csv --requests dataset/sample_marketing_requests.csv --md docs/evaluator_sample_check.md`. Exit 0: `37 cases: 37 critical passes, 0 failures`.
- Agreed proof from repository root: `python -m pytest code`. Exit 0: `88 passed in 18.03s`.
- Full suite from `code/`: `python -m pytest`. Exit 0: `88 passed in 14.72s`.
- Mutation suite from `code/`: `python -m pytest tests/mutation -q`. Exit 0, all 19 parameterized mutation variants passed. The variants separately test scope/ad caps, ineligible/peer funding, and failing/pending funding.
- Independence is enforced by an AST scan of every evaluator Python file, including imports through constant dynamic-import calls. The evaluator imports no production implementation. The SQL test verifies `mode=ro` connections actually reject writes.

Documented deviations and environment constraints:

- Two requested mutations cannot be based on unmodified samples: no sample (ad, scope) has multiple deliveries for mean-of-ratios, and no sample candidate has visible superseded qualifying-outcome counts whose sum differs from the latest snapshot. Both use the explicit synthetic SQLite fixture in `code/tests/evaluation/helpers.py`. It includes unequal denominators, decreasing outcome snapshots, and invisible future snapshots. The remaining 17 variants use passing sample rows. No sample input or check was weakened.
- The work order both restricts owned code files and explicitly requires this report. This document is the expressly allowed documentation artifact.
- The narrower work-order write allowlist excludes root `log.txt`, conflicting with the earlier AGENTS.md transcript requirement. No transcript file was created or appended. No export or submission artifacts were generated for this evaluator-only work order.
- The default Windows `python.exe` alias was inaccessible. Python 3.12 worked but lacked pytest; the already installed Python 3.10.2 with pytest 9.2.0 ran every final command via a process-local PATH prefix. No packages were installed and no network or LLM calls were made.
- Tests used `PYTHONDONTWRITEBYTECODE=1`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, and `PYTEST_ADDOPTS=-p no:cacheprovider --basetemp=<absolute path under code/tests>`. This kept temporary writes within the allowlist and excluded unrelated system pytest plugins.
- Initial Git status/branch queries were rejected for dubious ownership. Read-only Git inspection then used `git -c safe.directory=D:/Project/orch-eval`; no persistent Git settings changed.
- A combined report-update and recursive temporary-directory cleanup command was rejected before execution with the reason `blocked by policy`. The report was subsequently written separately. A narrower cleanup of individual files and empty directories was also rejected with the same reason. Cleanup remains blocked: `.pytest-tmp`, `.pytest-tmp-2`, `.pytest-final-root`, `.pytest-final-code`, and `.pytest-final-mutation` remain under `code/tests/` as untracked test artifacts.
- ffprobe was already installed; real sample video timestamps were checked. If ffprobe is absent or fails, C11 reports that verification failed rather than silently passing it.
- No commits, pushes, or publication were performed, as explicitly requested; the plan's commit instructions were not executed.

This is advisory local validation for independent review, not an official evaluator score.
