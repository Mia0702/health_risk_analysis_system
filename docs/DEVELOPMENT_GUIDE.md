# Development Guide

## Setup

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example research_pipeline/.env
```

Edit `research_pipeline/.env` and set `OPENAI_API_KEY`.

## Integrated Pipeline Commands

```powershell
python research_pipeline/main.py --type text --text "這款保健食品宣稱可以改善睡眠。"
python research_pipeline/main.py --type image --image-path image_tool/inputs/test.jpg
python research_pipeline/main.py --type speech --audio-path speech_tool/inputs/test_claim.m4a
python research_pipeline/main.py --type link --url "https://example.com/article"
```

## Development Notes

- Keep core tool behavior stable unless a task explicitly requires changing it.
- Prefer adding tests near the module being changed.
- Do not commit `.env`, virtual environments, cache folders, or generated outputs.
- Keep sample files in `inputs/` unless the team decides they are too large or private for GitHub.
