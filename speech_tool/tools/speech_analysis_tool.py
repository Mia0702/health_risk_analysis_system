from src.speech_analysis_service import analyze_speech


def analyze_speech_tool(audio_path: str) -> dict:
    """
    Convert a speech/audio file into a standardized transcript payload.

    This tool only performs speech-to-text transcription. The resulting transcript can be
    passed to a later semantic_extraction module. The most commonly used field is:
    result["transcript"]["text"]
    """
    return analyze_speech(audio_path, save_outputs=True)
