from __future__ import annotations

from config.settings import MAX_LINK_CANDIDATE_IMAGES, MIN_LINK_IMAGE_CANDIDATE_SCORE


def select_candidate_link_images(
    embedded_images: list[dict],
    max_images: int = MAX_LINK_CANDIDATE_IMAGES,
    min_score: float = MIN_LINK_IMAGE_CANDIDATE_SCORE,
) -> list[dict]:
    if not embedded_images:
        return []

    candidates: list[dict] = []
    for image in embedded_images:
        if not isinstance(image, dict):
            continue

        if image.get("is_candidate_for_analysis") is not True:
            continue

        try:
            score = float(image.get("candidate_score", 0))
        except (TypeError, ValueError):
            continue

        if score < min_score:
            continue

        image_url = image.get("image_url")
        if not isinstance(image_url, str) or not image_url.strip():
            continue

        candidates.append(image)

    candidates.sort(
        key=lambda item: float(item.get("candidate_score", 0)),
        reverse=True,
    )

    return candidates[:max_images]
