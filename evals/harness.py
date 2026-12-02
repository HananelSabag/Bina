"""What every eval shares: synthetic conversations with a fixed "now", sent the way the core sends
them (Bina's system prompt, the real tool list, chat.build_prompt, chat.SAMPLING), a polite wait
while the user is chatting, and the checks.

A check takes (tool calls, answer text) and returns None when the answer is right, else a short
reason. Only the model's next step is judged; no tool ever runs.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bina import chat, config, models

NOW = datetime(2026, 11, 19, 17, 52).timestamp()  # Thursday: relative dates have one right answer
# the core's database (bina.toml / BINA_AI_HOME): only read, to see whether the user is chatting
DB = config.load(models.load()).db_path

Check = Callable[[list[dict], str], "str | None"]
Case = tuple[str, list[dict], Check]


# --- building conversations ------------------------------------------------------------------

def user(text: str) -> dict:
    return {"role": "user", "content": text, "created_at": NOW}


def asked(name: str, args: dict, call_id: str = "call_1") -> dict:
    return {"role": "assistant", "content": "",
            "meta": {"tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(args, ensure_ascii=False)}]}}


def result(text: str, call_id: str = "call_1") -> dict:
    return {"role": "tool", "content": text, "meta": {"tool_call_id": call_id}}


def said(text: str) -> dict:
    return {"role": "assistant", "content": text}


# --- checks ----------------------------------------------------------------------------------

def calls(name: str, *preds: Callable[[dict], bool]) -> Check:
    def check(cs: list[dict], content: str) -> str | None:
        if not cs:
            return "no tool call"
        if cs[0]["name"] != name:
            return f"called {cs[0]['name']} instead of {name}"
        if not all(p(cs[0]["args"]) for p in preds):
            return f"wrong arguments {cs[0]['args']}"
        return None
    return check


def calls_any(*names: str) -> Check:
    def check(cs: list[dict], content: str) -> str | None:
        if not cs:
            return "no tool call"
        return None if cs[0]["name"] in names else f"called {cs[0]['name']}, expected one of {names}"
    return check


def answers(pattern: str | None = None) -> Check:
    """An answer in words, no tool; optionally matching a pattern."""
    def check(cs: list[dict], content: str) -> str | None:
        if cs:
            return f"called {cs[0]['name']} but shouldn't use a tool"
        if pattern and not re.search(pattern, content):
            return f"answer doesn't match /{pattern}/"
        return None
    return check


def all_of(*checks: Check) -> Check:
    def check(cs: list[dict], content: str) -> str | None:
        for c in checks:
            if problem := c(cs, content):
                return problem
        return None
    return check


def either(*checks: Check) -> Check:
    """Right if any of the checks passes (e.g. a tool that computes it, or the right answer outright)."""
    def check(cs: list[dict], content: str) -> str | None:
        problems = [c(cs, content) for c in checks]
        return None if any(p is None for p in problems) else " / ".join(p for p in problems if p)
    return check


def has(word: str, key: str = "text") -> Callable[[dict], bool]:
    return lambda a: word in str(a.get(key, ""))


def when_is(expected: str) -> Callable[[dict], bool]:
    def ok(args: dict) -> bool:
        try:
            return datetime.fromisoformat(str(args.get("when", "")).strip()).strftime("%Y-%m-%dT%H:%M").startswith(expected)
        except ValueError:
            return False
    return ok


# --- running ---------------------------------------------------------------------------------

def post(url: str, body: dict, timeout: float = 600) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def user_is_chatting(base: str) -> bool:
    """Someone wrote to Bina or ran a tool in the last two minutes, or the model is busy right now."""
    if DB.exists():
        db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        last = 0.0
        for table, col in (("messages", "created_at"), ("tool_runs", "updated_at")):  # a direct run writes no message
            try:
                last = max(last, db.execute(f"SELECT MAX({col}) FROM {table}").fetchone()[0] or 0)
            except sqlite3.OperationalError:  # a database from before tool_runs
                pass
        db.close()
        if time.time() - last < 120:
            return True
    try:
        return any(s.get("is_processing") for s in json.loads(urllib.request.urlopen(f"{base}/slots", timeout=3).read()))
    except (urllib.error.URLError, OSError):
        return False


@dataclass(frozen=True)
class Setup:
    """How the core runs this profile (models.toml), so a model is measured the way the user gets it."""
    think: bool = False
    sampling: tuple[tuple[str, float], ...] = ()
    ctx: int = 32768


def ask(base: str, history: list[dict], system: str, tools: list[dict], setup: Setup = Setup()) -> dict:
    """One model step, exactly as the core would send it. Returns calls, content, reasoning, timing."""
    think = setup.think
    body = {"messages": chat.build_prompt(history, setup.ctx, system, think, tools), "tools": tools,
            # the core's own limits: 1,200 cut every page make_page wrote (20.11)
            "max_tokens": chat.MAX_THINKING_TOKENS if think else chat.MAX_ANSWER_TOKENS, **(dict(setup.sampling) or chat.SAMPLING[think]),
            **({"thinking_budget_tokens": chat.THINKING_BUDGET} if think else {}),
            "chat_template_kwargs": {"enable_thinking": think}}
    t0 = time.time()
    d = post(f"{base}/v1/chat/completions", body)
    msg = d["choices"][0]["message"]
    calls_made = []
    content = chat.strip_echo(msg.get("content") or "")
    raw_calls = [c["function"] for c in msg.get("tool_calls") or []]
    if not raw_calls and ("tool" in content or "(" in content):  # a call written as text: the core reads it too
        content, raw_calls = chat.rescue_text_calls(content, {t["function"]["name"] for t in tools})
    for c in raw_calls:
        try:
            args = json.loads(c["arguments"])
        except json.JSONDecodeError:
            args = {"_raw": c["arguments"]}
        calls_made.append({"name": c["name"], "args": args})
    return {"calls": calls_made, "content": content, "reasoning": msg.get("reasoning_content") or "",
            "wall_s": round(time.time() - t0, 1), "tokens": d.get("usage", {}).get("completion_tokens")}


def run_cases(base: str, cases: list[Case], system: str, tools: list[dict], reps: int,
              wait: Callable[[], None] = lambda: None, label: str = "", setup: Setup = Setup()) -> list[dict]:
    rows = []
    for name, history, check in cases:
        for rep in range(reps):
            for attempt in range(4):  # the model may be swapped away mid-run (the user picked another one)
                wait()
                try:
                    r = ask(base, history, system, tools, setup)
                    break
                except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                    print(f"  retrying after: {e}", flush=True)
                    time.sleep(10)
            else:
                raise RuntimeError(f"{name}: the model didn't answer four times")
            problem = check(r["calls"], r["content"])
            rows.append({"case": name, "rep": rep, "ok": problem is None, "problem": problem, **r})
            shown = ", ".join(f"{c['name']}({json.dumps(c['args'], ensure_ascii=False)})" for c in r["calls"]) \
                or r["content"].replace("\n", " ")[:90]
            print(f"{label}{'OK ' if problem is None else 'BAD'} {name:28} {r['wall_s']:5.1f}s  {shown}"
                  + (f"\n    -> {problem}" if problem else ""), flush=True)
    return rows
