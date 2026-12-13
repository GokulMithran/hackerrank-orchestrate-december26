# Pilot cases (deterministic stratified selection, seed 20261212)

Selected by `code/tools/pilot_select.py` from request-row features only (objective x question keywords).
Purpose: pilot smoke test of cost, fallback rate and validity (D-008). No per-case tuning.

| case_id | set | stratum (reason) |
|---|---|---|
| case_635 | scored | cost_per_outcome/bundle |
| case_322 | scored | cost_per_outcome/limit |
| case_365 | scored | cost_per_outcome/plain |
| case_52 | scored | cost_per_outcome/test |
| case_581 | scored | cost_per_outcome/video |
| case_597 | scored | max_confirmed_outcomes/bundle |
| case_466 | scored | max_confirmed_outcomes/limit |
| case_516 | scored | max_confirmed_outcomes/plain |
| case_550 | scored | max_confirmed_outcomes/test |
| case_442 | scored | max_confirmed_outcomes/video |
| case_227 | scored | net_value/bundle |
| case_180 | scored | net_value/limit |
| case_212 | scored | net_value/plain |
| case_222 | scored | net_value/test |
| case_390 | scored | cost_per_outcome/bundle |
| case_562 | scored | cost_per_outcome/limit |
| case_438 | scored | cost_per_outcome/plain |
| case_170 | scored | cost_per_outcome/test |
| case_162 | scored | cost_per_outcome/video |
| case_568 | scored | max_confirmed_outcomes/bundle |
| case_179 | scored | max_confirmed_outcomes/limit |
| case_272 | scored | max_confirmed_outcomes/plain |
| case_586 | scored | max_confirmed_outcomes/test |
| case_293 | scored | max_confirmed_outcomes/video |
| case_81 | scored | net_value/bundle |
| case_626 | scored | net_value/limit |
| case_282 | scored | net_value/plain |
| case_474 | scored | net_value/test |
| case_621 | scored | cost_per_outcome/bundle |
| case_395 | scored | cost_per_outcome/limit |
| case_26 | sample | cost_per_outcome/limit |
| case_20 | sample | cost_per_outcome/plain |
| case_31 | sample | cost_per_outcome/test |
| case_03 | sample | max_confirmed_outcomes/limit |
| case_12 | sample | net_value/plain |

## Proposed paid pilot after credential verification

Use five sample cohorts covering cap, temporal and pooled reports (case_01, case_03, case_12, case_17 and case_35), three sample cohorts covering comparison, peer and video (case_32 through case_34), two sample cohorts covering priced tests (case_636 and case_637), and six previously named scored smoke cases (case_170, case_227, case_282, case_293, case_442 and case_581). All sample fixtures have already been inspected.

Sixteen cases at the existing USD 0.03 cumulative per-case ceiling bound new pilot reservations to USD 0.48, subject to the USD 0.50 stage ceiling and available account credit. This is a ceiling calculation. No live token or latency estimate, semantic verdict or pilot quality measurement was observed during takeover. The inherited 35-case candidate list above records prior selection and remains available for review.

## First live Anthropic pilot

The approved Haiku model was available. A network-approved metadata request established key access without a generation call. The 16-case pilot used the recorded selection and the normal CLI, including one canary that was reused from its checkpoint.

| Measure | Observed |
| --- | --- |
| Cases | 16, including 10 worked samples and 6 scored smoke cases |
| Critical checks | 16/16 passed |
| Worked sample allocation agreement | 10/10 |
| Fallback | 2/16 (12.5%), above the 10% gate |
| Metered responses and tokens | 78 responses, 757,808 tokens including cache and output |
| Median processing per case | 15.445 seconds |
| Observed metered spend | USD 0.051499580 |
| 500-case projection at the observed mean plus 30% | USD 2.0921704375 |
| Final authorization | Closed |

The semantic review confirmed requested content omissions in both degraded rows. Case 01 omitted the completed comparison and follow-up test. Case 34 omitted the segment comparison and edit. Case 32 omitted a structured proposed comparison, despite giving a narrative test idea. Case 282 correctly ranked the signed net-value quote, then contradicted that funding recommendation by applying the historical-only fundability label. These findings are independent of the deterministic check total. An aggregate semantic pass rate was not assigned to the first run.

The cases reached distinct live paths. Case 01 used candidate, limits, completed-comparison and video segment tools. Case 34 also used frame retrieval. Case 12 used candidates, limits and brief evidence for a net calculation. The validation traces identified non-specific tool errors that hid either a missing comparisons array or a rationale length violation. A separate revision supplied two observation windows in a single edit reference. The corrective revision returns precise validation reasons, specifies all final fields and array defaults, puts comparison detail in structured outputs and clarifies signed quote semantics. Current quote provenance is preserved independently of historical fundability. No allocator logic was relaxed.

## Validation passes after the first pilot

| Run | Model / prompt | Cases | Deterministic checks at run time | Fallback | Metered responses | Metered tokens | Cost USD | Median case seconds |
| --- | --- | ---: | --- | --- | ---: | ---: | ---: | ---: |
| First live | Haiku 5.5 / v2 | 16 | 16/16 | 2/16 | 78 | 757,808 | 0.051499580 | 15.445 |
| Schema feedback revision | Haiku 5.5 / v3 | 16 | 16/16 | 0/16 | 76 | 766,962 | 0.053556355 | 16.4 |
| Proposed-test guard revision | Haiku 5.5 / v4 | 16 | 16/16 | 0/16 | 77 | 781,151 | 0.055303535 | 16.89 |

Cumulative metered pilot cost through v4 was USD 0.160359470 with zero outstanding reservations. The live v4 projection for 500 cases at its observed average plus 30% was about USD 2.25. The final paid stage remains closed. These are successive revisions of one configured model on the same development and smoke cohort.

The v3 independent review confirmed three required-design or quoted-cost omissions. The v4 revision included the requested proposals in cases 01 and 32 and correctly priced cases 636 and 637 using the stated USD 25 per arm. The v4 follow-up review independently identified four failures. Case 01 described an unknown pending numerator as zero resolved observations. Case 32 reversed which arm showed one cup, confirmed by inspecting both supplied stills. Case 170 omitted the requested peer-inspired idea and called a higher-cost alternative both fundable and unfundable. Case 282's rationale recommended leaving all USD 150 unallocated even though the structured plan booked the winning signed quote at its full price. The strengthened independent coherence check catches the last case, revising its post-review critical result to 15/16. The four observed semantic failures put the maximum possible pass rate at 12/16 for this run even before reviewing the remaining cases.

The first targeted v5 retest used only the four cases with confirmed misses. It made 23 metered responses and spent USD 0.016875255. The signed-reservation explanation and peer creative idea were corrected. The still comparison retrieved both images but was rejected for an exact excerpt ending in an ellipsis. The other sample returned a proposed test but omitted the available completed comparison and mislabeled a pending count. A local replay on the next revision accepted the catalog-grounded excerpt and rejected the missing analyzed comparison and false pending-zero claim. No full paid run was authorized by the focused retest.

## Final pilot observation for this session

The next complete 16-case pilot used prompt v6, with one fallback, 86 metered responses, 918,726 input/cache/output tokens, a 19.02-second median case duration and USD 0.058378490 metered cost. Cumulative pilot spend after four full cohorts and the four-case verification was USD 0.235613215 across 340 metered responses. Open reservations were zero.

The frozen v6 pilot failed the final release gate. The independent C8 check passed 15 of 16 cases and caught a Seattle standalone booking whose 15% projected rate exceeded the 12% per-market cap even though the combined rate was 10%. Its rationale described a different plan from the CSV. The peer-copy case also fell back without its required test. These confirmed misses keep the semantic result below the required 95%, regardless of the remaining ungraded cases. The final paid stage made no requests. The recorded fixed-booking policy now replays to USD 42 Seattle and USD 58 Boston with USD 20 unallocated after adding independent enforcement of the explicit per-market cap.

The remaining approved pilot balance after these calls is USD 0.264386785. The final validation replay accepted the cited peer catalog wording while permitting the matching catalog-ID annotation and omission of decorative glyphs. It also enforced the explicit market cap on the recorded booking policy. All 16 recorded tool paths were replayed against the corrected code, with 16 deterministic passes and no fallbacks in replay. These were recorded responses. They provide no live acceptance or semantic pass rate for the current fingerprint.

## v10 live qualification cohort

Freeze this cohort before calling the model. Use 12 official development fixtures and eight previously inspected diagnostic requests from the paid pilots or final audit. No new scored case enters the development set. Keep model `claude-haiku-5-5`, effort `low`, and concurrency two. The prior 16-case C5 cohort had no paid fallbacks but failed limit-note and settlement checks. Prior final generation at concurrency four hit provider rate limits.

| Set | Case | Coverage |
| --- | --- | --- |
| sample | case_02 | Case-specific eligibility and delivery reference |
| sample | case_04 | Historical availability and pending versus confirmed metrics |
| sample | case_06 | Weighted pooling across two approved scopes |
| sample | case_08 | Explicit worst-case calculation with an unresolved result |
| sample | case_09 | Market-specific copy and allocation |
| sample | case_11 | Secondary floor operator |
| sample | case_19 | Closed scope with a pending alternative |
| sample | case_24 | Blank report versus confirmed zero |
| sample | case_26 | Binding ad limit and residual scope capacity |
| sample | case_27 | Historical net contribution after returns |
| sample | case_31 | Historic cohort comparison that excludes installs and planned booking headroom |
| sample | case_636 | Priced follow-up, rollout headroom and experiment feasibility |
| scored | case_145 | Indivisible signed reservation and net economics |
| scored | case_168 | Settled-zero condition and a follow-up |
| scored | case_228 | Superseded signed handoff, served footage, comparison and proposal |
| scored | case_442 | Fixed booking bundle and explicit cap per market |
| scored | case_486 | Completed A/B with confounded edit |
| scored | case_525 | Withhold the conditional follow-up when unsettled |
| scored | case_578 | Explicit confirmed zero with undefined cost per outcome |
| scored | case_614 | Current creative sign-off and agreement between rationale and allocation |

Use the unchanged official samples as regression references. Verify each semantic judgment against the relevant source, review both measured critical and semantic outcomes, and count all fallbacks. With 20 cases the acceptance threshold is 20 critical passes and at least 19 semantic passes. Decision D-020 records the stage transfer and hard bound on incremental spend.

The paid cohort in `.takeover/v10-qualification/` used one fingerprint and completed 20 cases with zero fallback. There were 17 distinct tool paths, 90 metered turns, 1,072,686 metered tokens and a median case duration of 20.805 seconds. The ledger reconciled USD 0.069623235 in new metered spend and USD 0.003735875 in one new unresolved reservation. The 500-case meter projection with 30% margin was USD 2.26275513750. The cumulative pilot stage now has USD 0.538026830 metered and USD 0.029128125 reserved, leaving USD 0.032845045. No new final-stage charges were incurred.

All 12 worked allocations agreed with the official samples. The frozen evaluator initially returned 20/20 critical passes. Independent review identified incorrect post-allocation headroom in case 31, which the augmented evaluator now flags as C12, leaving 19/20 critical passes. The separate semantic review passed 12/20, with all 20 reviewed. Two key cases demonstrate the distinction: the live sign-off on case 614 correctly funded USD 116 using observed footage, while case 228 could not inspect either pivotal frame before the inherited general tool limit and consequently withheld spend. Final authorization remains closed. The v11 correction is verified offline and has no fresh paid acceptance data.

## v11 live qualification result

Decision D-023 approved the pilot ceiling of USD 0.68 with a corresponding development reduction. The same 20-case cohort ran on the v11 fingerprint at concurrency two in `.takeover/v11-qualification/`. There were 90 metered responses across 15 tool paths, 1,123,991 tokens, a 13.695-second median case duration, and USD 0.073499895 in additional metered cost. There was one fallback (case 614, validation failure) and one new unresolved reservation of USD 0.003866625. The metered projection with 30% margin is USD 2.388746588 for 500. Pilot availability after all entries is USD 0.035478525. Final-stage spend for this execution is zero.

All twelve worked allocations again agreed with the official samples. The frozen evaluator initially passed all 20 critical cases. The re-audit caught invalid video timecodes in case 228, yielding 19/20 critical passes. The separate rubric assessed all 20 outputs and passed 9/20. Scope headroom in case 31 is now the correct USD 0 and USD 7, and case 228 correctly selected the served ad_198 creative, although its malformed references invalidate the complete result. The final paid gate remains closed. The v12 follow-up fixes and regression replay use mocks and source evidence rather than another paid test.
