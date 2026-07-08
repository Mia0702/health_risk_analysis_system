from __future__ import annotations

from datetime import datetime

from config.settings import ENABLE_NEO4J_FALLBACK_TO_LOCAL_CSV, OUTPUT_DIR
from .adapters.factory import create_knowledge_adapter
from .adapters.local_csv_adapter import LocalCsvAdapter
from .adapters.neo4j_adapter import KnowledgeAdapterUnavailable
from .interaction_checker import check_interactions
from .query_builder import normalize_semantic_input
from .result_formatter import build_knowledge_result

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


FALLBACK_WARNING = "Neo4j 知識圖譜暫時無法使用，已改用本地 CSV 知識庫。"


def _run_with_adapter(normalized_input: dict, adapter_name: str, debug: bool) -> dict:
    adapter = create_knowledge_adapter(adapter_name)
    try:
        return check_interactions(normalized_input, adapter=adapter, debug=debug)
    finally:
        close = getattr(adapter, "close", None)
        if callable(close):
            close()


def retrieve_health_interactions(
    extracted_information: dict,
    adapter_name: str = "local_csv",
    save_outputs: bool = True,
    fallback_to_local_csv: bool = ENABLE_NEO4J_FALLBACK_TO_LOCAL_CSV,
    debug: bool = False,
) -> dict:
    try:
        normalized_input = normalize_semantic_input(extracted_information)
        fallback = None
        warnings = None
        result_adapter_name = adapter_name

        try:
            result_data = _run_with_adapter(normalized_input, adapter_name, debug)
        except (KnowledgeAdapterUnavailable, NotImplementedError, ConnectionError) as exc:
            if adapter_name == "neo4j" and fallback_to_local_csv:
                result_data = check_interactions(
                    normalized_input,
                    adapter=LocalCsvAdapter(),
                    debug=debug,
                )
                fallback = {
                    "used": True,
                    "from": "neo4j",
                    "to": "local_csv",
                    "reason": str(exc),
                }
                warnings = [FALLBACK_WARNING]
                result_adapter_name = "local_csv_fallback"
            else:
                return {
                    "status": "failed",
                    "knowledge_status": "unavailable",
                    "error": {
                        "stage": "knowledge_retrieval",
                        "message": str(exc),
                    },
                    "warnings": [
                        "Knowledge Retrieval adapter is unavailable."
                    ],
                }

        result = build_knowledge_result(
            query=result_data["query"],
            interaction_results=result_data["interaction_results"],
            warnings=warnings,
            adapter_name=result_adapter_name,
            fallback=fallback,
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
    except Exception as exc:
        if adapter_name == "neo4j" and fallback_to_local_csv:
            try:
                normalized_input = normalize_semantic_input(extracted_information)
                result_data = check_interactions(
                    normalized_input,
                    adapter=LocalCsvAdapter(),
                    debug=debug,
                )
                return build_knowledge_result(
                    query=result_data["query"],
                    interaction_results=result_data["interaction_results"],
                    warnings=[FALLBACK_WARNING],
                    adapter_name="local_csv_fallback",
                    fallback={
                        "used": True,
                        "from": "neo4j",
                        "to": "local_csv",
                        "reason": str(exc),
                    },
                )
            except Exception:
                pass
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
