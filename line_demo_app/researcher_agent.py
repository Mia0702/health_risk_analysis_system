from pathlib import Path
import importlib.util
import os
import sys
import re

from dotenv import load_dotenv

try:
    from .app_config import (
        ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        KNOWLEDGE_ADAPTER,
    )
    from .input_router import detect_text_input_type
    from .intent_classifier import classify_user_intent
except ImportError:
    from app_config import (
        ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        KNOWLEDGE_ADAPTER,
    )
    from input_router import detect_text_input_type
    from intent_classifier import classify_user_intent

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
RESEARCH_PIPELINE_DIR = PROJECT_ROOT / "research_pipeline"
RESEARCH_PIPELINE_SRC_DIR = RESEARCH_PIPELINE_DIR / "src"


def _load_research_pipeline_service():
    original_sys_path = sys.path.copy()
    original_cwd = Path.cwd()
    try:
        os.chdir(RESEARCH_PIPELINE_DIR)
        sys.path = [
            p
            for p in sys.path
            if p
            and Path(p).resolve() not in {
                BASE_DIR.resolve(),
                PROJECT_ROOT.resolve(),
            }
        ]

        for target in [str(RESEARCH_PIPELINE_SRC_DIR), str(RESEARCH_PIPELINE_DIR)]:
            if target not in sys.path:
                sys.path.insert(0, target)

        for module_name in list(sys.modules):
            if (
                module_name == "src"
                or module_name.startswith("src.")
                or module_name == "config"
                or module_name.startswith("config.")
            ):
                del sys.modules[module_name]

        service_path = RESEARCH_PIPELINE_SRC_DIR / "research_pipeline_service.py"
        spec = importlib.util.spec_from_file_location(
            "research_pipeline_service", service_path
        )
        module = importlib.util.module_from_spec(spec)
        loader = spec.loader
        assert loader is not None
        loader.exec_module(module)
        return module.run_research_pipeline
    finally:
        os.chdir(original_cwd)
        sys.path = original_sys_path


run_research_pipeline = _load_research_pipeline_service()


def _run_pipeline(**kwargs) -> dict:
    original_cwd = Path.cwd()
    try:
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        load_dotenv(RESEARCH_PIPELINE_DIR / ".env", override=True)
        os.chdir(RESEARCH_PIPELINE_DIR)
        return run_research_pipeline(**kwargs)
    finally:
        os.chdir(original_cwd)


def _semantic_result(pipeline_result: dict) -> dict:
    return pipeline_result.get("combined_semantic_result") or (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {}).get("extracted_information", {})
    ) or {}


def _product_query_for_intent(intent_result: dict, text: str) -> dict | None:
    if intent_result["intent_type"] not in {"product_query", "registration_query", "ingredient_effect_query"}:
        return None
    from knowledge_retrieval.src.health_food_product_query import query_health_food_product
    certificate_match = re.search(r"(?:衛部|衛署)?健食字第?\s*([A-Za-z]?\d{4,8})\s*號?", text)
    certificate_no = certificate_match.group(0) if certificate_match else None
    subject = intent_result.get("query_subject") or ""
    if not subject and not certificate_no:
        return None
    return query_health_food_product(product_name=subject or None, certificate_no=certificate_no, max_results=200)


def _attach_intent(pipeline_result: dict, text: str) -> dict:
    intent_result = classify_user_intent(text, _semantic_result(pipeline_result))
    pipeline_result["intent_stage"] = {"status": "success", "result": intent_result}
    product_result = _product_query_for_intent(intent_result, text)
    if product_result is not None:
        pipeline_result["product_query_stage"] = {"status": "success", "result": product_result}
    return pipeline_result


def _text_from_pipeline(pipeline_result: dict) -> str:
    original = pipeline_result.get("original_input") or {}
    for key in ("text", "transcript", "ocr_text", "url"):
        if isinstance(original.get(key), str) and original[key].strip():
            return original[key].strip()
    return ""


def analyze_user_text_or_link(user_input: str) -> dict:
    input_type = detect_text_input_type(user_input)
    preliminary_intent = classify_user_intent(user_input)
    enable_interactions = preliminary_intent["intent_type"] == "interaction_query"
    enable_claims = preliminary_intent["intent_type"] == "claim_analysis"
    if input_type == "link":
        result = _run_pipeline(
            input_type="link",
            url=user_input,
            include_link_images=True,
            include_knowledge_retrieval=enable_interactions,
            include_claim_detection=enable_claims,
            knowledge_adapter=KNOWLEDGE_ADAPTER,
            save_outputs=True,
        )
        return _attach_intent(result, user_input)

    result = _run_pipeline(
        input_type="text",
        text=user_input,
        include_knowledge_retrieval=enable_interactions,
        include_claim_detection=enable_claims,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )
    return _attach_intent(result, user_input)


def analyze_user_image(image_path: str) -> dict:
    result = _run_pipeline(
        input_type="image",
        image_path=image_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )
    return _attach_intent(result, _text_from_pipeline(result))


def analyze_user_speech(audio_path: str) -> dict:
    result = _run_pipeline(
        input_type="speech",
        audio_path=audio_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        include_claim_detection=ENABLE_CLAIM_DETECTION_BY_DEFAULT,
        knowledge_adapter=KNOWLEDGE_ADAPTER,
        save_outputs=True,
    )
    return _attach_intent(result, _text_from_pipeline(result))
