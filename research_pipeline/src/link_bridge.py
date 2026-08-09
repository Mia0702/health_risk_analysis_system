from __future__ import annotations

from src.tool_importer import load_tool_function

# 與 line_demo_app/report_agent.py 的 NEEDS_RETAKE_MARKER 相同慣例：把
# link_tool 實際的 failure_category（fetch_failed／content_extraction_empty／
# 其他）與原始訊息，編碼進 RuntimeError 訊息字串裡，讓上層（report_agent.py）
# 可以依失敗類型顯示不同文案，不會被 research_pipeline_service.py 的
# "except RuntimeError" 一律吃成同一句「網頁無法開啟」。
LINK_FAILURE_CATEGORY_MARKER = "__LINK_FAILURE_CATEGORY__"


def run_link_tool(url: str) -> dict:
    analyze_link = load_tool_function("link_tool")
    return analyze_link(url=url, save_outputs=True)


def extract_text_from_link_tool_result(result: dict) -> str:
    if isinstance(result, dict) and result.get("status") == "failed":
        error = result.get("error") or {}
        failure_category = error.get("failure_category") or error.get("type") or "unknown_error"
        original_message = error.get("message") or "link_tool failed without a message."
        raise RuntimeError(f"{LINK_FAILURE_CATEGORY_MARKER}:{failure_category}:{original_message}")

    try:
        extracted_text = result["content"]["text"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "link_tool output format is invalid: expected result['content']['text']."
        ) from exc

    if not isinstance(extracted_text, str) or not extracted_text.strip():
        raise RuntimeError(
            "link_tool output format is invalid: result['content']['text'] must be a non-empty string."
        )

    return extracted_text
