"""Stage 5, step 2: QLoRA for fast (Qwen3.5-4B) on smart's good work, on one RTX 3060 6GB.

Runs in its own venv (D:/AI/train/.venv: torch CUDA, transformers, peft, bitsandbytes), never the
core's. Reads <data>/training/distill-*.jsonl and tools.json; writes the adapter next to them, in the
data folder and not the repo: a LoRA can remember what it learned from, and these are the user's own
conversations.

    D:/AI/train/.venv/Scripts/python.exe lab/05-distill/train.py --smoke 3     # time and memory per example
    D:/AI/train/.venv/Scripts/python.exe lab/05-distill/train.py               # the run

What makes it fit in 6 GB:
- the base in 4-bit (NF4), everything else in bf16 (not fp32), the LoRA (r=16, every linear layer, no
  dropout: its copies of each input cost a few hundred MB);
- gradient checkpointing with the checkpoints in CPU RAM (OffloadedCheckpoint): one layer at a time on the GPU;
- the 248k-word table on the CPU: the input lookup and the head on the answer run there;
- the loss only where smart answered: the prompt (system, 26 tool schemas, the conversation so far,
  about 8k tokens) is context, not something to learn. Logits for all of it would be 8k x 248k
  numbers, about 4 GB, so the head runs on the answer positions only, in checkpointed chunks;
- too-long conversations lose their oldest turns (the system prompt and tools always stay).
Bina has to be in game mode while it runs: the chat model needs the same GPU.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # no kernels fetched from the hub: the torch paths are enough

import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from torch.utils.checkpoint import checkpoint  # noqa: E402

DATA = Path(os.environ.get("BINA_DATA", "D:/AI/bina-data")) / "training"
BASE = Path("D:/AI/models/Qwen3.5-4B-hf")


def fix_calls(messages: list[dict]) -> list[dict]:
    """The call log keeps tool-call arguments as a JSON string (OpenAI style); Qwen's template wants an object."""
    out = []
    for m in messages:
        m = dict(m)
        if m.get("tool_calls"):
            m["tool_calls"] = [{**c, "function": {**c["function"], "arguments": json.loads(a) if isinstance(
                a := c["function"]["arguments"], str) else a}} for c in m["tool_calls"]]
        out.append(m)
    return out


def ids_of(tok, messages: list[dict], tools: list[dict], prompt: bool) -> list[int]:
    enc = tok.apply_chat_template(messages, tools=tools, tokenize=True, add_generation_prompt=prompt,
                                  enable_thinking=False)
    return list(enc["input_ids"] if hasattr(enc, "keys") else enc)


def encode(tok, row: dict, tools: list[dict], max_len: int) -> tuple[list[int], int] | None:
    """(token ids, where the answer starts), the oldest turns dropped until it fits; None if it can't."""
    msgs = fix_calls(row["messages"])
    while True:
        full = ids_of(tok, msgs, tools, prompt=False)
        prompt = ids_of(tok, msgs[:-1], tools, prompt=True)
        if full[:len(prompt)] != prompt:
            return None  # the template renders the history differently with the answer: not a clean target
        if len(full) <= max_len:
            return full, len(prompt)
        # drop from the first turn after the system prompt up to (not including) the next user message
        users = [i for i, m in enumerate(msgs) if m["role"] == "user"]
        if len(users) < 2:
            return None
        msgs = [msgs[0], *msgs[users[1]:]]


class OffloadedCheckpoint(torch.autograd.Function):
    """Gradient checkpointing with the checkpoint in CPU RAM: a layer runs without keeping anything on the GPU,
    its input goes to RAM, and in backward the input comes back, the layer runs again, and its gradients flow.

    HF's own checkpointing keeps every layer's input on the GPU: 32 x 8k tokens x 2560 x bf16 = 1.3 GB, and with
    that the backward of one MLP no longer fit in the 4.7 GB left after the base (21.11)."""

    @staticmethod
    def forward(ctx, hidden: torch.Tensor, run) -> torch.Tensor:  # type: ignore[override]
        ctx.run = run
        ctx.saved = hidden.detach().to("cpu")
        with torch.no_grad():
            return run(hidden)

    @staticmethod
    def backward(ctx, grad: torch.Tensor):  # type: ignore[override]
        h = ctx.saved.to("cuda").requires_grad_(True)
        ctx.saved = None
        with torch.enable_grad(), torch.autocast("cuda", dtype=torch.bfloat16):  # as in the forward
            out = ctx.run(h)
        torch.autograd.backward(out, grad)
        return h.grad, None


MLP_CHUNK = 2048


def offload_layers(layers) -> None:
    """Every decoder layer through OffloadedCheckpoint, its forward wrapped in place (the adapter's names stay).

    Inside a layer the MLP runs 2048 tokens at a time, each piece its own checkpoint: it works on each token
    alone, so the result is the same, and its intermediates (4 x tokens x 9216, plus PEFT's defensive clones)
    are a fifth as large. At 10k tokens they no longer fit next to the attention's (21.11)."""
    for layer in layers:
        def forward(hidden_states, *args, _forward=layer.forward, **kwargs):
            return OffloadedCheckpoint.apply(hidden_states, lambda h: _forward(h, *args, **kwargs))
        layer.forward = forward

        def mlp(x, _mlp=layer.mlp.forward):
            if x.shape[-2] <= MLP_CHUNK or not torch.is_grad_enabled():
                return _mlp(x)
            return torch.cat([checkpoint(_mlp, x[..., i:i + MLP_CHUNK, :], use_reentrant=False)
                              for i in range(0, x.shape[-2], MLP_CHUNK)], dim=-2)
        layer.mlp.forward = mlp


def answer_loss(head, hidden: torch.Tensor, labels: torch.Tensor, chunk: int = 256) -> torch.Tensor:
    """Cross-entropy over the answer positions, the head's logits recomputed chunk by chunk in backward."""
    def piece(h: torch.Tensor, y: torch.Tensor) -> torch.Tensor:
        return F.cross_entropy(head(h).float(), y, reduction="sum")

    total = hidden.new_zeros((), dtype=torch.float32)
    for i in range(0, labels.numel(), chunk):
        total = total + checkpoint(piece, hidden[i:i + chunk], labels[i:i + chunk], use_reentrant=False)
    return total / labels.numel()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=None, help="a distill-*.jsonl (default: the newest)")
    ap.add_argument("--max-len", type=int, default=9216)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--smoke", type=int, default=0, help="only this many examples, then time and memory")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()

    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    # say what holds the GPU, so Bina's app shows "training" instead of "python" (gpuwatch.py, smart game mode)
    import atexit
    busy = DATA.parent / "gpu_busy.json"
    busy.write_text(json.dumps({"pid": os.getpid(), "what": "אימון של fast", "since": time.time()}, ensure_ascii=False),
                    encoding="utf-8")
    atexit.register(lambda: busy.unlink(missing_ok=True))

    # Windows spills past the GPU into system RAM instead of failing, and a step then takes 20 minutes
    # instead of seconds: a cap below the card makes it a clear out-of-memory error instead
    free, total = torch.cuda.mem_get_info()
    torch.cuda.set_per_process_memory_fraction(min(0.95, (free - 300 * 2**20) / total))
    print(f"GPU: {free / 2**30:.2f} of {total / 2**30:.2f} GiB free; capped at "
          f"{min(0.95, (free - 300 * 2**20) / total) * total / 2**30:.2f} GiB", flush=True)

    data = a.data or max(DATA.glob("distill-*.jsonl"))
    tools = json.loads((DATA / "tools.json").read_text(encoding="utf-8"))
    tok = AutoTokenizer.from_pretrained(BASE)
    rows = [json.loads(line) for line in data.open(encoding="utf-8")]
    rows = [r for r in rows if not r.get("think")]  # fast runs with thinking off: learn that way
    examples, dropped = [], 0
    for r in rows:
        e = encode(tok, r, tools, a.max_len)
        if e is None or len(e[0]) - e[1] < 2:
            dropped += 1
            continue
        examples.append(e)
    random.Random(7).shuffle(examples)
    held = max(1, len(examples) // 10)
    val, train = examples[:held], examples[held:]
    if a.smoke:  # the longest ones: the worst case for memory
        train, val = sorted(train, key=lambda e: len(e[0]))[-a.smoke:], []
    print(f"{data.name}: {len(train)} to learn from, {len(val)} held out, {dropped} dropped "
          f"(max {a.max_len} tokens)", flush=True)

    model = AutoModelForCausalLM.from_pretrained(
        BASE, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16))
    print(f"loaded {type(model).__name__}: {torch.cuda.memory_allocated() / 2**30:.2f} GiB on the GPU", flush=True)
    model.config.use_cache = False
    # not prepare_model_for_kbit_training: it turns everything that isn't 4-bit into float32, the 248k-word
    # table included (1.3 GB more), and then the whole residual stream runs in fp32 (twice the checkpoints).
    # With it, one 9.5k-token example peaked at 11.6 GB (21.11). Everything stays bf16; the LoRA itself is fp32.
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.0,
                                             target_modules="all-linear", task_type="CAUSAL_LM"))
    model.print_trainable_parameters()
    causal = model.get_base_model()
    decoder = causal.model
    # The 248k-word table (shared by the input and the head, frozen) is 1.27 GB of a 4.7 GB budget, and the
    # GPU needs it only at the two ends: looking up the input, and the head on the ~75 answer tokens. Both run
    # on the CPU (a lookup, and a few hundred rows times 248k columns), and the GPU keeps that room for the
    # layers: with it there, a 9.5k-token example ran out of memory in the forward pass (21.11).
    embed = causal.get_input_embeddings().to("cpu")
    head_weight = embed.weight.detach().float()  # frozen, so a plain fp32 copy for the CPU matmul
    offload_layers(decoder.layers)
    torch.cuda.empty_cache()
    print(f"word table moved to the CPU: {torch.cuda.memory_allocated() / 2**30:.2f} GiB on the GPU", flush=True)

    def head(h: torch.Tensor) -> torch.Tensor:
        return F.linear(h, head_weight)

    params = [p for p in model.parameters() if p.requires_grad]
    import bitsandbytes as bnb
    opt = bnb.optim.PagedAdamW8bit(params, lr=a.lr, weight_decay=0.0)
    steps = math.ceil(len(train) / a.accum) * a.epochs
    warm = max(1, steps // 10)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / warm if s < warm else 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm))))

    def loss_of(ids: list[int], start: int) -> torch.Tensor:
        x = torch.tensor([ids])
        with torch.no_grad():
            inputs = embed(x).to("cuda")
        inputs.requires_grad_(True)  # so the first layer's checkpoint is part of the graph and runs its backward
        # autocast: the LoRA (fp32 weights, for precise updates) runs in bf16. Without it PEFT copies every input
        # to fp32 to meet the LoRA weights, 360 MB for one MLP input at 10k tokens (21.11)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            hidden = decoder(inputs_embeds=inputs).last_hidden_state[0]
        return answer_loss(head, hidden[start - 1:-1].float().cpu(), x[0, start:])

    out = a.out or DATA / f"lora-{data.stem.removeprefix('distill-')}"
    if val:  # the base's own score on the held-out examples: what the epochs have to beat
        model.eval()
        with torch.no_grad():
            print(f"before training: held-out loss {sum(loss_of(i, s).item() for i, s in val) / len(val):.3f}", flush=True)
    # the first full run (21.11) died on its first step: the held-out pass had left 689 MB reserved and unused
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    for epoch in range(a.epochs if not a.smoke else 1):
        model.train()
        random.Random(epoch).shuffle(train)
        t0, run, done, skipped = time.time(), 0.0, 0, 0
        for i, (ids, start) in enumerate(train, 1):
            t = time.time()
            try:
                loss = loss_of(ids, start)
                (loss / a.accum).backward()
                run += loss.item()
                done += 1
            except torch.OutOfMemoryError:  # a rare one that doesn't fit: skip it, and the gradients it half added
                loss = None
                opt.zero_grad(set_to_none=True)
                skipped += 1
                print(f"epoch {epoch + 1} {i}/{len(train)}: skipped, {len(ids)} tokens didn't fit", flush=True)
            del loss
            torch.cuda.empty_cache()  # cached blocks fragment between examples of different lengths
            if i % a.accum == 0 or i == len(train):
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad(set_to_none=True)
            if a.smoke or i % 10 == 0 or i == len(train):
                print(f"epoch {epoch + 1} {i}/{len(train)}  loss {run / max(1, done):.3f}  {len(ids)} tokens  "
                      f"{time.time() - t:.1f}s  peak {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB  "
                      f"elapsed {(time.time() - t0) / 60:.1f} min", flush=True)
        if skipped:
            print(f"epoch {epoch + 1}: {skipped} skipped for memory", flush=True)
        if val:
            model.eval()
            with torch.no_grad():
                v = sum(loss_of(ids, start).item() for ids, start in val) / len(val)
            torch.cuda.empty_cache()
            print(f"epoch {epoch + 1}: held-out loss {v:.3f}", flush=True)
        if not a.smoke:
            model.save_pretrained(out / f"epoch-{epoch + 1}")
            print(f"saved {out / f'epoch-{epoch + 1}'}", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    sys.exit(main())
