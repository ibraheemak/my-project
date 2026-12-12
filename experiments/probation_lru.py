from collections import OrderedDict

from libcachesim import SizeAdmissioner

PROBATION_RATIO = 0.20
ADMISSION_RATIO = 1.0


def create_admissioner(cache_size):
    return SizeAdmissioner(
        size_threshold=max(
            1, int(cache_size * ADMISSION_RATIO)
        )
    )


def init_hook(params):
    return {
        "probation": OrderedDict(),
        "protected": OrderedDict(),
        "probation_bytes": 0,
        "probation_target": int(
            params.cache_size * PROBATION_RATIO
        ),
    }


def miss_hook(data, req):
    # New objects enter probation.
    data["probation"][req.obj_id] = req.obj_size
    data["probation_bytes"] += req.obj_size


def hit_hook(data, req):
    obj_id = req.obj_id

    if obj_id in data["probation"]:
        # Promote the object to the protected queue.
        size = data["probation"].pop(obj_id)
        data["probation_bytes"] -= size

        data["protected"][obj_id] = size

    else:
        # Update recency inside the protected queue.
        data["protected"].move_to_end(obj_id)


def eviction_hook(data, req):
    probation = data["probation"]
    protected = data["protected"]

    if probation and (
        data["probation_bytes"] > data["probation_target"]
        or not protected
    ):
        obj_id, size = probation.popitem(last=False)
        data["probation_bytes"] -= size

    else:
        obj_id, _ = protected.popitem(last=False)

    return obj_id


def remove_hook(data, obj_id):
    if obj_id in data["probation"]:
        size = data["probation"].pop(obj_id)
        data["probation_bytes"] -= size
    else:
        data["protected"].pop(obj_id, None)


def free_hook(data):
    data.clear()
