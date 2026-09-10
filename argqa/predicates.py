from __future__ import annotations

import re
from typing import Set

PROHIBITION_WORDS: Set[str] = {
    "cannot", "not", "never", "lacks", "lack", "without", "forbid",
    "forbids", "prohibit", "prohibits", "no", "zero", "none",
}
DEFINITIONAL_WORDS: Set[str] = {
    "is", "isa", "means", "mean", "defined", "definition",
}
CAUSAL_WORDS: Set[str] = {
    "causes", "cause", "leads", "enables", "enable", "results",
    "concentrate", "concentrates", "maintain", "maintains", "maintained",
}
ATTRIBUTION_WORDS: Set[str] = {
    "relies", "derived", "derive", "derives", "stems", "based",
    "yields", "yield",
}
PERMISSION_WORDS: Set[str] = {
    "may", "can", "allow", "allows", "permit", "permits",
}


_CATEGORY_ORDER = (
    ("prohibition", PROHIBITION_WORDS),
    ("definitional", DEFINITIONAL_WORDS),
    ("causal", CAUSAL_WORDS),
    ("attribution", ATTRIBUTION_WORDS),
    ("permission", PERMISSION_WORDS),
)

ALL_CATEGORIES = [name for name, _ in _CATEGORY_ORDER] + ["other"]


def _tokens(predicate: str) -> Set[str]:
    return set(t for t in re.split(r"[_\s]+", predicate.lower().strip()) if t)


def classify_predicate(predicate: str) -> str:

    toks = _tokens(predicate)
    for category, words in _CATEGORY_ORDER:
        if toks & words:
            return category
    return "other"
