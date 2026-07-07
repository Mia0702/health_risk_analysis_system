from __future__ import annotations

from functools import lru_cache
import csv
import logging
from pathlib import Path

from config.settings import NORMALIZED_CSV_PATH, SOURCE_CSV_PATH
from .csv_normalizer import normalize_health_triples_csv, FIELD_NAMES

LOGGER = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_health_triples(csv_path: str | Path = SOURCE_CSV_PATH) -> list[dict]:
    csv_path = Path(csv_path)
    normalized_path = NORMALIZED_CSV_PATH

    if normalized_path.exists() and normalized_path.stat().st_mtime >= csv_path.stat().st_mtime:
        source_to_load = normalized_path
    else:
        try:
            normalize_health_triples_csv(source_path=csv_path, output_path=normalized_path)
        except FileNotFoundError:
            raise
        source_to_load = normalized_path

    if not source_to_load.exists():
        raise FileNotFoundError(f"Normalized CSV not found: {source_to_load}")

    rows: list[dict] = []
    with source_to_load.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        for index, row in enumerate(reader, start=1):
            subject = (row.get("subject") or "").strip()
            predicate = (row.get("predicate") or "").strip()
            obj = (row.get("object") or "").strip()
            reason_mechanism = (row.get("reason_mechanism") or "").strip()
            symptoms = (row.get("symptoms") or "").strip()

            if not subject and not predicate and not obj:
                continue

            if not subject or not predicate or not obj:
                LOGGER.warning("Skipping incomplete row %s: %s", index, row)
                continue

            rows.append(
                {
                    "subject": subject,
                    "predicate": predicate,
                    "object": obj,
                    "reason_mechanism": reason_mechanism,
                    "symptoms": symptoms,
                }
            )

    return rows
