from math import isclose
from types import SimpleNamespace

from ground import simulator
from ground.simulator import simulate


def test_simulator_compares_baseline_and_candidate():
    results = simulate()

    assert len(results) == 1
    comparison = results[0]
    baseline = comparison["baseline"]
    candidate = comparison["candidate"]

    assert baseline["trace"] == candidate["trace"]
    assert baseline["cache_size_bytes"] == candidate["cache_size_bytes"]
    assert isclose(
        comparison["relative_bmr_reduction"],
        (baseline["bmr"] - candidate["bmr"]) / baseline["bmr"],
    )
    assert isclose(comparison["relative_bmr_reduction"], 0.25)
    assert results == simulate()


def test_simulate_passes_fresh_deep_copies_for_each_trace_and_run(
    monkeypatch,
):
    parameters = {"future": {"items": [1]}}
    config = {
        "cache_size_bytes": 1000,
        "trace_files": ["first.csv", "second.csv"],
        "diagnostics": {
            "window_size": 2,
            "regret_window": 2,
            "size_thresholds": {"small": 400, "medium": 600},
        },
        "candidate_parameters": parameters,
    }
    received_parameters = []
    received_policies = []

    def create_mutating_policy(policy_parameters):
        received_parameters.append(policy_parameters)
        received_policies.append(object())
        policy_parameters["future"]["items"].append("mutated")
        return received_policies[-1]

    policy_module = SimpleNamespace(
        create_policy=create_mutating_policy
    )
    monkeypatch.setattr(
        simulator, "load_configurations", lambda *args: config
    )
    monkeypatch.setattr(
        simulator, "load_policy", lambda _path: policy_module
    )
    monkeypatch.setattr(
        simulator,
        "simulate_trace",
        lambda trace, _config, policy: {
            "trace": trace,
            "policy": policy,
            "bmr": 0.6,
        },
    )
    monkeypatch.setattr(
        simulator,
        "simulate_lru_trace",
        lambda trace, _config: {"trace": trace, "bmr": 0.8},
    )

    first_run = simulator.simulate()
    second_run = simulator.simulate()

    for results in (first_run, second_run):
        assert [result["baseline"]["trace"] for result in results] == [
            "first.csv", "second.csv"
        ]
        assert all(
            isclose(result["relative_bmr_reduction"], 0.25)
            for result in results
        )

    assert [item["future"]["items"] for item in received_parameters] == [
        [1, "mutated"],
        [1, "mutated"],
        [1, "mutated"],
        [1, "mutated"],
    ]
    assert received_parameters[0] is not received_parameters[1]
    assert (
        received_parameters[0]["future"]
        is not received_parameters[1]["future"]
    )
    assert len({id(policy) for policy in received_policies}) == 4
    assert parameters == {"future": {"items": [1]}}
