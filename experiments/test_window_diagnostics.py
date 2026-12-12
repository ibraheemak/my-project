import json
from math import isclose

from libcachesim import LRU
from test_plugin_lru import create_reader, CACHE_SIZE

WINDOW_SIZE = 2


def collect_window_diagnostics(cache, reader, window_size):
    windows = []

    requested_bytes = 0
    missed_bytes = 0
    request_count = 0

    def save_window():
        windows.append({
            "window": len(windows) + 1,
            "requests": request_count,
            "requested_bytes": requested_bytes,
            "missed_bytes": missed_bytes,
            "bmr": missed_bytes / requested_bytes
            if requested_bytes > 0 else None,
        })

    for req in reader:
        request_count += 1
        requested_bytes += req.obj_size

        hit = cache.get(req)

        if not hit:
            missed_bytes += req.obj_size

        if request_count == window_size:
            save_window()

            # Reset statistics, not the cache.
            requested_bytes = 0
            missed_bytes = 0
            request_count = 0

    # Handle the last window if it is incomplete.
    if request_count > 0:
        save_window()

    return windows


def main():
    cache = LRU(cache_size=CACHE_SIZE)
    reader = create_reader()

    windows = collect_window_diagnostics(
        cache,
        reader,
        WINDOW_SIZE
    )

    print(json.dumps(windows, indent=4))

    # Verify against manual calculations.
    assert len(windows) == 3

    assert isclose(windows[0]["bmr"], 1.0)
    assert isclose(windows[1]["bmr"], 0.4)
    assert isclose(windows[2]["bmr"], 1.0)

    assert sum(
        w["requested_bytes"] for w in windows
    ) == 3000

    assert sum(
        w["missed_bytes"] for w in windows
    ) == 2400

    print("\nPASS: Window diagnostics match manual calculations.")


if __name__ == "__main__":
    main()
