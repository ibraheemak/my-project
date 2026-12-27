"""Checks on the final evaluation described in docs/spec.md.

These tests were written before src/ground/final_evaluation.py. It must offer:

choose(candidates)
    Apply the selection rule. Each candidate has "evaluation" and "results", the
    simulator's results on the validation traces. Return one candidate, or None.

final_evaluation(agent_records, grid_records, validation_config, test_config)
    Score the logged policies on the validation traces, evaluate the two selected
    policies on the test traces, and return the report. The records are the lines
    of the evaluation logs. The configs are paths, in the format of
    configs/ground.yaml.

REPORT
    The path runs/final_evaluation.json. The report is saved there. The file is
    created before the first test trace is replayed, so that an interrupted run
    also counts. If it already exists, final_evaluation() raises
    FinalEvaluationRefused.

The traces and records here are synthetic. Nothing real is read or changed.
"""

import json

import pytest

from ground import evaluate


def choose(candidates):
    # Imported here, so each test fails by itself while the module is missing.
    from ground import final_evaluation as final
    return final.choose(candidates)


# The selection rule, on made-up validation results


TOTAL = 1_000_000


def result(lru_missed, missed, total=TOTAL):
    """The simulator's result for one trace, reduced to what matters here."""
    lru_bmr, bmr = lru_missed / total, missed / total
    return {
        "baseline": {
            "missed_bytes": lru_missed, "total_bytes": total, "bmr": lru_bmr,
        },
        "candidate": {
            "missed_bytes": missed, "total_bytes": total, "bmr": bmr,
        },
        "relative_bmr_reduction": (lru_bmr - bmr) / lru_bmr,
    }


def candidate(number, *results):
    return {"evaluation": number, "results": list(results)}


def chosen(*candidates):
    """The evaluation number of the choice, in whichever order they come."""
    first, second = choose(list(candidates)), choose(list(candidates)[::-1])
    assert first == second
    return first and first["evaluation"]


def test_every_trace_has_the_same_weight():
    # The second trace has 10,000 times more bytes. The means are 25% and 20%.
    # Weighted by bytes, evaluation 2 would win.
    assert chosen(
        candidate(1, result(50, 25, total=100), result(500_000, 500_000)),
        candidate(2, result(50, 50, total=100), result(500_000, 300_000)),
    ) == 1


def test_the_reduction_is_relative_to_lru():
    # The means are 25% and 10%. In percentage points, evaluation 2 would win.
    assert chosen(
        candidate(1, result(100_000, 50_000), result(900_000, 900_000)),
        candidate(2, result(100_000, 100_000), result(900_000, 720_000)),
    ) == 1


@pytest.mark.parametrize("lru_missed, missed, eligible", [
    pytest.param(500_000, 549_999, True, id="just-below-5-points"),
    pytest.param(500_000, 550_000, True, id="exactly-5-points"),
    pytest.param(500_000, 550_001, False, id="just-above-5-points"),
    # In floating point, 0.15 - 0.10 and 0.55 - 0.50 are not both 0.05.
    pytest.param(100_000, 150_000, True, id="exactly-5-points-low-bmr"),
    pytest.param(900_000, 950_000, True, id="exactly-5-points-high-bmr"),
    # 40% worse than LRU, but only 4 percentage points.
    pytest.param(100_000, 140_000, True, id="points-not-percent"),
])
def test_the_rejection_boundary(lru_missed, missed, eligible):
    bad, good = result(lru_missed, missed), result(500_000, 100_000)
    safe = candidate(2, result(lru_missed, lru_missed), result(500_000, 500_000))
    # The other trace gives evaluation 1 the best mean in every case, so only
    # the rejection can stop it. One bad trace is enough, in any position.
    for results in ((bad, good), (good, bad)):
        assert chosen(candidate(1, *results), safe) == (1 if eligible else 2)


def test_the_least_bad_policy_is_chosen_if_none_beats_lru():
    # Being worse than LRU is not a reason to reject.
    assert chosen(
        candidate(1, result(500_000, 520_000)),
        candidate(2, result(500_000, 510_000)),
    ) == 2


def test_the_earlier_evaluation_wins_a_tie():
    same = [result(500_000, 400_000), result(100_000, 90_000)]
    # chosen() also tries the opposite order.
    assert chosen(candidate(3, *same), candidate(12, *same)) == 3


def test_the_rule_is_not_relaxed_if_no_policy_passes():
    assert chosen(
        candidate(1, result(500_000, 550_001), result(500_000, 1)),
        candidate(2, result(500_000, 600_000), result(500_000, 1)),
    ) is None
    assert chosen() is None


# The whole final evaluation, with the real simulator on tiny traces


CAPACITY = 1000

# FIFO that only admits objects smaller than max_size, and never larger than
# the cache.
POLICY = """
from libcachesim import SizeAdmissioner


class Fifo:
    def __init__(self, max_size):
        self.max_size = max_size

    def create_admissioner(self, cache_size):
        self.max_size = min(self.max_size, cache_size + 1)
        return SizeAdmissioner(size_threshold=self.max_size)

    def init_hook(self, params):
        return {}

    def hit_hook(self, data, req):
        pass

    def miss_hook(self, data, req):
        if req.obj_size < self.max_size:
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
    return Fifo(parameters["max_size"])
"""
# The same parameters give a different policy: it admits nothing.
ADMITS_NOTHING = POLICY.replace('parameters["max_size"]', "1")
# These two run on the training set, but not on the validation set.
CRASHES = POLICY.replace("        pass", "        raise KeyError('broken hit')")
EVICTS_UNKNOWN = POLICY.replace("return obj_id", "return 999_999")
# This one also runs on the validation set, which has no oversized objects. It
# remembers them although they are not cached, and later tries to evict them.
REMEMBERS_OVERSIZED = POLICY.replace(
    "        if req.obj_size < self.max_size:\n            data", "        data"
).replace("def create_admissioner", "def unused")
BROKEN = "raise RuntimeError('this policy must not be used')\n"

LIKE_LRU = {"max_size": 2000}
SMALL_ONLY = {"max_size": 500}
NOTHING = {"max_size": 1}


def flushed(rounds):
    """Two small objects, always flushed by a large one before their next use.

    LRU never hits. Admitting only small objects misses each of them once.
    """
    return [
        request for number in range(rounds)
        for request in ((1, 100), (2, 100), (100 + number, 950))
    ]


def repeated(rounds):
    """Two small objects that always fit. LRU misses each of them once."""
    return [(1, 100), (2, 100)] * rounds


TEST_TRACES = {"test_a": flushed(3), "test_b": repeated(2)}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Return a function that runs the final evaluation in a temporary folder."""
    # If it used the current policy instead of the saved one, it would fail.
    (tmp_path / "src/policies").mkdir(parents=True)
    (tmp_path / "src/policies/candidate.py").write_text(BROKEN)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/candidate.yaml").write_text("parameters: {}\n")
    (tmp_path / "configs/diagnostics.yaml").write_text(json.dumps(SETTINGS))
    monkeypatch.chdir(tmp_path)
    for name, path in {
        "POLICY": "src/policies/candidate.py",
        "CANDIDATE_CONFIG": "configs/candidate.yaml",
        "DIAGNOSTICS_CONFIG": "configs/diagnostics.yaml",
        "RUNS": "runs",
        "LOG": "runs/log.jsonl",
        "GRID_RUNS": "runs/grid_search",
        "GRID_LOG": "runs/grid_search/log.jsonl",
    }.items():
        monkeypatch.setattr(evaluate, name, tmp_path / path)

    def config(name, traces):
        entries = []
        for trace, requests in traces.items():
            path = tmp_path / f"{trace}.csv"
            path.write_text("".join(
                f"{time},{obj_id},{size}\n"
                for time, (obj_id, size) in enumerate(requests, start=1)
            ))
            entries.append(
                {"path": str(path), "cache_size_bytes": CAPACITY}
            )
        path = tmp_path / f"{name}.yaml"
        path.write_text(json.dumps({"traces": entries}))
        return path

    def run_final(agent, grid, test_traces=TEST_TRACES):
        from ground import final_evaluation as final
        monkeypatch.setattr(final, "REPORT", evaluate.RUNS / "final.json")
        report = final.final_evaluation(
            agent,
            grid,
            config("validation", {
                "validation_a": flushed(5), "validation_b": repeated(3),
            }),
            config("test", test_traces),
        )
        # No evaluation was logged, so no budget was used.
        assert not evaluate.LOG.exists() and not evaluate.GRID_LOG.exists()
        assert json.loads(final.REPORT.read_text("utf-8")) == report
        return report

    return run_final


SETTINGS = {
    "window_size": 2, "regret_window": 2,
    "size_thresholds": {"small": 100, "medium": 500},
}


def log(*evaluations):
    """Evaluation records, as (policy code, parameters, status) triples."""
    records = []
    for number, (code, parameters, status) in enumerate(evaluations, start=1):
        records.append({
            "event": "started",
            "evaluation": number,
            "hypothesis": "synthetic",
            "policy_code": code,
            "candidate_parameters": parameters,
            "diagnostic_settings": SETTINGS,
        })
        if status == "interrupted":
            continue
        completed = status == "completed"
        records.append({
            "event": "finished",
            "evaluation": number,
            "status": status,
            "error": None if completed else "synthetic error",
            # On the training set, later evaluations look better.
            "results": (
                [result(500_000, 500_000 - number * 1_000)]
                if completed else None
            ),
        })
    return records


GOOD = log((POLICY, SMALL_ONLY, "completed"))
SAME_AS_LRU = log((POLICY, LIKE_LRU, "completed"))
INELIGIBLE = log((POLICY, NOTHING, "completed"))


def test_the_saved_policy_that_is_best_on_validation_is_evaluated(run):
    # Evaluations 2 and 5 differ from 4 only in the parameters or the code.
    # Evaluation 5 is the best on the training set, 4 on the validation set.
    # Evaluations 1, 3 and 6 did not complete, so they cannot be selected.
    agent = log(
        (POLICY, SMALL_ONLY, "failed"),
        (POLICY, LIKE_LRU, "completed"),
        (POLICY, SMALL_ONLY, "rejected"),
        (POLICY, SMALL_ONLY, "completed"),
        (ADMITS_NOTHING, SMALL_ONLY, "completed"),
        (POLICY, SMALL_ONLY, "interrupted"),
    )

    report = run(agent, SAME_AS_LRU)

    assert report["agent"]["evaluation"] == 4
    assert report["agent"]["policy_code"] == POLICY
    assert report["agent"]["candidate_parameters"] == SMALL_ONLY
    assert report["grid_search"]["evaluation"] == 1
    assert report["grid_search"]["policy_code"] == POLICY
    assert report["grid_search"]["candidate_parameters"] == LIKE_LRU


def test_grid_search_is_selected_by_the_same_rule(run):
    grid = log(
        (POLICY, SMALL_ONLY, "completed"),
        (POLICY, LIKE_LRU, "completed"),
        (POLICY, NOTHING, "completed"),
    )
    assert run(GOOD, grid)["grid_search"]["evaluation"] == 1


@pytest.mark.parametrize("code", [
    pytest.param(CRASHES, id="SC3-crashes"),
    pytest.param(EVICTS_UNKNOWN, id="SC6-evicts-an-unknown-object"),
    pytest.param(REMEMBERS_OVERSIZED, id="SC5-SC6-oversized-objects"),
])
def test_an_incorrect_policy_is_rejected(run, code):
    # If it were not rejected, evaluation 1 would win: at worst it is a tie.
    agent = log((code, LIKE_LRU, "completed"), (POLICY, LIKE_LRU, "completed"))

    report = run(agent, log((code, LIKE_LRU, "completed")))

    assert report["agent"]["evaluation"] == 2
    assert report["no_eligible_policy"] == ["grid_search"]


# On test_a, 3450 bytes are requested. LRU misses all of them, and the good
# policy misses 3050. Both miss 200 of the 400 bytes of test_b.
GOOD_MEAN = ((3450 - 3050) / 3450 + 0) / 2


def test_the_report_has_the_measurements_of_every_test_trace(run, tmp_path):
    report = run(GOOD, SAME_AS_LRU)

    for name, on_test_a in {
        "agent": {
            "bmr": 3050 / 3450, "rmr": 5 / 9,
            "relative_bmr_reduction": 400 / 3450,
        },
        "grid_search": {"bmr": 1, "rmr": 1, "relative_bmr_reduction": 0},
    }.items():
        first, second = report[name]["traces"]
        assert first["trace"] == str(tmp_path / "test_a.csv")
        assert second["trace"] == str(tmp_path / "test_b.csv")
        for entry, expected in (
            (first, {"lru_bmr": 1, "lru_rmr": 1, **on_test_a}),
            (second, {
                "lru_bmr": 0.5, "lru_rmr": 0.5, "bmr": 0.5, "rmr": 0.5,
                "relative_bmr_reduction": 0,
            }),
        ):
            assert entry["cache_size_bytes"] == CAPACITY
            assert {
                key: entry[key] for key in expected
            } == pytest.approx(expected)


def test_the_report_has_the_share_of_the_gap_closed(run):
    report = run(GOOD, SAME_AS_LRU)

    # The good policy only misses first requests, so on these traces every
    # valid lower bound that is at least as tight as that is the same.
    for name, gap_closed in (("agent", 1), ("grid_search", 0)):
        first, second = report[name]["traces"]
        for entry in (first, second):
            # BeladySize is a heuristic, not a lower bound.
            assert entry["lower_bound"] in ("First-time-miss BMR", "PFOO-L")
        assert first["lower_bound_bmr"] == pytest.approx(3050 / 3450)
        assert first["gap_closed"] == pytest.approx(gap_closed)
        # LRU already reaches the bound, so there is no gap to close.
        assert second["lower_bound_bmr"] == pytest.approx(0.5)
        assert second["gap_closed"] is None


@pytest.mark.parametrize("agent, grid, means, sc1, sc2", [
    pytest.param(
        GOOD, SAME_AS_LRU, (GOOD_MEAN, 0), True, True, id="agent-wins",
    ),
    pytest.param(
        SAME_AS_LRU, GOOD, (0, GOOD_MEAN), False, False, id="agent-loses",
    ),
    pytest.param(
        GOOD, GOOD, (GOOD_MEAN, GOOD_MEAN), True, False, id="equal-policies",
    ),
])
def test_the_margin_and_the_research_criteria(run, agent, grid, means, sc1, sc2):
    report = run(agent, grid)

    assert report["agent"]["mean_reduction"] == pytest.approx(means[0])
    assert report["grid_search"]["mean_reduction"] == pytest.approx(means[1])
    assert report["margin"] == pytest.approx(means[0] - means[1])
    assert report["sc1"] is sc1
    assert report["sc2"] is sc2
    assert report["no_eligible_policy"] == []


@pytest.mark.parametrize("agent, grid, missing", [
    pytest.param(INELIGIBLE, GOOD, ["agent"], id="agent"),
    pytest.param(GOOD, INELIGIBLE, ["grid_search"], id="grid-search"),
    pytest.param(
        INELIGIBLE, INELIGIBLE, ["agent", "grid_search"], id="both",
    ),
    pytest.param([], GOOD, ["agent"], id="no-evaluations"),
])
def test_a_search_without_an_eligible_policy_is_reported(
    run, agent, grid, missing
):
    report = run(agent, grid)

    assert report["no_eligible_policy"] == missing
    for name in ("agent", "grid_search"):
        assert (report[name] is None) == (name in missing)
    # Without both policies there is nothing to compare.
    assert report["margin"] is None
    assert report["sc2"] is None
    assert report["sc1"] is (None if "agent" in missing else True)


# The test set is used only once


def test_the_report_has_one_fixed_place():
    from ground import final_evaluation as final
    assert final.REPORT.parts[-2:] == ("runs", "final_evaluation.json")


def assert_refused(run, agent, grid):
    from ground import final_evaluation as final
    before = (evaluate.RUNS / "final.json").read_bytes()
    with pytest.raises(final.FinalEvaluationRefused):
        run(agent, grid)
    assert (evaluate.RUNS / "final.json").read_bytes() == before


def test_a_second_final_evaluation_is_refused(run):
    run(GOOD, SAME_AS_LRU)
    assert_refused(run, GOOD, SAME_AS_LRU)
    # Other policies do not get a second chance either.
    assert_refused(run, SAME_AS_LRU, GOOD)


def test_a_run_that_stopped_on_the_test_set_counts(run):
    # This policy only crashes on an object that is in no validation trace.
    policy = POLICY.replace(
        "    def miss_hook(self, data, req):\n",
        "    def miss_hook(self, data, req):\n"
        "        if req.obj_id == 987_654_321:\n"
        "            raise KeyboardInterrupt\n",
    )
    with pytest.raises(KeyboardInterrupt):
        run(
            log((policy, LIKE_LRU, "completed")), SAME_AS_LRU,
            {"test_a": [(987_654_321, 100)]},
        )
    assert_refused(run, GOOD, SAME_AS_LRU)


def test_a_run_that_stopped_before_the_test_set_does_not_count(run):
    # A damaged log, without evaluation numbers, stops it during the selection.
    damaged = [
        {key: value for key, value in record.items() if key != "evaluation"}
        for record in GOOD
    ]
    with pytest.raises(KeyError):
        run(damaged, SAME_AS_LRU)
    assert run(GOOD, SAME_AS_LRU)["sc1"] is True
