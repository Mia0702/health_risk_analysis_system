from datetime import datetime
import os
from pathlib import Path
import re
import time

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


def _debug_section(title: str, content: str) -> None:
    """統一的除錯輸出格式，方便追查資料在哪一個步驟遺失（需求規格書第 4 點）。"""
    banner = "=" * 26
    print(f"\n{banner}\n【{title}】\n{banner}\n{content}\n")


def _call_openai_with_retry(call, max_attempts: int = 2, backoff_seconds: float = 1.5):
    """OpenAI 呼叫失敗時重試一次（例如短暫網路問題或 rate limit），避免單次抖動就整個分析失敗。

    只重試「呼叫本身失敗」的情況；重試後仍失敗就把最後一次的例外往外丟，
    交由上層（research_pipeline / report_agent）轉成給使用者看的中文友善訊息。
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return call()
        except Exception as exc:
            last_exc = exc
            print(f"[DEBUG] OpenAI 呼叫第 {attempt} 次失敗：{exc}")
            if attempt < max_attempts:
                time.sleep(backoff_seconds)
    raise last_exc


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

    user_prompt = build_user_prompt(text, source_tool, source_type)
    _debug_section(
        "OpenAI",
        f"送出的 Prompt：\nsystem:\n{SEMANTIC_EXTRACTION_SYSTEM_PROMPT}\n\nuser:\n{user_prompt}",
    )

    try:
        response = _call_openai_with_retry(
            lambda: client.responses.parse(
                model=OPENAI_MODEL,
                input=[
                    {
                        "role": "system",
                        "content": SEMANTIC_EXTRACTION_SYSTEM_PROMPT,
                    },
                    {
                        "role": "user",
                        "content": user_prompt,
                    },
                ],
                text_format=SemanticExtractionResult,
            )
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

    _debug_section("GPT Result", f"解析後的完整 JSON：\n{payload}")

    extracted_information = payload.get("extracted_information", {}) or {}
    label_info = extracted_information.get("label_information", {}) or {}
    claims = extracted_information.get("claims", []) or []
    _debug_section(
        "Controller Agent",
        (
            f"萃取的產品名稱：{label_info.get('product_name')}\n"
            f"萃取的品牌：{label_info.get('brand_name')}\n"
            f"萃取的內容量：{label_info.get('net_content')}\n"
            f"萃取的使用方式：{label_info.get('usage')}\n"
            f"萃取的宣稱數量：{len(claims)}\n"
            f"萃取的宣稱內容：{[claim.get('claim_text') for claim in claims if isinstance(claim, dict)]}"
        ),
    )

    if save_output:
        stem = _safe_output_stem(output_stem)
        output_path = Path(DEFAULT_OUTPUT_DIR) / f"{stem}_semantic_extraction.json"
        write_json_output(payload, output_path)

    return payload
