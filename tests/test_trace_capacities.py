"""Checks that every trace is simulated with its own cache capacity.

The traces are tiny and live in a temporary directory.
"""

import copy
import json

import pytest

from ground import score, simulator

# A FIFO policy. It counts its hits in a global variable, and refuses to start
# if an earlier trace left something there.
POLICY = """
hits = []


def init_hook(params):
    if hits:
        raise RuntimeError("state left over from an earlier trace")
    return {}


def hit_hook(data, req):
    hits.append(req.obj_id)


def miss_hook(data, req):
    data[req.obj_id] = True


def eviction_hook(data, req):
    obj_id = next(iter(data))
    del data[obj_id]
    return obj_id


def remove_hook(data, obj_id):
    data.pop(obj_id, None)


def free_hook(data):
    data.clear()
"""
# Objects 1, 2 and 3 of 100 bytes, requested twice in the same order. All fit
# in 1000 bytes, so the second round hits. In 250 bytes, both policies evict
# each object just before it is needed again, so everything misses.
TRACE = "1,1,100\n2,2,100\n3,3,100\n4,1,100\n5,2,100\n6,3,100\n"
LARGE, SMALL = 1000, 250


@pytest.fixture
def project(tmp_path):
    (tmp_path / "policy.py").write_text(POLICY)
    (tmp_path / "candidate.yaml").write_text("parameters: {}\n")
    (tmp_path / "diagnostics.yaml").write_text(
        "window_size: 2\nregret_window: 2\n"
        "size_thresholds: {small: 100, medium: 200}\n"
    )
    for name in ("a.csv", "b.csv"):
        (tmp_path / name).write_text(TRACE)
    return tmp_path


def configure(project, config):
    (project / "ground.yaml").write_text(json.dumps(config))
    return {
        "ground_config_path": project / "ground.yaml",
        "diagnostics_config_path": project / "diagnostics.yaml",
        "candidate_config_path": project / "candidate.yaml",
    }


def simulate(project, *traces):
    """Simulate (name, capacity) pairs with the real simulator."""
    paths = configure(project, {"traces": [
        {"path": str(project / name), "cache_size_bytes": capacity}
        for name, capacity in traces
    ]})
    return simulator.simulate(**paths, policy_path=project / "policy.py")


# Simulation


def test_each_trace_uses_its_own_capacity(project):
    results = simulate(project, ("a.csv", LARGE), ("b.csv", SMALL))

    for result, name, capacity, misses in zip(
        results, ("a.csv", "b.csv"), (LARGE, SMALL), (3, 6), strict=True
    ):
        for run in (result["baseline"], result["candidate"]):
            assert run["trace"] == str(project / name)
            assert run["cache_size_bytes"] == capacity
            # The capacity is really applied, not only reported.
            assert run["missed_requests"] == misses


def test_lru_and_candidate_caches_get_the_same_capacity(project, monkeypatch):
    created = []
    for name in ("LRU", "PluginCache"):
        def spy(*args, real=getattr(simulator, name), name=name, **kwargs):
            created.append((name, kwargs["cache_size"]))
            return real(*args, **kwargs)

        monkeypatch.setattr(simulator, name, spy)

    simulate(project, ("a.csv", LARGE), ("b.csv", SMALL))

    # One new cache for every policy and every trace.
    assert created == [
        ("LRU", LARGE), ("PluginCache", LARGE),
        ("LRU", SMALL), ("PluginCache", SMALL),
    ]


def test_traces_do_not_share_cache_state(project):
    # Both files hold the same requests. If the second started with a warm
    # cache, it would have fewer misses.
    first, second = simulate(project, ("a.csv", LARGE), ("b.csv", LARGE))
    for policy in ("baseline", "candidate"):
        assert first[policy]["missed_requests"] == 3
        assert second[policy] == {
            **first[policy], "trace": str(project / "b.csv"),
        }


def test_results_do_not_depend_on_the_other_traces(project):
    a, b = ("a.csv", LARGE), ("b.csv", SMALL)
    together = simulate(project, a, b)
    assert together == simulate(project, a) + simulate(project, b)
    assert together == simulate(project, b, a)[::-1]


# Configuration


@pytest.mark.parametrize("config", [
    {},
    {"traces": []},
    {"traces": "a.csv"},
    {"cache_size_bytes": 1000, "trace_files": ["a.csv"]},
])
def test_traces_must_be_a_non_empty_list(project, config):
    with pytest.raises(ValueError, match="traces must be a non-empty list"):
        simulator.load_configurations(**configure(project, config))


@pytest.mark.parametrize("change, message", [
    ("b.csv", r"traces\[1\] must be a mapping"),
    ({"path": None}, r"traces\[1\]\.path must be a non-empty"),
    ({"path": " "}, r"traces\[1\]\.path must be a non-empty"),
    ({"path": "missing.csv"}, r"traces\[1\]\.path does not name an existing"),
    ({"path": "a.csv"}, r"traces\[1\]\.path is a duplicate"),
    ({"path": "./x/../a.csv"}, r"traces\[1\]\.path is a duplicate"),
    *(
        ({"cache_size_bytes": size}, r"traces\[1\]\.cache_size_bytes must be")
        for size in (None, 0, -1, 1.5, "1000", True)
    ),
])
def test_an_invalid_trace_is_rejected(project, monkeypatch, change, message):
    monkeypatch.chdir(project)
    (project / "x").mkdir()
    trace = {"path": "b.csv", "cache_size_bytes": SMALL}
    second = {**trace, **change} if isinstance(change, dict) else change
    paths = configure(project, {
        "traces": [{"path": "a.csv", "cache_size_bytes": LARGE}, second],
    })
    with pytest.raises(ValueError, match=message):
        simulator.load_configurations(**paths)


# Scorecard


@pytest.fixture
def results(project):
    return simulate(project, ("a.csv", LARGE), ("b.csv", SMALL))


def write_log(project, monkeypatch, *evaluations):
    monkeypatch.setattr(score, "LOG", project / "log.jsonl")
    score.LOG.write_text("".join(
        json.dumps({
            "event": "finished", "evaluation": number,
            "status": "completed", "error": None, "results": results,
        }) + "\n"
        for number, results in enumerate(evaluations, start=1)
    ))


def test_scorecard_allows_a_different_capacity_per_trace(
    project, monkeypatch, results
):
    write_log(project, monkeypatch, results, results)
    assert score.conditions_are_consistent() == "2 trace(s)"


def test_scorecard_rejects_a_capacity_change_between_evaluations(
    project, monkeypatch, results
):
    changed = copy.deepcopy(results)
    for policy in ("baseline", "candidate"):
        changed[1][policy]["cache_size_bytes"] += 1
    write_log(project, monkeypatch, results, changed)
    with pytest.raises(score.Problem, match="1 and 2 used different"):
        score.conditions_are_consistent()


def test_scorecard_rejects_swapped_capacities(project, monkeypatch, results):
    swapped = copy.deepcopy(results)
    for policy in ("baseline", "candidate"):
        swapped[0][policy]["cache_size_bytes"] = SMALL
        swapped[1][policy]["cache_size_bytes"] = LARGE
    write_log(project, monkeypatch, results, swapped)
    with pytest.raises(score.Problem, match="1 and 2 used different"):
        score.conditions_are_consistent()


def test_scorecard_rejects_unequal_lru_and_candidate_capacities(
    project, monkeypatch, results
):
    results[1]["candidate"]["cache_size_bytes"] += 1
    write_log(project, monkeypatch, results)
    with pytest.raises(score.Problem, match="LRU and the candidate differ"):
        score.conditions_are_consistent()
