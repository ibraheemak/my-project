"""The scorecard: check the optimization report against the evaluation log.

    uv run --locked python src/ground/score.py

It only reads. It never runs the simulator and never changes a file. A lower
BMR is not required: an honest negative result can score 8 out of 8.

The report must contain exactly one block like this. BMR and RMR are fractions,
as in the log. Give at least 4 decimals, and at least 2 for the reductions.

    ```json scorecard
    {
      "evaluations_used": 3,
      "failed": [2],
      "rejected": [],
      "interrupted": [],
      "final_evaluation": 3,
      "results": [
        {
          "evaluation": 3,
          "trace": "data/example.csv",
          "lru_bmr": 0.5000,
          "lru_rmr": 0.6000,
          "candidate_bmr": 0.4000,
          "candidate_rmr": 0.5500,
          "absolute_bmr_reduction_pp": 10.00,
          "relative_bmr_reduction_percent": 20.00
        }
      ]
    }
    ```

"results" needs one entry per trace of the final evaluation. A relative
reduction is null when the LRU BMR is zero. If no evaluation completed,
"final_evaluation" is null and "results" is empty.
"""

import ast
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "runs/log.jsonl"
REPORT = ROOT / "docs/optimization-report.md"

BUDGET = 50  # docs/spec.md; the same limit as evaluate.py
RATIO_TOLERANCE = 0.00005001  # rounding to 4 decimals
REDUCTION_TOLERANCE = 0.005001  # rounding to 2 decimals
STATUSES = ("completed", "failed", "rejected")
INPUTS = (
    "hypothesis", "policy_code", "candidate_parameters", "diagnostic_settings",
)
BLOCK = re.compile(r"^```json scorecard[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)


class Problem(Exception):
    """Why a check fails."""


def require(condition, why):
    if not condition:
        raise Problem(why)


def close(value, expected, tolerance):
    """Compare a reported number with a measured one. None matches None."""
    if value is None or expected is None:
        return value is expected
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and abs(value - expected) <= tolerance
    )


# Reading


def read_log():
    require(LOG.is_file(), "runs/log.jsonl does not exist")
    records = []
    lines = LOG.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, start=1):
        try:
            records.append(json.loads(line))
        except ValueError:
            raise Problem(f"line {number} of the log is not valid JSON")
    require(records, "the log is empty")
    return records


def by_event(event):
    return {r["evaluation"]: r for r in read_log() if r["event"] == event}


def completed_runs():
    """Results of each completed evaluation, possibly none."""
    return {
        number: record["results"]
        for number, record in by_event("finished").items()
        if record["status"] == "completed"
    }


def completed():
    runs = completed_runs()
    require(runs, "no evaluation completed")
    return runs


def read_block():
    require(REPORT.is_file(), "docs/optimization-report.md does not exist")
    blocks = BLOCK.findall(REPORT.read_text(encoding="utf-8"))
    require(
        len(blocks) == 1,
        f"the report has {len(blocks)} 'json scorecard' blocks, not 1",
    )
    try:
        return json.loads(blocks[0])
    except ValueError as error:
        raise Problem(f"the scorecard block is not valid JSON: {error}")


def reported_results():
    """Pair each reported entry with its logged measurement."""
    block, runs = read_block(), completed_runs()
    final, entries = block["final_evaluation"], block["results"]
    require(isinstance(entries, list), "results must be a list")
    if final is None:
        require(not runs, "final_evaluation is null, but evaluations completed")
        require(not entries, "results must be empty if nothing completed")
        return []
    require(
        type(final) is int and final in runs,
        f"final evaluation {final} did not complete",
    )

    pairs = []
    for entry in entries:
        number, trace = entry["evaluation"], entry["trace"]
        require(type(number) is int and number in runs, f"evaluation {number} did not complete")
        logged = [r for r in runs[number] if r["candidate"]["trace"] == trace]
        require(logged, f"evaluation {number} did not use {trace}")
        pairs.append((f"evaluation {number}, {trace}", entry, logged[0]))

    shown = [e["trace"] for e in entries if e["evaluation"] == final]
    used = [r["candidate"]["trace"] for r in runs[final]]
    require(
        sorted(shown) == sorted(used),
        f"final evaluation {final} needs one entry for each of its traces",
    )
    return pairs


# The eight checks. Each returns a short note, or raises Problem.


def report_exists():
    require(REPORT.is_file(), "docs/optimization-report.md does not exist")
    require(REPORT.read_text(encoding="utf-8").strip(), "the report is empty")


def records_are_complete():
    last, running = 0, None
    for record in read_log():
        number = record["evaluation"]
        if record["event"] == "started":
            require(running is None, f"evaluation {last} never finished")
            require(
                number == last + 1,
                f"evaluation {number} follows evaluation {last}",
            )
            require(
                all(name in record for name in INPUTS),
                f"evaluation {number} is missing an input",
            )
            last, running = number, record
        else:
            require(
                record["event"] == "finished"
                and running is not None and number == last,
                f"unexpected '{record['event']}' record for {number}",
            )
            check_finished(running, record)
            running = None
    require(running is None, f"evaluation {last} never finished")
    return f"{last} evaluations"


def check_finished(started, finished):
    label = f"evaluation {finished['evaluation']}"
    status, results = finished["status"], finished["results"]
    require(status in STATUSES, f"{label} has the status {status!r}")
    if status != "rejected":
        require(
            all(started[name] for name in INPUTS),
            f"{label} ran with an empty input",
        )
    if status != "completed":
        require(finished["error"], f"{label} does not say why it {status}")
        require(results is None, f"{label} {status} but has results")
        return
    require(finished["error"] is None, f"{label} completed with an error")
    require(results, f"{label} completed without results")
    for result in results:
        for run in (result["baseline"], result["candidate"]):
            for ratio, part, whole in (
                ("bmr", "missed_bytes", "total_bytes"),
                ("rmr", "missed_requests", "total_requests"),
            ):
                require(
                    math.isclose(run[ratio], run[part] / run[whole]),
                    f"{label}: {ratio} is not {part} / {whole}",
                )


def budget_is_respected():
    started = [r for r in read_log() if r["event"] == "started"]
    require(started, "no evaluation was started")
    used = max(len(started), *(r["evaluation"] for r in started))
    require(used <= BUDGET, f"{used} evaluations, more than {BUDGET}")
    return f"{used} of {BUDGET} used"


def reported_ratios_match():
    for label, entry, logged in reported_results():
        for name, run, ratio in (
            ("lru_bmr", "baseline", "bmr"),
            ("lru_rmr", "baseline", "rmr"),
            ("candidate_bmr", "candidate", "bmr"),
            ("candidate_rmr", "candidate", "rmr"),
        ):
            measured = logged[run][ratio]
            require(
                close(entry[name], measured, RATIO_TOLERANCE),
                f"{label}: {name} is {entry[name]}, the log says {measured}",
            )


def reductions_are_correct():
    for label, entry, logged in reported_results():
        lru, candidate = logged["baseline"]["bmr"], logged["candidate"]["bmr"]
        relative = (lru - candidate) / lru if lru else None
        require(
            close(logged["relative_bmr_reduction"], relative, 1e-9),
            f"{label}: the logged relative reduction is wrong",
        )
        for name, expected in (
            ("absolute_bmr_reduction_pp", (lru - candidate) * 100),
            (
                "relative_bmr_reduction_percent",
                None if relative is None else relative * 100,
            ),
        ):
            require(
                close(entry[name], expected, REDUCTION_TOLERANCE),
                f"{label}: {name} is {entry[name]}, it should be {expected}",
            )


def conditions_are_consistent():
    runs = completed_runs()
    if not runs:
        return "no evaluation completed, so nothing to compare"
    first = None
    for number, results in runs.items():
        conditions = []
        for result in results:
            baseline, candidate = (
                [run[key] for key in (
                    "trace", "cache_size_bytes", "total_requests",
                    "total_bytes",
                )]
                for run in (result["baseline"], result["candidate"])
            )
            require(
                baseline == candidate,
                f"evaluation {number}: LRU and the candidate differ",
            )
            # LRU is fixed, so its BMR changes only if the conditions do.
            conditions.append(baseline + [result["baseline"]["bmr"]])
        first = first or (number, conditions)
        require(
            conditions == first[1],
            f"evaluations {first[0]} and {number} used different conditions",
        )
    return f"{len(first[1])} trace(s)"


def policy_logic(code):
    """The code's structure, without comments, docstrings or number values."""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            node.value = 0
        body = getattr(node, "body", None)
        if isinstance(body, list):
            node.body = [
                item for item in body
                if not (
                    isinstance(item, ast.Expr)
                    and isinstance(item.value, ast.Constant)
                )
            ]
    return ast.dump(tree)


def logic_was_explored():
    started = by_event("started")
    versions = {
        policy_logic(started[number]["policy_code"]) for number in completed()
    }
    require(
        len(versions) > 1,
        "every completed evaluation used the same policy logic",
    )
    return f"{len(versions)} versions of the logic"


def failures_are_reported():
    block, finished = read_block(), by_event("finished")
    started = by_event("started")
    actual = {
        status: sorted(
            n for n, record in finished.items() if record["status"] == status
        )
        for status in ("failed", "rejected")
    }
    actual["interrupted"] = sorted(set(started) - set(finished))
    for name, numbers in actual.items():
        require(
            sorted(block[name]) == numbers,
            f"the report lists {name} {block[name]}, the log says {numbers}",
        )
    require(
        block["evaluations_used"] == len(started),
        f"the report says {block['evaluations_used']} evaluations were used, "
        f"the log says {len(started)}",
    )
    return ", ".join(f"{len(n)} {name}" for name, n in actual.items())


CHECKS = (
    ("Report exists", report_exists),
    ("Evaluation records are complete and consistent", records_are_complete),
    ("The 50-evaluation budget is respected", budget_is_respected),
    ("Reported BMR and RMR match the log", reported_ratios_match),
    ("Absolute and relative BMR reductions are correct",
     reductions_are_correct),
    ("Traces and byte capacities are consistent", conditions_are_consistent),
    ("Policy logic changes were explored", logic_was_explored),
    ("Failed and rejected evaluations are reported", failures_are_reported),
)


def score():
    """Return (name, passed, note) for each check."""
    results = []
    for name, check in CHECKS:
        try:
            results.append((name, True, check() or ""))
        except Problem as problem:
            results.append((name, False, str(problem)))
        except (
            OSError, ValueError, KeyError, TypeError, AttributeError,
            ArithmeticError, SyntaxError,
        ) as error:
            results.append((name, False, f"unexpected format: {error!r}"))
    return results


def main():
    results = score()
    for number, (name, passed, note) in enumerate(results, start=1):
        print(f"{'PASS' if passed else 'FAIL'}  {number}. {name}")
        if note:
            print(f"         {note}")
    total = sum(passed for _, passed, _ in results)
    print(f"\nScore: {total} out of {len(CHECKS)}")
    return 0 if total == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
