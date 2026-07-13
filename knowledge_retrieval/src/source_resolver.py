from __future__ import annotations
import csv
from pathlib import Path
try:
    from config.settings import SOURCE_MAPPINGS_CSV_PATH
except ImportError:
    from ..config.settings import SOURCE_MAPPINGS_CSV_PATH
from .matching_utils import normalize_term
from .source_registry import SourceRegistry


def load_source_mappings(csv_path=None):
    path = Path(csv_path) if csv_path else SOURCE_MAPPINGS_CSV_PATH
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def resolve_sources(record_type: str, record_key: str, registry=None):
    registry, key, resolved = registry or SourceRegistry(), normalize_term(record_key), []
    for mapping in load_source_mappings():
        map_key = normalize_term(mapping["record_key"])
        if mapping["record_type"] != record_type or (map_key != "*" and map_key not in key): continue
        if source := registry.get(mapping["source_id"]): resolved.append(source)
    return resolved


def resolve_product_sources(product: dict, registry=None):
    registry = registry or SourceRegistry()
    if source_id := str(product.get("product_source_id") or "").strip():
        if source := registry.get(source_id): return [source]
    return resolve_sources("health_food_rule", product.get("product_name", ""), registry)
