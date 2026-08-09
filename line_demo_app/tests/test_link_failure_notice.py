"""P0 迴歸測試：連結分析失敗訊息必須依 failure_category 區分，不得一律顯示
「網頁無法開啟或內容不支援解析」這句過度模糊的文案。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from report_agent import build_failure_notice, LINK_FAILURE_CATEGORY_MARKER


def _failed_pipeline_result(message: str) -> dict:
    return {
        "status": "failed",
        "error": {
            "stage": "link_tool",
            "type": "tool_execution_error",
            "message": message,
        },
    }


def test_fetch_failed_shows_network_unavailable_message():
    message = f"{LINK_FAILURE_CATEGORY_MARKER}:fetch_failed:HTTP request failed with status code 403."
    notice = build_failure_notice(_failed_pipeline_result(message))

    assert "目前無法讀取這個網頁" in notice
    assert "暫時無法擷取足夠的商品內容" not in notice


def test_content_extraction_empty_shows_partial_read_message():
    """測項 12：URL 擷取空白時（HTTP 已成功，正文萃取拿不到內容），改用
    新的文案，不得顯示成「網頁無法開啟」。
    """
    message = f"{LINK_FAILURE_CATEGORY_MARKER}:content_extraction_empty:Unable to extract enough readable page content."
    notice = build_failure_notice(_failed_pipeline_result(message))

    assert "已成功讀取網頁" in notice
    assert "暫時無法擷取足夠的商品內容" in notice
    assert "網頁無法開啟" not in notice


def test_unknown_failure_category_falls_back_to_generic_message():
    """沒有可辨識的 failure_category 時，維持原本保守的通用文案，不得誤判。"""
    notice = build_failure_notice(_failed_pipeline_result("some unexpected internal error"))

    assert "很抱歉，目前無法擷取這個網址的內容" in notice
