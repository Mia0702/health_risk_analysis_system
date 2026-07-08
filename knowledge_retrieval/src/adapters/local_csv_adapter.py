from __future__ import annotations

import logging

from config.settings import DEFAULT_MAX_RESULTS, KNOWLEDGE_SOURCE_NAME, SUPPORTED_PREDICATES
from ..data_loader import load_health_triples
from ..matching_utils import is_term_match

LOGGER = logging.getLogger(__name__)

PREDICATE_CATEGORY_MAP = {
    "Contraindication_Drug": "drug",
    "Contraindication_Food": "food",
    "Contraindication_Supplement": "supplement",
}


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
