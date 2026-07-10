from __future__ import annotations

import re
from pathlib import Path

from config.settings import NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME
from .health_food_product_loader import load_health_food_products
from .matching_utils import normalize_term

SOURCE_DATASET = "health_food_produce_csv"
SPLIT_PATTERN = re.compile(r"[、，,;；/\r\n]+")


def import_health_food_products_to_neo4j(
    csv_path: str | Path | None = None,
    clear_existing: bool = False,
) -> dict:
    stats = {
        "status": "success",
        "rows_processed": 0,
        "products_merged": 0,
        "companies_merged": 0,
        "licenses_merged": 0,
        "ingredients_merged": 0,
        "effects_merged": 0,
        "claims_merged": 0,
        "warnings_merged": 0,
        "relationships_merged": 0,
        "errors": [],
    }

    if not NEO4J_PASSWORD:
        return _failed("NEO4J_PASSWORD is not set. Set it in the project .env before importing health food products.")

    try:
        from neo4j import GraphDatabase
    except ImportError:
        return _failed("The neo4j package is not installed. Run: pip install neo4j")

    try:
        rows = load_health_food_products(csv_path)
    except Exception as exc:
        return _failed(str(exc))

    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))
        driver.verify_connectivity()
    except Exception as exc:
        return _failed(f"Neo4j connection failed: {exc}")

    try:
        with driver.session(database=NEO4J_DATABASE) as session:
            if clear_existing:
                session.run(
                    """
                    MATCH (n)
                    WHERE n:Product OR n:Company OR n:License OR n:Ingredient
                       OR n:Effect OR n:HealthClaim OR n:Warning
                    DETACH DELETE n
                    """
                )

            _create_constraints(session, stats["errors"])

            for row in rows:
                params = build_health_food_product_params(row)
                if not params["product_normalized"]:
                    stats["errors"].append(f"Skipped row with empty product name: {row}")
                    continue
                session.execute_write(_merge_health_food_product_row, params)
                stats["rows_processed"] += 1
                stats["products_merged"] += 1
                stats["companies_merged"] += 1 if params["company_normalized"] else 0
                stats["licenses_merged"] += 1 if params["certificate_no"] else 0
                stats["ingredients_merged"] += len(params["ingredients"])
                stats["effects_merged"] += 1 if params["effect_normalized"] else 0
                stats["claims_merged"] += 1 if params["claim_normalized"] else 0
                stats["warnings_merged"] += (
                    (1 if params["warning_normalized"] else 0)
                    + (1 if params["notice_normalized"] else 0)
                )
                stats["relationships_merged"] += _relationship_count(params)
    except Exception as exc:
        stats["status"] = "failed"
        stats["errors"].append(str(exc))
    finally:
        driver.close()

    return stats


def split_ingredients(value: str) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    parts = [part.strip() for part in SPLIT_PATTERN.split(text) if part.strip()]
    if len(parts) <= 1:
        return [text]

    seen = set()
    unique = []
    for part in parts:
        normalized = normalize_term(part)
        if normalized and normalized not in seen:
            seen.add(normalized)
            unique.append(part)
    return unique


def build_health_food_product_params(row: dict) -> dict:
    product_name = row.get("product_name", "")
    company_name = row.get("company_name", "")
    certificate_no = row.get("certificate_no", "")
    health_effect = row.get("health_effect", "")
    approved_claim = row.get("approved_claim", "")
    warning = row.get("warning", "")
    notice = row.get("notice", "")
    product_normalized = normalize_term(product_name)

    return {
        "product_id": certificate_no or product_normalized,
        "product_name": product_name,
        "product_normalized": product_normalized,
        "category": row.get("category", ""),
        "certificate_no": certificate_no,
        "approval_date": row.get("approval_date", ""),
        "certificate_status": row.get("certificate_status", ""),
        "company_name": company_name,
        "company_normalized": normalize_term(company_name),
        "ingredients": [
            {"name": name, "normalized_name": normalize_term(name)}
            for name in split_ingredients(row.get("functional_ingredients", ""))
            if normalize_term(name)
        ],
        "health_effect": health_effect,
        "effect_normalized": normalize_term(health_effect),
        "approved_claim": approved_claim,
        "claim_normalized": normalize_term(approved_claim),
        "warning": warning,
        "warning_normalized": normalize_term(warning),
        "notice": notice,
        "notice_normalized": normalize_term(notice),
        "source_dataset": SOURCE_DATASET,
    }


def _relationship_count(params: dict) -> int:
    return (
        (1 if params["company_normalized"] else 0)
        + (1 if params["certificate_no"] else 0)
        + len(params["ingredients"])
        + (1 if params["effect_normalized"] else 0)
        + (1 if params["claim_normalized"] else 0)
        + (1 if params["warning_normalized"] else 0)
        + (1 if params["notice_normalized"] else 0)
    )


def _create_constraints(session, errors: list[str]) -> None:
    statements = [
        "CREATE CONSTRAINT product_normalized_name IF NOT EXISTS FOR (p:Product) REQUIRE p.normalized_name IS UNIQUE",
        "CREATE CONSTRAINT company_normalized_name IF NOT EXISTS FOR (c:Company) REQUIRE c.normalized_name IS UNIQUE",
        "CREATE CONSTRAINT license_no IF NOT EXISTS FOR (l:License) REQUIRE l.license_no IS UNIQUE",
        "CREATE CONSTRAINT ingredient_normalized_name IF NOT EXISTS FOR (i:Ingredient) REQUIRE i.normalized_name IS UNIQUE",
        "CREATE CONSTRAINT effect_normalized_name IF NOT EXISTS FOR (e:Effect) REQUIRE e.normalized_name IS UNIQUE",
        "CREATE CONSTRAINT health_claim_normalized_text IF NOT EXISTS FOR (h:HealthClaim) REQUIRE h.normalized_text IS UNIQUE",
        "CREATE CONSTRAINT warning_normalized_text_type IF NOT EXISTS FOR (w:Warning) REQUIRE (w.normalized_text, w.warning_type) IS UNIQUE",
    ]
    for statement in statements:
        try:
            session.run(statement)
        except Exception as exc:
            errors.append(f"Constraint warning: {exc}")


def _merge_health_food_product_row(tx, params: dict) -> None:
    tx.run(
        """
        MERGE (p:Product {normalized_name: $product_normalized})
        SET
          p.product_id = $product_id,
          p.name = $product_name,
          p.category = $category,
          p.certificate_no = $certificate_no,
          p.approval_date = $approval_date,
          p.certificate_status = $certificate_status,
          p.source_dataset = $source_dataset
        """,
        **params,
    )

    if params["company_normalized"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (c:Company {normalized_name: $company_normalized})
            SET c.name = $company_name
            MERGE (c)-[:APPLIED_FOR]->(p)
            """,
            **params,
        )

    if params["certificate_no"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (l:License {license_no: $certificate_no})
            SET
              l.category = $category,
              l.approval_date = $approval_date,
              l.status = $certificate_status
            MERGE (p)-[:HAS_LICENSE]->(l)
            """,
            **params,
        )

    for ingredient in params["ingredients"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (i:Ingredient {normalized_name: $ingredient_normalized})
            SET i.name = $ingredient_name
            MERGE (p)-[:CONTAINS_INGREDIENT]->(i)
            """,
            product_normalized=params["product_normalized"],
            ingredient_name=ingredient["name"],
            ingredient_normalized=ingredient["normalized_name"],
        )

    if params["effect_normalized"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (e:Effect {normalized_name: $effect_normalized})
            SET e.name = $health_effect
            MERGE (p)-[:APPROVED_FOR_EFFECT]->(e)
            """,
            **params,
        )

    if params["claim_normalized"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (h:HealthClaim {normalized_text: $claim_normalized})
            SET h.claim_text = $approved_claim,
                h.claim_type = "approved_health_claim"
            MERGE (p)-[:HAS_APPROVED_CLAIM]->(h)
            """,
            **params,
        )

    if params["warning_normalized"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (w:Warning {normalized_text: $warning_normalized, warning_type: "warning"})
            SET w.text = $warning
            MERGE (p)-[:HAS_WARNING]->(w)
            """,
            **params,
        )

    if params["notice_normalized"]:
        tx.run(
            """
            MATCH (p:Product {normalized_name: $product_normalized})
            MERGE (w:Warning {normalized_text: $notice_normalized, warning_type: "notice"})
            SET w.text = $notice
            MERGE (p)-[:HAS_NOTICE]->(w)
            """,
            **params,
        )


def _failed(message: str) -> dict:
    return {
        "status": "failed",
        "rows_processed": 0,
        "products_merged": 0,
        "companies_merged": 0,
        "licenses_merged": 0,
        "ingredients_merged": 0,
        "effects_merged": 0,
        "claims_merged": 0,
        "warnings_merged": 0,
        "relationships_merged": 0,
        "errors": [message],
    }
