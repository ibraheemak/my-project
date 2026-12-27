import math
from collections import OrderedDict
from collections.abc import Mapping

from libcachesim import SizeAdmissioner


class ProbationLRUPolicy:
    def __init__(self, probation_ratio, admission_ratio):
        self.probation_ratio = probation_ratio
        self.admission_ratio = admission_ratio

    def admission_threshold(self, cache_size):
        return max(1, int(cache_size * self.admission_ratio))

    def create_admissioner(self, cache_size):
        return SizeAdmissioner(
            size_threshold=self.admission_threshold(cache_size)
        )

    def init_hook(self, params):
        return {
            "probation": OrderedDict(),
            "protected": OrderedDict(),
            "probation_bytes": 0,
            "probation_target": int(
                params.cache_size * self.probation_ratio
            ),
            "admission_threshold": self.admission_threshold(
                params.cache_size
            ),
        }

    def miss_hook(self, data, req):
        # Also called for objects that SizeAdmissioner rejected. It only admits
        # sizes strictly below the threshold. The others are not in the cache.
        if req.obj_size >= data["admission_threshold"]:
            return

        # New objects enter probation.
        data["probation"][req.obj_id] = req.obj_size
        data["probation_bytes"] += req.obj_size

    def hit_hook(self, data, req):
        obj_id = req.obj_id

        if obj_id in data["probation"]:
            # Promote the object to the protected queue.
            size = data["probation"].pop(obj_id)
            data["probation_bytes"] -= size

            data["protected"][obj_id] = size

        else:
            # Update recency inside the protected queue.
            data["protected"].move_to_end(obj_id)

    def eviction_hook(self, data, req):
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

    def remove_hook(self, data, obj_id):
        if obj_id in data["probation"]:
            size = data["probation"].pop(obj_id)
            data["probation_bytes"] -= size
        else:
            data["protected"].pop(obj_id, None)

    def free_hook(self, data):
        data.clear()


def create_policy(parameters):
    if not isinstance(parameters, Mapping):
        raise ValueError("Candidate parameters must be a mapping")

    if any(not isinstance(name, str) for name in parameters):
        raise ValueError("Candidate parameter names must be strings")

    allowed = {"probation_ratio", "admission_ratio"}
    unknown = set(parameters) - allowed
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ValueError(f"Unknown candidate parameter(s): {names}")

    missing = allowed - set(parameters)
    if missing:
        names = ", ".join(sorted(missing))
        raise ValueError(f"Missing required candidate parameter(s): {names}")

    for name, value in parameters.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value <= 1
            or not math.isfinite(value)
        ):
            raise ValueError(
                f"{name} must be a finite number between 0 and 1"
            )

    return ProbationLRUPolicy(
        probation_ratio=parameters["probation_ratio"],
        admission_ratio=parameters["admission_ratio"],
    )
