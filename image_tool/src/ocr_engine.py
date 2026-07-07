"""OCR engine module.

負責：
- 使用 EasyOCR 進行文字辨識
- 將 OCR 結果整理成文字與信心分數
- 提供專案統一的 text/confidence 格式
"""

from pathlib import Path
import easyocr
from config.settings import OCR_LANGUAGES, USE_GPU

_reader = None


def _get_ocr_reader():
    global _reader
    if _reader is None:
        _reader = easyocr.Reader(OCR_LANGUAGES, gpu=USE_GPU)
    return _reader


def _extract_ocr_items_with_easyocr(image_path: str) -> list[dict]:
    reader = _get_ocr_reader()
    image_path = str(Path(image_path))
    ocr_results = reader.readtext(image_path, detail=1, paragraph=False)

    items = []
    for result in ocr_results:
        if len(result) >= 3:
            _, text, confidence = result
            text_value = str(text).strip()
            try:
                confidence_value = float(confidence)
            except (ValueError, TypeError):
                confidence_value = 0.0
            if text_value:
                items.append({"text": text_value, "confidence": confidence_value})

    return items


def extract_ocr_items_from_image(image_path: str, engine: str = "easyocr") -> list[dict]:
    """Extract OCR items from image using the selected engine."""
    if engine == "easyocr":
        return _extract_ocr_items_with_easyocr(image_path)
    if engine == "openai_vision":
        from src.openai_vision_engine import extract_ocr_items_from_openai_vision

        return extract_ocr_items_from_openai_vision(image_path)
    raise ValueError(f"Unsupported engine: {engine}")


def extract_text_from_image(image_path: str, engine: str = "easyocr") -> str:
    """Extract only the text content from OCR items."""
    items = extract_ocr_items_from_image(image_path, engine=engine)
    if not items:
        return ""
    return "\n".join(item["text"] for item in items if item["text"])
