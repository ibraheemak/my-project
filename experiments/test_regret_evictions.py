import json

from libcachesim import PluginCache

from test_plugin_lru import (
    CACHE_SIZE,
    create_reader,
    init_hook,
    hit_hook,
    miss_hook,
    eviction_hook,
    remove_hook,
    free_hook,
)

REGRET_WINDOW = 2


def main():
    current_request = 0

    evicted_objects = {}
    regret_evictions = []

    # Wrap the existing LRU eviction hook.
    def tracked_eviction_hook(data, req):
        obj_id = eviction_hook(data, req)

        evicted_objects[obj_id] = current_request

        return obj_id

    cache = PluginCache(
        cache_size=CACHE_SIZE,
        cache_init_hook=init_hook,
        cache_hit_hook=hit_hook,
        cache_miss_hook=miss_hook,
        cache_eviction_hook=tracked_eviction_hook,
        cache_remove_hook=remove_hook,
        cache_free_hook=free_hook,
        cache_name="Tracked_LRU"
    )

    reader = create_reader()

    for req in reader:
        current_request += 1

        obj_id = req.obj_id
        obj_size = req.obj_size

        evicted_at = evicted_objects.pop(obj_id, None)

        hit = cache.get(req)

        if not hit and evicted_at is not None:
            distance = current_request - evicted_at

            if distance <= REGRET_WINDOW:
                regret_evictions.append({
                    "object_id": obj_id,
                    "evicted_at": evicted_at,
                    "requested_at": current_request,
                    "distance": distance,
                    "missed_bytes": obj_size,
                })

    results = {
        "regret_count": len(regret_evictions),
        "regret_missed_bytes": sum(
            event["missed_bytes"]
            for event in regret_evictions
        ),
        "regret_evictions": regret_evictions,
    }

    print(json.dumps(results, indent=4))

    assert results["regret_count"] == 2
    assert results["regret_missed_bytes"] == 1000

    assert regret_evictions[0]["object_id"] == 2
    assert regret_evictions[0]["evicted_at"] == 4
    assert regret_evictions[0]["requested_at"] == 5

    assert regret_evictions[1]["object_id"] == 1
    assert regret_evictions[1]["evicted_at"] == 5
    assert regret_evictions[1]["requested_at"] == 6

    print("\nPASS: Regret evictions match manual calculations.")


if __name__ == "__main__":
    main()
