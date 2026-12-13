from pathlib import Path
from evaluation.evaluate import Verdict


def cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def write_markdown(verdicts: list[Verdict], path: Path) -> None:
    lines = ["| Check | Cases checked | Failures |", "| --- | ---: | ---: |"]
    for index in range(1, 13):
        code = f"C{index}"
        checked = sum(code in v.steps for v in verdicts)
        failed = sum(any(f.startswith(code + ":") for f in v.critical_failures) for v in verdicts)
        lines.append(f"| {code} | {checked} | {failed} |")
    passed = sum(not v.critical_failures for v in verdicts)
    rate = f"{100 * passed / len(verdicts):.2f}%" if verdicts else "N/A"
    lines.extend(["", f"Critical-invariant pass rate: {passed}/{len(verdicts)} ({rate}).",
                  f"Semantic notes (non-blocking): {sum(len(v.semantic_notes) for v in verdicts)}.",
                  f"Semantic reviews passed: {sum(v.semantic_verdict == 'pass' for v in verdicts)}/{len(verdicts)}. "
                  f"Unreviewed: {sum(v.semantic_verdict == 'unreviewed' for v in verdicts)}.",
                  "", "| case_id | verdict | semantic review | first reason | steps |", "| --- | --- | --- | --- | --- |"])
    for v in verdicts:
        reasons = v.critical_failures or v.semantic_notes or ["All critical checks passed"]
        lines.append(f"| {cell(v.case_id)} | {v.verdict} | {v.semantic_verdict} | {cell(reasons[0])} | {', '.join(v.steps)} |")
    if any(v.critical_failures or v.semantic_notes for v in verdicts):
        lines.extend(["", "Detailed findings:", ""])
        for v in verdicts:
            for reason in v.critical_failures:
                lines.append(f"- {cell(v.case_id)} — {cell(reason)}")
            for note in v.semantic_notes:
                lines.append(f"- {cell(v.case_id)} — semantic note: {cell(note)}")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
