from math import isclose

from simulator import simulate


def main():
    results = simulate("experiments/config.yaml")

    assert len(results) == 1

    result = results[0]

    # Basic diagnostics
    assert result["total_requests"] == 6
    assert result["total_bytes"] == 3000
    assert result["missed_requests"] == 5
    assert result["missed_bytes"] == 2400

    assert isclose(result["bmr"], 0.8)
    assert isclose(result["rmr"], 5 / 6)

    # First-time and repeat misses
    assert result["first_time_missed_bytes"] == 1400
    assert result["repeat_missed_bytes"] == 1000

    # Size diagnostics
    sizes = result["size_diagnostics"]

    assert sizes["small"]["missed_bytes"] == 1200
    assert sizes["medium"]["missed_bytes"] == 1200
    assert sizes["large"]["missed_bytes"] == 0

    # Window diagnostics
    windows = result["window_diagnostics"]

    assert len(windows) == 3
    assert isclose(windows[0]["bmr"], 1.0)
    assert isclose(windows[1]["bmr"], 0.4)
    assert isclose(windows[2]["bmr"], 1.0)

    # Regret evictions
    assert result["regret_count"] == 2
    assert result["regret_missed_bytes"] == 1000

    regrets = result["regret_evictions"]

    assert regrets[0]["object_id"] == 2
    assert regrets[0]["evicted_at"] == 4
    assert regrets[0]["requested_at"] == 5

    assert regrets[1]["object_id"] == 1
    assert regrets[1]["evicted_at"] == 5
    assert regrets[1]["requested_at"] == 6

    # Verify reproducibility
    assert results == simulate("experiments/config.yaml")

    print("PASS: All integrated simulator tests passed.")


if __name__ == "__main__":
    main()
