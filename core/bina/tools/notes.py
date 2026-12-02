"""Notes: short things the user wants Bina to keep ("the gate code is 4590"). Stored in bina.db."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from bina.chat import title_from as clip  # one line, cut with "…"
from bina.tools import Context, Level, Preview, Result, Tool, ToolError


def note_line(n: dict) -> str:
    when = datetime.fromtimestamp(n["updated_at"]).strftime("%Y-%m-%d")
    head = f"{n['title']}: " if n["title"] else ""
    return f"#{n['id']} ({when}) {head}{n['text']}"


def note_item(n: dict) -> dict:
    """A note as the app shows it."""
    return {"id": n["id"], "title": n["title"], "text": n["text"], "at": n["updated_at"]}


class AddNote(BaseModel):
    text: str = Field(min_length=1, max_length=4000, description="The note, in the user's own words and language")
    title: str = Field(default="", max_length=120, description="Optional short title")


async def add_note(a: AddNote, ctx: Context) -> Result:
    n = ctx.store.add_note(a.text.strip(), a.title.strip())
    return Result(f"Saved as note #{n['id']}.", f"נשמרה הערה #{n['id']}", data={"kind": "note", "item": note_item(n)})


def add_note_preview(a: AddNote, ctx: Context) -> Preview:
    return Preview([f"«{clip(a.title, 80)}»", clip(a.text, 400)] if a.title.strip() else [clip(a.text, 400)])


class FindNotes(BaseModel):
    query: str = Field(default="", max_length=200,
                       description="Words to look for in the notes; empty for the newest notes")
    limit: int = Field(default=10, ge=1, le=50)


async def find_notes(a: FindNotes, ctx: Context) -> Result:
    found = ctx.store.find_notes(a.query.strip(), a.limit)
    if not found:
        what = f" matching {a.query!r}" if a.query.strip() else ""
        return Result(f"No notes{what}.", "לא נמצאו הערות", data={"kind": "notes", "items": []})
    return Result("\n".join(note_line(n) for n in found), f"נמצאו {len(found)} הערות" if len(found) > 1 else "נמצאה הערה אחת",
                  data={"kind": "notes", "items": [note_item(n) for n in found]})


class DeleteNote(BaseModel):
    id: int = Field(description="The note's number, from find_notes")


def _note(ctx: Context, note_id: int) -> dict:
    n = ctx.store.get_note(note_id)
    if not n:
        raise ToolError(f"there is no note #{note_id}; use find_notes to see the numbers")
    return n


async def delete_note(a: DeleteNote, ctx: Context) -> Result:
    _note(ctx, a.id)
    ctx.store.delete_note(a.id)
    return Result(f"Note #{a.id} deleted.", f"הערה #{a.id} נמחקה")


def delete_note_preview(a: DeleteNote, ctx: Context) -> Preview:
    n = _note(ctx, a.id)
    return Preview([f"#{n['id']} · " + clip((n["title"] + ": " if n["title"] else "") + n["text"], 400)])


TOOLS = [
    Tool("add_note", "שמירת הערה",
         "Save a note: information to look up later (a code, a list, an idea, details), when the user says \"תרשמי\", "
         "\"רשמי לי\", \"note\". Facts about the user themselves (preferences, people, dates in their life) go to remember "
         "instead. Don't use it for writing the user asked to see (a message, a summary): write that in the answer. "
         "The user approves it in the app.",
         AddNote, Level.WRITE, add_note, add_note_preview, quiet=True),
    Tool("find_notes", "חיפוש בהערות",
         "Search the user's saved notes, or list the newest ones. Use it before saying a note doesn't exist.",
         FindNotes, Level.READ, find_notes),
    Tool("delete_note", "מחיקת הערה",
         "Delete one of the user's notes by its number. The user approves it in the app.",
         DeleteNote, Level.WRITE, delete_note, delete_note_preview),
]
