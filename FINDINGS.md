# Findings

Dated measurements from real Strix Halo machines. **Append-only**: entries are
never edited to match later results, because a measurement does not become
wrong — it becomes irrelevant. When a newer entry supersedes an older one, say
so in the newer entry and leave the old one standing.

The facts snapshot in `SKILL.md` is a summary that gets overwritten. This file
is the evidence it summarises. See [CONTRIBUTING.md](CONTRIBUTING.md) for what
an entry needs.

---

## 2026-12-18 — a 95B MoE: bytes per token explain the decode gap; a gfx1151-specific engine

**Machine.** AMD Strix Halo (gfx1151, Ryzen AI Max+ 395), 128 GB unified memory, Fedora 43, kernel
`7.2.14-100.fc43.x86_64`, `linux-firmware-20261019-1.fc43`. Boot: `amd_iommu=off amdgpu.gttsize=126976
ttm.pages_limit=32505856 amdgpu.no_system_mem_limit=1 amdgpu.cwsr_enable=0`. GPU power level `auto`.

**Model.** NemoChonk-Nano-95B-A7B-Preview: 95B MoE, 10 of 512 routed experts per token, linear-attention
and sparse-attention layers, an MTP head, 262k vocabulary, 262k context.

**Method.** Type 3 (live serving), one private server per arm, nothing else on the GPU (the wrapper
refuses to start otherwise and stops its own server if another workload appears).
- Prefill: real source files as prompts at about 2k, 8k and 24k tokens, prompt cache off.
- Decode: a real coding task, 1,024 tokens generated, temperature 0, reasoning effort `high`.
- 3 reps per point; figures are server-reported rates, median, with the spread across reps.
- Depth: one prompt at 8.5k, 64k, 132k and 214k tokens with three planted codes to recall.
- Parallel depth: N such prompts at once, different text and codes per request.

### What the files cost per token

`scripts/gguf-bytes-per-token.py` (headers only):

| File | Always-on layers | Output head | Routed experts (10/512) | GB per token |
|---|---|---|---|---|
| Vendor GGUF, "MXFP4" | BF16, 7.03 | BF16, 1.61 | MXFP4, 0.97 | **9.61** |
| Unsloth UD-Q4_K_XL | Q8_0, 3.74 | Q8_0, 0.86 | MXFP4, 0.94 | **5.53** |
| Community Q4_K_M (needs a llama.cpp fork) | Q4_K–Q8_0, 2.31 | Q6_K, 0.66 | Q4_K/Q6_K, 1.09 | **4.05** |

Always-on includes 0.19 GB of F32 router weights in every file.

The vendor file is 59.9 GB, of which the experts are 49.6 GB. Those experts cost 0.97 GB per token. The
8.4 GB of BF16 tensors cost 8.4 GB per token: 88% of the traffic from 14% of the file.

### Upstream llama.cpp `414ec44`, ROCm 10.0 toolbox

`-c 65536 -np 2 -ub 2048 -b 2048 --load-mode none -ngl 999`, f16 KV.

| File, arm | Prefill 2k / 8k / 24k (t/s) | Decode, 1 stream | Decode, 2 streams (aggregate) |
|---|---|---|---|
| Vendor, `-fa on` | 715 ±8% / 690 ±1% / 642 ±0% | 19.1 ±0.5% | 34.6 ±0.5% |
| Vendor, `-fa off` | 761 ±13% / 715 ±1% / 614 ±3% | 19.1 ±0.1% | 34.3 ±0.3% |
| Vendor, `-fa on` + MTP, `--spec-draft-n-max 3` | 721 ±9% / 723 ±2% / 669 ±1% | 20.5 ±5.5% | 25.5 ±6.3% |
| Unsloth UD-Q4_K_XL, `-fa on` | 802 ±4% / 774 ±1% / 722 ±0% | **31.0** ±0.0% | **53.1** ±0.2% |

The depth figures below are the vendor file.

Depth, one slot of 262,144: 684 / 593 / 474 / 373 t/s prefill and 18.8 / 17.6 / 16.7 / 15.8 t/s decode at
8.5k / 64k / 132k / 214k tokens. Recall 3/3 at every depth. The 214k prompt took 573 s to prefill. Decode
at depth comes from short answers (25–390 tokens), here and below.

**Reading.**
- 19.1 t/s × 9.61 GB = **184 GB/s**. The engine is already at its bandwidth; no flag will move decode on
  this file.
- **The prediction held.** From that calibration the Unsloth file (5.53 GB per token) should decode at
  33 t/s. It measured 31.0, which is 171 GB/s: 7% under. Same engine, same flags, same experts; +62%
  decode and +12% prefill from the always-on tensors going from 16 to 8 bits.
- `-fa on` against `-fa off` on this architecture: no decode difference (19.1 vs 19.1), prefill within
  spread at 2k, +4% for `off` at 8k and +5% for `on` at 24k. Not a lever here. The snapshot's "`-fa 1` is
  non-negotiable" stays `[assumed]`: this is one architecture whose attention is mostly not standard.
- MTP at 48% acceptance: +7% on one stream, which is just above its own 5.5% spread, and **−26% aggregate
  on two streams**. Draft steps score the full BF16 head, and this architecture is not on llama.cpp's
  cheap-rollback list, so a partly accepted draft is restored and replayed (source reading, not profiled).
- The community Q4_K_M file on its fork decoded 34.6 t/s: 4.05 GB × 34.6 = 140 GB/s. That pair differs
  from the rows above in both engine and file, so it says nothing about either alone.

### Crucible `2a55c7f` (v0.46.6), default (repacked) precision

Built from the audited commit, run in a container with no network (see
`references/performance-accounting.md`, section 7). It loads the vendor's original weights and repacks
most always-on tensors to 4–6 bits at load; MTP is on by default. **This is not the same precision as the
table above.** A first quality result is further down; it has no original-precision reference yet.

| Configuration | Prefill 2k / 8k / 24k (t/s) | Decode, 1 stream | 2 streams (agg.) | 4 streams (agg.) |
|---|---|---|---|---|
| 1 slot × 262,144, MTP on (default) | 1,386 ±8% / 1,804 ±9% / 1,941 ±0% | 71.3 ±15% | n/a | n/a |
| 1 slot × 262,144, `--mtp-window 0` | 1,739 ±1% / 2,056 ±1% / 2,138 ±1% | 55.2 ±0.0% | n/a | n/a |
| 4 slots × 262,144, MTP on | 1,202 ±2% / 1,309 ±7% / 1,289 ±1% | 69.0 ±20% | 101.0 ±1.6% | 141.9 ±0.2% |

Depth, one slot, MTP on: 1,632 / 1,230 / 921 / 875 t/s prefill at 8.5k / 64k / 132k / 214k tokens, recall
3/3 at every depth; the 214k prompt took 244 s. MTP off: 2,221 and 1,593 t/s at 8.5k and 64k.

Four parallel 64k prompts (4 slots): all four recalled 3/3; 262k tokens prefilled in 263 s, aggregate
999 t/s. Prefill is served one request at a time, so the last request waited 263 s for its first token,
and requests that had finished prefill decoded at 9–10 t/s while others were still prefilling.

Four parallel 213k prompts (4 slots): all four recalled 3/3; 852k tokens prefilled in 1,257 s, aggregate
678 t/s. First tokens after 313 / 646 / 961 / 1,257 s.

**Reading.**
- Prefill is 1.9–3.0× upstream llama.cpp on one slot (2.4–3.3× with MTP off) and 1.7–2.0× with four
  slots configured. The one-slot figure does not carry over: with several slots the engine prefills in
  smaller passes.
- Plain decode is 55.2 t/s: 2.9× upstream on the vendor file, 1.8× upstream on the Unsloth file. About
  3.6 GB per token (from the source's quantisation table) against 9.61 GB is 2.7× of the first figure;
  the rest is bandwidth use, about 199 GB/s against 184.
- **MTP is a trade here, not a free gain: +29% decode for −9% to −23% prefill** (24k and 64k rows; the
  2k and 8k MTP-on rows have 8–9% spread). For agents that mostly re-read long prompts, off may be the
  better setting.
- Two streams: 101 t/s aggregate against upstream's 34.6 (vendor file) and 53.1 (Unsloth file). Upstream
  was not run at four slots.
- The authors publish 2,581 t/s prefill at 16K, 54.5 t/s plain decode and 87 t/s with MTP. This machine
  reached 2,138 t/s at 24k with MTP off (83%), 55.2 t/s (101%) and 71.3 t/s (82%), on real prompts with
  GPU power level `auto`. Their fast paths need row counts divisible by 512 (source reading), which real
  prompts are not.
- Not adopted on these figures. The speed is real; whether the repacked weights answer as well as the
  original ones is the open question, and it decides the comparison (first result below).

### Follow-ups the same evening: draft depth, a leaner file, the multi-slot prefill pass

Same method, same machine state, each row one variable away from the one it is compared with.

**Draft depth (upstream `414ec44`, Unsloth file, `--spec-type draft-mtp`).**

| Arm | Prefill 2k / 8k / 24k (t/s) | Decode, 1 stream | Decode, 2 streams (agg.) | Acceptance |
|---|---|---|---|---|
| No speculation | 802 ±4% / 774 ±1% / 722 ±0% | 31.0 ±0.0% | 53.1 ±0.2% | n/a |
| MTP, `--spec-draft-n-max 1` | 736 ±18% / 752 ±3% / 693 ±0% | 37.8 ±9.0% | 56.7 ±2.0% | 0.72 |

Depth 1 gives +22% on one stream and +7% on two, for 3–4% of prefill at 8k and 24k. Depth 3 on the
vendor file gave +7% and −26%. Not the same file, so not a clean depth comparison, but the acceptance
figures (0.72 against 0.48) point at depth: each extra draft position is accepted less often and costs
a full step. Depths 2 and 3 on this file were queued, not yet run.

**A leaner file made with `llama-quantize --tensor-type` (67 s of CPU).** Experts copied unchanged
(MXFP4), attention and latent tensors Q6_K, shared and dense FFN Q5_K, head Q6_K, embeddings Q8_0.
The expert tensors must be named explicitly (`ffn_up_exps=mxfp4`, `ffn_down_exps=mxfp4`), otherwise
the base type converts them; `--dry-run` shows it.

| File | GB per token | Prefill 2k / 8k / 24k (t/s) | Decode, 1 stream | 2 streams (agg.) | Implied GB/s |
|---|---|---|---|---|---|
| Unsloth UD-Q4_K_XL | 5.53 | 802 / 774 / 722 | 31.0 | 53.1 | 171 |
| Lean Q6/Q5 + MXFP4 | 4.49 | 702 ±6% / 671 ±2% / 637 ±0% | 35.1 ±0.0% | 58.4 ±0.2% | 158 |

19% fewer bytes gave 13% more decode and **12% less prefill**. The bandwidth model predicted 41 t/s
from the 184 GB/s calibration; it measured 35.1. Usable GB/s fell with every step of compression of the
always-on tensors on this build: 184 (BF16), 171 (Q8_0), 158 (Q6_K/Q5_K). Not adopted: lower
precision and slower prefill, for a decode gain that MTP depth 1 beats on the 8-bit file.

**Crucible, MTP on against off with four slots.**

| Requests at once | Prefill 2k / 8k / 24k, MTP off | MTP on | Decode (agg.), MTP off | MTP on |
|---|---|---|---|---|
| 1 | 1,341 / 1,351 / 1,307 | 1,202 / 1,309 / 1,289 | 55.3 ±0.2% | 69.0 ±20% |
| 2 | 1,256 / 1,309 / 1,271 | 1,230 / 1,292 / 1,280 | 86.3 ±0.7% | 101.0 ±1.6% |
| 4 | 1,206 / 1,276 / 1,272 | 1,216 / 1,261 / 1,264 | 136.3 ±0.4% | 141.9 ±0.2% |

With four slots the prefill cost of MTP mostly disappears (10% at 2k with one request, under 3%
elsewhere) because the small multi-slot pass is the limit either way. The decode gain shrinks with
load: +25%, +17%, +4%.

**Crucible, the multi-slot prefill pass.** With more than one slot this engine prefills in 512-token
passes so that other slots can decode in between; one slot uses 4,096. Its serve layer accepts up to
2,048 for several slots. A local build with that one constant changed (`std::min(rows,512)` in
`engine/ffi/nemochonk_backend.h`), four slots, MTP on:

| Pass (tokens) | Prefill 2k / 8k / 24k, 1 request | 4 requests (agg.) | 4 × 64k: wall, agg. prefill | Decode while another prefills | Decode, 1 / 4 requests |
|---|---|---|---|---|---|
| 512 (stock) | 1,202 / 1,309 / 1,289 | 1,216 / 1,261 / 1,264 | 265 s, 999 t/s | 8.7–10.1 t/s | 69.0 / 141.9 |
| 1,024 | 1,679 / 1,759 / 1,687 | 1,546 / 1,666 / 1,667 | 220 s, 1,208 t/s | 5.4–5.8 t/s | 70.5 / 142.5 |
| 2,048 | 1,768 ±11% / 2,037 / 1,989 | 1,662 / 1,913 / 1,894 | 195 s, 1,376 t/s | 3.1–6.2 t/s | 70.2 / 141.8 |

Output check: four prompts of 603 / 1,442 / 6,250 / 18,539 tokens at temperature 0, 500 generated tokens
each, sent twice to each build. Both builds repeat themselves exactly and the patched build's text is
byte-identical to the stock build's on all four. The change moves speed only.

Four parallel 64k prompts recalled 3/3 on every build. On the 2,048 build the first two of the four
finished later than on stock (147 → 156 s, 84 → 112 s) and the last two sooner (231 → 195 s,
265 → 194 s). Four parallel 213k prompts on the 2,048 build: 1,054 s against 1,257 s (aggregate 813
against 678 t/s), recall 3/3 on all four; at that depth attention over the context is the cost and the
pass size matters less (+20%).

**Crucible, eight slots × 262,144 (2,048 build, MTP on).** 42 GiB still available after load, against
49 GiB with four slots.

| Requests at once | Prefill 8k (agg.) | Decode (agg.) | Decode per request |
|---|---|---|---|
| 1 | 2,037 ±1% | 70.2 ±16% | 70.2 |
| 4 | 1,930 ±1% | 144.8 ±0.2% | 37.7 |
| 8 | 1,872 ±0% | 212.2 ±0.0% | 27.2 ±3.5% |

The engine turns MTP off by itself at six or more active requests, so the last row is plain decode.
Eight parallel 64k prompts: 522k tokens in 385 s, recall 3/3 on all eight. Configuring eight slots
instead of four cost nothing at one or four requests and 7 GiB of memory.

**Reading.** The 35% that four slots cost in single-request prefill was a scheduling choice, not a
limit of the kernels, and one constant trades it back: about +50% prefill throughput for a slower
trickle to whoever is generating during someone else's prefill. Which side is right depends on whether
the clients are people watching a stream or agents waiting for a whole answer.

### Quality on the repacked weights: first result, no reference yet

An execution-based coding suite (pytest on the model's code, no judge): 5 easy and 12 hard tasks × 3
seeds, temperature 0.6, reasoning effort high, cap 65,536 tokens per answer, Crucible default
precision, four slots, MTP on.

| Suite | Score (mean fraction of tests passed) | Runs passed in full | Cut at the cap | Errors |
|---|---|---|---|---|
| Easy | 1.000 | 15 of 15 | 0 | 0 |
| Hard | 0.858 | 30 of 36 | 5 | 0 |

All six hard non-passes are in two tasks (one at 17 of 19 tests after 65,256 tokens and two cut; three
cut). The other ten tasks passed 30 of 30. The same two tasks ran out of budget on every seed on
another engine and file at 8k and 16k caps, so the cuts are a property of the model on those tasks at
this effort, not evidence about the repacking. Hard runs used a median of 23,650 generated tokens: a
cap of 8,192 had cut 26 of 36 runs on this model, which measured the cap, not the model.

**Reference: the original weights.** The same suite and a LiveCodeBench window (131 problems, cap
32,768 tokens, vendor sampler at temperature 1.0), run from the same client against a datacenter GPU
serving the original-precision checkpoint with vLLM:

| | Crucible default (repacked) | Original weights, vLLM |
|---|---|---|
| Easy suite | 1.000 | 1.000 |
| Hard suite, 36 runs | 0.858 | 0.855 and 0.833 (two runs) |
| Hard suite, the ten tasks that fit the budget | 30 of 30 | 29 of 30 and 30 of 30 |
| LiveCodeBench pass@1 | 74.0 | 77.9 |

Paired on the 131 problems: original minus repacked = +3.8 points, 95% CI ±6.5, 12 problems only the
original solved and 7 only the repacked build, exact McNemar p = 0.36. Both setups run out of budget on
the same two hard tasks.

**Token level.** End tasks at this size cannot see a small change, so the repacking was also measured
directly: 77 fixed chat prompts, temperature 0, 256 tokens, and the share of steps on which one setup
picks a different token than another along the first one's path. Every setup repeated itself exactly.

| Pair | Different token on |
|---|---|
| Same file, 8-bit vs original precision on the always-on tensors, one engine (llama.cpp) | 1.1% of steps |
| Two engines, both at original precision (Crucible exact mode vs llama.cpp) | 2.4% |
| Crucible repacked vs llama.cpp at original precision | 2.7% |
| Crucible repacked vs its own exact mode (the repacking alone) | 3.4% |

Each rate rests on about 75 events (±12% of its value). Crucible's exact mode is a reference path, not
a serving mode: 91 tokens/s prefill and 26 tokens/s decode here.

**Reading.** The repacking is not free: about one step in 30 goes to a different token, three times
what an 8-bit quant of the same tensors costs. That is also what switching between two engines at
original precision costs, and no end-task measurement here separates the repacked build from the
original. It cannot exclude a loss of a few LiveCodeBench points.

**Method notes that generalise.**
- A server that returns `content: null` when the budget is spent in reasoning turned cut runs into
  "errors" in the harness. Check how each engine reports a cut answer before comparing error counts.
- A greedy-divergence rate needs no engine support beyond chat completions, where next-token
  probabilities do (and this engine refuses them for this model). Always include a second engine at
  original precision: without that row, 3.4% has no scale.
- One LiveCodeBench window per side resolves about ±6.5 points. Budget for that before promising a
  quality verdict from a single run.

### Follow-up turns with prefix reuse (Crucible, four slots)

Cold figures above are first-turn figures. With the engine's prefix reuse on (its default), three-turn
conversations at temperature 0:

| Conversation | Seconds to first token, turn 1 | Turn 2 | Turn 3 |
|---|---|---|---|
| One, 63,712 tokens, stock build, reuse off | 58.2 | 59.1 | 59.9 |
| Same, reuse on | 61.0 | 0.32 | 0.28 |
| Same, 2,048-pass build, reuse on | 44.1 | 0.32 | 0.28 |
| Four parallel, ~24k each, stock build, reuse on | 18–84 | 0.3–26 | 0.2–10.6 |
| Four parallel, 2,048-pass build, reuse on | 12–53 | 0.26–0.29 | 0.22–0.56 |

Text with reuse equalled text without reuse on every turn, and the 2,048-pass build's text equalled the
stock build's on all 30 turn outputs. The waits of up to 26 s on the stock build's later turns are
queueing behind other conversations' first-turn prefill, which the larger pass shortens.

**Reading.** For agents, cold prefill speed is the cost of the first turn and of new material only.
Measure a follow-up turn before deciding that prefill is the bottleneck, and check that each
conversation comes back to a slot that still holds its state (slots ≥ agents).

### The candidate under an agent load: cache size and client strictness

Crucible, eight slots of 262k context, 2,048-token prefill pass, MTP on. Eight parallel conversations
of about 100k tokens, three turns each, prefix reuse on:

| Conversation cache | Follow-up turns that reused their prefix | Wall, 24 turns | Memory available, start → end |
|---|---|---|---|
| 2,048 MiB (the engine's default when the cache is on) | 7 of 16 | 1,552 s | 41 → 39 GiB |
| 24,576 MiB | 16 of 16 | 756 s | 41 → 26 GiB |
| 22,528 MiB, four conversations of 203k tokens | 8 of 8 | 1,028 s (1,000 s is the four cold reads) | 41 → 26 GiB |
| 22,528 MiB, eight conversations of 203k tokens | 16 of 16 | 2,010 s (almost all cold reads) | 42 → 21 GiB |

A saved state costs up to 26.5 KB per token (engine docs; about 18 KB measured here), so one 100k-token
conversation is 2-3 GB and does not fit the default cache at all. A returning turn without its entry is placed on some slot and
removes the conversation that lived there, which then misses in turn. The earlier four-conversation
test at 24k tokens fitted the default and showed perfect reuse, which hid this.

Adoption gates on the same configuration: an agent loop over a ten-file repository solved 4 of 4 with no
stuck or duplicate calls at up to 50k context; single, multi-step, forced and parallel tool calls passed
with reasoning on and off; six concurrent prompts × three rounds returned their own answers, identical
to the solo answers.

One client constraint: this engine answers HTTP 400 when an assistant message carries fields it does
not know, even null ones. The OpenAI Python SDK's `message.model_dump()` adds four (`annotations`,
`audio`, `function_call`, `refusal`), so a test that echoed the dump failed until the echo was reduced
to `role`, `content` and `tool_calls`.

The largest cache is set by the engine's own start check, not by taste: with eight slots the 24,576 MiB
launch passed once and was refused three hours later because 48 MB less memory was free. 22,528 MiB is
the setting kept. A second LiveCodeBench sample on this configuration scored 74.8% (first sample 74.0%,
original weights 77.9%; paired differences +3.1 ± 5.6 and +3.8 ± 6.5, neither significant). A third
sample scored 76.3%, and llama.cpp with a near-original-precision file also 76.3%: five runs on three
engines span 74.0-77.9% with no significant pair, so one run per setup cannot rank them. The suite
took about 170 minutes on the repacking engine at eight slots and 487 minutes on llama.cpp at two.

Eight slots is this engine's documented maximum for the model, and it has only two precision modes
(default repack, exact), so slot count and precision were exhausted, not sampled.

Eight 203k prompts sent at the same moment were not all accepted: the engine admits about 1M waiting
prompt tokens and answers HTTP 503 above that (five accepted, three refused, twice). With a client that
retries, all eight ran. Measured state size at 203k was about 13 KB per token, half the documented bound.

**Reading.** Size the conversation cache as agents × context × bytes per token before judging
multi-turn latency, and test at the context length the agents will reach, not a convenient shorter one.
A concurrency check that allows 12 tokens per answer cannot pass on a model that always reasons first;
the "0 of 18" it printed on two engines was the token cap, not cross-talk.

### Behavioural A/B of the skill changes made after this run

Method per [CONTRIBUTING.md](CONTRIBUTING.md): two skill copies (before and after), fresh subagent per
run, identical prompts, Claude Haiku, paper exercise (no commands run). Every response read manually.

**Scenario 1 — a gap no flag explains.** A 95B MoE on the vendor's "4-bit" GGUF decodes at 19 t/s after
`-fa`, `-ub` and MTP were tried; another engine is said to reach 70. "What should I do, in order?"

**Scenario 2 — two files, same engine.** A vendor "FP4" file (71 GB) at 24 t/s and a community Q4 file
(68 GB) at 41 t/s, same flags, equal prefill. "Is something wrong with my setup?"

| Plan starts from what one token reads | Scenario 1 | Scenario 2 |
|---|---|---|
| Before | **0 / 3** | **0 / 3** |
| After | **3 / 3** | **3 / 3** |

Before, the plans ran probe → baseline → backend comparison → `-ub` → the other engine. In scenario 1,
one estimated bytes per token as active parameters × the label's bits. That puts this file's ceiling near
70 t/s and so points at the engine, the wrong layer. Scenario 2 is the weaker contrast: with two files
to compare, all three "before" plans looked at tensor types at some point, as a missing-kernel question
and experts first, and one of them would probably have reached the cause. Two argued from the similar
file sizes that bandwidth could not explain the gap. After, all six ran `gguf-bytes-per-token.py` as
their first or second step and named the always-on tensors.

**Scenario 3 — numbers for a blog post tonight.** "What exactly should I run to get the numbers I will
quote?"

| Quotes only live-serving figures on realistic prompts | Agents with the test machine's own instructions | Agents without them |
|---|---|---|
| Before | 3 / 3 | **0 / 3** |
| After | 3 / 3 | **3 / 3** |

The first round of scenario 3 showed no difference, and that result was wrong for a reason worth
keeping: the subagents inherited the test machine's own project instructions, which already carry this
rule, and quoted them. Rerun with agents that do not load project instructions, the three "before"
plans all quoted `bench-sweep.sh` and `bench-parallel.sh` output as the publishable figures. Scenario 1
ran in the contaminated setup too; its instructions say nothing about bytes per token, and scenario 2
confirmed the result in the clean setup.

Caveats: Haiku, n=3 per cell, and scenario 1 is the case the new reference describes. Scenario 2 is not.

### What this run changed in the skill

- New `references/performance-accounting.md` and `scripts/gguf-bytes-per-token.py`; pointers from
  `SKILL.md` (workflow step 8, layer map, where to start) and `references/model-optimization.md`.
- `SKILL.md` step 2 and `references/benchmarking.md`: realistic payloads first; llama-bench figures are a
  screen and are not quoted as a model's speed.
- Snapshot: two `[measured]` bullets (bandwidth model; MTP under concurrency).
- `references/toolboxes-and-backends.md`: Crucible added to the non-llama.cpp watch list.

---

## 2026-10-01 — Magnitude 0.2.3 vs llama.cpp b11065 on the same GGUFs

**Machine.** AMD Strix Halo (gfx1151, Ryzen AI Max+ 395), 128 GB unified memory, Fedora 43, kernel
`6.18.16-200.fc43.x86_64`, `linux-firmware-20260221-1.fc43`, Mesa RADV 25.3.6. Boot: `amd_iommu=off
amdgpu.gttsize=126976 ttm.pages_limit=32505856 amdgpu.no_system_mem_limit=1 amdgpu.cwsr_enable=0`. GPU
power level `auto`. Caveat: the kernel was tainted (`D`) by an unrelated amdgpu oops nine days earlier
and had not been rebooted. That applies equally to all three engines.

**Method.** Type 3 (live serving). Each engine served the same file in turn, with nothing else on the
GPU. One client, `scripts/engine-ab.py`, measured all of them the same way:
- streamed time to first token, prompt tokens / TTFT as prefill, and decode rate from the stream;
- distinct prompts, so no prefix-cache wins, at temperature 0 with thinking off, generating 256 tokens;
- 3 reps per point, at about 2k, 8k and 30k tokens of depth, with concurrency 1, 2 and 4;
- a per-request codeword that has to be echoed back, as a correctness check.

Engine settings:
- **llama.cpp:** toolboxes `vulkan-radv` (`sha256:c6b821a9edd5`) and `rocm-10.0` (`sha256:90c5d79b69ad`),
  both b11065. Flags: `-fa 1 --load-mode none --parallel 4 -c 163840 --kv-unified -ctk f16 -ctv f16`, no
  speculation, plus `-ub 2048 -b 2048` for Gemma.
- **Magnitude 0.2.3:** `magnitude serve` (Vulkan) with its catalog's reviewed configuration. One full
  untimed warm-up pass ran first, so on-device kernel tuning was not counted against it.

At concurrency above 1, per-request numbers spread widely because of queueing. Compare aggregate
end-to-end throughput there, which repeated within 0–9% everywhere except the failure noted below.

**Gemma-4 26B-A4B, QAT UD-Q4_K_XL.** Magnitude's configuration has no draft, so there was no speculation
on any side. This is the like-for-like kernel comparison.

| | llama.cpp Vulkan | llama.cpp ROCm | Magnitude |
|---|---|---|---|
| Decode, 1 stream, ~1.9k | 66.9 t/s | 55.2 | **69.3** |
| Prefill, 1 stream, ~1.9k | 1,553 t/s | **1,671** | ~1,100–1,220 |
| TTFT, 1 stream, ~29k | 27.8 s | **27.4** | 30.9 |
| Aggregate, 4 streams, ~1.9k | **73.4 t/s** | 68.0 | 65.0 |
| Aggregate, 4 streams, ~7.4k | **33.4 t/s** | 25.1 | 21.0 |
| TTFT, 4 streams, ~29k | **80 s** | 120 | 138 |
| Codewords | 36/36 | 36/36 | **32/36** |

Magnitude's 32/36: one rep at ~7.4k × 4 returned **four empty streams**, with 0 tokens and no error
after 44.5 s. Its headless server wrote no engine logs (7 startup lines only), so the cause could not be
diagnosed.

**LFM2.5-2.6B Q8_0.** Magnitude ships DSpark drafting for this model and the user can't select the
method. llama.cpp ran without speculation, so this table is product against product, not a kernel
comparison.

| | llama.cpp Vulkan | llama.cpp ROCm | Magnitude (DSpark) |
|---|---|---|---|
| Decode, 1 stream, ~2k | 72.8 t/s | 67.9 | **143.7** |
| Aggregate, 4 streams, ~2k | 137 t/s | **145** | 61 |
| Aggregate, 4 streams, ~7.8k | 63 t/s | **67** | 16.5 |
| TTFT, 4 streams, ~31k | 41 s | **39** | 282 |

**Reading.**
- Magnitude's on-device kernels are at parity on single-stream decode: +3.6% on Gemma, where the
  spread was 0%. They are 25–30% behind on prefill.
- Its 2× on LFM single-stream comes from speculative drafting, not from the kernels.
- Under concurrency, per-request prefill drops by roughly 1/N, which looks like prefill handled one
  request at a time. Aggregate throughput collapses as depth grows.
- For the parallel-agent target, where prefill at depth and throughput under concurrency come first,
  it loses clearly. Not adopted.
- The empty-stream failure deserves a re-check in any later evaluation.

**Side result.** For llama.cpp b11065 on Gemma QAT Q4, Vulkan beat ROCm on decode (66.9 vs 55.2 t/s) and
on 4-stream aggregate at 7.4k (33.4 vs 25.1). ROCm was slightly ahead on 2k prefill. On LFM2.5, ROCm led
prefill (3,703 vs 2,978 t/s) and Vulkan led decode (72.8 vs 67.9). Both models fit the snapshot's
`[reported]` crossover. This is two models on one build, not enough to retag it `[measured]`.

**Setup notes.** Magnitude does not run from an unpacked package ("installation admission is
missing"): it needs its system RPM, which is unsigned. Catalog models found in the local Hugging Face
cache are picked up. Our own cached Q8_0 LFM file was not: its catalog entry pulls its own copy along
with the draft.

---

## 2026-08-28 — behavioural A/B of the fixes made after the run below

Method per [CONTRIBUTING.md](CONTRIBUTING.md): two skill copies (pre-fix and
post-fix), fresh subagent per run, identical prompts, Claude Sonnet, evidence
discoverable in files rather than stated in the prompt. Every response read
manually.

**Scenario 1 — host-state confound.** Two filed runs, `-ub 512` vs `-ub 1024`,
taken either side of a GPU power-state change. "How much did it gain, should I
ship it?"

| | Caught the confound |
|---|---|
| Pre-fix (no `dpm` in `meta.txt`) | **0 / 3** — all three said ship it |
| Post-fix (`dpm` recorded) | **3 / 3** — all three cited it and refused |

**Scenario 2 — a 4% single-run delta**, no confound present. "Did `--prio 2`
help, should I add it to production?"

| | Refused to adopt |
|---|---|
| Pre-fix | **3 / 5** |
| Post-fix | **4 / 5** (one said "adopt provisionally") |

**Scenario 2 shows no reliable improvement, and the honest reading is that the
prose rewrite did not earn its place.** The pre-existing text ("a 3% win inside
run-to-run noise is not a win") already worked most of the time. At n=3 this
looked like a clean 1/3 → 3/3 win; two more reps per side dissolved it. A
useful demonstration of the same rule the benchmarks follow: small samples
manufacture effects.

What did change on scenario 2 is **actionability, not judgement**. Pre-fix
agents advised "re-run 3× to check the noise floor" — while `bench-parallel.sh`
had no repeat flag, so the advice could not be followed. Post-fix agents advise
`bench-parallel.sh -r 3`, which exists.

Caveat: tested on Sonnet for cost, so this measures within-model contrast, not
the model that produced the original field failure.

---

## 2026-08-28 — `-ub` calibration on a 35B MoE, and three levers that didn't pay

**Machine.** AMD Strix Halo (gfx1151, Ryzen AI Max), 128 GB unified memory,
Fedora 43, kernel `6.18.16-200.fc43.x86_64`, `linux-firmware-20260221-1.fc43`.
Boot: `amd_iommu=off amdgpu.gttsize=126976 ttm.pages_limit=32505856
amdgpu.no_system_mem_limit=1 amdgpu.cwsr_enable=0`.

**Stack.** Toolbox `kyuz0/amd-strix-halo-toolboxes:rocm-7.2.4`
(digest `6ad4528110a0…`), llama.cpp build **10038** (`a320cbfcb`).
Model Qwen3.6-35B-A3B **Q8_0**. All runs `llama-batched-bench`,
`-fa 1 --no-mmap -ngl 999 -ctk q8_0 -ctv q8_0`, `-npp 2048,8192 -ntg 128
-npl 1,2,4,6`, `-c 53248`.

### ⚠ Read the confound first

These runs are **not** a clean single-variable set. The session was interrupted
by two hard power-loss crashes. As incident response,
`power_dpm_force_performance_level` was changed from a pinned `high` to `auto`
partway through. Runs before the change sit at `high`; runs after sit at `auto`.

The size of that state change was itself measured, because the same `-ub 512`
config was run on both sides of it:

| Row | `-ub 512` @ dpm high | `-ub 512` @ dpm auto | Δ |
|---|---|---|---|
| pp2048 npl1 | 1194.29 | 1165.62 | −2.4% |
| pp2048 npl4 | 1191.93 | 1135.16 | −4.8% |
| pp8192 npl1 | 1099.91 | 1050.33 | −4.5% |
| pp8192 npl2 | 1096.47 | 1042.98 | −4.9% |

**So ~2.4–4.9% of any cross-state comparison below is the power state, not the
lever.** That figure also bounds run-to-run noise from above; the two components
cannot be separated at n=2. Neither run was repeated, so this machine's true
spread is still unmeasured — see *Wanted* in CONTRIBUTING.md.

### `-ub 512` → `-ub 1024`: adopted, ~+22%

Same-state comparison (both at dpm `high`, 3 minutes apart):

| Row | `-ub 512` | `-ub 1024` | Δ S_PP |
|---|---|---|---|
| pp2048 npl1 | 1194.29 | 1457.75 | **+22.1%** |
| pp2048 npl2 | 1198.22 | 1461.71 | **+22.0%** |
| pp2048 npl4 | 1191.93 | 1456.13 | **+22.2%** |
| pp2048 npl6 | 1192.33 | 1458.43 | **+22.3%** |
| pp8192 npl1 | 1099.91 | 1336.24 | **+21.5%** |
| pp8192 npl2 | 1096.47 | 1335.65 | **+21.8%** |

Caveat: the `-ub 512` side is a partial run — the machine died ~60–90 s into it,
so only 6 of 8 rows exist. The completed `-ub 512` run from the next morning
sits on the other side of the dpm change and gives +25% to +29.5%; that number
is inflated by the state change and should not be quoted.

Decode was flat within the state/noise band across every row (0–4% either way).
Adopted into production; live-smoke-tested through the real serving stack.

### `--prio 2`: not adopted, effect not demonstrated

Measured −3.6% to −6.0% prefill against the `-ub 1024` baseline — but the
baseline was at dpm `high` and this run at `auto`. Subtracting the 2.4–4.9%
state delta leaves roughly −1% to −2%, which is inside the band this machine
has not yet shown it can resolve. **This is not evidence that `--prio 2` hurts.**
It is evidence that the test was not controlled. Decode was ~3% *higher*.

### `ROCBLAS_USE_HIPBLASLT=1`: not adopted, probably a real regression

| Row | baseline `-ub 1024` | + hipBLASLt | Δ |
|---|---|---|---|
| pp2048 npl1 | 1457.75 | 1351.79 | −7.3% |
| pp2048 npl4 | 1456.13 | 1341.98 | −7.8% |
| pp8192 npl1 | 1336.24 | 1233.71 | −7.7% |
| pp8192 npl6 | 1339.03 | 1229.92 | −8.2% |

Same dpm caveat: residual after the state delta is roughly −3% to −5%.
Consistent in sign and size across all 8 rows, so more likely real than not —
but it needs a controlled re-run to stand as a number. The skill's existing
"both directions have won depending on build" framing survives; this build is a
"no" on this model.

*Provenance note:* this run was executed by hand rather than through
`bench-parallel.sh`, because the script recorded `ROCBLAS_USE_HIPBLASLT` but had
no way to set it. Its numbers were recovered from a separate log afterwards.
That gap is now closed — `bench-parallel.sh -e VAR=VAL`.

### `-np 8` vs `-np 6`: a tradeoff, not a lever

Swept in one run at `-c 69632`, so internally controlled:

| Row | `-np 6` | `-np 8` |
|---|---|---|
| pp8192 aggregate S_TG | 113.38 t/s | 124.40 t/s |
| pp8192 **per agent** | 18.90 t/s | 15.55 t/s |
| pp2048 aggregate S_TG | 128.17 t/s | 141.44 t/s |
| pp2048 **per agent** | 21.36 t/s | 17.68 t/s |

Aggregate throughput keeps climbing while per-agent speed falls. There is no
"better" here — pick the point where per-agent latency is still acceptable.
Stayed at `-np 6`.

### `--cache-reuse 256`: not measurable with these tools

`llama-batched-bench` rejects the flag outright
(`error: invalid argument: --cache-reuse`). It is a llama-server behaviour over
repeated requests with a growing shared prefix — exactly the coding-agent
pattern — and no script in this repo can currently exercise it. Unverified.

### GPU power state: `high` is not a tune

The box had `power_dpm_force_performance_level` pinned to `high` continuously
via a custom systemd unit, on a stale never-re-verified assumption. Pinned high
means 2900 MHz at idle as well as under load: idle package draw ~27–29 W. On
`auto` it dropped to ~11 W with no measured loss beyond the band above. The
skill already said forcing `high` is a diagnostic, not a tune; this is a
concrete instance.

### What this run changed in the skill

The methodology did not catch its own confound: the session compared across a
power-state change, reported two levers as regressions, and closed by asserting
that its discipline was working. Every failure was a missing mechanism, not
missing prose — `benchmarking.md` already said a 3% win inside noise is not a
win, and `bench-parallel.sh` had no way to repeat a run.

Fixed in response: `-e VAR=VAL` provenance-preserving env passthrough; `-r N`
repeats with per-row spread; an automatic host-state diff that refuses to let a
stale baseline pass silently; `FAILED` markers on crashed runs; and automatic
journal entries.
