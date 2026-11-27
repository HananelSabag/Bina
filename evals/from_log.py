"""Real requests → draft eval cases. Reads the call log (<data>/logs/calls) and prints, for each
user message, what the model did with it (the tools it called, or the start of its answer), as a
draft case to copy into tool_calls.py or assistant.py after checking it was right.

The log is personal: this prints to the screen only. Rewrite a case in neutral words before it
goes into the repo (no names, numbers, places).

    uv run evals/from_log.py [--month 2026-11] [--last 30]
"""

from __future__ import annotations

import argparse
import json

from bina import calllog, config, models


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", help="YYYY-MM (default: the latest)")
    ap.add_argument("--last", type=int, default=30)
    args = ap.parse_args()
    settings = config.load(models.load())
    rows = [r for r in calllog.read(settings.log_dir / "calls", args.month) if r["step"] == 0 and not r.get("standalone")]
    for r in rows[-args.last:]:
        asked = next((m["content"] for m in reversed(r["messages"]) if m["role"] == "user"), "")
        if isinstance(asked, list):  # a message with images: its text part (the images are placeholders in the log)
            asked = next((p.get("text", "") for p in asked if p.get("type") == "text"), "")
        asked_text = asked.split("]\n", 1)[-1]  # drop the "[sent: ...]" stamp
        calls = r["response"]["tool_calls"]
        did = ", ".join(f"{c['name']}({c['arguments']})" for c in calls) if calls else \
            "answer: " + r["response"]["content"].replace("\n", " ")[:100]
        check = f'calls("{calls[0]["name"]}")' if calls else "answers()"
        print(f"# {r['profile']}{' think' if r['think'] else ''} · {r['stats'].get('wall_s', '?')}s · {did}")
        print(f'("real.?", [user({json.dumps(asked_text, ensure_ascii=False)})], {check}),\n')


if __name__ == "__main__":
    main()
