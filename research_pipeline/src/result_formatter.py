from __future__ import annotations


def build_pipeline_success_payload(
    input_type: str,
    original_input: dict,
    tool_name: str,
    tool_result: dict,
    analysis_text: str,
    semantic_result: dict,
    include_link_images: bool = False,
    include_knowledge_retrieval: bool = False,
    link_embedded_image_stage: dict | None = None,
    combined_semantic_result: dict | None = None,
    knowledge_retrieval_stage: dict | None = None,
    product_retrieval_stage: dict | None = None,
    pipeline_json_file: str | None = None,
) -> dict:
    payload = {
        "status": "success",
        "pipeline": {
            "name": "research_pipeline_v2",
            "input_type": input_type,
            "include_link_images": include_link_images,
            "include_knowledge_retrieval": include_knowledge_retrieval,
        },
        "original_input": original_input,
        "tool_stage": {
            "tool_name": tool_name,
            "tool_result": tool_result,
            "analysis_text": analysis_text,
        },
        "semantic_extraction_stage": {
            "semantic_result": semantic_result,
        },
        "outputs": {
            "pipeline_json_file": pipeline_json_file,
        },
    }

    payload["link_embedded_image_stage"] = (
        link_embedded_image_stage if link_embedded_image_stage is not None else {"enabled": False}
    )
    payload["combined_semantic_result"] = combined_semantic_result
    payload["knowledge_retrieval_stage"] = (
        knowledge_retrieval_stage if knowledge_retrieval_stage is not None else {"enabled": False}
    )
    payload["product_retrieval_stage"] = (
        product_retrieval_stage if product_retrieval_stage is not None else {"status": "skipped"}
    )

    return payload


def build_pipeline_failed_payload(
    input_type: str,
    original_input: dict,
    stage: str,
    error_type: str,
    message: str,
) -> dict:
    return {
        "status": "failed",
        "pipeline": {
            "name": "research_pipeline_v2",
            "input_type": input_type,
        },
        "original_input": original_input,
        "error": {
            "stage": stage,
            "type": error_type,
            "message": message,
        },
    }
