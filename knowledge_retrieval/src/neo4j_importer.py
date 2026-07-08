from __future__ import annotations

from config.settings import NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME
from .adapters.local_csv_adapter import PREDICATE_CATEGORY_MAP
from .data_loader import load_health_triples
from .matching_utils import normalize_term


def import_health_triples_to_neo4j(clear_existing: bool = False) -> dict:
    stats = {
        "status": "success",
        "nodes_created_or_merged": 0,
        "relationships_created_or_merged": 0,
        "rows_processed": 0,
        "errors": [],
    }

    if not NEO4J_PASSWORD:
        return _failed("NEO4J_PASSWORD is not set. Set it in the project .env before importing.")

    try:
        from neo4j import GraphDatabase
    except ImportError:
        return _failed("The neo4j package is not installed. Run: pip install neo4j")

    rows = load_health_triples()

    try:
        driver = GraphDatabase.driver(
            NEO4J_URI,
            auth=(NEO4J_USERNAME, NEO4J_PASSWORD),
        )
        driver.verify_connectivity()
    except Exception as exc:
        return _failed(f"Neo4j connection failed: {exc}")

    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            if clear_existing:
                session.run("MATCH (n) DETACH DELETE n")

            _create_constraints_and_indexes(session, stats["errors"])

            for row in rows:
                params = _row_to_params(row)
                if not params["subject_normalized"] or not params["object_normalized"]:
                    stats["errors"].append(f"Skipped row with empty normalized value: {row}")
                    continue
                session.run(
                    """
                    MERGE (i:Ingredient {normalized_name: $subject_normalized})
                    SET i.name = $subject

                    MERGE (t:InteractionTarget {
                      normalized_name: $object_normalized,
                      category: $interaction_category
                    })
                    SET t.name = $object

                    MERGE (i)-[r:CONTRAINDICATED_WITH {
                      predicate: $predicate,
                      source: $source,
                      target_name: $object
                    }]->(t)
                    SET
                      r.interaction_category = $interaction_category,
                      r.reason_mechanism = $reason_mechanism,
                      r.symptoms = $symptoms,
                      r.severity = $severity
                    """,
                    **params,
                )
                stats["rows_processed"] += 1
                stats["nodes_created_or_merged"] += 2
                stats["relationships_created_or_merged"] += 1
    except Exception as exc:
        stats["status"] = "failed"
        stats["errors"].append(str(exc))
    finally:
        driver.close()

    return stats


def _failed(message: str) -> dict:
    return {
        "status": "failed",
        "nodes_created_or_merged": 0,
        "relationships_created_or_merged": 0,
        "rows_processed": 0,
        "errors": [message],
    }


def _create_constraints_and_indexes(session, errors: list[str]) -> None:
    statements = [
        """
        CREATE CONSTRAINT ingredient_name IF NOT EXISTS
        FOR (i:Ingredient)
        REQUIRE i.normalized_name IS UNIQUE
        """,
        """
        CREATE CONSTRAINT interaction_target_name IF NOT EXISTS
        FOR (t:InteractionTarget)
        REQUIRE (t.normalized_name, t.category) IS UNIQUE
        """,
    ]

    for statement in statements:
        try:
            session.run(statement)
        except Exception as exc:
            errors.append(f"Constraint skipped: {exc}")

    try:
        session.run(
            """
            CREATE INDEX interaction_target_lookup IF NOT EXISTS
            FOR (t:InteractionTarget)
            ON (t.normalized_name, t.category)
            """
        )
    except Exception as exc:
        errors.append(f"Fallback index skipped: {exc}")


def _row_to_params(row: dict) -> dict:
    predicate = row.get("predicate", "")
    return {
        "subject": row.get("subject", ""),
        "subject_normalized": normalize_term(row.get("subject", "")),
        "predicate": predicate,
        "object": row.get("object", ""),
        "object_normalized": normalize_term(row.get("object", "")),
        "interaction_category": PREDICATE_CATEGORY_MAP.get(predicate, "unknown"),
        "reason_mechanism": row.get("reason_mechanism", ""),
        "symptoms": row.get("symptoms", ""),
        "severity": row.get("severity", "medium"),
        "source": "health_triples_with_reasons.csv",
    }
