"""Who may talk to Bina, and how often.

- **Devices.** Every device gets its own random token at pairing time. Only a SHA-256 of it is
  stored, so a copy of the database can't be used to log in. Revoking one device leaves the
  others alone.
- **Pairing codes.** A new device is paired with a one-time code that expires after 10 minutes.
  The QR on the screen carries that code, never a token: a photo of it is useless afterwards.
- **Rate limits.** Failed logins and pairing attempts are counted per IP address; too many and
  the address is locked out for a while. Requests, chat messages and open sockets are capped too.
- **Network guard.** Even with `--lan`, only loopback, Tailscale's range and (unless bina.toml says
  `home_network = false`) private home addresses may connect. If the router ever forwards the
  port, the internet is still refused.
- **Audit log.** Pairings, revocations, failures and lockouts go to logs/security.log.
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

PAIRING_TTL_S = 10 * 60
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: readable if typed by hand
CODE_LENGTH = 10  # 32^10 ≈ 10^15 codes, valid for 10 minutes, with lockouts: not guessable

TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def new_pairing_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def allowed_network(host: str | None, home_network: bool = True) -> bool:
    """Loopback and Tailscale, and private (home) ranges unless `home_network` is off. The internet
    is always refused. 20.11: with the phone on Tailscale, the user asked that nothing else on the
    home Wi-Fi can even see Bina (bina.toml `home_network = false`)."""
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host == "testclient"  # starlette's TestClient
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    tailscale = ip.version == 4 and ip in TAILSCALE
    return ip.is_loopback or tailscale or (home_network and ip.is_private)


def is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


class SlidingWindow:
    """At most `limit` events per `window_s` seconds for each key."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window_s = limit, window_s
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, now: float | None = None) -> bool:
        """Record one event; False if it goes over the limit (the event is still counted)."""
        now = time.monotonic() if now is None else now
        q = self._events[key]
        while q and q[0] <= now - self.window_s:
            q.popleft()
        q.append(now)
        return len(q) <= self.limit

    def count(self, key: str, now: float | None = None) -> int:
        now = time.monotonic() if now is None else now
        q = self._events.get(key)
        if not q:
            return 0
        while q and q[0] <= now - self.window_s:
            q.popleft()
        return len(q)


class Guard:
    """Rate limits and lockouts for one running core. In memory: a restart clears them."""

    def __init__(self, log_dir: Path | None = None) -> None:
        self.failures = SlidingWindow(limit=8, window_s=10 * 60)  # bad tokens / codes per IP
        self.requests = SlidingWindow(limit=300, window_s=60)  # HTTP requests per IP
        self.messages = SlidingWindow(limit=20, window_s=60)  # chat.send per device
        self.max_sockets_per_device = 6
        self.max_pending_sockets_per_ip = 4  # sockets that haven't said hello yet
        self.pending: dict[str, int] = defaultdict(int)
        self.log = logging.getLogger("bina.security")
        if log_dir is not None and not self.log.handlers:
            log_dir.mkdir(parents=True, exist_ok=True)
            handler = logging.FileHandler(log_dir / "security.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            self.log.addHandler(handler)
            self.log.setLevel(logging.INFO)

    def locked_out(self, ip: str) -> bool:
        # Never lock out the laptop itself: a stale browser tab there must not lock the owner out of
        # their own computer, and tokens (256 bits) can't be guessed anyway. Lockouts are for the LAN.
        if is_loopback(ip):
            return False
        return self.failures.count(ip) >= self.failures.limit

    def failed(self, ip: str, what: str) -> None:
        if not self.failures.hit(ip):
            self.event(f"LOCKOUT {ip} after repeated failures ({what})")
        else:
            self.event(f"auth failure from {ip}: {what}")

    def event(self, text: str) -> None:
        self.log.info(text)
