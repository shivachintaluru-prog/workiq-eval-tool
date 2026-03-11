"""Utility functions for fuzzy matching and text normalization."""

from __future__ import annotations

import re
from urllib.parse import urlparse, parse_qs


def normalize(text: str) -> str:
    """Lowercase, strip, and collapse whitespace."""
    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text


def _levenshtein(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if len(a) < len(b):
        return _levenshtein(b, a)
    if len(b) == 0:
        return len(a)

    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j] + 1, prev[j + 1] + 1, prev[j] + cost))
        prev = curr
    return prev[len(b)]


def fuzzy_match(a: str, b: str, threshold: float = 0.7) -> bool:
    """Check if two strings are similar enough (normalized Levenshtein ratio)."""
    a_norm = normalize(a)
    b_norm = normalize(b)

    if not a_norm and not b_norm:
        return True
    if not a_norm or not b_norm:
        return False

    max_len = max(len(a_norm), len(b_norm))
    distance = _levenshtein(a_norm, b_norm)
    similarity = 1.0 - (distance / max_len)
    return similarity >= threshold


def fuzzy_similarity(a: str, b: str) -> float:
    """Return the similarity ratio between two strings (0.0 to 1.0)."""
    a_norm = normalize(a)
    b_norm = normalize(b)

    if not a_norm and not b_norm:
        return 1.0
    if not a_norm or not b_norm:
        return 0.0

    max_len = max(len(a_norm), len(b_norm))
    distance = _levenshtein(a_norm, b_norm)
    return 1.0 - (distance / max_len)


def normalize_link(link: str) -> str:
    """Normalize a URL/ID for comparison.

    - Teams message links: strip query params (context, tenantId, etc.)
    - Outlook ItemIDs: lowercase and strip whitespace
    - Other URLs: lowercase, strip trailing slashes and query params
    """
    if not link or not link.strip():
        return ""

    link = link.strip()

    # Teams message links: keep scheme + host + path, drop query params
    if "teams.microsoft.com" in link:
        parsed = urlparse(link)
        # Keep scheme, netloc, and path only
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".lower().rstrip("/")

    # Generic URL: normalize
    if link.startswith(("http://", "https://")):
        parsed = urlparse(link)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".lower().rstrip("/")

    # Non-URL identifiers (e.g., Outlook ItemIDs): just normalize whitespace/case
    return normalize(link)


def link_match(a: str, b: str) -> bool:
    """Check if two links refer to the same resource.

    Returns True if both links are non-empty and their normalized forms match.
    Returns False if either link is empty (caller should fall back to text matching).
    """
    norm_a = normalize_link(a)
    norm_b = normalize_link(b)

    if not norm_a or not norm_b:
        return False

    return norm_a == norm_b


def item_similarity(item_a: dict, item_b: dict) -> float:
    """Compute similarity between two items.

    Strategy:
    1. If both items have a link, and the links match -> 1.0
    2. Otherwise, fall back to fuzzy text match on sender + summary
    """
    link_a = item_a.get("link", "")
    link_b = item_b.get("link", "")

    if link_a and link_b and link_match(link_a, link_b):
        return 1.0

    sender_a = item_a.get("sender", "")
    sender_b = item_b.get("sender", "")
    summary_a = item_a.get("summary", "")
    summary_b = item_b.get("summary", "")

    key_a = f"{sender_a} {summary_a}"
    key_b = f"{sender_b} {summary_b}"
    return fuzzy_similarity(key_a, key_b)


def find_best_match(
    item: dict, candidates: list[dict], threshold: float = 0.7
) -> tuple[dict | None, float]:
    """Find the best matching candidate for an item.

    Prefers link-based matches (exact, score=1.0) over fuzzy text matches.
    Returns (best_match, similarity) or (None, 0.0) if no match above threshold.
    """
    # First pass: try link-based matching (exact match, highest priority)
    item_link = item.get("link", "")
    if item_link:
        for candidate in candidates:
            if link_match(item_link, candidate.get("link", "")):
                return candidate, 1.0

    # Second pass: fuzzy text matching
    best = None
    best_score = 0.0

    for candidate in candidates:
        score = item_similarity(item, candidate)
        if score > best_score:
            best_score = score
            best = candidate

    if best_score >= threshold:
        return best, best_score
    return None, 0.0
