"""Core settings: bina.toml at the repo root, plus the model registry from models/models.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from bina import models

SETTINGS_PATH = models.REPO_ROOT / "bina.toml"
UI_DIST = models.REPO_ROOT / "ui" / "dist"
DEFAULT_FILE_ROOTS = ("~/Documents", "~/Desktop", "~/Downloads")
DEFAULT_INBOX = "~/Documents/Bina"


def resolve_roots(roots: tuple[str, ...] | list[str]) -> tuple[Path, ...]:
    """Folders the file tools may look in: `~` expanded, links resolved, missing ones skipped."""
    out: list[Path] = []
    for r in roots:
        p = Path(r).expanduser()
        if p.is_dir() and (real := p.resolve()) not in out:
            out.append(real)
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    port: int
    data_dir: Path
    default_profile: str
    autoload: bool
    file_roots: tuple[Path, ...] = ()
    inbox: Path | None = None  # where files sent from a device are saved (also a file root)
    log_calls: bool = True  # every model call to <data>/logs/calls (decision 6)
    # suggestions for the memory bank after a conversation goes quiet (memory_review.py); on in
    # bina.toml unless `memory_review = false`, off for a Settings built by hand (tests)
    memory_review: bool = False
    # devices on the home network (192.168.x) may connect; off: only this computer and Tailscale
    home_network: bool = True
    # the live view's sound (26.11): part of a device's name ("Arctis", "High Definition"); empty = Windows' default
    live_mic: str = ""
    live_speaker: str = ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "bina.db"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"


def load(registry: models.Registry, path: Path = SETTINGS_PATH) -> Settings:
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    core, tools = cfg["core"], cfg.get("tools", {})
    registry.get(core["default_profile"])  # fail early on a typo
    # not created here: reading the settings (tests, `bina doctor`) mustn't write into Documents;
    # the first upload creates it (inbox.save)
    inbox = Path(tools.get("inbox", DEFAULT_INBOX)).expanduser().resolve()
    roots = resolve_roots(tools.get("file_roots", DEFAULT_FILE_ROOTS))
    return Settings(
        port=core["port"],
        data_dir=registry.ai_home / core["data_dir"],
        default_profile=core["default_profile"],
        autoload=core.get("autoload", True),
        log_calls=core.get("log_calls", True),
        memory_review=core.get("memory_review", True),
        home_network=core.get("home_network", True),
        # the inbox is always searchable, even when the roots don't include it (or it doesn't exist yet)
        file_roots=roots if any(inbox.is_relative_to(r) for r in roots) else (*roots, inbox),
        inbox=inbox,
        live_mic=cfg.get("camera", {}).get("live_mic", ""),
        live_speaker=cfg.get("camera", {}).get("live_speaker", ""),
    )


PROFILE_TEMPLATE = """\
# About me — Bina reads this file and follows it. Edit it in the app (Settings, "about you"), or
# here and restart the core. Lines starting with # are ignored. Keep it short: it's part of every request.
#
# Examples:
# My name is ...
# Address me in Hebrew as male / female / plural.
# I'm a full-stack developer. I prefer short, practical answers.
"""


def about_user(data_dir: Path) -> str:
    """The user's own notes from <data_dir>/profile.md (personal, so outside the repo)."""
    path = data_dir / "profile.md"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(PROFILE_TEMPLATE, encoding="utf-8")
        return ""
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#")).strip()


def load_secrets(data_dir: Path) -> dict:
    """Keys the user pasted in the app (e.g. a search API key): <data_dir>/secrets.json, never in the repo."""
    import json

    try:
        return json.loads((data_dir / "secrets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_secret(data_dir: Path, name: str, value: str) -> None:
    import json

    secrets = load_secrets(data_dir)
    if value:
        secrets[name] = value
    else:
        secrets.pop(name, None)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "secrets.json").write_text(json.dumps(secrets, indent=1), encoding="utf-8")


PROFILE_LIMIT = 4000  # characters; it rides along with every request


def save_about_user(data_dir: Path, text: str) -> str:
    """Write the user's notes back to profile.md (the explanation header stays on top)."""
    text = text.strip()[:PROFILE_LIMIT]
    header = "\n".join(line for line in PROFILE_TEMPLATE.splitlines() if line.startswith("#"))
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "profile.md").write_text(f"{header}\n\n{text}\n", encoding="utf-8")
    return text
