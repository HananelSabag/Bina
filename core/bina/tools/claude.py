"""ask_claude (21.11): Bina asks Claude, through the Claude Code CLI on this computer. It runs on the user's own
Claude subscription: no API key, no card.

- **One ongoing conversation,** just for Bina and Claude. The first question starts a session with a fixed id
  (saved in <data>/claude-room/session.json), and later ones resume it, so Claude remembers what Bina asked
  before. The user can open it with `claude --resume` inside <data>/claude-room.
- **Claude only answers, never acts.**
  - No tools (`--tools ""`).
  - None of the user's MCP connectors (`--strict-mcp-config`).
  - None of the user's settings or hooks (`--setting-sources project`, in an empty folder).
- **Every question waits for the user's approval:** it spends the user's weekly Claude quota, and the card says so.
- **The answer is outside content,** fenced like a web page.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

from bina.tools import Context, Level, Preview, Result, Tool, ToolError

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TIMEOUT_S = 180
ROLE = ("You are Claude, answering questions from Bina (בינה), the user's personal assistant. She runs locally on a "
        "small model and asks you when something is beyond her; she relays your answer to the user. Answer in "
        "Hebrew, clearly and briefly, with the reasoning the question needs. You have no tools in this conversation.")


def find_cli() -> Path | None:
    """The Claude Code CLI: on PATH, or where its installer puts it (the core's logon task may not have it on PATH)."""
    found = shutil.which("claude")
    if found:
        return Path(found)
    for p in (Path.home() / ".local" / "bin" / "claude.exe", Path.home() / ".local" / "bin" / "claude"):
        if p.is_file():
            return p
    return None


class AskClaude(BaseModel):
    question: str = Field(min_length=5, max_length=4000,
                          description="The whole question, self-contained: Claude doesn't see this conversation. Include "
                                      "what's needed to answer; leave out personal details that aren't")


def _room(ctx: Context) -> Path:
    if ctx.data_dir is None:
        raise ToolError("no data folder for the conversation with Claude")
    room = ctx.data_dir / "claude-room"
    room.mkdir(parents=True, exist_ok=True)
    return room


def _ask(exe: Path, room: Path, question: str) -> tuple[str, str]:
    """(answer, session id). The session file is written only after an answer, so a failed first try (not signed
    in) doesn't leave an id the CLI already holds."""
    state = room / "session.json"
    try:
        session = json.loads(state.read_text(encoding="utf-8"))["id"]
        resume = ["--resume", session]
    except (OSError, ValueError, KeyError):
        session = str(uuid.uuid4())
        resume = ["--session-id", session]
    args = [str(exe), "-p", question, "--output-format", "json", "--tools", "", "--strict-mcp-config",
            "--setting-sources", "project", "--append-system-prompt", ROLE, *resume]
    try:
        p = subprocess.run(args, cwd=room, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=TIMEOUT_S, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise ToolError(f"Claude didn't answer within {TIMEOUT_S} seconds") from None
    try:
        out = json.loads(p.stdout)
    except ValueError:
        raise ToolError(f"Claude's CLI gave no answer: {(p.stderr or p.stdout).strip()[:200]}") from None
    text = str(out.get("result") or "")
    if out.get("is_error"):
        if "authenticat" in text.lower() or "401" in text or "login" in text.lower():
            raise ToolError("Claude's CLI on this computer isn't signed in. Tell the user: open a terminal, run "
                            "`claude`, and sign in (/login) once")
        raise ToolError(f"Claude didn't answer: {text[:200]}")
    state.write_text(json.dumps({"id": out.get("session_id") or session}), encoding="utf-8")
    return text, out.get("session_id") or session


async def ask_claude(a: AskClaude, ctx: Context) -> Result:
    exe = find_cli()
    if exe is None:
        raise ToolError("Claude's CLI isn't installed on this computer")
    answer, _ = await asyncio.to_thread(_ask, exe, _room(ctx), a.question.strip())
    return Result(f"Claude's answer:\n\n{answer}", "Claude ענה", untrusted="Claude's answer")


TOOLS = [
    Tool("ask_claude", "לשאול את Claude",
         "Ask Claude (a much stronger model, through the user's own subscription) when something is beyond you: hard "
         "reasoning, code, a careful explanation, a second opinion; or when the user asks you to ask Claude. Each "
         "question spends the user's weekly Claude quota and waits for approval, so only when it matters. Claude "
         "remembers your earlier questions (one ongoing conversation), but not this one: make the question "
         "self-contained. Relay the answer in your own words.", AskClaude, Level.EXTERNAL, ask_claude,
         lambda a, ctx: Preview(["השאלה תישלח ל-Claude, מהמכסה השבועית שלך:"], code=a.question.strip()), timeout_s=TIMEOUT_S + 20),
]
