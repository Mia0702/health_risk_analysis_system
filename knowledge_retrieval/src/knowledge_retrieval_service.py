from __future__ import annotations

from datetime import datetime

from config.settings import OUTPUT_DIR
from .adapters.local_csv_adapter import LocalCsvAdapter
from .adapters.neo4j_adapter import Neo4jAdapter
from .interaction_checker import check_interactions
from .query_builder import normalize_semantic_input
from .result_formatter import build_knowledge_result

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def _select_adapter(adapter_name: str):
    if adapter_name == "local_csv":
        return LocalCsvAdapter()
    if adapter_name == "neo4j":
        return Neo4jAdapter()
    raise ValueError(f"Unsupported adapter_name: {adapter_name}")


def retrieve_health_interactions(
    extracted_information: dict,
    adapter_name: str = "local_csv",
    save_outputs: bool = True,
    debug: bool = False,
) -> dict:
    try:
        normalized_input = normalize_semantic_input(extracted_information)
        adapter = _select_adapter(adapter_name)
        result_data = check_interactions(normalized_input, adapter=adapter, debug=debug)
        result = build_knowledge_result(
            query=result_data["query"],
            interaction_results=result_data["interaction_results"],
        )

        if save_outputs:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = OUTPUT_DIR / f"{timestamp}_knowledge_retrieval_result.json"
            with output_path.open("w", encoding="utf-8") as stream:
                import json

                json.dump(result, stream, ensure_ascii=False, indent=2)
            result["output_file"] = str(output_path)

        return result
    except FileNotFoundError as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval data source is unavailable. The pipeline can continue, but interaction results are incomplete."
            ],
        }
    except NotImplementedError as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval adapter is not available in this version."
            ],
        }
    except Exception as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval failed unexpectedly. The pipeline can continue without knowledge results."
            ],
        }
