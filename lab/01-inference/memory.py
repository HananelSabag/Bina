"""Where does the memory go? Weights vs KV cache vs recurrent state vs compute.

Loads a model profile at several context sizes (generating a single token)
and parses llama.cpp's own memory report, so you can see which parts grow
with context and which don't.

    uv run lab/01-inference/memory.py                 # fast model, f16 KV cache
    uv run lab/01-inference/memory.py fast --kv q8_0  # quantized KV cache
    uv run lab/01-inference/memory.py smart --ctx 4096,32768
"""

from __future__ import annotations

import argparse
import re
import subprocess

from bina import models

PATTERNS = {
    "gpu_weights": r"CUDA0 model buffer size\s*=\s*([\d.]+) MiB",
    "cpu_weights": r"CPU(?:_Mapped)? model buffer size\s*=\s*([\d.]+) MiB",
    "kv": r"llama_kv_cache: size\s*=\s*([\d.]+) MiB",
    "rs": r"RS buffer size\s*=\s*([\d.]+) MiB",
    "compute": r"CUDA0 compute buffer size\s*=\s*([\d.]+) MiB",
}
META = {
    "n_layer": r"print_info: n_layer\s*=\s*(\d+)",
    "kv_layers": r"llama_kv_cache: size .*?(\d+) layers",
    "n_head_kv": r"print_info: n_head_kv\s*=\s*(\d+)",
    "head_dim": r"print_info: n_embd_head_k\s*=\s*(\d+)",
}


def probe(reg: models.Registry, m: models.ModelProfile, ctx: int, kv_type: str) -> tuple[dict, dict] | str:
    cmd = [str(reg.tool("llama-completion")), "-m", str(m.path), "-c", str(ctx), "-n", "1", "-p", "hi",
           "-no-cnv", "-fit", "off", "-ctk", kv_type, "-ctv", kv_type, "-lv", "4", *m.placement_args()]
    out = subprocess.run(cmd, capture_output=True)
    log = (out.stdout + out.stderr).decode("utf-8", errors="replace")
    if out.returncode != 0:  # out of memory, or something else: return the log's last line to show why
        return (log.strip().splitlines() or ["(no output)"])[-1][:160]
    sizes = {}
    for key, pat in PATTERNS.items():
        sizes[key] = sum(float(x) for x in re.findall(pat, log))
    meta = {k: int(x.group(1)) for k, p in META.items() if (x := re.search(p, log))}
    return sizes, meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("profile", nargs="?", default="fast")
    ap.add_argument("--kv", default="f16", help="KV cache type: f16, q8_0, q4_0 ...")
    ap.add_argument("--ctx", default="4096,16384,32768,65536,131072")
    args = ap.parse_args()

    reg = models.load()
    m = reg.get(args.profile)
    print(f"{m.path.name}  KV cache type: {args.kv}  placement: {' '.join(m.placement_args())}\n")
    print(f"{'ctx':>8} {'GPU weights':>12} {'CPU weights':>12} {'KV cache':>10} {'recurrent':>10} {'compute':>9} {'GPU total':>10}   (MiB)")

    meta = {}
    for ctx in (int(c) for c in args.ctx.split(",")):
        res = probe(reg, m, ctx, args.kv)
        if isinstance(res, str):
            print(f"{ctx:>8}   failed: {res}")
            continue
        s, meta = res
        gpu_total = s["gpu_weights"] + s["kv"] + s["rs"] + s["compute"]
        print(f"{ctx:>8} {s['gpu_weights']:>12.0f} {s['cpu_weights']:>12.0f} {s['kv']:>10.0f} "
              f"{s['rs']:>10.0f} {s['compute']:>9.0f} {gpu_total:>10.0f}")

    if {"kv_layers", "n_head_kv", "head_dim", "n_layer"} <= meta.keys() and args.kv == "f16":
        per_tok = 2 * meta["kv_layers"] * meta["n_head_kv"] * meta["head_dim"] * 2  # K and V, 2 bytes each
        naive = 2 * meta["n_layer"] * meta["n_head_kv"] * meta["head_dim"] * 2
        print(f"\nKV per token = 2 (K,V) x {meta['kv_layers']} attention layers x {meta['n_head_kv']} KV heads"
              f" x {meta['head_dim']} dims x 2 bytes = {per_tok / 1024:.0f} KiB")
        print(f"if all {meta['n_layer']} layers were attention layers: {naive / 1024:.0f} KiB per token")


if __name__ == "__main__":
    main()
