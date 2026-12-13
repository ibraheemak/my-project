from math import isclose

from libcachesim import LRU, PluginCache

from ground.simulator import load_policy, simulate


def test_ground_reports_builtin_lru_baseline():
    baseline = simulate()[0]["baseline"]

    assert baseline["trace"] == "data/sample_trace.csv"
    assert baseline["cache_size_bytes"] == 1000
    assert baseline["total_requests"] == 6
    assert baseline["total_bytes"] == 3000
    assert baseline["missed_requests"] == 5
    assert baseline["missed_bytes"] == 2400
    assert baseline["first_time_missed_bytes"] == 1400
    assert baseline["repeat_missed_bytes"] == 1000
    assert isclose(baseline["bmr"], 0.8)
    assert isclose(baseline["rmr"], 5 / 6)

    assert baseline["regret_diagnostics_available"] is False
    assert baseline["regret_count"] is None
    assert baseline["regret_missed_bytes"] is None
    assert baseline["regret_evictions"] is None


def test_custom_lru_helper_matches_builtin_lru():
    custom_lru = load_policy("experiments/custom_lru.py")
    builtin_cache = LRU(cache_size=custom_lru.CACHE_SIZE)
    plugin_cache = PluginCache(
        cache_size=custom_lru.CACHE_SIZE,
        cache_init_hook=custom_lru.init_hook,
        cache_hit_hook=custom_lru.hit_hook,
        cache_miss_hook=custom_lru.miss_hook,
        cache_eviction_hook=custom_lru.eviction_hook,
        cache_remove_hook=custom_lru.remove_hook,
        cache_free_hook=custom_lru.free_hook,
        cache_name="Custom_LRU",
    )

    builtin_rmr, builtin_bmr = builtin_cache.process_trace(
        custom_lru.create_reader()
    )
    plugin_rmr, plugin_bmr = plugin_cache.process_trace(
        custom_lru.create_reader()
    )

    assert isclose(builtin_rmr, plugin_rmr)
    assert isclose(builtin_bmr, plugin_bmr)
    assert isclose(plugin_rmr, 5 / 6)
    assert isclose(plugin_bmr, 0.8)
