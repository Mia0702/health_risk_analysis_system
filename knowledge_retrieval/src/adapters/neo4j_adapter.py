from __future__ import annotations

from config.settings import (
    DEFAULT_MAX_RESULTS,
    NEO4J_DATABASE,
    NEO4J_PASSWORD,
    NEO4J_URI,
    NEO4J_USERNAME,
)
from ..matching_utils import expand_aliases, normalize_term

NEO4J_FOOD_DRUG_SOURCE_NAME = "neo4j_food_drug_conflict_graph"


class KnowledgeAdapterUnavailable(RuntimeError):
    """Raised when an optional adapter cannot be used in the current environment."""


class Neo4jAdapter:
    def __init__(
        self,
        uri: str | None = None,
        username: str | None = None,
        password: str | None = None,
        database: str | None = None,
    ) -> None:
        self.uri = uri or NEO4J_URI
        self.username = username or NEO4J_USERNAME
        self.password = password if password is not None else NEO4J_PASSWORD
        self.database = database or NEO4J_DATABASE

        if not self.password:
            raise KnowledgeAdapterUnavailable(
                "NEO4J_PASSWORD is not set. Set it in the project .env before using the Neo4j adapter."
            )

        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise KnowledgeAdapterUnavailable(
                "The neo4j package is not installed. Run: pip install neo4j"
            ) from exc

        try:
            self._driver = GraphDatabase.driver(
                self.uri,
                auth=(self.username, self.password),
            )
            self._driver.verify_connectivity()
        except Exception as exc:
            raise KnowledgeAdapterUnavailable(f"Neo4j connection failed: {exc}") from exc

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

        subject_candidates = _candidate_map(subjects)
        object_candidates = _candidate_map(objects or [])
        relationship_filter = _relationship_filter_for_new_schema(predicates)

        food_exact_rows = self._run_food_drug_exact_or_alias_query(
            subject_candidates=subject_candidates,
            object_candidates=object_candidates,
            relationship_types=relationship_filter,
            max_results=max_results,
        )
        if food_exact_rows:
            return self._format_food_drug_rows(food_exact_rows, subject_candidates, object_candidates)

        food_partial_rows = self._run_food_drug_partial_query(
            subject_candidates=subject_candidates,
            object_candidates=object_candidates,
            relationship_types=relationship_filter,
            max_results=max_results,
        )
        if food_partial_rows:
            return self._format_food_drug_rows(
                food_partial_rows,
                subject_candidates,
                object_candidates,
                force_match_type="partial",
            )

        return []

    def close(self) -> None:
        driver = getattr(self, "_driver", None)
        if driver is not None:
            driver.close()

    def _run_food_drug_exact_or_alias_query(
        self,
        subject_candidates: dict[str, str],
        object_candidates: dict[str, str],
        relationship_types: list[str] | None,
        max_results: int,
    ) -> list[dict]:
        if object_candidates:
            cypher = """
            MATCH (i:HealthItem)-[r:HAS_CONTRAINDICATION]->(t:ContraindicationTarget)
            WHERE i.normalized_name IN $subject_candidates
              AND t.normalized_name IN $object_candidates
              AND ($relationship_types IS NULL OR type(r) IN $relationship_types)
            RETURN i, r, t
            LIMIT $max_results
            """
        else:
            cypher = """
            MATCH (i:HealthItem)-[r:HAS_CONTRAINDICATION]->(t:ContraindicationTarget)
            WHERE i.normalized_name IN $subject_candidates
              AND ($relationship_types IS NULL OR type(r) IN $relationship_types)
            RETURN i, r, t
            LIMIT $max_results
            """

        params = {
            "subject_candidates": list(subject_candidates),
            "object_candidates": list(object_candidates),
            "relationship_types": relationship_types,
            "max_results": max_results,
        }
        return self._run_query(cypher, params)

    def _run_food_drug_partial_query(
        self,
        subject_candidates: dict[str, str],
        object_candidates: dict[str, str],
        relationship_types: list[str] | None,
        max_results: int,
    ) -> list[dict]:
        if object_candidates:
            cypher = """
            MATCH (i:HealthItem)-[r:HAS_CONTRAINDICATION]->(t:ContraindicationTarget)
            WHERE any(s IN $subject_candidates WHERE size(s) >= 2 AND (i.normalized_name CONTAINS s OR s CONTAINS i.normalized_name))
              AND any(o IN $object_candidates WHERE size(o) >= 2 AND (t.normalized_name CONTAINS o OR o CONTAINS t.normalized_name))
              AND ($relationship_types IS NULL OR type(r) IN $relationship_types)
            RETURN i, r, t
            LIMIT $max_results
            """
        else:
            cypher = """
            MATCH (i:HealthItem)-[r:HAS_CONTRAINDICATION]->(t:ContraindicationTarget)
            WHERE any(s IN $subject_candidates WHERE size(s) >= 2 AND (i.normalized_name CONTAINS s OR s CONTAINS i.normalized_name))
              AND ($relationship_types IS NULL OR type(r) IN $relationship_types)
            RETURN i, r, t
            LIMIT $max_results
            """

        params = {
            "subject_candidates": list(subject_candidates),
            "object_candidates": list(object_candidates),
            "relationship_types": relationship_types,
            "max_results": max_results,
        }
        return self._run_query(cypher, params)

    def _run_query(self, cypher: str, params: dict) -> list[dict]:
        try:
            with self._driver.session(database=self.database) as session:
                result = session.run(cypher, **params)
                return [dict(record) for record in result]
        except Exception as exc:
            raise KnowledgeAdapterUnavailable(f"Neo4j query failed: {exc}") from exc

    def _format_food_drug_rows(
        self,
        rows: list[dict],
        subject_candidates: dict[str, str],
        object_candidates: dict[str, str],
        force_match_type: str | None = None,
    ) -> list[dict]:
        formatted: list[dict] = []
        for row in rows:
            item = dict(row["i"])
            rel = dict(row["r"])
            target = dict(row["t"])
            subject_normalized = item.get("normalized_name", "")
            object_normalized = target.get("normalized_name", "")
            match_type = force_match_type or _resolve_match_type(
                subject_normalized,
                subject_candidates,
                object_normalized,
                object_candidates,
            )
            formatted.append(
                {
                    "subject": item.get("name") or subject_normalized,
                    "predicate": "HAS_CONTRAINDICATION",
                    "object": target.get("name") or object_normalized,
                    "interaction_category": "contraindication",
                    "reason_mechanism": rel.get("description", ""),
                    "symptoms": "",
                    "match_type": match_type,
                    "source": NEO4J_FOOD_DRUG_SOURCE_NAME,
                    "severity": rel.get("severity") or "unknown",
                    "source_url": rel.get("source_url", ""),
                }
            )
        return formatted


def _candidate_map(terms: list[str]) -> dict[str, str]:
    candidates: dict[str, str] = {}
    for term in terms:
        normalized_original = normalize_term(term)
        for candidate in expand_aliases(term):
            if candidate:
                candidates.setdefault(candidate, normalized_original)
    return candidates


def _relationship_filter_for_new_schema(predicates: list[str] | None) -> list[str] | None:
    if not predicates:
        return None
    allowed = [predicate for predicate in predicates if predicate == "HAS_CONTRAINDICATION"]
    return allowed or None


def _resolve_match_type(
    subject_normalized: str,
    subject_candidates: dict[str, str],
    object_normalized: str,
    object_candidates: dict[str, str],
) -> str:
    subject_match = _single_match_type(subject_normalized, subject_candidates)
    if object_candidates:
        object_match = _single_match_type(object_normalized, object_candidates)
        if "partial" in {subject_match, object_match}:
            return "partial"
        if "alias" in {subject_match, object_match}:
            return "alias"
    return subject_match


def _single_match_type(normalized_value: str, candidates: dict[str, str]) -> str:
    if normalized_value not in candidates:
        return "partial"
    return "exact" if normalized_value == candidates[normalized_value] else "alias"
