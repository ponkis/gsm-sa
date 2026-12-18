"""Split call text into subtitle chunks and time them over the audio duration.

Timing is proportional to chunk length (not word-exact), which matches the plan's limitation.
"""
from __future__ import annotations

import re

MAX_CHARS = 90

_SENTENCE_END = re.compile(r"(?<=[.!?…])[\"')\]]*\s+")
_CLAUSE_END = re.compile(r"(?<=[,;:])\s+|\s+(?=[—–-]\s)")


def _split_long(piece: str, max_chars: int) -> list[str]:
    """Split a piece longer than max_chars on clause boundaries, then on spaces."""
    if len(piece) <= max_chars:
        return [piece]
    clauses = [c.strip() for c in _CLAUSE_END.split(piece) if c.strip()]
    out: list[str] = []
    for clause in clauses:
        if len(clause) <= max_chars:
            out.append(clause)
            continue
        line = ""
        for word in clause.split():
            while len(word) > max_chars:  # absurdly long token
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:max_chars])
                word = word[max_chars:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= max_chars:
                line += " " + word
            else:
                out.append(line)
                line = word
        if line:
            out.append(line)
    return _merge(out, max_chars)


def _merge(pieces: list[str], max_chars: int) -> list[str]:
    """Greedily join adjacent pieces while the result stays within max_chars."""
    merged: list[str] = []
    for p in pieces:
        if merged and len(merged[-1]) + 1 + len(p) <= max_chars:
            merged[-1] = merged[-1] + " " + p
        else:
            merged.append(p)
    return merged


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    sentences = [s.strip() for s in _SENTENCE_END.split(text) if s.strip()]
    pieces: list[str] = []
    for s in sentences:
        pieces.extend(_split_long(s, max_chars))
    return _merge(pieces, max_chars)


def _weight(chunk: str) -> float:
    # Letters/digits drive speaking time; punctuation adds a short pause.
    spoken = sum(ch.isalnum() for ch in chunk)
    pauses = sum(ch in ",;:" for ch in chunk) * 3 + sum(ch in ".!?…" for ch in chunk) * 5
    return max(1.0, spoken + pauses)


def make_subtitles(text: str, duration_ms: int, max_chars: int = MAX_CHARS,
                   lead_ms: int = 0, tail_ms: int = 0) -> list[dict]:
    """Return ``[{text, start_ms, end_ms}]`` covering [lead_ms, duration_ms - tail_ms]."""
    chunks = split_text(text, max_chars)
    if not chunks:
        return []
    start = max(0, lead_ms)
    end = max(start + 1, duration_ms - max(0, tail_ms))
    weights = [_weight(c) for c in chunks]
    total = sum(weights)
    subs, acc = [], 0.0
    for chunk, w in zip(chunks, weights):
        s = start + round((end - start) * acc / total)
        acc += w
        e = start + round((end - start) * acc / total)
        subs.append({"text": chunk, "start_ms": int(s), "end_ms": int(e)})
    subs[-1]["end_ms"] = int(end)
    return subs
