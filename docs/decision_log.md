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
