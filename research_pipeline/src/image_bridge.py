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
