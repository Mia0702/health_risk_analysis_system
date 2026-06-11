import re


def clean_user_text(text: str) -> str:
    cleaned_text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", cleaned_text)
