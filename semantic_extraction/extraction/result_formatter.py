from pathlib import Path
import json

from .schemas import SemanticExtractionResult


def to_payload(result: SemanticExtractionResult) -> dict:
    return result.model_dump(mode="json")


def write_json_output(payload: dict, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path
