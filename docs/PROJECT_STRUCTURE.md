# Project Structure

```text
health_risk_analysis_system/
|
├── image_tool/             # Image input, OpenAI Vision, EasyOCR fallback
├── link_tool/              # URL fetching, article extraction, embedded image candidates
├── speech_tool/            # Audio input and OpenAI speech-to-text
├── text_tool/              # Direct text input and text cleaning
├── semantic_extraction/    # Shared semantic extraction for all tools
└── research_pipeline/      # Integration Pipeline v1
```

Each module keeps its own `README.md` and `requirements.txt` so it can still be used independently. The root `requirements.txt` is for teammates who want to install once and run the integrated pipeline.

Generated files live under each module's `outputs/` directory and should not be committed, except for `.gitkeep` files when present.
