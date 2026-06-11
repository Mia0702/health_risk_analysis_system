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
) -> dict:
    return {
        "status": "success",
        "source": {
            "tool": "link_tool",
            "type": "webpage",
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
        },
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
        },
        "input": {
            "original_url": original_url,
            "normalized_url": normalized_url,
        },
        "error": {
            "type": error_type,
            "message": message,
        },
    }
