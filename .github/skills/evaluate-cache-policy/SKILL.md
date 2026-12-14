---
name: evaluate-cache-policy
description: Evaluate a candidate cache policy against the LRU baseline using libCacheSim. Use when asked to evaluate, benchmark, or compare cache policies. Not for implementing or modifying policies.
---

# Evaluate Cache Policy

1. Read AGENTS.md and GLOSSARY.md.
2. Identify the candidate policy and its configuration.
3. Identify the request trace and cache capacity.
4. Run the LRU baseline using the engineering ground.
5. Run the candidate under identical evaluation conditions.
6. Compare the measured BMR and RMR.
7. Report the configuration, measured results, and
   absolute and relative BMR reductions.
8. Report any execution errors or limitations.

Do not modify the policy, simulator, configurations,
or tests during evaluation.

## Done when

- Both evaluations have executed successfully.
- Both policies used identical evaluation conditions.
- All reported measurements come from the engineering ground.
- The comparison is presented to the user.