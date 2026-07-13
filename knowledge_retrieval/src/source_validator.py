from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

try:
    from config.settings import GOVERNMENT_DOMAIN_ALLOWLIST, HOSPITAL_DOMAIN_ALLOWLIST
except ImportError:
    from ..config.settings import GOVERNMENT_DOMAIN_ALLOWLIST, HOSPITAL_DOMAIN_ALLOWLIST
from .source_models import VERIFICATION_STATUSES


def hostname_is_allowed(hostname: str) -> bool:
    hostname = (hostname or "").rstrip(".").lower()
    return any(hostname == domain or hostname.endswith("." + domain)
               for domain in GOVERNMENT_DOMAIN_ALLOWLIST + HOSPITAL_DOMAIN_ALLOWLIST)


def normalize_url(url: str) -> str:
    parsed = urlsplit(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/") or "/"
    query = "&".join(f"{key}={value}" for key, value in sorted(parse_qsl(parsed.query, keep_blank_values=True)))
    return f"{parsed.scheme.lower()}://{host}{path}" + (f"?{query}" if query else "")


def is_homepage_url(url: str) -> bool:
    parsed = urlsplit(str(url or "").strip())
    return parsed.path.rstrip("/") in {"", "/index.html", "/index.htm", "/default.aspx"} and not parsed.query


def validate_source(source: dict) -> dict:
    result = dict(source or {})
    errors = []
    parsed = urlsplit(str(result.get("url") or "").strip())
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https": errors.append("URL scheme must be https")
    if not hostname_is_allowed(hostname): errors.append("hostname is not in the official allowlist")
    if not str(result.get("title") or "").strip(): errors.append("title is required")
    if not str(result.get("organization") or "").strip(): errors.append("organization is required")
    if not result.get("supports"): errors.append("supports is required")
    if is_homepage_url(result.get("url", "")): errors.append("homepage URLs cannot be used as specific evidence")
    status = str(result.get("verification_status") or "unverified").lower()
    if status not in VERIFICATION_STATUSES: errors.append("invalid verification_status")
    elif status != "verified": errors.append("verification_status must be verified for external output")
    result.update(domain=hostname, validation_errors=errors, is_valid=not errors)
    if errors and status == "verified": result["verification_status"] = "rejected"
    return result
