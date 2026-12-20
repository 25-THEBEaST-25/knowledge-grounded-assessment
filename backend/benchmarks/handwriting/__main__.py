"""Command line: python -m backend.benchmarks.handwriting --dataset <manifest.json> --out <folder> [--strict]

Exit codes: 0 done; 1 done but --strict and some sheets failed or were invalid; 2 nothing was evaluated
because the manifest is unusable or the OCR engine is unavailable.
"""
import argparse
import sys

from backend.app.project_env import load_project_env

load_project_env()  # OCR_* settings, before the pipeline is imported

from backend.benchmarks.handwriting.dataset import DatasetError, load_dataset
from backend.benchmarks.handwriting.report import write_reports
from backend.benchmarks.handwriting.runner import BenchmarkAborted, run_benchmark


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.benchmarks.handwriting",
                                     description="Score the SNAPTIX OCR pipeline against manually transcribed answer sheets.")
    parser.add_argument("--dataset", required=True, help="path to the dataset's manifest.json")
    parser.add_argument("--out", required=True, help="folder for results.json, samples.csv, answers.csv and summary.md")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any sheet failed or any entry was invalid")
    args = parser.parse_args(argv)

    try:
        dataset = load_dataset(args.dataset)
        result = run_benchmark(dataset)
    except (DatasetError, BenchmarkAborted) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    paths = write_reports(result, args.out)

    counts = result["summary"]["counts"]
    print(f"{counts['entries']} entries: {counts['evaluated']} evaluated, {counts['failed']} failed, "
          f"{counts['invalid']} invalid")
    for skipped in result["summary"]["skipped"]:
        print(f"  {skipped['sample_id']}: {skipped['status']}: {'; '.join(skipped['reasons'])}")
    print(f"reports: {', '.join(str(p) for p in paths.values())}")
    if args.strict and (counts["failed"] or counts["invalid"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
