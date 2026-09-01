"""RA-3 Section 3 — Image Domain Gate 的 visual_domain_hint 稽核與修復。

Root cause：research_pipeline/line_demo_app 過去只拿得到 OCR 純文字
（image_bridge.extract_text_from_image_tool_result() 只讀 result["ocr_
result"]["text"]），完全沒有場景語意，導致「美甲／家具」這類沒有食品／
保健食品文字的照片無法被正確判斷成非領域圖片。本檔案驗證：同一次既有的
OpenAI Vision 呼叫（不新增第二次 API call）現在會一併回傳 visual_domain
場景分類，且「畫面沒有文字」不再被誤判成「圖片無法讀取」而整批遺失資訊。
"""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.vision_schemas import VisionOcrResult
from src.openai_vision_engine import extract_ocr_items_from_openai_vision
from src.image_analysis_service import _analyze_openai_vision


def _fake_vision_result(**overrides) -> VisionOcrResult:
    defaults = dict(
        text="", is_readable=True, quality_issue="none", quality_note=None,
        visual_domain="clearly_non_product", visual_domain_reason="畫面是美甲照片，沒有食品或保健食品相關標示",
    )
    defaults.update(overrides)
    return VisionOcrResult(**defaults)


def test_schema_accepts_visual_domain_fields():
    result = _fake_vision_result()
    assert result.visual_domain == "clearly_non_product"
    assert "美甲" in result.visual_domain_reason


def test_extract_ocr_items_preserves_visual_domain_even_with_empty_text():
    with patch(
        "src.openai_vision_engine.extract_text_with_openai_vision",
        return_value=_fake_vision_result(text=""),
    ):
        items = extract_ocr_items_from_openai_vision("fake_path.jpg")
    assert len(items) == 1
    assert items[0]["text"] == ""
    assert items[0]["visual_domain"] == "clearly_non_product"
    assert items[0]["visual_domain_reason"]


def test_empty_text_but_readable_image_does_not_trigger_needs_retake():
    with patch(
        "src.image_analysis_service.extract_ocr_items_from_image",
        return_value=[{
            "text": "", "confidence": None, "is_readable": True,
            "quality_issue": "none", "quality_note": None,
            "visual_domain": "clearly_non_product",
            "visual_domain_reason": "風景照片，沒有商品或包裝",
        }],
    ):
        payload = _analyze_openai_vision("fake_path.jpg", save_outputs=False)
    assert payload["status"] == "success"
    assert payload["ocr_result"]["text"] == ""
    assert payload["visual_domain_hint"] == {
        "domain": "clearly_non_product", "reason": "風景照片，沒有商品或包裝",
    }


def test_genuinely_unreadable_image_still_needs_retake():
    """既有行為不得 regression：真正的品質問題（反光/模糊/過暗/截斷）
    仍必須是 needs_retake，不能因為本輪修正而被 visual_domain 蓋過去。"""
    with patch(
        "src.image_analysis_service.extract_ocr_items_from_image",
        return_value=[{
            "text": "", "confidence": None, "is_readable": False,
            "quality_issue": "blurry", "quality_note": "整張照片模糊看不清楚",
            "visual_domain": "uncertain", "visual_domain_reason": None,
        }],
    ):
        payload = _analyze_openai_vision("fake_path.jpg", save_outputs=False)
    assert payload["status"] == "needs_retake"
    assert payload["quality_issue"] == "blurry"


def test_supplement_photo_with_text_still_returns_domain_hint():
    with patch(
        "src.image_analysis_service.extract_ocr_items_from_image",
        return_value=[{
            "text": "營養標示\n成分：魚油", "confidence": None, "is_readable": True,
            "quality_issue": "none", "quality_note": None,
            "visual_domain": "supplement_or_food", "visual_domain_reason": "包裝上有營養標示與成分表",
        }],
    ):
        payload = _analyze_openai_vision("fake_path.jpg", save_outputs=False)
    assert payload["status"] == "success"
    assert payload["visual_domain_hint"]["domain"] == "supplement_or_food"
    assert "魚油" in payload["ocr_result"]["text"]
