from src.content_extractor import extract_content_from_html
from src.embedded_image_extractor import extract_embedded_images
from src.errors import LinkToolError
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
        boilerplate_removed = bool(extracted.get("boilerplate_removed", False))
        removed_sections = extracted.get("removed_sections", [])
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
            removed_query_params=removed_query_params,
            status_code=fetched["status_code"],
            content_type=fetched["content_type"],
            boilerplate_removed=boilerplate_removed,
            removed_sections=removed_sections,
            embedded_images=embedded_images,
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
