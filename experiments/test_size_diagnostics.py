import json
from libcachesim import LRU

from test_plugin_lru import create_reader, CACHE_SIZE


def get_size_category(obj_size):
    if obj_size <= 400:
        return "small"

    if obj_size <= 600:
        return "medium"

    return "large"


def main():
    reader = create_reader()
    cache = LRU(cache_size=CACHE_SIZE)

    statistics = {
        category: {
            "requested_bytes": 0,
            "missed_bytes": 0,
            "requests": 0,
            "misses": 0,
        }
        for category in ["small", "medium", "large"]
    }

    for req in reader:
        size = req.obj_size
        category = get_size_category(size)

        stats = statistics[category]

        stats["requests"] += 1
        stats["requested_bytes"] += size

        hit = cache.get(req)

        if not hit:
            stats["misses"] += 1
            stats["missed_bytes"] += size

    for stats in statistics.values():
        requested = stats["requested_bytes"]

        stats["bmr"] = (
            stats["missed_bytes"] / requested
            if requested > 0
            else None
        )

    print(json.dumps(statistics, indent=4))

    # Verify against manual calculations.
    assert statistics["small"]["missed_bytes"] == 1200
    assert statistics["medium"]["missed_bytes"] == 1200
    assert statistics["large"]["missed_bytes"] == 0

    assert statistics["small"]["requested_bytes"] == 1200
    assert statistics["medium"]["requested_bytes"] == 1800

    assert sum(
        stats["missed_bytes"]
        for stats in statistics.values()
    ) == 2400

    print("\nPASS: Size diagnostics match manual calculations.")


if __name__ == "__main__":
    main()
