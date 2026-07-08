from __future__ import annotations

import csv
from pathlib import Path

from config.settings import DATA_DIR, NEO4J_DATABASE, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USERNAME
from .matching_utils import normalize_term

DEFAULT_FOOD_DRUG_CONFLICTS_CSV = DATA_DIR / "food_drug_conflicts.csv"
SOURCE_DATASET = "food_drug_conflicts_csv"

HIGH_SEVERITY_KEYWORDS = [
    "出血",
    "血壓過低",
    "中毒",
    "肝損傷",
    "腎損傷",
    "休克",
    "致死",
    "嚴重",
]

MEDIUM_SEVERITY_KEYWORDS = [
    "影響吸收",
    "藥效",
    "不適",
    "腸胃",
    "噁心",
    "頭暈",
    "過敏",
]


def infer_severity(description: str) -> str:
    text = str(description or "")
    if any(keyword in text for keyword in HIGH_SEVERITY_KEYWORDS):
        return "high"
    if any(keyword in text for keyword in MEDIUM_SEVERITY_KEYWORDS):
        return "medium"
    return "low"


def import_food_drug_conflicts_to_neo4j(
    csv_path: str | Path | None = None,
    clear_existing: bool = False,
) -> dict:
    stats = {
        "status": "success",
        "rows_processed": 0,
        "items_merged": 0,
        "targets_merged": 0,
        "relationships_merged": 0,
        "sources_merged": 0,
        "errors": [],
    }

    if not NEO4J_PASSWORD:
        return _failed("NEO4J_PASSWORD is not set. Set it in the project .env before importing to Neo4j.")

    try:
        from neo4j import GraphDatabase
    except ImportError:
        return _failed("The neo4j package is not installed. Run: pip install neo4j")

    try:
        rows = load_food_drug_conflict_rows(csv_path)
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
                session.run("MATCH (n:HealthItem) DETACH DELETE n")
                session.run("MATCH (n:ContraindicationTarget) DETACH DELETE n")

            _create_constraints_and_indexes(session, stats["errors"])

            for row in rows:
                params = build_food_drug_conflict_params(row)
                if not params["item_normalized"] or not params["target_normalized"]:
                    stats["errors"].append(f"Skipped row with missing item or contraindication: {row}")
                    continue

                session.execute_write(_merge_food_drug_conflict_row, params)
                stats["rows_processed"] += 1
                stats["items_merged"] += 1
                stats["targets_merged"] += 1
                stats["relationships_merged"] += 1
                if params["source_url"]:
                    stats["sources_merged"] += 1
    except Exception as exc:
        stats["status"] = "failed"
        stats["errors"].append(str(exc))
    finally:
        driver.close()

    return stats


def load_food_drug_conflict_rows(csv_path: str | Path | None = None) -> list[dict]:
    resolved_path = Path(csv_path) if csv_path is not None else DEFAULT_FOOD_DRUG_CONFLICTS_CSV
    if not resolved_path.exists():
        raise FileNotFoundError(f"Food-drug conflicts CSV not found: {resolved_path}")

    rows: list[dict] = []
    with resolved_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for raw_row in reader:
            row = _clean_csv_row(raw_row)
            if not any(row.values()):
                continue
            rows.append(row)
    return rows


def build_food_drug_conflict_params(row: dict) -> dict:
    item_name = str(row.get("item") or "").strip()
    target_name = str(row.get("contraindication") or "").strip()
    description = str(row.get("description") or "").strip()
    source_url = str(row.get("source_url") or "").strip()

    return {
        "item_name": item_name,
        "item_normalized": normalize_term(item_name),
        "target_name": target_name,
        "target_normalized": normalize_term(target_name),
        "description": description,
        "severity": infer_severity(description),
        "source_url": source_url,
        "source_dataset": SOURCE_DATASET,
    }


def _clean_csv_row(row: dict) -> dict:
    cleaned = {_normalize_header(key): str(value or "").strip() for key, value in row.items()}
    return {
        "item": _first_value(cleaned, ["item", "品項"]),
        "contraindication": _first_value(cleaned, ["contraindication", "禁忌對象", "交互作用"]),
        "description": _first_value(cleaned, ["description", "詳細機轉", "說明"]),
        "source_url": _first_value(cleaned, ["sourceurl", "source url", "文獻來源網址", "來源網址"]),
    }


def _normalize_header(value: str) -> str:
    text = str(value or "").strip().replace("\ufeff", "")
    text = text.replace("(", " ").replace(")", " ")
    text = text.replace("（", " ").replace("）", " ")
    text = " ".join(text.split())
    return text.lower()


def _first_value(row: dict, candidates: list[str]) -> str:
    for key, value in row.items():
        compact_key = key.replace(" ", "")
        for candidate in candidates:
            normalized_candidate = candidate.lower().replace(" ", "")
            if normalized_candidate in compact_key:
                return value
    return ""


def _create_constraints_and_indexes(session, errors: list[str]) -> None:
    statements = [
        """
        CREATE CONSTRAINT health_item_normalized_name IF NOT EXISTS
        FOR (n:HealthItem)
        REQUIRE n.normalized_name IS UNIQUE
        """,
        """
        CREATE CONSTRAINT contraindication_target_normalized_name IF NOT EXISTS
        FOR (n:ContraindicationTarget)
        REQUIRE n.normalized_name IS UNIQUE
        """,
        """
        CREATE CONSTRAINT source_url IF NOT EXISTS
        FOR (n:Source)
        REQUIRE n.url IS UNIQUE
        """,
    ]

    for statement in statements:
        try:
            session.run(statement)
        except Exception as exc:
            errors.append(f"Constraint warning: {exc}")


def _merge_food_drug_conflict_row(tx, params: dict) -> None:
    if params["source_url"]:
        tx.run(
            """
            MERGE (item:HealthItem {normalized_name: $item_normalized})
            SET item.name = $item_name

            MERGE (target:ContraindicationTarget {normalized_name: $target_normalized})
            SET target.name = $target_name

            MERGE (item)-[r:HAS_CONTRAINDICATION]->(target)
            SET
              r.description = $description,
              r.severity = $severity,
              r.source_url = $source_url,
              r.source_dataset = $source_dataset

            WITH item
            MERGE (source:Source {url: $source_url})
            MERGE (item)-[:SUPPORTED_BY]->(source)
            """,
            **params,
        )
        return

    tx.run(
        """
        MERGE (item:HealthItem {normalized_name: $item_normalized})
        SET item.name = $item_name

        MERGE (target:ContraindicationTarget {normalized_name: $target_normalized})
        SET target.name = $target_name

        MERGE (item)-[r:HAS_CONTRAINDICATION]->(target)
        SET
          r.description = $description,
          r.severity = $severity,
          r.source_url = $source_url,
          r.source_dataset = $source_dataset
        """,
        **params,
    )


def _failed(message: str) -> dict:
    return {
        "status": "failed",
        "rows_processed": 0,
        "items_merged": 0,
        "targets_merged": 0,
        "relationships_merged": 0,
        "sources_merged": 0,
        "errors": [message],
    }
