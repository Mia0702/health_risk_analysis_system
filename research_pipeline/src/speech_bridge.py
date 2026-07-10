from __future__ import annotations

from src.tool_importer import load_tool_function


def run_speech_tool(audio_path: str) -> dict:
    analyze_speech = load_tool_function("speech_tool")
    return analyze_speech(audio_path=audio_path, save_outputs=False)


def extract_text_from_speech_tool_result(result: dict) -> str:
    try:
        extracted_text = result["transcript"]["text"]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "speech_tool output format is invalid: expected result['transcript']['text']."
        ) from exc

    if not isinstance(extracted_text, str) or not extracted_text.strip():
        raise RuntimeError(
            "speech_tool output format is invalid: result['transcript']['text'] must be a non-empty string."
        )

    return extracted_text
