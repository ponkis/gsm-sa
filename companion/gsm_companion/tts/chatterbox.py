"""Chatterbox Multilingual backend (bake-off alternative to XTTS).

``chatterbox-tts`` pins torch 2.6, numpy<2 and its own transformers, which clash with coqui-tts.
It therefore lives in a separate venv (``.venv-chatterbox``). Run the bench from there:
``.venv-chatterbox\\Scripts\\python bench.py --engine chatterbox``.

Chatterbox takes one reference file, so the voice's clips are joined (up to ~12 s) into
``voices/<id>/chatterbox_ref.wav``. The prepared conditionals are cached per voice.
"""
from __future__ import annotations

import copy
import logging
import time
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..voices import Voice

log = logging.getLogger(__name__)
REF_FILE = "chatterbox_ref.wav"


class ChatterboxEngine:
    name = "chatterbox"

    def __init__(self, device: str | None = None, exaggeration: float = 0.5, cfg_weight: float = 0.5,
                 temperature: float = 0.8):
        self.device = device
        self.exaggeration = exaggeration
        self.cfg_weight = cfg_weight
        self.temperature = temperature
        self.model = None
        self.sample_rate = 24000
        self._conds: dict[str, tuple[str, object]] = {}

    def load(self) -> None:
        if self.model is not None:
            return
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        if self.device is None:
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        t0 = time.perf_counter()
        self.model = ChatterboxMultilingualTTS.from_pretrained(device=self.device)
        self.sample_rate = int(self.model.sr)
        log.info("Chatterbox loaded on %s in %.1f s", self.device, time.perf_counter() - t0)

    def unload(self) -> None:
        self.model = None
        self._conds.clear()
        try:
            import torch

            torch.cuda.empty_cache()
        except Exception:  # pragma: no cover
            pass

    def _joined_ref(self, voice: "Voice", max_s: float = 12.0) -> str:
        import soundfile as sf
        from scipy.signal import resample_poly

        out = voice.folder / REF_FILE
        parts, total, sr_out = [], 0.0, 24000
        for p in voice.existing_refs:
            x, sr = sf.read(str(p), dtype="float32", always_2d=False)
            if x.ndim > 1:
                x = x.mean(axis=1)
            if sr != sr_out:
                from math import gcd

                g = gcd(sr, sr_out)
                x = resample_poly(x, sr_out // g, sr // g).astype(np.float32)
            parts += [x, np.zeros(int(0.25 * sr_out), np.float32)]
            total += len(x) / sr_out
            if total >= max_s:
                break
        if not parts:
            raise FileNotFoundError(f"voice {voice.id!r} has no reference clips")
        sf.write(str(out), np.concatenate(parts), sr_out, subtype="PCM_16")
        return str(out)

    def synthesize(self, text: str, lang: str, voice: "Voice") -> tuple[np.ndarray, int]:
        import torch

        if self.model is None:
            self.load()
        fp = voice.refs_fingerprint()
        cached = self._conds.get(voice.id)
        if cached and cached[0] == fp:
            self.model.conds = cached[1]
        else:
            self.model.prepare_conditionals(self._joined_ref(voice), exaggeration=self.exaggeration)
            self._conds[voice.id] = (fp, copy.copy(self.model.conds))
        with torch.inference_mode():
            wav = self.model.generate(text, language_id=lang, exaggeration=self.exaggeration,
                                      cfg_weight=self.cfg_weight, temperature=self.temperature)
        return wav.squeeze().detach().cpu().numpy().astype(np.float32), self.sample_rate
