"""Smart game mode (21.11): who holds the GPU, and what Bina does about it.

The user's rules (21.11), after a training run and Bina's model choked the 6 GB card together:
1. Bina never loads onto a card someone else holds: another process with 1.5 GB or more of the GPU's own
   memory. She says who, and loads by herself once the card has been free for a minute.
2. A game from the list (Rocket League to start; the control room edits it) opens: Bina leaves the GPU by
   herself (game mode, marked automatic), with a notification on the computer. A minute after the game
   closes she comes back. A game mode the user turned on by hand stays until he turns it off, and if he
   turns game mode off while a game runs, the game doesn't turn it on again until it closes.
3. Anything else heavy while Bina is loaded: only a notification on the computer. Never an automatic unload.

How it knows (measured 21.11): Windows' per-process counter "GPU Process Memory / Dedicated Usage", read
through pdh.dll every few seconds (not PowerShell, which would cost frames in a game). dwm's number on that
counter isn't real (5,000 MB, more than the whole card), so the compositor is left out, and so are Bina's
own processes (her model servers and browser are the core's children). Games are known by process name,
not by how much GPU they use, so a little GPU use by something never triggers anything.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

HEAVY_MB = 1500  # another process holding this much of the card's own memory "has the card"
SUSTAIN_S = 30  # ...for this long before a warning: a short spike isn't a heavy app
FREE_S = 60  # the card free (and the game closed) this long before Bina comes back
POLL_S = 5
DEFAULT_GAMES = ["RocketLeague"]
IGNORED = {"dwm", "idle", "system"}  # the compositor's counter isn't real memory (see above)


@dataclass
class Holder:
    pid: int
    name: str
    mb: int


@dataclass
class Snapshot:
    holders: list[Holder]  # processes other than Bina's that hold HEAVY_MB or more
    games: list[str]  # listed games that are running, by name
    bina_mb: int = 0  # what Bina's own processes hold (for the warning's text)


def label(h: Holder) -> str:
    gb = f"{h.mb / 1024:.1f}GB"
    return f"{h.name} ({gb})"


def busy_text(holders: list[Holder]) -> str:
    """The reason Bina gives for not loading, in the app."""
    return "הכרטיס תפוס: " + ", ".join(label(h) for h in holders) + ". בינה תיטען לבד כשהוא יתפנה"


# --- the decisions (pure, tested) ---------------------------------------------------------------------


@dataclass
class Policy:
    """Turns snapshots into actions. Knows nothing about Windows or the server."""

    auto_game: str | None = None  # game mode was turned on automatically, for this game
    want_load: bool = False  # a load was refused because the card was busy: load when it frees
    held_by_user: str | None = None  # the user turned game mode off while this game ran: leave it be
    _game_seen: dict[str, int] = field(default_factory=dict)  # consecutive samples each game was seen in
    _free_since: float | None = None
    _heavy_since: dict[int, float] = field(default_factory=dict)
    _warned: set[int] = field(default_factory=set)

    def decide(self, snap: Snapshot, now: float, game_mode: bool, loaded: bool) -> list[tuple]:
        actions: list[tuple] = []
        for g in list(self._game_seen):
            if g not in snap.games:
                del self._game_seen[g]
        for g in snap.games:
            self._game_seen[g] = self._game_seen.get(g, 0) + 1
        if self.held_by_user and self.held_by_user not in snap.games:
            self.held_by_user = None  # that game closed: the next one counts again

        # rule 2: a listed game, seen twice in a row (about 10 s), takes the card
        if not game_mode:
            game = next((g for g in snap.games if self._game_seen.get(g, 0) >= 2 and g != self.held_by_user), None)
            if game:
                self.auto_game = game
                actions.append(("game_on", game))
                self._free_since = None
                return actions

        free = not snap.holders and not snap.games
        if free:
            self._free_since = self._free_since or now
        else:
            self._free_since = None
        free_long = self._free_since is not None and now - self._free_since >= FREE_S

        # rule 2, the way back: only a game mode Bina turned on herself, a minute after the game closed
        if game_mode and self.auto_game and free_long:
            actions.append(("game_off", self.auto_game))
            self.auto_game = None
            self.want_load = False  # game_off loads the model itself
            return actions

        # rule 1, the way back: a load was refused for a busy card, which has now been free a minute
        if not game_mode and self.want_load and free_long:
            self.want_load = False
            actions.append(("load",))

        # rule 3: something heavy (not a listed game) while Bina is on the card: tell, once per process
        pids = {h.pid for h in snap.holders}
        for pid in list(self._heavy_since):
            if pid not in pids:
                del self._heavy_since[pid]
                self._warned.discard(pid)
        if loaded and not game_mode:
            for h in snap.holders:
                since = self._heavy_since.setdefault(h.pid, now)
                if now - since >= SUSTAIN_S and h.pid not in self._warned:
                    self._warned.add(h.pid)
                    actions.append(("warn", h, snap.bina_mb))
        return actions

    def user_turned_off(self, games_running: list[str]) -> None:
        """The user turned game mode off by hand: a game still running doesn't turn it back on."""
        self.auto_game = None
        self.held_by_user = games_running[0] if games_running else None


# --- reading Windows -------------------------------------------------------------------------------


class _Counter:
    """\\GPU Process Memory(*)\\Dedicated Usage through pdh.dll: {pid: bytes}, the largest per process."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self.wt = wintypes
        self.pdh = ctypes.WinDLL("pdh")
        self.query = wintypes.HANDLE()
        self.counter = wintypes.HANDLE()
        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) != 0:
            raise OSError("PdhOpenQuery failed")
        path = "\\GPU Process Memory(*)\\Dedicated Usage"
        if self.pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(self.counter)) != 0:
            raise OSError("no GPU memory counter on this Windows")

        class Value(ctypes.Structure):
            _fields_ = [("CStatus", wintypes.DWORD), ("largeValue", ctypes.c_longlong)]

        class Item(ctypes.Structure):
            _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", Value)]

        self.Item = Item

    def read(self) -> dict[int, int]:
        wt = self.wt
        if self.pdh.PdhCollectQueryData(self.query) != 0:
            return {}
        size, count = wt.DWORD(0), wt.DWORD(0)
        fmt = 0x00000400  # PDH_FMT_LARGE
        self.pdh.PdhGetFormattedCounterArrayW(self.counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return {}
        buf = (ctypes.c_byte * size.value)()
        if self.pdh.PdhGetFormattedCounterArrayW(self.counter, fmt, ctypes.byref(size), ctypes.byref(count), buf) != 0:
            return {}
        items = ctypes.cast(buf, ctypes.POINTER(self.Item))
        out: dict[int, int] = {}
        for i in range(count.value):
            m = re.match(r"pid_(\d+)_", items[i].szName or "")
            if m:
                pid = int(m.group(1))
                out[pid] = max(out.get(pid, 0), int(items[i].FmtValue.largeValue))
        return out


def processes() -> dict[int, tuple[str, int]]:
    """{pid: (exe name without .exe, parent pid)} from a Toolhelp snapshot (cheap: no process opened)."""
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    out: dict[int, tuple[str, int]] = {}
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (re.sub(r"\.exe$", "", e.szExeFile, flags=re.I), e.th32ParentProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


class Sampler:
    """One look at the card: who holds it, which listed games run. Bina's own processes are the core's
    children (and their children); the training script names itself in <data>/gpu_busy.json."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.counter: _Counter | None = None
        self._lock = threading.Lock()  # the watch loop's thread and a load's check can ask at the same moment
        if sys.platform == "win32":
            try:
                self.counter = _Counter()
            except OSError:
                self.counter = None

    def named(self) -> dict[int, str]:
        """Processes that said what they are (the training run), if still alive."""
        try:
            raw = json.loads((self.data_dir / "gpu_busy.json").read_text(encoding="utf-8"))
            return {int(raw["pid"]): str(raw["what"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def sample(self, games: list[str]) -> Snapshot:
        if self.counter is None:
            return Snapshot([], [])
        with self._lock:
            mem = self.counter.read()
        procs = processes()
        mine = {os.getpid()}
        grew = True
        while grew:  # the core's children, and theirs (llama-server, Bina's browser and its helpers)
            new = {pid for pid, (_, parent) in procs.items() if parent in mine} - mine
            grew = bool(new)
            mine |= new
        names = self.named()
        holders, bina = [], 0
        for pid, b in mem.items():
            mb = b // 2**20
            if pid in mine:
                bina += mb
                continue
            name = procs.get(pid, (f"pid {pid}", 0))[0]
            if mb >= HEAVY_MB and name.lower() not in IGNORED:
                holders.append(Holder(pid, names.get(pid, name), mb))
        wanted = {g.lower() for g in games}
        running = sorted({n for n, _ in procs.values() if n.lower() in wanted})
        return Snapshot(sorted(holders, key=lambda h: -h.mb), running, bina)

    def occupants(self) -> list[dict]:
        """Everything on the card above 100 MB, for the control room."""
        if self.counter is None:
            return []
        with self._lock:
            mem = self.counter.read()
        procs, names = processes(), self.named()
        out = []
        for pid, b in mem.items():
            mb = b // 2**20
            name = procs.get(pid, (f"pid {pid}", 0))[0]
            if mb >= 100 and name.lower() not in IGNORED:
                parent = procs.get(pid, ("", 0))[1]
                out.append({"pid": pid, "name": names.get(pid, name), "mb": mb,
                            "bina": pid == os.getpid() or parent == os.getpid()})
        return sorted(out, key=lambda x: -x["mb"])


def mark_busy(data_dir: Path, what: str) -> Path:
    """For a long GPU job of Bina's own (the training run): say what it is, so the app can say it too."""
    path = data_dir / "gpu_busy.json"
    path.write_text(json.dumps({"pid": os.getpid(), "what": what, "since": time.time()}, ensure_ascii=False),
                    encoding="utf-8")
    return path
