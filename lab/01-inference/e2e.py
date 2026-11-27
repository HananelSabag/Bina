"""End-to-end check of a model profile through the real server, the way Bina will use it.

Starts llama-server for each profile, then measures:
  1. load time and VRAM
  2. a short Hebrew writing task
  3. tool calls with relative dates ("tomorrow at five", "in two weeks"...)
  4. prefix caching: the same long system prompt twice

The server is stopped at the end. Only one profile runs at a time (both don't fit on the GPU).

    uv run lab/01-inference/e2e.py              # fast
    uv run lab/01-inference/e2e.py smart
    uv run lab/01-inference/e2e.py fast smart
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from bina import models

SYSTEM = "You are Bina, a concise personal assistant. Answer in the user's language."
NOW = "Current local time: Tuesday 2026-11-17 21:30."

TOOLS = [{
    "type": "function",
    "function": {
        "name": "create_reminder",
        "description": "Create a reminder for the user at a specific local date and time.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "What to remind about"},
                "when": {"type": "string", "description": "Local datetime, ISO 8601 (YYYY-MM-DDTHH:MM)"},
            },
            "required": ["text", "when"],
        },
    },
}]

# (request, expected "when" given NOW)
REMINDERS = [
    ("תזכיר לי מחר בחמש להתקשר לאמא", "2026-11-18T17:00"),
    ("תזכיר לי ביום חמישי בשמונה בבוקר לקנות חלב", "2026-11-19T08:00"),
    ("תזכיר לי בעוד שעה לכבות את הדוד", "2026-11-17T22:30"),
    ("תזכיר לי בעוד שבועיים לחדש את הביטוח של הרכב", "2026-12-01T21:30"),
]

# Stand-in for a realistic system prompt: ~2,600 tokens of tool descriptions.
LONG_TOOLS = "\n".join(
    f"- tool_{i}: Handles task number {i} for the user, such as managing notes, files, reminders and "
    f"messages. Arguments: name (string), amount (integer), urgent (optional boolean)."
    for i in range(60)
)


def http(url: str, body: dict | None = None, timeout: float = 600) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def vram_used_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip())


def chat(m: models.ModelProfile, messages: list[dict], **extra) -> dict:
    body = {"messages": messages, "temperature": 0.3, "max_tokens": 400,
            "chat_template_kwargs": {"enable_thinking": False}, **extra}
    t0 = time.time()
    d = http(f"{m.base_url}/chat/completions", body)
    d["_wall"] = time.time() - t0
    return d


def speed(d: dict) -> str:
    t, u = d["timings"], d["usage"]
    return (f"[prompt {u['prompt_tokens']} tok @ {t['prompt_per_second']:.0f} tok/s | "
            f"output {u['completion_tokens']} tok @ {t['predicted_per_second']:.1f} tok/s | {d['_wall']:.1f}s]")


def wait_ready(m: models.ModelProfile, proc: subprocess.Popen, log: Path, deadline_s: float = 300) -> None:
    t_end = time.time() + deadline_s
    while time.time() < t_end:
        try:
            if http(f"{m.root_url}/health", timeout=2).get("status") == "ok":
                return
        except Exception:
            pass
        if proc.poll() is not None:
            raise SystemExit(f"llama-server exited while loading, see {log}")
        time.sleep(0.5)
    raise SystemExit(f"llama-server not ready after {deadline_s:.0f}s, see {log}")


def tool_args(d: dict) -> dict | None:
    """The first tool call's arguments, or None if the model didn't produce a usable one."""
    calls = d["choices"][0]["message"].get("tool_calls") or []
    try:
        args = json.loads(calls[0]["function"]["arguments"]) if calls else None
    except json.JSONDecodeError:
        return None
    return args if isinstance(args, dict) else None


def run(reg: models.Registry, profile: str) -> None:
    m = reg.get(profile)
    log = Path(tempfile.gettempdir()) / f"bina-e2e-{profile}.log"
    before = vram_used_mib()
    t0 = time.time()
    with log.open("wb") as f:
        proc = subprocess.Popen(reg.server_command(profile), stdout=f, stderr=subprocess.STDOUT)
        try:
            wait_ready(m, proc, log)
            print(f"===== {profile}: ready in {time.time() - t0:.1f}s | "
                  f"VRAM {before} -> {vram_used_mib()} MiB (of 6144)")

            print("\n-- Hebrew writing")
            d = chat(m, [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": "כתוב הודעה קצרה ומנומסת לבעל הבית שהמזגן בדירה הפסיק לעבוד, ותשאל מתי אפשר לתקן."}])
            print(d["choices"][0]["message"]["content"].strip())
            print(speed(d))

            print("\n-- Tool calls (the model only *asks*; nothing is executed here)")
            ok = 0
            for ask, expected in REMINDERS:
                d = chat(m, [{"role": "system", "content": f"{SYSTEM} {NOW}"}, {"role": "user", "content": ask}],
                         tools=TOOLS)
                args = tool_args(d) or {}
                good = args.get("when") == expected
                ok += good
                print(f"   {'OK ' if good else 'BAD'} {d['_wall']:4.1f}s  {ask}  ->  {args or '(no tool call)'}")
            print(f"   {ok}/{len(REMINDERS)} correct")

            print("\n-- Prefix cache (same ~2,600-token system prompt, two different questions)")
            system = f"{SYSTEM}\n\nAvailable tools:\n{LONG_TOOLS}"
            for q in ["מה אתה יודע לעשות? משפט אחד.", "תן לי טיפ אחד לפרודוקטיביות."]:
                d = chat(m, [{"role": "system", "content": system}, {"role": "user", "content": q}], max_tokens=60)
                t = d["timings"]
                print(f"   processed {t.get('prompt_n')} of {d['usage']['prompt_tokens']} prompt tokens "
                      f"(reused {t.get('cache_n')}), prefill {t['prompt_ms'] / 1000:.1f}s")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()  # never leave a server holding the GPU
                proc.wait()
    print()


def main() -> None:
    reg = models.load()
    for profile in sys.argv[1:] or ["fast"]:
        run(reg, profile)


if __name__ == "__main__":
    main()
