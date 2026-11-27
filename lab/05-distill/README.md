# Lab 05: fast learns from smart (stage 5)

**The goal.** fast (Qwen3.5-4B) answers in about a second, and smart (Qwen3.6-35B-A3B) in about ten.
fast already gets most things right, but not all: 48 of 58 tool calls, against smart's 57. Hebrew
explanations are its weakest spot. A LoRA trained on smart's own good work, on our tools and in
Hebrew, should close most of that gap. Then quick tasks can go to fast and leave smart free.

## Step 1: the data (done, 21.11)

`make_dataset.py` reads the call log and keeps smart's calls that are worth learning from:
- finished on their own (not stopped, not cut at the length limit);
- tool calls that pass today's tool schemas;
- no answer that claims an action without a tool;
- no memory reviews, no duplicates.

The first run (21.11) turned 218 calls into 178 examples: 84 with tool calls, 94 answers.

The output is `<data>/training/distill-<date>.jsonl` in chat format, plus `tools.json` with the tool
list. These are the user's real conversations, so they never go into the repo.

178 examples is a start, not enough. Each week of use adds more. The eval cases' prompts, answered by
smart, add synthetic ones without anything personal.

## Step 2: the training (done, 21.11)

`train.py`, in its own venv (`D:/AI/train/.venv`: torch 2.14 + CUDA 13, transformers 5.23, peft,
bitsandbytes, triton-windows + flash-linear-attention). The base is Qwen/Qwen3.5-4B in Hugging Face
format (9.3 GB, every file checked by SHA-256). Bina has to be in game mode while it runs.

**The run:** 176 examples, 4 dropped as too long, 16 held out, 149 learned from, 2 epochs. About 24 s
per example, 61 minutes per epoch, a 3.95 GiB peak, nothing skipped.

| | held-out loss | training loss |
|---|---|---|
| before | 1.193 | |
| epoch 1 | 1.010 | 0.807 |
| epoch 2 | 1.006 | 0.549 |

Epoch 1 did nearly all the learning. In epoch 2 the training loss kept falling and the held-out loss
barely moved: the start of memorizing. Two epochs is the limit on this much data.

**What it took to fit 6 GB.** The first attempt peaked at 11.6 GB for one example, and Windows spilled the
rest into system RAM at 20 minutes per example. Each step below is in `train.py` with its reason:
1. **Not `prepare_model_for_kbit_training`.** It made everything that isn't 4-bit fp32: the 248k-word
   table, and with it the whole residual stream.
2. **The word table on the CPU.** It's 1.27 GB, needed only for the input lookup and for the head on the
   ~75 answer tokens.
3. **Checkpoints in CPU RAM.** `OffloadedCheckpoint` keeps one layer at a time on the GPU, and the MLP runs
   2048 tokens at a time inside it.
4. **bf16 autocast.** Without it, PEFT copies every input to fp32 to meet the fp32 LoRA weights.
5. **No LoRA dropout.** Its copies of each input cost hundreds of MB.
6. **flash-linear-attention for the 24 DeltaNet layers.** The pure-PyTorch fallback loops in Python.
7. **A memory cap below the card.** Out of memory is an error, not a crawl. Cached memory is freed between
   examples: the first full run died of fragmentation.
8. **The loss only on smart's answer.** The prompt (system prompt + 27 tool schemas, about 7k tokens) is
   context, not something to learn.

**Shipping it:** `convert_lora_to_gguf.py` (llama.cpp b12359, the same build Bina runs) turns the adapter
into a 65 MB GGUF. The profile `fast-tuned` in `models/models.toml` is fast's own file plus `--lora`,
so nothing is re-quantized and the comparison is fair. The adapter stays in the data folder: it learned
from the user's conversations.

**Evals (21.11, the same day, two reps of each case):**

| suite | fast | fast-tuned |
|---|---|---|
| tools | **73/96** | 65/96 |
| assistant | **28/36** | 27/36 |
| memory | 22/22 | 22/22 |
| median time | **0.9 s** | 1.3 s |

**It doesn't ship.** It got better at what the data had plenty of: reminders at a time, the calendar. It got
worse at what the data never showed: "write a note" became `remember` (0/2), "delete the note" stopped at
`find_notes` (0/2), and "send me the file" became `read_file` (0/2). The cause is the data, not the
training. Of the 82 answers with a tool call, `run_command` was 28, `search_files` 15 and the camera 9, while
`add_note` and `delete_note` were 0. The conversations so far were mostly building and testing Bina, not
everyday use. The held-out loss fell (1.19 to 1.01), but the held-out examples came from the same skewed
data, which is why the evals are the real test.

## Step 3: balanced data (next)

- **Synthetic requests for every tool.** Write fresh ones, never the eval cases (that would grade the
  test on itself). Smart answers them through the core, and only correct tool calls are kept.
- **Cap each tool,** for example at 10 examples, so one tool doesn't take over.
- **Add plain chat in Hebrew** without tools, so it doesn't learn that every message needs a tool.
- **Then the same run** (about 2 hours) **and the same evals.** It ships only if it beats fast.


## What we learn

What distillation is and why it works with little data; LoRA versus full fine-tuning; why QLoRA fits
a 4B model into 6 GB; overfitting on 178 examples, and how the evals catch it.
