"""Conversation storage: one SQLite file in the data directory (outside the repo).

The database is tiny and only the core touches it, so a single connection is enough. Every call,
reads included, takes the same lock: a sqlite3 connection must never be used by two threads at
once, and some callers (tests, the CLI, future thread-pool work) aren't on the event loop.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL,          -- user | assistant | tool
    content         TEXT NOT NULL,          -- for a tool message: what the model reads back
    reasoning       TEXT NOT NULL DEFAULT '',
    meta            TEXT NOT NULL DEFAULT '{}',  -- JSON: stats; an assistant's tool_calls; a tool's call id, status, approval
    created_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_conversation ON messages(conversation_id, created_at);

-- Every paired device has its own token; only a SHA-256 of it is stored. Revoking one device
-- doesn't touch the others.
CREATE TABLE IF NOT EXISTS devices (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    last_seen  REAL,
    last_ip    TEXT
);
CREATE TABLE IF NOT EXISTS chat_receipts (
    device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    client_ref TEXT NOT NULL,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    PRIMARY KEY (device_id, client_ref)
);
-- Push (push.py): a device with Bina's Android app registers its Firebase token, for when the app isn't open
CREATE TABLE IF NOT EXISTS push_tokens (
    device_id  TEXT PRIMARY KEY,
    token      TEXT NOT NULL,
    updated_at REAL NOT NULL
);
-- One-time pairing codes: short-lived, single use, also stored hashed. The QR carries a code,
-- never a device token. `bina pair` (another process) creates them, so they live in the DB.
CREATE TABLE IF NOT EXISTS pairing_codes (
    code_hash  TEXT PRIMARY KEY,
    expires_at REAL NOT NULL
);

-- Bina's own notes and reminders (phase 2 tools). Small integer ids: the model reads and writes
-- them ("delete note 3"), and a short number survives that better than a uuid.
CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL DEFAULT '',
    text       TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
-- the phone's calendar as the phone last shared it (Settings → calendar on the phone): one row
CREATE TABLE IF NOT EXISTS phone_calendar (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    synced_at  REAL NOT NULL,
    calendar   TEXT NOT NULL DEFAULT '',
    events     TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS reminders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    text            TEXT NOT NULL,
    due_at          REAL NOT NULL,
    state           TEXT NOT NULL DEFAULT 'pending',  -- pending | preparing | fired | draft_failed | seen | cancelled
    conversation_id TEXT,                              -- where it was asked for (may be deleted since)
    created_at      REAL NOT NULL,
    fired_at        REAL
);
CREATE INDEX IF NOT EXISTS reminders_by_state ON reminders(state, due_at);
CREATE TABLE IF NOT EXISTS task_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    occurrence_id   INTEGER NOT NULL REFERENCES reminders(id),
    series_id       INTEGER NOT NULL,
    trigger         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'queued',
    queued_at       REAL NOT NULL,
    started_at      REAL,
    finished_at     REAL,
    conversation_id TEXT,
    error           TEXT
);
CREATE INDEX IF NOT EXISTS task_runs_by_series ON task_runs(series_id, id DESC);
CREATE INDEX IF NOT EXISTS task_runs_by_status ON task_runs(status, id);

CREATE TABLE IF NOT EXISTS local_reminders (
    device_id   TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
    due_at      REAL NOT NULL,
    PRIMARY KEY (device_id, reminder_id)
);
CREATE INDEX IF NOT EXISTS local_reminders_by_occurrence ON local_reminders(reminder_id, due_at);

-- Files that move between Bina and the user's devices. `upload`: sent from a device, saved in the
-- inbox folder on this computer. `share`: a file on this computer that Bina offered for download.
-- Memory (phase 4, started early). `memories`: things the user asked Bina to remember; searched
-- when needed, never all loaded into the prompt.
-- Search by meaning (embed.py): one vector per memory or message, from the embedding model
CREATE TABLE IF NOT EXISTS vectors (
    kind TEXT NOT NULL,  -- memory | message
    ref  TEXT NOT NULL,  -- the memory's id, or the message's id
    vec  BLOB NOT NULL,  -- float32, unit length
    model TEXT NOT NULL DEFAULT '',  -- the embedding model that made it (embed.NAME)
    PRIMARY KEY (kind, ref)
);
-- Contacts (21.11): the numbers Bina may prepare WhatsApp messages for. The user types or checks them in
-- Settings, so a number never comes from the model's memory (where fast once got one wrong).
CREATE TABLE IF NOT EXISTS contacts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,   -- how the user says it: "אשתי", "אמא", "דני"
    phone      TEXT NOT NULL,   -- international digits, as wa.me wants them
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    text            TEXT NOT NULL,
    conversation_id TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
-- Full-text index over what was said (by the user and by Bina), for "remember when I told you...".
-- trigram finds a word inside a longer one too, so Hebrew prefixes (ה, ו, ב, ל...) don't hide it.
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content, message_id UNINDEXED, conversation_id UNINDEXED, tokenize = 'trigram');
CREATE TRIGGER IF NOT EXISTS messages_fts_add AFTER INSERT ON messages
    WHEN new.role IN ('user', 'assistant') AND new.content != '' BEGIN
    INSERT INTO messages_fts (content, message_id, conversation_id) VALUES (new.content, new.id, new.conversation_id);
END;
CREATE TRIGGER IF NOT EXISTS messages_fts_del AFTER DELETE ON messages BEGIN
    DELETE FROM messages_fts WHERE message_id = old.id;
END;

-- Memory suggestions: when a conversation goes quiet, the model proposes changes to the memory
-- bank, and they wait here until the user accepts or declines each one (memory_review.py).
CREATE TABLE IF NOT EXISTS memory_suggestions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT,                              -- where it came from (may be deleted since)
    op              TEXT NOT NULL,                     -- add | update | delete
    memory_id       INTEGER,                           -- update and delete: the memory it changes
    text            TEXT NOT NULL,                     -- the fact (delete: the memory's text back then)
    why             TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL DEFAULT 'pending',   -- pending | accepted | declined | stale
    created_at      REAL NOT NULL,
    decided_at      REAL
);
-- How far each conversation has been reviewed: a conversation is reviewed again only after new
-- messages, so a declined suggestion isn't offered every time.
CREATE TABLE IF NOT EXISTS memory_reviews (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    reviewed_upto   REAL NOT NULL
);

-- Tools run straight from the app (runs.py, 2.12): the run lives here and not in the open sheet, so closing the
-- sheet, the app or the phone's screen loses nothing. Kept for a month, a hundred at most.
CREATE TABLE IF NOT EXISTS tool_runs (
    id          TEXT PRIMARY KEY,
    tool        TEXT NOT NULL,
    title       TEXT NOT NULL,
    text        TEXT NOT NULL DEFAULT '',   -- what the owner typed
    args        TEXT NOT NULL DEFAULT '',   -- JSON, once they are known
    state       TEXT NOT NULL,              -- preparing | confirm | running | done | failed | cancelled
    note        TEXT NOT NULL DEFAULT '',   -- what is happening now, in Hebrew
    card        TEXT NOT NULL DEFAULT '',   -- JSON: what he is asked to confirm
    result      TEXT NOT NULL DEFAULT '',   -- JSON: display, text, data, file, untrusted
    error       TEXT NOT NULL DEFAULT '',
    detail      TEXT NOT NULL DEFAULT '',   -- the technical error behind `error`
    fix         TEXT NOT NULL DEFAULT '',
    device_id   TEXT NOT NULL DEFAULT '',   -- who started it
    parent      TEXT NOT NULL DEFAULT '',   -- the run this one opened something from (a file, an email)
    fresh       INTEGER NOT NULL DEFAULT 0, -- Claude: this one began a new conversation
    seen        INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS tool_runs_by_time ON tool_runs(created_at DESC);

CREATE TABLE IF NOT EXISTS files (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    path       TEXT NOT NULL,
    size       INTEGER NOT NULL,
    mime       TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def new_id() -> str:
    return uuid.uuid4().hex


# Words too common to tie a message to a memory ("do you remember what...").
STOPWORDS = {
    "אני", "אתה", "את", "אתם", "הוא", "היא", "הם", "שלי", "שלך", "שלו", "שלה", "שלנו", "מה", "איך", "למה", "מתי", "איפה",
    "היה", "הייתה", "היו", "יהיה", "זוכרת", "זוכר", "תזכרי", "תזכיר", "זכרת", "בבקשה", "עכשיו", "אותו", "אותה", "הזה",
    "הזאת", "היום", "מחר", "אתמול", "כבר", "עוד", "רק", "גם", "כמו", "אבל", "לגבי", "בינה", "יש", "אין", "אמרתי", "סיפרתי",
    "the", "and", "you", "what", "when", "remember", "did", "was", "that", "this", "with", "about",
}


def _like(word: str) -> str:
    """A LIKE pattern that matches `word` literally anywhere (ESCAPE '\\')."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        self._lock = threading.RLock()
        # columns added after a table first shipped (CREATE TABLE IF NOT EXISTS won't add them)
        columns = {r[1] for r in self._db.execute("PRAGMA table_info(reminders)")}
        for name, kind in (("repeat", "TEXT NOT NULL DEFAULT ''"),  # daily | weekly | monthly | yearly, '' = once
                           ("send_to", "TEXT NOT NULL DEFAULT ''"),  # a phone number: a message to send there (WhatsApp)
                           ("compose", "TEXT NOT NULL DEFAULT ''"),  # what to write ("good morning to my wife, every day new")
                           ("message", "TEXT NOT NULL DEFAULT ''"),  # what she wrote, filled in when it fires
                           ("alarm", "INTEGER NOT NULL DEFAULT 0"),  # also ring the phone's alarm clock
                           # the first reminder of a repeating series (0 = itself): one calendar event and
                           # one repeating alarm on the phone for the whole series, not one per occurrence
                           ("series", "INTEGER NOT NULL DEFAULT 0"),
                           ("duration", "INTEGER NOT NULL DEFAULT 0"),  # minutes, for an appointment in the calendar
                           # a scheduled task (20.11): what Bina does on her own when it's due, in its own conversation
                           ("task", "TEXT NOT NULL DEFAULT ''"),
                           # tools the user approved once for every run of a task (21.11): "weather,web_search"
                           ("allowed", "TEXT NOT NULL DEFAULT ''"),
                           ("revision", "INTEGER NOT NULL DEFAULT 0"),  # changes only when a user edits the schedule
                           ("repeat_anchor", "REAL NOT NULL DEFAULT 0"),
                           # "until I do it" (26.11): every `nag` minutes after it fires, again, until the user
                           # marks it done (at most NAG_TIMES more). A follow-up points at its reminder in nag_of
                           ("nag", "INTEGER NOT NULL DEFAULT 0"),
                           ("nag_of", "INTEGER NOT NULL DEFAULT 0"),
                           ("nag_left", "INTEGER NOT NULL DEFAULT 0")):
            if name not in columns:
                with self._db:
                    self._db.execute(f"ALTER TABLE reminders ADD COLUMN {name} {kind}")
        if "model" not in {r[1] for r in self._db.execute("PRAGMA table_info(vectors)")}:
            with self._db:  # vectors from before the stamp: no model, so the next keep_vectors_of drops them
                self._db.execute("ALTER TABLE vectors ADD COLUMN model TEXT NOT NULL DEFAULT ''")
        if "result_message_id" not in {r[1] for r in self._db.execute("PRAGMA table_info(task_runs)")}:
            with self._db:
                self._db.execute("ALTER TABLE task_runs ADD COLUMN result_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL")
        with self._db:  # conversations from before the index existed
            if not self._db.execute("SELECT 1 FROM messages_fts LIMIT 1").fetchone():
                self._db.execute("INSERT INTO messages_fts (content, message_id, conversation_id) SELECT content, id, "
                                 "conversation_id FROM messages WHERE role IN ('user', 'assistant') AND content != ''")

    def close(self) -> None:
        self._db.close()

    # conversations

    def create_conversation(self, title: str) -> dict[str, Any]:
        with self._lock, self._db:
            return self._insert_conversation(title)

    def _insert_conversation(self, title: str) -> dict[str, Any]:
        now = time.time()
        conv = {"id": new_id(), "title": title, "created_at": now, "updated_at": now}
        self._db.execute("INSERT INTO conversations VALUES (:id, :title, :created_at, :updated_at)", conv)
        return conv

    def list_conversations(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT c.*, (SELECT content FROM messages m WHERE m.conversation_id = c.id"
                " ORDER BY m.created_at DESC LIMIT 1) AS preview"
                " FROM conversations c ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_conversation(self, conv_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        return dict(row) if row else None

    def rename_conversation(self, conv_id: str, title: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE conversations SET title = ? WHERE id = ?", (title, conv_id))

    def delete_conversation(self, conv_id: str) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
        return cur.rowcount > 0

    # messages

    def add_message(self, conv_id: str, role: str, content: str, reasoning: str = "",
                    meta: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock, self._db:
            return self._insert_message(conv_id, role, content, reasoning, meta)

    def _insert_message(self, conv_id: str, role: str, content: str, reasoning: str,
                        meta: dict[str, Any] | None) -> dict[str, Any]:
        now = time.time()
        msg = {"id": new_id(), "conversation_id": conv_id, "role": role, "content": content,
               "reasoning": reasoning, "meta": meta or {}, "created_at": now}
        self._db.execute(
            "INSERT INTO messages VALUES (:id, :conversation_id, :role, :content, :reasoning, :meta, :created_at)",
            {**msg, "meta": json.dumps(msg["meta"], ensure_ascii=False)},
        )
        self._db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conv_id))
        return msg

    def chat_receipt(self, device_id: str, client_ref: str) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT m.id AS message_id, c.id AS conversation_id, c.title FROM chat_receipts r "
                "JOIN messages m ON m.id = r.message_id JOIN conversations c ON c.id = m.conversation_id "
                "WHERE r.device_id = ? AND r.client_ref = ?", (device_id, client_ref),
            ).fetchone()
            return dict(row) if row else None

    def accept_chat(self, conversation_id: str | None, title: str, text: str, meta: dict,
                    device_id: str, client_ref: str | None) -> tuple[dict, dict] | None:
        """Commit a user's message, any new conversation and its acknowledgement together."""
        with self._lock, self._db:
            conv = self.get_conversation(conversation_id) if conversation_id else self._insert_conversation(title)
            if conv is None:
                return None
            msg = self._insert_message(conv["id"], "user", text, "", meta)
            if client_ref:
                self._db.execute("INSERT INTO chat_receipts VALUES (?, ?, ?)", (device_id, client_ref, msg["id"]))
            return conv, msg

    def last_message_at(self) -> float:
        """When anything was last said to or by Bina, in any conversation (0 if never)."""
        with self._lock:
            return self._db.execute("SELECT COALESCE(MAX(created_at), 0) FROM messages").fetchone()[0]

    # devices and pairing (hashing and code generation live in security.py)

    def add_pairing_code(self, code_hash: str, expires_at: float) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM pairing_codes WHERE expires_at < ?", (time.time(),))
            self._db.execute("INSERT INTO pairing_codes VALUES (?, ?)", (code_hash, expires_at))

    def take_pairing_code(self, code_hash: str) -> bool:
        """Consume a code: True once if it exists and hasn't expired, False afterwards."""
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM pairing_codes WHERE code_hash = ? AND expires_at >= ?",
                                   (code_hash, time.time()))
        return cur.rowcount == 1

    def add_device(self, name: str, token_hash: str, ip: str | None) -> dict[str, Any]:
        now = time.time()
        dev = {"id": new_id(), "name": name, "token_hash": token_hash, "created_at": now, "last_seen": now, "last_ip": ip}
        with self._lock, self._db:
            self._db.execute("INSERT INTO devices VALUES (:id, :name, :token_hash, :created_at, :last_seen, :last_ip)", dev)
        return dev

    def device_by_token_hash(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM devices WHERE token_hash = ?", (token_hash,)).fetchone()
        return dict(row) if row else None

    def touch_device(self, device_id: str, ip: str | None) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE devices SET last_seen = ?, last_ip = ? WHERE id = ?", (time.time(), ip, device_id))

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT id, name, created_at, last_seen, last_ip FROM devices ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]

    def delete_device(self, device_id: str) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
            self._db.execute("DELETE FROM push_tokens WHERE device_id = ?", (device_id,))  # a removed phone gets nothing
        return cur.rowcount > 0

    def set_push_token(self, device_id: str, token: str) -> None:
        with self._lock, self._db:
            # one phone, one token: re-paired after a reinstall, the old device row must not get it too
            self._db.execute("DELETE FROM push_tokens WHERE token = ? AND device_id != ?", (token, device_id))
            self._db.execute("INSERT INTO push_tokens VALUES (?, ?, ?) ON CONFLICT(device_id) DO UPDATE SET "
                             "token = excluded.token, updated_at = excluded.updated_at", (device_id, token, time.time()))

    def push_tokens(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT p.device_id, p.token, d.name FROM push_tokens p "
                                    "JOIN devices d ON d.id = p.device_id").fetchall()
        return [dict(r) for r in rows]

    def drop_push_token(self, device_id: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM push_tokens WHERE device_id = ?", (device_id,))

    def set_local_reminders(self, device_id: str, scheduled: list[tuple[int, float]]) -> None:
        """Replace one device's confirmed Android notification schedule."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM local_reminders WHERE device_id = ?", (device_id,))
            self._db.executemany(
                "INSERT OR REPLACE INTO local_reminders (device_id, reminder_id, due_at) "
                "SELECT ?, id, due_at FROM reminders WHERE id = ? AND due_at = ? "
                "AND state IN ('pending', 'fired') AND task = '' AND send_to = '' AND alarm = 0",
                [(device_id, reminder_id, due_at) for reminder_id, due_at in scheduled],
            )

    def local_reminder_devices(self, reminder_id: int, due_at: float) -> set[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT device_id FROM local_reminders WHERE reminder_id = ? AND due_at = ?",
                (reminder_id, due_at),
            ).fetchall()
        return {row["device_id"] for row in rows}

    def messages(self, conv_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at, rowid", (conv_id,)
            ).fetchall()
        return [{**dict(r), "meta": json.loads(r["meta"])} for r in rows]

    # the control room (control.py): what happened, across conversations

    def tool_messages(self, since: float, limit: int = 60) -> list[dict[str, Any]]:
        """Tool results since `since`, newest first, with their conversation's title."""
        with self._lock:
            rows = self._db.execute(
                "SELECT m.created_at, m.meta, m.conversation_id, c.title FROM messages m "
                "JOIN conversations c ON c.id = m.conversation_id "
                "WHERE m.role = 'tool' AND m.created_at >= ? ORDER BY m.created_at DESC LIMIT ?", (since, limit)
            ).fetchall()
        return [{"created_at": r["created_at"], "meta": json.loads(r["meta"]), "conversation_id": r["conversation_id"],
                 "conversation": r["title"]} for r in rows]

    def tool_counts(self, since: float) -> dict[str, dict[str, int]]:
        """{tool name: {status: how many}} since `since` (status: done, error, declined, expired...)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT json_extract(meta, '$.name') AS name, json_extract(meta, '$.status') AS status, COUNT(*) AS n "
                "FROM messages WHERE role = 'tool' AND created_at >= ? GROUP BY name, status", (since,)
            ).fetchall()
        out: dict[str, dict[str, int]] = {}
        for r in rows:
            if r["name"]:
                out.setdefault(r["name"], {})[r["status"] or "done"] = r["n"]
        return out

    def count_messages(self, since: float) -> dict[str, int]:
        """How many messages of each role since `since`."""
        with self._lock:
            rows = self._db.execute("SELECT role, COUNT(*) AS n FROM messages WHERE created_at >= ? GROUP BY role",
                                    (since,)).fetchall()
        return {r["role"]: r["n"] for r in rows}

    def files_made(self, limit: int = 120) -> list[dict[str, Any]]:
        """What Bina made (pages, camera photos and videos, screenshots), newest first. Before 20.11 evening
        those were "share" files in the inbox; a shared file of the user's is never in the inbox."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM files WHERE source = 'made' OR (source = 'share' AND (name LIKE 'camera-%' "
                "OR name LIKE 'screen-%')) ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # notes

    def add_note(self, text: str, title: str = "") -> dict[str, Any]:
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO notes (title, text, created_at, updated_at) VALUES (?, ?, ?, ?)",
                                   (title, text, now, now))
        return {"id": cur.lastrowid, "title": title, "text": text, "created_at": now, "updated_at": now}

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None

    def find_notes(self, query: str = "", limit: int = 10) -> list[dict[str, Any]]:
        """The newest notes, or those whose title or text contains `query` (case-insensitive for Latin)."""
        with self._lock:
            if query:
                like = _like(query)
                rows = self._db.execute(
                    "SELECT * FROM notes WHERE text LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\'"
                    " ORDER BY updated_at DESC LIMIT ?", (like, like, limit)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM notes ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def update_note(self, note_id: int, text: str, title: str) -> dict[str, Any] | None:
        with self._lock, self._db:
            self._db.execute("UPDATE notes SET text = ?, title = ?, updated_at = ? WHERE id = ?",
                             (text, title, time.time(), note_id))
        return self.get_note(note_id)

    def delete_note(self, note_id: int) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        return cur.rowcount > 0

    # memory

    def add_memory(self, text: str, conversation_id: str | None = None) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO memories (text, conversation_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
                                   (text, conversation_id, now, now))
        return {"id": cur.lastrowid, "text": text, "conversation_id": conversation_id, "created_at": now, "updated_at": now}

    def get_memory(self, memory_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return dict(row) if row else None

    def memories(self, query: str = "", limit: int = 200) -> list[dict[str, Any]]:
        """All memories, newest first, or those containing every word of `query`."""
        words = query.split()
        sql = "SELECT * FROM memories"
        if words:
            sql += " WHERE " + " AND ".join("text LIKE ? ESCAPE '\\'" for _ in words)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY updated_at DESC LIMIT ?", [*map(_like, words), limit]).fetchall()
        return [dict(r) for r in rows]

    def match_memories(self, message: str, limit: int = 3) -> list[dict[str, Any]]:
        """Memories that share words with a message (Hebrew prefixes ה/ו/ב/ל/מ/ש/כ forgiven), best first.
        Cheap on purpose: it runs on every message, so relevant memories reach the model without it
        having to remember to look."""
        words = {w for w in (re.sub(r"[^\w]", "", t).casefold() for t in message.split()) if len(w) >= 3} - STOPWORDS
        forms = [{w, w[1:]} if w[0] in "הובלמשכ" and len(w) > 3 else {w} for w in words]
        if not forms:
            return []
        def found(x: str, text: str) -> bool:
            # a 3-letter form only as a whole word ("קוד" must not match inside "קודם"); longer ones
            # anywhere, so a prefix on the memory's side ("לקפה") still matches
            return bool(re.search(rf"(?<!\w){re.escape(x)}(?!\w)", text)) if len(x) <= 3 else x in text

        scored = []
        for m in self.memories(limit=500):
            text = m["text"].casefold()
            hits = [f for f in forms if any(found(x, text) for x in f)]
            if len(hits) >= 2 or any(len(min(f, key=len)) >= 5 for f in hits):
                scored.append((len(hits), m))
        scored.sort(key=lambda s: -s[0])
        return [m for _, m in scored[:limit]]

    def update_memory(self, memory_id: int, text: str) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("UPDATE memories SET text = ?, updated_at = ? WHERE id = ?", (text, time.time(), memory_id))
            self._db.execute("DELETE FROM vectors WHERE kind = 'memory' AND ref = ?", (str(memory_id),))  # indexed again
        return cur.rowcount > 0

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._db.execute("DELETE FROM vectors WHERE kind = 'memory' AND ref = ?", (str(memory_id),))
        return cur.rowcount > 0

    # vectors (embed.py): what has none yet, and the ones that still point at something

    _TO_INDEX = {
        "memory": "SELECT CAST(id AS TEXT), text FROM memories WHERE CAST(id AS TEXT) NOT IN "
                  "(SELECT ref FROM vectors WHERE kind = 'memory') ORDER BY id LIMIT ?",
        "message": "SELECT id, content FROM messages WHERE role IN ('user', 'assistant') AND length(content) >= 15 "
                   "AND id NOT IN (SELECT ref FROM vectors WHERE kind = 'message') ORDER BY created_at DESC LIMIT ?",
    }
    _INDEXED = {
        "memory": "SELECT v.ref, v.vec FROM vectors v JOIN memories m ON CAST(m.id AS TEXT) = v.ref WHERE v.kind = 'memory'",
        "message": "SELECT v.ref, v.vec FROM vectors v JOIN messages m ON m.id = v.ref WHERE v.kind = 'message'",
    }

    def unindexed(self, kind: str, limit: int) -> list[tuple[str, str, str]]:
        with self._lock:
            rows = self._db.execute(self._TO_INDEX[kind], (limit,)).fetchall()
        return [(kind, r[0], r[1]) for r in rows]

    def set_vectors(self, kind: str, items: list[tuple[str, bytes]], model: str) -> None:
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO vectors (kind, ref, vec, model) VALUES (?, ?, ?, ?)",
                                 [(kind, ref, vec, model) for ref, vec in items])

    def keep_vectors_of(self, model: str) -> int:
        """Drop vectors another embedding model made (they're indexed again). Returns how many."""
        with self._lock, self._db:
            return self._db.execute("DELETE FROM vectors WHERE model != ?", (model,)).rowcount

    def vectors(self, kind: str) -> list[tuple[str, bytes]]:
        with self._lock:
            return [(r[0], r[1]) for r in self._db.execute(self._INDEXED[kind]).fetchall()]

    def vector_counts(self) -> dict[str, list[int]]:
        """{kind: [indexed, of how many]}."""
        with self._lock:
            memories = self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            messages = self._db.execute("SELECT COUNT(*) FROM messages WHERE role IN ('user', 'assistant') "
                                        "AND length(content) >= 15").fetchone()[0]
        return {"memory": [len(self.vectors("memory")), memories], "message": [len(self.vectors("message")), messages]}

    # memory suggestions

    def to_review(self, quiet_since: float, min_user_chars: int = 0) -> list[dict[str, Any]]:
        """Conversations that went quiet before `quiet_since` and have messages nobody reviewed yet,
        oldest first: [{id, title, last_at, reviewed_upto}]. Ones where the user wrote less than
        `min_user_chars` since the last review are skipped (and marked, so they don't come back)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT c.id, c.title, MAX(m.created_at) AS last_at, COALESCE(r.reviewed_upto, 0) AS reviewed_upto "
                "FROM conversations c JOIN messages m ON m.conversation_id = c.id "
                "LEFT JOIN memory_reviews r ON r.conversation_id = c.id "
                "GROUP BY c.id HAVING last_at < ? AND last_at > COALESCE(r.reviewed_upto, 0) ORDER BY last_at",
                (quiet_since,)).fetchall()
            out = []
            for r in map(dict, rows):
                said = self._db.execute("SELECT COALESCE(SUM(LENGTH(content)), 0) FROM messages WHERE conversation_id = ? "
                                        "AND role = 'user' AND created_at > ?", (r["id"], r["reviewed_upto"])).fetchone()[0]
                if said >= min_user_chars:
                    out.append(r)
                else:
                    self.mark_reviewed(r["id"], r["last_at"])
        return out

    def mark_reviewed(self, conv_id: str, upto: float) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO memory_reviews VALUES (?, ?) ON CONFLICT(conversation_id) "
                             "DO UPDATE SET reviewed_upto = excluded.reviewed_upto", (conv_id, upto))

    def add_suggestion(self, conv_id: str | None, op: str, text: str, why: str = "",
                       memory_id: int | None = None) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO memory_suggestions (conversation_id, op, memory_id, text, why, created_at) "
                                   "VALUES (?, ?, ?, ?, ?, ?)", (conv_id, op, memory_id, text, why, now))
        return self.get_suggestion(cur.lastrowid)  # type: ignore[return-value]

    def get_suggestion(self, suggestion_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT s.*, m.text AS memory_text FROM memory_suggestions s "
                                   "LEFT JOIN memories m ON m.id = s.memory_id WHERE s.id = ?", (suggestion_id,)).fetchone()
        return dict(row) if row else None

    def suggestions(self, state: str = "pending", conversation_id: str | None = None) -> list[dict[str, Any]]:
        """Suggestions in a state ('' = any), oldest first, each with the memory it changes as it is now."""
        sql = "SELECT s.*, m.text AS memory_text FROM memory_suggestions s LEFT JOIN memories m ON m.id = s.memory_id"
        where, args = [], []
        if state:
            where.append("s.state = ?")
            args.append(state)
        if conversation_id:
            where.append("s.conversation_id = ?")
            args.append(conversation_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        with self._lock:
            return [dict(r) for r in self._db.execute(sql + " ORDER BY s.id", args).fetchall()]

    def pending_suggestions(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM memory_suggestions WHERE state = 'pending'").fetchone()[0]

    def decide_suggestion(self, suggestion_id: int, state: str) -> bool:
        """pending → accepted | declined | stale, once."""
        with self._lock, self._db:
            cur = self._db.execute("UPDATE memory_suggestions SET state = ?, decided_at = ? WHERE id = ? AND state = 'pending'",
                                   (state, time.time(), suggestion_id))
        return cur.rowcount > 0

    def messages_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        """The same shape as search_messages, for messages found by meaning (embed.py), in the order given."""
        if not ids:
            return []
        with self._lock:
            rows = self._db.execute("SELECT m.id, m.conversation_id, m.role, m.content, m.created_at, c.title FROM messages m "
                                    "JOIN conversations c ON c.id = m.conversation_id WHERE m.id IN (%s)" % ",".join("?" * len(ids)),
                                    ids).fetchall()
        found = {r["id"]: dict(r) for r in rows}
        return [found[i] for i in ids if i in found]

    def search_messages(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Messages (user and Bina, all conversations) that contain every word of `query`, newest first.
        Words of 3+ letters go through the trigram index; a query of only short words falls back to LIKE."""
        words = query.split()
        long_words = [w for w in words if len(w) >= 3]
        cols = ("SELECT m.id, m.conversation_id, m.role, m.content, m.created_at, c.title FROM messages m "
                "JOIN conversations c ON c.id = m.conversation_id ")
        with self._lock:
            if long_words:
                match = " AND ".join('"' + w.replace('"', '""') + '"' for w in long_words)
                rows = self._db.execute(cols + "WHERE m.id IN (SELECT message_id FROM messages_fts WHERE messages_fts MATCH ?) "
                                        "ORDER BY m.created_at DESC LIMIT ?", (match, limit)).fetchall()
            elif words:
                rows = self._db.execute(cols + "WHERE m.role IN ('user', 'assistant') AND "
                                        + " AND ".join("m.content LIKE ? ESCAPE '\\'" for _ in words)
                                        + " ORDER BY m.created_at DESC LIMIT ?", [*map(_like, words), limit]).fetchall()
            else:
                rows = []
        return [dict(r) for r in rows]

    # files

    def add_file(self, name: str, path: str, size: int, mime: str, source: str) -> dict[str, Any]:
        f = {"id": new_id(), "name": name, "path": path, "size": size, "mime": mime, "source": source, "created_at": time.time()}
        with self._lock, self._db:
            self._db.execute("INSERT INTO files VALUES (:id, :name, :path, :size, :mime, :source, :created_at)", f)
        return f

    def get_file(self, file_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        return dict(row) if row else None

    # reminders

    # tools run straight from the app (runs.py)

    _RUN_JSON = ("args", "card", "result")
    _RUN_COLUMNS = frozenset({"args", "state", "note", "card", "result", "error", "detail", "fix", "seen", "finished_at"})

    def _run_row(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        r = dict(row)
        for k in self._RUN_JSON:
            r[k] = json.loads(r[k]) if r[k] else None
        return {**r, "fresh": bool(r["fresh"]), "seen": bool(r["seen"])}

    def add_tool_run(self, run_id: str, tool: str, title: str, text: str, device_id: str, parent: str = "",
                     fresh: bool = False) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._db:
            self._db.execute("INSERT INTO tool_runs (id, tool, title, text, state, device_id, parent, fresh, created_at, "
                             "updated_at) VALUES (?, ?, ?, ?, 'preparing', ?, ?, ?, ?, ?)",
                             (run_id, tool, title, text, device_id, parent, int(fresh), now, now))
        return self.get_tool_run(run_id)  # type: ignore[return-value]

    def get_tool_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._run_row(self._db.execute("SELECT * FROM tool_runs WHERE id = ?", (run_id,)).fetchone())

    def set_tool_run(self, run_id: str, *, only_from: tuple[str, ...] = (), **fields: Any) -> dict[str, Any] | None:
        """Change a run. With `only_from`, only when it's in one of those states (two taps, two devices: the first
        one wins); None when it wasn't."""
        if bad := set(fields) - self._RUN_COLUMNS:
            raise ValueError(f"not a tool run's column: {bad}")
        values = {k: (json.dumps(v, ensure_ascii=False) if v is not None else "") if k in self._RUN_JSON else v
                  for k, v in fields.items()}
        where = f" AND state IN ({','.join('?' * len(only_from))})" if only_from else ""
        with self._lock, self._db:
            n = self._db.execute(f"UPDATE tool_runs SET {', '.join(f'{k} = ?' for k in values)}, updated_at = ? "
                                 f"WHERE id = ?{where}", (*values.values(), time.time(), run_id, *only_from)).rowcount
        return self.get_tool_run(run_id) if n else None

    def tool_runs(self, limit: int = 40, tool: str = "") -> list[dict[str, Any]]:
        """Newest first."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM tool_runs" + (" WHERE tool = ?" if tool else "")
                                    + " ORDER BY created_at DESC, rowid DESC LIMIT ?", (*((tool,) if tool else ()), limit)).fetchall()
        return [self._run_row(r) for r in rows]  # type: ignore[misc]

    def open_tool_runs(self) -> list[dict[str, Any]]:
        """What the owner can still act on or hasn't read: running, waiting for his OK, or finished unseen."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM tool_runs WHERE state IN ('preparing', 'running', 'confirm') OR "
                                    "(state IN ('done', 'failed') AND seen = 0) ORDER BY created_at DESC, rowid DESC LIMIT 60").fetchall()
        return [self._run_row(r) for r in rows]  # type: ignore[misc]

    def delete_tool_runs(self, run_id: str = "") -> int:
        """One finished run, or all of them."""
        with self._lock, self._db:
            return self._db.execute("DELETE FROM tool_runs WHERE state IN ('done', 'failed', 'cancelled')"
                                    + (" AND id = ?" if run_id else ""), (run_id,) if run_id else ()).rowcount

    def prune_tool_runs(self, before: float, keep: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM tool_runs WHERE state IN ('done', 'failed', 'cancelled') AND (created_at < ? OR id "
                             "NOT IN (SELECT id FROM tool_runs ORDER BY created_at DESC, rowid DESC LIMIT ?))", (before, keep))

    def add_reminder(self, text: str, due_at: float, conversation_id: str | None = None, repeat: str = "",
                     send_to: str = "", compose: str = "", alarm: bool = False, series: int = 0,
                     duration: int = 0, task: str = "", allowed: str = "", nag: int = 0) -> dict[str, Any]:
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO reminders (text, due_at, conversation_id, created_at, repeat, send_to, compose, alarm, "
                "series, duration, task, allowed, nag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (text, due_at, conversation_id, now, repeat, send_to, compose, int(alarm), series, duration, task,
                 allowed, nag))
        return self.get_reminder(cur.lastrowid)  # type: ignore[return-value]

    NAG_TIMES = 6  # an "until I do it" reminder comes back at most this many times

    def add_nag(self, r: dict[str, Any], now: float) -> dict[str, Any] | None:
        """The next "did you do it?" of a reminder that just fired, `nag` minutes from now; None when it's enough."""
        if not r["nag"] or r["task"] or r["send_to"]:
            return None
        left = (r["nag_left"] if r["nag_of"] else self.NAG_TIMES) - 1
        if left < 0:
            return None
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO reminders (text, due_at, conversation_id, created_at, nag, nag_of, nag_left) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (r["text"], now + r["nag"] * 60, r["conversation_id"], now, r["nag"], r["nag_of"] or r["id"], left))
        return self.get_reminder(cur.lastrowid)

    def reminder_done(self, reminder_id: int) -> list[dict[str, Any]]:
        """The user did it (or dismissed it): this reminder and the rest of its "until I do it" chain stop.
        Returns every reminder that changed."""
        r = self.get_reminder(reminder_id)
        if not r:
            return []
        root = r["nag_of"] or r["id"]
        with self._lock, self._db:
            # what already went off: seen. Follow-ups still to come: cancelled. The reminder itself, if it's
            # still upcoming (a repeating one's next time), stays: "done" today isn't a cancel.
            rows = self._db.execute(
                "SELECT id, state FROM reminders WHERE ((id = ? OR nag_of = ?) AND state IN ('fired', 'draft_failed')) "
                "OR (nag_of = ? AND state = 'pending')", (root, root, root)).fetchall()
            for row in rows:
                self._db.execute("UPDATE reminders SET state = ? WHERE id = ?",
                                 ("cancelled" if row["state"] == "pending" else "seen", row["id"]))
        return [x for row in rows if (x := self.get_reminder(row["id"]))]

    def set_reminder_allowed(self, reminder_id: int, allowed: str) -> dict[str, Any] | None:
        """A task's standing approvals, changed by the user later (\"weather,web_search\")."""
        with self._lock, self._db:
            self._db.execute("UPDATE reminders SET allowed = ? WHERE id = ?", (allowed, reminder_id))
        return self.get_reminder(reminder_id)

    def edit_reminder(self, reminder_id: int, text: str, due_at: float) -> dict[str, Any] | None:
        """Update the pending occurrence in place so the series, permissions and recipient stay intact."""
        with self._lock, self._db:
            r = self.get_reminder(reminder_id)
            if not r or r["state"] != "pending" or r["alarm"]:
                return None
            if r["text"] == text and r["due_at"] == due_at:
                return r
            anchor = due_at if r["repeat"] and r["due_at"] != due_at else r["repeat_anchor"]
            self._db.execute(
                "UPDATE reminders SET text = ?, due_at = ?, repeat_anchor = ?, revision = revision + 1 WHERE id = ?",
                (text, due_at, anchor, reminder_id),
            )
            return self.get_reminder(reminder_id)

    def claim_due(self, reminder_id: int, now: float, next_due: float | None) -> tuple[dict, dict | None] | None:
        """Advance a due occurrence and persist its successor and queued work in one transaction."""
        with self._lock, self._db:
            r = self.get_reminder(reminder_id)
            if r is None or r["state"] != "pending" or r["due_at"] > now:
                return None
            state = "seen" if r["task"] else "preparing" if r["send_to"] and r["compose"] and not r["message"] else "fired"
            updated = self._db.execute("UPDATE reminders SET state = ?, fired_at = ? WHERE id = ? AND state = 'pending'",
                                       (state, now, reminder_id))
            if not updated.rowcount:
                return None
            successor = None
            if next_due is not None:
                cur = self._db.execute(
                    "INSERT INTO reminders (text, due_at, conversation_id, created_at, repeat, send_to, compose, alarm, "
                    "series, duration, task, allowed, revision, repeat_anchor, nag) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (r["text"], next_due, r["conversation_id"], now, r["repeat"], r["send_to"], r["compose"], r["alarm"],
                     r["series"] or r["id"], r["duration"], r["task"], r["allowed"], r["revision"], r["repeat_anchor"],
                     r["nag"]))
                successor = self.get_reminder(cur.lastrowid)
            if r["task"]:
                self._insert_task_run(r, "scheduled", now)
            return {**r, "state": state, "fired_at": now}, successor

    def complete_reminder_draft(self, reminder_id: int, message: str) -> dict | None:
        """Record a generated draft or an occurrence that needs the user's attention."""
        message = message.strip()
        state = "fired" if message else "draft_failed"
        with self._lock, self._db:
            cur = self._db.execute("UPDATE reminders SET message = ?, state = ?, fired_at = ? "
                                   "WHERE id = ? AND state = 'preparing'", (message, state, time.time(), reminder_id))
            return self.get_reminder(reminder_id) if cur.rowcount else None

    def _insert_task_run(self, r: dict, trigger: str, now: float) -> int:
        cur = self._db.execute("INSERT INTO task_runs (occurrence_id, series_id, trigger, queued_at) VALUES (?, ?, ?, ?)",
                               (r["id"], r["series"] or r["id"], trigger, now))
        return cur.lastrowid  # type: ignore[return-value]

    def queue_manual_task_run(self, reminder_id: int) -> int | None:
        with self._lock, self._db:
            r = self.get_reminder(reminder_id)
            if not r or r["state"] != "pending" or not r["task"]:
                return None
            current = self._db.execute("SELECT id FROM task_runs WHERE series_id = ? AND status IN ('queued', 'running') "
                                       "ORDER BY id LIMIT 1", (r["series"] or r["id"],)).fetchone()
            return current["id"] if current else self._insert_task_run(r, "manual", time.time())

    def next_task_run(self) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM task_runs WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
            return dict(row) if row else None

    def latest_task_runs(self) -> dict[int, dict]:
        with self._lock:
            rows = self._db.execute("SELECT r.*, m.content AS result FROM task_runs r "
                                    "LEFT JOIN messages m ON m.id = r.result_message_id "
                                    "WHERE r.id IN (SELECT MAX(id) FROM task_runs GROUP BY series_id)")
            return {row["series_id"]: dict(row) for row in rows}

    def recent_task_results(self, since: float) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT t.id, t.conversation_id, r.text AS title, COALESCE(NULLIF(m.content, ''), t.error) AS body, "
                "t.finished_at AS at FROM task_runs t JOIN reminders r ON r.id = t.occurrence_id "
                "LEFT JOIN messages m ON m.id = t.result_message_id AND m.conversation_id = t.conversation_id "
                "WHERE t.finished_at >= ? AND (m.id IS NOT NULL OR t.error IS NOT NULL) "
                "ORDER BY t.finished_at DESC LIMIT 40", (since,),
            ).fetchall()
            return [dict(row) for row in rows]

    def start_task_run(self, run_id: int, conversation_id: str) -> bool:
        with self._lock, self._db:
            return self._db.execute("UPDATE task_runs SET status = 'running', started_at = ?, conversation_id = ? "
                                    "WHERE id = ? AND status = 'queued'", (time.time(), conversation_id, run_id)).rowcount > 0

    def finish_task_run(self, run_id: int, status: str, error: str | None = None,
                        conversation_id: str | None = None, result_message_id: str | None = None) -> bool:
        with self._lock, self._db:
            return self._db.execute("UPDATE task_runs SET status = ?, finished_at = ?, error = ?, "
                                    "conversation_id = COALESCE(?, conversation_id), result_message_id = ? "
                                    "WHERE id = ? AND status IN ('queued', 'running')",
                                    (status, time.time(), error, conversation_id, result_message_id, run_id)).rowcount > 0

    def recover_interrupted_task_runs(self, error: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE task_runs SET status = 'failed', finished_at = ?, error = ? WHERE status = 'running'",
                             (time.time(), error))

    def task_run_permissions(self, r: dict) -> str:
        """A recurring task uses its current grants, including changes made while this run was queued."""
        with self._lock:
            latest = self._db.execute("SELECT allowed FROM reminders WHERE state = 'pending' AND (id = ? OR series = ?) "
                                      "ORDER BY id DESC LIMIT 1", (r["series_id"], r["series_id"])).fetchone()
            if latest:
                return latest["allowed"]
            original = self.get_reminder(r["occurrence_id"])
            return original["allowed"] if original and original["state"] != "cancelled" else ""

    # contacts

    def contacts(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM contacts ORDER BY name")]

    def add_contact(self, name: str, phone: str) -> dict[str, Any]:
        with self._lock, self._db:
            cur = self._db.execute("INSERT INTO contacts (name, phone, created_at) VALUES (?, ?, ?)",
                                   (name.strip(), phone, time.time()))
            return dict(self._db.execute("SELECT * FROM contacts WHERE id = ?", (cur.lastrowid,)).fetchone())

    def edit_contact(self, contact_id: int, name: str, phone: str) -> bool:
        with self._lock, self._db:
            return self._db.execute("UPDATE contacts SET name = ?, phone = ? WHERE id = ?",
                                    (name.strip(), phone, contact_id)).rowcount > 0

    def delete_contact(self, contact_id: int) -> bool:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM contacts WHERE id = ?", (contact_id,)).rowcount > 0

    def set_phone_calendar(self, calendar: str, events: list[dict]) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO phone_calendar VALUES (1, ?, ?, ?)",
                             (time.time(), calendar, json.dumps(events, ensure_ascii=False)))

    def clear_phone_calendar(self) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM phone_calendar")

    def phone_calendar(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM phone_calendar WHERE id = 1").fetchone()
        return {**dict(row), "events": json.loads(row["events"])} if row else None

    def set_reminder_message(self, reminder_id: int, message: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE reminders SET message = ? WHERE id = ?", (message, reminder_id))

    def recent_messages(self, send_to: str, compose: str, limit: int = 5) -> list[str]:
        """What Bina wrote for this routine lately, so today's message is a different one."""
        with self._lock:
            rows = self._db.execute("SELECT message FROM reminders WHERE send_to = ? AND compose = ? AND message != '' "
                                    "ORDER BY due_at DESC LIMIT ?", (send_to, compose, limit)).fetchall()
        return [r[0] for r in rows]

    def get_reminder(self, reminder_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
        return dict(row) if row else None

    def reminders(self, *states: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM reminders WHERE state IN ({','.join('?' * len(states))}) ORDER BY due_at",
                states).fetchall()
        return [dict(r) for r in rows]

    def next_reminder_due(self) -> float | None:
        with self._lock:
            row = self._db.execute("SELECT MIN(due_at) FROM reminders WHERE state = 'pending'").fetchone()
        return row[0]

    def set_reminder_state(self, reminder_id: int, state: str, *, only_from: tuple[str, ...] = ()) -> dict[str, Any] | None:
        """Move a reminder to `state` (optionally only if it's in one of `only_from`). Returns it, or None."""
        with self._lock, self._db:
            sql = "UPDATE reminders SET state = ?, fired_at = CASE WHEN ? = 'fired' THEN ? ELSE fired_at END WHERE id = ?"
            args: list[Any] = [state, state, time.time(), reminder_id]
            if only_from:
                sql += f" AND state IN ({','.join('?' * len(only_from))})"
                args += only_from
            cur = self._db.execute(sql, args)
            if cur.rowcount and state == "cancelled":
                r = self.get_reminder(reminder_id)
                if r and r["task"]:
                    self._db.execute("UPDATE task_runs SET status = 'cancelled', finished_at = ? "
                                     "WHERE series_id = ? AND status = 'queued'", (time.time(), r["series"] or r["id"]))
        return self.get_reminder(reminder_id) if cur.rowcount else None
