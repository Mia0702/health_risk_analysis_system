import pytest

from src.image_bridge import extract_text_from_image_tool_result
from src.link_bridge import extract_text_from_link_tool_result
from src.speech_bridge import extract_text_from_speech_tool_result
from src.text_bridge import extract_text_from_text_tool_result


def test_text_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_text_tool_result({})


def test_image_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_image_tool_result({})


def test_speech_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_speech_tool_result({})


def test_link_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_link_tool_result({})


def test_link_bridge_preserves_failure_category_on_failed_payload():
    """P0 迴歸：link_tool 回傳失敗 payload 時，link_bridge 必須把
    failure_category（fetch_failed／content_extraction_empty）保留在
    RuntimeError 訊息裡，不得被泛化成同一句「output format is invalid」，
    否則上層（report_agent.py）無法區分「網頁無法開啟」與「抓到了但抽不出
    內容」這兩種完全不同的情境。
    """
    from src.link_bridge import LINK_FAILURE_CATEGORY_MARKER

    failed_payload = {
        "status": "failed",
        "error": {
            "type": "http_status_error",
            "failure_category": "fetch_failed",
            "message": "HTTP request failed with status code 403.",
        },
    }

    with pytest.raises(RuntimeError) as exc_info:
        extract_text_from_link_tool_result(failed_payload)

    message = str(exc_info.value)
    assert LINK_FAILURE_CATEGORY_MARKER in message
    assert "fetch_failed" in message


def test_link_bridge_extracts_text_with_brand_and_product_prefix_for_downstream_retrieval():
    """測項 11：link_tool 成功辨識出品牌／商品名稱時，最終 text 必須包含
    明確的「品牌：」「商品名稱：」行，確保這段文字送進既有 semantic
    extraction／product retrieval 流程時，能被正確辨識出品牌與產品名稱
    （不在 link_tool 裡另外實作一套產品資料庫查詢，沿用既有流程）。
    """
    success_payload = {
        "status": "success",
        "content": {
            "final_url": "https://example.com/product",
            "title": "測試頂級魚油",
            "text": "品牌：測試生醫\n商品名稱：測試頂級魚油(旗艦加大120粒)\n\n本產品採用高濃度Omega-3配方。",
            "extraction_method": "trafilatura_precision",
            "extraction_status": "success",
            "brand_name": "測試生醫",
            "product_name": "測試頂級魚油(旗艦加大120粒)",
            "sku": None,
        },
    }

    text = extract_text_from_link_tool_result(success_payload)

    assert "品牌：測試生醫" in text
    assert "商品名稱：測試頂級魚油(旗艦加大120粒)" in text
