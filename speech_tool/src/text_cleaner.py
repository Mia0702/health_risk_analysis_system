import re


def clean_transcript_text(text: str) -> str:
    """Clean transcript whitespace without rewriting transcript content."""
    if text is None:
        raise ValueError("Transcript text is empty.")

    cleaned = str(text).strip()
    cleaned = re.sub(r"\n\s*\n\s*\n+", "\n\n", cleaned)

    if not cleaned:
        raise ValueError("Transcript text is empty.")

    return cleaned
