# Datum

[![Datum · Did the right files arrive? Was the answer right?](docs/00-cover.svg)](https://datum-handoff-lab.huafeihua560.chatgpt.site/)

[Explore the 128 recorded runs](https://datum-handoff-lab.huafeihua560.chatgpt.site/) · [Check the study design](evidence/panel-design.json) · [Reproduce the results](#reproduce-without-an-account)

An engineering agent with separate passes for construction and inspection. It checks the proposed specification against observed evidence, stages the files and reads back the bytes it delivers. **Research snapshot.** Every task and score shown here comes from local exercises we authored. We have no official PLE task results, evaluator artifacts or container qualification to report.

## One grading decision hides a sixteen-task gap

Both revised agents would get **24 of 32** if file contents did not matter. Restore the missing check, and one has **23** complete handoffs and the other **7**. This is a replay of recorded predicates on the same runs. Required paths, direct replies, reference reads, intact inputs and clean termination stay mandatory.

Try [task 17](https://datum-handoff-lab.huafeihua560.chatgpt.site/#model=granite&task=invoice&check=on). Seven rolls cost $1.90 each. The receiver needs an integer cent amount in JSON and two decimal places in a separate text file. Both paths arrive under the revised agent. Only the Qwen run satisfies the content checks. Turn off **Check file contents**, then select **Find a changed grade** to follow the difference.

![Matched outcomes by problem and model](docs/03-local-errors.svg)

Each of 32 new tasks in known categories was run on both versions with both local models. We fixed the [cases and procedure](https://github.com/Aura417786/datum-ple/blob/b49e48e33b361d3a055fbc5be2c2b60d7f6e6587/evidence/panel-design.json) before the first paired run. The [earlier code](https://github.com/Aura417786/datum-ple/tree/6471eba48740987945c3f86bf57792d3b1b2c388) uses the short routes. The revision adds typed source limits, changes arithmetic and reply handling, and allows a named missing sibling to join a previously checked file under strict conditions. This is a comparison of whole systems.

| Model, Q4_K_M | Reply | Single file | Several files | References | Total | Gained / lost | Uncached input | Output | Seconds |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| Qwen3.5 4B, earlier | 2 | 7 | 0 | 8 | 17 | — | 238,945 | 38,517 | 589.4 |
| Qwen3.5 4B, revised | 2 | 6 | 7 | 8 | 23 | 8 / 2 | 183,923 | 34,162 | 521.5 |
| Granite 4.0 Micro, earlier | 1 | 1 | 0 | 2 | 4 | — | 128,878 | 12,031 | 177.3 |
| Granite 4.0 Micro, revised | 1 | 2 | 1 | 3 | 7 | 3 / 0 | 121,773 | 5,507 | 103.5 |

The panel used real native tool calls and streaming with the kit's frame parser against a simulated file system. The simulator handles delivery but never executes model-written scripts. Tasks in each category were equally weighted. We reversed the order of versions across models. One run per cell gives little precision. The descriptive two-sided paired sign probabilities are 0.1094 and 0.25, respectively. [Derived results](evidence/panel-results.json) identify all changed cases, costs and failure checks. Ledgers preserve the outcomes of checks, without raw generated file contents. To audit fresh deliveries independently, rerun inference.

Consider the nine cases per model whose earlier first failure was a wrong set of paths. Qwen converted seven into passes. Granite fixed the paths in all nine, but eight then failed a file content check. Several apparent new content failures were masked before. Qwen also regressed on a discount and a cancelled label. Numeric replies remain weak in both models. These tasks and models are a long way from an engineering benchmark deployment.

![Measured tokens and paired passes](docs/02-local-cost.svg)

## The handoff protocol

![Observation, specification, construction and readback with review](docs/01-architecture.svg)

A smaller model can deliver a file directly, or use a sequence of checks for a larger plan. A review starts with the original request and the proposed handoff in a fresh transcript. It can read, check and report defects. A bounded repair pass can attempt corrections. A successful readback alone says nothing about whether an encoded limit is the right one.

## A failure worth reproducing

Suppose the cheapest feasible pair has been suggested. A separate call to the same model reads the original dimensions, translates them into constraints and rejects the pair. Should we trust it? On these examples even a perfectly implemented comparison can enforce the wrong physical limit. A pass records consistency with the translated specification. An unanswered case still counts as a failure.

64 invented briefs span four purchasing problems. Each of 32 instances appears in two equivalent unit systems. A deterministic oracle over integer quantities and a separate Decimal validator agreed on all 2,880 pair tests under the reference translation. The model never sees this oracle in its prompt.

| Local model | Last review valid | Filter valid | Unsafe before → after | Withheld after | Search with model constraints, valid / unsafe |
|:--|--:|--:|--:|--:|--:|
| Qwen3.5-4B Q4_K_M | 15 | 4 | 49 → 8 | 52 | 30 / 15 |
| Granite 4.0 Micro Q4_K_M | 10 | 9 | 54 → 11 | 44 | 36 / 24 |

The filter tested the same proposals. Its primary effect on valid deliveries was −11/64 for Qwen and −1/64 for Granite. Searching beyond the proposals helped but still let infeasible pairs through. The filtered rows include many abstentions. Here “unsafe” means a published pair violates a synthetic requirement. No physical equipment was tested.

The component experiment and complete harness probes answer different questions. The latter allow native model-selected tools against a non-executing file twin. On the baseline, Qwen passed 4 of 6 and Granite 0 of 6. On the same six after the change the totals are [4](evidence/qwen-short-smoke.json) and [1](evidence/granite-short-smoke.json). See the file checks, frame counts and failures in [the Qwen ledger](evidence/qwen-smoke.json) and [the Granite ledger](evidence/granite-smoke.json). These models differ substantially from the target model in submission.yaml.

## Can the checker avoid transcribing numbers?

When one file field has an explicit dimensional limit, a planner can request candidate clauses from an observed source, inspect the controlling edition, then bind the receipt to that field. The receipt fixes the number, unit, comparator and aggregation. “Each” with an upper bound uses the maximum. A lower bound uses the minimum. “Total” uses the sum. Field choice and scope still need judgment. [The parser](bounds.py) intentionally declines conditional, ambiguous or unsupported sentences. It does not establish whether a requirement is controlling.

We developed this grammar **after** inspecting the shopping results. [Replay](evidence/bound-replay.json) fixes the earlier four proposals, the field mapping convention and USD objective. In this restricted setting the extracted checks agree with the independent arithmetic on all 2,880 pairs. With unchanged proposals, 15 Qwen and 12 Granite orders are accepted, all feasible. The remaining 49 and 52 are withheld. Searching all 45 pairs against the same rules reaches all 64 optima because these briefs use regular templates, the file mappings are known and the search is tiny. This is a diagnostic upper control. It is poor evidence for interpreting a drawing, resolving a subtle revision, or autonomously defining a search problem.

We also changed integer reply routing, literal units, and the text package interface. On the **reused** 16 development probes Qwen reached [13](evidence/qwen-recheck-transfer.json) and Granite [6](evidence/granite-recheck-transfer.json). Three Qwen packages lost a second requested file. The first call had already frozen the target list. On the initial six Qwen passed [4](evidence/qwen-recheck-smoke.json) and Granite [2](evidence/granite-recheck-smoke.json), including a new Qwen failure on the drawing. These are development observations, with no claim of improvement on unseen work.

A [second panel](evidence/panel-design.json) specifies 32 new exercises in related categories before their first paired run. Source and file fixtures are in [lab/specimens.py](lab/specimens.py). The original 16-probe report below is unchanged.

## What did fewer tool calls buy?

The initial six exercises informed changes to the prompts and tools. We next compared the two complete revisions on [16 additional probes](lab/transfer.py). They cover exact numeric replies, literal file writes, structured single files and packages. We fixed the [design](evidence/transfer-design.json) before the first inference on those new cases. We reversed the order of revisions between models. The solver never receives expected answers or validation code. A run must produce a clean done frame and the right answer or files. A tool error gets no special exemption.

| Model and revision | Number | Literal | Structured | Package | Total | Output tokens | Input less cache | Seconds |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|
| Qwen, baseline | 1 | 3 | 4 | 2 | 10 | 18,566 | 91,475 | 280 |
| Qwen, short | 0 | 4 | 4 | 1 | 9 | 11,700 | 96,030 | 199 |
| Granite, baseline | 0 | 0 | 0 | 0 | 0 | 5,737 | 51,231 | 87 |
| Granite, short | 0 | 4 | 2 | 0 | 6 | 3,436 | 52,808 | 61 |

The intervention recovered all literal writes. It also increased uncached input on both models. Qwen lost a numeric answer and one package while gaining a file. Granite gained six cases with no losses. Do not read this as a causal estimate for either tool in isolation. The revision includes changes to instructions, tool interfaces and ordering. One local run per cell gives little precision. The [paired ledger](evidence/transfer-summary.json) reports every gain and loss. Wall time includes loopback inference, excludes model loading, and depends on machine load.

## Reproduce without an account

Use an isolated Python environment. The target is CPython 3.12 on Linux. Local experiments also ran on Windows with CPython 3.13.

~~~sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -q
python -m lab.report
python -m lab.conclusions --bound .
python -m lab.explorer ../handoff-lab.html
python -m lab.bound_replay
python -m lab.analyze evidence/qwen-run.json --verify evidence/qwen-results.json
python -m lab.analyze evidence/granite-run.json --verify evidence/granite-results.json
~~~

The two analysis commands recompute the analyses from the original 768 recorded responses. They do not call a model. [Design](evidence/design.json) pins the sources, seeds, model revisions, experimental arms and comparisons. Eight separate pilot briefs were used for format checks and excluded. Re-running inference can differ with kernels and sampling. For a new run use the local llama.cpp build and matching weights recorded in the design.

~~~sh
python -m lab.offline both --model qwen --llama /path/to/llama-server --weights /path/to/qwen.gguf --out ../new-qwen --kit ../ple
~~~

The harness itself uses [taskbridge.py](taskbridge.py) from the official kit. Only run the harness against an isolated evaluation task and authorized model proxy. The synthetic lab never runs model-supplied programs on the host.

For a new transfer run, check out the baseline into ../baseline and run the following from the short-route revision. Repeat with the second model and its matching weight file.

~~~sh
python -m lab.repeat --model qwen --llama /path/to/llama-server --weights /path/to/qwen.gguf --baseline ../baseline --kit ../ple --out ../transfer
python -m lab.report --baseline ../baseline --short .
~~~

The second command verifies the tracked evidence and measured source hashes. Replays compare the recorded validation outcomes and fingerprints. Reproduce the local inference to test file and reply behavior independently.

For the second panel use the exact short revision linked above and this measured revision. The explorer command writes a self-contained HTML file to a new path. It checks the observed grades against the saved results before rendering. Additional CLI examples use a local executable and the revision-pinned weights.

~~~sh
python -m lab.conclusions --short ../short --bound .
python -m lab.panel run --short ../short --model qwen --llama /path/to/llama-server --weights /path/to/qwen.gguf --kit ../ple --out ../fresh-panel
python -m lab.panel run --short ../short --model granite --llama /path/to/llama-server --weights /path/to/granite.gguf --kit ../ple --out ../fresh-panel
~~~

The loopback protocol uses [the official kit](https://github.com/google-research/ple/tree/5cf736f8b6e6f28eea71cae52de0c3bedaa88fa2). Use its pinned revision. A model replay can vary. Preserve fresh ledgers separately from the published ones.

## Where to look

- [harness.py](harness.py) owns context and token budgets. Review starts with a fresh transcript.
- [controls.py](controls.py) exposes bounded tools. [documents.py](documents.py) and [render.py](render.py) support visual checks.
- [verify.py](verify.py) binds declared checks to observed quotes. [measure.py](measure.py) normalizes supported units.
- [delivery.py](delivery.py) reads candidate bytes, stages a package and validates the destination. [transact.py](transact.py) operates on the task side. Replacement is atomic per file. Readers can observe intermediate states across files.
- [lab/](lab) contains original exercises, protocol tests and replay logic. The runtime does not rely on the lab.

Software under [Apache 2.0](LICENSE). Original documentation under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [NOTICE](NOTICE). Developed with OpenAI Codex.
