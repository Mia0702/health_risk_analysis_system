from __future__ import annotations

from datetime import datetime
import json

from config.settings import ENABLE_NEO4J_FALLBACK_TO_LOCAL_CSV, OUTPUT_DIR
from .adapters.factory import create_knowledge_adapter
from .adapters.local_csv_adapter import LocalCsvAdapter
from .claim_detector import detect_claim_keywords
from .adapters.neo4j_adapter import KnowledgeAdapterUnavailable
from .interaction_checker import check_interactions
from .query_builder import normalize_semantic_input
from .result_formatter import build_knowledge_result

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

FALLBACK_WARNING = (
    "Neo4j knowledge adapter is unavailable. Falling back to the local CSV knowledge base."
)


def _run_with_adapter(normalized_input: dict, adapter_name: str, debug: bool) -> dict:
    adapter = create_knowledge_adapter(adapter_name)
    try:
        return check_interactions(normalized_input, adapter=adapter, debug=debug)
    finally:
        close = getattr(adapter, "close", None)
        if callable(close):
            close()


def _failed_result(message: str, warning: str) -> dict:
    return {
        "status": "failed",
        "knowledge_status": "unavailable",
        "error": {
            "stage": "knowledge_retrieval",
            "message": message,
        },
        "warnings": [warning],
    }


def _save_result(result: dict) -> None:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = OUTPUT_DIR / f"{timestamp}_knowledge_retrieval_result.json"
    with output_path.open("w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    result["output_file"] = str(output_path)


def _save_claim_detection_result(result: dict) -> None:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = OUTPUT_DIR / f"{timestamp}_claim_detection_result.json"
    with output_path.open("w", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    result["output_file"] = str(output_path)


def detect_claim_keywords_from_text(text: str, save_outputs: bool = True) -> dict:
    try:
        result = detect_claim_keywords(text=text)
        if save_outputs:
            _save_claim_detection_result(result)
        return result
    except Exception as exc:
        return {
            "status": "failed",
            "claim_keyword_status": "failed",
            "input_text_length": len(str(text or "")),
            "matches": [],
            "summary": {
                "total_found": 0,
                "high_count": 0,
                "medium_count": 0,
                "low_count": 0,
                "max_risk_weight": 0,
            },
            "warnings": [
                "Claim keyword detection failed. The pipeline can continue without keyword signals.",
                "未命中或偵測失敗不代表內容完全沒有風險。",
            ],
            "error": {
                "stage": "claim_detection",
                "message": str(exc),
            },
        }


def _run_local_csv_fallback(
    normalized_input: dict,
    reason: str,
    debug: bool,
    save_outputs: bool,
) -> dict:
    result_data = check_interactions(
        normalized_input,
        adapter=LocalCsvAdapter(),
        debug=debug,
    )
    result = build_knowledge_result(
        query=result_data["query"],
        interaction_results=result_data["interaction_results"],
        warnings=[FALLBACK_WARNING],
        adapter_name="local_csv_fallback",
        fallback={
            "used": True,
            "from": "neo4j",
            "to": "local_csv",
            "reason": reason,
        },
    )
    result.update({key: result_data[key] for key in (
        "interaction_query_mode", "interaction_status", "related_results_available"
    ) if key in result_data})
    if save_outputs:
        _save_result(result)
    return result


def retrieve_health_interactions(
    extracted_information: dict,
    adapter_name: str = "local_csv",
    save_outputs: bool = True,
    fallback_to_local_csv: bool = ENABLE_NEO4J_FALLBACK_TO_LOCAL_CSV,
    debug: bool = False,
) -> dict:
    try:
        normalized_input = normalize_semantic_input(extracted_information)
        result_adapter_name = adapter_name

        try:
            result_data = _run_with_adapter(normalized_input, adapter_name, debug)
        except (KnowledgeAdapterUnavailable, NotImplementedError, ConnectionError) as exc:
            if adapter_name == "neo4j" and fallback_to_local_csv:
                return _run_local_csv_fallback(
                    normalized_input=normalized_input,
                    reason=str(exc),
                    debug=debug,
                    save_outputs=save_outputs,
                )
            return _failed_result(
                str(exc),
                "Knowledge Retrieval adapter is unavailable.",
            )

        result = build_knowledge_result(
            query=result_data["query"],
            interaction_results=result_data["interaction_results"],
            adapter_name=result_adapter_name,
        )
        result.update({key: result_data[key] for key in (
            "interaction_query_mode", "interaction_status", "related_results_available"
        ) if key in result_data})

        if save_outputs:
            _save_result(result)

        return result
    except FileNotFoundError as exc:
        return _failed_result(
            str(exc),
            "Knowledge Retrieval data source is unavailable. The pipeline can continue, but interaction results are incomplete.",
        )
    except Exception as exc:
        if adapter_name == "neo4j" and fallback_to_local_csv:
            try:
                normalized_input = normalize_semantic_input(extracted_information)
                return _run_local_csv_fallback(
                    normalized_input=normalized_input,
                    reason=str(exc),
                    debug=debug,
                    save_outputs=save_outputs,
                )
            except Exception:
                pass
        return _failed_result(
            str(exc),
            "Knowledge Retrieval failed unexpectedly. The pipeline can continue without knowledge results.",
        )
