import pytest

from src.image_bridge import extract_text_from_image_tool_result
from src.link_bridge import extract_text_from_link_tool_result
from src.speech_bridge import extract_text_from_speech_tool_result
from src.text_bridge import extract_text_from_text_tool_result


def test_text_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_text_tool_result({})


def test_image_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_image_tool_result({})


def test_speech_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_speech_tool_result({})


def test_link_bridge_raises_on_missing_field():
    with pytest.raises(RuntimeError):
        extract_text_from_link_tool_result({})
