import json
from math import isclose
from libcachesim import LRU

from test_plugin_lru import create_reader, CACHE_SIZE


def collect_diagnostics(cache, reader):
    seen_objects = set()

    total_requests = 0
    total_bytes = 0
    missed_requests = 0
    missed_bytes = 0

    first_time_missed_bytes = 0
    repeat_missed_bytes = 0

    for req in reader:
        obj_id = req.obj_id
        obj_size = req.obj_size

        total_requests += 1
        total_bytes += obj_size

        first_time = obj_id not in seen_objects

        hit = cache.get(req)

        if not hit:
            missed_requests += 1
            missed_bytes += obj_size

            if first_time:
                first_time_missed_bytes += obj_size
            else:
                repeat_missed_bytes += obj_size

        seen_objects.add(obj_id)

    return {
        "total_requests": total_requests,
        "total_bytes": total_bytes,
        "missed_requests": missed_requests,
        "missed_bytes": missed_bytes,
        "first_time_missed_bytes": first_time_missed_bytes,
        "repeat_missed_bytes": repeat_missed_bytes,
        "rmr": missed_requests / total_requests,
        "bmr": missed_bytes / total_bytes,
    }


def main():
    reader = create_reader()
    cache = LRU(cache_size=CACHE_SIZE)

    results = collect_diagnostics(cache, reader)

    print(json.dumps(results, indent=4))

    # Verify against manual calculations.
    assert results["total_requests"] == 6
    assert results["total_bytes"] == 3000
    assert results["missed_requests"] == 5
    assert results["missed_bytes"] == 2400
    assert results["first_time_missed_bytes"] == 1400
    assert results["repeat_missed_bytes"] == 1000
    assert isclose(results["rmr"], 5 / 6)
    assert isclose(results["bmr"], 0.8)

    print("\nPASS: All diagnostics match manual calculations.")


if __name__ == "__main__":
    main()
