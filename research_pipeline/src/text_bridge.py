from __future__ import annotations

from src.tool_importer import load_tool_function


def run_text_tool(text: str) -> dict:
    analyze_text = load_tool_function("text_tool")
    return analyze_text(text=text, save_outputs=False)


def extract_text_from_text_tool_result(result: dict) -> str:
    try:
        extracted_text = result["content"]["text"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "text_tool output format is invalid: expected result['content']['text']."
        ) from exc

    if not isinstance(extracted_text, str) or not extracted_text.strip():
        raise RuntimeError(
            "text_tool output format is invalid: result['content']['text'] must be a non-empty string."
        )

    return extracted_text
