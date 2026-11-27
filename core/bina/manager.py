"""Model manager: owns the one llama-server process that fits on the GPU.

Clients never start or stop models themselves; they ask the manager, which enforces "one model at
a time", waits for it to be healthy, warms it up, and implements game mode (unload and stay
unloaded until asked). Every state change is pushed to a callback so all clients see it.
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from bina import models

LOAD_DEADLINE_S = 300


def tie_to_this_process(proc: subprocess.Popen) -> None:
    """Windows: put the child in a job that is killed when the core exits, even if the core is
    killed hard (Task Manager, a crash). Without it llama-server would be orphaned holding the GPU.
    """
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", BasicLimits), ("Io", IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    global _JOB
    if _JOB is None:
        job = k32.CreateJobObjectW(None, None)
        info = ExtendedLimits()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # 9 = ExtendedLimitInformation
        _JOB = job  # never closed: the handle closes when this process ends, and that kills the job
    handle = k32.OpenProcess(0x0101, False, proc.pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
    if handle:
        k32.AssignProcessToJobObject(_JOB, handle)
        k32.CloseHandle(handle)


_JOB = None


class GameModeOn(RuntimeError):
    """Chat was requested while game mode keeps the GPU free."""


class CardBusy(RuntimeError):
    """Another process holds the GPU (gpuwatch.py): Bina doesn't load on top of it. The text says who."""


class ModelFailed(RuntimeError):
    """llama-server didn't come up."""


@dataclass
class ModelStatus:
    state: str = "off"  # off | loading | ready | error
    profile: str | None = None
    detail: str | None = None
    game_mode: bool = False
    since: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class ModelManager:
    def __init__(self, registry: models.Registry, log_dir: Path, system_prompt: str,
                 on_status: Callable[[ModelStatus], Awaitable[None]] | None = None) -> None:
        self.registry = registry
        self.log_dir = log_dir
        self.system_prompt = system_prompt  # the server updates it when the user edits "about me"
        self.lean_prompt = system_prompt  # the short one, for a profile with prompt = "lean"
        self.tools: list[dict] | None = None  # the same tool list chat sends, so the warm-up caches it too
        self.on_status = on_status
        self.status = ModelStatus(since=time.time())
        self._proc: subprocess.Popen | None = None
        self._log = None
        self._lock = asyncio.Lock()
        self._watch: asyncio.Task | None = None
        # set by the server (gpuwatch.py): who else holds the card right now, in words, or None
        self.card_check: Callable[[], str | None] | None = None

    # public API

    async def ensure(self, profile: str) -> models.ModelProfile:
        """Make `profile` the loaded model (swapping if needed) and return it once it's ready."""
        m = self.registry.get(profile)
        async with self._lock:
            # checked under the lock: a load that was queued behind "game mode on" must not start
            if self.status.game_mode:
                raise GameModeOn("game mode is on: the GPU is free for games. Turn it off to chat.")
            if self.status.profile == profile and self.status.state == "ready" and self._alive():
                return m
            # nothing of Bina's on the card yet, and someone else holds it: don't load on top (21.11: a
            # training run and the model together filled the 6 GB, and both crawled)
            if not self._alive() and self.card_check and (busy := self.card_check()):
                await self._set("off", None, busy)
                raise CardBusy(busy)
            # announce the swap before stopping the old model (that takes a moment too), so
            # clients show "loading" from the first instant instead of a stale "ready"
            await self._set("loading", m.name, None)
            await self._stop(announce=False)
            await self._start(m)
        return m

    async def set_game_mode(self, on: bool, resume_profile: str | None = None, detail: str = "game mode") -> None:
        if on:
            # a load in progress holds the lock until the model is ready, and with something else on the GPU
            # (a training run, 21.11) that took minutes while both crawled: cut it short instead of waiting
            self.status.game_mode = True
            if self.status.state == "loading" and self._alive() and self._proc is not None:
                self._proc.terminate()
        async with self._lock:
            self.status.game_mode = on
            if on:
                await self._stop()
                await self._set("off", None, detail)
                return
            await self._set("off", None, None)
        if resume_profile:
            await self.ensure(resume_profile)

    @property
    def loaded(self) -> str | None:
        """The profile on the GPU right now (ready or loading), or None."""
        return self.status.profile if self.status.state in ("ready", "loading") else None

    async def shutdown(self) -> None:
        async with self._lock:
            await self._stop()

    # internals

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    async def _set(self, state: str, profile: str | None, detail: str | None) -> None:
        self.status.state, self.status.profile, self.status.detail = state, profile, detail
        self.status.since = time.time()
        if self.on_status:
            await self.on_status(self.status)

    async def _start(self, m: models.ModelProfile) -> None:
        async with httpx.AsyncClient(timeout=2) as client:
            with contextlib.suppress(httpx.HTTPError):
                await client.get(f"{m.root_url}/health")
                await self._set("error", m.name, f"port {m.port} is already in use (a llama-server started by hand?)")
                raise ModelFailed(self.status.detail)

        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._log = (self.log_dir / f"llama-{m.name}.log").open("wb")
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        self._proc = subprocess.Popen(self.registry.server_command(m.name), stdout=self._log,
                                      stderr=subprocess.STDOUT, creationflags=flags)
        tie_to_this_process(self._proc)
        try:
            await self._wait_healthy(m)
            await self._warm_up(m)
        except Exception as e:
            await self._stop()
            if self.status.game_mode:  # game mode stopped the load: not an error, set_game_mode reports "off"
                raise GameModeOn("game mode is on: the load was stopped") from e
            await self._set("error", m.name, str(e))
            raise ModelFailed(str(e)) from e
        await self._set("ready", m.name, None)
        self._watch = asyncio.create_task(self._watch_process(m.name))

    async def _wait_healthy(self, m: models.ModelProfile) -> None:
        deadline = time.monotonic() + LOAD_DEADLINE_S
        async with httpx.AsyncClient(timeout=2) as client:
            while time.monotonic() < deadline:
                if not self._alive():
                    raise ModelFailed(f"llama-server exited while loading (see {self.log_dir})")
                with contextlib.suppress(httpx.HTTPError):
                    r = await client.get(f"{m.root_url}/health")
                    if r.status_code == 200:
                        return
                await asyncio.sleep(0.4)
        raise ModelFailed(f"llama-server not ready after {LOAD_DEADLINE_S}s")

    async def _warm_up(self, m: models.ModelProfile) -> None:
        """One token with the real system prompt: pages the weights in and fills the prefix cache."""
        system = self.lean_prompt if m.prompt == "lean" else self.system_prompt
        body = {"messages": [{"role": "system", "content": system},
                             {"role": "user", "content": "hi"}],
                "max_tokens": 1, "chat_template_kwargs": {"enable_thinking": False},
                **({"tools": self.tools} if self.tools else {})}
        async with httpx.AsyncClient(timeout=120) as client:
            (await client.post(f"{m.base_url}/chat/completions", json=body)).raise_for_status()

    async def _watch_process(self, profile: str) -> None:
        proc = self._proc
        while proc is not None and proc.poll() is None:
            await asyncio.sleep(1)
        if proc is self._proc and self.status.state == "ready":  # died on its own, not stopped by us
            self._proc = None
            await self._set("error", profile, f"llama-server exited (code {proc.returncode}); it reloads on the next message")

    async def _stop(self, announce: bool = True) -> None:
        if self._watch:
            self._watch.cancel()
            self._watch = None
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                await asyncio.to_thread(proc.wait, 20)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait)
        if self._log:
            self._log.close()
            self._log = None
        if announce and self.status.state in ("ready", "loading"):
            await self._set("off", None, None)
