from config.settings import DEFAULT_SOURCE_TYPE


def build_text_result_payload(
    validation_metadata: dict,
    cleaned_text: str,
    result_text_file: str | None,
    result_json_file: str | None,
) -> dict:
    return {
        "status": "success",
        "source": {
            "tool": "text_tool",
            "type": DEFAULT_SOURCE_TYPE,
        },
        "input": {
            "original_text": validation_metadata["original_text"],
            "original_character_count": validation_metadata[
                "original_character_count"
            ],
        },
        "content": {
            "text": cleaned_text,
            "cleaned_character_count": len(cleaned_text),
        },
        "outputs": {
            "result_text_file": result_text_file,
            "result_json_file": result_json_file,
        },
    }
