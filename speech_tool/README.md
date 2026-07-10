# Speech Tool

Speech Tool transcribes audio files and returns cleaned transcript text for downstream semantic extraction.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Responsibilities

- Validate local audio files.
- Transcribe audio through the configured speech-to-text engine.
- Clean transcript text.
- Return transcript JSON payloads.
- Save optional transcript outputs.

## Environment

OpenAI-backed transcription requires:

```text
OPENAI_API_KEY=your_openai_api_key_here
```

## CLI

```powershell
python main.py --audio "inputs/sample.m4a"
```

## Python Usage

```python
from src.speech_analysis_service import analyze_speech

result = analyze_speech("inputs/sample.m4a")
print(result["transcript"]["text"])
```

## Agent Tool

```python
from tools.speech_analysis_tool import analyze_speech_tool

result = analyze_speech_tool("inputs/sample.m4a")
```

## Supported Audio Formats

Supported formats depend on the configured engine. Common formats include `mp3`, `mp4`, `mpeg`, `mpga`, `m4a`, `wav`, `webm`, `ogg`, and `flac`.

## Outputs

Generated transcript files are written under `outputs/` and should not be committed.
