import random
from math import isclose
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from libcachesim import (
    LRU,
    PluginCache,
    TraceReader,
    TraceType,
    ReaderInitParam,
)

from test_plugin_lru import (
    init_hook,
    hit_hook,
    miss_hook,
    eviction_hook,
    remove_hook,
    free_hook,
)

NUM_REQUESTS = 200_000
NUM_OBJECTS = 10_000
REPETITIONS = 5
SEED = 42


def generate_trace(path):
    rng = random.Random(SEED)

    sizes = {
        obj_id: rng.randint(1, 64) * 1024
        for obj_id in range(1, NUM_OBJECTS + 1)
    }

    unique_objects = set()

    with open(path, "w") as file:
        for timestamp in range(1, NUM_REQUESTS + 1):

            # 80% of requests target popular objects.
            if rng.random() < 0.8:
                obj_id = rng.randint(1, 500)
            else:
                obj_id = rng.randint(501, NUM_OBJECTS)

            unique_objects.add(obj_id)

            file.write(
                f"{timestamp},{obj_id},{sizes[obj_id]}\n"
            )

    unique_bytes = sum(sizes[obj] for obj in unique_objects)

    return unique_bytes // 100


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
        trace=str(path),
        trace_type=TraceType.CSV_TRACE,
        reader_init_params=params
    )


def create_plugin(cache_size):
    return PluginCache(
        cache_size=cache_size,
        cache_init_hook=init_hook,
        cache_hit_hook=hit_hook,
        cache_miss_hook=miss_hook,
        cache_eviction_hook=eviction_hook,
        cache_remove_hook=remove_hook,
        cache_free_hook=free_hook,
        cache_name="Custom_LRU"
    )


def benchmark(cache, path):
    reader = create_reader(path)

    start = perf_counter()

    rmr, bmr = cache.process_trace(reader)

    elapsed = perf_counter() - start

    return elapsed, rmr, bmr


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "benchmark_trace.csv"
        cache_size = generate_trace(path)

        print(f"Requests: {NUM_REQUESTS:,}")
        print(f"Cache size: {cache_size:,} bytes")

        builtin_times = []
        plugin_times = []

        for i in range(REPETITIONS):

            # Alternate execution order to reduce timing bias.
            if i % 2 == 0:
                builtin = benchmark(LRU(cache_size), path)
                plugin = benchmark(create_plugin(cache_size), path)
            else:
                plugin = benchmark(create_plugin(cache_size), path)
                builtin = benchmark(LRU(cache_size), path)

            builtin_time, builtin_rmr, builtin_bmr = builtin
            plugin_time, plugin_rmr, plugin_bmr = plugin

            assert isclose(builtin_rmr, plugin_rmr)
            assert isclose(builtin_bmr, plugin_bmr)

            builtin_times.append(builtin_time)
            plugin_times.append(plugin_time)

            print(f"\nRun {i + 1}:")
            print(f"  Built-in LRU: {builtin_time:.6f} s")
            print(f"  Custom LRU:   {plugin_time:.6f} s")
            print(f"  BMR:          {builtin_bmr:.4%}")
            print(f"  Ratio:        {plugin_time / builtin_time:.2f}x")

        builtin_median = median(builtin_times)
        plugin_median = median(plugin_times)

        ratio = plugin_median / builtin_median

        print("\n--- FINAL RESULTS ---")
        print(f"Built-in LRU median: {builtin_median:.6f} s")
        print(f"Custom LRU median:   {plugin_median:.6f} s")

        print(f"Built-in time/request: "
              f"{builtin_median / NUM_REQUESTS * 1e6:.3f} us")

        print(f"Custom time/request:   "
              f"{plugin_median / NUM_REQUESTS * 1e6:.3f} us")

        print(f"Performance ratio: {ratio:.2f}x")

        if ratio <= 2:
            print("PASS: Within 2x LRU time limit.")
        else:
            print("FAIL: Exceeds 2x LRU time limit.")


if __name__ == "__main__":
    main()
