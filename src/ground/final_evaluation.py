"""The final evaluation of docs/spec.md. A person runs it once, after the search.

    uv run --locked python src/ground/final_evaluation.py \\
        --validation-config PATH --test-config PATH

Both files have the format of configs/ground.yaml. Keep them in data/validation/
and data/test/, because the agent can read everything in configs/.

It scores every completed policy of both logs on the validation traces, selects
one policy for the agent and one for grid search by the same rule, evaluates
those two on the test traces, and saves the report in runs/final_evaluation.json.
No other run is possible once it has started on the test traces.
"""

import argparse
import fcntl
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ground import evaluate, simulator  # noqa: E402

REPORT = evaluate.RUNS / "final_evaluation.json"
CORRECTNESS_CHECKS = evaluate.ROOT / "tests/test_policy_correctness.py"
SEARCHES = ("agent", "grid_search")
MAX_POINTS_ABOVE_LRU = 5


class FinalEvaluationRefused(Exception):
    """Why the final evaluation may not run."""


class PolicyFailed(Exception):
    """Why a policy did not finish correctly."""


# Running a saved policy


def run_policy(policy, config=None):
    """Replay a logged policy on the traces of a config, in its own process.

    Without a config, check SC3-SC6 on synthetic traces instead.
    """
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        (folder / "policy.py").write_text(policy["policy_code"], "utf-8")
        for file, content in (
            ("candidate.yaml", {"parameters": policy["candidate_parameters"]}),
            ("diagnostics.yaml", policy["diagnostic_settings"]),
        ):
            (folder / file).write_text(yaml.safe_dump(content), "utf-8")

        command = [sys.executable, __file__, "--worker", str(folder)]
        traces = 1
        if config is not None:
            command.append(str(Path(config).resolve()))
            traces = len(yaml.safe_load(Path(config).read_text("utf-8"))["traces"])
        # The time limit of a whole training evaluation, for every trace.
        seconds = evaluate.TIMEOUT_SECONDS * traces
        try:
            process = subprocess.run(
                command,
                cwd=evaluate.ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                timeout=seconds,
            )
        except subprocess.TimeoutExpired:
            raise PolicyFailed(f"Stopped after {seconds} seconds") from None
        if process.returncode == -signal.SIGINT:
            raise KeyboardInterrupt  # Someone stopped the run, not the policy.
        if process.returncode != 0:
            detail = process.stderr.strip().splitlines()[-1:]
            raise PolicyFailed(
                f"Exit code {process.returncode}: {''.join(detail)}"
            )
        try:
            return json.loads((folder / "results.json").read_text("utf-8"))
        except (OSError, ValueError) as error:
            raise PolicyFailed(f"No valid results: {error!r}") from error


def worker(folder, config=None):
    """The process started by run_policy(). An error ends it."""
    def simulate(ground_config):
        return simulator.simulate(
            ground_config,
            folder / "diagnostics.yaml",
            folder / "candidate.yaml",
            folder / "policy.py",
        )

    if config is not None:
        results = evaluate.shorten(simulate(config))
    else:
        # The tests are the only definition of SC3-SC6, so they are reused here.
        spec = importlib.util.spec_from_file_location(
            "policy_correctness", CORRECTNESS_CHECKS
        )
        checks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checks)
        simulator.PluginCache = checks.CheckedCache

        trace = folder / "trace.csv"
        ground_config = folder / "ground.yaml"
        ground_config.write_text(yaml.safe_dump({"traces": [
            {"path": str(trace), "cache_size_bytes": checks.CAPACITY},
        ]}), "utf-8")
        for requests in checks.TRACES.values():
            trace.write_text("".join(
                f"{time},{obj_id},{size}\n"
                for time, (obj_id, size) in enumerate(requests, start=1)
            ), "utf-8")
            simulate(ground_config)
        results = []
    (folder / "results.json").write_text(json.dumps(results), "utf-8")


# Selecting on the validation traces


def is_eligible(results):
    """No trace may have a BMR more than 5 percentage points above LRU's."""
    # Whole bytes, because 0.55 - 0.50 > 0.05 in floating point.
    return all(
        100 * (r["candidate"]["missed_bytes"] - r["baseline"]["missed_bytes"])
        <= MAX_POINTS_ABOVE_LRU * r["baseline"]["total_bytes"]
        for r in results
    )


def choose(candidates):
    """Return the eligible candidate with the highest mean, or None."""
    return max(
        (c for c in candidates if is_eligible(c["results"])),
        key=lambda c: (
            evaluate.mean_relative_reduction(c["results"]), -c["evaluation"]
        ),
        default=None,
    )


def select(name, records, validation_config):
    """Score the completed evaluations of one log and choose a policy."""
    completed = {
        record["evaluation"] for record in records
        if record["event"] == "finished" and record["status"] == "completed"
    }
    candidates = []
    for record in records:
        if record["event"] != "started":
            continue
        number = record["evaluation"]
        if number not in completed:
            continue
        outcome = "scored"
        try:
            run_policy(record)
            results = run_policy(record, validation_config)
            candidates.append({**record, "results": results})
        except PolicyFailed as failure:
            outcome = f"rejected: {failure}"
        print(f"{name}, evaluation {number}: {outcome}", file=sys.stderr)
    return choose(candidates)


# Reporting on the test traces


def describe_trace(result):
    lru, policy = result["baseline"], result["candidate"]
    # Every policy misses the first request for each object.
    lower_bound = lru["first_time_missed_bytes"] / lru["total_bytes"]
    gap = lru["bmr"] - lower_bound
    return {
        "trace": policy["trace"],
        "cache_size_bytes": policy["cache_size_bytes"],
        "lru_bmr": lru["bmr"],
        "lru_rmr": lru["rmr"],
        "bmr": policy["bmr"],
        "rmr": policy["rmr"],
        "relative_bmr_reduction": result["relative_bmr_reduction"],
        "lower_bound": "First-time-miss BMR",
        "lower_bound_bmr": lower_bound,
        "gap_closed": (lru["bmr"] - policy["bmr"]) / gap if gap else None,
    }


def describe_policy(policy, results):
    return {
        "evaluation": policy["evaluation"],
        "policy_code": policy["policy_code"],
        "candidate_parameters": policy["candidate_parameters"],
        "mean_reduction": evaluate.mean_relative_reduction(results),
        "traces": [describe_trace(result) for result in results],
    }


def save(report):
    REPORT.write_text(json.dumps(report, indent=2) + "\n", "utf-8")


def final_evaluation(agent_records, grid_records, validation_config, test_config):
    """Select on the validation traces, then use the test traces once."""
    refusal = FinalEvaluationRefused(f"{REPORT} already exists")
    if REPORT.exists():
        raise refusal

    selected = {
        name: select(name, records, validation_config)
        for name, records in zip(SEARCHES, (agent_records, grid_records))
    }

    # From here on, this run counts. "x" fails if another run was faster.
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    try:
        with REPORT.open("x", encoding="utf-8") as file:
            file.write('{"status": "started on the test traces"}\n')
    except FileExistsError:
        raise refusal from None

    report, errors = {}, {}
    for name, policy in selected.items():
        report[name] = None
        if policy is not None:
            try:
                results = run_policy(policy, test_config)
                report[name] = describe_policy(policy, results)
            except PolicyFailed as failure:
                errors[name] = f"evaluation {policy['evaluation']}: {failure}"
    if errors:
        # Keep what was measured, but draw no conclusion from it.
        save({"status": "failed on the test traces", "errors": errors, **report})
        raise PolicyFailed(f"On the test traces: {errors}")

    agent, grid = report["agent"], report["grid_search"]
    margin = None
    if agent and grid:
        margin = agent["mean_reduction"] - grid["mean_reduction"]
    report.update(
        no_eligible_policy=[n for n in SEARCHES if selected[n] is None],
        margin=margin,
        sc1=agent["mean_reduction"] > 0 if agent else None,
        sc2=margin > 0 if margin is not None else None,
    )
    save(report)
    return report


# The command line


def check_traces(config, folder):
    """Refuse traces outside their folder, such as swapped configs."""
    traces = simulator.load_configurations(
        config, evaluate.DIAGNOSTICS_CONFIG, evaluate.CANDIDATE_CONFIG
    )["traces"]
    for trace in traces:
        if not Path(trace["path"]).resolve().is_relative_to(folder):
            raise FinalEvaluationRefused(f"{trace['path']} is not in {folder}")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--validation-config", type=Path, required=True)
    parser.add_argument("--test-config", type=Path, required=True)
    args = parser.parse_args()

    # Only a reminder, as in evaluate.py. The sandbox is what keeps the agent
    # away from the held-out data.
    if os.environ.get("COPILOT_CLI"):
        print("error: only a person may run this", file=sys.stderr)
        return 1

    validation, test = args.validation_config.resolve(), args.test_config.resolve()
    os.chdir(evaluate.ROOT)  # The paths of the traces start here.
    try:
        check_traces(validation, evaluate.ROOT / "data/validation")
        check_traces(test, evaluate.ROOT / "data/test")
        with evaluate.LOG.open(encoding="utf-8") as log:
            # The lock of evaluate.py, so no evaluation can run meanwhile.
            fcntl.flock(log, fcntl.LOCK_EX)
            agent = [json.loads(line) for line in log]
            grid = evaluate.read_grid_log()
            started = sum(record["event"] == "started" for record in grid)
            if not agent or started < len(evaluate.GRID):
                raise FinalEvaluationRefused("The searches are not finished")
            report = final_evaluation(agent, grid, validation, test)
    except (
        FinalEvaluationRefused, PolicyFailed, OSError, ValueError, KeyError,
        TypeError, yaml.YAMLError,
    ) as error:
        print(f"error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(*map(Path, sys.argv[2:]))
    else:
        raise SystemExit(main())
