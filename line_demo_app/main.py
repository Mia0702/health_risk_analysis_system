import re
import sys
import time
import traceback
import unicodedata
import uuid
import threading
from datetime import datetime, timedelta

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
from intent_classifier import classify_intent, INTENT_KEYWORDS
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
    generate_claim_analysis_report,
    generate_general_query_report,
    derive_registration_fallback_product_query,
    classify_registration_fallback_match,
    is_pipeline_failed,
    build_failure_notice,
    build_ingredient_risk_view,
    has_sufficient_ingredient_data,
    build_official_provenance_lines,
    resolve_ingredient_evidence,
    resolve_ingredient_evidence_status,
    is_usage_text_maximum_limit_only,
    build_full_label_view,
    build_interaction_detail_view,
    build_url_detailed_analysis_view,
    extract_label_information_and_entities,
    extract_claims_and_evidence_mentions,
    extract_page_context_claims_and_evidence,
    build_url_product_data_view,
    build_ingredient_effect_summaries,
    build_rag_evidence_text,
    EVIDENCE_SOURCE_LABELS,
    EVIDENCE_SOURCE_PHYSICAL_PACKAGE,
    resolve_evidence_source_type,
)
from templates import (
    build_risk_report_flex,
    build_safety_query_flex,
    build_claim_analysis_flex,
    build_general_query_flex,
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
    build_multimodal_image_receipt_flex,
    build_multimodal_text_choice_flex,
    build_multimodal_image_receipt_text,
    build_multimodal_question_recorded_flex,
    build_multimodal_question_recorded_text,
    build_multimodal_question_added_text,
    build_multimodal_question_count_only_text,
    build_multimodal_batch_questions_recorded_text,
    build_multimodal_question_duplicate_text,
    build_query_first_pending_recorded_text,
    build_multimodal_start_analysis_wait_text,
    build_multimodal_still_processing_text,
    build_multimodal_ready_flex,
    build_multimodal_ready_text,
    build_multimodal_partial_failure_notice,
    build_multimodal_all_images_failed_text,
    build_multimodal_auto_start_all_failed_text,
    build_multimodal_max_images_flex,
    build_multimodal_identity_conflict_flex,
    build_multimodal_hard_conflict_flex,
    build_compact_insufficient_flex,
    build_usage_first_flex,
    build_general_supplement_need_flex,
    build_clarification_ask_again_flex,
    build_ingredient_effects_detail_flex,
    build_multi_question_summary_flex,
)
import analysis_context
import pending_multimodal_bundle
import multimodal_merge

try:
    from app_config import (
        LINE_DEMO_INPUT_DIR,
        IMAGE_COLLECTION_REMINDER_SECONDS,
        IMAGE_COLLECTION_EXPIRE_SECONDS,
    )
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
        analyze_user_image_semantic_only,
        analyze_user_speech,
        analyze_user_text_or_link,
        find_similar_brand_candidates,
        find_product_by_stable_id,
        run_product_retrieval,
        run_exact_product_ingredient_enrichment,
        run_ingredient_effect_retrieval,
        run_registration_candidate_suggestion,
        run_universal_product_identity_resolution,
        run_knowledge_retrieval,
        extract_visual_domain_hint_from_image_tool_result,
    )
    import user_profile_repository as profile_repo
    from profile_input_parser import parse_profile_list_input
    from profile_context import build_user_profile_context
except ImportError:
    from .app_config import (
        LINE_DEMO_INPUT_DIR,
        IMAGE_COLLECTION_REMINDER_SECONDS,
        IMAGE_COLLECTION_EXPIRE_SECONDS,
    )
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
        analyze_user_image_semantic_only,
        analyze_user_speech,
        analyze_user_text_or_link,
        find_similar_brand_candidates,
        find_product_by_stable_id,
        run_product_retrieval,
        run_exact_product_ingredient_enrichment,
        run_ingredient_effect_retrieval,
        run_registration_candidate_suggestion,
        run_universal_product_identity_resolution,
        run_knowledge_retrieval,
        extract_visual_domain_hint_from_image_tool_result,
    )
    from . import user_profile_repository as profile_repo
    from .profile_input_parser import parse_profile_list_input
    from .profile_context import build_user_profile_context

app = FastAPI()
parser = create_webhook_handler()

# Process-local guards are sufficient for this single-process demo.  The bundle
# store is process-local too, so keeping the timer and idempotency lifecycle in
# the same process avoids introducing a second persistence model.
WEBHOOK_EVENT_ID_TTL_SECONDS = 10 * 60
_PROCESSED_WEBHOOK_EVENTS: dict[str, float] = {}
_WEBHOOK_EVENT_LOCK = threading.Lock()
_IMAGE_COLLECTION_TIMERS: dict[str, tuple[str, threading.Timer, threading.Timer]] = {}
_IMAGE_COLLECTION_TIMER_LOCK = threading.Lock()
_IMAGE_TIMER_FACTORY = threading.Timer


def _event_id(event: object) -> str | None:
    value = getattr(event, "webhook_event_id", None) or getattr(event, "webhookEventId", None)
    if value:
        return str(value)
    # Production LINE webhook events provide webhookEventId.  Do not dedupe on
    # message.id alone: replay/test envelopes without webhookEventId may reuse
    # it across otherwise independent deliveries.
    return None


def _claim_webhook_event(event: object, now: float | None = None) -> bool:
    event_id = _event_id(event)
    if not event_id:
        return True
    current = time.monotonic() if now is None else now
    with _WEBHOOK_EVENT_LOCK:
        expired = [key for key, seen_at in _PROCESSED_WEBHOOK_EVENTS.items()
                   if current - seen_at >= WEBHOOK_EVENT_ID_TTL_SECONDS]
        for key in expired:
            _PROCESSED_WEBHOOK_EVENTS.pop(key, None)
        if event_id in _PROCESSED_WEBHOOK_EVENTS:
            return False
        _PROCESSED_WEBHOOK_EVENTS[event_id] = current
        return True


def _cancel_image_collection_timer(user_id: str | None) -> None:
    if not user_id:
        return
    with _IMAGE_COLLECTION_TIMER_LOCK:
        entry = _IMAGE_COLLECTION_TIMERS.pop(user_id, None)
    if entry:
        entry[1].cancel()
        entry[2].cancel()


def _cleanup_image_collection(user_id: str | None, bundle: dict | None) -> None:
    """Single cleanup path for cancel, expiry, switching topic and failures."""
    _cancel_image_collection_timer(user_id)
    if bundle is not None:
        pending_multimodal_bundle.cancel_bundle(bundle)


def _finish_image_timer(user_id: str, token: str) -> None:
    with _IMAGE_COLLECTION_TIMER_LOCK:
        entry = _IMAGE_COLLECTION_TIMERS.get(user_id)
        if entry and entry[0] == token:
            _IMAGE_COLLECTION_TIMERS.pop(user_id, None)


def _on_image_collection_reminder(user_id: str, bundle_id: str, token: str) -> None:
    try:
        with _IMAGE_COLLECTION_TIMER_LOCK:
            entry = _IMAGE_COLLECTION_TIMERS.get(user_id)
            if not entry or entry[0] != token:
                return
        bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
        if bundle is None or bundle.get("status") != "collecting":
            return
        pending_text = bundle.get("pending_text")
        if pending_text:
            push_flex(
                user_id,
                "請確認文字用途",
                build_multimodal_text_choice_flex(bundle_id, pending_text),
            )
        else:
            push_flex(
                user_id,
                "圖片查詢等待操作",
                build_multimodal_image_receipt_flex(len(bundle.get("items") or []), bundle_id),
            )
    except Exception as exc:
        print("圖片收集提醒失敗：", type(exc).__name__)


def _on_image_collection_expire(user_id: str, bundle_id: str, token: str) -> None:
    try:
        with _IMAGE_COLLECTION_TIMER_LOCK:
            entry = _IMAGE_COLLECTION_TIMERS.get(user_id)
            if not entry or entry[0] != token:
                return
        bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
        if bundle is None or bundle.get("status") != "collecting":
            return
        _cleanup_image_collection(user_id, bundle)
        push_text(user_id, "本次圖片查詢已逾時結束，現在可以直接輸入新的問題。")
    except Exception as exc:
        print("圖片查詢逾時清理失敗：", type(exc).__name__)
        bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
        if bundle is not None:
            _cleanup_image_collection(user_id, bundle)
    finally:
        _finish_image_timer(user_id, token)


def _schedule_image_collection_timeout(user_id: str, bundle_id: str) -> str:
    token = uuid.uuid4().hex
    reminder_timer = _IMAGE_TIMER_FACTORY(
        IMAGE_COLLECTION_REMINDER_SECONDS,
        _on_image_collection_reminder,
        args=(user_id, bundle_id, token),
    )
    expire_timer = _IMAGE_TIMER_FACTORY(
        IMAGE_COLLECTION_EXPIRE_SECONDS,
        _on_image_collection_expire,
        args=(user_id, bundle_id, token),
    )
    reminder_timer.daemon = True
    expire_timer.daemon = True
    with _IMAGE_COLLECTION_TIMER_LOCK:
        previous = _IMAGE_COLLECTION_TIMERS.get(user_id)
        _IMAGE_COLLECTION_TIMERS[user_id] = (token, reminder_timer, expire_timer)
    if previous:
        previous[1].cancel()
        previous[2].cancel()
    reminder_timer.start()
    expire_timer.start()
    return token

ERROR_REPLY_TEXT = '分析時發生問題，請稍後再試。若是圖片或語音，請確認內容清楚後重新傳送。'

# 依輸入類型分流的等待訊息：
# 在背景分析工作開始「之前」，先立即回覆對應的等待訊息，讓使用者知道系統已收到內容並正在處理，
# 而不是整段時間都沒有任何回應。純文字訊息也一律先回覆等待訊息，
# 因為文字訊息同樣要經過意圖判斷＋語意萃取＋知識庫查詢，不是瞬間完成。
WAITING_MESSAGES = {
    # Round B.1 Task 1／2：這則訊息是收到圖片當下「同步」立即回覆的 ack，
    # 這時候後端還不知道使用者是不是還要繼續傳照片（Pending Multimodal
    # Bundle collecting 階段），措辭刻意保守中性，不得宣稱「正在分析」「AI
    # 正在查詢資料庫」——那句話本輪真實 LINE 測試發現會讓使用者誤以為正式
    # 分析已經開始，因而困惑「我照片都還沒傳完，為什麼已經開始分析？」。
    # 真正「已收到第 X 張照片」的明確 receipt 由背景工作完成 OCR 後另外送出
    # （見 _handle_multimodal_image_receipt()）。
    "image": "📷 照片已收到，正在整理中，請稍候一下下…",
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

# Release Acceptance Fix RA-1 Task B：Progress Message Policy——純文字訊息
# 不該一律顯示同一句「AI正在分析」，這句話對「查詢官方產品資料」與「查詢
# 成分交互作用」這兩種完全不同的耗時操作沒有區分度。這裡只在 classify_intent()
# （純關鍵字，本來就零成本、無需等語意萃取完成）已經給出明確方向時才切換
# 文案；分類不出明確方向（例如真正的一般保健諮詢問題）時，安全 fallback
# 回既有的 WAITING_MESSAGES['text']，不改變既有行為。
TEXT_PROGRESS_PRODUCT_LOOKUP = "🔍 正在查詢官方產品資料，請稍候…"
TEXT_PROGRESS_INTERACTION = "🧪 正在查詢成分交互作用資料，請稍候…"
# Final Real-LINE Acceptance Defect B：使用者對剛才的 Product Verification
# 結果表示不同意（例如「但是他有出現在官方資料庫當中」）時的等待文案，見
# _is_verification_disagreement_text()／_run_follow_up_verification_recheck_and_push()。
TEXT_PROGRESS_VERIFICATION_RECHECK = "🔍 好的，我重新核對一次官方產品資料，請稍候…"

_PRODUCT_LOOKUP_PROGRESS_INTENTS = {"product_query", "health_food_query", "registration_query"}


def _select_text_progress_message(intent: str | None) -> str:
    if intent == "interaction_query":
        return TEXT_PROGRESS_INTERACTION
    if intent in _PRODUCT_LOOKUP_PROGRESS_INTENTS:
        return TEXT_PROGRESS_PRODUCT_LOOKUP
    return WAITING_MESSAGES["text"]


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
# Round B.2.2 Task 9-15：Pending Clarification State——真實 LINE 測試發現：
# 系統剛顯示「這些照片看起來不是同一項產品」，使用者自然回「一樣」，但這
# 句話不是一個新的保健食品問題，直接丟進 classify_intent()／語意萃取／
# Risk Analysis 會產生「目前資訊不足」這種答非所問的結果。
#
# 這裡刻意只做「短期、明確、UI-driven」的暫存狀態，不是通用聊天記憶——
# 只有系統真的主動提出一個「需要使用者確認」的問題時才會建立（目前只有
# multimodal_identity_conflict 這一種），且只認非常有限、高信心的 literal
# 回覆（一樣／是／對／不是...），完全不做語意層面的猜測或自由對話。
# 與 PENDING_DISAMBIGUATION（候選產品清單）／PENDING_SPEECH_CANDIDATES
# （語音誤聽建議）同一慣例：memory-only、有 TTL、owner isolation。
# ---------------------------------------------------------------------------
PENDING_CLARIFICATIONS: dict[str, dict] = {}
CLARIFICATION_TTL_SECONDS = 8 * 60

# Task 12：只允許非常有限、高信心的 literal reply mapping，不建立通用聊天
# NLP engine——用「完全相等」比對（去頭尾空白後），不是子字串／關鍵字比對，
# 避免誤攔截使用者其他正常輸入。
_CLARIFICATION_CONFIRM_REPLIES = {
    "一樣", "是", "對", "同一個", "同一樣", "是同一個", "就是同一個產品", "一樣的", "是的", "沒錯",
}
_CLARIFICATION_REJECT_REPLIES = {
    "不是", "不一樣", "不同", "分開", "不是同一個", "不一樣的", "不同產品",
}
# Task 13：語意不明但看起來像是在回應剛才問題的短句——重新問一次，不跑
# 正式分析。
_CLARIFICATION_AMBIGUOUS_REPLIES = {"嗯", "那個", "怎麼辦", "不知道", "蛤", "什麼"}

CLARIFICATION_ASK_AGAIN_TEXT = "您是要確認這些照片是同一個產品嗎？"


def _create_clarification(owner_line_user_id: str, clarification_type: str, payload: dict) -> None:
    """Task 10：只有系統真的提出一個需要使用者確認的問題時才建立，不是
    每一則回覆都建立。同一個使用者同時只會有一筆待確認狀態（新的會覆蓋
    舊的，沿用 PENDING_DISAMBIGUATION 同一套「最新一筆才算數」慣例）。
    """
    now = datetime.now()
    PENDING_CLARIFICATIONS[owner_line_user_id] = {
        "clarification_id": uuid.uuid4().hex,
        "type": clarification_type,
        "payload": payload,
        "created_at": now,
    }


def _get_active_clarification(owner_line_user_id: str | None) -> dict | None:
    if not owner_line_user_id:
        return None
    pending = PENDING_CLARIFICATIONS.get(owner_line_user_id)
    if pending is None:
        return None
    age_seconds = (datetime.now() - pending["created_at"]).total_seconds()
    if age_seconds > CLARIFICATION_TTL_SECONDS:
        # Task 25-18：過期的待確認狀態不可以再被拿來回答，直接清掉。
        PENDING_CLARIFICATIONS.pop(owner_line_user_id, None)
        return None
    return pending


def _clear_clarification(owner_line_user_id: str | None) -> None:
    if owner_line_user_id:
        PENDING_CLARIFICATIONS.pop(owner_line_user_id, None)


def _classify_clarification_reply(text: str) -> str | None:
    """回傳 "confirm"／"reject"／"ambiguous"／None（完全無法辨識，交由
    呼叫端決定要不要當成一般文字繼續往下處理，例如使用者其實已經換了個
    新問題，見 Section 23：real health question still enters pipeline）。
    """
    stripped = (text or "").strip()
    if not stripped:
        return None
    if stripped in _CLARIFICATION_CONFIRM_REPLIES:
        return "confirm"
    if stripped in _CLARIFICATION_REJECT_REPLIES:
        return "reject"
    if stripped in _CLARIFICATION_AMBIGUOUS_REPLIES:
        return "ambiguous"
    return None


# Task 15：短句、非行動性內容——沒有 pending clarification 時，使用者單獨
# 輸入這類詞彙也不該觸發完整 Product Retrieval／Interaction／Risk
# Analysis（那樣一定會得到「目前資訊不足」這種答非所問的結果）。刻意用
# 「完全相等」比對，不是子字串／關鍵字比對——「魚油可以嗎」「這個有登記
# 嗎」這類真正的問題都不在這個集合裡，不會被誤攔截。
_NON_ACTIONABLE_CONTEXTUAL_TEXTS = (
    _CLARIFICATION_CONFIRM_REPLIES
    | _CLARIFICATION_REJECT_REPLIES
    | _CLARIFICATION_AMBIGUOUS_REPLIES
    | {"好", "知道了", "謝謝", "可以", "了解", "OK", "ok", "好的", "喔", "嗯嗯"}
)


def _is_non_actionable_contextual_text(text: str) -> bool:
    stripped = (text or "").strip()
    if not stripped:
        return False
    return stripped in _NON_ACTIONABLE_CONTEXTUAL_TEXTS


NON_ACTIONABLE_CONTEXTUAL_REPLY_TEXT = (
    "我還不確定您指的是哪一項。如果是接著剛才的產品，可以告訴我「同一個產品」或重新傳照片。"
)


# ---------------------------------------------------------------------------
# Professor Release Round — Rich Menu Integration Patch Task A：LINE OA
# Rich Menu「直接問問題」／「語音詢問」兩個文字入口，OA Manager 固定送出
# 的 payload 文字（使用者點按鈕才會送出，不是自己輸入的自然句子）。這裡
# 只需要顯示簡短使用說明，絕對不能進入 classify_intent()／語意萃取／
# Product Retrieval／Interaction Retrieval／Risk Analysis／LLM report
# generation，也不得建立新的 Analysis Context、不得清除既有 Recent
# Analysis Context 或 Pending Multimodal Bundle（見下方 callback() 內
# 呼叫點：刻意放在文字訊息 routing 最前段，比 profile／onboarding／
# disambiguation／clarification／Pending Bundle／Recent Analysis
# Follow-up 都早，確保這兩個固定 payload 永遠不會被其他狀態化流程攔截、
# 誤判、或觸發任何副作用）。
#
# Task B：只用「完全相等」比對（前後 strip whitespace），不得使用
# contains／關鍵字／fuzzy matching——「我想問魚油」「我想詢問魚油和
# 紅麴」「我想使用語音問魚油」（使用者自己輸入的自然句子）都不在這個
# mapping 裡，完全不受影響，仍會走既有分析流程。
RICH_MENU_TEXT_ACTIONS = {
    "我想詢問保健食品問題": (
        "可以直接問我喔！\n"
        "例如：\n"
        "・魚油可以跟紅麴一起吃嗎？\n"
        "・這個保健食品怎麼吃？\n"
        "・葉黃素有什麼作用？\n"
        "也可以直接貼產品名稱或網址給我。"
    ),
    "我想使用語音詢問": (
        "可以直接傳一段語音給我 🎙\n"
        "例如說：\n"
        "『魚油可以跟紅麴一起吃嗎？』\n"
        "『這個產品怎麼吃？』\n"
        "我會先把語音轉成文字，再幫您查詢。"
    ),
}


def _match_rich_menu_text_action(user_text: str) -> str | None:
    """回傳固定的使用說明文字，找不到相符的 Rich Menu payload 時回傳
    None——呼叫端只有拿到非 None 才會攔截，找不到就完全不影響既有行為。
    """
    if not isinstance(user_text, str):
        return None
    return RICH_MENU_TEXT_ACTIONS.get(user_text.strip())


# ---------------------------------------------------------------------------
# Round B.2.4 Task 17-30：Recent Analysis Follow-up Context——刻意不是通用
# 聊天記憶。Pending Multimodal Bundle 只負責收集照片，分析完成後 bundle
# 就 finalized；但使用者常常會自然地接著問「那一天吃幾顆？」「有什麼要
# 注意？」「那這個跟紅麴呢？」，這裡只記住「最近一次成功分析結果的
# analysis_id」（owner_line_user_id／analysis_id／created_at，不複製 raw
# OCR、完整健康檔案或完整對話），真正資料仍然只存在 analysis_context
# store 裡；TTL 不得長於 ANALYSIS_CONTEXT_TTL_SECONDS（直接沿用同一個
# 常數，不另外訂一個可能更長的值）。
# ---------------------------------------------------------------------------
RECENT_ANALYSIS_BY_OWNER: dict[str, dict] = {}
RECENT_ANALYSIS_TTL_SECONDS = analysis_context.ANALYSIS_CONTEXT_TTL_SECONDS


def _set_recent_analysis(owner_line_user_id: str | None, analysis_id: str | None) -> None:
    """Task 19：只有正式成功建立 Analysis Context（Product Verification／
    Ingredient Risk 依附的 Product Verification context／Interaction／URL
    Analysis）時才會被呼叫——hard conflict／cancel／all image
    failed／true insufficient 這幾種情況本來就不會走到會呼叫這裡的
    程式碼路徑（見 _build_outgoing_message()／
    _finalize_multimodal_bundle_and_push() 的呼叫點），不需要另外判斷。
    """
    if not owner_line_user_id or not analysis_id:
        return
    RECENT_ANALYSIS_BY_OWNER[owner_line_user_id] = {
        "analysis_id": analysis_id,
        "created_at": datetime.now(),
    }


def _clear_recent_analysis(owner_line_user_id: str | None) -> None:
    """Task 29：Context Reset——新 bundle 開始收圖／新 URL／取消重來／hard
    conflict 時呼叫，避免上一個主題被誤帶到下一次查詢。"""
    if owner_line_user_id:
        RECENT_ANALYSIS_BY_OWNER.pop(owner_line_user_id, None)


def _get_recent_analysis_context(owner_line_user_id: str | None) -> dict | None:
    """Task 18／30：同時檢查 pointer 本身的 TTL，以及底層 analysis_context
    是否仍然存在、未過期、owner 相符（analysis_context.get_analysis_context()
    本身已經做 owner 驗證，這裡再疊一層 pointer TTL，確保不長於
    ANALYSIS_CONTEXT_TTL_SECONDS）。任一邊過期／不存在都视為沒有可用的
    recent analysis，並順手清掉這個過期的 pointer。
    """
    if not owner_line_user_id:
        return None
    pointer = RECENT_ANALYSIS_BY_OWNER.get(owner_line_user_id)
    if pointer is None:
        return None
    age_seconds = (datetime.now() - pointer["created_at"]).total_seconds()
    if age_seconds > RECENT_ANALYSIS_TTL_SECONDS:
        RECENT_ANALYSIS_BY_OWNER.pop(owner_line_user_id, None)
        return None
    context = analysis_context.get_analysis_context(pointer["analysis_id"], owner_line_user_id)
    if context is None:
        RECENT_ANALYSIS_BY_OWNER.pop(owner_line_user_id, None)
        return None
    return context


# ---------------------------------------------------------------------------
# Professor Release Round B.3.1 Task F：Query-First Pending Context。
#
# 真實 LINE 案例：長輩常常先問問題（「一天吃幾顆？有什麼要注意？有哪些
# 成分？可以跟紅麴一起吃嗎」），接著才傳產品正面／背面照片——B.3 只支援
# 「照片 → 問題」，這種「問題 → 照片」的操作順序目前會讓問題被當成
# standalone text 立即執行（interaction_query 但查不到 pair，因為這時候
# 根本還沒有任何產品／成分 anchor），照片傳來後又另外開一個全新的
# Pending Bundle，兩者完全沒有連起來。
#
# 這裡新增一個非常小、短期、memory-only 的暫存（不寫 Supabase、不複製
# OCR、不是永久聊天記憶），只記住「這個 owner 剛剛問了哪些問題」，等到
# 同一個 owner 在 TTL 內傳第一張照片時，完整 transfer 進新建立的 Pending
# Multimodal Bundle（見 _build_multimodal_image_ack()），之後直接重用
# Round B.3 既有的 multi-question orchestrator，不建立第二套引擎。
# ---------------------------------------------------------------------------

PENDING_CONTEXTUAL_QUESTION_TTL_SECONDS = 4 * 60

# owner_line_user_id -> {"pending_id": opaque uuid, "questions": [...],
# "created_at": datetime, "expires_at": datetime}。questions[] 內容與
# pending_multimodal_bundle 既有的 question item schema 完全一致
# （question_id／text／intent／source／created_at／entities），確保之後
# transfer 進 bundle.questions 時不需要任何欄位轉換。
PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER: dict[str, dict] = {}


def _create_pending_contextual_questions(owner_line_user_id: str | None, question_items: list[dict]) -> str | None:
    """Task 10：使用者先問問題、目前沒有 active bundle／Recent Analysis
    Context 可用時呼叫——只存「這些問題」，不觸發任何查詢，不回覆 Flex。
    """
    if not owner_line_user_id or not question_items:
        return None
    pending_id = uuid.uuid4().hex
    now = datetime.now()
    PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER[owner_line_user_id] = {
        "pending_id": pending_id,
        "questions": question_items,
        "created_at": now,
        "expires_at": now + timedelta(seconds=PENDING_CONTEXTUAL_QUESTION_TTL_SECONDS),
    }
    return pending_id


def _get_pending_contextual_questions(owner_line_user_id: str | None) -> dict | None:
    """Task 15：owner 不同不可讀取、TTL 過期自動清除且視為不存在。"""
    if not owner_line_user_id:
        return None
    entry = PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.get(owner_line_user_id)
    if entry is None:
        return None
    if datetime.now() > entry["expires_at"]:
        PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.pop(owner_line_user_id, None)
        return None
    return entry


def _clear_pending_contextual_questions(owner_line_user_id: str | None) -> None:
    """Task 15：TTL 過期／cancel／成功 transfer 到 bundle／完成另一個明確
    standalone 主題時呼叫，避免舊問題黏到下一個無關產品。"""
    if owner_line_user_id:
        PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER.pop(owner_line_user_id, None)


def _consume_pending_contextual_questions(owner_line_user_id: str | None) -> list[dict]:
    """Task 11：取出（若存在且未過期）並立即清掉，確保只會被 transfer 使用
    一次，不會被同一個 owner 之後的新照片重複套用。"""
    entry = _get_pending_contextual_questions(owner_line_user_id)
    if entry is None:
        return []
    _clear_pending_contextual_questions(owner_line_user_id)
    return list(entry.get("questions") or [])


# Professor Release Round B.3.1 Task 9：判斷「這句話本身是否明顯缺少目前
# 產品身分／anchor」必須是 deterministic、不依賴即時 GPT 呼叫的判斷——這是
# 一個安全性判斷（決定要不要攔截、延後回答），真實案例顯示如果呼叫失敗／
# 逾時時把「判斷不出來」預設成「缺少 anchor」，反而會誤攔截「魚油可以跟
# 紅麴一起吃嗎」這種其實已經自足、必須立即正常回答的標準問句（Task 16）。
# 這裡改用純文字層面的關鍵字／連接詞剝除，找不到既有 classify_intent()／
# Recent Analysis Follow-up 已經在用的關鍵字表就直接重用，不重新發明一套
# 判斷邏輯，也不新增 intent taxonomy。
_ANCHOR_STRIP_FILLER_TERMS = [
    "這個", "這款", "它", "該產品", "這項產品", "這款產品", "這個產品",
    "那個", "剛剛", "剛才", "可以", "能不能", "能否", "請問", "想問", "我",
    "有什麼", "什麼", "嗎", "呢", "呀", "喔", "的", "有", "要", "是",
]

# interaction 子句無法用「剝除關鍵字後還有沒有殘留文字」判斷——因為
# object（例如「紅麴」）本身一定會殘留，不管有沒有 subject。改成看
# 連接詞（跟／和／與／搭）「之前」是否還有具體名詞：「魚油可以跟紅麴一起
# 吃嗎」在連接詞前有「魚油」；「可以跟紅麴一起吃嗎」在連接詞前只有語氣詞。
_INTERACTION_CONNECTOR_PATTERN = re.compile(r"(跟|和|與|搭)")


def _interaction_clause_subject_text(clause_text: str) -> str:
    """連接詞（跟／和／與／搭）之前、剝除語氣詞後的殘留文字——空字串代表
    這句話沒有具體主詞（例如「可以跟紅麴一起吃嗎」），非空則是使用者
    點名的主詞（例如「魚油可以跟紅麴一起吃嗎」的「魚油」）。Round B.3.2
    Task B 的新主題判斷與既有 anchor 判斷共用同一份剝除邏輯，避免兩處
    互相打架。
    """
    stripped = clause_text.strip().rstrip("？?。；;")
    match = _INTERACTION_CONNECTOR_PATTERN.search(stripped)
    if not match:
        return stripped
    prefix = stripped[: match.start()]
    for filler in sorted(_ANCHOR_STRIP_FILLER_TERMS, key=len, reverse=True):
        prefix = prefix.replace(filler, "")
    return prefix.strip()


def _interaction_clause_lacks_subject(clause_text: str) -> bool:
    return len(_interaction_clause_subject_text(clause_text)) == 0


# Recent Analysis Follow-up 既有的 category 關鍵字表（_FOLLOWUP_WARNINGS_
# KEYWORDS 等）定義在下方（本檔案稍後才 import 使用），這裡先宣告對照表，
# 實際查表在 _clause_names_specific_entity() 內進行（模組層級，執行時
# 才查找，不受宣告順序影響）。
_ANCHOR_CATEGORY_FOLLOWUP_KEYWORD_NAMES = {
    "usage": "_FOLLOWUP_USAGE_KEYWORDS",
    "warnings": "_FOLLOWUP_WARNINGS_KEYWORDS",
    "ingredients": "_FOLLOWUP_INGREDIENTS_KEYWORDS",
    "ingredients_full": "_FOLLOWUP_FULL_INGREDIENTS_KEYWORDS",
}


def _clause_residual_subject_text(category: str, clause_text: str, matched_intent: str | None) -> str:
    """把觸發這個分類的關鍵字（既有 INTENT_KEYWORDS／Recent Analysis
    Follow-up 關鍵字表）與常見語氣詞／指示代名詞從句子裡剝除，回傳剩下的
    殘留文字——非空代表這句話已經點名了具體的成分／產品（例如「葉黃素有
    什麼作用」剝除「有什麼作用」後還剩「葉黃素」）；空字串代表這句話只是
    通用問法，沒有指名任何東西（例如「有什麼要注意」剝除「要注意」與
    「有什麼」後什麼都不剩）。Round B.3.2 Task B 的新主題判斷與既有 anchor
    判斷共用同一份剝除邏輯，避免兩處互相打架。
    """
    residual = clause_text.strip().rstrip("？?。；;")
    keywords: set[str] = set(INTENT_KEYWORDS.get(matched_intent or "") or [])
    followup_keyword_name = _ANCHOR_CATEGORY_FOLLOWUP_KEYWORD_NAMES.get(category)
    if followup_keyword_name:
        keywords.update(globals().get(followup_keyword_name) or [])
    for keyword in sorted(keywords, key=len, reverse=True):
        residual = residual.replace(keyword, "")
    for filler in sorted(_ANCHOR_STRIP_FILLER_TERMS, key=len, reverse=True):
        residual = residual.replace(filler, "")
    return residual.strip()


def _clause_names_specific_entity(category: str, clause_text: str, matched_intent: str | None) -> bool:
    return len(_clause_residual_subject_text(category, clause_text, matched_intent)) > 0


def _question_lacks_product_anchor(
    category: str, clause_text: str, matched_intent: str | None = None
) -> bool:
    """Task 9：這句話本身是否明顯缺少目前產品身分／anchor，因此需要
    照片／前文 context 才能安全回答——只在特定 category 才需要 anchor
    判斷；registration／product 這類意圖本身通常已經要求明確產品名稱
    （既有 classify_intent() 才會分類到這裡），不在這裡另外攔截。

    「魚油可以跟紅麴一起吃嗎？」本身已經同時點名 subject（魚油）與
    object（紅麴），是完整、可以直接回答的 pair query，不需要 pending；
    「可以跟紅麴一起吃嗎？」只有 object（紅麴），缺少 subject，才需要
    照片／前文提供 anchor。「葉黃素有什麼作用？」同理已經點名具體成分，
    不需要 pending。
    """
    if category not in {"usage", "warnings", "ingredients", "ingredients_full", "interaction", "effect"}:
        return False
    if category == "interaction":
        return _interaction_clause_lacks_subject(clause_text)
    return not _clause_names_specific_entity(category, clause_text, matched_intent)


def _build_query_first_pending_candidates(
    user_text: str, whole_text_intent: str | None = None
) -> list[dict]:
    """Task 9：判斷這則純文字是不是「先問問題、之後才會傳照片」的情境，
    是的話回傳可以直接 transfer 進未來 bundle 的 question item 清單；不是
    的話回傳空清單，呼叫端維持既有 standalone text 處理完全不變。

    只有當這則訊息裡「每一個」有意義的 clause 都同時符合 (a) 屬於
    usage／warnings／ingredients／interaction／effect 這類需要產品 context
    才能安全回答的類別，且 (b) 這句話本身明顯缺少足夠的具體產品身分／
    anchor（見 _question_lacks_product_anchor()）時，才整批視為 Query-First
    Pending——只要有任何一句話已經自足、可以直接回答（例如「魚油可以跟
    紅麴一起吃嗎？」「葉黃素有什麼作用？」「威望身寶寧有健康食品許可
    嗎？」），就不得整批延後，必須維持既有 standalone 流程立即回答
    （Task 16：不要破壞 standalone text）。

    whole_text_intent：呼叫端如果已經算好整段文字（未拆分）的
    classify_intent() 結果，這裡在「只有一個 clause」（沒有中途分隔符，
    絕大多數訊息都是這種情況）時直接重用，避免對同一段文字重複呼叫
    classify_intent()（曾經造成既有測試對呼叫次數的斷言失敗）。
    """
    clauses = split_user_questions(user_text)
    if not clauses:
        return []
    candidates: list[dict] = []
    for clause in clauses:
        if len(clauses) == 1 and whole_text_intent is not None:
            clause_intent = whole_text_intent
        else:
            clause_intent = classify_intent(clause)
        clause_category = _resolve_multi_question_category(clause, clause_intent)
        if clause_category == "general":
            # 不屬於任何已知查詢類別的片段（例如純招呼語）：忽略，不影響
            # 其餘 clause 的判斷，也不計入 pending 問題。
            continue
        if not _question_lacks_product_anchor(clause_category, clause, clause_intent):
            return []
        candidates.append(
            {
                "question_id": uuid.uuid4().hex,
                "text": clause,
                "intent": clause_intent,
                "source": "text",
                "created_at": time.time(),
                "entities": {},
            }
        )
    return candidates


# ---------------------------------------------------------------------------
# Professor Release Round B.3.2 Task A／B／C／D／E／F／G／H：Recent
# Analysis Context 的多問題支援。
#
# 真實 LINE 案例根因（Task A 唯讀稽核結論）：_handle_follow_up_question()
# 一開始就檢查 _ELLIPTICAL_PAIR_CONNECTORS（跟／和／與／搭／一起）——「一天
# 吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」這整串文字裡剛好
# 含有「跟」「一起」，所以在還沒機會判斷「這是不是多問題」之前，就先被
# elliptical interaction 分支整段吃掉，只抽出「紅麴」當作交互作用配對
# 對象、立即背景執行並 return True，其餘三題完全沒有機會被回答。
#
# 修法：在「確認要沿用 Recent Analysis Context」之後、任何單一 follow-up
# intent routing（含 elliptical pair connector 判斷）之前，新增多問題
# gate；完全重用 Round B.3 既有的 split_user_questions()／
# _resolve_multi_question_category()／resolve_multi_question_answers()／
# build_multi_question_summary_flex()，不建立第二套 multi-question
# engine，也不重新建立 Pending Multimodal Bundle（不重跑 OCR／Vision）。
# ---------------------------------------------------------------------------


def _clause_signals_new_topic_vs_context(
    category: str, clause_text: str, matched_intent: str | None, context: dict
) -> bool:
    """Round B.3.2 Task B：這句話對「目前這筆 Recent Analysis Context」而言
    是不是明確換了新主題——沿用 B.3.1 的教訓，刻意不呼叫 GPT 做「是不是
    同一個主題」的語意判斷（這類安全性判斷若依賴即時語意萃取，呼叫失敗或
    行為不穩定時容易誤判），改用 deterministic 的「這句話剝除通用問法後
    還有沒有具體名稱殘留，且這個殘留是不是已經在目前 context 的產品／
    品牌／成分裡」比對。

    interaction 類別只看連接詞之前的主詞部分——連接詞之後的配對對象
    （例如「紅麴」）本來就預期是一個 context 裡沒有的新詞彙，不能因此
    判定整句話換了主題（那正是「這個可以跟紅麴一起吃嗎」原本就該支援的
    正常用法）。
    """
    if category == "interaction":
        residual_subject = _interaction_clause_subject_text(clause_text)
    elif category in {"usage", "warnings", "ingredients", "ingredients_full", "effect"}:
        residual_subject = _clause_residual_subject_text(category, clause_text, matched_intent)
    else:
        return False
    if not residual_subject:
        return False
    context_terms = _dedupe_evidence_list(
        [
            context.get("product_name"),
            context.get("brand_name"),
            context.get("semantic_product_name"),
            context.get("semantic_brand_name"),
        ]
        + list(context.get("label_active_ingredients") or [])
        + list(context.get("label_ingredients") or [])
        + list(context.get("verified_ingredients") or [])
        + list(context.get("entity_ingredients") or [])
    )
    normalized_residual = residual_subject.lower()
    for term in context_terms:
        normalized_term = str(term).strip().lower()
        if normalized_term and (normalized_residual in normalized_term or normalized_term in normalized_residual):
            return False
    return True


def _build_multi_question_context_from_analysis_context(context: dict) -> tuple[dict, dict]:
    """Round B.3.2 Task C／E：最小 adapter——把既有 Analysis Context（產品
    已經分析完成後的暫存結果，見既有 _create_product_verification_analysis_context()
    儲存的欄位）轉成 Round B.3 resolve_multi_question_answers() 既有能讀的
    merged／pipeline_result schema。不重新建立 Pending Multimodal
    Bundle、不重新跑 OCR／Vision、不複製整份原始語意萃取結果，只讀取這筆
    context 已經算好的欄位。
    """
    product_name = context.get("product_name") or context.get("semantic_product_name")
    brand_name = context.get("brand_name") or context.get("semantic_brand_name")
    merged = {
        "merged_product_identity": product_name,
        "merged_brand_identity": brand_name,
        "ingredients": _dedupe_evidence_list(context.get("label_ingredients")),
        # Task H：只用既有 context 的 label_active_ingredients（產品標示上
        # 真正的成分），interaction 問題的配對對象（例如「紅麴」）絕對不會
        # 出現在這裡，沿用 B.3 既有的 contamination guard 同一原則。
        "active_or_key_ingredients": _dedupe_evidence_list(context.get("label_active_ingredients")),
        "usage": context.get("label_usage"),
        "usage_conflict": False,
        "usage_secondary_note": None,
        "net_content": context.get("label_net_content"),
        "warnings": _dedupe_evidence_list(context.get("label_warnings")),
        "allergens": _dedupe_evidence_list(context.get("label_allergen_info")),
        "product_candidates": [product_name] if product_name else [],
        "brand_candidates": [brand_name] if brand_name else [],
    }
    official_record_found = bool(context.get("official_record_found"))
    product_retrieval_stage = {
        "status": "found" if official_record_found else "not_found",
        "source": None,
        "product": (
            {
                "product_name": product_name,
                "brand_name": brand_name,
                "ingredients": _dedupe_evidence_list(context.get("verified_ingredients")),
            }
            if official_record_found
            else None
        ),
        "attempted_sources": [],
    }
    pipeline_result = {
        "pipeline": {"input_type": context.get("input_type") or "text"},
        "product_retrieval_stage": product_retrieval_stage,
    }
    return pipeline_result, merged


def _handle_recent_context_multi_question(
    user_id: str | None,
    user_text: str,
    reply_token: str | None,
    background_tasks: "BackgroundTasks",
    context: dict,
) -> bool:
    """Round B.3.2 Task B-G：Recent Analysis Context ＋多問題 gate。回傳
    True 代表已經處理完畢（呼叫端應該 continue）；回傳 False 代表這則
    訊息不符合多問題情境（少於 2 個可辨識問題，或任一句明確換了新主題），
    交回既有單一 follow-up／new-topic 判斷處理。
    """
    clauses = split_user_questions(user_text)
    if len(clauses) < 2:
        return False

    question_items: list[dict] = []
    for clause in clauses:
        clause_intent = classify_intent(clause)
        clause_category = _resolve_multi_question_category(clause, clause_intent)
        if clause_category == "general":
            continue
        if _clause_signals_new_topic_vs_context(clause_category, clause, clause_intent, context):
            # Task B：任何一句明確換了新主題（例如整段話其實在問另一個
            # 完全不同的成分），整批都不能當成目前 context 的 follow-up，
            # 交回既有流程。
            return False
        question_items.append(
            {
                "question_id": uuid.uuid4().hex,
                "text": clause,
                "intent": clause_intent,
                "source": "text",
                "created_at": time.time(),
                "entities": {},
            }
        )

    if len(question_items) < 2:
        # 拆完之後其實只剩 0～1 個可辨識問題（其餘是招呼語之類），不算
        # 多問題情境，交回既有單一 follow-up 判斷。
        return False
    if not reply_token:
        return True

    pipeline_result, merged = _build_multi_question_context_from_analysis_context(context)
    answers = resolve_multi_question_answers(pipeline_result, merged, question_items)

    # 與 B.3::_push_multi_question_summary() 同一原則：把正確 isolation
    # 過的 interaction 結果覆蓋回這筆既有 context，讓「查看交互作用原因」
    # 等既有延伸查詢看到與主卡一致的結果，也順手記錄這次的
    # question_items／question_answers 供「查看其他回答」分頁使用。
    analysis_id = context.get("analysis_id")
    if analysis_id:
        stored_context = analysis_context.get_analysis_context(analysis_id, user_id)
        if stored_context is not None:
            stored_context["question_items"] = [
                {"question_id": q["question_id"], "text": q["text"], "intent": q["intent"]}
                for q in question_items
            ]
            stored_context["question_answers"] = answers
            interaction_answer = next((a for a in answers if a.get("category") == "interaction"), None)
            if interaction_answer and interaction_answer.get("assessed_interactions"):
                stored_context["interaction_warnings"] = interaction_answer["assessed_interactions"]

    total_pages = max(1, (len(answers) + MULTI_QUESTION_PAGE_SIZE - 1) // MULTI_QUESTION_PAGE_SIZE)
    flex_content = build_multi_question_summary_flex(
        {
            "answers": answers[:MULTI_QUESTION_PAGE_SIZE],
            "total_count": len(answers),
            "current_page": 1,
            "total_pages": total_pages,
            "analysis_id": analysis_id,
        }
    )
    reply_flex(reply_token, "多問題整理", flex_content)
    return True


# ---------------------------------------------------------------------------
# Professor Release Round B.3.2 Task I／J：Explicit New Product Session。
#
# 真實 UX 邊界：使用者剛分析完 A 產品，Recent Analysis Context 還活著，
# 接著其實想查 B 產品；如果他先問「一天吃幾顆？」，系統無法知道他是在問
# A 還是準備問 B。不用 AI 猜，只支援明確、deterministic 的「換產品」
# command。
# ---------------------------------------------------------------------------

_EXPLICIT_NEW_PRODUCT_COMMANDS = {
    "我要查另一個",
    "我要查另一個產品",
    "換一個產品",
    "查新的",
    "查新產品",
    "新產品",
    "重新查產品",
}

EXPLICIT_NEW_PRODUCT_REPLY_TEXT = "好的，請傳新的產品照片、產品名稱或網址，我會重新幫您查證。"


def _normalize_command_text(text: str) -> str:
    if not isinstance(text, str):
        return ""
    return unicodedata.normalize("NFKC", text).strip()


def _is_explicit_new_product_request(text: str) -> bool:
    """Task I：只做 exact／normalized exact（NFKC＋前後空白）比對，不
    fuzzy、不子字串比對——「新產品有什麼功效」「這個產品是新的嗎」這類
    真正的問題必須完全不受影響，只有使用者輸入的整句話正規化後剛好等於
    已知 command 之一才觸發。
    """
    return _normalize_command_text(text) in _EXPLICIT_NEW_PRODUCT_COMMANDS


def _handle_explicit_new_product_request(user_id: str | None, reply_token: str | None) -> None:
    """Task 13：只清除「這個 owner 目前指向哪一筆分析結果」的指標與
    Query-First Pending 問題，不刪除 Analysis Context store 裡的資料本體
    （其他既有 postback 若還留著舊 analysis_id 引用，仍可能在 TTL 內查到，
    這是既有機制本來就允許的行為，這裡不需要、也不應該主動銷毀），不動
    Supabase、不動個人化安全設定檔。
    """
    _clear_recent_analysis(user_id)
    _clear_pending_contextual_questions(user_id)
    if reply_token:
        reply_text(reply_token, EXPLICIT_NEW_PRODUCT_REPLY_TEXT)


# Task 20-27：只做非常有限的關鍵字比對分類，不建立通用聊天 NLP engine、也
# 不靠 GPT 猜「這是不是在問上一個產品」——follow-up 類型分類本身完全
# deterministic；只有「interaction」follow-up 需要額外抽取問題裡提到的
# 新成分名稱（例如「紅麴」）時，才重用既有的
# _extract_question_semantic_entities()（與 Pending Bundle 問題語意萃取
# 共用同一個函式，不是新增的猜測邏輯，語意萃取本身的職責一直都只是「抽取
# 這句話提到的實體」，不是「判斷這兩張照片是不是同一產品」）。
_FOLLOWUP_FULL_INGREDIENTS_KEYWORDS = ["全部成分", "完整成分", "所有成分", "完整標示", "全部的成分"]
_FOLLOWUP_INGREDIENTS_KEYWORDS = [
    "有哪些成分", "成分有哪些", "什麼成分", "有什麼成分", "成分是什麼", "主要成分",
    "成分作用", "有什麼作用", "作用是什麼",
]
_FOLLOWUP_USAGE_KEYWORDS = [
    "怎麼吃", "怎麼使用", "如何使用", "怎麼服用", "怎麼喝", "用法", "用量",
    "吃幾顆", "服用方式", "食用方式", "怎麼保存", "如何保存", "保存方式", "劑量",
]
_FOLLOWUP_WARNINGS_KEYWORDS = [
    "注意事項", "要注意", "禁忌", "副作用", "過敏", "警語", "要小心", "不適合", "需要注意",
]
_FOLLOWUP_SOURCES_KEYWORDS = ["資料來源", "來源呢", "哪裡來的", "根據什麼", "怎麼知道", "有根據嗎", "查看來源"]
# Final Release Stabilization Section 6：「你剛剛說什麼？」「這是什麼？」
# 這類 cached follow-up 之前完全沒有對應的 follow_up_kind，會 fall through
# 到一般 pipeline 整段重新分析。這裡新增兩種輕量、直接從既有 context
# 回答的類型，不需要重新查詢任何資料庫。
_FOLLOWUP_RECAP_KEYWORDS = [
    "你剛剛說", "你剛才說", "剛剛說什麼", "剛才說什麼", "你說了什麼", "再說一次", "重複一次", "你剛說",
]
_FOLLOWUP_IDENTITY_KEYWORDS = ["這是什麼", "這個是什麼", "這是什麼產品", "這是什麼東西"]

# Round B.2.5 Task 2-6：Elliptical Interaction Follow-up——搭配詢問連接詞
# 本身就是「詢問兩項東西搭配」的強訊號，即使句子完全省略主詞／代名詞
# （例如「跟紅麴一起呢？」，中文口語很常見同時省略主詞和動詞），只要同時
# 符合 Recent Analysis Context 存在、沒有 active bundle、沒有 pending
# clarification（呼叫端 main.py 文字流程已經確保這三項），且既有語意萃取
# 能從句子裡找到至少一個「新的搭配項目」，就視為
# elliptical_interaction_followup——不強制要求句子裡另外出現「這個」這類
# 代名詞（那是給 usage／warnings／ingredients／sources 這類「可能是全新
# 主題」的句型判斷用，見 _is_follow_up_new_topic()；pairing connector 存在
# 時，句子在文法上就已經不可能是單獨、獨立的新主題，不需要再靠代名詞
# 佐證）。
_ELLIPTICAL_PAIR_CONNECTORS = ["跟", "和", "與", "搭", "一起"]

# Round B.2.8 Task A：General Supplement Need Answer-first——真實 LINE 發現
# 「我平常有吃魚，還需要另外吃魚油嗎？」這類問題，因為沒有命中
# intent_classifier.py 任何關鍵字（沒有具體品牌／產品名稱，也沒有
# 「保健食品／保健品」這類泛用詞），會落到 general intent，套用完整的
# generate_demo_report()／build_risk_report_flex() 風險報告卡，答非所問
# 又過長。這裡刻意不修改 classify_intent()、不新增 intent taxonomy——只是
# 一個非常窄的 presentation-routing 前置判斷：句子裡同時出現「已經／平常
# 有在攝取某種食物」的線索，與「是否還需要額外補充」的疑問，才視為這類
# 問題。兩個 pattern 都是通用詞彙組合，不是針對任何單一句子 hardcode。
_ALREADY_CONSUMING_DIET_PATTERN = re.compile(r"(?:已經|已经|平常|原本|本來|一直).{0,10}(?:有吃|有在吃|吃)")
_SUPPLEMENT_NECESSITY_QUESTION_PATTERN = re.compile(r"(?:還需要|還要|需不需要|要不要|有需要|需要)")


def _is_general_supplement_need_question(text: str) -> bool:
    """回傳 True 只代表「這句話同時符合兩個通用語意線索」，呼叫端還要另外
    確認沒有具體產品身分（見 _build_outgoing_message() 呼叫端），避免
    誤攔截「這個保健食品需要另外補充維生素嗎」這類其實有具體產品的問題。
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    return bool(
        _ALREADY_CONSUMING_DIET_PATTERN.search(stripped)
        and _SUPPLEMENT_NECESSITY_QUESTION_PATTERN.search(stripped)
    )


# Professor Release Round B.2.9 Task A：真實 LINE E2E 發現「我平常有在吃
# 魚，還需要另外吃魚油嗎？」這句話，語意萃取有時會把「魚油」放進
# entities.products（而不是 entities.ingredients），導致
# _has_reasonable_product_identity() 誤判成「已辨識到具體產品身分」而跳過
# 上方的一般保健諮詢攔截，最終讓 Product Retrieval 用「魚油」查到多筆不相關
# 候選、選第一筆當作 retrieved_product（例如「威望高濃度魚油」），答非所問
# 又像是替使用者做了它從未問過的品牌推薦。這裡與
# research_pipeline/src/product_retrieval_bridge.py 的同名常數保持同步
# （純粹是泛用成分／類別詞彙清單，不是任何特定品牌，也不是醫療知識庫）。
_GENERIC_INGREDIENT_OR_CATEGORY_TERMS = {
    "魚油", "深海魚油", "omega-3", "omega3", "omega 3",
    "葉黃素", "紅麴", "紅曲",
    "維生素d", "維他命d", "維生素c", "維他命c", "維生素b", "維他命b",
    "dha", "epa", "益生菌", "膠原蛋白", "葡萄糖胺",
}

# Release Acceptance Fix RA-2 Section 17：Interaction Gate 用的搭配連接詞
# ——刻意跟既有 R1 「複合產品名稱」判斷分開，不影響「鈣+鎂」「B群+鐵」
# 這類本身就是產品名稱一部分的情況（見下方 _looks_like_interaction_pair_text()
# 的排除規則）。
_INTERACTION_PAIR_CONNECTOR_PATTERN = re.compile(r"跟|和|與|搭配|\+")
# 常見保健食品劑型結尾——真正的複合產品名稱通常以劑型字收尾（例如
# 「維生素B群+維生素C錠」），交互作用問句一般不會，用這個當保守排除
# 信號，避免誤傷複合產品名稱。
_DOSAGE_FORM_NAME_SUFFIX_PATTERN = re.compile(
    r"(?:錠|膠囊|軟膠囊|顆粒|粉末|粉包|滴劑|口服液|茶包|飲)$"
)


def _looks_like_interaction_pair_text(text: str, label_info: dict) -> bool:
    """RA-2 Section 17：純文字裡若含搭配連接詞，且能在文字中找到至少兩個
    互相獨立的已知泛用成分／保健品詞彙（不要求語意萃取正確拆解，直接對
    原始文字做包含比對），視為交互作用配對文字，應優先走 interaction_query
    路由，不要被誤判成單一複合產品名稱去查資料庫（真實案例：「大研生醫
    魚油跟紅麴」被 GPT 拆成 brand=大研生醫／product=魚油、紅麴，導致系統
    誤查一個不存在的「魚油、紅麴」產品）。

    保守排除規則：
    - 已經有明確、單一產品識別（label_information.product_name）時不拆，
      尊重既有 Product Retrieval，不重複判斷。
    - 文字以常見劑型字收尾時視為複合產品名稱本身的一部分（例如「維生素
      B群+維生素C錠」），不是交互作用問句，不觸發。
    """
    if not text or not _INTERACTION_PAIR_CONNECTOR_PATTERN.search(text):
        return False
    if label_info.get("product_name"):
        return False
    stripped = text.strip()
    if _DOSAGE_FORM_NAME_SUFFIX_PATTERN.search(stripped):
        return False
    normalized = unicodedata.normalize("NFKC", stripped).lower()
    matched_terms = {term for term in _GENERIC_INGREDIENT_OR_CATEGORY_TERMS if term in normalized}
    return len(matched_terms) >= 2


def _has_only_generic_ingredient_product_signal(label_info: dict, entities: dict) -> bool:
    """entities.products／label_info 是否「只」含有泛用成分／類別詞彙（沒有
    品牌陪同、也沒有 label_information 明確辨識出的產品名稱）。

    不修改 _has_reasonable_product_identity() 本身（該函式同時供
    _is_multimodal_analysis_insufficient()／_build_image_ordinary_food_notice()
    使用，改動範圍過大），只在一般保健諮詢攔截這個特定判斷點，額外排除
    「entities.products 全部都是泛用成分／類別詞彙」的情況——這種情況下
    _has_reasonable_product_identity() 雖然回傳 True，但實際上並沒有辨識到
    任何具體商品，不該因此放棄攔截、讓問題掉進完整風險報告。
    """
    if label_info.get("brand_name") or label_info.get("product_name"):
        return False
    brands = entities.get("brands")
    if isinstance(brands, list) and any(isinstance(v, str) and v.strip() for v in brands):
        return False
    products = entities.get("products")
    if not isinstance(products, list):
        return False
    reasonable_products = [v.strip() for v in products if isinstance(v, str) and v.strip()]
    if not reasonable_products:
        return False
    return all(
        v.lower() in _GENERIC_INGREDIENT_OR_CATEGORY_TERMS for v in reasonable_products
    )


# Task 20：判斷「明確新主題」用的上下文參照詞——句子裡出現這些詞時，代表
# 問題是承接剛才的分析結果，不是在問一個全新、獨立命名的產品／成分。與
# 既有 _DEICTIC_PRODUCT_TERMS（Round B.2 專用於 Product Retrieval 查詢
# 字串本身的指示代名詞過濾，語意相近但用途不同）刻意分開一份常數，避免
# 兩處互相牽動。
_FOLLOWUP_CONTEXT_REFERENCE_TERMS = {
    "這個", "這些", "這款", "它", "該產品", "這項產品", "這款產品", "這個產品",
    "那個", "剛剛", "剛才", "這是",
}


def _classify_follow_up_question(user_text: str) -> str | None:
    """回傳 "usage"／"warnings"／"ingredients_full"／"ingredients"／
    "interaction"，或 None（不是任何已知的 follow-up 類型）。只做關鍵字
    命中判斷，不代表最終一定會被當成 follow-up 處理——呼叫端還要另外
    確認不是「明確新主題」（見 _is_follow_up_new_topic()）。

    Round B.2.5：interaction 的偵測改成獨立的 elliptical pair connector
    前置判斷（見 _handle_follow_up_question() 開頭），這裡不再處理——原本
    「classify_intent()==interaction_query」與「句子裡有跟／和」兩條規則
    合併進那個更完整的判斷（同時涵蓋完全省略主詞的省略句，例如「跟紅麴
    一起呢？」），避免兩處邏輯分裂、互相打架。
    """
    stripped = (user_text or "").strip()
    if not stripped:
        return None
    if any(keyword in stripped for keyword in _FOLLOWUP_FULL_INGREDIENTS_KEYWORDS):
        return "ingredients_full"
    if any(keyword in stripped for keyword in _FOLLOWUP_USAGE_KEYWORDS):
        return "usage"
    if any(keyword in stripped for keyword in _FOLLOWUP_WARNINGS_KEYWORDS):
        return "warnings"
    if any(keyword in stripped for keyword in _FOLLOWUP_SOURCES_KEYWORDS):
        return "sources"
    if any(keyword in stripped for keyword in _FOLLOWUP_INGREDIENTS_KEYWORDS):
        return "ingredients"
    if any(keyword in stripped for keyword in _FOLLOWUP_RECAP_KEYWORDS):
        return "recap"
    if any(keyword in stripped for keyword in _FOLLOWUP_IDENTITY_KEYWORDS):
        return "identity"
    return None


def _is_follow_up_new_topic(user_text: str) -> bool:
    """Task 20：明確新主題判斷——句子包含明確的上下文參照詞時，一定是
    承接上一個主題（例如「這些成分有什麼作用？」）；否則才用既有語意
    萃取確認問題裡有沒有另外命名一個獨立的新產品／成分（例如「葉黃素有
    什麼作用？」），有的話代表使用者已經換了主題，不應該被當成上一個
    產品的 follow-up、也不得把上一個產品的 context 悄悄帶進這次回答。
    """
    stripped = (user_text or "").strip()
    if any(term in stripped for term in _FOLLOWUP_CONTEXT_REFERENCE_TERMS):
        return False
    entities = _extract_question_semantic_entities(stripped)
    return bool(entities.get("products") or entities.get("ingredients"))


def _handle_follow_up_usage(reply_token: str, context: dict) -> None:
    """Task 23：只使用 context 裡既有的 label_usage，不自行推算劑量。

    Release Acceptance Fix RA-1 Task F／Section 16-17：「一日請勿超過4顆」
    是攝取上限（maximum_limit），不是建議每天吃4顆——這種情況下不能只把
    原文複述一次就結束，必須明確澄清「這是上限，不是建議量」，避免使用者
    把上限誤解成每日建議攝取量。

    Final Release Stabilization Section 16：「每一份量4顆」是營養標示的
    一份定義（serving_size），也不是建議每天吃多少——如果同時有 serving
    size 與 maximum limit、但完全沒有獨立的建議攝取量子句，必須用複合
    說明同時澄清兩者都不是「建議每天吃4顆」，不能只挑其中一個講。
    """
    usage = context.get("label_usage")
    serving_size_text = context.get("usage_serving_size_text")
    maximum_limit_text = context.get("usage_maximum_limit_text")
    has_recommended_dosage = context.get("usage_has_recommended_dosage")

    if serving_size_text and maximum_limit_text and not has_recommended_dosage:
        text = (
            f"包裝營養標示以「{serving_size_text}」為一份，"
            f"並寫明「{maximum_limit_text}」。\n\n"
            "目前沒有在辨識到的標示中看到『建議每日吃多少』的明確文字，"
            "因此我不會把每份量直接當成建議量。"
        )
    elif maximum_limit_text and has_recommended_dosage and usage:
        # RA-2 Completion Pass Section 15／CASE A：同時有建議每日量與攝取
        # 上限時，兩者要分開說清楚，不能只把合併後的整段原文丟出去，讓
        # 使用者自己判斷哪句是建議、哪句是上限。
        text = (
            f"包裝標示：{usage}\n\n"
            f"其中「{maximum_limit_text}」是攝取上限，不是建議每天要吃到這個量；"
            "實際建議量請以包裝標示的每日建議部分為準。"
        )
    elif usage:
        if is_usage_text_maximum_limit_only(usage):
            text = (
                f"目前包裝只辨識到：「{usage}」。\n\n"
                "這是攝取上限，不是建議每天吃到這個數量。\n"
                "目前沒有辨識到明確的每日建議攝取量。"
            )
        else:
            text = f"包裝標示：{usage}\n\n請以實際產品包裝標示為準。"
    else:
        text = "我剛才沒有辨識到清楚的食用方式，可以補拍用法／食用方式標示。"
    reply_text(reply_token, text)


def _handle_follow_up_warnings(reply_token: str, context: dict) -> None:
    """Task 24：只使用 label_warnings／allergen_info／interaction_warnings，
    不得 LLM 自行補醫療建議。"""
    items = _dedupe_evidence_list(
        list(context.get("label_warnings") or []) + list(context.get("label_allergen_info") or [])
    )
    for warning in (context.get("interaction_warnings") or [])[:3]:
        if not isinstance(warning, dict):
            continue
        subject = warning.get("subject")
        obj = warning.get("object")
        if subject and obj:
            items.append(f"{subject}與{obj}可能有交互作用，建議留意")
    items = items[:3]
    if items:
        text = "根據先前辨識到的資訊，需要留意：\n" + "\n".join(f"• {item}" for item in items)
    else:
        text = "先前的分析沒有辨識到明確的警語或過敏原標示，建議仍以實際包裝標示為準。"
    reply_text(reply_token, text)


def _handle_follow_up_recap(reply_token: str, context: dict) -> None:
    """Final Release Stabilization Section 6：「你剛剛說什麼？」——直接
    重述上一次分析的結論重點，完全沿用 context 既有欄位，不重新查詢。
    """
    product_name = context.get("product_name") or "剛才詢問的項目"
    parts = [f"剛才是關於「{product_name}」的查詢。"]
    ingredients = list(context.get("label_active_ingredients") or context.get("verified_ingredients") or [])[:5]
    if ingredients:
        parts.append("主要成分：" + "、".join(ingredients))
    interaction_warnings = context.get("interaction_warnings") or []
    if interaction_warnings:
        top = interaction_warnings[0]
        parts.append(f"需要留意：「{top.get('subject', '')}」與「{top.get('object', '')}」的搭配。")
    reply_text(reply_token, "\n".join(parts))


def _handle_follow_up_identity(reply_token: str, context: dict) -> None:
    """Final Release Stabilization Section 6：「這是什麼？」——回答上一次
    分析辨識到的產品／品牌名稱，完全沿用 context 既有欄位，不重新查詢。
    """
    product_name = context.get("product_name")
    brand_name = context.get("brand_name")
    if product_name and brand_name:
        text = f"這是「{product_name}」（品牌：{brand_name}）。"
    elif product_name:
        text = f"這是「{product_name}」。"
    else:
        text = "先前沒有辨識到明確的產品名稱，可以補拍產品正面照片或提供產品名稱。"
    reply_text(reply_token, text)


# Release Acceptance Fix RA-1 Section 8：使用者主動問「有哪些成分？」
# 而完全沒有任何成分證據（連官方部分提及都沒有）時，措辭必須是「我目前
# 不能可靠列出或推測成分，你可以直接拍照給我辨識」，不是「需要您補充
# 成分資料」——那句話像是在要求使用者自己知道答案，而使用者正是因為不
# 知道才使用系統查詢。
INGREDIENT_EVIDENCE_UNAVAILABLE_FOLLOW_UP_TEXT = (
    "目前官方產品紀錄沒有提供可用的完整成分明細，所以我不能可靠列出或推測成分。"
    "如果你手邊有包裝，只要拍成分表給我，不需要自己把成分打出來，我可以直接辨識。"
)


def _handle_follow_up_ingredients(reply_token: str, context: dict, *, full: bool) -> None:
    """Task 25：「有哪些成分？」用 analysis ingredients（≤5，Task 22）；
    「全部成分呢？」改用 full-label ingredients。

    Release Acceptance Fix RA-1 Section 6-8：完全沒有結構化成分清單時，
    先看官方警語／宣稱是否有明確提及的部分成分（official_ingredient_mentions，
    見 resolve_ingredient_evidence_status()），有的話誠實標示「完整成分表
    未取得」但仍提供這個部分證據；完全沒有任何證據才用
    INGREDIENT_EVIDENCE_UNAVAILABLE_FOLLOW_UP_TEXT。
    """
    if full:
        items = context.get("label_ingredients") or []
        if items:
            shown = items[:15]
            text = "完整成分標示：" + "、".join(shown)
            if len(items) > len(shown):
                text += f"\n（共 {len(items)} 項，如需完整清單可按先前卡片上的「查看完整標示」。）"
        else:
            text = "先前沒有辨識到完整的成分標示，可以補拍成分表照片。"
    else:
        items = list(context.get("label_active_ingredients") or context.get("verified_ingredients") or [])[:5]
        if items:
            text = "主要成分：" + "、".join(items) + "\n如需完整標示可按先前卡片上的「查看完整標示」。"
        else:
            official_mentions = list(context.get("official_ingredient_mentions") or [])[:5]
            if official_mentions:
                text = (
                    "目前官方紀錄沒有提供完整成分表，"
                    f"但官方警語／宣稱明確提到本品含「{'、'.join(official_mentions)}」。"
                )
            else:
                text = INGREDIENT_EVIDENCE_UNAVAILABLE_FOLLOW_UP_TEXT
    reply_text(reply_token, text)


def _handle_follow_up_sources(reply_token: str, context: dict) -> None:
    """Task 27：完全沿用既有 _build_evidence_source_sections()，不重新跑
    整個 product pipeline。"""
    sections = _build_evidence_source_sections(context)
    if sections:
        reply_text(reply_token, "\n\n".join(sections))
    else:
        reply_text(reply_token, NO_VERIFIED_PRODUCT_SOURCE_MESSAGE)


# Release Acceptance Fix RA-1 Section 19-20：Interaction Query Alias
# Contract——DHA／EPA 不得自動等同魚油，只有包裝／成分標示明確出現「魚油」
# 「fish oil」等字樣時，才把「魚油」額外加進交互作用查詢用的 subjects
# （只影響查詢用詞，不得寫回 label_active_ingredients／成分顯示）。純
# 關鍵字判斷，不 hardcode 任何特定產品／品牌。
_FISH_OIL_EXPLICIT_TERMS = ["魚油", "fish oil", "fish omega-3", "concentrated fish omega-3"]
_DHA_EPA_TOKEN_PATTERN = re.compile(r"\bdha\b|\bepa\b", re.IGNORECASE)


def _derive_interaction_query_subjects(
    product_ingredients: list, full_label_ingredients: list, user_text: str | None = None
) -> list:
    """Section 19, 22：交互作用查詢用的 subjects——只有在成分證據（本次
    分析成分、完整標示，或 Section 22 使用者本次追問明確自己說出「魚油」
    「fish oil」）出現魚油相關字樣時，才額外加入「魚油」這個查詢別名；
    DHA／EPA 本身仍照原樣保留在 subjects 裡，不被取代、不被移除。

    user_text 只影響這次交互作用查詢的 retrieval-only subjects，絕對不會
    被寫回 label_active_ingredients／package ingredient 顯示欄位（呼叫端
    本身也沒有這樣的寫入路徑）——使用者自己說的話不能反過來變成「官方／
    包裝證據」。
    """
    combined_text = "、".join(
        [str(v) for v in (product_ingredients or [])]
        + [str(v) for v in (full_label_ingredients or [])]
        + [str(user_text or "")]
    ).lower()
    subjects = list(product_ingredients or [])
    if any(term.lower() in combined_text for term in _FISH_OIL_EXPLICIT_TERMS) and "魚油" not in subjects:
        subjects.append("魚油")
    return subjects


def _is_dha_epa_only_without_fish_oil_evidence(
    product_ingredients: list, full_label_ingredients: list, user_text: str | None = None
) -> bool:
    """Section 20-21：查詢成分裡有 DHA／EPA，但完全沒有「魚油」「fish
    oil」這類明確字樣（包含 Section 22 使用者本次追問自己說出的字樣）時，
    回傳 True——供呼叫端在查無交互作用紀錄時，附上誠實的 evidence
    boundary 說明，而不是只回「沒有找到資料」。
    """
    combined_text = "、".join(
        [str(v) for v in (product_ingredients or [])]
        + [str(v) for v in (full_label_ingredients or [])]
        + [str(user_text or "")]
    ).lower()
    has_dha_epa = bool(_DHA_EPA_TOKEN_PATTERN.search(combined_text))
    has_fish_oil_wording = any(term.lower() in combined_text for term in _FISH_OIL_EXPLICIT_TERMS)
    return has_dha_epa and not has_fish_oil_wording


DHA_EPA_INTERACTION_EVIDENCE_BOUNDARY_NOTE = (
    "目前包裝辨識到 DHA/EPA，但交互作用知識中的相關紀錄若是以「魚油」收錄，"
    "在包裝沒有明確指出魚油／fish oil 原料來源時，系統不會直接把 DHA/EPA 等同魚油，"
    "因此目前無法直接確認這個搭配。這不代表一定沒有風險。"
)

# Release Acceptance Fix RA-2 Section 2：Explicit Interaction Query 必須
# 隔離 Previous Product Context。真實 log 顯示：使用者前一個分析產品是
# WAKAMOTO 之類的其他產品，接著獨立輸入「魚油和紅麴可以吃嗎」時，
# elliptical pair connector 判斷（「跟／和／與／搭／一起」）本身太寬鬆，
# 沒有分辨「這句話本身已經完整表達搭配」跟「這句話省略了一半、需要用
# 上一個產品當錨點」，導致上一個產品完全不相關的成分被無條件 union 進
# 查詢 subjects。
SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE = "explicit_current_message"
SCOPE_SOURCE_RECENT_CONTEXT_COMPLETION = "recent_context_completion"
SCOPE_SOURCE_INSUFFICIENT = "insufficient"


def resolve_interaction_scope(new_terms: list, context: dict) -> dict:
    """判斷這次交互作用查詢的 scope 來源。

    new_terms 是「這句話本身」語意萃取出的 ingredients/products（不含
    recent context）。只要這句話本身就已經有 >=2 個可獨立
    canonicalize 的搭配標的（例如「魚油和紅麴」「紅麴跟魚油」），代表
    使用者這句話本身已經完整表達了要問的搭配——這種情況下絕對不能再把
    上一個產品（可能完全不相關）的成分 union 進查詢 scope，回傳
    scope_source=explicit_current_message，subjects 就是這句話本身的
    標的，objects 留空（交由既有 interaction_checker.py 的 cross-subject
    fallback——subjects>=2 項、objects 為空時互相配對比對——自然把兩者
    配對起來，不需要另外猜哪個是 subject／哪個是 object，也不修改
    interaction_checker.py 本身）。

    只有這句話本身只有 1 個標的時（例如「那跟紅麴呢？」只有「紅麴」），
    才是真正的 elliptical follow-up，允許用 recent context 的產品成分
    補上缺少的另一半（scope_source=recent_context_completion，維持既有
    行為）。
    """
    deduped_new_terms = _dedupe_evidence_list(new_terms)
    if len(deduped_new_terms) >= 2:
        return {
            "scope_source": SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE,
            "subjects": deduped_new_terms,
            "objects": [],
        }

    anchor_ingredients = _dedupe_evidence_list(
        context.get("label_active_ingredients")
        or context.get("verified_ingredients")
        or context.get("ingredient_evidence")
        or []
    )
    if deduped_new_terms and anchor_ingredients:
        return {
            "scope_source": SCOPE_SOURCE_RECENT_CONTEXT_COMPLETION,
            "subjects": anchor_ingredients,
            "objects": deduped_new_terms,
        }
    return {"scope_source": SCOPE_SOURCE_INSUFFICIENT, "subjects": deduped_new_terms, "objects": []}


def _run_follow_up_interaction_and_push(
    user_id: str, context: dict, new_terms: list[str], user_text: str, is_contextual_pair_query: bool = False
) -> None:
    """Task 26／Round B.2.5 Task 5-7：背景工作——重用最近產品的「成分證據」
    （不是 display product_name 本身，見下方）＋這次追問裡新萃取到的成分／
    產品（例如「紅麴」），組成 combined_semantic_result 交給既有
    run_knowledge_retrieval()／interaction_checker.py 判斷，不修改
    interaction_checker.py、不重新設計交互作用引擎。

    Round B.2.5 Task 7：product_ingredients 只從 context 既有的
    label_active_ingredients／verified_ingredients／ingredient_evidence
    取（例如 Omega-3／挪威高濃度魚油／rTG魚油／魚油），不是直接把
    「配方時代85%高濃度頂級魚油」這個 display 名稱當成分——沿用既有
    alias／interaction retrieval 機制自己找出 canonical 魚油，這裡不新增
    任何「品牌＝成分」的 hardcode。

    new_terms 放進 entities.supplements（既有 schema 欄位，
    query_builder.build_knowledge_query() 本來就會讀取當 objects），不是
    合併進 entities.ingredients（那是 subjects）——結構化地把「這是在問
    搭配對象」表達出來，不需要仰賴 raw_text 掃描才找得到 object。
    raw_content.text 仍然放使用者這句追問的原文（不自己合成句子，
    B.2 Task 11 的教訓：合成句子會引入 ENTITY_ALIASES 誤判的新錯誤）。
    """
    try:
        full_label_ingredients = list(context.get("label_ingredients") or [])
        scope = resolve_interaction_scope(new_terms, context)
        scope_source = scope["scope_source"]

        if scope_source == SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE:
            # Section 2：這句話本身已經完整表達搭配，label_information 不
            # 帶回任何上一個產品的成分（display／query 都不能被上一個
            # 完全不相關的產品污染）；subjects 就是這句話本身的標的，
            # objects 留空，交給既有 cross-subject fallback 配對。
            product_ingredients: list = []
            interaction_query_subjects = _derive_interaction_query_subjects(
                scope["subjects"], full_label_ingredients, user_text
            )
            supplements_objects: list = list(scope["objects"])
        else:
            # recent_context_completion／insufficient：維持既有行為
            # （anchor 產品成分當 subjects，這句話的標的當 objects）。
            product_ingredients = list(
                context.get("label_active_ingredients")
                or context.get("verified_ingredients")
                or context.get("ingredient_evidence")
                or []
            )
            # Release Acceptance Fix RA-1 Section 19：查詢用 subjects 可能
            # 額外帶有「魚油」別名（只在包裝明確有魚油字樣時），但 display
            # 用的 active_or_key_ingredients 一律維持原始
            # product_ingredients，不被污染。
            interaction_query_subjects = _derive_interaction_query_subjects(
                product_ingredients, full_label_ingredients, user_text
            )
            supplements_objects = list(scope["objects"] or new_terms)

        debug_scope_note = (
            f"[interaction_scope] source={scope_source} "
            f"subjects={interaction_query_subjects} objects={supplements_objects}"
        )
        print(debug_scope_note)

        combined_semantic_result = {
            "label_information": {
                "product_name": context.get("product_name") if scope_source != SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE else None,
                "brand_name": context.get("brand_name") if scope_source != SCOPE_SOURCE_EXPLICIT_CURRENT_MESSAGE else None,
                "active_or_key_ingredients": product_ingredients,
            },
            "entities": {
                "ingredients": interaction_query_subjects,
                "products": [],
                "brands": [],
                "supplements": supplements_objects,
            },
            "claims": [],
            "evidence_mentions": [],
            "raw_content": {"text": user_text or ""},
        }
        pipeline_result = {
            "pipeline": {"input_type": context.get("input_type") or "text"},
            "original_input": {},
            "tool_stage": {"tool_name": "followup_interaction", "tool_result": {}, "analysis_text": ""},
            "combined_semantic_result": combined_semantic_result,
            "product_retrieval_stage": {
                "status": "skipped", "source": None, "product": None, "attempted_sources": [],
            },
        }
        try:
            knowledge_result = run_knowledge_retrieval(semantic_input=combined_semantic_result, save_outputs=False)
            knowledge_result = _apply_contextual_pair_override(
                knowledge_result, new_terms, is_contextual_pair_query
            )
            # Release Acceptance Fix RA-1 Section 20：查無交互作用紀錄、且
            # 這次查詢成分只有 DHA/EPA、包裝沒有明確魚油字樣時，附上誠實的
            # evidence boundary 說明，讓 generate_interaction_report() 使用，
            # 不覆蓋任何真的查到的交互作用結果。
            no_interactions_found = not (
                knowledge_result.get("assessed_interactions") or knowledge_result.get("interaction_results")
            )
            if no_interactions_found and _is_dha_epa_only_without_fish_oil_evidence(
                product_ingredients, full_label_ingredients, user_text
            ):
                knowledge_result = dict(knowledge_result)
                knowledge_result["evidence_boundary_note"] = DHA_EPA_INTERACTION_EVIDENCE_BOUNDARY_NOTE
            pipeline_result["knowledge_retrieval_stage"] = {
                "enabled": True,
                "status": knowledge_result.get("knowledge_status", "unavailable"),
                "result": knowledge_result,
                "error": None,
            }
        except Exception as exc:
            print("追問交互作用查詢時發生錯誤：", type(exc).__name__)
            pipeline_result["knowledge_retrieval_stage"] = {
                "enabled": True, "status": "failed", "result": None,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }
        # Round B.2.5 Task 10B：這是接續既有 Recent Analysis Context 的
        # follow-up，不是一次獨立的新分析。_push_pipeline_report_with_intent()
        # 內部仍會依 B.2.4 既有規則替這次臨時的 interaction_query 建立一筆
        # 新的 analysis_context 並嘗試更新 recent pointer（這對「使用者
        # 直接問魚油跟紅麴會怎樣」這種獨立查詢是正確行為）——但這裡是
        # 追問，pointer 不應該因此從「產品」悄悄換成這次臨時的交互作用
        # 查詢，否則接下來「這個有哪些成分？」會找不到原本的產品成分。
        # 呼叫前後保留原本的 pointer，讓 recent context 繼續指回同一個
        # 產品。
        preserved_pointer = RECENT_ANALYSIS_BY_OWNER.get(user_id) if user_id else None
        _push_pipeline_report_with_intent(user_id, pipeline_result, "interaction_query")
        if user_id and preserved_pointer is not None:
            RECENT_ANALYSIS_BY_OWNER[user_id] = preserved_pointer
    except Exception as exc:
        print("追問交互作用時發生錯誤：", exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


def _apply_contextual_pair_override(
    knowledge_result: dict, new_terms: list[str], is_contextual_pair_query: bool
) -> dict:
    """Round B.2.5 Task 5／6：Structured Pair Override。

    只在 is_contextual_pair_query=True（呼叫端已經結構化判斷出這是一句
    elliptical interaction follow-up，見 _handle_follow_up_question()）時
    才可能生效；如果 run_knowledge_retrieval() 本身（透過既有
    interaction_context_classifier.py 對 raw_text 的語氣標記判斷）已經
    正確得出 pair_query／confirmed_co_use，這裡完全是 no-op——不覆蓋既有
    正確結果，避免「這個可以跟紅麴一起吃嗎？」這種完整問句的既有行為被
    改壞（Task 8）。

    只有 interaction_context_classifier.py 因為看不懂省略句（例如「那這個
    跟紅麴呢？」沒有「嗎／一起吃」這類標記）而保守判成 product_only／
    uncertain 時，才由這裡告訴下游 wrapper「這是一個詢問搭配的
    query」——不 fabricate 任何交互作用結果／severity／evidence／
    relation：assessed_interactions 直接沿用 potential_interactions（這批
    資料是 run_knowledge_retrieval() 剛剛用 subjects=recent product
    ingredients、objects=new_terms 做的真實查詢結果，severity 是既有
    interaction_checker.py 算好的，這裡只是決定要不要把它算進「已確認
    搭配」），完全不呼叫、不修改 interaction_checker.py／
    interaction_context_classifier.py 本身。查無資料時保持空清單，不覆蓋
    成任何看起來「安全」的結果（Task 9：No assessed interaction != safe）。
    """
    if not is_contextual_pair_query or not new_terms:
        return knowledge_result
    if knowledge_result.get("interaction_context_status") in ("pair_query", "confirmed_co_use"):
        return knowledge_result
    potential = knowledge_result.get("interaction_results") or knowledge_result.get("potential_interactions") or []
    if not potential:
        return knowledge_result
    overridden = dict(knowledge_result)
    overridden["interaction_context_status"] = "pair_query"
    overridden["interaction_risk_scope"] = "combination"
    overridden["requested_pair_items"] = list(new_terms)
    overridden["assessed_interactions"] = potential
    return overridden


# RA-2 Completion Pass Section 19：Correction／Workflow Control——沒有
# Pending Bundle 時（那條路徑見 Section 10 的 _is_multimodal_bundle_
# cancel_text()），使用者對「剛才那個產品」表達放棄／重來的意思，用
# deterministic 字串比對攔在一般 follow-up routing 之前，不建立新的
# intent taxonomy、不呼叫 GPT 判斷。
_WORKFLOW_CORRECTION_PHRASES = [
    "傳錯了", "我傳錯了", "不是這個", "不是這張", "搞錯了", "重新來", "重來", "取消", "算了",
]

WORKFLOW_CORRECTION_RESET_TEXT = "好的，剛才的產品先不沿用。你可以重新傳產品名稱、照片或問題。"


def _is_workflow_correction_text(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", (text or "").strip())
    if not normalized:
        return False
    return any(phrase in normalized for phrase in _WORKFLOW_CORRECTION_PHRASES)


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect B：Verification Disagreement／Recheck
# Follow-up。
#
# 真實案例：Recent Analysis Context 存在（剛分析完某個產品）時，使用者說
# 「但是他有出現在官方資料庫當中」——這句話是在對「剛才那次官方產品查詢
# 結果」表示不同意／要求重新核對，不是在描述產品功效的新宣稱。舊行為讓
# 這句話落到 classify_intent()（→ general）→ 語意萃取把它當成一句
# general_promotion claim → Risk Agent 給 medium risk →
# REPORT_BUILDERS["general"] 的完整風險報告卡，答非所問，也不該把使用者
# 的查證異議標成「有風險的產品宣稱」。
#
# 這裡不建立廣義的對話記憶系統，只用 deterministic 關鍵字組合（跟既有
# _is_workflow_correction_text()／_classify_contextual_domain_question() 同
# 一種寫法），且必須有 Recent Analysis Context 才會生效（見
# _handle_follow_up_question() 呼叫端），純新主題（沒有 recent context）
# 完全不受影響。
# ---------------------------------------------------------------------------

_VERIFICATION_DISAGREEMENT_PHRASES = [
    "官方資料庫", "官方資料", "官方網站", "官網", "tfda", "食藥署", "衛福部",
    "有登記", "有登錄", "有許可", "有核准", "查得到", "我有查到", "有查到",
]


def _is_verification_disagreement_text(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", (text or "").strip()).lower()
    if not normalized:
        return False
    return any(phrase in normalized for phrase in _VERIFICATION_DISAGREEMENT_PHRASES)


# Final Real-LINE Acceptance Defect 1：重新查證的結果一定要跟「先前那次
# 查詢的結果」比較過，才能決定要用「確認一致」「更正」還是「有落差」的
# 措辭——真實案例：雅芳康采紅麴膠囊先前已經正確找到官方紀錄（衛署健食規字
# 第000010號），使用者問「他有出現在官方資料上嗎？」，重新查證找到的是
# 同一筆紀錄，卻被舊版無條件套用「先前的查詢結果不準確，這裡幫你更正這個
# 結果」，這是錯的——先前的結果本來就是對的，不該說成「更正」。
VERIFICATION_RECHECK_CONFIRMED_SAME_TEMPLATE = (
    "有。剛才其實已經查到這筆官方紀錄，我重新確認後結果一致：{name}，{license_no}。"
)
VERIFICATION_RECHECK_CORRECTED_FOUND_TEMPLATE = (
    "剛才的查詢結果不完整，重新確認後有找到官方紀錄：{name}，{license_no}。"
)
VERIFICATION_RECHECK_DIFFERENT_RECORD_TEMPLATE = (
    "重新查證後，這次找到的官方紀錄跟剛才顯示的不是同一筆（剛才：{previous_name}，"
    "這次：{new_name}），還無法直接確定是哪一項，方便的話可以提供許可證字號，我再協助確認。"
)
VERIFICATION_RECHECK_INCONSISTENT_NOW_MISSING_TEMPLATE = (
    "這次重新查詢沒有找到「{name}」的官方紀錄，但剛才其實已經查到過，兩次結果不一致，"
    "我還不能給出明確結論，先保留剛才的查詢結果；如果需要，我可以再查一次。"
)
VERIFICATION_RECHECK_CONFIRMATION_REQUIRED_TEMPLATE = (
    "重新查證後，找到不只一筆可能符合「{name}」的官方紀錄，還無法確定是哪一項。"
    "方便的話可以提供許可證字號，我再協助確認。"
)
VERIFICATION_RECHECK_STILL_NOT_FOUND_TEMPLATE = (
    "我剛才查詢的資料庫目前還是沒有找到「{name}」對應的官方紀錄，跟你說的不太一致，"
    "這中間的落差我還沒辦法確認。方便的話，可以提供這項產品的許可證字號，"
    "或官方登記頁面的截圖／連結，我再重新核對一次。"
)


def _normalize_official_identity_text(value) -> str:
    """官方身分比對專用的正規化，跟 knowledge_retrieval_service.py 的
    _normalize_identity_text() 邏輯一致，但 main.py／knowledge_retrieval
    之間不互相 import 私有函式（既有慣例，見上方 _extract_query_ingredient_
    for_effect() 的相同說明），這裡獨立實作一份簡短版本。
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"[®™©·・、，,。.\-_/\\|()（）\[\]【】\"'　\s]+", "", text)
    return text.strip().lower()


def _is_same_canonical_official_record(previous: dict, new: dict) -> bool:
    """Defect 1：canonical equality 一律比對穩定的官方身分欄位（許可證字號
    優先，其次是官方登記名稱＋record_type），不得只比對使用者原始 OCR
    文字——OCR 噪音／使用者用詞差異不代表這是不同一筆官方紀錄，反過來，
    名稱剛好相似也不代表就是同一筆。
    """
    previous_license = _normalize_official_identity_text(previous.get("license_no"))
    new_license = _normalize_official_identity_text(new.get("license_no"))
    if previous_license and new_license:
        return previous_license == new_license

    previous_name = _normalize_official_identity_text(previous.get("product_name"))
    new_name = _normalize_official_identity_text(new.get("product_name"))
    if not previous_name or not new_name or previous_name != new_name:
        return False
    previous_record_type = previous.get("record_type")
    new_record_type = new.get("record_type")
    if previous_record_type and new_record_type and previous_record_type != new_record_type:
        return False
    return True


def _run_follow_up_verification_recheck_and_push(user_id: str | None, context: dict, user_text: str) -> None:
    """Defect B／Defect 1：使用者對剛才的 Product Verification 結果表示不
    同意時，重用 Recent Analysis Context 裡的產品身分，重新跑一次 Product
    Verification（嚴格查詢優先，查無資料才用既有 Universal Resolver 做
    保守的身分回復，見 knowledge_retrieval_service.
    resolve_product_identity_universal()），完全不呼叫語意宣稱萃取／Risk
    Agent／build_risk_report_flex()，也不會把使用者這句查證異議標成一則
    產品宣稱。

    Defect 1：回覆措辭必須先比較「先前查詢結果」與「這次重新查詢結果」，
    而不是只要這次 status=="found" 就一律說「先前不準確、幫你更正」——
    先前也是 found、且是同一筆官方紀錄時，正確措辭是「確認一致」，不是
    「更正」（見 _is_same_canonical_official_record() 與四種狀態的完整
    說明）。
    """
    if not user_id:
        return
    try:
        brand_name = context.get("brand_name") or context.get("semantic_brand_name") or None
        product_name = context.get("product_name") or context.get("semantic_product_name") or None
        display_name = product_name or brand_name or "這項產品"

        previous_found = bool(context.get("official_record_found"))
        previous_official = {
            "product_name": context.get("verified_official_product_name"),
            "license_no": context.get("verified_official_license_no"),
            "record_type": context.get("verified_official_record_type"),
        }
        previous_display_name = previous_official.get("product_name") or display_name

        result: dict | None = None
        try:
            result = run_product_retrieval(brand_name=brand_name, product_name=product_name)
        except Exception as exc:
            print("重新查證官方產品資料時發生錯誤：", type(exc).__name__)
            result = None

        if (not result or result.get("status") not in ("found", "confirmation_required")):
            candidates = [name for name in dict.fromkeys([product_name, brand_name]) if name]
            if candidates:
                try:
                    result = run_universal_product_identity_resolution(candidates=candidates, brand_hint=brand_name)
                except Exception as exc:
                    print("重新查證官方產品資料（Universal Resolver）時發生錯誤：", type(exc).__name__)

        status = (result or {}).get("status")
        if status == "found":
            new_official = (result or {}).get("product") or {}
            official_name = new_official.get("product_name") or new_official.get("name_zh") or display_name
            license_no = new_official.get("license_no") or "沒有登記字號資訊"
            if previous_found and _is_same_canonical_official_record(previous_official, new_official):
                # 狀態 A：先前找到、這次也找到，同一筆官方紀錄——確認一致，
                # 不是更正。
                push_text(
                    user_id,
                    VERIFICATION_RECHECK_CONFIRMED_SAME_TEMPLATE.format(name=official_name, license_no=license_no),
                )
            elif previous_found:
                # 狀態 C：先前找到紀錄 A、這次找到紀錄 B——不同一筆，不可以
                # 自動判定為更正，回覆歧異／待確認訊息。
                push_text(
                    user_id,
                    VERIFICATION_RECHECK_DIFFERENT_RECORD_TEMPLATE.format(
                        previous_name=previous_display_name, new_name=official_name
                    ),
                )
            else:
                # 狀態 B：先前沒找到、這次找到——允許更正措辭。
                push_text(
                    user_id,
                    VERIFICATION_RECHECK_CORRECTED_FOUND_TEMPLATE.format(name=official_name, license_no=license_no),
                )
        elif status == "confirmation_required":
            push_text(user_id, VERIFICATION_RECHECK_CONFIRMATION_REQUIRED_TEMPLATE.format(name=display_name))
        elif previous_found:
            # 狀態 D：先前找到、這次卻沒找到——不得覆蓋掉先前已經找到的
            # 結果，誠實說明兩次結果不一致，避免給出武斷結論。
            push_text(
                user_id,
                VERIFICATION_RECHECK_INCONSISTENT_NOW_MISSING_TEMPLATE.format(name=previous_display_name),
            )
        else:
            push_text(user_id, VERIFICATION_RECHECK_STILL_NOT_FOUND_TEMPLATE.format(name=display_name))
    except Exception as exc:
        print("處理查證異議追問時發生錯誤：", exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect 2：Recent Analysis Clarification Guard。
#
# 真實案例：Recent Analysis Context 存在時，使用者說「我不太懂」，舊行為
# 完全沒有辨識出這是「請求換句話說解釋剛才的結果」，一路 fall through 到
# 一般 pipeline，跑了一次不必要的語意萃取／Interaction Retrieval，最後給
# 「資訊不足，請補充照片」這種答非所問的結果——使用者根本沒有換產品，只是
# 看不懂剛才那句話。
#
# 這裡不查詢任何外部資料（不重新跑語意萃取／Product Retrieval／
# Interaction Retrieval／Risk Agent），純粹把 context 裡已經算好的結果換
# 句話說，因此可以同步立即回覆，不需要背景工作或等待訊息。
# ---------------------------------------------------------------------------

_RECENT_CONTEXT_CLARIFICATION_PHRASES = [
    "我不太懂", "看不懂", "什麼意思", "可以簡單一點嗎", "可以說簡單一點嗎",
    "所以呢", "這代表什麼",
]

RECENT_CONTEXT_CLARIFICATION_INSUFFICIENT_TEXT = (
    "目前手上的資料還不足以再進一步簡化說明。\n"
    "方便的話，可以提供更清楚的產品包裝照片，或直接說想知道的重點，我再幫你確認。"
)


def _is_recent_context_clarification_text(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", (text or "").strip())
    if not normalized:
        return False
    return any(phrase in normalized for phrase in _RECENT_CONTEXT_CLARIFICATION_PHRASES)


def _build_recent_context_clarification_text(context: dict) -> str:
    """依 Recent Analysis Context 已經存在的結果，換句話說給一個 2-4 行的
    簡短解釋，不重新查詢任何資料。優先順序：官方產品紀錄 → 交互作用結果
    →（都沒有，代表這次分析本身就沒有足夠證據）誠實說明資料不足，才允許
    請使用者補充照片（見 ticket 要求：只有真的資訊不足時才能請使用者重傳
    照片）。
    """
    context = context or {}
    display_name = (
        context.get("product_name")
        or context.get("semantic_product_name")
        or context.get("brand_name")
        or context.get("semantic_brand_name")
        or "這項產品"
    )

    if context.get("official_record_found"):
        official_name = context.get("verified_official_product_name") or display_name
        license_no = context.get("verified_official_license_no")
        license_line = (
            f"「{license_no}」就是{official_name}的健康食品許可字號。"
            if license_no
            else f"這代表{official_name}已經有查到官方登記紀錄。"
        )
        return (
            "簡單說：有查到官方紀錄。\n"
            f"{license_line}\n"
            "但有官方許可不代表一定適合每個人，仍需看成分與個人使用情況。"
        )

    interaction_warnings = context.get("interaction_warnings") or []
    if interaction_warnings:
        top = interaction_warnings[0]
        detail = str(top.get("symptoms") or top.get("description") or "").strip()
        detail_line = f"可能{detail}。" if detail else "兩者搭配時需要留意。"
        return (
            f"簡單說：「{top.get('subject', '')}」和「{top.get('object', '')}」一起使用時要小心，\n"
            f"{detail_line}\n"
            "如有疑慮，建議詢問醫師或藥師。"
        )

    return RECENT_CONTEXT_CLARIFICATION_INSUFFICIENT_TEXT


def _handle_follow_up_question(
    user_id: str | None,
    user_text: str,
    reply_token: str | None,
    background_tasks: "BackgroundTasks",
    context: dict,
) -> bool:
    """Task 20-27／Round B.2.5 Task 2-6：Follow-up 主要 dispatch。回傳 True
    代表這則訊息已經處理完畢（呼叫端應該 continue，不再往下走一般
    pipeline）；回傳 False 代表不是可辨識的 follow-up（可能是明確新主題，
    或完全無法辨識），呼叫端應該讓這則訊息繼續走原本的流程。

    Elliptical Interaction Follow-up（Section 2）優先判斷，跳過一般
    _is_follow_up_new_topic() 檢查——句子裡出現搭配連接詞（跟／和／與／
    搭／一起）本身在文法上就已經排除「這是一句獨立新主題」的可能性，即使
    完全省略主詞（「跟紅麴一起呢？」），也不需要另外出現「這個」這類
    代名詞佐證。
    """
    stripped = (user_text or "").strip()
    if not stripped:
        return False

    # RA-2 Completion Pass Section 19：Correction／Workflow Control——沒有
    # Pending Bundle（那條路徑在 _handle_multimodal_text_message() 已經
    # 處理過，見 Section 10），但有 Recent Analysis Context 時，「不是這個
    # ／搞錯了／重來／傳錯了／算了／取消」代表使用者要放棄剛才那個產品的
    # 追問脈絡，不是在補充新資訊。只清掉 recent pointer（_clear_recent_
    # analysis()：只 pop RECENT_ANALYSIS_BY_OWNER，不動 analysis_context
    # 本體），讓「查看成分風險」等既有 postback 仍可用剛才的 analysis_id
    # 正常運作；不建立新的 Analysis Context、不跑語意分析、不進 Risk
    # Agent，純文字回覆。
    if _is_workflow_correction_text(stripped):
        if reply_token:
            _clear_recent_analysis(user_id)
            reply_text(reply_token, WORKFLOW_CORRECTION_RESET_TEXT)
        return True

    # Final Real-LINE Acceptance Defect B：Verification Disagreement／
    # Recheck——使用者對剛才的 Product Verification 結果表示不同意（例如
    # 「但是他有出現在官方資料庫當中」），必須排在一般 follow-up
    # intent／elliptical／多問題判斷之前，因為這句話本身不會被任何既有
    # follow-up 分類辨識出來，會一路 fall through 到最後的一般 pipeline
    # （語意萃取→Risk Agent→巨大風險報告卡，見本輪真實 LINE 根因稽核）。
    # 完全不走語意宣稱萃取／Risk Agent，見
    # _run_follow_up_verification_recheck_and_push() 的完整說明。
    if _is_verification_disagreement_text(stripped):
        if not reply_token:
            return True
        reply_text(reply_token, TEXT_PROGRESS_VERIFICATION_RECHECK)
        background_tasks.add_task(
            _run_follow_up_verification_recheck_and_push, user_id, context, user_text
        )
        return True

    # Final Real-LINE Acceptance Defect 2：Recent Analysis Clarification
    # Guard——使用者對剛才的分析結果表示看不懂／要求簡化說明（例如「我不
    # 太懂」「看不懂」「所以呢」），必須直接用 Recent Analysis Context 裡
    # 已經算好的結果換句話說給一個簡短解釋，不得重新跑語意萃取／Product
    # Retrieval／Interaction Retrieval／Risk Agent——那些都不會回答「你剛才
    # 那句話是什麼意思」這個問題本身，只會產生一張答非所問的「資訊不足，
    # 請補充照片」卡片（真實 LINE 根因稽核）。這裡完全不查詢任何外部資料，
    # 只是把 context 既有結果重新措辭，可以同步立即回覆，不需要等待訊息或
    # 背景工作。
    if _is_recent_context_clarification_text(stripped):
        if reply_token:
            reply_text(reply_token, _build_recent_context_clarification_text(context))
        return True

    # Release Acceptance Fix RA-1 Task E／Section 13-15：Contextual
    # Observation——使用者只是在補充「這個產品我在哪裡看到／買到」這類
    # 敘述性觀察（例如「但是這在康是美有上架」），不是新的健康食品問題，
    # 不該被送進語意萃取→Neo4j→Risk Agent 產生一張巨大 Flex。真正的問句
    # （含「合法嗎」這類判斷性提問、或「哪裡買得到」這類購物問題）改走
    # domain question 分支，簡短文字回答；純觀察句改走 observation 分支。
    # 兩者都必須排在多問題／elliptical／既有 follow-up 判斷之前，因為這些
    # 句子本身不會被既有規則辨識成任何一種已知 follow-up，會一路 fall
    # through 到最後的一般 pipeline（見本輪真實 LINE 根因稽核）。
    domain_question_kind = _classify_contextual_domain_question(stripped)
    if domain_question_kind == "retailer_legitimacy":
        if reply_token:
            reply_text(reply_token, RETAILER_LEGITIMACY_REPLY_TEXT)
        return True
    if domain_question_kind == "shopping_availability":
        if reply_token:
            reply_text(reply_token, SHOPPING_AVAILABILITY_REPLY_TEXT)
        return True
    if _is_contextual_product_observation(stripped):
        if reply_token:
            reply_text(reply_token, CONTEXTUAL_OBSERVATION_REPLY_TEXT)
        return True

    # Professor Release Round B.3.2 Task B：多問題 gate 必須排在下方任何
    # 單一 follow-up intent routing（含 elliptical pair connector 判斷）
    # 之前——「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」
    # 這種訊息裡剛好含有「跟」「一起」，如果先走到下面的 elliptical
    # interaction 分支，會整段被當成單一交互作用問題吃掉，其餘三題完全
    # 沒有機會被回答（見唯讀稽核確認的根因）。_handle_recent_context_multi_question()
    # 內部會先確認至少有 2 個可辨識問題、且沒有任何一句明確換了新主題，
    # 才會真的處理並回傳 True；否則回傳 False，繼續往下走既有單一
    # follow-up／new-topic 判斷，不影響任何既有行為。
    if _handle_recent_context_multi_question(user_id, stripped, reply_token, background_tasks, context):
        return True

    if any(connector in stripped for connector in _ELLIPTICAL_PAIR_CONNECTORS):
        entities = _extract_question_semantic_entities(stripped)
        new_terms = _dedupe_evidence_list(
            list(entities.get("ingredients") or []) + list(entities.get("products") or [])
        )
        if new_terms:
            if not reply_token:
                return True
            # Task 22／26：interaction 屬於「複雜 structured result」，允許
            # 用既有 Interaction Flex，但仍先回覆等待訊息＋背景執行，與其他
            # 需要查詢知識庫的既有流程一致，不阻塞 webhook。
            # Release Acceptance Fix RA-1 Task B：這是明確的交互作用追問，
            # 用交互作用專屬等待文案，不是通用「AI正在分析」。
            reply_text(reply_token, TEXT_PROGRESS_INTERACTION)
            background_tasks.add_task(
                _run_follow_up_interaction_and_push, user_id, context, new_terms, user_text, True
            )
            return True
        # 有搭配連接詞，但語意萃取抽不到任何具體成分／產品名稱（例如
        # 「那這個呢？」根本沒有指名任何搭配對象），不是可執行的 follow-up，
        # 交回一般流程處理，繼續往下嘗試其他 follow-up 類型／既有 pipeline。

    follow_up_kind = _classify_follow_up_question(user_text)
    if follow_up_kind is None:
        return False
    if _is_follow_up_new_topic(user_text):
        # Task 20：例如「葉黃素有什麼作用？」——有明確、獨立命名的新主題，
        # 不得把上一個產品（例如魚油）的 context 帶進這次回答。
        return False
    if not reply_token:
        return True

    if follow_up_kind == "usage":
        _handle_follow_up_usage(reply_token, context)
    elif follow_up_kind == "warnings":
        _handle_follow_up_warnings(reply_token, context)
    elif follow_up_kind == "ingredients_full":
        _handle_follow_up_ingredients(reply_token, context, full=True)
    elif follow_up_kind == "ingredients":
        _handle_follow_up_ingredients(reply_token, context, full=False)
    elif follow_up_kind == "sources":
        _handle_follow_up_sources(reply_token, context)
    elif follow_up_kind == "recap":
        _handle_follow_up_recap(reply_token, context)
    elif follow_up_kind == "identity":
        _handle_follow_up_identity(reply_token, context)
    return True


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
    # RA-3 Section 5：不得再用 build_risk_report_flex()（完整風險報告卡）
    # 當 Primary——「這個真的有效嗎？」問的是宣稱能不能信，不是這次內容
    # 整體風險層級。generate_demo_report() 的既有風險計分完全保留，只是
    # 額外抽出最多 3 個主要宣稱各自的判斷結果，改用專屬 compact 卡呈現
    # （見 templates.build_claim_analysis_flex()）。
    "claim_analysis_query": (generate_claim_analysis_report, build_claim_analysis_flex, "宣稱內容查證"),
    # 詢問用法用量時，回覆成分／功效卡（內含使用方式），而不是硬套完整風險分析大卡（避免答非所問）。
    "usage_query": (generate_ingredient_report, build_ingredient_flex, "成分功效查詢"),
    # 詢問是否安全／能不能吃／有沒有風險，本來就是在問風險，沿用完整風險分析卡；
    # 但需改用 generate_safety_query_report()，避免在資料不足（三個資料來源都
    # 查無、也沒有交互作用比對到）時，誤把使用者自己的問句當成「安心食用」的依據。
    # RA-3 Section 4：不得再用 build_risk_report_flex()（完整風險報告卡）
    # 當 Primary——「這個安全嗎？」必須直接回答「目前能不能可靠判定」，
    # 不是先給完整產品報告。generate_safety_query_report() 的既有 backend
    # evidence/risk computation 完全保留，只是改用專屬的 compact 安全
    # 決策卡呈現（見 templates.build_safety_query_flex()）。
    "safety_query": (generate_safety_query_report, build_safety_query_flex, "保健食品安全性判斷"),
    # 一般知識問答（與特定品牌無關的教育性提問）用最中性、不帶風險徽章的成分／功效卡呈現。
    "general_knowledge_query": (generate_ingredient_report, build_ingredient_flex, "知識問答"),
    # 一般保健需求／類別推薦：使用者沒有指定品牌或產品名稱，只描述健康需求（例如「保養眼睛」），
    # 不可以套用需要品牌/品名的產品查詢卡（會誤答「資訊不足」），改用專屬的類別推薦卡。
    "category_recommendation_query": (
        generate_category_recommendation_report, build_category_recommendation_flex, "一般保健建議",
    ),
    # Final Real-LINE Acceptance Defect C：build_risk_report_flex()（完整
    # 風險報告：法規段落／來源段落／成分列表／宣稱列表／AI 摘要／本次
    # 重點全部塞在同一張卡）不得再被任何 REPORT_BUILDERS 意圖當 Primary
    # 選用——這是最後一個還指向它的意圖。generate_general_query_report()
    # 只在 generate_demo_report() 之上包一層，風險計分／證據判斷邏輯完全
    # 保留，只是改用專屬 compact 卡呈現（見 templates.build_general_query_flex()）。
    # build_risk_report_flex() 本身仍保留在程式碼中，供既有單元測試／內部
    # 呼叫端沿用，只是不再是任何 Primary production route 的選擇。
    "general": (generate_general_query_report, build_general_query_flex, "保健食品初步查詢"),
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
    pipeline_result: dict, report: dict, intent: str, user_id: str | None, extra_fields: dict | None = None
) -> str | None:
    """Product Verification 卡送出前，把這次已經查到的資料存進
    analysis_context，讓「查看成分風險」「查看資料來源」postback 可以沿用，
    不需要使用者重新輸入產品名稱（見字卡重整需求「Analysis Context／暫存
    狀態」）。

    沒有 user_id（例如既有單元測試直接呼叫 _build_outgoing_message，或
    LINE 事件本身缺少 user_id）時直接跳過：無法安全綁定 owner，寧可不顯示
    延伸查詢按鈕，也不建立一筆查不到擁有者的暫存資料。

    Round B.3 Task K：extra_fields 供 multi-question orchestration 附加
    question_items／question_answers 這類本輪新增欄位，不需要另外重寫一份
    幾乎一樣的 Analysis Context 建立邏輯——「查看完整標示」「查看資料
    來源」等既有 postback 完全不受影響（它們讀取的既有欄位不變，只是這筆
    context 多帶了本輪新增的欄位）。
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
    # Release Acceptance Fix RA-1 Task C：額外算出這次成分證據的「有用
    # 程度」與官方警語／宣稱明確提及的部分成分（完全沒有結構化成分清單時
    # 才會有值），供「查看成分風險」postback／評估按鈕是否該顯示使用，
    # 不影響上面 ingredient_evidence／ingredient_evidence_source 既有欄位。
    ingredient_evidence_detail = resolve_ingredient_evidence_status(pipeline_result, report)
    # Release Acceptance Fix RA-1 Section 8, 23：讓 build_product_query_flex()
    # 可以依這次真正的成分證據狀態決定要不要顯示「查看成分風險」按鈕
    # （evidence-aware buttons），不需要另外重新算一次。
    report["ingredient_evidence_status"] = ingredient_evidence_detail.get("status")

    # Round B.2.9 Task E：15 分鐘內的追問（例如看完產品卡後接著問「這算是
    # 保健食品嗎？功效是什麼」）需要用到包裝本身標示的宣稱內容與這次官方
    # 產品查詢的實際狀態，不能只在 url_claim_query（_create_url_claim_analysis_context()
    # 既有欄位）才保存，Product Verification 這條路徑也要一併保存，供
    # 追問時判斷「有沒有查到官方紀錄」「包裝本身寫了什麼」，不需要重新
    # 分析一次。
    claims, _evidence_mentions = extract_claims_and_evidence_mentions(pipeline_result)
    official_record_found = product_stage.get("status") == "found"
    # Final Real-LINE Acceptance Defect 1：保存這次官方紀錄的穩定身分欄位
    # （不是只存 official_record_found 這個布林值），供之後的
    # Verification Disagreement／Recheck 追問（見
    # _run_follow_up_verification_recheck_and_push()）比對「這次重新查證
    # 找到的到底是不是同一筆官方紀錄」，不能只靠使用者原始 OCR 文字比對。
    official_product = product_stage.get("product") if official_record_found else None
    verified_official_product_name = (official_product or {}).get("product_name")
    verified_official_license_no = (official_product or {}).get("license_no")
    verified_official_record_type = (official_product or {}).get("record_type")

    # Final Real-LINE Acceptance Defect 3：直接依 pipeline_result 重新計算，
    # 不讀 report.get("evidence_source_type")——registration_query 用的是
    # generate_registration_report()，不是 generate_product_query_report()，
    # 不一定有算過這個欄位；這裡統一計算一次，讓「查看資料來源」延伸查詢
    # （見下方 _handle_follow_up_sources()）不論走哪個 intent 都能正確標示
    # 這次證據的來源類型。
    evidence_source_type = resolve_evidence_source_type(pipeline_result)

    # registration_query 本身不執行交互作用檢索（見 INTENTS_WITHOUT_INTERACTION_CHECK），
    # 這裡不額外重跑一次知識庫查詢，只在 pipeline_result 本身已經含有交互作用
    # 資料（product_query／health_food_query）時才讀取既有計分結果。
    #
    # RA-2 Section 8：這裡過去還會額外呼叫 generate_demo_report(pipeline_result)
    # 算出 risk_level 存進 Analysis Context——但 build_ingredient_risk_view()
    # 早就已經完全不讀取 context["risk_level"]（見
    # test_professor_release_round_b1.py::test_claim_analysis_risk_level_never_drives_ingredient_risk
    # 與 report_agent.py 對應說明），這個欄位是純粹沒有任何呼叫端使用的
    # 死資料。留著它代表「產品名稱查詢已找到官方登記（例如台糖精選魚油
    # 膠囊，衛署健食規字第000003號）」這種 STATE A／B 情境，主卡雖然沒有
    # 顯示風險報告，Risk Analysis Agent 卻仍然在背後真正執行了一次——這正是
    # 「只是不顯示」而不是「真的沒有執行」的表面修補。product-name-only
    # 找到官方紀錄時，不應該執行、也不需要這種以行銷宣稱誇大特徵計分的
    # 一般風險引擎，直接移除這次呼叫即可，不影響任何既有下游行為。
    interaction_warnings: list[dict] = []
    risk_level = None
    try:
        if pipeline_result.get("knowledge_retrieval_stage"):
            interaction_warnings = generate_interaction_report(pipeline_result).get("interaction_warnings") or []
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
        ingredient_evidence_status=ingredient_evidence_detail.get("status"),
        official_ingredient_mentions=ingredient_evidence_detail.get("official_ingredient_mentions") or [],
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
        # Final Release Stabilization Section 14, 16：結構化用法證據
        # （只有多圖 Bundle 流程才有值，見 multimodal_merge.merge_bundle_items()
        # 新增欄位），供「一天吃幾顆？」follow-up 判斷「每份量／攝取上限」
        # 與「建議每日攝取量」是不是同一件事。
        usage_serving_size_text=(pipeline_result.get("multimodal_bundle_stage") or {}).get(
            "usage_serving_size_text"
        ),
        usage_maximum_limit_text=(pipeline_result.get("multimodal_bundle_stage") or {}).get(
            "usage_maximum_limit_text"
        ),
        usage_has_recommended_dosage=(pipeline_result.get("multimodal_bundle_stage") or {}).get(
            "usage_has_recommended_dosage", False
        ),
        entity_ingredients=_dedupe_evidence_list(entities.get("ingredients")),
        input_type=pipeline_result.get("pipeline", {}).get("input_type"),
        # Round B.2.1 Task 6／20：包裝辨識到的字號候選（只有 Bundle 流程
        # 才有，見 multimodal_bundle_stage）／真的比對到官方資料的那一筆
        # （若 product_retrieval_stage 是透過 _try_official_identifier_lookup()
        # 命中），供「查看資料來源」（Task 20-25）呈現使用，不影響既有
        # Product Verification 語意。
        package_identifiers=(pipeline_result.get("multimodal_bundle_stage") or {}).get("package_identifiers") or [],
        matched_package_identifier=product_stage.get("matched_package_identifier"),
        **(extra_fields or {}),
        # Round B.2.8 Task C／Section 6：只有 Bundle（多圖）流程才有值，見
        # multimodal_merge._extract_foreign_regulatory_observation()——純
        # OCR 觀察，不是官方驗證，供「查看資料來源」／主卡誠實顯示使用。
        foreign_product_evidence=(pipeline_result.get("multimodal_bundle_stage") or {}).get(
            "foreign_product_evidence"
        ),
        # Round B.2.9 Task E：包裝本身的宣稱內容與這次官方查詢狀態，供 15
        # 分鐘內的追問（例如「這算是保健食品嗎？功效是什麼」）判斷用，見
        # 上方呼叫前的說明。
        claims=claims,
        official_record_found=official_record_found,
        verified_official_product_name=verified_official_product_name,
        verified_official_license_no=verified_official_license_no,
        verified_official_record_type=verified_official_record_type,
        evidence_source_type=evidence_source_type,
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


# ---------------------------------------------------------------------------
# Release Candidate R1 — Universal Input Router（Section 6-8, 23-27）。
#
# 目標：product-name-only 輸入（例如「威望身寶寧」）與 casual／out-of-scope
# 輸入（例如「哈囉」「幫我寫Python」）目前在 classify_intent() 都落在同一個
# "general" 分類，兩者都會不加區分地掉進 REPORT_BUILDERS["general"] 的巨大
# 風險分析報告（generate_demo_report／build_risk_report_flex）——這是 R1
# Problem A／F 共同的根因（見本輪 root cause audit）。這裡不新增一個大型
# 意圖分類系統，只在既有的 `intent == "general" and input_type == "text"`
# 攔截點（Round B.2.8 建立）之前，加上一層純關鍵字／deterministic 的判斷，
# 完全不呼叫 GPT（見既有教訓：safety-critical 的路由判斷不能依賴可能失敗
# 的即時 GPT 呼叫）。
# ---------------------------------------------------------------------------

_CASUAL_GREETING_PHRASES = {
    "哈囉", "嗨", "你好", "hi", "hello", "hey", "早安", "午安", "晚安",
}
_CASUAL_THANKS_PHRASES = {
    "謝謝", "謝謝你", "感謝", "感恩", "3q", "thanks", "thank you", "多謝",
}
_CASUAL_CAPABILITY_PHRASES = {
    "你是誰", "你可以做什麼", "你能做什麼", "你是什麼", "你會什麼", "你是做什麼的",
    "你可以幫我做什麼", "who are you", "what can you do",
}
# Section 26：情緒／生活敘述與健康保健議題有一定關聯，但使用者沒有明確
# 提出保健食品問題時，只能簡短同理＋詢問是否需要協助，不得主動推薦產品、
# 不得醫療診斷、不得寫入 Profile。
_CASUAL_FATIGUE_PHRASES = {
    "今天好累", "好累", "累死了", "好疲勞", "好倦", "最近好累", "有點累",
}

_CASUAL_GREETING_REPLY = (
    "嗨，我是呷安心小助手！\n"
    "你可以直接傳保健食品的名稱、照片，或是問我成分、吃法、交互作用相關的問題，"
    "我會幫你查證與整理資訊。"
)
_CASUAL_THANKS_REPLY = "不客氣！之後有其他保健食品想確認，直接傳名稱、照片或問題給我就可以了。"
_CASUAL_CAPABILITY_REPLY = (
    "我可以協助你：\n"
    "• 查證產品的台灣官方登記資料\n"
    "• 整理包裝上的成分／用法／注意事項\n"
    "• 查詢成分的相關作用\n"
    "• 查詢已收錄的產品交互作用\n"
    "• 分析廣告／宣稱是否可信\n"
    "• 支援文字、圖片、語音、網址輸入\n"
    "把產品名稱、照片或問題傳給我就可以開始。"
)
_CASUAL_FATIGUE_REPLY = (
    "辛苦了。如果你是想了解跟疲勞相關的保健食品或營養補充，"
    "可以告訴我你想了解哪一類（例如維生素B群、鐵、輔酵素Q10等），"
    "我可以幫你查詢與整理相關資訊；如果只是想說說，也沒關係。"
)

OUT_OF_SCOPE_REPLY_TEXT = (
    "我主要協助保健食品的產品查證、成分、用法與交互作用相關問題，"
    "這個問題比較不在我能協助的範圍內，如果你有保健食品相關的疑問，歡迎直接問我。"
)

# RA-2 Completion Pass Section 18：Global Insufficient Contract——零證據
# 情境（沒有具體產品身分、沒有可辨識的宣稱內容）一律用這句誠實的短文字
# 回答，不得落入 generate_demo_report()／build_risk_report_flex() 的完整
# 風險報告卡（那張卡即使 risk_level=unknown，也會塞滿「本次重點」「產品
# 名稱」「品牌」「主要成分數」等佔位文字，看起來像是有分析過，實際上
# 什麼證據都沒有，是典型的答非所問）。
INSUFFICIENT_EVIDENCE_ZERO_TEXT = (
    "目前資料還不足以可靠確認這項產品。"
    "如果手邊有包裝，可以拍產品正面＋成分／注意事項標示給我；"
    "查不到資料不代表產品違法或不安全。"
)

# Section 25：純關鍵字判斷是否為明確不在系統服務範圍內的請求（例如「幫我
# 寫Python」），不 hardcode 任何特定產品／品牌，也不使用 GPT 猜測，找不到
# 已知關鍵字就不攔截，交由既有分流處理（保守，避免誤傷真正的保健食品問題）。
_OUT_OF_SCOPE_KEYWORDS = [
    "寫程式", "寫python", "寫code", "寫程式碼", "debug", "寫function",
    "算數學", "微積分", "解方程式",
    "訂機票", "訂飯店", "訂餐廳", "訂房",
    "寫作業", "寫論文", "翻譯這段", "幫我翻譯",
    "寫詩", "寫小說", "寫歌詞",
    "股票", "彩券", "算命", "星座運勢", "天氣預報",
]


def _normalize_casual_router_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "").strip()
    normalized = normalized.rstrip("！!。.?？~～、，,")
    return normalized.strip().lower()


def _classify_casual_conversation(text: str) -> str | None:
    """Section 23-24：純招呼語／道謝／能力詢問偵測，只做正規化後的精確
    比對，不做 fuzzy／子字串比對——避免把「這個產品好嗎」這種真正的產品
    問題誤判成招呼語。找不到就回傳 None，交由後續判斷處理。

    Final Release Stabilization Section 5：本函式保留給既有呼叫端相容
    （目前已被 `_classify_non_actionable_conversation()` 取代作為 webhook
    最前段的主要判斷，見下方），行為完全不變。
    """
    normalized = _normalize_casual_router_text(text)
    if not normalized:
        return None
    if normalized in _CASUAL_GREETING_PHRASES:
        return "greeting"
    if normalized in _CASUAL_THANKS_PHRASES:
        return "thanks"
    if normalized in _CASUAL_CAPABILITY_PHRASES:
        return "capability"
    if normalized in _CASUAL_FATIGUE_PHRASES:
        return "fatigue"
    return None


# ---------------------------------------------------------------------------
# Final Release Stabilization Section 4-6：Non-actionable Conversation
# Guard——統一、更廣的 deterministic 分類，取代單純逐句 exact hardcode。
# 除了既有 greeting／thanks／capability／fatigue，額外用「generic normalized
# pattern」涵蓋 acknowledgement／cancel-accidental／farewell／help-usage，
# 不使用 GPT、不做 fuzzy／子字串比對真正的問題（例如「魚油有什麼作用」
# 「威望身寶寧」「可以跟紅麴一起吃嗎」都不會命中這裡任何一類）。
# ---------------------------------------------------------------------------

_ACKNOWLEDGEMENT_TOKENS = {
    "好", "好的", "好喔", "好啊", "ok", "okay", "喔", "嗯", "嗯嗯", "嗯好",
    "了解", "知道了", "懂了", "收到", "可以",
}
_CANCEL_ACCIDENTAL_TOKENS = {
    "沒事", "沒事了", "算了", "算了吧", "傳錯了", "傳錯訊息", "抱歉傳錯",
    "不好意思傳錯", "打錯了", "傳錯人了",
}
_FAREWELL_TOKENS = {"再見", "掰掰", "掰", "bye", "byebye", "先這樣", "先這樣囉"}
_HELP_USAGE_TOKENS = {
    "怎麼用", "這要怎麼用", "我該怎麼問", "要怎麼問", "怎麼問你", "怎麼跟你說", "怎麼操作",
}

# 「你＋(在幹嘛／在做什麼／是誰／會什麼／可以做什麼…)」這類第二人稱＋
# 助理 meta 問句——用「你」當錨點，泛化涵蓋既有 _CASUAL_CAPABILITY_PHRASES
# 沒列到的說法（例如「你在幹嘛」「你在做什麼」），同時因為要求「你」在
# 句中緊接特定 meta 動詞，不會誤攔「魚油有什麼作用」這類真正的問題。
_ASSISTANT_META_QUESTION_PATTERN = re.compile(
    r"你(?:在幹嘛|在幹麻|在做什麼|在忙什麼|是誰|是什麼|會什麼|能做什麼|可以做什麼|"
    r"可以幫我做什麼|是做什麼的|能幫我做什麼)"
)


def _classify_non_actionable_conversation(text: str) -> str | None:
    """回傳 "greeting"／"thanks"／"capability"／"fatigue"／"acknowledgement"／
    "cancel_accidental"／"farewell"／"help"，或 None。webhook 最前段（Recent
    Analysis Follow-up 之後）的主要判斷入口，命中任何一類都直接純文字
    回覆、不送等待訊息、不進語意萃取／Neo4j／Supabase／Risk Agent。
    """
    normalized = _normalize_casual_router_text(text)
    if not normalized:
        return None
    if normalized in _CASUAL_GREETING_PHRASES:
        return "greeting"
    if normalized in _CASUAL_THANKS_PHRASES:
        return "thanks"
    if normalized in _CASUAL_FATIGUE_PHRASES:
        return "fatigue"
    if normalized in _ACKNOWLEDGEMENT_TOKENS:
        return "acknowledgement"
    if normalized in _CANCEL_ACCIDENTAL_TOKENS:
        return "cancel_accidental"
    if normalized in _FAREWELL_TOKENS:
        return "farewell"
    if normalized in _HELP_USAGE_TOKENS:
        return "help"
    if normalized in _CASUAL_CAPABILITY_PHRASES or _ASSISTANT_META_QUESTION_PATTERN.search(normalized):
        return "capability"
    return None


_NON_ACTIONABLE_CONVERSATION_REPLIES_EXTRA = {
    "acknowledgement": "好的，有其他保健食品想確認，隨時傳名稱、照片或問題給我就可以。",
    "cancel_accidental": "了解，這則訊息我就不處理了，有需要再傳給我即可。",
    "farewell": "掰掰，之後有保健食品相關問題歡迎再回來找我。",
    "help": (
        "你可以直接：\n"
        "• 輸入產品名稱或問題（例如「魚油可以跟紅麴一起吃嗎」）\n"
        "• 傳送產品包裝照片\n"
        "• 傳送語音進行查詢"
    ),
}


def _reply_text_for_non_actionable_conversation(kind: str) -> str:
    if kind in _CASUAL_CONVERSATION_REPLIES:
        return _CASUAL_CONVERSATION_REPLIES[kind]
    return _NON_ACTIONABLE_CONVERSATION_REPLIES_EXTRA[kind]


_CASUAL_CONVERSATION_REPLIES = {
    "greeting": _CASUAL_GREETING_REPLY,
    "thanks": _CASUAL_THANKS_REPLY,
    "capability": _CASUAL_CAPABILITY_REPLY,
    "fatigue": _CASUAL_FATIGUE_REPLY,
}


def _is_out_of_scope_request(text: str) -> bool:
    """Section 25：純關鍵字比對，明確要求系統做保健食品查證以外的服務
    （寫程式／算數學／訂票／翻譯／算命……）時回傳 True。刻意保守——只列
    常見、明確的請求動詞＋服務名稱組合，不對任何模糊字詞攔截。
    """
    if not text:
        return False
    normalized = unicodedata.normalize("NFKC", text).strip().lower()
    if not normalized:
        return False
    return any(keyword in normalized for keyword in _OUT_OF_SCOPE_KEYWORDS)


# Section 7：使用者問句中若出現這些字詞，代表使用者除了想知道「這是什麼
# 產品」之外，還在問一個真正的問題（是否適合／安全／怎麼吃／交互作用／
# 詐騙／宣稱真假……），此時不能只當成 product-name-only，必須交由既有的
# intent 分類與對應流程處理（既有行為，不受本輪影響）。
_PRODUCT_SUITABILITY_QUESTION_KEYWORDS = [
    "適合", "安全嗎", "安不安全", "有風險", "risk", "怎麼吃", "吃幾顆", "吃多少",
    "有哪些成分", "有什麼成分", "成分是什麼", "有什麼功效", "有什麼作用", "有效嗎",
    "可以跟", "可以和", "一起吃", "一起吞", "會不會", "詐騙", "廣告", "真的假的",
    "真的嗎", "是真的", "違法", "宣稱", "是不是騙", "能不能吃", "能吃嗎", "副作用",
    "許可", "合法", "核准", "登記", "需要", "要不要", "該不該", "需不需要",
]
# 任何帶有中文疑問語氣詞／問號的輸入，代表使用者在問一個真正的問題，一律
# 不視為 product-name-only（見 Round B.2.8 既有測項：「大研生醫魚油平常吃
# 魚還需要額外補充嗎」這類句子即使命中不到上方特定關鍵字，只要有「嗎」
# 這類疑問語氣詞，就不能被誤判成純產品名稱查詢）。
_QUESTION_PARTICLE_PATTERN = re.compile(r"[嗎呢吧？?]")


def _is_product_name_only_query(text: str, label_info: dict, entities: dict) -> bool:
    """Section 6-7：這段輸入是不是「使用者只是把一個具體產品名稱丟進來
    查」——已經辨識到具體產品身分（品牌／產品名稱，不是泛用成分詞彙，見
    main.py 既有的 _has_reasonable_product_identity()／
    _has_only_generic_ingredient_product_signal()），且完全沒有出現任何
    「是否適合／安全／怎麼吃／成分／功效／交互作用／詐騙／違法／許可」
    這類真正的使用者問句關鍵字。呼叫端必須先確認
    _has_reasonable_product_identity() 為 True 且
    _has_only_generic_ingredient_product_signal() 為 False，這裡不重複
    判斷，只負責「有沒有真正的問句」這件事。
    """
    if not text:
        return False
    if _QUESTION_PARTICLE_PATTERN.search(text):
        return False
    normalized = unicodedata.normalize("NFKC", text).strip().lower()
    if any(keyword in normalized for keyword in _PRODUCT_SUITABILITY_QUESTION_KEYWORDS):
        return False
    return True


# ---------------------------------------------------------------------------
# Release Acceptance Fix RA-1 Section 13-15：Contextual Observation。
#
# 使用者在已有 Recent Analysis Context 時，補充一句「這個產品我在哪裡看到
# ／買到」的敘述性觀察（不是新問題），不得被送進語意萃取→Neo4j→Risk
# Agent。純 deictic／第一人稱經驗敘述＋情境動詞組合判斷，刻意不 hardcode
# 任何通路／品牌名稱，對任何未來出現的新通路名稱同樣適用。
# ---------------------------------------------------------------------------

_CONTEXTUAL_OBSERVATION_SUBJECT_PATTERN = re.compile(r"這(?:個|款|瓶|罐|盒|條)?|它|我")
# 動詞刻意只收「…的」這種描述性、完成式的講法（看到的／買的／給我的…），
# 不收裸動詞（看到／買／給我…）——裸動詞常常是「我想買X」這類主動需求句
# 的一部分，不是在補充「這個我在哪裡看到」的觀察，避免誤攔截真正的問題。
_CONTEXTUAL_OBSERVATION_VERB_PATTERN = re.compile(
    r"上架|有賣|販售|看到的|買的|買到的|給我的|給的|拿到的|收到的"
)

_RETAIL_AVAILABILITY_TERMS = ["有賣", "上架", "販售", "買得到", "買到"]
_LEGITIMACY_TERMS = ["合法", "合格", "核准", "許可", "認證"]
_SHOPPING_AVAILABILITY_PHRASES = ["哪裡買", "哪裡能買", "哪裡可以買", "哪裡買得到", "去哪買", "哪買得到"]


def _is_contextual_product_observation(text: str) -> bool:
    """Section 13：deictic／第一人稱（這／這個／它／我）＋情境動詞（買／
    看到／上架／有賣／販售／給我／拿到／收到）組合，且不含疑問語氣詞
    （嗎／呢／？，那類是真正的問題，見 _classify_contextual_domain_question()），
    才視為單純的觀察／補充敘述。
    """
    stripped = (text or "").strip()
    if not stripped:
        return False
    if _QUESTION_PARTICLE_PATTERN.search(stripped):
        return False
    if not _CONTEXTUAL_OBSERVATION_SUBJECT_PATTERN.search(stripped):
        return False
    if not _CONTEXTUAL_OBSERVATION_VERB_PATTERN.search(stripped):
        return False
    return True


def _classify_contextual_domain_question(text: str) -> str | None:
    """Section 15：以下兩種不是單純 observation，而是真正需要回答的
    domain question——通路販售是否等於合法／官方核准；以及「哪裡買得到」
    這類購物／庫存問題（本系統不提供即時庫存，需誠實說明，不假裝知道）。
    純關鍵字組合判斷，不 hardcode 任何通路名稱。
    """
    stripped = (text or "").strip()
    if not stripped:
        return None
    has_retail_signal = any(term in stripped for term in _RETAIL_AVAILABILITY_TERMS)
    has_legitimacy_signal = any(term in stripped for term in _LEGITIMACY_TERMS)
    if has_retail_signal and has_legitimacy_signal and _QUESTION_PARTICLE_PATTERN.search(stripped):
        return "retailer_legitimacy"
    if any(phrase in stripped for phrase in _SHOPPING_AVAILABILITY_PHRASES):
        return "shopping_availability"
    return None


CONTEXTUAL_OBSERVATION_REPLY_TEXT = (
    "了解，你是在實體通路看到這項產品。\n"
    "有通路販售可以作為產品來源線索，但不等於 TFDA 健康食品許可或官方登記證明；"
    "我仍會把「官方紀錄」與「包裝資訊」分開查證。"
)
RETAILER_LEGITIMACY_REPLY_TEXT = (
    "不代表。有通路販售只能作為產品來源線索，不能取代 TFDA 健康食品許可或官方登記查證，"
    "我仍會以官方紀錄與包裝資訊分開查證為準。"
)
SHOPPING_AVAILABILITY_REPLY_TEXT = (
    "我沒有即時的店面／通路庫存資訊，無法幫你確認實際的販售地點或現貨狀況，"
    "建議直接查詢品牌官方通路或向門市確認。"
)


def _build_universal_product_name_candidates(
    raw_text: str, label_info: dict, entities: dict, pipeline_result: dict
) -> list[str]:
    """Section 9：Product Candidate Preservation——依序收集原始使用者文字、
    label_information.product_name、entities.products、multimodal
    product_name_alternates（若存在），保留原始顯示文字，正規化去重交由
    resolve_product_identity_universal() 內部處理，這裡只負責『收集候選、
    不遺漏原始文字』。
    """
    candidates: list[str] = []
    if raw_text and raw_text.strip():
        candidates.append(raw_text.strip())
    product_name = label_info.get("product_name")
    if isinstance(product_name, str) and product_name.strip():
        candidates.append(product_name.strip())
    for value in entities.get("products") or []:
        if isinstance(value, str) and value.strip():
            candidates.append(value.strip())
    merged_stage = pipeline_result.get("merged_multimodal_stage") or {}
    for alternate in merged_stage.get("product_name_alternates") or []:
        value = alternate.get("value") if isinstance(alternate, dict) else alternate
        if isinstance(value, str) and value.strip():
            candidates.append(value.strip())
    return candidates


def _attach_universal_product_verification_retrieval(pipeline_result: dict, raw_text: str) -> None:
    """Section 9-12：Universal Router 判定為 product-name-only、要走
    Product Verification（intent 改為 "product_query"）時，用『原始文字＋
    所有候選來源』重新做一次精確、別名感知、Registry 欄位完整的產品身分
    解析，取代舊版可能因為 GPT 拆字（brand／product 分離）或缺乏 alias
    查詢而誤判 not_found 的 product_retrieval_stage。

    只在這條新路徑呼叫，不影響 ingredient_query／registration_query／
    effect_query 等既有意圖的既有查詢流程（那些意圖仍使用
    extract_brand_and_product()／run_product_retrieval()，完全不變）。

    已經找到的 found／confirmation_required 結果才會覆蓋既有
    product_retrieval_stage；resolve_product_identity_universal() 本身
    查詢失敗（unavailable／skipped）時，保留既有 product_retrieval_stage，
    不用一個更差的結果覆蓋掉可能已經存在的既有查詢結果。
    """
    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    candidates = _build_universal_product_name_candidates(raw_text, label_info, entities, pipeline_result)
    if not candidates:
        return
    brand_hint = label_info.get("brand_name") or None
    try:
        result = run_universal_product_identity_resolution(candidates=candidates, brand_hint=brand_hint)
    except Exception as exc:
        print("Universal Product Verification 查詢失敗：", exc)
        traceback.print_exc()
        return
    if result.get("status") in ("found", "confirmation_required", "not_found"):
        pipeline_result["product_retrieval_stage"] = result


def _build_outgoing_message(pipeline_result: dict, intent: str, user_id: str | None = None) -> tuple:
    """依 pipeline 結果組出要送出的訊息內容。

    若分析流程本身已經失敗（例如 OCR 辨識失敗、語音無法辨識），
    回傳友善的中文引導文字，而不是把失敗的 pipeline_result 硬塞進報告產生器，
    產生出一堆 Unknown 的分析卡片（需求規格書第 6 點）。
    """
    if is_pipeline_failed(pipeline_result):
        return ("text", build_failure_notice(pipeline_result))

    # General medical questions historically return before a report is built
    # when semantic extraction has no package claim.  Let verified RAG evidence
    # through that gate, while leaving no-evidence/product routing unchanged.
    knowledge_result = (
        (pipeline_result.get("knowledge_retrieval_stage") or {}).get("result") or {}
    )
    rag = knowledge_result.get("rag_evidence") if isinstance(knowledge_result, dict) else None
    if intent == "general" and isinstance(rag, dict) and rag.get("status") == "available":
        rag_text = build_rag_evidence_text(pipeline_result)
        if rag_text:
            return ("text", rag_text)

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

    # Round B.2.8 Task A：General Supplement Need Answer-first——只在
    # intent 已經落到 general、輸入是純文字（不是 URL 頁面內容／圖片辨識
    # 結果，避免誤判到不相關的文字）、且完全沒有辨識到具體品牌／產品身分
    # 時才生效；一旦有具體產品身分（例如「大研生醫魚油需要額外補充嗎」），
    # 就不攔截，讓既有 pipeline 正常處理該產品。
    if intent == "general" and (pipeline_result.get("pipeline") or {}).get("input_type") == "text":
        question_text = _extract_pipeline_analysis_text(pipeline_result)

        # Release Candidate R1 Section 6, 23-27：Universal Input Router
        # Priority G／H（casual／out-of-scope）必須先於任何 Neo4j／Risk
        # Report 判斷，見上方 _classify_casual_conversation()／
        # _is_out_of_scope_request() 說明。純文字回覆，不建立任何 Flex、
        # 不寫入 Profile、不啟動長期對話記憶。
        casual_kind = _classify_casual_conversation(question_text)
        if casual_kind:
            return ("text", _CASUAL_CONVERSATION_REPLIES[casual_kind])
        if _is_out_of_scope_request(question_text):
            return ("text", OUT_OF_SCOPE_REPLY_TEXT)

        label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
        # Round B.2.9 Task A：entities.products 只含泛用成分／類別詞彙（例如
        # 「魚油」，沒有品牌陪同）時，即使 _has_reasonable_product_identity()
        # 因為欄位非空而回傳 True，仍視為沒有具體產品身分，維持攔截，見
        # _has_only_generic_ingredient_product_signal() 完整說明。
        has_identity = _has_reasonable_product_identity(label_info, entities)
        only_generic_signal = _has_only_generic_ingredient_product_signal(label_info, entities)

        # Release Acceptance Fix RA-2 Section 17：Interaction Gate 必須
        # 早於 Product Composite Retrieval——「大研生醫魚油跟紅麴」這類
        # 文字，classify_intent() 沒有命中交互作用關鍵字（沒有「一起吃」
        # 「可以嗎」），語意萃取又可能把它拆成 brand=大研生醫／
        # product=魚油、紅麴，若直接落入下面的 product-name-only 判斷，
        # 會去查一個根本不存在、名字叫「魚油、紅麴」的產品。這裡優先判斷
        # 是否為交互作用配對文字，是的話改走既有 interaction_query（沿用
        # 既有 pipeline 已經算好的 knowledge_retrieval_stage，不重新設計
        # 交互作用引擎），不進 product-name-only／Product Retrieval。
        if _looks_like_interaction_pair_text(question_text, label_info):
            intent = "interaction_query"
        # Release Candidate R1 Section 6-8：Priority E — product-name-only
        # 純產品名稱查詢，改走 Product Verification（product_query），不再
        # 落入下面的泛用保健諮詢分流，也不會落入 REPORT_BUILDERS["general"]
        # 的巨大風險分析報告（見本輪 root cause audit：這是 Problem A 的
        # 根因）。
        elif has_identity and not only_generic_signal and _is_product_name_only_query(question_text, label_info, entities):
            intent = "product_query"
            _attach_universal_product_verification_retrieval(pipeline_result, question_text)
        elif not has_identity or only_generic_signal:
            if _is_general_supplement_need_question(question_text):
                return ("flex", "一般保健諮詢", build_general_supplement_need_flex())
            # RA-2 Completion Pass Section 18：這裡是既有 Universal Router
            # 沒有任何專屬分流可以接手的情況——沒有具體產品身分、不是一般
            # 保健諮詢問句，過去會直接落到下面的 REPORT_BUILDERS["general"]
            # （generate_demo_report()／build_risk_report_flex()），對完全
            # 沒有宣稱／沒有身分的輸入產生一張完整的「風險等級：無法判定」
            # 多區塊 Flex 卡（結論／本次重點／產品名稱／品牌／主要成分數…
            # 全部塞滿佔位文字），是典型的「答非所問」——零證據應該是
            # ≤3-5 行的誠實純文字，不是一張看起來很完整、實際上什麼都沒有
            # 的風險報告卡。
            #
            # 例外：這句話本身確實有語意萃取抓到的宣稱內容（claims 非空）
            # 時，代表使用者是在問「這段宣稱本身聽起來可不可信」（例如
            # 「這個保健品可以治癌症，是真的嗎？」），沒有具體產品身分不
            # 代表沒有證據可以分析——這種情況仍要走既有 Risk Analysis
            # Agent，不能因為新增這條零證據 fallback 而漏答。
            claims, _evidence_mentions = extract_claims_and_evidence_mentions(pipeline_result)
            if not claims:
                rag_text = build_rag_evidence_text(pipeline_result)
                if rag_text:
                    return ("text", rag_text)
                return ("text", INSUFFICIENT_EVIDENCE_ZERO_TEXT)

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

    # RAG evidence is additive to the existing product, Neo4j and interaction
    # paths.  The report layer presents retrieved text only and never asks an
    # LLM to fill an evidence gap.
    rag_text = build_rag_evidence_text(pipeline_result, report)
    if rag_text:
        return ("text", rag_text)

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
            # Round B.2.4 Task 19：Product Verification（Ingredient Risk 也
            # 依附在同一份 context）成功建立時，才更新 recent analysis
            # pointer——hard conflict／cancel／all failed／true insufficient
            # 本來就不會走到這裡（見呼叫端說明），不需要另外排除。
            _set_recent_analysis(user_id, analysis_id)
    elif intent == "interaction_query":
        analysis_id = _create_interaction_analysis_context(report, user_id)
        if analysis_id:
            report["analysis_id"] = analysis_id
            _set_recent_analysis(user_id, analysis_id)
    elif intent in URL_CLAIM_QUERY_INTENTS and report.get("input_type") == "link":
        analysis_id = _create_url_claim_analysis_context(pipeline_result, report, user_id)
        if analysis_id:
            report["analysis_id"] = analysis_id
            _set_recent_analysis(user_id, analysis_id)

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


def _is_multimodal_analysis_insufficient(pipeline_result: dict) -> bool:
    """Round B.2.4 Task 7：processing_not_ready vs analysis_insufficient 的
    明確區分——這裡只負責後者。呼叫端必須先透過 readiness barrier（見
    _finalize_multimodal_bundle_and_push() 開頭的 is_bundle_ready() 檢查）
    確保所有照片都已經處理完成，才能呼叫這裡；這裡本身完全不管「還在
    整理中」這件事，只單純判斷「全部處理完成後，證據是否真的不足」：
    沒有 product identity、沒有 meaningful ingredients、沒有 claims、沒有
    warnings、沒有 usage，任何一項存在就不算 insufficient。
    """
    label_info, entities = _extract_pipeline_identity_signals(pipeline_result)
    if _has_reasonable_product_identity(label_info, entities):
        return False
    if _has_reasonable_ingredient_identity(label_info, entities):
        return False
    semantic_source = pipeline_result.get("combined_semantic_result") or {}
    claims = semantic_source.get("claims") if isinstance(semantic_source, dict) else None
    if isinstance(claims, list) and claims:
        return False
    if label_info.get("warnings"):
        return False
    if label_info.get("usage"):
        return False
    return True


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


# ---------------------------------------------------------------------------
# Round B.2.1 Task 6／7／8：Package Identifier Preservation。
#
# semantic_result.label_information 目前沒有「產品字號」欄位——即使 OCR
# 正確辨識出包裝上的「衛部健食字第 XXXXX 號」，語意萃取（GPT）也沒有結構
# 化欄位可以保存它，導致 Product Retrieval not_found 時，使用者連包裝上
# 原本就印著的字號都看不到。
#
# 這裡刻意選擇「對現有 production 侵入性較低」的作法（Section 8 明確要求）：
# 不修改 semantic_extraction 的 GPT prompt／schema（那會影響所有既有輸入
# 類型的既有行為），改成針對 OCR raw text 的 deterministic regex 抽取器，
# 完全不靠 GPT 臆測（Section 8：「不可由 GPT invent identifier」）。只有
# 明確帶有官方 context 關鍵字（衛部健食字／衛署健食字／健康食品許可／
# 登記字號／查驗登記／許可字號／食品字號）的字號才歸類成
# health_food_permit_candidate／registration_candidate；其餘（No./批號／
# lot／製造編號 這類普通序號）一律 unknown_package_identifier，不得自動
# 宣稱官方（Section 7）。
# ---------------------------------------------------------------------------

_OFFICIAL_PERMIT_CONTEXT_PATTERN = re.compile(
    r"(衛部健食字|衛署健食字|健康食品許可證?|登記字號|查驗登記(?:字號)?|許可字號|食品字號)"
    r"[^\S\r\n]*(?:第)?[^\S\r\n]*([A-Za-z0-9]{1,4}-?\d{3,8})[^\S\r\n]*號?"
)

_HEALTH_FOOD_PERMIT_KEYWORDS = ("衛部健食字", "衛署健食字", "健康食品許可")

# Section 7：普通序號（No./批號/lot/製造編號）——不得自動宣稱官方，一律
# unknown_package_identifier，只是保留起來供使用者自行核對，不拿去做
# official lookup。
_GENERIC_IDENTIFIER_PATTERN = re.compile(
    r"(No\.?|批號|LOT|Lot|製造編號)[^\S\r\n]*[:：]?[^\S\r\n]*([A-Za-z0-9\-]{3,20})"
)


def _extract_package_identifiers(raw_text: str) -> list[dict]:
    """從單張圖片的 OCR raw text 抽取包裝字號候選（deterministic regex，
    不使用 GPT）。回傳 [{raw_value, normalized_value, identifier_type,
    verification_status}]——source_index 由呼叫端（bundle item 本身已經
    知道自己的 source_index）或 multimodal_merge.py 合併時另外填入，這裡
    只負責單張圖片文字本身的擷取。verification_status 固定是
    "observed_on_package"（純粹包裝辨識，尚未跟官方資料比對），只有真的
    比對到官方資料庫時才會在別處升級成 "officially_matched"（見
    _try_official_identifier_lookup()）。
    """
    if not isinstance(raw_text, str) or not raw_text.strip():
        return []
    identifiers: list[dict] = []
    matched_spans: list[tuple[int, int]] = []
    for match in _OFFICIAL_PERMIT_CONTEXT_PATTERN.finditer(raw_text):
        keyword = match.group(1)
        value = match.group(2)
        identifier_type = (
            "health_food_permit_candidate"
            if any(keyword.startswith(k) for k in _HEALTH_FOOD_PERMIT_KEYWORDS)
            else "registration_candidate"
        )
        identifiers.append(
            {
                "raw_value": match.group(0).strip(),
                "normalized_value": value.upper(),
                "identifier_type": identifier_type,
                "verification_status": "observed_on_package",
            }
        )
        matched_spans.append(match.span())

    for match in _GENERIC_IDENTIFIER_PATTERN.finditer(raw_text):
        # 同一段文字如果已經被官方 context pattern 吃掉（例如「登記字號
        # No.12345」這種罕見混合措辭），不要再重複算一筆普通序號。
        if any(start <= match.start() < end for start, end in matched_spans):
            continue
        identifiers.append(
            {
                "raw_value": match.group(0).strip(),
                "normalized_value": match.group(2).upper(),
                "identifier_type": "unknown_package_identifier",
                "verification_status": "observed_on_package",
            }
        )
    return identifiers


def _run_image_analysis_and_push(
    user_id: str | None, message_id: str, bundle_id: str, item_id: str
) -> None:
    """背景工作：下載使用者傳送的照片、跑 semantic-only 擷取，把結果填入
    webhook 同步階段已經保留好的 item（見 pending_multimodal_bundle.
    reserve_image_slot()）。

    Round B.2 Task 1／2：不再在這裡才建立／append 新的 bundle item——
    source_index／item_count 在 webhook 同步階段（reserve_image_slot()）
    就已經確定，不受這裡的 OCR 完成先後順序影響，這是本輪修正「同時傳
    兩張照片時收據卡片數字/順序混亂」的核心（見
    pending_multimodal_bundle.py 的完整說明）。

    Round B.2 Task 5：改呼叫 analyze_user_image_semantic_only()（只做
    OCR/Vision＋語意萃取），不再呼叫 analyze_user_image()（那個無條件執行
    Product Retrieval／Interaction Retrieval，collecting 階段不應該執行）。

    Round B.2 Task 3／4：成功／失敗都只是靜默更新這個 item 的
    processing_status（ready／failed），不主動推播——是否有照片整理失敗，
    只在使用者按「開始分析」時才明確告知（見
    _handle_multimodal_bundle_postback() 的 guard），不得讓使用者誤以為
    某張照片憑空消失，但也不需要每張都額外跳一則訊息。
    """
    if not user_id:
        return
    bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
    if bundle is None:
        # bundle 已過期／被取消，這張遲到的照片沒有地方可以填，安全放棄。
        return
    pending_multimodal_bundle.mark_item_processing(bundle, item_id)
    try:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        image_path = LINE_DEMO_INPUT_DIR / f'line_image_{timestamp}.jpg'
        saved_image_path = download_line_message_content(message_id, image_path)

        pipeline_result = analyze_user_image_semantic_only(str(saved_image_path))

        label_information, entities = extract_label_information_and_entities(pipeline_result)
        semantic_result = pipeline_result.get("combined_semantic_result")
        if not isinstance(semantic_result, dict):
            semantic_result = (
                pipeline_result.get("semantic_extraction_stage", {})
                .get("semantic_result", {})
                .get("extracted_information", {})
            )
        raw_analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text") or ""
        package_identifiers = _extract_package_identifiers(raw_analysis_text)

        # RA-3 Section 3.4：Domain Decision——visual_domain_hint 來自
        # image_tool 同一次既有 Vision 呼叫（見 image_bridge.
        # extract_visual_domain_hint_from_image_tool_result()），純讀取，
        # 沒有值時安全視為 None，不影響既有 OCR/semantic 判斷。
        tool_result = (pipeline_result.get("tool_stage") or {}).get("tool_result")
        visual_domain_hint = extract_visual_domain_hint_from_image_tool_result(tool_result or {})
        domain_state = _resolve_image_domain_state(
            label_information, entities, raw_analysis_text, visual_domain_hint
        )

        # Task 21-7（既有既定行為，本輪不得 regression）：這張圖片完成
        # 整理時，bundle 可能已經被使用者取消，或已經因為別的照片／
        # postback 而 finalize——這種「遲到」的背景工作結果不得再對使用者
        # 推播任何 domain 相關訊息（收到照片／看不清楚／已排除等），只需要
        # 靜默更新這個已保留 item 的狀態即可，維持既有的「finalize 後不會
        # 被遲到的背景工作復活」不變量。
        bundle_is_collecting = bundle.get("status") == "collecting"
        # 使用者已經按過「開始分析」（start_requested=True）時，這張圖片
        # 完成整理後緊接著的 finally 區塊就會觸發 auto-start finalize——
        # 這時候不該再額外推播「已收到第 N 張照片」collection Flex 或
        # 「還無法確認」提示，那會跟緊接著出現的正式分析結果互相矛盾／
        # 重複，讓使用者以為還要再按一次「開始分析」。
        should_push_domain_notice = bundle_is_collecting and not bundle.get("start_requested")

        if domain_state in (IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT, IMAGE_DOMAIN_CLEARLY_NON_PRODUCT):
            # 不得進入分析集合：不呼叫 fill_reserved_image_item()，
            # label_information／entities／raw_analysis_text 維持保留時
            # 的空值，merge_bundle_items() 自然不會把它納入任何 candidate。
            if bundle_is_collecting:
                _handle_non_domain_image_excluded(user_id, bundle, item_id)
            else:
                pending_multimodal_bundle.mark_item_excluded_non_domain(bundle, item_id)
            return

        pending_multimodal_bundle.fill_reserved_image_item(
            bundle,
            item_id,
            semantic_result=semantic_result if isinstance(semantic_result, dict) else {},
            label_information=label_information,
            entities=entities,
            raw_analysis_text=raw_analysis_text,
            package_identifiers=package_identifiers,
            domain_state=domain_state,
        )

        if should_push_domain_notice:
            if domain_state == IMAGE_DOMAIN_UNCERTAIN:
                # Section 3.6：真正看不清才問使用者補拍，不得直接查
                # TFDA、不得武斷說不是保健食品——這張圖片仍保留在 bundle
                # 裡（保守保留，避免 OCR failure 誤拒絕真正的產品）。
                push_text(user_id, MULTIMODAL_UNCERTAIN_DOMAIN_TEXT)
            elif domain_state == IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT:
                # Defect B：已經確定跟產品相關，只是標示不足以可靠辨識，
                # 措辭必須跟 UNCERTAIN 分開，不能講成「無法確認是不是產品」。
                push_text(user_id, MULTIMODAL_PRODUCT_RELATED_INSUFFICIENT_TEXT)
            else:
                # The webhook already acknowledged this event with controls.
                # Do not push a second receipt for the same incoming image.
                pass
    except Exception as exc:
        print('圖片整理時發生錯誤：', exc)
        traceback.print_exc()
        pending_multimodal_bundle.mark_item_processing_failed(bundle, item_id)
    finally:
        _maybe_auto_start_or_notify_ready(user_id, bundle)


def _maybe_auto_start_or_notify_ready(user_id: str, bundle: dict) -> None:
    """Round B.2.1 Task 3／4：一張圖片整理完成（不論成功或失敗）之後呼叫，
    這是「最後一張圖片完成整理」時真正觸發自動開始分析／已整理完成通知
    的地方。

    check_and_consume_auto_start()／check_and_consume_ready_notification()
    本身互斥且各自只會回傳 True 一次（idempotency guard 在
    pending_multimodal_bundle.py 裡用同一把 per-owner lock 保證），這裡不
    需要再額外判斷「是不是我這個執行緒該做」。
    """
    if pending_multimodal_bundle.check_and_consume_auto_start(bundle):
        # Task 3：使用者已經按過「開始分析」，這是所有圖片整理完成的
        # 那一刻，自動觸發正式分析，不需要使用者再按一次。
        #
        # Round B.2.4 Task 13：使用者按「開始分析」時已經收到過「還有 N
        # 張正在整理」的訊息，這裡整理完成、自動接手時，先送一則簡短的
        # 「開始整合」進度訊息，讓使用者知道系統確實接手了，不是憑空跳出
        # 最終結果；不再額外附「已整理完成」Flex（Task 13：ready Flex 與
        # auto-start 互斥，start_requested=True 時不送 ready 通知）。
        push_text(user_id, MULTIMODAL_AUTO_START_PROGRESS_TEXT)
        _finalize_multimodal_bundle_and_push(user_id, bundle["bundle_id"], bundle.get("question_intent"))
        return
    if pending_multimodal_bundle.check_and_consume_all_failed_after_start_requested(bundle):
        # Task 5：已經承諾「整理完成後自動開始」，但全部照片都失敗，
        # 沒有東西可以分析——明確告知，不能讓承諾悄悄落空。
        push_text(user_id, build_multimodal_auto_start_all_failed_text())
        pending_multimodal_bundle.cancel_bundle(bundle)
        return
    if pending_multimodal_bundle.check_and_consume_ready_notification(bundle):
        # The visible operation card was already sent exactly once for this
        # incoming image. OCR completion is intentionally silent.
        return


MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT = "圖片收到，正在確認內容…"


def _build_multimodal_image_ack(item_count: int, bundle: dict, user_id: str | None = None) -> tuple[str, object]:
    """RA-3 Section 3.1：execution-order 修復——這是 webhook 同步階段、
    domain 尚未確認前的立即回覆，不得宣稱「已收到產品照片」「多張圖片
    整理中」這類暗示已經確認是保健食品的措辭（真實 LINE 案例：即使背景
    domain classifier 後來判對，使用者也早就先看到「產品照片分析」
    Flex）。一律回覆非常短的中性文字，真正的「已收到第 N 張照片」collection
    Flex／receipt text，改到背景分析判斷出 SUPPLEMENT_OR_FOOD 之後，由
    _push_domain_confirmed_receipt() 用 push（不是 reply）送出（見
    _run_image_analysis_and_push()）。

    Round B.2.4 Task 29／Round B.2.5：item_count==1 代表這是一個新 bundle
    收到的第 1 張照片（成功開始收圖），視為新主題，先清掉上一個 recent
    analysis pointer，避免舊產品的 follow-up context 被誤帶進這次多圖
    分析。集中放在這裡（而不是各自的呼叫端），讓真實 webhook 路徑與
    _handle_multimodal_image_receipt()（測試用的同步便利函式）共用同一份
    邏輯，不會只有其中一條路徑會清除。

    Round B.3.1 Task F／Section 11：同樣是 item_count==1（全新 bundle）
    時，如果這個 owner 在 TTL 內先問過問題（Query-First Pending，見
    PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER），把那些問題完整 transfer 進
    這個新 bundle 的 questions[]（沿用既有 pending_multimodal_bundle.
    append_question()，schema 與「先傳照片再問問題」完全一致），並清掉
    pending store，避免被下一張無關產品的照片重複套用；這個 transfer
    副作用即使這張照片最後被判成非領域也不會撤銷——問題本身是使用者
    對這次整組照片問的，不是對單一張圖片，之後真正的產品照片進來時仍
    看得到。
    """
    _apply_first_image_side_effects(user_id, bundle, item_count)
    return "flex", build_multimodal_image_receipt_flex(
        item_count, bundle["bundle_id"], len(bundle.get("questions") or [])
    )


def _apply_first_image_side_effects(user_id: str | None, bundle: dict, item_count: int) -> None:
    """抽出自 _build_multimodal_image_ack()：item_count==1（全新 bundle）
    時，清掉 recent analysis pointer、transfer Query-First Pending 問題。
    供真實 webhook 路徑（透過 _build_multimodal_image_ack()）與測試便利
    函式 _handle_multimodal_image_receipt() 共用同一份副作用邏輯，不會
    只有其中一條路徑會清除／transfer。"""
    if item_count != 1:
        return
    _clear_recent_analysis(user_id)
    pending_questions = _consume_pending_contextual_questions(user_id)
    for question in pending_questions:
        pending_multimodal_bundle.append_question(
            bundle,
            text=question.get("text"),
            input_type=question.get("source") or "text",
            intent=question.get("intent"),
            source=question.get("source") or "text",
            entities=question.get("entities"),
        )


def _push_domain_confirmed_receipt(user_id: str, bundle: dict) -> None:
    """RA-3 Section 3.5：背景分析確認這張照片是 SUPPLEMENT_OR_FOOD 之後，
    才正式顯示「已收到第 N 張照片」——第一張有效照片用 collection Flex
    （含開始分析／取消重來按鈕），第二張以上用簡短文字 receipt，跟舊版
    _build_multimodal_image_ack() 的呈現邏輯相同，只是觸發時機從
    「webhook 同步收到照片當下」延後到「domain 確認之後」，且改用 push
    （這時候 reply token 早已用在中性 ack 上）。
    """
    ready_count = sum(
        1 for item in (bundle.get("items") or []) if item.get("processing_status") == "ready"
    )
    pending_question_count = len(bundle.get("questions") or [])
    if ready_count <= 1:
        push_flex(
            user_id, "已收到照片",
            build_multimodal_image_receipt_flex(1, bundle["bundle_id"], pending_question_count),
        )
    else:
        push_text(user_id, build_multimodal_image_receipt_text(ready_count))


def _handle_non_domain_image_excluded(user_id: str, bundle: dict, item_id: str) -> None:
    """RA-3 Section 3.5：這張照片背景分析判斷是 GENERAL_NON_HEALTH_PRODUCT
    或 CLEARLY_NON_PRODUCT——不得進入 merge_bundle_items() 的分析集合。

    若這是 bundle 裡唯一一張圖片（沒有其他仍在處理中／已就緒的項目），
    整個 provisional bundle 直接取消，回覆誠實的純文字，不執行任何
    Neo4j／TFDA／Risk Agent／Analysis Context。若已經有其他仍然有效
    （reserved／processing／ready）的照片，只排除這張，不影響其餘照片，
    也不觸發 hard conflict、不取消整個 bundle。
    """
    pending_multimodal_bundle.mark_item_excluded_non_domain(bundle, item_id)
    other_items = [item for item in (bundle.get("items") or []) if item.get("item_id") != item_id]
    has_other_meaningful_item = any(
        item.get("processing_status") in (None, "ready", "reserved", "processing") for item in other_items
    )
    if not has_other_meaningful_item:
        pending_multimodal_bundle.cancel_bundle(bundle)
        _clear_recent_analysis(user_id)
        push_text(user_id, MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT)
    else:
        push_text(user_id, MULTIMODAL_NON_DOMAIN_EXTRA_IMAGE_TEXT)


def _handle_multimodal_image_receipt(
    user_id: str,
    pipeline_result: dict,
    *,
    received_at: float | None = None,
    line_message_id: str | None = None,
) -> None:
    """同步便利函式：一次做完 reserve_image_slot()＋fill_reserved_image_item()
    ＋ack，等同「已經拿到 OCR 結果」情境下的簡化流程，供既有測試延續使用
    同一種「傳一個完整 pipeline_result 進來，直接得到已 ready 的 bundle
    item」呼叫方式。

    真實 webhook 路徑不會呼叫這裡——ack 在 reserve_image_slot() 完成的當下
    就送出（見 callback() 的 image 分支使用 _build_multimodal_image_ack()），
    OCR 是背景執行的 _run_image_analysis_and_push()，兩者刻意分開
    （Round B.2 Task 1／3：ack 不得等待、也不得依賴 OCR 完成順序）。
    """
    label_information, entities = extract_label_information_and_entities(pipeline_result)
    semantic_result = pipeline_result.get("combined_semantic_result")
    if not isinstance(semantic_result, dict):
        semantic_result = (
            pipeline_result.get("semantic_extraction_stage", {})
            .get("semantic_result", {})
            .get("extracted_information", {})
        )
    raw_analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text") or ""
    package_identifiers = _extract_package_identifiers(raw_analysis_text)

    bundle, reservation = pending_multimodal_bundle.reserve_image_slot(
        user_id, line_message_id=line_message_id, received_at=received_at
    )
    if not reservation["accepted"]:
        push_flex(user_id, "多張圖片整理中", build_multimodal_max_images_flex(bundle["bundle_id"]))
        return

    # RA-3 Section 3：這個測試便利函式模擬「OCR／Vision 已經完成」的狀態，
    # 必須跟真正的背景流程（_run_image_analysis_and_push()）一樣先做
    # Domain Decision，才決定要不要 fill_reserved_image_item()、要推播
    # 哪一種訊息——不能再像舊版一樣直接 fill＋固定用
    # _build_multimodal_image_ack()（那個函式現在只回中性 ack 文字，見
    # 該函式的完整說明）。
    _apply_first_image_side_effects(user_id, bundle, reservation["item_count"])

    tool_result = (pipeline_result.get("tool_stage") or {}).get("tool_result")
    visual_domain_hint = extract_visual_domain_hint_from_image_tool_result(tool_result or {})
    domain_state = _resolve_image_domain_state(
        label_information, entities, raw_analysis_text, visual_domain_hint
    )

    if domain_state in (IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT, IMAGE_DOMAIN_CLEARLY_NON_PRODUCT):
        _handle_non_domain_image_excluded(user_id, bundle, reservation["item_id"])
        return

    pending_multimodal_bundle.fill_reserved_image_item(
        bundle,
        reservation["item_id"],
        semantic_result=semantic_result if isinstance(semantic_result, dict) else {},
        label_information=label_information,
        entities=entities,
        raw_analysis_text=raw_analysis_text,
        package_identifiers=package_identifiers,
        domain_state=domain_state,
    )

    if domain_state == IMAGE_DOMAIN_UNCERTAIN:
        push_text(user_id, MULTIMODAL_UNCERTAIN_DOMAIN_TEXT)
    elif domain_state == IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT:
        push_text(user_id, MULTIMODAL_PRODUCT_RELATED_INSUFFICIENT_TEXT)
    else:
        _push_domain_confirmed_receipt(user_id, bundle)


MULTIMODAL_SPEECH_UNCLEAR_MESSAGE = "這段語音我沒有聽清楚，可以再說一次，或直接輸入文字。"
MULTIMODAL_BUNDLE_EXPIRED_MESSAGE = "剛才的照片已經過期，請重新傳送要一起分析的照片。"
MULTIMODAL_SUPPLEMENTAL_TEXT_MESSAGE = "已加入您的補充說明。如果還有照片可以繼續傳，或按「開始分析」。"

# Task 6：收到明確查詢意圖時立即 finalize bundle，其餘一律視為補充說明
# （Task 7），不自行 invent 新的 intent classifier——沿用既有
# classify_intent() 的既有分類結果本身。
#
# Round B.2.5：真實 LINE E2E 發現 usage_query 沒有被列進來——使用者傳完
# 照片後問「這個怎麼吃」，classify_intent() 正確判斷成 usage_query，但這個
# 集合漏了它，導致問題被當成一般補充說明存進 supplemental_texts（回覆
# 「已加入您的補充說明」），使用者按「開始分析」後 bundle.question_intent
# 是 None，intent 退回 _resolve_image_intent() 的預設 routing（通常是
# product_query），完全沒有回答「怎麼吃」——這不是 intent 分類器的錯，是
# 這個集合沒有跟著新增的 usage_query 同步。新增
# _is_multimodal_question_intent() 當唯一的判斷入口，往後新增查詢意圖時
# 只需要同步這一個集合，不會再漏掉。
MULTIMODAL_FINALIZE_INTENTS = {
    "registration_query",
    "product_query",
    "health_food_query",
    "effect_query",
    "ingredient_query",
    "interaction_query",
    "safety_query",
    "claim_analysis_query",
    "usage_query",
}


def _is_multimodal_question_intent(intent: str | None) -> bool:
    """Round B.2.5：Pending Multimodal Bundle 收到文字時，判斷這是不是一個
    「明確在問上一組照片」的查詢意圖的唯一入口——沿用既有
    MULTIMODAL_FINALIZE_INTENTS，不建立第二套 intent 分類邏輯。"""
    return intent in MULTIMODAL_FINALIZE_INTENTS


# ---------------------------------------------------------------------------
# Professor Release Round B.3：Multi-question Conversation Orchestration。
#
# 真實 LINE E2E 發現 P0 correctness bug：使用者針對剛上傳的魚油產品一次
# 輸入「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」，
# 語意萃取已經正確理解這是四個不同問題，但 Controller／routing 只保留
# 整句話的單一 classify_intent() 結果（interaction_query），導致：
# (1) usage／warnings／ingredients 三個子問題完全被吃掉，只回答交互作用；
# (2) 更嚴重的是，整串未拆分的文字送進 interaction 語意萃取，
#     requested_pair_items 反而變成空的、assessed_interactions 掉回 0——
#     即使系統確實收錄魚油×紅麴的交互作用資料。
#
# 本輪不修改 classify_intent()／intent taxonomy／interaction_checker.py，
# 只在「收到文字時」與「finalize 時」各自新增一層 orchestration：先把一則
# 訊息拆成多個 question clause，每個 clause 各自用既有分類工具判斷屬於
# 哪一種既有 action category，最後由 resolve_multi_question_answers()
# （見下方）依各自的 category 呼叫既有 handler／evidence 個別解答，
# interaction 子句只把「這句話」（不是整串多問題文字）送進既有 interaction
# 檢索，天生就不會被其他子句污染。
# ---------------------------------------------------------------------------

# Task B：只依明顯的問句／子句界線字元切割，不使用 GPT，也不對逗號、頓號
# 這類純粹語氣停頓字元做任何切割——避免把「我正在吃魚油，想問可以跟紅麴
# 一起吃嗎？」這種『陳述子句＋單一問句』誤切成失去主詞的破碎片段：這句話
# 從頭到尾只有一個終止符號（結尾的「？」），天生就只會產生一個 clause。
_QUESTION_CLAUSE_BOUNDARY_PATTERN = re.compile(r"[？?。；;\n]+")


def _is_actionable_question_clause(clause_text: str) -> bool:
    """Task B Stage 2：過濾純空白／只剩標點、沒有任何實質內容的片段。"""
    core = (clause_text or "").strip(" 　？?。；;\n").strip()
    return bool(core)


def split_user_questions(text: str) -> list[str]:
    """Task B：Deterministic-first 多問題拆分器。

    輸入「一天吃幾顆？有什麼要注意？有哪些成分？可以跟紅麴一起吃嗎」，
    依？/?/。/；/;/換行切割成 4 個 clause，每個 clause 保留原本的結尾
    標點（供顯示使用），純空白／無實質內容的片段會被濾掉。單一問句（沒有
    中途分隔符）固定回傳只有一個元素的清單，不強行拆解。
    """
    if not isinstance(text, str) or not text.strip():
        return []
    clauses: list[str] = []
    last_end = 0
    for match in _QUESTION_CLAUSE_BOUNDARY_PATTERN.finditer(text):
        segment = text[last_end:match.end()]
        last_end = match.end()
        if _is_actionable_question_clause(segment):
            clauses.append(segment.strip())
    tail = text[last_end:]
    if _is_actionable_question_clause(tail):
        clauses.append(tail.strip())
    return clauses


# Task C：多問題 orchestrator 內部統一使用的 action category 詞彙表——
# 完全重用既有 classify_intent()（MULTIMODAL_FINALIZE_INTENTS 範圍內的
# 查詢意圖）與既有 Recent Analysis Follow-up 的 _classify_follow_up_question()
# （warnings／ingredients／ingredients_full／sources／usage），只是把兩份
# 既有分類結果映射成同一套內部字串，不新增任何一個新的 global intent。
_INTENT_TO_MULTI_QUESTION_CATEGORY = {
    "interaction_query": "interaction",
    "usage_query": "usage",
    "effect_query": "effect",
    "registration_query": "registration",
    "product_query": "product",
    "health_food_query": "product",
    "ingredient_query": "ingredients",
    "safety_query": "warnings",
    "claim_analysis_query": "product",
}


def _resolve_multi_question_category(clause_text: str, intent: str | None = None) -> str:
    """Task C：把一個 question clause 對應到內部 action category。

    優先使用（已在收集階段算好、儲存於 question item 的）intent；沒有提供
    時才即時呼叫 classify_intent()。intent 沒有對應到任何既有查詢意圖
    （例如「有什麼要注意？」的 classify_intent() 結果是 "general"，沒有
    命中任何關鍵字）時，才 fallback 用既有 Recent Analysis Follow-up 的
    _classify_follow_up_question()——這是 ticket 明確要求的作法：不新增
    warning_query 這類新 intent，直接重用既有 warning follow-up handler
    涵蓋的分類。兩者都判斷不出來才回傳 "general"（維持既有『資訊不足』
    保守呈現，不臆測使用者想問什麼）。
    """
    resolved_intent = intent if intent is not None else classify_intent(clause_text)
    category = _INTENT_TO_MULTI_QUESTION_CATEGORY.get(resolved_intent or "")
    if category:
        return category
    followup_kind = _classify_follow_up_question(clause_text)
    if followup_kind:
        return followup_kind
    return "general"


def _run_speech_analysis_and_push(user_id: str | None, message_id: str) -> None:
    """背景工作：下載使用者傳送的語音、跑完整分析流程，最後推播結果。

    Task 8：pending bundle 存在時，語音轉文字成功且是明確查詢意圖才會
    finalize；STT 失敗／空白，或轉出文字但不是明確查詢意圖，一律不
    finalize，請使用者再說一次或改用文字（不自行猜測語音真正想問什麼）。
    """
    try:
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        audio_path = LINE_DEMO_INPUT_DIR / f'line_audio_{timestamp}.m4a'
        saved_audio_path = download_line_message_content(message_id, audio_path)

        pipeline_result = analyze_user_speech(str(saved_audio_path))

        active_bundle = pending_multimodal_bundle.get_active_bundle_for_owner(user_id) if user_id else None
        if active_bundle is not None:
            _handle_multimodal_speech_result(user_id, pipeline_result, active_bundle)
            return

        intent = _resolve_speech_intent(pipeline_result)
        _push_pipeline_report_with_intent(user_id, pipeline_result, intent, allow_speech_candidate_recovery=True)
    except Exception as exc:
        print('語音分析時發生錯誤：', exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


def _handle_multimodal_speech_result(user_id: str, pipeline_result: dict, bundle: dict) -> None:
    """Round B.1 Task 4／16：pending bundle 存在時收到語音轉出的文字，行為
    與 _handle_multimodal_text_message() 對齊——明確查詢意圖只記下問題，
    不自動 finalize，一樣要跑過既有 text semantic extraction（不只是
    classify_intent()），否則語音問題裡的成分實體（例如「紅麴」）一樣會在
    finalize 階段消失（見 _extract_question_semantic_entities()）。"""
    transcript = _extract_pipeline_analysis_text(pipeline_result)
    if not transcript:
        push_text(user_id, MULTIMODAL_SPEECH_UNCLEAR_MESSAGE)
        return
    intent = classify_intent(transcript)
    if intent not in MULTIMODAL_FINALIZE_INTENTS:
        # 轉出文字了，但不是明確查詢意圖：視同一般補充說明（與文字訊息同一套
        # 判斷結果，不另外複製一套語音專用規則）。
        pending_multimodal_bundle.append_supplemental_text(bundle, transcript)
        push_text(user_id, MULTIMODAL_SUPPLEMENTAL_TEXT_MESSAGE)
        return
    pending_multimodal_bundle.set_question(bundle, text=transcript, input_type="speech", intent=intent)
    item_count = len(bundle.get("items") or [])
    push_flex(
        user_id,
        "已記下您的問題",
        build_multimodal_question_recorded_flex(transcript, item_count, bundle["bundle_id"]),
    )


# Task 22：只有這三種「宣稱已驗證產品身分」的意圖，遇到 identity_conflicts
# 才需要改用誠實的「不一致」提示，取代原本看似精確的查詢結果；
# interaction_query／effect_query／ingredient_query／safety_query／
# claim_analysis_query 仍是以成分為主的分析，不因品牌／產品名稱不一致而
# 失去意義，維持既有 report_fn／flex_fn 走法。
MULTIMODAL_IDENTITY_SENSITIVE_INTENTS = {"registration_query", "product_query", "health_food_query"}


def _extract_question_semantic_entities(question_text: str | None) -> dict:
    """Round B.1 Task 14／16：Pending Bundle 的問題（文字或語音轉出的文字）
    必須沿用既有 text semantic extraction（analyze_user_text_or_link()，
    include_knowledge_retrieval=False 只做語意萃取、不重複查一次知識庫），
    不能只做 classify_intent()——否則問題裡的成分實體（例如「這個跟紅麴
    一起吃可以嗎？」的「紅麴」）在 finalize 階段會整個消失（見 Section 0
    問題 D）。

    沒有問題文字，或語意萃取本身失敗（例如 OpenAI 逾時），安全降級回傳
    全空結構，不得讓例外往外逃逸中斷整個 finalize 流程。
    """
    empty = {"products": [], "brands": [], "ingredients": []}
    if not question_text or not question_text.strip():
        return empty
    try:
        question_pipeline_result = analyze_user_text_or_link(question_text, include_knowledge_retrieval=False)
    except Exception as exc:
        print("多圖分析問題語意萃取時發生錯誤：", type(exc).__name__)
        return empty
    _, entities = extract_label_information_and_entities(question_pipeline_result)
    return {
        "products": _dedupe_evidence_list(entities.get("products")),
        "brands": _dedupe_evidence_list(entities.get("brands")),
        "ingredients": _dedupe_evidence_list(entities.get("ingredients")),
    }


# Round B.2 Task 6／7：純指示代名詞（deictic reference）——指向目前 bundle
# 的產品本身，不是使用者提出的新產品名稱，永遠不得成為 product_name／
# brand_name 或 Product Retrieval 查詢字串。
_DEICTIC_PRODUCT_TERMS = {"這個", "這款", "它", "該產品", "這項產品", "這款產品", "這個產品"}


def _strip_deictic_reference(text: str | None) -> str:
    """真實 LINE E2E 發現：使用者問「這個有登記嗎」時，registration_query
    的完整品名 fallback（report_agent.derive_registration_fallback_product_query()）
    會在既有結構化查詢 not_found 時，把「去除查詢語氣詞彙後的原始問句」
    當作全新的 product_name 重新查一次——這個既有機制原本是為了處理
    「單純文字輸入、完全沒有辨識出品牌／品名」的情境，但 Bundle 的問題
    文字（例如「這個有登記嗎」）去除語氣詞彙後往往只剩下純指示代名詞
    「這個」，被當成一個從未出現過的新產品名稱送去查詢，等於用垃圾字串
    覆蓋掉圖片已經正確辨識出的產品身分。

    這裡在問句「開頭」就是純指示代名詞時直接回傳空字串，讓
    derive_registration_fallback_product_query() 既有的
    `if not fallback_query: return` 提早結束、不觸發這次多餘且錯誤的查詢
    ——不修改該函式本身，只是不讓 Bundle 把指示代名詞問句送進它的輸入來源
    （見 _build_pipeline_result_from_merged_stage() 的 safe_original_text）。
    句子開頭不是指示代名詞時原樣保留，讓使用者真的另外提到一個新產品名稱
    的情境（Task 8 Priority 2）仍可被既有 fallback 機制使用。
    """
    if not isinstance(text, str):
        return ""
    stripped = text.strip()
    if not stripped:
        return ""
    for term in _DEICTIC_PRODUCT_TERMS:
        if stripped == term or stripped.startswith(term):
            return ""
    return stripped


# Professor Release Round B.2.9 Task B：B.2.8 只在句子含有 _DEICTIC_PRODUCT_TERMS
# 這 3 種指示代名詞時才把 effect_query 導回 health_food_query，但真實使用者
# 常常不用「這個／這款／它」，而是直接省略主詞問「這算是保健食品嗎？功效是
# 什麼」「那功效呢」「有什麼效果」——這裡刻意不新增一套 intent taxonomy，
# 只補一份更廣的、依賴上下文的問句 pattern，供同一個 routing 判斷點使用。
_CONTEXTUAL_PRODUCT_EFFECT_QUESTION_PATTERNS = [
    re.compile(r"保健食品嗎"),
    re.compile(r"功效是什麼"),
    re.compile(r"有什麼功效"),
    re.compile(r"是做什麼的"),
    re.compile(r"那功效呢"),
    re.compile(r"有什麼效果"),
    re.compile(r"效果(?:如何|怎樣)"),
    re.compile(r"是什麼(?:產品|東西)"),
]


def _question_introduces_new_entity_beyond_bundle(merged: dict, pipeline_result: dict) -> bool:
    """Round B.2.9 Task B：追問句子是否另外點名了一個 bundle 本身沒有的
    具體成分／產品（例如「紅麴的功效是什麼」其實在問紅麴，不是在問這個
    bundle 的產品本身）。沿用 _build_pipeline_result_from_merged_stage()
    已經算好、union 過問題實體的 entities（見該函式 docstring），不重複
    呼叫語意萃取，只要新增的項目都已經是 bundle 自己的品牌／品名／主要
    成分，就不算「另外點名」。
    """
    entities = (pipeline_result.get("combined_semantic_result") or {}).get("entities") or {}
    combined = _dedupe_evidence_list(
        list(entities.get("ingredients") or []) + list(entities.get("products") or [])
    )
    bundle_own = _dedupe_evidence_list(
        list(merged.get("active_or_key_ingredients") or [])
        + list(merged.get("product_candidates") or [])
        + list(merged.get("brand_candidates") or [])
    )
    bundle_own_normalized = {v.strip().lower() for v in bundle_own if isinstance(v, str) and v.strip()}
    for item in combined:
        if isinstance(item, str) and item.strip() and item.strip().lower() not in bundle_own_normalized:
            return True
    return False


def _is_contextual_product_level_question(
    question_text: str | None, merged: dict, pipeline_result: dict
) -> bool:
    """Round B.2.9 Task B：是否有充分理由把這句追問視為在問「目前這個產品
    本身」，而不是在問某個成分作用——只有本身就是指示代名詞（既有
    _DEICTIC_PRODUCT_TERMS），或符合上方更廣的依賴上下文問句 pattern、且
    沒有另外點名 bundle 之外的具體成分／產品時，才回傳 True。呼叫端仍需
    另外確認 has_bundle_product_identity（見呼叫處），這裡只判斷句子本身。
    """
    text = (question_text or "").strip()
    if not text:
        return False
    if any(term in text for term in _DEICTIC_PRODUCT_TERMS):
        return True
    if not any(pattern.search(text) for pattern in _CONTEXTUAL_PRODUCT_EFFECT_QUESTION_PATTERNS):
        return False
    return not _question_introduces_new_entity_beyond_bundle(merged, pipeline_result)


def _build_bundle_question_interaction_scope(merged: dict, question_entities: dict) -> dict:
    """Round B.2 Task 10／12：把「bundle 已知的成分／產品」（來自圖片）與
    「使用者在問題裡明確提到的另一項成分／產品」，轉成結構化的
    bundle_question_interaction_scope，明確標出 requested_pair_items，不再
    只是把問題實體 append 進一個籠統的 ingredients 清單、間接依賴
    interaction_checker.py 的 raw_text regex clause 比對剛好命中原始問句
    措辭（原始問句可能只講「這個跟紅麴一起吃可以嗎」，「這個」不是該
    classifier 認得的具體詞彙）。

    只取 bundle 端「一個」代表性的成分（優先 active_or_key_ingredients 的
    第一項，通常是最主要的機能成分；完全沒有成分資料時退回
    merged_product_identity）作為 anchor，與問題端明確提到的項目配對——
    不對產品標示上所有成分做笛卡兒積（Task 12 明確禁止），也不建立任何
    新的 alias dictionary（既有 ENTITY_ALIASES／LocalCsvAdapter 的別名比對
    完全不變，這裡只負責組出「要問哪兩個東西」）。
    """
    bundle_items = _dedupe_evidence_list(merged.get("active_or_key_ingredients") or [])
    if not bundle_items and merged.get("merged_product_identity"):
        bundle_items = [merged["merged_product_identity"]]
    question_items = _dedupe_evidence_list(
        list(question_entities.get("ingredients") or []) + list(question_entities.get("products") or [])
    )
    requested_pair_items: list[str] = []
    if bundle_items and question_items:
        anchor = bundle_items[0]
        requested_pair_items = _dedupe_evidence_list([anchor] + question_items)
    return {
        "bundle_items": bundle_items,
        "explicit_question_items": question_items,
        "requested_pair_items": requested_pair_items,
    }


# ---------------------------------------------------------------------------
# Professor Release Round B.3 Task F／G／H：Multi-question Finalize
# Orchestrator——每一種 category 各自重用既有 handler／evidence，不建立新
# 的 AI Risk Engine，也不修改 interaction_checker.py／HAS_EFFECT／Product
# Retrieval 核心。
# ---------------------------------------------------------------------------

MULTI_QUESTION_INSUFFICIENT_TEXT = "目前從這次提供的資料中還無法確認。"
# Task N：與既有 report_agent.INTERACTION_QUERY_NO_EVIDENCE_MESSAGE 用詞
# 刻意不同——那句提到「資料庫」，Task O 明確要求 multi-question 主卡不得
# 暴露內部技術用語／來源名稱，這裡改用使用者能理解的措辭。
MULTI_QUESTION_INTERACTION_NOT_FOUND_TEXT = "目前沒有找到可直接確認的交互作用資料；不代表一定沒有風險。"


def _build_interaction_scoped_semantic_result(merged: dict, clause_text: str) -> dict:
    """Task G（本輪最重要的 correctness fix）：把多問題文字中『真正屬於
    這個 interaction 子句』的語意結果單獨組出來，結構與
    _build_pipeline_result_from_merged_stage() 的 combined_semantic_result
    完全一致，唯一差異是 raw_content.text／entities 只吃這一句話
    （clause_text），不是整串多問題原文——這樣既有 run_knowledge_retrieval()
    ／interaction_checker.py（完全不修改）天生就不會被同一則訊息裡的其他
    子句（一天吃幾顆／有什麼要注意／有哪些成分）污染，也不需要重新發明
    pair classifier。
    """
    question_entities = _extract_question_semantic_entities(clause_text)
    question_ingredient_like = _dedupe_evidence_list(
        list(question_entities["ingredients"]) + list(question_entities["products"])
    )
    label_information = {
        "product_name": merged.get("merged_product_identity"),
        "brand_name": merged.get("merged_brand_identity"),
        "ingredients": merged.get("ingredients"),
        # Task H：只用 bundle 本身的 active_or_key_ingredients，這裡刻意
        # 不 union 問題端實體——同一原則見
        # _build_pipeline_result_from_merged_stage() 的完整說明。
        "active_or_key_ingredients": list(merged.get("active_or_key_ingredients") or []),
        "usage": merged.get("usage"),
        "net_content": merged.get("net_content"),
        "warnings": merged.get("warnings"),
        "allergen_info": merged.get("allergens"),
    }
    entities = {
        "products": _dedupe_evidence_list(
            list(merged.get("product_candidates") or []) + question_entities["products"]
        ),
        "brands": list(merged.get("brand_candidates") or []),
        # 這裡 union 是安全的：entities.ingredients 只用於知識庫查詢的
        # subjects／objects 建構，不是「本產品成分」的顯示來源（那一律讀
        # label_information.active_or_key_ingredients，見上方），紅麴只會
        # 出現在這裡、只影響 interaction 檢索，不會污染到 Task H 要保護的
        # 產品成分顯示。
        "ingredients": _dedupe_evidence_list(
            list(merged.get("active_or_key_ingredients") or []) + question_ingredient_like
        ),
    }
    return {
        "label_information": label_information,
        "entities": entities,
        "claims": [],
        "evidence_mentions": [],
        "raw_content": {"text": clause_text},
    }


def _resolve_interaction_question_answer(
    merged: dict, product_retrieval_stage: dict, clause_text: str
) -> dict:
    """Task G：重用既有 generate_interaction_report()，產生與單一問題
    「這個可以跟紅麴一起吃嗎？」完全相同語意的結論與 severity 呈現。"""
    scoped_semantic_result = _build_interaction_scoped_semantic_result(merged, clause_text)
    try:
        knowledge_result = run_knowledge_retrieval(semantic_input=scoped_semantic_result, save_outputs=False)
        knowledge_retrieval_stage = {
            "enabled": True,
            "status": knowledge_result.get("knowledge_status", "unavailable"),
            "result": knowledge_result,
            "error": None,
        }
    except Exception as exc:
        print("多問題 interaction 子句查詢時發生錯誤：", type(exc).__name__)
        traceback.print_exc()
        knowledge_retrieval_stage = {
            "enabled": True,
            "status": "failed",
            "result": None,
            "error": {"type": type(exc).__name__},
        }

    scoped_pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"text": clause_text},
        "combined_semantic_result": scoped_semantic_result,
        "product_retrieval_stage": product_retrieval_stage,
        "knowledge_retrieval_stage": knowledge_retrieval_stage,
    }
    report = generate_interaction_report(scoped_pipeline_result)
    interaction_warnings = report.get("interaction_warnings") or []
    if interaction_warnings:
        top = interaction_warnings[0]
        symptom_or_reason = str(top.get("symptoms") or top.get("description") or "").strip()
        lines = [
            f"{report.get('conclusion_emoji', '🔴')} {report.get('conclusion_text', '')}".strip(),
            f"系統資料顯示「{top.get('subject', '')}」與「{top.get('object', '')}」"
            + (f"可能{symptom_or_reason}。" if symptom_or_reason else "有搭配疑慮。"),
        ]
        status = "found"
    else:
        lines = [MULTI_QUESTION_INTERACTION_NOT_FOUND_TEXT]
        status = "insufficient"
    return {
        "status": status,
        "lines": lines,
        "interaction_context_status": report.get("interaction_context_status"),
        "assessed_interactions": interaction_warnings,
    }


def _resolve_usage_question_answer(merged: dict) -> dict:
    """Task F：怎麼吃——重用既有 label_usage／usage evidence（Round B.2.6
    已合併過的 Primary usage 文字），不重新分析、不臆造劑量。

    Release Acceptance Fix RA-1 Task F：整段用法文字若只是攝取上限敘述
    （見 is_usage_text_maximum_limit_only()），不得直接用「包裝標示：X」
    帶過，必須明確澄清這是上限、不是建議量。
    """
    usage = merged.get("usage")
    if merged.get("usage_conflict") or not usage:
        return {"status": "insufficient", "lines": []}
    if is_usage_text_maximum_limit_only(usage):
        lines = [
            f"目前包裝只辨識到：「{usage}」。",
            "這是攝取上限，不是建議每天吃到這個數量。目前沒有辨識到明確的每日建議攝取量。",
        ]
    else:
        lines = [f"包裝標示：{usage}"]
    if merged.get("usage_secondary_note"):
        lines.append(str(merged["usage_secondary_note"]))
    return {"status": "found", "lines": lines}


def _resolve_warnings_question_answer(merged: dict) -> dict:
    """Task F：要注意什麼——重用既有 label_warnings＋allergen_info。"""
    warnings_list = _dedupe_evidence_list(merged.get("warnings"))
    allergens = _dedupe_evidence_list(merged.get("allergens"))
    lines: list[str] = []
    if warnings_list:
        lines.append("；".join(warnings_list[:3]))
    if allergens:
        lines.append("過敏原：" + "、".join(allergens[:3]))
    if not lines:
        return {"status": "insufficient", "lines": []}
    return {"status": "found", "lines": lines}


def _resolve_ingredients_question_answer(merged: dict) -> dict:
    """Task F／H：有哪些成分——只用 bundle 本身的 active_or_key_ingredients
    （產品標示上真正的成分），絕對不 union 任何 interaction question 的
    query target（例如「紅麴」），避免多問題 merge 反過來污染產品成分
    顯示。"""
    ingredients = _dedupe_evidence_list(merged.get("active_or_key_ingredients"))
    if not ingredients:
        return {"status": "insufficient", "lines": []}
    return {"status": "found", "lines": [f"主要成分：{'、'.join(ingredients[:6])}"]}


def _resolve_effect_question_answer(merged: dict, clause_text: str) -> dict:
    """Task F：作用查詢——重用既有 Ingredient → HAS_EFFECT 檢索。查詢對象
    優先使用這句話另外點名的成分／產品（例如「葉黃素有什麼作用」），
    沒有另外點名時才用 bundle 自己的主要成分（anchor）。"""
    question_entities = _extract_question_semantic_entities(clause_text)
    named = list(question_entities.get("ingredients") or []) + list(question_entities.get("products") or [])
    bundle_own = _dedupe_evidence_list(merged.get("active_or_key_ingredients"))
    target = next((item for item in named if item not in bundle_own), None)
    if not target:
        target = bundle_own[0] if bundle_own else merged.get("merged_product_identity")
    if not target:
        return {"status": "insufficient", "lines": []}
    try:
        effect_result = run_ingredient_effect_retrieval(target)
    except Exception as exc:
        print("多問題 effect 子句查詢時發生錯誤：", type(exc).__name__)
        return {"status": "insufficient", "lines": []}
    effects = effect_result.get("effects") or []
    if effect_result.get("status") == "found" and effects:
        names = [item.get("name") for item in effects if isinstance(item, dict) and item.get("name")][:3]
        return {"status": "found", "lines": [f"「{target}」：{ '、'.join(names) }"]}
    return {
        "status": "insufficient",
        "lines": [f"目前系統知識庫尚未收錄足夠的「{target}」相關作用資訊。"],
    }


def _resolve_product_question_answer(pipeline_result: dict, category: str) -> dict:
    """Task F：產品資訊／許可查詢——重用既有已計算好、bundle 共用的
    product_retrieval_stage，不重新查詢一次。"""
    stage = pipeline_result.get("product_retrieval_stage") or {}
    if stage.get("status") == "found":
        product = stage.get("product") or {}
        license_no = product.get("license_no") or product.get("health_food_permit_number")
        line = "已在官方登記資料中查詢到這項產品的資料。"
        if license_no:
            line += f"許可字號：{license_no}。"
        return {"status": "found", "lines": [line]}
    return {
        "status": "insufficient",
        "lines": ["目前沒有在官方登記資料中查到相符紀錄，這不代表產品違法。"],
    }


_MULTI_QUESTION_CATEGORY_TITLES = {
    "usage": "怎麼吃",
    "warnings": "要注意什麼",
    "ingredients": "有哪些成分",
    "ingredients_full": "完整成分",
    "effect": "作用",
    "product": "產品資訊",
    "registration": "許可查詢",
    "sources": "資料來源",
}


def resolve_multi_question_answers(pipeline_result: dict, merged: dict, questions: list[dict]) -> list[dict]:
    """Task F：把 bundle.questions[] 逐一解答，每一題各自使用既有
    handler／evidence，一題資料不足不影響其他題（Task N）。回傳的每一筆
    answer 都是純資料（dict），呈現層（templates.build_multi_question_summary_flex()）
    只負責排版，不在這裡組任何 Flex 結構。
    """
    answers: list[dict] = []
    for question in questions:
        clause_text = question.get("text") or ""
        category = _resolve_multi_question_category(clause_text, question.get("intent"))

        if category == "usage":
            result = _resolve_usage_question_answer(merged)
        elif category == "warnings":
            result = _resolve_warnings_question_answer(merged)
        elif category in ("ingredients", "ingredients_full"):
            result = _resolve_ingredients_question_answer(merged)
        elif category == "interaction":
            result = _resolve_interaction_question_answer(
                merged, pipeline_result.get("product_retrieval_stage") or {}, clause_text
            )
        elif category == "effect":
            result = _resolve_effect_question_answer(merged, clause_text)
        elif category in ("product", "registration"):
            result = _resolve_product_question_answer(pipeline_result, category)
        else:
            result = {"status": "insufficient", "lines": []}

        lines = result.get("lines") or [MULTI_QUESTION_INSUFFICIENT_TEXT]
        title = _MULTI_QUESTION_CATEGORY_TITLES.get(category) or _limit_text_for_title(clause_text)
        answers.append(
            {
                "question_id": question.get("question_id"),
                "text": clause_text,
                "category": category,
                "title": title,
                "status": result.get("status", "insufficient"),
                "lines": lines,
                "interaction_context_status": result.get("interaction_context_status"),
                "assessed_interactions": result.get("assessed_interactions"),
            }
        )
    return answers


def _limit_text_for_title(text: str, limit: int = 20) -> str:
    stripped = (text or "").strip().rstrip("？?。；;")
    return stripped[:limit]


_OFFICIAL_IDENTIFIER_TYPES = ("health_food_permit_candidate", "registration_candidate")


def _select_recognized_package_identifier(package_identifiers: list) -> dict | None:
    """Round B.2.1 Task 9：只有明確帶有官方 context 的候選
    （health_food_permit_candidate／registration_candidate）才可以拿去做
    official lookup；unknown_package_identifier（普通 No./批號/lot/製造
    編號）一律不用，不得自動宣稱官方（Section 7）。多筆候選時取
    source_index 最小（最早出現、通常是正面／主要標示位置）的那一筆，不做
    任何模糊挑選。
    """
    candidates = [
        item
        for item in (package_identifiers or [])
        if isinstance(item, dict) and item.get("identifier_type") in _OFFICIAL_IDENTIFIER_TYPES
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda item: item.get("source_index") if item.get("source_index") is not None else 0)
    return candidates[0]


def _try_official_identifier_lookup(merged: dict) -> dict | None:
    """Round B.2.1 Task 9：Product Retrieval Priority 1——包裝辨識到明確的
    官方 context 字號候選時，先用既有的「精確字號查詢」
    （run_exact_product_ingredient_enrichment()，內部
    _tfda_exact_lookup()／_neo4j_exact_lookup() 本來就支援
    permit_number-only 精確查詢，見 `if permit_number:` 分支——不需要
    product_name／applicant 也能查，不修改 Neo4j／TFDA 任何查詢邏輯本身），
    不做任何 fuzzy match；沒有候選、或候選查無資料時，回傳 None，呼叫端
    fallback 回既有的 brand+product 查詢（Priority 2）。
    """
    candidate = _select_recognized_package_identifier(merged.get("package_identifiers"))
    if candidate is None:
        return None
    try:
        result = run_exact_product_ingredient_enrichment(
            permit_number=candidate["normalized_value"],
            product_name=merged.get("merged_product_identity") or "",
            applicant=merged.get("merged_brand_identity"),
        )
    except Exception as exc:
        print("多圖分析 finalize 時官方字號查詢發生錯誤：", type(exc).__name__)
        return None
    if result.get("status") != "found":
        return None
    # Task 10：真的比對到官方資料時，這個候選才能升級成
    # "officially_matched"，供 user-facing 措辭區分「包裝標示字號」與
    # 「官方許可／登記字號」（見 report_agent／templates 對應的顯示邏輯）。
    matched_identifier = {**candidate, "verification_status": "officially_matched"}
    return {
        "status": "found",
        "source": result.get("selected_source"),
        "product": result.get("product"),
        "query": {
            "brand_name": merged.get("merged_brand_identity"),
            "product_name": merged.get("merged_product_identity"),
        },
        "attempted_sources": result.get("sources_attempted") or [],
        "match_basis": result.get("match_basis"),
        "matched_package_identifier": matched_identifier,
    }


# ---------------------------------------------------------------------------
# Professor Release Round B.3.1 Task C／D：Safe Product Name Variant Matching。
#
# 唯讀盤木稽核已確認真實案例根因：production Neo4j 確實收錄「澳佳寶 三倍
# 濃縮深海魚油 膠囊食品」（SupplementProduct，license_no=1086026824，
# name_en="BLACKMORES OMEGA TRIPLE FISH OIL"，applicant="台灣百麗康美股份
# 有限公司"），但 (1) OCR 中文名稱「澳佳寶三倍濃縮魚油」缺少「深海」二字，
# CONTAINS 比對不到 name_zh；(2) 即使改用完整英文品名精確命中，既有
# find_supplement_product() 的 _brand_matches(applicant, brand_name) 後
# 過濾仍會擋下——「澳佳寶」「BLACKMORES」是包裝上的口語商標，官方登記的
# 申請商全銜「台灣百麗康美股份有限公司」與其完全不同字面，沒有既有別名
# 紀錄就一律判定不符。這是 retrieval matching bug，不是 production
# coverage gap（唯讀查詢已直接確認資料存在）。
#
# 這裡刻意不修改 find_supplement_product()／_brand_matches()／Neo4j Cypher
# 查詢本身（避免影響其他既有依賴嚴格品牌核對的呼叫端），也不新增
# matches[0] 這種沒有依據的擇一行為：完全重用既有 run_product_retrieval()
# （簽章不變，向後相容所有既有測試的 2-arg mock）與既有
# retrieve_product_info() 內的 _select_found_or_ambiguous()（exact-normalized
# -match 才會在多筆候選時判定 found，否則 confirmation_required），只是
# 依序嘗試多個 product_name 候選（例如同時有中文與英文品名），且在「品牌
# ＋候選品名」查無資料時，才額外嘗試「不帶品牌」重新查詢——product_name
# 本身若已經是完整、精確的品名字串，CONTAINS＋既有 exact-match 安全機制
# 已經足夠，不需要再靠品牌確認；如果因此查到多筆不同商品，既有邏輯本來
# 就會回 confirmation_required，不會自行擇一。
# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance — Official Retrieval Consistency Defect A。
#
# 根因（本輪 A1 追蹤結果，跟上一輪台糖 noisy-superstring 案例的根因不同）：
#
# 這次語意萃取把品牌／品名乾淨地分開了（brand_name="台糖（台糖）"，
# product_name="精選魚油膠囊（精選魚油膠囊）"），但兩邊字尾都被加上一段
# 「顯示用途」的重複括號附註。_normalize_identity_text() 只會把括號符號
# 本身剝掉、不會把括號「內容」一起移除，所以「精選魚油膠囊（精選魚油
# 膠囊）」正規化後變成「精選魚油膠囊精選魚油膠囊」（頭尾重複黏在一起），
# 這個字串本身：
#   (1) 直接送進 Tier 2/3 的 forward CONTAINS（要求官方品名包住候選字串）
#       一定失敗——官方品名「台糖精選魚油膠囊」不可能包住一個更長、還
#       重複兩次品名的字串。
#   (2) 也不會被上一輪新增的 Tier 5b（OCR Superstring Recovery）攔截到，
#       因為 Tier 5b 的分詞（_tokenize_for_superstring_recovery()）是用
#       空白／標點切詞，這個字串裡完全沒有空白，會被當成「只有一個片段」
#       整串跳過（見該函式 len(tokens) < 2 的 early return）。
#   (3) 即使 Tier 5b 真的有機會執行，用「精選魚油膠囊」去反向比對，也還
#       是缺了「台糖」這個品牌字——product_name candidate 本身從頭到尾就
#       沒有包含品牌文字，Tier 5b 處理的是「候選字串裡塞了多餘裝飾文字」
#       的情境，不是「品牌與品名被正確拆成兩個獨立欄位、需要重新組合」
#       的情境，兩者是不同的根因，不能套用同一個修法。
#
# 因此真正需要的修正分兩層：
#   A2：候選字串本身要先安全展開「X（X）」這類冗餘括號附註（也適用於
#       「Choice Fish Oil（精選魚油）」這種中英對照，括號內外都可能是
#       有用的候選），得到乾淨的「精選魚油膠囊」候選——只是「多給」保守
#       候選，不覆蓋、不刪除原始候選字串本身。
#   A3：品牌與品名被正確拆開時，額外組出「品牌＋品名」的組合候選（例如
#       「台糖」＋「精選魚油膠囊」＝「台糖精選魚油膠囊」），讓它直接命中
#       既有 Tier 2/3 的 exact-normalized-match 安全機制——不需要修改
#       resolve_product_identity_universal()／Tier 5b 本身，也不建立第二
#       套比對引擎，完全沿用 run_product_retrieval() 既有的 CONTAINS＋
#       exact-match 安全網。
# ---------------------------------------------------------------------------

_TRAILING_PARENTHETICAL_PATTERN = re.compile(r"^(.*?)[（(]([^（）()]+)[）)]$")


def _expand_parenthetical_identity_variants(text: str | None) -> list[str]:
    """A2：把「OUTER（INNER）」這種尾端括號附註展開成保守的額外候選——
    OUTER（括號外文字）與 INNER（括號內文字）都可能是可用的官方查詢
    候選，不論括號內容是冗餘重複（「台糖（台糖）」→「台糖」）還是中英
    對照（「Choice Fish Oil（精選魚油）」→「Choice Fish Oil」／
    「精選魚油」）。只回傳「額外多出來」的候選，不動原始字串本身，呼叫端
    自行決定要不要把原始字串也留著一起嘗試。
    """
    stripped = (text or "").strip()
    if not stripped:
        return []
    match = _TRAILING_PARENTHETICAL_PATTERN.match(stripped)
    if not match:
        return []
    outer = match.group(1).strip()
    inner = match.group(2).strip()
    variants: list[str] = []
    if outer and outer != stripped:
        variants.append(outer)
    if inner and inner != outer and inner != stripped:
        variants.append(inner)
    return variants


def _expand_identity_candidates(raw_candidates: list[str]) -> list[str]:
    """對每個候選字串各自展開括號變體（見上方說明），保留原始候選字串
    （放在該候選自己的展開結果最前面），去重後回傳。"""
    expanded: list[str] = []
    for candidate in raw_candidates:
        if not candidate:
            continue
        expanded.append(candidate)
        expanded.extend(_expand_parenthetical_identity_variants(candidate))
    return list(dict.fromkeys(name for name in expanded if name))


def _debug_identity_recovery_candidates(
    raw_brand: str | None, cleaned_brand: str | None, raw_candidates: list[str], final_candidates: list[str]
) -> None:
    """A6：Targeted Observability——不印完整 pipeline_result／原始 OCR
    全文，只印這次身分回復實際用到的候選字串本身（產品名稱不是機密資訊，
    也不是使用者個資），方便稽核「為什麼查不到」。
    """
    print(
        f"[identity_recovery] raw_brand={raw_brand!r} normalized_brand={cleaned_brand!r} "
        f"raw_candidates={raw_candidates!r} final_candidates={final_candidates!r}"
    )


def _debug_identity_recovery_result(strategy: str, result: dict | None) -> None:
    """A6：每個查詢策略（strict_with_brand／strict_without_brand／
    universal_resolver／fallback_not_found）結束時記錄最終狀態與（若唯一
    找到）比對到的官方品名，不印完整 product dict（避免洩漏過多欄位／
    造成 log 過長）。
    """
    status = (result or {}).get("status")
    product = (result or {}).get("product") or {}
    canonical_name = product.get("product_name") if status == "found" else None
    print(f"[identity_recovery] strategy={strategy} final_status={status} canonical_product={canonical_name!r}")


def _run_product_retrieval_with_name_variants(
    brand_name: str | None, product_name_candidates: list[str]
) -> dict:
    raw_candidates = [name for name in dict.fromkeys(product_name_candidates) if name]
    if not raw_candidates:
        return run_product_retrieval(brand_name=brand_name, product_name=None)

    # A2：先把每個候選字串的括號附註安全展開成保守的額外候選。
    expanded_product_candidates = _expand_identity_candidates(raw_candidates)

    # A3：品牌字串也做同樣的括號展開，取第一個展開結果當「正規化品牌」；
    # 沒有可展開的括號附註時，安全 fallback 為原始 brand_name。
    brand_variants = _expand_parenthetical_identity_variants(brand_name)
    cleaned_brand_name = brand_variants[0] if brand_variants else (brand_name or None)

    # A3：品牌與品名被語意萃取正確拆成兩個獨立欄位時，額外組出「品牌＋
    # 品名」組合候選（例如「台糖」＋「精選魚油膠囊」＝「台糖精選魚油
    # 膠囊」），讓它有機會直接命中既有 Tier 2/3 的 exact-normalized-match
    # 安全機制。組合候選排在最前面（比單獨的品名候選更具體、更不容易
    # 意外撞到其他不相關商品），降低「本來該精確找到，卻先被較籠統的
    # 候選撞到多筆而變成 confirmation_required」的風險。已經包含品牌字樣
    # 的候選不重複組合，避免產生「台糖台糖精選魚油膠囊」這種無意義候選。
    combined_candidates: list[str] = []
    if cleaned_brand_name:
        for product_candidate in expanded_product_candidates:
            if cleaned_brand_name in product_candidate:
                continue
            combined_candidates.append(f"{cleaned_brand_name}{product_candidate}")

    candidates = list(dict.fromkeys(combined_candidates + expanded_product_candidates))
    _debug_identity_recovery_candidates(brand_name, cleaned_brand_name, raw_candidates, candidates)

    for name in candidates:
        try:
            result = run_product_retrieval(brand_name=brand_name, product_name=name)
        except Exception as exc:
            print("多圖分析產品查詢（品牌＋候選品名）發生錯誤：", type(exc).__name__)
            continue
        if result.get("status") in ("found", "confirmation_required"):
            _debug_identity_recovery_result("strict_with_brand", result)
            return result

    if brand_name:
        for name in candidates:
            try:
                result = run_product_retrieval(brand_name=None, product_name=name)
            except Exception as exc:
                print("多圖分析產品查詢（不帶品牌）發生錯誤：", type(exc).__name__)
                continue
            if result.get("status") in ("found", "confirmation_required"):
                _debug_identity_recovery_result("strict_without_brand", result)
                return result

    # Final Real-LINE Acceptance Defect A：嚴格查詢（Tier 2/3 forward
    # CONTAINS，要求官方品名包住候選文字）全部 not_found 時，才用既有
    # Universal Resolver 做一次保守的身分回復——它額外含有 Tier 5b（反向
    # 嚴格比對候選文字是否唯一包住某筆官方品名），可以處理 OCR 把品牌全銜
    # ／贈品文字黏在官方品名前後、導致候選文字本身比官方品名還長的情況
    # （真實案例：官方「台糖精選魚油膠囊」，OCR 候選「青蓮 台糖 精選魚油
    # 膠囊」）。這不是另外一套比對引擎，完全重用
    # run_universal_product_identity_resolution()（Section 9-12 既有的
    # product-name-only Product Verification 路徑本來就在用同一個函式）。
    # 只有真的 found／confirmation_required 才覆蓋掉嚴格查詢的 not_found，
    # 查詢本身失敗（unavailable／skipped）不覆蓋，維持既有 not_found 措辭。
    try:
        recovered = run_universal_product_identity_resolution(
            candidates=candidates, brand_hint=cleaned_brand_name
        )
    except Exception as exc:
        print("多圖分析產品查詢（Universal Resolver 身分回復）發生錯誤：", type(exc).__name__)
        recovered = None
    if recovered and recovered.get("status") in ("found", "confirmation_required"):
        _debug_identity_recovery_result("universal_resolver", recovered)
        return recovered

    # 全部候選都沒找到，回傳「第一個候選＋品牌」的查詢結果，維持既有
    # attempted_sources／not_found 措辭一致，不憑空捏造。
    fallback_result = run_product_retrieval(brand_name=brand_name, product_name=candidates[0])
    _debug_identity_recovery_result("fallback_not_found", fallback_result)
    return fallback_result


def _build_pipeline_result_from_merged_stage(merged: dict) -> dict:
    """Task 21：把 merged_multimodal_stage 轉成既有 production pipeline 可以
    使用的 pipeline_result 形狀，盡量重用既有 retrieval／report_agent／
    templates，不寫平行的 MultiImageRiskEngine。

    Task 13／14／22：identity_conflicts 存在時，product_retrieval_stage
    直接標記 confirmation_required，不拿任一個衝突候選去查詢、假裝精確
    驗證到某個品牌。沒有衝突時，正常重用既有 run_product_retrieval()
    （brand_name／product_name 皆為 None 時，該函式本身就會回傳
    status="skipped"，不需要在這裡另外判斷）。

    Round B.1 Task 15／Round B.2.1 Task 15：問題裡的實體（例如「紅麴」）
    只 union 進 entities.ingredients／entities.products，確保知識庫查詢的
    subjects 清單（見
    knowledge_retrieval/src/query_builder.py::build_knowledge_query()，
    subjects 同時讀 label_information.active_or_key_ingredients 與
    entities.ingredients／entities.products 兩邊）不會漏掉問題裡提到的
    成分；但**不得**寫進 label_information.active_or_key_ingredients——
    那是「這個產品本身的主要成分」的權威欄位，「紅麴」是使用者問題裡的
    搭配對象，不是這罐魚油產品標示上的成分，混進去會讓 Ingredient Risk
    卡片把「紅麴」也顯示成「本產品的主要分析成分」（真實 LINE E2E 發現的
    污染問題）。「這個」代表目前 bundle 的產品本身，不需要額外處理——圖片
    辨識到的成分已經在 merged["active_or_key_ingredients"] 裡，只要問題
    實體有進到 entities.ingredients／products，interaction_checker.py 既有的
    cross-subject fallback（objects 是空、subjects≥2 項時，把全部 subjects
    互相配對比對）就會自然把「魚油」×「紅麴」配對起來，不需要修改
    interaction_checker.py 本身。
    """
    question_entities = _extract_question_semantic_entities(merged.get("question_text"))
    question_ingredient_like = _dedupe_evidence_list(
        list(question_entities["ingredients"]) + list(question_entities["products"])
    )
    # Task 10：結構化的 bundle target × explicit question pair，見
    # _build_bundle_question_interaction_scope() 的完整說明。
    interaction_scope = _build_bundle_question_interaction_scope(merged, question_entities)

    label_information = {
        "product_name": merged["merged_product_identity"],
        "brand_name": merged["merged_brand_identity"],
        "ingredients": merged["ingredients"],
        # Task 15：只用 bundle／圖片本身的 active_or_key_ingredients，不
        # union 問題實體——這個欄位是「本產品的主要成分」的權威來源，見
        # 上方 docstring 的完整說明。
        "active_or_key_ingredients": list(merged["active_or_key_ingredients"]),
        "usage": merged["usage"],
        "net_content": merged["net_content"],
        "warnings": merged["warnings"],
        "allergen_info": merged["allergens"],
    }
    entities = {
        "products": _dedupe_evidence_list(list(merged["product_candidates"]) + question_entities["products"]),
        "brands": merged["brand_candidates"],
        # 這裡刻意 union 問題實體——entities.ingredients 只用於知識庫查詢的
        # subjects 建構（query_builder.py），不是「本產品成分」的顯示來源，
        # 混入「紅麴」這類 question-side 項目在這裡是安全、且必要的（否則
        # 紅麴無法進入 interaction pair 比對）。
        "ingredients": _dedupe_evidence_list(list(merged["active_or_key_ingredients"]) + question_ingredient_like),
    }
    claims = [
        item.get("claim")
        for item in (merged.get("claims") or [])
        if isinstance(item, dict) and isinstance(item.get("claim"), dict)
    ]
    combined_semantic_result = {
        "label_information": label_information,
        "entities": entities,
        "claims": claims,
        "evidence_mentions": [],
        # Task 15：raw_content.text 用問題原文——讓知識庫查詢的 object 掃描
        # （見 query_builder.py::_find_object_terms_in_texts()）也能對到
        # 問題原文，與 text-only 輸入（analyze_user_text_or_link()）的既有
        # 行為一致。
        #
        # Round B.2 Task 11 的教訓：曾經嘗試改用「合成」的
        # 「A和B可以一起吃嗎？」句子取代問題原文，理論上更明確，但實際會
        # 引入新的錯誤——合成句子裡放的成分名稱（例如 anchor 選到
        # "Omega-3"）可能剛好是 ENTITY_ALIASES 裡另一個 canonical 詞彙
        # （例如「魚油」）的別名，而該 canonical 詞彙本身並沒有字面出現在
        # subjects 清單中，於是被 _find_object_terms_in_texts() 誤判成
        # objects，反而讓 pair_query 配對到錯誤的項目、assessed_interactions
        # 掉回 0。問題原文本身已經足夠（見 interaction_checker.py 既有的
        # cross-subject fallback：objects 為空、subjects≥2 時，把全部
        # subjects 互相配對），不需要、也不應該合成 raw_text。
        "raw_content": {"text": merged.get("question_text") or ""},
    }

    if merged["identity_conflicts"]:
        product_retrieval_stage = {
            "status": "confirmation_required",
            "source": None,
            "product": None,
            "query": {
                "brand_name": merged["merged_brand_identity"],
                "product_name": merged["merged_product_identity"],
            },
            "attempted_sources": [],
            "candidates": [],
            "message": "多張照片辨識到不一致的品牌或產品名稱，無法確認為單一產品。",
        }
    else:
        # Task 9：Priority 1——包裝上有明確官方 context 字號候選時，先試
        # 精確字號查詢，不做 fuzzy match；沒有候選或查無資料才 fallback
        # 回 Priority 2（既有 brand+product 查詢）。
        product_retrieval_stage = _try_official_identifier_lookup(merged)
        if product_retrieval_stage is None:
            try:
                # Round B.3.1 Task C／D：merged_product_identity 是這次
                # bundle 判斷出的主要顯示名稱；product_name_alternates 是
                # 同一張圖片上另外辨識到、但因為跟主要顯示名稱字面差異過大
                # （例如英文品名 vs 中文品名）而刻意不參與 identity conflict
                # 判斷的其他表述（見 multimodal_merge.merge_bundle_items()
                # 的完整說明）——查詢時兩者都要嘗試，否則像「BLACKMORES
                # OMEGA TRIPLE FISH OIL」這種只在候選清單裡、但精確命中
                # 官方資料的英文品名永遠沒有機會被查詢到。
                product_name_candidates = _dedupe_evidence_list(
                    [merged.get("merged_product_identity")] + list(merged.get("product_name_alternates") or [])
                )
                product_retrieval_stage = _run_product_retrieval_with_name_variants(
                    merged.get("merged_brand_identity"), product_name_candidates
                )
            except Exception as exc:
                print("多圖分析 finalize 時產品查詢發生錯誤：", type(exc).__name__)
                product_retrieval_stage = {
                    "status": "unavailable",
                    "source": None,
                    "product": None,
                    "query": {
                        "brand_name": merged["merged_brand_identity"],
                        "product_name": merged["merged_product_identity"],
                    },
                    "attempted_sources": [],
                    "message": "產品資料來源本次發生錯誤，暫時無法查證官方產品資料庫；語意萃取結果不受影響。",
                }

    # Task 21：重用既有 run_knowledge_retrieval()（與單一輸入 pipeline 完全
    # 同一套函式，不重新設計 Interaction engine／risk scoring），輸入用同一份
    # combined_semantic_result，讓 interaction_query／ingredient_query 等既有
    # 交互作用判斷邏輯可以直接沿用多圖合併後的成分資訊。
    try:
        knowledge_result = run_knowledge_retrieval(semantic_input=combined_semantic_result, save_outputs=False)
        knowledge_retrieval_stage = {
            "enabled": True,
            "status": knowledge_result.get("knowledge_status", "unavailable"),
            "result": knowledge_result,
            "error": None,
        }
    except Exception as exc:
        print("多圖分析 finalize 時知識庫查詢發生錯誤：", type(exc).__name__)
        knowledge_retrieval_stage = {
            "enabled": True,
            "status": "failed",
            "result": None,
            "error": {"type": type(exc).__name__, "message": str(exc)},
        }

    # tool_stage.analysis_text／original_input.text 只作為既有其他函式
    # （例如 registration_query 的完整品名 fallback、語音候選挽回、除錯
    # log）的 fallback 純文字欄位，不是 identity／ingredients 的權威來源
    # （那些一律來自上面已經 structured merge 過的 combined_semantic_result，
    # 見 multimodal_merge.py 的說明——這裡刻意不做 Task 11 禁止的
    # all_ocr_text 字串拼接當唯一 truth）。
    #
    # Round B.2 Task 6／7／8：真實 LINE E2E 發現，這個欄位如果直接放使用者
    # 問句原文（例如「這個有登記嗎」），report_agent.
    # derive_registration_fallback_product_query() 去除查詢語氣詞彙後往往
    # 只剩下純指示代名詞「這個」，會被 main.py::_attach_registration_
    # fallback_retrieval() 當成一個從未出現過的新產品名稱重新查詢，等於
    # 用垃圾字串覆蓋掉圖片已經正確辨識出的產品身分（Section C 已確認的
    # 真實 bug）。Priority 1：bundle 已有 image-derived identity 時，直接
    # 用該 identity（就算真的觸發 fallback 重試，也只是查到同一個身分，
    # 無害）；Priority 2：沒有 identity 時，把問句開頭的純指示代名詞去掉
    # （_strip_deictic_reference()），保留使用者真的另外提到的產品名稱；
    # 兩者都沒有才 fallback 回原始 OCR 文字拼接（既有行為，供除錯與其他
    # 用途使用）。
    resolved_identity_text = merged.get("merged_product_identity") or merged.get("merged_brand_identity")
    if resolved_identity_text:
        safe_original_text = resolved_identity_text
    else:
        safe_original_text = _strip_deictic_reference(merged.get("question_text")) or " ".join(
            item.get("raw_analysis_text", "")
            for item in (merged.get("source_items") or [])
            if item.get("raw_analysis_text")
        )

    return {
        "pipeline": {"input_type": "image"},
        "original_input": {
            "image_path": None,
            "multimodal_bundle_id": merged.get("bundle_id"),
            "text": safe_original_text,
        },
        "tool_stage": {"tool_name": "multimodal_bundle", "tool_result": {}, "analysis_text": safe_original_text},
        "combined_semantic_result": combined_semantic_result,
        "product_retrieval_stage": product_retrieval_stage,
        "knowledge_retrieval_stage": knowledge_retrieval_stage,
        # 額外附加，不影響既有 report_agent／templates 對 pipeline_result 既有
        # 欄位的讀取方式；供本輪 identity-conflict 呈現與除錯使用。
        "multimodal_bundle_stage": merged,
        # Task 10：供除錯／未來延伸使用；目前 interaction 判定實際生效的
        # 管道是上面 combined_semantic_result.raw_content.text（見
        # _build_pair_query_raw_text()），這裡是結構化紀錄本身。
        "bundle_question_interaction_scope": interaction_scope,
    }


HARD_CONFLICT_CONFIRM_DECLINE_TEXT = (
    "收到，不過目前照片辨識到的品名與成分差異很大。"
    "為避免把不同產品資料混在一起，我先不合併分析。"
    "請重新傳同一產品的照片。"
)


def _build_hard_conflict_source_summaries(merged: dict) -> list[str]:
    """Round B.2.3 Task 6：Hard Conflict 卡片「本次辨識」清單——逐張照片
    列出「照片 N：品牌 產品名稱」，不做任何跨照片合併，讓使用者一眼看出
    系統是依據什麼判斷這是兩個不同產品。
    """
    summaries: list[str] = []
    for item in merged.get("source_items") or []:
        label_info = item.get("label_information") or {}
        idx = item.get("source_index")
        photo_no = idx + 1 if isinstance(idx, int) else "?"
        brand = label_info.get("brand_name")
        product = label_info.get("product_name")
        parts = [p.strip() for p in (brand, product) if isinstance(p, str) and p.strip()]
        display = " ".join(parts) if parts else "本次未能辨識出明確名稱"
        summaries.append(f"照片 {photo_no}：{display}")
    return summaries


# Task I／J：主卡最多顯示 4 個問題，超過的部分透過
# view_more_question_answers postback 分頁查看，每頁一樣最多 4 題。
MULTI_QUESTION_PAGE_SIZE = 4


def _push_multi_question_summary(
    user_id: str,
    bundle_id: str,
    pipeline_result: dict,
    merged: dict,
    questions: list[dict],
) -> None:
    """Task F／I／J／K：len(questions) >= 2 時的一次性 compact 回答——每題
    重用既有 handler／evidence（resolve_multi_question_answers()），共用
    同一份 pipeline_result／Analysis Context，最後只送出一張 primary
    Flex，不逐題各送一張既有大卡。
    """
    answers = resolve_multi_question_answers(pipeline_result, merged, questions)

    # 沿用既有 generate_product_query_report() 取得 product_name／brand_name，
    # 供 Analysis Context 建立與「查看完整標示」「查看資料來源」等既有
    # postback 使用，不重新設計一套產品身分解析邏輯。
    report = generate_product_query_report(pipeline_result)
    analysis_id = _create_product_verification_analysis_context(
        pipeline_result,
        report,
        "product_query",
        user_id,
        extra_fields={
            # Task K：只存精簡的問題快照與已經算好的答案，不重複整份 OCR
            # 原文，也不建立任何一般性長期聊天記憶——這筆 context 跟既有
            # Product Verification 一樣受同一套 TTL／owner isolation 保護。
            "question_items": [
                {
                    "question_id": question.get("question_id"),
                    "text": question.get("text"),
                    "intent": question.get("intent"),
                }
                for question in questions
            ],
            "question_answers": answers,
        },
    )
    if analysis_id:
        _set_recent_analysis(user_id, analysis_id)
        # Task G／K：_create_product_verification_analysis_context() 內部
        # 既有的 interaction_warnings 計算是用整份 pipeline_result（沿用
        # bundle 層級、未拆分的 knowledge_retrieval_stage），不是這裡已經
        # 正確 isolation 過的 interaction 子句結果——「查看交互作用原因」
        # 必須顯示與主卡一致的正確結果，這裡直接覆蓋成正確的那一份，不得
        # 讓延伸查詢看到跟主卡不一致、甚至掉回 0 筆的舊結果。
        interaction_answer = next((a for a in answers if a.get("category") == "interaction"), None)
        if interaction_answer and interaction_answer.get("assessed_interactions"):
            stored_context = analysis_context.get_analysis_context(analysis_id, user_id)
            if stored_context is not None:
                stored_context["interaction_warnings"] = interaction_answer["assessed_interactions"]

    total_pages = max(1, (len(answers) + MULTI_QUESTION_PAGE_SIZE - 1) // MULTI_QUESTION_PAGE_SIZE)
    flex_content = build_multi_question_summary_flex(
        {
            "answers": answers[:MULTI_QUESTION_PAGE_SIZE],
            "total_count": len(answers),
            "current_page": 1,
            "total_pages": total_pages,
            "analysis_id": analysis_id,
        }
    )
    push_flex(user_id, "多問題整理", flex_content)


# RA-3 Section 3：Image Domain Gate 真正修復——上一輪的
# _classify_image_domain_signal() 只要 label_information.product_name／
# brand_name／entities.brands/products 存在就直接判成 product_domain，這
# 是錯誤的：「一般商品」不等於「食品／保健食品」（真實案例：IKEA 家具
# 照片，brand=IKEA／product_name=ADILS leg，完全沒有任何食品/保健食品
# 證據，卻因為有品牌/品名而被誤判成 product_domain）。
#
# 改成四態，且 Domain Decision 必須同時考慮：
#   (A) visual_domain_hint —— 同一次既有 Vision 呼叫附帶的場景分類
#       （見 image_tool/src/openai_vision_engine.py，不是另外多打的
#       API call），即使畫面完全沒有文字也可能有值。
#   (B) OCR/semantic 食品／保健食品證據關鍵字（成分／營養標示／
#       食用方法／許可證字號／mg／膠囊／錠…）。
#   (C) semantic product identity（品牌／產品名稱）——只是「有品牌/品名」
#       本身不足以判定是食品/保健食品，只有在同時缺乏 (A)(B) 證據時，才
#       退回「有 identity 但沒有食品證據 → GENERAL_NON_HEALTH_PRODUCT」
#       這個保守結論。
IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD = "supplement_or_food"
IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT = "general_non_health_product"
IMAGE_DOMAIN_CLEARLY_NON_PRODUCT = "clearly_non_product"
IMAGE_DOMAIN_UNCERTAIN = "uncertain"
# Final Real-LINE Acceptance Defect B：Vision 已經明確判斷「畫面看起來是
# 保健食品／食品包裝」（visual_domain_hint.domain=="supplement_or_food"），
# 但 OCR 文字既沒有命中食品/保健食品關鍵字、也沒有任何結構化標示欄位
# （成分／用法／警語／過敏原）——這是「確定跟產品有關，只是這張照片的
# 文字證據不足以完整辨識」，跟完全無法判斷是不是產品的 UNCERTAIN（見下方
# 說明）是不同的使用者情境，措辭與後續 bundle 訊息一致性都必須分開處理，
# 不能沿用「目前還無法確認這是不是產品包裝或標示」這種暗示連品類都不確定
# 的說法。這張圖片仍然會被保留在 bundle 裡（不排除，見
# _run_image_analysis_and_push()），只是推播訊息與之後的「已整理完成」
# ready 通知都必須誠實反映「證據不完整」。
IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT = "product_related_insufficient"

_NON_DOMAIN_MIN_TEXT_LENGTH = 15

_SUPPLEMENT_OR_FOOD_KEYWORDS = [
    "成分", "原料", "營養標示", "營養成分", "每份", "每日", "建議用量",
    "使用方法", "食用方法", "服用方法", "保存方法", "保存期限", "有效期限",
    "許可證", "衛署", "衛部", "字號", "淨重", "內容量", "過敏原", "warning",
    "ingredients", "supplement facts", "nutrition facts", "dietary supplement",
    "mg", "膠囊", "錠", "顆粒", "毫克", "公克", "食品", "保健食品",
]


def _resolve_image_domain_state(
    label_information: dict, entities: dict, raw_analysis_text: str, visual_domain_hint: dict | None = None
) -> str:
    """RA-3 Section 3.4：Domain Decision——見上方模組層級說明的三層證據
    優先順序。回傳 IMAGE_DOMAIN_* 四態之一。
    """
    normalized_text = (raw_analysis_text or "").strip()
    lowered = normalized_text.lower()
    has_food_supplement_keyword = any(
        keyword.lower() in lowered for keyword in _SUPPLEMENT_OR_FOOD_KEYWORDS
    )
    if has_food_supplement_keyword:
        return IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD

    # 語意萃取已經抽出結構化的成分／用法／警語／過敏原欄位時，代表這張圖片
    # 上真的有這類包裝標示內容可以萃取（GPT 不會替一張家具照片憑空生出
    # active_or_key_ingredients），跟純粹「有品牌/品名」不同——這是 IKEA
    # 案例明確排除的訊號（ticket 範例：ingredients=[]／
    # active_or_key_ingredients=[]／usage=None／warnings=[]），有這些欄位
    # 時應視為 supplement_or_food，不落到下面「只有 identity」就判成
    # GENERAL_NON_HEALTH_PRODUCT 的分支。
    #
    # RA-3 P1-high Defect 2：net_content 刻意不放進這個「強證據」集合。
    # net_content 常常是 OCR 把畫面上的頁碼／圖片編號（例如「4/8」）誤判
    # 成內容量字串，單獨一個 net_content 不足以代表這是食品／保健食品
    # 標示，也不應該蓋過 Vision 已經明確給出的 clearly_non_product／
    # general_non_health_product 判斷（IKEA 案例：visual_domain_hint 已經
    # 說 clearly_non_product，但 net_content="4/8" 卻讓它被誤判成
    # supplement_or_food）。net_content 改成僅在「沒有任何 Vision hint，且
    # 沒有更強證據」時，才當作弱訊號使用（見下方）。
    has_structured_supplement_evidence = bool(
        (label_information or {}).get("ingredients")
        or (label_information or {}).get("active_or_key_ingredients")
        or (label_information or {}).get("usage")
        or (label_information or {}).get("warnings")
        or (label_information or {}).get("allergen_info")
    )
    if has_structured_supplement_evidence:
        return IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD

    hint_domain = (visual_domain_hint or {}).get("domain") if visual_domain_hint else None
    if hint_domain == IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD:
        # Defect B：走到這裡代表上面的關鍵字／結構化欄位證據都是空的，
        # Vision 卻仍然判斷畫面看起來是保健食品／食品包裝——這正是「確定
        # 跟產品有關，但文字證據不足以完整辨識」的情境，不是完整可用的
        # supplement_or_food（那個狀態應該保留給真的有 OCR 文字佐證的
        # 情況），見上方 IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT 說明。
        return IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT
    if hint_domain == IMAGE_DOMAIN_CLEARLY_NON_PRODUCT:
        return IMAGE_DOMAIN_CLEARLY_NON_PRODUCT
    if hint_domain == IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT:
        return IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT

    # 弱訊號：只有 net_content、沒有其他結構化證據、也沒有明確的 Vision
    # hint 可以參考——維持舊行為讓「真的是保健食品，但只有淨重欄位」的
    # 正常照片不被擋下，但一旦上面已經有明確的非領域 hint，就不會走到這裡。
    has_weak_supplement_evidence = bool((label_information or {}).get("net_content"))
    if has_weak_supplement_evidence:
        return IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD

    has_identity = bool(
        (label_information or {}).get("product_name")
        or (label_information or {}).get("brand_name")
        or (entities or {}).get("products")
        or (entities or {}).get("brands")
    )
    if has_identity:
        # 有品牌／品名，但沒有食品/保健食品關鍵字證據、Vision hint 也沒有
        # 明確佐證——不能只因為「有品牌/品名」就當成食品/保健食品（IKEA
        # 案例）。
        return IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT

    if len(normalized_text) >= _NON_DOMAIN_MIN_TEXT_LENGTH:
        # 有相當篇幅的文字，但完全沒有食品/保健食品關鍵字、沒有品牌/品名。
        return IMAGE_DOMAIN_CLEARLY_NON_PRODUCT

    # 完全沒有文字（或極短）、沒有 identity、沒有可用的 Vision hint——
    # 可能是真正的產品照片但 OCR 失敗，也可能是無文字的非領域照片
    # （美甲／風景／自拍），兩者無法區分，保守回傳 uncertain，不 early
    # exit，避免把 OCR failure 誤判成非領域而拒絕真正的產品。
    return IMAGE_DOMAIN_UNCERTAIN


MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT = (
    "這張照片看起來不是保健食品、食品包裝或相關標示，所以我不會進行產品分析。"
    "如果是傳錯照片，直接重新傳正確照片即可。"
)

MULTIMODAL_NON_DOMAIN_EXTRA_IMAGE_TEXT = (
    "這張看起來與保健食品／食品標示無關，我沒有把它加入這次分析。前面的產品照片仍然保留。"
)

MULTIMODAL_UNCERTAIN_DOMAIN_TEXT = (
    "目前還無法確認這是不是產品包裝或標示，可以再補一張清楚的產品正面、背面或成分表。"
)

# Final Real-LINE Acceptance Defect B（B2）：IMAGE_DOMAIN_PRODUCT_RELATED_
# INSUFFICIENT 專用措辭——跟上面 MULTIMODAL_UNCERTAIN_DOMAIN_TEXT 的差異
# 是：這裡已經確定看得出是產品/包裝相關照片（Vision 已經判斷過），只是
# 標示內容不足以可靠辨識，不能講成「無法確認這是不是產品包裝」，那會跟
# 已經判斷出的產品關聯性自相矛盾。不寫死是哪一種具體瑕疵（模糊／裁切／
# 反光…），目前沒有可靠訊號能判斷確切原因時一律用這個通用措辭，避免
# 憑空捏造一個不存在的具體缺陷說明。
MULTIMODAL_PRODUCT_RELATED_INSUFFICIENT_TEXT = (
    "看起來是產品相關照片，但目前部分標示不足以可靠辨識。"
    "可能有模糊、裁切、反光或關鍵內容未完整入鏡的情況。"
    "建議補拍清楚完整的產品正面、背面或成分表。"
)

# 與上方 finalize-time defense-in-depth 檢查共用：舊版名稱保留供既有
# 呼叫端／測試相容（等同 MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT）。
MULTIMODAL_NON_DOMAIN_IMAGE_MESSAGE = MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT


def _finalize_multimodal_bundle_and_push(
    user_id: str | None,
    bundle_id: str,
    explicit_intent: str | None = None,
    force_same_product: bool = False,
) -> None:
    """Task 5／21：使用者按下「開始分析」（或問出明確查詢意圖後，由「開始
    分析」觸發，見 _handle_multimodal_bundle_postback()）才會呼叫這裡——
    merge → 轉成 pipeline_result →（identity 衝突時先給誠實提示，否則）
    重用既有 _push_pipeline_report_with_intent() 走完整既有流程。

    Round B.1 Task 4：intent 判斷優先順序改成 explicit_intent（呼叫端明確
    指定，例如既有測試直接呼叫）→ bundle 自己存的 question_intent（使用者
    在 collecting 階段問過的明確查詢意圖，見 pending_multimodal_bundle.
    set_question()）→ 完全沒有問題時才 fallback 用 _resolve_image_intent()
    既有的保守預設 routing。

    Round B.2.2 Task 11：force_same_product——使用者在 identity conflict
    clarification 卡片上明確點擊「是，同一產品」後，
    _handle_multimodal_clarification_postback() 會用這個參數再呼叫一次
    這裡，重新 merge 時直接採用較完整的 display name，不再視為 conflict
    （見 multimodal_merge.merge_bundle_items() 的完整說明）。bundle 這時候
    通常已經是 finalized 狀態，finalize_bundle() 再呼叫一次是安全的
    no-op。
    """
    try:
        if not user_id:
            return
        bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
        if bundle is None:
            push_text(user_id, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
            return

        # Round B.2.4 Task 2／3／31：Readiness Barrier——belt-and-suspenders。
        # 正常呼叫路徑（postback 的 start_multimodal_analysis／背景 OCR
        # 完成觸發的 check_and_consume_auto_start()）在呼叫這裡之前，都已
        # 經透過 pending_multimodal_bundle.request_start_analysis()／
        # check_and_consume_auto_start() 的 atomic 判斷確保所有照片都已經
        # 是 ready／failed 終態，理論上不會走到這裡還有 reserved／
        # processing 的照片。這裡多一層明確檢查，任何 bundle 只要還存在
        # processing_status in {reserved, processing}，一律不得進入下面的
        # Product Retrieval／Interaction Retrieval／Risk Analysis／
        # Flex final report——這是真實 LINE 案例（Section 1：finalize 比
        # image semantic processing 更早執行，導致「目前資訊不足」在資料
        # 其實可以正常辨識前就被送出）的直接防線，不依賴呼叫端永遠正確。
        if not pending_multimodal_bundle.is_bundle_ready(bundle):
            return

        merged = multimodal_merge.merge_bundle_items(bundle, force_same_product=force_same_product)

        # Task 26：不論走哪個分支，成功 finalize 後都要清掉 collecting／
        # analyzing 狀態，下一張新圖片一定會建立新的 bundle，不會自動接到
        # 上一個產品。搬到 hard conflict 分支之前，確保三個分支都適用。
        pending_multimodal_bundle.finalize_bundle(bundle)

        # RA-3 Section 3：belt-and-suspenders——這個 bundle 裡「所有」圖片
        # 都明顯不是保健食品／產品標示時，直接誠實回覆，不執行 Product
        # Retrieval／Interaction Retrieval／Risk Analysis／Neo4j
        # retrieval，也不建立 Analysis Context。正常情況下非領域圖片已經
        # 在 _run_image_analysis_and_push()／_handle_non_domain_image_
        # excluded() 那一層被排除（processing_status="excluded_non_domain"，
        # label_information／entities／raw_analysis_text 維持空值），這裡
        # 是最後一道防線，防範任何繞過那條路徑直接組出 bundle 的呼叫端
        # （例如既有測試的 _handle_multimodal_image_receipt() 同步便利
        # 函式）。只要至少有一張圖片有食品/保健食品證據或無法判斷
        # （uncertain），就不觸發這條路徑。
        image_source_items = [
            item for item in (merged.get("source_items") or []) if item.get("input_type") == "image"
        ]
        if image_source_items and merged.get("identity_conflict_level") != "hard":
            domain_classifications = [
                _resolve_image_domain_state(
                    item.get("label_information") or {},
                    item.get("entities") or {},
                    item.get("raw_analysis_text") or "",
                )
                for item in image_source_items
            ]
            if all(
                c in (IMAGE_DOMAIN_CLEARLY_NON_PRODUCT, IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT)
                for c in domain_classifications
            ):
                _clear_recent_analysis(user_id)
                push_text(user_id, MULTIMODAL_NON_DOMAIN_SOLE_IMAGE_TEXT)
                return

        # Round B.2.3 Task 14：Hard Conflict 一律不執行 Product
        # Retrieval／Interaction Retrieval／Risk Analysis Agent，不管這次
        # 查詢意圖是什麼——已經有強證據顯示這是兩個不同的產品（見
        # multimodal_merge._classify_identity_conflict_level()），任何把
        # 兩邊資料合併分析的結果都是誤導（真實案例：配方時代魚油
        # vs SINSTON-GPH 山楂萃取物）。只顯示衝突解決 UI，不提供「是，
        # 同一產品」選項；即使使用者接下來輸入「一樣」，
        # _handle_multimodal_clarification_postback() 也會依 payload 裡的
        # conflict_level 拒絕合併（見該處說明），這裡先建立好對應的
        # pending clarification 讓文字回覆有東西可以比對。
        if merged.get("identity_conflict_level") == "hard":
            # Round B.2.4 Task 29：hard conflict 視為主題中斷，清掉 recent
            # analysis pointer，避免使用者接下來的追問意外接回上一次成功
            # 分析的舊產品（這次的衝突照片本身不會建立新的 pointer，見
            # Task 19，這裡是清掉「更早之前」可能還存在的舊 pointer）。
            _clear_recent_analysis(user_id)
            clarification_id = None
            if user_id:
                _create_clarification(
                    user_id,
                    "multimodal_identity_conflict",
                    {"bundle_id": bundle_id, "explicit_intent": explicit_intent, "conflict_level": "hard"},
                )
                clarification_id = PENDING_CLARIFICATIONS[user_id]["clarification_id"]
            flex_content = build_multimodal_hard_conflict_flex(
                _build_hard_conflict_source_summaries(merged), bundle_id
            )
            push_flex(user_id, "照片看起來是不同產品", flex_content)
            return

        pipeline_result = _build_pipeline_result_from_merged_stage(merged)

        # Professor Release Round B.3 Task F：len(questions) >= 2 才走
        # multi-question orchestration；0 或 1 題完全落回既有邏輯（下方
        # 維持不變），不 regress 既有 single-question／預設 image 行為。
        #
        # 例外：Round B.2.9 Task B／C 已經有既有邏輯專門處理「這算是保健
        # 食品嗎？功效是什麼？」這類針對『同一個產品身分』的分類＋功效
        # 複合問句——本輪的 split_user_questions() 會把它拆成兩個 clause
        # （「這算是保健食品嗎」「功效是什麼」），但這兩個 clause 解析出的
        # category 只會是 {"product", "effect"} 的子集，代表使用者其實只
        # 是在問「這個產品」單一主題的兩個面向，不是像 ticket 範例
        # （一天吃幾顆／有什麼要注意／有哪些成分／可以跟紅麴一起吃嗎）那樣
        # 橫跨多個真正獨立的主題。這種情況必須維持既有單一問題 routing
        # （沿用 merged.question_intent = 最後一個 clause 的 intent，與
        # append_question() 的舊欄位相容語意一致），不得被新版 orchestrator
        # 取代，否則會 regress B.2.9 既有測試。
        questions = list(bundle.get("questions") or [])
        if len(questions) >= 2:
            distinct_categories = {
                _resolve_multi_question_category(question.get("text") or "", question.get("intent"))
                for question in questions
            }
            if not distinct_categories <= {"product", "effect"}:
                _push_multi_question_summary(user_id, bundle_id, pipeline_result, merged, questions)
                return

        intent = explicit_intent or merged.get("question_intent") or _resolve_image_intent(pipeline_result)

        # Round B.2.8 Task B：Product-level Query Must Remain Product-level
        # ——真實 LINE 案例：兩張照片已經辨識到明確產品身分（品牌／產品
        # 名稱），使用者問「這個算是保健食品嗎？功效是什麼？」，
        # classify_intent() 的關鍵字命中數平手時依 INTENT_PRIORITY 判成
        # effect_query（優先序高於 health_food_query），導致
        # generate_effect_report() 呼叫
        # _extract_query_ingredient_for_effect()，把這個 bundle 的「第一個
        # 成分」（例如「アスペルギルス・オリゼーNK菌培養末」）當成查詢
        # 對象，完全沒有回答「這個產品」本身，使用者只會看到一句「XXX
        # 成分目前沒有作用資料」，答非所問。這裡不修改 classify_intent()
        # 本身（intent taxonomy 不變），只在「這個 bundle 已經有明確產品
        # 身分」且「使用者問題本身是用指示代名詞問這個產品」（沿用既有
        # _DEICTIC_PRODUCT_TERMS，不新增一套判斷）兩個條件同時成立時，把
        # 呈現層 routing 改回 health_food_query（既有 compact 產品卡，
        # not_found 時的措辭已經是誠實的 boundary answer，見
        # generate_product_query_report()）。成分功效資訊仍然可以透過
        # 既有「查看成分風險」按鈕延伸取得，不是被刪除，只是不再取代
        # product-level 的 primary answer。
        # Round B.2.9 Task B：B.2.8 只認 _DEICTIC_PRODUCT_TERMS 這 3 種指示
        # 代名詞，真實案例顯示使用者常省略主詞（「這算是保健食品嗎？功效是
        # 什麼」「那功效呢」），改用 _is_contextual_product_level_question()
        # 這個更廣、但仍會排除「另外點名其他成分」情況的判斷（見該函式
        # docstring），不新增 intent taxonomy，判斷結果一致時仍是同一套
        # health_food_query 呈現層 routing。
        has_bundle_product_identity = bool(
            merged.get("merged_product_identity") or merged.get("merged_brand_identity")
        )
        if (
            intent == "effect_query"
            and has_bundle_product_identity
            and _is_contextual_product_level_question(
                merged.get("question_text"), merged, pipeline_result
            )
        ):
            intent = "health_food_query"

        # Round B.1 Section 6／Task 6：UCC 一般食品保守判斷延後到這裡（正式
        # 開始分析時）才檢查，不在 collecting 的每張圖片 receipt 階段就先
        # 下結論——真實 LINE 測試發現使用者會誤以為「照片都還沒傳完，系統
        # 就已經對它下結論」。只有使用者完全沒有問出明確問題時才適用，
        # 有明確問題（例如「這個有登記嗎？」）代表使用者已經想清楚要問
        # 什麼，仍應嘗試回答，不用一般食品提示打斷。
        if not merged.get("question_text"):
            ordinary_food_notice = _build_image_ordinary_food_notice(pipeline_result)
            if ordinary_food_notice:
                push_text(user_id, ordinary_food_notice)
                return

        # Round B.2.4 Task 7／8：analysis_insufficient——走到這裡代表
        # readiness barrier 已經確認全部照片都處理完成（不是還在整理中），
        # 但 _resolve_image_intent() 判斷不出任何 product／ingredient
        # identity，且 pipeline_result 本身也確實沒有 claims／warnings／
        # usage 可用（見 _is_multimodal_analysis_insufficient()）——這時才
        # 是真正的「資料還不夠完整」，改用精簡卡片，不套用
        # generate_demo_report()／build_risk_report_flex() 那套完整風險
        # 報告版面（Task 8-11：避免超長內容、避免「已成功辨識您上傳的
        # 產品！」這種與 product_identified=False 矛盾的文案、避免暴露
        # Supabase／Neo4j 等技術名稱）。
        if intent == "general" and _is_multimodal_analysis_insufficient(pipeline_result):
            flex_content = build_compact_insufficient_flex(bundle_id)
            push_flex(user_id, "資料還不夠完整", flex_content)
            return

        if merged["identity_conflicts"] and intent in MULTIMODAL_IDENTITY_SENSITIVE_INTENTS:
            # 走到這裡代表 identity_conflict_level 是 soft（hard 已在上面
            # 提早 return）——Round B.2 Task 19／20：不再建立跨產品成分
            # 混合的 Analysis Context，也不提供「查看成分風險」按鈕——
            # per-image 的成分證據仍保留在 merged["source_items"]（供除錯
            # ／未來延伸使用），但不得把不同產品的成分 union 後包裝成單一
            # 產品的成分風險分析。
            #
            # Round B.2.2 Task 9／10：只有這裡（系統真的提出一個需要使用者
            # 確認的問題）才建立 pending clarification，讓使用者接下來回
            # 「一樣」／「不是」時，不會被誤判成一個新的保健食品問題。
            conflict = merged["identity_conflicts"][0]
            clarification_id = None
            if user_id:
                _create_clarification(
                    user_id,
                    "multimodal_identity_conflict",
                    {"bundle_id": bundle_id, "explicit_intent": explicit_intent, "conflict_level": "soft"},
                )
                clarification_id = PENDING_CLARIFICATIONS[user_id]["clarification_id"]
            flex_content = build_multimodal_identity_conflict_flex(conflict["candidates"], clarification_id)
            push_flex(user_id, "品牌／產品名稱不一致", flex_content)
            return

        if intent == "usage_query":
            # Round B.2.5 Task 2：Question-First Final Response——使用者在
            # collecting 階段已經明確問過「這個怎麼吃」（question_intent==
            # usage_query，見 MULTIMODAL_FINALIZE_INTENTS），Primary
            # Response 必須先回答這個問題，不是先丟一張完整 Product
            # Verification 卡再讓使用者自己找食用方式。仍在背景正常建立
            # Analysis Context（沿用既有 generate_ingredient_report()／
            # _create_product_verification_analysis_context()，讓「查看
            # 成分風險」「查看完整標示」「查看資料來源」延伸查詢可用），
            # 只是實際送出的 primary flex 換成精簡的食用方式卡。
            report = generate_ingredient_report(pipeline_result)
            analysis_id = _create_product_verification_analysis_context(
                pipeline_result, report, "usage_query", user_id
            )
            if analysis_id:
                _set_recent_analysis(user_id, analysis_id)
            usage_flex = build_usage_first_flex(
                merged.get("usage"),
                bool(merged.get("usage_conflict")),
                analysis_id,
                merged.get("usage_secondary_note"),
            )
            push_flex(user_id, "食用方式", usage_flex)
            return

        _push_pipeline_report_with_intent(user_id, pipeline_result, intent)
    except Exception as exc:
        print("多圖分析 finalize 時發生錯誤：", exc)
        traceback.print_exc()
        if user_id:
            push_text(user_id, ERROR_REPLY_TEXT)


# RA-2 Section 10：Pending Bundle 進行中的「傳錯了」類指令必須是真正的
# 取消，不能被既有的 split_user_questions()／classify_intent() 誤判成
# 補充說明或問句子句（例如「傳錯了」目前會被當成 general 補充說明存進
# bundle，讓使用者以為已經取消，但實際上照片還在，按「開始分析」仍會
# 分析那些使用者已經表明「傳錯」的照片）。這裡用 deterministic 字串比對
# 攔在 split_user_questions() 之前，優先權最高，不使用 GPT／既有 intent
# classifier 判斷。
_MULTIMODAL_BUNDLE_CANCEL_PHRASES = [
    "傳錯了", "我傳錯了", "圖片傳錯了", "照片傳錯了", "不是這張", "不是這個",
    "取消分析", "不要分析這張", "重新來", "重來", "取消", "取消查詢", "結束", "重新開始",
]

_MULTIMODAL_BUNDLE_CANCEL_TEXT = (
    "已取消本次圖片查詢，現在可以輸入新的問題。"
)

_MULTIMODAL_BARE_ACKNOWLEDGEMENT_TEXT = "收到！如果還有照片可以繼續傳，或按「開始分析」。"


def _is_multimodal_bundle_cancel_text(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", (text or "").strip())
    if not normalized:
        return False
    return normalized in _MULTIMODAL_BUNDLE_CANCEL_PHRASES


def _is_multimodal_start_text(text: str) -> bool:
    return unicodedata.normalize("NFKC", (text or "").strip()) in {
        "開始分析", "圖片傳完", "分析",
    }


def _is_question_like_multimodal_text(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", (text or "").strip())
    return any(marker in normalized for marker in ("嗎", "是否", "為什麼", "可以", "如何", "?", "？"))


def _explicit_multimodal_supplement(text: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", (text or "").strip())
    if not normalized.startswith("補充："):
        return None
    value = normalized[len("補充："):].strip()
    return value or None


def _is_bare_acknowledgement_text(text: str) -> bool:
    """RA-2 Section 10：「好的」／「好」／「OK」單獨傳送、沒有其他實質
    內容時，不能被當成補充說明存進 Pending Bundle——那不是使用者在補充
    產品資訊，只是單純的回應，存進去只會讓之後的分析內容混入無意義文字。
    沿用既有 _ACKNOWLEDGEMENT_TOKENS（Final Release Stabilization 既有
    的一般對話判斷用詞），只有整句訊息就是這些詞之一才算，不影響任何
    帶有其他內容的句子（例如「好的，還有一個問題」不會命中）。
    """
    normalized = unicodedata.normalize("NFKC", (text or "").strip()).lower()
    return normalized in _ACKNOWLEDGEMENT_TOKENS


def _handle_multimodal_text_message(
    user_id: str,
    user_text: str,
    bundle: dict,
    reply_token: str | None,
    background_tasks: "BackgroundTasks",
) -> None:
    """Round B.1 Task 4／6／7；Round B.3 Task B／C／D／E：pending bundle
    存在時收到文字，先用 split_user_questions()（Task B）拆成多個
    question clause（單一問句時固定只拆出一個，行為與舊版相同），每個
    clause 各自 classify_intent()（Task C）判斷是否為明確查詢意圖；是的話
    透過 append_question()（Task D）累積進 questions[]，不覆蓋前面已記錄
    的問題；不是查詢意圖的 clause 才視為補充說明，存入 supplemental_texts
    （與舊版同義，只是現在是逐 clause 判斷，不是整句一起判斷）。

    真正的 finalize 只由使用者明確按「開始分析」postback 觸發（見
    _handle_multimodal_bundle_postback()），這裡完全不變：真實 LINE 測試
    發現，使用者傳完圖片後隨口問一句「這個有登記嗎？」就立即觸發正式
    分析，會讓使用者誤以為「我還沒確認要分析，怎麼就開始了」。
    background_tasks 參數保留給呼叫端既有簽章相容，這裡不需要它。

    Task E：Message Economy——一則訊息內有多個 clause 時，只回覆一則
    簡短總覽文字，不逐句 push；單獨傳送的單一問題則依目前累積題數，回覆
    對應措辭（第 1 題完整回顯／第 2 題回顯內容＋題數／第 3 題起只回報
    題數），避免訊息隨題數增加越來越長。
    """
    # RA-2 Section 10：最高優先權——先判斷是不是取消指令，命中就直接
    # cancel_bundle()（清空 items／questions／start_requested 等狀態），
    # 不建立 Analysis Context、不跑語意分析、不查資料庫、不當成補充說明，
    # 也完全不進入下面的 split_user_questions() 流程。
    if _is_multimodal_bundle_cancel_text(user_text):
        _cancel_image_collection_timer(user_id)
        pending_multimodal_bundle.cancel_bundle(bundle)
        if reply_token:
            reply_text(reply_token, _MULTIMODAL_BUNDLE_CANCEL_TEXT)
        return

    # RA-2 Section 10：單純的「好的」／「好」／「OK」不是補充說明，不存進
    # bundle，避免污染之後的分析內容，也避免誤導使用者以為系統已經記錄了
    # 什麼新資訊。
    if _is_bare_acknowledgement_text(user_text):
        if reply_token:
            reply_text(reply_token, _MULTIMODAL_BARE_ACKNOWLEDGEMENT_TEXT)
        return

    clauses = split_user_questions(user_text)
    if not clauses:
        # 完全沒有可行動的子句（例如純標點／空白），維持既有補充說明行為。
        pending_multimodal_bundle.append_supplemental_text(bundle, user_text)
        if reply_token:
            reply_text(reply_token, MULTIMODAL_SUPPLEMENTAL_TEXT_MESSAGE)
        return

    newly_appended_texts: list[str] = []
    had_duplicate = False
    had_supplemental = False
    for clause in clauses:
        clause_intent = classify_intent(clause)
        clause_category = _resolve_multi_question_category(clause, clause_intent)
        if _is_multimodal_question_intent(clause_intent) or clause_category != "general":
            result = pending_multimodal_bundle.append_question(
                bundle, text=clause, input_type="text", intent=clause_intent, source="text"
            )
            if result["appended"]:
                newly_appended_texts.append(clause)
            else:
                had_duplicate = True
        else:
            pending_multimodal_bundle.append_supplemental_text(bundle, clause)
            had_supplemental = True

    if not reply_token:
        return

    total_questions = len(bundle.get("questions") or [])
    if len(newly_appended_texts) >= 2:
        reply_text(reply_token, build_multimodal_batch_questions_recorded_text(total_questions))
    elif len(newly_appended_texts) == 1:
        if total_questions <= 1:
            reply_text(reply_token, build_multimodal_question_recorded_text(newly_appended_texts[0]))
        elif total_questions == 2:
            reply_text(reply_token, build_multimodal_question_added_text(newly_appended_texts[0], total_questions))
        else:
            reply_text(reply_token, build_multimodal_question_count_only_text(total_questions))
    elif had_duplicate:
        reply_text(reply_token, build_multimodal_question_duplicate_text(total_questions))
    elif had_supplemental:
        reply_text(reply_token, MULTIMODAL_SUPPLEMENTAL_TEXT_MESSAGE)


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
        # Preserve the historical registration-query interaction flag while
        # adding the new RAG result after the normal product/TFDA pipeline.
        knowledge_stage = pipeline_result.get("knowledge_retrieval_stage") or {}
        if (
            intent == "registration_query"
            and knowledge_stage.get("enabled") is False
        ):
            semantic_input = (
                pipeline_result.get("combined_semantic_result")
                or pipeline_result.get("semantic_extraction_stage", {}).get("result")
                or {}
            )
            semantic_input = dict(semantic_input) if isinstance(semantic_input, dict) else {}
            semantic_input["raw_text"] = user_text
            try:
                result = run_knowledge_retrieval(semantic_input, save_outputs=False)
                pipeline_result["knowledge_retrieval_stage"] = {
                    "enabled": True,
                    "status": result.get("knowledge_status", "unavailable"),
                    "result": result,
                    "error": None,
                }
            except Exception as exc:
                pipeline_result["knowledge_retrieval_stage"] = {
                    "enabled": True,
                    "status": "failed",
                    "result": None,
                    "error": {"type": type(exc).__name__},
                }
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

# Round B.2.1 Task 24：目前 interaction 資料只有這一個 adapter，不要直接
# 顯示 internal filename／技術名稱（"local_health_interaction_csv"），翻成
# 使用者看得懂的說法。
_INTERACTION_SOURCE_DISPLAY_NAME = {"local_health_interaction_csv": "系統整理的交互作用資料集"}


def _build_evidence_source_sections(context: dict) -> list[str]:
    """Round B.2.1 Task 20-25：Evidence Source Model——依這次分析實際用到
    的 evidence，動態組出「官方產品資料／包裝辨識／成分作用／交互作用」
    幾個獨立區塊，只顯示真的有用到的區塊（Task 25：沒有用到的 section
    不要顯示），完全沿用 context 裡既有欄位，不重新查詢、不新增資料來源。
    """
    sections: list[str] = []

    # 1. 官方產品資料（Task 21）：source_summary 只有在真的查到官方
    # provenance 時才有內容（見 _build_verification_source_summary()），
    # 有內容就一定顯示；沒有內容時，只有這次確實嘗試過官方查證（有品牌／
    # 產品名稱可查）才顯示「未取得官方紀錄」，避免對完全沒有身分的查詢也
    # 硬要講一句官方紀錄相關的話。
    #
    # Round B.2.2 Task 20：真實 LINE E2E 發現的 mislabel bug——
    # _create_interaction_analysis_context()（interaction_query 專用）也會
    # 把 source_summary 設成 INTERACTION_SOURCE_SUMMARY（「本結果來自系統
    # 整理的交互作用資料...」），這不是官方產品 provenance，只是 source_summary
    # 這個欄位名稱剛好被兩種完全不同語意的呼叫端共用。intent=="interaction_query"
    # 時，即使 source_summary 有內容，也絕對不能被當成官方產品資料顯示——
    # 交互作用證據只能出現在下面的【交互作用資料】區塊（見 Task 4）。
    is_interaction_only_context = context.get("intent") == "interaction_query"
    official_lines = context.get("source_summary") or [] if not is_interaction_only_context else []
    has_identity_search_attempt = bool(
        not is_interaction_only_context
        and (
            context.get("product_name")
            or context.get("brand_name")
            or context.get("semantic_product_name")
            or context.get("semantic_brand_name")
        )
    )
    if official_lines:
        sections.append("【官方產品資料】\n" + "\n".join(official_lines))
    elif has_identity_search_attempt:
        sections.append("【官方產品資料】\n目前未取得相符的官方產品紀錄。")

    # 2. 包裝辨識（Task 22）：只有 Bundle（多圖）流程才會有
    # package_identifiers／語意萃取到的 label 資訊；純文字／URL 查詢沒有
    # 「照片」可以引用，不顯示這個區塊。
    package_identifiers = context.get("package_identifiers") or []
    has_package_observation = bool(
        package_identifiers or context.get("semantic_product_name") or context.get("semantic_brand_name")
    )
    if has_package_observation and context.get("input_type") == "image":
        # Final Real-LINE Acceptance Defect 3：標題必須依這次證據的實際來源
        # 類型顯示（包裝／零售頁面／廣告），不能無條件標成「產品包裝辨識」
        # ——零售頁面截圖（例如 iOPEN Mall 商品頁）不是包裝本身，不得讓
        # 使用者誤以為這是官方包裝標示證據。context 沒有這個欄位時（既有
        # 測試／既有呼叫端）安全 fallback 為 physical_package 的既有措辭。
        section_label = EVIDENCE_SOURCE_LABELS.get(
            context.get("evidence_source_type"), EVIDENCE_SOURCE_LABELS[EVIDENCE_SOURCE_PHYSICAL_PACKAGE]
        )
        lines = [f"【{section_label}】"]
        source_indexes = sorted(
            {
                (item.get("source_index") + 1)
                for item in package_identifiers
                if isinstance(item, dict) and isinstance(item.get("source_index"), int)
            }
        )
        if source_indexes:
            joined = "、".join(f"第 {n} 張" for n in source_indexes)
            lines.append(f"來源：您提供的{joined}照片")
        if context.get("semantic_product_name"):
            lines.append(f"辨識到的產品名稱：{context['semantic_product_name']}")
        if context.get("semantic_brand_name"):
            lines.append(f"辨識到的品牌：{context['semantic_brand_name']}")
        for identifier in package_identifiers:
            if not isinstance(identifier, dict):
                continue
            # Task 10：明確區分「只是包裝上看到」與「已經跟官方資料比對過」。
            if identifier.get("verification_status") == "officially_matched":
                lines.append(f"官方許可／登記字號：{identifier.get('normalized_value')}")
            else:
                lines.append(f"包裝標示字號：{identifier.get('raw_value')}（目前尚未完成官方資料比對）")
        lines.append(f"以上為{section_label}，不代表官方資料驗證。")
        sections.append("\n".join(lines))

    # 3. 成分作用（Task 23）：只有這次真的有成分證據可以查 HAS_EFFECT 時
    # 才顯示，實際的每筆來源在「查看全部成分與作用」卡片上顯示（有
    # source_url 才顯示，沒有不得 invent），這裡只說明資料性質。
    if has_sufficient_ingredient_data(context):
        sections.append(
            "【成分作用資料】\n以上成分作用來自系統知識庫既有收錄整理，"
            "僅供一般資訊參考，不代表官方核准功效或醫療證據。"
        )

    # 4. 交互作用（Task 24）：只有這次真的有 interaction_warnings 才顯示。
    interaction_warnings = context.get("interaction_warnings") or []
    if interaction_warnings:
        source_name = _INTERACTION_SOURCE_DISPLAY_NAME.get(
            "local_health_interaction_csv", "系統整理的交互作用資料"
        )
        sections.append(f"【交互作用資料】\n來源：{source_name}\n僅供參考，不代表官方醫療建議。")

    return sections


INGREDIENT_RISK_EXTENSION_ACTIONS = {
    "analyze_ingredient_risk",
    "view_sources",
    "view_full_label",
    "view_interaction_detail",
    "view_detailed_analysis",
    "view_product_data",
    "view_ingredient_effects",
    # Round B.3 Task J：多問題主卡超過 4 題時的分頁延伸查詢。
    "view_more_question_answers",
}


# Round B.2 Task 16：Ingredient Effect Lookup 安全機械式正規化——只處理
# Unicode 正規化／首尾空白／全半形空白／尾端濃度或劑量標示（例如「5%」
# 「0.25%」「0.1%」「200mg」），不做任何語意層面的別名替換。像
# 「UC-II → 膠原蛋白」「Omega-3 → 魚油」「黑大豆種皮萃取物 → 花青素」這類
# 需要 curated alias／實際證據佐證的對應，留給未來的 Data Enrichment
# round，本輪只修「同一個成分因為包裝標示帶了劑量／百分比就查不到」這種
# 純機械式問題（真實案例：包裝辨識「葉黃素5%」，但 Neo4j Ingredient 節點
# 是「葉黃素」，直接查 raw 字串會誤判成 not_found）。
_INGREDIENT_CONCENTRATION_SUFFIX_PATTERN = re.compile(
    r"[\s　]*\d+(?:\.\d+)?\s*(?:%|％|mg|mcg|μg|ug|g|iu|IU)\s*$", re.IGNORECASE
)

# Final Release Stabilization Section 25：Ingredient Form
# Canonicalization——只做 generic、非產品專屬的營養型態對應，且只用於
# HAS_EFFECT 查詢字串（不影響任何 display／包裝原料文字）。唯讀盤點已
# 對真實 Neo4j 知識圖譜逐一確認：「鐵」節點存在且有 HAS_EFFECT 關聯，
# 「鎂」「維生素B3」「菸鹼素」「維生素B5」「泛酸」目前皆不存在對應
# Ingredient 節點——依 ticket 明確指示「若 mapping 不確定：不轉」，這裡
# 只收錄已驗證存在的映射，不臆測其餘營養型態的 canonical 名稱。
_INGREDIENT_EFFECT_LOOKUP_FORM_CANONICAL_MAP = {
    "葡萄糖酸亞鐵": "鐵",
}


def _normalize_ingredient_query_name(raw_name: str) -> str:
    """把包裝標示原文（display 用途，完全不變）轉成拿去查 Neo4j Ingredient
    節點用的安全正規化字串；正規化後變成空字串時，保守 fallback 回原始
    字串（避免把整個查詢條件清空）。

    Section 25：正規化後的字串若剛好是已驗證存在對應 KG 節點的營養型態
    別名（例如「葡萄糖酸亞鐵」→「鐵」），改用 canonical 名稱查詢，提高
    HAS_EFFECT 命中率；找不到對應時原樣返回，不做任何猜測性轉換。
    """
    if not isinstance(raw_name, str):
        return raw_name
    text = unicodedata.normalize("NFKC", raw_name).strip()
    text = _INGREDIENT_CONCENTRATION_SUFFIX_PATTERN.sub("", text).strip()
    text = text.strip(" 　-－·、,")
    text = text or raw_name
    return _INGREDIENT_EFFECT_LOOKUP_FORM_CANONICAL_MAP.get(text, text)


def _fetch_top_ingredient_effects(ingredients: list, limit: int = 3) -> dict:
    """Round B.1 Task 20：為 Ingredient Risk 卡片的主要成分各自查詢
    HAS_EFFECT（重用既有 run_ingredient_effect_retrieval()，不建立新資料、
    不影響 risk_level 計分——Effect 只用來解釋「這個成分通常做什麼」，見
    report_agent.build_ingredient_effect_summaries()）。單一成分查詢失敗
    不得影響其他成分，安全降級成 status="unavailable"（沿用既有
    _attach_ingredient_effect_retrieval() 同一套容錯原則）。

    Round B.2 Task 16：查詢字串經過 _normalize_ingredient_query_name()
    安全正規化（去除尾端濃度／劑量標示等），結果字典仍以「原始包裝標示
    字串」為 key（供 build_ingredient_effect_summaries() 對應回 display
    名稱），只有送去查詢的字串本身被正規化。
    """
    results: dict = {}
    for ingredient in (ingredients or [])[:limit]:
        if not isinstance(ingredient, str) or not ingredient.strip():
            continue
        query_name = _normalize_ingredient_query_name(ingredient)
        try:
            results[ingredient] = run_ingredient_effect_retrieval(query_name)
        except Exception as exc:
            print("Ingredient Risk 卡片查詢成分作用時發生錯誤：", type(exc).__name__)
            results[ingredient] = {"status": "unavailable", "effects": [], "matched_ingredient_name": None}
    return results


def _handle_analysis_extension_postback(
    action: str, analysis_id: str, user_id: str | None, reply_token: str | None, page: str | None = None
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
            # Release Acceptance Fix RA-1 Section 8：走到這裡代表連官方
            # 部分提及成分都沒有（has_sufficient_ingredient_data() 已經把
            # official_ingredient_mentions 算進去），措辭改成誠實說明「我
            # 不能可靠列出或推測成分」＋「拍照給我辨識」，不是要求使用者
            # 自己提供答案。
            flex_content = build_insufficient_info_flex(
                {
                    "header_title": "目前沒有可用的成分資料",
                    "header_subtitle": "我不能可靠列出或推測成分",
                    "headline": "目前沒有可用的成分資料",
                    "missing_label": "目前狀況",
                    "missing_reason": (
                        f"「{context.get('product_name') or '這項產品'}」目前官方紀錄沒有提供可用的完整成分明細，"
                        "我不能可靠列出或推測成分。"
                    ),
                    "how_to_fix_label": "下一步",
                    "how_to_fix": "如果你手邊有包裝，只要拍成分表給我，不需要自己把成分打出來，我可以直接辨識。",
                }
            )
            reply_flex(reply_token, "成分資料不可用", flex_content)
            return
        risk_view = build_ingredient_risk_view(context)
        # Task 20／21：Top 3 主要成分的作用摘要，main.py 負責查詢（沿用既有
        # run_ingredient_effect_retrieval()），report_agent.py 只負責格式化，
        # 完全不影響上面已經算好的 risk_view["risk_level"]。
        effect_results = _fetch_top_ingredient_effects(risk_view.get("analysis_ingredients"))
        effect_summaries = build_ingredient_effect_summaries(
            risk_view.get("analysis_ingredients"), effect_results, context.get("interaction_warnings") or []
        )
        # Final Release Stabilization Section 24：Primary ingredient
        # summary 需要「總共辨識到幾項主要成分」與「目前系統查得到作用
        # 資料的比例」，這裡用完整清單（不只主卡 Top 3）查一次 HAS_EFFECT
        # 涵蓋率，供 templates.py 組出「已辨識 X 項主要成分，目前系統有 Y
        # 項可查到成分作用資料」這句摘要，不影響 risk_level 計分。
        full_ingredient_list = _dedupe_evidence_list(
            context.get("ingredient_evidence") or context.get("verified_ingredients") or []
        )
        full_effect_results = _fetch_top_ingredient_effects(
            full_ingredient_list, limit=len(full_ingredient_list) or 1
        )
        risk_view["total_ingredient_count"] = len(full_ingredient_list)
        risk_view["effect_available_count"] = sum(
            1 for name in full_ingredient_list
            if (full_effect_results.get(name) or {}).get("status") == "found"
            and (full_effect_results.get(name) or {}).get("effects")
        )
        flex_content = build_ingredient_risk_flex(risk_view, effect_summaries=effect_summaries, analysis_id=analysis_id)
        reply_flex(reply_token, "成分風險摘要", flex_content)
    elif action == "view_ingredient_effects":
        # Round B.2.1 Task 17／18／19：「查看全部成分與作用」與「查看完整
        # 標示」職責分開——這裡只顯示 analysis_ingredients（拿去做
        # interaction／effect lookup／風險摘要的主要成分），跟主卡
        # build_ingredient_risk_view() 用同一套 ingredient_evidence／
        # verified_ingredients 優先序，不像舊版借用 build_full_label_view()
        # （那個會 fallback 到完整標示成分表，真實案例「39 項主要分析
        # 成分」的根因——完整配方表被錯當成「分析成分」清單）。完整配方表
        # 仍然完整存在，只是要透過「查看完整標示」（view_full_label）查看。
        analysis_ingredients_all = _dedupe_evidence_list(
            context.get("ingredient_evidence") or context.get("verified_ingredients") or []
        )
        if not analysis_ingredients_all:
            reply_text(reply_token, "先前沒有辨識到明確的主要成分，可以補拍成分表照片。")
            return

        # Release Acceptance Fix RA-1 Task D／Section 11-12：Ingredient
        # Effect Pagination 重做——先一次查完全部成分的 HAS_EFFECT，分成
        # 「有作用證據」／「沒有作用證據」兩組；只有前者才佔用分頁名額
        # （每頁最多 4 項），後者一律 group 成一句話顯示，不逐一產生
        # 「目前無作用資料」的空洞頁面。
        all_effect_results = _fetch_top_ingredient_effects(
            analysis_ingredients_all, limit=len(analysis_ingredients_all)
        )

        def _has_effect_evidence(name: str) -> bool:
            result = all_effect_results.get(name) or {}
            return result.get("status") == "found" and bool(result.get("effects"))

        ingredients_with_effect = [name for name in analysis_ingredients_all if _has_effect_evidence(name)]
        ingredients_without_effect = [
            name for name in analysis_ingredients_all if not _has_effect_evidence(name)
        ]

        if not ingredients_with_effect:
            # Section 12：完全沒有任何成分有作用證據——不建立分頁 Flex，
            # 回一張 compact 純文字說明，並引導使用者查看完整標示。
            reply_text(
                reply_token,
                f"已辨識 {len(analysis_ingredients_all)} 項主要成分，"
                "但目前知識庫沒有足夠的成分作用證據，因此不會自行補充功效。"
                "可以查看完整標示。",
            )
            return

        effect_page_size = 4
        try:
            current_page = max(1, int(page)) if page else 1
        except (TypeError, ValueError):
            current_page = 1
        total_pages = max(1, (len(ingredients_with_effect) + effect_page_size - 1) // effect_page_size)
        current_page = min(current_page, total_pages)
        start = (current_page - 1) * effect_page_size
        page_ingredients = ingredients_with_effect[start : start + effect_page_size]

        items = build_ingredient_effect_summaries(
            page_ingredients,
            all_effect_results,
            context.get("interaction_warnings") or [],
            limit=len(page_ingredients) or 1,
        )
        flex_content = build_ingredient_effects_detail_flex(
            {
                "product_name": context.get("product_name"),
                "items": items,
                "total_count": len(ingredients_with_effect),
                "current_page": current_page,
                "total_pages": total_pages,
                "analysis_id": analysis_id,
                # 只在最後一頁附上「沒有作用證據」的 group 摘要，避免同一句
                # 話在每一頁重複出現。
                "no_effect_ingredients": ingredients_without_effect if current_page == total_pages else [],
            }
        )
        reply_flex(reply_token, "全部成分與作用", flex_content)
    elif action == "view_more_question_answers":
        # Round B.3 Task J：多問題主卡超過 4 題時，其餘題目透過這個
        # postback 分頁查看，每頁一樣最多 4 題，沿用建立 context 時已經
        # 算好的 question_answers，不重新查詢。
        answers = context.get("question_answers") or []
        try:
            current_page = max(1, int(page)) if page else 1
        except (TypeError, ValueError):
            current_page = 1
        total_pages = max(1, (len(answers) + MULTI_QUESTION_PAGE_SIZE - 1) // MULTI_QUESTION_PAGE_SIZE)
        current_page = min(current_page, total_pages)
        start = (current_page - 1) * MULTI_QUESTION_PAGE_SIZE
        page_answers = answers[start : start + MULTI_QUESTION_PAGE_SIZE]
        flex_content = build_multi_question_summary_flex(
            {
                "answers": page_answers,
                "total_count": len(answers),
                "current_page": current_page,
                "total_pages": total_pages,
                "analysis_id": analysis_id,
            }
        )
        reply_flex(reply_token, "多問題整理", flex_content)
    elif action == "view_sources":
        # Round B.2.1 Task 20-25：Evidence Source Model——依本次實際使用到
        # 的 evidence 動態顯示「官方產品資料／包裝辨識／成分作用／交互
        # 作用」幾個區塊，沒有用到的區塊不顯示（不是固定一句「系統知識
        # 庫」）。仍完全沿用 context 裡既有欄位，不重新查詢。
        sections = _build_evidence_source_sections(context)
        if sections:
            reply_text(reply_token, "\n\n".join(sections))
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


MULTIMODAL_BUNDLE_POSTBACK_ACTIONS = {
    "start_multimodal_analysis",
    "cancel_multimodal_bundle",
    "add_pending_text_to_image",
    "switch_pending_text_to_question",
    "return_to_image_collection",
}
MULTIMODAL_BUNDLE_CANCELLED_MESSAGE = "已取消本次圖片查詢，現在可以輸入新的問題。"
MULTIMODAL_INSUFFICIENT_RETRY_TEXT = "好的，請直接傳送更清晰的產品照片（正面／成分或注意事項標示皆可），我會重新幫您整理分析。"
# Round B.2.4 Task 13：start_requested=True 時，最後一張圖片整理完成、
# 自動接手觸發正式分析前，唯一一則進度訊息——不是 ready Flex，也不是
# 「開始分析」等待訊息（那則使用者已經在按下按鈕當下收到過）。
MULTIMODAL_AUTO_START_PROGRESS_TEXT = "✅ 照片都整理好了，正在為您產生分析結果，請稍候…"


def _handle_multimodal_bundle_postback(
    action: str,
    bundle_id: str,
    user_id: str | None,
    reply_token: str | None,
    background_tasks: BackgroundTasks,
) -> None:
    """Task 9／10／28：「開始分析」／「取消重來」。

    postback data 只帶 action＋不透光的 bundle_id；找不到／已過期／不是
    原本的 LINE user，一律顯示同一句「已過期」，不區分原因（沿用
    analysis_context.py／pending_multimodal_bundle.py 同一套原則）。
    """
    if not reply_token:
        return
    bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
    if bundle is None:
        reply_text(reply_token, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
        return

    if action == "add_pending_text_to_image":
        pending_text = pending_multimodal_bundle.consume_pending_text(bundle)
        if pending_text:
            pending_multimodal_bundle.append_supplemental_text(bundle, pending_text)
        _schedule_image_collection_timeout(user_id, bundle_id)
        reply_flex(
            reply_token,
            "已加入圖片說明",
            build_multimodal_image_receipt_flex(len(bundle.get("items") or []), bundle_id),
        )
        return

    if action == "return_to_image_collection":
        pending_multimodal_bundle.set_pending_text(bundle, None)
        _schedule_image_collection_timeout(user_id, bundle_id)
        reply_flex(
            reply_token,
            "返回圖片查詢",
            build_multimodal_image_receipt_flex(len(bundle.get("items") or []), bundle_id),
        )
        return

    if action == "switch_pending_text_to_question":
        pending_text = pending_multimodal_bundle.consume_pending_text(bundle)
        if not pending_text:
            reply_text(reply_token, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
            return
        _cleanup_image_collection(user_id, bundle)
        intent = classify_intent(pending_text)
        reply_text(reply_token, _select_text_progress_message(intent))
        background_tasks.add_task(
            _run_text_analysis_and_push, user_id, pending_text, intent
        )
        return

    if action == "cancel_multimodal_bundle":
        # Task 10：只清這一個 bundle，不動 Analysis Context／Profile／其他
        # 使用者的 bundle（cancel_bundle() 內部只操作這一筆）。
        _cleanup_image_collection(user_id, bundle)
        # Round B.2.4 Task 29：取消重來視為使用者明確放棄目前主題，順手清掉
        # recent analysis pointer，避免之後模糊的追問意外接回舊產品。
        _clear_recent_analysis(user_id)
        reply_text(reply_token, MULTIMODAL_BUNDLE_CANCELLED_MESSAGE)
        return

    # action == "start_multimodal_analysis"
    # Round B.2.1 Task 2／3：atomic 判斷現在是不是已經 ready（TOCTOU-safe，
    # 與背景 OCR 完成時呼叫的 check_and_consume_auto_start() 共用同一把
    # per-owner lock，見 pending_multimodal_bundle.request_start_analysis()
    # 的完整說明）。還沒 ready 時只標記 start_requested=True，不要求使用者
    # 稍後重新按一次——最後一張圖片整理完成時會自動接手觸發分析。
    _cancel_image_collection_timer(user_id)
    result = pending_multimodal_bundle.request_start_analysis(bundle)
    status_counts = result["counts"]

    if not result["ready"]:
        still_processing = status_counts["reserved"] + status_counts["processing"]
        reply_text(reply_token, build_multimodal_still_processing_text(still_processing))
        return

    if result["all_failed"]:
        # 全部照片都整理失敗，不能假裝可以繼續分析；bundle 保持
        # collecting，讓使用者可以重新傳送清楚的照片或取消重來。
        _cleanup_image_collection(user_id, bundle)
        reply_text(reply_token, build_multimodal_all_images_failed_text())
        return

    if not result["just_started"]:
        # 已經被別的執行緒（例如背景自動開始）搶先轉成 analyzing／
        # finalized，這裡保守視同已過期，避免重複 finalize。
        reply_text(reply_token, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
        return

    ready_count = status_counts["ready"]
    failed_count = status_counts["failed"]
    has_question = bool(bundle.get("question_text"))
    wait_text = build_multimodal_start_analysis_wait_text(ready_count, has_question)
    if failed_count > 0:
        # Task 4：有圖片整理失敗時明確告知，不得 silent drop。
        wait_text += "\n" + build_multimodal_partial_failure_notice(failed_count, ready_count)
    background_tasks.add_task(
        _finalize_multimodal_bundle_and_push, user_id, bundle_id, bundle.get("question_intent")
    )
    reply_text(reply_token, wait_text)


MULTIMODAL_CLARIFICATION_ACTIONS = {"confirm_same_multimodal_product", "reject_same_multimodal_product"}
MULTIMODAL_CLARIFICATION_REJECT_TEXT = "好的，已維持分開處理。如果要重新分析，請一次只上傳同一產品的照片。"
MULTIMODAL_CLARIFICATION_CONFIRM_WAIT_TEXT = "好的，已確認是同一產品，正在重新整理分析結果，請稍候…"


def _handle_multimodal_clarification_postback(
    action: str,
    clarification_id: str,
    user_id: str | None,
    reply_token: str | None,
    background_tasks: BackgroundTasks,
) -> None:
    """Round B.2.2 Task 11：identity conflict 卡片的「是，同一產品」／
    「不是，分開處理」按鈕。找不到／過期／不是原本的 LINE user 一律顯示
    同一句「已過期」，不區分原因（沿用既有 PENDING_DISAMBIGUATION／
    analysis_context 同一套原則）。
    """
    if not reply_token:
        return
    pending = _get_active_clarification(user_id)
    if pending is None or pending.get("clarification_id") != clarification_id:
        reply_text(reply_token, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
        return

    payload = pending.get("payload") or {}
    _clear_clarification(user_id)

    if action == "reject_same_multimodal_product":
        # Task 11：使用者明確表示不是同一產品，維持既有的「請分開分析」
        # 結果，不重新 merge。
        reply_text(reply_token, MULTIMODAL_CLARIFICATION_REJECT_TEXT)
        return

    # action == "confirm_same_multimodal_product"
    #
    # Round B.2.3 Task 7／15：Hard Conflict Safety Boundary——這是最後一道
    # 防線。build_multimodal_hard_conflict_flex() 本來就不會提供
    # 「是，同一產品」按鈕，文字回覆的入口（_classify_clarification_reply
    # 的「一樣／是／對」等）在 main.py 文字流程也只會轉呼叫這個 action，
    # 但不管使用者是怎麼觸發到這個 action 的（誤按舊卡片、重送 postback、
    # 手動打字），只要這筆 pending clarification 當初是因為 hard conflict
    # 建立的，就一律拒絕合併，不執行任何 Product Retrieval／Interaction
    # Retrieval／Risk Analysis——使用者的確認可以提供 context，但不能覆蓋
    # 明確互相矛盾的包裝證據（見 multimodal_merge.merge_bundle_items() 裡
    # force_same_product 的同一道防線，這裡是 UI／postback 層再守一次）。
    if payload.get("conflict_level") == "hard":
        reply_text(reply_token, HARD_CONFLICT_CONFIRM_DECLINE_TEXT)
        return

    bundle_id = payload.get("bundle_id")
    bundle = pending_multimodal_bundle.get_bundle(bundle_id, user_id)
    if bundle is None:
        reply_text(reply_token, MULTIMODAL_BUNDLE_EXPIRED_MESSAGE)
        return
    reply_text(reply_token, MULTIMODAL_CLARIFICATION_CONFIRM_WAIT_TEXT)
    background_tasks.add_task(
        _finalize_multimodal_bundle_and_push,
        user_id,
        bundle_id,
        payload.get("explicit_intent"),
        True,  # force_same_product
    )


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
            _handle_analysis_extension_postback(
                params['action'], params['analysis_id'], user_id, reply_token, page=params.get('page')
            )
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

    if params.get('action') in MULTIMODAL_BUNDLE_POSTBACK_ACTIONS and params.get('bundle_id'):
        try:
            _handle_multimodal_bundle_postback(
                params['action'], params['bundle_id'], user_id, reply_token, background_tasks
            )
        except Exception as exc:
            print('處理多圖分析 postback 時發生錯誤：', exc)
            traceback.print_exc()
            failed_bundle = pending_multimodal_bundle.get_bundle(
                params.get('bundle_id'), user_id
            )
            if failed_bundle is not None:
                _cleanup_image_collection(user_id, failed_bundle)
            if reply_token:
                try:
                    reply_text(reply_token, ERROR_REPLY_TEXT)
                except Exception:
                    pass
        return

    if params.get('action') == 'multimodal_insufficient_retry':
        # Round B.2.4 Task 8：「資料還不夠完整」卡片的「繼續補照片」按鈕
        # ——bundle 這時已經 finalized，不需要（也不能）恢復成 collecting
        # 狀態；下一張使用者傳送的新照片本來就會自動建立一個全新的
        # bundle（見 pending_multimodal_bundle.get_active_bundle_for_owner()
        # 的既有邏輯），這裡只需要給一句明確指引。
        if reply_token:
            try:
                reply_text(reply_token, MULTIMODAL_INSUFFICIENT_RETRY_TEXT)
            except Exception as exc:
                print('回覆補照片提示時發生錯誤：', exc)
                traceback.print_exc()
        return

    if params.get('action') in MULTIMODAL_CLARIFICATION_ACTIONS and params.get('clarification_id'):
        try:
            _handle_multimodal_clarification_postback(
                params['action'], params['clarification_id'], user_id, reply_token, background_tasks
            )
        except Exception as exc:
            print('處理同一產品確認 postback 時發生錯誤：', exc)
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
        if not _claim_webhook_event(event):
            continue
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

            # Rich Menu Integration Patch Task A：最前段攔截 Rich Menu
            # 固定 payload 文字，見 RICH_MENU_TEXT_ACTIONS／
            # _match_rich_menu_text_action() 完整說明——必須排在所有其他
            # 狀態化流程（profile／onboarding／disambiguation／
            # clarification／Pending Bundle／Recent Analysis Follow-up）
            # 之前，確保這兩個固定按鈕永遠只顯示簡短使用說明，不觸發任何
            # 副作用、不消耗既有狀態機的處理機會。
            rich_menu_reply_text = _match_rich_menu_text_action(user_text)
            if rich_menu_reply_text is not None:
                try:
                    reply_text(reply_token, rich_menu_reply_text)
                except Exception as exc:
                    print('回覆 Rich Menu 使用說明時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            # Image-session controls take precedence over profile and general
            # routing.  Ordinary text abandons the old images and deliberately
            # falls through so this very event reaches the Controller once.
            active_multimodal_bundle = (
                pending_multimodal_bundle.get_active_bundle_for_owner(user_id) if user_id else None
            )
            if active_multimodal_bundle is not None:
                if _is_multimodal_start_text(user_text):
                    _handle_multimodal_bundle_postback(
                        "start_multimodal_analysis",
                        active_multimodal_bundle["bundle_id"],
                        user_id,
                        reply_token,
                        background_tasks,
                    )
                    continue
                if _is_multimodal_bundle_cancel_text(user_text):
                    _cleanup_image_collection(user_id, active_multimodal_bundle)
                    _clear_recent_analysis(user_id)
                    reply_text(reply_token, MULTIMODAL_BUNDLE_CANCELLED_MESSAGE)
                    continue
                normalized_multimodal_text = unicodedata.normalize("NFKC", user_text.strip())
                if normalized_multimodal_text == "新問題":
                    _cleanup_image_collection(user_id, active_multimodal_bundle)
                    reply_text(reply_token, "已結束圖片查詢，請輸入新的問題。")
                    continue
                supplemental = _explicit_multimodal_supplement(user_text) or user_text.strip()
                if _is_question_like_multimodal_text(user_text):
                    pending_multimodal_bundle.set_pending_text(
                        active_multimodal_bundle, user_text
                    )
                    _schedule_image_collection_timeout(user_id, active_multimodal_bundle["bundle_id"])
                    reply_flex(
                        reply_token,
                        "請確認文字用途",
                        build_multimodal_text_choice_flex(
                            active_multimodal_bundle["bundle_id"], user_text
                        ),
                    )
                    continue
                pending_multimodal_bundle.append_supplemental_text(
                    active_multimodal_bundle, supplemental
                )
                _schedule_image_collection_timeout(user_id, active_multimodal_bundle["bundle_id"])
                reply_flex(
                    reply_token,
                    "已加入圖片說明",
                    build_multimodal_image_receipt_flex(
                        len(active_multimodal_bundle.get("items") or []),
                        active_multimodal_bundle["bundle_id"],
                    ),
                )
                continue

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

            # Round B.2.2 Task 9-15：Pending Clarification——系統剛提出一個
            # 需要使用者確認的問題（目前只有 multimodal_identity_conflict）
            # 時，優先用非常有限、高信心的 literal reply mapping 解析使用者
            # 的回覆，不進 classify_intent()／語意萃取／Risk Analysis，避免
            # 「一樣」這種上下文回覆被誤判成一個新的保健食品問題（Section 0
            # 問題 B）。
            active_clarification = _get_active_clarification(user_id)
            if active_clarification is not None:
                reply_kind = _classify_clarification_reply(user_text)
                if reply_kind in ("confirm", "reject"):
                    try:
                        action = (
                            "confirm_same_multimodal_product"
                            if reply_kind == "confirm"
                            else "reject_same_multimodal_product"
                        )
                        _handle_multimodal_clarification_postback(
                            action, active_clarification["clarification_id"], user_id, reply_token, background_tasks
                        )
                    except Exception as exc:
                        print('處理同一產品確認文字回覆時發生錯誤：', exc)
                        traceback.print_exc()
                    continue
                if reply_kind == "ambiguous":
                    # Task 13：語意不明但看起來是在回應剛才的問題——重新問
                    # 一次，不跑正式風險分析。
                    #
                    # Round B.2.3 Task 6／7：hard conflict 的追問不能用
                    # build_clarification_ask_again_flex()——那張卡片帶
                    # 「是，同一產品」按鈕，hard conflict 絕對不能提供這個
                    # 選項（見 build_multimodal_hard_conflict_flex() 的完整
                    # 說明）。改回覆純文字，請使用者直接用原本那張衝突卡片
                    # 上的按鈕操作。
                    try:
                        if (active_clarification.get("payload") or {}).get("conflict_level") == "hard":
                            reply_text(reply_token, HARD_CONFLICT_CONFIRM_DECLINE_TEXT)
                        else:
                            reply_flex(
                                reply_token,
                                "需要您確認",
                                build_clarification_ask_again_flex(active_clarification["clarification_id"]),
                            )
                    except Exception as exc:
                        print('傳送澄清追問時發生錯誤：', exc)
                        traceback.print_exc()
                    continue
                # reply_kind is None：完全無法辨識，可能使用者已經換了個
                # 新問題（Section 23：real health question still enters
                # pipeline）——不攔截，讓它繼續往下走正常流程；pending
                # clarification 保留給短 TTL 內的後續回覆使用，不主動清除。

            # Professor Release Round B Task 3／6／7：只有使用者已經有
            # collecting 中的 Pending Multimodal Bundle（一定是先傳過至少
            # 一張圖片）時，文字訊息才會走 bundle finalize／補充說明判斷；
            # 沒有 active bundle 時，text 完全維持既有 production flow（不
            # 得因為本輪功能而改變既有純文字行為，這是本輪最重要的 safety
            # guard，見 pending_multimodal_bundle.get_active_bundle_for_owner()
            # 的完整說明）。
            active_multimodal_bundle = (
                pending_multimodal_bundle.get_active_bundle_for_owner(user_id) if user_id else None
            )
            if active_multimodal_bundle is not None:
                try:
                    _handle_multimodal_text_message(
                        user_id, user_text, active_multimodal_bundle, reply_token, background_tasks
                    )
                except Exception as exc:
                    print('處理多圖分析文字訊息時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            # Professor Release Round B.3.2 Task I／J：Explicit New Product
            # Session——明確、deterministic 的「換產品」command，優先於
            # Recent Analysis Follow-up 判斷（沒有 active bundle 才會走到
            # 這裡，見上方）。只做 exact／normalized exact 比對，不會誤判
            # 「新產品有什麼功效」這類真正的問題。
            if _is_explicit_new_product_request(user_text):
                try:
                    _handle_explicit_new_product_request(user_id, reply_token)
                except Exception as exc:
                    print('處理換產品 command 時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            # Round B.2.4 Task 17-30：Recent Analysis Follow-up——沒有
            # active bundle、沒有 pending clarification（不論 soft／hard）
            # 時，才允許沿用「最近一次成功分析」的 context 回答自然追問
            # （「那一天吃幾顆？」「有什麼要注意？」「那這個跟紅麴呢？」）。
            # recent_analysis_context 同時檢查 pointer 本身的 TTL 與底層
            # analysis_context 是否仍然存在（owner 一致、未過期）。
            if active_clarification is None:
                recent_analysis_context = _get_recent_analysis_context(user_id)
                if recent_analysis_context is not None:
                    try:
                        handled = _handle_follow_up_question(
                            user_id, user_text, reply_token, background_tasks, recent_analysis_context
                        )
                    except Exception as exc:
                        print('處理延續追問時發生錯誤：', exc)
                        traceback.print_exc()
                        handled = True
                        if reply_token:
                            try:
                                reply_text(reply_token, ERROR_REPLY_TEXT)
                            except Exception:
                                pass
                    if handled:
                        continue

            # Final Release Stabilization Section 4-6：Non-actionable
            # Conversation Guard——Casual／acknowledgement／cancel-accidental／
            # farewell／help-usage／out-of-scope 必須在任何 loading／等待
            # 訊息、semantic extraction、Product Retrieval、Interaction
            # Retrieval、Risk Agent 之前被攔截，不能只在最終呈現層
            # （_build_outgoing_message() 的 Universal Router，見 Release
            # Candidate R1）才判斷——那時等待訊息早就送出去了，語意萃取與
            # 知識庫查詢也已經在背景執行，是白工＋錯誤 UX。
            #
            # 取代原本只涵蓋 greeting／thanks／capability／fatigue 四類的
            # _classify_casual_conversation()：_classify_non_actionable_conversation()
            # 額外用 generic normalized pattern（不是逐句 hardcode）涵蓋
            # acknowledgement／cancel_accidental／farewell／help，並用「你＋
            # meta 動詞」錨點泛化 capability 類別（例如「你在幹嘛」不再需要
            # 逐句加進 whitelist）。命中就直接回純文字、continue，不送等待
            # 訊息、不啟動任何背景工作。
            #
            # 刻意排在 Recent Analysis Follow-up 之後：如果使用者這句話
            # 其實是接續剛才產品分析的真正追問（_handle_follow_up_question()
            # 已經處理過），不該被這裡搶先攔截；只有 follow-up 判斷不出來
            # （或根本沒有 recent context）時才會走到這裡。
            non_actionable_kind = _classify_non_actionable_conversation(user_text)
            if non_actionable_kind:
                try:
                    reply_text(reply_token, _reply_text_for_non_actionable_conversation(non_actionable_kind))
                except Exception as exc:
                    print('回覆閒聊訊息時發生錯誤：', exc)
                    traceback.print_exc()
                continue
            if _is_out_of_scope_request(user_text):
                try:
                    reply_text(reply_token, OUT_OF_SCOPE_REPLY_TEXT)
                except Exception as exc:
                    print('回覆範圍外訊息時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            # Round B.2.2 Task 14／15：沒有 pending clarification、也沒有
            # active bundle 時，使用者單獨輸入「一樣」「謝謝」這類短句、
            # 非行動性內容，不該觸發完整 Product Retrieval／Interaction／
            # Risk Analysis（那樣一定只會得到「目前資訊不足」這種答非所問
            # 的結果）。用「完全相等」比對，不是關鍵字／子字串比對——
            # 「魚油可以嗎」「這個有登記嗎」這類真正的問題不在這個集合裡，
            # 不會被誤攔截。
            if _is_non_actionable_contextual_text(user_text):
                try:
                    reply_text(reply_token, NON_ACTIONABLE_CONTEXTUAL_REPLY_TEXT)
                except Exception as exc:
                    print('傳送非行動性文字回覆時發生錯誤：', exc)
                    traceback.print_exc()
                continue

            input_kind = detect_text_input_type(user_text)

            # Professor Release Round B.3.1 Task F／G／H／I：Query-First
            # Pending——沒有 active bundle（能走到這裡就代表沒有，見上方
            # active_multimodal_bundle 分支）、也沒有 Recent Analysis
            # Context 可用時，才考慮這則純文字是不是「先問問題、之後才會
            # 傳照片」的情境（不適用於網址輸入）。
            #
            # precomputed_whole_text_intent：這則文字整體（未拆分）的
            # classify_intent() 結果只計算一次，單一 clause（沒有中途分隔
            # 符，絕大多數訊息都是這種情況）時直接重用，避免下方
            # standalone 文字分析流程對同一段文字重複呼叫 classify_intent()
            # （曾經造成既有測試對呼叫次數的斷言失敗）。
            precomputed_whole_text_intent = None
            if (
                user_id
                and input_kind != 'link'
                and _get_recent_analysis_context(user_id) is None
            ):
                precomputed_whole_text_intent = classify_intent(user_text)
                pending_questions = _build_query_first_pending_candidates(
                    user_text, whole_text_intent=precomputed_whole_text_intent
                )
                if pending_questions:
                    try:
                        _create_pending_contextual_questions(user_id, pending_questions)
                        reply_text(
                            reply_token,
                            build_query_first_pending_recorded_text(len(pending_questions)),
                        )
                    except Exception as exc:
                        print('記錄 Query-First Pending 問題時發生錯誤：', exc)
                        traceback.print_exc()
                    continue

            if input_kind == 'link':
                # 網址分析（擷取網頁＋語意分析）較耗時，先回覆等待訊息，分析完成後再推播結果。
                try:
                    # Round B.2.4 Task 29：Context Reset——新網址視為新主題，
                    # 先清掉上一個 recent analysis pointer，避免舊產品的
                    # follow-up context 被誤帶進這次網址分析（就算這次網址
                    # 分析最後失敗／查無資料，也不該讓舊主題復活）。
                    _clear_recent_analysis(user_id)
                    # Round B.3.1 Task 15：新網址是明確的新 standalone 主題，
                    # 順手清掉可能殘留的 Query-First Pending 問題，避免舊
                    # 問題黏到下一張無關產品的照片。
                    _clear_pending_contextual_questions(user_id)
                    reply_text(reply_token, WAITING_MESSAGES['link'])
                    background_tasks.add_task(_run_link_analysis_and_push, user_id, user_text)
                except Exception as exc:
                    print('傳送網址等待訊息時發生錯誤：', exc)
                    traceback.print_exc()
            else:
                # 純文字訊息一樣要先立即回覆等待訊息，避免使用者在意圖判斷／語意萃取／
                # 知識庫查詢完成前完全看不到任何回應。
                #
                # Release Acceptance Fix RA-1 Task B：classify_intent() 純
                # 關鍵字比對、零成本，這裡改成先算出 intent 再決定等待訊息
                # 文案（_select_text_progress_message()），而不是先送出同一句
                # 「AI正在分析」再才分類——讓「查詢官方產品資料」／「查詢成分
                # 交互作用」有各自對應、更準確的等待文案，分類不出明確方向時
                # 才 fallback 回既有通用文案，不改變既有行為。
                try:
                    # Round B.3.1 Task 15：走到這裡代表這則文字本身已經是
                    # 明確、可以立即回答的 standalone 問題（否則會在上面被
                    # Query-First Pending 攔截），順手清掉可能殘留的舊
                    # pending 問題，避免黏到下一張無關產品的照片。
                    _clear_pending_contextual_questions(user_id)
                    intent = (
                        precomputed_whole_text_intent
                        if precomputed_whole_text_intent is not None
                        else classify_intent(user_text)
                    )
                    reply_text(reply_token, _select_text_progress_message(intent))
                    background_tasks.add_task(_run_text_analysis_and_push, user_id, user_text, intent)
                except Exception as exc:
                    print('傳送文字等待訊息時發生錯誤：', exc)
                    traceback.print_exc()
        elif message_type == 'image':
            try:
                # Round B.2 Task 1／3：在任何耗時操作（download／OCR／Vision／
                # 語意萃取）之前，這裡（webhook 同步階段、收到這則 LINE
                # image event 當下）就 atomic 保留一個 item slot、指派
                # source_index，ack 直接依這個保留結果組字，不等待、也不受
                # 背景 OCR 完成先後順序影響——這是修正真實 LINE 同時傳兩張
                # 照片時，收據卡片數字／順序混亂的核心（見
                # pending_multimodal_bundle.reserve_image_slot() 的完整說明）。
                message_id = getattr(event.message, 'id')
                if user_id:
                    bundle, reservation = pending_multimodal_bundle.reserve_image_slot(
                        user_id, line_message_id=message_id, received_at=time.time()
                    )
                    if reservation["accepted"]:
                        kind, payload = _build_multimodal_image_ack(
                            reservation["item_count"], bundle, user_id
                        )
                        _schedule_image_collection_timeout(user_id, bundle["bundle_id"])
                        background_tasks.add_task(
                            _run_image_analysis_and_push,
                            user_id,
                            message_id,
                            bundle["bundle_id"],
                            reservation["item_id"],
                        )
                        try:
                            reply_flex(reply_token, "已收到圖片", payload)
                        except Exception as flex_exc:
                            print("圖片操作卡建立失敗：", type(flex_exc).__name__)
                            reply_text(reply_token, MULTIMODAL_IMAGE_NEUTRAL_ACK_TEXT)
                    else:
                        reply_flex(
                            reply_token, "多張圖片整理中", build_multimodal_max_images_flex(bundle["bundle_id"])
                        )
                else:
                    # 沒有 user_id（例如異常事件來源）無法安全綁定 bundle
                    # owner，維持最低限度的既有回覆，不進入 Pending Bundle
                    # 流程。
                    reply_text(reply_token, WAITING_MESSAGES['image'])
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
