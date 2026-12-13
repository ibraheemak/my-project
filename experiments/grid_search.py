import json
from itertools import product
from ground.simulator import (
    load_configurations,
    load_policy,
    simulate_lru_trace,
    simulate_trace,
)

PROBATION_RATIOS = [0.01, 0.10, 0.20, 0.35, 0.50]

ADMISSION_RATIOS = [0.001, 0.10, 0.50, 0.75, 1.0]


def main():
    config = load_configurations()

    trace = config["trace_files"][0]

    lru_result = simulate_lru_trace(trace, config)

    lru_bmr = lru_result["bmr"]

    print(f"LRU reference BMR: {lru_bmr:.4%}\n")

    results = []

    # Try every parameter combination.
    combinations = product(
        PROBATION_RATIOS,
        ADMISSION_RATIOS
    )

    candidate_module = load_policy(
        "src/policies/candidate.py"
    )

    for index, (probation, admission) in enumerate(
        combinations, start=1
    ):
        policy = candidate_module.create_policy({
            "probation_ratio": probation,
            "admission_ratio": admission,
        })

        result = simulate_trace(
            trace, config, policy
        )

        candidate = {
            "probation_ratio": probation,
            "admission_ratio": admission,
            "bmr": result["bmr"],
            "rmr": result["rmr"],
            "missed_bytes": result["missed_bytes"],
        }

        results.append(candidate)

        print(
            f"Run {index:02d}: "
            f"probation={probation:.0%}, "
            f"admission={admission:.1%}, "
            f"BMR={result['bmr']:.4%}"
        )

    # Select the candidate with the lowest BMR.
    best = min(results, key=lambda r: r["bmr"])

    improvement = (
        (lru_bmr - best["bmr"]) / lru_bmr
        if lru_bmr > 0 else None
    )

    summary = {
        "candidate_evaluations": len(results),
        "lru_bmr": lru_bmr,
        "best_candidate": best,
        "relative_bmr_reduction": improvement,
    }

    print("\n--- GRID SEARCH RESULTS ---")
    print(json.dumps(summary, indent=4))


if __name__ == "__main__":
    main()
