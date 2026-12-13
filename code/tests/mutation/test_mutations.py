import pytest

from evaluation.data import Data
from evaluation.evaluate import run
from tests.evaluation.helpers import DATA, one_case, read_rows, sample_rows, tiny_dataset
from tests.mutation.mutators import MUTATIONS, mutate


@pytest.fixture(scope="module")
def samples():
    verdicts = run(DATA / "sample_output.csv", DATA / "sample_marketing_requests.csv", DATA)
    required = {"C1", "C2", "C3", "C4", "C5", "C9"}
    findings = [(v.case_id, f) for v in verdicts for f in v.critical_failures if f.split(":")[0] in required]
    assert not findings, f"Unmodified gold findings (do not weaken checks): {findings}"
    requests = {r["case_id"]: r for r in read_rows(DATA / "sample_marketing_requests.csv")}
    passing = {v.case_id for v in verdicts if v.verdict == "pass"}
    return Data(DATA), requests, [r for r in sample_rows() if r["case_id"] in passing]


@pytest.mark.parametrize("kind,expected", MUTATIONS, ids=[m[0] for m in MUTATIONS])
def test_mutation_caught(tmp_path, samples, kind, expected):
    data, requests, rows = samples
    directory = DATA
    if kind in {"mean_of_ratios", "superseded_sum"}:
        # Samples have neither multi-delivery candidates nor visible superseded
        # outcome counts to sum: documented work-order fixture deviations.
        directory, request, row = tiny_dataset(tmp_path / "data")
        data, rows, requests = Data(directory), [row], {request["case_id"]: request}
    for base in rows:
        request = requests[base["case_id"]]
        try:
            mutated = mutate(base, kind, data.case(request, base))
            break
        except (StopIteration, LookupError):
            continue
    else:
        pytest.fail("No applicable passing base for " + kind)
    output, request_path = one_case(tmp_path, base, request)
    baseline = run(output, request_path, directory)[0]
    assert baseline.verdict == "pass", baseline.critical_failures
    output, _ = one_case(tmp_path, mutated, request)
    if kind == "broken_csv":
        with output.open("a", encoding="utf-8", newline="") as handle:
            handle.write('"unterminated quoted field\n')
    verdict = run(output, request_path, directory)[0]
    assert verdict.verdict == "fail"
    assert any(f.startswith(expected + ":") for f in verdict.critical_failures), verdict
