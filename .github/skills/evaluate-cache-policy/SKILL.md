---
name: evaluate-cache-policy
description: Evaluate a candidate cache policy against the LRU baseline using libCacheSim. Use when asked to evaluate, benchmark, or compare cache policies. Not for implementing or modifying policies.
---

# Evaluate Cache Policy

1. Read AGENTS.md and GLOSSARY.md.
2. Identify the candidate policy and its configuration.
3. Identify the request trace and cache capacity.
4. State the hypothesis this evaluation tests.
5. Run the evaluation. It measures the LRU baseline and the
   candidate under identical conditions:

   ```sh
   uv run --locked python src/ground/evaluate.py --hypothesis "..."
   ```

6. Compare the measured BMR and RMR.
7. Report the configuration, measured results, and
   absolute and relative BMR reductions.
8. Report any execution errors or limitations.

## Rules

- Before changing the policy or its configuration, evaluate the unchanged
  starting policy. This first evaluation is the reference for every later
  change.
- Run every candidate evaluation through this command. Never call
  `src/ground/simulator.py` directly.
- Each run uses one of 50 evaluations, even if it is rejected or fails.
  `evaluations_remaining` in the output shows how many are left.
- If the status is `refused`, stop evaluating and report it.
- Write the hypothesis in plain words, without `>`, `$` or backticks.
  The protection hooks may block the command otherwise.
- The command writes its own records in `runs/`. Read them, but never
  edit them.

Do not modify the policy, simulator, configurations,
or tests during evaluation.

## Done when

- The evaluation has the status `completed`, or its error is reported.
- Both policies used identical evaluation conditions.
- All reported measurements come from the engineering ground.
- The comparison is presented to the user.