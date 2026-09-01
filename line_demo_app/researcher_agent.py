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
            module.run_universal_product_identity_resolution,
            module.run_knowledge_retrieval,
            # Round B.2 Task 5：collecting 階段的 semantic-only 圖片擷取
            # （analyze_user_image_semantic_only()，見下方）需要重用
            # research_pipeline_service.py 內部已經 import 好的這幾個底層
            # 函式（run_image_tool／extract_text_from_image_tool_result／
            # run_semantic_extraction／validate_pipeline_input／
            # build_pipeline_success_payload／build_pipeline_failed_payload），
            # 不重寫 OCR/Vision 或語意萃取邏輯本身，只是不呼叫
            # extract_brand_and_product()／run_product_retrieval()／
            # run_knowledge_retrieval() 這幾步。
            module.run_image_tool,
            module.extract_text_from_image_tool_result,
            module.extract_visual_domain_hint_from_image_tool_result,
            module.run_semantic_extraction,
            module.validate_pipeline_input,
            module.build_pipeline_success_payload,
            module.build_pipeline_failed_payload,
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
    run_universal_product_identity_resolution,
    run_knowledge_retrieval,
    _run_image_tool,
    _extract_text_from_image_tool_result,
    extract_visual_domain_hint_from_image_tool_result,
    _run_semantic_extraction,
    _validate_pipeline_input,
    _build_pipeline_success_payload,
    _build_pipeline_failed_payload,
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


def analyze_user_image_semantic_only(image_path: str) -> dict:
    """Round B.2 Task 5：Pending Multimodal Bundle collecting 階段專用——
    只做 OCR/Vision 擷取＋語意萃取，不執行 Product Retrieval／Interaction
    Retrieval／Risk Analysis／Report Agent。

    真實 LINE E2E 稽核發現：collecting 階段（main.py
    _run_image_analysis_and_push()）原本直接呼叫 analyze_user_image()
    （＝ run_research_pipeline(input_type="image", ...)），但該函式的
    product_retrieval_stage 是「無條件執行」——不受 include_knowledge_retrieval
    影響（見 research_pipeline_service.py::run_research_pipeline() 的
    run_product_retrieval() 呼叫，沒有任何 flag 可以關閉），導致每張
    collecting 圖片都先跑一次完整 Neo4j／Supabase／TFDA 查詢，違反 Round B
    「使用者按開始分析前不得執行正式分析」的設計原則，也是浪費的重複查詢
    （之後 start_multimodal_analysis 還會再對合併後的身分正式查一次）。

    這裡直接重用 run_research_pipeline() 內部同一套
    run_image_tool()／extract_text_from_image_tool_result()／
    run_semantic_extraction()／validate_pipeline_input()／
    build_pipeline_success_payload()／build_pipeline_failed_payload()
    （見 _load_research_pipeline_service()），不重寫 OCR/Vision 或語意萃取
    邏輯本身，只是不呼叫 extract_brand_and_product()／run_product_retrieval()
    ／run_knowledge_retrieval() 這幾步。回傳的 pipeline_result 形狀與
    run_research_pipeline() 完全相容（product_retrieval_stage 固定
    status="skipped"，knowledge_retrieval_stage 固定 enabled=False），
    main.py 的 collecting 流程只讀取 tool_stage／semantic_extraction_stage／
    combined_semantic_result，本來就不依賴這兩個欄位。
    """
    try:
        normalized_input = _validate_pipeline_input(input_type="image", image_path=image_path)
        original_input = {key: value for key, value in normalized_input.items() if key != "input_type"}
        tool_result = _run_image_tool(normalized_input["image_path"])
        try:
            analysis_text = _extract_text_from_image_tool_result(tool_result)
        except Exception:
            # RA-3 Section 3：extract_text_from_image_tool_result() 對「OCR
            # 文字為空」一律拋例外（既有共用行為，main pipeline 其他呼叫端
            # 仍需要維持不變，不在這裡改它）。但這裡是 Pending Bundle
            # collecting 專用入口——如果 image_tool 這次分析已經附上
            # visual_domain_hint（同一次既有 Vision 呼叫的場景分類，見
            # image_bridge.extract_visual_domain_hint_from_image_tool_
            # result()），代表這不是真正的品質問題（is_readable=False 仍
            # 會走 __NEEDS_RETAKE__ 分支、不會有 visual_domain_hint 需要
            # 這裡救援），只是這張照片本來就沒有文字（例如美甲／風景），
            # 改成用空字串繼續往下走語意萃取＋domain gate 判斷，不當成
            # 整張圖片處理失敗；真的沒有 hint 時，維持既有失敗行為。
            visual_domain_hint = extract_visual_domain_hint_from_image_tool_result(tool_result)
            if visual_domain_hint is None:
                raise
            analysis_text = ""
        semantic_result = _run_semantic_extraction(
            text=analysis_text, source_tool="image_tool", source_type="image_ocr_text"
        )
        return _build_pipeline_success_payload(
            input_type="image",
            original_input=original_input,
            tool_name="image_tool",
            tool_result=tool_result,
            analysis_text=analysis_text,
            semantic_result=semantic_result,
            product_retrieval_stage={
                "status": "skipped",
                "source": None,
                "product": None,
                "query": {"brand_name": None, "product_name": None},
                "attempted_sources": [],
                "message": "collecting 階段不執行產品資料庫查詢，開始分析後才會查詢。",
            },
            knowledge_retrieval_stage={"enabled": False, "status": "disabled", "result": None, "error": None},
        )
    except Exception as exc:
        return _build_pipeline_failed_payload(
            input_type="image",
            original_input={"image_path": image_path},
            stage="image_tool",
            error_type=type(exc).__name__,
            message=str(exc),
        )


def analyze_user_speech(audio_path: str) -> dict:
    return run_research_pipeline(
        input_type="speech",
        audio_path=audio_path,
        include_knowledge_retrieval=ENABLE_KNOWLEDGE_RETRIEVAL_BY_DEFAULT,
        save_outputs=True,
    )
