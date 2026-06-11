import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config.settings import (
    MAX_RETRIES,
    REQUEST_TIMEOUT,
    RETRY_BACKOFF_FACTOR,
    RETRY_STATUS_CODES,
    USER_AGENT,
)
from src.errors import LinkToolError


def build_retry_session() -> requests.Session:
    """Build a requests session with conservative retry behavior for GET."""
    retry = Retry(
        total=MAX_RETRIES,
        connect=MAX_RETRIES,
        read=MAX_RETRIES,
        backoff_factor=RETRY_BACKOFF_FACTOR,
        status_forcelist=RETRY_STATUS_CODES,
        allowed_methods=["GET"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def fetch_page(url: str) -> dict:
    """Fetch an HTML page and return response metadata plus HTML text."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }

    session = build_retry_session()
    try:
        response = session.get(
            url,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
        )
    except requests.exceptions.Timeout as exc:
        raise LinkToolError(
            "timeout_error",
            f"Request timed out after connect={REQUEST_TIMEOUT[0]}s, read={REQUEST_TIMEOUT[1]}s.",
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise LinkToolError("connection_error", str(exc)) from exc
    except requests.exceptions.RequestException as exc:
        raise LinkToolError("unknown_error", str(exc)) from exc

    status_code = response.status_code
    content_type = response.headers.get("Content-Type", "")

    if status_code != 200:
        raise LinkToolError(
            "http_status_error",
            f"HTTP request failed with status code {status_code}.",
        )

    lowered_content_type = content_type.lower()
    if (
        "text/html" not in lowered_content_type
        and "application/xhtml+xml" not in lowered_content_type
    ):
        raise LinkToolError(
            "unsupported_content_type",
            f"Unsupported content type: {content_type or 'unknown'}",
        )

    if not response.text.strip():
        raise LinkToolError("extraction_error", "Fetched page is empty.")

    return {
        "final_url": response.url,
        "html_content": response.text,
        "status_code": status_code,
        "content_type": content_type,
    }
