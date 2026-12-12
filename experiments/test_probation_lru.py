import yaml
from math import isclose

import probation_lru
from simulator import simulate_trace


def main():
    with open("experiments/config.yaml") as file:
        config = yaml.safe_load(file)

    result = simulate_trace(
        "experiments/sample_trace.csv",
        config,
        probation_lru
    )

    print(f"Probation ratio: {probation_lru.PROBATION_RATIO:.0%}")
    print(f"Missed bytes: {result['missed_bytes']}")
    print(f"BMR: {result['bmr']:.4%}")
    print(f"RMR: {result['rmr']:.4%}")

    assert result["missed_bytes"] == 1800
    assert result["missed_requests"] == 4

    assert isclose(result["bmr"], 0.6)
    assert isclose(result["rmr"], 4 / 6)

    print("\nPASS: Probation LRU matches manual calculations.")


if __name__ == "__main__":
    main()
