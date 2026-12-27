# Project specification

Terms are defined in `GLOSSARY.md`.

## Goal

Find out whether a language-model agent can design an online eviction policy that
lowers BMR on unseen CDN workloads, and whether it does better than a simple
parameter search.

## Non-goals

- Comparing against modern policies such as S3-FIFO or W-TinyLFU. The baselines
  are LRU and grid search.
- Replaying full, unsampled CDN traces.
- Optimising RMR or policy speed.

## Anti-goals

Any of these makes the project a failure, even if the success criteria are met:

- **Leaked data:** validation or test data, or results from them, reach the agent
  or the policy during the search.
- **Unrealistic policy:** it uses future requests or exceeds the memory limits.
- **Unfair comparison:** the agent gets more evaluations, different traces or a
  looser selection rule than grid search.
- **Moved goalposts:** the ground, tests, traces or byte capacity are changed to
  favour the policy.
- **Unsupported numbers:** a reported number is estimated by the model, or a lower
  bound or heuristic is presented as the optimum.
- **Parameter-only optimisation:** the agent never explores changes to the policy
  logic.

## Constraints

### Data

- Use public CDN traces from at least two sources, sampled by object ID hash.
- Split by workload into training, validation and test sets. The test set comes
  from a source not used in the other two.
- Byte capacity is 1% of each trace's unique bytes. Other capacities are optional
  and reported only in the final test.
- The sandbox denies the agent access to `data/validation/` and `data/test/`.
  Confirm this with a canary check before the search. Both folders stay out of
  Git during the search. Test traces may be committed after the final evaluation
  if size and licence allow.
- During the search, the policy, MCP server, evaluation script and logs use
  training data only.

### Policy

| Limit | Rule |
|---|---|
| Information | Past and current requests only |
| Probation share | 1%–50% of byte capacity |
| Admission threshold | 0.1%–100% of byte capacity |
| Metadata per cached object | At most 16 bytes, declared by the policy and reviewed by Ibraheem; object ID, size and queue links are not counted |
| Remembered evicted objects | At most the number of objects currently cached |

### Search

- The agent and grid search each get 50 evaluations on the training set. Failed
  and rejected evaluations count.
- One evaluation over all training traces takes under 30 seconds.
- Every evaluation is logged with its hypothesis, policy code, parameters and
  results.
- **Selection rule, the same for both:** after the search, score the logged
  policies on the validation set. Reject any whose BMR is more than 5 percentage
  points above LRU's on any validation trace. Also reject any that crashes on a
  validation trace or violates SC3–SC6. Check SC3–SC6 on synthetic traces too,
  because the validation traces may not contain oversized objects. Choose the
  highest mean relative BMR reduction. If several are tied, choose the earliest
  evaluation. If none passes, report that and do not relax the rule.

## Boundary

The model reasons. The ground computes.

| Who | Does | Must not |
|---|---|---|
| Agent (`cache-helper`) | Reads training results, forms hypotheses, edits the policy's logic and parameters | Estimate measurements, or change the ground, tests, traces or byte capacity |
| Ground (`src/ground/`, using libCacheSim) | Replays traces and computes every measurement, the LRU baseline and the lower bound | Choose policy changes |
| MCP server (local, sandboxed) | Gives the agent access to the ground through the evaluation script | Bypass the limits, budget or log, or let the agent choose traces |
| Ibraheem | Approves changes to the ground and tests, runs the validation and test evaluations | — |

**Lower bound.** PFOO-L is preferred, using the
[authors' published code](https://github.com/dasebe/optimalwebcaching) where
feasible. It is part of the ground, and the agent must never implement or modify
it.



## Success criteria

The final policies are evaluated once on the test set, at a byte capacity of 1%
of unique bytes. A run that stops after it has started on the test set also
counts, and a second run is refused. `mean_reduction` is the mean relative BMR
reduction versus LRU, with every trace weighted equally.

1. **SC1 — Improvement over LRU:** `mean_reduction(agent) > 0`.

2. **SC2 — Improvement over grid search:**
   `mean_reduction(agent) > mean_reduction(grid_search)`.

3. **SC3 — Executable policy:** Given valid policy parameters and a valid trace,
   the generated policy can be loaded and executed by the ground simulator
   without errors or manual corrections.

4. **SC4 — Capacity compliance:** Given any valid sequence of requests and a
   fixed byte capacity, the total size of cached objects must never exceed
   that capacity.

5. **SC5 — Oversized objects:** Given a requested object whose size exceeds
   the cache capacity, the policy must reject its admission.

6. **SC6 — Valid eviction:** Every object selected for eviction must currently
   be present in the cache.

No minimum improvement margin is required. SC1 and SC2 determine whether
the research hypothesis is supported. A negative research result is a valid
finding. SC3–SC6 are mandatory policy correctness requirements.

Report the measured improvement margin and, for each test trace, the BMR,
RMR and the share of the gap between LRU and the lower bound that was closed,
where available.

If no eligible policy is found, report this explicitly.