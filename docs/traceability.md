# Traceability matrix — previous failures → prevention → location → test → verification

Source of failure modes: *Hackathon Feedback Analysis Report* (lead-provided) and the master specification.
"Verification" says how it is (or will be) shown in the submission. Rows marked **pending** are not yet verified.

| # | Previous failure | Prevention in this build | Code location | Test | Verification |
|---|---|---|---|---|---|
| F1 | Static, fixed-step LLM pipeline | Model chooses tools per case from tool results; only bootstrap and final validation are fixed | `code/agent/loop.py`, `code/agent/tools.py` | `tests/agent/test_loop.py::test_different_tool_paths_video_question`, `::test_followup_after_tool_result` | Pilot traces show different `tool_path`s (**pending** pilot) |
| F2 | Vague model-facing tool descriptions | Each tool states what it returns, when to use it, and its limits; tools bound to one case and cutoff | `code/agent/tools.py::definitions` | `::test_tools_cannot_escape_case` | Code review |
| F3 | One bad model reply kills the batch | Per-case try/except; bounded revisions; fallback to engine plan; runner-level last-resort empty plan | `code/agent/loop.py`, `code/agent/fallback.py`, `code/runner.py` | `::test_provider_exception_isolated_to_case`, `::test_malformed_then_exhausted_falls_back`, `tests/test_runner.py::test_case_exception_isolated_and_safe` | Degraded count in run summary and traces |
| F4 | No retries/backoff, no per-row time/cost cap | SDK retries (max 2, exponential) on 429/5xx; per-case wall clock 90 s; per-case cost ceiling $0.03; run-class and global ceilings | `code/providers/anthropic_provider.py`, `code/providers/ledger.py`, `code/config.py` | `tests/providers/test_ledger.py` (9 tests incl. concurrency, restart) | `usage_report.md` from ledger (**pending**) |
| F5 | Hallucinated / cross-case evidence ids | Evidence registry: only ids returned by tools for this case can be cited; rejected answers go back to the model | `code/agent/assemble.py::validate_final` | `::test_uncited_id_triggers_revision_then_accepts` | Evaluator C9 (**pending** WO-2) |
| F6 | Output contradicts itself (rationale vs decision) | Allocations always come from the engine; rationale that recommends an unfunded/blocked ad is rejected | `code/agent/assemble.py` | `::test_recommending_blocked_ad_rejected` | Evaluator C12 (**pending**) |
| F7 | Financial drift (LLM arithmetic) | All money/metrics in Python `Decimal`; pooled sums; model never writes amounts | `code/engine/*` (WO-1), `code/agent/assemble.py` | WO-1 engine tests | Evaluator C2/C4/C7 + mutations (**pending**) |
| F8 | Modifiers applied after the decision | Request-specific policy (closed scopes, exclusions, bundles, min outcomes) is parsed and validated first; the engine solves with it | `code/agent/policy.py`, `engine/allocate.py` | `tests/agent/test_policy.py` | Sample regression (**pending**) |
| F9 | Prompt injection via data | Question/copy/brief delimited and labelled as data; policy fields need verbatim question spans; ids must belong to the case | `code/agent/prompts.py`, `code/agent/policy.py` | `test_policy.py::test_injection_does_not_create_policy`, `::test_unknown_ids_rejected` | Adversarial fixtures (**pending** WO-2) |
| F10 | Fabricated media observations/timestamps | Missing media returns `media_unavailable`; timestamps checked against video duration/segments; frames carry ms | `code/media/frames.py`, `code/agent/assemble.py` | `tests/media/test_frames.py`, `::test_missing_media_reported_unavailable` | Evaluator C11 (**pending**) |
| F11 | Tuning on the reporting set | Samples are contaminated dev fixtures (D-002); pilot cases logged with reason; no per-case rules | `docs/decision_log.md` | — | Inspected-case log (**pending**) |
| F12 | No deterministic baseline | `--offline` mode = engine-only baseline on the same cases | `code/main.py` | — | Baseline vs agent comparison (**pending**) |
| F13 | No reproducible evaluation script | One CLI: `python code/evaluation/main.py ...`; evaluator does not import the engine | `code/evaluation/` (WO-2) | `test_evaluation_does_not_import_engine` (**pending**) | `evaluation/evaluation.md` |
| F14 | Mixed run configurations / duplicate rows after crash | Fingerprint (model, prompt hash, code rev, dataset hash, run class) per trace; mismatch aborts; atomic trace writes | `code/runner.py` | `tests/test_runner.py` (5 tests) | Gate condition "config frozen" |
| F15 | Spending past budget | Reserve-before-dispatch ledger, persisted; unsettled reservations still count after restart; gate before final run | `code/providers/ledger.py`, `code/tools/gate.py` | `test_ledger.py`, `tests/test_gate.py` | Ledger totals in `usage_report.md` |
| F16 | Vague AI-collaboration prompts | Work orders with objective, owned files, contracts, invariants, acceptance, tests, evidence | `D:/Project/orch-workorders/` (outside repo), `docs/superpowers/plans/` | — | `log.txt` |
| F17 | Interview: narrative-first answers | Interview reference with exact values first | `docs/interview_reference.md` | — | **pending** |

## Takeover verification

| Prior failure | Prevention in the integrated code | Regression or observed result |
| --- | --- | --- |
| Fixed agent path | Agent tool loop reacts to evidence, with separate offline fallbacks | Mock video path and real-engine pending follow-up passed. Paid path unmeasured. |
| Vague tool or invalid arguments | Case and cutoff bound in the registry. IDs and timestamp lists validated. | Tools cannot escape case, cross-asset timestamp rejection and actual FFmpeg tests passed. |
| Model and batch single-point failure | Per-worker SQLite, bounded turns, per-attempt ledger reservation and case isolation | Worker affinity reproduction fixed. Provider exception, turn budget and 500-case resumed output passed. |
| Fabricated and mismatched evidence | Whole A/B assignment association, scoped arm labels, asset-specific references | Same-campaign foreign comparison, future arm, bad source and cross-asset tests passed. |
| Financial and metric drift | Cent precision, exact conservation, current caps, pending denominators and independent integer boundary checks | Cent and negative contribution tests passed. Rerun moved C7 from 12 failures to zero. |
| Weak independent evaluation | Separate read-only reconstruction, named mutations and explicit semantic rubric | 500/500 deterministic checked, 220 suite tests passed, semantic reviews unmeasured. |
| Misleading benchmark | Declare all samples development fixtures and baseline degraded | 37/37 allocation agreement only, scored baseline 500 degraded traces. |
| Missing or inauthentic logs | Append-only log, six prior JSONL exports validated and redacted copies | Prior ZIP integrity verified. Active export must close. |
| Architecture drift | Preserve the approved hybrid architecture and record trade-offs D-010 through D-014 | Updated design, release gate and clean extraction reproduction. |
| Weak interview ownership | Exact value, implementation location, justification and reproducible debug stories | Interview reference describes integrated code and measured results. |

The December 13 signed-quote regression adds direct coverage for financial drift and incomplete use of evidence. The engine reads an eligible placement's current signed price and per-ad contribution. The independent evaluator rejects the mutated partial booking and changed outcome forecast. The scored-input offline rerun changed 20 rows with 500/500 deterministic passes.

Live pilot regressions added two further checks. A case-specific market cap is now mandatory in the bundle engine when explicitly stated in the question, even when omitted from the proposed policy. An omitted literal decorative glyph and a matching catalog-ID annotation no longer prevent citation of the catalog's actual words. The recorded tool-call replay caught the previous behavior, accepted the repaired peer proposal and selected the feasible bundle. It passed the 16 deterministic checks without model calls.

| Prior failure | Prevention in the current code | Actual verification |
| --- | --- | --- |
| Citing stale creative clearance or inspecting the wrong asset | Current limit, exact asset and served-window check in `agent/tools.py` and `agent/assemble.py`. Degraded path in `agent/fallback.py`. Independent trace and limit check in `evaluation/checks/coherence.py`. | Synthetic tests rejected old clearance, a wrong asset and a wrong timestamp, and accepted the correct funded window. The evaluator re-audit detected the C5 approval failure. |
| Confusing an unavailable ratio with a pending count | Conditional follow-up tool result and final validation in `agent/tools.py` and `agent/assemble.py`. Independent count check in `evaluation/checks/comparisons.py`. | Synthetic tests rejected pending, positive and contradicted zero claims. The amended evaluator independently flagged C5's settled-zero contradiction. |
| Claiming release by combining incompatible evidence | Preserve both full v9 runs and their fingerprints. Rebuild each original CSV via the checkpoint writer, and run the amended evaluator on preserved rows. | An exact full-row replay succeeded for each archived run. Both recorded runs had 11 critical failures under the stronger independent checks. The v10 offline run passed 500/500 critical checks and the 237-test suite. The paid gate remains closed. |

| Prior failure | Prevention in v11 | Actual verification |
| --- | --- | --- |
| Mistaking historical spend for post-rollout booking capacity | `engine/allocate.py` computes headroom from the proposed plan. `agent/assemble.py` writes it. `evaluation/checks/coherence.py` independently checks cap consistency. | The amended evaluator detected the live false expansion. The original sample now explicitly reports USD 0 in the Northeast and USD 7 in the West Coast, and the synthetic regression rejects the incorrect calculation. |
| Spending the tool budget before collecting required media | Bounded optional frame allowance for current placements in `agent/loop.py`. | A mocked loop processed both recorded frame requests after the general budget and reached a valid source-backed allocation using real frames and a simulated response. The isolated unit fixture rejected the third extra call. |
| Omitting the incentive from net-value reasoning | `agent/assemble.py` writes the signed contribution, incentive and net projection. | The signed-reservation regression verified the same figures as the structured quote evidence. |

| Prior failure | Prevention in v12 | Actual verification |
| --- | --- | --- |
| Silently accepting an invalid timestamp token or rejecting a citation without explaining the source bounds | Full-token checks in `agent/assemble.py` and `evaluation/checks/timestamps.py`. The validator gives the supported segment boundaries or the viewed frame and its ad ID. | The reason for one critical v11 failure is reproduced. Replays on stored media calls rejected the two invalid citation patterns and accepted source-matching corrections. |
| Dropping explicitly requested catalogue copy while fixing a different error | `agent/assemble.py` requires a genuine source quote for each funded ad when the request explicitly asks for actual copy. | The prior paid answer is rejected for missing both. Mock replay accepted the correct cited text. The full suite passed 243 tests and the v12 offline run passed 500 critical records. |
