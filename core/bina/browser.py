"""Bina's own browser (21.11): a clean Chrome, or Edge, run headless, like a guest window.

What it's for: pages that show nothing until their JavaScript runs (app-like sites, news links that
redirect by script). fetch_page tries a plain request first and opens the browser only for those.
Not for search engines: DuckDuckGo shows it a CAPTCHA, and Bing answers it with junk results and then
a challenge (tested 21.11). Getting past those means hiding from bot detection, which Bina doesn't do.

What keeps it clean and safe:
- A new empty profile for every page, deleted after: no logins, no cookies, nothing of the user's.
  Never the user's own Chrome: a page that hides instructions must not find his accounts open.
- Every request it makes goes through a small proxy here that lets through only the public
  internet. The home network (the router, the TVs), the computer itself (Bina's API, the model
  servers) and link-local addresses get a 403, for every page, script, frame and redirect. The
  proxy connects to the address it checked, so a DNS answer that changes in between can't slip by.
  WebRTC is kept off UDP outside the proxy, and QUIC is off.
- Downloads land inside the throwaway profile; notifications, location, camera and microphone are
  blocked; no extensions, no sync, no background calls to the browser's own services.
- One page at a time per call, killed after a deadline, and tied to the core's job.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import shutil
import socket
import subprocess
import tempfile
import threading
from pathlib import Path

from bina.manager import tie_to_this_process

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_DOM = 5_000_000
CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]


class BrowserError(RuntimeError):
    pass


def find() -> Path | None:
    return next((p for p in CANDIDATES if p.is_file()), None)


def public_ips(host: str, port: int) -> list[str]:
    """The host's addresses if every one of them is on the public internet; else BrowserError."""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        addrs = [str(ip)]
    except ValueError:
        try:
            addrs = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)))
        except (socket.gaierror, UnicodeError):
            raise BrowserError(f"{host} doesn't exist") from None
    if not addrs or not all(ipaddress.ip_address(a).is_global for a in addrs):
        raise BrowserError(f"{host} is inside the home network or this computer")
    return addrs


class GuardProxy:
    """An HTTP proxy on 127.0.0.1 that only connects to public addresses (CONNECT for https, plain for http).

    It runs in a thread of its own with a selector event loop: away from the core's loop, and away from
    the Windows proactor loop, which logs a traceback for every connection a browser resets."""

    def __init__(self) -> None:
        self.port = 0
        self.refused: list[str] = []
        self._loop = asyncio.SelectorEventLoop()
        self._thread = threading.Thread(target=self._serve, name="bina-browser-guard", daemon=True)
        self._ready = threading.Event()

    def _serve(self) -> None:
        loop = self._loop
        asyncio.set_event_loop(loop)
        server = loop.run_until_complete(asyncio.start_server(self._client, "127.0.0.1", 0))
        self.port = server.sockets[0].getsockname()[1]
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            server.close()
            for task in asyncio.all_tasks(loop):
                task.cancel()
            with contextlib.suppress(Exception):
                loop.run_until_complete(asyncio.gather(*asyncio.all_tasks(loop), return_exceptions=True))
            loop.close()

    def __enter__(self) -> GuardProxy:
        self._thread.start()
        if not self._ready.wait(5):
            raise BrowserError("the browser's guard didn't start")
        return self

    def __exit__(self, *exc: object) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
            line, _, rest = head.partition(b"\r\n")
            method, target, version = line.decode("latin-1").split(" ", 2)
            if method.upper() == "CONNECT":
                host, _, port = target.rpartition(":")
                port_n, first = int(port), b""
            else:  # http://host[:port]/path -> origin-form for the server
                if not target.startswith("http://"):
                    raise BrowserError("not a proxy request")
                hostport, _, path = target[7:].partition("/")
                host, _, port = hostport.rpartition(":") if ":" in hostport.rsplit("]", 1)[-1] else (hostport, "", "")
                port_n = int(port) if port else 80
                # one request per connection: a kept-alive one could carry the next request (for another
                # host) to this server. Only that server ever gets it, so it's tidiness, not safety.
                keep = [h for h in rest.decode("latin-1").split("\r\n") if h and h.split(":", 1)[0].strip().lower()
                        not in ("connection", "proxy-connection", "keep-alive")]
                first = "\r\n".join([f"{method} /{path} {version}", *keep, "Connection: close", "", ""]).encode("latin-1")
            try:
                addrs = await asyncio.to_thread(public_ips, host, port_n)
            except BrowserError:
                self.refused.append(host)
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(addrs[0], port_n), 15)
            if method.upper() == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
            else:
                up_w.write(first)
                await up_w.drain()
            await asyncio.gather(_pipe(reader, up_w), _pipe(up_r, writer))
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            with contextlib.suppress(Exception):
                writer.close()


async def _pipe(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    try:
        while chunk := await src.read(65536):
            dst.write(chunk)
            await dst.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        with contextlib.suppress(Exception):
            dst.close()


def _profile() -> Path:
    """A throwaway profile: downloads stay inside it, and nothing may ask for the camera, mic or location."""
    root = Path(tempfile.mkdtemp(prefix="bina-browser-"))
    (root / "Default").mkdir()
    prefs = {
        "download": {"default_directory": str(root / "downloads"), "prompt_for_download": False},
        "profile": {"default_content_setting_values": {
            "notifications": 2, "geolocation": 2, "media_stream_camera": 2, "media_stream_mic": 2,
            "automatic_downloads": 2, "popups": 2}},
        "credentials_enable_service": False,
        "autofill": {"enabled": False},
    }
    (root / "Default" / "Preferences").write_text(json.dumps(prefs), encoding="utf-8")
    return root


def _run(args: list[str], deadline: float) -> bytes:
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=NO_WINDOW)
    tie_to_this_process(proc)
    try:
        out, _ = proc.communicate(timeout=deadline)
        return out[:MAX_DOM]
    except subprocess.TimeoutExpired:
        raise BrowserError("the page took too long") from None
    finally:
        if proc.poll() is None:  # the browser's own helpers go with it
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=NO_WINDOW, check=False)


async def render(url: str, wait_ms: int = 8000, deadline: float = 40) -> tuple[str, list[str]]:
    """The page's HTML after its scripts ran for `wait_ms` (browser time), and the hosts the guard refused."""
    exe = find()
    if exe is None:
        raise BrowserError("there's no Chrome or Edge on this computer")
    profile = _profile()
    try:
        with GuardProxy() as guard:
            args = [str(exe), "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                    "--disable-extensions", "--disable-sync", "--disable-background-networking",
                    "--disable-component-update", "--disable-default-apps", "--disable-quic", "--mute-audio",
                    f"--proxy-server=http://127.0.0.1:{guard.port}", "--proxy-bypass-list=<-loopback>",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    f"--user-data-dir={profile}", f"--virtual-time-budget={wait_ms}", "--dump-dom", url]
            out = await asyncio.to_thread(_run, args, deadline)
            return out.decode("utf-8", errors="replace"), sorted(set(guard.refused))
    finally:
        for _ in range(10):  # the helpers can hold files for a moment after the main process ends
            shutil.rmtree(profile, ignore_errors=True)
            if not profile.exists():
                break
            await asyncio.sleep(0.3)


def available() -> str:
    """"Chrome", "Edge", or "" when neither is installed."""
    exe = find()
    return {"chrome": "Chrome", "msedge": "Edge"}.get(exe.stem, exe.stem) if exe else ""
