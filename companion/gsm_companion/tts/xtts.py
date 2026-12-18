"""XTTS-v2 backend (maintained ``coqui-tts`` fork).

Speaker conditioning latents are computed once per voice and cached in memory and on disk
(``voices/<id>/xtts_latents.pt``), keyed by a fingerprint of the reference clips, so only the
first call for a voice pays the conditioning cost.

GPU residency (the GPU is a 4 GB card shared with the game):
  "offload" (default)  weights live in system RAM and move to the GPU only while a call renders
                       (~0.9 s up, ~0.6 s back on a GTX 1050 Ti), so the game keeps its VRAM between calls.
  "gpu"                weights stay on the GPU (fastest, but holds ~1.8-3.5 GB of VRAM all the time).
  "cpu"                never touches the GPU (RTF ~3.4 on an i7-8700: ~20 s for a short line).
If the GPU runs out of memory mid-render, that call is redone on the CPU.

The XTTS-v2 weights are under the Coqui Public Model License (non-commercial).
Coqui handles acceptance when it downloads the model.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..voices import Voice

log = logging.getLogger(__name__)

MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"
LATENTS_FILE = "xtts_latents.pt"
RESIDENCIES = ("offload", "gpu", "cpu")


class XttsEngine:
    name = "xtts"

    def __init__(self, device: str | None = None, temperature: float = 0.7, speed: float = 1.0,
                 disk_cache: bool = True, residency: str = "offload", cpu_threads: int = 4):
        self.temperature = temperature
        self.speed = speed
        self.disk_cache = disk_cache
        self.cpu_threads = max(1, int(cpu_threads))
        residency = (residency or "offload").lower()
        if residency not in RESIDENCIES:
            raise ValueError(f"tts residency must be one of {RESIDENCIES}, got {residency!r}")
        if device == "cpu":
            residency = "cpu"
        self.residency = residency
        self.model = None
        self.sample_rate = 24000
        self._cuda = False
        self._lock = threading.Lock()
        # voice id -> (fingerprint, gpt_latent, speaker_embedding); tensors kept on the CPU
        self._latents: dict[str, tuple[str, object, object]] = {}

    @property
    def device(self) -> str:
        return "cpu" if self.model is None else str(next(self.model.parameters()).device.type)

    # -- lifecycle -------------------------------------------------------------------------
    def load(self) -> None:
        if self.model is not None:
            return
        import torch
        from TTS.api import TTS

        torch.set_num_threads(self.cpu_threads)  # leave cores for the game's main thread
        self._cuda = torch.cuda.is_available() and self.residency != "cpu"
        if not self._cuda and self.residency != "cpu":
            log.warning("CUDA not available, XTTS runs on the CPU")
            self.residency = "cpu"
        t0 = time.perf_counter()
        target = "cuda" if self.residency == "gpu" else "cpu"
        api = TTS(MODEL_NAME, progress_bar=False).to(target)
        self.model = api.synthesizer.tts_model
        self.model.eval()
        self.sample_rate = int(self.model.config.audio.output_sample_rate)
        log.info("XTTS loaded (%s, weights on %s) in %.1f s", self.residency, target, time.perf_counter() - t0)

    def unload(self) -> None:
        self.model = None
        self._latents.clear()
        self._free_cuda()

    @staticmethod
    def _free_cuda() -> None:
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # pragma: no cover
            pass

    def _move(self, target: str) -> None:
        if self.device != target:
            t0 = time.perf_counter()
            self.model.to(target)
            if target == "cpu":
                self._free_cuda()
            log.debug("XTTS weights -> %s in %.2f s", target, time.perf_counter() - t0)

    # -- conditioning ----------------------------------------------------------------------
    def _conditioning(self, voice: "Voice"):
        """Return CPU tensors (gpt_cond_latent, speaker_embedding) for ``voice``."""
        import torch

        cond = {k: int(voice.options.get(k, d)) for k, d in
                (("gpt_cond_len", 30), ("gpt_cond_chunk_len", 4), ("max_ref_length", 60))}
        fp = voice.refs_fingerprint() + "|" + ",".join(f"{k}={v}" for k, v in cond.items())
        cached = self._latents.get(voice.id)
        if cached and cached[0] == fp:
            return cached[1], cached[2]

        cache_path = voice.folder / LATENTS_FILE
        if self.disk_cache and cache_path.is_file():
            try:
                data = torch.load(cache_path, map_location="cpu", weights_only=True)
                if data.get("fp") == fp:
                    self._latents[voice.id] = (fp, data["gpt"], data["spk"])
                    return data["gpt"], data["spk"]
            except Exception as e:  # corrupt / old cache -> recompute
                log.warning("ignoring latent cache %s: %s", cache_path, e)

        refs = [str(p) for p in voice.existing_refs]
        if not refs:
            raise FileNotFoundError(f"voice {voice.id!r} has no reference clips in {voice.folder}")
        t0 = time.perf_counter()
        with torch.inference_mode():
            gpt, spk = self.model.get_conditioning_latents(audio_path=refs, **cond)
        gpt, spk = gpt.cpu(), spk.cpu()
        log.info("conditioning for %s computed in %.1f s", voice.id, time.perf_counter() - t0)
        self._latents[voice.id] = (fp, gpt, spk)
        if self.disk_cache:
            try:
                torch.save({"fp": fp, "gpt": gpt, "spk": spk}, cache_path)
            except OSError as e:
                log.warning("could not write latent cache %s: %s", cache_path, e)
        return gpt, spk

    # -- synthesis -------------------------------------------------------------------------
    def _infer(self, text: str, lang: str, voice: "Voice") -> np.ndarray:
        import torch

        dev = self.device
        gpt, spk = self._conditioning(voice)
        with torch.inference_mode():
            out = self.model.inference(
                text,
                lang,
                gpt.to(dev),
                spk.to(dev),
                temperature=float(voice.options.get("temperature", self.temperature)),
                speed=float(voice.options.get("speed", self.speed)),
                repetition_penalty=float(voice.options.get("repetition_penalty", 5.0)),
                top_p=float(voice.options.get("top_p", 0.85)),
                top_k=int(voice.options.get("top_k", 50)),
                enable_text_splitting=True,
            )
        wav = out["wav"]
        if isinstance(wav, torch.Tensor):
            wav = wav.detach().cpu().numpy()
        return np.asarray(wav, dtype=np.float32).reshape(-1)

    def _infer_checked(self, text: str, lang: str, voice: "Voice", attempts: int = 2) -> np.ndarray:
        """XTTS sometimes stops early or babbles on. Retry once when the length is implausible."""
        expected = max(1.0, len(text) / 14.0)  # ~14 chars/s of speech
        best, best_err = None, float("inf")
        for n in range(attempts):
            wav = self._infer(text, lang, voice)
            dur = len(wav) / self.sample_rate
            ratio = dur / expected
            if 0.5 <= ratio <= 2.0:
                return wav
            err = abs(np.log(max(ratio, 1e-3)))
            if err < best_err:
                best, best_err = wav, err
            log.warning("XTTS output %.1f s for ~%.1f s of text (attempt %d), %s", dur, expected, n + 1,
                        "retrying" if n + 1 < attempts else "keeping the closest")
        return best

    def synthesize(self, text: str, lang: str, voice: "Voice") -> tuple[np.ndarray, int]:
        import torch

        if self.model is None:
            self.load()
        with self._lock:
            try:
                if self.residency == "offload":
                    self._move("cuda")
                return self._infer_checked(text, lang, voice), self.sample_rate
            except torch.cuda.OutOfMemoryError:
                log.warning("GPU out of memory (game using it?), rendering this call on the CPU")
                self._move("cpu")
                return self._infer_checked(text, lang, voice), self.sample_rate
            finally:
                try:
                    if self.residency == "offload":
                        self._move("cpu")
                    elif self.residency == "gpu":
                        self._move("cuda")
                        self._free_cuda()  # drop cached activation blocks, keep the weights
                except torch.cuda.OutOfMemoryError:
                    log.warning("could not move XTTS back to the GPU, staying on the CPU for now")
                    self._move("cpu")
