from __future__ import annotations

from config.settings import DEFAULT_IMAGE_ENGINE
from src.tool_importer import load_tool_function


def run_image_tool(
    image_path: str,
    engine: str = DEFAULT_IMAGE_ENGINE,
    save_outputs: bool = True,
) -> dict:
    analyze_image = load_tool_function("image_tool")
    return analyze_image(
        image_path=image_path,
        engine=engine,
        save_outputs=save_outputs,
    )


def extract_text_from_image_tool_result(result: dict) -> str:
    if result.get("status") == "needs_retake":
        raise RuntimeError(
            f"__NEEDS_RETAKE__:{result.get('quality_issue', 'unknown')}:{result.get('quality_note', '')}"
        )
    if result.get("status") == "failed":
        error_message = result.get("error_message") or result.get("error", {}).get(
            "message"
        )
        raise RuntimeError(
            "image_tool execution failed before usable OCR text was produced"
            + (f": {error_message}" if error_message else ".")
        )

    try:
        extracted_text = result["ocr_result"]["text"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "image_tool output format is invalid: expected result['ocr_result']['text']."
        ) from exc

    if not isinstance(extracted_text, str) or not extracted_text.strip():
        raise RuntimeError(
            "image_tool output format is invalid: result['ocr_result']['text'] must be a non-empty string."
        )

    return extracted_text


def extract_visual_domain_hint_from_image_tool_result(result: dict) -> dict | None:
    """RA-3 Section 3：取出 image_tool 這次分析（同一次既有的 Vision 呼叫，
    見 image_tool/src/openai_vision_engine.py）附帶的場景分類 hint
    （{"domain", "reason"}），純讀取、不重新呼叫任何 API、不拋例外——
    找不到就回傳 None，讓呼叫端（line_demo_app 的 Pending Bundle domain
    gate）可以安全地把它當成「這次沒有場景 hint 可用」處理，不影響既有
    extract_text_from_image_tool_result() 的既有錯誤行為（那個函式在
    OCR 文字為空時仍然維持既有的 raise，本函式是額外、平行的唯讀查詢）。
    """
    if not isinstance(result, dict):
        return None
    hint = result.get("visual_domain_hint")
    if not isinstance(hint, dict) or not hint.get("domain"):
        return None
    return {"domain": hint.get("domain"), "reason": hint.get("reason")}
