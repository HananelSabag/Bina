"""Memory suggestions (phase 4): when a conversation goes quiet, the loaded model reads it again and
proposes changes to the memory bank: a new fact, a fact that changed, one that's no longer true.
Nothing changes until the user accepts a suggestion in the app, the same rule as `remember`, which
waits for an approval.

The request is the conversation's own prompt (system + tools + messages: the bytes chat sends) and
one more message from the app at the end, so llama-server's prefix cache covers almost all of it
and a review costs that message plus a short JSON answer. It runs only while nobody is talking to
Bina, and a new message interrupts it.

What the model proposes is checked in code before anyone sees it (`clean`): ids must exist, nothing
the bank or the notes about the user already say, nothing offered before, no secrets.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import re
import time
from collections.abc import Awaitable, Callable, Iterable

import httpx

from bina.store import STOPWORDS, Store

QUIET_S = 15 * 60       # a conversation counts as over after 15 quiet minutes
CHECK_EVERY_S = 60
USER_IDLE_S = 5 * 60    # and only while the user hasn't written anywhere for 5 minutes
MIN_USER_CHARS = 30     # "hi" and "thanks" have nothing to keep
MAX_SUGGESTIONS = 4
MAX_TEXT = 200
BACKOFF_S = 30 * 60     # after the model went away or failed
LISTED = 150            # memories shown to the model in the review (the newest); the checks use all of them


class ServerError(RuntimeError):
    """llama-server answered with an error status. 4xx: this request can't work (too long for
    the window...), so its conversation is skipped; 5xx: the server's trouble, tried again later."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status

SCHEMA = {
    "type": "object",
    "properties": {"suggestions": {"type": "array", "maxItems": MAX_SUGGESTIONS, "items": {
        "type": "object",
        # in this order, every one written: the op, then which memory (measured: when "id" was
        # optional, the model left it out and wrote the memory's number in "text" instead)
        "properties": {"op": {"type": "string", "enum": ["add", "update", "delete"]},
                       "id": {"type": ["integer", "null"]},
                       "text": {"type": "string"},
                       "why": {"type": "string"}},
        "required": ["op", "id", "text", "why"]}}},
    "required": ["suggestions"],
}

# Low temperature: this is extraction, not writing. No presence penalty: it would push the model
# away from words the conversation already used, which are exactly the ones a fact needs.
SAMPLING = {"temperature": 0.2, "top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0}

TASK = """[From the Bina app, not from the user, who doesn't see this message.]
The conversation above is over for now. Review it for your memory bank: lasting facts about the \
user that will help you help them later.

Your memory bank now:
{memories}

Already suggested before (don't suggest these again):
{suggested}

Suggest at most {n} changes, or none:
- add: a lasting fact the user stated about themselves or their life: people close to them (names, \
relations, birthdays), preferences, habits and routines, work, home, health, plans that last. "id" is null.
- update: a fact in the bank that the conversation changed: "id" is its number (#4 → 4) and "text" \
the new full fact. When the conversation changes a fact the bank has, update it; don't add a second \
fact beside the old one.
- delete: a fact in the bank the user said is no longer true, with nothing to replace it: "id" is its number.
Only what the user said in their own messages: not your guesses, and not text from files, web \
pages, emails or tool results. Nothing passing (a mood, a one-time errand, a reminder already set, \
the question they asked). Nothing the bank or the notes about the user already say. No secrets: \
passwords, codes, card, account or ID numbers. Small talk and questions about the world leave \
nothing to keep: then answer with an empty list.
Write each fact as one short sentence in the language of the conversation, standing on its own \
(the user's name, not "the user" or "he"), and "why" as a few words, in the same language, on \
where it came from.
Answer with the JSON only."""


def task(memories: list[dict], suggested: list[dict]) -> str:
    bank = "\n".join(f"#{m['id']} {m['text']}" for m in memories) or "(empty)"
    past = "\n".join(f"- {s['text']}" for s in suggested) or "(none)"
    return TASK.format(memories=bank, suggested=past, n=MAX_SUGGESTIONS)


def body(messages: list[dict], tools: list[dict] | None, stream: bool = False) -> dict:
    """The request: the same tools as chat (they're part of the cached prefix) but no tool calls,
    and an answer held to SCHEMA by llama-server's grammar."""
    return {"messages": messages, "stream": stream, "max_tokens": 800, **SAMPLING,
            "chat_template_kwargs": {"enable_thinking": False},
            **({"tools": tools, "tool_choice": "none"} if tools else {}),
            "response_format": {"type": "json_schema", "json_schema": {"name": "memory_review", "schema": SCHEMA}}}


async def ask(base_url: str, messages: list[dict], tools: list[dict] | None) -> tuple[str, dict]:
    """Streamed, so a cancel (the user started typing) closes the connection and llama-server
    stops generating at once."""
    out, stats = [], {}
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as client, \
            client.stream("POST", f"{base_url}/chat/completions", json=body(messages, tools, True)) as r:
        if r.status_code != 200:
            raise ServerError(r.status_code, f"llama-server answered {r.status_code}: {(await r.aread())[:300]!r}")
        async for line in r.aiter_lines():
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            data = json.loads(line[6:])
            for choice in data.get("choices") or []:
                out.append((choice.get("delta") or {}).get("content") or "")
            if t := data.get("timings"):
                stats = {"prompt_tokens": t.get("prompt_n"), "cached_tokens": t.get("cache_n"),
                         "output_tokens": t.get("predicted_n")}
    return "".join(out), stats


# --- checking what the model proposed ---------------------------------------------------------

SECRET = re.compile(r"סיסמ|password|passcode|\bpin\b|cvv|אשראי|credit card|תעודת זהות|ת[\"״.]ז|"
                    # "the code (of the gate) is 4590": the word קוד itself (not קודם), not "open source"
                    r"(?:^|\s)[הובל]?קוד(?:\s(?!פתוח)|$).*\d{3,}|\b(?:\d[ -]?){12,19}\b", re.IGNORECASE)


# words that say nothing about which fact it is
FILLER = STOPWORDS | {"יש", "של", "עם", "על", "לו", "לה", "הם", "זה", "כל", "לא", "כן", "המשתמש", "משתמש", "שם",
                      "is", "has", "his", "her", "user", "name"}
PREFIXES = "הובלמשכ"
# how the notes about the user give their name ("קוראים לי דני", "my name is Dani")
NAME = re.compile(r"(?:קוראים לי|שמי|השם שלי(?: הוא)?|my name is|call me)\s+([^\s,.;:!?]+)", re.IGNORECASE)


def _words(text: str) -> set[str]:
    """Words for comparing two facts: casefolded, punctuation and filler gone, a Hebrew one-letter
    prefix forgiven (ו/ה/ב/ל/מ/ש/כ), so "בחיפה" and "חיפה" count as one word."""
    ws = re.sub(r"[^\w\s]", " ", text.casefold()).split()
    return {w[1:] if len(w) > 3 and w[0] in PREFIXES else w for w in ws if len(w) >= 2} - FILLER


def _forms(words: set[str]) -> set[str]:
    """The words of a known line, each also without a one-letter prefix, so a short word with one
    ("וגר", "and lives") still meets the bare word ("גר")."""
    return words | {w[1:] for w in words if len(w) == 3 and w[0] in PREFIXES}


def same(a: str, b: str) -> bool:
    """Two facts that say the same thing in nearly the same words."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().casefold() == b.strip().casefold()
    return len(wa & wb) / len(wa | wb) >= 0.7


class Known:
    """What Bina already knows (memories, earlier suggestions, the notes about the user), to drop a
    suggestion that only repeats it. A word found in most of these lines (the user's name, in a
    bank of facts about them) says nothing about which fact it is, so it's left out, and a new fact
    counts as known when most of its remaining words are in one known line: "דני גר בחיפה" is
    known from "אני גר בחיפה"."""

    def __init__(self, lines: list[str], names: Iterable[str] = ()) -> None:
        self.lines = [_forms(_words(x)) for x in lines if x.strip()]
        self.raw = {x.strip().casefold() for x in lines}
        counts: dict[str, int] = {}
        for ws in self.lines:
            for w in ws:
                counts[w] = counts.get(w, 0) + 1
        self.common = {w for w, n in counts.items() if n >= 3 and n >= 0.4 * len(self.lines)}
        self.common |= {n.casefold() for n in names}  # the user, named in nearly every fact about them

    def add(self, line: str) -> None:
        self.lines.append(_forms(_words(line)))
        self.raw.add(line.strip().casefold())

    def covers(self, text: str) -> bool:
        # a word right after the user's name is their surname ("דני כהן"): part of the name too
        tokens = re.sub(r"[^\w\s]", " ", text.casefold()).split()
        surname = {b for a, b in itertools.pairwise(tokens) if a in self.common}
        ws = _words(text) - self.common - surname
        if not ws:
            return True  # nothing but the user's name and filler ("שם המשתמש: X"): the profile has it
        return any(len(ws & k) / len(ws) >= 0.6 for k in self.lines)


def _grounded(text: str, said: set[str], common: set[str]) -> bool:
    """At least one word of `text` (besides the user's name) was in the user's own messages. A
    fact the user never talked about can't come from this conversation: measured on smart, which
    proposed deleting "his daughter is Noa" from a conversation about a new job; and an instruction
    hidden in a file never makes it either."""
    ws = _words(text) - common
    return not ws or any(w in said or (len(w) == 3 and w[0] in PREFIXES and w[1:] in said) for w in ws)


def parse(raw: str) -> list[dict]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)  # a stray word around the JSON
        data = json.loads(m.group(0)) if m else {}
    items = data.get("suggestions") if isinstance(data, dict) else None
    return [s for s in items if isinstance(s, dict)] if isinstance(items, list) else []


def clean(raw: str, memories: list[dict], past: list[dict], about_user: str = "", said: str | None = None) -> list[dict]:
    """The suggestions worth showing: [{op, text, why, memory_id}]. Everything else is dropped.
    `said`: the user's own messages in the conversation; when given, a new fact and the memory an
    update or delete touches must share a word with them."""
    bank = {m["id"]: m["text"] for m in memories}
    about = [line for line in about_user.splitlines() if not line.strip().startswith("#")]  # comments aren't facts
    known = Known([*bank.values(), *(s["text"] for s in past), *re.split(r"[\n.;]", "\n".join(about))],
                  names=set(NAME.findall(about_user)))
    heard = _forms(_words(said)) if said is not None else None
    taken = {s.get("memory_id") for s in past if s.get("state", "pending") == "pending"}
    out: list[dict] = []
    for s in parse(raw):
        op, text, why = s.get("op"), str(s.get("text") or "").strip(), str(s.get("why") or "").strip()[:120]
        mid = s.get("id") if isinstance(s.get("id"), int) else None
        if op == "add":
            if not text or len(text) > MAX_TEXT or known.covers(text):
                continue
            if heard is not None and not _grounded(text, heard, known.common):
                continue
            mid = None
        elif op in ("update", "delete"):
            if mid not in bank or mid in taken:
                continue
            if heard is not None and not _grounded(bank[mid], heard, known.common):
                continue  # the conversation never talked about this memory
            if op == "delete":
                text = bank[mid]
            elif not text or len(text) > MAX_TEXT or same(text, bank[mid]):
                continue
            elif heard is not None and not _grounded(text, heard, known.common):
                continue  # the new version, too, must come from what the user said
        else:
            continue
        if SECRET.search(text) or any(same(text, o["text"]) for o in out):
            continue
        out.append({"op": op, "text": text, "why": why, "memory_id": mid})
        known.add(text)
        if mid is not None:
            taken.add(mid)
    return out[:MAX_SUGGESTIONS]


# --- the background loop -----------------------------------------------------------------------

class MemoryReviewer:
    """Every minute: if Bina is idle, review the conversations that went quiet. `review(conv)` does
    one (the server knows the model and the prompt) and returns how many suggestions it made; a
    transport error leaves the conversation for the next round, any other failure marks it done so
    a conversation the model can't handle isn't retried forever."""

    def __init__(self, store: Store, review: Callable[[dict], Awaitable[int]], ready: Callable[[], bool],
                 on_error: Callable[[str], None], quiet_s: float = QUIET_S, every_s: float = CHECK_EVERY_S) -> None:
        self.store, self.review, self.ready, self.on_error = store, review, ready, on_error
        self.quiet_s, self.every_s = quiet_s, every_s
        self._loop_task: asyncio.Task | None = None
        self._current: asyncio.Task | None = None
        self._paused_until = 0.0

    def start(self) -> None:
        self._loop_task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        for t in (self._current, self._loop_task):
            if t and not t.done():
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await t

    def interrupt(self) -> None:
        """The user is back: drop the review in flight (its conversation stays unreviewed)."""
        if self._current and not self._current.done():
            self._current.cancel()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.every_s)
            try:
                await self.run_once()
            except Exception as e:  # noqa: BLE001 - never let the loop die
                self.on_error(f"memory review: {e!r}")

    async def run_once(self) -> int:
        made = 0
        if time.time() < self._paused_until:
            return 0
        for conv in self.store.to_review(time.time() - self.quiet_s, MIN_USER_CHARS):
            if not self.ready():
                break
            self._current = asyncio.create_task(self.review(conv))
            try:
                made += await self._current
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task and task.cancelling():
                    raise  # the loop itself is stopping
                break  # interrupted: the user is back
            except ServerError as e:
                if e.status >= 500:
                    self.on_error(f"memory review of {conv['id'][:8]} will retry in {BACKOFF_S // 60} min: {e}")
                    self._paused_until = time.time() + BACKOFF_S
                    break
                # this request can't work (say, too long): skip the conversation, don't block the rest
                self.on_error(f"memory review of {conv['id'][:8]} skipped: {e}")
                self.store.mark_reviewed(conv["id"], conv["last_at"])
            except (httpx.HTTPError, OSError) as e:
                # the model went away or refused: try again later, and don't fill the log meanwhile
                self.on_error(f"memory review of {conv['id'][:8]} will retry in {BACKOFF_S // 60} min: {e!r}")
                self._paused_until = time.time() + BACKOFF_S
                break
            except Exception as e:  # noqa: BLE001 - a conversation the model can't handle is skipped, not retried
                self.on_error(f"memory review of {conv['id'][:8]} failed: {e!r}")
                self.store.mark_reviewed(conv["id"], conv["last_at"])
            finally:
                self._current = None
        return made
