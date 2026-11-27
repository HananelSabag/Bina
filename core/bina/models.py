"""Model registry: reads models/models.toml and knows how to launch llama-server.

This is the seed of the core's model manager. Phase 1 adds start/stop,
health checks and game mode on top of it.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "models" / "models.toml"
EXE_SUFFIX = ".exe" if os.name == "nt" else ""
HOST = "127.0.0.1"  # llama-server only ever listens on loopback; the core is what clients talk to


class UnknownProfile(KeyError):
    """Raised for a model profile name that isn't in models.toml."""


@dataclass(frozen=True)
class ModelProfile:
    name: str
    path: Path
    port: int
    ctx: int
    gpu_layers: int | None = None
    n_cpu_moe: int | None = None
    extra_args: tuple[str, ...] = ()
    # the model's "eyes" (vision encoder + projector, a separate GGUF): with it the model reads
    # images as tokens. Missing file = a text-only model, the same as before vision existed.
    mmproj: Path | None = None
    image_max_tokens: int = 1024
    # a LoRA adapter on top of the weights (stage 5: fast trained on smart's work). It lives in the data
    # folder, never the repo: it learned from the user's conversations.
    lora: Path | None = None
    # "lean": the short system prompt (chat.LEAN_PROMPT) for a small model that gets lost in the long one
    prompt: str = "full"
    # the model's own sampling settings instead of Qwen's (chat.SAMPLING), as (name, value) pairs
    sampling: tuple[tuple[str, float], ...] = ()
    # the name the app shows ("Pearl"); the profile name when empty
    nickname: str = ""
    # always think before answering, whatever the app's switch says (a small model that needs it for tools)
    think: bool = False

    @property
    def vision(self) -> bool:
        return self.mmproj is not None and self.mmproj.exists()

    @property
    def base_url(self) -> str:
        """OpenAI-compatible endpoint that llama-server exposes for this profile."""
        return f"http://{HOST}:{self.port}/v1"

    @property
    def root_url(self) -> str:
        """llama-server's own endpoints (/health, /apply-template, /tokenize) live here."""
        return f"http://{HOST}:{self.port}"

    def placement_args(self) -> list[str]:
        """Flags that decide where the weights live (GPU vs CPU)."""
        args: list[str] = []
        if self.gpu_layers is not None:
            args += ["-ngl", str(self.gpu_layers)]
        if self.n_cpu_moe is not None:
            args += ["--n-cpu-moe", str(self.n_cpu_moe)]
        return args

    def vision_args(self) -> list[str]:
        """The projector, and a cap on tokens per image: the server shrinks a bigger image to fit,
        so a 2560px screenshot costs about the same as a phone photo (~1K of the 32K context)."""
        if not self.vision:
            return ["--no-mmproj"]  # never let -hf style auto-download pull one in behind our back
        return ["--mmproj", str(self.mmproj), "--image-max-tokens", str(self.image_max_tokens)]

    def lora_args(self) -> list[str]:
        return ["--lora", str(self.lora)] if self.lora else []


@dataclass(frozen=True)
class Registry:
    ai_home: Path
    llama_cpp: Path
    models: dict[str, ModelProfile]

    def tool(self, name: str) -> Path:
        """Path to a llama.cpp executable, e.g. tool("llama-server")."""
        return self.llama_cpp / f"{name}{EXE_SUFFIX}"

    def get(self, name: str) -> ModelProfile:
        try:
            return self.models[name]
        except KeyError:
            known = ", ".join(self.models)
            raise UnknownProfile(f"unknown model profile {name!r} (known: {known})") from None

    def server_command(self, name: str, *extra: str) -> list[str]:
        m = self.get(name)
        cmd = [
            str(self.tool("llama-server")),
            "-m", str(m.path),
            "--host", HOST,
            "--port", str(m.port),
            "-c", str(m.ctx),
        ]
        return cmd + m.placement_args() + m.vision_args() + m.lora_args() + list(m.extra_args) + list(extra)


def load(config_path: Path = CONFIG_PATH) -> Registry:
    with config_path.open("rb") as f:
        cfg = tomllib.load(f)
    ai_home = Path(os.environ.get("BINA_AI_HOME") or cfg["paths"]["ai_home"])  # empty counts as unset
    models = {
        name: ModelProfile(
            name=name,
            path=ai_home / m["file"],
            port=m["port"],
            ctx=m["ctx"],
            gpu_layers=m.get("gpu_layers"),
            n_cpu_moe=m.get("n_cpu_moe"),
            extra_args=tuple(m.get("extra_args", ())),
            mmproj=ai_home / m["mmproj"] if m.get("mmproj") else None,
            image_max_tokens=m.get("image_max_tokens", 1024),
            lora=ai_home / m["lora"] if m.get("lora") else None,
            prompt=m.get("prompt", "full"),
            sampling=tuple((k, float(v)) for k, v in m.get("sampling", {}).items()),
            nickname=m.get("nickname", ""),
            think=bool(m.get("think", False)),
        )
        for name, m in cfg["models"].items()
    }
    return Registry(ai_home=ai_home, llama_cpp=ai_home / cfg["paths"]["llama_cpp"], models=models)
