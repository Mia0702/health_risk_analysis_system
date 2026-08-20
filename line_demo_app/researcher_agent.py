from pathlib import Path
import importlib.util
import sys

from app_config import ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT
from input_router import detect_text_input_type

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
RESEARCH_PIPELINE_DIR = PROJECT_ROOT / "research_pipeline"
RESEARCH_PIPELINE_SRC_DIR = RESEARCH_PIPELINE_DIR / "src"


def _load_research_pipeline_service():
    original_sys_path = sys.path.copy()
    try:
        # 防止 line_demo_app/app_config.py 與 research_pipeline/config 產生衝突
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

        for module_name in ["config", "config.settings"]:
            if module_name in sys.modules:
                del sys.modules[module_name]

        service_path = RESEARCH_PIPELINE_SRC_DIR / "research_pipeline_service.py"
        spec = importlib.util.spec_from_file_location(
            "research_pipeline_service", service_path
        )
        module = importlib.util.module_from_spec(spec)
        loader = spec.loader
        assert loader is not None
        loader.exec_module(module)
        return (
            module.run_research_pipeline,
            module.run_similar_brand_candidate_search,
            module.run_product_lookup_by_stable_id,
            module.run_product_retrieval,
            module.run_exact_product_ingredient_enrichment,
            module.run_profile_relevant_interaction_lookup,
            module.run_ingredient_effect_retrieval,
            module.run_registration_candidate_suggestion,
        )
    finally:
        sys.path = original_sys_path


(
    run_research_pipeline,
    find_similar_brand_candidates,
    find_product_by_stable_id,
    run_product_retrieval,
    run_exact_product_ingredient_enrichment,
    run_profile_relevant_interaction_lookup,
    run_ingredient_effect_retrieval,
    run_registration_candidate_suggestion,
) = _load_research_pipeline_service()


def analyze_user_text_or_link(user_input: str, include_knowledge_retrieval: bool | None = None) -> dict:
    """include_knowledge_retrieval：是否執行知識庫交互作用檢索（Contraindication_
    Drug／Food／Supplement）。預設（None）沿用既有的
    ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT；呼叫端（main.py）可依已知意圖明確
    傳入 False，跳過與該意圖無關的交互作用檢索（例如 ingredient_query／
    registration_query 只需要 run_product_retrieval() 的產品資料，不需要
    交互作用查詢），不影響 run_product_retrieval() 本身一律會執行。
    """
    effective_include_knowledge_retrieval = (
        ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT if include_knowledge_retrieval is None else include_knowledge_retrieval
    )
    input_type = detect_text_input_type(user_input)
    if input_type == "link":
        return run_research_pipeline(
            input_type="link",
            url=user_input,
            include_link_images=True,
            include_knowledge_retrieval=effective_include_knowledge_retrieval,
            save_outputs=True,
        )

    return run_research_pipeline(
        input_type="text",
        text=user_input,
        include_knowledge_retrieval=effective_include_knowledge_retrieval,
        save_outputs=True,
    )


def analyze_user_image(image_path: str) -> dict:
    return run_research_pipeline(
        input_type="image",
        image_path=image_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        save_outputs=True,
    )


def analyze_user_speech(audio_path: str) -> dict:
    return run_research_pipeline(
        input_type="speech",
        audio_path=audio_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        save_outputs=True,
    )
