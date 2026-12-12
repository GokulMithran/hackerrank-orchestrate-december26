# Interview reference (living document — exact values first, then why)

Status: draft during build; numbers marked **TBD** are filled from real runs only.

## 20-second opening
For each of 500 client requests the agent decides which existing ads to fund in which approved scopes, how much, and what to test.
Core invariant: **every number in output.csv comes from deterministic Python over evidence visible at `as_of`; the model never writes money**.
Flow: bootstrap request + scopes → model picks tools (candidates, limits, comparisons, video segments, media frames…) → model submits
request-specific policy with verbatim question spans → engine allocates → model explains → validator checks every cited id → CSV.

## Repo map (entry points)
| What | Where |
|---|---|
| CLI | `code/main.py` (`--offline` = deterministic baseline, `--cases`, `--run-class`) |
| Batch runner, checkpoint/resume | `code/runner.py` |
| Agent loop (adaptive, bounded) | `code/agent/loop.py` |
| Tools exposed to the model | `code/agent/tools.py` |
| Policy schema + span validation | `code/agent/policy.py`, `code/contracts/models.py::RequestPolicy` |
| Final-answer validation, CSV assembly | `code/agent/assemble.py` |
| Fallback | `code/agent/fallback.py` |
| Engine (cutoff, snapshots, metrics, allocation) | `code/engine/*` (Codex, WO-1) |
| Cost ledger | `code/providers/ledger.py` |
| Media (ffprobe/ffmpeg) | `code/media/frames.py` |
| Evaluator (independent) | `code/evaluation/*` (Codex, WO-2) |
| Final-run gate | `code/tools/gate.py` |

## Exact values
- Model: `claude-haiku-5-5`, adaptive thinking, effort `low`; max_tokens 4000 per turn.
- Limits per case: 8 investigative tool calls, 2 revisions, 90 s wall clock, $0.03 cost ceiling.
- Budget: $15 total; ceilings pilot $0.50 / dev $2 / final $5 / eval $1.50; reserve $6 not spendable automatically.
- Final-run gate (D-008): critical invariants 100%, semantic ≥95%, pilot fallback ≤10%, projected final ≤$5 (+30% margin), one clean fingerprint.
- Measured cost per case: **TBD (pilot)**. Fallback rate: **TBD**. Evaluator pass rate: **TBD**.

## Key decisions (see docs/decision_log.md)
- D-002 samples are contaminated dev fixtures; pilot uses stratified scored cases recorded in `docs/pilot_cases.md`.
- D-007 NULL scope cap = no scope-level cap (assumption; switch `NULL_SCOPE_CAP_MEANS_UNBOOKABLE`).
- D-009 agent reaches the engine only through `agent/engine_api.py`; allocations never come from the model.

## Who wrote what
- Claude Code (this session): providers, ledger, media, agent tools/loop/policy/assembly/fallback, runner, CLI, gate, pilot selection.
- Codex (work orders WO-1, WO-2): engine + output writer; independent evaluator + mutation suite.
- Cross-review: Claude inspects Codex diffs and reruns proofs; Codex inspects Claude's agent code (**TBD**).

## Bug narrative (self-debugged)
- `code/__init__.py` shadowed Python's stdlib `code` module → removed it, set `pythonpath = .` in `code/pytest.ini`.
- Output header is `unallocated_budget_usd`, not `unallocated_usd` → caught while writing WO-2 by checking `dataset/sample_output.csv`.

## Known limitations
- TBD after pilot and evaluation.
