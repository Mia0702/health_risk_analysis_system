from __future__ import annotations

from datetime import datetime
import json
import re

from config.settings import DEFAULT_OUTPUT_DIR


def _safe_output_stem(output_stem: str | None) -> str:
    if output_stem:
        normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", output_stem).strip("._")
        if normalized:
            return normalized
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def save_pipeline_json(output_stem: str | None, payload: dict) -> str:
    if output_stem is None:
        input_type = payload.get("pipeline", {}).get("input_type", "unknown")
        output_stem = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{input_type}"

    stem = _safe_output_stem(output_stem)
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DEFAULT_OUTPUT_DIR / f"{stem}_pipeline_result.json"

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)

    return str(output_path)
