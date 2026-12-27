"""Run the grid search baseline: the starting policy with 50 parameter sets.

    uv run --locked python experiments/grid_search.py

Run it again to resume an interrupted search. The grid, the budget, the checks
and the records in runs/grid_search/ all belong to src/ground/evaluate.py. This
script only repeats the next evaluation and prints summaries.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ground import evaluate as ground  # noqa: E402

# Something is probably broken, and every further attempt would use budget.
MAX_FAILURES_IN_A_ROW = 3


def describe(parameters):
    return ", ".join(f"{name}={value}" for name, value in parameters.items())


def format_reduction(value):
    return "undefined" if value is None else f"{value:+.4%}"


def print_progress(record):
    outcome = (
        "mean relative BMR reduction "
        + format_reduction(record["mean_relative_bmr_reduction"])
        if record["status"] == "completed" else record["error"]
    )
    print(
        f"[{record['evaluation']:2d}/{len(ground.GRID)}] "
        f"{describe(record['candidate_parameters'])}: "
        f"{record['status']}, {outcome}",
        flush=True,
    )


def print_summary(records):
    started = sum(record["event"] == "started" for record in records)
    finished = [record for record in records if record["event"] == "finished"]
    statuses = Counter(record["status"] for record in finished)

    print("\nGrid search finished")
    print(f"  Attempted:   {started}")
    print(f"  Completed:   {statuses['completed']}")
    print(f"  Failed:      {statuses['failed']}")
    print(f"  Rejected:    {statuses['rejected']}")
    print(f"  Interrupted: {started - len(finished)}")

    ranked = [
        record for record in finished
        if record["mean_relative_bmr_reduction"] is not None
    ]
    if not ranked:
        print("\nNo evaluation has a mean relative BMR reduction.")
        return

    # max() keeps the earliest evaluation if several are equal.
    best = max(ranked, key=lambda r: r["mean_relative_bmr_reduction"])
    number = best["evaluation"]
    print("\nBest TRAINING result (preliminary, not the final selection)")
    print(f"  Evaluation:  {number}")
    print(f"  Parameters:  {describe(ground.GRID[number - 1])}")
    print(
        "  Mean relative BMR reduction: "
        + format_reduction(best["mean_relative_bmr_reduction"])
    )
    print("The final policy is chosen on the validation set (docs/spec.md).")


def main(argv=None):
    argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    ).parse_args(argv)

    failures = 0
    try:
        while True:
            record = ground.evaluate_next_grid_point()
            if record["status"] == "refused":
                if record["evaluations_remaining"] == 0:
                    break
                print(f"error: refused: {record['error']}", file=sys.stderr)
                return 1

            print_progress(record)
            failures = 0 if record["status"] == "completed" else failures + 1
            if (
                failures == MAX_FAILURES_IN_A_ROW
                and record["evaluations_remaining"] > 0
            ):
                print(
                    f"error: stopped after {failures} failures in a row. "
                    "Fix the cause, then run this again to resume.",
                    file=sys.stderr,
                )
                return 1

        print_summary(ground.read_grid_log())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: grid search log problem: {error!r}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "\nInterrupted. Run this again to resume. An evaluation that was "
            "running has used its budget.",
            file=sys.stderr,
        )
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
