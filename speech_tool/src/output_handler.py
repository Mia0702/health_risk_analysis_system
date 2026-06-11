import json
from pathlib import Path

from config.settings import DEFAULT_OUTPUT_DIR


def get_transcript_text_path(output_stem: str) -> str:
    return str(Path(DEFAULT_OUTPUT_DIR) / f"{output_stem}_transcript.txt")


def get_transcript_json_path(output_stem: str) -> str:
    return str(Path(DEFAULT_OUTPUT_DIR) / f"{output_stem}_transcript.json")


def save_transcript_text(output_stem: str, transcript_text: str) -> str:
    output_path = Path(get_transcript_text_path(output_stem))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(transcript_text, encoding="utf-8")
    return str(output_path)


def save_transcript_json(output_stem: str, payload: dict) -> str:
    output_path = Path(get_transcript_json_path(output_stem))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(output_path)
