import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from config.settings import OPENAI_TRANSCRIPTION_MODEL, TRANSCRIPTION_PROMPT

CURRENT_FILE = Path(__file__).resolve()
MODULE_ROOT = CURRENT_FILE.parents[1]
PROJECT_ROOT = CURRENT_FILE.parents[2]

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(MODULE_ROOT / ".env", override=False)


def transcribe_audio_with_openai(audio_path: str) -> dict:
    """Transcribe an audio file with OpenAI Audio Transcriptions API."""
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is not set. Add it to .env or the environment.")

    client = OpenAI()

    with open(audio_path, "rb") as audio_file:
        transcription = client.audio.transcriptions.create(
            model=OPENAI_TRANSCRIPTION_MODEL,
            file=audio_file,
            prompt=TRANSCRIPTION_PROMPT.strip(),
        )

    text = getattr(transcription, "text", None)
    if text is None and isinstance(transcription, dict):
        text = transcription.get("text")

    return {
        "text": text or "",
        "model": OPENAI_TRANSCRIPTION_MODEL,
    }
