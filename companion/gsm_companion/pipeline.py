"""Turns a call offer (text + voice) into a phone-filtered WAV and timed subtitles.

All heavy work runs in a single worker thread so the asyncio links stay responsive.
Voices without reference clips (or a failing engine) fall back to Windows' built-in voices
when ``fallback_to_sapi`` is on, so the whole chain can be tested before voices are ready.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from .audio_fx import phone_filter, write_wav
from .config import CompanionConfig
from .lang import resolve_lang
from .subtitles import make_subtitles
from .voices import Voice, load_voices

log = logging.getLogger("gsm.tts")

OUT_SAMPLE_RATE = 22050


@dataclass
class RenderedCall:
    wav_path: Path
    subs: list[dict]
    duration_ms: int
    lang: str
    engine: str
    seconds: float


class Synthesizer:
    def __init__(self, cfg: CompanionConfig) -> None:
        self.cfg = cfg
        self.voices: dict[str, Voice] = load_voices()
        self.engine = None
        self.engine_error: str | None = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
        if cfg.low_priority:
            _lower_process_priority()
        cfg.calls_dir.mkdir(parents=True, exist_ok=True)

    # -- voices -------------------------------------------------------------------------
    def usable_voices(self) -> list[Voice]:
        """Voices callers may pick: ready ones, plus all of them while the SAPI fallback is on."""
        if self.cfg.tts_engine == "sapi" or self.cfg.fallback_to_sapi:
            return list(self.voices.values())
        return [v for v in self.voices.values() if v.ready and self.engine is not None]

    def voice_list(self) -> list[dict]:
        return [{"id": v.id, "name": v.display_name, "cloned": v.ready and self.engine is not None}
                for v in self.usable_voices()]

    # -- engine -------------------------------------------------------------------------
    async def load(self) -> None:
        if self.cfg.tts_engine == "sapi":
            log.info("TTS engine: Windows voices only (sapi)")
            return
        if not any(v.ready for v in self.voices.values()):
            log.warning("no voice has reference clips yet; using Windows voices until you add some")
            return
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self._pool, self._load_engine)
        except Exception as e:  # noqa: BLE001 - any engine failure should fall back, not crash
            self.engine, self.engine_error = None, str(e)
            log.exception("TTS engine %s failed to load", self.cfg.tts_engine)

    def _load_engine(self) -> None:
        from .tts.base import get_engine

        t = time.perf_counter()
        kwargs = {"device": self.cfg.tts_device}
        if self.cfg.tts_engine == "xtts":
            kwargs.update(residency=self.cfg.tts_residency, cpu_threads=self.cfg.tts_cpu_threads)
        engine = get_engine(self.cfg.tts_engine, **kwargs)
        engine.load()
        self.engine = engine
        log.info("TTS engine %s loaded in %.1f s", self.cfg.tts_engine, time.perf_counter() - t)

    # -- rendering ----------------------------------------------------------------------
    async def render(self, text: str, voice_id: str, lang: str | None) -> RenderedCall:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, self._render, text, voice_id, lang)

    def _render(self, text: str, voice_id: str, lang_req: str | None) -> RenderedCall:
        t = time.perf_counter()
        voice = self.voices.get(voice_id)
        lang = resolve_lang(lang_req, text)
        audio: np.ndarray | None = None
        sr = 0
        engine_name = "sapi"
        if voice and voice.ready and self.engine is not None:
            try:
                audio, sr = self.engine.synthesize(text, lang, voice)
                engine_name = self.engine.name
            except Exception:  # noqa: BLE001
                log.exception("TTS failed for voice %s", voice_id)
                audio = None
        if audio is None:
            if self.cfg.tts_engine != "sapi" and not self.cfg.fallback_to_sapi:
                raise RuntimeError(f"voice {voice_id!r} not available")
            audio, sr = _sapi_synthesize(text, lang)

        audio, sr = phone_filter(audio, sr, out_sr=OUT_SAMPLE_RATE)
        max_frames = int(self.cfg.max_seconds * sr)
        if len(audio) > max_frames:
            fade = min(int(0.3 * sr), max_frames)
            audio = audio[:max_frames].copy()
            audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        duration_ms = int(len(audio) * 1000 / sr)
        path = write_wav(self.cfg.calls_dir / f"{uuid.uuid4().hex}.wav", audio, sr)
        subs = make_subtitles(text, duration_ms)
        seconds = time.perf_counter() - t
        log.info("rendered %s/%s (%s) %.1f s audio in %.1f s", voice_id, lang, engine_name, duration_ms / 1000, seconds)
        return RenderedCall(Path(path), subs, duration_ms, lang, engine_name, seconds)


def _lower_process_priority() -> None:
    """Below-normal CPU priority so rendering never steals time from the game's main thread."""
    try:
        import psutil

        p = psutil.Process()
        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if hasattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS") else 10)
        log.info("companion process priority lowered (below normal)")
    except Exception as e:  # noqa: BLE001
        log.warning("could not lower process priority: %s", e)


_SAPI_SCRIPT = r"""
param([string]$TextFile, [string]$Out, [string]$Culture)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $Culture } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
$s.SetOutputToWaveFile($Out)
$s.Speak([IO.File]::ReadAllText($TextFile, [Text.Encoding]::UTF8))
$s.Dispose()
"""


def _sapi_synthesize(text: str, lang: str) -> tuple[np.ndarray, int]:
    """Windows built-in TTS (no cloning). Used for testing and as a fallback."""
    with tempfile.TemporaryDirectory(prefix="gsm-sapi-") as tmp:
        tmpdir = Path(tmp)
        script, text_file, out = tmpdir / "say.ps1", tmpdir / "text.txt", tmpdir / "out.wav"
        script.write_text(_SAPI_SCRIPT, encoding="utf-8")
        text_file.write_text(text, encoding="utf-8")
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
             "-TextFile", str(text_file), "-Out", str(out), "-Culture", lang],
            check=True, capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        audio, sr = sf.read(out, dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sr
