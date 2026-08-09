# fetch_failed：HTTP 層本身失敗（timeout／連線失敗／403／429／5xx／不支援的
# content type），代表「這個網頁目前真的讀不到」。
# 其餘 error_type（例如 content_extraction_empty）代表 HTTP 已經成功，只是
# 正文萃取層拿不到內容，語意上完全不同，不得混用同一句「網頁無法開啟」文案。
_FETCH_FAILED_ERROR_TYPES = {
    "timeout_error",
    "connection_error",
    "http_status_error",
    "unsupported_content_type",
}


def _classify_failure(error_type: str) -> str:
    return "fetch_failed" if error_type in _FETCH_FAILED_ERROR_TYPES else error_type


def build_link_result_payload(
    original_url: str,
    normalized_url: str,
    final_url: str,
    title: str,
    text: str,
    extraction_method: str,
    removed_query_params: list[str],
    status_code: int,
    content_type: str,
    boilerplate_removed: bool,
    removed_sections: list[str],
    embedded_images: list[dict],
    result_text_file: str | None,
    result_json_file: str | None,
    extraction_status: str = "success",
    brand_name: str | None = None,
    product_name: str | None = None,
    sku: str | None = None,
    product_images: list[str] | None = None,
) -> dict:
    return {
        "status": "success",
        "source": {
            "tool": "link_tool",
            "type": "webpage",
            # 品牌／商業網站來源，不是官方（TFDA）驗證來源；即使抽到品牌與
            # 商品名稱，也只能當作使用者提供的查詢線索，不得標記成官方資料。
            "source_type": "brand_website",
        },
        "input": {
            "original_url": original_url,
            "normalized_url": normalized_url,
        },
        "request_metadata": {
            "removed_query_params": removed_query_params,
            "http_status_code": status_code,
            "content_type": content_type,
        },
        "cleanup_metadata": {
            "boilerplate_removed": boilerplate_removed,
            "removed_sections": removed_sections,
        },
        "content": {
            "final_url": final_url,
            "title": title,
            "text": text,
            "extraction_method": extraction_method,
            # success／partial_success：partial_success 代表主要正文萃取
            # （JSON-LD／trafilatura／DOM）都沒有拿到足夠文字，改用
            # OpenGraph／meta description／簡短 JSON-LD／標題等組成的
            # 精簡結果，呼叫端不得因此判定整個網址分析失敗。
            "extraction_status": extraction_status,
            # 以下三個欄位僅來自 JSON-LD Product 結構化資料，查無時一律為
            # None／空陣列，不得由 AI 或其他方式自行猜測。
            "brand_name": brand_name,
            "product_name": product_name,
            "sku": sku,
        },
        "product_images": product_images or [],
        "embedded_images": embedded_images,
        "outputs": {
            "result_text_file": result_text_file,
            "result_json_file": result_json_file,
        },
    }


def build_failed_link_result_payload(
    original_url: str,
    normalized_url: str | None,
    error_type: str,
    message: str,
) -> dict:
    return {
        "status": "failed",
        "source": {
            "tool": "link_tool",
            "type": "webpage",
            "source_type": "brand_website",
        },
        "input": {
            "original_url": original_url,
            "normalized_url": normalized_url,
        },
        "error": {
            "type": error_type,
            # failure_category：fetch_failed（HTTP 層失敗，網頁真的讀不到）
            # 或維持原始 error_type（例如 content_extraction_empty，代表
            # HTTP 成功但抽不出內容）。上層依這個欄位分開組錯誤文案，
            # 不得再用同一句「網頁無法開啟」概括所有失敗原因。
            "failure_category": _classify_failure(error_type),
            "message": message,
        },
    }
