"""Score how well a record found in a bibliographic database matches a cited reference.

The weights follow the verification pipeline in Naser (2026, arXiv 2603.03299):
0.6 x title similarity + 0.2 x author overlap + 0.2 x year agreement, scaled to
0-100. A reference scoring 80 or more counts as confirmed, 65 or more as
probable, and anything lower as not found. How the three parts are measured
(token Jaccard, surname overlap, one year of slack for preprints) is this
script's own choice, so the thresholds are a starting point, not a calibration.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

CONFIRMED = 80
PROBABLE = 65

_WORD = re.compile(r"\w+")
_NEUTRAL = 0.5  # used when one side lacks authors or a year


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def title_tokens(title: str) -> set[str]:
    """Return word tokens, or character bigrams for titles without spaces (e.g. Japanese)."""
    words = _WORD.findall(_normalize(title))
    if len(words) >= 3:
        return set(words)

    joined = "".join(words)
    return {joined[i : i + 2] for i in range(len(joined) - 1)} or set(words)


def title_similarity(a: str, b: str) -> float:
    """Jaccard similarity of the two titles' tokens."""
    left, right = title_tokens(a), title_tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def surname(author: str) -> str:
    """Take the family name from "Family, Given" or "Given Family"."""
    name = _normalize(author).strip()
    if "," in name:
        return name.split(",", 1)[0].strip()
    parts = name.split()
    return parts[-1] if parts else ""


def author_overlap(cited: list[str], found: list[str]) -> float:
    """Share of the cited surnames (up to ten) that appear among the found surnames."""
    left = {surname(a) for a in cited[:10]} - {""}
    right = {surname(a) for a in found} - {""}
    if not left or not right:
        return _NEUTRAL
    return len(left & right) / len(left)


def year_agreement(cited: Any, found: Any) -> float:
    """1 for the same year, 0.5 for one year apart (preprint vs. proceedings), else 0."""
    if not isinstance(cited, int) or not isinstance(found, int):
        return _NEUTRAL
    gap = abs(cited - found)
    return 1.0 if gap == 0 else 0.5 if gap == 1 else 0.0


def score(cited: dict[str, Any], found: dict[str, Any]) -> int:
    """Score a found record against the cited reference, 0-100.

    Fields may be missing, null or of the wrong type (they come from scouts
    and public APIs); such a field simply does not count as a match.
    """
    value = (
        0.6 * title_similarity(_text(cited.get("title")), _text(found.get("title")))
        + 0.2 * author_overlap(_names(cited.get("authors")), _names(found.get("authors")))
        + 0.2 * year_agreement(_year(cited.get("year")), _year(found.get("year")))
    )
    return round(100 * value)


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _names(value: Any) -> list[str]:
    return [name for name in value if isinstance(name, str)] if isinstance(value, list) else []


def _year(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return int(value) if isinstance(value, str) and value.strip().isdigit() else None


def authors_agree(cited: dict[str, Any], found: dict[str, Any]) -> bool:
    """True if at least one cited author's surname is among the record's authors.

    Authors that are given but match none do not corroborate a title match: they point the other way.
    """
    left = {surname(a) for a in _names(cited.get("authors"))[:10]} - {""}
    right = {surname(a) for a in _names(found.get("authors"))} - {""}
    return bool(left & right)


def status(value: int, corroborated: bool = True) -> str:
    """Map a score to confirmed, probable or not_found.

    ``corroborated`` is false when no identifier led to the record and no cited author is
    among the record's: the reference names no author, or names only others. Another work
    with the same title would score as high, so such a match is at most probable.
    """
    if value >= CONFIRMED and corroborated:
        return "confirmed"
    return "probable" if value >= PROBABLE else "not_found"
