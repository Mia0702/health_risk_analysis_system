from __future__ import annotations

from config.settings import SUPPORTED_INPUT_TYPES

INPUT_FIELDS = {
    "text": "text",
    "image": "image_path",
    "speech": "audio_path",
    "link": "url",
}


def validate_pipeline_input(
    input_type: str,
    text: str | None = None,
    image_path: str | None = None,
    audio_path: str | None = None,
    url: str | None = None,
) -> dict:
    if input_type not in SUPPORTED_INPUT_TYPES:
        raise ValueError(
            f"Unsupported input_type '{input_type}'. Supported types: {SUPPORTED_INPUT_TYPES}"
        )

    provided = {
        "text": text,
        "image_path": image_path,
        "audio_path": audio_path,
        "url": url,
    }
    required_field = INPUT_FIELDS[input_type]
    required_value = provided[required_field]

    if not isinstance(required_value, str) or not required_value.strip():
        raise ValueError(f"input_type '{input_type}' requires '{required_field}'.")

    unrelated_fields = [
        field
        for field, value in provided.items()
        if field != required_field and value is not None
    ]
    if unrelated_fields:
        raise ValueError(
            f"input_type '{input_type}' only accepts '{required_field}', "
            f"but also received: {unrelated_fields}"
        )

    return {
        "input_type": input_type,
        required_field: required_value,
    }
