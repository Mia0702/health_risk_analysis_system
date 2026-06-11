import json

from bs4 import BeautifulSoup
import trafilatura

from config.settings import MIN_EXTRACTED_TEXT_LENGTH
from src.text_cleaner import clean_extracted_text, trim_boilerplate_sections


_ARTICLE_TYPES = {"NewsArticle", "Article", "BlogPosting"}
_ARTICLE_SELECTORS = [
    {"name": "article"},
    {"name": "main"},
    {"attrs": {"role": "main"}},
    {"attrs": {"class_": "article-body"}},
    {"attrs": {"class_": "article-content"}},
    {"attrs": {"class_": "post-content"}},
    {"attrs": {"class_": "entry-content"}},
    {"attrs": {"id": "article-body"}},
    {"attrs": {"id": "article-content"}},
    {"attrs": {"id": "main-content"}},
]


def extract_content_from_html(html: str, url: str | None = None) -> dict:
    """Extract title and main readable text from HTML."""
    if not html or not html.strip():
        raise RuntimeError("HTML content is empty.")

    for extractor in (
        lambda: extract_article_from_json_ld(html),
        lambda: extract_with_trafilatura_precision(html, url),
        lambda: extract_with_beautifulsoup_fallback(html),
    ):
        result = extractor()
        if result and _has_enough_text(result.get("text", "")):
            trimmed = trim_boilerplate_sections(result["text"])
            result["text"] = trimmed["text"]
            result["boilerplate_removed"] = trimmed["boilerplate_removed"]
            result["removed_sections"] = trimmed["removed_sections"]
            return result

    raise RuntimeError("Unable to extract enough readable page content.")


def extract_article_from_json_ld(html: str) -> dict | None:
    """Extract Article-like articleBody from JSON-LD script tags."""
    soup = BeautifulSoup(html, "lxml")
    scripts = soup.find_all("script", attrs={"type": "application/ld+json"})

    for script in scripts:
        raw_json = script.string or script.get_text()
        if not raw_json or not raw_json.strip():
            continue

        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            continue

        for node in _iter_json_ld_nodes(data):
            if not _is_article_node(node):
                continue

            article_body = node.get("articleBody")
            if not isinstance(article_body, str) or not article_body.strip():
                continue

            title = node.get("headline") or node.get("name") or ""
            if isinstance(title, dict):
                title = title.get("@value", "")

            return {
                "title": clean_extracted_text(str(title)),
                "text": clean_extracted_text(article_body),
                "method": "json_ld_article_body",
            }

    return None


def extract_with_trafilatura_precision(html: str, url: str | None = None) -> dict | None:
    """Extract main text with trafilatura configured for precision."""
    metadata = trafilatura.extract_metadata(html)
    title = metadata.title.strip() if metadata and metadata.title else _extract_title(html)

    text = trafilatura.extract(
        html,
        url=url,
        include_comments=False,
        include_tables=False,
        deduplicate=True,
        favor_precision=True,
        no_fallback=False,
        output_format="txt",
    )

    cleaned_text = clean_extracted_text(text or "")
    if not _has_enough_text(cleaned_text):
        return None

    return {
        "title": clean_extracted_text(title),
        "text": cleaned_text,
        "method": "trafilatura_precision",
    }


def extract_with_beautifulsoup_fallback(html: str) -> dict | None:
    """Conservative BeautifulSoup fallback for pages without structured article data."""
    soup = BeautifulSoup(html, "lxml")

    for element in soup(
        [
            "script",
            "style",
            "nav",
            "footer",
            "header",
            "aside",
            "noscript",
            "template",
            "svg",
        ]
    ):
        element.decompose()

    title = _extract_title_from_soup(soup)
    main_node = _find_article_node(soup) or soup.body
    text = main_node.get_text(separator="\n", strip=True) if main_node else ""
    cleaned_text = clean_extracted_text(text)

    if not _has_enough_text(cleaned_text):
        return None

    return {
        "title": clean_extracted_text(title),
        "text": cleaned_text,
        "method": "beautifulsoup_fallback",
    }


def _iter_json_ld_nodes(data):
    if isinstance(data, list):
        for item in data:
            yield from _iter_json_ld_nodes(item)
    elif isinstance(data, dict):
        yield data
        graph = data.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                yield from _iter_json_ld_nodes(item)


def _is_article_node(node: dict) -> bool:
    node_type = node.get("@type")
    if isinstance(node_type, str):
        return node_type in _ARTICLE_TYPES
    if isinstance(node_type, list):
        return any(item in _ARTICLE_TYPES for item in node_type)
    return False


def _find_article_node(soup: BeautifulSoup):
    for selector in _ARTICLE_SELECTORS:
        name = selector.get("name")
        attrs = selector.get("attrs", {})
        node = soup.find(name, **attrs) if name else soup.find(**attrs)
        if node:
            return node
    return None


def _extract_title(html: str) -> str:
    return _extract_title_from_soup(BeautifulSoup(html, "lxml"))


def _extract_title_from_soup(soup: BeautifulSoup) -> str:
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    og_title = soup.find("meta", property="og:title")
    if og_title and og_title.get("content"):
        return og_title["content"].strip()
    return ""


def _has_enough_text(text: str) -> bool:
    return len((text or "").strip()) >= MIN_EXTRACTED_TEXT_LENGTH
