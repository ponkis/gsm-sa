"""TTS engine interface shared by all backends."""
from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

import numpy as np

if TYPE_CHECKING:
    from ..voices import Voice


@runtime_checkable
class TtsEngine(Protocol):
    """A voice-cloning TTS backend.

    ``load()`` is called once (it may download weights and move the model to the GPU).
    ``synthesize()`` returns mono float32 audio in [-1, 1] and its sample rate.
    ``lang`` is an ISO 639-1 code ("en" or "es").
    """

    name: str

    def load(self) -> None: ...

    def synthesize(self, text: str, lang: str, voice: "Voice") -> tuple[np.ndarray, int]: ...

    def unload(self) -> None: ...


def get_engine(name: str, **kwargs) -> TtsEngine:
    """Create an engine by name without importing every backend up front."""
    name = name.lower()
    if name == "xtts":
        from .xtts import XttsEngine

        return XttsEngine(**kwargs)
    if name == "chatterbox":
        from .chatterbox import ChatterboxEngine

        return ChatterboxEngine(**kwargs)
    raise ValueError(f"unknown TTS engine {name!r} (known: xtts, chatterbox)")
