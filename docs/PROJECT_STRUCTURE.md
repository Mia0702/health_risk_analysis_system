# Project Structure

This document summarizes the repository layout for `health_risk_analysis_system`.

This document may need further review by the project team.

## Top-Level Layout

```text
health_risk_analysis_system/
├── text_tool/              # Direct text validation and cleaning
├── image_tool/             # Image analysis and OCR/Vision workflows
├── speech_tool/            # Audio transcription and text cleanup
├── link_tool/              # URL fetching, article extraction, embedded image candidates
├── semantic_extraction/    # Structured semantic extraction
├── knowledge_retrieval/    # CSV and optional Neo4j knowledge lookup
├── research_pipeline/      # Integration pipeline
├── line_demo_app/          # LINE webhook demo and Flex Card report
├── docs/                   # Project documentation
├── scripts/                # Utility scripts
├── requirements.txt
└── README.md
```

## Data and Outputs

- Source CSV files live under module-specific `data/` directories.
- Generated files live under `outputs/` directories and should not be committed.
- Local secrets belong in `.env`, which must not be committed.

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
