"""Calendar: the weekday of a date worked out in code, and the user's own calendar from the phone.

The eval of 19.11 caught smart saying the 25th of December 2026 is a Sunday (it's a Friday):
models are bad at weekday arithmetic in their head. A read-only tool that does it costs one fast
step and is always right.

The user's calendar (20.11) lives on the phone (Google Calendar, through Android's calendar
provider): the app writes Bina's reminders into it and shares the coming weeks with the core
whenever it syncs (POST /api/calendar). `my_calendar` reads that copy, so it's as fresh as the
last time the app was open, and says so.
"""

from __future__ import annotations

import calendar as cal
import time
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field

from bina.chat import EN_DAYS, local_time
from bina.tools import Context, Level, Result, Tool, ToolError

HE_DAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]  # date.weekday(): Monday = 0


class CalendarInfo(BaseModel):
    dates: list[str] = Field(min_length=1, max_length=12, description="Dates as YYYY-MM-DD")


def describe(d: date, today: date) -> str:
    n = (d - today).days
    when = "today" if n == 0 else f"in {n} days" if n > 0 else f"{-n} days ago"
    last = cal.monthrange(d.year, d.month)[1]
    return f"{d:%Y-%m-%d} is a {EN_DAYS[d.weekday()]} (יום {HE_DAYS[d.weekday()]}), {when}; that month has {last} days"


async def calendar_info(a: CalendarInfo, ctx: Context) -> Result:
    today = ctx.now().date()
    lines = []
    for text in a.dates:
        try:
            lines.append(describe(date.fromisoformat(text.strip()[:10]), today))
        except ValueError:
            raise ToolError(f"{text!r} isn't a date; write YYYY-MM-DD") from None
    return Result(f"Today is {EN_DAYS[today.weekday()]} {today:%Y-%m-%d}.\n" + "\n".join(lines), "לוח שנה")


class MyCalendar(BaseModel):
    start: str = Field(default="", description="First day, YYYY-MM-DD; empty for today")
    days: int = Field(default=7, ge=1, le=31, description="How many days from `start`")


NOT_CONNECTED = ("The user's calendar isn't connected. It's on their phone: in Bina's app on the phone, Settings → "
                 "יומן Google → connect. Tell them that in one line.")


def event_line(e: dict) -> str:
    start = datetime.fromisoformat(e["start"])
    day = f"{EN_DAYS[start.weekday()][:3]} {start:%Y-%m-%d}"
    if e.get("all_day"):
        span = "all day"
    else:
        end = datetime.fromisoformat(e["end"]) if e.get("end") else start
        span = f"{start:%H:%M}" + (f"–{end:%H:%M}" if end > start else "")
    where = f" @ {e['location']}" if e.get("location") else ""
    return f"{day} {span}: {e.get('title') or '(no title)'}{where}"


async def my_calendar(a: MyCalendar, ctx: Context) -> Result:
    cached = ctx.store.phone_calendar()
    if not cached:
        raise ToolError(NOT_CONNECTED, "היומן לא מחובר. מחברים אותו פעם אחת, באפליקציה בטלפון.", "settings/phone")
    try:
        first = date.fromisoformat(a.start.strip()[:10]) if a.start.strip() else ctx.now().date()
    except ValueError:
        raise ToolError(f"{a.start!r} isn't a date; write YYYY-MM-DD") from None
    last = first + timedelta(days=a.days)
    events = []
    for e in cached["events"]:
        try:
            s = datetime.fromisoformat(e["start"])
            end = datetime.fromisoformat(e["end"]) if e.get("end") else s
        except (KeyError, ValueError):
            continue
        if s.date() < last and end.date() >= first:  # overlaps the range (all-day and multi-day too)
            events.append((s, e))
    age = time.time() - cached["synced_at"]
    when = f"as of {local_time(cached['synced_at'])}" + (" (more than a day ago: the phone app hasn't been open since)"
                                                         if age > 86_400 else "")
    # a Google account's main calendar is named after the account's email: not for the model or the log
    name = cached["calendar"] or "phone"
    name = "Google" if "@" in name else name
    head = f"The user's calendar ({name}), {first:%Y-%m-%d} to {last - timedelta(days=1):%Y-%m-%d}, {when}:"
    shown = [e for _, e in sorted(events, key=lambda x: x[0])[:80]]
    data = {"kind": "calendar", "start": first.isoformat(), "days": a.days, "synced_at": cached["synced_at"],
            "events": [{"title": e.get("title") or "", "start": e["start"], "end": e.get("end") or "",
                        "all_day": bool(e.get("all_day")), "location": e.get("location") or ""} for e in shown]}
    if not events:
        return Result(f"{head}\nNothing.", "היומן ריק בימים האלה", untrusted="the user's calendar", data=data)
    lines = [event_line(e) for e in shown]
    return Result(head + "\n" + "\n".join(lines), f"{len(events)} ביומן" if len(events) > 1 else "אירוע אחד ביומן",
                  untrusted="the user's calendar", data=data)


TOOLS = [
    Tool("calendar_info", "לוח שנה",
         "The weekday of any date and how many days it is from today. Use it whenever a weekday or a number of days "
         "matters (\"what day is the 25th\", \"how many days until...\"): don't work it out in your head.",
         CalendarInfo, Level.READ, calendar_info),
    Tool("my_calendar", "היומן שלך",
         "What's in the user's own calendar (Google Calendar on their phone): meetings, events, birthdays, and the "
         "reminders you set. Use it for \"מה יש לי מחר\", \"אני פנוי ביום שלישי?\", \"מתי הפגישה עם...\", and before "
         "setting a time that might clash. To add something to the calendar, use add_reminder.",
         MyCalendar, Level.READ, my_calendar),
]
