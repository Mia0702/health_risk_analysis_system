from src.result_formatter import build_failed_speech_result_payload, build_speech_result_payload


def test_build_speech_result_payload_shape():
    payload = build_speech_result_payload(
        audio_metadata={
            "audio_path": "inputs/sample.m4a",
            "file_name": "sample.m4a",
            "file_extension": ".m4a",
            "file_size_bytes": 123456,
            "file_size_mb": 0.12,
        },
        transcript_text="這款新研發的維生素 V666 可以讓你多活十年。",
        model="gpt-4o-transcribe",
        result_text_file="outputs/sample_transcript.txt",
        result_json_file="outputs/sample_transcript.json",
    )

    assert payload["status"] == "success"
    assert payload["source"]["tool"] == "speech_tool"
    assert payload["analysis"]["engine"] == "openai_audio_transcription"
    assert payload["transcript"]["recognized_characters"] == len(payload["transcript"]["text"])
    assert payload["outputs"]["result_text_file"] == "outputs/sample_transcript.txt"


def test_build_failed_speech_result_payload_shape():
    payload = build_failed_speech_result_payload(
        audio_path="inputs/sample.m4a",
        error_type="transcription_error",
        message="API failed",
    )

    assert payload["status"] == "failed"
    assert payload["input"]["audio_path"] == "inputs/sample.m4a"
    assert payload["error"]["type"] == "transcription_error"
