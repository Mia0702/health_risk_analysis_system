from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_RETRIEVAL_ROOT = PROJECT_ROOT / "knowledge_retrieval"
if str(KNOWLEDGE_RETRIEVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(KNOWLEDGE_RETRIEVAL_ROOT))

from src.adapters.pgvector_adapter import PgVectorAdapter  # noqa: E402
from src.knowledge_retrieval_service import retrieve_rag_chunks  # noqa: E402


INSUFFICIENT_DATA_MESSAGE = "沒有找到足夠的已審核資料，無法根據目前知識庫確認。"


def _build_query_embedding(question: str, *, model: str, dimensions: int) -> list[float]:
    from openai import OpenAI

    response = OpenAI().embeddings.create(
        model=model,
        dimensions=dimensions,
        input=question,
    )
    vectors = [item.embedding for item in response.data]
    if len(vectors) != 1 or len(vectors[0]) != dimensions:
        raise ValueError("Embedding response count or dimensions are invalid")
    return vectors[0]


def _threshold_matches(matches: list[dict[str, Any]], threshold: float) -> list[dict[str, Any]]:
    return [match for match in matches if float(match.get("similarity", 0.0)) >= threshold]


def _source_identifier(match: dict[str, Any]) -> Any:
    metadata = match.get("metadata") or {}
    return match.get("source_identifier") or metadata.get("source_identifier") or match.get(
        "external_id"
    )


def format_results(matches: list[dict[str, Any]], *, threshold: float) -> str:
    verified_matches = _threshold_matches(matches, threshold)
    if not verified_matches:
        return INSUFFICIENT_DATA_MESSAGE

    lines = [f"找到 {len(verified_matches)} 筆已審核資料："]
    for index, match in enumerate(verified_matches, start=1):
        chunk_text = str(match.get("content") or match.get("chunk_text") or "")[:300]
        lines.extend(
            [
                f"\n[{index}]",
                f"document_id: {match.get('document_id')}",
                f"document_title: {match.get('document_title') or match.get('title')}",
                f"similarity: {float(match.get('similarity', 0.0)):.4f}",
                f"source_type: {match.get('source_type')}",
                f"source_url: {match.get('source_url') or match.get('source_uri')}",
                f"source_identifier: {_source_identifier(match)}",
                f"chunk_text: {chunk_text}",
            ]
        )
    return "\n".join(lines)


def query_rag(
    question: str,
    *,
    adapter: PgVectorAdapter,
    embed_query: Callable[[str, str, int], list[float]],
    threshold: float,
    top_k: int,
) -> str:
    embedding = embed_query(question, adapter.embedding_model, adapter.embedding_dimensions)
    result = retrieve_rag_chunks(
        embedding,
        match_threshold=threshold,
        match_count=top_k,
        embedding_model=adapter.embedding_model,
        adapter=adapter,
    )
    return format_results(result.get("matches", []), threshold=threshold)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Query approved evidence in Supabase PGVector")
    parser.add_argument("question")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--threshold", type=float)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.top_k <= 0 or args.top_k > 50:
        raise SystemExit("--top-k must be between 1 and 50")
    adapter = PgVectorAdapter()
    threshold = args.threshold if args.threshold is not None else adapter.match_threshold
    threshold = max(0.0, min(threshold, 1.0))
    if not adapter.available:
        print("Supabase PGVector 無法使用，未執行查詢。", file=sys.stderr)
        return 1
    try:
        output = query_rag(
            args.question,
            adapter=adapter,
            embed_query=lambda question, model, dimensions: _build_query_embedding(
                question, model=model, dimensions=dimensions
            ),
            threshold=threshold,
            top_k=args.top_k,
        )
    except Exception:
        print("RAG 查詢失敗，未輸出查詢憑證或設定內容。", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())