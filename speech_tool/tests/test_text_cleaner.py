import pytest

from src.text_cleaner import clean_transcript_text


def test_clean_transcript_text_trims_and_collapses_blank_lines():
    text = "  第一行\n\n\n\n第二行  "

    assert clean_transcript_text(text) == "第一行\n\n第二行"


def test_clean_transcript_text_rejects_empty_text():
    with pytest.raises(ValueError, match="empty"):
        clean_transcript_text("   ")
