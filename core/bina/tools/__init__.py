"""Bina's tools: typed arguments, a permission level, and a handler.

Levels (decision 4 in ROADMAP.md):
- read      only looks (notes, reminders, file names and text), or shows the user something in the
            chat (make_page: a page Bina wrote, saved in her own inbox folder). Runs right away.
- write     changes something on this computer (a note, a reminder). Runs only after the user
            approves it in the app: the `bulldog` gate in agent.py.
- external  would leave this computer (email, the cloud: later phases). Approval too.

The approval card never shows the model's own description of an action: `preview` is code that
renders the real arguments, so what the user approves is exactly what runs.

Every tool's schema goes into every request, in a fixed order, so the prompt prefix stays
byte-identical and llama-server's cache keeps working.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from bina.store import Store


class Level(StrEnum):
    READ = "read"
    WRITE = "write"
    EXTERNAL = "external"


class ToolError(Exception):
    """A problem the model should hear about and can fix (no such note, a time in the past...).

    The message is written for the model, in English. A tool the owner also runs straight from the app (direct.py)
    says the same thing to him in Hebrew (`he`), and where the fix is, as the app knows it (`fix`): "settings/<page>",
    "game" (turn game mode off), "form" (fill it in by hand)."""

    def __init__(self, message: str, he: str = "", fix: str = "") -> None:
        super().__init__(message)
        self.he, self.fix = he, fix


@dataclass
class Result:
    text: str  # what the model reads back
    display: str = ""  # one short Hebrew line for the UI ("נמצאו 3 הערות")
    untrusted: str | None = None  # where the text came from, when it's outside content (a file)
    file: dict | None = None  # a file offered to the user: the app shows a download card
    # the same result as facts, for the app's own Hebrew view (runs.py, 2.12): {"kind": "weather", ...}. Never sent
    # to the model: it reads `text`
    data: dict | None = None


@dataclass(frozen=True)
class Preview:
    """What the approval card shows. Hebrew, rendered from the real arguments."""
    lines: list[str]
    code: str | None = None  # shown as-is in monospace: the exact command / URL that will run
    danger: str | None = None  # a red warning on the card (this deletes, sends, installs...)
    needs_code: bool = False  # the card asks for the user's personal code (the camera); the core checks it


@dataclass
class Context:
    store: Store
    conversation_id: str
    now: Callable[[], datetime] = datetime.now
    file_roots: tuple[Path, ...] = ()  # the folders the file tools may look in
    blocked: tuple[Path, ...] = ()  # never readable, even inside a root (Bina's own data)
    reminders_changed: Callable[[dict], Awaitable[None]] | None = None  # tells the clients, wakes the clock
    secrets: Callable[[], dict] | None = None  # keys the user set in the app (data folder, never in the repo)
    inbox: Path | None = None  # where Bina saves what she makes for the user (screenshots), visible on the PC
    data_dir: Path | None = None  # Bina's data folder (ask_claude keeps its conversation there)
    semantic: Any = None  # embed.Semantic: search by meaning, when its model is there (None or not ready: words only)
    # does something on the user's phone (phone.py): (command, what it is in Hebrew) -> "done", "pushed" or an error
    phone: Callable[[dict, str], Awaitable[str]] | None = None
    typed: str = ""  # a run straight from the app (direct.py): the owner's own words, exactly as he typed them


@dataclass(frozen=True)
class Tool:
    name: str
    title: str  # Hebrew, for the UI: "יצירת תזכורת"
    description: str  # for the model: what it does and when to use it
    args: type[BaseModel]
    level: Level
    run: Callable[[Any, Context], Awaitable[Result]]
    preview: Callable[[Any, Context], Preview] | None = None  # required unless level is read
    timeout_s: float = 30
    # for a tool that can change things: True when this particular call can't (decided by code, not
    # the model), so it runs without a card. run_command: read-only commands (computer.read_only)
    safe: Callable[[Any], bool] | None = None
    # a read tool that still asks first when Bina read outside content earlier in this turn: what it
    # makes could be that content's doing (make_page: a page can carry data out in its own address)
    ask_after_outside: bool = False
    # a low-risk change (a reminder, a note, a prepared message, a draft) runs without a card, shown in the chat,
    # unless outside content came into this turn: then someone else's words might be behind it (24.11: the cards
    # were "driving the user crazy", and a morning briefing died waiting for one at 07:05)
    quiet: bool = False

    def schema(self) -> dict:
        params = _strip_titles(self.args.model_json_schema())
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": params}}


def _strip_titles(node: Any) -> Any:
    """pydantic adds a "title" to every field; it's noise for the model and costs tokens."""
    if isinstance(node, dict):
        return {k: _strip_titles(v) for k, v in node.items() if k != "title" or not isinstance(v, str)}
    if isinstance(node, list):
        return [_strip_titles(v) for v in node]
    return node


@dataclass
class Call:
    """One tool call the model asked for, checked against the registry."""
    id: str
    name: str
    arguments: str  # JSON as the model wrote it, normalized when it parses
    tool: Tool | None = None
    args: BaseModel | None = None
    error: str | None = None  # why it can't run: unknown tool, bad arguments


@dataclass
class Toolbox:
    tools: dict[str, Tool] = field(default_factory=dict)
    disabled: set[str] = field(default_factory=set)  # turned off in the control room

    def __post_init__(self) -> None:
        for t in self.tools.values():
            if (t.level != Level.READ or t.ask_after_outside) and t.preview is None:
                raise ValueError(f"tool {t.name} can ask for approval, so it needs a preview for the card")
        self._build()

    def _build(self) -> None:
        # built once per change: the same bytes in every request (prefix cache)
        self.schemas = [t.schema() for t in self.tools.values() if t.name not in self.disabled]

    def set_disabled(self, names: set[str]) -> None:
        """The control room's switches. A tool that's off isn't offered to the model at all (the
        prompt's cached prefix is read again once), and a call to it anyway is refused."""
        self.disabled = {n for n in names if n in self.tools}
        self._build()

    def check(self, call_id: str, name: str, arguments: str) -> Call:
        try:
            raw, problem = json.loads(arguments or "{}"), None
        except json.JSONDecodeError as e:
            raw, problem = None, f"the arguments aren't valid JSON ({e.msg}): {arguments[:200]}"
        if problem is None and not isinstance(raw, dict):
            problem = "the arguments must be a JSON object"
        # What goes into the history is always a JSON object: the chat template renders arguments
        # as one, and anything else would break every later request in this conversation.
        stored = json.dumps(raw, ensure_ascii=False) if isinstance(raw, dict) else "{}"
        tool = self.tools.get(name)
        if tool is None:
            return Call(call_id, name, stored, error=f"there is no tool named {name!r}")
        if name in self.disabled:
            return Call(call_id, name, stored, tool, error=f"the user turned {name} off; say you can't do this "
                        "right now and that it can be turned back on in the control room")
        if problem:
            return Call(call_id, name, stored, tool, error=problem)
        try:
            args = tool.args.model_validate(raw)
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'arguments'}: {err['msg']}" for err in e.errors())
            if any(err["type"] == "string_too_long" for err in e.errors()):
                # 20.11: a whole HTML page sent as a terminal command, twice, two minutes each
                problems += (". Writing it again won't fit either: a page goes through make_page, and long "
                             "text the user asked for goes in your answer")
            return Call(call_id, name, stored, tool, error=f"invalid arguments: {problems}")
        return Call(call_id, name, stored, tool, args)


def default_toolbox() -> Toolbox:
    from bina.tools import calendar, camera, claude, computer, files, mail, memory, notes, pages, phone, reminders, web

    return Toolbox({t.name: t for t in (*notes.TOOLS, *reminders.TOOLS, *calendar.TOOLS, *memory.TOOLS, *files.TOOLS,
                                        *computer.TOOLS, *camera.TOOLS, *web.TOOLS, *pages.TOOLS,
                                        *claude.TOOLS, *mail.TOOLS, *phone.TOOLS)})
