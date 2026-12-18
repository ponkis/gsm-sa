"""Phone-line effect chain: trim -> band-pass 300-3400 Hz -> light compression -> loudness normalize."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import signal


def trim_silence(x: np.ndarray, sr: int, thresh_db: float = -45.0, pad_ms: int = 120) -> np.ndarray:
    """Drop leading/trailing silence, keeping ``pad_ms`` of padding on both sides."""
    if x.size == 0:
        return x
    hop = max(1, sr // 100)  # 10 ms frames
    n = len(x) // hop
    if n == 0:
        return x
    frames = x[: n * hop].reshape(n, hop)
    rms_db = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9)
    loud = np.flatnonzero(rms_db > thresh_db + 20 * np.log10(np.max(np.abs(x)) + 1e-9))
    if loud.size == 0:
        return x
    pad = int(sr * pad_ms / 1000)
    start = max(0, loud[0] * hop - pad)
    end = min(len(x), (loud[-1] + 1) * hop + pad)
    return x[start:end]


def squash_gaps(x: np.ndarray, sr: int, max_gap_ms: int = 700, keep_ms: int = 350,
                thresh_db: float = -45.0) -> np.ndarray:
    """Shorten internal silences longer than ``max_gap_ms`` to ``keep_ms``.

    XTTS occasionally emits multi-second silent stretches mid-sentence; this keeps calls flowing
    and subtitle timing sane.
    """
    hop = max(1, sr // 100)
    n = len(x) // hop
    if n < 3:
        return x
    frames = x[: n * hop].reshape(n, hop)
    ref = 20 * np.log10(np.max(np.abs(x)) + 1e-9)
    silent = 20 * np.log10(np.sqrt(np.mean(frames ** 2, axis=1)) + 1e-9) < ref + thresh_db
    keep = np.ones(n, dtype=bool)
    max_f, keep_f = max_gap_ms // 10, keep_ms // 10
    i = 0
    while i < n:
        if silent[i]:
            j = i
            while j < n and silent[j]:
                j += 1
            if j - i > max_f and i > 0 and j < n:  # internal gap only
                half = keep_f // 2
                keep[i + half: j - (keep_f - half)] = False
            i = j
        else:
            i += 1
    mask = np.repeat(keep, hop)
    return np.concatenate([x[: n * hop][mask], x[n * hop:]])


def bandpass(x: np.ndarray, sr: int, low: float = 300.0, high: float = 3400.0, order: int = 4) -> np.ndarray:
    high = min(high, sr / 2 * 0.95)
    sos = signal.butter(order, [low, high], btype="bandpass", fs=sr, output="sos")
    return signal.sosfiltfilt(sos, x).astype(np.float32)


def compress(x: np.ndarray, sr: int, threshold_db: float = -20.0, ratio: float = 3.0,
             attack_ms: float = 5.0, release_ms: float = 80.0, makeup_db: float = 0.0) -> np.ndarray:
    """Feed-forward peak compressor with a one-pole attack/release envelope follower."""
    if x.size == 0:
        return x
    a_att = np.exp(-1.0 / (sr * attack_ms / 1000))
    a_rel = np.exp(-1.0 / (sr * release_ms / 1000))
    rect = np.abs(x).astype(np.float64)
    # Two-pass approximation of an attack/release follower, vectorised with lfilter:
    # fast-attack smoothing followed by slow-release peak hold.
    env_att = signal.lfilter([1 - a_att], [1, -a_att], rect)
    env = np.maximum(env_att, signal.lfilter([1 - a_rel], [1, -a_rel], env_att))
    env_db = 20 * np.log10(env + 1e-9)
    over = np.maximum(0.0, env_db - threshold_db)
    gain_db = -over * (1 - 1 / ratio) + makeup_db
    return (x * 10 ** (gain_db / 20)).astype(np.float32)


def loudness_normalize(x: np.ndarray, sr: int, target_lufs: float = -16.0, peak_db: float = -1.0) -> np.ndarray:
    """Normalize integrated loudness (ITU-R BS.1770 via pyloudnorm), then cap the peak."""
    if x.size == 0:
        return x
    try:
        import pyloudnorm

        meter = pyloudnorm.Meter(sr)
        lufs = meter.integrated_loudness(x.astype(np.float64)) if len(x) > sr * 0.4 else -np.inf
    except Exception:
        lufs = -np.inf
    if np.isfinite(lufs):
        x = x * 10 ** ((target_lufs - lufs) / 20)
    else:  # too short for the gated measurement: fall back to RMS
        rms = np.sqrt(np.mean(x ** 2)) + 1e-9
        x = x * (10 ** (target_lufs / 20) / rms)
    peak = np.max(np.abs(x)) + 1e-9
    limit = 10 ** (peak_db / 20)
    if peak > limit:
        x = x * (limit / peak)
    return x.astype(np.float32)


def phone_filter(x: np.ndarray, sr: int, out_sr: int | None = None, target_lufs: float = -16.0) -> tuple[np.ndarray, int]:
    """Full chain. Returns (audio, sample_rate). ``out_sr`` resamples at the end (e.g. 22050)."""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    x = trim_silence(x, sr)
    x = squash_gaps(x, sr)
    x = bandpass(x, sr)
    x = compress(x, sr)
    if out_sr and out_sr != sr:
        from math import gcd

        g = gcd(out_sr, sr)
        x = signal.resample_poly(x, out_sr // g, sr // g).astype(np.float32)
        sr = out_sr
    x = loudness_normalize(x, sr, target_lufs=target_lufs)
    return x, sr


def write_wav(path: str | Path, x: np.ndarray, sr: int) -> Path:
    """Write mono 16-bit PCM WAV."""
    import soundfile as sf

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(x, -1.0, 1.0), sr, subtype="PCM_16")
    return path
