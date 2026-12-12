import json
from logging import config
import yaml
import importlib.util

from libcachesim import (
    PluginCache,
    TraceReader,
    TraceType,
    ReaderInitParam,
)


def load_policy(path):
    spec = importlib.util.spec_from_file_location(
        "custom_policy", path
    )

    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot load policy: {path}")

    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)

    return policy


def create_reader(path):
    params = ReaderInitParam(
        ignore_obj_size=False,
        has_header=False,
        has_header_set=True,
        delimiter=","
    )

    params.time_field = 1
    params.obj_id_field = 2
    params.obj_size_field = 3

    return TraceReader(
        trace=path,
        trace_type=TraceType.CSV_TRACE,
        reader_init_params=params
    )


def get_size_category(size, thresholds):
    if size <= thresholds["small"]:
        return "small"

    if size <= thresholds["medium"]:
        return "medium"

    return "large"


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def simulate_trace(trace_path, config, policy):
    diagnostics = config["diagnostics"]

    window_size = diagnostics["window_size"]
    regret_window = diagnostics["regret_window"]
    thresholds = diagnostics["size_thresholds"]

    if config["cache_size_bytes"] <= 0:
        raise ValueError("Cache size must be positive")

    if window_size <= 0 or regret_window <= 0:
        raise ValueError("Window sizes must be positive")

    if not 0 < thresholds["small"] < thresholds["medium"]:
        raise ValueError("Invalid size thresholds")

    seen_objects = set()
    evicted_objects = {}
    regret_evictions = []

    total_requests = 0
    total_bytes = 0
    missed_requests = 0
    missed_bytes = 0

    first_time_missed_bytes = 0
    repeat_missed_bytes = 0

    size_stats = {
        category: {
            "requests": 0,
            "misses": 0,
            "requested_bytes": 0,
            "missed_bytes": 0,
        }
        for category in ["small", "medium", "large"]
    }

    windows = []
    window_requests = 0
    window_bytes = 0
    window_missed_bytes = 0

    # Record evictions without changing policy decisions.
    def tracked_eviction_hook(data, req):
        obj_id = policy.eviction_hook(data, req)
        evicted_objects[obj_id] = total_requests
        return obj_id
    admissioner = None

    if hasattr(policy, "create_admissioner"):
        admissioner = policy.create_admissioner(
            config["cache_size_bytes"]
        )

    cache = PluginCache(
        cache_size=config["cache_size_bytes"],
        cache_init_hook=policy.init_hook,
        cache_hit_hook=policy.hit_hook,
        cache_miss_hook=policy.miss_hook,
        cache_eviction_hook=tracked_eviction_hook,
        cache_remove_hook=policy.remove_hook,
        cache_free_hook=getattr(policy, "free_hook", None),
        cache_name="Evaluated_Policy",
        admissioner=admissioner
    )

    reader = create_reader(trace_path)

    def save_window():
        windows.append({
            "window": len(windows) + 1,
            "requests": window_requests,
            "requested_bytes": window_bytes,
            "missed_bytes": window_missed_bytes,
            "bmr": ratio(window_missed_bytes, window_bytes),
        })

    # Process the entire trace once.
    for req in reader:
        obj_id = req.obj_id
        size = req.obj_size

        total_requests += 1
        total_bytes += size

        window_requests += 1
        window_bytes += size

        category = get_size_category(size, thresholds)
        stats = size_stats[category]

        stats["requests"] += 1
        stats["requested_bytes"] += size

        first_time = obj_id not in seen_objects
        evicted_at = evicted_objects.pop(obj_id, None)

        hit = cache.get(req)

        if not hit:
            missed_requests += 1
            missed_bytes += size
            window_missed_bytes += size

            stats["misses"] += 1
            stats["missed_bytes"] += size

            if first_time:
                first_time_missed_bytes += size
            else:
                repeat_missed_bytes += size

            if evicted_at is not None:
                distance = total_requests - evicted_at

                if 0 < distance <= regret_window:
                    regret_evictions.append({
                        "object_id": obj_id,
                        "evicted_at": evicted_at,
                        "requested_at": total_requests,
                        "distance": distance,
                        "missed_bytes": size,
                    })

        seen_objects.add(obj_id)

        if window_requests == window_size:
            save_window()

            window_requests = 0
            window_bytes = 0
            window_missed_bytes = 0

    # Save an incomplete final window.
    if window_requests > 0:
        save_window()

    for stats in size_stats.values():
        stats["bmr"] = ratio(
            stats["missed_bytes"],
            stats["requested_bytes"]
        )

    return {
        "trace": trace_path,
        "cache_size_bytes": config["cache_size_bytes"],
        "total_requests": total_requests,
        "total_bytes": total_bytes,
        "missed_requests": missed_requests,
        "missed_bytes": missed_bytes,
        "rmr": ratio(missed_requests, total_requests),
        "bmr": ratio(missed_bytes, total_bytes),
        "first_time_missed_bytes": first_time_missed_bytes,
        "repeat_missed_bytes": repeat_missed_bytes,
        "size_diagnostics": size_stats,
        "window_diagnostics": windows,
        "regret_count": len(regret_evictions),
        "regret_missed_bytes": sum(
            event["missed_bytes"]
            for event in regret_evictions
        ),
        "regret_evictions": regret_evictions,
    }


def simulate(config_path):
    with open(config_path, "r") as file:
        config = yaml.safe_load(file)

    results = []

    for trace_path in config["trace_files"]:
        policy = load_policy(config["policy"])

        result = simulate_trace(
            trace_path, config, policy
        )

        results.append(result)

    return results


if __name__ == "__main__":
    results = simulate("experiments/config.yaml")
    print(json.dumps(results, indent=4))
