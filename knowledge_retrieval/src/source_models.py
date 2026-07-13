from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


VERIFICATION_STATUSES = {"verified", "unverified", "broken", "rejected"}


@dataclass(frozen=True)
class OfficialSource:
    source_id: str
    title: str
    url: str
    domain: str
    organization: str
    source_type: str
    official_level: str
    supports: list[str] = field(default_factory=list)
    last_verified_at: str = ""
    verification_status: str = "unverified"
    content_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OfficialSource":
        supports = value.get("supports", [])
        if isinstance(supports, str):
            supports = [part.strip() for part in supports.split("|") if part.strip()]
        return cls(
            source_id=str(value.get("source_id", "")).strip(),
            title=str(value.get("title", "")).strip(),
            url=str(value.get("url", "")).strip(),
            domain=str(value.get("domain", "")).strip().lower(),
            organization=str(value.get("organization", "")).strip(),
            source_type=str(value.get("source_type", "")).strip(),
            official_level=str(value.get("official_level", "")).strip(),
            supports=list(supports or []),
            last_verified_at=str(value.get("last_verified_at", "")).strip(),
            verification_status=str(value.get("verification_status", "unverified")).strip().lower(),
            content_summary=str(value.get("content_summary", "")).strip(),
        )
