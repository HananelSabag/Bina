"""Every model call, written down (decision 6): what was sent, what came back, how long it took.

The raw material for evals (phase 3: real requests become test cases) and for training data
(phase 5: smart's good answers teach fast). One JSON line per call, in
<data>/logs/calls/YYYY-MM.jsonl. The system prompt and the tool list are the same in nearly every
call, so each is stored once, by hash, in logs/calls/prompts/, and a line only names the hash.

It's personal (whole conversations), so it lives in the data folder, outside the repo, like
bina.db. `bina.toml [core] log_calls = false` turns it off.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any


def without_images(messages: list[dict]) -> list[dict]:
    """The messages with each image's data URL replaced by a short placeholder: a photo is ~200KB of
    base64, and it would be written again in every line of the conversation. The image itself is
    still on disk; the message next to it names its path."""
    out = []
    for m in messages:
        if isinstance(m.get("content"), list):
            parts = [{"type": "image_url", "image_url": {"url": f"(image, {len(p['image_url']['url']):,} chars of data URL)"}}
                     if p.get("type") == "image_url" else p for p in m["content"]]
            m = {**m, "content": parts}
        out.append(m)
    return out


class CallLog:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.prompts = folder / "prompts"
        self._known: set[str] = set()
        self._month = ""
        self._seen: OrderedDict[str, list[bytes]] = OrderedDict()

    def _stored(self, text: str) -> str:
        """The hash of a text, stored once under prompts/<hash>.txt."""
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        if h not in self._known:
            self.prompts.mkdir(parents=True, exist_ok=True)
            path = self.prompts / f"{h}.txt"
            if not path.exists():
                path.write_text(text, encoding="utf-8")
            self._known.add(h)
        return h

    def write(self, *, conversation_id: str, step: int, profile: str, think: bool, messages: list[dict],
              tools: list[dict] | None, content: str, reasoning: str, tool_calls: list[dict], stats: dict,
              stopped: bool, standalone: bool = False) -> None:
        """`standalone`: a call beside the conversation rather than a step of it (a memory review:
        the conversation plus a message from the app). Written in full, and the conversation's own
        lines go on as if it weren't there."""
        system = messages[0]["content"] if messages and messages[0].get("role") == "system" else ""
        body = without_images(messages[1:] if system else messages)
        month = time.strftime("%Y-%m")
        if month != self._month:
            self._seen.clear()
            self._month = month
        after = 0
        if not standalone:
            # A context window can drop old messages without getting shorter.
            fingerprints = [
                hashlib.blake2s(json.dumps(m, ensure_ascii=False, sort_keys=True).encode("utf-8"),
                                digest_size=16).digest()
                for m in body
            ]
            for before, current in zip(self._seen.get(conversation_id, []), fingerprints):
                if before != current:
                    break
                after += 1
        record: dict[str, Any] = {
            "ts": round(time.time(), 3), "conversation_id": conversation_id, "step": step, "profile": profile,
            "think": think, "system": self._stored(system), "tools": self._stored(json.dumps(tools, ensure_ascii=False)) if tools else None,
            "after": after, "messages": body[after:],
            "response": {"content": content, "reasoning": reasoning, "tool_calls": tool_calls},
            "stats": stats, "stopped": stopped, **({"standalone": True} if standalone else {}),
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        with (self.folder / f"{month}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        if not standalone:
            self._seen[conversation_id] = fingerprints
            self._seen.move_to_end(conversation_id)
            if len(self._seen) > 32:
                self._seen.popitem(last=False)

    def system_prompt(self, h: str) -> str:
        return (self.prompts / f"{h}.txt").read_text(encoding="utf-8")


def full_prompts(rows: list[dict]) -> list[dict]:
    """The same rows with each one's whole message list put back together from the lines before it."""
    so_far: dict[str, list[dict]] = {}
    out = []
    for r in rows:
        prev = so_far.get(r["conversation_id"], [])
        msgs = prev[:r.get("after", 0)] + r["messages"]
        if not r.get("standalone"):  # a memory review is complete on its own and isn't the conversation's prefix
            so_far[r["conversation_id"]] = msgs
        out.append({**r, "messages": msgs, "after": 0})
    return out


def read(folder: Path, month: str | None = None) -> list[dict]:
    """The calls of one month (YYYY-MM; the latest when not given), oldest first."""
    files = sorted(folder.glob("*.jsonl"))
    if month:
        files = [f for f in files if f.stem == month]
    if not files:
        return []
    return [json.loads(line) for line in files[-1].read_text(encoding="utf-8").splitlines() if line.strip()]
