from config.settings import MAX_TEXT_LENGTH, MIN_TEXT_LENGTH


def validate_text_input(text: str) -> dict:
    if text is None or not isinstance(text, str):
        raise TypeError("Text input must be a string.")

    stripped_text = text.strip()

    if not stripped_text:
        raise ValueError("Text input cannot be empty.")

    stripped_character_count = len(stripped_text)

    if stripped_character_count < MIN_TEXT_LENGTH:
        raise ValueError(
            f"Text input must contain at least {MIN_TEXT_LENGTH} character."
        )

    if stripped_character_count > MAX_TEXT_LENGTH:
        raise ValueError(
            f"Text input exceeds maximum length of {MAX_TEXT_LENGTH} characters."
        )

    return {
        "original_text": text,
        "stripped_text": stripped_text,
        "original_character_count": len(text),
        "stripped_character_count": stripped_character_count,
    }
