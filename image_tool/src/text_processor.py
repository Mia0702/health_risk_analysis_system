"""Text processing module.

負責：
- 清理 OCR 文字輸出
- 格式化或過濾非文字內容
"""


def process_text(text: str) -> str:
    """Clean and format OCR result text."""
    if not text:
        return ""

    lines = [line.strip() for line in text.splitlines()]
    cleaned_lines = [line for line in lines if line]
    return "\n".join(cleaned_lines)


def process_ocr_items(ocr_items: list[dict]) -> str:
    """Process OCR item list into final cleaned text."""
    if not ocr_items:
        return ""

    lines = [item.get("text", "").strip() for item in ocr_items]
    cleaned_lines = [line for line in lines if line]
    return "\n".join(cleaned_lines)
