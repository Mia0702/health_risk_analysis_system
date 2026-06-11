from urllib.parse import urlparse


def validate_url(url: str) -> str:
    """Validate and normalize a user supplied HTTP/HTTPS URL."""
    if url is None:
        raise ValueError("URL must not be empty.")

    cleaned_url = url.strip()
    if not cleaned_url:
        raise ValueError("URL must not be empty.")

    parsed = urlparse(cleaned_url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("URL must start with http:// or https://.")

    if not parsed.netloc:
        raise ValueError("URL is missing a valid host.")

    return cleaned_url
