from __future__ import annotations

from src.tool_importer import load_tool_function

SOURCE_TOOL_BY_INPUT_TYPE = {
    "text": "text_tool",
    "image": "image_tool",
    "speech": "speech_tool",
    "link": "link_tool",
}

SOURCE_TYPE_BY_INPUT_TYPE = {
    "text": "user_text",
    "image": "image_ocr_text",
    "speech": "speech_transcript",
    "link": "webpage_text",
}


def run_semantic_extraction(
    text: str,
    source_tool: str,
    source_type: str,
) -> dict:
    extract_semantic_information = load_tool_function("semantic_extraction")
    return extract_semantic_information(
        text=text,
        source_tool=source_tool,
        source_type=source_type,
        save_output=False,
    )
