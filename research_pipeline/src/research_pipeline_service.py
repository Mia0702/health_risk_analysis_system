from __future__ import annotations

from datetime import datetime

from src.image_bridge import extract_text_from_image_tool_result, run_image_tool
from src.claim_detection_bridge import run_claim_detection
from src.link_bridge import extract_text_from_link_tool_result, run_link_tool
from src.link_embedded_image_bridge import analyze_link_embedded_images
from src.output_handler import save_pipeline_json
from src.pipeline_input_validator import validate_pipeline_input
from src.result_formatter import (
    build_pipeline_failed_payload,
    build_pipeline_success_payload,
)
from src.semantic_bridge import (
    SOURCE_TOOL_BY_INPUT_TYPE,
    SOURCE_TYPE_BY_INPUT_TYPE,
    run_semantic_extraction,
)
from src.knowledge_bridge import run_knowledge_retrieval
from src.semantic_result_merger import merge_link_text_and_image_semantics
from src.speech_bridge import extract_text_from_speech_tool_result, run_speech_tool
from src.text_bridge import extract_text_from_text_tool_result, run_text_tool

TOOL_NAME_BY_INPUT_TYPE = {
    "text": "text_tool",
    "image": "image_tool",
    "speech": "speech_tool",
    "link": "link_tool",
}

BRIDGE_BY_INPUT_TYPE = {
    "text": (run_text_tool, extract_text_from_text_tool_result, "text"),
    "image": (run_image_tool, extract_text_from_image_tool_result, "image_path"),
    "speech": (run_speech_tool, extract_text_from_speech_tool_result, "audio_path"),
    "link": (run_link_tool, extract_text_from_link_tool_result, "url"),
}


def _stage_for_error(input_type: str, default_stage: str) -> str:
    return TOOL_NAME_BY_INPUT_TYPE.get(input_type, default_stage)


def run_research_pipeline(
    input_type: str,
    text: str | None = None,
    image_path: str | None = None,
    audio_path: str | None = None,
    url: str | None = None,
    include_link_images: bool = False,
    include_knowledge_retrieval: bool = False,
    include_claim_detection: bool = True,
    knowledge_adapter: str = "local_csv",

    save_outputs: bool = True,
    output_stem: str | None = None,
    progress_callback=None,
) -> dict:
    original_input = {}
    analysis_text = ""
    claim_detection_stage = {
        "enabled": False,
        "status": "disabled",
        "result": None,
        "error": None,
    }

    try:
        normalized_input = validate_pipeline_input(
            input_type=input_type,
            text=text,
            image_path=image_path,
            audio_path=audio_path,
            url=url,
        )
        original_input = {
            key: value for key, value in normalized_input.items() if key != "input_type"
        }

        run_tool, extract_text, value_key = BRIDGE_BY_INPUT_TYPE[input_type]
        if progress_callback:
            progress_callback("tool_started", TOOL_NAME_BY_INPUT_TYPE[input_type])
        tool_result = run_tool(normalized_input[value_key])
        analysis_text = extract_text(tool_result)
        if progress_callback:
            progress_callback("tool_completed", TOOL_NAME_BY_INPUT_TYPE[input_type])

        if progress_callback:
            progress_callback("semantic_started", "semantic_extraction")
        semantic_result = run_semantic_extraction(
            text=analysis_text,
            source_tool=SOURCE_TOOL_BY_INPUT_TYPE[input_type],
            source_type=SOURCE_TYPE_BY_INPUT_TYPE[input_type],
        )
        if progress_callback:
            progress_callback("semantic_completed", "semantic_extraction")

        claim_detection_stage = {
            "enabled": False,
            "status": "disabled",
            "result": None,
            "error": None,
        }
        if include_claim_detection:
            try:
                if progress_callback:
                    progress_callback("claim_detection_started", "Claim Keyword Detection enabled.")
                claim_detection_result = run_claim_detection(analysis_text)
                claim_detection_stage = {
                    "enabled": True,
                    "status": claim_detection_result.get("claim_keyword_status", "not_found"),
                    "result": claim_detection_result,
                    "error": None,
                }
                if progress_callback:
                    found = len(claim_detection_result.get("matches", []))
                    progress_callback(
                        "claim_detection_completed",
                        f"Claim Keyword Detection complete. Matches found: {found}",
                    )
            except Exception as exc:
                claim_detection_stage = {
                    "enabled": True,
                    "status": "failed",
                    "result": None,
                    "error": {
                        "type": "claim_detection_error",
                        "message": str(exc),
                    },
                }
                if progress_callback:
                    progress_callback(
                        "claim_detection_failed",
                        f"Claim Keyword Detection failed: {str(exc)}. Continuing pipeline.",
                    )

        link_embedded_image_stage = None
        combined_semantic_result = None

        if input_type == "link":
            if include_link_images:
                embedded_images = tool_result.get("embedded_images")
                if not isinstance(embedded_images, list):
                    embedded_images = []

                if progress_callback:
                    progress_callback("link_images_enabled", "Embedded image analysis enabled")
                    progress_callback(
                        "candidate_images_found",
                        f"Candidate images found: {len(embedded_images)}",
                    )

                embedded_payload = analyze_link_embedded_images(
                    embedded_images=embedded_images,
                    save_outputs=save_outputs,
                    progress_callback=progress_callback,
                )
                candidate_images_considered = len(embedded_payload["selected_images"])
                attempted_count = embedded_payload.get("candidate_images_attempted", 0)
                successful_count = embedded_payload.get(
                    "successful_image_semantic_results", 0
                )
                if progress_callback:
                    progress_callback(
                        "candidate_images_considered",
                        f"Candidate images considered: {candidate_images_considered}",
                    )
                    progress_callback(
                        "merge_started",
                        "Merging link text and embedded image semantic results...",
                    )

                combined_semantic_result = merge_link_text_and_image_semantics(
                    link_text_semantic_result=semantic_result,
                    embedded_image_semantic_results=embedded_payload["image_analysis_results"],
                )

                if progress_callback:
                    progress_callback("merge_completed", "Merge complete.")

                link_embedded_image_stage = {
                    "enabled": True,
                    "candidate_images_found": len(embedded_images),
                    "candidate_images_considered": candidate_images_considered,
                    "candidate_images_attempted": attempted_count,
                    "successful_image_semantic_results": successful_count,
                    "image_analysis_results": embedded_payload["image_analysis_results"],
                    "skipped_or_low_value_images": embedded_payload.get(
                        "skipped_or_low_value_images", []
                    ),
                    "failed_images": embedded_payload["failed_images"],
                }
            else:
                link_embedded_image_stage = {"enabled": False}
                combined_semantic_result = None

        knowledge_retrieval_stage = {
            "enabled": False,
            "status": "disabled",
            "result": None,
            "error": None,
        }
        if include_knowledge_retrieval:
            knowledge_input = combined_semantic_result if combined_semantic_result is not None else semantic_result
            try:
                if progress_callback:
                    progress_callback("knowledge_started", "Knowledge Retrieval enabled.")
                    progress_callback("knowledge_normalizing", "Normalizing semantic result...")
                    progress_callback("knowledge_running", "Running Knowledge Retrieval...")

                knowledge_retrieval_result = run_knowledge_retrieval(
                    semantic_input=knowledge_input,
                    adapter_name=knowledge_adapter,
                    save_outputs=save_outputs,
                )

                knowledge_retrieval_stage = {
                    "enabled": True,
                    "status": knowledge_retrieval_result.get("knowledge_status", "unavailable"),
                    "result": knowledge_retrieval_result,
                    "error": None,
                }

                if knowledge_retrieval_stage["status"] == "partial":
                    if progress_callback:
                        progress_callback(
                            "knowledge_completed",
                            f"Knowledge Retrieval complete. Interactions found: {len(knowledge_retrieval_result.get('interaction_results', []))}",
                        )
                elif knowledge_retrieval_stage["status"] == "not_found":
                    if progress_callback:
                        progress_callback(
                            "knowledge_completed",
                            "Knowledge Retrieval complete. No interaction found. This does not mean the input is safe.",
                        )
                else:
                    if progress_callback:
                        progress_callback("knowledge_completed", "Knowledge Retrieval complete.")
            except Exception as exc:
                knowledge_retrieval_stage = {
                    "enabled": True,
                    "status": "failed",
                    "result": None,
                    "error": {
                        "type": "knowledge_retrieval_error",
                        "message": str(exc),
                    },
                }
                if progress_callback:
                    progress_callback(
                        "knowledge_failed",
                        f"Knowledge Retrieval failed: {str(exc)}. Continuing pipeline without knowledge result.",
                    )
        else:
            knowledge_retrieval_stage = {
                "enabled": False,
                "status": "disabled",
                "result": None,
                "error": None,
            }

        payload = build_pipeline_success_payload(
            input_type=input_type,
            original_input=original_input,
            tool_name=TOOL_NAME_BY_INPUT_TYPE[input_type],
            tool_result=tool_result,
            analysis_text=analysis_text,
            semantic_result=semantic_result,
            include_link_images=include_link_images,
            include_knowledge_retrieval=include_knowledge_retrieval,
            include_claim_detection=include_claim_detection,
            knowledge_adapter=knowledge_adapter,
            link_embedded_image_stage=link_embedded_image_stage,
            combined_semantic_result=combined_semantic_result,
            knowledge_retrieval_stage=knowledge_retrieval_stage,
            claim_detection_stage=claim_detection_stage,
            pipeline_json_file=None,
        )

        if save_outputs:
            resolved_output_stem = output_stem or (
                f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{input_type}"
            )
            output_file = save_pipeline_json(
                output_stem=resolved_output_stem,
                payload=payload,
            )
            payload["outputs"]["pipeline_json_file"] = output_file
            save_pipeline_json(output_stem=resolved_output_stem, payload=payload)
            if progress_callback:
                progress_callback("output_saved", output_file)

        return payload

    except ValueError as exc:
        return build_pipeline_failed_payload(
            input_type=input_type,
            original_input=original_input,
            stage="input_validation",
            error_type="validation_error",
            message=str(exc),
            claim_detection_stage=claim_detection_stage,
        )
    except RuntimeError as exc:
        if include_claim_detection and claim_detection_stage.get("enabled") is False:
            claim_detection_stage = _build_claim_detection_stage_for_failure(
                analysis_text=analysis_text,
                original_input=original_input,
            )
        return build_pipeline_failed_payload(
            input_type=input_type,
            original_input=original_input,
            stage=_stage_for_error(input_type, "pipeline"),
            error_type="tool_execution_error",
            message=str(exc),
            claim_detection_stage=claim_detection_stage,
        )
    except Exception as exc:
        if include_claim_detection and claim_detection_stage.get("enabled") is False:
            claim_detection_stage = _build_claim_detection_stage_for_failure(
                analysis_text=analysis_text,
                original_input=original_input,
            )
        return build_pipeline_failed_payload(
            input_type=input_type,
            original_input=original_input,
            stage=_stage_for_error(input_type, "pipeline"),
            error_type="tool_execution_error",
            message=str(exc),
            claim_detection_stage=claim_detection_stage,
        )


def _build_claim_detection_stage_for_failure(
    analysis_text: str,
    original_input: dict,
) -> dict:
    fallback_text = analysis_text
    if not fallback_text and isinstance(original_input, dict):
        for key in ("text", "url", "image_path", "audio_path"):
            value = original_input.get(key)
            if isinstance(value, str) and value.strip():
                fallback_text = value
                break

    try:
        claim_detection_result = run_claim_detection(fallback_text)
        return {
            "enabled": True,
            "status": claim_detection_result.get("claim_keyword_status", "not_found"),
            "result": claim_detection_result,
            "error": None,
        }
    except Exception as claim_exc:
        return {
            "enabled": True,
            "status": "failed",
            "result": None,
            "error": {
                "type": "claim_detection_error",
                "message": str(claim_exc),
            },
        }
