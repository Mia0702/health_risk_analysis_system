from pathlib import Path

from src.audio_validator import validate_audio_file
from src.output_handler import (
    get_transcript_json_path,
    get_transcript_text_path,
    save_transcript_json,
    save_transcript_text,
)
from src.result_formatter import build_failed_speech_result_payload, build_speech_result_payload
from src.text_cleaner import clean_transcript_text
from src.transcription_engine import transcribe_audio_with_openai


def analyze_speech(audio_path: str, save_outputs: bool = True) -> dict:
    """
    Convert a local audio file to a standardized transcript payload.

    Validation errors are raised. API/transcription errors are returned as a failed payload.
    """
    audio_metadata = validate_audio_file(audio_path)

    try:
        transcription_result = transcribe_audio_with_openai(audio_metadata["audio_path"])
        transcript_text = clean_transcript_text(transcription_result.get("text", ""))
    except Exception as exc:
        return build_failed_speech_result_payload(
            audio_path=audio_path,
            error_type="transcription_error",
            message=str(exc),
        )

    output_stem = Path(audio_metadata["file_name"]).stem
    result_text_file = get_transcript_text_path(output_stem) if save_outputs else None
    result_json_file = get_transcript_json_path(output_stem) if save_outputs else None

    payload = build_speech_result_payload(
        audio_metadata=audio_metadata,
        transcript_text=transcript_text,
        model=transcription_result.get("model", ""),
        result_text_file=result_text_file,
        result_json_file=result_json_file,
    )

    if save_outputs:
        save_transcript_text(output_stem, transcript_text)
        save_transcript_json(output_stem, payload)

    return payload
