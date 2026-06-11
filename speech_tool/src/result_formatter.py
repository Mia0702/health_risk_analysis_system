def build_speech_result_payload(
    audio_metadata: dict,
    transcript_text: str,
    model: str,
    result_text_file: str | None,
    result_json_file: str | None,
) -> dict:
    return {
        "status": "success",
        "source": {
            "tool": "speech_tool",
            "type": "audio_file",
        },
        "input": audio_metadata,
        "analysis": {
            "engine": "openai_audio_transcription",
            "model": model,
            "strategy": "file_transcription",
        },
        "transcript": {
            "text": transcript_text,
            "recognized_characters": len(transcript_text),
        },
        "outputs": {
            "result_text_file": result_text_file,
            "result_json_file": result_json_file,
        },
    }


def build_failed_speech_result_payload(
    audio_path: str,
    error_type: str,
    message: str,
) -> dict:
    return {
        "status": "failed",
        "source": {
            "tool": "speech_tool",
            "type": "audio_file",
        },
        "input": {
            "audio_path": audio_path,
        },
        "error": {
            "type": error_type,
            "message": message,
        },
    }
