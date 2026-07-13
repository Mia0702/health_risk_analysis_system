from __future__ import annotations
import csv
from pathlib import Path
try:
    from config.settings import OFFICIAL_SOURCES_CSV_PATH
except ImportError:
    from ..config.settings import OFFICIAL_SOURCES_CSV_PATH
from .source_models import OfficialSource
from .source_validator import validate_source


class SourceRegistry:
    def __init__(self, csv_path: str | Path | None = None):
        self.csv_path = Path(csv_path) if csv_path else OFFICIAL_SOURCES_CSV_PATH
        self._sources = self._load()

    def _load(self):
        sources = {}
        with self.csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                source = OfficialSource.from_dict(row).to_dict()
                checked = validate_source(source)
                source.update(is_valid=checked["is_valid"], verification_status=checked["verification_status"])
                sources[source["source_id"]] = source
        return sources

    def get(self, source_id: str, verified_only: bool = True):
        source = self._sources.get(str(source_id or "").strip())
        if not source or (verified_only and not source["is_valid"]): return None
        return {key: value for key, value in source.items() if key != "is_valid"}

    def all(self, verified_only: bool = True):
        return [source for key in self._sources if (source := self.get(key, verified_only))]


def load_official_sources(csv_path=None, verified_only=True):
    return SourceRegistry(csv_path).all(verified_only)
