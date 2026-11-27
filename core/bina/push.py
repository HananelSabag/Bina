"""Push to the phone: Firebase Cloud Messaging (FCM HTTP v1), for when Bina's app isn't open.

20.11: answers that took a while were missed with the app in the background (and the app froze:
fixed in ui/src/api.ts). The app now tells the core whether it's on screen (`presence`); when no
device has Bina in front, a finished answer or an approval request goes to the phone as a push.
A tap opens the conversation.

Set up once, by the user (a Firebase project of their own; nothing of it is in the repo):
- `ui/android/app/google-services.json`: the Android app's Firebase config (gitignored), built into the APK;
- `<data>/firebase.json`: the project's service-account key, which signs the requests below.
Without the key push is off and nothing else changes. Only the token, a title and the first line of
an answer go to Google, and only for this; the rest stays on the computer.
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
NEEDED = ("project_id", "client_email", "private_key", "token_uri")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Push:
    def __init__(self, key_path: Path, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.key_path = key_path
        self.transport = transport  # tests: a fake Google
        self._access: tuple[str, float] = ("", 0.0)

    def account(self) -> dict[str, Any] | None:
        try:
            a = json.loads(self.key_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return a if isinstance(a, dict) and all(a.get(k) for k in NEEDED) else None

    @property
    def enabled(self) -> bool:
        return self.account() is not None

    @staticmethod
    def assertion(a: dict[str, Any], now: int | None = None) -> str:
        """A JWT signed with the service account's key (RS256): what Google trades for an access token."""
        now = int(time.time()) if now is None else now
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        body = _b64(json.dumps({"iss": a["client_email"], "scope": SCOPE, "aud": a["token_uri"],
                                "iat": now, "exp": now + 3600}).encode())
        key = serialization.load_pem_private_key(a["private_key"].encode(), password=None)
        signature = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())  # type: ignore[union-attr,call-arg]
        return f"{head}.{body}.{_b64(signature)}"

    async def _token(self, client: httpx.AsyncClient, a: dict[str, Any]) -> str:
        token, until = self._access
        if token and time.time() < until - 120:
            return token
        r = await client.post(a["token_uri"], data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                    "assertion": self.assertion(a)})
        r.raise_for_status()
        d = r.json()
        self._access = (d["access_token"], time.time() + int(d.get("expires_in", 3600)))
        return self._access[0]

    async def send(self, token: str, title: str, body: str, *, channel: str, tag: str = "",
                   data: dict[str, str] | None = None) -> str:
        """One notification to one phone. Returns "sent", "gone" (that token is dead: forget it) or "failed"."""
        a = self.account()
        if not a:
            return "failed"
        note: dict[str, Any] = {"channel_id": channel, **({"tag": tag} if tag else {})}
        message = {"message": {"token": token, "notification": {"title": title[:80], "body": body[:240]},
                               "data": data or {}, "android": {"priority": "high", "notification": note}}}
        async with httpx.AsyncClient(timeout=15, transport=self.transport) as client:
            try:
                access = await self._token(client, a)
                r = await client.post(f"https://fcm.googleapis.com/v1/projects/{a['project_id']}/messages:send",
                                      headers={"Authorization": f"Bearer {access}"}, json=message)
            except (httpx.HTTPError, KeyError, ValueError):
                return "failed"
        if r.status_code == 200:
            return "sent"
        if r.status_code == 404 or "UNREGISTERED" in r.text:
            return "gone"
        return "failed"


def first_line(text: str, n: int = 140) -> str:
    """The start of an answer, for a notification: Markdown marks off, one line."""
    line = next((x.strip() for x in text.splitlines() if x.strip()), "")
    line = line.lstrip("#>*-• ").replace("**", "").replace("`", "")
    return line if len(line) <= n else line[: n - 1].rstrip() + "…"
