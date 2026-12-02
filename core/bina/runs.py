"""A tool run from the app, start to finish, kept here and not in the open sheet (2.12).

Until now the app drove each step itself (prepare, then run) and the result lived in the sheet: closing it, locking
the phone or losing the connection threw away a three-minute answer from Claude or a page that took a minute to write.
Now the app starts a run and looks at it. The core does the rest, writes every change down and broadcasts it
(`tool.run`), so any device can open it, a finished one waits in "מחכה לך" until it's read, and a phone that isn't
looking gets a notification.

    preparing → (confirm →) running → done | failed        cancelled: by the owner, before anything ran

The approval gate is direct.py's, unchanged: a write or external tool runs only what the owner typed himself, or
exactly what he saw on the card. The card is rendered by code and built again when he confirms: if it no longer says
the same thing, he's asked again. The camera takes his code, with the live view's lock. Everything is in security.log.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from bina import chat, direct
from bina.manager import CardBusy, GameModeOn, ModelFailed
from bina.store import Store, new_id
from bina.tools import Context, Level, Result, Tool, Toolbox, ToolError, claude

KEEP, KEEP_S = 100, 30 * 86400
CONFIRM_S = 24 * 3600  # a card filled in by the model waits a day, then it's dropped
MAX_AT_ONCE = 6
ACTIVE = ("preparing", "running")
FINISHED = ("done", "failed", "cancelled")

GAME = "מצב משחק: המודל ירד מהכרטיס, אז אין מי שימלא את הכלי."


def no_model(name: str, why: str, fix: str = "retry", detail: str = "") -> direct.DirectError:
    """There's no model to fill the tool in. What has a form of its own can still be filled in by hand."""
    if name in direct.FORMS:
        return direct.DirectError(f"{why} אפשר למלא ביד.", fix="form", detail=detail)
    return direct.DirectError(why, fix=fix, detail=detail)


class Refused(Exception):
    """The camera's code (403)."""


@dataclass
class Deps:
    """What a run needs from the server."""
    store: Store
    toolbox: Toolbox
    broadcast: Callable[[dict[str, Any]], Awaitable[None]]
    log: Callable[[str], None]  # security.log
    context: Callable[[str], Awaitable[Context]]  # the owner's own words -> a tool context
    model: Callable[[], Awaitable[Any]]  # the loaded model, loading it if needed
    model_state: Callable[[], str]  # "ready" | "game" | anything else: not loaded
    check_code: Callable[[str], Awaitable[str | None]]  # the camera's code: None, or why not
    away: Callable[[dict[str, Any]], Awaitable[None]]  # a run that finished or waits while its device isn't looking
    interrupt: Callable[[], None]  # an idle memory review gives up the model
    fill: Callable[..., Awaitable[dict[str, Any]]] = direct.fill


def public(r: dict[str, Any], full: bool = True) -> dict[str, Any]:
    """A run as the app gets it. Not `full` (the list, `ready`): its result's line and file, not its body."""
    out = {k: r[k] for k in ("id", "tool", "title", "text", "state", "note", "card", "error", "detail", "fix", "parent",
                             "fresh", "seen", "created_at", "updated_at", "finished_at")}
    result = r["result"] or {}
    out["display"], out["file"] = result.get("display", ""), result.get("file")
    out["untrusted"] = bool(result.get("untrusted"))
    if full:
        out.update(brief=False, args=r["args"], out=result.get("text", ""), data=result.get("data"))
    else:
        out.update(brief=True, text=out["text"][:300])
    return out


@dataclass
class Runs:
    deps: Deps
    jobs: dict[str, asyncio.Task] = field(default_factory=dict)
    claude_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def __post_init__(self) -> None:
        """A core that just started: what was in flight didn't finish. A card that waits for the owner still can."""
        for r in self.deps.store.open_tool_runs():
            if r["state"] not in ACTIVE:
                continue
            t = self.deps.toolbox.tools.get(r["tool"])
            unsure = r["state"] == "running" and t is not None and t.level != Level.READ
            self.deps.store.set_tool_run(r["id"], state="failed", finished_at=time.time(), note="", fix="retry",
                                         error="בינה הופעלה מחדש באמצע, אז זה לא הסתיים."
                                         + (" ייתכן שהפעולה עצמה כבר בוצעה." if unsure else ""))

    # ---- what the app asks for

    def listing(self, limit: int = 40, tool: str = "") -> list[dict[str, Any]]:
        self.expire()
        return [public(r, full=bool(tool)) for r in self.deps.store.tool_runs(limit, tool)]

    def open(self) -> list[dict[str, Any]]:
        self.expire()
        return [public(r, full=False) for r in self.deps.store.open_tool_runs()]

    def get(self, run_id: str) -> dict[str, Any] | None:
        return self.deps.store.get_tool_run(run_id)

    def expire(self) -> None:
        for r in self.deps.store.open_tool_runs():
            if r["state"] == "confirm" and r["updated_at"] < time.time() - CONFIRM_S:
                self.deps.store.set_tool_run(r["id"], only_from=("confirm",), state="cancelled", card=None, args=None,
                                             note="לא אושר תוך יום", finished_at=time.time(), seen=1)

    async def start(self, name: str, text: str, dev: dict[str, Any], *, args: dict[str, Any] | None = None,
                    fresh: bool = False, parent: str = "") -> dict[str, Any]:
        """Start a run. What can be refused right away is (DirectError, ToolError), so the app says it where he typed
        it and no failed run is left behind."""
        e, t = direct.entry_tool(self.deps.toolbox, name)
        if len(self.jobs) >= MAX_AT_ONCE:
            raise direct.DirectError("יותר מדי כלים רצים עכשיו. אפשר לחכות שאחד יסתיים.")
        by_hand = args is not None  # a form, or a tap on one result: the exact arguments, chosen by him
        checked = None
        if e.mode == "args" and not by_hand:
            raise direct.DirectError("אין כלי כזה באפליקציה")
        if e.mode == "model" and not by_hand:
            if not text.strip():
                raise direct.DirectError("צריך לכתוב מה לעשות")
            if self.deps.model_state() == "game":
                raise no_model(name, GAME, "game")
        else:
            checked = direct.checked(self.deps.toolbox, t, args if by_hand else direct.text_args(e, text))
        r = self.deps.store.add_tool_run(new_id()[:16], name, t.title, text.strip(), dev["id"], parent, fresh)
        job = asyncio.get_running_loop().create_task(self._go(r["id"], e, t, text, checked, dev["name"]))
        self._keep(r["id"], job)
        await self._tell(r)
        return r

    async def confirm(self, run_id: str, code: str, dev: dict[str, Any]) -> dict[str, Any]:
        """The owner's OK, for exactly what the card said."""
        self.expire()
        r = self.get(run_id)
        if r is None or r["state"] != "confirm":
            raise direct.DirectError("זה כבר לא מחכה לאישור")
        _, t = direct.entry_tool(self.deps.toolbox, r["tool"])
        args = direct.checked(self.deps.toolbox, t, r["args"] or {})
        ctx = await self.deps.context(r["text"])
        try:
            card = direct.card(direct.preview(t, args, ctx))
        except ToolError as err:  # the time has passed while it waited, the contact is gone: say so, and it's over
            await self._fail(r["id"], t, err)
            return self.get(run_id)  # type: ignore[return-value]
        if card != r["card"] and (r["args"] or {}).get("when") != "now":
            r = self.deps.store.set_tool_run(run_id, only_from=("confirm",), card=card) or r
            await self._tell(r)
            raise direct.DirectError("הפרטים השתנו מאז שהם הוצגו. כדאי לקרוא שוב ולאשר.")
        if card and card["needs_code"] and (why := await self.deps.check_code(code.strip())):
            self.deps.log(f"direct {t.name} by {dev['name']!r}: refused ({why})")
            raise Refused(why)
        r = self.deps.store.set_tool_run(run_id, only_from=("confirm",), state="running", card=None, note="")
        if r is None:
            raise direct.DirectError("זה כבר לא מחכה לאישור")
        self._keep(run_id, asyncio.get_running_loop().create_task(self._run(run_id, t, args, ctx, dev["name"])))
        await self._tell(r)
        return r

    async def cancel(self, run_id: str, why: str = "") -> dict[str, Any]:
        """Before it ran: a card he says no to, or the model still filling it in. A tool already running finishes."""
        r = self.deps.store.set_tool_run(run_id, only_from=("preparing", "confirm"), state="cancelled", note=why, card=None,
                                         args=None, finished_at=time.time(), seen=1)
        if r is None:
            raise direct.DirectError("זה כבר רץ, ואי אפשר לעצור באמצע")
        if job := self.jobs.get(run_id):
            job.cancel()
        await self._tell(r)
        return r

    async def game_mode(self) -> None:
        """The model leaves the card: what it was filling in stops."""
        for r in self.deps.store.open_tool_runs():
            if r["state"] == "preparing" and r["id"] in self.jobs and direct.BY_NAME[r["tool"]].mode == "model":
                self.jobs[r["id"]].cancel()
                err = no_model(r["tool"], GAME, "game")
                await self._finish(r["id"], ("preparing",), state="failed", error=str(err), fix=err.fix)

    async def seen(self, run_id: str) -> dict[str, Any] | None:
        r = self.get(run_id)
        if r is None or r["state"] not in FINISHED or r["seen"]:
            return r
        r = self.deps.store.set_tool_run(run_id, seen=1)
        await self._tell(r)
        return r

    async def shutdown(self) -> None:
        jobs = list(self.jobs.values())
        for j in jobs:
            j.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    # ---- the work

    def _keep(self, run_id: str, job: asyncio.Task) -> None:
        self.jobs[run_id] = job

        def gone(done: asyncio.Task) -> None:
            if self.jobs.get(run_id) is done:
                del self.jobs[run_id]

        job.add_done_callback(gone)

    async def _tell(self, r: dict[str, Any] | None) -> None:
        if r is not None:
            await self.deps.broadcast({"type": "tool.run", "run": public(r)})

    async def _note(self, run_id: str, note: str) -> None:
        await self._tell(self.deps.store.set_tool_run(run_id, only_from=ACTIVE, note=note))

    async def _finish(self, run_id: str, only_from: tuple[str, ...], **fields: Any) -> None:
        r = self.deps.store.set_tool_run(run_id, only_from=only_from, finished_at=time.time(), card=None,
                                         **{"note": "", **fields})
        if r is None:  # cancelled meanwhile
            return
        await self._tell(r)
        with contextlib.suppress(Exception):
            await self.deps.away(r)
        self.deps.store.prune_tool_runs(time.time() - KEEP_S, KEEP)

    async def _fail(self, run_id: str, t: Tool, err: Exception) -> None:
        error, detail, fix = direct.explain(err, t)
        self.deps.log(f"direct {t.name}: failed ({str(err)[:200]})")
        await self._finish(run_id, ("preparing", "confirm", "running"), state="failed", error=error, detail=detail, fix=fix)

    async def _go(self, run_id: str, e: direct.Entry, t: Tool, text: str, args: Any, who: str) -> None:
        try:
            filled = args is None
            if filled:
                args = await self._fill(run_id, t, text)
            ctx = await self.deps.context(text)
            # read_only() asks PowerShell's parser (~0.3s): off the event loop, like the agent does
            ok = await asyncio.to_thread(direct.needs_ok, t, args)
            card = direct.card(direct.preview(t, args, ctx)) if ok else None
            if card is not None and (filled or card["danger"] or card["needs_code"]):
                r = self.deps.store.set_tool_run(run_id, only_from=("preparing",), state="confirm", card=card, note="",
                                                 args=args.model_dump())
                await self._tell(r)
                if r is not None:
                    with contextlib.suppress(Exception):
                        await self.deps.away(r)
                return
            r = self.deps.store.set_tool_run(run_id, only_from=("preparing",), state="running", note="", args=args.model_dump())
            if r is None:
                return
            await self._tell(r)
            await self._run(run_id, t, args, ctx, who)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            await self._fail(run_id, t, err)

    async def _fill(self, run_id: str, t: Tool, text: str) -> Any:
        self.deps.interrupt()
        loaded = self.deps.model_state() == "ready"
        await self._note(run_id, "בינה ממלאת את הפרטים" if loaded else "טוענת את המודל לזיכרון, עד דקה")
        try:
            m = await asyncio.shield(asyncio.ensure_future(self.deps.model()))
            if not loaded:
                await self._note(run_id, "בינה ממלאת את הפרטים")
            raw = await self.deps.fill(m.base_url, t, text, chat.stamp(time.time()))
        except GameModeOn:
            raise no_model(t.name, GAME, "game") from None
        except CardBusy as err:
            raise no_model(t.name, "הכרטיס הגרפי תפוס על ידי תוכנה אחרת, אז המודל לא נטען.", detail=str(err)) from None
        except (ModelFailed, httpx.HTTPError, ValueError, KeyError) as err:
            raise no_model(t.name, "המודל לא ענה.", detail=f"{type(err).__name__}: {err}"[:300]) from None
        try:
            return direct.checked(self.deps.toolbox, t, raw)
        except direct.DirectError as err:
            raise no_model(t.name, "המודל לא הבין את כל הפרטים. אפשר לנסח אחרת.", detail=err.detail or str(err)) from None

    async def _run(self, run_id: str, t: Tool, args: Any, ctx: Context, who: str) -> None:
        self.deps.log(f"direct {t.name} by {who!r}: {json.dumps(args.model_dump(), ensure_ascii=False)[:2100]}")
        try:
            result = await self._call(run_id, t, args, ctx)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            await self._fail(run_id, t, err)
            return
        self.deps.log(f"direct {t.name} by {who!r}: {result.display or 'done'}")
        await self._finish(run_id, ("running",), state="done", error="", detail="", fix="",
                           result={"display": result.display, "text": result.text, "data": result.data,
                                   "file": result.file, "untrusted": bool(result.untrusted)})

    async def _call(self, run_id: str, t: Tool, args: Any, ctx: Context) -> Result:
        if t.name != "ask_claude":
            return await direct.run(t, args, ctx)
        if self.claude_lock.locked():
            await self._note(run_id, "מחכה שהשאלה הקודמת תסתיים")
        async with self.claude_lock:
            await self._note(run_id, "Claude חושב")
            r = self.get(run_id) or {}
            return await claude.ask_direct(args.question, ctx, bool(r.get("fresh")))
