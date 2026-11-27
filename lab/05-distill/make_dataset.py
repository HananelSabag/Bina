"""Stage 5, step 1: training data for fast, from smart's own good work (distillation).

Every call smart answered is in the call log (core/bina/calllog.py): the whole prompt (system, tools,
the conversation so far) and what smart wrote back, a reply or tool calls. This picks the ones worth
teaching fast and writes them as chat-format JSONL, ready for a LoRA run (see README.md).

Personal on purpose: these are the user's real conversations, so the output goes to the data folder
(<data>/training/), never into the repo, like the call log itself.

    uv run lab/05-distill/make_dataset.py            # writes <data>/training/distill-<date>.jsonl
    uv run lab/05-distill/make_dataset.py --stats    # only counts, writes nothing

Kept: smart's chat calls that finished on their own (not stopped, not cut at the length limit), with
tool calls that pass the tool schemas today, and not the memory reviews (a different task). Dropped:
answers that claimed an action without a tool (the "I added an alarm" failure), and duplicates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))

from bina import agent, calllog, config, models  # noqa: E402
from bina.tools import default_toolbox  # noqa: E402

CLAIM_ONLY = agent.CLAIM
WEATHER = re.compile(r"מזג|תחזית|weather|forecast|טמפרטור|גשם", re.I)


def keep(row: dict, toolbox) -> tuple[bool, str]:
    stats, resp = row.get("stats") or {}, row.get("response") or {}
    if row.get("profile") != "smart":
        return False, "not smart"
    if stats.get("kind") == "memory_review" or row.get("standalone"):
        return False, "memory review"
    if row.get("stopped"):
        return False, "stopped"
    if stats.get("finish_reason") == "length":
        return False, "cut at the length limit"
    calls = resp.get("tool_calls") or []
    content = resp.get("content") or ""
    if not calls and not content.strip():
        return False, "empty"
    for c in calls:
        if toolbox.check(c.get("id") or "x", c.get("name", ""), c.get("arguments", "")).error:
            return False, "a tool call that doesn't pass today's schemas"
        # the weather has its own tool since 21.11: smart's older web searches for it would teach the old way
        if c.get("name") == "web_search" and WEATHER.search(str(c.get("arguments", ""))):
            return False, "the weather through web_search (weather has its own tool now)"
    if not calls and CLAIM_ONLY.search(content):
        return False, "claims an action without a tool"
    return True, "kept"


def example(row: dict, system_prompts: calllog.CallLog) -> dict:
    """One chat-format example: the messages smart saw, then smart's turn."""
    resp = row["response"]
    messages = [{"role": "system", "content": system_prompts.system_prompt(row["system"])}, *row["messages"]]
    turn: dict = {"role": "assistant", "content": resp.get("content") or ""}
    if resp.get("tool_calls"):
        turn["tool_calls"] = [{"id": c.get("id") or f"call_{i}", "type": "function",
                               "function": {"name": c["name"], "arguments": c["arguments"]}}
                              for i, c in enumerate(resp["tool_calls"])]
    return {"messages": [*messages, turn], "think": bool(row.get("think"))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stats", action="store_true", help="count only")
    args = ap.parse_args()
    registry = models.load()
    settings = config.load(registry)
    folder = settings.log_dir / "calls"
    log = calllog.CallLog(folder)
    toolbox = default_toolbox()
    rows = []
    for month in sorted(p.stem for p in folder.glob("*.jsonl")):
        rows += calllog.full_prompts(calllog.read(folder, month))
    reasons: Counter[str] = Counter()
    seen: set[str] = set()
    out = []
    for r in rows:
        ok, why = keep(r, toolbox)
        if ok:
            ex = example(r, log)
            key = hashlib.sha256(json.dumps(ex["messages"][-2:], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            if key in seen:
                ok, why = False, "duplicate"
            else:
                seen.add(key)
                out.append(ex)
        reasons[why] += 1
    tools = sum(1 for e in out if e["messages"][-1].get("tool_calls"))
    print(f"{len(rows)} calls in the log -> {len(out)} examples ({tools} with tool calls, {len(out) - tools} answers)")
    for why, n in reasons.most_common():
        print(f"  {n:5}  {why}")
    if args.stats or not out:
        return
    target = settings.data_dir / "training"
    target.mkdir(exist_ok=True)
    path = target / f"distill-{date.today():%Y-%m-%d}.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for e in out:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    (target / "tools.json").write_text(json.dumps(toolbox.schemas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {path} and tools.json (the tool list every example was made with)")


if __name__ == "__main__":
    main()
