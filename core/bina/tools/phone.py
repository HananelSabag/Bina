"""Things Bina does on the user's phone (26.11): "תפתחי וייז הביתה", "תחייגי לאישתי", "טיימר לעשר דקות", "פנס".

The core runs on the computer; the phone app does the action. With the app open it happens right away
(the app gets a `phone.action` event and answers `phone.done`); otherwise a notification on the phone
does it when tapped. Nothing here sends anything for the user: a call opens the dialer with the number
and the user presses call, navigation opens Waze with the route, music opens a search.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from bina.tools import Context, Level, Preview, Result, Tool, ToolError
from bina.tools.reminders import _name_key, phone_number

# The apps the phone may open by name (their packages are in AndroidManifest.xml <queries>).
APPS = {
    "waze": "com.waze", "maps": "com.google.android.apps.maps", "spotify": "com.spotify.music",
    "youtube": "com.google.android.youtube", "youtube_music": "com.google.android.apps.youtube.music",
    "whatsapp": "com.whatsapp", "gmail": "com.google.android.gm", "calendar": "com.google.android.calendar",
    "chrome": "com.android.chrome", "instagram": "com.instagram.android", "facebook": "com.facebook.katana",
    "telegram": "org.telegram.messenger", "netflix": "com.netflix.mediaclient", "photos": "com.google.android.apps.photos",
    "camera": "", "settings": "", "clock": "", "calculator": "", "phone": "",
}
App = Literal["waze", "maps", "spotify", "youtube", "youtube_music", "whatsapp", "gmail", "calendar", "chrome", "instagram",
              "facebook", "telegram", "netflix", "photos", "camera", "settings", "clock", "calculator", "phone"]
APP_NAMES = {"waze": "Waze", "maps": "מפות", "spotify": "Spotify", "youtube": "YouTube", "youtube_music": "YouTube Music",
             "whatsapp": "WhatsApp", "gmail": "Gmail", "calendar": "היומן", "chrome": "Chrome", "instagram": "Instagram",
             "facebook": "Facebook", "telegram": "Telegram", "netflix": "Netflix", "photos": "התמונות",
             "camera": "המצלמה", "settings": "ההגדרות", "clock": "השעון", "calculator": "המחשבון", "phone": "החייגן"}


class PhoneAction(BaseModel):
    action: Literal["navigate", "call", "timer", "open_app", "music", "flashlight", "open_link"] = Field(
        description="navigate: Waze to a place. call: the dialer with a number, the user presses call. timer: a countdown "
                    "in the Clock app. open_app: an app by name. music: search a song/artist/playlist (Spotify, else "
                    "YouTube). flashlight: the torch on or off. open_link: a web page on the phone")
    target: str = Field(default="", max_length=300,
                        description="navigate: the place (\"הביתה\", \"קניון עזריאלי\"); call: a contact's name as the user "
                                    "says it (\"אשתי\") or a number they wrote here, never one from memory; music: what to "
                                    "play; open_link: the https address; timer: what it's for (optional)")
    app: App | None = Field(default=None, description="For open_app: which app")
    minutes: float = Field(default=0, ge=0, le=24 * 60, description="For timer: how long, in minutes (0.5 = 30 seconds)")
    on: bool = Field(default=True, description="For flashlight: on or off")


def _number(target: str, ctx: Context) -> tuple[str, str]:
    """(who, +digits) from the contacts or the user's own words in this conversation, as for WhatsApp."""
    key = _name_key(target)
    for c in ctx.store.contacts():
        names = [c["name"], *re.split(r"[/,()]", c["name"])]
        if any(n.strip() and _name_key(n) in (key, _name_key("ל" + key)) for n in names):
            return c["name"], "+" + c["phone"]
    digits = phone_number(target)
    if not digits:
        known = ", ".join(c["name"] for c in ctx.store.contacts())
        raise ToolError(f"there's no contact called {target!r} (the user's contacts: {known or 'none yet'}); ask for "
                        "the number or to add the contact in Settings")
    said = " ".join(m["content"] for m in ctx.store.messages(ctx.conversation_id) if m["role"] == "user")
    if digits not in {phone_number(x) for x in re.findall(r"\+?[\d][\d\- ]{7,}\d", said)}:
        raise ToolError("that number isn't in the contacts and the user didn't write it here; never use one from memory")
    return "+" + digits, "+" + digits


def command(a: PhoneAction, ctx: Context) -> tuple[dict, str]:
    """What the phone does, and how to say it in Hebrew."""
    t = a.target.strip()
    if a.action == "navigate":
        if not t:
            raise ToolError("navigate needs a place in `target`")
        return {"kind": "navigate", "q": t}, f"ניווט ב-Waze אל {t}"
    if a.action == "call":
        who, number = _number(t, ctx)
        return {"kind": "dial", "number": number}, f"החייגן ייפתח עם {who} ({number[-4:]}…), ואתה לוחץ חיוג"
    if a.action == "timer":
        seconds = round(a.minutes * 60)
        if not 1 <= seconds <= 24 * 3600:
            raise ToolError("timer needs `minutes` (more than zero)")
        m, s = divmod(seconds, 60)
        length = f"{m} דקות" + (f" ו-{s} שניות" if s else "") if m else f"{s} שניות"
        return {"kind": "timer", "seconds": seconds, "message": t[:60] or "בינה"}, f"טיימר ל-{length}" + (f": {t}" if t else "")
    if a.action == "open_app":
        if not a.app:
            raise ToolError("open_app needs `app`")
        return {"kind": "app", "app": a.app, "package": APPS[a.app]}, f"פתיחת {APP_NAMES[a.app]}"
    if a.action == "music":
        if not t:
            raise ToolError("music needs what to play in `target`")
        return {"kind": "music", "q": t}, f"חיפוש מוזיקה: {t}"
    if a.action == "flashlight":
        return {"kind": "torch", "on": a.on}, "הפנס " + ("נדלק" if a.on else "נכבה")
    if not re.match(r"^https://[^\s]+$", t):
        raise ToolError("open_link needs a full https:// address in `target`")
    return {"kind": "link", "url": t}, f"פתיחת {t[:80]} בטלפון"


async def phone_action(a: PhoneAction, ctx: Context) -> Result:
    cmd, said = command(a, ctx)
    if not ctx.phone:
        raise ToolError("the phone app isn't connected to Bina")
    outcome = await ctx.phone(cmd, said)
    if outcome == "done":
        return Result(f"Done on the phone: {said}.", said)
    if outcome == "pushed":
        return Result("The phone app isn't open, so a notification on the phone does it when the user taps it: tell "
                      "them to tap it.", f"נשלחה התראה לטלפון: {said}")
    raise ToolError(f"the phone couldn't do it: {outcome}")


def phone_action_preview(a: PhoneAction, ctx: Context) -> Preview:
    return Preview([command(a, ctx)[1]])


TOOLS = [
    Tool("phone_action", "פעולה בטלפון",
         "Do something on the user's phone: navigate with Waze (\"תפתחי וייז הביתה\", \"ניווט ל...\"), open the dialer "
         "with a contact's number (\"תחייגי לאמא\": the user presses call), a timer (\"טיימר לעשר דקות\"), the flashlight "
         "(\"פנס\"), open an app (\"תפתחי ספוטיפיי\"), play music (\"תשימי שירים של עומר אדם\": a search in Spotify), "
         "or open a link on the phone. Call it right away; it happens on the phone at once when the app is open, "
         "otherwise a notification on the phone does it with one tap. You can't press call or send for the user.",
         PhoneAction, Level.WRITE, phone_action, phone_action_preview, timeout_s=20, quiet=True),
]
