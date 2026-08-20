import sys
import traceback
import uuid
from datetime import datetime

# Windows 主控台常用 cp950（Big5）編碼，但 OCR／GPT 辨識出的文字可能包含 Big5 沒有的字元
# （例如日文漢字變體、罕見字、emoji）。整個系統有大量 Debug Log print()，
# 一旦印到這種字元就會丟出 UnicodeEncodeError；而 UnicodeEncodeError 是 ValueError 的子類別，
# 會被 research_pipeline_service.py 誤判成「輸入驗證失敗」，導致圖片／文字分析整個失敗。
# 在程式進入點就把 stdout/stderr 固定成 UTF-8（編碼不到的字元用替代符號顯示），從根本解決。
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from linebot.v3.webhook import InvalidSignatureError
from intent_classifier import classify_intent
from report_agent import (
    generate_demo_report,
    generate_product_query_report,
    generate_registration_report,
    generate_ingredient_report,
    generate_effect_report,
    generate_confirmed_ingredient_report,
    generate_interaction_report,
    generate_category_recommendation_report,
    generate_safety_query_report,
    derive_registration_fallback_product_query,
    classify_registration_fallback_match,
    is_pipeline_failed,
    build_failure_notice,
    build_ingredient_risk_view,
    has_sufficient_ingredient_data,
    build_official_provenance_lines,
    resolve_ingredient_evidence,
    build_full_label_view,
    build_interaction_detail_view,
    build_url_detailed_analysis_view,
    extract_label_information_and_entities,
    extract_claims_and_evidence_mentions,
    extract_page_context_claims_and_evidence,
    build_url_product_data_view,
)
from templates import (
    build_risk_report_flex,
    build_product_query_flex,
    build_registration_flex,
    build_ingredient_flex,
    build_effect_flex,
    build_interaction_flex,
    build_category_recommendation_flex,
    build_onboarding_intro_flex,
    build_onboarding_confirmation_flex,
    build_profile_menu_flex,
    build_profile_view_flex,
    build_profile_delete_confirm_flex,
    build_ingredient_risk_flex,
    build_insufficient_info_flex,
    build_speech_candidate_confirmation_flex,
    build_full_label_flex,
    build_interaction_detail_flex,
    build_url_detailed_analysis_flex,
    build_url_product_data_flex,
)
import analysis_context

try:
    from app_config import LINE_DEMO_INPUT_DIR
    from input_router import detect_text_input_type
    from line_utils import (
        create_webhook_handler,
        download_line_message_content,
        reply_text,
        reply_flex,
        push_text,
        push_flex,
    )
    from researcher_agent import (
        analyze_user_image,
        analyze_user_speech,
        analyze_user_text_or_link,
        find_similar_brand_candidates,
        find_product_by_stable_id,
        run_product_retrieval,
        run_exact_product_ingredient_enrichment,
        run_ingredient_effect_retrieval,
        run_registration_candidate_suggestion,
    )
    import user_profile_repository as profile_repo
    from profile_input_parser import parse_profile_list_input
    from profile_context import build_user_profile_context
except ImportError:
    from .app_config import LINE_DEMO_INPUT_DIR
    from .input_router import detect_text_input_type
    from .line_utils import (
        create_webhook_handler,
        download_line_message_content,
        reply_text,
        reply_flex,
        push_text,
        push_flex,
    )
    from .researcher_agent import (
        analyze_user_image,
        analyze_user_speech,
        analyze_user_text_or_link,
        find_similar_brand_candidates,
        find_product_by_stable_id,
        run_product_retrieval,
        run_exact_product_ingredient_enrichment,
        run_ingredient_effect_retrieval,
        run_registration_candidate_suggestion,
    )
    from . import user_profile_repository as profile_repo
    from .profile_input_parser import parse_profile_list_input
    from .profile_context import build_user_profile_context

app = FastAPI()
parser = create_webhook_handler()

ERROR_REPLY_TEXT = '分析時發生問題，請稍後再試。若是圖片或語音，請確認內容清楚後重新傳送。'

# 依輸入類型分流的等待訊息：
# 在背景分析工作開始「之前」，先立即回覆對應的等待訊息，讓使用者知道系統已收到內容並正在處理，
# 而不是整段時間都沒有任何回應。純文字訊息也一律先回覆等待訊息，
# 因為文字訊息同樣要經過意圖判斷＋語意萃取＋知識庫查詢，不是瞬間完成。
WAITING_MESSAGES = {
    "image": (
        "📷 呷安心小助教正在分析照片，請稍候…\n"
        "AI 正在辨識包裝內容並查詢資料庫，預計需要 5~10 秒。"
    ),
    "speech": (
        "🎤 呷安心小助教正在分析語音，請稍候…\n"
        "AI 正在將語音轉成文字並查詢資料庫，預計需要 5~10 秒。"
    ),
    "link": (
        "🔗 呷安心小助教正在分析網頁，請稍候…\n"
        "AI 正在擷取網頁內容並查詢資料庫，預計需要 5~10 秒。"
    ),
    "text": (
        "呷安心小助手正在分析，請稍候…\n"
        "AI 正在辨識內容並查詢資料庫，預計需要 5~10 秒。"
    ),
}


# 多輪對話（disambiguation）暫存狀態：使用者輸入的產品名稱太模糊、同時找到多個
# 不同候選產品時，先請使用者確認是哪一款，而不是自己隨便挑一個回答。
# 這裡用記憶體內的 dict 保存，重啟服務就會清空，僅供 demo 使用。
#
# 注意：一定要有過期時間，且比對邏輯不可以太寬鬆。之前的版本沒有過期時間，
# 且用「text in candidate」雙向比對——只要使用者之後任何一則新訊息剛好是
# 某個候選字串的子字串（例如候選是「EPA魚油」，使用者晚點問了完全無關但
# 剛好打「魚油」兩個字的問題），就會被誤判成在回答舊的候選清單，
# 直接沿用上一次查詢快取的 pipeline_result，答非所問。
PENDING_DISAMBIGUATION: dict[str, dict] = {}
DISAMBIGUATION_TTL_SECONDS = 5 * 60

# Answer-First, Compact UX Patch Task L：語音 registration_query STT 誤聽
# 候選建議，使用者必須明確點擊「是，查這個」才會把候選當成正式結果，
# 在那之前只是「建議」，不得自動套用；獨立於 PENDING_DISAMBIGUATION（那個
# 是文字回覆比對候選清單，這裡是 postback 按鈕確認單一候選）與
# analysis_context（那個是 Product Verification 卡的延伸查詢，schema 不同，
# 本輪不修改 analysis_context.py），各自獨立、互不影響。
PENDING_SPEECH_CANDIDATES: dict[str, dict] = {}
SPEECH_CANDIDATE_TTL_SECONDS = 5 * 60
SPEECH_CANDIDATE_ACTIONS = {"confirm_speech_candidate", "decline_speech_candidate"}
SPEECH_CANDIDATE_EXPIRED_MESSAGE = "這則建議已失效，請重新用語音或文字查詢一次。"


# ---------------------------------------------------------------------------
# LINE 個人化安全設定檔 MVP：五步驟設定流程（進度保存在 Supabase
# user_safety_profiles.onboarding_status／onboarding_step／draft_profile，
# 不是記憶體字典——重啟服務也不會遺失使用者填到一半的進度）。
# ---------------------------------------------------------------------------

ONBOARDING_STEP_QUESTIONS = {
    "current_supplements": (
        "1／5：請問您目前固定使用的保健品有哪些？\n\n"
        "例如：魚油、紅麴、葉黃素。\n"
        "可用逗號分隔；若沒有或不想填寫，請輸入『無』。"
    ),
    "chronic_conditions": (
        "2／5：請問您是否有需要特別留意的健康狀況？\n\n"
        "例如：高血壓、糖尿病。\n"
        "若沒有或不想填寫，請輸入『無』。"
    ),
    "allergies": (
        "3／5：請問您是否有過敏或不適合的成分？\n\n"
        "例如：魚類、甲殼類、乳製品。\n"
        "若沒有或不想填寫，請輸入『無』。"
    ),
    "special_conditions": (
        "4／5：請問您目前是否有特殊生理狀況？\n\n"
        "例如：懷孕、哺乳、準備手術。\n"
        "若沒有或不想填寫，請輸入『無』。"
    ),
    "medication_or_diet_notes": (
        "5／5：請問您是否有需要留意的用藥類別或飲食習慣？\n\n"
        "例如：抗凝血藥、低鈉飲食。\n"
        "請勿提供身分證、病歷或其他敏感資料。\n"
        "若沒有或不想填寫，請輸入『無』。"
    ),
}

PROFILE_MENU_TRIGGER_TEXT = "個人化設定"
ONBOARDING_CANCEL_COMMANDS = {"取消設定"}
ONBOARDING_RESTART_COMMANDS = {"重新填寫"}

# Supabase 讀取／寫入個人化設定失敗時的統一降級文案；資料庫失敗時絕對不得
# 讓文字訊息（例如「無」「高血壓」）誤送進一般 AI 分析流程。
PROFILE_DB_FAILURE_MESSAGE = "目前暫時無法讀取或儲存個人化設定，\n請稍後再試一次，或輸入『取消設定』回到一般查詢。"

PROFILE_COMPLETION_MESSAGE = (
    "✅ 個人化安全設定已完成！\n\n"
    "之後查詢保健品時，我會依您自願提供的設定，\n"
    "優先提醒可能需要注意的成分或搭配。\n\n"
    "現在可以開始使用囉～\n\n"
    "您可以直接：\n"
    "• 輸入產品名稱或問題\n"
    "• 傳送產品包裝照片\n"
    "• 傳送語音進行查詢\n\n"
    "例如：\n"
    "• 魚油有哪些成分？\n"
    "• 這個保健品有什麼注意事項？"
)


def _fetch_user_profile_context(user_id: str | None) -> dict:
    """查詢個人化安全設定檔並組出共用查詢流程要用的 context。

    資料庫查詢失敗或查無資料都必須安全降級（回傳 profile_available=False），
    絕不能讓分析流程中斷，也不得印出健康資料或完整 LINE user ID。
    """
    if not user_id:
        return build_user_profile_context(None)
    try:
        profile = profile_repo.get_profile(user_id)
        return build_user_profile_context(profile, fetch_status="ok")
    except Exception as exc:
        print("查詢個人化設定檔時發生錯誤：", type(exc).__name__)
        return build_user_profile_context(None, fetch_status="failed")


def _handle_follow_event(event) -> None:
    """使用者加好友時顯示個人化設定邀請卡：「開始設定」／「先略過」，
    在使用者尚未同意前不建立任何完整健康設定內容。
    """
    reply_token = getattr(event, "reply_token", None)
    try:
        if reply_token:
            reply_flex(reply_token, "建立個人化安全設定", build_onboarding_intro_flex())
    except Exception as exc:
        print("處理加好友事件時發生錯誤：", exc)
        traceback.print_exc()


def _is_onboarding_in_progress(profile: dict | None) -> bool:
    """未進入設定流程的一般文字查詢必須維持原本的 intent 與查詢流程，只有
    這裡回傳 True 時，才可以攔截文字訊息交給 _handle_onboarding_text_input()。
    已刪除的設定檔（deleted_at 非空）即使 onboarding_status 剛好還留著
    "in_progress" 的舊資料，也不得再攔截一般查詢。
    """
    return bool(
        profile
        and profile.get('deleted_at') is None
        and profile.get('onboarding_status') == 'in_progress'
    )


def _handle_profile_global_command(user_id: str, user_text: str, reply_token: str) -> bool:
    """個人化設定全域控制命令：「取消設定」「重新填寫」，onboarding 進行中或
    未進行中皆優先辨識，一律不得被當成一般查詢送進 AI 分析。

    回傳是否已處理（True 時呼叫端必須立即 continue，不得再往下執行任何
    其他分支，包括一般 intent／查詢流程）。
    """
    text = (user_text or "").strip()

    if text in ONBOARDING_CANCEL_COMMANDS:
        updated = profile_repo.cancel_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(reply_token, "已取消本次設定，您仍可以直接使用一般查詢功能。")
        return True

    if text in ONBOARDING_RESTART_COMMANDS:
        updated = profile_repo.restart_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(reply_token, ONBOARDING_STEP_QUESTIONS[profile_repo.ONBOARDING_STEPS[0]])
        return True

    return False


def _handle_onboarding_text_input(user_id: str, user_text: str, profile: dict, reply_token: str) -> None:
    """使用者目前正在五步驟設定流程中（onboarding_status == "in_progress"）
    時，攔截這則文字訊息，不進入一般 intent／查詢流程。

    「取消設定」「重新填寫」已經在呼叫端（callback()）更早的
    _handle_profile_global_command() 處理過，這裡只處理「當前題目的回答」。
    """
    text = (user_text or "").strip()

    step = profile.get("onboarding_step")
    if step not in ONBOARDING_STEP_QUESTIONS:
        reply_text(reply_token, "請使用上方訊息中的「確認儲存」「重新填寫」或「取消」按鈕。")
        return

    values = parse_profile_list_input(text)
    updated = profile_repo.update_draft_step(user_id, step, values)
    if not updated:
        reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        return

    next_step = updated.get("onboarding_step")
    if next_step == "confirmation":
        reply_flex(reply_token, "確認個人化設定", build_onboarding_confirmation_flex(updated.get("draft_profile") or {}))
    else:
        reply_text(reply_token, ONBOARDING_STEP_QUESTIONS.get(next_step, "請繼續填寫下一項。"))


def _handle_profile_action(action: str, user_id: str | None, reply_token: str | None) -> None:
    """個人化設定選單／五步驟確認畫面的按鈕（"profile:{action}" postback）。

    每個會寫入 Supabase 的分支都必須檢查回傳值：資料庫寫入失敗時
    （回傳 None）一律顯示 PROFILE_DB_FAILURE_MESSAGE，不得假裝成功後繼續
    顯示下一題／確認完成等文字，避免畫面與實際資料庫狀態不一致。
    """
    if not user_id or not reply_token:
        return

    if action == "start":
        updated = profile_repo.start_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(reply_token, ONBOARDING_STEP_QUESTIONS[profile_repo.ONBOARDING_STEPS[0]])
    elif action == "skip":
        updated = profile_repo.skip_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(
                reply_token,
                "已先略過個人化設定，您現在可以直接開始查詢保健品。\n之後輸入『個人化設定』仍可重新建立。",
            )
    elif action == "confirm":
        updated = profile_repo.complete_profile(user_id)
        if updated:
            reply_text(reply_token, PROFILE_COMPLETION_MESSAGE)
        else:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
    elif action == "restart":
        updated = profile_repo.restart_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(reply_token, ONBOARDING_STEP_QUESTIONS[profile_repo.ONBOARDING_STEPS[0]])
    elif action == "cancel":
        updated = profile_repo.cancel_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(reply_token, "已取消本次設定，您仍可以直接使用一般查詢功能。")
    elif action == "menu":
        reply_flex(reply_token, "個人化設定選單", build_profile_menu_flex())
    elif action == "view":
        profile = profile_repo.get_profile(user_id)
        reply_flex(reply_token, "目前的個人化設定", build_profile_view_flex(profile))
    elif action == "edit":
        updated = profile_repo.restart_onboarding(user_id)
        if updated is None:
            reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
        else:
            reply_text(
                reply_token,
                "好的，我們重新為您確認一次設定內容。\n" + ONBOARDING_STEP_QUESTIONS[profile_repo.ONBOARDING_STEPS[0]],
            )
    elif action == "delete_request":
        reply_flex(reply_token, "確認刪除個人化設定", build_profile_delete_confirm_flex())
    elif action == "delete_confirm":
        profile_repo.soft_delete_profile(user_id)
        reply_text(reply_token, "已刪除您的個人化設定，之後查詢將不再套用先前的個人化提醒。")
    elif action == "close":
        reply_text(reply_token, "已關閉選單。")


def _resolve_disambiguation_choice(user_text: str, candidates: list[str]) -> str | None:
    """把使用者這次輸入對應到候選清單中的哪一項；比對不到就回傳 None。

    只接受「數字編號」或「使用者訊息完整包含候選字串」，
    不接受反過來的「候選字串包含使用者訊息」，避免短字串誤配到舊資料。
    """
    text = (user_text or "").strip()
    if not text:
        return None
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(candidates):
            return candidates[index]
        return None
    for candidate in candidates:
        if candidate and candidate in text:
            return candidate
    return None


def _build_disambiguation_prompt(candidates: list[str]) -> str:
    lines = "\n".join(f"{index + 1}. {candidate}" for index, candidate in enumerate(candidates))
    return f"請問您是指以下哪一項產品呢？\n{lines}\n\n請回覆對應的數字或名稱，我再為您查詢詳細內容。"


@app.get('/')
def health_check():
    return {'status': 'ok', 'app': 'line_demo_app', 'version': 'v3'}

REPORT_BUILDERS = {
    "product_query": (generate_product_query_report, build_product_query_flex, "產品查詢"),
    # 保健食品查詢與品牌產品查詢共用同一張產品卡（都是在問「這個產品／保健食品是什麼」）。
    "health_food_query": (generate_product_query_report, build_product_query_flex, "保健食品查詢"),
    "registration_query": (generate_registration_report, build_registration_flex, "登記查詢"),
    "ingredient_query": (generate_ingredient_report, build_ingredient_flex, "成分查詢"),
    # Phase 2：功效查詢改用獨立的 Effect-first 卡（Neo4j HAS_EFFECT 查詢結果
    # 為主答案），不再與成分查詢共用「注意事項優先」的卡片。
    "effect_query": (generate_effect_report, build_effect_flex, "功效查詢"),
    "interaction_query": (generate_interaction_report, build_interaction_flex, "交互作用查詢"),
    "claim_analysis_query": (generate_demo_report, build_risk_report_flex, "保健食品風險分析"),
    # 詢問用法用量時，回覆成分／功效卡（內含使用方式），而不是硬套完整風險分析大卡（避免答非所問）。
    "usage_query": (generate_ingredient_report, build_ingredient_flex, "成分功效查詢"),
    # 詢問是否安全／能不能吃／有沒有風險，本來就是在問風險，沿用完整風險分析卡；
    # 但需改用 generate_safety_query_report()，避免在資料不足（三個資料來源都
    # 查無、也沒有交互作用比對到）時，誤把使用者自己的問句當成「安心食用」的依據。
    "safety_query": (generate_safety_query_report, build_risk_report_flex, "保健食品風險分析"),
    # 一般知識問答（與特定品牌無關的教育性提問）用最中性、不帶風險徽章的成分／功效卡呈現。
    "general_knowledge_query": (generate_ingredient_report, build_ingredient_flex, "知識問答"),
    # 一般保健需求／類別推薦：使用者沒有指定品牌或產品名稱，只描述健康需求（例如「保養眼睛」），
    # 不可以套用需要品牌/品名的產品查詢卡（會誤答「資訊不足」），改用專屬的類別推薦卡。
    "category_recommendation_query": (
        generate_category_recommendation_report, build_category_recommendation_flex, "一般保健建議",
    ),
    "general": (generate_demo_report, build_risk_report_flex, "保健食品風險分析"),
}


def _attach_similar_brand_candidates(pipeline_result: dict) -> None:
    """ingredient_query 專用：既有嚴格查詢（product_retrieval_stage）查無資料時，
    才另外查詢「同品牌、近似品名」的候選產品，供使用者確認。

    只在呼叫端明確判斷是 ingredient_query 時才會被呼叫，不影響
    product_query／registration_query／safety_query 等其他意圖，也不改變
    product_retrieval_stage 本身的查詢順序與內容。
    """
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") == "found":
        return

    query = product_stage.get("query") or {}
    brand_name = query.get("brand_name")
    product_name = query.get("product_name")
    if not brand_name:
        return

    try:
        pipeline_result["product_similar_candidates_stage"] = find_similar_brand_candidates(
            brand_name=brand_name, product_name=product_name, max_results=3
        )
    except Exception as exc:
        print("同品牌近似產品候選搜尋失敗：", exc)
        traceback.print_exc()


def _attach_ingredient_enrichment(pipeline_result: dict) -> None:
    """ingredient_query 專用：已透過 stable_id／精確查詢確認產品身分
    （product_retrieval_stage found），但這筆紀錄本身沒有 verified_
    ingredients 時，對「同一產品身分」分別、獨立查詢 TFDA 與 Neo4j。

    只允許以下兩種身分匹配基準之一（見 knowledge_retrieval_service.py 的
    retrieve_exact_product_ingredient_enrichment()）：
    1. 健康食品許可證字號完全相同；
    2. normalized product_name 與 normalized 申請商／品牌都完全相同。
    不得使用同品牌、部分相似品名、相似候選排序等寬鬆條件，避免把「日本
    大研頂級魚油軟膠囊」的成分套給「大研德國極品魚油軟膠囊」。

    不得呼叫 run_product_retrieval()（Supabase→Neo4j→TFDA「第一個找到就
    停止」的一般查詢鏈）：Supabase 的 info_health_food 表結構上沒有
    ingredients 欄位，若沿用一般查詢鏈，Supabase 對同一品名重新查詢時還是
    會「找到」同一筆沒有成分的紀錄，導致 Neo4j／TFDA 永遠沒有機會被查詢
    （見唯讀根因稽核）。改呼叫 run_exact_product_ingredient_enrichment()，
    TFDA 與 Neo4j 一定都會被獨立嘗試，不會互相阻擋。
    """
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") != "found":
        return

    found_product = product_stage.get("product")
    found_product = found_product if isinstance(found_product, dict) else {}
    if found_product.get("ingredients"):
        return  # 這筆紀錄本身已經有成分資料，不需要補充查詢。

    permit_number = found_product.get("health_food_permit_number")
    product_name = found_product.get("matched_product_name") or found_product.get("product_name")
    applicant = found_product.get("matched_applicant") or found_product.get("brand_name")

    if not permit_number and not (product_name and applicant):
        pipeline_result["ingredient_enrichment_stage"] = {
            "attempted": False,
            "status": "not_attempted",
            "match_basis": None,
            "selected_source": None,
            "sources_attempted": [],
            "source_results": {},
            "matched_product": None,
        }
        return

    try:
        enrichment_result = run_exact_product_ingredient_enrichment(
            permit_number=permit_number,
            product_name=product_name,
            applicant=applicant,
        )
    except Exception as exc:
        print("ingredient_query 精確產品成分補查失敗：", exc)
        traceback.print_exc()
        pipeline_result["ingredient_enrichment_stage"] = {
            "attempted": True,
            "status": "failed",
            "match_basis": None,
            "selected_source": None,
            "sources_attempted": [],
            "source_results": {},
            "matched_product": None,
        }
        return

    pipeline_result["ingredient_enrichment_stage"] = {
        "attempted": True,
        "status": enrichment_result.get("status"),
        "match_basis": enrichment_result.get("match_basis"),
        "selected_source": enrichment_result.get("selected_source"),
        "sources_attempted": enrichment_result.get("sources_attempted") or [],
        "source_results": enrichment_result.get("source_results") or {},
        "matched_product": enrichment_result.get("product"),
    }


def _extract_query_ingredient_for_effect(pipeline_result: dict) -> str | None:
    """effect_query 專用：直接使用語意萃取已結構化好的成分候選，不重新從
    raw_text 手工切字／正規化（見 Phase 2 Task 12：語意萃取已經能把
    「DH A」正規化成「DHA」，這裡只需要原樣沿用）。

    Reliability Patch P1-A：唯讀盤點已確認同一句「魚油有什麼作用？」，GPT
    有時把「魚油」歸進 entities.ingredients，有時歸進 entities.products
    （屬於語意萃取本身的自然變異，不是輸入內容不同），若只讀
    entities.ingredients，第二種情況會讓 HAS_EFFECT 查詢完全被跳過，即使
    Neo4j 明明查得到資料。

    Priority 1：entities.ingredients 第一個合理值。
    Priority 2：只有 Priority 1 是空的，才 fallback 使用
      entities.products 第一個合理值——這裡只是把「使用者可能講的成分
      名稱」多找一個來源，取到的字串仍然只會拿去對 Neo4j Ingredient 做
      HAS_EFFECT 查詢（見 _attach_ingredient_effect_retrieval() →
      find_ingredient_effects()，只查 (:Ingredient)-[:HAS_EFFECT]->
      (:Effect)），不會、也不能把 Product 名稱直接當成 Ingredient 的
      功效來源；如果這個候選其實是產品名稱（例如「威望身寶寧」），
      Neo4j Ingredient 比對三個步驟（精確／normalization／CONTAINS）
      都不會命中，結果就是誠實的 not_found，不會誤報。
    Priority 3：既有的 label_information.active_or_key_ingredients
      （原本就有的最後一段 fallback，維持不變）。

    與 report_agent.py::_extract_query_ingredient_for_effect() 必須維持
    相同 priority（見兩邊各自的迴歸測試），但 main.py／report_agent.py
    之間不互相 import 私有函式，是既有慣例（見
    knowledge_retrieval_service.py 的 _normalize_identity_text() 同樣的
    理由），因此獨立各自實作一份簡短版本。
    """
    combined_semantic = pipeline_result.get("combined_semantic_result")
    semantic_source = combined_semantic or (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {})
        .get("extracted_information", {})
    )
    if not isinstance(semantic_source, dict):
        return None
    entities = semantic_source.get("entities")
    ingredients = entities.get("ingredients") if isinstance(entities, dict) else None
    if isinstance(ingredients, list):
        for item in ingredients:
            if isinstance(item, str) and item.strip():
                return item.strip()
    products = entities.get("products") if isinstance(entities, dict) else None
    if isinstance(products, list):
        for item in products:
            if isinstance(item, str) and item.strip():
                return item.strip()
    label_info = semantic_source.get("label_information")
    active_ingredients = label_info.get("active_or_key_ingredients") if isinstance(label_info, dict) else None
    if isinstance(active_ingredients, list):
        for item in active_ingredients:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return None


def _attach_ingredient_effect_retrieval(pipeline_result: dict) -> None:
    """effect_query 專用：查詢 Neo4j (:Ingredient)-[:HAS_EFFECT]->(:Effect)
    （見 Phase 2：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval）。

    只新增一個獨立的 ingredient_effect_retrieval_stage，不影響既有
    knowledge_retrieval_stage（Interaction 檢索）本身的查詢與計分邏輯。
    查詢過程發生任何例外都必須安全降級成 unavailable，不能讓例外往外逃逸、
    中斷整條 pipeline，也不得把 Neo4j 例外內容外露給使用者。
    """
    query_ingredient = _extract_query_ingredient_for_effect(pipeline_result)
    if not query_ingredient:
        pipeline_result["ingredient_effect_retrieval_stage"] = {
            "status": "not_found",
            "query_ingredient": None,
            "matched_ingredient_name": None,
            "effects": [],
            "effect_count": 0,
            "source": "neo4j_ingredient_effect",
        }
        return

    try:
        pipeline_result["ingredient_effect_retrieval_stage"] = run_ingredient_effect_retrieval(query_ingredient)
    except Exception as exc:
        print("成分作用查詢（HAS_EFFECT）失敗：", exc)
        traceback.print_exc()
        pipeline_result["ingredient_effect_retrieval_stage"] = {
            "status": "unavailable",
            "query_ingredient": query_ingredient,
            "matched_ingredient_name": None,
            "effects": [],
            "effect_count": 0,
            "source": "neo4j_ingredient_effect",
        }


def _attach_registration_fallback_retrieval(pipeline_result: dict) -> None:
    """registration_query 專用：既有嚴格結構化查詢（strict structured search，
    使用語意萃取的 brand_name／product_name）沒有結果時（status 為 skipped，
    完全沒辨識出品牌／品名；或 not_found，即使有 brand_name／product_name也
    查無資料，例如 GPT 把「雙鶴極品靈芝」拆成 brand_name="雙鶴"、
    product_name="極品靈芝"，導致嚴格品牌檢查誤判 not_found)，改用原始問句
    移除查詢語氣詞彙後剩下的完整文字，再試一次既有的 Supabase→Neo4j→TFDA
    查詢流程（brand_name 固定為 None，fallback 階段不得用猜測出來的品牌硬性
    排除任何候選）。

    只在 product_retrieval_stage.status 為 skipped 或 not_found 時才會觸發，
    不影響已經 found 的既有查詢狀態；只有呼叫端明確判斷是 registration_query
    時才會呼叫這個函式，不影響其他意圖；固定把剩餘文字整段當作 product_name
    查詢，不自行拆解或捏造品牌。

    重新查詢後，用 classify_registration_fallback_match() 判斷是不是「唯一且
    完整品名精確相符」的候選：
    - "exact"：改寫 product_retrieval_stage 為 found，沿用該候選，讓既有的
      _attach_registration_tfda_verification() 繼續依許可證字號交叉核對
      TFDA（本函式不做任何官方核可判斷，只負責提供候選）。
    - "ambiguous"：不得自行擇一，也不得改成 found（避免誤觸發 TFDA 交叉
      核對），維持原本 product_retrieval_stage，改由 generate_registration_report()
      依 registration_fallback_stage.match_kind 直接回 confirmation_required。
    - "none"：維持既有行為，直接採用這次重新查詢的原始結果（通常是
      not_found）。
    """
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    # "unavailable" 涵蓋既有「三個來源都無法連線」，以及 P0 修正後新增的
    # 「Product Retrieval 來源查詢時發生錯誤（例如資料表不存在）」兩種情況
    # （見 research_pipeline_service.py 的 try/except 降級處理）：兩者都應該
    # 讓 registration_query 的 fallback 重試（本身已有自己的 try/except，
    # 安全）有機會執行，不能因為第一次查詢失敗就完全放棄，連 TFDA 交叉核對
    # 都沒有機會開始。
    if product_stage.get("status") not in ("skipped", "not_found", "unavailable"):
        return

    original_query = product_stage.get("query") or {}
    extracted_brand_name = original_query.get("brand_name")
    extracted_product_name = original_query.get("product_name")

    fallback_query = derive_registration_fallback_product_query(pipeline_result)
    if not fallback_query:
        return

    try:
        retrieval_result = run_product_retrieval(brand_name=None, product_name=fallback_query)
    except Exception as exc:
        print("registration_query fallback 查詢失敗：", exc)
        traceback.print_exc()
        return

    match_info = classify_registration_fallback_match(fallback_query, retrieval_result)
    match_kind = match_info["match_kind"]

    pipeline_result["registration_fallback_stage"] = {
        "strategy": "full_name_fallback",
        "fallback_product_query": fallback_query,
        "match_kind": match_kind,
        "extracted_brand_name": extracted_brand_name,
        "extracted_product_name": extracted_product_name,
    }

    if match_kind == "exact":
        matched_product = match_info["matched_product"]
        pipeline_result["product_retrieval_stage"] = {
            "status": "found",
            "source": retrieval_result.get("source"),
            "product": matched_product,
            "candidates": [matched_product],
            "query": {"brand_name": None, "product_name": fallback_query},
            "attempted_sources": retrieval_result.get("attempted_sources") or [],
        }
    elif match_kind == "none":
        pipeline_result["product_retrieval_stage"] = retrieval_result
    # match_kind == "ambiguous"：刻意不覆蓋 product_retrieval_stage，讓
    # generate_registration_report() 依 registration_fallback_stage 直接
    # 回 confirmation_required，也讓既有 _attach_registration_tfda_verification()
    # 因為 status 不是 found 而自然不會被觸發，不需要另外新增判斷。


def _extract_brand_only_applicant_candidate(pipeline_result: dict) -> str | None:
    """Reliability Patch P1-B：品牌／申請商 identity 解析的最後一段
    fallback，只在既有查詢（label_information.brand_name／product_name、
    entities.products，見 research_pipeline 的 extract_brand_and_product()）
    完全沒有解析出任何品牌／品名時才會被呼叫，用來處理「XX 公司有哪些
    健康食品許可產品？」這種純品牌／公司名查詢。

    Priority 2：entities.brands 第一個合理值。
    Priority 3：只有 entities.brands 也是空的，且 entities.organizations
      恰好只有唯一一筆時，才使用它——「唯一一筆」是刻意的嚴格條件，
      避免任意句子裡提到的機關／公司都被當成品牌／申請商（例如「衛福部
      說威望身寶寧有許可嗎？」：這句話本身 entities.products 會有
      「威望身寶寧」，呼叫端在那之前就已經擋掉，不會走到這裡；但即使
      走到這裡，organizations 出現兩筆以上也一律不使用，因為無法判斷
      哪一個才是使用者真正要查的品牌）。

    這裡只負責「解析出候選字串」，不執行任何 Neo4j 查詢，也不判斷這個
    候選最後查不查得到資料。
    """
    combined_semantic = pipeline_result.get("combined_semantic_result")
    semantic_source = combined_semantic or (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {})
        .get("extracted_information", {})
    )
    if not isinstance(semantic_source, dict):
        return None

    label_info = semantic_source.get("label_information")
    label_info = label_info if isinstance(label_info, dict) else {}
    entities = semantic_source.get("entities")
    entities = entities if isinstance(entities, dict) else {}

    # 只要原始語意萃取已經解析出任何品牌／品名／產品候選，就不是「純品牌／
    # 公司名」情境，交由既有 extract_brand_and_product() 流程處理，這裡
    # 直接放棄，不得覆蓋掉已經存在的產品身分。
    if label_info.get("brand_name") or label_info.get("product_name"):
        return None
    products = [item for item in (entities.get("products") or []) if isinstance(item, str) and item.strip()]
    if products:
        return None

    brands = [item for item in (entities.get("brands") or []) if isinstance(item, str) and item.strip()]
    if brands:
        return brands[0].strip()

    organizations = [
        item for item in (entities.get("organizations") or []) if isinstance(item, str) and item.strip()
    ]
    if len(organizations) == 1:
        return organizations[0].strip()
    return None


def _attach_brand_only_product_candidate_lookup(pipeline_result: dict) -> None:
    """Reliability Patch P1-B（Evaluation FAIL：PROD-007）：registration_query
    專用，補上「純品牌／公司名」查詢（例如「維達股份有限公司有健康食品
    許可的產品嗎？」）目前完全查不到資料的缺口。

    根因：product_retrieval_bridge.extract_brand_and_product() 只讀取
    label_information.brand_name 與 entities.products，從來沒有讀取
    entities.brands／entities.organizations，即使 GPT 已經正確把公司名
    歸進這兩個欄位，也不會被拿去組查詢條件，導致嚴格查詢與既有的完整
    品名 fallback（_attach_registration_fallback_retrieval，那個 fallback
    是把「去除查詢語氣詞彙後的原文」當作 product_name 重查，一樣查不到
    純公司名）兩者都會落空。

    修法：只在既有兩段查詢都沒有結果、且能解析出唯一的品牌／申請商候選
    時，才直接重用既有的 run_product_retrieval(brand_name=X,
    product_name=None)——這個既有函式本來就支援「只給品牌、不給品名」的
    查詢（Neo4jAdapter.find_health_food_product()／find_supplement_product()
    的 else 分支已經是 `WHERE p.applicant CONTAINS $brand_name`），不需要
    新增任何 Neo4j 查詢能力、不修改 schema。

    找到多筆候選時，不自行擇一：沿用既有的 registration_fallback_stage／
    match_kind="ambiguous" 機制（與「完整品名 fallback」多候選時的既有
    行為完全一致），讓 generate_registration_report() 自然顯示
    confirmation_required，要求使用者提供更明確的產品名稱。
    """
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") not in ("skipped", "not_found", "unavailable"):
        return

    # 完整品名 fallback（_attach_registration_fallback_retrieval）已經找到
    # 明確結果時（exact／ambiguous），不重複嘗試；match_kind == "none"
    # （或完全沒有嘗試過）才輪到這裡。
    fallback_stage = pipeline_result.get("registration_fallback_stage") or {}
    if fallback_stage.get("match_kind") in ("exact", "ambiguous"):
        return

    applicant_candidate = _extract_brand_only_applicant_candidate(pipeline_result)
    if not applicant_candidate:
        return

    try:
        retrieval_result = run_product_retrieval(brand_name=applicant_candidate, product_name=None)
    except Exception as exc:
        print("品牌／申請商 only 候選查詢失敗：", exc)
        traceback.print_exc()
        return

    candidates = retrieval_result.get("candidates") if isinstance(retrieval_result, dict) else None
    candidates = [c for c in candidates if isinstance(c, dict)] if isinstance(candidates, list) else []

    if len(candidates) == 1:
        pipeline_result["product_retrieval_stage"] = {
            "status": "found",
            "source": retrieval_result.get("source"),
            "product": candidates[0],
            "candidates": candidates,
            "query": {"brand_name": applicant_candidate, "product_name": None},
            "attempted_sources": retrieval_result.get("attempted_sources") or [],
        }
    elif len(candidates) > 1:
        pipeline_result["registration_fallback_stage"] = {
            "strategy": "brand_only_applicant_lookup",
            "fallback_product_query": None,
            "match_kind": "ambiguous",
            "extracted_brand_name": applicant_candidate,
            "extracted_product_name": None,
        }
    # candidates 為 0 筆：維持既有 not_found／skipped／unavailable 狀態，
    # 不做任何覆蓋，不得自行捏造找到資料。


def _attach_registration_tfda_verification(pipeline_result: dict) -> None:
    """registration_query 專用：Supabase／Neo4j 找到產品，但還不是 TFDA 直接
    命中時，再以該產品的健康食品許可證字號向 TFDA 交叉核對身分，report_agent.py
    的 generate_registration_report() 才能判斷能不能宣稱
    「official_confirmed」（已在 TFDA 公開資料查到相符的健康食品許可紀錄）。

    不得只依 Supabase／Neo4j found 就宣稱官方登記資料——這正是本次要修正的
    問題（例如「雙鶴極品靈芝」畫面過去只依 Supabase found 產生結論，TFDA
    從未被實際查詢過）。

    重複使用既有的 find_product_by_stable_id()（postback 確認候選時已經在用
    的同一個函式），用 "tfda:{許可證字號}" 組出 stable_id 查詢 TFDA，不需要
    新增任何資料來源，也不改變 stable_id／postback 格式。
    """
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") != "found":
        return
    if product_stage.get("source") == "tfda":
        return  # TFDA 已經直接命中，不需要再交叉核對

    found_product = product_stage.get("product")
    found_product = found_product if isinstance(found_product, dict) else {}
    permit_number = found_product.get("health_food_permit_number")
    if not permit_number:
        pipeline_result["registration_tfda_verification_stage"] = {
            "status": "no_permit_number",
            "tfda_verification_attempted": False,
            "tfda_verification_status": "not_attempted",
            "tfda_verification_mode": None,
        }
        return

    try:
        tfda_product = find_product_by_stable_id(f"tfda:{permit_number}")
    except Exception as exc:
        print("registration_query TFDA 交叉核對失敗：", exc)
        traceback.print_exc()
        # 核對「失敗」（連線／查詢過程出錯）跟核對「查無」是兩種不同的狀態，
        # 不得把失敗當成查無資料，畫面必須誠實顯示「核對失敗，暫時無法完成
        # 確認」，不能顯示成「已核對、未找到相符紀錄」。
        pipeline_result["registration_tfda_verification_stage"] = {
            "status": "lookup_failed",
            "tfda_verification_attempted": True,
            "tfda_verification_status": "failed",
            "tfda_verification_mode": "official_cache",
        }
        return

    if not tfda_product:
        pipeline_result["registration_tfda_verification_stage"] = {
            "status": "not_found_in_tfda",
            "permit_number": permit_number,
            "tfda_verification_attempted": True,
            "tfda_verification_status": "not_found",
            "tfda_verification_mode": "official_cache",
        }
        return

    pipeline_result["registration_tfda_verification_stage"] = {
        "status": "found",
        "permit_number": permit_number,
        "tfda_product": tfda_product,
        # 明確記錄「這次真的用本機 TFDA 官方資料快取做過交叉核對」，讓
        # report_agent.py 的資料來源摘要不再顯示「TFDA：未執行查詢」這種
        # 與實際查詢動作矛盾的畫面。
        "tfda_verification_attempted": True,
        "tfda_verification_status": "found",
        "tfda_verification_mode": "official_cache",
        "tfda_cache_updated_at": tfda_product.get("cache_updated_at"),
        "tfda_matched_product_name": tfda_product.get("matched_product_name") or tfda_product.get("product_name"),
        "tfda_matched_applicant": tfda_product.get("matched_applicant") or tfda_product.get("brand_name"),
        "tfda_matched_permit_number": tfda_product.get("health_food_permit_number") or permit_number,
    }


# Product Verification 卡（見字卡重整需求）：這幾個 intent 對應「使用者在
# 查證是不是有登記／是不是這個產品」，之後可以延伸「查看成分風險」「查看
# 資料來源」postback。scam／claim_analysis_query 不在這份清單內：詐騙警示卡
# 本身已經內嵌查證結果，不需要另外的延伸查詢按鈕。
PRODUCT_VERIFICATION_INTENTS = {"product_query", "health_food_query", "registration_query"}

# Professor Release A2 Task 9／10：這幾個 intent 服務 generate_demo_report()／
# generate_safety_query_report()（見 REPORT_BUILDERS），input_type=="link" 時
# 改用 templates.py 的 _build_url_claim_flex()（網頁內容查證主卡），需要另外
# 建立 _create_url_claim_analysis_context()（見上方說明，身分要求比 Product
# Verification 卡寬鬆）。只在 input_type=="link" 時套用，不影響文字／圖片／
# 語音既有行為。
URL_CLAIM_QUERY_INTENTS = {"general", "claim_analysis_query", "safety_query"}


def _extract_verification_display_identity(intent: str, report: dict) -> tuple[str | None, str | None, bool]:
    """統一 product_query／health_food_query（generate_product_query_report）
    與 registration_query（generate_registration_report）兩種不同 report
    shape 的品牌／品名欄位名稱差異，回傳 (product_name, brand_name, has_identity)。
    """
    if intent == "registration_query":
        product_name = (
            report.get("matched_product_name")
            or report.get("extracted_product_name")
            or report.get("user_input_name")
        )
        brand_name = report.get("matched_applicant") or report.get("extracted_brand_name")
        return product_name, brand_name, bool(product_name or brand_name)

    product_name = report.get("product_name")
    brand_name = report.get("brand_name")
    return product_name, brand_name, bool(report.get("product_identified"))


def _build_verification_source_summary(pipeline_result: dict) -> list[str]:
    """把這次實際找到的產品節點本身的官方 provenance（source_dataset_id／
    source_info_id／source_type／source_url）整理成使用者看得懂的來源清單，
    供「查看資料來源」postback 使用。

    Product Verification Presentation Cleanup：不得外露 Neo4j／Supabase 這類
    系統儲存技術名稱，也不得外露 attempted_sources 的內部查詢狀態字串
    （例如 "neo4j_supplement_product(connected_no_match)"）——那些不是使用者
    需要知道的「證據來源」，真正的來源是衛福部食藥署公開資料集，直接沿用
    report_agent.py::build_official_provenance_lines()（Registration 卡「資料
    來源」區塊同一套邏輯，不重新設計），找不到官方 provenance 時回傳空
    list，由呼叫端改用誠實的 fallback 文案。
    """
    stage = pipeline_result.get("product_retrieval_stage") or {}
    if stage.get("status") != "found":
        return []
    product = stage.get("product") or {}
    return build_official_provenance_lines(product) or []


def _dedupe_evidence_list(items) -> list[str]:
    """Task 6：Analysis Context 語意證據快照的共用正規化／去重，避免
    label_information／entities 裡混雜非字串或空白值。
    """
    if not isinstance(items, list):
        return []
    seen: list[str] = []
    for item in items:
        text = str(item).strip() if item is not None else ""
        if text and text not in seen:
            seen.append(text)
    return seen


def _create_product_verification_analysis_context(
    pipeline_result: dict, report: dict, intent: str, user_id: str | None
) -> str | None:
    """Product Verification 卡送出前，把這次已經查到的資料存進
    analysis_context，讓「查看成分風險」「查看資料來源」postback 可以沿用，
    不需要使用者重新輸入產品名稱（見字卡重整需求「Analysis Context／暫存
    狀態」）。

    沒有 user_id（例如既有單元測試直接呼叫 _build_outgoing_message，或
    LINE 事件本身缺少 user_id）時直接跳過：無法安全綁定 owner，寧可不顯示
    延伸查詢按鈕，也不建立一筆查不到擁有者的暫存資料。
    """
    if not user_id:
        return None

    product_name, brand_name, has_identity = _extract_verification_display_identity(intent, report)

    # Professor Release A2 Task 6：語意萃取（OCR／Vision／頁面）辨識到的品牌／
    # 產品名稱本身也算是一種身分證據，不是只有官方產品紀錄（has_identity）
    # 才可以建立 Analysis Context——否則「查看成分風險」P1 BUG 的根因（見
    # resolve_ingredient_evidence()）永遠沒有機會被觸發：DB not_found 時
    # has_identity 可能仍為 True（label_info 有辨識到品牌／產品名稱），
    # 但如果連這個都沒有，就真的沒有任何依據可以建立暫存資料。
    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    semantic_product_name = label_info.get("product_name") or None
    semantic_brand_name = label_info.get("brand_name") or None
    if not has_identity and not (semantic_product_name or semantic_brand_name):
        return None

    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    verified_ingredients: list[str] = []
    if product_stage.get("status") == "found":
        product = product_stage.get("product") or {}
        verified_ingredients = [str(item) for item in (product.get("ingredients") or []) if item]

    # Task 5／6：「查看成分風險」P1 BUG 修正——Product DB not_found 不代表
    # 圖片／頁面上沒有成分資訊，這裡改用 5 層 fallback（見
    # report_agent.resolve_ingredient_evidence()）取得這次真正可用的成分
    # 證據，並記錄其來源（官方產品紀錄／圖片頁面辨識），讓「查看成分風險」
    # postback 可以誠實區分兩者，不再因為資料庫查無此產品就整批丟棄已經
    # 取得的 OCR／Vision／語意萃取證據。
    ingredient_evidence, ingredient_evidence_source = resolve_ingredient_evidence(pipeline_result, report)

    # registration_query 本身不執行交互作用檢索（見 INTENTS_WITHOUT_INTERACTION_CHECK），
    # 這裡不額外重跑一次知識庫查詢，只在 pipeline_result 本身已經含有交互作用
    # 資料（product_query／health_food_query）時才讀取既有計分結果；
    # risk_level 直接沿用既有 generate_demo_report() 的既有計分邏輯，
    # 純粹重複使用，不新增另一套風險引擎。
    interaction_warnings: list[dict] = []
    risk_level = None
    try:
        if pipeline_result.get("knowledge_retrieval_stage"):
            interaction_warnings = generate_interaction_report(pipeline_result).get("interaction_warnings") or []
        risk_level = generate_demo_report(pipeline_result).get("risk_level")
    except Exception as exc:
        print("建立成分風險延伸查詢暫存資料時發生錯誤：", type(exc).__name__)

    # Task 6：Analysis Context 必須保留完整的語意萃取證據（不只存
    # retrieved_product 衍生欄位），供「查看成分風險」與新增的「查看完整
    # 標示」（view_full_label，Task 8）共用，同一份暫存資料不重複查詢／
    # 重新萃取。TTL、owner 驗證、opaque analysis_id 完全不變（沿用
    # analysis_context.create_analysis_context() 既有機制）。
    return analysis_context.create_analysis_context(
        owner_user_id=user_id,
        intent=intent,
        brand_name=brand_name or semantic_brand_name,
        product_name=product_name or semantic_product_name,
        verified_ingredients=verified_ingredients,
        ingredient_evidence=ingredient_evidence,
        ingredient_evidence_source=ingredient_evidence_source,
        risk_level=risk_level,
        interaction_warnings=interaction_warnings,
        source_summary=_build_verification_source_summary(pipeline_result),
        semantic_product_name=semantic_product_name,
        semantic_brand_name=semantic_brand_name,
        label_ingredients=_dedupe_evidence_list(label_info.get("ingredients")),
        label_active_ingredients=_dedupe_evidence_list(label_info.get("active_or_key_ingredients")),
        label_warnings=_dedupe_evidence_list(label_info.get("warnings")),
        label_allergen_info=_dedupe_evidence_list(label_info.get("allergen_info")),
        label_usage=(label_info.get("usage") or None),
        label_net_content=(label_info.get("net_content") or None),
        entity_ingredients=_dedupe_evidence_list(entities.get("ingredients")),
        input_type=pipeline_result.get("pipeline", {}).get("input_type"),
    )


def _create_url_claim_analysis_context(pipeline_result: dict, report: dict, user_id: str | None) -> str | None:
    """Task 9／10／12：網頁內容查證主卡的「查看詳細分析」／「查看產品資料」／
    「查看資料來源」延伸查詢。

    與 _create_product_verification_analysis_context() 的差異：URL 主卡的
    核心價值是「這個頁面有哪些宣稱需要查證」，不是「有沒有查到官方產品
    紀錄」——即使完全沒有辨識到品牌／產品名稱，只要有擷取到宣稱內容
    （main_claims），仍然要能建立暫存資料，讓「查看詳細分析」可用；反過來，
    只有品牌／產品名稱、完全沒有宣稱內容時（例如純粹的產品介紹頁），也要
    能建立，讓「查看產品資料」可用。因此這裡的建立條件是「有身分或有宣稱
    任一即可」，比 Product Verification 卡（一定要有身分）更寬鬆。
    """
    if not user_id:
        return None

    product_identified = report.get("product_identified", False)
    product_name = report.get("product_name") if product_identified else None
    brand_name = report.get("brand_name") if product_identified else None
    main_claims = [c for c in (report.get("main_claims") or []) if c]

    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    semantic_product_name = label_info.get("product_name") or None
    semantic_brand_name = label_info.get("brand_name") or None

    has_identity = bool(product_name or brand_name or semantic_product_name or semantic_brand_name)
    if not has_identity and not main_claims:
        return None

    ingredient_evidence, ingredient_evidence_source = resolve_ingredient_evidence(pipeline_result, report)

    # Task 6：semantic_ingredients 是 label_information（active_or_key_ingredients／
    # ingredients）＋entities.ingredients 的 union，供「查看產品資料」（Task 7）
    # 顯示使用；semantic_usage／semantic_net_content／semantic_warnings 是
    # ticket 指名要保存的欄位名稱，內容與既有 label_usage／label_net_content／
    # label_warnings 相同，這裡並列保留兩組名稱以維持向後相容（既有欄位／
    # 既有測試不變），不刪減既有欄位。
    semantic_ingredients = _dedupe_evidence_list(
        list(label_info.get("active_or_key_ingredients") or [])
        + list(label_info.get("ingredients") or [])
        + list(entities.get("ingredients") or [])
    )
    # A3.2 Task 11／12：claims／evidence_mentions 現在已經是 target-scoped
    # （見 report_agent._normalize_combined_semantic_source() 的
    # TARGET PRODUCT CLAIM SCOPE 過濾），另外用對稱的
    # extract_page_context_claims_and_evidence() 取出「同一網頁其他區域」
    # 的宣傳內容（page_context_claims／page_context_evidence_mentions），
    # 供 Detailed Analysis 的 B 區塊使用；Risk Analysis／final_summary_input
    # 完全不使用 page_context 內容。
    claims, evidence_mentions = extract_claims_and_evidence_mentions(pipeline_result)
    page_context_claims, page_context_evidence_mentions = extract_page_context_claims_and_evidence(pipeline_result)
    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    official_record_found = product_stage.get("status") == "found"

    return analysis_context.create_analysis_context(
        owner_user_id=user_id,
        intent="url_claim_query",
        brand_name=brand_name or semantic_brand_name,
        product_name=product_name or semantic_product_name,
        official_record_found=official_record_found,
        ingredient_evidence=ingredient_evidence,
        ingredient_evidence_source=ingredient_evidence_source,
        source_summary=_build_verification_source_summary(pipeline_result),
        semantic_product_name=semantic_product_name,
        semantic_brand_name=semantic_brand_name,
        semantic_ingredients=semantic_ingredients,
        semantic_usage=(label_info.get("usage") or None),
        semantic_net_content=(label_info.get("net_content") or None),
        semantic_warnings=_dedupe_evidence_list(label_info.get("warnings")),
        claims=claims,
        evidence_mentions=evidence_mentions,
        target_claims=claims,
        target_evidence_mentions=evidence_mentions,
        page_context_claims=page_context_claims,
        page_context_evidence_mentions=page_context_evidence_mentions,
        label_ingredients=_dedupe_evidence_list(label_info.get("ingredients")),
        label_active_ingredients=_dedupe_evidence_list(label_info.get("active_or_key_ingredients")),
        label_warnings=_dedupe_evidence_list(label_info.get("warnings")),
        label_allergen_info=_dedupe_evidence_list(label_info.get("allergen_info")),
        label_usage=(label_info.get("usage") or None),
        label_net_content=(label_info.get("net_content") or None),
        entity_ingredients=_dedupe_evidence_list(entities.get("ingredients")),
        input_type="link",
        main_claims=main_claims,
        other_claims=[c for c in (report.get("other_claims") or []) if c],
        endorsement_claims=[c for c in (report.get("endorsement_claims") or []) if c],
        risk_signals=[c for c in (report.get("risk_signals") or []) if c],
        risk_reason=report.get("risk_reason"),
        regulation_notice=report.get("regulation_notice"),
    )


# Professor Release A3 Task 10：「非官方核可之藥物交互作用資料庫」這句話
# 容易讓人誤以為系統本來就宣稱是某種藥物交互作用資料庫（只是沒有官方核可），
# 但實際上這是系統自己整理的交互作用資料，改成更準確、不誤導的措辭，並
# 補一句「僅供參考，不代表官方醫療建議」；不改動 evidence／severity／
# scoring，純文案調整。
INTERACTION_SOURCE_SUMMARY = [
    "本結果來自系統整理的交互作用資料，僅供參考，不代表官方醫療建議，如有疑慮請諮詢醫師或藥師。",
]


def _create_interaction_analysis_context(report: dict, user_id: str | None) -> str | None:
    """Task 3：交互作用查詢主卡的「查看詳細原因」／「查看資料來源」延伸查詢。

    interaction_query 的報告 shape（generate_interaction_report()）跟
    Product Verification 卡完全不同（沒有 product_name／brand_name 這類
    產品身分欄位，主體是成分／藥物配對），不套用
    _extract_verification_display_identity() 的「需要產品身分」判斷，改成
    只要這次真的有 interaction_warnings（已經雙重比對成分＋藥物／類別）就
    建立暫存資料；沒有 user_id 或沒有 interaction_warnings 時直接跳過，
    不顯示延伸查詢按鈕。沿用同一套 analysis_context.create_analysis_context()
    （TTL／owner 驗證機制完全不變）。
    """
    if not user_id:
        return None
    interaction_warnings = report.get("interaction_warnings") or []
    if not interaction_warnings:
        return None
    return analysis_context.create_analysis_context(
        owner_user_id=user_id,
        intent="interaction_query",
        interaction_warnings=interaction_warnings,
        knowledge_disclaimer=report.get("knowledge_disclaimer"),
        source_summary=list(INTERACTION_SOURCE_SUMMARY),
    )


def _build_outgoing_message(pipeline_result: dict, intent: str, user_id: str | None = None) -> tuple:
    """依 pipeline 結果組出要送出的訊息內容。

    若分析流程本身已經失敗（例如 OCR 辨識失敗、語音無法辨識），
    回傳友善的中文引導文字，而不是把失敗的 pipeline_result 硬塞進報告產生器，
    產生出一堆 Unknown 的分析卡片（需求規格書第 6 點）。
    """
    if is_pipeline_failed(pipeline_result):
        return ("text", build_failure_notice(pipeline_result))

    # Professor Release A3.1 Task 11：不修改 intent taxonomy（classify_intent()
    # 本身完全不變），但真實 E2E 發現純 URL 常常被分類成 product_query／
    # health_food_query，若照舊套用產品查詢卡（build_product_query_flex），
    # 第一張卡會變成「有沒有查到健康食品許可／登記」為主，跟這次 URL 真正
    # 該優先回答的問題「這個網頁是否有需要留意／查證的地方」不一致。這裡
    # 只在 input_type=="link" 時，把「呈現層」改用 URL-aware 的
    # generate_demo_report()／build_risk_report_flex()（已經會依
    # input_type=="link" 顯示網頁快速查證卡，見 templates.py
    # _build_url_claim_flex()），intent 分類結果本身、TFDA／Neo4j／Supabase
    # 查詢流程完全不受影響（product_retrieval_stage 沿用同一份）。
    # registration_query 刻意不在此列——那是真的在問許可字號查證時才會被
    # 分類到，維持既有的 TFDA 交叉核對呈現，不屬於本輪要修的「純 URL 預設
    # 呈現」範圍。
    if intent in {"product_query", "health_food_query"} and (
        pipeline_result.get("pipeline") or {}
    ).get("input_type") == "link":
        intent = "general"

    if intent == "ingredient_query":
        _attach_similar_brand_candidates(pipeline_result)
        _attach_ingredient_enrichment(pipeline_result)
    elif intent == "registration_query":
        _attach_registration_fallback_retrieval(pipeline_result)
        _attach_brand_only_product_candidate_lookup(pipeline_result)
        _attach_registration_tfda_verification(pipeline_result)
    elif intent == "effect_query":
        _attach_ingredient_effect_retrieval(pipeline_result)

    report_fn, flex_fn, alt_text = REPORT_BUILDERS.get(intent, REPORT_BUILDERS["general"])
    report = report_fn(pipeline_result)

    candidates = report.get("disambiguation_candidates") or []
    if len(candidates) > 1:
        return ("disambiguation", candidates)

    # 詐騙／可疑廣告警示（P0）：這種情況下最終卡片會換成詐騙警示卡
    # （見 templates.py build_risk_report_flex），推播預覽用的 alt_text
    # 也要跟著換，避免通知預覽仍顯示「保健食品風險分析」這種不相符的文字。
    if report.get("is_scam_signal"):
        alt_text = "詐騙／可疑廣告警示"

    # Product Verification 卡的延伸查詢按鈕（見上方說明）：只在真的建立成功
    # 時才附加 analysis_id，templates.py 的 build_product_query_flex／
    # build_registration_flex 只有拿到 analysis_id 才會顯示按鈕，沒有的話
    # 卡片外觀與本輪之前完全相同。
    if intent in PRODUCT_VERIFICATION_INTENTS:
        analysis_id = _create_product_verification_analysis_context(pipeline_result, report, intent, user_id)
        if analysis_id:
            report["analysis_id"] = analysis_id
    elif intent == "interaction_query":
        analysis_id = _create_interaction_analysis_context(report, user_id)
        if analysis_id:
            report["analysis_id"] = analysis_id
    elif intent in URL_CLAIM_QUERY_INTENTS and report.get("input_type") == "link":
        analysis_id = _create_url_claim_analysis_context(pipeline_result, report, user_id)
        if analysis_id:
            report["analysis_id"] = analysis_id

    flex_content = flex_fn(report)
    return ("flex", alt_text, flex_content)


def _push_pipeline_report_with_intent(
    user_id: str | None, pipeline_result: dict, intent: str, allow_speech_candidate_recovery: bool = False
) -> None:
    """背景分析完成後，把結果主動推播給使用者（等待訊息已用掉 reply_token，只能用 push）。

    allow_speech_candidate_recovery：只有語音輸入的呼叫端（_run_speech_analysis_and_push）
    才會傳 True，見 Task L 的完整說明。
    """
    if not user_id:
        print('無法取得 user_id，無法推播分析結果。')
        return
    # LINE 個人化安全設定檔 MVP：文字、圖片、語音共用同一個匯集點注入
    # user_profile_context，以獨立欄位傳遞，不改寫 raw_text／OCR／STT 結果。
    pipeline_result["user_profile_context"] = _fetch_user_profile_context(user_id)
    message = _build_outgoing_message(pipeline_result, intent, user_id)

    # Answer-First, Compact UX Patch Task L：只有語音輸入才會嘗試 STT 誤聽
    # 候選建議，且只在既有 registration_query 查詢鏈（嚴格查詢＋完整品名
    # fallback＋品牌 only 候選，都已經在上面 _build_outgoing_message() 內部
    # 執行完畢）仍然完全查無資料時才會觸發；候選只是建議，使用者未確認前
    # 不會取代這裡原本要顯示的內容以外的任何東西。
    if allow_speech_candidate_recovery:
        candidate_message = _maybe_build_speech_candidate_message(user_id, pipeline_result, intent)
        if candidate_message is not None:
            message = candidate_message

    if message[0] == "text":
        push_text(user_id, message[1])
    elif message[0] == "disambiguation":
        _, candidates = message
        PENDING_DISAMBIGUATION[user_id] = {
            "candidates": candidates,
            "pipeline_result": pipeline_result,
            "intent": intent,
            "created_at": datetime.now(),
        }
        push_text(user_id, _build_disambiguation_prompt(candidates))
    else:
        _, alt_text, flex_content = message
        push_flex(user_id, alt_text, flex_content)


def _maybe_build_speech_candidate_message(user_id: str | None, pipeline_result: dict, intent: str) -> tuple | None:
    """Task L：Voice registration STT recovery。

    只有同時符合以下條件才會嘗試候選建議，其餘一律回傳 None（交由呼叫端
    沿用 _build_outgoing_message() 原本算好的結果，不受影響）：
    - intent 是 registration_query；
    - input_type 是 speech；
    - 既有查詢鏈（嚴格查詢＋完整品名 fallback＋品牌 only 候選，都已經在
      _build_outgoing_message() 內部執行完畢）仍然完全查無資料
      （product_retrieval_stage.status != "found"，且
      registration_fallback_stage.match_kind 不是 "exact"／"ambiguous"）。

    候選一律來自 run_registration_candidate_suggestion()（Neo4j 唯讀相似度
    查詢，不使用 LLM 生成產品名）；找到夠像的候選時，只回傳一張「確認」卡，
    使用者必須明確點擊「是，查這個」（見 _handle_postback_event() 的
    confirm_speech_candidate 分支）才會把候選當成正式查詢結果，在那之前
    這裡回傳的內容不會被當成正式的 registration_query 結果。
    """
    if intent != "registration_query":
        return None
    pipeline = pipeline_result.get("pipeline")
    if not isinstance(pipeline, dict) or pipeline.get("input_type") != "speech":
        return None

    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") == "found":
        return None
    fallback_stage = pipeline_result.get("registration_fallback_stage") or {}
    if fallback_stage.get("match_kind") in ("exact", "ambiguous"):
        return None

    heard_name = derive_registration_fallback_product_query(pipeline_result)
    if not heard_name:
        return None

    try:
        result = run_registration_candidate_suggestion(heard_name)
    except Exception as exc:
        print("語音候選建議查詢失敗：", exc)
        traceback.print_exc()
        return None

    if result.get("status") != "found" or not result.get("candidate"):
        return (
            "text",
            f"我聽到的名稱是「{heard_name}」，目前沒有找到相符資料。"
            "可能是語音辨識有誤，可以再說一次產品名稱。",
        )

    candidate = result["candidate"]
    candidate_name = candidate.get("matched_product_name") or candidate.get("product_name")
    if not candidate_name:
        return None
    if not user_id:
        return None  # 沒有 user_id 無法安全建立待確認狀態，不猜測、不硬送候選。

    token = uuid.uuid4().hex
    PENDING_SPEECH_CANDIDATES[token] = {
        "owner_user_id": user_id,
        "candidate": candidate,
        "heard_name": heard_name,
        "created_at": datetime.now(),
    }
    flex_content = build_speech_candidate_confirmation_flex(heard_name, candidate_name, token)
    return ("flex", "產品名稱確認", flex_content)


def _run_disambiguated_report_and_push(user_id: str, chosen_product: str, pending: dict) -> None:
    """使用者從候選清單中選定一項產品後，套用選擇並推播最終結果（不需要重跑整個分析流程）。"""
    try:
        pipeline_result = pending["pipeline_result"]
        intent = pending["intent"]
        if is_pipeline_failed(pipeline_result):
            push_text(user_id, build_failure_notice(pipeline_result))
            return

        report_fn, flex_fn, alt_text = REPORT_BUILDERS.get(intent, REPORT_BUILDERS["general"])
        report = report_fn(pipeline_result)
        report["product_name"] = chosen_product
        report["related_products"] = [chosen_product]
        report["disambiguation_candidates"] = []
        flex_content = flex_fn(report)
        push_flex(user_id, alt_text, flex_content)
    except Exception as exc:
        print('套用使用者選擇的產品時發生錯誤：', exc)
        traceback.print_exc()
        push_text(user_id, ERROR_REPLY_TEXT)


# ---------------------------------------------------------------------------
# Multimodal Routing Parity Patch
#
# 背景：唯讀稽核發現 Image／Voice／URL 三條 flow 過去都固定把 intent 寫死
# 成 "general"，導致語音「魚油有什麼作用？」不會像文字輸入一樣進
# effect_query／interaction_query／registration_query／claim_analysis_query，
# 圖片與純網址也一律套用同一張「保健食品風險分析」卡。這裡只補齊「用既有
# classify_intent() 或既有語意萃取結果做合理 routing」，不新增平行的意圖
# 分類邏輯，也不改變 classify_intent() 本身或任何一種意圖各自的處理流程。
# ---------------------------------------------------------------------------


def _extract_pipeline_analysis_text(pipeline_result: dict) -> str:
    """讀取 tool_stage.analysis_text（OCR／STT／網頁擷取後的純文字，
    research_pipeline/src/result_formatter.py 統一 schema，所有 input_type
    都會填這個欄位）。這是唯一「跨 input_type 都存在的文字內容」欄位——
    original_input 對 image／speech／link 這三種 input_type 分別只有
    image_path／audio_path／url，沒有文字可用，只有 tool_stage.analysis_text
    才是真正可以拿去 classify_intent() 或做 routing 判斷的內容。
    """
    analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text")
    return analysis_text.strip() if isinstance(analysis_text, str) else ""


def _resolve_speech_intent(pipeline_result: dict) -> str:
    """Task A：Speech 必須與 Text intent parity。

    直接把既有的 STT transcript（tool_stage.analysis_text）丟給既有
    classify_intent()——與文字輸入完全共用同一套分類器，不另外複製一套
    speech 專用的意圖判斷規則。沒有轉出任何文字時（STT 失敗或空白），
    安全降級為 "general"（既有 fallback 行為，不得假造 transcript）。
    """
    transcript = _extract_pipeline_analysis_text(pipeline_result)
    if not transcript:
        return "general"
    return classify_intent(transcript)


def _extract_pipeline_identity_signals(pipeline_result: dict) -> tuple[dict, dict]:
    """讀取這次語意萃取結果的 label_information／entities，供 Image／Link
    的保守 routing 判斷、Analysis Context 建立使用（純讀取，沿用既有欄位，
    不重新萃取）。

    Professor Release A3 Task 2：改用 report_agent.py 的共用入口
    extract_label_information_and_entities()（原本這裡是自行重複一份幾乎
    一樣的邏輯，但沒有套用 URL 多來源列表 normalize，見
    report_agent._normalize_combined_semantic_source() 的完整說明——這是
    「Product Retrieval 已經正確查到大研生醫／視易適葉黃素，但 Analysis
    Context／routing 判斷卻讀不到語意身分」的第二個根因），不再自行重複
    判斷 combined_semantic_result 的形狀。
    """
    return extract_label_information_and_entities(pipeline_result)


def _has_reasonable_product_identity(label_info: dict, entities: dict) -> bool:
    if label_info.get("brand_name") or label_info.get("product_name"):
        return True
    for key in ("products", "brands"):
        values = entities.get(key)
        if isinstance(values, list) and any(isinstance(v, str) and v.strip() for v in values):
            return True
    return False


def _has_reasonable_ingredient_identity(label_info: dict, entities: dict) -> bool:
    values = entities.get("ingredients")
    if isinstance(values, list) and any(isinstance(v, str) and v.strip() for v in values):
        return True
    active_ingredients = label_info.get("active_or_key_ingredients")
    if isinstance(active_ingredients, list) and any(
        isinstance(v, str) and v.strip() for v in active_ingredients
    ):
        return True
    return False


def _has_supplement_signal(pipeline_result: dict) -> bool:
    """Task J：判斷這次語意萃取結果有沒有『保健食品』常見的結構性訊號
    （警語、用法用量、主要機能成分、任何宣稱），純粹依標示內容本身的欄位
    有沒有值判斷，不 hardcode 任何特定品牌／品項名稱（例如不判斷文字裡有
    沒有出現「咖啡」「UCC」），也不因為包裝上有「日本銷售第一」這類單純
    行銷宣傳字句，就誤判為保健食品訊號——這裡只看『警語／用法用量／主要
    機能成分』這些保健食品標示常見、一般食品包裝通常沒有的欄位。
    """
    combined_semantic = pipeline_result.get("combined_semantic_result")
    semantic_source = combined_semantic or (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {})
        .get("extracted_information", {})
    )
    if not isinstance(semantic_source, dict):
        return False
    label_info = semantic_source.get("label_information")
    label_info = label_info if isinstance(label_info, dict) else {}
    if label_info.get("warnings"):
        return True
    if label_info.get("usage"):
        return True
    if label_info.get("active_or_key_ingredients"):
        return True
    return False


def _build_image_ordinary_food_notice(pipeline_result: dict) -> str | None:
    """Task J：Image-only Conservative Handling。

    真實案例：UCC 職人咖啡（OCR 正確辨識出品牌／品名／「咖啡豆」），
    Product／SupplementProduct 官方資料庫查無資料，但系統過去仍會落入
    一般保健食品風險分析（generate_demo_report），可能因包裝上的行銷字句
    被誤判成中風險。這裡在「只有圖片、辨識到一般產品身分、官方資料庫查無、
    且標示內容本身完全沒有保健食品訊號」時，直接回傳精簡辨識文字取代整張
    保健食品風險分析卡；只要有任何保健食品訊號（警語／用法用量／主要機能
    成分，見 _has_supplement_signal()），或本來就查得到官方資料，都不會
    走到這裡，讓既有流程（product_query／registration_query 依既有規則
    處理）正常進行。
    """
    pipeline = pipeline_result.get("pipeline")
    input_type = pipeline.get("input_type") if isinstance(pipeline, dict) else None
    if input_type != "image":
        return None

    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    if not _has_reasonable_product_identity(label_info, entities):
        return None

    product_stage = pipeline_result.get("product_retrieval_stage") or {}
    if product_stage.get("status") == "found":
        return None

    if _has_supplement_signal(pipeline_result):
        return None

    brand = label_info.get("brand_name") or next(
        (item for item in (entities.get("brands") or []) if isinstance(item, str) and item.strip()), None
    )
    product = label_info.get("product_name") or next(
        (item for item in (entities.get("products") or []) if isinstance(item, str) and item.strip()), None
    )
    display_name = " ".join(part for part in (brand, product) if part).strip() or "這項產品"

    return (
        f"已辨識到：{display_name}\n"
        "目前沒有足夠資訊判定這是本系統可直接查證的保健食品產品。\n"
        "如果您想查它和某個保健品能不能一起使用，可以再告訴我保健品名稱。"
    )


def _resolve_image_intent(pipeline_result: dict) -> str:
    """Task B：Image routing 的最小安全改善。

    圖片沒有像語音一樣天然存在「使用者問句」，不得把 OCR 全文直接當成
    intent 分類輸入（那會把包裝上的成分表、警語等大段文字都塞進
    classify_intent()，產生不可預期的分類結果）。

    Priority 1：若這次事件本身附帶使用者文字／caption／追問（目前 LINE
    webhook 尚未提供這個管道，這裡先做欄位存在性檢查，未來若有這個欄位
    可以直接生效，不需要再改這裡），優先用該文字走既有 classify_intent()。

    Priority 2：只有圖片、沒有使用者問句時，依既有語意萃取結果保守 routing：
    - 明確辨識出產品名稱／品牌（label_information.brand_name／
      product_name，或 entities.products／brands）：product_query（既有
      「產品／保健食品查詢」卡，不是 registration_query——查證合法性
      需要使用者明確的查證意圖，不能只因為圖片裡有產品名稱就自動宣稱
      使用者要查是否合法）。
    - 沒有產品身分，但有 entities.ingredients／
      label_information.active_or_key_ingredients（例如只拍到成分表）：
      ingredient_query。
    - 兩者都沒有：general（沿用既有預設，等同「資訊不足」）。
    """
    accompanying_text = pipeline_result.get("accompanying_user_text")
    if isinstance(accompanying_text, str) and accompanying_text.strip():
        return classify_intent(accompanying_text.strip())

    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    if _has_reasonable_product_identity(label_info, entities):
        return "product_query"
    if _has_reasonable_ingredient_identity(label_info, entities):
        return "ingredient_query"
    return "general"


def _resolve_link_intent(pipeline_result: dict) -> str:
    """Task C：URL routing。

    使用者「文字＋URL 一起輸入」的情境（例如「這個網站說三天就能降血壓，
    是真的嗎？ https://...」）目前本來就不會走到這裡：
    input_router.detect_text_input_type() 只有整段輸入本身就是單一網址時
    才判成 "link"，混合文字＋網址會判成 "text"，交由既有
    _run_text_analysis_and_push() 用完整文字 classify_intent()（已經正確
    運作，不需要修改）。這裡只處理「純網址」的情境。

    純網址時，依既有語意萃取結果（Link Tool 擷取到的頁面內容分析出的
    label_information／entities）保守 routing：
    - 明確是產品頁（辨識出品牌／產品名稱）：product_query。
    - 頁面內容本身可以用既有 classify_intent() 判斷出 claim_analysis_query
      關鍵字訊號（例如「降血壓」「清血管」「名醫推薦」等既有詞彙，見
      intent_classifier.py，這裡不新增關鍵字）：claim_analysis_query。
    - 其餘（一般文章、資訊不足）：general。
    """
    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)

    page_text = _extract_pipeline_analysis_text(pipeline_result)
    if page_text and classify_intent(page_text) == "claim_analysis_query":
        return "claim_analysis_query"

    if _has_reasonable_product_identity(label_info, entities):
        return "product_query"

    return "general"


def _run_image_analysis_and_push(user_id: str | None, message_id: str) -> None:
    """背景工作：下載使用者傳送的照片、跑完整分析流程，最後推播結果。"""
    try:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        image_path = LINE_DEMO_INPUT_DIR / f'line_image_{timestamp}.jpg'
        saved_image_path = download_line_message_content(message_id, image_path)

        pipeline_result = analyze_user_image(str(saved_image_path))

        ordinary_food_notice = _build_image_ordinary_food_notice(pipeline_result)
        if ordinary_food_notice:
            if user_id:
                push_text(user_id, ordinary_food_notice)
            return

        intent = _resolve_image_intent(pipeline_result)
        _push_pipeline_report_with_intent(user_id, pipeline_result, intent)
    except Exception as exc:
        print('圖片分析時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


def _run_speech_analysis_and_push(user_id: str | None, message_id: str) -> None:
    """背景工作：下載使用者傳送的語音、跑完整分析流程，最後推播結果。"""
    try:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        audio_path = LINE_DEMO_INPUT_DIR / f'line_audio_{timestamp}.m4a'
        saved_audio_path = download_line_message_content(message_id, audio_path)

        pipeline_result = analyze_user_speech(str(saved_audio_path))
        intent = _resolve_speech_intent(pipeline_result)
        _push_pipeline_report_with_intent(user_id, pipeline_result, intent, allow_speech_candidate_recovery=True)
    except Exception as exc:
        print('語音分析時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


def _run_link_analysis_and_push(user_id: str | None, user_text: str) -> None:
    """背景工作：擷取網址內容、跑完整分析流程，最後推播結果。

    Multimodal Routing Parity Patch Task C：純網址依既有語意萃取結果保守
    routing（見 _resolve_link_intent()），不再固定套用 general；文字＋網址
    混合輸入本來就不會走到這個函式（見 _resolve_link_intent() 說明）。
    """
    try:
        pipeline_result = analyze_user_text_or_link(user_text)
        intent = _resolve_link_intent(pipeline_result)
        _push_pipeline_report_with_intent(user_id, pipeline_result, intent)
    except Exception as exc:
        print('網址分析時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


# 這些意圖只需要 run_product_retrieval()（Supabase→Neo4j→TFDA 產品資料查詢，
# 一律會執行，不受此設定影響），不需要交互作用檢索（Contraindication_Drug／
# Food／Supplement），跳過可避免 Log 出現與意圖無關的交互作用查詢，也省下
# 不必要的知識庫檢索時間。interaction_query／safety_query 維持既有行為
# （執行交互作用檢索），不在這份清單內。
#
# ingredient_query 本輪移出這份清單：一般保健品／成分類別查詢（例如「魚油
# 有哪些注意事項」「紅麴有哪些注意事項」）也會被判成 ingredient_query，這類
# 查詢沒有具體產品，report_agent.generate_ingredient_report() 的一般成分
# 分支需要依賴知識庫（本地交互作用資料集）查到的一般注意事項／潛在搭配資訊，
# 因此 ingredient_query 現在也要執行交互作用檢索；針對特定產品的
# ingredient_query（例如「大研生醫德國頂級魚油有哪些成分」）雖然用不到這份
# 資料，但多查一次不影響正確性，只是略增查詢時間。
INTENTS_WITHOUT_INTERACTION_CHECK = {"registration_query"}


def _run_text_analysis_and_push(user_id: str | None, user_text: str, intent: str) -> None:
    """背景工作：純文字訊息依判斷出的意圖跑分析流程，最後推播結果。"""
    try:
        include_knowledge_retrieval = intent not in INTENTS_WITHOUT_INTERACTION_CHECK
        pipeline_result = analyze_user_text_or_link(
            user_text, include_knowledge_retrieval=include_knowledge_retrieval
        )
        _push_pipeline_report_with_intent(user_id, pipeline_result, intent)
    except Exception as exc:
        print('文字分析時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


def _parse_postback_data(data: str) -> dict[str, str]:
    """解析 Flex postback 按鈕的 data 欄位（格式固定為 key=value 以 & 分隔）。"""
    params: dict[str, str] = {}
    for pair in (data or "").split("&"):
        if "=" in pair:
            key, _, value = pair.partition("=")
            params[key] = value
    return params


def _run_confirmed_ingredient_lookup_and_push(user_id: str | None, stable_id: str) -> None:
    """使用者在同品牌近似產品候選中點選「確認此產品」後，依 stable_id 精確取得
    該產品的完整資料，產生已驗證的成分／功效報告並推播（不再是 confirmation_required）。
    """
    try:
        product = find_product_by_stable_id(stable_id)
        if not product:
            if user_id:
                push_text(
                    user_id,
                    "很抱歉，目前無法確認這項產品的詳細資料，請重新查詢或提供更清楚的品名／包裝照片。",
                )
            return
        # 確認產品後這筆紀錄本身沒有成分資料時，嘗試「同一產品身分」補充查詢
        # （規則四）；沿用 _attach_ingredient_enrichment() 同一套嚴格匹配邏輯，
        # 不額外重寫一次判斷條件。
        enrichment_pipeline_result = {
            "product_retrieval_stage": {
                "status": "found",
                "source": None,
                "product": product,
                "attempted_sources": [],
            }
        }
        _attach_ingredient_enrichment(enrichment_pipeline_result)
        report = generate_confirmed_ingredient_report(
            product,
            ingredient_enrichment_stage=enrichment_pipeline_result.get("ingredient_enrichment_stage"),
        )
        flex_content = build_ingredient_flex(report)
        if user_id:
            push_flex(user_id, "成分／功效查詢", flex_content)
    except Exception as exc:
        print('確認產品後查詢成分時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


ANALYSIS_EXPIRED_MESSAGE = "此分析已失效，請重新查詢產品。"

# 「查看資料來源」postback 真的沒有可驗證來源時的誠實 fallback 文案
# （見 Product Verification Presentation Cleanup Task D）。
NO_VERIFIED_PRODUCT_SOURCE_MESSAGE = "本次尚未取得可驗證的產品資料來源。"

INGREDIENT_RISK_EXTENSION_ACTIONS = {
    "analyze_ingredient_risk",
    "view_sources",
    "view_full_label",
    "view_interaction_detail",
    "view_detailed_analysis",
    "view_product_data",
}


def _handle_analysis_extension_postback(
    action: str, analysis_id: str, user_id: str | None, reply_token: str | None
) -> None:
    """Product Verification 卡的延伸查詢：「查看成分風險」／「查看資料來源」。

    只沿用 analysis_context 裡當時那次分析已經算好的資料，不重新要求使用者
    輸入產品名稱，也不會重新送出原本的 Product Verification 卡（見字卡重整
    需求「Analysis Context／暫存狀態」）。找不到／已過期／不是原本的
    LINE user 一律顯示同一句「此分析已失效」，不區分原因，避免讓使用者從
    錯誤訊息反推出「這個 id 其實存在，只是不是你的」。
    """
    if not reply_token:
        return
    context = analysis_context.get_analysis_context(analysis_id, user_id)
    if context is None:
        reply_text(reply_token, ANALYSIS_EXPIRED_MESSAGE)
        return

    if action == "analyze_ingredient_risk":
        if not has_sufficient_ingredient_data(context):
            flex_content = build_insufficient_info_flex(
                {
                    "headline": "成分風險分析目前無法完成",
                    "missing_reason": (
                        f"「{context.get('product_name') or '這項產品'}」目前缺少完整的成分資料，"
                        "暫時無法進行成分風險比對。"
                    ),
                    "how_to_fix": "建議提供更清楚的產品成分表照片，或直接查詢完整品牌與產品名稱。",
                }
            )
            reply_flex(reply_token, "資料不足", flex_content)
            return
        risk_view = build_ingredient_risk_view(context)
        flex_content = build_ingredient_risk_flex(risk_view)
        reply_flex(reply_token, "成分風險摘要", flex_content)
    elif action == "view_sources":
        # Product Verification Presentation Cleanup：source_summary 現在存放
        # 的是真實官方 provenance（衛福部食藥署公開資料集／資料集編號／
        # InfoId／官方連結，見 _build_verification_source_summary()），不再是
        # 「產品資料庫」這種籠統文字；沒有可驗證來源時（例如 not_found／
        # unavailable）誠實顯示，不得顯示 Neo4j／Supabase／attempted_sources
        # 原始內容／analysis_id／database error 等內部資訊。
        sources = context.get("source_summary") or []
        if sources:
            reply_text(reply_token, "資料來源：\n" + "\n".join(sources))
        else:
            reply_text(reply_token, NO_VERIFIED_PRODUCT_SOURCE_MESSAGE)
    elif action == "view_full_label":
        # Task 8：完全沿用 Analysis Context 裡已經存好的語意萃取快照
        # （見 _create_product_verification_analysis_context() 的
        # label_ingredients／label_warnings／...等欄位），不重新查詢／
        # 重新萃取，也不需要使用者重新輸入。
        label_view = build_full_label_view(context)
        flex_content = build_full_label_flex(label_view)
        reply_flex(reply_token, "完整標示資訊", flex_content)
    elif action == "view_interaction_detail":
        # Task 3／12：完全沿用建立 Analysis Context 當時已經算好的
        # interaction_warnings，不重新查詢知識庫、不重新計分。
        detail_view = build_interaction_detail_view(context)
        flex_content = build_interaction_detail_flex(detail_view)
        reply_flex(reply_token, "交互作用詳細原因", flex_content)
    elif action == "view_detailed_analysis":
        # Task 12：完全沿用建立 Analysis Context 當時已經算好的
        # main_claims／other_claims／endorsement_claims／risk_signals，
        # 不重新分析、不重新判定風險層級。
        url_detail_view = build_url_detailed_analysis_view(context)
        flex_content = build_url_detailed_analysis_flex(url_detail_view)
        reply_flex(reply_token, "網頁內容詳細分析", flex_content)
    elif action == "view_product_data":
        # Task 7：URL 主卡專屬「查看產品資料」，與 view_full_label（Image
        # 主卡「查看完整標示」）分開，完全沿用 Analysis Context 已存的
        # semantic_ingredients／semantic_usage／semantic_net_content／
        # official_record_found，不重新查詢或萃取，也不把網頁內容顯示成
        # 官方查證結果。
        product_data_view = build_url_product_data_view(context)
        flex_content = build_url_product_data_flex(product_data_view)
        reply_flex(reply_token, "產品資料", flex_content)


def _handle_speech_candidate_postback(action: str, token: str, user_id: str | None, reply_token: str | None) -> None:
    """Task L：語音 registration_query STT 誤聽候選確認。

    使用者點擊「是，查這個」才會把候選當成正式查詢結果重新產生登記查詢卡
    （沿用既有 generate_registration_report()／build_registration_flex()／
    _attach_registration_tfda_verification()，不新增另一套判斷邏輯）；點擊
    「重新說一次」只是清掉待確認狀態，請使用者重新輸入，不做任何查詢。
    找不到／過期／不是原本的 LINE user，一律顯示同一句「已失效」，不區分
    原因（與既有 Analysis Context 的 ANALYSIS_EXPIRED_MESSAGE 同樣的理由）。
    """
    if not reply_token:
        return

    pending = PENDING_SPEECH_CANDIDATES.get(token)
    if pending is not None:
        age_seconds = (datetime.now() - pending["created_at"]).total_seconds()
        if age_seconds > SPEECH_CANDIDATE_TTL_SECONDS or pending.get("owner_user_id") != user_id:
            pending = None

    if pending is None:
        reply_text(reply_token, SPEECH_CANDIDATE_EXPIRED_MESSAGE)
        return

    PENDING_SPEECH_CANDIDATES.pop(token, None)

    if action == "decline_speech_candidate":
        reply_text(reply_token, "好的，麻煩您再說一次完整的產品名稱。")
        return

    # action == "confirm_speech_candidate"
    candidate = pending["candidate"]
    heard_name = pending.get("heard_name") or ""
    source = "neo4j_product" if candidate.get("record_type") == "health_food_permit" else "neo4j_supplement_product"
    confirmed_pipeline_result = {
        "original_input": {"text": heard_name},
        "combined_semantic_result": {"entities": {}, "label_information": {}, "claims": []},
        "product_retrieval_stage": {
            "status": "found",
            "source": source,
            "product": candidate,
            "candidates": [candidate],
            "query": {"brand_name": None, "product_name": heard_name},
            "attempted_sources": [source],
        },
    }
    try:
        _attach_registration_tfda_verification(confirmed_pipeline_result)
        report = generate_registration_report(confirmed_pipeline_result)
        flex_content = build_registration_flex(report)
        reply_flex(reply_token, "登記查詢", flex_content)
    except Exception as exc:
        print("套用語音候選確認結果時發生錯誤：", exc)
        traceback.print_exc()
        reply_text(reply_token, ERROR_REPLY_TEXT)


def _handle_postback_event(event, background_tasks: BackgroundTasks) -> None:
    reply_token = getattr(event, 'reply_token', None)
    user_id = getattr(event.source, 'user_id', None) if getattr(event, 'source', None) else None
    postback = getattr(event, 'postback', None)
    data = getattr(postback, 'data', '') if postback else ''

    # LINE 個人化安全設定檔 MVP 專用格式："profile:{action}"（與下方
    # _parse_postback_data() 的 "key=value&..." 格式不同，優先分派）。
    if data.startswith('profile:'):
        action = data.split(':', 1)[1] if ':' in data else ''
        try:
            _handle_profile_action(action, user_id, reply_token)
        except Exception as exc:
            print('處理個人化設定 postback 時發生錯誤：', exc)
            traceback.print_exc()
        return

    params = _parse_postback_data(data)

    if params.get('action') in INGREDIENT_RISK_EXTENSION_ACTIONS and params.get('analysis_id'):
        try:
            _handle_analysis_extension_postback(params['action'], params['analysis_id'], user_id, reply_token)
        except Exception as exc:
            print('處理延伸查詢 postback 時發生錯誤：', exc)
            traceback.print_exc()
            if reply_token:
                try:
                    reply_text(reply_token, ERROR_REPLY_TEXT)
                except Exception:
                    pass
        return

    if params.get('action') in SPEECH_CANDIDATE_ACTIONS and params.get('token'):
        try:
            _handle_speech_candidate_postback(params['action'], params['token'], user_id, reply_token)
        except Exception as exc:
            print('處理語音候選確認 postback 時發生錯誤：', exc)
            traceback.print_exc()
            if reply_token:
                try:
                    reply_text(reply_token, ERROR_REPLY_TEXT)
                except Exception:
                    pass
        return

    if params.get('action') != 'confirm_ingredient_product' or not params.get('stable_id'):
        return

    stable_id = params['stable_id']
    try:
        if reply_token:
            reply_text(reply_token, WAITING_MESSAGES['text'])
        background_tasks.add_task(_run_confirmed_ingredient_lookup_and_push, user_id, stable_id)
    except Exception as exc:
        print('處理確認產品 postback 時發生錯誤：', exc)
        traceback.print_exc()


@app.post('/callback')
async def callback(request: Request, background_tasks: BackgroundTasks):
    signature = request.headers.get('X-Line-Signature', '')
    body = await request.body()
    body_text = body.decode('utf-8')

    try:
        events = parser.parse(body_text, signature)
    except InvalidSignatureError:
        raise HTTPException(status_code=400, detail='Invalid signature')

    for event in events:
        event_type = getattr(event, 'type', None)

        if event_type == 'follow':
            _handle_follow_event(event)
            continue

        if event_type == 'postback':
            _handle_postback_event(event, background_tasks)
            continue

        if event_type != 'message':
            continue

        reply_token = getattr(event, 'reply_token', None)
        if not reply_token:
            continue

        message_type = getattr(event.message, 'type', None)
        user_id = getattr(event.source, 'user_id', None)

        if message_type == 'text':
            user_text = event.message.text

            # LINE 個人化安全設定檔 MVP：文字訊息固定依序處理——
            # (1) 全域控制命令（「取消設定」「重新填寫」，onboarding 進行中或
            #     未進行中皆優先辨識，一律不得進入一般 AI 分析）
            # (2) 從 Supabase 取得目前的 profile
            # (3) 若 onboarding_status == "in_progress"（且未刪除），把文字
            #     當成目前問卷題目的回答，處理後立即 continue，不得往下執行
            #     一般 intent／查詢流程
            # (4) 「個人化設定」選單
            # (5) 才進入既有的一般分析流程（候選確認／連結／文字查詢）
            #
            # 任一步驟的 Supabase 操作失敗，都必須安全降級，不得讓 webhook
            # 崩潰，但也不得因此把「無」「高血壓」這類問卷回答誤送進一般
            # AI 分析（見 _handle_profile_global_command／
            # _handle_onboarding_text_input 內部的失敗處理）。
            if user_id:
                try:
                    global_command_handled = _handle_profile_global_command(user_id, user_text, reply_token)
                except Exception as exc:
                    print('處理個人化設定全域控制命令時發生錯誤：', exc)
                    traceback.print_exc()
                    global_command_handled = False
                if global_command_handled:
                    continue

            onboarding_profile = None
            if user_id:
                try:
                    onboarding_profile = profile_repo.get_profile(user_id)
                except Exception as exc:
                    print('查詢個人化設定狀態時發生錯誤：', type(exc).__name__)
                    onboarding_profile = None
            if _is_onboarding_in_progress(onboarding_profile):
                try:
                    _handle_onboarding_text_input(user_id, user_text, onboarding_profile, reply_token)
                except Exception as exc:
                    print('處理個人化設定回答時發生錯誤：', exc)
                    traceback.print_exc()
                    try:
                        reply_text(reply_token, PROFILE_DB_FAILURE_MESSAGE)
                    except Exception:
                        pass
                # 無論成功或失敗，只要判定使用者目前在設定流程中，這則文字訊息
                # 就到此為止，絕不能繼續往下執行一般 intent／查詢流程。
                continue

            if user_text.strip() == PROFILE_MENU_TRIGGER_TEXT:
                try:
                    reply_flex(reply_token, '個人化設定選單', build_profile_menu_flex())
                except Exception as exc:
                    print('顯示個人化設定選單時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            pending = PENDING_DISAMBIGUATION.get(user_id) if user_id else None
            if pending:
                age_seconds = (datetime.now() - pending["created_at"]).total_seconds()
                if age_seconds > DISAMBIGUATION_TTL_SECONDS:
                    # 過期的候選清單不可以再被拿來回答新的問題，直接清掉當作沒有這回事。
                    del PENDING_DISAMBIGUATION[user_id]
                    pending = None
            chosen_product = (
                _resolve_disambiguation_choice(user_text, pending['candidates']) if pending else None
            )
            if pending and chosen_product:
                del PENDING_DISAMBIGUATION[user_id]
                try:
                    reply_text(reply_token, WAITING_MESSAGES['text'])
                    background_tasks.add_task(
                        _run_disambiguated_report_and_push, user_id, chosen_product, pending
                    )
                except Exception as exc:
                    print('傳送確認訊息時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            input_kind = detect_text_input_type(user_text)

            if input_kind == 'link':
                # 網址分析（擷取網頁＋語意分析）較耗時，先回覆等待訊息，分析完成後再推播結果。
                try:
                    reply_text(reply_token, WAITING_MESSAGES['link'])
                    background_tasks.add_task(_run_link_analysis_and_push, user_id, user_text)
                except Exception as exc:
                    print('傳送網址等待訊息時發生錯誤：', exc)
                    traceback.print_exc()
            else:
                # 純文字訊息一樣要先立即回覆等待訊息，避免使用者在意圖判斷／語意萃取／
                # 知識庫查詢完成前完全看不到任何回應。
                try:
                    reply_text(reply_token, WAITING_MESSAGES['text'])
                    intent = classify_intent(user_text)
                    background_tasks.add_task(_run_text_analysis_and_push, user_id, user_text, intent)
                except Exception as exc:
                    print('傳送文字等待訊息時發生錯誤：', exc)
                    traceback.print_exc()
        elif message_type == 'image':
            try:
                reply_text(reply_token, WAITING_MESSAGES['image'])
                message_id = getattr(event.message, 'id')
                background_tasks.add_task(_run_image_analysis_and_push, user_id, message_id)
            except Exception as exc:
                print('傳送圖片等待訊息時發生錯誤：', exc)
                traceback.print_exc()
        elif message_type == 'audio':
            try:
                reply_text(reply_token, WAITING_MESSAGES['speech'])
                message_id = getattr(event.message, 'id')
                background_tasks.add_task(_run_speech_analysis_and_push, user_id, message_id)
            except Exception as exc:
                print('傳送語音等待訊息時發生錯誤：', exc)
                traceback.print_exc()
        else:
            reply_text(
                reply_token,
                '目前 demo v3 支援文字、網址、圖片與語音輸入。',
            )

    return {'status': 'ok'}
