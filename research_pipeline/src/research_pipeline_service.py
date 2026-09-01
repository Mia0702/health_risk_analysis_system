from __future__ import annotations

from datetime import datetime

from src.image_bridge import (
    extract_text_from_image_tool_result,
    extract_visual_domain_hint_from_image_tool_result,
    run_image_tool,
)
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
from src.product_retrieval_bridge import (
    extract_brand_and_product,
    run_product_retrieval,
    run_similar_brand_candidate_search,
    run_product_lookup_by_stable_id,
    run_exact_product_ingredient_enrichment,
    run_profile_relevant_interaction_lookup,
    run_ingredient_effect_retrieval,
    run_registration_candidate_suggestion,
    run_universal_product_identity_resolution,
)
from src.semantic_result_merger import merge_link_text_and_image_semantics
from src.speech_bridge import extract_text_from_speech_tool_result, run_speech_tool
from src.text_bridge import extract_text_from_text_tool_result, run_text_tool

TOOL_NAME_BY_INPUT_TYPE = {
    "text": "text_tool",
    "image": "image_tool",
    "speech": "speech_tool",
    "link": "link_tool",
}

# 各輸入類型在 Debug Log 中對應的中文擷取階段名稱，圖片沿用「OCR」字樣。
OCR_STAGE_DEBUG_LABEL = {
    "text": "文字輸入擷取",
    "image": "OCR",
    "speech": "語音辨識",
    "link": "網頁擷取",
}


def _debug_log_ocr_stage(input_type: str, analysis_text: str) -> None:
    """輸出擷取階段（OCR／語音辨識／網頁擷取）的除錯資訊（需求規格書第 4 點）。"""
    banner = "=" * 26
    label = OCR_STAGE_DEBUG_LABEL.get(input_type, "OCR")
    print(f"\n{banner}\n【{label}】\n{banner}\n辨識出的完整文字：\n{analysis_text}\n")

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
    save_outputs: bool = True,
    output_stem: str | None = None,
    progress_callback=None,
) -> dict:
    original_input = {}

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
        _debug_log_ocr_stage(input_type, analysis_text)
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

        # Entity Extraction → Retriever（Supabase → Neo4j）：
        # 依新版查詢流程，品牌／產品名稱一旦被辨識出來，就要先查產品資料庫，
        # 而不是直接把語意萃取的結果丟給 LLM 去猜測產品資訊。
        brand_name, product_name = extract_brand_and_product(semantic_result, combined_semantic_result)
        banner = "=" * 26
        print(f"\n{banner}\n【Entity Extraction】\n{banner}\n辨識出的品牌：{brand_name}\n辨識出的產品：{product_name}\n")
        if progress_callback:
            progress_callback("product_retrieval_started", "Product retrieval (Supabase -> Neo4j) started.")
        try:
            product_retrieval_stage = run_product_retrieval(brand_name=brand_name, product_name=product_name)
        except Exception as exc:
            # P0（唯讀盤點已確認的單點故障）：單一 Product Retrieval 來源（目前是
            # Supabase）查詢時發生錯誤（例如資料表不存在，PGRST205）不得讓整條
            # pipeline crash——語意萃取已經成功，這筆結果必須保留，讓
            # registration_query 等意圖仍能進入 main.py::_build_outgoing_message()
            # 及其既有 fallback／TFDA 交叉核對流程（那幾個呼叫點各自已有 try/except，
            # 足以安全重試，不受這裡影響）。
            #
            # 沿用既有 product_retrieval_stage schema 裡本來就有的 "unavailable"
            # 狀態（見 knowledge_retrieval_service.py::retrieve_product_info() 全部
            # 來源都無法連線時的既有用法），下游 report_agent.py／templates.py
            # 已經知道怎麼處理這個狀態，不需要另外修改；額外附上 error_category
            # 供除錯與未來錯誤分類使用，不得把這類錯誤誤標成 "text_tool" 這種與
            # 實際失敗環節無關的 pipeline 階段名稱。
            print(f"[product_retrieval] 產品資料來源查詢發生錯誤，已降級為 unavailable（不中斷 pipeline）：{exc}")
            product_retrieval_stage = {
                "status": "unavailable",
                "source": None,
                "product": None,
                "query": {"brand_name": brand_name, "product_name": product_name},
                "attempted_sources": ["supabase(error)"],
                "message": "產品資料來源本次發生錯誤，暫時無法查證官方產品資料庫；語意萃取結果不受影響。",
                "error_category": "product_source_unavailable",
            }
        if progress_callback:
            progress_callback(
                "product_retrieval_completed",
                f"Product retrieval status: {product_retrieval_stage.get('status')}",
            )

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
            link_embedded_image_stage=link_embedded_image_stage,
            combined_semantic_result=combined_semantic_result,
            knowledge_retrieval_stage=knowledge_retrieval_stage,
            product_retrieval_stage=product_retrieval_stage,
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
        )
    except RuntimeError as exc:
        return build_pipeline_failed_payload(
            input_type=input_type,
            original_input=original_input,
            stage=_stage_for_error(input_type, "pipeline"),
            error_type="tool_execution_error",
            message=str(exc),
        )
    except Exception as exc:
        return build_pipeline_failed_payload(
            input_type=input_type,
            original_input=original_input,
            stage=_stage_for_error(input_type, "pipeline"),
            error_type="tool_execution_error",
            message=str(exc),
        )
