"""Interactive pages: Bina writes a small HTML page (a calculator, a chart, a simulation) and the app
opens it in the chat.

20.11: asked for "something interactive, in HTML", smart had no way to make a file, so it tried to
write one through run_command (two rejected 2,000-character commands, two minutes each), then a
probe command that waited 5 minutes for an approval, then pasted the code into the chat, where a
phone can't run it. This tool is that missing piece.

The page is the model's own code, so it runs boxed in. The app opens it in an iframe from
/api/files/{id}/page, whose policy (`policy`) sandboxes it (sandbox="allow-scripts" on the frame too,
no allow-same-origin): an origin of its own, so it can't reach the app's storage or token, open
windows or move the app. And it has no network: fetch, images, scripts and fonts from anywhere
outside are blocked. The saved file carries the same policy first in the document (`seal`), so it's
just as closed when opened from the folder. One way out is left that no policy closes: a page can
still navigate itself, carrying data in the URL. So the app closes a page that leaves, and a page
made after Bina read outside content in this turn waits for the user's approval
(`ask_after_outside`), like anything else that could be that content's doing.
"""

from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, Field

from bina.inbox import safe_name, unique_path
from bina.tools import Context, Level, Preview, Result, Tool, ToolError

PAGE_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
            "font-src data:; media-src data: blob:; form-action 'none'; base-uri 'none'")
HEAD = ('<!DOCTYPE html><html><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{PAGE_CSP}">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">')
DOCTYPE = re.compile(r"^\ufeff?\s*<!doctype[^>]*>", re.IGNORECASE)
# a <meta http-equiv="refresh"> navigates without a script, and no CSP stops it
REFRESH = re.compile(r"<meta\b[^>]*http-equiv\s*=\s*[\"']?\s*refresh[^>]*>", re.IGNORECASE)
FENCE = re.compile(r"^\s*```[\w-]*\s*\n(.*?)\n\s*```\s*$", re.DOTALL)
MAX_CHARS = 60_000


HOST = re.compile(r"^[\w.\-]+(:\d+)?$|^\[[\da-fA-F:]+\](:\d+)?$")


def seal(html: str) -> str:
    """The policy goes first, before anything of the page's: the HTML parser folds the page's own
    <html> and <head> into ours (their attributes, like dir="rtl", carry over), so even a script
    written before the page's <head> comes after the policy."""
    body = REFRESH.sub("", html)
    return body if body.startswith(HEAD) else HEAD + DOCTYPE.sub("", body, count=1)


def policy(host: str) -> str:
    """The page's own CSP when the core serves it: sandboxed, no network, and framed only by the app
    (the Android app's origin, or the core's own for the PWA and the Windows app)."""
    own = f"http://{host} https://{host}" if HOST.match(host) else ""
    return f"sandbox allow-scripts; {PAGE_CSP}; frame-ancestors http://localhost https://localhost capacitor://localhost {own}".rstrip()


class MakePage(BaseModel):
    title: str = Field(min_length=1, max_length=80, description="A short name for the page, in the user's language")
    html: str = Field(min_length=20, max_length=MAX_CHARS,
                      description="One complete, self-contained HTML document: inline <style> and <script>, nothing loaded from outside")


def _clean(html: str) -> str:
    if m := FENCE.match(html):  # the code as a Markdown block, fences and all
        html = m.group(1)
    if "<" not in html or not re.search(r"<(html|body|div|canvas|svg|script|style|table|main|section|h\d|p|button|input)\b", html, re.IGNORECASE):
        raise ToolError("that isn't an HTML page: send the whole document in html", "המודל לא כתב דף תקין. אפשר לנסות שוב, או לתאר אחרת.", "retry")
    return html.strip()


def page_preview(a: MakePage, ctx: Context) -> Preview:
    # shown only when Bina read outside content earlier in this turn (ask_after_outside)
    return Preview([f"דף אינטראקטיבי: «{a.title}»", f"{len(a.html):,} תווים. הדף רץ בחלון סגור, בלי אינטרנט"])


async def make_page(a: MakePage, ctx: Context) -> Result:
    from bina.tools.files import public_file

    if not ctx.inbox:
        raise ToolError("there's no inbox folder to save the page in", "אין תיקייה לשמור בה (inbox ב-bina.toml).")
    html = seal(_clean(a.html))
    folder = ctx.inbox / datetime.now().strftime("%Y-%m")
    folder.mkdir(parents=True, exist_ok=True)
    path = unique_path(folder, safe_name(f"{a.title.strip()[:60]}.html"))
    path.write_text(html, encoding="utf-8", newline="")  # as written: the size is what the app gets
    f = ctx.store.add_file(path.name, str(path), path.stat().st_size, "text/html", "made")
    return Result(f"The page is in the chat: the user opens it with a tap (saved on the computer as {path}). "
                  "Don't paste its code. Say in a sentence or two what it does and how to use it.",
                  f"«{a.title.strip()}»", file=public_file(f))


TOOLS = [
    Tool("make_page", "דף אינטראקטיבי",
         "Make an interactive page and show it in the chat: a calculator, a chart or graph, a simulation, a small "
         "game, a table to sort and filter, a visual explanation. Use it whenever the user asks for something "
         "visual or interactive, or for HTML (\"תבני לי\", \"משהו אינטראקטיבי\", \"מחשבון\", \"גרף\", \"המחשה\"); "
         "never write HTML with run_command or paste it into your answer. Write one complete HTML document: inline "
         "<style> and <script> only. The page has no internet: no libraries, CDNs, fonts, images or links from "
         "outside (draw with canvas or SVG, write the code yourself). It runs boxed in: no localStorage, cookies, "
         "alert() or prompt() (show messages in the page). The user often opens it on a phone: make it fit a "
         "narrow screen, work by touch, and use dir=\"rtl\" for Hebrew. Keep it focused, about 3,000-8,000 "
         "characters: every character takes time to write. To change a page, make it again with the change.",
         MakePage, Level.READ, make_page, page_preview, ask_after_outside=True),
]
