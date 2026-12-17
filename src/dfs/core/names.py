"""Player-name normalization for cross-source matching."""

from __future__ import annotations

import re
import unicodedata

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_PUNCT = re.compile(r"[.'’`\-]")
_NONALNUM = re.compile(r"[^a-z0-9 ]")


def name_key(name: str) -> str:
    """Lowercase, strip accents/punctuation/generational suffixes, collapse spaces.

    "Ja'Marr Chase" -> "jamarr chase"; "Kenneth Walker III" -> "kenneth walker";
    "Jacory Croskey-Merritt" -> "jacory croskeymerritt"; "C.J. Stroud" -> "cj stroud".
    """
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = _PUNCT.sub("", s.lower())
    s = _NONALNUM.sub(" ", s)
    parts = [p for p in s.split() if p]
    while len(parts) > 2 and parts[-1] in _SUFFIXES:
        parts.pop()
    return " ".join(parts)
