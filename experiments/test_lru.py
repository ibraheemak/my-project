from libcachesim import LRU, TraceReader, TraceType, ReaderInitParam

CACHE_SIZE = 1000
TRACE_PATH = "experiments/sample_trace.csv"


def run_lru():
    params = ReaderInitParam(
        ignore_obj_size=False,
        has_header=False,
        has_header_set=True,
        delimiter=","
    )

    params.time_field = 1
    params.obj_id_field = 2
    params.obj_size_field = 3

    reader = TraceReader(
        trace=TRACE_PATH,
        trace_type=TraceType.CSV_TRACE,
        reader_init_params=params
    )

    cache = LRU(cache_size=CACHE_SIZE)

    rmr, bmr = cache.process_trace(reader)


    return rmr, bmr


for i in range(3):
    rmr, bmr = run_lru()

    print(f"Run {i + 1}:")
    print(f"  Request Miss Ratio: {rmr:.4%}")
    print(f"  Byte Miss Ratio:    {bmr:.4%}")
