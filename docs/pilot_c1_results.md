# Pilot C1 (prompt v8) — results and gate verdict

Run by Claude Code takeover, 12–13 Dec 2026. Evidence: `.takeover/pilot-c1/` (git-ignored; traces, CSVs, logs, `eval.md`, `eval.json`).
Commands: `main.py --run-class pilot --concurrency 4` on the 10 sample IDs (`--sample`) and the 6 scored smoke IDs
(case_170, 227, 282, 293, 442, 581), same fingerprint (model claude-haiku-5-5, effort low, prompt v8, one fingerprint across all 16 traces).
Scored IDs inspected: the six above, as authorized; no case-specific tuning was done.

## Measured
- 16 cases, 80 paid responses, metered spend $0.054219 for this run; pilot stage total $0.289834 of $0.50 (ledger, 6 unsettled reservations still counted). Final stage: $0 spent.
- Independent evaluator (`code/evaluation/main.py`): **16/16 deterministic critical passes**.
- Median case time 30.2 s; 16 distinct tool paths (adaptive).
- Projection to 500 cases with 30% margin: ~$2.20 (≤ $5).
- Pre-pilot: `python -m pytest code` = 229 passed (fresh run before spending).

## Gate result: FAIL (final run NOT started)
- **Fallback 3/16 = 18.75% > 10%.**
  - case_01 and case_32: `BudgetExceeded` — the per-case $0.03 cumulative stage ceiling was already largely consumed by earlier pilots of the same cases (headroom ~$0.005–0.007). An artifact of re-running the same cohort, not model weakness; but it still counts under the gate as measured.
  - case_581: `APITimeoutError` (SDK timeout 60 s, 4 calls) — transient/provider.
- **Semantic review not complete** (0 of 16 formally graded). Spot reading of rationale text raised concerns, not graded as verdicts: case_12's rationale says it "did not see the ad_53 Midwest candidate row ... not independently verified" (hedged, weak explanation though allocation passed all checks); case_17's claim about which ad's image names the parlour needs visual confirmation. Without 16/16 semantic passes the ≥95% gate cannot be satisfied.
- No `release-evidence.json` was built; `tools/gate.py` was not invoked for a pass because two conditions are known failed.

## Known limitation
`EXPLICIT_LOCAL_CAP` (engine) and its evaluator twin match one phrasing ("N% … cap in every funded market/scope"). Other phrasings of per-market caps would be missed by both. Covered by test_allocate; documented, not generalized.

## Options for the lead (no spend taken)
1. Approve a clean pilot on fresh pilot_cases.md IDs (headroom ~$0.21; ~$0.004–0.01/case) — needs your OK since the approved cohort is the 16 above.
2. Approve raising the per-case stage ceiling for retry of case_01/32/581 only.
3. Ship the offline rehearsal baseline (engine-only, 500/500 deterministic passes) as the fallback submission — clearly not an LLM-agent run.

# Pilot C2 (option 1: fresh IDs from docs/pilot_cases.md, same v8 fingerprint)

Approved by lead ("go with option1"). Cases: first 16 not-yet-run IDs in list order, no selection by outcome:
case_635, 322, 365, 52, 597, 466, 516, 550, 180, 212, 222, 390, 562, 438, 162, 568. Evidence: `.takeover/pilot-c2/` (ignored; includes `review.txt`).

- 0/16 fallbacks. 16/16 independent deterministic critical passes. Cost $0.0405 for the run (pilot stage total ≈ $0.330 of $0.50). 229 tests still pass.
- Semantic review (me, reading each output against its request, ad_limits rows and the trace; not a full SQL re-derivation of every figure): **15 pass, 1 fail = 93.75% < 95% gate.**
  - **case_162 FAIL**: rationale says ad_75 is "the only candidate" with the consideration-page limit and that ad_76's limit "could not be read". In `ad_limits.sqlite` ad_76's visible (2026-04-23, as_of 04-24) row carries the same consideration-page note as ad_75's, so the claim is unsupported. It also recommends changing the image title to the E-Tech label although the visible limit note says the picture may carry the generic Kangoo Van title — contradicts the evidence.
  - Minor hedges, graded pass: case_635 (raises an irrelevant unreconciled ad_140 ceiling), case_222 / 516 (state net-unit definition unverified; honest), case_12-type hedges did not recur.
- Gate verdict: **FAIL on semantic ≥95% (15/16)** with fallback 0%, projection ≈ $2.1–2.2 at 500 cases w/ 30% margin. Final run NOT started. No code changed after the pilot, so this fingerprint remains the one measured.

## Decision needed
A single semantic miss on 16 cases decides the gate. I did not tune on case_162 (per-case tuning is prohibited). Options: (a) approve another fresh 16 from the remaining 8 + new IDs (headroom ≈ $0.17; combined 32-case cohort would be 31/32 = 96.9% if it adds no misses — but that is a cohort choice you must authorize), (b) a general fix to how limit notes are presented to the model (then a fresh fingerprint and a fresh pilot), (c) ship offline baseline.

# Pilot C3 (option 1 executed: 16 more cases, same v8 fingerprint)

Selection (fixed before running, no outcome peeking): the 8 unrun IDs left in pilot_cases.md (179, 272, 586, 81, 626, 474, 621, 395) + 8 drawn by `random.Random(20261212).sample` from scored IDs not in the ledger and not previously debugged (291, 313, 300, 169, 214, 548, 525, 427). Evidence `.takeover/pilot-c3/` (ignored).

- 2/16 fallbacks (case_300, case_427, both `validation_failed` after max revisions); combined C2+C3 fallback 2/32 = 6.25% (≤10% OK). 16/16 deterministic critical. Pilot ledger ≈ $0.3752 of $0.50; final $0.
- Semantic review (read against request, rationale, trace): **13/16 pass; 3 fail.**
  - case_300 (fallback): request asks for one peer-creative idea with cited detail; the fallback omits it. The model's earlier drafts were rejected by validators ("call submit_policy first", "call get_comparisons", "add a peer-idea recommendation") and it ran out of revisions.
  - case_427 (fallback): the model's rejected answer was good but used a non-canonical arm labelling ("arms must be exactly ['arm_01','arm_02']"), rejected twice; fallback omits the claim/repeat-where answer the request asks for.
  - case_525: the account note says recommend a follow-up test only if ad_107's cohort settled at zero; the rationale itself says the trigger is not met yet it still emits a (on-hold) proposed comparison. Contradicts the instruction.
- Combined semantic score: C2 15/16 + C3 13/16 = **28/32 = 87.5% < 95%. Gate FAIL.** Final run NOT started.

## Root-cause observation (general, not per-case)
Both C3 fallbacks are good-model-answer-lost-to-validator cases: validator feedback consumed the revision budget (`max_revisions=2`) and the fallback is, by design, thin on interpretive asks (peer idea, claims). A general remedy is to (a) raise the revision budget / merge all pending validator errors into one message, and (b) make arm-label validation feedback prescriptive. That changes the fingerprint, so it requires a new pilot and your approval of the spend (pilot headroom now ≈ $0.125, enough for ~16 cases only at the margin).

# Pilot C4 (prompt v9) — gate OPEN

General changes (commit 81fc087, no per-case logic): prescriptive arm-label validator message, MAX_REVISIONS 2→4, prompt v9 (exact arm ids; read get_limits rows for every candidate before calling a note missing; honour conditions on follow-up tests). Tests: 230 passed.
16 fresh seeded IDs (`random.Random(20261213)`, excluding all previously run/debugged): case_306, 351, 307, 458, 423, 497, 614, 419, 94, 190, 115, 346, 250, 328, 617, 183.
- 0/16 fallbacks; 16/16 independent critical; 71 paid responses; $0.0475; 11 distinct tool paths; semantic 16/16 (my review; same agent that made the fix; reading-level, not full SQL re-derivation; `.takeover/pilot-c4/semantic_reviews.json`).
- `tools/gate.py`: all 9 conditions PASS; projection 500 x $0.00297 x 1.3 = $1.93. Pilot ledger $0.4227/$0.50.
- Caveat: one 16-case cohort; v8 on 32 cases scored 87.5% semantic. Expect some semantic misses in the 500.
- Final run launched at the lead's instruction ("launch yourself"): `main.py --run-class final --gate-evidence .takeover/pilot-c4/release-evidence.json --trace-dir .takeover/final-r1/traces --out output.csv --concurrency 4`.

# Final run r1 (prompt v9) — completed, with a high fallback count

`.takeover/final-r1/` (ignored): 500 traces, one fingerprint, `output.csv` written (500 rows). Independent evaluator: **500/500 deterministic critical passes**. Metered final spend $1.3681 (1,988 paid responses); pilot stage $0.4227; 23 unsettled reservations remain counted by the ledger.
- **Degraded (fallback engine plan) 81/500 = 16.2%**: RateLimitError 62, validation_failed 8, APITimeoutError 5, BadRequestError 3, no_submission 3.
- 62 of the 81 are provider rate-limit errors at concurrency 4 (transient infrastructure, not model quality); the pilots never saw them. Fallback rows are numerically valid but omit interpretive answers.
- Not done: semantic review of the 500 (only the 16-case pilot was reviewed); the 3 BadRequestError cases (all after get_video_segments) not yet diagnosed.

# Final run r1 after reruns (same v9 fingerprint)

Rerun of 65 degraded traces (62 RateLimitError + 3 BadRequestError; originals preserved in `.takeover/final-r1/degraded-before-rerun/`) at concurrency 2, then case_614 once more. Result: degraded 20/500 (4.0%: 9 validation_failed, 6 timeout, 4 no_submission, 1 BadRequest); final cost $1.556; evaluator **499/500 critical**.
- BadRequestError diagnosis: the model occasionally emits a call to a tool we never offered (`tool_search_tool_regex`); replaying that turn returns HTTP 400 "Tool reference ... not found". Intermittent (case_126 and case_128 succeeded on retry; case_414 reproduced). ~0.6%.
- **Critical failure case_614 (C12)**: rationale says "I would fund ad_21" while the engine allocated ad_23. Production validator only matched sentence-initial "fund ad_x"; evaluator caught it. Fixed generally in commit after r1 (mid-sentence/negation-aware match, message tells the model to use excluded_ad_ids). 231 tests pass. **This changes the code fingerprint**, so r1 cannot be resumed or mixed with new traces.
- Pre-fix backup: `.takeover/backups/pre-fix-20261213-051751.zip`.
