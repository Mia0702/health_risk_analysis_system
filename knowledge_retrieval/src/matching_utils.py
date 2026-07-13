from __future__ import annotations

import re

try:
    from ..config.entity_aliases import get_aliases
except ImportError:
    from config.entity_aliases import get_aliases


def normalize_term(value: str) -> str:
    """Normalize a term for deterministic CSV and Neo4j matching."""
    text = str(value or "").strip()
    text = text.replace("\u3000", " ")
    text = text.replace("（", "(").replace("）", ")")
    text = text.lower()
    return re.sub(r"\s+", " ", text).strip()


def expand_aliases(term: str) -> list[str]:
    aliases = get_aliases(term)
    candidates = [term, *aliases]
    normalized: list[str] = []
    seen = set()
    for candidate in candidates:
        value = normalize_term(candidate)
        if value and value not in seen:
            seen.add(value)
            normalized.append(value)
    return normalized


def is_term_match(query: str, candidate: str) -> tuple[bool, str]:
    normalized_query = normalize_term(query)
    normalized_candidate = normalize_term(candidate)

    if not normalized_query or not normalized_candidate:
        return False, "none"

    if normalized_query == normalized_candidate:
        return True, "exact"

    aliases = expand_aliases(query)
    if normalized_candidate in aliases:
        return True, "alias"

    if normalized_query in normalized_candidate or normalized_candidate in normalized_query:
        return True, "partial"

    return False, "none"
