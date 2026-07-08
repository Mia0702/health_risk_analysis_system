from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.food_drug_conflict_importer import import_food_drug_conflicts_to_neo4j
from src.knowledge_retrieval_service import retrieve_health_interactions
from src.neo4j_importer import import_health_triples_to_neo4j

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def load_semantic_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as stream:
        return json.load(stream)


def main() -> None:
    parser = argparse.ArgumentParser(description="Knowledge Retrieval CLI")
    parser.add_argument("--subject", type=str, help="Subject to query")
    parser.add_argument("--object", type=str, help="Object to query")
    parser.add_argument(
        "--semantic-json",
        type=str,
        help="Path to Semantic Extraction JSON file",
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug output")
    parser.add_argument(
        "--adapter",
        choices=["local_csv", "neo4j"],
        default="local_csv",
        help="Knowledge adapter to query",
    )
    parser.add_argument(
        "--import-to-neo4j",
        action="store_true",
        help="Import normalized CSV interaction data into Neo4j",
    )
    parser.add_argument(
        "--import-food-drug-conflicts-to-neo4j",
        action="store_true",
        help="Import food_drug_conflicts.csv into Neo4j AuraDB",
    )
    parser.add_argument(
        "--clear-existing",
        action="store_true",
        help="Clear existing Neo4j graph data before import",
    )
    args = parser.parse_args()

    if args.import_to_neo4j:
        import_result = import_health_triples_to_neo4j(clear_existing=args.clear_existing)
        print(json.dumps(import_result, ensure_ascii=False, indent=2))
        return

    if args.import_food_drug_conflicts_to_neo4j:
        import_result = import_food_drug_conflicts_to_neo4j(
            clear_existing=args.clear_existing
        )
        print(json.dumps(import_result, ensure_ascii=False, indent=2))
        return

    extracted_information = {"entities": {}, "label_information": {}}
    if args.semantic_json:
        payload = load_semantic_json(Path(args.semantic_json))
        extracted_information = payload.get("extracted_information") or payload.get("semantic_result", {}).get("extracted_information") or {}

    if args.subject:
        extracted_information = {
            "entities": {
                "products": [args.subject],
                "ingredients": [args.subject],
            },
            "label_information": {
                "active_or_key_ingredients": [args.subject],
                "ingredients": [args.subject],
            },
        }

    if args.object:
        extracted_information.setdefault("entities", {})
        extracted_information["entities"]["drugs"] = [args.object]
        extracted_information["entities"]["foods"] = [args.object]
        extracted_information["entities"]["supplements"] = [args.object]

    result = retrieve_health_interactions(
        extracted_information=extracted_information,
        adapter_name=args.adapter,
        save_outputs=True,
        debug=args.debug,
    )

    fallback = result.get("fallback") or {}
    if fallback.get("used"):
        print("Neo4j unavailable. Falling back to Local CSV.")

    print("Query:")
    print(result.get("query", {}))
    print(f"Found: {len(result.get('interaction_results', []))}")
    for item in result.get("interaction_results", []):
        print(
            f"- {item['subject']} vs {item['object']} [{item['predicate']} | {item['severity']}] {item['reason_mechanism']}"
        )
    output_file = result.get("output_file")
    if output_file:
        print(f"JSON output: {output_file}")


if __name__ == "__main__":
    main()
