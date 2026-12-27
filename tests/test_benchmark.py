"""Checks on the --benchmark mode of src/ground/evaluate.py.

Every test runs in a temporary copy of the project layout, with a tiny trace
and a small test policy, so the real runs/, data/ and policy are never touched.
"""

import fcntl
import hashlib
import json
import threading

import pytest

from ground import evaluate as ground

# A FIFO policy, so these tests do not depend on the policy being optimized.
POLICY = """
class Fifo:
    def init_hook(self, params):
        return {}

    def hit_hook(self, data, req):
        pass

    def miss_hook(self, data, req):
        data[req.obj_id] = True

    def eviction_hook(self, data, req):
        obj_id = next(iter(data))
        del data[obj_id]
        return obj_id

    def remove_hook(self, data, obj_id):
        data.pop(obj_id, None)

    def free_hook(self, data):
        data.clear()


def create_policy(parameters):
    return Fifo()
"""
CANDIDATE = "parameters:\n  probation_ratio: 0.20\n  admission_ratio: 1.0\n"
DIAGNOSTICS = (
    "window_size: 2\nregret_window: 2\n"
    "size_thresholds:\n  small: 400\n  medium: 600\n"
)
TRACE = "1,1,600\n2,2,400\n3,1,600\n4,3,400\n5,2,400\n6,1,600\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def use_traces(project, *paths):
    """Give each trace its own capacity: 1000, 1001, ..."""
    traces = [
        {"path": path, "cache_size_bytes": 1000 + index}
        for index, path in enumerate(paths)
    ]
    write(project / "configs/ground.yaml", json.dumps({"traces": traces}))


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    for name, path in {
        "ROOT": "",
        "POLICY": "src/policies/candidate.py",
        "CANDIDATE_CONFIG": "configs/candidate.yaml",
        "DIAGNOSTICS_CONFIG": "configs/diagnostics.yaml",
        "GROUND_CONFIG": "configs/ground.yaml",
        "TRAINING_DATA": "data/train",
        "RUNS": "runs",
        "LOG": "runs/log.jsonl",
        "BENCHMARKS": "runs/benchmarks.jsonl",
        "GRID_RUNS": "runs/grid_search",
        "GRID_LOG": "runs/grid_search/log.jsonl",
    }.items():
        monkeypatch.setattr(ground, name, root / path)
    monkeypatch.setattr(
        ground,
        "STARTING_POLICY_SHA256",
        hashlib.sha256(POLICY.encode()).hexdigest(),
    )

    write(ground.POLICY, POLICY)
    write(ground.CANDIDATE_CONFIG, CANDIDATE)
    write(ground.DIAGNOSTICS_CONFIG, DIAGNOSTICS)
    write(root / "data/train/a.csv", TRACE)
    use_traces(root, "data/train/a.csv")
    return root


def use_fake_simulator(project, monkeypatch, code):
    write(project / "fake_simulator.py", code)
    monkeypatch.setattr(ground, "SIMULATOR", project / "fake_simulator.py")


def run_cli(monkeypatch, capsys, *arguments):
    monkeypatch.setattr("sys.argv", ["evaluate.py", *arguments])
    code = ground.main()
    output = capsys.readouterr()
    return code, output.out, output.err


def read_records(path):
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def files_in(project):
    return {
        str(path.relative_to(project))
        for path in project.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def assert_refused(match):
    """The benchmark is refused before anything runs or is recorded."""
    with pytest.raises(ground.BenchmarkRefused, match=match):
        ground.benchmark()
    assert not ground.BENCHMARKS.exists()


# Measuring, without metrics


def test_benchmark_reports_only_status_time_and_traces(
    project, monkeypatch, capsys
):
    write(project / "data/train/b.csv", TRACE)
    use_traces(project, "data/train/a.csv", "data/train/b.csv")
    before = files_in(project)

    code, out, err = run_cli(monkeypatch, capsys, "--benchmark")

    report = json.loads(out)
    assert code == 0
    assert err == ""
    assert set(report) == {"status", "elapsed_seconds", "traces"}
    assert report["status"] == "completed"
    assert 0 < report["elapsed_seconds"] < ground.TIMEOUT_SECONDS
    assert report["traces"] == 2

    # The record adds only the date. No other file holds the metrics.
    record = read_records(ground.BENCHMARKS)[0]
    assert set(record) == {*report, "time"}
    assert files_in(project) - before == {
        "runs/benchmarks.jsonl", "runs/log.jsonl",
    }
    assert ground.LOG.read_text() == ""


def test_benchmark_runs_the_simulator_with_its_output_discarded(
    project, monkeypatch
):
    outputs = []
    real = ground.start_simulator

    def spy(output):
        outputs.append(output)
        return real(output)

    monkeypatch.setattr(ground, "start_simulator", spy)
    ground.benchmark()
    assert outputs == ["/dev/null"]


def test_benchmarks_do_not_use_the_budget(project):
    ground.benchmark()
    ground.benchmark()
    assert len(read_records(ground.BENCHMARKS)) == 2

    record = ground.evaluate("first")
    assert record["evaluation"] == 1
    assert record["evaluations_remaining"] == ground.MAX_EVALUATIONS - 1


# Refusals


def test_blocked_after_the_first_evaluation(project, monkeypatch, capsys):
    ground.evaluate("first")
    log = ground.LOG.read_bytes()

    code, out, err = run_cli(monkeypatch, capsys, "--benchmark")

    assert code == 1
    assert out == ""
    assert "have started" in err
    assert ground.LOG.read_bytes() == log
    assert not ground.BENCHMARKS.exists()


def test_blocked_after_a_rejected_evaluation(project):
    assert ground.evaluate(" ")["status"] == "rejected"
    assert_refused("have started")


def test_a_damaged_log_blocks_the_benchmark(project, monkeypatch, capsys):
    write(ground.LOG, "not json\n")
    code, out, err = run_cli(monkeypatch, capsys, "--benchmark")
    assert (code, out) == (1, "")
    assert "log problem" in err
    assert ground.LOG.read_text() == "not json\n"


def test_a_modified_policy_is_rejected(project):
    write(ground.POLICY, POLICY + "# changed\n")
    assert_refused("original starting policy")


@pytest.mark.parametrize(
    "parameters",
    [
        "{probation_ratio: 0.21, admission_ratio: 1.0}",
        "{probation_ratio: 0.20}",
        "{probation_ratio: 0.20, admission_ratio: 1.0, extra: 1}",
    ],
)
def test_modified_parameters_are_rejected(project, parameters):
    write(ground.CANDIDATE_CONFIG, f"parameters: {parameters}\n")
    assert_refused("parameters")


@pytest.mark.parametrize(
    "trace",
    [
        "data/validation/v.csv",
        "data/test/t.csv",
        "data/sample_trace.csv",
        "data/train/../test/t.csv",
        "data/train/link.csv",
    ],
)
def test_traces_outside_training_are_rejected(project, trace):
    for path in ("validation/v.csv", "test/t.csv", "sample_trace.csv"):
        write(project / "data" / path, TRACE)
    (project / "data/train/link.csv").symlink_to(project / "data/test/t.csv")
    # One bad trace is enough, even next to a good one.
    use_traces(project, "data/train/a.csv", trace)
    assert_refused("Not a training trace")


def test_a_missing_trace_is_rejected(project):
    use_traces(project, "data/train/missing.csv")
    assert_refused("does not exist")


@pytest.mark.parametrize(
    "arguments", [(), ("--benchmark", "--hypothesis", "both")]
)
def test_exactly_one_mode_is_required(project, monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["evaluate.py", *arguments])
    with pytest.raises(SystemExit) as stop:
        ground.main()
    assert stop.value.code == 2
    assert not ground.RUNS.exists()


def test_the_old_configuration_format_is_rejected(project):
    write(
        ground.GROUND_CONFIG,
        "cache_size_bytes: 1000\ntrace_files: [data/train/a.csv]\n",
    )
    assert_refused("Cannot read the traces")


# Timeouts and failures


def test_the_timeout_is_still_30_seconds():
    assert ground.TIMEOUT_SECONDS == 30


def test_a_timeout_is_reported(project, monkeypatch, capsys):
    use_fake_simulator(project, monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(ground, "TIMEOUT_SECONDS", 0.5)

    code, out, _ = run_cli(monkeypatch, capsys, "--benchmark")

    report = json.loads(out)
    assert code == 1
    assert report["status"] == "timeout"
    assert 0.5 <= report["elapsed_seconds"] < 30
    assert read_records(ground.BENCHMARKS)[0]["status"] == "timeout"


def test_a_failure_does_not_show_simulator_output(
    project, monkeypatch, capsys
):
    use_fake_simulator(
        project,
        monkeypatch,
        "import sys; print('bmr 0.5'); sys.exit('bmr 0.5')",
    )

    code, out, err = run_cli(monkeypatch, capsys, "--benchmark")

    assert code == 1
    assert json.loads(out)["status"] == "failed"
    assert "bmr" not in out + err + ground.BENCHMARKS.read_text()


# Concurrency


def test_the_evaluation_lock_is_held_while_benchmarking(project, monkeypatch):
    real = ground.start_simulator

    def try_lock(output):
        with ground.LOG.open("a+") as log, pytest.raises(BlockingIOError):
            fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return real(output)

    monkeypatch.setattr(ground, "start_simulator", try_lock)
    assert ground.benchmark()["status"] == "completed"


def test_a_benchmark_waiting_for_an_evaluation_is_refused(project):
    refusals = []

    def wait_for_benchmark():
        try:
            ground.benchmark()
        except ground.BenchmarkRefused as refusal:
            refusals.append(str(refusal))

    ground.RUNS.mkdir()
    with ground.LOG.open("a+", encoding="utf-8") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        thread = threading.Thread(target=wait_for_benchmark, daemon=True)
        thread.start()
        thread.join(0.3)
        assert thread.is_alive()
        ground.append(log, {"event": "started", "evaluation": 1})

    thread.join(10)
    assert refusals == ["The official evaluations have started"]
    assert not ground.BENCHMARKS.exists()


# Normal evaluations


def test_a_normal_evaluation_still_logs_and_returns_metrics(
    project, monkeypatch, capsys
):
    code, out, _ = run_cli(monkeypatch, capsys, "--hypothesis", "first")

    record = json.loads(out)
    assert code == 0
    assert record["status"] == "completed"
    assert record["evaluations_remaining"] == 49
    assert 0 < record["results"][0]["candidate"]["bmr"] <= 1
    assert (ground.RUNS / "eval-01.json").is_file()

    started, finished = read_records(ground.LOG)
    assert started["event"] == "started"
    assert started["hypothesis"] == "first"
    assert started["policy_code"] == POLICY
    assert finished["event"] == "finished"
    assert finished["results"] == record["results"]


def test_a_normal_evaluation_uses_each_traces_own_capacity(project):
    write(project / "data/train/b.csv", TRACE)
    use_traces(project, "data/train/a.csv", "data/train/b.csv")

    record = ground.evaluate("first")

    assert record["status"] == "completed"
    assert [
        (run["trace"], run["cache_size_bytes"])
        for result in record["results"]
        for run in (result["baseline"], result["candidate"])
    ] == [
        ("data/train/a.csv", 1000), ("data/train/a.csv", 1000),
        ("data/train/b.csv", 1001), ("data/train/b.csv", 1001),
    ]


def test_a_normal_evaluation_still_reports_simulator_errors(
    project, monkeypatch
):
    use_fake_simulator(project, monkeypatch, "import sys; sys.exit('broken')")
    record = ground.evaluate("first")
    assert record["status"] == "failed"
    assert record["error"] == "Exit code 1: broken"


def test_a_normal_evaluation_still_times_out(project, monkeypatch):
    use_fake_simulator(project, monkeypatch, "import time; time.sleep(60)")
    monkeypatch.setattr(ground, "TIMEOUT_SECONDS", 0.5)
    record = ground.evaluate("first")
    assert record["status"] == "failed"
    assert record["error"] == "Stopped after 0.5 seconds"


def test_the_budget_is_still_enforced(project):
    lines = [
        json.dumps({"event": "started", "evaluation": number})
        for number in range(1, ground.MAX_EVALUATIONS + 1)
    ]
    write(ground.LOG, "\n".join(lines) + "\n")
    log = ground.LOG.read_bytes()

    record = ground.evaluate("one too many")

    assert record["status"] == "refused"
    assert ground.LOG.read_bytes() == log
