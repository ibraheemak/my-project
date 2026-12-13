from math import isclose

import pytest

from ground.simulator import load_configurations, simulate_trace
from policies.candidate import create_policy


def test_configured_candidate_results_are_reproducible():
    config = load_configurations()
    trace = config["trace_files"][0]

    first = simulate_trace(
        trace,
        config,
        create_policy(config["candidate_parameters"]),
    )
    changed = simulate_trace(
        trace,
        config,
        create_policy({
            "probation_ratio": 0.50,
            "admission_ratio": 0.50,
        }),
    )
    repeated = simulate_trace(
        trace,
        config,
        create_policy(config["candidate_parameters"]),
    )

    assert first["missed_requests"] == 4
    assert first["missed_bytes"] == 1800
    assert isclose(first["bmr"], 0.6)
    assert isclose(first["rmr"], 4 / 6)
    assert first == repeated
    assert changed["missed_bytes"] == 2600


@pytest.mark.parametrize(
    "admission_ratio, expected_bytes, expected_misses, expected_bmr",
    [
        (1.0, 1800, 4, 0.6),
        (0.5, 2600, 5, 13 / 15),
    ],
)
def test_candidate_admission_behavior(
    admission_ratio, expected_bytes, expected_misses, expected_bmr
):
    config = load_configurations()
    policy = create_policy({
        "probation_ratio": 0.20,
        "admission_ratio": admission_ratio,
    })

    result = simulate_trace(config["trace_files"][0], config, policy)

    assert result["missed_bytes"] == expected_bytes
    assert result["missed_requests"] == expected_misses
    assert isclose(result["bmr"], expected_bmr)


@pytest.mark.parametrize(
    "parameters, missing",
    [
        ({}, "admission_ratio, probation_ratio"),
        ({"probation_ratio": 0.2}, "admission_ratio"),
        ({"admission_ratio": 1.0}, "probation_ratio"),
    ],
)
def test_candidate_rejects_missing_parameters(parameters, missing):
    with pytest.raises(ValueError, match=missing):
        create_policy(parameters)


@pytest.mark.parametrize(
    "parameters",
    [
        None,
        [],
        {"probation_ratio": 0.2, "admission_ratio": 1.0, "unknown": 1},
        {"probation_ratio": -0.1, "admission_ratio": 1.0},
        {"probation_ratio": 0.2, "admission_ratio": 1.1},
        {"probation_ratio": 0.2, "admission_ratio": "1.0"},
        {"probation_ratio": True, "admission_ratio": 1.0},
        {"probation_ratio": float("nan"), "admission_ratio": 1.0},
        {"probation_ratio": float("inf"), "admission_ratio": 1.0},
    ],
)
def test_candidate_rejects_invalid_parameters(parameters):
    with pytest.raises(ValueError):
        create_policy(parameters)
