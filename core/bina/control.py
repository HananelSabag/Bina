"""The control room (block D): Bina from the inside, for the admin app (ui/src/Control.tsx).

20.11: "I want an app for her brain, like an admin: you have a terminal, I don't." Everything here
reads what's already written down (the store, the call log, the evals, security.log) or the live
model; server.py serves it under /api/control. The switches it adds are few and the user's own:
a tool on or off, the home network open or closed, an eval run. Their state lives in
<data>/control.json, outside the repo.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bina import calllog, models
from bina.gpuwatch import DEFAULT_GAMES

SUITES = ("tools", "assistant", "memory")


# --- the switches -------------------------------------------------------------------------------

@dataclass
class ControlState:
    """<data>/control.json: tools turned off, the home network when it was set here (it then wins over
    bina.toml), and the games that take the GPU from Bina by themselves (gpuwatch.py)."""
    path: Path
    disabled_tools: set[str] = field(default_factory=set)
    home_network: bool | None = None
    games: list[str] = field(default_factory=lambda: list(DEFAULT_GAMES))

    @classmethod
    def load(cls, data_dir: Path) -> ControlState:
        path = data_dir / "control.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        home = raw.get("home_network")
        games = raw.get("games")
        games = [str(g) for g in games] if isinstance(games, list) else list(DEFAULT_GAMES)
        return cls(path, set(raw.get("disabled_tools") or []), home if isinstance(home, bool) else None, games)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"disabled_tools": sorted(self.disabled_tools), "home_network": self.home_network,
                                         "games": self.games}, ensure_ascii=False, indent=1), encoding="utf-8")


# --- security.log, in plain words ---------------------------------------------------------------

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:,\d+)? (.*)$")
KINDS = [  # (what the line starts with or contains, a Hebrew label, how it should look)
    ("paired", "מכשיר חובר", "ok"), ("device ", "מכשיר נותק", "warn"), ("refused", "נחסם", "bad"),
    ("auth failure", "ניסיון כושל", "bad"), ("locked", "נחסם לזמן מה", "bad"), ("approval:", "אישור", ""),
    ("ran without a card", "קריאה בלבד", ""), ("memory suggestion", "זיכרון", ""), ("camera", "מצלמה", "warn"),
    ("search key", "מפתח חיפוש", ""), ("network", "רשת", "warn"), ("tool ", "כלי", "warn"),
]


def security_events(log_dir: Path, limit: int = 80) -> list[dict[str, Any]]:
    """The last lines of security.log, newest first, each with a Hebrew label."""
    try:
        lines = (log_dir / "security.log").read_text(encoding="utf-8", errors="replace").splitlines()[-limit * 3:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        m = LINE.match(line)
        if not m:
            continue
        text = m.group(2)
        kind, tone = next(((label, t) for key, label, t in KINDS if text.startswith(key) or key in text[:40]), ("אירוע", ""))
        out.append({"at": time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")), "kind": kind, "tone": tone,
                    "text": text[:300]})
        if len(out) >= limit:
            break
    return out


# --- the call log --------------------------------------------------------------------------------

def _preview(content: Any, n: int) -> str:
    if isinstance(content, list):  # content parts (an image and text)
        content = " ".join(p.get("text", "[image]") for p in content if isinstance(p, dict))
    return str(content or "")[:n]


def recent_calls(folder: Path, limit: int = 40) -> list[dict[str, Any]]:
    """The newest model calls, newest first: what was new in the prompt, what came back, and the numbers."""
    rows = calllog.read(folder)[-limit:]
    out = []
    for r in reversed(rows):
        stats, resp = r.get("stats") or {}, r.get("response") or {}
        out.append({
            "at": r.get("ts"), "conversation_id": r.get("conversation_id"), "step": r.get("step"),
            "profile": r.get("profile"), "think": r.get("think"), "kind": stats.get("kind") or "chat",
            "stopped": r.get("stopped"), "finish": stats.get("finish_reason"),
            "prompt_tokens": stats.get("prompt_tokens"), "cached_tokens": stats.get("cached_tokens"),
            "output_tokens": stats.get("output_tokens"), "tps": stats.get("tokens_per_second"), "wall_s": stats.get("wall_s"),
            "new": [{"role": m.get("role"), "text": _preview(m.get("content"), 600)} for m in (r.get("messages") or [])[-4:]],
            "answer": _preview(resp.get("content"), 2000), "reasoning": _preview(resp.get("reasoning"), 1200),
            "tool_calls": [{"name": c.get("name"), "arguments": str(c.get("arguments", ""))[:600]}
                           for c in resp.get("tool_calls") or []],
        })
    return out


# --- the evals -----------------------------------------------------------------------------------

def evals_summary(results: Path) -> dict[str, Any]:
    """The latest day's full results (not a subset or a "before" file): right / total and what went wrong."""
    days = sorted((d for d in results.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", d.name)),
                  reverse=True) if results.is_dir() else []
    for day in days:
        runs = []
        for model in ("smart", "fast"):
            for suite in SUITES:
                p = day / f"{model}-{suite}.json"
                if not p.exists():
                    continue
                try:
                    rows = json.loads(p.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                bad = [{"case": r["case"], "problem": str(r.get("problem") or "")[:200],
                        "said": (r.get("content") or json.dumps(r.get("calls"), ensure_ascii=False))[:200]}
                       for r in rows if not r.get("ok")]
                runs.append({"model": model, "suite": suite, "right": sum(bool(r.get("ok")) for r in rows), "total": len(rows),
                             "median_s": round(statistics.median(r["wall_s"] for r in rows), 1) if rows else None,
                             "failed": bad[:12], "at": p.stat().st_mtime})
        if runs:
            return {"day": day.name, "runs": runs}
    return {"day": None, "runs": []}


class EvalRunner:
    """One eval run at a time, started from the control room: evals/run.py on the default model,
    one rep. It waits whenever the user is chatting (run.py does), and its output goes to a log."""

    def __init__(self, log_dir: Path) -> None:
        self.log = log_dir / "evals-run.log"
        self.proc: subprocess.Popen | None = None
        self.started: float | None = None
        self.profile = ""

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, profile: str) -> None:
        if self.running():
            raise RuntimeError("an eval run is already going")
        self.log.parent.mkdir(parents=True, exist_ok=True)
        out = self.log.open("w", encoding="utf-8")
        # the core's own interpreter (the project's venv): evals/run.py finds the bina package there
        self.proc = subprocess.Popen(
            [sys.executable, "-u", str(models.REPO_ROOT / "evals" / "run.py"), "--models", profile, "--reps", "1"],
            cwd=models.REPO_ROOT, stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out.close()  # the child has its own handle
        self.started, self.profile = time.time(), profile

    def state(self) -> dict[str, Any]:
        tail = ""
        try:
            tail = "\n".join(self.log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:])
        except OSError:
            pass
        code = self.proc.poll() if self.proc else None
        return {"running": self.running(), "started": self.started, "profile": self.profile,
                "exit_code": code, "tail": tail if self.proc else ""}
