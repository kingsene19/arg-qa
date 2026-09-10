from __future__ import annotations

import re

_STOPWORDS = {
    "a", "an", "the", "of", "to", "in", "on", "for", "and", "or", "is",
    "are", "be", "as", "by", "that", "this", "they", "their", "it", "its",
    "not", "may", "may_not", "who", "which", "with", "from", "at",
}


def norm_entity(text: str) -> str:

    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s_]", "", text)
    tokens = [t for t in re.split(r"[\s_]+", text) if t and t not in _STOPWORDS]
    return " ".join(tokens)
