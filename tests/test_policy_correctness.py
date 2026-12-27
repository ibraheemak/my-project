"""Checks SC3-SC6 of docs/spec.md on the current src/policies/candidate.py.

The real simulator replays small synthetic traces, so no evaluation is used and
nothing in runs/ or data/ is touched. Only behaviour that is visible from
outside is checked: requests, hits, evictions and cached bytes. The tests
therefore apply to any policy, whatever its internal design.
"""

import json
import random

import pytest
import yaml
from libcachesim import PluginCache

from ground import evaluate, simulator

CAPACITY = 100_000


class CheckedCache:
    """Takes the place of PluginCache in the simulator and checks every request.

    It keeps its own record of the cached objects, to compare with the cache.
    """

    created = []
    extra_capacity = 0  # only used to simulate a faulty cache

    def __init__(self, cache_size, cache_eviction_hook, **options):
        self.capacity = cache_size
        self.cached = {}  # object ID -> size
        self.oversized_requests = 0
        self.evictions_after_oversized = 0

        def checked_eviction_hook(data, req):
            obj_id = cache_eviction_hook(data, req)
            assert obj_id in self.cached, (
                f"SC6: evicted object {obj_id} is not in the cache"
            )
            del self.cached[obj_id]
            self.evictions_after_oversized += self.oversized_requests > 0
            return obj_id

        self.cache = PluginCache(
            cache_size=cache_size + self.extra_capacity,
            cache_eviction_hook=checked_eviction_hook,
            **options,
        )
        self.created.append(self)

    def get(self, req):
        obj_id, size = req.obj_id, req.obj_size
        expected_hit = obj_id in self.cached
        hit = self.cache.get(req)
        assert hit == expected_hit, f"wrong hit or miss for object {obj_id}"

        # A policy may reject any object, so the count shows if it was admitted.
        if not hit and self.cache.get_n_obj() == len(self.cached) + 1:
            self.cached[obj_id] = size

        if size > self.capacity:
            self.oversized_requests += 1
            assert obj_id not in self.cached, (
                f"SC5: object of {size} bytes was admitted"
            )
        cached_bytes = sum(self.cached.values())
        assert cached_bytes <= self.capacity, (
            f"SC4: {cached_bytes} bytes cached, capacity is {self.capacity}"
        )
        assert self.cache.get_n_obj() == len(self.cached)
        assert self.cache.get_occupied_byte() == cached_bytes
        return hit


# Synthetic traces: lists of (object ID, size). An object never changes size.


def new_objects(first_id):
    """Four times the capacity in objects that were never requested before."""
    sizes = [1, 90, 900, 9_000, 30_000] * 10
    return list(enumerate(sizes, start=first_id))


def around_capacity():
    """Every size near the capacity, each requested twice in a row."""
    sizes = [
        1, CAPACITY // 2, CAPACITY - 1, CAPACITY, CAPACITY + 1, 2 * CAPACITY,
    ]
    objects = list(enumerate(sizes, start=1))
    twice = [request for request in objects for _ in range(2)]
    return twice + new_objects(100) + twice + new_objects(200)


def after_oversized():
    """Oversized objects between normal ones, then enough to evict them all."""
    small = [(number, 9_000) for number in range(1, 6)]
    oversized = [(50, CAPACITY + 1), (51, 5 * CAPACITY)]
    return (
        small + oversized * 3 + small + new_objects(100)
        + oversized + new_objects(100) + new_objects(200)
    )


def random_requests():
    """Popular and rare objects, from 1 byte to twice the capacity."""
    rng = random.Random(1)
    sizes = {
        number: int((2 * CAPACITY) ** rng.random())
        for number in range(1, 301)
    }
    requests = []
    for _ in range(4_000):
        number = min(int(rng.paretovariate(0.5)), 300)
        requests.append((number, sizes[number]))
    return requests


TRACES = {
    trace.__name__: trace()
    for trace in (around_capacity, after_oversized, random_requests)
}
each_trace = pytest.mark.parametrize("trace", TRACES)


@pytest.fixture
def replay(tmp_path, monkeypatch):
    """Return a function that simulates a policy file on one synthetic trace."""
    def run(policy_path, parameters, trace, extra_capacity=0):
        monkeypatch.setattr(CheckedCache, "created", [])
        monkeypatch.setattr(CheckedCache, "extra_capacity", extra_capacity)
        monkeypatch.setattr(simulator, "PluginCache", CheckedCache)

        requests = TRACES[trace]
        trace_path = tmp_path / "trace.csv"
        trace_path.write_text("".join(
            f"{time},{obj_id},{size}\n"
            for time, (obj_id, size) in enumerate(requests, start=1)
        ))
        configs = {
            "ground": {"traces": [
                {"path": str(trace_path), "cache_size_bytes": CAPACITY},
            ]},
            "diagnostics": {
                "window_size": 100, "regret_window": 100,
                "size_thresholds": {"small": 100, "medium": 10_000},
            },
            "candidate": {"parameters": parameters},
        }
        paths = {}
        for name, config in configs.items():
            path = tmp_path / f"{name}.yaml"
            path.write_text(json.dumps(config))
            paths[f"{name}_config_path"] = path

        [result] = simulator.simulate(**paths, policy_path=policy_path)
        assert result["candidate"]["total_requests"] == len(requests)
        [cache] = CheckedCache.created
        return cache

    return run


# The candidate policy


LOW_P, HIGH_P = evaluate.LIMITS["probation_ratio"]
LOW_A, HIGH_A = evaluate.LIMITS["admission_ratio"]


@each_trace
@pytest.mark.parametrize("limits", [
    pytest.param({}, id="configured"),
    *(
        pytest.param(
            {"probation_ratio": probation, "admission_ratio": admission},
            id=f"probation={probation},admission={admission}",
        )
        for probation in (LOW_P, HIGH_P)
        for admission in (LOW_A, 0.10, HIGH_A)
    ),
])
def test_the_candidate_meets_sc3_to_sc6(replay, limits, trace):
    config = yaml.safe_load(evaluate.CANDIDATE_CONFIG.read_text("utf-8"))
    parameters = config["parameters"]
    # A later policy may no longer have these parameters.
    parameters.update({k: v for k, v in limits.items() if k in parameters})

    replay(evaluate.POLICY, parameters, trace)


# The checks themselves, with one correct policy and several broken ones


FIFO = """
class Fifo:
    def __init__(self, capacity=None):
        self.capacity = capacity

    def init_hook(self, params):
        self.capacity = params.cache_size
        return {}

    def hit_hook(self, data, req):
        pass

    def miss_hook(self, data, req):
        if req.obj_size > self.capacity:
            return
        data[req.obj_id] = True

    def eviction_hook(self, data, req):
        obj_id = next(iter(data))
        del data[obj_id]
        return obj_id

    def remove_hook(self, data, obj_id):
        data.pop(obj_id, None)

    def free_hook(self, data):
        data.clear()


def create_policy(parameters):
    return Fifo()
"""


@pytest.fixture
def fifo(tmp_path):
    """Return a function that writes the FIFO policy, with one change."""
    def write(old="", new=""):
        assert not old or FIFO.count(old) == 1
        path = tmp_path / "policy.py"
        path.write_text(FIFO.replace(old, new) if old else FIFO)
        return path

    return write


@each_trace
def test_a_correct_policy_passes_and_the_traces_are_demanding(
    replay, fifo, trace
):
    cache = replay(fifo(), {}, trace)
    assert cache.oversized_requests > 0
    assert cache.evictions_after_oversized > 0


@pytest.mark.parametrize("old, new, error, message", [
    pytest.param(
        "def create_policy(parameters):", "def create_policy(parameters)",
        SyntaxError, "expected ':'", id="SC3-cannot-be-loaded",
    ),
    pytest.param(
        "        pass", "        raise KeyError('broken hit')",
        KeyError, "broken hit", id="SC3-error-while-running",
    ),
    pytest.param(
        "        if req.obj_size > self.capacity:\n            return\n", "",
        AssertionError, "SC6", id="SC5-SC6-remembers-oversized-objects",
    ),
    pytest.param(
        "        del data[obj_id]\n", "",
        AssertionError, "SC6", id="SC6-evicts-an-object-twice",
    ),
    pytest.param(
        "return obj_id", "return 999_999",
        AssertionError, "SC6", id="SC6-evicts-an-unknown-object",
    ),
])
def test_broken_policies_are_detected(replay, fifo, old, new, error, message):
    with pytest.raises(error, match=message):
        replay(fifo(old, new), {}, "after_oversized")


# libCacheSim enforces the capacity itself, so a policy alone cannot break SC4
# or store an oversized object. A cache that is secretly larger than its stated
# capacity shows that the checks would notice.


@pytest.mark.parametrize("extra_capacity, message", [
    pytest.param(1, "SC5", id="SC5-stores-an-oversized-object"),
    pytest.param(CAPACITY // 2, "SC4", id="SC4-exceeds-the-capacity"),
])
def test_a_faulty_cache_is_detected(
    replay, fifo, monkeypatch, extra_capacity, message
):
    if message == "SC4":
        # Without oversized objects, only the total can be wrong.
        monkeypatch.setitem(TRACES, "after_oversized", new_objects(1))
    policy = fifo(
        "self.capacity = params.cache_size", "self.capacity = 10 ** 9"
    )
    with pytest.raises(AssertionError, match=message):
        replay(policy, {}, "after_oversized", extra_capacity)
