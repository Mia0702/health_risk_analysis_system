from __future__ import annotations

import hashlib
from pathlib import Path

import requests

from config.settings import (
    LINK_IMAGE_DOWNLOAD_TIMEOUT,
    LINK_IMAGE_DOWNLOAD_DIR,
    SUPPORTED_DOWNLOADED_IMAGE_CONTENT_TYPES,
)


_CONTENT_TYPE_EXTENSION_MAP = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


def _extension_for_content_type(content_type: str) -> str | None:
    normalized = content_type.split(";")[0].strip().lower()
    return _CONTENT_TYPE_EXTENSION_MAP.get(normalized)


def download_link_candidate_image(
    image_info: dict,
    output_dir: Path,
    index: int,
) -> dict:
    image_url = image_info.get("image_url")
    if not isinstance(image_url, str) or not image_url.strip():
        return {
            "status": "failed",
            "image_url": image_url,
            "downloaded_image_path": None,
            "error": {
                "type": "download_error",
                "message": "image_url is missing or invalid.",
            },
        }

    try:
        response = requests.get(image_url, timeout=LINK_IMAGE_DOWNLOAD_TIMEOUT)
        response.raise_for_status()
    except Exception as exc:
        return {
            "status": "failed",
            "image_url": image_url,
            "downloaded_image_path": None,
            "error": {
                "type": "download_error",
                "message": str(exc),
            },
        }

    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if content_type not in SUPPORTED_DOWNLOADED_IMAGE_CONTENT_TYPES:
        return {
            "status": "failed",
            "image_url": image_url,
            "downloaded_image_path": None,
            "error": {
                "type": "download_error",
                "message": (
                    f"Unsupported content type: {content_type}. "
                    f"Supported types: {SUPPORTED_DOWNLOADED_IMAGE_CONTENT_TYPES}."
                ),
            },
        }

    extension = _extension_for_content_type(content_type)
    if not extension:
        return {
            "status": "failed",
            "image_url": image_url,
            "downloaded_image_path": None,
            "error": {
                "type": "download_error",
                "message": f"Could not derive file extension from Content-Type: {content_type}.",
            },
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    short_hash = hashlib.sha256(image_url.encode("utf-8")).hexdigest()[:8]
    file_name = f"link_image_{index}_{short_hash}.{extension}"
    downloaded_image_path = output_dir / file_name

    try:
        downloaded_image_path.write_bytes(response.content)
    except Exception as exc:
        return {
            "status": "failed",
            "image_url": image_url,
            "downloaded_image_path": None,
            "error": {
                "type": "download_error",
                "message": str(exc),
            },
        }

    return {
        "status": "success",
        "image_url": image_url,
        "downloaded_image_path": str(downloaded_image_path),
        "content_type": content_type,
        "file_name": file_name,
    }
