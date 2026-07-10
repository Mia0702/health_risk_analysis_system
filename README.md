# Health Risk Analysis System

Health Risk Analysis System is a monorepo for academic demonstration and preliminary screening of health-related product claims. It accepts text, images, speech, and web links, extracts structured semantic information, checks local knowledge sources, and prepares LINE-friendly risk reports.

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.

## Project Overview

The project combines several small tools into an end-to-end workflow:

1. Normalize user input from text, image OCR, speech transcription, or webpage extraction.
2. Run semantic extraction to identify products, ingredients, claims, evidence mentions, and labels.
3. Optionally run knowledge retrieval for interaction lookup, suspicious claim keyword detection, and legal health food product lookup.
4. Generate a demo report and LINE Flex Card for review.

## System Architecture

```text
User input
  -> text_tool | image_tool | speech_tool | link_tool
  -> semantic_extraction
  -> research_pipeline
  -> optional knowledge_retrieval stages
  -> line_demo_app report and Flex Card
```

Knowledge Retrieval can run with local CSV files by default. Neo4j is optional and should not be required for local demos.

## Project Structure

```text
health_risk_analysis_system/
├── text_tool/
├── image_tool/
├── speech_tool/
├── link_tool/
├── semantic_extraction/
├── knowledge_retrieval/
├── research_pipeline/
├── line_demo_app/
├── docs/
├── scripts/
├── .env.example
├── requirements.txt
└── README.md
```

Generated outputs are written under each module's `outputs/` directory and should not be committed.

## Main Modules

- `text_tool`: validates, cleans, and packages direct text input.
- `image_tool`: analyzes product or claim images using OpenAI Vision or OCR-related workflows.
- `speech_tool`: transcribes audio input and returns cleaned text.
- `link_tool`: fetches URLs, extracts readable page text, and identifies embedded image candidates.
- `semantic_extraction`: converts cleaned content into structured health-claim information.
- `knowledge_retrieval`: provides local CSV and optional Neo4j lookup for interactions, claim keywords, and health food products.
- `research_pipeline`: orchestrates tools, semantic extraction, and optional retrieval stages.
- `line_demo_app`: exposes the LINE demo app, report agent, and Flex Card templates.

## Knowledge Retrieval Features

- Food-drug, supplement-drug, and food/supplement interaction lookup.
- Claim keyword detection for suspicious disease-treatment, guarantee, authority, and exaggerated claims.
- Health food product lookup from `health_food_produce.csv`.
- Certificate status and validity classification for product records.
- Local CSV adapter as the stable default.
- Optional Neo4j adapter and importers for graph-based exploration.

## Environment Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` locally. Do not commit `.env`.

## Environment Variables

Use placeholders only in documentation:

```text
OPENAI_API_KEY=your_openai_api_key_here
LINE_CHANNEL_ACCESS_TOKEN=your_line_channel_access_token_here
LINE_CHANNEL_SECRET=your_line_channel_secret_here
NEO4J_URI=neo4j+s://your-instance.databases.neo4j.io
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your_neo4j_password_here
NEO4J_DATABASE=neo4j
```

`OPENAI_API_KEY` is required for OpenAI-backed semantic, image, and speech stages. LINE variables are required only for the LINE webhook app. Neo4j variables are optional.

## Run Examples

Research Pipeline:

```powershell
python research_pipeline/main.py --type text --text "This product can cure diabetes and is guaranteed effective." --include-claim-detection
python research_pipeline/main.py --type image --image-path image_tool/inputs/test.jpg
python research_pipeline/main.py --type speech --audio-path speech_tool/inputs/test_claim.m4a
python research_pipeline/main.py --type link --url "https://example.com/article" --include-link-images
```

Knowledge Retrieval:

```powershell
cd knowledge_retrieval
python main.py --detect-claims --text "This product can cure diabetes and is guaranteed effective."
python main.py --query-product --product-name "魚油"
python main.py --query-product --certificate-no "衛部健食字第A00235號"
```

## LINE Demo

Local test:

```powershell
cd line_demo_app
python local_test.py --text "This product can cure diabetes and is guaranteed effective."
```

Run the webhook app:

```powershell
cd line_demo_app
uvicorn main:app --reload --port 8000
```

Expose it with ngrok and set the LINE Developers webhook URL to:

```text
https://your-ngrok-domain/callback
```

## Neo4j Optional Setup

Install the Neo4j Python package only if you plan to use graph import or graph query:

```powershell
pip install neo4j
```

Import data:

```powershell
cd knowledge_retrieval
python main.py --import-to-neo4j
python main.py --import-food-drug-conflicts-to-neo4j
python main.py --import-health-food-products-to-neo4j
```

Neo4j failures should not block local CSV workflows.

## Safety Notes

- This project is not a medical device and does not provide medical advice.
- `not_found` means only that the current local dataset did not match.
- A product record found in the health food dataset does not mean it is safe or suitable for everyone.
- Certificate status such as expired, revoked, cancelled, or unknown must be interpreted cautiously.
- Claim keyword detection is a preliminary signal and requires context review.

## GitHub / Collaboration Notes

- Do not commit `.env`, API keys, LINE tokens, Neo4j passwords, generated outputs, caches, or virtual environments.
- Keep data-source changes explicit and reviewable.
- Prefer local tests near the module being changed.
- Generated reports in `outputs/` are local artifacts.

## Future Work

- Connect health food product lookup into the Research Pipeline as an optional stage.
- Improve multilingual claim matching and context-aware claim classification.
- Expand Neo4j graph query coverage.
- Add richer report cards for product certificates, approved claims, warnings, and interaction risks.
