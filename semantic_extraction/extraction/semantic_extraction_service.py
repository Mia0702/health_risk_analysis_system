from datetime import datetime
import os
from pathlib import Path
import re

from openai import OpenAI

from config.settings import DEFAULT_OUTPUT_DIR, OPENAI_MODEL
from .result_formatter import to_payload, write_json_output
from .schemas import (
    RawContent,
    SemanticExtractionResult,
    SourceInfo,
)
from .semantic_extraction_prompt import (
    SEMANTIC_EXTRACTION_SYSTEM_PROMPT,
    build_user_prompt,
)


def _safe_output_stem(output_stem: str | None) -> str:
    if output_stem:
        normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", output_stem).strip("._")
        if normalized:
            return normalized
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def extract_semantic_information(
    text: str,
    source_tool: str = "unknown",
    source_type: str = "text",
    save_output: bool = True,
    output_stem: str | None = None,
) -> dict:
    """Extract semantic information from text using OpenAI Structured Outputs."""
    if not text or not text.strip():
        raise ValueError("text must not be empty.")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. Add it to .env or export it as an environment variable."
        )

    client = OpenAI(api_key=api_key)

    try:
        response = client.responses.parse(
            model=OPENAI_MODEL,
            input=[
                {
                    "role": "system",
                    "content": SEMANTIC_EXTRACTION_SYSTEM_PROMPT,
                },
                {
                    "role": "user",
                    "content": build_user_prompt(text, source_tool, source_type),
                },
            ],
            text_format=SemanticExtractionResult,
        )
    except Exception as exc:
        raise RuntimeError(f"OpenAI semantic extraction request failed: {exc}") from exc

    parsed = response.output_parsed
    if parsed is None:
        raise RuntimeError("OpenAI response did not include parsed structured output.")

    final_result = SemanticExtractionResult(
        status="success",
        source=SourceInfo(tool=source_tool, type=source_type),
        raw_content=RawContent(text=text),
        extracted_information=parsed.extracted_information,
    )
    payload = to_payload(final_result)

    if save_output:
        stem = _safe_output_stem(output_stem)
        output_path = Path(DEFAULT_OUTPUT_DIR) / f"{stem}_semantic_extraction.json"
        write_json_output(payload, output_path)

    return payload
