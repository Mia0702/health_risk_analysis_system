from __future__ import annotations

from pathlib import Path

from config.settings import (
    LINK_IMAGE_DOWNLOAD_DIR,
    DEFAULT_LINK_IMAGE_ENGINE,
    LOW_VALUE_IMAGE_TEXT_PATTERNS,
    MAX_LINK_IMAGE_ATTEMPTS,
    MAX_SUCCESSFUL_LINK_IMAGE_ANALYSES,
)
from src.image_bridge import (
    extract_text_from_image_tool_result,
    run_image_tool,
)
from src.link_image_downloader import download_link_candidate_image
from src.link_image_selector import select_candidate_link_images
from src.semantic_bridge import run_semantic_extraction


def _is_meaningful_image_analysis_text(text: str | None) -> bool:
    if not isinstance(text, str):
        return False

    normalized = text.strip()
    if not normalized:
        return False

    lowered = normalized.lower()
    for pattern in LOW_VALUE_IMAGE_TEXT_PATTERNS:
        if pattern in lowered:
            return False

    return len(normalized) >= 12


def analyze_link_embedded_images(
    embedded_images: list[dict],
    save_outputs: bool = True,
    progress_callback=None,
) -> dict:
    selected_images = select_candidate_link_images(
        embedded_images, max_images=len(embedded_images)
    )
    download_dir = Path(LINK_IMAGE_DOWNLOAD_DIR)

    image_analysis_results: list[dict] = []
    failed_images: list[dict] = []
    skipped_or_low_value_images: list[dict] = []

    successful_count = 0
    candidate_images_attempted = 0

    attempted_candidates = selected_images[:MAX_LINK_IMAGE_ATTEMPTS]

    for attempt_index, image_info in enumerate(attempted_candidates, start=1):
        candidate_images_attempted += 1
        if progress_callback:
            progress_callback(
                "embedded_image_download_started",
                f"[{attempt_index}/{len(attempted_candidates)}] Downloading candidate image...",
            )

        download_result = download_link_candidate_image(
            image_info=image_info,
            output_dir=download_dir,
            index=attempt_index,
        )

        image_analysis_payload = {
            "source_image": {
                "image_url": image_info.get("image_url"),
                "candidate_score": image_info.get("candidate_score"),
                "candidate_reasons": image_info.get("candidate_reasons"),
            },
            "download_stage": download_result,
            "image_tool_stage": None,
            "semantic_extraction_stage": None,
        }

        if download_result["status"] != "success":
            failed_images.append(
                {
                    "image_url": image_info.get("image_url"),
                    "failed_stage": "download",
                    "error_message": download_result["error"]["message"],
                }
            )
            image_analysis_results.append(image_analysis_payload)
            if progress_callback:
                progress_callback(
                    "embedded_image_failed",
                    f"[{attempt_index}/{len(attempted_candidates)}] Failed at download: {download_result['error']['message']}",
                )
            continue

        image_path = download_result["downloaded_image_path"]
        if progress_callback:
            progress_callback(
                "embedded_image_tool_started",
                f"[{attempt_index}/{len(attempted_candidates)}] Running Image Tool...",
            )
        try:
            image_tool_result = run_image_tool(
                image_path=image_path,
                engine=DEFAULT_LINK_IMAGE_ENGINE,
                save_outputs=save_outputs,
            )
            analysis_text = extract_text_from_image_tool_result(image_tool_result)
            image_analysis_payload["image_tool_stage"] = {
                "status": "success",
                "tool_result": image_tool_result,
                "analysis_text": analysis_text,
            }
        except Exception as exc:
            failed_images.append(
                {
                    "image_url": image_info.get("image_url"),
                    "failed_stage": "image_tool",
                    "error_message": str(exc),
                }
            )
            image_analysis_payload["image_tool_stage"] = {
                "status": "failed",
                "error_message": str(exc),
            }
            image_analysis_results.append(image_analysis_payload)
            if progress_callback:
                progress_callback(
                    "embedded_image_failed",
                    f"[{attempt_index}/{len(attempted_candidates)}] Failed at image_tool: {exc}",
                )
            continue

        if not _is_meaningful_image_analysis_text(analysis_text):
            skipped_or_low_value_images.append(
                {
                    "image_url": image_info.get("image_url"),
                    "reason": "no_meaningful_text",
                    "analysis_text": analysis_text,
                }
            )
            image_analysis_payload["semantic_extraction_stage"] = {
                "status": "skipped",
                "reason": "no_meaningful_text",
            }
            image_analysis_results.append(image_analysis_payload)
            if progress_callback:
                progress_callback(
                    "embedded_image_skipped",
                    f"[{attempt_index}/{len(attempted_candidates)}] Skipped: no meaningful text extracted.",
                )
            continue

        if progress_callback:
            progress_callback(
                "embedded_image_semantic_started",
                f"[{attempt_index}/{len(attempted_candidates)}] Running Semantic Extraction for embedded image...",
            )
        try:
            semantic_result = run_semantic_extraction(
                text=analysis_text,
                source_tool="image_tool",
                source_type="link_embedded_image_ocr_text",
            )
            image_analysis_payload["semantic_extraction_stage"] = {
                "status": "success",
                "semantic_result": semantic_result,
            }
            successful_count += 1
            image_analysis_results.append(image_analysis_payload)
            if progress_callback:
                progress_callback(
                    "embedded_image_completed",
                    f"[{attempt_index}/{len(attempted_candidates)}] Completed. Successful embedded images: {successful_count}/{MAX_SUCCESSFUL_LINK_IMAGE_ANALYSES}",
                )
        except Exception as exc:
            failed_images.append(
                {
                    "image_url": image_info.get("image_url"),
                    "failed_stage": "semantic_extraction",
                    "error_message": str(exc),
                }
            )
            image_analysis_payload["semantic_extraction_stage"] = {
                "status": "failed",
                "error_message": str(exc),
            }
            image_analysis_results.append(image_analysis_payload)
            if progress_callback:
                progress_callback(
                    "embedded_image_failed",
                    f"[{attempt_index}/{len(attempted_candidates)}] Failed at semantic_extraction: {exc}",
                )

        if successful_count >= MAX_SUCCESSFUL_LINK_IMAGE_ANALYSES:
            break

    if progress_callback:
        progress_callback(
            "embedded_image_summary",
            f"Embedded image attempts: {candidate_images_attempted} Successful embedded image analyses: {successful_count}",
        )

    return {
        "selected_images": selected_images,
        "image_analysis_results": image_analysis_results,
        "failed_images": failed_images,
        "skipped_or_low_value_images": skipped_or_low_value_images,
        "candidate_images_attempted": candidate_images_attempted,
        "successful_image_semantic_results": successful_count,
    }
