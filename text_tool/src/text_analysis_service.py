from datetime import datetime

from src.output_handler import save_text_json, save_text_result
from src.result_formatter import build_text_result_payload
from src.text_cleaner import clean_user_text
from src.text_validator import validate_text_input


def _generate_output_stem() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def analyze_text(
    text: str,
    save_outputs: bool = True,
    output_stem: str | None = None,
) -> dict:
    validation_metadata = validate_text_input(text)
    cleaned_text = clean_user_text(validation_metadata["stripped_text"])

    result_text_file = None
    result_json_file = None

    payload = build_text_result_payload(
        validation_metadata=validation_metadata,
        cleaned_text=cleaned_text,
        result_text_file=result_text_file,
        result_json_file=result_json_file,
    )

    if save_outputs:
        resolved_output_stem = output_stem or _generate_output_stem()
        result_text_file = save_text_result(resolved_output_stem, cleaned_text)
        payload["outputs"]["result_text_file"] = result_text_file

        result_json_file = save_text_json(resolved_output_stem, payload)
        payload["outputs"]["result_json_file"] = result_json_file

        save_text_json(resolved_output_stem, payload)

    return payload
