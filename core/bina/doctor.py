"""`bina doctor`: is everything working? One look at the whole system, from the outside.

Checks the core and its startup task, the model and the GPU, game mode, Tailscale, the paired
devices, the data (conversations, memory, reminders, the call log, the inbox) and the logs. It only
reads: nothing is started, stopped or changed. It needs no device token (it reads the database and
the files directly, and asks the model servers for /health), so it works even when the API doesn't.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from bina import browser, config, models

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class Report:
    def __init__(self) -> None:
        self.fails = 0

    def line(self, state: str, what: str, detail: str = "") -> None:
        if state == "FAIL":
            self.fails += 1
        print(f"  {state:<4}  {what:<22} {detail}")

    def section(self, title: str) -> None:
        print(f"\n{title}")


def _get(url: str, timeout: float = 3) -> dict | None:
    try:
        return json.loads(urllib.request.urlopen(url, timeout=timeout).read())
    except (OSError, ValueError):
        return None


def _run(cmd: list[str], timeout: float = 10) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def ago(ts: float | None) -> str:
    if not ts:
        return "never"
    s = time.time() - ts
    return f"{s:.0f}s ago" if s < 120 else f"{s / 60:.0f} min ago" if s < 7200 else f"{s / 3600:.1f} h ago" if s < 172800 else f"{s / 86400:.0f} days ago"


def network_of(ip: str | None) -> str:
    if not ip:
        return "?"
    if ip.startswith("127."):
        return "this computer"
    if ip.startswith("100."):
        return "Tailscale"
    return "home Wi-Fi"


def run() -> int:
    registry = models.load()
    settings = config.load(registry)
    r = Report()

    r.section("core")
    health = _get(f"http://127.0.0.1:{settings.port}/api/health")
    r.line("ok" if health else "FAIL", "core", f"http://127.0.0.1:{settings.port}" if health else "not answering")
    if sys.platform == "win32":
        task = _run(["schtasks", "/query", "/tn", "Bina", "/fo", "csv", "/nh"]).strip().split(",")
        state = task[-1].strip('"') if len(task) >= 3 else ""
        r.line("ok" if state == "Running" else "warn", "startup task", state or "not installed (scripts\\bina-service.ps1 install)")

    r.section("model")
    game = settings.data_dir / "game_mode"
    if game.exists():
        r.line("warn", "game mode", f"on since {game.read_text(encoding='utf-8').strip()}: no model, GPU free")
    loaded = [m.name for m in registry.models.values() if (_get(f"{m.root_url}/health") or {}).get("status") == "ok"]
    if loaded:
        r.line("ok", "loaded", ", ".join(loaded))
    elif not game.exists():
        r.line("warn", "loaded", "no model (it loads on the next message)")
    vram = _run(["nvidia-smi", "--query-gpu=memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"])
    if vram:
        used, total, temp = [x.strip() for x in vram.splitlines()[0].split(",")]
        r.line("ok" if int(used) < int(total) - 300 else "warn", "GPU", f"{used}/{total} MiB, {temp}°C")

    r.section("network")
    ts_exe = Path("C:/Program Files/Tailscale/tailscale.exe")
    if ts_exe.exists():
        try:
            st = json.loads(_run([str(ts_exe), "status", "--json"]) or "{}")
        except ValueError:
            st = {}
        me = st.get("Self", {})
        peers = [p for p in (st.get("Peer") or {}).values() if p.get("Online")]
        r.line("ok" if me.get("Online") else "warn", "Tailscale",
               f"{me.get('HostName', '?')} online, {len(peers)} other device(s) online" if me else "not signed in")
    else:
        r.line("warn", "Tailscale", "not installed (only the home Wi-Fi reaches Bina)")

    r.section("devices and data")
    if not settings.db_path.exists():
        r.line("FAIL", "database", f"missing: {settings.db_path}")
        return 1
    db = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True)
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    for name, ip, seen in db.execute("SELECT name, last_ip, last_seen FROM devices ORDER BY last_seen DESC"):
        r.line("ok", "device", f"{name}: {ago(seen)}, via {network_of(ip)}")
    r.line("ok", "conversations", f"{one('SELECT COUNT(*) FROM conversations')}, "
                                  f"{one('SELECT COUNT(*) FROM messages')} messages, last {ago(one('SELECT MAX(created_at) FROM messages'))}")
    about = config.about_user(settings.data_dir)
    r.line("ok" if about else "warn", "about you", f"{len(about)} characters" if about else "empty: Settings → about you")
    r.line("ok", "memory bank", f"{one('SELECT COUNT(*) FROM memories')} memories, {one('SELECT COUNT(*) FROM notes')} notes")
    pending, unseen = one("SELECT COUNT(*) FROM reminders WHERE state='pending'"), one("SELECT COUNT(*) FROM reminders WHERE state='fired'")
    late = one("SELECT COUNT(*) FROM reminders WHERE state='pending' AND due_at < ?", time.time() - 120)
    # past due while the core is down is normal: the clock fires missed ones when it starts
    late_state = ("FAIL" if health else "warn") if late else "ok"
    late_note = (f", {late} late: the clock isn't firing" if health else f", {late} due: they fire when the core starts") if late else ""
    r.line(late_state, "reminders", f"{pending} upcoming, {unseen} went off unseen{late_note}")
    db.close()
    own = browser.available()
    r.line("ok" if own else "warn", "web search", f"Bing in Bina's own clean browser ({own})" if own
           else "Wikipedia only: no Chrome or Edge for Bina's browser")
    calls = settings.log_dir / "calls" / f"{time.strftime('%Y-%m')}.jsonl"
    r.line("ok" if calls.exists() or not settings.log_calls else "warn", "call log",
           f"{sum(1 for _ in calls.open(encoding='utf-8'))} calls this month" if calls.exists() else "nothing this month yet")
    if settings.inbox:
        files = [p for p in settings.inbox.rglob("*") if p.is_file()]
        r.line("ok", "inbox", f"{len(files)} files, {sum(p.stat().st_size for p in files) / 2**20:.1f} MB in {settings.inbox}")
    free = shutil.disk_usage(settings.data_dir).free / 2**30
    r.line("ok" if free > 5 else "warn", "disk", f"{free:.0f} GB free where the data is")

    r.section("logs")
    core_log = settings.log_dir / "core.log"
    if core_log.exists():
        tail = core_log.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]
        starts = [i for i, line in enumerate(tail) if "starting the core" in line]
        since = tail[starts[-1]:] if starts else tail
        errors = sum("Traceback" in line for line in since)
        r.line("ok" if not errors else "warn", "core.log", f"{errors} tracebacks since the last start ({len(starts)} starts in the tail)")
    sec = settings.log_dir / "security.log"
    if sec.exists():
        recent = sec.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
        bad = sum(any(w in line for w in ("bad token", "refused", "locked out", "bad or")) for line in recent)
        r.line("ok" if bad < 5 else "warn", "security.log", f"{bad} refused attempts in the last {len(recent)} lines")

    print(f"\n{'all good' if not r.fails else f'{r.fails} problem(s)'}")
    return 1 if r.fails else 0
