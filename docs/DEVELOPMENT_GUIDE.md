# Development Guide

This guide describes the basic local development workflow.

This document may need further review by the project team.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

Set local secrets in `.env`. Do not commit `.env`.

## Common Commands

```powershell
python research_pipeline/main.py --type text --text "This product can cure diabetes." --include-claim-detection
python knowledge_retrieval/main.py --detect-claims --text "This product can cure diabetes."
python knowledge_retrieval/main.py --query-product --product-name "魚油"
python line_demo_app/local_test.py --text "This product can cure diabetes."
```

## Testing

Run module-level tests when changing a module:

```powershell
python -m pytest knowledge_retrieval/tests
python -m pytest line_demo_app/tests
python -m pytest research_pipeline/tests
```

## Development Rules

- Do not commit `.env`, API keys, LINE tokens, Neo4j passwords, caches, or generated outputs.
- Keep module boundaries clear.
- Add focused tests for behavior changes.
- Keep Neo4j optional; Local CSV should remain usable.
- Do not describe `not_found` as safe.

## Safety Note

This system is for academic demonstration and preliminary risk screening only. It does not provide medical advice. A missing match does not mean the product or claim is safe. A found product record does not mean the product is suitable for every user.
