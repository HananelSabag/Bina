"""What does the model actually read? Print the full prompt text that llama-server builds.

A chat request is a list of messages plus (optionally) a list of tools. The model never sees
JSON: llama-server renders everything through the model's chat template into one long string
of text, and that string is what gets tokenized. This script asks the server for that string
(the /apply-template endpoint) without running the model.

Start a server first (`uv run bina serve fast`), then:

    uv run lab/01-inference/prompt.py                    # a plain question
    uv run lab/01-inference/prompt.py --tools            # the same question with one tool
    uv run lab/01-inference/prompt.py --tools --think    # ...and with thinking enabled
"""

from __future__ import annotations

import argparse
import json
import urllib.request

from bina import models

TOOL = {
    "type": "function",
    "function": {
        "name": "get_time",
        "description": "Current local date and time.",
        "parameters": {"type": "object", "properties": {}},
    },
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?", default="מה השעה?")
    ap.add_argument("--profile", default="fast")
    ap.add_argument("--tools", action="store_true", help="include one tool in the request")
    ap.add_argument("--think", action="store_true", help="render with thinking enabled")
    args = ap.parse_args()
    m = models.load().get(args.profile)

    body = {
        "messages": [
            {"role": "system", "content": "You are Bina, a concise personal assistant."},
            {"role": "user", "content": args.question},
        ],
        "chat_template_kwargs": {"enable_thinking": args.think},
    }
    if args.tools:
        body["tools"] = [TOOL]

    req = urllib.request.Request(f"{m.root_url}/apply-template", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        prompt = json.load(resp)["prompt"]

    print(prompt)
    print(f"\n--- {len(prompt)} characters. Everything above, and only that, is what the model reads. ---")


if __name__ == "__main__":
    main()
