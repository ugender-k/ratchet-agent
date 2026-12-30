"""Model config: ratchet.toml (cwd) -> ~/.ratchet/ratchet.toml -> bundled default.toml; env RATCHET_MODEL overrides."""
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelConfig:
    model: str
    api_base: str | None = None
    temperature: float = 0.0
    max_tokens: int = 4096
    num_ctx: int | None = None  # Ollama only: its default (4096 on small machines) silently truncates prompts


def read_config(path: str | Path = "ratchet.toml") -> dict:
    for p in (Path(path), Path.home() / ".ratchet" / "ratchet.toml", Path(__file__).with_name("default.toml")):
        if p.exists():
            return tomllib.loads(p.read_text())
    return {}


def load_model_config(path: str | Path = "ratchet.toml", env: Mapping[str, str] | None = None) -> ModelConfig:
    env = os.environ if env is None else env
    data = read_config(path)
    profiles = data.get("models", {})
    choice = env.get("RATCHET_MODEL") or data.get("default") or "local"
    cfg = dict(profiles[choice]) if choice in profiles else {"model": choice}  # profile name, else raw litellm string
    if env.get("RATCHET_API_BASE"):
        cfg["api_base"] = env["RATCHET_API_BASE"]
    return ModelConfig(**cfg)
