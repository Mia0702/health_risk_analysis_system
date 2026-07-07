import re

from config.settings import (
    BOILERPLATE_SECTION_HEADINGS,
    BOILERPLATE_TRIM_MIN_POSITION_RATIO,
    MAX_TEXT_LENGTH,
)


_NOISE_LINES = {
    "cookie",
    "cookies",
    "accept",
    "同意",
    "我同意",
    "登入",
    "註冊",
    "分享",
    "subscribe",
}


def clean_extracted_text(text: str) -> str:
    """Clean extracted text without changing its meaning."""
    if not text:
        return ""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[ \t]+", " ", normalized)

    cleaned_lines = []
    for raw_line in normalized.split("\n"):
        line = raw_line.strip()
        if not line:
            cleaned_lines.append("")
            continue

        lowered = line.lower()
        if len(line) <= 2:
            continue
        if lowered in _NOISE_LINES:
            continue

        cleaned_lines.append(line)

    cleaned = "\n".join(cleaned_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()

    if len(cleaned) > MAX_TEXT_LENGTH:
        cleaned = cleaned[:MAX_TEXT_LENGTH].rstrip()

    return cleaned


def clean_and_trim_extracted_text(text: str) -> dict:
    """Clean text and return boilerplate cleanup metadata."""
    cleaned = clean_extracted_text(text)
    trimmed = trim_boilerplate_sections(cleaned)
    return {
        "text": clean_extracted_text(trimmed["text"]),
        "boilerplate_removed": trimmed["boilerplate_removed"],
        "removed_sections": trimmed["removed_sections"],
    }


def trim_boilerplate_sections(text: str) -> dict:
    """Trim common trailing recommendation sections from extracted article text."""
    if not text:
        return {
            "text": "",
            "boilerplate_removed": False,
            "removed_sections": [],
        }

    min_position = int(len(text) * BOILERPLATE_TRIM_MIN_POSITION_RATIO)
    best_match = None

    for heading in BOILERPLATE_SECTION_HEADINGS:
        pattern = re.compile(rf"(?m)^\s*{re.escape(heading)}\s*$")
        for match in pattern.finditer(text):
            if match.start() >= min_position:
                if best_match is None or match.start() < best_match.start():
                    best_match = match
                break

    if best_match is None:
        return {
            "text": text,
            "boilerplate_removed": False,
            "removed_sections": [],
        }

    return {
        "text": text[: best_match.start()].rstrip(),
        "boilerplate_removed": True,
        "removed_sections": [best_match.group(0).strip()],
    }
