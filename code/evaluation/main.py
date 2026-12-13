"""CLI: python code/evaluation/main.py --output output.csv --requests ... --md ..."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.evaluate import run
from evaluation.report import write_markdown


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent campaign output evaluator")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--requests", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, default=Path("dataset"))
    parser.add_argument("--traces", type=Path)
    parser.add_argument("--md", type=Path, required=True)
    parser.add_argument("--json", type=Path, help="machine-readable verdicts used by the release gate")
    parser.add_argument("--semantic-reviews", type=Path, help="independent case-ID keyed rubric judgments")
    args = parser.parse_args(argv)
    reviews = json.loads(args.semantic_reviews.read_text(encoding="utf-8")) if args.semantic_reviews else None
    verdicts = run(args.output, args.requests, args.data_dir, args.traces, reviews)
    write_markdown(verdicts, args.md)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps([asdict(v) for v in verdicts], ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
    failed = sum(bool(v.critical_failures) for v in verdicts)
    print(f"{len(verdicts)} cases: {len(verdicts) - failed} critical passes, {failed} failures")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
