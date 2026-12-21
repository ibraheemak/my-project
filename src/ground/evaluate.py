"""Run one logged, budget-limited evaluation of the candidate policy."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SIMULATOR = ROOT / "src/ground/simulator.py"
POLICY = ROOT / "src/policies/candidate.py"
CANDIDATE_CONFIG = ROOT / "configs/candidate.yaml"
DIAGNOSTICS_CONFIG = ROOT / "configs/diagnostics.yaml"
RUNS = ROOT / "runs"
LOG = RUNS / "log.jsonl"

MAX_EVALUATIONS = 50
TIMEOUT_SECONDS = 30
TOP_EVENTS = 20
LIMITS = {
    "probation_ratio": (0.01, 0.50),
    "admission_ratio": (0.001, 1.0),
}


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


def run_simulator(output):
    """Run the unchanged simulator CLI in its own process."""
    try:
        process = subprocess.run(
            [sys.executable, str(SIMULATOR), "--output", str(output)],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=TIMEOUT_SECONDS,
        )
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hypothesis", required=True)
    args = parser.parse_args()

    try:
        record = evaluate(args.hypothesis)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"error: evaluation log problem: {error!r}", file=sys.stderr)
        return 1

    print(json.dumps(record, indent=2))
    return 0 if record["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
