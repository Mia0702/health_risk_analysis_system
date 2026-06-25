from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.knowledge_retrieval_service import retrieve_health_interactions
from src.query_builder import build_knowledge_query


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
    args = parser.parse_args()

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
        adapter_name="local_csv",
        save_outputs=True,
        debug=args.debug,
    )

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
