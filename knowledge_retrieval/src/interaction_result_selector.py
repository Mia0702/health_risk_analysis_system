from __future__ import annotations

from .matching_utils import expand_aliases, normalize_term

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2, "unknown": 3}
MATCH_RANK = {"exact": 0, "alias": 1, "partial": 2, "none": 9}


def _match_type(query: str, candidate: str) -> str:
    query_norm, candidate_norm = normalize_term(query), normalize_term(candidate)
    if not query_norm or not candidate_norm:
        return "none"
    if query_norm == candidate_norm:
        return "exact"
    if candidate_norm in expand_aliases(query):
        return "alias"
    if query_norm in candidate_norm or candidate_norm in query_norm:
        return "partial"
    return "none"


def _best_match(queries: list[str], candidate: str) -> str:
    matches = [_match_type(query, candidate) for query in queries]
    return min(matches or ["none"], key=lambda value: MATCH_RANK[value])


def select_best_interaction_results(
    interaction_results: list[dict],
    query_subjects: list[str],
    query_objects: list[str],
    query_mode: str,
) -> list[dict]:
    rows = [dict(item) for item in interaction_results if isinstance(item, dict)]
    scored = []
    for row in rows:
        subject_match = _best_match(query_subjects, row.get("subject", ""))
        object_match = _best_match(query_objects, row.get("object", "")) if query_objects else "exact"
        row["subject_match_type"] = subject_match
        row["object_match_type"] = object_match
        row["match_type"] = max((subject_match, object_match), key=lambda value: MATCH_RANK[value])
        if subject_match != "none" and object_match != "none":
            scored.append(row)

    if query_mode == "specific_pair":
        strong = [row for row in scored if "partial" not in {row["subject_match_type"], row["object_match_type"]}]
        candidates = strong or scored
        if not candidates:
            return []
        candidates.sort(key=lambda row: (
            MATCH_RANK[row["subject_match_type"]], MATCH_RANK[row["object_match_type"]],
            SEVERITY_RANK.get(str(row.get("severity", "unknown")).lower(), 3)))
        best = candidates[0]
        best_pair = (normalize_term(best.get("subject", "")), normalize_term(best.get("object", "")))
        same_pair = [row for row in candidates if (
            normalize_term(row.get("subject", "")), normalize_term(row.get("object", ""))) == best_pair]
        return same_pair[:2]

    scored.sort(key=lambda row: (
        SEVERITY_RANK.get(str(row.get("severity", "unknown")).lower(), 3),
        MATCH_RANK.get(row.get("match_type", "none"), 9)))
    return scored
