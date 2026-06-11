import argparse
import sys

from src.link_analysis_service import analyze_link
from src.url_normalizer import normalize_url
from src.url_validator import validate_url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract webpage title, main text, and embedded image candidates."
    )
    parser.add_argument("--url", required=True, help="HTTP/HTTPS webpage URL")
    args = parser.parse_args()

    print(f"原始 URL: {args.url}")

    try:
        validated_url = validate_url(args.url)
        normalization = normalize_url(validated_url)
        removed_query_params = normalization.get("removed_query_params", [])
        if removed_query_params:
            print(f"已清理追蹤參數：{', '.join(removed_query_params)}")
        print("正在抓取網頁...")
        result = analyze_link(args.url, save_outputs=True)
    except ValueError as exc:
        print("失敗類型: invalid_url", file=sys.stderr)
        print(f"錯誤訊息: {exc}", file=sys.stderr)
        return 2

    if result.get("status") == "success":
        outputs = result.get("outputs", {})
        content = result.get("content", {})
        cleanup = result.get("cleanup_metadata", {})
        removed_sections = cleanup.get("removed_sections", [])
        embedded_images = result.get("embedded_images", [])
        candidate_count = sum(
            1 for image in embedded_images if image.get("is_candidate_for_analysis")
        )

        print("成功擷取正文。")
        print(f"擷取方法: {content.get('extraction_method')}")
        print(
            "是否移除頁尾雜訊: "
            f"{'是' if cleanup.get('boilerplate_removed') else '否'}"
        )
        if removed_sections:
            print(f"已移除段落: {', '.join(removed_sections)}")
        print(f"找到網頁圖片總數: {len(embedded_images)}")
        print(f"候選分析圖片: {candidate_count}")
        print(f"TXT output: {outputs.get('result_text_file')}")
        print(f"JSON output: {outputs.get('result_json_file')}")
        return 0

    error = result.get("error", {})
    print(f"失敗類型: {error.get('type', 'unknown_error')}", file=sys.stderr)
    print(f"錯誤訊息: {error.get('message', 'Unknown error')}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
