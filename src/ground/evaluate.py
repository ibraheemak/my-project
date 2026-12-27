"""Run one logged, budget-limited evaluation of the candidate policy.

With --benchmark, only measure how long an evaluation of the starting policy
takes. This is allowed before the first evaluation and uses no budget.

experiments/grid_search.py calls evaluate_next_grid_point(), which has its own
log and budget and only accepts the starting policy and the fixed GRID.
"""

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SIMULATOR = ROOT / "src/ground/simulator.py"
POLICY = ROOT / "src/policies/candidate.py"
CANDIDATE_CONFIG = ROOT / "configs/candidate.yaml"
DIAGNOSTICS_CONFIG = ROOT / "configs/diagnostics.yaml"
GROUND_CONFIG = ROOT / "configs/ground.yaml"
TRAINING_DATA = ROOT / "data/train"
RUNS = ROOT / "runs"
LOG = RUNS / "log.jsonl"
BENCHMARKS = RUNS / "benchmarks.jsonl"
GRID_RUNS = RUNS / "grid_search"
GRID_LOG = GRID_RUNS / "log.jsonl"

MAX_EVALUATIONS = 50
TIMEOUT_SECONDS = 30
TOP_EVENTS = 20
LIMITS = {
    "probation_ratio": (0.01, 0.50),
    "admission_ratio": (0.001, 1.0),
}

# The grid search budget is one evaluation for each combination, in this order.
# The grid is kept here, and not in experiments/, because this file is protected.
PROBATION_RATIOS = [0.01, 0.10, 0.20, 0.35, 0.50]
ADMISSION_RATIOS = [
    0.001, 0.005, 0.01, 0.025, 0.05, 0.10, 0.25, 0.50, 0.75, 1.0,
]
GRID = [
    {"probation_ratio": probation, "admission_ratio": admission}
    for probation, admission in product(PROBATION_RATIOS, ADMISSION_RATIOS)
]

# Benchmarks and grid search may only run this policy, and benchmarks only with
# these parameters. The hash is of the text of src/policies/candidate.py, after
# the fix that keeps rejected objects out of its queues.
STARTING_POLICY_SHA256 = (
    "1575e3a74d58da069f6dde7ee4f89e16c1b18a245821e1326cc0e89efab79d27"
)
STARTING_PARAMETERS = {"probation_ratio": 0.20, "admission_ratio": 1.0}


class BenchmarkRefused(Exception):
    """Why a benchmark may not run. Grid search shares some of the checks."""


def count_evaluations(log):
    """Count started evaluations. A damaged log raises an error."""
    log.seek(0)
    return sum(json.loads(line)["event"] == "started" for line in log)


def append(log, record):
    """Write one line and force it to disk."""
    record["time"] = datetime.now(timezone.utc).isoformat()
    log.write(json.dumps(record, default=str) + "\n")
    log.flush()
    os.fsync(log.fileno())


def read_inputs():
    """Read what will be evaluated. Return the inputs and any error."""
    inputs = {
        "policy_code": None,
        "candidate_parameters": None,
        "diagnostic_settings": None,
    }
    try:
        inputs["policy_code"] = POLICY.read_text(encoding="utf-8")
        candidate = yaml.safe_load(CANDIDATE_CONFIG.read_text("utf-8"))
        inputs["candidate_parameters"] = candidate["parameters"]
        inputs["diagnostic_settings"] = yaml.safe_load(
            DIAGNOSTICS_CONFIG.read_text("utf-8")
        )
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        return inputs, f"Cannot read inputs: {error!r}"
    return inputs, None


def find_violation(hypothesis, parameters):
    """Return why the attempt breaks a rule, or None."""
    if not hypothesis.strip():
        return "The hypothesis must not be empty"
    if not isinstance(parameters, dict):
        return "Candidate parameters must be a mapping"
    for name, (low, high) in LIMITS.items():
        value = parameters.get(name)
        if name in parameters and not (
            type(value) in (int, float) and low <= value <= high
        ):
            return f"{name} must be between {low} and {high}"
    return None


def start_simulator(output, candidate_config=None):
    """Run the unchanged simulator CLI in its own process."""
    command = [sys.executable, str(SIMULATOR), "--output", str(output)]
    if candidate_config is not None:
        command += ["--candidate-config", str(candidate_config)]
    return subprocess.run(
        command,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=TIMEOUT_SECONDS,
    )


def run_simulator(output, candidate_config=None):
    """Return the simulator's results and any error."""
    try:
        process = start_simulator(output, candidate_config)
        if process.returncode != 0:
            detail = process.stderr[-2000:].strip()
            return None, f"Exit code {process.returncode}: {detail}"
        return json.loads(output.read_text("utf-8")), None
    except subprocess.TimeoutExpired:
        return None, f"Stopped after {TIMEOUT_SECONDS} seconds"
    except (OSError, ValueError) as error:
        return None, f"No valid simulator output: {error!r}"


def shorten(results):
    """Keep only the costliest windows and regret evictions."""
    for result in results:
        for run in (result["baseline"], result["candidate"]):
            for key in ("window_diagnostics", "regret_evictions"):
                if run[key] is not None:
                    run[key] = sorted(
                        run[key],
                        key=lambda event: event["missed_bytes"],
                        reverse=True,
                    )[:TOP_EVENTS]
    return results


def attempt(
    log, number, hypothesis, inputs, input_error, output, candidate_config=None
):
    """Log the start, run the simulator, and return the finished record."""
    # Logged before running, so a crash still uses up an evaluation.
    append(log, {
        "event": "started",
        "evaluation": number,
        "hypothesis": hypothesis,
        **inputs,
    })

    results = None
    error = input_error or find_violation(
        hypothesis, inputs["candidate_parameters"]
    )
    if error:
        status = "rejected"
    else:
        results, error = run_simulator(output, candidate_config)
        status = "failed" if error else "completed"

    return {
        "event": "finished",
        "evaluation": number,
        "status": status,
        "error": error,
        "results": shorten(results) if results is not None else None,
    }


def evaluate(hypothesis):
    RUNS.mkdir(exist_ok=True)
    with LOG.open("a+", encoding="utf-8") as log:
        # One evaluation at a time, so two sessions cannot share a number.
        fcntl.flock(log, fcntl.LOCK_EX)

        used = count_evaluations(log)
        if used >= MAX_EVALUATIONS:
            return {
                "status": "refused",
                "error": f"All {MAX_EVALUATIONS} evaluations are used",
                "evaluations_remaining": 0,
            }

        number = used + 1
        inputs, input_error = read_inputs()

        record = attempt(
            log, number, hypothesis, inputs, input_error,
            RUNS / f"eval-{number:02d}.json",
        )
        append(log, record)
        return {
            **record,
            "evaluations_remaining": MAX_EVALUATIONS - number,
        }


def read_starting_policy():
    """Read the inputs. Refuse anything but the original policy."""
    inputs, error = read_inputs()
    if error:
        raise BenchmarkRefused(error)
    policy = inputs["policy_code"].encode("utf-8")
    if hashlib.sha256(policy).hexdigest() != STARTING_POLICY_SHA256:
        raise BenchmarkRefused("The policy is not the original starting policy")
    return inputs


def count_training_traces():
    """Count the configured traces. Refuse any outside data/train/."""
    try:
        traces = yaml.safe_load(GROUND_CONFIG.read_text("utf-8"))["traces"]
        if not isinstance(traces, list) or not traces:
            raise ValueError("traces must be a non-empty list")
        names = [trace["path"] for trace in traces]
        # resolve() follows ".." and links, so neither can leave the folder.
        paths = [(ROOT / name).resolve() for name in names]
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        raise BenchmarkRefused(f"Cannot read the traces: {error!r}") from error

    for name, path in zip(names, paths):
        if not path.is_relative_to(TRAINING_DATA):
            raise BenchmarkRefused(f"Not a training trace: {name}")
        if not path.is_file():
            raise BenchmarkRefused(f"Trace does not exist: {name}")
    return len(traces)


def read_grid_log():
    """Return the grid search records. A log that breaks the grid is an error."""
    if not GRID_LOG.exists():
        return []
    lines = GRID_LOG.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    started = [
        (record["evaluation"], record["candidate_parameters"])
        for record in records if record["event"] == "started"
    ]
    if started != list(enumerate(GRID, start=1))[:len(started)]:
        raise ValueError("The grid search log does not follow the grid")
    return records


def mean_relative_reduction(results):
    """Weight every trace equally. None if any trace has no reduction."""
    reductions = [result["relative_bmr_reduction"] for result in results]
    if not reductions or None in reductions:
        return None
    return sum(reductions) / len(reductions)


def evaluate_next_grid_point():
    """Evaluate the first combination of GRID that was never started.

    The caller cannot choose the policy or the parameters, so this gives no way
    to evaluate anything else outside the budget of evaluate().
    """
    # Copilot sets this in the agent's shell. It is only a reminder, because the
    # variable can be removed: the sandbox is what blocks the grid search files.
    if os.environ.get("COPILOT_CLI"):
        return {
            "status": "refused",
            "error": "Grid search must be run by a person, not by the agent",
            "evaluations_remaining": None,
        }

    GRID_RUNS.mkdir(parents=True, exist_ok=True)
    with LOG.open("a+", encoding="utf-8") as lock:
        # All modes share the lock of evaluate(), so only one simulation runs
        # at a time. Nothing is written to that log.
        fcntl.flock(lock, fcntl.LOCK_EX)

        used = sum(r["event"] == "started" for r in read_grid_log())
        remaining = len(GRID) - used
        if remaining == 0:
            return {
                "status": "refused",
                "error": f"All {len(GRID)} grid search evaluations are used",
                "evaluations_remaining": 0,
            }

        number = used + 1
        outputs = [
            GRID_RUNS / f"eval-{n:02d}.json" for n in range(1, len(GRID) + 1)
        ]
        try:
            inputs = read_starting_policy()
            count_training_traces()
            if any(output.exists() for output in outputs[used:]):
                raise BenchmarkRefused(
                    "Result files exist for evaluations that are not in the "
                    "grid search log"
                )
        except BenchmarkRefused as refusal:
            return {
                "status": "refused",
                "error": str(refusal),
                "evaluations_remaining": remaining,
            }

        parameters = GRID[used]
        hypothesis = "Grid search: " + ", ".join(
            f"{name}={value}" for name, value in parameters.items()
        )
        with (
            GRID_LOG.open("a", encoding="utf-8") as log,
            tempfile.TemporaryDirectory() as folder,
        ):
            # The simulator reads this file instead of configs/candidate.yaml.
            candidate_config = Path(folder) / "candidate.yaml"
            candidate_config.write_text(
                yaml.safe_dump({"parameters": parameters}), encoding="utf-8"
            )
            record = attempt(
                log, number, hypothesis,
                {**inputs, "candidate_parameters": parameters}, None,
                outputs[used], candidate_config,
            )
            if read_inputs()[0]["policy_code"] != inputs["policy_code"]:
                record.update(
                    status="failed",
                    error="The policy changed during the evaluation",
                    results=None,
                )
            record["mean_relative_bmr_reduction"] = (
                mean_relative_reduction(record["results"])
                if record["results"] is not None else None
            )
            append(log, record)
        return {
            **record,
            "candidate_parameters": parameters,
            "evaluations_remaining": remaining - 1,
        }


def benchmark():
    """Time one run of LRU and the starting policy, without any metrics."""
    RUNS.mkdir(exist_ok=True)
    with LOG.open("a+", encoding="utf-8") as log:
        # The same lock as evaluate(), held until the benchmark ends, so an
        # evaluation cannot start in between. Nothing is written to this log.
        fcntl.flock(log, fcntl.LOCK_EX)
        if count_evaluations(log) > 0 or read_grid_log():
            raise BenchmarkRefused("The official evaluations have started")
        inputs = read_starting_policy()
        if inputs["candidate_parameters"] != STARTING_PARAMETERS:
            raise BenchmarkRefused("The parameters are not the original ones")
        traces = count_training_traces()

        started = time.perf_counter()
        try:
            # The metrics are discarded, never stored.
            process = start_simulator(os.devnull)
            status = "completed" if process.returncode == 0 else "failed"
        except subprocess.TimeoutExpired:
            status = "timeout"
        except OSError:
            status = "failed"
        elapsed = time.perf_counter() - started

        report = {
            "status": status,
            "elapsed_seconds": round(elapsed, 3),
            "traces": traces,
        }
        with BENCHMARKS.open("a", encoding="utf-8") as benchmarks:
            append(benchmarks, dict(report))
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--hypothesis")
    mode.add_argument(
        "--benchmark",
        action="store_true",
        help="only measure the runtime of the starting policy",
    )
    args = parser.parse_args()

    if args.benchmark:
        try:
            report = benchmark()
        except BenchmarkRefused as refusal:
            print(f"error: benchmark refused: {refusal}", file=sys.stderr)
            return 1
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"error: benchmark log problem: {error!r}", file=sys.stderr)
            return 1
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "completed" else 1

    try:
        record = evaluate(args.hypothesis)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: evaluation log problem: {error!r}", file=sys.stderr)
        return 1

    print(json.dumps(record, indent=2))
    return 0 if record["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
