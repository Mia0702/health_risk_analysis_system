from pathlib import PurePosixPath
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from config.settings import (
    IMAGE_CANDIDATE_KEYWORDS,
    IMAGE_CANDIDATE_SCORE_THRESHOLD,
    IMAGE_IGNORE_KEYWORDS,
)
from src.text_cleaner import clean_extracted_text


_IMAGE_SOURCE_ATTRS = ("src", "data-src", "data-lazy-src", "data-original")
_PROMOTIONAL_FILENAME_KEYWORDS = (
    "banner",
    "ad",
    "promo",
    "product",
    "health",
    "supplement",
)


def extract_embedded_images(
    html: str,
    base_url: str,
    article_text: str | None = None,
) -> list[dict]:
    """Extract and score embedded webpage images without downloading them."""
    if not html or not html.strip():
        return []

    soup = BeautifulSoup(html, "lxml")
    images_by_url = {}

    for img in soup.find_all("img"):
        image_src = _extract_image_src(img)
        image_url = _normalize_image_url(image_src, base_url)
        if not image_url:
            continue

        image_info = {
            "image_url": image_url,
            "alt_text": _clean_optional_text(img.get("alt")),
            "title_text": _clean_optional_text(img.get("title")),
            "caption": _extract_caption(img),
            "nearby_text": _extract_nearby_text(img, article_text),
            "location_hint": _infer_location_hint(img),
            "width": _parse_dimension(img.get("width")),
            "height": _parse_dimension(img.get("height")),
            "is_candidate_for_analysis": False,
            "candidate_score": 0.0,
            "candidate_reasons": [],
        }
        image_info = score_embedded_image_candidate(image_info)

        existing = images_by_url.get(image_url)
        if existing is None or image_info["candidate_score"] > existing["candidate_score"]:
            images_by_url[image_url] = image_info

    return list(images_by_url.values())


def score_embedded_image_candidate(image_info: dict) -> dict:
    """Apply simple explainable heuristics to score image analysis candidates."""
    score = 0.0
    reasons = []
    image_url_lower = (image_info.get("image_url") or "").lower()

    if any(keyword in image_url_lower for keyword in IMAGE_IGNORE_KEYWORDS):
        image_info["is_candidate_for_analysis"] = False
        image_info["candidate_score"] = 0.0
        image_info["candidate_reasons"] = ["ignored_decorative_or_tracking_image"]
        return image_info

    location_hint = image_info.get("location_hint")
    if location_hint == "article_body":
        score += 0.25
        reasons.append("inside_article_body")
    elif location_hint == "main_content":
        score += 0.2
        reasons.append("inside_main_content")

    width = image_info.get("width")
    height = image_info.get("height")
    if _is_large_image(width, height):
        score += 0.3
        reasons.append("large_image")
    elif _is_medium_image(width, height):
        score += 0.18
        reasons.append("medium_or_large_image")

    keyword_fields = (
        ("alt_text", "alt_text_contains_claim_keyword"),
        ("title_text", "title_text_contains_claim_keyword"),
        ("caption", "caption_contains_claim_keyword"),
        ("nearby_text", "nearby_text_contains_claim_keyword"),
    )
    for field, reason in keyword_fields:
        if _contains_claim_keyword(image_info.get(field)):
            score += 0.22
            reasons.append(reason)

    if location_hint in ("article_body", "main_content") and _contains_claim_keyword(
        image_info.get("nearby_text")
    ):
        score += 0.08
        reasons.append("body_image_nearby_text_claim_keyword")

    filename = PurePosixPath(urlparse(image_info.get("image_url") or "").path).name.lower()
    if any(keyword in filename for keyword in _PROMOTIONAL_FILENAME_KEYWORDS):
        score += 0.12
        reasons.append("filename_suggests_promotional_image")

    score = min(score, 1.0)
    image_info["is_candidate_for_analysis"] = score >= IMAGE_CANDIDATE_SCORE_THRESHOLD
    image_info["candidate_score"] = round(score, 2)
    image_info["candidate_reasons"] = reasons
    return image_info


def _extract_image_src(img) -> str | None:
    for attr in _IMAGE_SOURCE_ATTRS:
        value = img.get(attr)
        if value:
            return value.strip()

    srcset = img.get("srcset")
    if srcset:
        return _select_srcset_url(srcset)

    picture = img.find_parent("picture")
    if picture:
        for source in picture.find_all("source"):
            source_srcset = source.get("srcset")
            if source_srcset:
                return _select_srcset_url(source_srcset)

    return None


def _select_srcset_url(srcset: str) -> str | None:
    candidates = []
    for item in srcset.split(","):
        parts = item.strip().split()
        if parts:
            candidates.append(parts[0])
    return candidates[-1] if candidates else None


def _normalize_image_url(image_src: str | None, base_url: str) -> str | None:
    if not image_src:
        return None
    absolute_url = urljoin(base_url, image_src.strip())
    parsed = urlparse(absolute_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return absolute_url


def _extract_caption(img) -> str | None:
    figure = img.find_parent("figure")
    if not figure:
        return None
    figcaption = figure.find("figcaption")
    if not figcaption:
        return None
    return _clean_optional_text(figcaption.get_text(" ", strip=True))


def _extract_nearby_text(img, article_text: str | None = None) -> str | None:
    texts = []
    parent = img.parent
    if parent:
        parent_text = parent.get_text(" ", strip=True)
        if parent_text:
            texts.append(parent_text)

    for sibling in list(img.find_previous_siblings(limit=2)) + list(img.find_next_siblings(limit=2)):
        sibling_text = sibling.get_text(" ", strip=True)
        if sibling_text:
            texts.append(sibling_text)

    cleaned = clean_extracted_text(" ".join(texts))
    if not cleaned and article_text:
        cleaned = clean_extracted_text(article_text[:300])
    if not cleaned:
        return None
    return cleaned[:300].rstrip()


def _infer_location_hint(img) -> str:
    for ancestor in [img, *img.parents]:
        name = getattr(ancestor, "name", None)
        attrs_text = _attrs_text(ancestor)
        if name == "article":
            return "article_body"
        if name == "main":
            return "main_content"
        if name == "header":
            return "header"
        if name == "footer":
            return "footer"
        if name == "aside":
            return "sidebar"
        if re.search(r"article|post|entry|story|content", attrs_text):
            return "article_body"
        if re.search(r"main", attrs_text):
            return "main_content"
        if re.search(r"header|masthead", attrs_text):
            return "header"
        if re.search(r"footer", attrs_text):
            return "footer"
        if re.search(r"sidebar|aside|related", attrs_text):
            return "sidebar"
    return "unknown"


def _attrs_text(node) -> str:
    if not hasattr(node, "attrs"):
        return ""
    values = []
    for key in ("id", "class", "role"):
        value = node.attrs.get(key)
        if isinstance(value, list):
            values.extend(str(item).lower() for item in value)
        elif value:
            values.append(str(value).lower())
    return " ".join(values)


def _parse_dimension(value) -> int | None:
    if value is None:
        return None
    match = re.search(r"\d+", str(value))
    return int(match.group(0)) if match else None


def _clean_optional_text(value) -> str | None:
    if value is None:
        return None
    cleaned = clean_extracted_text(str(value))
    return cleaned or None


def _contains_claim_keyword(text: str | None) -> bool:
    if not text:
        return False
    return any(keyword in text for keyword in IMAGE_CANDIDATE_KEYWORDS)


def _is_medium_image(width: int | None, height: int | None) -> bool:
    return (width is not None and width >= 300) or (height is not None and height >= 200)


def _is_large_image(width: int | None, height: int | None) -> bool:
    return (width is not None and width >= 600) or (height is not None and height >= 350)
