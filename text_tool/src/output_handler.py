import json
from pathlib import Path

from config.settings import DEFAULT_OUTPUT_DIR


def _ensure_output_dir() -> Path:
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def save_text_result(output_stem: str, cleaned_text: str) -> str:
    output_path = _ensure_output_dir() / f"{output_stem}_text_result.txt"
    output_path.write_text(cleaned_text, encoding="utf-8")
    return output_path.as_posix()


def save_text_json(output_stem: str, payload: dict) -> str:
    output_path = _ensure_output_dir() / f"{output_stem}_text_result.json"
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path.as_posix()
