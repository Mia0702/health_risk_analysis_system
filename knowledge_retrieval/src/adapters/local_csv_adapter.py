from __future__ import annotations

import logging
from typing import Iterable

from config.settings import DEFAULT_MAX_RESULTS, KNOWLEDGE_SOURCE_NAME, SUPPORTED_PREDICATES
from config.entity_aliases import get_aliases
from ..data_loader import load_health_triples
from ..matching_utils import is_term_match
from .base_adapter import KnowledgeAdapter

LOGGER = logging.getLogger(__name__)

PREDICATE_CATEGORY_MAP = {
    "Contraindication_Drug": "drug",
    "Contraindication_Food": "food",
    "Contraindication_Supplement": "supplement",
}


def normalize_term(value: str) -> str:
    """Normalize term for matching: lowercase, collapse spaces, handle full-width characters."""
    value = "".join(value.split()).lower()  # remove all whitespace, lowercase
    # Convert full-width brackets to half-width
    value = value.replace("（", "(")
    value = value.replace("）", ")")
    # Collapse multiple spaces (shouldn't happen after split, but safe)
    value = " ".join(value.split())
    return value


def _match_value_exact(candidate: str, query: str) -> bool:
    """Check exact match after normalization."""
    return normalize_term(candidate) == normalize_term(query)


def _match_value_alias(candidate: str, query: str) -> bool:
    """Check if candidate matches any alias of the query term."""
    aliases = get_aliases(query)
    normalized_candidate = normalize_term(candidate)
    for alias in aliases:
        if normalize_term(alias) == normalized_candidate:
            return True
    return False


def _match_value_partial(candidate: str, query: str) -> bool:
    """Check partial match after normalization."""
    normalized_candidate = normalize_term(candidate)
    normalized_query = normalize_term(query)
    return (
        normalized_query in normalized_candidate
        or normalized_candidate in normalized_query
    )


class LocalCsvAdapter:
    def __init__(self) -> None:
        self._data = load_health_triples()

    def find_interactions(
        self,
        subjects: list[str],
        objects: list[str] | None = None,
        predicates: list[str] | None = None,
        max_results: int = DEFAULT_MAX_RESULTS,
        debug: bool = False,
    ) -> list[dict]:
        if not subjects:
            return []

        predicates_to_search = [p for p in predicates or SUPPORTED_PREDICATES if p in SUPPORTED_PREDICATES]
        if not predicates_to_search:
            predicates_to_search = SUPPORTED_PREDICATES

        object_queries = [obj for obj in (objects or []) if isinstance(obj, str) and obj.strip()]

        if debug:
            print(f"[DEBUG] Subjects: {subjects}")
            print(f"[DEBUG] Objects: {object_queries}")
            print(f"[DEBUG] Predicates: {predicates_to_search}")
            print(f"[DEBUG] Total dataset rows: {len(self._data)}")

        matches: list[dict] = []
        subject_matched_count = 0

        for row in self._data:
            if row["predicate"] not in predicates_to_search:
                continue

            subject_found = False
            subject_type = "none"

            for subject_query in subjects:
                matched, match_type = is_term_match(subject_query, row["subject"])
                if matched:
                    subject_found = True
                    subject_type = match_type

            matched_subject = None
            
            for subject_query in subjects:
                # Try exact match first
                if _match_value_exact(row["subject"], subject_query):
                    subject_found = True
                    subject_type = "exact"
                    matched_subject = subject_query
                    break
                # Try alias match
                elif _match_value_alias(row["subject"], subject_query):
                    subject_found = True
                    subject_type = "alias"
                    matched_subject = subject_query
                    break
                # Try partial match
                elif _match_value_partial(row["subject"], subject_query):
                    subject_found = True
                    subject_type = "partial"
                    matched_subject = subject_query
                    break

            if not subject_found:
                continue

            subject_matched_count += 1

            object_match = True
            object_type = subject_type
            if object_queries:
                object_found = False

                for object_query in object_queries:
                    matched, match_type = is_term_match(object_query, row["object"])
                    if matched:
                        object_found = True
                        object_type = match_type
                        break

                matched_object = None
                
                for object_query in object_queries:
                    # Try exact match first
                    if _match_value_exact(row["object"], object_query):
                        object_found = True
                        object_type = "exact"
                        matched_object = object_query
                        break
                    # Try alias match
                    elif _match_value_alias(row["object"], object_query):
                        object_found = True
                        object_type = "alias"
                        matched_object = object_query
                        break
                    # Try partial match
                    elif _match_value_partial(row["object"], object_query):
                        object_found = True
                        object_type = "partial"
                        matched_object = object_query
                        break

                object_match = object_found

            if not object_match:
                continue

            matches.append(
                {
                    "subject": row["subject"],
                    "predicate": row["predicate"],
                    "object": row["object"],
                    "interaction_category": PREDICATE_CATEGORY_MAP.get(row["predicate"], "unknown"),
                    "reason_mechanism": row["reason_mechanism"],
                    "symptoms": row["symptoms"],
                    "match_type": object_type,
                    "source": KNOWLEDGE_SOURCE_NAME,

                    "severity": row.get("severity", "unknown"),
                }
            )

            if len(matches) >= max_results:
                break

        if debug:
            print(f"[DEBUG] Rows matching subject: {subject_matched_count}")
            print(f"[DEBUG] Final matches: {len(matches)}")

        return matches
