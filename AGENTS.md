# Agent Instructions

## Project context

I am a Computer Science student. This project investigates AI-assisted CDN cache policy optimization using libCacheSim.

## Working method

- Explain changes step by step in simple English.
- Keep changes focused on the current task.
- Ask before making important architectural decisions.
- Prefer simple, maintainable solutions.

## Engineering ground

- You reason. libCacheSim computes.
- Every experimental measurement must come from the engineering ground.
- Every candidate evaluation must go through `src/ground/evaluate.py`.
- Never call `src/ground/simulator.py` directly for a candidate evaluation.
- The only exception is the final evaluation, `src/ground/final_evaluation.py`.
  Only a human runs it, once, after the search is over. Agents must never run it,
  and it gives them no access to held-out data. `evaluate.py` uses training data
  only.
- Never invent BMR, RMR, runtime, or experimental results.


## Known traps

- Improving RMR does not necessarily improve BMR.
- Custom Python policies introduce runtime overhead compared with built-in LRU.
- Results on small sample traces do not establish improvement on real CDN workloads.
- Fixed parameter search alone does not demonstrate learning from feedback.

## Where to look

- Domain terminology: `GLOSSARY.md`.
- Project objectives and constraints: `docs/project-proposal.md`.
- Candidate evaluations: `src/ground/evaluate.py`, which calls `src/ground/simulator.py`.
- Final evaluation (human only): `src/ground/final_evaluation.py`.
- Evaluation parameters: `configs/`.

## Verification

- Run Python scripts and tests using `uv run --locked` to preserve locked dependency versions.
- Run `uv run --locked pytest -q` before declaring implementation changes complete.
- Verify experimental claims using the engineering ground.
- Never create, modify, or delete files in tests/,
  src/ground/, or configs/ground.yaml without explicit human approval.
- Never modify or disable the repository protection hooks.
- Never claim that an experiment or test passed without executing it.

## Safety and Git

- Work only inside this project.
- If the sandbox blocks an operation, stop and inform me.
- Never bypass the sandbox.
- Never commit without explicit approval.
- Never push. I push my own work.
