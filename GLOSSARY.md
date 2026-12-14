# Project Glossary

If an _Avoid_ word is listed under two terms, ask which one is meant.

**BMR (Byte Miss Ratio)**

Total missed bytes divided by total requested bytes.

_Avoid_: miss rate, miss ratio

**RMR (Request Miss Ratio)**

Number of missed requests divided by total requests.

_Avoid_: miss rate, miss ratio

**Byte capacity**

Maximum cache capacity measured in bytes.

_Avoid_: cache size, cache capacity

**Object capacity**

Maximum cache capacity measured in number of objects.

_Avoid_: cache size, cache capacity

**Absolute BMR reduction**

Baseline BMR minus candidate BMR, expressed in percentage points.

_Avoid_: improvement, BMR reduction

**Relative BMR reduction**

The BMR reduction divided by baseline BMR, expressed as a percentage. Undefined when baseline BMR is zero.

_Avoid_: improvement, BMR reduction

**Unique bytes**

Sum of the sizes of all distinct objects in a trace, counting each object once.

_Avoid_: trace size

**First-time-miss BMR**

Bytes missed on the first request for each object, divided by total requested bytes. A loose lower bound on BMR, assuming an initially empty cache.

_Avoid_: optimal BMR

**PFOO-L**

An offline calculation that gives a lower bound on the BMR any policy can reach at a given byte capacity. Used only after it passes the verification in `docs/spec.md`.

_Avoid_: optimal policy, offline optimum

**BeladySize**

An offline heuristic policy in libCacheSim that uses future requests and object sizes. Not guaranteed to be optimal.

_Avoid_: optimal policy, offline optimum

**Gap closed**

LRU BMR minus policy BMR, divided by LRU BMR minus lower-bound BMR. Always state which lower bound was used. Undefined when LRU BMR equals the lower bound.

_Avoid_: improvement

**Regret eviction**

An eviction followed by a miss on the same object within the configured number of requests (`regret_window`).

_Avoid_: bad eviction

**Training set**

Traces whose full diagnostics the agent may see during the search.

_Avoid_: sample traces

**Validation set**

Traces used to choose the final policy. Hidden from the agent until the search ends.

_Avoid_: test set, held-out traces

**Test set**

Traces from a different CDN source, used once for the final result. Never seen by the agent before then.

_Avoid_: validation set, held-out traces

**Evaluation**

One policy with one set of parameters, run on all traces in a set. Failed and rejected attempts count towards the search budget.

_Avoid_: experiment, iteration