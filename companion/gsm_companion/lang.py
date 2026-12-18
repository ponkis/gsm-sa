"""English / Spanish detection for call text (lingua)."""
from __future__ import annotations

import re
from functools import lru_cache

SUPPORTED = ("en", "es")
_SPANISH_MARKS = re.compile(r"[ñ¿¡áéíóúü]", re.IGNORECASE)


@lru_cache(maxsize=1)
def _detector():
    from lingua import Language, LanguageDetectorBuilder

    return LanguageDetectorBuilder.from_languages(Language.ENGLISH, Language.SPANISH).build()


def detect_lang(text: str, default: str = "en") -> str:
    """Return "en" or "es". Falls back to ``default`` for empty/ambiguous text."""
    text = text.strip()
    if not text:
        return default
    from lingua import Language

    conf = {c.language: c.value for c in _detector().compute_language_confidence_values(text)}
    es = conf.get(Language.SPANISH, 0.0)
    en = conf.get(Language.ENGLISH, 0.0)
    if _SPANISH_MARKS.search(text):
        es += 0.15  # accents / ñ / inverted marks are a strong hint lingua may under-weight on short text
    if abs(es - en) < 0.1:
        return default
    return "es" if es > en else "en"


def resolve_lang(requested: str | None, text: str, default: str = "en") -> str:
    """``requested`` is "auto"/None/"en"/"es" (from the /call option)."""
    if requested and requested.lower() in SUPPORTED:
        return requested.lower()
    return detect_lang(text, default)
