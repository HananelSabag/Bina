"""Replay a real conversation where thinking ran away, with today's settings and with the fix.

On 19.11 fast thought for 146s, 94s and then 16,384 tokens (283s) with no answer: the reasoning
was one loop ("Wait, I need to check the Limits you must respect" ×112). This replays those turns:

  now  - what the core sent: temperature 0.7, server defaults (min_p 0.05), no presence penalty,
         empty (stopped) answers left in the history; capped at RUNAWAY tokens to save time
  fix  - Qwen's sampling for the mode (presence_penalty 1.5 is there against endless repetition),
         a thinking budget, and stopped empty answers dropped from the history

    uv run lab/01-inference/runaway.py conversation.json out.json [--port 8081]

conversation.json is a dump of the conversation (role, content per message).
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request

from bina import chat

RUNAWAY = 6000  # "now" past this many tokens counts as a runaway (the real ones reached 16,384)
BUDGET = chat.THINKING_BUDGET  # the fix is what the core sends since 19.11
QWEN_THINK, QWEN_PLAIN = chat.SAMPLING[True], chat.SAMPLING[False]

# Result on 19.11 (fast, Qwen3.5-4B): the physics turn looped again with "now" (74% repeated lines,
# 6,000 tokens, no answer) and answered with "fix" in 15s and 37s; the English turn answered either
# way (75s now, 9-62s fix); without thinking, "fix" answers were ~25% shorter with half the English.


def post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=900).read())


def latin_share(text: str) -> float:
    text = re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.S)
    latin, hebrew = len(re.findall(r"[A-Za-z]", text)), len(re.findall(r"[֐-׿]", text))
    return round(latin / max(1, latin + hebrew), 3)


def repetition(text: str) -> float:
    """Share of repeated lines in the reasoning: ~0 for healthy thinking, high for a loop."""
    lines = [l.strip() for l in text.split("\n") if len(l.strip()) > 15]
    return round(1 - len(set(lines)) / len(lines), 2) if lines else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("conversation")
    ap.add_argument("out")
    ap.add_argument("--port", type=int, default=8081)
    ap.add_argument("--reps", type=int, default=2)
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    msgs = json.load(open(args.conversation, encoding="utf-8"))

    def history(upto: int, clean: bool) -> list[dict]:
        h = [{"role": m["role"], "content": m["content"]} for m in msgs[:upto + 1]]
        return [m for m in h if m["content"].strip() or m["role"] == "user"] if clean else h

    def find(prefix: str) -> int:
        return next(i for i, m in enumerate(msgs) if m["role"] == "user" and m["content"].startswith(prefix))

    cases = [("physics", find("ותגיד למה"), True), ("english", find("I waited"), True),
             ("neural", find("תסבירי לי קצת איך"), False)]
    results = []
    for name, idx, think in cases:
        for cfg in ("now", "fix"):
            reps = 1 if (cfg == "now" and think) else args.reps  # the real conversation already ran "now" 3×
            for rep in range(reps):
                body = {"messages": [{"role": "system", "content": chat.SYSTEM_PROMPT}, *history(idx, clean=cfg == "fix")],
                        "chat_template_kwargs": {"enable_thinking": think}}
                if cfg == "now":
                    body |= {"temperature": 0.7, "max_tokens": RUNAWAY if think else chat.MAX_ANSWER_TOKENS}
                else:
                    body |= (QWEN_THINK | {"thinking_budget_tokens": BUDGET, "max_tokens": BUDGET + chat.MAX_ANSWER_TOKENS}) \
                        if think else (QWEN_PLAIN | {"max_tokens": chat.MAX_ANSWER_TOKENS})
                t0 = time.time()
                d = post(f"{base}/v1/chat/completions", body)
                m = d["choices"][0]["message"]
                answer, reasoning = m.get("content") or "", m.get("reasoning_content") or ""
                r = {"case": name, "config": cfg, "rep": rep, "think": think, "wall_s": round(time.time() - t0, 1),
                     "tokens": d["usage"]["completion_tokens"], "finish": d["choices"][0]["finish_reason"],
                     "answered": bool(answer.strip()), "reasoning_chars": len(reasoning), "loop": repetition(reasoning),
                     "latin": latin_share(answer), "answer": answer, "reasoning": reasoning}
                results.append(r)
                print(f"{name:8} {cfg:4} rep{rep} tokens={r['tokens']:5} wall={r['wall_s']:6}s finish={r['finish']:6} "
                      f"answered={r['answered']} loop={r['loop']} latin={r['latin']}", flush=True)
                json.dump(results, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
