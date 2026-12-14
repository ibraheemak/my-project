# Context Engineering — Deletion Test

## Objective

Determine whether an evaluation-specific instruction in `AGENTS.md` is redundant when the same instruction exists in the evaluation skill.

## Removed instruction

"Compare candidate policies against LRU under identical evaluation conditions."

## Method

Run the same evaluation task in two independent agent sessions, with and without the selected instruction in `AGENTS.md`. Keep all other instructions, policies, configurations, and trace data unchanged.

## Results

| Metric | Before deletion | After deletion |
|---|---:|---:|
| LRU BMR | 80% | 80% |
| LRU RMR | 83.33% | 83.33% |
| Candidate BMR | 60% | 60% |
| Candidate RMR | 66.67% | 66.67% |
| Absolute BMR reduction | 20 pp | 20 pp |
| Relative BMR reduction | 25% | 25% |

Both evaluations reported identical configurations and measurements.

## Conclusion

Removing the instruction produced no observable degradation in the tested evaluation task. The instruction appears redundant because the evaluation skill already specifies identical evaluation conditions.
