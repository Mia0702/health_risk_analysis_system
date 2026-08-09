import json

from bs4 import BeautifulSoup
import trafilatura

from config.settings import MIN_EXTRACTED_TEXT_LENGTH
from src.errors import ContentExtractionEmptyError
from src.text_cleaner import clean_extracted_text, trim_boilerplate_sections


_ARTICLE_TYPES = {"NewsArticle", "Article", "BlogPosting"}
_PRODUCT_TYPES = {"Product"}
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
    # 一般電商／品牌商品頁常見的主要內容容器，與新聞文章 selector 並列，
    # 不是只為特定網站寫的 selector，適用於任何使用這類慣例 class 的網站。
    {"attrs": {"class_": "product-detail"}},
    {"attrs": {"class_": "product-info"}},
    {"attrs": {"class_": "product-content"}},
    {"attrs": {"id": "product-detail"}},
    {"attrs": {"id": "product-info"}},
]
_STRIP_TAGS = ["script", "style", "nav", "footer", "header", "aside", "noscript", "template", "svg", "form"]


def extract_content_from_html(html: str, url: str | None = None) -> dict:
    """Extract title and main readable text from HTML.

    多層 fallback（見需求規格書「一般電商／品牌產品頁」修正）：
    1. JSON-LD 文章型內容（既有）。
    2. JSON-LD Product 結構化資料（新增：brand／name／description／sku／image）。
    3. Trafilatura 正文萃取（既有）。
    4. BeautifulSoup DOM fallback（既有，selector 已擴充涵蓋一般商品頁）。
    5. 以上皆未達 MIN_EXTRACTED_TEXT_LENGTH 時，改用 OpenGraph／meta
       description／JSON-LD（即使很短）／<title>／<h1> 組成 partial_success
       結果，不得直接視為整個網址分析失敗。

    無論最終文字內容來自哪一層，只要偵測到 JSON-LD Product 的品牌／商品
    名稱，都會被附加到結果（brand_name／product_name／sku／product_images），
    並在正文前面加上明確的「品牌：」「商品名稱：」行，確保下游 semantic
    extraction 一定看得到這些關鍵資訊，不受哪一層贏得正文萃取影響。
    """
    if not html or not html.strip():
        raise RuntimeError("HTML content is empty.")

    product_metadata = extract_product_from_json_ld(html)
    og_metadata = extract_opengraph_metadata(html)

    candidates = (
        lambda: extract_article_from_json_ld(html),
        lambda: product_metadata if product_metadata and _has_enough_text(product_metadata.get("text", "")) else None,
        lambda: extract_with_trafilatura_precision(html, url),
        lambda: extract_with_beautifulsoup_fallback(html),
    )

    for extractor in candidates:
        result = extractor()
        if result and _has_enough_text(result.get("text", "")):
            trimmed = trim_boilerplate_sections(result["text"])
            result["text"] = trimmed["text"]
            result["boilerplate_removed"] = trimmed["boilerplate_removed"]
            result["removed_sections"] = trimmed["removed_sections"]
            _attach_product_metadata(result, product_metadata)
            _prepend_structured_product_summary(result, product_metadata)
            result["extraction_status"] = "success"
            return result

    partial = _build_partial_success_result(product_metadata, og_metadata)
    if partial:
        _attach_product_metadata(partial, product_metadata)
        partial["extraction_status"] = "partial_success"
        return partial

    raise ContentExtractionEmptyError("Unable to extract enough readable page content.")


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


def extract_product_from_json_ld(html: str) -> dict | None:
    """Extract schema.org Product structured data from JSON-LD script tags.

    一般電商／品牌商品頁常見用這種格式標示商品資訊（name／brand／
    description／sku／image），跟新聞文章的 articleBody 是完全不同的結構，
    需要獨立處理，不得沿用 _is_article_node() 的判斷邏輯。查無 Product
    節點時回傳 None，不視為錯誤（頁面本來就可能沒有 JSON-LD）。
    """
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
            if not _is_product_node(node):
                continue

            name = node.get("name")
            if not isinstance(name, str) or not name.strip():
                continue

            brand = node.get("brand")
            brand_name = None
            if isinstance(brand, dict):
                brand_candidate = brand.get("name")
                brand_name = brand_candidate if isinstance(brand_candidate, str) else None
            elif isinstance(brand, str):
                brand_name = brand

            description = node.get("description")
            description = description.strip() if isinstance(description, str) else ""

            sku = node.get("sku")
            sku = str(sku).strip() if sku is not None and str(sku).strip() else None

            images = node.get("image")
            if isinstance(images, str):
                images = [images]
            elif not isinstance(images, list):
                images = []
            images = [str(image) for image in images if isinstance(image, str) and image.strip()]

            return {
                "title": clean_extracted_text(str(name)),
                "text": clean_extracted_text(description),
                "method": "json_ld_product",
                "brand_name": clean_extracted_text(brand_name) if brand_name else None,
                "product_name": clean_extracted_text(str(name)),
                "sku": sku,
                "product_images": images,
            }

    return None


def extract_opengraph_metadata(html: str) -> dict:
    """Extract OpenGraph／meta description／<title>／<h1>，一律回傳 dict，
    找不到的欄位為 None，不當作錯誤（用於 partial_success 的最後備援）。
    """
    soup = BeautifulSoup(html, "lxml")

    og_title_tag = soup.find("meta", property="og:title")
    og_description_tag = soup.find("meta", property="og:description")
    meta_description_tag = soup.find("meta", attrs={"name": "description"})
    title_tag = soup.title
    h1_tag = soup.find("h1")

    return {
        "og_title": _meta_content(og_title_tag),
        "og_description": _meta_content(og_description_tag),
        "meta_description": _meta_content(meta_description_tag),
        "dom_title": clean_extracted_text(title_tag.get_text()) if title_tag and title_tag.get_text() else None,
        "dom_h1": clean_extracted_text(h1_tag.get_text()) if h1_tag and h1_tag.get_text() else None,
    }


def _meta_content(tag) -> str | None:
    if not tag:
        return None
    content = tag.get("content")
    if not content or not str(content).strip():
        return None
    return clean_extracted_text(str(content))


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

    for element in soup(_STRIP_TAGS):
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


def _build_partial_success_result(product_metadata: dict | None, og_metadata: dict) -> dict | None:
    """所有主要正文萃取（JSON-LD 文章／Product／trafilatura／DOM）都拿不到
    足夠文字時的最後備援：只要能取得 title／product name／brand／
    OpenGraph／meta description／<h1> 其中之一，就組成 partial_success
    結果，不得直接判定整個網址分析失敗。
    """
    title = (
        (product_metadata or {}).get("product_name")
        or og_metadata.get("og_title")
        or og_metadata.get("dom_title")
        or og_metadata.get("dom_h1")
        or ""
    )

    text_parts: list[str] = []
    if product_metadata:
        if product_metadata.get("brand_name"):
            text_parts.append(f"品牌：{product_metadata['brand_name']}")
        if product_metadata.get("product_name"):
            text_parts.append(f"商品名稱：{product_metadata['product_name']}")
        if product_metadata.get("text"):
            text_parts.append(product_metadata["text"])

    if og_metadata.get("og_title") and og_metadata["og_title"] not in text_parts:
        text_parts.append(og_metadata["og_title"])
    if og_metadata.get("og_description"):
        text_parts.append(og_metadata["og_description"])
    elif og_metadata.get("meta_description"):
        text_parts.append(og_metadata["meta_description"])
    if og_metadata.get("dom_h1") and og_metadata["dom_h1"] not in text_parts:
        text_parts.append(og_metadata["dom_h1"])

    text = clean_extracted_text("\n".join(part for part in text_parts if part and part.strip()))
    if not text.strip():
        return None

    return {
        "title": clean_extracted_text(title),
        "text": text,
        "method": "metadata_fallback",
    }


def _attach_product_metadata(result: dict, product_metadata: dict | None) -> None:
    if product_metadata:
        result["brand_name"] = product_metadata.get("brand_name")
        result["product_name"] = product_metadata.get("product_name")
        result["sku"] = product_metadata.get("sku")
        result["product_images"] = product_metadata.get("product_images") or []
    else:
        result.setdefault("brand_name", None)
        result.setdefault("product_name", None)
        result.setdefault("sku", None)
        result.setdefault("product_images", [])


def _prepend_structured_product_summary(result: dict, product_metadata: dict | None) -> None:
    """不論最終正文由哪一層萃取贏得（包括 json_ld_product 本身），只要偵測到
    JSON-LD Product 的品牌／商品名稱，都在正文最前面加上明確的「品牌：」
    「商品名稱：」行。

    這裡刻意不因為 method == "json_ld_product" 就跳過：下游只會把
    result["text"] 這個欄位送進 semantic extraction（見
    research_pipeline/src/link_bridge.py::extract_text_from_link_tool_result()，
    只取 content.text，不含 title），而 json_ld_product candidate 的 text
    只是商品 description（例如「大研rTG形式魚油。每份1200mg含有...」），
    不一定包含完整、正式的品牌／商品名稱字串，若略過會讓 semantic
    extraction 誤判成較不精確的名稱。
    """
    if not product_metadata:
        return

    lines = []
    if product_metadata.get("brand_name"):
        lines.append(f"品牌：{product_metadata['brand_name']}")
    if product_metadata.get("product_name"):
        lines.append(f"商品名稱：{product_metadata['product_name']}")
    if not lines:
        return

    prefix = "\n".join(lines)
    existing_text = result.get("text", "")
    if prefix in existing_text:
        return
    result["text"] = f"{prefix}\n\n{existing_text}" if existing_text else prefix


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


def _is_product_node(node: dict) -> bool:
    node_type = node.get("@type")
    if isinstance(node_type, str):
        return node_type in _PRODUCT_TYPES
    if isinstance(node_type, list):
        return any(item in _PRODUCT_TYPES for item in node_type)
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
