# Interview reference

## 20-second introduction

The agent reviews one client decision at a time. Python rebuilds the evidence available on the decision date and controls every budget and eligibility check. The model chooses which records, comparisons and assets to investigate, then explains the engine's plan. An independent evaluator recomputes the metrics and audits the resulting CSV.

## Implementation map

| Condition or value | Implementation | Why |
| --- | --- | --- |
| 500 independent requests | code/main.py main and code/runner.py run_batch | One checkpoint and plan per case. The writer emits the request order. |
| 8 investigative calls, 2 revisions, 13 model turns, 90-second case deadline | code/config.py and code/agent/loop.py run_case | Bound planning while allowing new tool choices after results. Provider calls receive the remaining deadline. |
| CaseRequest, CaseContext, CandidateMetrics and RequestPolicy | code/contracts/models.py and code/engine/db.py | Bind ad and delivery evidence to one request and use typed constraints before solving. |
| case_id to scope_id to delivery_id | code/engine/db.py load_case | Join ads by ad_id and reports by delivery_id. Peers are campaign-linked and read-only evidence. |
| Availability at or before as_of | code/engine/snapshots.py and code/engine/limits.py | Replace each delivery and metric snapshot with its latest visible version. An ad limit needs both publication and effectiveness by cutoff. |
| Spend divided by qualifying outcomes | code/engine/metrics.py pooled_metrics | Sum compatible matched deliveries first. For secondary rates, compare 100 times the numerator with the limit times the denominator before rounding. A pending numerator can still have a known denominator. |
| Cent precision with exact budget conservation | code/engine/allocate.py solve and code/output/contract.py | Rank by observed efficiency, outcome yield per dollar or net contribution per dollar. Clip to remaining scope and applicable ad limits. Fill residual eligible scope capacity from the next candidate. |
| Fixed options are indivisible | code/engine/allocate.py _bundle_solve and _economic_bookings | Enumerate compatible options, exclude overlap and check projected guardrails and signed amounts. The result distinguishes projected and observed counts. |
| Comparison ID plus arm label identifies the arm | code/engine/evidence.py comparisons and code/agent/tools.py | Require complete visible assignments. The same arm label can occur in different cases. A roster audit may prevent a pooled result. |
| Exact asset and timestamp | code/media/frames.py, code/agent/tools.py and code/agent/assemble.py | Probe original duration, cache extracted JPEG frames by asset hash and requested time, and check each timestamp against the linked asset or segment. Segment engagement and visual content describe different observations. |
| Proposed test uses residual rollout budget | code/engine/feasibility.py assess | Price both arms and fees. Include delivery and reporting time before claiming a date is feasible. |
| USD 0.68 pilot, 1.82 development, 5 final and 1.50 evaluation. USD 6 excluded reserve. | code/config.py, code/providers/ledger.py and code/providers/anthropic_provider.py | The lead approved two transfers from development to pilot. Serialize reservations across processes and reserve before each attempt. An uncertain request retains its reservation without fabricated usage. |
| Critical checks and semantic findings are reported separately | code/evaluation/evaluate.py and code/evaluation/checks | Read SQLite independently and evaluate claims against original records. Tests under code/tests/mutation inject incorrect budgets, dates, IDs, metrics, test terms and funding decisions. |
| Same code, data, model configuration and stage | code/runner.py fingerprint | Refuse incompatible checkpoints and serialize access to the trace directory. The final paid gate independently checks pilot evidence before provider construction. |

## Measured results and boundaries

- The worked fixtures match **37 of 37** engine allocations and residuals. They were inspected during development, so this is allocation regression agreement.
- The v10 offline rehearsal produced **500 deterministic passes** and 500 degraded traces with zero model calls. The original v9 paid run had **81 fallbacks**. Its retried version reduced them to 20. The strengthened evaluator found 11 critical failures in each preserved full CSV. Live acceptance of v10 awaits a qualifying pilot.
- Tests show that a model-compatible mock requests a follow-up when a real engine candidate is pending. Separate tests demonstrate a video-segment path and missing-media handling.
- The provisional NULL-cap rule uses the request budget or an applicable ad cap when the scope has no dollar limit. Explicit zero blocks funding. Positive fulfillment capacity has no inferred exchange rate.
- Some creative-restricted, indivisible or unresolved-cohort requests need further policy interpretation. The offline fallback withholds uncertain rollout. Live multimodal reasoning and general claim entailment still require review.

## One verified debug story

**Two sample cases, two empty fallback rows** were emitted on the first integrated smoke test. The production facade created a SQLite connection on the main thread, then used it in the thread pool. Worker-local read-only connections restored both cases. The full baseline subsequently exercised the same entry point on 500 cases.

**Twelve pending denominator discrepancies** were detected by the independent evaluator. The agent had made both count fields null when the numerator was pending. The metric engine now preserves a known denominator while leaving the rate and limit check unknown. The rerun passed the metric check for all 500 cases.

Claude Code generated the initial orchestration scaffold. Prior Codex sessions generated the work-order engine and evaluator. The takeover preserved those implementations, integrated them and verified the corrections above. No claim of manual authorship is made.

**Twenty requests use current signed reservation records.** In code/engine/economics.py and code/engine/allocate.py, the price and contribution come from the current placement/ad quote and each quote is evaluated as a full booking. Compute projected whole outcomes as floor of the quote price times historical qualifying outcomes divided by historical spend. For net contribution, multiply the count by contribution less incentive and subtract the quote price. The independent check rebuilds the eligible offers and refuses a partial booking. This corrected 19 offline allocations and verified why the remaining request should retain its budget.

**The USD 120 account-wide booking was still invalid under a separate 12% market cap.** In code/engine/allocate.py the explicit local cap is now applied to the unrounded projected numerator and denominator for each funded market even when the model omits the corresponding policy field. The recorded failing policy replays to USD 42 Seattle plus USD 58 Boston, retaining USD 20. The independent evaluator first detected this in the live pilot. Actual cumulative pilot spend was USD 0.235613215 and the paid final gate remained closed.

**A served window ending at 5.2 seconds missed the signed creative cue.** In `agent/tools.py`, `t_submit_policy` now checks that an ad-specific view falls inside the reported served window when that window controls approval. `agent/assemble.py` checks the active approval citation. `evaluation/checks/coherence.py` checks the trace and source reports independently. We verified that the 4.30s and 5.10s frames still showed the prompt while the sibling delivery's 9.00s and 10.80s frames showed the populated schedule required by the current signed note. Visual interpretation remains model-assisted and independently reviewed.

**A confirmed zero qualifying count can coexist with a null CPA.** In `agent/tools.py`, the conditional test rule reads the candidate count. `agent/assemble.py` then requires or rejects the proposal. `evaluation/checks/comparisons.py` recomputes the count from the eligible deliveries and latest reported events. The relevant report replaced an earlier null with zero, so the test condition was already met.

**A USD 79 booking on a USD 79 cap has zero expansion room.** In `engine/allocate.py` headroom uses the new plan, shared scope cap, and applicable ad limit. In the worked example, the second scope receives USD 72 against USD 79, leaving USD 7. The pilot instead subtracted historical spend, so the strengthened evaluator now rejects that explicit expansion claim. `agent/assemble.py` writes the engine's calculation.

**Two optional frame calls follow the general limit only for current signed placement reviews.** In `agent/loop.py` the model retains control over tool order. The paid v10 run tried both required frames after eight general calls, and both were refused. Mock replay in v11 successfully inspected the served frame on both ads and used the current note to accept the eligible alternative. The updated behavior is verified offline. The live v10 pilot had zero fallbacks, 17 tool paths, 90 metered responses, 1,072,686 tokens, a 20.805-second median case time and USD 0.069623235 of metered cost. It did not pass the critical or semantic release gate under re-audit.

**Use `00:06.800` for 6.8 seconds.** In `agent/assemble.py` and `evaluation/checks/timestamps.py`, v12 checks the entire clock token. The accepted v11 allocation selected the source-verified creative but carried invalid references such as `06:800`. The re-audit found one critical failure. Corrected draft citations are accepted only when they match the observed frame or the named segment. The same pilot had 9/20 semantic passes, one fallback, 90 metered responses, and USD 0.073499895 in metered cost. The current v12 code is verified offline and the paid release gate remains closed.

**500 scored requests received live Haiku responses in 66 minutes and 40 seconds.** The v12 diagnostic used the same production runner at concurrency two and generated 500 checkpointed rows. Fifteen cases used fallback, and 2,242 responses used 23,819,963 tokens and USD 1.582657210 in metered charges. The original C9 evaluator flagged two cases that quoted a different ad from the same campaign for a proposed test. The corrected independent check requires attribution and matching catalogue text on those references, while timestamp checks retain exact asset association. The unchanged CSV passed all 500 critical checks on re-audit. Full-run semantic review remains unmeasured.
