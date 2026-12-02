"""Reminders: "remind me tomorrow at five to call mom". Stored in bina.db; the clock below fires them.

The model writes the time as local ISO 8601 ("2026-11-20T17:00"); it knows "now" from the time
stamp on every user message (chat.build_prompt). The approval card then shows the time in plain
Hebrew ("מחר, יום ו׳ 20.11 בשעה 17:00"), so a wrong date is caught before anything is saved.
"""

from __future__ import annotations

import asyncio
import calendar as cal
import contextlib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from bina.chat import local_time
from bina.store import Store
from bina.tools import Context, Level, Preview, Result, Tool, ToolError
from bina.tools.notes import clip

DAYS = ["יום ב׳", "יום ג׳", "יום ד׳", "יום ה׳", "יום ו׳", "שבת", "יום א׳"]  # datetime.weekday(): Monday = 0


def hebrew_when(dt: datetime, now: datetime) -> str:
    rel = {0: "היום", 1: "מחר", 2: "מחרתיים"}.get((dt.date() - now.date()).days)
    date = f"{dt.day}.{dt.month}" + (f".{dt.year}" if dt.year != now.year else "")
    day = f"{DAYS[dt.weekday()]} {date}"
    return f"{rel + ', ' if rel else ''}{day} בשעה {dt:%H:%M}"


english_when = local_time  # the same format as the stamp on the user's messages

REPEATS = {"daily": "כל יום", "weekly": "כל שבוע", "monthly": "כל חודש", "yearly": "כל שנה"}

# A repeat rule as stored (reminders.repeat). Until 26.11 only the four above; now also:
#   "daily/3"             every 3 days ("weekly/2", "monthly/3" the same way)
#   "workdays"            Sunday to Thursday, the Israeli work week
#   "days:sun,wed"        those weekdays
#   "hours/2@08:00-22:00" every 2 hours inside that part of the day ("לשתות מים כל שעתיים")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")  # datetime.weekday() order
WORKDAYS = frozenset({6, 0, 1, 2, 3})  # Sunday..Thursday
HE_DAY = {"sun": "א׳", "mon": "ב׳", "tue": "ג׳", "wed": "ד׳", "thu": "ה׳", "fri": "ו׳", "sat": "שבת"}
_RULE = re.compile(r"^(?:(daily|weekly|monthly|yearly)(?:/(\d{1,2}))?|workdays|days:([a-z,]+)"
                   r"|hours/(\d{1,2})@(\d\d):(\d\d)-(\d\d):(\d\d))$")


@dataclass(frozen=True)
class Rule:
    unit: str  # daily | weekly | monthly | yearly | days | hours
    every: int = 1
    days: frozenset[int] = frozenset()
    start: int = 0  # minutes after midnight, for hours
    end: int = 24 * 60


def parse_rule(repeat: str) -> Rule:
    m = _RULE.match(repeat)
    if not m:
        raise ValueError(repeat)
    if m.group(1):
        every = int(m.group(2) or 1)
        if every < 1:
            raise ValueError(repeat)
        return Rule(unit=m.group(1), every=every)
    if repeat == "workdays":
        return Rule(unit="days", days=WORKDAYS)
    if m.group(3):
        names = m.group(3).split(",")
        if any(n not in WEEKDAYS for n in names):
            raise ValueError(repeat)
        return Rule(unit="days", days=frozenset(WEEKDAYS.index(n) for n in names))
    h1, m1, h2, m2 = (int(m.group(i)) for i in range(5, 9))
    start, end = h1 * 60 + m1, h2 * 60 + m2
    if not 1 <= int(m.group(4)) <= 12 or not 0 <= start < end <= 24 * 60:
        raise ValueError(repeat)
    return Rule(unit="hours", every=int(m.group(4)), start=start, end=end)


def repeat_label(repeat: str) -> str:
    """The rule in plain Hebrew, for cards and lists: "כל יומיים", "בימים א׳ ו-ד׳", "כל שעתיים, 08:00–22:00"."""
    if not repeat:
        return ""
    try:
        r = parse_rule(repeat)
    except ValueError:
        return repeat
    n = r.every
    if r.unit == "daily":
        return {1: "כל יום", 2: "כל יומיים"}.get(n, f"כל {n} ימים")
    if r.unit == "weekly":
        return {1: "כל שבוע", 2: "כל שבועיים"}.get(n, f"כל {n} שבועות")
    if r.unit == "monthly":
        return {1: "כל חודש", 2: "כל חודשיים"}.get(n, f"כל {n} חודשים")
    if r.unit == "yearly":
        return "כל שנה"
    if r.unit == "days":
        if r.days == WORKDAYS:
            return "בימי חול (א׳–ה׳)"
        names = [HE_DAY[WEEKDAYS[d]] for d in (6, 0, 1, 2, 3, 4, 5) if d in r.days]
        return "בכל יום " + names[0] if len(names) == 1 else "בימים " + ", ".join(names[:-1]) + " ו-" + names[-1]
    every = {1: "כל שעה", 2: "כל שעתיים"}.get(n, f"כל {n} שעות")
    # the range isolated left-to-right (U+2066..U+2069): in a Hebrew line "09:00–21:00" showed as "21:00–09:00"
    return f"{every}, ⁦{r.start // 60:02d}:{r.start % 60:02d}–{r.end // 60:02d}:{r.end % 60:02d}⁩"


def _months(due: datetime, n: int, day: int) -> datetime:
    y, m = divmod(due.month - 1 + n, 12)
    y, m = due.year + y, m + 1
    return due.replace(year=y, month=m, day=min(day, cal.monthrange(y, m)[1]))


def _day_start(dt: datetime, r: Rule) -> datetime:
    return dt.replace(hour=r.start // 60, minute=r.start % 60, second=0, microsecond=0)


def _in_window(dt: datetime, r: Rule) -> datetime:
    """The same moment, or the next start of the rule's part of the day when it falls outside it."""
    minutes = dt.hour * 60 + dt.minute
    if minutes < r.start:
        return _day_start(dt, r)
    if minutes > r.end:
        return _day_start(dt + timedelta(days=1), r)
    return dt


def align_first(dt: datetime, repeat: str) -> datetime:
    """A rule's first time on a day it covers: "בימים א׳ ו-ד׳ בשמונה" said on a Thursday starts on Sunday."""
    if not repeat:
        return dt
    r = parse_rule(repeat)
    if r.unit == "days":
        while dt.weekday() not in r.days:
            dt += timedelta(days=1)
    elif r.unit == "hours":
        dt = _in_window(dt, r)
    return dt


def next_due(due: datetime, repeat: str, after: datetime, *, anchor: datetime | None = None) -> datetime:
    """The first occurrence of a repeating reminder after `after` (one, even if the core was off for
    several). Monthly on the 31st falls on the month's last day; yearly on Feb 29 on Feb 28."""
    r = parse_rule(repeat)
    day = (anchor or due).day
    while due <= after:
        if r.unit == "daily":
            due += timedelta(days=r.every)
        elif r.unit == "weekly":
            due += timedelta(days=7 * r.every)
        elif r.unit == "monthly":
            due = _months(due, r.every, day)
        elif r.unit == "yearly":
            y = due.year + 1
            due = due.replace(year=y, day=min(day, cal.monthrange(y, due.month)[1]))
        elif r.unit == "days":
            due += timedelta(days=1)
            while due.weekday() not in r.days:
                due += timedelta(days=1)
        else:  # hours: the next step today, or tomorrow's first one
            nxt = due + timedelta(hours=r.every)
            if nxt.date() != due.date() or nxt.hour * 60 + nxt.minute > r.end:
                nxt = _day_start(due + timedelta(days=1), r)
            due = _in_window(nxt, r)
    return due


NOW_GRACE = timedelta(minutes=15)


def parse_when(when: str, now: datetime) -> datetime:
    """`when` as a local datetime. "now", or a time a few minutes back (the current minute, or a
    card approved a little late), means right now: 20.11, "send it now" failed with "11:05 has
    already passed (it's now 11:05)"."""
    if when.strip().casefold() in ("now", "עכשיו"):
        return now + timedelta(seconds=10)
    try:
        dt = datetime.fromisoformat(when.strip())
    except ValueError:
        raise ToolError(f"{when!r} isn't a date and time; write it as local ISO 8601, e.g. 2026-11-20T17:00",
                        "לא הבנתי מתי. אפשר לנסח שוב עם יום ושעה, או למלא ביד.", "form") from None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)  # to this computer's local time
    if now - NOW_GRACE < dt <= now:
        return now + timedelta(seconds=10)
    if dt <= now:
        raise ToolError(f"{dt:%Y-%m-%d %H:%M} has already passed (it's now {now:%Y-%m-%d %H:%M})",
                        f"{hebrew_when(dt, now)} כבר עבר. אפשר לכתוב מועד אחר.", "form")
    if dt > now + timedelta(days=5 * 365):
        raise ToolError("that's more than five years away", "המועד רחוק מדי (יותר מחמש שנים).", "form")
    return dt


Repeat = Literal["", "daily", "workdays", "weekly", "monthly", "yearly", "days", "hours"]
Day = Literal["sun", "mon", "tue", "wed", "thu", "fri", "sat"]


class Repeating(BaseModel):
    """How it repeats, in fields a model fills easily; repeat_rule() turns them into the stored rule."""
    repeat: Repeat = Field(default="", description="Empty for once. daily; workdays (Sunday to Thursday, \"בימי חול\"); "
                                                   "weekly; monthly; yearly (a birthday); days (only certain weekdays: "
                                                   "set `days`); hours (during the day: set `every`)")
    days: list[Day] = Field(default_factory=list, max_length=7,
                            description="For repeat=days: which weekdays (\"בימים א׳ ו-ד׳\" = [\"sun\", \"wed\"])")
    every: int = Field(default=1, ge=1, le=30, description="Every how many: daily+3 = every 3 days, weekly+2 = every two "
                                                           "weeks, hours+2 = every two hours. 1 otherwise")
    hours_between: str = Field(default="08:00-22:00", pattern=r"^\d\d:\d\d-\d\d:\d\d$",
                               description="For repeat=hours: the part of the day it repeats in (default 08:00-22:00)")


def repeat_rule(a: Repeating) -> str:
    if a.repeat in ("", "yearly", "workdays"):
        return a.repeat
    if a.repeat in ("daily", "weekly", "monthly"):
        return a.repeat if a.every == 1 else f"{a.repeat}/{a.every}"
    if a.repeat == "days":
        if not a.days:
            raise ToolError('repeat="days" needs `days`, the weekdays it repeats on', "חסר באילו ימים לחזור.", "form")
        chosen = {WEEKDAYS.index(d) for d in a.days}
        return "workdays" if chosen == WORKDAYS else "days:" + ",".join(WEEKDAYS[d] for d in sorted(chosen))
    if a.every > 12:
        raise ToolError("repeat=hours goes up to every 12 hours; for more use daily", "חזרה לפי שעות היא עד כל 12 שעות.", "form")
    rule = f"hours/{a.every}@{a.hours_between}"
    try:
        parse_rule(rule)
    except ValueError:
        raise ToolError(f"hours_between {a.hours_between!r} isn't a part of the day like 08:00-22:00",
                        "טווח השעות לא תקין.", "form") from None
    return rule


class AddReminder(Repeating):
    text: str = Field(min_length=1, max_length=300, description="What to remind the user of, short, in their language")
    when: str = Field(description="Local date and time of the (first) time, ISO 8601, e.g. 2026-11-20T17:00; "
                                  "or \"now\"")
    until_done: int = Field(default=0, ge=0, le=120,
                            description="Minutes: remind again every this many minutes until the user marks it done "
                                        "(\"תציקי לי עד שאעשה\", pills, something they keep forgetting); 0 otherwise. "
                                        "Not with alarm")
    alarm: bool = Field(default=False, description="Ring the phone's alarm clock. True only when the user asks for it: "
                                                   "\"תעירי אותי\" (wake me up), \"שעון מעורר\" (alarm clock), "
                                                   "\"שתצלצל\", \"אזעקה\". A plain \"תזכירי לי\" is a reminder "
                                                   "(a notification), never an alarm, however important it sounds")
    duration_minutes: int = Field(default=0, ge=0, le=24 * 60,
                                  description="For an appointment or a meeting (\"פגישה\", \"תכניסי ליומן\"): how long "
                                              "it is, so the calendar shows it as busy; 0 for a plain reminder")


def phone_number(raw: str) -> str:
    """International digits for a wa.me link: 054-123 4567 → 972541234567. Empty when it isn't a number."""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = "972" + digits[1:]  # an Israeli number written locally
    return digits if 9 <= len(digits) <= 15 else ""


def _first(when: str, rule: str, now: datetime) -> datetime:
    return align_first(parse_when(when, now), rule)


def _when_line(when: str, rule: str, now: datetime) -> str:
    text = hebrew_when(_first(when, rule, now), now)
    return f"{text}, ואחר כך {repeat_label(rule)}" if rule else text


async def _saved(ctx: Context, r: dict) -> None:
    if ctx.reminders_changed:
        await ctx.reminders_changed(r)


def _receipt(r: dict, dt: datetime, rule: str, ctx: Context) -> dict:
    """What was set, as the app shows it (and leads to it, or cancels it)."""
    return {"kind": "reminder", "id": r["id"], "what": "task" if r["task"] else "message" if r["send_to"] else "reminder",
            "title": r["text"], "when": hebrew_when(dt, ctx.now()), "due_at": r["due_at"], "repeat": repeat_label(rule)}


async def add_reminder(a: AddReminder, ctx: Context) -> Result:
    rule = repeat_rule(a)
    dt = _first(a.when, rule, ctx.now())
    r = ctx.store.add_reminder(a.text.strip(), dt.timestamp(), ctx.conversation_id, rule, alarm=a.alarm,
                               duration=a.duration_minutes, nag=0 if a.alarm else a.until_done)
    await _saved(ctx, r)
    again = f", repeating {rule}" if rule else ""
    nag = f", and again every {r['nag']} minutes until the user marks it done" if r["nag"] else ""
    return Result(f"Reminder #{r['id']} set for {english_when(r['due_at'])}{again}{nag}.",
                  f"תזכורת #{r['id']}: {hebrew_when(dt, ctx.now())}" + (f", {repeat_label(rule)}" if rule else ""),
                  data=_receipt(r, dt, rule, ctx))


def add_reminder_preview(a: AddReminder, ctx: Context) -> Preview:
    rule = repeat_rule(a)
    lines = [_when_line(a.when, rule, ctx.now()), f"«{clip(a.text, 200)}»"]
    if a.until_done and not a.alarm:
        lines.append(f"ותחזור כל {a.until_done} דקות עד שתסמן ״בוצע״ (עד {Store.NAG_TIMES} פעמים)")
    if a.duration_minutes:
        h, m = divmod(a.duration_minutes, 60)
        hours = {0: "", 1: "שעה", 2: "שעתיים"}.get(h, f"{h} שעות")
        lines.append("ביומן, למשך " + " ו-".join(x for x in (hours, f"{m} דקות" if m else "") if x))
    if a.alarm and (rule in ("daily", "weekly", "workdays") or rule.startswith("days:")):
        lines.append("וגם שעון מעורר חוזר באפליקציית השעון בטלפון (מבטלים אותו שם)")
    elif a.alarm:
        lines.append("וגם שעון מעורר באפליקציית השעון בטלפון")
    return Preview(lines)


class ScheduleMessage(Repeating):
    to: str = Field(min_length=1, max_length=40,
                    description="Who it's for: a name from the user's contacts, as they say it (\"אשתי\", \"אמא\"); "
                                "or a phone number the user wrote in this conversation. Never a number from memory")
    idea: str = Field(min_length=2, max_length=300,
                      description="What to write, from the user to the recipient, e.g. 'a warm good morning to my "
                                  "wife', 'a happy birthday to my mom' (the message itself is written when it's due)")
    when: str = Field(description="Local date and time of the (first) time, ISO 8601, e.g. 2026-11-20T08:00; "
                                  "or \"now\" to have it ready right away")


def _name_key(s: str) -> str:
    """"לאשתי", "אשתי" and "אישתי" are the same contact: a leading ל, spaces, case and the spelling letters
    י/ו don't matter (23.11: the user saved "אישתי", the model wrote "אשתי", and nothing matched)."""
    s = "".join(s.strip().lower().split())
    s = s[1:] if s[:1] == "ל" and len(s) > 2 else s
    return s[0] + s[1:].replace("י", "").replace("ו", "") if s else s


def _recipient(a: ScheduleMessage, ctx: Context) -> tuple[str, str]:
    """(who, digits). The number comes from the contacts list the user keeps in Settings, or from the user's own
    words, in this conversation or typed into the app's tool (ctx.typed): never from the model's memory, where a
    number can be wrong (21.11)."""
    contacts = ctx.store.contacts()
    key = _name_key(a.to)
    for c in contacts:
        names = [c["name"], *re.split(r"[/,()]", c["name"])]  # "דנה / אשתי": either name
        if any(n.strip() and _name_key(n) in (key, _name_key("ל" + key)) for n in names):
            return c["name"], c["phone"]
    to = phone_number(a.to)
    if not to:
        known = ", ".join(c["name"] for c in contacts)
        raise ToolError(f"there's no contact called {a.to!r}. The user's contacts are: {known or 'none yet'}. "
                        "If one of them is who the user meant, call again with that exact name; otherwise ask "
                        "for the number, or to add the contact in Settings",
                        f"אין איש קשר בשם ״{a.to}״. אפשר להוסיף אותו בהגדרות, או לכתוב כאן את המספר.", "settings/contacts")
    for c in contacts:
        if c["phone"] == to:
            return c["name"], to
    said = " ".join([*(m["content"] for m in ctx.store.messages(ctx.conversation_id) if m["role"] == "user"), ctx.typed])
    if to not in {phone_number(x) for x in re.findall(r"\+?[\d][\d\- ]{7,}\d", said)}:
        raise ToolError("that number isn't in the user's contacts, and the user didn't write it here: ask them for it "
                        "or to add the contact in Settings. Never use a number from memory",
                        "המספר הזה לא באנשי הקשר, ולא כתבת אותו כאן. אפשר לכתוב אותו, או להוסיף איש קשר בהגדרות.", "settings/contacts")
    return "+" + to, to


async def schedule_message(a: ScheduleMessage, ctx: Context) -> Result:
    rule = repeat_rule(a)
    dt = _first(a.when, rule, ctx.now())
    who, to = _recipient(a, ctx)
    r = ctx.store.add_reminder(clip(a.idea, 80), dt.timestamp(), ctx.conversation_id, rule, to, a.idea.strip())
    await _saved(ctx, r)
    return Result(f"Scheduled #{r['id']} for {english_when(r['due_at'])}" + (f", repeating {rule}" if rule else "")
                  + ": each time you'll write the message and the user sends it from WhatsApp.",
                  f"הודעה מתוזמנת #{r['id']}: {hebrew_when(dt, ctx.now())}" + (f", {repeat_label(rule)}" if rule else ""),
                  data={**_receipt(r, dt, rule, ctx), "to": who})


def schedule_message_preview(a: ScheduleMessage, ctx: Context) -> Preview:
    who, to = _recipient(a, ctx)
    return Preview([_when_line(a.when, repeat_rule(a), ctx.now()),
                    f"בינה תכתוב הודעה חדשה ל{who} (‎…{to[-4:]}): {clip(a.idea, 160)}",
                    "ההודעה לא נשלחת לבד: תקבל התראה, ווואטסאפ ייפתח עם הטקסט מוכן לשליחה"])


class ScheduleTask(Repeating):
    title: str = Field(min_length=1, max_length=60, description="A short name for the task, in the user's language "
                                                                 "(\"סיכום בוקר\", \"בדיקת היומן לשבוע\")")
    instructions: str = Field(min_length=5, max_length=1000,
                              description="What to do each time, as a request to yourself, in the user's language: "
                                          "you'll read it when it's due and do it with your tools, on your own")
    when: str = Field(description="Local date and time of the first run, ISO 8601, e.g. 2026-11-21T08:00; or \"now\"")
    repeat: Repeat = Field(default="daily", description="daily; workdays (Sunday to Thursday); weekly; monthly; "
                                                        "yearly; days (set `days`); or empty for once")
    may_use: list[Literal["weather", "web_search"]] = Field(
        default_factory=list, description="Internet lookups the task may do each time without a card, approved once "
        "now: weather for a morning briefing or what to wear; web_search for news. Only what the task needs")


async def schedule_task(a: ScheduleTask, ctx: Context) -> Result:
    rule = repeat_rule(a)
    if rule.startswith("hours/"):
        raise ToolError("a scheduled task repeats at most daily; for something during the day use add_reminder",
                        "משימה קבועה רצה לכל היותר פעם ביום. למשהו כמה פעמים ביום מתאימה תזכורת.", "form")
    dt = _first(a.when, rule, ctx.now())
    r = ctx.store.add_reminder(a.title.strip(), dt.timestamp(), ctx.conversation_id, rule, task=a.instructions.strip(),
                               allowed=",".join(dict.fromkeys(a.may_use)))
    await _saved(ctx, r)
    again = f", repeating {rule}" if rule else ""
    return Result(f"Scheduled task #{r['id']} first runs {english_when(r['due_at'])}{again}. Each time you'll do it "
                  "on your own in a conversation of its own, and the result reaches the user's phone.",
                  f"משימה קבועה #{r['id']}: {hebrew_when(dt, ctx.now())}" + (f", {repeat_label(rule)}" if rule else ""),
                  data=_receipt(r, dt, rule, ctx))


def schedule_task_preview(a: ScheduleTask, ctx: Context) -> Preview:
    allowed = [STANDING[x] for x in dict.fromkeys(a.may_use)]
    return Preview([f"משימה קבועה: «{clip(a.title, 60)}»", _when_line(a.when, repeat_rule(a), ctx.now()),
                    f"מה בינה תעשה: {clip(a.instructions, 300)}",
                    *(["בכל פעם מותר לה גם, בלי לשאול שוב: " + ", ".join(allowed)] if allowed else []),
                    "היא תעשה את זה לבד במחשב, והתוצאה תגיע לטלפון. כלי אחר שצריך אישור יחכה לאישור שלך"])


STANDING = {"weather": "לבדוק מזג אוויר (Open-Meteo)", "web_search": "לחפש חדשות (Google News, ויקיפדיה)"}


class ListReminders(BaseModel):
    pass


async def list_reminders(a: ListReminders, ctx: Context) -> Result:
    upcoming = ctx.store.reminders("pending")
    if not upcoming:
        return Result("No upcoming reminders.", "אין תזכורות קרובות")
    lines = [f"#{r['id']} {english_when(r['due_at'])}: {r['text']}" + (f" (repeats {r['repeat']})" if r.get("repeat") else "")
             + (" (until done)" if r.get("nag") else "")
             for r in upcoming[:30]]
    return Result("\n".join(lines), f"{len(upcoming)} תזכורות קרובות" if len(upcoming) > 1 else "תזכורת קרובה אחת")


class CancelReminder(BaseModel):
    id: int = Field(description="The reminder's number, from list_reminders")


class ReminderPatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=300, description="New title, if changing it")
    when: str | None = Field(default=None, min_length=1, max_length=80,
                             description="New date and time in ISO 8601, if changing it")


class EditReminder(ReminderPatch):
    id: int = Field(gt=0, description="Number of the exact upcoming item, from the Tasks screen or list_reminders")


def edit_fields(r: dict, change: ReminderPatch, now: datetime) -> tuple[str, float]:
    if r["alarm"]:
        raise ToolError("this is a Clock alarm; change it in the phone's Clock app")
    if change.text is None and change.when is None:
        raise ToolError("provide a new title or date and time")
    text = r["text"] if change.text is None else change.text.strip()
    if not text:
        raise ToolError("the title cannot be empty")
    return text, r["due_at"] if change.when is None else parse_when(change.when, now).timestamp()


def _pending(ctx: Context, reminder_id: int) -> dict:
    r = ctx.store.get_reminder(reminder_id)
    if not r or r["state"] != "pending":
        raise ToolError(f"there is no upcoming reminder #{reminder_id}; use list_reminders to see the numbers")
    return r


async def edit_reminder(a: EditReminder, ctx: Context) -> Result:
    r = _pending(ctx, a.id)
    text, due_at = edit_fields(r, a, ctx.now())
    edited = ctx.store.edit_reminder(a.id, text, due_at)
    if not edited:
        raise ToolError(f"item #{a.id} is no longer upcoming")
    await _saved(ctx, edited)
    return Result(f"Upcoming item #{a.id} is now {text!r}, {english_when(due_at)}.", "המשימה עודכנה")


def edit_reminder_preview(a: EditReminder, ctx: Context) -> Preview:
    r = _pending(ctx, a.id)
    now = ctx.now()
    text, due_at = edit_fields(r, a, now)
    lines = [f"«{clip(r['text'], 140)}»"]
    if r["text"] != text:
        lines.append(f"כותרת חדשה: {clip(text, 140)}")
    if r["due_at"] != due_at:
        lines.append(f"מועד חדש: {hebrew_when(datetime.fromtimestamp(due_at), now)}")
    if r["repeat"]:
        lines.append("השינוי חל על המופע הבא והבאים אחריו")
    return Preview(lines)

async def cancel_reminder(a: CancelReminder, ctx: Context) -> Result:
    _pending(ctx, a.id)
    r = ctx.store.set_reminder_state(a.id, "cancelled", only_from=("pending",))
    if not r:
        raise ToolError(f"reminder #{a.id} isn't upcoming any more")
    if ctx.reminders_changed:
        await ctx.reminders_changed(r)
    return Result(f"Reminder #{a.id} cancelled.", f"תזכורת #{a.id} בוטלה")


def cancel_reminder_preview(a: CancelReminder, ctx: Context) -> Preview:
    r = _pending(ctx, a.id)
    series = [f"זו תזכורת חוזרת ({repeat_label(r['repeat'])}): הביטול עוצר את כולה"] if r.get("repeat") else []
    return Preview([hebrew_when(datetime.fromtimestamp(r["due_at"]), ctx.now()), f"«{clip(r['text'], 200)}»", *series])


TOOLS = [
    Tool("add_reminder", "יצירת תזכורת",
         "Set a reminder: at that time a notification from you pops up on the user's phone, even with the app closed. "
         "This is how to notify the user at a time: \"תשלחי לי התראה בעוד שעה\", \"הודעה בעוד חצי שעה\", \"תזכירי לי\": "
         "one call, not a scheduled task and not an alarm. A reminder and also an alarm before it (\"תזכירי לי, ותשימי שעון מעורר שעה לפני\"): two calls, the reminder at its time and one with alarm=true an hour earlier. "
         "Only for being alerted (\"תזכירי לי\", \"remind me\", "
         "and \"תעירי אותי\" / \"wake me up\" / \"שעון מעורר\", which is a reminder with alarm=true: call it right "
         "away with alarm=true, don't ask whether they want an alarm or a notification, and never say \"I'll wake "
         "you\" without calling it: this tool is the only way you can); "
         "\"תזכרי ש...\" (\"remember that...\") is a fact to keep, which is remember. Work out the date from the time "
         "stamp on the user's message; relative times are exact (\"בעוד שעה\" = the stamp plus one hour) and a "
         "weekday means the coming one (\"ביום שני\" = the next Monday). Only when the "
         "user gave no day and no time at all, ask when in one short question instead of inventing one. For anything "
         "recurring (\"כל בוקר\", \"כל שבוע\", a birthday) set repeat; `when` is then the first time. \"בימי חול\" is "
         "repeat=workdays; \"בימים א׳ ו-ד׳\" is repeat=days with days; \"כל שעתיים\" is repeat=hours with every=2; "
         "\"כל 3 ימים\" is daily with every=3. \"תציקי לי עד שאעשה\", pills, something they keep forgetting: "
         "until_done=15. A birthday or "
         "an anniversary the user tells you about (even in passing, \"היום הולדת של X ב-...\"): a yearly reminder "
         "for the user on that day, in the same turn as remembering it; not a WhatsApp message unless they ask. When the "
         "phone's calendar is connected, every reminder also goes into the user's Google Calendar on the phone, so "
         "this is also how you put something in their calendar (\"תכניסי ליומן\", \"קבעי לי פגישה\": set "
         "duration_minutes). The user approves it in the app, so call it directly instead of asking \"should I?\".",
         AddReminder, Level.WRITE, add_reminder, add_reminder_preview, quiet=True),
    Tool("schedule_message", "הודעה מתוזמנת",
         "Prepare a WhatsApp message to someone at a set time, once or repeating (\"every morning send my wife good "
         "morning\", a birthday greeting to mom). Each time you write a fresh message, and the app opens WhatsApp with "
         "it ready: the user sends it, you never do. \"עכשיו\" / \"now\": when=\"now\", and WhatsApp opens with it "
         "right away. `to` is a name from the user's contacts (\"אשתי\"), or a number the user writes in this "
         "conversation; never a number from memory. Call it directly (the user "
         "approves it in the app); don't describe what you would prepare instead of preparing it.",
         ScheduleMessage, Level.WRITE, schedule_message, schedule_message_preview, quiet=True),
    Tool("schedule_task", "משימה קבועה",
         "Set up something you'll do on your own at a set time, once or repeating, without the user asking each time "
         "(\"כל בוקר בשמונה תסכמי לי את היומן\", \"כל יום ראשון תבדקי מה יש לי השבוע\", \"כל ערב תבדקי את מצב המחשב\"). "
         "When it's due you get `instructions` as a message in a conversation of its own, do it with your tools, and "
         "the result reaches the user's phone. Tools that need approval still wait for the user, except the lookups in "
         "`may_use`, approved once now: a morning briefing with the weather or what to wear gets may_use=[\"weather\"]. "
         "Not for a plain "
         "alert (add_reminder) or a WhatsApp message (schedule_message). Call it right away from what they said "
         "(the time they named, their words as the instructions): the approval card is the confirmation, so don't "
         "ask \"is that OK?\" or what to include first.",
         ScheduleTask, Level.WRITE, schedule_task, schedule_task_preview),
    Tool("list_reminders", "התזכורות הקרובות", "List the user's upcoming reminders and scheduled messages.",
         ListReminders, Level.READ, list_reminders),
    Tool("edit_reminder", "שינוי משימה",
         "Change the title or date and time of an existing upcoming reminder, scheduled task, or scheduled draft. "
         "Use the exact item number from the user or list_reminders; ask if unclear. Keep all other fields. "
         "A repeating item changes from its next occurrence onward. Alarms are edited in the phone's Clock app.",
         EditReminder, Level.WRITE, edit_reminder, edit_reminder_preview),
    Tool("cancel_reminder", "ביטול תזכורת",
         "Cancel an upcoming reminder by its number. The user approves it in the app.",
         CancelReminder, Level.WRITE, cancel_reminder, cancel_reminder_preview),
]


class ReminderClock:
    """Fires reminders when they're due: marks them `fired` and tells every client. Reminders that
    came due while the core was off fire as soon as it starts."""

    MAX_SLEEP_S = 60  # wake up at least once a minute, in case the system clock jumped (sleep, DST)

    def __init__(self, store: Store, emit: Callable[[dict], Awaitable[None]],
                 on_error: Callable[[str], None] = lambda _: None,
                 compose: Callable[[str, list[str]], Awaitable[str]] | None = None,
                 run_task: Callable[[dict], Awaitable[None]] | None = None) -> None:
        self.store, self.emit, self.on_error = store, emit, on_error
        self.compose = compose  # writes a routine's message (idea, recent ones) -> text; '' when it can't
        self.run_task = run_task  # a scheduled task's turn (server.py): Bina does it on her own
        self.wake = asyncio.Event()
        self.drafts_ready = asyncio.Event()
        self.tasks_ready = asyncio.Event()
        self.workers: list[asyncio.Task] = []

    def start(self) -> None:
        self.store.recover_interrupted_task_runs("בינה נסגרה במהלך ההרצה. הפעולה לא תורץ שוב אוטומטית.")
        self.drafts_ready.set()
        self.tasks_ready.set()
        self.workers = [asyncio.create_task(self._run()),
                        asyncio.create_task(self._work(self.drafts_ready, self.deliver_drafts))]
        if self.run_task:
            self.workers.append(asyncio.create_task(self._work(self.tasks_ready, self._run_queued_tasks)))

    def poke(self) -> None:
        """A reminder was added or cancelled: look at the schedule again now."""
        self.wake.set()

    def wake_tasks(self) -> None:
        self.tasks_ready.set()

    async def stop(self) -> None:
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers.clear()

    async def fire_due(self) -> int:
        fired = 0
        now = time.time()
        for r in self.store.reminders("pending"):
            if r["due_at"] > now:
                break
            nxt = None
            if r["repeat"]:
                anchor = self.store.get_reminder(r["series"]) if r["series"] else r
                anchor_at = r["repeat_anchor"] or (anchor or r)["due_at"]
                nxt = next_due(datetime.fromtimestamp(r["due_at"]), r["repeat"], datetime.fromtimestamp(now),
                               anchor=datetime.fromtimestamp(anchor_at)).timestamp()
            if claimed := self.store.claim_due(r["id"], now, nxt):
                fired += 1
                done, again = claimed
                if done["state"] == "preparing":
                    self.drafts_ready.set()
                else:
                    if done["task"]:
                        self.wake_tasks()
                    await self.emit({"type": "reminder", "reminder": done})
                    if done["state"] == "fired" and (nag := self.store.add_nag(done, now)):
                        await self.emit({"type": "reminder", "reminder": nag})
                if again:
                    await self.emit({"type": "reminder", "reminder": again})
        return fired

    async def deliver_drafts(self) -> None:
        """Drafts can wait on inference without keeping the reminder clock from firing other work."""
        for r in self.store.reminders("preparing"):
            message = ""
            if self.compose:
                try:
                    message = await self.compose(r["compose"], self.store.recent_messages(r["send_to"], r["compose"]))
                except Exception as e:
                    self.on_error(f"reminder {r['id']}: couldn't write the message: {e!r}")
            if done := self.store.complete_reminder_draft(r["id"], message):
                await self.emit({"type": "reminder", "reminder": done})

    async def _run_queued_tasks(self) -> None:
        if not self.run_task:
            return
        while r := self.store.next_task_run():
            try:
                await self.run_task(r)
            except Exception as e:
                self.on_error(f"task run {r['id']}: {e!r}")
            # A worker that exits unexpectedly must not leave the same task at the front forever.
            self.store.finish_task_run(r["id"], "failed", "בינה לא הצליחה לסיים את המשימה.")

    async def _work(self, ready: asyncio.Event, drain: Callable[[], Awaitable[None]]) -> None:
        while True:
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(ready.wait(), self.MAX_SLEEP_S)
            ready.clear()
            try:
                await drain()
            except Exception as e:
                self.on_error(f"reminder worker: {e!r}")

    async def _run(self) -> None:
        while True:
            self.wake.clear()
            try:
                await self.fire_due()
                due = self.store.next_reminder_due()
            except Exception as e:  # a hiccup (a locked database...) must not stop every future reminder
                self.on_error(f"reminder clock: {e!r}")
                due = None
            sleep = self.MAX_SLEEP_S if due is None else max(0.0, min(self.MAX_SLEEP_S, due - time.time()))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.wake.wait(), sleep)
