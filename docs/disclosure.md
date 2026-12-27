# AI-usage disclosure

This file is the running record of how you used AI tools in this project: what you
delegated to them, and where your own judgement stepped in. Add **one line at the end
of every exercise session**, commit it, and keep the file to the end of the course.

Each line says three things:

1. the week;
2. what you used an AI tool for (which tool and model, and what it did);
3. how you checked the result, and what you kept, changed or rejected.

If you used no AI tool in a session, say so in the line.

The format, with an example (copy the shape, not the words):

```text
- WNN · <tool and model> · Used for: <what it did> · Checked by: <how you checked it; what you changed or rejected>
- W02 · none · Used for: nothing; I made the changes myself · Checked by: reading the files on GitHub after the merge
```

## My log
- W04 · GitHub Copilot CLI (Copilot Fusion)· Used for: creating AGENTS.md, configuring the sandbox, and understanding agent safety boundaries · Checked by: reviewing the effective sandbox policy, performing the canary and hostile-file exercises, and disabling sandbox bypass.

- W05 · GitHub Copilot CLI (Copilot Fusion)· Used for: developing the context pack, custom agent, rules skill, glossary, evaluation skill, startup script, and protection hooks · Checked by: reviewing the generated files, testing the hooks, checking the sandbox policy, and verifying the repository structure. I decided to protect the engineering ground and tests using two independent hooks.

- W05 ·GitHub Copilot CLI (Copilot Fusion)· Used for: evaluating the candidate policy against LRU and performing the deletion test · Checked by: confirming evaluation skill invocation in the original run, comparing reported measurements before and after deletion, verifying the BMR reduction calculations, and inspecting Git status.

- W05 ·none · Used for: nothing; I made the changes myself · Checked by: manually executing grep, cat, and wc commands.

- W06 · Claude Code (Claude Opus 5.5) · Used for: interviewing me about the project one question at a time, writing docs/spec.md from my answers, adding the new terms to GLOSSARY.md. · Checked by: deciding each design question myself and reviewing the spec over several rounds. I rejected some recommendations (for example, I chose PFOO-L as the lower bound, a 5-percentage-point regression limit and a single agent run), required that the agent never implement or modify PFOO-L, added parameter-only optimisation as an anti-goal.

- W06 · Claude Code (Claude Opus 5.5) · Used for: develop the evaluation wrapper, protection hooks, autonomous loop launcher, scorecard and reporting skill. I tested the autonomous loop using GitHub Copilot CLI on a sample trace, verified the logged measurements, obtained a score of 8/8, and ran grid search for comparison.


- W07 · Claude Code (Claude Opus 5.6) · Used for: design tests from the specification, verify them through mutation testing, implement the final evaluation using TDD, and configure CI to run the full test suite.
