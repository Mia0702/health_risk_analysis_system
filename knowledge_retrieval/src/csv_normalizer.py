from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Iterable

from config.settings import NORMALIZED_CSV_PATH, SOURCE_CSV_PATH

LOGGER = logging.getLogger(__name__)

FIELD_NAMES = [
    "subject",
    "predicate",
    "object",
    "reason_mechanism",
    "symptoms",
]


def _clean_field(value: str) -> str:
    """Clean a single field: remove BOM, strip, handle quotes and full-width spaces."""
    if not isinstance(value, str):
        return ""
    # Remove UTF-8 BOM if present
    value = value.lstrip('\ufeff')
    # Strip leading/trailing whitespace
    value = value.strip()
    # Remove wrapping double quotes (may appear multiple times)
    while (value.startswith('"') and value.endswith('"') and len(value) > 1):
        value = value[1:-1].strip()
    # Convert full-width spaces to regular spaces
    value = value.replace('\u3000', ' ')
    # Collapse multiple spaces
    value = ' '.join(value.split())
    return value


def _parse_line_simple_comma_split(line: str) -> list[str] | None:
    """Split line by comma without CSV parsing logic."""
    fields = [_clean_field(value) for value in line.split(",")]
    if len(fields) < 3:
        return None

    # Validate basic structure: subject, predicate, object must be non-empty
    subject, predicate, obj = fields[0], fields[1], fields[2]
    if not subject or not predicate or not obj:
        return None
    
    rest = fields[3:] if len(fields) > 3 else []
    if not rest:
        return [subject, predicate, obj, "", ""]
    if len(rest) == 1:
        return [subject, predicate, obj, rest[0], ""]

    return [subject, predicate, obj, ",".join(rest[:-1]).strip(), rest[-1].strip()]


def _normalize_line(line: str) -> list[str] | None:
    line = line.strip("\n\r")
    if not line.strip():
        return None

    # Remove trailing quote that often appears in wrapped-quote format (lines ending with ",)
    while line.endswith('",'):
        line = line[:-2] + '"'

    # Handle the case where the entire line is wrapped in quotes
    if line.startswith('"') and line.endswith('"'):
        line = line[1:-1]
        line = _clean_field(line)
    
    # Try simple comma split first (most lines in our format)
    result = _parse_line_simple_comma_split(line)
    if result is not None:
        return result
    
    # Fallback: try CSV reader for complex quoted fields
    try:
        reader = csv.reader([line])
        values = next(reader, [])
        if values and len(values) >= 3:
            values = [_clean_field(v) for v in values]
            if values[0] and values[1] and values[2]:
                # Ensure we have exactly 5 fields
                while len(values) < 5:
                    values.append("")
                return values[:5]
    except csv.Error:
        pass
    
    return None


def normalize_health_triples_csv(
    source_path: str | Path = SOURCE_CSV_PATH,
    output_path: str | Path | None = None,
) -> list[dict]:
    source_path = Path(source_path)
    output_path = Path(output_path) if output_path is not None else None
    normalized_rows: list[dict] = []
    is_header_found = False

    if not source_path.exists():
        raise FileNotFoundError(f"Source CSV does not exist: {source_path}")

    with source_path.open("r", encoding="utf-8-sig", newline="") as stream:
        lines = stream.readlines()

    for index, line in enumerate(lines):
        try:
            parsed = _normalize_line(line)
        except Exception as exc:
            LOGGER.warning("Skipping malformed line %s: %s", index + 1, exc)
            continue

        if parsed is None:
            continue

        # Skip header row: check if it looks like header (subject, predicate, object, etc.)
        parsed_lower = [p.lower() for p in parsed]
        is_header = (
            ('subject' in parsed_lower[0] or 'subj' in parsed_lower[0])
            and ('predicate' in parsed_lower[1] or 'pred' in parsed_lower[1])
            and ('object' in parsed_lower[2] or 'obj' in parsed_lower[2])
        )
        
        if is_header:
            is_header_found = True
            continue

        # Ensure all 5 fields are present
        if len(parsed) < 5:
            parsed.extend([""] * (5 - len(parsed)))

        normalized_rows.append(dict(zip(FIELD_NAMES, parsed)))

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELD_NAMES)
            writer.writeheader()
            writer.writerows(normalized_rows)

    return normalized_rows
