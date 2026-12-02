"""Memory: what Bina knows about the user beyond "about me" (profile.md, always in the prompt).

- The memory bank: things the user asked her to remember. Saving or deleting needs approval, like
  every other change; searching it doesn't. Nothing here is loaded into the prompt up front: she
  looks when it's relevant, so the prompt stays short and the prefix cache stays warm.
- Past conversations: a full-text search over everything that was said, and a reader for one
  conversation, for "remember when I told you...".

Both live in bina.db, in the data folder outside the repo. The memory screen in the app shows,
edits and deletes them.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from bina.chat import title_from as clip
from bina.tools import Context, Level, Preview, Result, Tool, ToolError


def _date(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def memory_item(m: dict) -> dict:
    """A memory as the app shows it."""
    return {"id": m["id"], "text": m["text"], "at": m["updated_at"]}


class Remember(BaseModel):
    text: str = Field(min_length=2, max_length=1000,
                      description="One fact about the user, in their language, that makes sense on its own later "
                                  "(e.g. \"יום ההולדת של אמא של המשתמש: 3 במרץ\")")


async def remember(a: Remember, ctx: Context) -> Result:
    m = ctx.store.add_memory(a.text.strip(), ctx.conversation_id)
    return Result(f"Saved to memory as #{m['id']}.", f"נשמר בזיכרון #{m['id']}", data={"kind": "memory", "item": memory_item(m)})


class Recall(BaseModel):
    query: str = Field(default="", max_length=200, description="Words to look for; empty for the newest memories")


async def recall(a: Recall, ctx: Context) -> Result:
    found = ctx.store.memories(a.query.strip(), limit=30)
    if not found and a.query.strip():  # all the words together found nothing: any of them
        seen: dict[int, dict] = {}
        for word in a.query.split():
            for m in ctx.store.memories(word, limit=10):
                seen.setdefault(m["id"], m)
        found = list(seen.values())
    if ctx.semantic and ctx.semantic.ready and a.query.strip():  # and by meaning: other words, same thing
        have = {m["id"] for m in found}
        for ref, _ in await ctx.semantic.search("memory", a.query, 8):
            if int(ref) not in have and (m := ctx.store.get_memory(int(ref))):
                found.append(m)
    if not found:
        return Result("Nothing in memory about that." if a.query.strip() else "The memory bank is empty.", "לא נמצא בזיכרון",
                      data={"kind": "memories", "items": []})
    return Result("\n".join(f"#{m['id']} ({_date(m['updated_at'])}) {m['text']}" for m in found),
                  f"נמצאו {len(found)} בזיכרון" if len(found) > 1 else "נמצא דבר אחד בזיכרון",
                  data={"kind": "memories", "items": [memory_item(m) for m in found]})


class Forget(BaseModel):
    id: int = Field(description="The memory's number, from recall")


def _memory(ctx: Context, memory_id: int) -> dict:
    m = ctx.store.get_memory(memory_id)
    if not m:
        raise ToolError(f"there is no memory #{memory_id}; use recall to see the numbers")
    return m


async def forget(a: Forget, ctx: Context) -> Result:
    _memory(ctx, a.id)
    ctx.store.delete_memory(a.id)
    return Result(f"Memory #{a.id} deleted.", f"נמחק מהזיכרון #{a.id}")


class SearchConversations(BaseModel):
    query: str = Field(min_length=1, max_length=200,
                       description="Words the user or you said back then (a name, a topic); all must appear")


async def search_conversations(a: SearchConversations, ctx: Context) -> Result:
    hits = ctx.store.search_messages(a.query.strip(), limit=40)
    if ctx.semantic and ctx.semantic.ready:  # what was said in other words, after what matched the words
        have = {h["id"] for h in hits}
        near = [ref for ref, _ in await ctx.semantic.search("message", a.query, 20) if ref not in have]
        hits += ctx.store.messages_by_ids(near)
    if not hits:
        return Result(f"No past conversation mentions {a.query!r}.", "לא נמצא בשיחות קודמות")
    by_conv: dict[str, list[dict]] = {}
    for h in hits:
        by_conv.setdefault(h["conversation_id"], []).append(h)
    lines = []
    for conv_id, msgs in list(by_conv.items())[:8]:
        here = " (this conversation)" if conv_id == ctx.conversation_id else ""
        lines.append(f"conversation {conv_id[:8]}{here}: \"{msgs[0]['title']}\", {_date(msgs[0]['created_at'])}")
        for m in msgs[:3]:
            who = "user" if m["role"] == "user" else "you"
            lines.append(f"  - {who}: {clip(m['content'], 220)}")
    n = len(by_conv)
    return Result("\n".join(lines) + "\nUse read_conversation with the id for more.",
                  f"נמצאו {n} שיחות" if n > 1 else "נמצאה שיחה אחת")


class ReadConversation(BaseModel):
    id: str = Field(min_length=4, max_length=40, description="The conversation id from search_conversations")
    query: str = Field(default="", max_length=200, description="Optional: words to center on, in a long conversation")


READ_LIMIT = 8_000


async def read_conversation(a: ReadConversation, ctx: Context) -> Result:
    convs = [c for c in ctx.store.list_conversations() if c["id"].startswith(a.id.strip())]
    if len(convs) != 1:
        raise ToolError(f"no single conversation with id {a.id!r}; use search_conversations")
    conv = convs[0]
    msgs = [m for m in ctx.store.messages(conv["id"]) if m["role"] in ("user", "assistant") and m["content"]]
    if a.query.strip():  # center on the first message that mentions the words
        words = [w.casefold() for w in a.query.split()]
        hit = next((i for i, m in enumerate(msgs) if all(w in m["content"].casefold() for w in words)), 0)
        msgs = msgs[max(0, hit - 3):hit + 6]
    lines, size = [], 0
    for m in msgs:
        line = f"{'user' if m['role'] == 'user' else 'you'} ({_date(m['created_at'])}): {m['content']}"
        if size + len(line) > READ_LIMIT:
            lines.append("(cut: the conversation goes on)")
            break
        lines.append(line)
        size += len(line)
    return Result(f"\"{conv['title']}\"\n" + "\n\n".join(lines), f"קראה את \"{clip(conv['title'], 40)}\"")


TOOLS = [
    Tool("remember", "לזכור",
         "Save one fact about the user to your memory bank, when they ask you to remember something (\"תזכרי ש...\", "
         "\"remember that...\") or tell you something about themselves worth keeping (a preference, a person, a date). "
         "Not an alert: for \"תזכירי לי\" (\"remind me\") use add_reminder. Information to look up later (a code, a list) "
         "is a note (add_note). The user approves it in the app.",
         Remember, Level.WRITE, remember, lambda a, ctx: Preview([f"«{clip(a.text, 400)}»"])),
    Tool("recall", "חיפוש בזיכרון",
         "Search your memory bank of things the user asked you to remember. Use it when they refer to something they "
         "told you, or when knowing them would change the answer.", Recall, Level.READ, recall),
    Tool("forget", "מחיקה מהזיכרון", "Delete one memory by its number. The user approves it in the app.",
         Forget, Level.WRITE, forget,
         lambda a, ctx: Preview([f"#{a.id} · «{clip(_memory(ctx, a.id)['text'], 400)}»"])),
    Tool("search_conversations", "חיפוש בשיחות קודמות",
         "Search everything said in past conversations, for \"remember when I told you...\" or anything discussed "
         "before. Returns conversations with matching lines.", SearchConversations, Level.READ, search_conversations),
    Tool("read_conversation", "קריאת שיחה קודמת", "Read a past conversation found with search_conversations.",
         ReadConversation, Level.READ, read_conversation),
]
