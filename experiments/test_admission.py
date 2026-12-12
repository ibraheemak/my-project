import yaml
from math import isclose

import probation_lru
from simulator import simulate_trace


def main():
    with open("experiments/config.yaml") as file:
        config = yaml.safe_load(file)

    trace = "experiments/sample_trace.csv"

    probation_lru.PROBATION_RATIO = 0.20

    cases = [
        (1.0, 1800, 4),
        (0.5, 2600, 5),
    ]

    for admission_ratio, expected_bytes, expected_misses in cases:
        probation_lru.ADMISSION_RATIO = admission_ratio

        result = simulate_trace(
            trace,
            config,
            probation_lru
        )

        print(f"\nAdmission ratio: {admission_ratio:.0%}")
        print(f"Missed bytes: {result['missed_bytes']}")
        print(f"BMR: {result['bmr']:.4%}")

        assert result["missed_bytes"] == expected_bytes
        assert result["missed_requests"] == expected_misses

        assert isclose(
            result["bmr"],
            expected_bytes / 3000
        )

    print("\nPASS: Admission policy matches manual calculations.")


if __name__ == "__main__":
    main()
