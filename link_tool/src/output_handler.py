import json
import re
from pathlib import Path

from config.settings import DEFAULT_OUTPUT_DIR


def save_link_text(output_stem: str, title: str, text: str) -> str:
    output_dir = _ensure_output_dir()
    path = output_dir / _result_text_filename(output_stem)
    content = f"{title.strip()}\n\n{text.strip()}\n"
    path.write_text(content, encoding="utf-8")
    return path.as_posix()


def save_link_json(output_stem: str, payload: dict) -> str:
    output_dir = _ensure_output_dir()
    path = output_dir / _result_json_filename(output_stem)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path.as_posix()


def make_output_stem(url: str) -> str:
    stem = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
    stem = stem.strip("._-")
    return stem[:80] or "link"


def get_result_text_file_path(output_stem: str) -> str:
    return (Path(DEFAULT_OUTPUT_DIR) / _result_text_filename(output_stem)).as_posix()


def get_result_json_file_path(output_stem: str) -> str:
    return (Path(DEFAULT_OUTPUT_DIR) / _result_json_filename(output_stem)).as_posix()


def _ensure_output_dir() -> Path:
    output_dir = Path(DEFAULT_OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def _result_text_filename(output_stem: str) -> str:
    return f"{_safe_stem(output_stem)}_result.txt"


def _result_json_filename(output_stem: str) -> str:
    return f"{_safe_stem(output_stem)}_result.json"


def _safe_stem(output_stem: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", output_stem.strip())
    stem = stem.strip("._-")
    return stem[:80] or "link"
