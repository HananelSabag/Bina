"""Files sent to Bina from a device land in the inbox: a visible folder on this computer
(bina.toml `[tools] inbox`, by default Documents/Bina), one subfolder per month.

The name comes from the phone, so it's untrusted: path parts, characters Windows forbids, reserved
device names (CON, NUL...) and leading dots are stripped, and an existing file is never replaced.
"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

MAX_UPLOAD = 200 * 1024 * 1024  # a long phone video is bigger; that's for later
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


class TooLarge(Exception):
    pass


def safe_name(name: str) -> str:
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip().strip(". ")
    if not name:
        return "file"
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.upper() in RESERVED:
        stem = "_" + stem
    if len(stem) > 100:
        stem = stem[:100].rstrip()
    return f"{stem}.{ext[:20]}" if ext else stem


def unique_path(folder: Path, name: str) -> Path:
    path = folder / name
    stem, suffix = path.stem, path.suffix
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path


async def save(inbox: Path, name: str, chunks: AsyncIterator[bytes]) -> tuple[Path, int]:
    """Write an upload into this month's folder. Returns (path, size); nothing is left behind if
    it fails or is too large."""
    folder = inbox / time.strftime("%Y-%m")
    folder.mkdir(parents=True, exist_ok=True)
    path = unique_path(folder, safe_name(name))
    size = 0
    try:
        with path.open("xb") as f:
            async for chunk in chunks:
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise TooLarge
                f.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, size


class DownloadKeys:
    """Single-use, short-lived keys for download links. A download opens in the phone's own browser
    (that's what saves it to the phone), which can't send the device token, so the link carries a
    key instead: it works once, for 5 minutes, for one file."""

    TTL_S = 300

    def __init__(self) -> None:
        self.keys: dict[str, tuple[str, float]] = {}

    def issue(self, file_id: str) -> str:
        now = time.time()
        self.keys = {k: v for k, v in self.keys.items() if v[1] > now}
        key = secrets.token_urlsafe(24)
        self.keys[key] = (file_id, now + self.TTL_S)
        return key

    def take(self, file_id: str, key: str) -> bool:
        entry = self.keys.pop(key, None)
        return bool(entry and entry[0] == file_id and entry[1] > time.time())
