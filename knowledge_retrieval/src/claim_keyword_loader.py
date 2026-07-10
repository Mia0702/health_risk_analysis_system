from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Any

from config.settings import CLAIM_KEYWORDS_CSV_PATH

ENCODINGS = ("utf-8-sig", "utf-8", "cp950", "big5")
REQUIRED_COLUMNS = ("keyword", "risk_level", "category", "risk_weight", "reason")

RISK_LEVEL_MAP = {
    "high": "high",
    "medium": "medium",
    "low": "low",
    "unknown": "unknown",
    "\u9ad8": "high",
    "\u4e2d": "medium",
    "\u4f4e": "low",
}


class ClaimKeywordLoadError(RuntimeError):
    """Raised when claim keyword CSV cannot be read or parsed."""


def normalize_risk_level(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return RISK_LEVEL_MAP.get(normalized, "unknown")


def _to_int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _normalize_row(row: dict) -> dict | None:
    keyword = str(row.get("keyword") or "").strip()
    if not keyword:
        return None

    return {
        "keyword": keyword,
        "risk_level": normalize_risk_level(str(row.get("risk_level") or "")),
        "category": str(row.get("category") or "").strip(),
        "risk_weight": _to_int(row.get("risk_weight")),
        "reason": str(row.get("reason") or "").strip(),
    }


def _validate_columns(fieldnames: list[str] | None, encoding: str) -> None:
    normalized = {str(name or "").strip() for name in (fieldnames or [])}
    missing = [name for name in REQUIRED_COLUMNS if name not in normalized]
    if missing:
        raise ClaimKeywordLoadError(
            "claim_keywords.csv decoded with "
            f"{encoding}, but required columns are missing: {', '.join(missing)}"
        )


@lru_cache(maxsize=8)
def _load_claim_keywords_cached(path_text: str) -> tuple[dict, ...]:
    csv_path = Path(path_text)
    errors: list[str] = []

    for encoding in ENCODINGS:
        try:
            with csv_path.open("r", encoding=encoding, newline="") as stream:
                reader = csv.DictReader(stream)
                _validate_columns(reader.fieldnames, encoding)
                rows = []
                for row in reader:
                    normalized = _normalize_row(row)
                    if normalized:
                        rows.append(normalized)
                return tuple(rows)
        except (UnicodeDecodeError, ClaimKeywordLoadError) as exc:
            errors.append(f"{encoding}: {exc}")
            continue
        except FileNotFoundError as exc:
            raise ClaimKeywordLoadError(f"Claim keyword CSV not found: {csv_path}") from exc

    raise ClaimKeywordLoadError(
        "Unable to read claim keyword CSV. "
        f"Tried encodings: {', '.join(ENCODINGS)}. "
        f"Path: {csv_path}. "
        f"Errors: {' | '.join(errors) if errors else 'no parser details'}"
    )


def load_claim_keywords(csv_path: str | Path | None = None) -> list[dict]:
    resolved_path = Path(csv_path) if csv_path is not None else CLAIM_KEYWORDS_CSV_PATH
    return [dict(item) for item in _load_claim_keywords_cached(str(resolved_path))]
