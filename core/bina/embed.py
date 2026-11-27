"""Search by meaning: phase 4's last part (21.11).

The word search (FTS5, and the word match on every message) finds "מזגן" only where "מזגן" is
written. Embeddings find "the air conditioner" and "it's hot in the living room" too: each memory and
each message becomes a vector, and the closest ones to a question come back.

- The model: bge-m3 (BAAI, MIT; Q8 from ggml-org, llama.cpp's own Hugging Face org, 635 MB), in its
  own llama-server on port 8083, on the CPU (-ngl 0): it never takes the GPU from the chat model.
  Chosen by a Hebrew test (21.11, made-up memories and questions): bge-m3 put the right one first
  10 times in 16, embeddinggemma-2 9 (with right and wrong scores bunched together), Qwen3-Embedding-0.6B
  4 (it reproduces its model card in English, so the setup was right: Hebrew is its weak spot).
- Downloaded only when the user taps the button in the control room (the tap is the approval),
  from Hugging Face, into the models folder next to the others. Without it nothing changes.
- Indexing runs in the background, a batch at a time, only when Bina is idle (no answer running, not
  game mode): the MoE chat model uses the CPU too.
- Vectors live in bina.db (`vectors`), next to what they index; nothing leaves the computer. Each
  carries the model that made it: after a model change the old ones are dropped and indexed again
  (two models' vectors can have the same size and still mean nothing to each other).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from bina.manager import tie_to_this_process
from bina.store import Store

NAME = "bge-m3"
FILE = "bge-m3-q8_0.gguf"
URL = f"https://huggingface.co/ggml-org/{NAME}-Q8_0-GGUF/resolve/main/{FILE}"
SIZE = 634_553_760  # bytes, and its SHA-256, from Hugging Face's file list on 21.11
SHA256 = "aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173"
PORT = 8083
MAX_CHARS = 1500  # of one text: a long message is cut, its start carries its meaning
# cosine floors, from the Hebrew test: at 0.58, 50% of the right pairs, 1% of the wrong ones and none of
# the unrelated questions ("tell me a joke" reached 0.55); at 0.50, 88% of the right ones and 11% of the wrong
MEMORY_MATCH = 0.58  # for adding memories to a message by themselves (strict: they ride along unasked)
SEARCH_MATCH = 0.50  # for search results the model asked for (they come after the word hits)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def to_blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def from_blob(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)


def normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(n == 0, 1, n)


class Embedder:
    """The embedding model's own llama-server: download, start, embed, stop."""

    def __init__(self, models_dir: Path, server_exe: Path, log_dir: Path,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.path = models_dir / NAME / FILE
        self.exe, self.log_dir, self.transport = server_exe, log_dir, transport
        self.proc: subprocess.Popen | None = None
        self.ready = False
        self.download = {"status": "idle", "done": 0, "total": SIZE, "error": ""}

    @property
    def present(self) -> bool:
        return self.path.is_file() and self.path.stat().st_size == SIZE

    def _client(self, timeout: float = 60) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, transport=self.transport)

    async def fetch(self) -> None:
        """Download the model (the user tapped the button), then start it. A .part file until it's whole."""
        if self.present or self.download["status"] == "running":
            return
        self.download.update(status="running", done=0, error="")
        part = self.path.with_suffix(".part")
        digest = hashlib.sha256()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            async with self._client(timeout=None) as client, client.stream("GET", URL, follow_redirects=True) as r:
                r.raise_for_status()
                with part.open("wb") as f:
                    async for chunk in r.aiter_bytes(1 << 20):
                        f.write(chunk)
                        digest.update(chunk)
                        self.download["done"] += len(chunk)
            if part.stat().st_size != SIZE:
                raise RuntimeError(f"got {part.stat().st_size} bytes, expected {SIZE}")
            if digest.hexdigest() != SHA256:  # the right size and still not the file it should be
                raise RuntimeError("the file's checksum doesn't match")
            part.replace(self.path)
            self.download["status"] = "done"
        except Exception as e:  # a network drop: the button can be tapped again
            self.download.update(status="failed", error=str(e)[:200])
            with contextlib.suppress(OSError):
                part.unlink()
            return
        await self.start()

    async def _serving(self) -> str | None:
        """The model file a llama-server on the port is serving (once it's up), or None."""
        try:
            async with self._client(timeout=2) as client:
                if (await client.get(f"http://127.0.0.1:{PORT}/health")).status_code != 200:
                    return None
                models = (await client.get(f"http://127.0.0.1:{PORT}/v1/models")).json()["data"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        return Path(str(models[0]["id"])).name if models else ""

    async def start(self) -> None:
        if not self.present or self.ready:
            return
        served = await self._serving()
        if served is not None and served != FILE:
            return  # the port holds another model (one left from before a change): never mix its vectors in
        if served is None:  # one serving this model already (left from a core that crashed) is reused as it is
            self.log_dir.mkdir(parents=True, exist_ok=True)
            log = (self.log_dir / "llama-embed.log").open("w", encoding="utf-8")
            self.proc = subprocess.Popen(
                [str(self.exe), "-m", str(self.path), "--embedding", "--pooling", "cls", "--host", "127.0.0.1",
                 "--port", str(PORT), "-ngl", "0", "-c", "8192", "-ub", "8192", "-t", "4", "--no-webui"],
                stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                # the CUDA build opens a context and offloads big batches to the GPU even at -ngl 0 (seen next to
                # a training run, 21.11): hidden from it, the GPU stays the chat model's
                env={**os.environ, "CUDA_VISIBLE_DEVICES": "-1"})
            log.close()
            tie_to_this_process(self.proc)  # killed with the core, like the chat models
            for _ in range(90):
                if self.proc.poll() is not None:
                    return  # it ended (a bad file, the port taken): search stays by words
                if await self._serving() == FILE:
                    break
                await asyncio.sleep(1)
            else:
                return
        self.ready = True

    def stop(self) -> None:
        self.ready = False
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(5)
        self.proc = None

    async def embed(self, texts: list[str]) -> np.ndarray:
        """Unit vectors, one row per text (bge-m3 takes questions and what they search as they are)."""
        inputs = [t[:MAX_CHARS] for t in texts]
        async with self._client() as client:
            r = await client.post(f"http://127.0.0.1:{PORT}/v1/embeddings", json={"input": inputs})
        r.raise_for_status()
        rows = sorted(r.json()["data"], key=lambda d: d["index"])
        return normalize(np.array([d["embedding"] for d in rows], dtype=np.float32))


class Semantic:
    """Vectors for memories and messages: index them, and search them by meaning."""

    def __init__(self, store: Store, embedder: Embedder) -> None:
        self.store, self.embedder = store, embedder
        store.keep_vectors_of(NAME)  # another model's vectors: dropped, and indexed again

    @property
    def ready(self) -> bool:
        return self.embedder.ready

    async def index_some(self, batch: int = 24) -> int:
        """Embed a batch of what has no vector yet (memories first). Returns how many."""
        if not self.ready:
            return 0
        todo = self.store.unindexed("memory", batch) or self.store.unindexed("message", batch)
        if not todo:
            return 0
        kind = todo[0][0]
        vectors = await self.embedder.embed([text for _, _, text in todo])
        self.store.set_vectors(kind, [(ref, to_blob(v)) for (_, ref, _), v in zip(todo, vectors, strict=True)],
                               NAME)
        return len(todo)

    async def search(self, kind: str, query: str, k: int = 8, floor: float = SEARCH_MATCH) -> list[tuple[str, float]]:
        """The `k` closest (ref, score) of a kind, best first, above `floor`. Empty when not ready."""
        if not self.ready or not query.strip():
            return []
        rows = self.store.vectors(kind)
        if not rows:
            return []
        q = (await self.embedder.embed([query]))[0]
        scores = np.stack([from_blob(b) for _, b in rows]) @ q
        best = np.argsort(-scores)[:k]
        return [(rows[i][0], float(scores[i])) for i in best if scores[i] >= floor]

    def state(self) -> dict[str, Any]:
        return {"present": self.embedder.present, "ready": self.ready, "model": NAME, "size": SIZE,
                "download": dict(self.embedder.download), "indexed": self.store.vector_counts(),
                "checked": time.time()}
