"""One raw request to llama-server's OpenAI-compatible API, nothing hidden.

Start a server first (`uv run bina serve fast`), then:

    uv run lab/01-inference/hello.py
    uv run lab/01-inference/hello.py --think          # let the model "think" first
    uv run lab/01-inference/hello.py --profile smart "מה ההבדל בין prefill ל-decode?"
"""

from __future__ import annotations

import argparse
import json
import urllib.request

from bina import models


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?", default="תסביר במשפט אחד מה זה token במודל שפה.")
    ap.add_argument("--profile", default="fast")
    ap.add_argument("--think", action="store_true", help="enable the model's thinking mode")
    ap.add_argument("--max-tokens", type=int, default=2048)
    args = ap.parse_args()
    m = models.load().get(args.profile)

    body = {
        "messages": [
            {"role": "system", "content": "You are Bina, a concise personal assistant. Answer in the user's language."},
            {"role": "user", "content": args.question},
        ],
        "max_tokens": args.max_tokens,
        "temperature": 0.7,
        # Rendered into the model's chat template: Qwen templates open a <think> block unless this is false.
        "chat_template_kwargs": {"enable_thinking": args.think},
    }
    req = urllib.request.Request(
        f"{m.base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        data = json.load(resp)

    msg = data["choices"][0]["message"]
    if msg.get("reasoning_content"):
        print(f"--- reasoning ({len(msg['reasoning_content'])} chars) ---\n{msg['reasoning_content'][:600]}\n")
    print(f"--- answer ---\n{msg['content']}\n")

    t, u = data.get("timings", {}), data["usage"]
    print(f"prompt: {u['prompt_tokens']} tokens @ {t.get('prompt_per_second', 0):.0f} tok/s (prefill)")
    print(f"output: {u['completion_tokens']} tokens @ {t.get('predicted_per_second', 0):.1f} tok/s (decode)")
    print(f"finish_reason: {data['choices'][0]['finish_reason']}")


if __name__ == "__main__":
    main()
