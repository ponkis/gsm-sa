"""Voice pack loading: ``voices/<id>/voice.toml`` + reference clips.

voice.toml::

    display_name  = "Big Smoke"          # shown in Discord
    subtitle_name = "Big Smoke"          # prefix of the in-game subtitles ("Big Smoke: ...")
    refs = ["ref_01.wav", "ref_02.wav"]  # 10-20 s of clean speech in total, paths relative to the folder
    # optional
    language = "en"                      # language of the reference clips
    temperature = 0.7                    # per-voice TTS tweaks (engine specific, ignored if unknown)
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"


@dataclass(frozen=True)
class Voice:
    id: str
    display_name: str
    subtitle_name: str
    refs: tuple[Path, ...]
    folder: Path
    language: str = "en"
    options: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def ready(self) -> bool:
        """True when at least one reference clip exists on disk."""
        return any(p.is_file() for p in self.refs)

    @property
    def existing_refs(self) -> list[Path]:
        return [p for p in self.refs if p.is_file()]

    def refs_fingerprint(self) -> str:
        """Changes whenever a reference clip is added, removed or edited (used for latent caching)."""
        parts = []
        for p in self.existing_refs:
            st = p.stat()
            parts.append(f"{p.name}:{st.st_size}:{int(st.st_mtime)}")
        return "|".join(parts)


_KNOWN = {"display_name", "subtitle_name", "refs", "language"}


def load_voice(folder: Path) -> Voice:
    folder = Path(folder)
    data = tomllib.loads((folder / "voice.toml").read_text(encoding="utf-8"))
    vid = folder.name
    display = str(data.get("display_name", vid))
    refs = tuple((folder / r).resolve() for r in data.get("refs", []))
    return Voice(
        id=vid,
        display_name=display,
        subtitle_name=str(data.get("subtitle_name", display)),
        refs=refs,
        folder=folder.resolve(),
        language=str(data.get("language", "en")),
        options={k: v for k, v in data.items() if k not in _KNOWN},
    )


def load_voices(root: Path = DEFAULT_VOICES_DIR, only_ready: bool = False) -> dict[str, Voice]:
    voices: dict[str, Voice] = {}
    for folder in sorted(Path(root).iterdir()):
        if folder.is_dir() and (folder / "voice.toml").is_file():
            v = load_voice(folder)
            if v.ready or not only_ready:
                voices[v.id] = v
    return voices
