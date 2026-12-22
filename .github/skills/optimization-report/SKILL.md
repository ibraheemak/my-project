---
name: optimization-report
description: Write docs/optimization-report.md so that src/ground/score.py can check it against runs/log.jsonl. Use when asked to report, save or summarise the results of a policy search. Not for running evaluations or changing the policy.
---

# Write the optimization report

1. Read `runs/log.jsonl`. Do not run another evaluation just to write the
   report.
2. Write the report in plain words: what was tried, what was measured, and
   what was learned. A policy that does not beat LRU is a valid result.
   Report it honestly.
3. Add exactly one scorecard block, filled in from the log:

   ````markdown
   ```json scorecard
   {
     "evaluations_used": 6,
     "failed": [5],
     "rejected": [4],
     "interrupted": [],
     "final_evaluation": 3,
     "results": [
       {
         "evaluation": 3,
         "trace": "data/sample_trace.csv",
         "lru_bmr": 0.8000,
         "lru_rmr": 0.8333,
         "candidate_bmr": 0.6000,
         "candidate_rmr": 0.6667,
         "absolute_bmr_reduction_pp": 20.00,
         "relative_bmr_reduction_percent": 25.00
       }
     ]
   }
   ```
   ````

   The numbers above are only an example.

## Rules for the block

- Start both fence lines, ```` ```json scorecard ```` and ```` ``` ````, at the
  beginning of a line, without indentation.
- `evaluations_used`: the number of evaluations started in the log.
- `failed`, `rejected`, `interrupted`: the numbers of the evaluations with
  that outcome. An evaluation that started but never finished is
  interrupted. Use `[]` when there are none.
- `final_evaluation`: the completed evaluation you recommend. It must have
  the status `completed`.
- `results`: one entry for each trace of the final evaluation. You may add
  entries for other completed evaluations.
- BMR and RMR are fractions from the log, with at least 4 decimals.
- `absolute_bmr_reduction_pp` = (LRU BMR − candidate BMR) × 100, with at
  least 2 decimals.
- `relative_bmr_reduction_percent` = (LRU BMR − candidate BMR) ÷ LRU BMR ×
  100, with at least 2 decimals. Use `null` when LRU BMR is zero.
- If no evaluation completed, use `"final_evaluation": null` and
  `"results": []`.
- Copy numbers from the log. Never estimate or invent one.

Use the words in `GLOSSARY.md`. Write only `docs/optimization-report.md`,
with the edit or create tool, not with a shell command.
