from pathlib import Path

import pytest

from src.audio_validator import validate_audio_file


def test_validate_audio_file_missing_file():
    with pytest.raises(FileNotFoundError):
        validate_audio_file("missing.m4a")


def test_validate_audio_file_unsupported_extension(tmp_path):
    file_path = tmp_path / "sample.txt"
    file_path.write_text("not audio", encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported audio extension"):
        validate_audio_file(str(file_path))


def test_validate_audio_file_too_large(tmp_path, monkeypatch):
    file_path = tmp_path / "large.wav"
    file_path.write_bytes(b"0" * 2048)
    monkeypatch.setattr("src.audio_validator.MAX_AUDIO_FILE_SIZE_MB", 0.001)

    with pytest.raises(ValueError, match="too large"):
        validate_audio_file(str(file_path))


def test_validate_audio_file_success(tmp_path):
    file_path = tmp_path / "sample.m4a"
    file_path.write_bytes(b"audio")

    result = validate_audio_file(str(file_path))

    assert result["file_name"] == "sample.m4a"
    assert result["file_extension"] == ".m4a"
    assert result["file_size_bytes"] == 5
    assert Path(result["audio_path"]).exists()
