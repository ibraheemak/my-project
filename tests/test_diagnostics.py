from math import isclose

import pytest

from ground.simulator import simulate


@pytest.mark.parametrize(
    "result_name, expected",
    [
        (
            "baseline",
            {
                "small": (3, 3, 1200, 1200, 1.0),
                "medium": (3, 2, 1800, 1200, 2 / 3),
                "large": (0, 0, 0, 0, None),
            },
        ),
        (
            "candidate",
            {
                "small": (3, 3, 1200, 1200, 1.0),
                "medium": (3, 1, 1800, 600, 1 / 3),
                "large": (0, 0, 0, 0, None),
            },
        ),
    ],
)
def test_ground_size_diagnostics(result_name, expected):
    result = simulate()[0][result_name]

    for category, (
        requests,
        misses,
        requested_bytes,
        missed_bytes,
        bmr,
    ) in expected.items():
        actual = result["size_diagnostics"][category]
        assert actual["requests"] == requests
        assert actual["misses"] == misses
        assert actual["requested_bytes"] == requested_bytes
        assert actual["missed_bytes"] == missed_bytes
        if bmr is None:
            assert actual["bmr"] is None
        else:
            assert isclose(actual["bmr"], bmr)


@pytest.mark.parametrize(
    "result_name, expected_windows",
    [
        ("baseline", [(1000, 1.0), (400, 0.4), (1000, 1.0)]),
        ("candidate", [(1000, 1.0), (400, 0.4), (400, 0.4)]),
    ],
)
def test_ground_window_diagnostics(result_name, expected_windows):
    result = simulate()[0][result_name]
    windows = result["window_diagnostics"]

    assert len(windows) == 3
    for index, (window, expected) in enumerate(
        zip(windows, expected_windows), start=1
    ):
        missed_bytes, bmr = expected
        assert window["window"] == index
        assert window["requests"] == 2
        assert window["requested_bytes"] == 1000
        assert window["missed_bytes"] == missed_bytes
        assert isclose(window["bmr"], bmr)


def test_ground_candidate_first_repeat_and_regret_diagnostics():
    candidate = simulate()[0]["candidate"]

    assert candidate["first_time_missed_bytes"] == 1400
    assert candidate["repeat_missed_bytes"] == 400
    assert candidate["regret_diagnostics_available"] is True
    assert candidate["regret_count"] == 1
    assert candidate["regret_missed_bytes"] == 400
    assert candidate["regret_evictions"] == [{
        "object_id": 2,
        "evicted_at": 4,
        "requested_at": 5,
        "distance": 1,
        "missed_bytes": 400,
    }]
