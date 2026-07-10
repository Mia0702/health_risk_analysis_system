from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.claim_keyword_converter import convert_claim_keywords_to_utf8_sig
from src.food_drug_conflict_importer import import_food_drug_conflicts_to_neo4j
from src.health_food_product_importer import import_health_food_products_to_neo4j
from src.health_food_product_query import query_health_food_product
from src.knowledge_retrieval_service import (
    detect_claim_keywords_from_text,
    retrieve_health_interactions,
)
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
        "--detect-claims",
        action="store_true",
        help="Detect suspicious claim keywords in input text",
    )
    parser.add_argument("--text", type=str, help="Text for claim keyword detection")
    parser.add_argument(
        "--convert-claim-keywords-to-utf8",
        action="store_true",
        help="Convert claim_keywords.csv to a UTF-8-SIG CSV copy",
    )
    parser.add_argument(
        "--overwrite-claim-keywords",
        action="store_true",
        help="Overwrite claim_keywords.csv with UTF-8-SIG after creating a backup",
    )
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
        "--import-health-food-products-to-neo4j",
        action="store_true",
        help="Import health_food_produce.csv into Neo4j AuraDB",
    )
    parser.add_argument(
        "--query-product",
        action="store_true",
        help="Query legal health food product records",
    )
    parser.add_argument("--product-name", type=str, help="Product name to query")
    parser.add_argument("--certificate-no", type=str, help="Certificate number to query")
    parser.add_argument("--company-name", type=str, help="Company name to query")
    parser.add_argument(
        "--build-canonical-dataset",
        action="store_true",
        help="Build canonical CSV dataset when a local normalizer is available",
    )
    parser.add_argument(
        "--clear-existing",
        action="store_true",
        help="Clear existing Neo4j graph data before import",
    )
    args = parser.parse_args()

    if args.convert_claim_keywords_to_utf8:
        result = convert_claim_keywords_to_utf8_sig(
            overwrite_original=args.overwrite_claim_keywords,
            backup_original=True,
        )
        print("Claim Keywords UTF-8 Conversion")
        print(f"Detected encoding: {result['detected_encoding']}")
        print(f"Rows: {result['row_count']}")
        print(f"Output: {result['output_path']}")
        if result.get("backup_path"):
            print(f"Backup: {result['backup_path']}")
        return

    if args.detect_claims:
        result = detect_claim_keywords_from_text(text=args.text or "", save_outputs=True)
        print("Claim Keyword Detection")
        print(f"Found: {len(result.get('matches', []))}")
        for item in result.get("matches", []):
            print(
                f"- {item['keyword']} [{item['risk_level']}] "
                f"{item['category']}: {item['reason']}"
            )
        output_file = result.get("output_file")
        if output_file:
            print(f"JSON output: {output_file}")
        return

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

    if args.import_health_food_products_to_neo4j:
        import_result = import_health_food_products_to_neo4j(
            clear_existing=args.clear_existing
        )
        print(json.dumps(import_result, ensure_ascii=False, indent=2))
        return

    if args.query_product:
        result = query_health_food_product(
            product_name=args.product_name,
            certificate_no=args.certificate_no,
            company_name=args.company_name,
            adapter=args.adapter,
        )
        print("Health Food Product Query")
        print(f"Status: {result.get('product_query_status')}")
        print(f"Found: {len(result.get('products', []))}")
        summary = result.get("summary", {})
        print(
            "Summary: "
            f"total={summary.get('total_found', 0)}, "
            f"valid={summary.get('valid_count', 0)}, "
            f"expired={summary.get('expired_count', 0)}, "
            f"revoked={summary.get('revoked_count', 0)}, "
            f"unknown={summary.get('unknown_count', 0)}"
        )
        for item in result.get("products", []):
            validity = item.get("certificate_validity", "unknown")
            prefix = "⚠ " if validity in {"expired", "revoked"} else "- "
            print(
                f"{prefix}{item['product_name']} [{item['certificate_no']}] "
                f"{item['company_name']} | 證況：{item.get('certificate_status', '')} "
                f"| 狀態：{validity} | 功效：{item.get('health_effect', '')}"
            )
        if result.get("warnings"):
            for warning in result["warnings"]:
                print(f"Warning: {warning}")
        if result.get("errors"):
            print(f"Error: {result['errors'][0]}")
        return

    if args.build_canonical_dataset:
        from src.csv_normalizer import build_canonical_dataset

        build_result = build_canonical_dataset()
        print(json.dumps(build_result, ensure_ascii=False, indent=2))
        return

    extracted_information = {"entities": {}, "label_information": {}}
    if args.semantic_json:
        payload = load_semantic_json(Path(args.semantic_json))
        extracted_information = (
            payload.get("extracted_information")
            or payload.get("semantic_result", {}).get("extracted_information")
            or {}
        )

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
            f"- {item['subject']} vs {item['object']} "
            f"[{item['predicate']} | {item['severity']}] "
            f"{item['reason_mechanism']}"
        )
    output_file = result.get("output_file")
    if output_file:
        print(f"JSON output: {output_file}")


if __name__ == "__main__":
    main()
