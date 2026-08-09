class LinkToolError(Exception):
    """Typed error used for stable failed payloads."""

    def __init__(self, error_type: str, message: str):
        super().__init__(message)
        self.error_type = error_type
        self.message = message


class ContentExtractionEmptyError(RuntimeError):
    """HTTP fetch 成功（拿到 HTML），但所有正文萃取層（JSON-LD／trafilatura／
    DOM／metadata fallback）都無法取得任何可用內容時使用。

    刻意繼承 RuntimeError（不是 LinkToolError）：既有呼叫端
    （link_analysis_service.py）已經有 `except RuntimeError` 分支，
    這裡沿用同一條路徑即可正常被接住，只是額外提供更精確的型別，
    讓呼叫端可以選擇性地區分「HTTP 抓取失敗」與「抓到了但抽不出內容」。
    """
