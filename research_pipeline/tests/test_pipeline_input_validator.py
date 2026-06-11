import pytest

from src.pipeline_input_validator import validate_pipeline_input


def test_invalid_input_type():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="video")


def test_text_input_requires_text():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="text")


def test_image_input_requires_image_path():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="image")


def test_speech_input_requires_audio_path():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="speech")


def test_link_input_requires_url():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="link")


def test_rejects_unrelated_inputs():
    with pytest.raises(ValueError):
        validate_pipeline_input(input_type="text", text="hello", url="https://example.com")
