from urllib.parse import urlparse


def is_url(text: str) -> bool:
    if not isinstance(text, str):
        return False
    text = text.strip()
    if not text:
        return False
    parsed = urlparse(text)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def detect_text_input_type(text: str) -> str:
    return "link" if is_url(text) else "text"
