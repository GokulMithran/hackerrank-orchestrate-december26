# Campaign Allocation Agent — Design (Option A, modified)

## Takeover implementation status

The takeover preserved the hybrid boundary and integrated both work orders in the submission checkout. Python owns money and dates. The model chooses investigative tool calls and submits typed policy and explanatory content. Worker-local SQLite connections, complete comparison association checks, assignment audit handling, asset-specific evidence, cent precision, bounded model turns, cross-process spend reservations and content-based checkpoint compatibility supersede the draft details below. D-010 through D-014 record the evidence and trade-offs.

The evaluator reconstructs source metrics independently, emits one deterministic verdict per case and accepts separate evidence-based semantic judgments. Offline cases use the deterministic engine and carry degraded traces. The paid full CLI requires release evidence and matching configuration before dispatch. Paid pilots and the archived v9 full run have measured results in the takeover review. Prompt v10 added active placement approval, served-window checks and an explicit settled-zero follow-up check. Prompt v11 added deterministic post-rollout headroom and two optional frame calls for current signed placement reviews. Prompt v12 validates whole timestamp tokens, gives the exactly supported sources during revision, and checks for a grounded copy line when explicitly requested for a funded creative. D-018 through D-024 describe the changes, verified results and current ceilings. The v12 fingerprint awaits live qualification.

The numbered design history below reflects the draft prepared for review on 2026-12-12.
Companion: `docs/data_and_rules.md` (schema, temporal rules T1–T6, business rules B1–B14, ambiguities A1–A5). Decisions: `docs/decision_log.md`.

## 0. Verified facts that shape this design (checked 2026-12-12 ~14:15 UTC)

| Item | Finding | Source |
|---|---|---|
| Deadline | Challenge runs 12 Dec 12:30 UTC → **13 Dec 2026 12:30 UTC** (18:00 IST). AI interview must start after final submission and before **13:30 UTC**. Files lock after final submission. | hackerrank.com/hackerrank-orchestrate-december26 and the HackerRank help article |
| Scoring weights | 30% code, 30% output, 30% interview, 10% transcript ("may change between editions") | HackerRank help article |
| Provided credits | Official pages: only in-person Bangalore attendees get $100 of Codex credits. The Pair gist mentions $30 of Pair credits (Grok 4.7, GPT-6-Luna, GPT-6.2-Sol) inside the Pair browser environment. Neither official page mentions Pair, and nothing shows those credits can be called from our own code. **Not relied on.** | gist; official pages |
| Claude pricing | Haiku 5.5: $0.10 in / $0.50 out per MTok (prompts ≤ 100K tokens; **5× higher above 100K**), cache hit $0.01, Batch 50% off. Sonnet 5.5: $2 / $10. Opus 5.5: $4 / $20. No free tier; minimum credit purchase $5. Thinking tokens bill as output. | platform.claude.com pricing page |
| Model availability for your key | Not verified — no credentials configured yet. First check: free `models.list` call. | — |
| Codex CLI | `codex login status` → "Logged in using ChatGPT", so it bills the ChatGPT plan, not the $15. | local command |
| Submission format | Repo SUBMISSION.md and the help article agree: `code.zip`, `output.csv`, `chat_transcript.zip` (`log.txt` + `agent-trace.zip`). The gist's `transcript.zip` + `agent-traces.json` wording is ignored (A4). | repo, help article |

**Time is the binding constraint: about 22 hours remain.** The master spec is a superset; this design keeps everything the official contract requires plus the regression-prevention items with the highest value, and defers the rest (§10).

## 1. Intent

Recommend, for each of 500 requests, which eligible client ad/scope pairs to fund and how much, using only evidence available at `as_of`. Respect budget, caps and the secondary limit. Explain the decision with checkable citations, and propose or analyse A/B tests and creative edits where the question asks. Build it so that every number is reproducible by Python, the agent's investigation is genuinely adaptive, and an independent evaluator can audit every case.

**Goals:** a correct `output.csv`; a defensible, explainable codebase; traces that show adaptive tool use; an evaluator with mutation-tested checks; honest usage and cost reports; an interview-ready repo map.
**Non-goals:** a web UI, distributed multi-agent setups, vector stores, response-curve forecasting, a slide deck.
**Anti-goals (failure even if it "works"):** the LLM inventing numbers or IDs; future evidence leaking in; a fixed pipeline dressed up as an agent; hand-edited CSV rows; spending over the $15 budget; hardcoded case, campaign or metric names.

## 2. Approach (chosen: A)

| Option | Summary | Verdict |
|---|---|---|
| A | Python engine owns every number; a small LLM tool loop interprets the question, chooses evidence, inspects media and writes reasoning; Python validates, with 1–2 revision rounds | **Chosen by lead** with conditions (decision log D-004) |
| B | Python engine plus one fixed LLM call per case | Kept only as the degraded fallback path |
| C | LLM reasons and calculates, Python only checks | Rejected: arithmetic risk, cost, contradicts spec §0 |

## 3. Architecture

```
main.py ─► runner (per-case isolation, checkpoint JSONL, concurrency N)
             └─► agent.loop(case_id)
                   1. bootstrap (fixed): CaseContext from engine (request, brief, scopes, cutoff)
                   2. LLM turn: extract RequestPolicy (typed, each field quotes a question span) ─► Python validates spans
                   3. adaptive loop (≤ 8 tool calls): LLM picks tools ─► engine tools return typed, cutoff-filtered results
                   4. engine.solve(context, policy) ─► Allocation + DecisionMetrics (deterministic)
                   5. LLM turn: comparisons, creative recs, evidence detail text, rationale (must cite only registry IDs)
                   6. validator: contract + coherence + citations ─► if errors, revise (≤ 2) else fallback B
             └─► writer ─► output.csv ; trace/<case_id>.json
evaluation/evaluate.py (independent recomputation; does not import engine) ─► evaluation.md
ledger ─► usage_report.md
```

Adaptivity is real but bounded. Tool choice depends on the question and on intermediate results. Examples: inspect media only when the question involves creative or timestamps; fetch comparisons only when the question references a test; issue a follow-up lookup when a candidate is pending or a limit is versioned. Traces record each choice and its trigger, and M2 must show different paths for different cases.

## 4. Typed interfaces (`code/contracts/models.py`, frozen at M0, owned by Claude, reviewed by Codex)

Python 3.10+ dataclasses (`frozen=True`) plus `Decimal` for money. Pydantic is installed and is used for the LLM-facing schemas only.

```python
CaseRequest(case_id, campaign_id, question, as_of: date, decision_deadline: date, budget: Decimal,
            objective: Literal["cost_per_outcome","max_confirmed_outcomes","net_value"], success_event,
            outcome_value: Decimal|None, incentive_cost: Decimal|None,
            secondary_metric, secondary_operator: Literal["<=", ">="], secondary_limit_pct: Decimal)
Scope(scope_id, case_id|None, country, region, audience, platform, channel, device, os, language, age_band,
      eligible: bool|None, max_spend: Decimal|None)
Delivery(delivery_id, scope_id, ad_id, delivery_date, impressions, clicks, interactions, video_starts, spend: Decimal)
Snapshot(report_id, delivery_id, key, value: int|None, denominator: int|None, window_days|None,
         reported_on, settles_on|None, status: Literal["confirmed","pending","unavailable","partial_window"])
AdLimit(limit_id, scope_id, ad_id, max_spend: Decimal|None, remaining_capacity: int|None, effective_on, reported_on, reason,
        role: Literal["current","future","superseded"])
CandidateMetrics(ad_id, scope_id, delivery_ids, spend, outcomes|None, primary: MetricValue, secondary: SecondaryValue,
                 source_ids: list[str], fundable: bool, blockers: list[str])
RequestPolicy(options: list[BookingOption], min_outcomes|None, closed_scope_ids, excluded_ad_ids,
              economics: EconomicsSpec|None, test: TestSpec|None, worst_case: WorstCaseSpec|None,
              spans: dict[field, str])          # every non-default field carries a verbatim question span
Allocation(ad_id, scope_id, amount: Decimal)
Plan(case_id, allocations, unallocated, decision_metrics, creative_recs, comparisons, evidence_refs, rationale)
ToolResult(ok: bool, data|None, error|None, source_ids: list[str])
TraceEvent(t, kind: "llm"|"tool"|"validate"|"fallback", name, args, result_summary, tokens, cost_usd)
```

Engine API (Codex), all cutoff-bound through `CaseContext`:
`load_case(case_id) -> CaseContext`, `candidates(ctx) -> list[CandidateMetrics]`, `limits(ctx) -> list[AdLimit]`,
`comparisons(ctx) -> list[CompletedComparison]`, `segments(ctx, delivery_id) -> list[Segment]`,
`solve(ctx, policy) -> (allocations, decision_metrics, notes)`, `test_feasibility(ctx, policy, allocations) -> Feasibility`.

## 5. Repository structure and file ownership

```
code/
  main.py                      Claude   entry point: python code/main.py [--cases ...] [--limit-usd ...]
  README.md                    Claude   (Codex reviews)
  requirements.txt             Claude
  .env.example                 Claude   no secrets
  contracts/models.py          Claude   frozen at M0; changes need both agents and the lead
  engine/  db.py snapshots.py limits.py metrics.py economics.py allocate.py feasibility.py     Codex
  output/  writer.py contract.py                                                              Codex
  agent/   loop.py tools.py prompts.py policy.py fallback.py                                  Claude
  providers/ base.py anthropic_provider.py ledger.py                                          Claude
  media/   frames.py (ffprobe/ffmpeg, path-guarded) images.py                                  Claude
  evaluation/ evaluate.py checks/*.py judge.py evaluation.md usage_report.md                  Codex
  tests/   engine/ output/ evaluation/ mutation/ (Codex)   agent/ providers/ media/ (Claude)
  traces/  <case_id>.json      generated by the scored run
docs/   decision_log.md, data_and_rules.md, traceability.md, interview_reference.md   (shared; Claude integrates)
```

Branches: `feat/engine` (Codex, separate worktree), `feat/agent` (Claude). `main` is the integration branch, and merges are done by Claude after the other agent's review. No file is edited by both agents.

**Independence note:** the lead assigned both the engine and the evaluator to Codex. Mitigation: `evaluation/` may not import `engine/` (enforced by a test that scans imports), it recomputes metrics straight from SQL, and Claude reviews the evaluator against the official contract.

## 6. Provider abstraction and cost ledger (Claude)

- `providers/base.py`: a `Provider` protocol with `complete(messages, tools, schema, max_tokens) -> Response(usage, content)` and a capability record (vision, tools, structured output, price table). The model ID and prices come from config, never hardcoded in the loop.
- `providers/ledger.py`: a persistent, append-only JSONL ledger at `code/.ledger/ledger.jsonl` (git-ignored), guarded by a file lock and a thread lock.
  - Before dispatch: reserve the worst-case cost (`max_input_estimate × in_price + max_tokens × out_price`), and refuse if `spent + reserved + this > ceiling` (global ceiling, run ceiling, per-case ceiling).
  - After the response: settle the reservation to the actual cost from `usage` (input, output including thinking, cache write and read, image input).
  - Retries are new reservations.
  - Run classes: `pilot`, `dev`, `final`, `eval`, each with its own ceiling. Defaults match D-004: $0.50, $2, $5, $1.50; reserve $6 untouched.
- `--dry-run` estimates cost using the free token-counting endpoint or a char/4 estimate, with no paid calls.
- Keep every request under 100K prompt tokens, where Haiku 5.5 pricing jumps 5×. The loop truncates tool results to summaries and the engine returns compact tables.

## 7. Failure handling

- Per-case `try`/`except`: any exception gives fallback B for that case (deterministic engine plan, templated rationale, `degraded=true` in the trace and evaluation). The batch always continues.
- Retries: SDK retries (max 2) plus one schema-correction retry for invalid structured output; exponential backoff with jitter on 429/5xx; per-case wall clock 90 s; at most 8 tool calls and 2 revisions.
- The fallback never invents evidence: it only uses engine outputs and IDs in the registry, and funds only B5-fundable candidates.
- Checkpointing: `traces/<case_id>.json` written atomically (write to temp, then rename). Each run carries a config fingerprint (model, prompt hash, code git SHA, dataset hash). Resume skips cases whose fingerprint matches and refuses to mix fingerprints. The writer builds the CSV from traces in `marketing_requests.csv` order.

## 8. Evaluator and mutation strategy (Codex; Claude reviews)

Hard checks (deterministic, per case, pass/fail/unknown with reason):

| Check | Detects |
|---|---|
| C1 contract | header, 500 unique IDs, JSON arrays of objects, finite numbers, enums |
| C2 budget | Σ allocations ≤ budget; unallocated = budget − Σ |
| C3 eligibility | client ad, case's own scope, `eligible=1`, not peer, not a closed scope |
| C4 caps | per-scope and per-ad aggregate ≤ applicable version (T4) |
| C5 temporal | every cited ID has availability date ≤ `as_of` |
| C6 snapshot | recomputed latest-visible values equal the reported values |
| C7 metrics | spend, outcomes, rates recomputed by pooled sums; operator and limit match the request; `meets_limit` correct; pending is never confirmed; null ≠ 0 |
| C8 funding guard | no funded candidate fails the secondary limit, is pending, or has undefined primary |
| C9 citations | every `source_id` exists, belongs to this case's evidence universe, and is visible |
| C10 comparisons | analysed: real comparison/arm IDs, both arms present, arms' deliveries correct; proposed: `comparison_id` null, `decision_rule` present, feasibility arithmetic correct |
| C11 timestamps | cited ms ranges exist in that delivery's segments; video duration via ffprobe |
| C12 coherence | rationale names no unfunded ad as funded and no funded ad as blocked; no "completed" for proposed tests |

Optional semantic judge (budget $1.50, Haiku, stratified sample of about 60 cases): creative-claim support and causal overreach (single-element credit without isolation), with a rubric. Reported separately and labelled "internal judge", never as an official score.

Mutation suite (`tests/mutation/`): it takes a correct plan or engine and applies one defect at a time. The evaluator must flag each, and CI fails otherwise.

| Mutation | Expected catch |
|---|---|
| use a report after `as_of` | C5 |
| sum superseded snapshots | C6 |
| average ratios instead of pooling | C7 |
| flip `<=` to `>=` | C7 |
| treat pending as 0 / null as 0 | C7 |
| fund a failing or pending candidate | C8 |
| exceed budget by $1 | C2 |
| exceed scope or shared ad cap | C4 |
| fund an ineligible or peer ad | C3 |
| cite an ID from another case | C9 |
| drop one A/B arm or wrong arm delivery | C10 |
| fabricated timestamp | C11 |
| infeasible test marked `fits_budget` | C10 |
| rationale contradicts allocations | C12 |
| break CSV escaping | C1 |

Synthetic and adversarial fixtures: a tiny in-memory SQLite builder for boundary cases (rate exactly at limit, cents boundary, zero outcomes, versioned limits, NULL cap, two-delivery arms) plus prompt-injection text in ad copy. Samples are development and regression fixtures only (D-002, contaminated).

## 9. Milestones, acceptance criteria and schedule (UTC; deadline 13 Dec 12:30)

| # | Window | Owner | Deliverable | Acceptance (measurable) |
|---|---|---|---|---|
| M0 | 12 Dec 14:30–15:30 | Claude (Codex reviews) | `contracts/models.py`, skeleton dirs, `requirements.txt`, test harness, credentials smoke test (free) | `pytest` collects; contracts import; `models.list` returns the chosen model (or blocked on the lead) |
| M1 | 15:30–20:00 | Codex | engine + writer + contract validator | engine-only plans reproduce **≥ 36/37** sample allocations and residuals; T1–T4 and B2–B7 unit tests green; 0 post-`as_of` rows reachable (test injects future rows) |
| M2 | 15:30–20:00 | Claude | provider, ledger, agent loop, tools, policy extraction, media, fallback | offline tests with a scripted fake provider: ledger refuses over-ceiling calls; two fixture cases take different tool paths; malformed output triggers retry, then fallback; path traversal rejected |
| M3 | 18:00–22:00 | Codex (Claude reviews) | evaluator C1–C12 + mutation suite | **15/15** mutations caught; evaluator passes on sample gold plans except where the gold itself is in dispute (listed) |
| M4 | 22:00–23:00 | Claude | integration + **paid pilot (needs approval)** | pilot report: tokens, $, latency, schema-valid %, tool-path diversity, evaluator pass rate on pilot cases |
| M5 | 23:00–04:00 | both | fixes from the pilot; model decision; interview reference draft | evaluator hard-check pass ≥ 98% on 37 samples (engine-checkable parts); no open P0 defects |
| M6 | 04:00–06:00 | Claude | **final 500-case run (needs approval)** | 500 unique rows; C1 passes; fallback rate reported; spend ≤ $5 |
| M7 | 06:00–08:00 | Codex | evaluation.md (500 verdicts) + usage_report.md | one verdict per case; totals match the ledger |
| M8 | 08:00–10:30 | Claude + lead | README, packaging, trace export, `chat_transcript.zip`, clean-extract rerun check | archives verified (listing + test); no secrets (grep); README command reruns a 5-case subset |
| M9 | 10:30–12:00 | lead | review, submit by ~12:00 UTC, interview immediately after | — |

Buffer: about 1.5 h. If M1 or M2 slips past 22:00, cut the semantic judge and the optional media frame analysis first.

## 10. Deferred or cut (because of the deadline; recorded honestly)

Metamorphic test suite beyond 3 cases; confidence intervals; multi-model comparison beyond the pilot; Batch API for the agent loop (multi-turn, and the up-to-24 h latency is too risky); audio transcription; OCR; a full held-out benchmark (impossible, D-002); a deterministic-vs-agent benchmark limited to sample-allocation agreement plus pilot evaluator pass rates.

## 11. Pilot design (M4) — cost estimate for approval

30 scored cases, stratified by the question-feature tags measured in discovery, chosen by a seeded script (not hand-picked):

| Stratum | Cases |
|---|---:|
| plain allocation | 3 |
| case with post-`as_of` reports (temporal leakage) | 2 |
| pending secondary | 2 |
| multi-snapshot | 2 |
| versioned ad limits | 2 |
| fixed booking bundles | 3 |
| minimum outcome threshold | 2 |
| net-value economics | 3 |
| vague question (< 250 chars) | 2 |
| completed A/B | 2 |
| proposed test with prices or deadline | 2 |
| language/audience | 1 |
| video timestamp | 2 |
| missing or contradictory evidence | 2 |
| **Total** | **30** |

Plus 5 sample cases with gold, to measure agreement.

**Estimate, not measured.** About 6 calls per case, ~40K input tokens (mostly cache hits after the first call), ~3K output tokens including thinking, ~10K image tokens on media cases.

| Run | Calculation | Estimate |
|---|---|---|
| Haiku 5.5 pilot | ≈ $0.004 in + $0.0015 out + ~$0.001 images ≈ $0.006–0.01 per case × 35 | **≈ $0.25–0.35**, ceiling $0.50 |
| Optional Sonnet 5.5 comparison on 3 of the hardest cases | ~20× Haiku per case | ≈ $0.20–0.30 (needs reallocation from the dev budget) |
| Final run (500 Haiku cases) | — | ≈ $3–5, ceiling $5 |

Pilot measures, per model: tokens (in, out, cache), $, p50/p95 latency, schema-valid first try %, revision/fallback %, tool-path diversity, evaluator hard-check pass %, sample allocation agreement. The model is selected on evaluator pass rate first, then cost.

## 12. Regression-prevention traceability (summary; full matrix in `docs/traceability.md`, updated with evidence as work lands)

| Prior failure | Prevention | Location | Test | Verified |
|---|---|---|---|---|
| Static LLM pipeline | adaptive tool loop, triggers recorded | agent/loop.py | tests/agent/test_paths.py | pending |
| Single-point model failure | retries, timeouts, fallback B, isolation | agent/fallback.py, runner | tests/agent/test_failures.py | pending |
| Hallucinated citations | evidence registry, C9 | agent/tools.py, evaluation/checks | mutation: cross-case ID | pending |
| Taxonomy mismatch | `Literal` enums, names from request | contracts, output/contract.py | C1, C7 | pending |
| Contradictory decisions | validator and revision loop, C12 | agent/loop.py | mutation: rationale contradiction | pending |
| Financial drift | `Decimal`, shared caps, C2/C4 | engine/allocate.py | boundary-cent tests | pending |
| Tuning contamination | D-002 disclosure; synthetic fixtures | tests/fixtures | — | pending |
| No baseline | engine-only plan = baseline | engine | sample agreement report | pending |
| Incomplete logs | append-only log.txt each turn | log.txt | manual check at M8 | ongoing |
| Prompt injection / traversal | data delimiting, tool allowlist, path guard | agent/prompts.py, media/frames.py | injection + traversal tests | pending |
| Interview narrative-first | interview_reference.md with file:line and thresholds | docs | lead rehearsal | pending |

## 12a. Builder-check outcomes (independent reviewer, 2026-12-12)

- **B8 (NULL scope cap on eligible scopes) — agent's call:** treat as no scope-level cap; bounded by the applicable ad limit, then policy, then budget (see `data_and_rules.md` B8). Highest-risk guess because the samples cannot confirm it.
- **Gold vs. written rules — agent's call:** when sample gold shows a consistent, generalisable rule (e.g. the scope-remainder fill), update the rule and log it. When a single sample disagrees without a general rule, keep the written rule and list the disagreement in the evaluation report. Never special-case a sample.
- **Cut order if behind — agent's call:** (1) semantic judge, (2) media frame analysis (fall back to segment metrics plus copy), (3) traceability prose. The mutation suite and hard checks C1–C9 are never cut.
- **Codex in parallel:** Claude dispatches Codex work orders through the installed `claudex-loop:codex-build` skill in a separate worktree, then inspects the results independently. Needs the lead's yes (Q5).

## 13. Open questions for the lead

1. **Credentials:** buy $15 (minimum $5) of Console credits and set `ANTHROPIC_API_KEY` locally. M0 needs this only for a free `models.list` check; paid work waits for your approval.
2. **Pair credits:** do you have Pair beta access? If yes, the provider abstraction can target it, but only if its API is reachable from our code. Otherwise we ignore it.
3. **Pilot approval:** approve the Haiku pilot at ≤ $0.50, and say whether you want the optional Sonnet comparison (~$0.30 from the dev budget).
5. **Codex driving:** may Claude launch Codex work orders itself through `claudex-loop:codex-build` (billed to your ChatGPT plan), or will you run Codex sessions yourself?
6. **Overnight approval:** pre-approve the final 500-case run now, conditional on measurable pilot thresholds (evaluator hard-check pass ≥ 95% on pilot cases, fallback ≤ 10%, measured projected cost ≤ $5)? Otherwise the final run waits for you.
4. **Schedule:** M9 assumes you are available about 10:30–13:30 UTC on 13 Dec (16:00–19:00 IST) for review, submission and the interview. Confirm, or tell me your hours so the final run lands earlier.
