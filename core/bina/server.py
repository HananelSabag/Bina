"""The Bina core service: REST + one WebSocket, serving the UI from the same origin.

See docs/architecture.md for the protocol and security.py for who may connect. Every request
needs a device token: REST as `Authorization: Bearer <token>`, the WebSocket as its first message
`{"type": "hello", "token"}`. A new device gets its token by redeeming a one-time pairing code.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import ipaddress
import json
import re
import socket
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bina import (agent, chat, config, control, direct, embed, gpuwatch, inbox, memory_review, models, push, runs,
                  security)
from bina.calllog import CallLog
from bina.manager import CardBusy, GameModeOn, ModelFailed, ModelManager, ModelStatus
from bina.store import Store, new_id
from bina.tools import Context, Toolbox, ToolError, camera, claude, computer, default_toolbox, pages
from bina.tools.files import allowed, public_file
from bina.tools.reminders import (AddReminder, ReminderClock, ReminderPatch, ScheduleTask, align_first, edit_fields,
                                  parse_when, phone_number, repeat_rule)

# --- request bodies -------------------------------------------------------------------------

class ChatSend(BaseModel):
    type: str = "chat.send"
    conversation_id: str | None = None
    text: str = Field(default="", max_length=50_000)  # may be empty when files are attached
    attachments: list[str] = Field(default_factory=list, max_length=10)  # ids from POST /api/files
    think: bool = False
    profile: str | None = None
    client_ref: str | None = Field(default=None, max_length=64)  # echoed back, so a client knows its own new conversation
    request_id: str | None = Field(default=None, min_length=1, max_length=64)


class ChatStop(BaseModel):
    type: str = "chat.stop"
    conversation_id: str


class ApprovalResponse(BaseModel):
    type: str = "approval.response"
    id: str = Field(max_length=64)
    approved: bool
    code: str = Field(default="", max_length=64)  # the personal code, for a card that asks for it (camera)


class ReminderAck(BaseModel):
    type: str = "reminder.ack"
    id: int


class LiveStart(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    sound: bool = False  # the laptop's microphone too


class Snooze(BaseModel):
    minutes: int = Field(default=10, ge=1, le=24 * 60)


class ToolText(BaseModel):
    """A tool run from the app (direct.py): what the owner typed, as-is."""
    text: str = Field(default="", max_length=8000)


class ToolRun(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)
    code: str = Field(default="", max_length=64)  # the camera's personal code
    fresh: bool = False  # Claude: start a new conversation
    # what he typed: a phone number is accepted only when it's in his contacts or in these words
    text: str = Field(default="", max_length=8000)


class RunStart(BaseModel):
    """A run kept by the core (runs.py): the owner's words, or the exact arguments he chose (a form, one result)."""
    tool: str = Field(max_length=60)
    text: str = Field(default="", max_length=8000)
    args: dict[str, Any] | None = None
    fresh: bool = False  # Claude: start a new conversation
    parent: str = Field(default="", max_length=32)


class RunConfirm(BaseModel):
    code: str = Field(default="", max_length=64)  # the camera's personal code


class NoteEdit(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    title: str = Field(default="", max_length=120)


TASKS_ROOM = "הפעולות של בינה"  # the one conversation all scheduled tasks write in (21.11)


class GameMode(BaseModel):
    on: bool


class Allowed(BaseModel):
    allowed: list[str] = Field(max_length=5)


class MailAccount(BaseModel):
    address: str = Field(max_length=200)
    password: str = Field(max_length=40)  # empty disconnects


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    phone: str = Field(min_length=7, max_length=30)


class Games(BaseModel):
    games: list[str] = Field(max_length=30)


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ProfileText(BaseModel):
    text: str = Field(max_length=config.PROFILE_LIMIT + 1000)


class CameraCode(BaseModel):
    code: str = Field(max_length=64)  # empty turns the camera off


class MemoryText(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class SuggestionAnswer(BaseModel):
    accept: bool
    text: str | None = Field(default=None, min_length=1, max_length=1000)  # the fact as the user edited it


class CalendarEvent(BaseModel):
    title: str = Field(default="", max_length=300)
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")  # local time, as the phone shows it
    end: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})?$")
    all_day: bool = False
    location: str = Field(default="", max_length=200)
    calendar: str = Field(default="", max_length=100)
    from_bina: bool = False  # event already represented by a reminder in Tasks


class PhoneCalendar(BaseModel):
    """The coming weeks of the phone's calendar, sent by the app whenever it syncs."""
    calendar: str = Field(default="", max_length=100)  # the one Bina writes to, for "which calendar"
    events: list[CalendarEvent] = Field(default_factory=list, max_length=800)


class Pair(BaseModel):
    code: str = Field(min_length=4, max_length=40)
    name: str = Field(default="device", min_length=1, max_length=60)


class ThisComputer(BaseModel):
    name: str = Field(default="this computer", min_length=1, max_length=60)


class ToolSwitch(BaseModel):
    enabled: bool


class PushToken(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


class LocalReminder(BaseModel):
    id: int = Field(gt=0)
    due_at: float = Field(gt=0, allow_inf_nan=False)


class LocalReminderSchedule(BaseModel):
    scheduled: list[LocalReminder] = Field(max_length=64)


class NetworkSwitch(BaseModel):
    home_network: bool


# --- connected clients ----------------------------------------------------------------------

class Client:
    """One authenticated WebSocket. Events go through a queue drained by its own writer task, so a
    slow phone on weak Wi-Fi never holds up the other clients or the model's stream."""

    MAX_QUEUE = 4000  # events; a client this far behind is dropped and resyncs on reconnect

    def __init__(self, ws: WebSocket, device_id: str) -> None:
        self.ws, self.device_id = ws, device_id
        self.looking = True  # the app is on screen and in focus (`presence`); off: a push may say what it missed
        self.native = False  # the Android app (`presence`): it can do things on the phone (tools/phone.py)
        self.heard = time.time()  # when it last sent anything (the app pings every 20 s while on screen)
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.writer = asyncio.create_task(self._write())

    def push(self, text: str) -> bool:
        if self.queue.qsize() >= self.MAX_QUEUE:
            return False
        self.queue.put_nowait(text)
        return True

    async def _write(self) -> None:
        with contextlib.suppress(Exception):
            while (text := await self.queue.get()) is not None:
                await self.ws.send_text(text)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.queue.put_nowait(None)
        with contextlib.suppress(Exception):
            await self.ws.close(code=code, reason=reason)


class Hub:
    """All authenticated clients. Every event goes to every client: phone and laptop see the same thing."""

    def __init__(self) -> None:
        self.clients: set[Client] = set()
        self.after: Callable[[dict[str, Any]], None] | None = None  # sees every event once sent (push)

    async def broadcast(self, event: dict[str, Any]) -> None:
        text = json.dumps(event, ensure_ascii=False)
        for c in list(self.clients):
            if not c.push(text):
                self.clients.discard(c)
                await c.close(code=4408, reason="too far behind")
        if self.after:
            self.after(event)

    def anyone_looking(self) -> bool:
        """Is Bina's app on screen anywhere right now? (A connection in the background doesn't count.)"""
        # a socket that died while in front never says it left: one silent for a minute isn't looking
        now = time.time()
        return any(c.looking and now - c.heard < 60 for c in self.clients)

    def of_device(self, device_id: str) -> list[Client]:
        return [c for c in self.clients if c.device_id == device_id]

    def device_looking(self, device_id: str) -> bool:
        """Is Bina on screen on this device? (its own screen: a tool's result belongs where it was started)"""
        now = time.time()
        return any(c.looking and now - c.heard < 60 for c in self.of_device(device_id))


@dataclass
class Running:
    """A turn in progress: its task (cancel = stop), its model, and the step being written."""
    task: asyncio.Task
    profile: str
    draft: dict[str, list[str]] = field(default_factory=dict)


def lan_addresses() -> list[str]:
    """This machine's LAN IPv4 address (no packets are sent: UDP connect only picks a route)."""
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))  # TEST-NET address, never routed
        return [s.getsockname()[0]]
    return []


def tailscale_addresses() -> list[str]:
    """This machine's Tailscale IPv4 address (100.64/10), if Tailscale is up."""
    with contextlib.suppress(OSError):
        found = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
        return sorted(ip for ip in found if ipaddress.ip_address(ip) in security.TAILSCALE)
    return []


def issue_pairing_code(store: Store) -> tuple[str, float]:
    code = security.new_pairing_code()
    expires = time.time() + security.PAIRING_TTL_S
    store.add_pairing_code(security.hash_secret(code), expires)
    return code, expires


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def csp(host: str) -> str:
    # The page may only talk to the core that served it. Inline styles are allowed (animations
    # set style attributes); scripts are not.
    return ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "media-src 'self' blob:; "
            f"font-src 'self'; connect-src 'self' ws://{host} wss://{host}; manifest-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'")


def create_app(registry: models.Registry, settings: config.Settings, *, store: Store | None = None,
               manager: ModelManager | None = None, llm: chat.LLM | None = None,
               ui_dist: Path = config.UI_DIST, lan: bool = False, guard: security.Guard | None = None,
               about_user: str | None = None, toolbox: Toolbox | None = None, pusher: push.Push | None = None,
               semantic: embed.Semantic | None = None, gpu: gpuwatch.Sampler | None = None,
               notify: Callable[[str], None] | None = None) -> FastAPI:
    hub = Hub()
    store = store or Store(settings.db_path)
    guard = guard or security.Guard(settings.log_dir)
    about = config.about_user(settings.data_dir) if about_user is None else about_user
    setup = chat.setup_lines(models.REPO_ROOT, settings.data_dir, settings.inbox,
                             {(f"{name} (\"{m.nickname}\")" if m.nickname else name): m.path.parent.name for name, m in registry.models.items()}, registry.llama_cpp)
    # replaced when the user edits "about me"
    prompt = {"about": about, "setup": setup, "system": chat.system_prompt(about, setup),
              "lean": chat.system_prompt(about, setup, lean=True)}
    toolbox = toolbox or default_toolbox()
    # the control room's switches (<data>/control.json): tools turned off, the home network
    switches = control.ControlState.load(settings.data_dir)
    toolbox.set_disabled(switches.disabled_tools)
    net = {"home": settings.home_network if switches.home_network is None else switches.home_network}
    eval_runner = control.EvalRunner(settings.log_dir)
    pusher = pusher or push.Push(settings.data_dir / "firebase.json")
    # search by meaning (embed.py): its own CPU model, once the user downloads it from the control room
    semantic = semantic or embed.Semantic(store, embed.Embedder(registry.ai_home / "models", registry.tool("llama-server"),
                                                                 settings.log_dir))

    async def push_away(event: dict[str, Any]) -> None:
        """Get timed reminders to the phone even if a desktop client is in focus."""
        plain_reminder = event["type"] == "reminder" and not event["reminder"].get("send_to")
        # a reminder, and a WhatsApp message that's ready, always reach the phone: both are acted on there, and
        # the computer's screen being on (26.11) said nothing about whether the user saw them
        if event["type"] != "reminder" and hub.anyone_looking():
            return
        tokens = store.push_tokens()
        if not tokens or not pusher.enabled:
            return
        conv = event.get("conversation_id") or ""
        data = {"conversation_id": conv}
        local_devices: set[str] = set()
        if plain_reminder:
            r = event["reminder"]
            note = {"title": "בינה · עדיין מחכה לך ✓" if r.get("nag_of") else "בינה · תזכורת", "body": r["text"],
                    "channel": "reminders-v1", "tag": f"reminder-{r['id']}"}
            data = {"screen": "inbox", "section": "tasks", "reminder_id": str(r["id"])}
            local_devices = store.local_reminder_devices(r["id"], r["due_at"])
        elif event["type"] == "reminder":  # a prepared WhatsApp message is ready
            r = event["reminder"]
            who = next((c["name"] for c in store.contacts() if c["phone"] == r["send_to"]), "+" + r["send_to"])
            # loud, and the message itself in the notification: "לשלוח לאישתי? 💌 / בוקר טוב אהובתי..." (24.11)
            note = {"title": f"לשלוח ל{who}? 💌", "body": (r.get("message") or r["text"])[:400],
                    "channel": "reminders-v1", "tag": f"message-{r['id']}"}
            data = {"screen": "inbox", "section": "tasks", "reminder_id": str(r["id"]),
                    "wa": f"https://wa.me/{r['send_to']}?text={quote(r.get('message') or r['text'])}"}
        elif event["type"] == "turn.end":
            if run_id := event.get("task_run_id"):
                data = {"screen": "inbox", "section": "tasks", "run_id": str(run_id), "conversation_id": conv}
                note = {"title": f"בינה · {event['task_title']}",
                        "body": push.first_line(event.get("task_error") or event["message"]["content"]),
                        "channel": "answers-v1", "tag": f"task-run-{run_id}"}
            else:
                title = (store.get_conversation(conv) or {}).get("title") or ""
                note = {"title": "בינה ענתה" + (f" · {title}" if title else ""),
                        "body": push.first_line(event["message"]["content"]), "channel": "answers-v1", "tag": conv}
        else:
            a = event["approval"]
            note = {"title": "בינה מבקשת אישור", "body": " · ".join([a["title"], *a["lines"][:1]]),
                    "channel": "approvals-v1", "tag": f"approval-{a['id']}"}
        for t in tokens:
            if t["device_id"] in local_devices:
                continue
            if await pusher.send(t["token"], note["title"], note["body"], channel=note["channel"], tag=note["tag"],
                                 data=data) == "gone":
                store.drop_push_token(t["device_id"])  # the app was uninstalled, or Firebase rotated the token

    background: set[asyncio.Task] = set()  # pushes and task runs in flight (kept, so none is collected mid-way)

    def in_background(coro: Any) -> None:
        job = asyncio.get_running_loop().create_task(coro)
        background.add(job)
        job.add_done_callback(background.discard)

    def after_event(event: dict[str, Any]) -> None:
        answered = event["type"] == "turn.end" and event.get("message") and not event.get("stopped")
        r = event.get("reminder") or {}
        ready = event["type"] == "reminder" and r.get("state") == "fired" and not r.get("task") and (
            (r.get("send_to") and r.get("message")) or (not r.get("send_to") and not r.get("alarm")))
        if answered or ready or event["type"] == "approval.request":
            in_background(push_away(event))

    hub.after = after_event

    async def on_status(status: ModelStatus) -> None:
        await hub.broadcast({"type": "model.status", **status.to_dict()})

    manager = manager or ModelManager(registry, settings.log_dir, prompt["system"], on_status)
    manager.lean_prompt = prompt["lean"]
    manager.on_status = on_status
    manager.tools = toolbox.schemas

    # smart game mode (gpuwatch.py): who else holds the card. Only the real core watches it (`gpu` and
    # `notify` come from main): tests and tools that build an app never read the GPU or show a notification.
    policy = gpuwatch.Policy()
    gpu_seen: dict[str, Any] = {"snap": gpuwatch.Snapshot([], []), "at": 0.0}

    def sample_gpu() -> gpuwatch.Snapshot:
        snap = gpu.sample(switches.games) if gpu else gpuwatch.Snapshot([], [])
        gpu_seen.update(snap=snap, at=time.time())
        return snap

    def card_check() -> str | None:
        holders = sample_gpu().holders
        return gpuwatch.busy_text(holders) if holders else None

    if gpu:
        manager.card_check = card_check

    async def tell(what: str) -> None:
        """A notification on the computer, where whoever plays or trains sits."""
        # A legacy Windows console may not be able to print Hebrew. That mustn't stop GPU monitoring.
        with contextlib.suppress(UnicodeError, OSError):
            print(f"[gpu] {what}", flush=True)
        if notify:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(notify, what)
    llm_stream = llm or chat.llama_stream
    turns: dict[str, Running] = {}  # conversation_id -> the answer being written
    preparing_turns: set[str] = set()
    pending_receipts: dict[tuple[str, str], asyncio.Event] = {}
    def check_camera_code(code: str) -> bool:
        stored = config.load_secrets(settings.data_dir).get("camera_code", "")
        return bool(code and stored) and camera.check_code(code, stored)

    approvals = agent.Approvals(hub.broadcast, audit=lambda line: guard.event(f"approval: {line}"),
                                check_code=check_camera_code)
    async def compose(idea: str, recent: list[str]) -> str:
        """A routine's message, written when it fires ("good morning to my wife", different each time).
        Uses the model that's loaded (no swap under a running answer); nothing in game mode."""
        if manager.status.game_mode:
            return ""
        m = await manager.ensure(manager.loaded or settings.default_profile)
        avoid = "\n".join(f"- {t}" for t in recent) or "(none yet)"
        ask = (f"{chat.stamp(time.time())}Write the message now: {idea}.\n"
               "Write it as the user (he sends it from his own phone), not as Bina, and not about Bina: only the "
               "message itself, in Hebrew, one to three short sentences, warm and natural, no hashtags, no quotes. "
               f"Make it different from these recent ones:\n{avoid}")
        body = {"messages": [{"role": "system", "content": prompt["system"]}, {"role": "user", "content": ask}],
                "max_tokens": 200, "chat_template_kwargs": {"enable_thinking": False}, **chat.SAMPLING[False]}
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(f"{m.base_url}/chat/completions", json=body)
        r.raise_for_status()
        return (r.json()["choices"][0]["message"].get("content") or "").strip().strip('"“”')

    async def task_conversation() -> dict:
        """The one conversation every scheduled task writes in, \"הפעולות של בינה\" (21.11: the user didn't want a
        new conversation per task). Created on the first run; each run says which task it is."""
        title = TASKS_ROOM
        conv = next((c for c in store.list_conversations() if c["title"] == title), None)
        if conv is None:
            conv = store.create_conversation(title)
            await hub.broadcast({"type": "conversation", "id": conv["id"], "title": conv["title"]})
        return conv

    async def task_failure(job: dict, reminder: dict, status: str, why: str, conv_id: str | None = None) -> None:
        """Put a missed result in the same place that would have shown a successful run."""
        conv_id = conv_id or (await task_conversation())["id"]
        if not store.finish_task_run(job["id"], status, why, conv_id):
            return
        guard.event(f"task run #{job['id']} {status}: {why}")
        what = "לא רצה הפעם" if status == "skipped" else "לא הושלמה"
        note = store.add_message(conv_id, "assistant", f"המשימה «{reminder['text']}» {what}: {why}.",
                                 meta={"task_run_id": job["id"], "task_title": reminder["text"], "task_status": status})
        await hub.broadcast({"type": "task.status", "run_id": job["id"]})
        await hub.broadcast({"type": "turn.end", "conversation_id": conv_id, "message": note, "stopped": False,
                             "task_run_id": job["id"], "task_title": reminder["text"], "task_error": why})

    async def run_task(job: dict) -> None:
        """Run one queued occurrence, with the user's foreground chats taking priority."""
        r = store.get_reminder(job["occurrence_id"])
        if not r:
            raise RuntimeError("scheduled occurrence no longer exists")
        for _ in range(120):  # one model, one answer at a time: the user's own answer first (up to 20 minutes)
            if manager.status.game_mode:
                await task_failure(job, r, "skipped", "מצב משחק פעיל")
                return
            if not turns and not preparing_turns:
                break
            await asyncio.sleep(10)
        else:
            await task_failure(job, r, "skipped", "בינה הייתה עסוקה בתשובה אחרת 20 דקות")
            return
        conv = await task_conversation()
        conv_id = conv["id"]
        if conv_id in turns or conv_id in preparing_turns:
            await task_failure(job, r, "skipped", "שיחת המשימות עסוקה", conv_id)
            return
        if not store.start_task_run(job["id"], conv_id):  # cancelled while it waited for the model
            return
        reviewer.interrupt()  # a memory review in flight gives up the model, as for the user
        user_msg = store.add_message(conv_id, "user", r["task"],
                                     meta={"task": job["series_id"], "task_title": r["text"], "task_run_id": job["id"]})
        await hub.broadcast({"type": "turn.start", "conversation_id": conv_id, "message": user_msg})
        profile = settings.default_profile
        standing = frozenset(filter(None, store.task_run_permissions(job).split(",")))
        child = asyncio.create_task(run(conv_id, profile, False, [user_msg], standing, scheduled=(job, r)))
        turns[conv_id] = Running(task=child, profile=profile)
        await hub.broadcast({"type": "task.status", "run_id": job["id"]})
        await asyncio.shield(child)

    clock = ReminderClock(store, hub.broadcast, on_error=guard.event, compose=compose, run_task=run_task)

    async def run_away(r: dict[str, Any]) -> None:
        """A tool run that finished, or waits for an OK, while the device it was started on isn't looking."""
        if r["state"] not in ("done", "failed", "confirm") or r["parent"] or hub.device_looking(r["device_id"]):
            return
        tokens = store.push_tokens()
        if not tokens or not pusher.enabled:
            return
        result = r["result"] or {}
        if r["state"] == "confirm":
            title, body = "בינה מחכה לאישור", " · ".join([r["title"], *((r["card"] or {}).get("lines") or [])[:1]])
        elif r["state"] == "failed":
            title, body = f"{r['title']}: לא הצליח", r["error"]
        elif r["tool"] == "ask_claude":
            title, body = "Claude ענה", push.first_line(result.get("text", ""))
        else:  # its line only: what a tool found (mail, files, the calendar) doesn't go through Google
            title, body = f"{r['title']}: מוכן", result.get("display") or "אפשר לראות"
        for t in tokens:
            if await pusher.send(t["token"], title, body, channel="approvals-v1" if r["state"] == "confirm" else "answers-v1",
                                 tag=f"tool-run-{r['id']}", data={"screen": "tool-run", "tool_run": r["id"]}) == "gone":
                store.drop_push_token(t["device_id"])

    async def index_forever() -> None:
        """Start the embedding model if it's there, then index a batch at a time whenever Bina is idle
        (no answer running, not game mode): the chat model uses the CPU too."""
        with contextlib.suppress(Exception):
            await semantic.embedder.start()
        while True:
            await asyncio.sleep(30)
            if not semantic.ready or turns or manager.status.game_mode:
                continue
            try:
                while not turns and await semantic.index_some():
                    await asyncio.sleep(0.5)
            except Exception as e:  # the model went away: try again next round
                guard.event(f"indexing for search by meaning: {e!r}")
    calls = CallLog(settings.log_dir / "calls") if settings.log_calls else None

    def review_ready() -> bool:
        """Memory reviews run only when Bina is idle: the default model loaded and ready, nothing
        being answered, and nobody wrote to her anywhere for a few minutes."""
        s = manager.status
        return (not s.game_mode and s.state == "ready" and manager.loaded == settings.default_profile and not turns
                and time.time() - store.last_message_at() > memory_review.USER_IDLE_S)

    async def review_memory(conv: dict) -> int:
        """One quiet conversation → suggestions for the memory bank, waiting for the user."""
        m = registry.get(settings.default_profile)
        memories = store.memories(limit=100_000)  # all of them for the checks; the prompt lists the newest
        past = store.suggestions("", conversation_id=conv["id"]) + store.suggestions("pending")
        history = store.messages(conv["id"])
        said = "\n".join(x["content"] for x in history if x["role"] == "user")
        ask = memory_review.task(memories[:memory_review.LISTED], past)
        # the app's message comes on top of the conversation: leave room for it in the window
        room = m.ctx - int(len(ask) / chat.CHARS_PER_TOKEN) - 256
        # the same prompt the conversation had (images included), so llama-server's cache covers it
        messages = await asyncio.to_thread(chat.build_prompt, history, room, prompt["system"], False, toolbox.schemas,
                                           vision=m.vision)
        messages.append({"role": "user", "content": ask})
        raw, stats = await memory_review.ask(m.base_url, messages, toolbox.schemas)
        if calls:
            with contextlib.suppress(OSError):
                calls.write(conversation_id=conv["id"], step=0, profile=m.name, think=False, messages=messages,
                            tools=toolbox.schemas, content=raw, reasoning="", tool_calls=[],
                            stats={**stats, "kind": "memory_review"}, stopped=False, standalone=True)
        found = memory_review.clean(raw, memories, past, prompt["about"], said)
        for s in found:
            store.add_suggestion(conv["id"], s["op"], s["text"], s["why"], s["memory_id"])
        store.mark_reviewed(conv["id"], conv["last_at"])
        if found:
            await hub.broadcast({"type": "memory.suggestions", "pending": store.pending_suggestions()})
        return len(found)

    reviewer = memory_review.MemoryReviewer(store, review_memory, review_ready, on_error=guard.event)

    async def reminders_changed(reminder: dict) -> None:
        await hub.broadcast({"type": "reminder", "reminder": reminder})
        clock.poke()

    phone_waits: dict[str, asyncio.Future] = {}

    async def on_phone(cmd: dict, said: str) -> str:
        """Do `cmd` on the phone (tools/phone.py): on an open app right away, otherwise through a notification
        that does it when tapped (MainActivity reads `phone_action`). "done", "pushed", or what went wrong."""
        now = time.time()
        open_apps = sorted((c for c in hub.clients if c.native and c.looking and now - c.heard < 60),
                           key=lambda c: c.heard, reverse=True)
        if open_apps:
            rid = new_id()[:12]
            wait = asyncio.get_running_loop().create_future()
            phone_waits[rid] = wait
            try:
                open_apps[0].push(json.dumps({"type": "phone.action", "id": rid, "action": cmd}))
                return await asyncio.wait_for(wait, 10)
            except TimeoutError:
                return "the phone didn't answer (is the app still open?)"
            finally:
                phone_waits.pop(rid, None)
        tokens = store.push_tokens()
        if not tokens or not pusher.enabled:
            return "the phone app isn't open, and push notifications aren't set up"
        sent = False
        for t in tokens:
            if await pusher.send(t["token"], "בינה · לחיצה כאן", said, channel="reminders-v1", tag="phone-action",
                                 data={"phone_action": json.dumps(cmd, ensure_ascii=False)}) == "sent":
                sent = True
        return "pushed" if sent else "the notification to the phone failed"

    def tool_context(conv_id: str, typed: str = "") -> Context:
        return Context(store=store, conversation_id=conv_id, file_roots=settings.file_roots,
                       blocked=(settings.data_dir.resolve(),), reminders_changed=reminders_changed,
                       secrets=lambda: config.load_secrets(settings.data_dir), inbox=settings.inbox, semantic=semantic,
                       data_dir=settings.data_dir, phone=on_phone, typed=typed)

    async def direct_context(typed: str) -> Context:
        return tool_context((await task_conversation())["id"], typed)

    async def camera_code(code: str) -> str | None:
        """The live view's lock: three wrong codes close the camera for a while, whichever way they came in."""
        return await asyncio.to_thread(app.state.live_view.check, code,
                                       config.load_secrets(settings.data_dir).get("camera_code", ""), time.time())

    tool_runs = runs.Runs(runs.Deps(
        store=store, toolbox=toolbox, broadcast=hub.broadcast, log=guard.event, context=direct_context,
        model=lambda: manager.ensure(manager.loaded or settings.default_profile),
        model_state=lambda: "game" if manager.status.game_mode else manager.status.state, check_code=camera_code,
        away=run_away, interrupt=lambda: reviewer.interrupt()))

    # Game mode is written down, so it survives a restart: the logon task restarts a crashed core,
    # and a core that forgot it would load a model onto the GPU in the middle of a game.
    game_flag = settings.data_dir / "game_mode"

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if game_flag.exists():
            flag = game_flag.read_text(encoding="utf-8", errors="replace")
            if flag.startswith("auto:"):  # turned on for a game: it ends when the game has been closed a minute
                policy.auto_game = flag[5:].split(" ")[0]
            await manager.set_game_mode(True, detail=f"game mode: {policy.auto_game}" if policy.auto_game else "game mode")
        elif settings.autoload:
            asyncio.create_task(_safe_load(settings.default_profile))
        watcher = asyncio.create_task(watch_gpu()) if gpu else None
        clock.start()
        if settings.memory_review:
            reviewer.start()
        indexer = asyncio.create_task(index_forever())
        yield
        if watcher:
            watcher.cancel()
        indexer.cancel()
        semantic.embedder.stop()
        await reviewer.stop()
        await clock.stop()
        await tool_runs.shutdown()
        active = [t.task for t in turns.values()]
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
        for c in list(hub.clients):
            await c.close(1001)
        await manager.shutdown()
        store.close()

    async def _safe_load(profile: str) -> None:
        try:
            await manager.ensure(profile)
        except CardBusy:
            policy.want_load = True  # loads by itself once the card has been free a minute
        except (GameModeOn, ModelFailed):
            pass

    async def enter_game_mode(flag: str, detail: str) -> None:
        reviewer.interrupt()
        for t in list(turns.values()):  # free the GPU now: running answers stop and are kept
            t.task.cancel()
        await tool_runs.game_mode()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        game_flag.write_text(flag, encoding="utf-8")
        await manager.set_game_mode(True, detail=detail)

    async def leave_game_mode() -> None:
        game_flag.unlink(missing_ok=True)
        await manager.set_game_mode(False)
        asyncio.create_task(_safe_load(settings.default_profile))

    async def watch_gpu() -> None:
        """Every few seconds: the user's three rules (gpuwatch.Policy), acted on."""
        while True:
            await asyncio.sleep(gpuwatch.POLL_S)
            try:
                snap = await asyncio.to_thread(sample_gpu)
                actions = policy.decide(snap, time.time(), manager.status.game_mode, manager.loaded is not None)
            except Exception as e:  # a counter that misbehaves once must not end the watch
                print(f"[gpu] couldn't read the card: {e!r}", flush=True)
                continue
            for act in actions:
                if act[0] == "game_on":
                    await enter_game_mode(f"auto:{act[1]} {time.strftime('%Y-%m-%d %H:%M:%S')}", f"game mode: {act[1]}")
                    await tell(f"נפתח {act[1]}: בינה ירדה מהכרטיס. כשתסגור אותו היא תחזור לבד")
                elif act[0] == "game_off":
                    await leave_game_mode()
                    await tell(f"{act[1]} נסגר: בינה חוזרת לכרטיס")
                elif act[0] == "load":
                    asyncio.create_task(_safe_load(settings.default_profile))
                elif act[0] == "warn":
                    holder, bina_mb = act[1], act[2]
                    await tell(f"שים לב: {gpuwatch.label(holder)} על הכרטיס, ובינה טעונה ({bina_mb / 1024:.1f}GB). "
                               "אם זה משחק או משהו כבד, אפשר להעביר אותה למצב משחק")

    app = FastAPI(title="Bina core", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub, app.state.store, app.state.manager, app.state.guard = hub, store, manager, guard
    app.state.prompt, app.state.approvals, app.state.clock = prompt, approvals, clock
    app.state.reviewer, app.state.toolbox, app.state.tool_runs = reviewer, toolbox, tool_runs

    # The Android app (Capacitor) loads the UI from inside the APK, at http://localhost, and calls
    # the core across origins. Only that origin is allowed; the device token still guards every call.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost", "https://localhost", "capacitor://localhost"],
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    refused: set[str] = set()

    @app.middleware("http")
    async def gatekeeper(request: Request, call_next):
        ip = request.client.host if request.client else ""
        if not security.allowed_network(ip, net["home"]):
            if ip not in refused:  # once per address: a TV that polls every minute isn't news
                refused.add(ip)
                guard.event(f"refused {ip}: " + ("not this computer or Tailscale (home_network = false)"
                                                 if security.allowed_network(ip) else "not a private network address"))
            return JSONResponse({"detail": "not allowed from this network"}, status_code=403)
        if not guard.requests.hit(ip):
            return JSONResponse({"detail": "too many requests, slow down"}, status_code=429)
        response = await call_next(request)
        # a response with a policy of its own keeps it: a file (never rendered here) and a page Bina
        # made (boxed in, framed by the app: its frame-ancestors replace X-Frame-Options)
        own = response.headers.get("content-security-policy", "")
        for k, v in SECURITY_HEADERS.items():
            if not (k == "X-Frame-Options" and "frame-ancestors" in own):
                response.headers.setdefault(k, v)
        if not own and response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Content-Security-Policy"] = csp(request.headers.get("host", "localhost"))
        return response

    def device_for(token: str, ip: str) -> dict | None:
        if not token or guard.locked_out(ip):
            return None
        dev = store.device_by_token_hash(security.hash_secret(token))
        if dev:
            store.touch_device(dev["id"], ip)
        return dev

    # async on purpose: a sync dependency would run in a thread pool, and two requests would then
    # use the one SQLite connection at the same time (a read during a write returned nothing and
    # logged a valid device out). On the event loop, store calls never overlap.
    async def authorized(request: Request) -> dict:
        ip = request.client.host if request.client else ""
        if guard.locked_out(ip):
            raise HTTPException(429, "too many failed attempts, try again later")
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        dev = device_for(given.strip(), ip) if scheme.lower() == "bearer" else None
        if not dev:
            guard.failed(ip, f"bad token on {request.url.path}")
            raise HTTPException(401, "this device isn't paired (or was removed)")
        return dev

    auth = [Depends(authorized)]

    # --- REST -----------------------------------------------------------------------------

    @app.get("/api/health")
    async def health() -> dict:
        return {"ok": True}

    @app.post("/api/pair")
    async def pair(body: Pair, request: Request) -> dict:
        """Redeem a one-time pairing code for this device's own token (the only call without a token)."""
        ip = request.client.host if request.client else ""
        if guard.locked_out(ip):
            raise HTTPException(429, "too many failed attempts, try again later")
        if not store.take_pairing_code(security.hash_secret(security.normalize_code(body.code))):
            guard.failed(ip, "bad or expired pairing code")
            raise HTTPException(401, "the code is wrong, expired or already used")
        token = security.new_token()
        dev = store.add_device(body.name.strip(), security.hash_secret(token), ip)
        guard.event(f"paired new device {dev['name']!r} ({dev['id'][:8]}) from {ip}")
        return {"token": token, "device": {"id": dev["id"], "name": dev["name"]}}

    @app.post("/api/pair/this-computer")
    async def pair_this_computer(body: ThisComputer, request: Request) -> dict:
        """The app opened on the laptop itself (the Windows app, a browser at 127.0.0.1) connects with
        no code. 20.11: the code screen sent the user to "Devices" on the computer, which a computer
        that isn't connected can't open. Whoever sits at this computer already has Bina's data
        folder, so a code proves nothing here. Only from this computer (loopback), to a loopback
        address (a DNS-rebound site has another Host), from Bina's own page (a browser always sends
        Origin on a POST: no other site open here can do it)."""
        ip = request.client.host if request.client else ""
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if not security.is_loopback(ip) or host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost", "[::1]") \
                or origin != f"http://{host}":
            guard.event(f"refused to pair this computer: from {ip}, host {host[:60]!r}, origin {str(origin)[:60]!r}")
            raise HTTPException(403, "only the app opened on the computer Bina runs on connects without a code")
        token = security.new_token()
        dev = store.add_device(body.name.strip(), security.hash_secret(token), ip)
        guard.event(f"paired this computer {dev['name']!r} ({dev['id'][:8]}) without a code (loopback)")
        return {"token": token, "device": {"id": dev["id"], "name": dev["name"]}}

    @app.get("/api/push", dependencies=auth)
    async def push_state() -> dict:
        """Whether the core can push (the service-account key is in place) and which phones can get it."""
        return {"enabled": pusher.enabled, "phones": [t["name"] for t in store.push_tokens()]}

    @app.post("/api/push/token")
    async def push_token(body: PushToken, dev: dict = Depends(authorized)) -> dict:
        """Bina's Android app registers its Firebase token for this device (it changes now and then)."""
        store.set_push_token(dev["id"], body.token)
        return {"enabled": pusher.enabled}

    @app.get("/api/me")
    async def me(dev: dict = Depends(authorized)) -> dict:
        return {"id": dev["id"], "name": dev["name"]}

    @app.get("/api/status", dependencies=auth)
    async def status() -> dict:
        return {
            "model": manager.status.to_dict(),
            "default_profile": settings.default_profile,
            "profiles": [{"name": m.name, "nickname": m.nickname, "thinks": m.think, "file": m.path.name, "ctx": m.ctx, "present": m.path.exists()}
                         for m in registry.models.values()],
        }

    def busy_with_other_model(profile: str) -> str | None:
        """Swapping the model while an answer streams from it would kill that answer."""
        loaded = manager.loaded
        if loaded and loaded != profile and any(t.profile == loaded for t in turns.values()):
            return f"Bina is still answering with {loaded}. Stop that answer or wait, then switch."
        return None

    @app.post("/api/models/{profile}/load", dependencies=auth)
    async def load_model(profile: str) -> dict:
        try:
            registry.get(profile)
        except models.UnknownProfile as e:
            raise HTTPException(404, e.args[0]) from None
        if reason := busy_with_other_model(profile):
            raise HTTPException(409, reason)
        reviewer.interrupt()
        asyncio.create_task(_safe_load(profile))  # progress arrives as model.status events
        return {"accepted": True}

    @app.post("/api/game-mode", dependencies=auth)
    async def game_mode(body: GameMode) -> dict:
        if body.on:  # by hand: stays until the user turns it off
            policy.auto_game = None
            await enter_game_mode(time.strftime("%Y-%m-%d %H:%M:%S"), "game mode")
        else:
            # a listed game still running doesn't switch it back on; a busy card keeps the model off (rule 1)
            policy.user_turned_off((await asyncio.to_thread(sample_gpu)).games)
            await leave_game_mode()
        return manager.status.to_dict()

    @app.get("/api/conversations", dependencies=auth)
    async def conversations() -> list[dict]:
        return store.list_conversations()

    @app.get("/api/conversations/{conv_id}", dependencies=auth)
    async def conversation(conv_id: str) -> dict:
        conv = store.get_conversation(conv_id)
        if not conv:
            raise HTTPException(404, "no such conversation")
        t = turns.get(conv_id)
        draft = {k: "".join(v) for k, v in t.draft.items()} if t else None
        return {**conv, "messages": store.messages(conv_id), "running": t is not None, "draft": draft,
                "approval": approvals.of_conversation(conv_id)}

    @app.patch("/api/conversations/{conv_id}", dependencies=auth)
    async def rename(conv_id: str, body: Rename) -> dict:
        if not store.get_conversation(conv_id):
            raise HTTPException(404, "no such conversation")
        store.rename_conversation(conv_id, body.title)
        await hub.broadcast({"type": "conversation", "id": conv_id, "title": body.title})
        return {"id": conv_id, "title": body.title}

    @app.delete("/api/conversations/{conv_id}", dependencies=auth)
    async def delete(conv_id: str) -> dict:
        if t := turns.get(conv_id):
            t.task.cancel()
        if not store.delete_conversation(conv_id):
            raise HTTPException(404, "no such conversation")
        await hub.broadcast({"type": "conversation.deleted", "id": conv_id})
        return {"deleted": conv_id}

    # --- files between Bina and the devices ------------------------------------------------

    downloads = inbox.DownloadKeys()
    # a file is never rendered as a page on this origin, where the app and its token live (an HTML
    # file a device sent, say): a page Bina made opens only through /page, boxed in
    no_render = {"Content-Security-Policy": "sandbox; default-src 'none'", "X-Content-Type-Options": "nosniff"}

    def file_or_404(file_id: str) -> tuple[dict, Path]:
        f = store.get_file(file_id)
        if not f:
            raise HTTPException(404, "no such file")
        path = Path(f["path"])
        # a shared file is checked again: it may have been replaced (by a link, say) since. What Bina
        # made (a photo, a screenshot, a page) must still be inside her inbox, whatever the file roots.
        # ("share" was the source of what she made before 20.11 evening: it's still checked as shared.)
        moved = (f["source"] == "share" and allowed(path.resolve(), tool_context("")) is not None) or \
                (f["source"] == "made" and not (settings.inbox and path.resolve().is_relative_to(settings.inbox.resolve())))
        if not path.is_file() or moved:
            raise HTTPException(410, "the file isn't there any more")
        return f, path

    @app.post("/api/files", dependencies=auth)
    async def upload(request: Request, name: str = Query(min_length=1, max_length=255)) -> dict:
        """A device sends a file (the raw bytes as the body); it's saved in the inbox on this computer."""
        if not settings.inbox:
            raise HTTPException(503, "no inbox folder is set (bina.toml, [tools] inbox)")
        mime = request.headers.get("content-type", "").split(";")[0].strip() or "application/octet-stream"
        try:
            path, size = await inbox.save(settings.inbox, name, request.stream())
        except inbox.TooLarge:
            raise HTTPException(413, f"files up to {inbox.MAX_UPLOAD // 2**20} MB") from None
        if size == 0:
            path.unlink(missing_ok=True)
            raise HTTPException(400, "the file is empty")
        return public_file(store.add_file(path.name, str(path), size, mime, "upload"))

    @app.get("/api/files/{file_id}", dependencies=auth)
    async def file_inline(file_id: str) -> FileResponse:
        """The file itself, for the app (thumbnails of sent images)."""
        f, path = file_or_404(file_id)
        return FileResponse(path, media_type=f["mime"] or None, headers={"Cache-Control": "private, max-age=3600", **no_render})

    @app.post("/api/files/{file_id}/link", dependencies=auth)
    async def file_link(file_id: str) -> dict:
        file_or_404(file_id)
        return {"url": f"/api/files/{file_id}/download?key={downloads.issue(file_id)}"}

    @app.get("/api/files/{file_id}/download")
    async def file_download(file_id: str, request: Request, key: str = Query(max_length=64)) -> FileResponse:
        """Opened by the device's browser, so no token: the single-use key from /link instead."""
        ip = request.client.host if request.client else ""
        if guard.locked_out(ip):
            raise HTTPException(429, "too many failed attempts, try again later")
        if not downloads.take(file_id, key):
            guard.failed(ip, "bad or used download key")
            raise HTTPException(403, "this download link was used or expired; ask for it again in the app")
        f, path = file_or_404(file_id)
        # no-store: the link is single-use, and a cached copy would outlive it
        # an attachment is saved, not shown (no sandbox here: a sandboxed response can block the download)
        return FileResponse(path, filename=f["name"], media_type=f["mime"] or None,
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @app.post("/api/files/{file_id}/page-link", dependencies=auth)
    async def page_link(file_id: str) -> dict:
        f, _ = file_or_404(file_id)
        if f["mime"] != "text/html":
            raise HTTPException(415, "not a page")
        return {"url": f"/api/files/{file_id}/page?key={downloads.issue(file_id)}"}

    @app.get("/api/files/{file_id}/page")
    async def page(file_id: str, request: Request, key: str = Query(max_length=64)) -> Response:
        """A page Bina made, opened by the app in an iframe (which can't send the token: a single-use
        key, as for downloads). Its own policy boxes it in: sandboxed (an origin of its own, away
        from the app and its token), no network, framed only by the app. Not srcdoc: a srcdoc frame
        inherits the app's policy, which blocks the page's inline scripts."""
        ip = request.client.host if request.client else ""
        if guard.locked_out(ip):
            raise HTTPException(429, "too many failed attempts, try again later")
        if not downloads.take(file_id, key):
            guard.failed(ip, "bad or used page key")
            raise HTTPException(403, "this page link was used or expired; open it again in the app")
        f, path = file_or_404(file_id)
        if f["mime"] != "text/html":
            raise HTTPException(415, "not a page")
        html = pages.seal(await asyncio.to_thread(path.read_text, encoding="utf-8", errors="replace"))
        return Response(html, media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-store", "Content-Security-Policy": pages.policy(request.headers.get("host", ""))})

    # --- what Bina knows about the user: "about me" and the memory bank ----------------------

    @app.get("/api/profile", dependencies=auth)
    async def get_profile() -> dict:
        return {"text": prompt["about"], "limit": config.PROFILE_LIMIT}

    @app.put("/api/profile", dependencies=auth)
    async def put_profile(body: ProfileText) -> dict:
        """Takes effect on the next message: the system prompt is rebuilt (its cache refills once)."""
        prompt["about"] = config.save_about_user(settings.data_dir, body.text)
        prompt["system"] = manager.system_prompt = chat.system_prompt(prompt["about"], prompt["setup"])
        prompt["lean"] = manager.lean_prompt = chat.system_prompt(prompt["about"], prompt["setup"], lean=True)
        return {"text": prompt["about"], "limit": config.PROFILE_LIMIT}

    @app.get("/api/settings", dependencies=auth)
    async def get_settings() -> dict:
        """What the app may know about the settings: whether the camera code and Gmail are set, never the secrets."""
        s = config.load_secrets(settings.data_dir)
        return {"camera": bool(s.get("camera_code")), "mail": s.get("gmail_address", "") if s.get("gmail_app_password") else ""}

    @app.put("/api/settings/mail")
    async def put_mail(body: MailAccount, dev: dict = Depends(authorized)) -> dict:
        """Gmail for Bina (tools/mail.py): the address and an app password, kept in the data folder. An empty
        password disconnects it. The password never comes back to any client."""
        pw = body.password.replace(" ", "")
        if pw and len(pw) != 16:
            raise HTTPException(400, "an app password is 16 letters")
        config.save_secret(settings.data_dir, "gmail_address", body.address.strip() if pw else "")
        config.save_secret(settings.data_dir, "gmail_app_password", pw)
        guard.event(f"gmail {'connected' if pw else 'disconnected'} by {dev['name']!r}")
        return await get_settings()

    @app.put("/api/settings/camera-code")
    async def put_camera_code(body: CameraCode, dev: dict = Depends(authorized)) -> dict:
        """Turn the camera on with a personal code (kept only as a slow hash), or off with an empty one."""
        code = body.code.strip()
        if code and len(code) < 4:
            raise HTTPException(400, "at least 4 characters")
        config.save_secret(settings.data_dir, "camera_code", camera.hash_code(code) if code else "")
        guard.event(f"camera {'turned on (new code)' if code else 'turned off'} by {dev['name']!r}")
        return await get_settings()

    app.state.live_view = camera.LiveView()  # tests swap in one with a fake source (never the real camera)

    @app.post("/api/camera/live")
    async def camera_live(body: LiveStart, dev: dict = Depends(authorized)):
        """The laptop camera, live, in the app (26.11). The personal code opens it; the stream comes back in this
        same response (camera.LiveView.piece: S the session, V frames, A sound), so nothing reusable sits in a URL."""
        live: camera.LiveView = app.state.live_view
        why = live.check(body.code.strip(), config.load_secrets(settings.data_dir).get("camera_code", ""), time.time())
        if why:
            guard.event(f"camera live view refused for {dev['name']!r}: {why}")
            raise HTTPException(403, why)
        if live.viewer:
            raise HTTPException(409, f"השידור כבר פתוח ב{live.viewer}")
        session = new_id()[:16]
        live.viewer, live.viewer_id, live.session = dev["name"], dev["id"], session
        with_sound = " with sound" if body.sound else ""
        guard.event(f"camera live view{with_sound} started by {dev['name']!r}")
        await asyncio.to_thread(camera.tell_the_laptop,
                                f"שידור חי ממצלמת המחשב{' עם קול' if body.sound else ''} התחיל, ל{dev['name']}")

        async def body_frames():
            started = time.time()
            try:
                async for chunk in live.frames(session, body.sound, settings.live_mic):
                    yield chunk
            finally:
                if live.session == session:
                    live.viewer = live.viewer_id = live.session = None
                guard.event(f"camera live view ended for {dev['name']!r} after {time.time() - started:.0f}s")

        return StreamingResponse(body_frames(), media_type="application/octet-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.websocket("/ws/live-talk")
    async def live_talk(ws: WebSocket) -> None:
        """Hold-to-talk in the live view: the phone's microphone out of the laptop's speakers. Only the device that
        is watching right now, naming its viewing session; it ends with the viewing."""
        ip = ws.client.host if ws.client else ""
        live: camera.LiveView = app.state.live_view
        if not security.allowed_network(ip, net["home"]) or guard.locked_out(ip):
            await ws.close(code=4429)
            return
        await ws.accept()
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
            dev = device_for(str(hello.get("token", "")), ip)
        except (TimeoutError, json.JSONDecodeError, WebSocketDisconnect, AttributeError):
            dev = None
        session = live.session
        if not dev or not session or hello.get("session") != session or dev["id"] != live.viewer_id:
            if not dev:
                guard.failed(ip, "bad token on /ws/live-talk")
            with contextlib.suppress(Exception):
                await ws.close(code=4403, reason="no live view of this device to talk into")
            return
        try:
            speaker = await asyncio.to_thread(live.speaker, settings.live_speaker)
        except Exception as e:
            await ws.close(code=1011, reason=f"no speakers: {e}"[:120])
            return
        guard.event(f"camera live view: {dev['name']!r} talks through the laptop's speakers")
        try:
            while live.session == session:
                try:
                    pcm = await asyncio.wait_for(ws.receive_bytes(), timeout=1)
                except TimeoutError:
                    continue
                if len(pcm) <= 64000:  # two seconds at most per piece
                    await asyncio.to_thread(speaker.play, pcm)
        except (WebSocketDisconnect, RuntimeError, KeyError):
            pass
        finally:
            await asyncio.to_thread(speaker.close)
            with contextlib.suppress(Exception):
                await ws.close()

    @app.get("/api/contacts", dependencies=auth)
    async def list_contacts() -> list[dict]:
        return store.contacts()

    def contact_fields(body: ContactIn) -> tuple[str, str]:
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "contact name is required")
        phone = phone_number(body.phone)
        if not phone:
            raise HTTPException(400, "not a phone number")
        return name, phone

    @app.post("/api/contacts")
    async def add_contact(body: ContactIn, dev: dict = Depends(authorized)) -> list[dict]:
        """The user's own action in Settings: the number as they typed it, checked, never from the model."""
        name, phone = contact_fields(body)
        store.add_contact(name, phone)
        guard.event(f"contact added by {dev['name']!r}")
        return store.contacts()

    @app.patch("/api/contacts/{contact_id}")
    async def edit_contact(contact_id: int, body: ContactIn, dev: dict = Depends(authorized)) -> list[dict]:
        name, phone = contact_fields(body)
        if not store.edit_contact(contact_id, name, phone):
            raise HTTPException(404, "contact not found")
        guard.event(f"contact edited by {dev['name']!r}")
        return store.contacts()

    @app.delete("/api/contacts/{contact_id}", dependencies=auth)
    async def delete_contact(contact_id: int) -> list[dict]:
        store.delete_contact(contact_id)
        return store.contacts()

    @app.get("/api/memories", dependencies=auth)
    async def list_memories() -> list[dict]:
        return store.memories()

    @app.patch("/api/memories/{memory_id}", dependencies=auth)
    async def edit_memory(memory_id: int, body: MemoryText) -> dict:
        if not store.update_memory(memory_id, body.text.strip()):
            raise HTTPException(404, "no such memory")
        return store.get_memory(memory_id) or {}

    @app.delete("/api/memories/{memory_id}", dependencies=auth)
    async def delete_memory(memory_id: int) -> dict:
        """The user deleting their own memory from the app: no approval card, it's their action."""
        if not store.delete_memory(memory_id):
            raise HTTPException(404, "no such memory")
        return {"deleted": memory_id}

    gpu_cache: dict = {"at": 0.0, "value": None}

    @app.get("/api/calendar", dependencies=auth)
    async def calendar_day(day: date) -> dict:
        """External events on one calendar day in the latest snapshot supplied by the phone."""
        cached = store.phone_calendar()
        if not cached:
            return {"synced_at": None, "events": []}
        date_text = day.isoformat()
        midnight = date_text + "T00:00"
        events = []
        for e in cached["events"]:
            if e.get("from_bina") or e["start"][:10] > date_text:
                continue
            if e["start"] < midnight and (e.get("end") or "") <= midnight:
                continue
            events.append({key: e[key] for key in ("title", "start", "end", "all_day", "location") if key in e})
        return {"synced_at": cached["synced_at"], "events": sorted(events, key=lambda e: (not e.get("all_day"), e["start"]))}

    @app.post("/api/calendar", dependencies=auth)
    async def phone_calendar(body: PhoneCalendar) -> dict:
        """The phone shares its calendar (only once the user connected it there): my_calendar reads it."""
        store.set_phone_calendar(body.calendar, [e.model_dump() for e in body.events])
        return {"ok": True, "events": len(body.events)}

    @app.delete("/api/calendar", dependencies=auth)
    async def forget_calendar() -> dict:
        """The user disconnected the calendar on the phone: Bina forgets her copy of it."""
        store.clear_phone_calendar()
        return {"ok": True}

    @app.get("/api/system", dependencies=auth)
    async def system() -> dict:
        """For the desktop's "today" column: the GPU (read at most every 15 s) and who is connected."""
        if time.time() - gpu_cache["at"] > 15:
            gpu_cache["value"] = await asyncio.to_thread(computer.gpu_reading)
            gpu_cache["at"] = time.time()
        online = [d["name"] for d in store.list_devices() if hub.of_device(d["id"])]
        return {"gpu": gpu_cache["value"], "online": online, "model": manager.status.to_dict()}

    # --- the control room (control.py, ui/src/Control.tsx) -----------------------------------

    def today_start() -> float:
        return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    async def model_slot(profile: str | None) -> dict | None:
        """llama-server's own numbers for its one slot: the window, and how much of it the last request used."""
        if not profile or manager.status.state != "ready":
            return None
        try:
            async with httpx.AsyncClient(timeout=2) as client:
                r = await client.get(f"{registry.get(profile).root_url}/slots")
            s = r.json()[0]
        except (httpx.HTTPError, ValueError, KeyError, IndexError, models.UnknownProfile):
            return None
        decoded = ((s.get("next_token") or [{}])[0] or {}).get("n_decoded") or 0
        return {"n_ctx": s.get("n_ctx"), "used": (s.get("n_prompt_tokens") or 0) + decoded, "processing": s.get("is_processing")}

    @app.get("/api/control/brain", dependencies=auth)
    async def control_brain() -> dict:
        """The brain screen: the model, the GPU, the context window, and today in numbers."""
        if time.time() - gpu_cache["at"] > 5:
            gpu_cache["value"] = await asyncio.to_thread(computer.gpu_reading)
            gpu_cache["at"] = time.time()
        name = manager.loaded or settings.default_profile
        m = registry.get(name)
        counts = store.count_messages(today_start())
        tools_today = store.tool_counts(today_start())
        last = control.recent_calls(settings.log_dir / "calls", 1) if calls else []
        return {
            "model": manager.status.to_dict(),
            "profile": {"name": m.name, "file": m.path.name, "ctx": m.ctx, "vision": m.vision, "n_cpu_moe": m.n_cpu_moe},
            "gpu": gpu_cache["value"],
            "context": await model_slot(manager.loaded),
            # what every request starts with, measured in characters (the window's fixed part)
            "fixed_chars": {"system": len(prompt["system"]), "tools": len(json.dumps(toolbox.schemas, ensure_ascii=False))},
            "chars_per_token": chat.CHARS_PER_TOKEN,
            "today": {"messages": counts.get("user", 0), "answers": counts.get("assistant", 0),
                      "tools": sum(sum(s.values()) for s in tools_today.values()),
                      "approved": sum(1 for e in store.tool_messages(today_start(), 500)
                                      if ((e["meta"].get("approval") or {}).get("status") == "approved"))},
            "last_call": last[0] if last else None,
            "running": [{"conversation_id": c, "profile": r.profile} for c, r in turns.items()],
            "network": {"home": net["home"]},
            "devices": {"paired": len(store.list_devices()), "online": sum(1 for d in store.list_devices() if hub.of_device(d["id"]))},
        }

    @app.get("/api/control/activity", dependencies=auth)
    async def control_activity(days: int = Query(1, ge=1, le=30)) -> list[dict]:
        """Every tool step since the start of today (or `days` days), newest first."""
        since = today_start() - (days - 1) * 86_400
        out = []
        for e in store.tool_messages(since, 200):
            meta = e["meta"]
            out.append({"at": e["created_at"], "name": meta.get("name"), "title": meta.get("title") or meta.get("name"),
                        "status": meta.get("status", "done"), "display": meta.get("display", ""),
                        "auto": bool(meta.get("auto")), "by": (meta.get("approval") or {}).get("by", ""),
                        "conversation_id": e["conversation_id"], "conversation": e["conversation"]})
        return out

    def tool_rows() -> list[dict]:
        today, week = store.tool_counts(today_start()), store.tool_counts(today_start() - 6 * 86_400)
        return [{"name": t.name, "title": t.title, "level": str(t.level), "asks_after_outside": t.ask_after_outside,
                 "auto_when_safe": t.safe is not None, "enabled": t.name not in toolbox.disabled,
                 "about": t.description.split(". ")[0][:220], "today": today.get(t.name, {}), "week": week.get(t.name, {})}
                for t in toolbox.tools.values()]

    @app.get("/api/control/tools", dependencies=auth)
    async def control_tools() -> list[dict]:
        return tool_rows()

    @app.put("/api/control/tools/{name}")
    async def control_tool_switch(name: str, body: ToolSwitch, dev: dict = Depends(authorized)) -> list[dict]:
        if name not in toolbox.tools:
            raise HTTPException(404, "no such tool")
        off = set(toolbox.disabled)
        if body.enabled:
            off.discard(name)
        else:
            off.add(name)
        toolbox.set_disabled(off)
        manager.tools = toolbox.schemas  # the warm-up reads the same list the chat sends
        switches.disabled_tools = set(toolbox.disabled)
        switches.save()
        guard.event(f"tool {name} turned {'on' if body.enabled else 'off'} by {dev['name']!r}")
        return tool_rows()

    @app.get("/api/control/made", dependencies=auth)
    async def control_made() -> list[dict]:
        """What Bina made, newest first: pages, camera photos and videos, screenshots."""
        # a file deleted from the folder since (a test page, say) isn't shown as if it could open
        inbox_dir = settings.inbox.resolve() if settings.inbox else None

        def made(f: dict) -> bool:  # an old "share" row is Bina's only when it's in her inbox
            path = Path(f["path"])
            return path.is_file() and (f["source"] == "made" or bool(inbox_dir and path.resolve().is_relative_to(inbox_dir)))

        return [{**public_file(f), "created_at": f["created_at"]} for f in store.files_made() if made(f)]

    def security_state(dev: dict) -> dict:
        devices = [{**d, "current": d["id"] == dev["id"], "online": bool(hub.of_device(d["id"]))} for d in store.list_devices()]
        return {"home_network": net["home"], "home_network_in_toml": settings.home_network, "devices": devices,
                "events": control.security_events(settings.log_dir)}

    @app.get("/api/control/security")
    async def control_security(dev: dict = Depends(authorized)) -> dict:
        return security_state(dev)

    @app.put("/api/control/network")
    async def control_network(body: NetworkSwitch, dev: dict = Depends(authorized)) -> dict:
        """Open or close Bina to the home Wi-Fi, live. Kept in control.json, so a restart keeps it."""
        net["home"] = body.home_network
        switches.home_network = body.home_network
        switches.save()
        refused.clear()  # a refusal from before the change is news again
        for c in list(hub.clients):  # a device already connected from the Wi-Fi is closed out too, not just new ones
            if not security.allowed_network(c.ws.client.host if c.ws.client else "", net["home"]):
                hub.clients.discard(c)
                await c.close(code=4403, reason="not allowed from this network")
        guard.event(f"network: the home network {'opened' if body.home_network else 'closed'} by {dev['name']!r}")
        return security_state(dev)

    @app.get("/api/control/evals", dependencies=auth)
    async def control_evals() -> dict:
        return {"summary": await asyncio.to_thread(control.evals_summary, models.REPO_ROOT / "evals" / "results"),
                "runner": eval_runner.state(), "default_profile": settings.default_profile}

    @app.post("/api/control/evals/run")
    async def control_evals_run(dev: dict = Depends(authorized)) -> dict:
        """One run of every suite on the default model. It waits whenever someone is chatting."""
        if manager.status.game_mode:
            raise HTTPException(409, "game mode is on: the GPU is the game's")
        try:
            eval_runner.start(settings.default_profile)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from None
        guard.event(f"evals started by {dev['name']!r}")
        return {"runner": eval_runner.state()}

    def task_rows() -> list[dict]:
        """A row per series, with its own run status even when the conversation is shared."""
        latest = store.latest_task_runs()
        pending = {r["series"] or r["id"]: r for r in store.reminders("pending") if r["task"]}
        cutoff = time.time() - 30 * 86400
        for series, job in latest.items():
            if series not in pending and (job["finished_at"] is None or job["finished_at"] >= cutoff):
                if r := store.get_reminder(job["occurrence_id"]):
                    pending[series] = r
        out = []
        for series, r in pending.items():
            job = latest.get(series, {})
            conv_id = job.get("conversation_id")
            out.append({"id": r["id"], "title": r["text"], "instructions": r["task"], "due_at": r["due_at"],
                        "repeat": r["repeat"], "conversation_id": conv_id if conv_id and store.get_conversation(conv_id) else None,
                        "pending": r["state"] == "pending", "last_run": job.get("started_at") or job.get("finished_at"),
                        "status": job.get("status"), "last_error": job.get("error"), "run_id": job.get("id"),
                        "result": (job.get("result") or "")[:600] or None})
        return out

    def bina_inbox() -> dict:
        """What Bina did on her own lately (task results, ready messages), and what she'll do by herself."""
        names = {c["phone"]: c["name"] for c in store.contacts()}
        since = time.time() - 30 * 86400
        sent: list[dict] = [
            {"key": f"task-run-{r['id']}", "kind": "task", "title": r["title"],
             "body": r["body"][:600], "at": r["at"], "conversation_id": r["conversation_id"]}
            for r in store.recent_task_results(since) if r["body"]
        ]
        for r in [*store.reminders("fired"), *store.reminders("seen")]:
            if r.get("send_to") and r.get("message") and r["due_at"] >= since:
                who = names.get(r["send_to"], "+" + r["send_to"])
                sent.append({"key": f"r{r['id']}", "kind": "message", "title": f"הודעה ל{who}",
                             "body": r["message"], "at": r["due_at"], "conversation_id": r.get("conversation_id"),
                             "wa": f"https://wa.me/{r['send_to']}?text={quote(r['message'])}"})
        sent.sort(key=lambda x: -x["at"])
        tasks = {t["id"]: t for t in task_rows()}
        planned = []
        for r in store.reminders("pending"):
            if r.get("task"):
                planned.append({"id": r["id"], "kind": "task", "title": r["text"], "detail": r["task"][:200],
                                "due_at": r["due_at"], "repeat": r.get("repeat") or "",
                                "allowed": [x for x in (r.get("allowed") or "").split(",") if x],
                                "conversation_id": (tasks.get(r["id"]) or {}).get("conversation_id")})
            elif r.get("send_to"):
                who = names.get(r["send_to"], "+" + r["send_to"])
                planned.append({"id": r["id"], "kind": "message", "title": f"הודעה ל{who}",
                                "detail": r.get("compose") or r["text"], "due_at": r["due_at"],
                                "repeat": r.get("repeat") or "", "allowed": [], "conversation_id": r.get("conversation_id")})
        return {"sent": sent[:40], "planned": planned}

    @app.get("/api/bina", dependencies=auth)
    async def get_bina_inbox() -> dict:
        return bina_inbox()

    @app.put("/api/bina/planned/{reminder_id}/allowed")
    async def set_allowed(reminder_id: int, body: Allowed, dev: dict = Depends(authorized)) -> dict:
        """The user grants (or takes back) a task's standing approvals, from its row on Bina's screen."""
        r = store.get_reminder(reminder_id)
        if r is None or not r.get("task") or r["state"] != "pending":
            raise HTTPException(404, "no such scheduled task")
        allowed = ",".join(dict.fromkeys(x for x in body.allowed if x in ("weather", "web_search")))
        store.set_reminder_allowed(reminder_id, allowed)
        guard.event(f"task #{reminder_id} standing approvals set to {allowed or 'none'!r} by {dev['name']!r}")
        return bina_inbox()

    @app.get("/api/control/tasks", dependencies=auth)
    async def control_tasks() -> list[dict]:
        return task_rows()

    @app.post("/api/control/tasks")
    async def control_add_task(body: ScheduleTask, dev: dict = Depends(authorized)) -> list[dict]:
        """The user adding a task in the control room: their own action, so no card."""
        try:
            rule = repeat_rule(body)
            due = align_first(parse_when(body.when, datetime.now()), rule)
        except ToolError as e:
            raise HTTPException(400, direct.explain(e)[0]) from None
        title, instructions = body.title.strip(), body.instructions.strip()
        if not title or len(instructions) < 5:
            raise HTTPException(422, "a task needs a title and instructions of at least five characters")
        r = store.add_reminder(title, due.timestamp(), None, rule, task=instructions,
                               allowed=",".join(dict.fromkeys(body.may_use)))
        await reminders_changed(r)
        guard.event(f"task #{r['id']} {r['text']!r} added by {dev['name']!r}")
        return task_rows()

    @app.post("/api/control/tasks/{task_id}/run")
    async def control_run_task(task_id: int, dev: dict = Depends(authorized)) -> dict:
        """Run a task now, once; its schedule stays as it was."""
        if manager.status.game_mode:
            raise HTTPException(409, "מצב משחק: המודל ירד מהכרטיס, אז המשימה לא יכולה לרוץ עכשיו.")
        run_id = store.queue_manual_task_run(task_id)
        if run_id is None:
            raise HTTPException(404, "המשימה כבר לא בלו״ז.")
        clock.wake_tasks()
        guard.event(f"task #{task_id} requested now by {dev['name']!r} (run #{run_id})")
        return {"started": task_id, "run_id": run_id}

    # ---- tools run straight from the app, no conversation (direct.py, 30.11) ----

    def setup_missing() -> dict[str, dict[str, str]]:
        """Tools that can't work yet, and where to set them up: said before he types, not after."""
        secrets = config.load_secrets(settings.data_dir)
        out: dict[str, dict[str, str]] = {}
        if not secrets.get("camera_code"):
            out["camera_photo"] = {"say": "המצלמה כבויה עד שקובעים קוד אישי בהגדרות.", "fix": "settings/advanced"}
        if not (secrets.get("gmail_address") and secrets.get("gmail_app_password")):
            out["email_search"] = {"say": "המייל עוד לא מחובר. מחברים פעם אחת בהגדרות.", "fix": "settings/connections"}
        if not store.phone_calendar():
            out["my_calendar"] = {"say": "היומן עוד לא מחובר. מחברים פעם אחת, באפליקציה בטלפון.", "fix": "settings/phone"}
        if claude.find_cli() is None:
            out["ask_claude"] = {"say": claude.NO_CLI, "fix": ""}
        return out

    @app.get("/api/tools", dependencies=auth)
    async def tools_list(all: bool = False) -> list[dict]:  # noqa: A002 (the query's name)
        """`all`: also the ones switched off, marked (an app from before 2.12 doesn't know the mark)."""
        missing = setup_missing()
        return [{**row, "setup": missing.get(row["name"])} for row in direct.catalog(toolbox, off=all)]

    @app.get("/api/runs", dependencies=auth)
    async def runs_list(tool: str = Query("", max_length=60), limit: int = Query(40, ge=1, le=100)) -> list[dict]:
        return tool_runs.listing(limit, tool)

    @app.post("/api/runs")
    async def runs_start(body: RunStart, dev: dict = Depends(authorized)) -> dict:
        """Start a tool. The core runs it to the end, whatever happens to the sheet it was started from."""
        try:
            return runs.public(await tool_runs.start(body.tool, body.text, dev, args=body.args, fresh=body.fresh,
                                                     parent=body.parent))
        except (direct.DirectError, ToolError) as err:
            raise HTTPException(422, refusal(err)) from None

    def refusal(err: Exception) -> dict[str, str]:
        message, detail, fix = direct.explain(err)
        return {"message": message, "detail": detail, "fix": fix}

    def run_or_404(run_id: str) -> dict:
        if (r := tool_runs.get(run_id)) is None:
            raise HTTPException(404, "ההרצה הזאת כבר לא שמורה")
        return r

    @app.get("/api/runs/{run_id}", dependencies=auth)
    async def runs_get(run_id: str) -> dict:
        tool_runs.expire()
        return runs.public(run_or_404(run_id))

    @app.post("/api/runs/{run_id}/confirm")
    async def runs_confirm(run_id: str, body: RunConfirm, dev: dict = Depends(authorized)) -> dict:
        """The owner's tap on the card. What runs is exactly the card's arguments, and the card is built again here."""
        run_or_404(run_id)
        try:
            return runs.public(await tool_runs.confirm(run_id, body.code, dev))
        except runs.Refused as err:
            raise HTTPException(403, str(err)) from None
        except (direct.DirectError, ToolError) as err:
            raise HTTPException(422, refusal(err)) from None

    @app.post("/api/runs/{run_id}/cancel", dependencies=auth)
    async def runs_cancel(run_id: str) -> dict:
        run_or_404(run_id)
        try:
            return runs.public(await tool_runs.cancel(run_id))
        except direct.DirectError as err:
            raise HTTPException(409, str(err)) from None

    @app.post("/api/runs/{run_id}/seen", dependencies=auth)
    async def runs_seen(run_id: str) -> dict:
        run_or_404(run_id)
        return runs.public(await tool_runs.seen(run_id))  # type: ignore[arg-type]

    @app.delete("/api/runs", dependencies=auth)
    async def runs_clear() -> dict:
        n = store.delete_tool_runs()
        await hub.broadcast({"type": "tool.runs", "runs": tool_runs.open()})
        return {"deleted": n}

    @app.delete("/api/runs/{run_id}", dependencies=auth)
    async def runs_delete(run_id: str) -> dict:
        if not store.delete_tool_runs(run_id):
            raise HTTPException(409, "רק הרצה שהסתיימה אפשר למחוק")
        await hub.broadcast({"type": "tool.runs", "runs": tool_runs.open()})
        return {"deleted": 1}

    @app.post("/api/tools/{name}/prepare")
    async def tools_prepare(name: str, body: ToolText, dev: dict = Depends(authorized)) -> dict:
        """The arguments a run would use, and whether the owner should see the card first (a model filled them in,
        the command is dangerous, or the camera needs his code)."""
        try:
            e, t = direct.entry_tool(toolbox, name)
            if e.mode == "model":
                if not body.text.strip():
                    raise direct.DirectError("צריך לכתוב מה לעשות")
                if manager.status.game_mode:
                    raise direct.DirectError("מצב משחק: המודל ירד מהכרטיס, אז אין מי שימלא את הכלי. כלים בלי מילוי עובדים.")
                try:
                    m = await manager.ensure(manager.loaded or settings.default_profile)
                    raw = await direct.fill(m.base_url, t, body.text, chat.stamp(time.time()))
                except (CardBusy, GameModeOn, ModelFailed, httpx.HTTPError, ValueError, KeyError) as err:
                    raise direct.DirectError(f"המודל לא זמין כרגע ({type(err).__name__})") from None
            else:
                raw = direct.text_args(e, body.text)
            args = direct.checked(toolbox, t, raw)
            # read_only() asks PowerShell's parser (~0.3s): off the event loop, like the agent does
            ok = await asyncio.to_thread(direct.needs_ok, t, args)
            card = direct.preview(t, args, tool_context((await task_conversation())["id"], body.text)) if ok else None
        except (direct.DirectError, ToolError) as err:
            raise HTTPException(422, direct.hebrew(err)) from None
        confirm = card is not None and (e.mode == "model" or card.danger is not None or card.needs_code)
        return {"args": args.model_dump(), "card": direct.card(card), "confirm": confirm}

    @app.post("/api/tools/{name}/run")
    async def tools_run(name: str, body: ToolRun, dev: dict = Depends(authorized)) -> dict:
        """Runs it. The owner's tap is the approval: the app showed him the exact arguments (what he typed, or the
        tool's own card for anything a model filled in). The card is built again here: the block list lives in it."""
        who = f"direct {name} by {dev['name']!r}"
        try:
            e, t = direct.entry_tool(toolbox, name)
            args = direct.checked(toolbox, t, body.args)
            ctx = tool_context((await task_conversation())["id"], body.text)
            ok = await asyncio.to_thread(direct.needs_ok, t, args)
            card = direct.preview(t, args, ctx) if ok else None
            if card is not None and card.needs_code:
                # the live view's lock: three wrong codes close the camera for a while, whichever way they came in
                if why := await camera_code(body.code.strip()):
                    guard.event(f"{who}: refused ({why})")
                    raise HTTPException(403, why)
            guard.event(f"{who}: {json.dumps(args.model_dump(), ensure_ascii=False)[:2100]}")
            if name == "ask_claude":
                async with tool_runs.claude_lock:
                    result = await claude.ask_direct(args.question, ctx, body.fresh)
            else:
                result = await direct.run(t, args, ctx)
        except (direct.DirectError, ToolError) as err:
            guard.event(f"{who}: failed ({str(err)[:200]})")
            raise HTTPException(422, direct.hebrew(err)) from None
        guard.event(f"{who}: {result.display or 'done'}")
        # outside content (a page, the news, mail) comes back marked: the app won't pass it on into notes or memory
        return {"text": result.text, "display": result.display, "file": result.file, "untrusted": bool(result.untrusted)}

    @app.get("/api/control/gpu", dependencies=auth)
    async def control_gpu() -> dict:
        """Who is on the card right now, and what smart game mode is doing (gpuwatch.py)."""
        occupants = await asyncio.to_thread(gpu.occupants) if gpu else []
        snap = gpu_seen["snap"]
        return {"watching": gpu is not None, "occupants": occupants, "games": switches.games,
                "running": snap.games, "auto_game": policy.auto_game, "waiting": policy.want_load,
                "heavy_mb": gpuwatch.HEAVY_MB, "checked": gpu_seen["at"]}

    @app.put("/api/control/games", dependencies=auth)
    async def control_games(body: Games) -> dict:
        """The games that take the GPU from Bina by themselves: process names, as Task Manager shows them."""
        names = []
        for g in body.games:
            g = re.sub(r"\.exe$", "", g.strip(), flags=re.I)
            if g and re.fullmatch(r"[\w .()+-]{1,60}", g) and g.lower() not in {n.lower() for n in names}:
                names.append(g)
        switches.games = names[:30]
        switches.save()
        return await control_gpu()

    @app.get("/api/control/embeddings", dependencies=auth)
    async def control_embeddings() -> dict:
        return semantic.state()

    @app.post("/api/control/embeddings/download")
    async def control_embeddings_download(dev: dict = Depends(authorized)) -> dict:
        """The user's tap is the approval: 635 MB from Hugging Face, then the model starts and indexing begins."""
        if semantic.embedder.present or semantic.embedder.download["status"] == "running":
            raise HTTPException(409, "already there, or downloading")
        guard.event(f"embedding model download ({embed.NAME}, {embed.SIZE} bytes) approved by {dev['name']!r}")
        in_background(semantic.embedder.fetch())
        return semantic.state()

    @app.get("/api/control/calls", dependencies=auth)
    async def control_calls(limit: int = Query(40, ge=1, le=200)) -> list[dict]:
        """The newest model calls from the call log."""
        if not calls:
            return []
        return await asyncio.to_thread(control.recent_calls, settings.log_dir / "calls", limit)

    @app.get("/api/search", dependencies=auth)
    async def search(q: str = "") -> dict:
        """Ctrl+K: conversations by title, messages by their words, memories."""
        q = q.strip()[:100]
        if not q:
            return {"conversations": [], "messages": [], "memories": []}
        low = q.casefold()
        titles = [c for c in store.list_conversations() if low in (c["title"] or "").casefold()][:8]
        messages = [{**m, "content": m["content"][:240]} for m in store.search_messages(q, limit=12)]
        return {"conversations": titles, "messages": messages, "memories": store.memories(q, limit=6)}

    @app.get("/api/memory-suggestions", dependencies=auth)
    async def memory_suggestions() -> list[dict]:
        """What Bina suggests keeping, waiting for the user; each with the memory it changes as it is now."""
        return store.suggestions()

    @app.post("/api/memory-suggestions/{suggestion_id}")
    async def decide_memory(suggestion_id: int, body: SuggestionAnswer, dev: dict = Depends(authorized)) -> dict:
        """Accept (maybe with the text edited) or decline. Accepting is the user's own action, like
        editing a memory in Settings, so there is no approval card on top of it."""
        s = store.get_suggestion(suggestion_id)
        if not s or s["state"] != "pending":
            raise HTTPException(404, "no such suggestion waiting")
        if body.accept and s["op"] != "add" and s["memory_text"] is None:
            store.decide_suggestion(suggestion_id, "stale")  # the memory was deleted meanwhile
            raise HTTPException(409, "the memory it changes is gone")
        if body.accept:
            text = (body.text or s["text"]).strip()
            if s["op"] == "add":
                store.add_memory(text, s["conversation_id"])
            elif s["op"] == "update":
                store.update_memory(s["memory_id"], text)
            else:
                store.delete_memory(s["memory_id"])
        store.decide_suggestion(suggestion_id, "accepted" if body.accept else "declined")
        guard.event(f"memory suggestion #{suggestion_id} ({s['op']}) {'accepted' if body.accept else 'declined'} "
                    f"by {dev['name']!r}")
        pending = store.pending_suggestions()
        await hub.broadcast({"type": "memory.suggestions", "pending": pending})
        return {"pending": pending}

    @app.patch("/api/reminders/{reminder_id}", dependencies=auth)
    async def update_reminder(reminder_id: int, body: ReminderPatch) -> dict:
        item = store.get_reminder(reminder_id)
        if not item or item["state"] != "pending":
            raise HTTPException(404, "אין משימה עתידית כזו")
        if item["alarm"]:
            raise HTTPException(409, "את השעון המעורר משנים באפליקציית השעון")
        try:
            text, due_at = edit_fields(item, body, datetime.now())
        except ToolError as e:
            raise HTTPException(400, str(e)) from None
        updated = store.edit_reminder(reminder_id, text, due_at)
        if not updated:
            raise HTTPException(409, "המשימה כבר לא ממתינה")
        await reminders_changed(updated)
        return updated

    @app.delete("/api/reminders/{reminder_id}")
    async def cancel_reminder(reminder_id: int, dev: dict = Depends(authorized)) -> dict:
        """The user cancelling an upcoming reminder in Settings (a repeating one: the whole series,
        since the next one is only created when this one fires). Their own action: no card."""
        r = store.set_reminder_state(reminder_id, "cancelled", only_from=("pending",))
        if not r:
            raise HTTPException(404, "no such upcoming reminder")
        await reminders_changed(r)  # the phone's schedule and the clock follow
        return r

    @app.get("/api/notes", dependencies=auth)
    async def notes() -> list[dict]:
        return store.find_notes(limit=500)

    @app.patch("/api/notes/{note_id}", dependencies=auth)
    async def edit_note(note_id: int, body: NoteEdit) -> dict:
        """The owner editing his own note in the app."""
        if not body.text.strip():
            raise HTTPException(422, "הערה לא יכולה להיות ריקה")
        n = store.update_note(note_id, body.text.strip(), body.title.strip())
        if n is None:
            raise HTTPException(404, "no such note")
        return n

    @app.delete("/api/notes/{note_id}", dependencies=auth)
    async def delete_note(note_id: int) -> dict:
        if not store.delete_note(note_id):
            raise HTTPException(404, "no such note")
        return {"deleted": note_id}

    @app.post("/api/reminders")
    async def add_reminder_direct(body: AddReminder, dev: dict = Depends(authorized)) -> dict:
        """A reminder the user set up themselves (a routine from the Tasks screen): their own action, no card."""
        try:
            rule = repeat_rule(body)
            due = align_first(parse_when(body.when, datetime.now()), rule)
        except ToolError as e:
            raise HTTPException(400, direct.explain(e)[0]) from None
        r = store.add_reminder(body.text.strip(), due.timestamp(), None, rule, alarm=body.alarm,
                               duration=body.duration_minutes, nag=0 if body.alarm else body.until_done)
        await reminders_changed(r)
        guard.event(f"reminder #{r['id']} {r['text']!r} ({rule or 'once'}) added by {dev['name']!r}")
        return r

    @app.post("/api/reminders/{reminder_id}/done", dependencies=auth)
    async def reminder_done(reminder_id: int) -> dict:
        """"בוצע" on a reminder that went off (the banner, the notification): it and its follow-ups stop."""
        changed = store.reminder_done(reminder_id)
        for r in changed:
            await hub.broadcast({"type": "reminder", "reminder": r})
        if changed:
            clock.poke()
        return {"changed": [r["id"] for r in changed]}

    @app.post("/api/reminders/{reminder_id}/snooze", dependencies=auth)
    async def reminder_snooze(reminder_id: int, body: Snooze) -> dict:
        """"עוד 10 דקות": this one is put away and the same reminder comes back once, later."""
        r = store.get_reminder(reminder_id)
        if not r or r["task"] or r["send_to"] or r["state"] not in ("fired", "seen", "pending"):
            raise HTTPException(404, "אין תזכורת כזו לדחות")
        for done in store.reminder_done(reminder_id):
            await hub.broadcast({"type": "reminder", "reminder": done})
        later = store.add_reminder(r["text"], time.time() + body.minutes * 60, r["conversation_id"], nag=r["nag"])
        await reminders_changed(later)
        return later

    @app.get("/api/reminders", dependencies=auth)
    async def reminders() -> list[dict]:
        """Upcoming reminders and occurrences that still need the user's attention."""
        return store.reminders("pending", "fired", "draft_failed")

    @app.get("/api/reminders/local", dependencies=auth)
    async def local_reminder_capability() -> dict:
        return {"enabled": True}

    @app.put("/api/reminders/local")
    async def register_local_reminders(body: LocalReminderSchedule, dev: dict = Depends(authorized)) -> dict:
        store.set_local_reminders(dev["id"], [(item.id, item.due_at) for item in body.scheduled])
        return {"enabled": True}

    @app.post("/api/pairing", dependencies=auth)
    async def new_pairing() -> dict:
        """A one-time code for the "connect a device" screen. The QR carries the code, never a token."""
        code, expires = issue_pairing_code(store)
        # the address the new device will use: the home network's, or Tailscale's when that's off
        here = lan_addresses() if net["home"] else tailscale_addresses()
        urls = [f"http://{ip}:{settings.port}/#code={code}" for ip in here] if lan else []
        return {"lan": lan, "home_network": net["home"], "code": code, "expires_at": expires, "urls": urls}

    @app.get("/api/devices")
    async def devices(dev: dict = Depends(authorized)) -> list[dict]:
        return [{**d, "current": d["id"] == dev["id"], "online": bool(hub.of_device(d["id"]))}
                for d in store.list_devices()]

    @app.delete("/api/devices/{device_id}")
    async def remove_device(device_id: str, dev: dict = Depends(authorized)) -> dict:
        if not store.delete_device(device_id):
            raise HTTPException(404, "no such device")
        guard.event(f"device {device_id[:8]} removed by {dev['name']!r}")
        for c in hub.of_device(device_id):  # its open sockets go now, not at the next request
            hub.clients.discard(c)
            await c.close(code=4401, reason="device removed")
        return {"removed": device_id}

    # --- WebSocket ------------------------------------------------------------------------

    async def start_turn(msg: ChatSend, client: Client) -> None:
        profile = msg.profile or settings.default_profile
        request_id = msg.request_id
        # Keep the legacy new-conversation event, which also puts a live sender in the new chat.
        echo_ref = msg.client_ref or request_id
        ref = {"client_ref": echo_ref} if echo_ref else {}
        key = (client.device_id, request_id) if request_id else None

        def push(event: dict) -> None:
            client.push(json.dumps(event, ensure_ascii=False))

        def reject(message: str, legacy: str | None = None) -> None:
            if request_id:
                push({"type": "chat.receipt", "request_id": request_id, "accepted": False, "message": message})
            else:
                push({"type": "error", "conversation_id": msg.conversation_id, "message": legacy or message, **ref})

        def acknowledge(receipt: dict, *, replayed: bool = False) -> None:
            if request_id:
                push({"type": "chat.receipt", "request_id": request_id, "accepted": True,
                      "replayed": replayed, **receipt})

        if key:
            # A replacement socket may retry while the original is still resolving memories.
            while pending := pending_receipts.get(key):
                await pending.wait()
            if receipt := store.chat_receipt(*key):
                acknowledge(receipt, replayed=True)
                return
        if not guard.messages.hit(client.device_id):
            reject("יותר מדי הודעות בזמן קצר. אפשר לנסות שוב בעוד רגע.", "too many messages in a minute, slow down")
            return
        try:
            registry.get(profile)
        except models.UnknownProfile as e:
            reject(e.args[0])
            return
        if reason := busy_with_other_model(profile):
            reject(reason)
            return

        files = [store.get_file(i) for i in dict.fromkeys(msg.attachments)]
        if any(f is None or f["source"] != "upload" for f in files):
            reject("אחד הקבצים המצורפים חסר. אפשר לצרף אותו שוב.", "an attached file is missing; send it again")
            return
        text = msg.text.strip()
        if not text and not files:
            reject("ההודעה ריקה.")
            return

        target = msg.conversation_id
        if target and (target in turns or target in preparing_turns):
            reject("בינה עדיין עונה בשיחה הזאת. אפשר לנסות שוב כשהתשובה תסתיים.")
            return

        if target:
            preparing_turns.add(target)
        if key:
            pending_receipts[key] = asyncio.Event()
        try:
            reviewer.interrupt()  # the user comes first: an idle memory review gives up the model
            history = store.messages(target) if target else []
            meta: dict = {"attachments": [public_file(f) for f in files]} if files else {}  # type: ignore[arg-type]
            recalled = store.match_memories(text)
            if semantic.ready and len(recalled) < 3:
                with contextlib.suppress(Exception):
                    have = {m["id"] for m in recalled}
                    for match_id, _ in await semantic.search("memory", text, 3, floor=embed.MEMORY_MATCH):
                        if int(match_id) not in have and (m := store.get_memory(int(match_id))) and len(recalled) < 3:
                            recalled.append(m)
            if recalled:
                meta["recalled"] = [{"id": m["id"], "text": m["text"]} for m in recalled]
            if reason := busy_with_other_model(profile):
                reject(reason)
                return
            accepted = store.accept_chat(target, chat.title_from(text or files[0]["name"]), text, meta,
                                         client.device_id, request_id)
            if not accepted:
                reject("השיחה כבר לא קיימת. אפשר לפתוח שיחה חדשה.")
                return
            conv, user_msg = accepted
            conv_id = conv["id"]
            if not target:
                await hub.broadcast({"type": "conversation", "id": conv_id, "title": conv["title"], **ref})
            acknowledge({"conversation_id": conv_id, "message_id": user_msg["id"], "title": conv["title"]})
            await hub.broadcast({"type": "turn.start", "conversation_id": conv_id, "message": user_msg})
            turns[conv_id] = Running(task=asyncio.create_task(run(conv_id, profile, msg.think, [*history, user_msg],
                                                                 request_id=request_id)), profile=profile)
        finally:
            if target:
                preparing_turns.discard(target)
            if key:
                pending_receipts.pop(key).set()

    async def run(conv_id: str, profile: str, think: bool, history: list[dict],
                  standing: frozenset[str] = frozenset(), scheduled: tuple[dict, dict] | None = None,
                  request_id: str | None = None) -> None:
        tool_failure: str | None = None

        async def emit(event: dict) -> None:
            nonlocal tool_failure
            if scheduled:
                job, reminder = scheduled
                if event["type"] == "tool.result":
                    meta = event["message"]["meta"]
                    if meta.get("status") != "done" and tool_failure is None:
                        tool_failure = f"השלב ״{meta.get('title') or meta.get('name') or 'כלי'}״ לא הושלם"
                if event["type"] == "error":
                    await task_failure(job, reminder, "failed", tool_failure or "לא ניתן היה להשלים את ההרצה", conv_id)
                    return
                if event["type"] == "turn.end":
                    event = {**event, "task_run_id": job["id"], "task_title": reminder["text"]}
                    if event.get("stopped"):
                        changed = store.finish_task_run(job["id"], "cancelled", "ההרצה נעצרה")
                    elif tool_failure or not (event.get("message") or {}).get("content", "").strip():
                        error = tool_failure or "לא התקבלה תוצאה"
                        event["task_error"] = error
                        changed = store.finish_task_run(job["id"], "failed", error)
                    else:
                        changed = store.finish_task_run(job["id"], "succeeded", result_message_id=event["message"]["id"])
                    if changed:
                        await hub.broadcast({"type": "task.status", "run_id": job["id"]})
            if request_id and event["type"] in ("turn.end", "error"):
                event = {**event, "request_id": request_id}
            await hub.broadcast(event)

        try:
            try:
                # shield: "stop" during a model load cancels this turn, not the load itself
                m = await asyncio.shield(manager.ensure(profile))
            except (GameModeOn, ModelFailed, CardBusy) as e:
                if isinstance(e, CardBusy):
                    policy.want_load = True
                if scheduled:
                    guard.event(f"task run #{scheduled[0]['id']} model unavailable: {e}")
                await emit({"type": "error", "conversation_id": conv_id, "message": str(e)})
                return
            except asyncio.CancelledError:  # stopped while the model was loading: end the turn everywhere
                if task := asyncio.current_task():
                    task.uncancel()
                await emit({"type": "turn.end", "conversation_id": conv_id, "message": None, "stopped": True})
                return
            tool_ctx = tool_context(conv_id)
            turn = agent.Turn(conversation_id=conv_id, profile=profile, think=think or m.think, model=m,
                              system=prompt["lean" if m.prompt == "lean" else "system"],
                              llm=functools.partial(llm_stream, sampling=dict(m.sampling)) if m.sampling and not llm else llm_stream, emit=emit, store=store, toolbox=toolbox, approvals=approvals,
                              tool_ctx=tool_ctx, draft=turns[conv_id].draft, on_error=guard.event, standing=standing,
                              log=calls.write if calls else None)
            try:
                await agent.run_turn(turn, history)
            except Exception as e:  # llama-server died or answered with an error
                if scheduled:
                    guard.event(f"task run #{scheduled[0]['id']} generation failed: {e!r}")
                await emit({"type": "error", "conversation_id": conv_id, "message": f"generation failed: {e}"})
        finally:
            turns.pop(conv_id, None)

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        ip = ws.client.host if ws.client else ""
        if not security.allowed_network(ip, net["home"]) or guard.locked_out(ip) \
                or guard.pending[ip] >= guard.max_pending_sockets_per_ip:
            await ws.close(code=4429)
            return
        guard.pending[ip] += 1
        try:
            await ws.accept()
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=5))
            dev = device_for(str(hello.get("token", "")), ip) if hello.get("type") == "hello" else None
        except (TimeoutError, json.JSONDecodeError, WebSocketDisconnect, AttributeError):
            dev = None
        finally:
            guard.pending[ip] -= 1
        if not dev:
            guard.failed(ip, "bad token on /ws")
            with contextlib.suppress(Exception):
                await ws.close(code=4401, reason="this device isn't paired")
            return
        if len(hub.of_device(dev["id"])) >= guard.max_sockets_per_device:
            await ws.close(code=4429, reason="too many connections from this device")
            return

        client = Client(ws, dev["id"])
        hub.clients.add(client)
        client.push(json.dumps({"type": "ready", "model": manager.status.to_dict(), "running": list(turns),
                                "device": {"id": dev["id"], "name": dev["name"]},
                                "approvals": approvals.all(), "reminders": store.reminders("fired", "draft_failed"),
                                "memory_suggestions": store.pending_suggestions(), "chat_receipts": True,
                                "runs": tool_runs.open()}, ensure_ascii=False))
        try:
            while True:
                raw = await ws.receive_text()
                client.heard = time.time()
                if len(raw) > 200_000:
                    client.push(json.dumps({"type": "error", "message": "message too large"}))
                    continue
                data = json.loads(raw)
                kind = data.get("type") if isinstance(data, dict) else None
                try:
                    if kind == "chat.send":
                        await start_turn(ChatSend.model_validate(data), client)
                    elif kind == "chat.stop":
                        stop = ChatStop.model_validate(data)
                        if t := turns.get(stop.conversation_id):
                            t.task.cancel()
                    elif kind == "approval.response":
                        # any paired device may answer; the first answer wins and the others' cards close
                        ans = ApprovalResponse.model_validate(data)
                        approvals.answer(ans.id, ans.approved, dev["name"], ans.code)
                    elif kind == "reminder.ack":
                        ack = ReminderAck.model_validate(data)
                        for seen in store.reminder_done(ack.id):  # an "until I do it" chain stops with it
                            await hub.broadcast({"type": "reminder", "reminder": seen})
                    elif kind == "ping":
                        client.push('{"type":"pong"}')
                    elif kind == "presence":  # the app went to the background, or came back
                        client.looking = bool(data.get("looking"))
                        client.native = bool(data.get("native", client.native))
                    elif kind == "phone.done":  # the phone app did (or couldn't do) a phone_action
                        if (wait := phone_waits.get(str(data.get("id")))) and not wait.done():
                            wait.set_result("done" if data.get("ok") else str(data.get("error") or "failed")[:200])
                    else:
                        client.push(json.dumps({"type": "error", "message": f"unknown message type {kind!r}"}))
                except ValueError as e:  # pydantic validation
                    ref = data.get("request_id") if kind == "chat.send" else None
                    if isinstance(ref, str) and 0 < len(ref) <= 64:
                        client.push(json.dumps({"type": "chat.receipt", "request_id": ref, "accepted": False,
                                                "message": "השרת לא יכול לקבל את ההודעה הזאת. אפשר לערוך ולנסות שוב."}))
                    else:
                        client.push(json.dumps({"type": "error", "message": str(e)[:300]}))
        except (WebSocketDisconnect, json.JSONDecodeError, RuntimeError):
            pass
        finally:
            hub.clients.discard(client)
            client.queue.put_nowait(None)

    # --- the UI (built by `npm run build` in ui/) -----------------------------------------

    if (ui_dist / "index.html").exists():
        index = ui_dist / "index.html"
        app.mount("/assets", StaticFiles(directory=ui_dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            file = (ui_dist / path).resolve()
            if path and file.is_file() and file.is_relative_to(ui_dist.resolve()):
                return FileResponse(file)
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def serve(*, lan: bool = False, port: int | None = None, autoload: bool | None = None,
          on_ready: Callable[[config.Settings, Store], None] | None = None) -> None:
    import dataclasses

    import uvicorn

    registry = models.load()
    settings = config.load(registry)
    if port is not None:
        settings = dataclasses.replace(settings, port=port)
    if autoload is not None:
        settings = dataclasses.replace(settings, autoload=autoload)
    # the real core watches the GPU and can show notifications on this computer (smart game mode)
    app = create_app(registry, settings, lan=lan, gpu=gpuwatch.Sampler(settings.data_dir), notify=camera.tell_quietly)
    if on_ready:
        on_ready(settings, app.state.store)
    uvicorn.run(app, host="0.0.0.0" if lan else "127.0.0.1", port=settings.port, log_level="warning",
                ws_ping_interval=20, ws_ping_timeout=20, ws_max_size=256 * 1024, server_header=False)
