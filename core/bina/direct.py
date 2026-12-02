"""Tools run straight from the app (30.11): the owner picks a tool, says what he needs, and gets its output back,
without a conversation ("I don't want chats: I give a tool a description and it returns the output").

Three ways a tool gets its arguments:
- none   no input at all (a screenshot, the calendar)
- text   what he typed IS the argument, word for word (the command, the search, the question for Claude)
- model  the loaded model fills in the arguments from his description, with only this one tool offered and a call
         required, which small models get right far more often than picking among 33 tools mid-chat
- args   a tap on one thing in another tool's output (a file, an email): read level only, and not in the list

runs.py runs them: a run is kept by the core, so it outlives the sheet it was started from.

The approval gate holds. A write or external tool runs only after the owner sees exactly what will run: with "text",
what he typed and tapped is that; with "model", the app shows the tool's own preview (rendered by code from the real
arguments) and waits for his tap. The block list lives in the previews, so they are built on every run. The camera
still takes the personal code, checked here and never by a model. Every run is written to security.log.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import httpx

from pydantic import ValidationError

from bina import chat
from bina.tools import Context, Level, Preview, Result, Tool, ToolError, Toolbox


@dataclass(frozen=True)
class Entry:
    name: str  # the tool
    group: str  # its section in the app
    mode: str  # "none" | "text" | "model" | "args"
    field: str = ""  # mode "text": the argument the text fills
    hint: str = ""  # the input's placeholder
    label: str = ""  # the run button


CATALOG: tuple[Entry, ...] = (
    Entry("ask_claude", "Claude", "text", "question", "שאלה או משימה מורכבת, במילים שלך", "לשלוח ל-Claude"),
    Entry("take_screenshot", "המחשב", "none", label="לצלם את המסך"),
    Entry("camera_photo", "המחשב", "none", label="לצלם"),
    Entry("search_files", "המחשב", "text", "query", "שם של קובץ, או מילה שמופיעה בו", "לחפש"),
    Entry("run_command", "המחשב", "text", "command", "ipconfig, Get-ChildItem D:\\ …", "להריץ"),
    Entry("system_status", "המחשב", "none", label="לבדוק"),
    Entry("add_reminder", "לזמן", "model", hint="מחר ב-9 להתקשר לבנק", label="לקבוע"),
    Entry("schedule_message", "לזמן", "model", hint="כל יום ב-7:30 בוקר טוב לאשתי", label="לקבוע"),
    Entry("schedule_task", "לזמן", "model", hint="כל בוקר ב-7: יומן, מזג אוויר ומה ללבוש", label="לקבוע"),
    Entry("weather", "מידע", "text", "place", "עיר או מקום", "לבדוק"),
    Entry("web_search", "מידע", "text", "query", "מה לחפש בחדשות ובוויקיפדיה", "לחפש"),
    Entry("fetch_page", "מידע", "text", "url", "כתובת של דף", "לקרוא"),
    Entry("my_calendar", "מידע", "none", label="להציג"),
    Entry("email_search", "מידע", "text", "query", "מה לחפש במייל", "לחפש"),
    Entry("add_note", "זיכרון", "text", "text", "מה לרשום", "לשמור"),
    Entry("find_notes", "זיכרון", "text", "query", "מה לחפש בהערות (ריק: הכל)", "לחפש"),
    Entry("remember", "זיכרון", "text", "text", "מה בינה תזכור עליך", "לזכור"),
    Entry("recall", "זיכרון", "text", "query", "מה לחפש בזיכרון (ריק: הכל)", "לחפש"),
    Entry("make_page", "יצירה", "model", hint="מחשבון משכנתא, רשימת קניות שאפשר לסמן…", label="להכין"),
)
# what a tap on a result opens (a file, an email). Read level, so no card in the chat either; never in the list
FOLLOW_UPS: tuple[Entry, ...] = tuple(Entry(n, "", "args") for n in ("read_file", "share_file", "email_read"))
BY_NAME = {e.name: e for e in (*CATALOG, *FOLLOW_UPS)}
# what can be filled in by hand, in the app's own form, when there's no model to do it
FORMS = frozenset({"add_reminder", "schedule_message", "schedule_task"})

FILL_PROMPT = ("You turn the user's request into exactly one call of the one tool you are given. Fill every argument "
               "from the request; write text the user will read in Hebrew. Don't answer in words: only the tool call.")


class DirectError(Exception):
    """A request the app should show as-is (422), in Hebrew. `fix`: where to put it right (as in ToolError)."""

    def __init__(self, message: str, fix: str = "", detail: str = "") -> None:
        super().__init__(message)
        self.fix, self.detail = fix, detail


def catalog(toolbox: Toolbox, off: bool = False) -> list[dict[str, Any]]:
    """What the app lists: the catalog's tools that exist. The ones switched off in the control room only with `off`,
    marked, so a tap can say why nothing runs."""
    out = []
    for e in CATALOG:
        t = toolbox.tools.get(e.name)
        if t is None or (e.name in toolbox.disabled and not off):
            continue
        field_info = t.args.model_json_schema()["properties"].get(e.field, {}) if e.field else {}
        out.append({**asdict(e), "title": t.title, "level": str(t.level), "off": e.name in toolbox.disabled,
                    "max": field_info.get("maxLength", 0)})
    return out


def entry_tool(toolbox: Toolbox, name: str) -> tuple[Entry, Tool]:
    e, t = BY_NAME.get(name), toolbox.tools.get(name)
    if e is None or t is None:
        raise DirectError("אין כלי כזה באפליקציה")
    if name in toolbox.disabled:
        raise DirectError("הכלי כבוי בחדר הבקרה", fix="on")
    return e, t


def text_args(e: Entry, text: str) -> dict[str, Any]:
    """Modes none and text: the arguments, from what was typed (nothing is guessed)."""
    text = text.strip()
    if e.mode == "none":
        return {}
    return {e.field: text} if text else {}


def needs_ok(t: Tool, args: Any) -> bool:
    """Would the chat have asked first? (the same rule as agent.py, minus outside content: there is none here)"""
    return t.level != Level.READ and not (t.safe is not None and t.safe(args))


def preview(t: Tool, args: Any, ctx: Context) -> Preview | None:
    """The tool's own card (it raises on a blocked command). A read tool has none."""
    return t.preview(args, ctx) if t.preview is not None else None


async def fill(base_url: str, t: Tool, text: str, now_stamp: str, post: Callable | None = None) -> dict[str, Any]:
    """Mode model: one request, this tool only, a call required. Returns the raw arguments (validated by the caller)."""
    body = {"messages": [{"role": "system", "content": FILL_PROMPT},
                         {"role": "user", "content": f"{now_stamp}{text.strip()}"}],
            "tools": [t.schema()], "tool_choice": "required",
            "max_tokens": chat.MAX_ANSWER_TOKENS * (3 if t.name == "make_page" else 1),
            "chat_template_kwargs": {"enable_thinking": False}, **chat.SAMPLING[False]}
    if post is None:
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5)) as client:
            r = await client.post(f"{base_url}/chat/completions", json=body)
        r.raise_for_status()
        data = r.json()
    else:
        data = await post(body)
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    calls = msg.get("tool_calls") or []
    raw = calls[0].get("function", {}).get("arguments") if calls else None
    if raw is None:  # a model that wrote the call as text (Gemma): the chat's rescue reads it
        _, rescued = chat.rescue_text_calls(msg.get("content") or "", {t.name})
        raw = rescued[0]["arguments"] if rescued else None
    if raw is None:
        raise DirectError("המודל לא הצליח למלא את הכלי. אפשר לנסח אחרת, או לכתוב יותר פרטים.")
    try:
        args = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        raise DirectError("המודל החזיר משהו שאי אפשר לקרוא. אפשר לנסות שוב.") from None
    if not isinstance(args, dict):
        raise DirectError("המודל החזיר משהו שאי אפשר לקרוא. אפשר לנסות שוב.")
    return args


def checked(toolbox: Toolbox, t: Tool, args: dict[str, Any]) -> Any:
    try:
        return t.args.model_validate(args)
    except ValidationError as e:
        detail = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'arguments'}: {err['msg']}" for err in e.errors())
        first = e.errors()[0]
        limit = (first.get("ctx") or {}).get("max_length")
        if first["type"] == "string_too_long" and limit:
            raise DirectError(f"הטקסט ארוך מדי: עד {limit:,} תווים.", detail=detail) from None
        if first["type"] in ("missing", "string_too_short"):
            raise DirectError("חסר טקסט, או שהוא קצר מדי.", detail=detail) from None
        raise DirectError("משהו בפרטים לא תקין.", detail=detail) from None


async def run(t: Tool, args: Any, ctx: Context) -> Result:
    try:
        return await asyncio.wait_for(t.run(args, ctx), t.timeout_s)
    except asyncio.TimeoutError:
        raise ToolError(f"לקח יותר מ-{t.timeout_s:.0f} שניות, ונעצר") from None
    except ToolError:
        raise
    except Exception as e:  # a network error or a bug in a tool: a readable refusal, not a 500 (the route logs it)
        raise ToolError(f"{t.title} נכשל ({type(e).__name__})") from e


def card(p: Preview | None) -> dict[str, Any] | None:
    return None if p is None else {"lines": p.lines, "code": p.code, "danger": p.danger, "needs_code": p.needs_code}


def explain(err: Exception, t: Tool | None = None) -> tuple[str, str, str]:
    """(what to tell the owner, in Hebrew; the technical words behind it; where the fix is)."""
    message, fix = str(err), getattr(err, "fix", "")
    if he := getattr(err, "he", ""):
        return he, message, fix
    if any("֐" <= ch <= "׿" for ch in message[:40]):
        return message, getattr(err, "detail", ""), fix
    # written for the model, and nobody has put it in Hebrew yet: say it didn't work, and keep the words behind it
    what = t.title if t else "הכלי"
    return f"{what}: לא הצליח.", message or type(err).__name__, fix or "retry"


def hebrew(err: Exception) -> str:
    """One line for the routes that answer with just a message."""
    said, detail, _ = explain(err)
    return f"הכלי לא הצליח: {detail}" if said.startswith("הכלי:") else said
