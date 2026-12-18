#!/usr/bin/env python3
"""Estimate how many weight bytes one decoded token reads from a GGUF, and the decode ceiling
that implies on a bandwidth-bound machine.

Generation on unified memory is bandwidth-bound: tokens/s <= usable bandwidth / bytes per token.
So before benchmarking (or downloading) a file, look at WHICH tensors sit at which precision.
A "4-bit" file can keep its dense layers and output head at 16 bits; an MoE then reads more bytes
per token from the small always-on part than from the large expert part.

usage: gguf-bytes-per-token.py FILE.gguf [SHARD2.gguf ...] [--bandwidth GB_PER_S] [--top N]

Reads headers only (no weights, no GPU). Sizes come from tensor offsets, so unknown tensor types
are still counted. Model assumptions, stated so you can check them:
  - tensors named *_exps.* are stacked routed experts: a token reads expert_used/expert_count of them
  - token_embd.* is a lookup table: one row per token, counted as zero
  - everything else, including the output head, is read once per token
It is an estimate of the weight traffic only: KV-cache reads at long context, activations and
speculative-decoding draft passes come on top. Compare files with it; measure before you trust it.
"""
import argparse, collections, os, struct

TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1", 8: "Q8_0", 9: "Q8_1", 10: "Q2_K",
         11: "Q3_K", 12: "Q4_K", 13: "Q5_K", 14: "Q6_K", 15: "Q8_K", 16: "IQ2_XXS", 17: "IQ2_XS", 18: "IQ3_XXS",
         19: "IQ1_S", 20: "IQ4_NL", 21: "IQ3_S", 22: "IQ2_S", 23: "IQ4_XS", 24: "I8", 25: "I16", 26: "I32",
         27: "I64", 28: "F64", 29: "IQ1_M", 30: "BF16", 34: "TQ1_0", 35: "TQ2_0", 39: "MXFP4"}
SCALAR = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def read_gguf(path):
    f = open(path, "rb")
    rd = lambda fmt: struct.unpack("<" + fmt, f.read(struct.calcsize("<" + fmt)))[0]
    rstr = lambda: f.read(rd("Q")).decode("utf-8", "replace")

    def value(t):
        if t == 8:
            return rstr()
        if t == 9:
            et, n = rd("I"), rd("Q")
            if et in SCALAR:
                f.seek(n * struct.calcsize(SCALAR[et]), 1)
                return None
            for _ in range(n):
                value(et)
            return None
        return rd(SCALAR[t])

    if f.read(4) != b"GGUF":
        raise SystemExit(f"{path}: not a GGUF file")
    rd("I")
    n_tensors, n_kv = rd("Q"), rd("Q")
    meta = {}
    for _ in range(n_kv):
        key = rstr()
        meta[key] = value(rd("I"))
    infos = []
    for _ in range(n_tensors):
        name = rstr()
        dims = [rd("Q") for _ in range(rd("I"))]
        infos.append((name, dims, rd("I"), rd("Q")))
    align = meta.get("general.alignment") or 32
    data_len = os.path.getsize(path) - (f.tell() + align - 1) // align * align
    infos.sort(key=lambda x: x[3])
    tensors = []
    for i, (name, dims, typ, off) in enumerate(infos):
        end = infos[i + 1][3] if i + 1 < len(infos) else data_len
        tensors.append((name, dims, TYPES.get(typ, f"type_{typ}"), end - off))
    return meta, tensors


def klass(name):
    if "_exps." in name:
        return "routed experts"
    if name.startswith("token_embd."):
        return "embedding table"
    if name.startswith("output."):
        return "output head"
    return "always-on layers"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--bandwidth", type=float, help="usable memory bandwidth in GB/s, to print a decode ceiling")
    ap.add_argument("--top", type=int, default=0, help="also list the N tensors that cost most per token")
    a = ap.parse_args()
    meta, tensors = {}, []
    for p in a.files:
        m, t = read_gguf(p)
        meta.update({k: v for k, v in m.items() if v is not None})
        tensors += t
    arch = meta.get("general.architecture", "?")
    n_exp, n_used = meta.get(f"{arch}.expert_count"), meta.get(f"{arch}.expert_used_count")
    frac = n_used / n_exp if n_exp and n_used else 1.0
    weight = {"routed experts": frac, "embedding table": 0.0, "output head": 1.0, "always-on layers": 1.0}

    rows, per_tensor = collections.defaultdict(lambda: [0, 0.0]), []
    for name, dims, typ, size in tensors:
        k = klass(name)
        rows[(k, typ)][0] += size
        rows[(k, typ)][1] += size * weight[k]
        per_tensor.append((size * weight[k], name, typ, size))
    total = sum(v[0] for v in rows.values())
    per_tok = sum(v[1] for v in rows.values())

    print(f"architecture {arch}; {len(tensors)} tensors; {total / 1e9:.2f} GB of weights")
    if n_exp and n_used:
        print(f"MoE: {n_used} of {n_exp} routed experts per token ({frac:.1%})")
    elif any(klass(t[0]) == "routed experts" for t in tensors):
        print("MoE tensors found but no expert counts in the metadata: experts counted in full (overestimate)")
    print(f"\n{'part':18s} {'type':9s} {'on disk GB':>11s} {'GB per token':>13s} {'share':>6s}")
    for (k, typ), (size, tok) in sorted(rows.items(), key=lambda kv: -kv[1][1]):
        print(f"{k:18s} {typ:9s} {size / 1e9:11.2f} {tok / 1e9:13.3f} {tok / per_tok:6.1%}" if per_tok else "")
    print(f"\nestimated weight bytes read per decoded token: {per_tok / 1e9:.2f} GB")
    if a.bandwidth:
        print(f"decode ceiling at {a.bandwidth:g} GB/s: {a.bandwidth * 1e9 / per_tok:.1f} tokens/s "
              f"(one stream, no speculation, short context)")
    if a.top:
        print(f"\ntop {a.top} tensors by bytes per token:")
        for tok, name, typ, size in sorted(per_tensor, reverse=True)[:a.top]:
            print(f"  {tok / 1e9:7.3f} GB  {typ:8s} {name}")


if __name__ == "__main__":
    main()
