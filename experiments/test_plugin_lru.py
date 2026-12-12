from collections import OrderedDict
from math import isclose

from libcachesim import (
    LRU,
    PluginCache,
    TraceReader,
    TraceType,
    ReaderInitParam,
)

CACHE_SIZE = 1000
TRACE_PATH = "experiments/sample_trace.csv"


# -------------------------
# Custom LRU policy hooks
# -------------------------

def init_hook(params):
    return OrderedDict()


def hit_hook(data, req):
    data.move_to_end(req.obj_id)


def miss_hook(data, req):
    data[req.obj_id] = req.obj_size


def eviction_hook(data, req):
    obj_id, _ = data.popitem(last=False)
    return obj_id


def remove_hook(data, obj_id):
    data.pop(obj_id, None)


def free_hook(data):
    data.clear()


# -------------------------
# Trace reader
# -------------------------

def create_reader():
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
        trace=TRACE_PATH,
        trace_type=TraceType.CSV_TRACE,
        reader_init_params=params
    )


# -------------------------
# Run both implementations
# -------------------------

def main():
    builtin_cache = LRU(cache_size=CACHE_SIZE)

    plugin_cache = PluginCache(
        cache_size=CACHE_SIZE,
        cache_init_hook=init_hook,
        cache_hit_hook=hit_hook,
        cache_miss_hook=miss_hook,
        cache_eviction_hook=eviction_hook,
        cache_remove_hook=remove_hook,
        cache_free_hook=free_hook,
        cache_name="Custom_LRU"
    )

    builtin_rmr, builtin_bmr = builtin_cache.process_trace(
        create_reader()
    )

    plugin_rmr, plugin_bmr = plugin_cache.process_trace(
        create_reader()
    )

    print("Built-in LRU:")
    print(f"  RMR: {builtin_rmr:.4%}")
    print(f"  BMR: {builtin_bmr:.4%}")

    print("\nCustom LRU:")
    print(f"  RMR: {plugin_rmr:.4%}")
    print(f"  BMR: {plugin_bmr:.4%}")

    assert isclose(builtin_rmr, plugin_rmr), "RMR mismatch"
    assert isclose(builtin_bmr, plugin_bmr), "BMR mismatch"
    assert isclose(plugin_bmr, 0.8), "Unexpected BMR"
    assert isclose(plugin_rmr, 5 / 6), "Unexpected RMR"

    print("\nPASS: Both implementations match.")


if __name__ == "__main__":
    main()
