"""Run one logged, budget-limited evaluation of the candidate policy.

With --benchmark, only measure how long an evaluation of the starting policy
takes. This is allowed before the first evaluation and uses no budget.
"""

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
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

MAX_EVALUATIONS = 50
TIMEOUT_SECONDS = 30
TOP_EVENTS = 20
LIMITS = {
    "probation_ratio": (0.01, 0.50),
    "admission_ratio": (0.001, 1.0),
}

# Benchmarks may only run this policy with these parameters. The hash is of the
# text of src/policies/candidate.py as first committed.
STARTING_POLICY_SHA256 = (
    "54a6529784f2998049f83a5e00649b40b9b8a1bdd3fa05498d98ed601dd50d8f"
)
STARTING_PARAMETERS = {"probation_ratio": 0.20, "admission_ratio": 1.0}


class BenchmarkRefused(Exception):
    """Why a benchmark may not run."""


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


def start_simulator(output):
    """Run the unchanged simulator CLI in its own process."""
    return subprocess.run(
        [sys.executable, str(SIMULATOR), "--output", str(output)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=TIMEOUT_SECONDS,
    )


def run_simulator(output):
    """Return the simulator's results and any error."""
    try:
        process = start_simulator(output)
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
            results, error = run_simulator(RUNS / f"eval-{number:02d}.json")
            status = "failed" if error else "completed"

        record = {
            "event": "finished",
            "evaluation": number,
            "status": status,
            "error": error,
            "results": shorten(results) if results is not None else None,
        }
        append(log, record)
        return {
            **record,
            "evaluations_remaining": MAX_EVALUATIONS - number,
        }


def require_starting_policy():
    """Refuse anything but the original policy and parameters."""
    inputs, error = read_inputs()
    if error:
        raise BenchmarkRefused(error)
    policy = inputs["policy_code"].encode("utf-8")
    if hashlib.sha256(policy).hexdigest() != STARTING_POLICY_SHA256:
        raise BenchmarkRefused("The policy is not the original starting policy")
    if inputs["candidate_parameters"] != STARTING_PARAMETERS:
        raise BenchmarkRefused("The parameters are not the original ones")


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


def benchmark():
    """Time one run of LRU and the starting policy, without any metrics."""
    RUNS.mkdir(exist_ok=True)
    with LOG.open("a+", encoding="utf-8") as log:
        # The same lock as evaluate(), held until the benchmark ends, so an
        # evaluation cannot start in between. Nothing is written to this log.
        fcntl.flock(log, fcntl.LOCK_EX)
        if count_evaluations(log) > 0:
            raise BenchmarkRefused("The official evaluations have started")
        require_starting_policy()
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
