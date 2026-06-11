from urllib.parse import parse_qsl, urlencode, urlunparse, urlparse

from config.settings import (
    REMOVE_TRACKING_PARAMS,
    TRACKING_QUERY_KEYS,
    TRACKING_QUERY_PREFIXES,
)


def normalize_url(url: str) -> dict:
    """Remove conservative tracking parameters while preserving URL meaning."""
    parsed = urlparse(url)
    removed_query_params = []
    kept_query_params = []
    tracking_keys = {key.lower() for key in TRACKING_QUERY_KEYS}

    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        key_lower = key.lower()
        should_remove = REMOVE_TRACKING_PARAMS and (
            key_lower in tracking_keys
            or any(key_lower.startswith(prefix.lower()) for prefix in TRACKING_QUERY_PREFIXES)
        )

        if should_remove:
            removed_query_params.append(key)
        else:
            kept_query_params.append((key, value))

    normalized_query = urlencode(kept_query_params, doseq=True)
    normalized_url = urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            normalized_query,
            "",
        )
    )

    return {
        "original_url": url,
        "normalized_url": normalized_url,
        "removed_query_params": removed_query_params,
    }
