# Campaign allocation agent

Use Python 3.10+ and put FFmpeg and FFprobe on PATH. Put the release inputs in the sibling dataset folder or set ORCH_DATA_DIR to their absolute path. From the repository root, install dependencies with:

    python -m pip install -r code/requirements.txt

Generate and independently evaluate the offline baseline:

    python code/main.py --offline
    python code/evaluation/main.py --output output.csv --requests dataset/marketing_requests.csv --traces code/traces/offline --md code/evaluation/evaluation.md

From an extracted archive, remove the code/ prefix and set ORCH_DATA_DIR explicitly. The default CSV destination is one directory above the extracted code. Set --out to choose another path. Use a fresh --trace-dir if the input or runnable code fingerprint changes.

Paid mode requires ANTHROPIC_API_KEY in the process environment. For an authorized pilot, supply a recorded subset using --sample or --cases and --run-class pilot. The full paid invocation is:

    python code/main.py --run-class final --gate-evidence path/to/release-evidence.json

The release evidence contains final_fingerprint, pilot_traces, pilot_verdicts, tests_verified, sample_regression_verified and open_critical_defects. Export pilot verdicts using the evaluator's --json and --semantic-reviews options. Independent reviews are keyed by case ID. Each review supplies request_intent, evidence_support, allocation_explanation, comparison_and_experiment and creative_and_media judgments and a detail citing the underlying evidence. Use pass, fail, uncertain or not_applicable for each dimension. The first three require a judgment. Missing reviews stay unreviewed. The gate checks case correspondence, paid calls, critical and semantic pass rates, fallback, cost projection and matching configurations before dispatch.

The model selects the next investigative tool from prior results. Python controls case association, publication cutoffs, snapshot replacement, pooled metrics, scope and ad limits, and rollout amounts. When a request calls for a signed indivisible reservation, the engine verifies the current quote, projects whole outcomes from the matching delivery, and applies any signed contribution and the request's incentive. The evaluator independently verifies the quotes and projected result. Completed comparisons carry recorded arms and reconstructed results. Assignment audits can prevent pooling across deliveries. Proposed tests use the remaining rollout balance. Delivery plus reporting days determine deadline feasibility. Segment reports establish engagement statistics. FFmpeg frames supply observable creative evidence.

The evaluator rebuilds observed metrics and limits directly from the SQLite inputs. It checks CSV coverage, finances, eligibility, citations, comparisons, timestamps and clear contradictions. Semantic review remains separate. Model responses and provider availability can vary. A matching checkpoint reproduces the emitted rows. The offline baseline is deterministic for matching inputs and code.

Package a verified run through tools/package_run.py with --output, --traces, --archive and --semantic-reviews. Use --offline-rehearsal to exercise archive construction with degraded baseline traces. The rehearsal makes no network model calls.
