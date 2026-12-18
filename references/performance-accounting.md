# Performance Accounting: Find the Layer Before You Turn a Flag

Server flags, backends and boot parameters move speed by 5–30%. When another
file or another engine is 2–3× faster on the same machine, the gap is not in a
flag, and a flag sweep will not find it. Do this accounting before a tuning
campaign, and again whenever results flatten. It takes minutes, needs no GPU
time for the first step, and tells you which layer holds the gain.

Evidence tags as in `SKILL.md`: `[measured]` entries point at `FINDINGS.md`.

## 1. Decode: count the bytes each token reads

Generation is bandwidth-bound on unified memory, so the first-order model is

    tokens/s ≈ usable memory bandwidth ÷ weight bytes read per token

```bash
scripts/gguf-bytes-per-token.py model.gguf [more shards] --bandwidth 185
```

The script reads GGUF headers only. It splits the per-token traffic into routed
experts (only the active fraction is read), always-on layers and the output
head, by tensor type.

How to use the number:

- **Calibrate once.** Measured decode × bytes per token on any file gives the
  usable GB/s of that engine on your machine. `[measured]` 140–185 GB/s across
  two llama.cpp builds on a 128 GB gfx1151 box (FINDINGS 2026-12-18).
- **Then predict before you download.** `[measured]` Calibrated on one file
  (19.1 t/s at 9.61 GB per token, 184 GB/s), the model predicted 33 t/s for a
  second file of the same model at 5.53 GB per token; it measured 31.0 on the
  same build. Expect that kind of accuracy (under 10%), not better.
- **A quant label names the largest tensors, not the per-token cost.** In an
  MoE with a low active fraction, experts dominate the file and the always-on
  layers dominate the traffic. `[measured]` One 95B MoE shipped as a "4-bit"
  GGUF kept its dense layers and output head at 16 bits: 88% of the per-token
  bytes came from 14% of the file. A file with the same experts and those
  tensors at 8 bits decoded 62% faster on the same engine.
- **The output head is read in full for every token.** With a 262k vocabulary
  at 16 bits that alone is 1.6 GB per token.
- **Same bytes, lower GB/s = an engine problem. Same engine, more bytes = a
  file problem.** That split decides whether you look for another file or
  another build.

What it leaves out: KV-cache reads at long context, speculative decoding (one
pass amortised over several tokens) and prefill, which is compute-bound.

Levers, in order of effort: pick a file whose always-on tensors are at 8 bits
or below; requantise only those tensors yourself (keep expert tensors
untouched, and keep the head at 6 bits or above until quality says otherwise);
an engine that repacks at load. Every one of these changes precision, so the
before/after needs a quality run at matched settings, not only a speed run.

## 2. Decode: the part bytes do not explain

Step time ≈ bytes ÷ bandwidth + kernel launches × per-launch cost. `[reported]`
One gfx1151 engine's authors measured 5–12 µs per launch and took a decode step
from 664 launches to 277. If an engine reaches clearly less GB/s than another
at the same bytes per token, count launches per token with a GPU profiler
before blaming memory. Not measured here.

## 3. Prefill: compute efficiency

Prefill is compute-bound. Achieved rate = tokens/s × FLOP per token (about
2 × active parameters). Compare it with what the iGPU's matrix cores can do
(`[reported]` about 50 TFLOP/s at BF16 from one engine's calibration; measure
your own if you can). `[inferred]` If an engine reaches under ~15–20% of that,
its kernels are not on a fast path for this model, and no flag recovers it.

Where to look: new architectures land in llama.cpp with generic paths first.
Fast kernels are often gated on shapes (head count, stream count, column
limits). Read the backend's op for the model's unusual layers and check whether
the model's shapes pass the gates; a profiler trace of one long prefill splits
the time by op. The fix is an engine patch or a model-specific engine, which is
the ladder in section 6.

## 4. Speculation: account per round

Judge MTP or a draft model by two numbers: tokens committed per round, and
round time as a multiple of a plain step. Gain = tokens per round ÷ round cost.
Acceptance rate alone says little: `[measured]` 48% acceptance gave +7% with
one request and −26% with two on one engine, while another engine got +29% on
the same model (FINDINGS 2026-12-18).

Checks:

- Does the engine roll back cheaply for this architecture? Models with
  recurrent or linear-attention state need explicit support; without it, a
  partly accepted draft means snapshot, restore and replay.
- What does a draft step cost? A draft that scores the full vocabulary at full
  precision can cost as much as the step it tries to save.
- Measure at the slot count you serve. Speculation that helps one stream can
  lose under concurrency.
- Measure prefill with speculation on and off as well. `[measured]` The engine
  that gained 29% decode from MTP paid 9–23% of its prefill for it. For agents
  that mostly re-read long prompts that can be a net loss.

## 5. Comparison rules these mistakes taught

- **One variable, same file, same engine.** A comparison across two files and
  two engines says nothing about the flag that also differed. (A "-31% from
  MTP" claim made that way had to be retracted.)
- **Label every figure** with precision (and which tensors), speculation,
  reasoning effort, context depth and slot count. A figure without them cannot
  be set beside another.
- **Short-prompt decode is not decode at depth.** Report both, and never put a
  shallow figure next to a long-context claim.
- **Real prompts are unaligned.** Engines with chunked fast paths run prompt
  lengths that are multiples of the chunk faster; published figures at 2K/16K
  may not match your prompts. Test both.
- **Slot count changes single-request speed.** Some engines use smaller
  prefill passes once several slots exist. Measure the configuration you will
  serve, not a single-slot run.
- **Reasoning models:** a token cap that cuts answers is a budget artifact, not
  a capability score. Match reasoning effort across models, raise the cap until
  answers finish, and report cut runs.

## 6. When flags flatten: the ladder

1. **File** — bytes per token (section 1).
2. **Speculation** — per-round accounting, rollback support (section 4).
3. **Engine patches** — unmerged PRs that put the model's ops on fast paths
   (`toolboxes-and-backends.md`, building custom).
4. **A model-specific engine** — hand-fused kernels can be worth 2–3× on
   prefill. Treat it as third-party code (section 7).

After every step that changes precision or the engine, re-run quality at
matched settings. Speed gained by silently changing the model is not a gain.

## 7. Third-party engines: audit, isolate, then measure

- Read the source before running anything. Build from the commit you read;
  release binaries and prebuilt images usually cannot be tied to the source.
- Do not run installers or setup tools that touch boot parameters, services or
  self-update. Run the server binary directly.
- Container: no network, no home mount, model directory read-only, all
  capabilities dropped. GPU device passthrough remains a host risk (a hang or
  driver fault hits the host), so run it attended first.
- To reach a no-network server from host-side harnesses, relay through a unix
  socket in a shared directory and listen on loopback only.
- Keep the one-GPU-workload rule mechanical: the benchmark wrapper refuses to
  start if anything else is loaded, and stops its own server if another
  workload appears mid-run. Toolbx containers share the host PID namespace, so
  stop only the process you started (by PID or port), never by name.
- Check what the engine does to the weights. One that repacks to lower
  precision at load is not comparable with a full-precision file until a
  quality run says so.
