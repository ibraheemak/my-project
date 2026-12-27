"""Checks on the grid search in experiments/ and src/ground/evaluate.py.

Every test runs in the temporary project of test_benchmark.py. Most replace the
simulator with a fake one, so no real evaluation runs.
"""

import fcntl
import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from ground import evaluate as ground
from test_benchmark import (  # noqa: F401  (project is a fixture)
    CANDIDATE,
    POLICY,
    TRACE,
    files_in,
    project,
    read_records,
    use_traces,
    write,
)

SCRIPT = Path(__file__).resolve().parents[1] / "experiments/grid_search.py"
spec = importlib.util.spec_from_file_location("grid_search", SCRIPT)
grid_search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grid_search)


def fake_results(reductions):
    run = {"window_diagnostics": [], "regret_evictions": None}
    return [
        {
            "baseline": dict(run),
            "candidate": dict(run),
            "relative_bmr_reduction": reduction,
        }
        for reduction in reductions
    ]


class FakeSimulator:
    """Stands in for start_simulator() and remembers its parameters."""

    def __init__(self):
        self.parameters = []
        self.outcome = lambda number: fake_results([0.1])

    def __call__(self, output, candidate_config=None):
        config = yaml.safe_load(Path(candidate_config).read_text())
        self.parameters.append(config["parameters"])
        outcome = self.outcome(len(self.parameters))
        if isinstance(outcome, BaseException):
            raise outcome
        if isinstance(outcome, str):
            return subprocess.CompletedProcess([], 1, stderr=outcome)
        output.write_text(json.dumps(outcome))
        return subprocess.CompletedProcess([], 0, stderr="")


@pytest.fixture
def fake(project, monkeypatch):  # noqa: F811
    simulator = FakeSimulator()
    monkeypatch.setattr(ground, "start_simulator", simulator)
    return simulator


@pytest.fixture(autouse=True)
def run_by_a_person(monkeypatch):
    """The agent may run these tests too, so hide that Copilot started them."""
    monkeypatch.delenv("COPILOT_CLI", raising=False)


def started():
    return [r for r in ground.read_grid_log() if r["event"] == "started"]


# The grid


def test_the_grid_is_the_predefined_one_in_a_fixed_order():
    pairs = [(p["probation_ratio"], p["admission_ratio"]) for p in ground.GRID]
    assert pairs == [
        (probation, admission)
        for probation in (0.01, 0.10, 0.20, 0.35, 0.50)
        for admission in (
            0.001, 0.005, 0.01, 0.025, 0.05, 0.10, 0.25, 0.50, 0.75, 1.0
        )
    ]
    assert len(set(pairs)) == len(pairs) == 50 == ground.MAX_EVALUATIONS
    # Every combination is within the limits that also apply to the agent.
    assert all(ground.find_violation("x", p) is None for p in ground.GRID)


def test_the_full_search_runs_each_combination_once(project, fake, capsys):
    # The best result is evaluation 7. Its equal, 9, comes later.
    fake.outcome = lambda n: fake_results([0.5 if n in (7, 9) else -0.1])

    assert grid_search.main([]) == 0

    assert fake.parameters == ground.GRID
    assert [r["candidate_parameters"] for r in started()] == ground.GRID
    out = capsys.readouterr().out
    assert out.count("mean relative BMR reduction") == 50
    assert "Attempted:   50\n  Completed:   50\n  Failed:      0\n" in out
    assert "preliminary" in out
    assert "Evaluation:  7\n" in out
    assert "probation_ratio=0.01, admission_ratio=0.25\n" in out
    assert "+50.0000%" in out

    # The budget is used: another run evaluates nothing.
    log = ground.GRID_LOG.read_bytes()
    assert grid_search.main([]) == 0
    assert len(fake.parameters) == 50
    assert ground.GRID_LOG.read_bytes() == log
    assert ground.evaluate_next_grid_point()["status"] == "refused"


# Results


def test_the_real_simulator_uses_the_grid_and_every_trace(
    project, monkeypatch
):
    # This policy only accepts the first combination of the grid.
    policy = POLICY.replace(
        "    return Fifo()",
        f"    if parameters != {ground.GRID[0]}:\n"
        "        raise ValueError(parameters)\n"
        "    return Fifo()",
    )
    write(ground.POLICY, policy)
    monkeypatch.setattr(
        ground,
        "STARTING_POLICY_SHA256",
        hashlib.sha256(policy.encode()).hexdigest(),
    )
    names = [f"data/train/{number}.csv" for number in range(7)]
    for name in names:
        write(project / name, TRACE)
    use_traces(project, *names)

    record = ground.evaluate_next_grid_point()

    assert record["error"] is None
    for index, result in enumerate(record["results"]):
        for run in (result["baseline"], result["candidate"]):
            assert run["trace"] == names[index]
            assert run["cache_size_bytes"] == 1000 + index
            assert 0 < run["bmr"] <= 1 and 0 < run["rmr"] <= 1
    assert len(record["results"]) == 7
    assert (ground.GRID_RUNS / "eval-01.json").is_file()


def test_records_follow_the_agent_format_and_add_the_mean(project, fake):
    fake.outcome = lambda n: fake_results([0.3, -0.1, 0.1])
    record = ground.evaluate_next_grid_point()
    assert record["mean_relative_bmr_reduction"] == pytest.approx(0.1)

    first, last = read_records(ground.GRID_LOG)
    assert first["event"] == "started"
    assert first["evaluation"] == 1
    assert first["policy_code"] == POLICY
    assert first["candidate_parameters"] == ground.GRID[0]
    assert "0.01" in first["hypothesis"] and "0.001" in first["hypothesis"]
    assert last["event"] == "finished"
    assert last["status"] == "completed"
    assert last["error"] is None
    assert last["results"] == record["results"]
    assert last["mean_relative_bmr_reduction"] == pytest.approx(0.1)


def test_the_mean_is_undefined_if_a_trace_has_no_reduction():
    assert ground.mean_relative_reduction(fake_results([0.1, None])) is None


# Budgets


def test_the_budgets_are_independent(project, fake, monkeypatch):
    real_agent_run = {"event": "started", "evaluation": 1}
    write(ground.LOG, json.dumps(real_agent_run) + "\n")
    agent_log = ground.LOG.read_bytes()

    assert ground.evaluate_next_grid_point()["evaluations_remaining"] == 49
    assert ground.LOG.read_bytes() == agent_log

    # The agent's next evaluation is its second, whatever grid search did.
    grid_log = ground.GRID_LOG.read_bytes()
    monkeypatch.setattr(
        ground, "start_simulator",
        lambda output, candidate_config=None: subprocess.CompletedProcess(
            [], 1, stderr=f"config: {candidate_config}"
        ),
    )
    record = ground.evaluate("agent")
    assert record["evaluation"] == 2
    assert record["evaluations_remaining"] == 48
    # Agent evaluations still use configs/candidate.yaml.
    assert record["error"] == "Exit code 1: config: None"
    assert "mean_relative_bmr_reduction" not in record
    assert ground.GRID_LOG.read_bytes() == grid_log


def test_an_exhausted_agent_budget_does_not_stop_grid_search(project, fake):
    write(ground.LOG, "".join(
        json.dumps({"event": "started", "evaluation": number}) + "\n"
        for number in range(1, 51)
    ))
    assert ground.evaluate("agent")["status"] == "refused"
    assert ground.evaluate_next_grid_point()["status"] == "completed"


@pytest.mark.parametrize("outcome, error", [
    ("broken", "Exit code 1: broken"),
    (subprocess.TimeoutExpired("simulator", 30), "Stopped after 30 seconds"),
])
def test_failures_use_budget(project, fake, outcome, error):
    fake.outcome = lambda n: outcome if n == 1 else fake_results([0.1])
    record = ground.evaluate_next_grid_point()
    assert record["status"] == "failed"
    assert record["error"] == error
    assert record["evaluations_remaining"] == 49

    assert ground.evaluate_next_grid_point()["evaluation"] == 2
    assert fake.parameters == ground.GRID[:2]


def test_rejections_use_budget(project, fake, monkeypatch):
    monkeypatch.setitem(ground.LIMITS, "admission_ratio", (0.005, 1.0))
    record = ground.evaluate_next_grid_point()
    assert record["status"] == "rejected"
    assert record["evaluations_remaining"] == 49
    assert fake.parameters == []
    assert ground.evaluate_next_grid_point()["evaluation"] == 2


def test_repeated_failures_stop_before_the_budget_is_gone(
    project, fake, capsys
):
    fake.outcome = lambda n: "broken"
    assert grid_search.main([]) == 1
    assert len(started()) == 3
    assert "3 failures in a row" in capsys.readouterr().err


def test_the_summary_counts_every_outcome(project, fake, capsys, monkeypatch):
    monkeypatch.setitem(ground.LIMITS, "probation_ratio", (0.01, 0.49))
    monkeypatch.setattr(grid_search, "MAX_FAILURES_IN_A_ROW", 100)
    fake.outcome = lambda n: "broken" if n % 2 else fake_results([-0.2])
    assert grid_search.main([]) == 0
    out = capsys.readouterr().out
    assert (
        "Attempted:   50\n  Completed:   20\n  Failed:      20\n"
        "  Rejected:    10\n  Interrupted: 0\n"
    ) in out


# Resuming and protecting the records


def test_an_interrupted_search_resumes_without_repeating(
    project, fake, capsys
):
    fake.outcome = lambda n: (
        KeyboardInterrupt() if n == 3 else fake_results([0.1])
    )
    assert grid_search.main([]) == 130
    before = ground.GRID_LOG.read_bytes()
    assert len(started()) == 3

    assert grid_search.main([]) == 0
    assert fake.parameters == ground.GRID
    assert ground.GRID_LOG.read_bytes().startswith(before)
    assert "Completed:   49\n" in (out := capsys.readouterr().out)
    assert "Interrupted: 1\n" in out


def test_deleting_the_log_does_not_reset_the_budget(project, fake):
    ground.evaluate_next_grid_point()
    result = (ground.GRID_RUNS / "eval-01.json").read_bytes()
    ground.GRID_LOG.unlink()

    record = ground.evaluate_next_grid_point()

    assert record["status"] == "refused"
    assert "not in the grid search log" in record["error"]
    assert (ground.GRID_RUNS / "eval-01.json").read_bytes() == result
    assert not ground.GRID_LOG.exists()


@pytest.mark.parametrize("damage", [
    lambda log: log + "not json\n",
    # The first combination appears twice.
    lambda log: log.replace('"admission_ratio": 0.005',
                            '"admission_ratio": 0.001'),
    # The first evaluation is missing.
    lambda log: "".join(log.splitlines(keepends=True)[2:]),
])
def test_a_damaged_log_stops_the_search(project, fake, capsys, damage):
    ground.evaluate_next_grid_point()
    ground.evaluate_next_grid_point()
    ground.GRID_LOG.write_text(damage(ground.GRID_LOG.read_text()))
    log = ground.GRID_LOG.read_bytes()

    assert grid_search.main([]) == 1
    assert "log problem" in capsys.readouterr().err
    assert len(fake.parameters) == 2
    assert ground.GRID_LOG.read_bytes() == log


def test_all_modes_share_one_lock(project, fake):
    def try_lock(number):
        with ground.LOG.open("a+") as log, pytest.raises(BlockingIOError):
            fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fake_results([0.1])

    fake.outcome = try_lock
    assert ground.evaluate_next_grid_point()["status"] == "completed"


# The starting policy


def test_a_modified_policy_is_refused_without_using_budget(
    project, fake, capsys
):
    write(ground.POLICY, POLICY + "# changed\n")
    assert grid_search.main([]) == 1
    assert "original starting policy" in capsys.readouterr().err
    assert fake.parameters == []
    assert not ground.GRID_LOG.exists()


def test_a_policy_changed_during_an_evaluation_is_a_failure(project, fake):
    def change_policy(number):
        write(ground.POLICY, POLICY + "# changed\n")
        return fake_results([0.1])

    fake.outcome = change_policy
    record = ground.evaluate_next_grid_point()
    assert record["status"] == "failed"
    assert "changed during" in record["error"]
    assert record["results"] is None
    assert record["mean_relative_bmr_reduction"] is None


def test_only_training_traces_are_accepted(project, fake):
    write(project / "data/test/t.csv", TRACE)
    use_traces(project, "data/train/a.csv", "data/test/t.csv")
    record = ground.evaluate_next_grid_point()
    assert record["status"] == "refused"
    assert "Not a training trace" in record["error"]
    assert not ground.GRID_LOG.exists()


def test_candidate_files_are_not_changed(project, fake):
    before = files_in(project)
    ground.evaluate_next_grid_point()
    assert ground.POLICY.read_text() == POLICY
    assert ground.CANDIDATE_CONFIG.read_text() == CANDIDATE
    assert files_in(project) - before == {
        "runs/log.jsonl",
        "runs/grid_search/log.jsonl",
        "runs/grid_search/eval-01.json",
    }
    assert ground.LOG.read_text() == ""


def test_the_agents_parameters_do_not_affect_grid_search(project, fake):
    write(
        ground.CANDIDATE_CONFIG,
        "parameters: {probation_ratio: 0.4, admission_ratio: 0.3}\n",
    )
    ground.evaluate_next_grid_point()
    assert fake.parameters == [ground.GRID[0]]


# Benchmarks


def test_benchmarking_closes_when_grid_search_starts(project, fake):
    ground.evaluate_next_grid_point()
    with pytest.raises(ground.BenchmarkRefused, match="have started"):
        ground.benchmark()
    assert not ground.BENCHMARKS.exists()


def test_a_benchmark_is_refused_if_the_grid_log_cannot_be_read(
    project, fake, monkeypatch, capsys
):
    # In the sandbox, the agent cannot read this log, so it cannot find out
    # what grid search measured, and it cannot benchmark either.
    ground.evaluate_next_grid_point()
    ground.GRID_LOG.chmod(0)
    monkeypatch.setattr("sys.argv", ["evaluate.py", "--benchmark"])
    try:
        assert ground.main() == 1
    finally:
        ground.GRID_LOG.chmod(0o600)
    assert capsys.readouterr().out == ""
    assert not ground.BENCHMARKS.exists()


# The agent


def test_the_agent_cannot_start_grid_search(
    project, fake, capsys, monkeypatch
):
    monkeypatch.setenv("COPILOT_CLI", "1")
    assert grid_search.main([]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "run by a person" in captured.err
    assert fake.parameters == []
    assert not ground.RUNS.exists()
