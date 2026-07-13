from __future__ import annotations

import csv
from pathlib import Path

try:
    from ..config.settings import HEALTH_FOOD_PRODUCTS_CSV_PATH
except ImportError:
    from config.settings import HEALTH_FOOD_PRODUCTS_CSV_PATH

FIELD_MAP = {
    "許可證字號": "certificate_no",
    "類別": "category",
    "中文品名": "product_name",
    "核可日期": "approval_date",
    "申請商": "company_name",
    "證況": "certificate_status",
    "保健功效相關成分": "functional_ingredients",
    "保健功效": "health_effect",
    "保健功效宣稱": "approved_claim",
    "警語": "warning",
    "注意事項": "notice",
}

STANDARD_FIELDS = tuple(FIELD_MAP.values())


def _clean_value(value: object) -> str:
    return str(value or "").replace("\ufeff", "").strip()


def load_health_food_products(csv_path: str | Path | None = None) -> list[dict]:
    resolved_path = (
        Path(csv_path) if csv_path is not None else HEALTH_FOOD_PRODUCTS_CSV_PATH
    )
    if not resolved_path.exists():
        raise FileNotFoundError(f"Health food product CSV not found: {resolved_path}")

    rows: list[dict] = []
    with resolved_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for raw_row in reader:
            normalized = {
                target_key: _clean_value(raw_row.get(source_key))
                for source_key, target_key in FIELD_MAP.items()
            }
            if any(normalized.values()):
                rows.append(normalized)
    return rows
