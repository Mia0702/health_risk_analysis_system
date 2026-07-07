from pathlib import Path

from config.settings import MAX_AUDIO_FILE_SIZE_MB, SUPPORTED_AUDIO_EXTENSIONS


def validate_audio_file(audio_path: str) -> dict:
    """Validate a local audio file and return normalized file metadata."""
    if not audio_path or not str(audio_path).strip():
        raise ValueError("audio_path is required.")

    path = Path(audio_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")
    if not path.is_file():
        raise ValueError(f"Audio path must point to a file, not a directory: {audio_path}")

    file_extension = path.suffix.lower()
    if file_extension not in SUPPORTED_AUDIO_EXTENSIONS:
        supported = ", ".join(SUPPORTED_AUDIO_EXTENSIONS)
        raise ValueError(f"Unsupported audio extension '{file_extension}'. Supported: {supported}")

    file_size_bytes = path.stat().st_size
    file_size_mb = file_size_bytes / (1024 * 1024)
    if file_size_mb > MAX_AUDIO_FILE_SIZE_MB:
        raise ValueError(
            f"Audio file is too large: {file_size_mb:.2f} MB. "
            f"Maximum allowed size is {MAX_AUDIO_FILE_SIZE_MB} MB."
        )

    return {
        "audio_path": str(path),
        "file_name": path.name,
        "file_extension": file_extension,
        "file_size_bytes": file_size_bytes,
        "file_size_mb": round(file_size_mb, 2),
    }
