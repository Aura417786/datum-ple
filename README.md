# Datum · inspect the file, question the specification

An engineering agent with an independent review pass, a source-aware constraint checker and a read-back test for the actual files it hands off.

**Research snapshot.** These are original tabletop experiments and loopback tests, without the official PLE data, evaluator jobs or dev scores. The [PLE submission kit](https://github.com/google-research/ple) is separate. This revision adds short routes for one file or one calculation. The measured [baseline](https://github.com/Aura417786/datum-ple/tree/fe4a71a1b517e9314d3943aa984ae1bad74d0859) remains available.

## A failure worth reproducing

Suppose the cheapest feasible pair has been suggested. A separate call to the same model reads the original dimensions, translates them into constraints and rejects the pair. Should we trust it? On these examples even a perfectly implemented comparison can enforce the wrong physical limit. A pass records consistency with the translated specification. An unanswered case still counts as a failure.

64 invented briefs span four purchasing problems. Each of 32 instances appears in two equivalent unit systems. A deterministic oracle over integer quantities and a separate Decimal validator agreed on all 2,880 pair tests under the reference translation. The model never sees this oracle in its prompt.

| Local model | Last review valid | Filter valid | Unsafe before → after | Withheld after | Search with model constraints, valid / unsafe |
|:--|--:|--:|--:|--:|--:|
| Qwen3.5-4B Q4_K_M | 15 | 4 | 49 → 8 | 52 | 30 / 15 |
| Granite 4.0 Micro Q4_K_M | 10 | 9 | 54 → 11 | 44 | 36 / 24 |

The filter tested the same proposals. Its primary effect on valid deliveries was −11/64 for Qwen and −1/64 for Granite. Searching beyond the proposals helped but still let infeasible pairs through. The filtered rows include many abstentions. Here “unsafe” means a published pair violates a synthetic requirement. No physical equipment was tested.

The component experiment and complete harness probes answer different questions. The latter allow native model-selected tools against a non-executing file twin. On the baseline, Qwen passed 4 of 6 and Granite 0 of 6. On the same six after the change the totals are [4](evidence/qwen-short-smoke.json) and [1](evidence/granite-short-smoke.json). See the file checks, frame counts and failures in [the Qwen ledger](evidence/qwen-smoke.json) and [the Granite ledger](evidence/granite-smoke.json). These models differ substantially from the target model in submission.yaml.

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
python -m lab.analyze evidence/qwen-run.json --verify evidence/qwen-results.json
python -m lab.analyze evidence/granite-run.json --verify evidence/granite-results.json
~~~

The two verification commands recompute the analyses from the original 768 recorded responses. They do not call a model. [Design](evidence/design.json) pins the sources, seeds, model revisions, experimental arms and comparisons. Eight separate pilot briefs were used for format checks and excluded. Re-running inference can differ with kernels and sampling. For a new run use the local llama.cpp build and matching weights recorded in the design.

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

## Where to look

- [harness.py](harness.py) owns context and token budgets. Review starts with a fresh transcript.
- [controls.py](controls.py) exposes bounded tools. [documents.py](documents.py) and [render.py](render.py) support visual checks.
- [verify.py](verify.py) binds declared checks to observed quotes. [measure.py](measure.py) normalizes supported units.
- [delivery.py](delivery.py) reads candidate bytes, stages a package and validates the destination. [transact.py](transact.py) operates on the task side. Replacement is atomic per file. Readers can observe intermediate states across files.
- [lab/](lab) contains original exercises, protocol tests and replay logic. The runtime does not rely on the lab.

Software under [Apache 2.0](LICENSE). Original documentation under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See [NOTICE](NOTICE). Developed with OpenAI Codex.
