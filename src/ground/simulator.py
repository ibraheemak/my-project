import argparse
import importlib.util
import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
import sys

import yaml

from libcachesim import (
    LRU,
    PluginCache,
    TraceReader,
    TraceType,
    ReaderInitParam,
)

DEFAULT_GROUND_CONFIG = "configs/ground.yaml"
DEFAULT_DIAGNOSTICS_CONFIG = "configs/diagnostics.yaml"
DEFAULT_CANDIDATE_CONFIG = "configs/candidate.yaml"
DEFAULT_CANDIDATE_POLICY = "src/policies/candidate.py"


def _load_yaml_mapping(path, name):
    with open(path, "r") as file:
        config = yaml.safe_load(file)

    if not isinstance(config, Mapping):
        raise ValueError(f"{name} configuration must be a YAML mapping")

    return dict(config)


def _require_positive_integer(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _validate_traces(traces):
    if not isinstance(traces, list) or not traces:
        raise ValueError("traces must be a non-empty list")

    seen = []
    for index, trace in enumerate(traces):
        name = f"traces[{index}]"
        if not isinstance(trace, Mapping):
            raise ValueError(
                f"{name} must be a mapping with path and cache_size_bytes"
            )

        path = trace.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"{name}.path must be a non-empty path string")

        try:
            is_file = Path(path).is_file()
        except (OSError, ValueError):
            is_file = False

        if not is_file:
            raise ValueError(
                f"{name}.path does not name an existing file: {path!r}"
            )

        # samefile() also finds the same file written as a different path.
        if any(Path(path).samefile(other) for other in seen):
            raise ValueError(f"{name}.path is a duplicate trace: {path!r}")
        seen.append(path)

        _require_positive_integer(
            trace.get("cache_size_bytes"), f"{name}.cache_size_bytes"
        )


def _validate_diagnostics(diagnostics):
    _require_positive_integer(
        diagnostics.get("window_size"), "window_size"
    )
    _require_positive_integer(
        diagnostics.get("regret_window"), "regret_window"
    )

    thresholds = diagnostics.get("size_thresholds")
    if not isinstance(thresholds, Mapping):
        raise ValueError("size_thresholds must be a mapping")

    small = thresholds.get("small")
    medium = thresholds.get("medium")
    _require_positive_integer(small, "size_thresholds.small")
    _require_positive_integer(medium, "size_thresholds.medium")
    if small >= medium:
        raise ValueError(
            "size_thresholds.small must be less than "
            "size_thresholds.medium"
        )


def load_configurations(
    ground_config_path=DEFAULT_GROUND_CONFIG,
    diagnostics_config_path=DEFAULT_DIAGNOSTICS_CONFIG,
    candidate_config_path=DEFAULT_CANDIDATE_CONFIG,
):
    ground = _load_yaml_mapping(ground_config_path, "Ground")
    diagnostics = _load_yaml_mapping(
        diagnostics_config_path, "Diagnostics"
    )
    candidate = _load_yaml_mapping(candidate_config_path, "Candidate")

    traces = ground.get("traces")
    _validate_traces(traces)
    _validate_diagnostics(diagnostics)

    parameters = candidate.get("parameters")
    if not isinstance(parameters, Mapping):
        raise ValueError("Candidate parameters must be a mapping")

    return {
        "traces": [dict(trace) for trace in traces],
        "diagnostics": diagnostics,
        "candidate_parameters": dict(parameters),
    }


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


def _validate_simulation_inputs(trace, config):
    _require_positive_integer(
        trace["cache_size_bytes"], "cache_size_bytes"
    )
    _validate_diagnostics(config["diagnostics"])


def _collect_metrics(
    trace,
    config,
    cache,
    evicted_objects,
    current_request,
    regret_available,
):
    diagnostics = config["diagnostics"]
    window_size = diagnostics["window_size"]
    regret_window = diagnostics["regret_window"]
    thresholds = diagnostics["size_thresholds"]

    seen_objects = set()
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

    reader = create_reader(trace["path"])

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
        current_request[0] = total_requests
        total_bytes += size

        window_requests += 1
        window_bytes += size

        category = get_size_category(size, thresholds)
        stats = size_stats[category]

        stats["requests"] += 1
        stats["requested_bytes"] += size

        first_time = obj_id not in seen_objects
        evicted_at = (
            evicted_objects.pop(obj_id, None)
            if regret_available else None
        )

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

            if regret_available and evicted_at is not None:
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
        "trace": trace["path"],
        "cache_size_bytes": trace["cache_size_bytes"],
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
        "regret_diagnostics_available": regret_available,
        "regret_count": (
            len(regret_evictions) if regret_available else None
        ),
        "regret_missed_bytes": (
            sum(event["missed_bytes"] for event in regret_evictions)
            if regret_available else None
        ),
        "regret_evictions": (
            regret_evictions if regret_available else None
        ),
    }


def simulate_trace(trace, config, policy):
    """Replay one trace with an empty cache of the trace's own capacity."""
    _validate_simulation_inputs(trace, config)

    cache_size = trace["cache_size_bytes"]
    evicted_objects = {}
    current_request = [0]

    def tracked_eviction_hook(data, req):
        obj_id = policy.eviction_hook(data, req)
        evicted_objects[obj_id] = current_request[0]
        return obj_id

    admissioner = None
    if hasattr(policy, "create_admissioner"):
        admissioner = policy.create_admissioner(cache_size)

    cache = PluginCache(
        cache_size=cache_size,
        cache_init_hook=policy.init_hook,
        cache_hit_hook=policy.hit_hook,
        cache_miss_hook=policy.miss_hook,
        cache_eviction_hook=tracked_eviction_hook,
        cache_remove_hook=policy.remove_hook,
        cache_free_hook=getattr(policy, "free_hook", None),
        cache_name="Evaluated_Policy",
        admissioner=admissioner
    )

    return _collect_metrics(
        trace,
        config,
        cache,
        evicted_objects,
        current_request,
        regret_available=True,
    )


def simulate_lru_trace(trace, config):
    """Replay one trace with an empty LRU cache of the trace's own capacity."""
    _validate_simulation_inputs(trace, config)

    return _collect_metrics(
        trace,
        config,
        LRU(cache_size=trace["cache_size_bytes"]),
        {},
        [0],
        regret_available=False,
    )


def simulate(
    ground_config_path=DEFAULT_GROUND_CONFIG,
    diagnostics_config_path=DEFAULT_DIAGNOSTICS_CONFIG,
    candidate_config_path=DEFAULT_CANDIDATE_CONFIG,
    policy_path=DEFAULT_CANDIDATE_POLICY,
):
    config = load_configurations(
        ground_config_path,
        diagnostics_config_path,
        candidate_config_path,
    )
    results = []

    for trace in config["traces"]:
        baseline = simulate_lru_trace(trace, config)

        # Loaded again for each trace, so a policy cannot carry anything over
        # from an earlier trace in its global variables.
        policy_module = load_policy(policy_path)
        if hasattr(policy_module, "create_policy"):
            policy = policy_module.create_policy(
                deepcopy(config["candidate_parameters"])
            )
        else:
            policy = policy_module

        candidate = simulate_trace(
            trace, config, policy
        )

        baseline_bmr = baseline["bmr"]
        candidate_bmr = candidate["bmr"]
        relative_reduction = (
            (baseline_bmr - candidate_bmr) / baseline_bmr
            if baseline_bmr is not None
            and baseline_bmr != 0
            and candidate_bmr is not None
            else None
        )

        results.append({
            "baseline": baseline,
            "candidate": candidate,
            "relative_bmr_reduction": relative_reduction,
        })

    return results


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Compare the configured candidate with built-in libCacheSim LRU."
        )
    )
    parser.add_argument(
        "--ground-config",
        default=DEFAULT_GROUND_CONFIG,
        help=f"ground configuration (default: {DEFAULT_GROUND_CONFIG})",
    )
    parser.add_argument(
        "--diagnostics-config",
        default=DEFAULT_DIAGNOSTICS_CONFIG,
        help=(
            "diagnostics configuration "
            f"(default: {DEFAULT_DIAGNOSTICS_CONFIG})"
        ),
    )
    parser.add_argument(
        "--candidate-config",
        default=DEFAULT_CANDIDATE_CONFIG,
        help=(
            "candidate parameter configuration "
            f"(default: {DEFAULT_CANDIDATE_CONFIG})"
        ),
    )
    parser.add_argument(
        "--output",
        help="also save the JSON results to this file",
    )
    args = parser.parse_args(argv)

    try:
        results = simulate(
            ground_config_path=args.ground_config,
            diagnostics_config_path=args.diagnostics_config,
            candidate_config_path=args.candidate_config,
        )
        output = json.dumps(results, indent=4)
        if args.output is not None:
            if not args.output.strip():
                raise ValueError("--output must be a non-empty path")
            Path(args.output).write_text(
                output + "\n", encoding="utf-8"
            )
        print(output)
    except (OSError, ValueError, RuntimeError, yaml.YAMLError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
