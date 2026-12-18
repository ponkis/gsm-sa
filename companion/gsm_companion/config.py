"""Companion settings from ``companion/config.toml`` (falls back to config.example.toml)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class CompanionConfig:
    bot_url: str = ""
    bot_token: str = ""
    game_port: int = 42169
    tts_engine: str = "xtts"
    tts_device: str = "cuda"
    tts_residency: str = "offload"
    tts_cpu_threads: int = 4
    low_priority: bool = True
    fallback_to_sapi: bool = True
    calls_dir: Path = ROOT / "calls"
    max_seconds: float = 30.0
    source: Path | None = None


def _calls_dir(value: str) -> Path:
    """Relative paths are relative to the companion folder."""
    p = Path(os.path.expandvars(value))
    return p if p.is_absolute() else ROOT / p


def load_config(path: Path | None = None) -> CompanionConfig:
    if path is not None and not path.is_file():
        raise FileNotFoundError(f"config file not found: {path}")
    candidates = [path] if path else [ROOT / "config.toml", ROOT / "config.example.toml"]
    for p in candidates:
        if p and p.is_file():
            data = tomllib.loads(p.read_text(encoding="utf-8"))
            bot, game, tts, calls = (data.get(k, {}) for k in ("bot", "game", "tts", "calls"))
            return CompanionConfig(
                bot_url=str(bot.get("url", "")),
                bot_token=str(bot.get("token", "")),
                game_port=int(game.get("port", 42169)),
                tts_engine=str(tts.get("engine", "xtts")),
                tts_device=str(tts.get("device", "cuda")),
                tts_residency=str(tts.get("residency", "offload")),
                tts_cpu_threads=int(tts.get("cpu_threads", 4)),
                low_priority=bool(tts.get("low_priority", True)),
                fallback_to_sapi=bool(tts.get("fallback_to_sapi", True)),
                calls_dir=_calls_dir(str(calls.get("dir", "calls"))),
                max_seconds=float(calls.get("max_seconds", 30)),
                source=p,
            )
    return CompanionConfig()
