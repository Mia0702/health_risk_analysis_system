from __future__ import annotations

from src.tool_importer import load_tool_function


def run_link_tool(url: str) -> dict:
    analyze_link = load_tool_function("link_tool")
    return analyze_link(url=url, save_outputs=False)


def extract_text_from_link_tool_result(result: dict) -> str:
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
