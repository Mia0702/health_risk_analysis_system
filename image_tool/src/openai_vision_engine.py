"""OpenAI Vision engine module.

負責：
- 讀取本地圖片
- 將圖片轉為 base64 data URL
- 呼叫 OpenAI Responses API
- 取得模型輸出並轉成專案標準 OCR item 格式
"""

import base64
import os
import time
from pathlib import Path
from src.vision_schemas import VisionOcrResult

from dotenv import load_dotenv
from openai import OpenAI
from config.settings import (
    OPENAI_IMAGE_DETAIL,
    OPENAI_VISION_MODEL,
    OPENAI_VISION_PROMPT,
)

CURRENT_FILE = Path(__file__).resolve()
MODULE_ROOT = CURRENT_FILE.parents[1]
PROJECT_ROOT = CURRENT_FILE.parents[2]

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(MODULE_ROOT / ".env", override=False)


def _get_openai_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise EnvironmentError("未找到 OPENAI_API_KEY，無法使用 openai_vision 引擎。")

    return OpenAI()


def _get_image_mime_type(image_path: str) -> str:
    suffix = Path(image_path).suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    if suffix == ".webp":
        return "image/webp"
    raise ValueError("OpenAI Vision 目前僅支援 JPEG、PNG 與 WEBP。")


def _build_data_url(image_path: str) -> str:
    mime_type = _get_image_mime_type(image_path)
    image_path = Path(image_path)
    if not image_path.exists():
        raise FileNotFoundError(f"圖片檔案不存在：{image_path}")

    with image_path.open("rb") as image_file:
        image_bytes = image_file.read()

    encoded = base64.b64encode(image_bytes).decode("utf-8")
    return f"data:{mime_type};base64,{encoded}"


def _call_openai_with_retry(call, max_attempts: int = 2, backoff_seconds: float = 1.5):
    """OpenAI Vision 呼叫失敗時重試一次，避免單次網路抖動就讓整張照片分析失敗。"""
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return call()
        except Exception as exc:
            last_exc = exc
            print(f"[DEBUG] OpenAI Vision 呼叫第 {attempt} 次失敗：{exc}")
            if attempt < max_attempts:
                time.sleep(backoff_seconds)
    raise last_exc


def extract_text_with_openai_vision(image_path: str) -> VisionOcrResult:
    """Use OpenAI Vision to extract visible text and quality info from an image."""
    data_url = _build_data_url(image_path)
    client = _get_openai_client()

    response = _call_openai_with_retry(
        lambda: client.responses.parse(
            model=OPENAI_VISION_MODEL,
            input=[
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": OPENAI_VISION_PROMPT},
                        {
                            "type": "input_image",
                            "image_url": data_url,
                            "detail": OPENAI_IMAGE_DETAIL,
                        },
                    ],
                }
            ],
            text_format=VisionOcrResult,
        )
    )

    parsed = response.output_parsed
    if parsed is None:
        raise RuntimeError("OpenAI Vision 回應沒有包含結構化輸出。")
    return parsed


def extract_ocr_items_from_openai_vision(image_path: str) -> list[dict]:
    """Return a standardized OCR item list for OpenAI Vision output, including quality info."""
    result = extract_text_with_openai_vision(image_path)
    if not result.text:
        return []

    return [{
        "text": result.text,
        "confidence": None,
        "is_readable": result.is_readable,
        "quality_issue": result.quality_issue,
        "quality_note": result.quality_note,
    }]
