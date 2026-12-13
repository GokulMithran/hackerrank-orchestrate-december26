# Data Schema, Temporal Semantics and Business-Rule Register

Status: discovery output, 2026-12-12. Facts below were measured with read-only SQL (`mode=ro`) against the kickoff dataset. Rules marked **VERIFY** are hypotheses that M1 tests must confirm against the 37 sample plans before they are trusted.

## 1. Physical schema

| Table (file) | Rows | Key | Columns of note |
|---|---:|---|---|
| `case_scopes` | 1,239 | `scope_id` | `case_id` (NULL for peer scopes), `country, region, audience, platform, channel, device, os, language, age_band`, `eligible` 0/1/NULL, `max_spend_usd` REAL/NULL |
| `ads` | 221 | `ad_id` | `campaign_id`, `ad_copy` (3 NULL), `cta`, `media_path` (8 empty), `ad_source` `campaign`/`peer`, `brand` |
| `delivery_report` | 2,155 | `delivery_id` | `scope_id`, `ad_id`, `delivery_date`, `impressions`, `clicks`, `interactions`, `video_starts`, `spend_usd` |
| `outcome_reports` | 4,571 | `report_id`; UNIQUE(delivery, event, reported_on) | `event`, `stage` funnel/outcome, `count` (NULL = pending), `reported_on`, `settles_on`, `measurement_definition` |
| `secondary_reports` | 2,193 | `report_id`; UNIQUE(delivery, metric, reported_on) | `metric`, `numerator` (NULL = pending), `denominator`, `window_days`, `reported_on`, `settles_on` |
| `ad_limits` | 792 | `limit_id` | `scope_id`, `ad_id`, `max_spend_usd`, `remaining_capacity`, `effective_on`, `reported_on`, `reason` |
| `ab_tests` | 210 | (comparison, arm, delivery) | `assignment_method`, `changed_element`, `held_fixed` (free text), `reported_on` |
| `video_segment_metrics` | 594 | `segment_report_id` | `delivery_id`, `segment_start_ms`, `segment_end_ms`, `playbacks_at_start/end`, `cta_clicks`, `reported_on` |
| `marketing_requests.csv` | 500 | `case_id` | `campaign_id, question, as_of, decision_deadline, budget_usd, objective, success_event, outcome_value_usd, incentive_cost_usd, secondary_metric, secondary_operator, secondary_limit_pct` |
| `sample_marketing_requests.csv` / `sample_output.csv` | 37 / 37 | `case_id` | samples; ids disjoint from scored ids |
| `campaign_briefs/*.md` | 30 | campaign (via brand slug) | goal, audience, qualifying outcome, budget, deadline |

## 2. Relationships

```
request.case_id ──< case_scopes.case_id (1–4 client scopes per case; scopes never shared across cases)
case_scopes.scope_id ──< delivery_report.scope_id (1–5 deliveries per scope)
delivery_report.ad_id >── ads.ad_id
delivery_report.delivery_id ──< outcome_reports / secondary_reports / ab_tests / video_segment_metrics
(case_scopes.scope_id, ads.ad_id) ──< ad_limits
request.campaign_id = ads.campaign_id  (peer ads carry the client campaign they relate to)
peer: case_scopes.case_id IS NULL (45 scopes), each with one peer-ad delivery
```

Measured: 0 orphan deliveries, 0 orphan ads, every case has ≥1 scope and ≥1 delivery; every request's `success_event` and `secondary_metric` exist in its own deliveries' reports. 10 (ad, scope) pairs have 2 deliveries.

## 3. Temporal semantics

| ID | Rule | Evidence | Status |
|---|---|---|---|
| T1 | A record is visible to a case only if its availability date ≤ `as_of` (inclusive). Availability date: `reported_on` for reports, tests, segments, limits; `delivery_date` for deliveries. | sample case_01 uses `ad-limit_01` with `reported_on = as_of`; 54 outcome + 71 secondary rows for case deliveries fall after `as_of` | VERIFY on samples |
| T2 | Snapshots supersede, never add. For each (delivery, event) or (delivery, metric) use the latest visible row only. | 103 outcome groups change value between snapshots, including decreases (140 → 70) | strong |
| T3 | If the latest visible row is pending (`count`/`numerator` NULL), status = `pending`, value `null`, `meets_limit` null, and `settles_on` is the expected date — even if a later (invisible) row is confirmed. | 62 outcome and 69 secondary P→V groups; sample case_01 "Seattle text… arrives Jun 8" | strong |
| T4 | Limit versioning: among limit rows with `reported_on ≤ as_of`, the applicable one is the latest with `effective_on ≤ as_of`. A visible row with `effective_on > as_of` ("Next release") is a known future limit, not today's limit. | 174 (scope, ad) pairs have Provisional → Updated → Next-release rows; 68 rows have `effective_on > reported_on` | VERIFY |
| T5 | `partial_window`: secondary row confirmed before `delivery_date + window_days`. Only 1 such row exists (and it is pending), so partial windows mainly arrive through question text. | measured | strong |
| T6 | Completed comparisons and video segments are usable only if `reported_on ≤ as_of`. | T1 | VERIFY |

## 4. Business-rule register

| ID | Rule | Owner layer | Status |
|---|---|---|---|
| B1 | Fund only client ads (`ad_source='campaign'`) in the case's own scopes with `eligible=1`. Peer ads and peer scopes are evidence only. | Python | strong |
| B2 | A candidate is (ad, scope) with ≥1 visible delivery. Its metrics pool its deliveries: sum spend, sum outcomes, sum numerators and denominators — never average ratios. | Python | strong |
| B3 | Primary metric by objective: `cost_per_outcome` = spend / outcomes (undefined if outcomes = 0); `max_confirmed_outcomes` = confirmed outcome count; `net_value` = formula parameters from the request (`outcome_value_usd`, `incentive_cost_usd`) and the question text. | Python (formula params from the request policy) | VERIFY net_value against samples case_12, case_27 |
| B4 | Secondary check: rate = 100·num/den, compared with the request operator (`<=` 490 scored, `>=` 10 scored) and the limit, with no rounding before comparing. Pending → `meets_limit` null → not fundable. | Python | strong |
| B5 | Fundable = eligible ∧ primary confirmed and defined ∧ secondary confirmed and meets limit ∧ applicable cap > 0 ∧ every request-policy constraint satisfied. | Python | strong |
| B6 | Allocation: rank fundable candidates by primary (cost ascending / count or net value descending); give each min(remaining scope cap, remaining ad limit, remaining budget); when an ad limit binds, the next-best ad may fill the rest of the same scope. | Python | reproduced 35/37 sample allocations; the scope-remainder rule should close the other 2 — VERIFY |
| B7 | `unallocated_budget_usd` = budget − Σ allocations (rollout only; proposed test costs never deducted). | Python | official contract |
| B8 | An eligible scope with NULL `max_spend_usd` (80 rows, all in scored cases; samples never show this combination) has **no scope-level cap**. Spend there is bounded by the applicable ad limit (62 of the 80 scopes have `ad_limits` rows), then by policy constraints from the question, then by budget. | Python | **Agent's call (2026-12-12)**, flagged to the lead as the highest-risk guess. Evidence: the schema CHECK allows NULL caps only on eligible scopes when a case exists, and 62/80 carry ad-level caps that would be pointless if the scope were unbookable. Trace marks these cases `cap_source=ad_limit_or_budget`. |
| B9 | `remaining_capacity` (fulfilment units) may cap spend through capacity × historical cost per outcome. | Python | **OPEN** — check whether any sample binds on capacity |
| B10 | Question-text overrides (fixed booking bundles that can't be prorated, minimum outcome counts, closed markets, worst-case audits, per-arm test prices, result deadlines, explicit economics formulas) become a typed `RequestPolicy`. Every field must quote a verbatim span of the question, which Python checks. | LLM extracts, Python validates and executes | design |
| B11 | Test feasibility: cost = Σ arm prices + fees; `available_for_test_usd` = budget − rollout; `fits_budget` = cost ≤ available; `fits_deadline` only if the request gives a result deadline, counting delivery days plus reporting/window days. | Python | official contract |
| B12 | Element-level credit only when a completed test isolates one change (`changed_element`/`held_fixed`); otherwise compare full ads. | LLM reasons, evaluator checks | official contract |
| B13 | Video timestamps are measured from the start of the original video; cite segment report IDs and window bounds. | Python provides segments, LLM cites | official contract |
| B14 | Output conventions observed in samples: allocations in whole dollars; decision metrics carry `spend_usd` and `qualifying_outcomes`; rates rounded to 2 decimals for display only; evidence `source_id` may be report, limit, test, segment, scope, delivery or case IDs. | Python writer | VERIFY rounding |

## 5. Ambiguity register

| ID | Question | Proposed handling |
|---|---|---|
| A1 | Scored metric/event names differ from sample names | Never hardcode; always read the names from the request row |
| A2 | Vague questions (~104 under 250 characters) | Agent falls back to the default objective rules; the policy stays empty |
| A3 | Brief vs. request conflict | Request wins (it is the scored decision); record the conflict in the trace |
| A4 | Pair gist (Pair env, `transcript.zip` + `agent-traces.json`) vs. repo SUBMISSION.md (`chat_transcript.zip` with `log.txt` + `agent-trace.zip`) | Follow the repo and the official help page, which agree |
| A5 | Allocation granularity (whole dollars vs cents) | Use integer dollars if samples confirm; else cents (VERIFY) |

## Takeover corrections verified on the checkout

The historical counts above remain as discovery notes. The current checkout has 28 MP4 files and 60 JPEG files. Of 80 distinct non-empty catalog paths, 77 resolve relative to dataset. There are 18 non-null capacity records, 17 of which are explicitly zero. The remaining record has both 12 available units and a USD 55 monetary cap.

Cases bind client delivery via case scope and campaign. Peer delivery must be on the campaign's linked peer scope. Comparison membership is a whole-comparison check over recorded deliveries and dates. An arm label alone is not a globally unique source key. When recorded assignments cannot rule out overlapping or incompatible cohorts, keep delivery-level results and leave pooled results unavailable.

Budget arithmetic is exact to cents. A pending secondary numerator leaves the rate and limit verdict unknown and can still carry a known denominator. See the takeover review for the observed 12-case regression and its verified correction.
