# Decision Log

Append-only. Each entry: ID, date, status (proposed / accepted / superseded), decision, evidence, owner.
The technical lead (human) is the final decision owner; entries marked `proposed` are not yet approved.

## Data facts verified on 2026-12-12 (read-only profiling)

| Fact | Evidence |
|---|---|
| `case_scopes.case_id` binds each client scope to exactly one case; 537 case_ids = 500 scored + 37 sample | profiling script; 0 cases without scopes |
| Peer scopes have `case_id`, `eligible`, `max_spend_usd` all NULL (45 rows); all 45 peer-ad deliveries sit on them | `CHECK` constraint + counts |
| 1–4 scopes per case; 1–5 deliveries per scope | counts |
| Every request's `success_event` and `secondary_metric` appear in its own deliveries' reports | 0 misses across 537 cases |
| Sample and scored metric/event names differ for the same campaign | e.g. campaign_04 `gift_claim_rejection_rate` (sample) vs `rejected_eligible_area_claim_rate` (scored) |
| Reports after `as_of` exist for case deliveries: 54 outcome rows, 71 secondary rows; 0 deliveries after `as_of` | profiling |
| Multiple snapshots: outcome (delivery,event) groups with 2 rows = 165, 3 = 2; secondary 2 = 75, 3 = 1 | `UNIQUE(delivery_id,event,reported_on)` |
| Pending rows: outcome `count IS NULL` 62, secondary `numerator IS NULL` 77; `settles_on` gives expected date; no zero denominators in data | profiling |
| `ad_limits` versioned: 174 (scope,ad) pairs with 3 rows, 20 with 2; 68 rows with `effective_on != reported_on` | profiling |
| `ab_tests`: 98 comparisons, all 2-arm; 14 arms span 2 deliveries (pooling needed) | profiling |
| `video_segment_metrics` covers 270 deliveries | profiling |
| Media: 121 jpg, 92 mp4; 8 campaign ads have empty `media_path`, 3 have NULL copy | profiling |
| Sample worked plans add `spend_usd`, `qualifying_outcomes` to decision metrics and `reason`, `source_id` to creative recs; evidence `source_id`s include `case_XX`, `scope_XX`, `delivery_XX` | sample_output.csv key census |

## Decisions

### D-001 (proposed, 2026-12-12) — Deterministic core owns allocation arithmetic
Scratch baseline reproduced 35/37 sample allocations exactly; misses were one identifiable rule (fill scope remainder with next-best ad when an ad limit binds). Proposal: SQL/Python owns snapshot selection, metrics, caps and allocation; the model owns question interpretation (request-specific overrides), investigation path, creative/comparison reasoning and prose. Owner: lead to approve.

### D-002 (proposed, 2026-12-12) — Sample contamination disclosure
All 37 samples (inputs and worked outputs) were inspected during discovery. No untouched held-out split exists; any sample-based metric must be reported as "development set, contaminated". Synthetic/adversarial cases serve as the independent suite. Owner: lead to acknowledge.

### D-003 (accepted by lead, 2026-12-12) — Model API budget $15 total
Lead set a hard total of $15 in Console credits. Default model: claude-haiku-5-5 (cheapest current Claude model). Cost controls: deterministic Python owns arithmetic and allocation; prompt caching; Message Batches where the loop allows; per-run hard cost ceiling enforced in code. Proposed split (to confirm): pilot ≤ $0.50, development runs ≤ $1 each, final 500-case run ≤ $5, evaluator judge ≤ $2, reserve ≥ $3. Any paid run requires a cost estimate first.

### D-004 (accepted by lead, 2026-12-12) — Modified Option A with conditions
Lead approved Option A (deterministic Python engine + bounded, genuinely adaptive LLM tool loop) subject to conditions: budget split pilot ≤ $0.50, development ≤ $2, final run ≤ $5, AI evaluation ≤ $1.50, reserve $6 (supersedes the split proposed in D-003; reallocation needs lead approval); a persistent thread-safe cost ledger that reserves worst-case cost before dispatch; no paid call without the lead's approval of an estimate; a provider abstraction (no hard coupling to one model); model chosen from a measured stratified pilot, not price alone; Python authoritative for cutoff, snapshots, eligibility, metrics, economics, budget, caps, allocation, evidence IDs and validation; 35/37 recorded as exploratory allocation agreement only; samples are contaminated development fixtures; an independent evaluator with a mutation suite; bounded retries, per-case isolation, fallback that never fabricates or overspends, checkpoint/resume with config fingerprints; ownership Claude = agent/orchestration/tool descriptions/prompts/provider/multimodal/integration, Codex = SQLite retrieval/snapshots/metrics/allocation/evaluator/mutation tests; separate branches/worktrees; a traceability matrix and interview reference. Approval does not cover every technical detail or any paid execution.

### D-005 (2026-12-12, fact) — Deadline and verified environment
Official pages: challenge ends 13 Dec 2026 12:30 UTC; AI interview must start after final submission and before 13:30 UTC; weights 30% code / 30% output / 30% interview / 10% transcript. Claude pricing verified on platform.claude.com (Haiku 5.5 $0.10/$0.50 ≤100K prompt, 5x above). Codex CLI is logged in using ChatGPT (not billed to the $15). Pair $30 credits appear only in the Pair gist; usable-from-code status is unverified and not relied on. Design compressed to fit ~22 h (spec §9–§10).

### D-006 (proposed, 2026-12-12) — Temporal rules T1–T4
Latest visible snapshot supersedes (counts can decrease, e.g. 140 → 70); a pending latest-visible row means pending even if a later confirmed row exists; limit rows visible by reported_on ≤ as_of, applicable = latest effective_on ≤ as_of; "Next release" rows are future limits. T1/T4 to be confirmed against samples in M1.

### D-007 (lead-approved provisionally, 2026-12-12) — NULL scope cap
An eligible scope with `max_spend_usd` NULL has no scope-level cap; spend is still bounded by the applicable ad limit, the request policy and the remaining budget. An explicit 0 cap means zero spend. Recorded as an assumption: the engine keeps `allocate.NULL_SCOPE_CAP_MEANS_UNBOOKABLE` as a switch so the alternative reading can be tested, and any contradicting evidence (brief text, sample gold) must be investigated and logged.

### D-008 (lead, 2026-12-12) — Final-run gate and run budget
The final 500-case run starts only if every gate condition holds: deterministic invariants at 100%; critical mutations detected; sample regression passing or discrepancies documented; semantic checks at ≥95%; pilot fallback rate ≤10%; projected final cost (with retries and margin) ≤$5; checkpoint/resume verified; global and per-case budget enforcement tested; model, prompt, config and code revision frozen; no open critical defects. The aggregate score never overrides a failed invariant. The emergency reserve is not spent automatically. Haiku pilot ≤$0.50 approved; a Sonnet comparison needs separate approval.

### D-009 (agent's call, 2026-12-12) — Agent boundary
The agent reaches the engine only through `agent/engine_api.py` (EngineAPI protocol), so the agent loop is tested offline against a stub while Codex builds the engine. Allocation amounts always come from the engine; the model's final answer carries only comparisons, creative recommendations, evidence notes and rationale, which are validated against the case's evidence registry before acceptance.

### D-010 (implemented, 2026-12-12) — Integrate work orders in the submission checkout

Both work orders had usable implementations in uncommitted worktrees. Copied their whitelisted source, tests and handoff reports into feat/agent and preserved the original trees. The first two-case CLI run then exposed SQLite thread affinity. Engine now lazily creates one read-only connection per worker thread. The trade-off is one coordinator connection per worker within the batch concurrency limit. The reproduction is T-01 in the takeover review.

### D-011 (implemented, 2026-12-12) — Case membership and cohort reconciliation precede aggregation

The original comparison query admitted same-campaign assignments from other cases and could shrink an arm by filtering rows first. The engine now retrieves complete assignments and checks every delivery against the case evidence universe and cutoff. Explicit overlap and unlinked-roster findings leave pooled results unavailable and preserve delivery-level arm results. The evaluator reconstructs those results separately. A published preliminary count remains pending until its explicit settlement date.

### D-012 (implemented, 2026-12-12) — Conserve money at cent precision

The historical sample convention floored amounts to dollars. All samples are integral, so they cannot establish a whole-dollar restriction. Floor caps to cents and conserve the emitted residual exactly. Nonpositive historical net contribution cannot authorize ordinary proportional spending. Explicit fixed bookings retain their signed amounts. Seventeen capacity rows were zero with zero dollar limits. The only positive capacity row also had an explicit dollar cap. A conversion from positive capacity to dollars remains unverified.

### D-013 (implemented, 2026-12-12) — Durable dispatch reservations and a paid gate

The process-local lock could double-book credits across processes. A companion SQLite lock now serializes JSONL transactions across ledger instances without discarding earlier entries. The SDK makes no implicit retries. Each attempt reserves a conservative prompt and completion estimate before dispatch, and unknown-charge attempts retain their reservations. Counting tokens adds a provider request per turn and provides an input estimate that includes images. A paid full run checks matched pilot verdicts, explicit semantic reviews, cost projection and source fingerprints. The CLI defaults to offline.

### D-014 (implemented, 2026-12-12) — Separate artifact rehearsal from paid evidence

The runner fingerprints executable source, configuration and modality inputs by content and serializes checkpoint access. The packager checks every output row against its trace and independently evaluates the results. Offline traces preserve engine decisions and carry a degraded status. No application credentials were available, so the takeover made zero paid calls. The official export procedure requires the active coding session to close before its completed trace can be archived.

### D-015 (implemented, 2026-12-13) — Price signed reservations from current ad-limit evidence

The inherited reservation policy asked the model for one contribution value. Ten scored net-contribution requests have no value in the request row, and their current signed ad-limit records can give a different value for each ad. Ten other requests ask for the larger whole-outcome projection at a signed indivisible price. The generic historical ranking could not answer either group.

The engine now verifies the signed quote against its current monetary limit, checks settlement, eligibility and available budget, and compares each full reservation using its own price and terms. It emits a projection linked to the quote. The independent evaluator reconstructs the alternative set and optimal admissible choice directly from SQLite and rejects partial bookings or altered outcomes. This applies only to the two observed signed reservation contracts. Other fixed bookings still require verified option terms.

### D-016 (implemented, 2026-12-13) — Verify live response coverage and canonicalize signed-quote reasoning

Live pilots exposed missing requested structured test proposals, a missed stated per-arm price, a signed-quote rationale that contradicted its allocation, and an image-arm reversal. The updated loop returns field-specific errors and applies checks to explicitly requested proposal and media work. Python assembles signed-quote explanations from the same verified choice and forecast sent to the output writer. The evaluator independently rejects prose that withholds the full budget despite a positive allocation. These narrow guards increase evidence collection on requests that explicitly need it and keep the planning loop dynamic.

### D-017 (implemented, 2026-12-13) — Apply stated market caps without model extraction

The live release evaluator caught a 15% local forecast under an explicitly stated 12% market cap. The policy's optional local-cap field was absent, and the reported account-wide total of 10% still passed. The bundle engine now enforces the stated local cap for each market as an independent constraint. The recorded policy reproduces the fault on the earlier release and yields the feasible bundle on the corrected code. The final remains gated pending live and semantic verification of the corrected fingerprint.

### D-018 (implemented, 2026-12-13) — Check current placement evidence before committing spend

The old release relied on the historical winner and allowed an approved creative to be inferred even after the applicable footage request was refused. C5 funded a delivery window that lacked the element required by the visible signed note. Keep the dynamic media path and require the applicable note, the exact asset and, for served-window requests, a frame in the correct case/ad/scope delivery window. A funded response cites the applicable approval and describes how its asset meets it. When the workflow degrades before a complete decision, the budget remains available and observed comparison results can still be reported. This adds evidence calls to relevant requests and can withhold spend when media is missing. Visual entailment still needs independent semantic review.

### D-019 (implemented, 2026-12-13) — Gate a conditional follow-up on the outcome count

The proposal validator previously matched the words requesting a test without checking the condition. The model also treated a null cost per outcome as an unknown qualifying count. For an explicitly named settled-zero gate, the tool reports the trigger from the eligible candidate outcome count. A confirmed zero opens the proposal even when the cost per outcome is undefined. Missing, pending and positive outcomes keep the proposal ineligible. The independent evaluator checks the gate against the applicable reports. This covers the observed explicit gate syntax.

### D-020 (lead authorized, 2026-12-13) — Transfer USD 0.10 from development to pilot

After the measured C5 failure, the lead asked to proceed with the pilot or final rerun in reply to the proposed USD 0.10 transfer. The pilot ceiling is USD 0.60 and development ceiling USD 1.90. The final ceiling remains USD 5.00, selective evaluation USD 1.50 and emergency reserve USD 6.00. The original ledger, USD 0.03 cumulative stage cap per case, and all final release gates remain in force. With previous pilot spend and reservations, USD 0.106204155 is available for qualifying v10. The observed C5 mean plus 30% margin projects about USD 0.0743 for 20 cases. The stage balance is the hard upper bound for new pilot spend and reservations.

### D-021 (implemented, 2026-12-13) — Derive post-rollout headroom and keep signed economics explicit

The paid pilot confused historic delivery spend with newly planned spend. For an explicit future booking expansion, calculate remaining room against both the scoped ad limit and the shared scope cap after posting all rollout allocations. Only the engine states these amounts. The evaluator checks contradictory expansion claims and independently reconstructs the figures. For signed net-value bookings, the canonical rationale also names the signed contribution and incentive. The source figures are already required to calculate each reservation and introduce no extra model calls.

### D-022 (implemented, 2026-12-13) — Keep bounded visual verification available for current placement decisions

Read-only metrics, limits, briefs and copy used the entire general tool allowance before a live pilot could inspect the required footage. For a request governed by a current creative handoff, allow two independently counted media calls and extend the corresponding model-turn bound. The planner still chooses whether and when to inspect assets. The general tool limit, wall time, output-token limit, cost ledger and degraded plan remain authoritative. The trade-off is up to two extra visual retrievals for that class of request. A live cost and semantic review is required on the updated fingerprint.

### D-023 (lead authorized, 2026-12-13) — Transfer USD 0.08 for v11 qualification

The lead approved the explicit USD 0.08 transfer from development to pilot. The pilot ceiling is USD 0.68 and the development ceiling is USD 1.82. The final, evaluation and reserve amounts remain USD 5.00, USD 1.50 and USD 6.00. The original ledger leaves USD 0.112845045 available in pilot after existing reservations. Repeating the unchanged 20-case cohort is projected at USD 0.090510206 with 30% margin, based on the v10 measured spend. The released configuration uses Claude Haiku 5.5, low effort and concurrency two. All paid final gates still apply to the resulting v11 fingerprint.

### D-024 (implemented, 2026-12-13) — Parse full video references and require requested catalog quotes

A v11 decision had the right rollout and wrong video timecodes. The timestamp matcher extracted valid-looking substrings or skipped invalid colon-separated tokens. The v12 writer and independent evaluator require the whole clock token to be valid. If a citation does not match, the validator provides the permitted interval for that segment or a known viewed time with the ad ID. Exact copy requested for a funded placement must have a genuine selected catalogue quote. These checks cover the observed evidence omissions. Broader explanation coherence remains a separate semantic review.

### D-025 (lead authorized, 2026-12-13) — Separate online diagnostic on all 500 cases

The lead explicitly approved a 500-case v12 Haiku diagnostic before paid release qualification, with results separate from submission files. The local driver uses the scored dataset, production agent, checkpoint runner, provider and original final-stage ledger. It runs with concurrency two and marks each checkpoint with a diagnostic purpose in its fingerprint. Normal release checks and the recognized release fingerprint remain in force. The diagnostic produces its own CSV and independent reports under `.takeover/v12-online-diagnostic/`.

### D-026 (implemented, 2026-12-13) — Verify attributed catalogue comparisons in the evaluator

C9 rejected any recommendation tied to a different same-campaign ad, including literal catalogue wording that was attributed to its actual source and used in a future test on the target. Verify the source ID, explicit attribution, proposed-test context and the actual words before accepting a cross-ad copy reference. The video association rules and normal case evidence boundaries still apply. The evaluator correction does not change generation code or recorded rows. The archived diagnostic now passes all 500 critical checks under the updated evaluator, and its original 498-pass report remains available for audit.
