# Project proposal
Degree level: Bachelor’s

## 1. The problem and goal

(Explain the problem you want to solve and why it matters. Describe what you
want to improve, how you will measure improvement, and which limits or
requirements must be respected. A short example can help someone outside your
field understand the problem.)

**The problem and goal in my project:**

Content delivery networks (CDNs) serve images, videos and files to users from
cache servers placed close to them. When a requested object is in the cache, it
is served immediately; when it is not (a **miss**), the cache server must fetch
it from the distant origin server. Every missed byte costs bandwidth that the
operator pays for, and adds load on the origin. When the cache is full and a new
object arrives, the **eviction policy** decides which objects to remove. Objects
range from a few kilobytes to many megabytes, so the policy must weigh how
popular an object is against how much space it takes and how costly it is to
fetch again.

Goal: design an eviction policy for a CDN cache that minimises the
byte miss ratio.

- **Measure:** byte miss ratio(the fraction of requested bytes that had to be fetched from the origin server). on held-out test traces that the agent never sees, reported
  as the reduction compared with LRU and as the fraction of the gap between LRU
  and an offline optimal bound that is closed. The cache size is fixed and small (e.g. 1% of each trace's total unique bytes), a small cache where eviction decisions matter most, and expressed as a percentage so that difficulty is comparable across traces.
- **Requirements on the result:**

  - The policy must be online: it decides using only past requests.
  - Average processing time per request must stay within 2× that of LRU, so the policy stays practical.


*Example:* a CDN cache holds popular videos. A web then requests
thousands of old videos, each only once. Under LRU, these one-time requests push
the popular videos out of the cache, so the next requests for them go back to
the origin and many gigabytes are fetched again. A policy that recognises
one-time requests and does not let them displace popular large objects avoids
this.

## 2. The simulator

(Describe a program or model that could simulate your system and calculate what
happens under different conditions. Explain what inputs it takes and what
results it produces. State whether it can run on your computer and accept inputs
in a text file, such as JSON or YAML. If you have not chosen a simulator yet,
name an option you want to explore and explain what you need to check.)

**The simulator in my project:**

**libCacheSim** (`pip install libcachesim`), an open-source ,
high-performance cache simulator with a Python API, wrapped in a small boundary
function that I write and test. 

- **Input:** libCacheSim itself is called from Python and reads trace files in its own formats (CSV, plain text or binary trace formats). On top of it, my wrapper reads one experiment config file in YAML: cache size, the list of trace files, and the policy to test (a Python file with a fixed set of hooks: initialise, on hit, on miss / insert, choose the object to evict, on remove). So the whole run is driven by text files and runs on my computer. 
- **Output (JSON):** byte miss ratio per trace;
   missed bytes split into first-time requests (unavoidable) and repeat requests(avoidable);
   missed bytes by object size range;
   byte miss ratio per window of requests (e.g. every 100,000 requests ,to show when the policy struggles);
   and sample "regret" evictions where the policy evicted an object that was
  requested again soon.


## 3. The agent's role

(Explain what the language-model-based agent will decide or change, and how it
will use the simulator's results to choose its next action. If known, list the
variables it may change and their allowed ranges. Explain what you expect the
language model to contribute: could a simple program that tries different
options and picks the best result achieve the same goal? Include one question
you still need to answer.)

**The agent in my project:**

- **What it changes:** the policy's code, inside the fixed hooks, plus the
  numeric parameters inside the policy. Allowed ranges:

  | Variable | Allowed range |
  |---|---|
  | Extra metadata per cached object | ≤ 16 bytes |
  | Share of the cache for newly inserted objects ("probation" area) | 1%–50% |
  | Size above which an object is not admitted (fraction of cache size) | 0.1%–100% |
 

  The trace, the cache size and the simulator itself are fixed; the agent cannot
  change them.

- **How it uses results:** after each run it reads which traces, time periods
  and object sizes account for the most missed bytes, and the regret evictions.
  It forms a hypothesis about the workload (e.g. "a crawler requests large
  videos once and they push out popular ones", or "a few large, popular files
  account for most of the bytes, so they should be protected"), edits the policy
  to handle it, and checks that the other traces did not get worse.



- **Why not a simple program:** the search space is programs, not a few numbers,
  so it cannot be enumerated. Tuning the parameters of an existing policy  with a grid or random search over the ranges above is a
  fair "delete the model" baseline. I expect the model to contribute new policy
  logic aimed at the workload patterns it diagnoses, which parameter search
  cannot produce.

**Open question:** will policies the agent designs on the training traces
generalise to unseen CDN workloads and other cache sizes?

## Explain your project to someone outside your field

(Now describe your whole project again, as if you were explaining it to someone
from another field who has no background in your topic. For example, if you
study chemical engineering, imagine explaining it to a physicist; if you study
aeronautical engineering, imagine explaining it to someone in medicine; if you
study data science, imagine explaining it to a materials engineer. In one or two
short paragraphs, connect all three parts: the problem you want to solve, how
the simulator helps you test ideas, and what the agent will decide or change.
Use everyday language, explain any technical terms you need, and avoid
unexplained abbreviations. Do not simply copy your answers above.)

**My project in simple words:**

When you watch a video online, it usually comes from a storage server near you,
not from the company's main server far away. Think of a local shop that keeps
popular products on its shelves and orders everything else from a distant
factory, paying shipping by weight. The shelves are limited, so when a new
product arrives, something must go. If the shop removes a heavy product that
customers ask for again tomorrow, it pays to ship that heavy product all over
again. Products come in very different weights, so the shop must decide what is
worth keeping: something light and popular, or something heavy that would be
expensive to ship again. My goal is to find a rule that keeps the total shipping
weight as low as possible.

To test rules fairly, I use a simulator: a program that replays real recordings
of requests to such storage servers, applies a rule, and adds up exactly how
much data had to be fetched from the main server. It always gives the same
answer for the same rule, so its numbers can be trusted. An AI assistant acts as
the designer: it looks at when and why data had to be fetched again ,rewrites the rule, and runs the simulator again. 
