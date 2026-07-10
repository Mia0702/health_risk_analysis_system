from __future__ import annotations

import csv
import shutil
from pathlib import Path

from config.settings import CLAIM_KEYWORDS_CSV_PATH, DATA_DIR
from .claim_keyword_loader import ENCODINGS, REQUIRED_COLUMNS, ClaimKeywordLoadError

DEFAULT_UTF8_OUTPUT_PATH = DATA_DIR / "claim_keywords_utf8.csv"
DEFAULT_BACKUP_PATH = DATA_DIR / "claim_keywords_big5_backup.csv"


def _read_rows_with_detected_encoding(csv_path: Path) -> tuple[list[dict], str]:
    errors: list[str] = []
    for encoding in ENCODINGS:
        try:
            with csv_path.open("r", encoding=encoding, newline="") as stream:
                reader = csv.DictReader(stream)
                fieldnames = [str(name or "").strip() for name in (reader.fieldnames or [])]
                missing = [name for name in REQUIRED_COLUMNS if name not in fieldnames]
                if missing:
                    raise ClaimKeywordLoadError(
                        f"required columns are missing: {', '.join(missing)}"
                    )
                return list(reader), encoding
        except (UnicodeDecodeError, ClaimKeywordLoadError) as exc:
            errors.append(f"{encoding}: {exc}")
            continue
        except FileNotFoundError as exc:
            raise ClaimKeywordLoadError(f"Claim keyword CSV not found: {csv_path}") from exc

    raise ClaimKeywordLoadError(
        "Unable to read claim keyword CSV for conversion. "
        f"Tried encodings: {', '.join(ENCODINGS)}. "
        f"Path: {csv_path}. "
        f"Errors: {' | '.join(errors) if errors else 'no parser details'}"
    )


def convert_claim_keywords_to_utf8_sig(
    source_path: str | Path | None = None,
    output_path: str | Path | None = None,
    overwrite_original: bool = False,
    backup_original: bool = True,
) -> dict:
    source = Path(source_path) if source_path is not None else CLAIM_KEYWORDS_CSV_PATH
    output = (
        source
        if overwrite_original
        else Path(output_path) if output_path is not None else DEFAULT_UTF8_OUTPUT_PATH
    )

    rows, detected_encoding = _read_rows_with_detected_encoding(source)

    backup_path = None
    if overwrite_original and backup_original:
        backup_path = DEFAULT_BACKUP_PATH
        shutil.copy2(source, backup_path)

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(REQUIRED_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in REQUIRED_COLUMNS})

    return {
        "status": "success",
        "source_path": str(source),
        "output_path": str(output),
        "backup_path": str(backup_path) if backup_path else None,
        "detected_encoding": detected_encoding,
        "encoding": "utf-8-sig",
        "row_count": len(rows),
        "overwritten_original": overwrite_original,
    }
