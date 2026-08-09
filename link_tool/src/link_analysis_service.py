from src.content_extractor import extract_content_from_html
from src.embedded_image_extractor import extract_embedded_images
from src.errors import ContentExtractionEmptyError, LinkToolError
from src.output_handler import (
    get_result_json_file_path,
    get_result_text_file_path,
    make_output_stem,
    save_link_json,
    save_link_text,
)
from src.page_fetcher import fetch_page
from src.result_formatter import (
    build_failed_link_result_payload,
    build_link_result_payload,
)
from src.text_cleaner import clean_extracted_text
from src.url_normalizer import normalize_url
from src.url_validator import validate_url


def analyze_link(url: str, save_outputs: bool = True) -> dict:
    """Analyze a URL by extracting readable title and text content.

    Strategy:
    - Invalid input URL raises ValueError.
    - Fetching or extraction failures return a failed payload.
    """
    validated_url = validate_url(url)
    normalization = normalize_url(validated_url)
    normalized_url = normalization["normalized_url"]
    removed_query_params = normalization["removed_query_params"]

    try:
        fetched = fetch_page(normalized_url)
        final_url = fetched["final_url"]
        html = fetched["html_content"]
        extracted = extract_content_from_html(html, url=final_url)
        title = clean_extracted_text(extracted.get("title", ""))
        text = clean_extracted_text(extracted.get("text", ""))
        extraction_method = extracted.get("method", "unknown")
        extraction_status = extracted.get("extraction_status", "success")
        boilerplate_removed = bool(extracted.get("boilerplate_removed", False))
        removed_sections = extracted.get("removed_sections", [])
        # 品牌／商品名稱／SKU／商品圖片：來自 JSON-LD Product 結構化資料
        # （content_extractor.extract_product_from_json_ld()），與正文最終
        # 由哪一層萃取無關；查無 Product 結構化資料時皆為 None／空陣列，
        # 不得自行猜測。這些只是「品牌官網提供的查詢線索」，不是官方驗證
        # 資料，下游 product_retrieval／Supabase／Neo4j／TFDA 查詢結果才是
        # 官方驗證資料（見規格書「來源可信度必須分開」）。
        brand_name = extracted.get("brand_name")
        product_name = extracted.get("product_name")
        sku = extracted.get("sku")
        product_images = extracted.get("product_images") or []
        # embedded_images 圖片抽取失敗不得讓整體 URL 分析失敗：這裡刻意不用
        # try/except 包起來，是因為 extract_embedded_images() 本身設計上
        # 只做候選評分（不對外發請求、不驗證圖片是否可下載），失敗風險低；
        # 若之後改成會對外請求驗證圖片，才需要在這裡加上局部 try/except，
        # 避免單一圖片的問題拖垮整個網址分析。
        embedded_images = extract_embedded_images(
            html=html,
            base_url=final_url,
            article_text=text,
        )

        output_stem = make_output_stem(final_url)
        result_text_file = (
            get_result_text_file_path(output_stem) if save_outputs else None
        )
        result_json_file = (
            get_result_json_file_path(output_stem) if save_outputs else None
        )

        payload = build_link_result_payload(
            original_url=validated_url,
            normalized_url=normalized_url,
            final_url=final_url,
            title=title,
            text=text,
            extraction_method=extraction_method,
            extraction_status=extraction_status,
            removed_query_params=removed_query_params,
            status_code=fetched["status_code"],
            content_type=fetched["content_type"],
            boilerplate_removed=boilerplate_removed,
            removed_sections=removed_sections,
            embedded_images=embedded_images,
            brand_name=brand_name,
            product_name=product_name,
            sku=sku,
            product_images=product_images,
            result_text_file=result_text_file,
            result_json_file=result_json_file,
        )

        if save_outputs:
            save_link_text(output_stem, title, text)
            save_link_json(output_stem, payload)

        return payload

    except LinkToolError as exc:
        return build_failed_link_result_payload(
            original_url=validated_url,
            normalized_url=normalized_url,
            error_type=exc.error_type,
            message=exc.message,
        )
    except ContentExtractionEmptyError as exc:
        # HTTP 抓取成功、但所有正文萃取層都拿不到內容：與「網頁無法開啟」
        # 是不同的失敗類型，error_type 必須明確區分，讓上層（report_agent.py）
        # 可以顯示對應的、不會誤導使用者的文案。
        return build_failed_link_result_payload(
            original_url=validated_url,
            normalized_url=normalized_url,
            error_type="content_extraction_empty",
            message=str(exc),
        )
    except RuntimeError as exc:
        return build_failed_link_result_payload(
            original_url=validated_url,
            normalized_url=normalized_url,
            error_type="extraction_error",
            message=str(exc),
        )
    except Exception as exc:
        return build_failed_link_result_payload(
            original_url=validated_url,
            normalized_url=normalized_url,
            error_type="unknown_error",
            message=str(exc),
        )
