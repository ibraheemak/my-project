from collections import OrderedDict

from libcachesim import (
    PluginCache,
    TraceReader,
    TraceType,
    ReaderInitParam,
)

CACHE_SIZE = 1000
TRACE_PATH = "data/sample_trace.csv"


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
