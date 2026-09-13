from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any
from urllib.parse import urlparse

try:
    from ingredient_glossary import lookup_ingredient, lookup_official_component
except ImportError:
    from .ingredient_glossary import lookup_ingredient, lookup_official_component

try:
    from intent_classifier import SCAM_EXPLICIT_QUESTION_KEYWORDS
except ImportError:
    from .intent_classifier import SCAM_EXPLICIT_QUESTION_KEYWORDS

# 高風險關鍵字：中英文皆比對，因為使用者輸入（拍照/語音/文字）多為中文包裝或口語內容。
HIGH_KEYWORDS = [
    "cure",
    "treat",
    "reverse disease",
    "guaranteed",
    "100%",
    "miracle",
    "根治",
    "治療",
    "治癒",
    "痊癒",
    "保證有效",
    "百分之百",
    "神奇療效",
    "奇蹟",
]

MEDIUM_KEYWORDS = [
    "boost immunity",
    "detox",
    "clinically proven",
    "doctor recommended",
    "scientific breakthrough",
    "增強免疫力",
    "排毒",
    "臨床證實",
    "醫師推薦",
    "科學突破",
    "調整體質",
]

HIGH_RISK_FLAGS = {
    "medical_treatment_claim",
    "absolute_effect_claim",
    "life_extension_claim",
}

MEDIUM_RISK_FLAGS = {
    "vague_scientific_claim",
    "unsupported_certainty",
    "celebrity_or_expert_authority_claim",
    "miracle_or_breakthrough_language",
}

# 宣稱風險特徵的中文說明，對應 semantic_extraction schemas.py 的 RedFlag 選項。
RISK_FLAG_DESCRIPTIONS = {
    "medical_treatment_claim": "宣稱具有治療、治癒或預防疾病的效果，此類「醫療效能」說法一般食品不得宣稱，須特別留意。",
    "absolute_effect_claim": "使用「保證」、「一定」、「100%」等絕對化字眼，可能誇大實際效果。",
    "life_extension_claim": "宣稱可以延年益壽，此類說法通常缺乏足夠科學實證，須特別留意。",
    "vague_scientific_claim": "使用聽起來像科學根據、但缺乏具體出處或說明的用語。",
    "unsupported_certainty": "陳述的肯定程度超過目前證據能支持的範圍。",
    "celebrity_or_expert_authority_claim": "主要依賴名人或專家背書，而非具體的科學證據。",
    "miracle_or_breakthrough_language": "使用「神奇」、「突破性」等誇張詞彙，可能誤導消費者。",
}

# 宣稱類型（claim_category）中文對照
CLAIM_CATEGORY_LABELS = {
    "health_benefit": "保健功效宣稱",
    "disease_prevention": "疾病預防宣稱",
    "disease_treatment": "疾病治療宣稱（需特別留意，可能涉及誇大醫療效能）",
    "life_extension": "延壽／抗老化宣稱",
    "performance_enhancement": "體能／表現提升宣稱",
    "weight_loss": "體重管理／減重宣稱",
    "beauty_or_antiaging": "美容／抗老宣稱",
    "general_promotion": "一般促銷宣傳用語",
    "unknown": "宣稱類型無法判定",
}

# 宣稱肯定程度（certainty_level）中文對照
CERTAINTY_LEVEL_LABELS = {
    "absolute": "絕對肯定（措辭強烈，可能誇大）",
    "strong": "高度肯定",
    "moderate": "中等肯定",
    "weak": "保守／不確定",
    "unclear": "肯定程度不明確",
}

# ---------------------------------------------------------------------------
# 詐騙／可疑廣告警示（P0：明確詐騙／可疑廣告詢問被 product_query 搶走）
#
# 這裡刻意用固定的關鍵字／正則直接掃描使用者「原始輸入文字」，而不是完全
# 依賴 GPT 抽取出的 claims：GPT 每次把「吃三天就能降血壓、清血管」這種句子
# 切成幾筆 claim 並不穩定（同一句輸入不同次呼叫，切法可能不同），若完全依賴
# GPT 結果組可疑訊號清單，會讓同一句話在不同次分析下顯示不同數量的可疑宣稱，
# 這裡的關鍵字掃描確保訊號抽取本身穩定、可測試。
# ---------------------------------------------------------------------------

HEALTH_CLAIM_SIGNAL_PATTERNS: list[tuple[str, str]] = [
    ("降血壓", "血壓相關療效宣稱，需要查證。"),
    ("清血管", "血管保健療效宣稱，需要查證。"),
    ("根治", "根治／治癒宣稱，需要查證。"),
    ("治癒", "根治／治癒宣稱，需要查證。"),
    ("痊癒", "根治／治癒宣稱，需要查證。"),
    ("包治百病", "誇大療效宣稱，需要查證。"),
]

# 「N 天就能…」這種快速療效宣稱，用正則涵蓋常見的天數寫法（三天／3天…）。
_QUICK_EFFECT_CLAIM_PATTERN = re.compile(
    r"[一二兩两三四五六七八九十0-9]+\s*天[^，。,.！!？?]{0,12}"
    r"(降血壓|清血管|治好|治癒|痊癒|見效|改善|根治)"
)

SALES_TACTIC_SIGNAL_PATTERNS: list[tuple[str, str]] = [
    ("名醫推薦", "權威背書／來源未確認，尚未提供可驗證的醫師或來源資訊。"),
    ("醫師保證", "權威背書／來源未確認，尚未提供可驗證的醫師或來源資訊。"),
    ("今天最後一天", "使用限時急迫性促購話術。"),
    ("限時優惠", "使用限時急迫性促購話術。"),
    ("買一送一", "促銷話術，促銷本身不等於詐騙，但與其他可疑訊號同時出現時應提高警覺。"),
    ("私訊購買", "私訊交易，非正式通路，較難查證來源與售後保障。"),
    ("LINE群組推薦", "透過LINE群組轉發推薦，非官方通路，來源未確認。"),
]

SCAM_RISK_BADGES = {
    "high": "🟠 高度可疑，建議先查證",
    "medium": "🟡 中度疑慮，建議提高警覺並查證",
    "low": "🟢 目前風險訊號較少，但仍建議查證來源",
    "unknown": "⚪ 資訊不足，建議提供更完整內容以利判斷",
}

# 固定的查證建議事項，對應詐騙警示卡的「建議」區塊。
SCAM_ADVICE_ITEMS = [
    "不要因限時促銷急著付款",
    "確認產品完整品牌與許可／登記資訊",
    "查核所謂名醫推薦來源",
    "對疾病治療或快速療效宣稱保持警覺",
    "優先參考官方資料",
]


# attempted_sources 內的來源代號 → 中文顯示名稱。
_SCAM_SOURCE_NAME_LABELS = {
    "supabase": "Supabase",
    "neo4j": "Neo4j",
    "tfda": "TFDA",
}

# attempted_sources 內括號裡的查詢狀態代號 → 中文說明。查無對照時直接顯示
# 原始狀態代號，不猜測、不隱藏，避免顯示錯誤的查證結果。
_SCAM_SOURCE_STATUS_LABELS = {
    "connected_no_match": "查無相符紀錄",
    "found": "已找到相符紀錄",
    "not_connected": "本次未能連線查詢",
    "error": "本次查詢發生錯誤",
}


def _format_verification_sources(attempted_sources: list) -> list[str]:
    """把 product_retrieval_stage.attempted_sources（例如
    "supabase(connected_no_match)"）轉成查證結果區塊要顯示的中文說明清單。
    """
    lines: list[str] = []
    for raw in attempted_sources or []:
        raw_str = str(raw)
        if "(" in raw_str and raw_str.endswith(")"):
            source_key, _, status_key = raw_str[:-1].partition("(")
        else:
            source_key, status_key = raw_str, ""
        source_label = _SCAM_SOURCE_NAME_LABELS.get(source_key.strip().lower(), source_key.strip() or "資料來源")
        status_label = _SCAM_SOURCE_STATUS_LABELS.get(status_key.strip().lower(), status_key.strip() or "狀態不明")
        lines.append(f"{source_label}：{status_label}")
    return lines


def _extract_scam_scan_text(pipeline_result: dict) -> str:
    """Multimodal Routing Parity Patch Task D：組出「詐騙／可疑廣告訊號」掃描
    用的文字，與 _extract_original_text()（到處都在用的『使用者原始輸入』，
    含 registration_query 字號偵測等，本輪未改動）刻意分開，只在這裡使用。

    根因：純 URL 輸入時，_extract_original_text() 只會回傳 URL 字串本身
    （original_input 對 link 這個 input_type 只有 "url" 這個 key），Link Tool
    已經擷取到的網頁內容（可能包含「三天降血壓」「名醫推薦」之類的可疑訊號）
    完全沒有機會被 _is_scam_signal()／_detect_scam_signals() 掃描到；圖片／
    語音同理，original_input 對 image／speech 這兩個 input_type 也只有
    image_path／audio_path，沒有文字內容可供掃描。

    這裡額外併入 tool_stage.analysis_text——OCR／STT／網頁擷取後的純文字，
    見 research_pipeline/src/result_formatter.py 的統一 schema，所有
    input_type 都會填這個欄位（text 輸入時這個值本來就等於 original_text，
    沒有變化；image／speech／link 輸入時這是原本完全沒被掃描過的新訊號，
    純粹補齊，不會讓既有文字流程的掃描結果改變）。

    刻意不併入 GPT 產生的 claim_text（語意萃取的宣稱摘要）：那是 GPT 改寫過
    的衍生文字，不是使用者或頁面的原始內容，把它併入關鍵字比對可能讓既有
    文字流程的判定結果跟著漂移，不符合本輪「保持目前 text flow 完全不退步」
    的要求；也不使用 SCAM_EXPLICIT_QUESTION_KEYWORDS／
    _QUICK_EFFECT_CLAIM_PATTERN 以外的規則，不新增另一套判斷邏輯，也不得
    把 URL 本身（輸入管道）當成訊號——URL 字串不含中文關鍵字，天然不會被
    這裡的既有規則命中。
    """
    original_text = _extract_original_text(pipeline_result)
    parts = [original_text] if original_text else []

    analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text")
    if isinstance(analysis_text, str) and analysis_text.strip() and analysis_text.strip() != original_text:
        parts.append(analysis_text.strip())

    return "\n".join(parts)


def _is_scam_signal(original_text: str | None) -> bool:
    """判斷這次輸入是否為「明確詐騙／可疑廣告查證」疑問句（見 intent_classifier.py
    的 SCAM_EXPLICIT_QUESTION_KEYWORDS）。只有命中這裡的關鍵字才會把最終 Flex
    切換成詐騙警示卡；不可以只因為句子帶有產品名稱、或只是一般誇大宣稱
    （例如「這個保健食品可以根治糖尿病」）就切換卡片，避免過度判定。
    """
    text = original_text or ""
    return any(keyword in text for keyword in SCAM_EXPLICIT_QUESTION_KEYWORDS)


def _detect_scam_signals(original_text: str | None) -> tuple[list[dict], list[dict]]:
    """從原始輸入文字掃描出「可疑宣稱」（療效／醫療相關）與「可疑話術」
    （銷售／背書相關）兩類訊號，供詐騙警示卡顯示。回傳 (suspicious_claims,
    sales_tactics)，每筆為 {"text": 命中的原文片段, "note": 中文說明}。
    """
    text = original_text or ""
    suspicious_claims: list[dict] = []
    sales_tactics: list[dict] = []
    seen_claim_notes: set[str] = set()
    seen_tactic_notes: set[str] = set()

    quick_effect_match = _QUICK_EFFECT_CLAIM_PATTERN.search(text)
    if quick_effect_match:
        note = "快速療效／疾病改善宣稱，需要查證。"
        suspicious_claims.append({"text": quick_effect_match.group(0), "note": note})
        seen_claim_notes.add(note)

    for keyword, note in HEALTH_CLAIM_SIGNAL_PATTERNS:
        if keyword in text and note not in seen_claim_notes:
            suspicious_claims.append({"text": keyword, "note": note})
            seen_claim_notes.add(note)

    for keyword, note in SALES_TACTIC_SIGNAL_PATTERNS:
        # 這裡刻意用「命中關鍵字」去重（而不是用 note 說明文字去重）：
        # 「今天最後一天」與「限時優惠」共用同一句 note 說明，但兩者是
        # 訊息裡真的各自出現的獨立促購話術，必須各自顯示一筆，不能因為
        # note 相同就被誤判成重複而被吃掉。
        if keyword in text and keyword not in seen_tactic_notes:
            sales_tactics.append({"text": keyword, "note": note})
            seen_tactic_notes.add(keyword)

    return suspicious_claims, sales_tactics

# 佐證資料類型（evidence_type）中文對照
EVIDENCE_TYPE_LABELS = {
    "research_reference": "研究文獻引用",
    "clinical_trial_reference": "臨床試驗引用",
    "expert_endorsement": "專家背書",
    "institution_reference": "機構／單位背書或認證",
    "statistical_reference": "統計數據引用",
    "unknown": "來源類型不明",
}

# 佐證資料疑慮（possible_issue）中文對照
EVIDENCE_ISSUE_LABELS = {
    "vague_reference": "引用來源不具體",
    "missing_source": "未提供明確出處",
    "appears_specific": "引用內容具體",
    "none": "無明顯疑慮",
}

DISCLAIMER = (
    "知識庫比對僅根據本地有限的資料集進行，不代表醫療建議，也無法證明產品絕對安全。"
)


def _normalize_flags(flags: Any) -> list[str]:
    if flags is None:
        return []
    if isinstance(flags, str):
        return [flags]
    if isinstance(flags, (list, tuple, set)):
        return [str(item) for item in flags if item]
    return [str(flags)]


def _extract_claim_text(claim: dict) -> str:
    if not isinstance(claim, dict):
        return str(claim)
    for key in ("claim_text", "text", "summary", "title", "claim"):
        value = claim.get(key)
        if value:
            return str(value)
    return str(claim)


# ---------------------------------------------------------------------------
# Final Release Stabilization Section 12-13：Label Claim Scoping——package
# semantic extraction 可能把用法／藥物注意事項／保存方式／投保說明／過敏
# 警語／每日上限誤判成 advertising claim，進而讓 Risk Agent 誤判 medium／
# high risk。這裡在 claim 進入風險關鍵字比對／claim_category／red_flag
# 計分之前，先過濾掉與既有 label_information.usage／warnings／allergen_info
# 高度重疊、或明顯是安全提醒／保存方式／投保客服等行政資訊的項目——這些
# 仍完整保留在包裝證據本身（呼叫端顯示包裝資訊時不受影響），只是不讓它們
# 被當成廣告宣稱評分。真正的行銷宣稱（促進代謝／改善睡眠／治療...／
# 保證...）不受影響，仍會進 Scam／Risk Analysis。
# ---------------------------------------------------------------------------

_PACKAGE_SAFETY_OR_ADMIN_EXCLUSION_TERMS = [
    # 保存方式
    "置於陰涼", "避免陽光直射", "常溫保存", "冷藏保存", "遠離兒童", "開封後",
    "保存期限", "保存方式",
    # 投保／客服／行政資訊
    "投保", "產品責任險", "客服專線", "統一編號", "如有疑問請洽", "服務專線",
    # 醫療安全提醒（提醒諮詢醫師／藥師，不是宣稱療效）
    "請洽詢醫師", "請詢問醫師", "請洽詢藥師", "請詢問藥師", "請先諮詢", "服藥者",
    "孕婦", "哺乳", "慢性病患者", "特殊疾病", "如有不適請停止使用",
]


def _is_label_safety_or_administrative_text(claim_text: str, reference_texts: list[str]) -> bool:
    """判斷這段 claim 文字是不是其實只是既有 label 欄位（用法／警語／過敏原）
    的重複，或是明顯的保存方式／投保客服／醫療安全提醒——這些不是廣告
    宣稱，不該被拿去做風險關鍵字比對。"""
    if not claim_text or not claim_text.strip():
        return False
    normalized_claim = _normalize_dedupe_text(claim_text)
    for reference in reference_texts:
        normalized_reference = _normalize_dedupe_text(reference)
        if not normalized_reference:
            continue
        if normalized_claim in normalized_reference or normalized_reference in normalized_claim:
            return True
    return any(term in claim_text for term in _PACKAGE_SAFETY_OR_ADMIN_EXCLUSION_TERMS)


def sanitize_package_claims_for_risk(claims: list, label_info: dict) -> list:
    """Section 12：回傳過濾後的 claims 清單，供風險關鍵字比對／
    claim_category／red_flag 計分使用；不修改、不刪除呼叫端顯示包裝資訊
    時使用的原始 claims（呼叫端如需完整包裝內容，應另外讀取
    label_information 本身，不是這裡回傳的過濾清單）。
    """
    if not isinstance(claims, list):
        return []
    label_info = label_info if isinstance(label_info, dict) else {}
    reference_texts = [str(label_info.get("usage") or "")]
    for key in ("warnings", "allergen_info"):
        values = label_info.get(key)
        if isinstance(values, list):
            reference_texts.extend(str(v) for v in values if isinstance(v, str))
    reference_texts = [text for text in reference_texts if text.strip()]

    sanitized = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_text = _extract_claim_text(claim)
        if _is_label_safety_or_administrative_text(claim_text, reference_texts):
            continue
        sanitized.append(claim)
    return sanitized


def _collect_claims(semantic_data: dict) -> list[dict]:
    if not isinstance(semantic_data, dict):
        return []

    if "combined_claims" in semantic_data:
        claims = []
        for item in semantic_data.get("combined_claims", []):
            if isinstance(item, dict):
                claim = item.get("claim", item)
                if isinstance(claim, dict):
                    claims.append(claim)
        return claims

    if "claims" in semantic_data and isinstance(semantic_data["claims"], list):
        return [claim for claim in semantic_data["claims"] if isinstance(claim, dict)]

    return []


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def _text_contains_keyword(text: str, keywords: list[str]) -> list[str]:
    if not text:
        return []
    text_lower = text.lower()
    return [keyword for keyword in keywords if keyword.lower() in text_lower]


def _extract_original_text(pipeline_result: dict) -> str:
    original_input = pipeline_result.get("original_input", {})
    if isinstance(original_input, dict):
        for key in ("text", "url"):
            value = original_input.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _extract_input_type(pipeline_result: dict) -> str:
    pipeline = pipeline_result.get("pipeline", {})
    if isinstance(pipeline, dict):
        input_type = pipeline.get("input_type")
        if isinstance(input_type, str) and input_type.strip():
            return input_type.strip()
    return "unknown"


def _build_risk_summary(risk_level: str) -> str:
    if risk_level == "high":
        return "偵測到高風險宣稱特徵，請在相信或分享這則內容之前，先仔細確認相關資訊。"
    if risk_level == "medium":
        return "偵測到中等風險宣稱特徵，建議在查證之前，先將這則內容視為未經證實。"
    if risk_level == "low":
        return "僅偵測到少量宣稱風險特徵，但這不代表產品絕對安全。"
    return "本次輸入的資訊不足，系統無法給出明確的風險層級判定。"


def _has_short_text_claim(text: str) -> bool:
    return bool(text and len(text.strip()) <= 120 and not text.lower().startswith(("http://", "https://")))


def _extract_knowledge_stage(pipeline_result: dict) -> dict:
    return pipeline_result.get("knowledge_retrieval_stage", {}) or {}


RAG_NO_EVIDENCE_REPLY = (
    "目前已審核的知識庫沒有找到足夠證據，因此無法確認這項醫療結論。"
    "請勿據此自行開始、停用或調整治療，建議詢問醫師或藥師。"
)


def build_rag_evidence_text(
    pipeline_result: dict, existing_report: dict | None = None
) -> str | None:
    """Build a source-bound LINE answer from server-retrieved evidence only."""
    knowledge_result = (_extract_knowledge_stage(pipeline_result).get("result") or {})
    rag = knowledge_result.get("rag_evidence") if isinstance(knowledge_result, dict) else None
    if not isinstance(rag, dict):
        return None

    evidence = [item for item in (rag.get("evidence") or []) if isinstance(item, dict)]
    if rag.get("status") == "available" and evidence:
        excerpts: list[str] = []
        sources: list[str] = []
        for item in evidence[:3]:
            chunk = str(item.get("chunk_text") or "").strip()
            if chunk:
                excerpts.append(chunk[:450])
            title = str(item.get("document_title") or "未命名來源").strip()
            identifier = str(item.get("source_identifier") or "").strip()
            url = str(item.get("source_url") or "").strip()
            source_line = f"- {title}"
            if identifier:
                source_line += f"（{identifier}）"
            if url:
                source_line += f"\n  {url}"
            sources.append(source_line)
        if not excerpts:
            return RAG_NO_EVIDENCE_REPLY
        return (
            "根據已審核知識庫：\n"
            + "\n\n".join(excerpts)
            + "\n\n安全提醒：此資訊不能取代個別醫療評估；請勿自行開始、停用或調整藥物或治療。"
            + "\n\n文獻來源：\n"
            + "\n".join(sources)
        )

    if rag.get("status") == "no_evidence":
        report = existing_report or {}
        product_found = (
            (pipeline_result.get("product_retrieval_stage") or {}).get("status") == "found"
        )
        if not report.get("interaction_warnings") and not product_found:
            return RAG_NO_EVIDENCE_REPLY
    return None


# ---------------------------------------------------------------------------
# 產品資料查詢（Retriever：Supabase → Neo4j）狀態說明
# 依修改需求文件「查詢優先順序」：所有查詢都要先查資料庫，LLM 只能整理，
# 不可以自己幻想內容；資料庫查不到／尚未連接時，要清楚告知使用者，不能空白。
# ---------------------------------------------------------------------------

PRODUCT_SOURCE_LABELS = {
    "supabase": "Supabase 產品資料庫",
    "neo4j": "Neo4j 產品知識圖譜",
    "tfda": "TFDA 官方開放資料（衛生福利部食品藥物管理署）",
}


def _extract_product_retrieval_stage(pipeline_result: dict) -> dict:
    return pipeline_result.get("product_retrieval_stage", {}) or {}


def _describe_product_retrieval(product_stage: dict) -> str:
    """依查詢結果組出「資料來源」說明。

    查詢優先順序固定為 Supabase → Neo4j → TFDA 官方開放資料，只有三個來源都
    查無資料，才可以誠實說「目前官方與資料庫皆未收錄」，而且一定要附上使用者
    可以自行再查證的具體建議，不能講完就結束、也不可以誤寫成「使用者資訊不足」
    （品牌／品名有辨識出來，只是三個資料來源都沒收錄這項產品，是兩件不同的事）。
    """
    status = product_stage.get("status")
    if status == "found":
        source_label = PRODUCT_SOURCE_LABELS.get(product_stage.get("source"), "產品資料庫")
        return f"已透過 {source_label} 查詢到相符的產品資料，以下內容以查詢結果為準。"
    if status == "skipped":
        return "本次輸入內容中未能辨識出品牌或產品名稱，因此未執行 Supabase／Neo4j／TFDA 產品資料查詢。"
    if status == "not_found":
        return (
            "已辨識出產品名稱，並依序查詢 Supabase、Neo4j、TFDA 官方開放資料，"
            "但目前官方與資料庫皆未收錄這項產品的完整資料，因此以下品牌、產品、成分等內容為 AI 由您提供的"
            "文字或照片整理而成，並非官方查證結果。建議：(1) 至衛生福利部食品藥物管理署官網"
            "（https://consumer.fda.gov.tw）自行查詢核可字號；(2) 直接查看產品包裝上的許可證字號與廠商資訊；"
            "(3) 若是新核可或未登記的產品，建議聯繫廠商索取相關證明文件。"
        )
    if status == "unavailable":
        return (
            "已嘗試依序查詢 Supabase、Neo4j、TFDA，但本次三者皆無法連線查詢，"
            "因此以下品牌、產品、成分等內容為 AI 由您提供的文字或照片整理而成，並非官方查證結果。"
            "如需正確資訊，請至品牌官方網站或衛生福利部食品藥物管理署（TFDA）查詢。"
        )
    return "尚未執行產品資料庫查詢。"


def _build_ingredient_not_found_source_note(attempted_sources: list) -> str:
    """ingredient_query 狀態 D（product_retrieval_stage 不為 found，見規則七）
    專用的簡短資料來源說明：依實際 attempted_sources 逐一列出 Supabase／
    Neo4j／TFDA 本次的真實查詢狀態，不得寫死、不得誇大。

    規則：
    1. 未執行的來源不得寫成已查詢（沒被嘗試到時 _source_substatus 回傳
       None，對應「未執行查詢」）。
    2. 連線失敗（not_connected）不得寫成未找到，改用「本次查詢未完成」。
    3. 使用 TFDA 本機官方資料快取時，固定標示「TFDA 官方資料快取」。

    與 _build_source_detail_note()（registration_query 專用）共用同一組
    REGISTRATION_SUBSTATUS_LABELS／_source_substatus()，只是欄位標籤與整體
    文字格式因卡片不同而各自獨立維護，不互相複製。
    """
    parts = []
    for label, source_name in (("Supabase", "supabase"), ("Neo4j", "neo4j"), ("TFDA 官方資料快取", "tfda")):
        substatus = _source_substatus(attempted_sources, source_name)
        status_label = REGISTRATION_SUBSTATUS_LABELS.get(substatus, "未執行查詢")
        parts.append(f"{label}：{status_label}")
    return "；".join(parts) + "。"


def _severity_rank(value: str) -> int:
    return {"high": 3, "medium": 2, "low": 1, "unknown": 0}.get(value, 0)


def _max_risk_level(base: str, knowledge: str) -> str:
    ranks = {"unknown": 0, "low": 1, "medium": 2, "high": 3}
    return max((base, knowledge), key=lambda value: ranks.get(value, 0))


def _format_interaction_items(raw: list) -> list[dict]:
    """把交互作用比對結果（不管是 potential／assessed／confirmed 哪一批）轉成
    報告／Flex 共用的顯示格式。純格式轉換，不做任何「這批資料算不算數」的
    判斷——那是呼叫端（依 interaction_context_status）要決定的事，見
    _build_assessed_interaction_warnings() 與 _build_potential_interaction_hints()。
    """
    warnings = []
    if not isinstance(raw, list):
        return []

    for item in raw:
        if not isinstance(item, dict):
            continue
        severity = str(item.get("severity") or "unknown").lower()
        reason_mechanism = item.get("reason_mechanism") or ""
        warnings.append(
            {
                "subject": item.get("subject", ""),
                "object": item.get("object", ""),
                "severity": severity if severity in {"high", "medium", "low"} else "unknown",
                # RA-3 P1-high Defect 1：description 保留既有 fallback 相容行為
                # （原本呼叫端只讀 description），但 reason_mechanism 必須原樣保留
                # 成獨立欄位——has_meaningful_interaction_detail()／
                # build_interaction_detail_view() 都是直接讀 reason_mechanism，
                # 之前這裡沒有輸出這個 key，導致 Information Gain Gate 永遠拿到
                # 空值、誤判成「沒有額外證據」而隱藏「查看判斷依據」按鈕。
                "reason_mechanism": reason_mechanism,
                "description": reason_mechanism or item.get("description") or "",
                "symptoms": item.get("symptoms") or "",
                "recommendation": item.get("recommendation") or "Consult a qualified clinician or pharmacist.",
            }
        )

    warnings.sort(
        key=lambda item: (
            -_severity_rank(item["severity"]),
            item.get("subject", ""),
            item.get("object", ""),
        )
    )
    return warnings[:3]


def _build_interaction_warnings(knowledge_stage: dict) -> list[dict]:
    """舊版相容用途：直接把 interaction_results（未經 context 篩選）轉成顯示
    格式。目前計分／示警邏輯已改用 _build_assessed_interaction_warnings()，
    這個函式保留給仍需要「查得到的全部潛在交互作用」的呼叫端使用。
    """
    result = knowledge_stage.get("result") or {}
    raw = result.get("interaction_results") if isinstance(result, dict) else []
    return _format_interaction_items(raw)


def _build_assessed_interaction_warnings(knowledge_stage: dict) -> list[dict]:
    """核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。

    只有經過 interaction context 判定為 pair_query（使用者明確詢問的搭配）
    或 confirmed_co_use（使用者明確確認同時使用）的項目，才可以進入這裡，
    用於風險計分與「確定的交互作用」文案。product_only／uncertain 一律不
    計分，即使資料庫查得到潛在交互作用。

    舊格式相容：若 knowledge_stage.result 沒有 assessed_interactions 欄位
    （例如測試直接建構 knowledge_retrieval_stage，未經過真正的
    check_interactions() 分類流程），維持原本「不主動過濾」的行為，避免
    在缺乏 context 資訊時把既有呼叫端的既有資料誤判掉。
    """
    result = knowledge_stage.get("result") or {}
    if not isinstance(result, dict):
        return []
    if "assessed_interactions" in result:
        return _format_interaction_items(result.get("assessed_interactions") or [])
    return _format_interaction_items(result.get("interaction_results") or [])


def _build_potential_interaction_hints(knowledge_stage: dict) -> list[dict]:
    """product_only／uncertain 情境下，資料庫查得到的候選交互作用，只能用於
    一般提醒與追問（假設性語氣），不得當成使用者目前確實存在的交互作用。
    """
    result = knowledge_stage.get("result") or {}
    if not isinstance(result, dict):
        return []
    raw = result.get("potential_interactions")
    if raw is None:
        raw = result.get("interaction_results") or []
    return _format_interaction_items(raw)


def _extract_interaction_context(knowledge_stage: dict) -> dict:
    """整理 interaction context 相關欄位供報告使用，並計算
    interaction_score_contribution（僅在 assessed_interactions 非空時，取其
    中最高的嚴重程度，否則固定為 0）。
    """
    result = knowledge_stage.get("result") or {}
    if not isinstance(result, dict):
        result = {}

    assessed_raw = result.get("assessed_interactions")
    has_context_fields = "interaction_context_status" in result
    if assessed_raw is None:
        assessed_raw = result.get("interaction_results") or []

    score_contribution = 0
    if isinstance(assessed_raw, list):
        ranks = [
            _severity_rank(str(item.get("severity") or "unknown").lower())
            for item in assessed_raw
            if isinstance(item, dict)
        ]
        if ranks:
            score_contribution = max(ranks)

    return {
        "interaction_context_status": result.get("interaction_context_status") if has_context_fields else None,
        "interaction_risk_scope": result.get("interaction_risk_scope") if has_context_fields else None,
        "user_mentioned_items": result.get("user_mentioned_items") or [],
        "confirmed_user_items": result.get("confirmed_user_items") or [],
        "negated_user_items": result.get("negated_user_items") or [],
        "requested_pair_items": result.get("requested_pair_items") or [],
        "potential_interactions": result.get("potential_interactions") or result.get("interaction_results") or [],
        "assessed_interactions": assessed_raw,
        "confirmed_interactions": result.get("confirmed_interactions") or [],
        "interaction_score_contribution": score_contribution,
    }


INTERACTION_SECTION_COPY = {
    "product_only": {
        "title": "需要補充使用資訊",
        "summary": (
            "目前已辨識到產品資訊，但尚未取得您同時使用的保健品、食品或藥物資訊，"
            "因此目前無法判定是否存在實際交互作用。"
        ),
    },
    "pair_query": {
        "title": "搭配風險分析",
        "summary": "以下分析的是您詢問的兩項產品／成分搭配，不代表您目前一定正在同時使用。",
    },
    "confirmed_co_use": {
        "title": "使用安全提醒",
        "summary": "您已表示目前同時使用以下項目，系統依已確認的搭配進行分析。",
    },
    "uncertain": {
        "title": "需要進一步確認",
        "summary": "目前無法確定您是否正在同時使用相關產品或藥物，請先確認後再進行風險判斷。",
    },
}


# Answer-First, Compact UX Patch Task C：backend severity（high／medium／low，
# 完全保留，不修改 interaction_checker.py／計分邏輯）與 user-facing 呈現
# 分開。使用者看到的字眼刻意避開「嚴重程度：高」這種容易被誤讀成官方臨床
# 風險分級的講法，改用「需要留意的程度」語感的措辭。
USER_FACING_SEVERITY_LABELS = {
    "high": "需特別留意",
    "medium": "建議留意",
    "low": "一般注意",
}


def _user_facing_severity_label(severity: str | None) -> str:
    return USER_FACING_SEVERITY_LABELS.get(str(severity), "建議留意")


def _build_interaction_section(
    interaction_context_status: str | None,
    potential_hints: list[dict],
    assessed_warnings: list[dict],
) -> dict | None:
    """依 interaction_context_status 組出「可能需要確認的搭配／搭配風險分析／
    使用安全提醒／需要進一步確認」區塊內容，四種情境共用同一份規則（依需求
    規格書第十一點），不分別在圖片／語音／文字各自加臨時例外。
    """
    if interaction_context_status not in INTERACTION_SECTION_COPY:
        return None

    copy = INTERACTION_SECTION_COPY[interaction_context_status]
    title = copy["title"]
    summary = copy["summary"]
    items: list[str] = []

    if interaction_context_status == "product_only":
        object_names = _dedupe([item.get("object", "") for item in potential_hints if item.get("object")])[:3]
        if object_names:
            summary = f"這項產品若與{'、'.join(object_names)}同時使用，可能需要進一步確認。"
        for item in potential_hints[:3]:
            object_name = item.get("object", "")
            if not object_name:
                continue
            items.append(f"若同時使用「{object_name}」，可能需要注意：{item.get('description') or '可能產生交互作用'}。")
    elif interaction_context_status == "pair_query":
        for item in assessed_warnings[:3]:
            subject = item.get("subject", "")
            object_name = item.get("object", "")
            items.append(
                f"「{subject}」和「{object_name}」一起使用時，{_user_facing_severity_label(item.get('severity'))}："
                f"{item.get('description') or '需要留意可能產生交互作用'}。"
            )
        if not items:
            items.append("此搭配目前查無已知的交互作用資料，不代表一定沒有風險。")
    elif interaction_context_status == "confirmed_co_use":
        for item in assessed_warnings[:3]:
            subject = item.get("subject", "")
            object_name = item.get("object", "")
            items.append(
                f"您同時使用「{subject}」與「{object_name}」，{_user_facing_severity_label(item.get('severity'))}："
                f"{item.get('description') or ''}建議先問過醫師或藥師。"
            )
        if not items:
            items.append("目前資料庫查無您已確認同時使用項目的交互作用資料，不代表一定沒有風險。")
    elif interaction_context_status == "uncertain":
        items = []

    return {"title": title, "summary": summary, "items": items}


def _build_knowledge_status_description(knowledge_status: str) -> str:
    if knowledge_status == "not_found":
        return "本次未在知識庫中比對到已知的交互作用資料，但這不代表產品絕對安全。"
    if knowledge_status in {"failed", "unavailable"}:
        return "知識庫查詢本次未能完成，本報告僅根據語意分析結果產生，交互作用資訊可能不完整。"
    if knowledge_status == "disabled":
        return "本次分析未啟用知識庫比對功能。"
    return DISCLAIMER


# ---------------------------------------------------------------------------
# Debug Log：依需求規格書第 4 點，在每個關鍵環節輸出結構化除錯資訊，
# 方便追查資料在哪一個步驟遺失或格式錯誤，而不是只看到最終的「Unknown」。
# ---------------------------------------------------------------------------

def _debug_section(title: str, content: str) -> None:
    banner = "=" * 26
    print(f"\n{banner}\n【{title}】\n{banner}\n{content}\n")


INPUT_TYPE_DEBUG_LABELS = {
    "text": "文字輸入",
    "link": "網址擷取",
    "image": "拍照 OCR",
    "speech": "語音辨識",
    "unknown": "未知輸入類型",
}


def _debug_log_risk_analysis_input(pipeline_result: dict, claims: list[dict], label_info: dict) -> None:
    input_type = _extract_input_type(pipeline_result)
    input_label = INPUT_TYPE_DEBUG_LABELS.get(input_type, input_type)
    _debug_section(
        "Risk Analysis Agent",
        (
            f"收到的輸入類型：{input_label}\n"
            f"收到的宣稱數量：{len(claims)}\n"
            f"收到的產品標示資訊：產品名稱={label_info.get('product_name')!r}, "
            f"品牌={label_info.get('brand_name')!r}, 內容量={label_info.get('net_content')!r}, "
            f"使用方式={label_info.get('usage')!r}"
        ),
    )


def _debug_log_risk_analysis_output(report: dict) -> None:
    _debug_section(
        "Risk Analysis Agent",
        (
            f"判定風險層級：{report.get('risk_level')}\n"
            f"判定原因：{report.get('risk_reason')}\n"
            f"主要宣稱：{report.get('main_claims')}\n"
            f"可能風險：{report.get('risk_signals')}"
        ),
    )


# ---------------------------------------------------------------------------
# 長輩友善版面：親切開場 → 一句話結論 → 重點摘要 → 詳細產品資訊
# 使用者要求「不要一開始就顯示產品資訊，而是先產生一段 AI 分析摘要」，
# 這裡負責組出開場白、結論與摘要三個區塊的內容（詳細產品資訊沿用既有欄位）。
# ---------------------------------------------------------------------------

GREETING_BY_INPUT_TYPE = {
    "image": "📸 已成功辨識您上傳的產品！",
    "speech": "🎤 已成功為您分析語音內容！",
    "link": "🔗 已成功為您分析網頁內容！",
    "text": "😊 我幫您查詢完成囉！",
    "default": "😊 我幫您查詢完成囉！",
}

CONCLUSION_BY_RISK_LEVEL = {
    "high": ("🔴", "建議謹慎評估，內容含有較高風險的宣稱或交互作用。"),
    "medium": ("🟡", "建議斟酌使用，部分內容需要進一步確認。"),
    "low": ("🟢", "建議可以安心食用（請依照建議攝取量使用）。"),
    "unknown": ("⚪", "目前資訊不足，暫時無法判斷是否適合食用。"),
}

# P0 修正（Task D）：risk_level 是由「交互作用資料」推高、而不是真的有誇大／
# 詐騙宣稱時，不得使用「宣稱」相關字眼（見 _build_ai_summary()／
# generate_demo_report() 的 is_interaction_driven 判斷）。這裡只覆蓋 high／
# medium：low／unknown 原本的文案本來就沒有提到「宣稱」，不需要另外處理。
INTERACTION_DRIVEN_CONCLUSION_BY_RISK_LEVEL = {
    "high": ("🔴", "建議謹慎評估，目前使用情境中找到需要注意的搭配資訊。"),
    "medium": ("🟡", "建議斟酌使用，目前使用情境中找到可能需要留意的搭配資訊。"),
}

# Professor Release A2 Task 9：URL（網頁／連結）內容的預設使用者需求不是
# 「這個產品安不安全」，而是「這個頁面是否有需要特別查證的地方，以及下一步
# 應該做什麼」——網頁上的宣稱是否誇大，跟這項產品本身是否安全是兩件不同的
# 事，不可以把「網頁宣稱風險」講成「這產品不安全」。CONCLUSION_BY_RISK_LEVEL
# 「建議可以安心食用」「建議謹慎評估」這類措辭是針對已辨識出明確產品的
# 食用建議，不適用於網頁查證情境，這裡另外定義一套 URL 專屬措辭，只在
# input_type == "link" 時套用，不影響文字／圖片／語音既有措辭與既有測試。
URL_CLAIM_CONCLUSION_BY_RISK_LEVEL = {
    "high": ("🔴", "這個頁面的宣稱風險較高，建議在購買或使用前先進一步查證。"),
    "medium": ("🟠", "這個頁面有多項宣稱需要進一步查證。"),
    "low": ("🟡", "這個頁面的宣稱風險較低，但仍建議留意內容來源。"),
    "unknown": ("⚪", "這個頁面目前沒有足夠內容可供查證。"),
}

# P0 修正：「沒有成立風險 ≠ 可以安心食用」。
#
# interaction_context_status 是 "product_only"／"uncertain"，或
# interaction_risk_scope 是 "informational"（代表這次只是單一產品的資訊性
# 情境，沒有形成需要評估的搭配），且本次完全沒有任何 assessed interaction
# （含 Profile 併入的部分）時，即使 backend risk_level 算出來是 "low"，也
# 不代表「已驗證安全」——那只是「本次沒有成立需要評估的搭配情境」，不能
# 用「安心食用」這類肯定安全的措辭。
#
# 對應核心安全原則：
#   no assessed interaction ≠ safe
#   low system risk ≠ safe to consume
#   product_only ≠ personal safety assessment
#   not found ≠ safe
#
# 文字刻意不提及任何特定成分名稱（例如使用者剛否定的品項），保持通用性，
# 不得只針對否定語句 hardcode——任何 product_only／uncertain／informational
# 且沒有 assessed interaction 的情境都適用同一套中性文案。
INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_EMOJI = "⚪"
INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT = "目前未形成需要評估的搭配情境，因此本次不會以特定併用進行風險判斷。"
INTERACTION_CONTEXT_NO_ASSESSMENT_SUMMARY = (
    "依目前提供的資訊，尚未發現需要針對特定搭配進行的風險判斷。"
    "若要評估這項產品本身是否適合您，仍需依產品成分、攝取量及個人健康狀況進一步確認。"
)
INTERACTION_CONTEXT_NO_ASSESSMENT_KEY_POINT = (
    "是否建議食用：本次未形成需要評估的搭配情境，是否適合您仍需依產品成分、攝取量及個人健康狀況自行留意。"
)


def _has_no_interaction_assessment_context(interaction_context: dict, interaction_warnings: list[dict]) -> bool:
    return bool(
        (
            interaction_context.get("interaction_context_status") in {"product_only", "uncertain"}
            or interaction_context.get("interaction_risk_scope") == "informational"
        )
        and not interaction_warnings
    )


def _build_conclusion(risk_level: str, is_interaction_driven: bool = False) -> tuple[str, str]:
    if is_interaction_driven and risk_level in INTERACTION_DRIVEN_CONCLUSION_BY_RISK_LEVEL:
        return INTERACTION_DRIVEN_CONCLUSION_BY_RISK_LEVEL[risk_level]
    return CONCLUSION_BY_RISK_LEVEL.get(risk_level, CONCLUSION_BY_RISK_LEVEL["unknown"])


def _has_exaggeration_signal(claim_categories: list[str], matched_high_keywords: list[str], all_flags: list[str]) -> bool:
    return bool(
        "disease_treatment" in claim_categories
        or matched_high_keywords
        or (set(all_flags) & HIGH_RISK_FLAGS)
    )


def _build_ai_summary(
    risk_level: str,
    product_name: str | None,
    active_ingredients: list[str],
    target_groups: list[str],
    precautions: list[str],
    interaction_warnings: list[dict],
    has_exaggeration: bool,
    is_interaction_driven: bool = False,
) -> str:
    """組出一段像藥師向長輩解說的自然語言摘要（約 50~100 字），不是條列、也不是把下方內容拼接起來。

    每個句子對應規格書要求回答的問題：是否可以安心食用、是否有風險、
    哪些人需要注意、是否有違規或誇大宣稱、是否有交互作用。

    P0 修正（Task D）：is_interaction_driven 為 True 時（risk_level 是由交互作用
    資料推高、沒有真正的誇大／詐騙宣稱訊號），開場句不得使用「宣稱」相關字眼，
    改用中性的「使用情況／搭配資訊」語意，避免使用者根本沒提供廣告或功效宣稱，
    畫面卻說「宣稱內容風險偏高」。
    """
    sentences: list[str] = []
    has_product_name = bool(product_name) and product_name != "本次未能辨識出明確的產品名稱"
    subject = f"「{product_name}」" if has_product_name else "這項產品"

    if risk_level == "high":
        if is_interaction_driven:
            sentences.append("依目前提供的使用情況，偵測到需要注意的搭配資訊，建議先仔細確認後再考慮如何使用")
        else:
            sentences.append(f"{subject}的宣稱內容風險偏高，建議先仔細確認後再考慮是否食用")
    elif risk_level == "medium":
        if is_interaction_driven:
            sentences.append("依目前提供的使用情況，偵測到可能需要留意的搭配資訊，建議斟酌使用並多留意相關提醒")
        else:
            sentences.append(f"{subject}的部分宣稱內容有中等程度的風險，建議斟酌使用並多留意相關警語")
    elif risk_level == "low":
        sentences.append(f"{subject}目前沒有發現明顯的高風險宣稱，依照建議攝取量使用相對安心")
    else:
        sentences.append("這次提供的資訊還不夠完整，暫時無法判斷是否可以安心食用，建議提供更清楚的照片或說明")

    if has_exaggeration:
        sentences.append("內容中出現類似「治療」「保證」等誇大或醫療效能的用詞，這類廣告可能不符合食品相關法規")

    if active_ingredients and active_ingredients[0] != "本次未能辨識出明確的主要成分。":
        sentences.append(f"主要成分包含{'、'.join(active_ingredients[:2])}")

    if interaction_warnings:
        top = interaction_warnings[0]
        object_name = top.get("object", "")
        sentences.append(f"如果您正在使用「{object_name}」，可能會與此產品產生交互作用，建議先詢問醫師或藥師")
    elif target_groups:
        sentences.append(f"{'、'.join(target_groups[:2])}使用前請特別留意")
    elif precautions and "本次未標示明確的注意事項" not in precautions[0]:
        sentences.append("使用前請留意相關警語與注意事項")

    return "，".join(sentences[:2]) + "。" + "".join(f"{s}。" for s in sentences[2:])


def _build_key_points(
    risk_level: str,
    precautions: list[str],
    target_groups: list[str],
    interaction_warnings: list[dict],
    has_exaggeration: bool,
) -> list[str]:
    """本次重點（3~5 點）：快速告訴使用者是否建議食用、風險等級、最重要注意事項、是否需要詢問醫師。

    這裡回答的是「決策問題」，不是把資料欄位直接列出來。
    """
    points: list[str] = []

    if risk_level == "high":
        points.append("是否建議食用：暫不建議食用，請先確認產品資訊或諮詢專業人士。")
    elif risk_level == "medium":
        points.append("是否建議食用：可斟酌使用，但需留意相關警語。")
    elif risk_level == "low":
        points.append("是否建議食用：可依照建議攝取量安心食用。")
    else:
        points.append("是否建議食用：資訊不足，暫無法給出明確建議。")

    risk_level_label = {"high": "高", "medium": "中", "low": "低"}.get(risk_level, "無法判定")
    points.append(f"風險等級：{risk_level_label}")

    if interaction_warnings:
        top = interaction_warnings[0]
        points.append(f"最重要注意事項：可能與「{top.get('object', '')}」產生交互作用。")
    elif precautions and "本次未標示明確的注意事項" not in precautions[0]:
        points.append(f"最重要注意事項：{_limit_text_local(precautions[0], 40)}")
    elif target_groups:
        points.append(f"最重要注意事項：{'、'.join(target_groups[:2])}請留意使用。")
    else:
        points.append("最重要注意事項：本次未標示特別的注意事項。")

    needs_doctor = bool(interaction_warnings) or risk_level in {"high", "medium"}
    points.append(
        "是否需要詢問醫師：建議先詢問醫師或藥師。" if needs_doctor else "是否需要詢問醫師：如無特殊病史，一般情況下非必要，如有疑慮仍可諮詢。"
    )

    if has_exaggeration:
        points.append("是否有誇大宣稱：內容疑似包含誇大或醫療效能宣稱，請留意廣告合法性。")

    return points[:5]


def _build_app_recommendations(
    risk_level: str,
    interaction_warnings: list[dict],
    has_exaggeration: bool,
) -> list[str]:
    """呷安心建議（1~3 點）：依分析結果動態產生，不是固定模板。"""
    recommendations = ["建議依照產品標示的每日建議攝取量食用，不要自行增加份量。"]

    if interaction_warnings or risk_level in {"high", "medium"}:
        recommendations.append("若您正在服藥或有慢性病史，建議先詢問醫師或藥師後再使用。")

    if has_exaggeration:
        recommendations.append("廣告宣稱僅供參考，不要因為誇大字眼而自行判斷療效或增加食用量。")

    return recommendations[:3]


# ---------------------------------------------------------------------------
# LINE 個人化安全設定檔 MVP：依使用者自願提供、已同意套用的設定檔內容，
# 產生「依您的設定提醒」區塊。
#
# 核心原則：設定檔裡的既有項目（current_supplements／medication_or_diet_notes）
# 只是使用者過去自願確認的資訊；本次查詢的產品不代表使用者已經在用。
# Profile 不得覆蓋 interaction_context_status，只有本次訊息本身已經是
# confirmed_co_use，或使用者本次明確確認「現在也在用」本次查詢的產品時，
# 才可以把設定檔項目併入已確認交互作用計分。
# ---------------------------------------------------------------------------

_PROFILE_SELF_USE_CONFIRMED_PATTERN = re.compile(
    r"(?:正在|已經在|已在|一直在|一直有|現在有|目前有|同時服用|同時使用|同時吃|"
    r"有在吃|有在服用|有吃|有服用|有使用|在吃|在服用|在使用)"
)
# 與 knowledge_retrieval/src/interaction_context_classifier.py 的假設／問句
# 判斷邏輯刻意保持一致（該模組不對外曝露這個函式，且專案內 adapters／report
# 之間本來就不互相 import，是既有慣例）。
_PROFILE_HYPOTHETICAL_OR_QUESTION_PATTERN = re.compile(
    r"(?:如果|假如|要是|倘若|嗎|可以.*一起|能不能|能否|可不可以|一起吃|一起用|一起服用|會怎樣|會不會)"
)


def _has_self_use_confirmation_signal(raw_text: str) -> bool:
    """偵測使用者是否確認自己目前正在使用『本次查詢的產品』本身（不論有沒有
    在同一句話裡指定搭配對象），供判斷本次查詢產品是否可以與設定檔既有項目
    形成已確認搭配使用。
    """
    text = (raw_text or "").strip()
    if not text:
        return False
    return bool(
        _PROFILE_SELF_USE_CONFIRMED_PATTERN.search(text)
        and not _PROFILE_HYPOTHETICAL_OR_QUESTION_PATTERN.search(text)
    )


_ALLERGY_GENERIC_SUFFIXES = ["相關成分", "類過敏", "製品", "過敏", "類"]


def _allergy_root(term: str) -> str:
    """去除「魚類」「海鮮過敏」這類泛用後綴，取出可用於比對已驗證成分的字根
    （例如「魚類」→「魚」），不做任何醫療推論，純字串處理。
    """
    root = (term or "").strip()
    for suffix in _ALLERGY_GENERIC_SUFFIXES:
        if root.endswith(suffix) and len(root) > len(suffix):
            return root[: -len(suffix)]
    return root


def _match_allergy_alerts(allergies: list[str], verified_ingredients: list[str]) -> list[tuple[str, str]]:
    """只有設定檔過敏項目與『已驗證產品成分』存在直接、可追溯的字串比對時，
    才視為命中；不自動診斷、不推測疾病、不因慢性病名稱就宣稱產品不能使用。
    """
    matches: list[tuple[str, str]] = []
    for allergy in allergies or []:
        root = _allergy_root(allergy)
        if not root:
            continue
        for ingredient in verified_ingredients or []:
            if not ingredient:
                continue
            if root in ingredient or ingredient in allergy:
                matches.append((allergy, ingredient))
                break
    return matches


def _lookup_profile_relevant_interactions(subjects: list[str], profile_items: list[str]) -> list[dict]:
    """延遲載入 researcher_agent（會觸發 research_pipeline 的動態載入機制），
    避免只是匯入 report_agent.py 就連帶觸發整條跨專案動態載入鏈，影響到與
    個人化功能完全無關的既有測試。查詢本身失敗時安全降級為空清單，不影響
    主要分析流程。
    """
    if not subjects or not profile_items:
        return []
    try:
        try:
            from researcher_agent import run_profile_relevant_interaction_lookup
        except ImportError:
            from .researcher_agent import run_profile_relevant_interaction_lookup
        return run_profile_relevant_interaction_lookup(subjects, profile_items) or []
    except Exception:
        return []


def _build_personalized_profile_section(
    pipeline_result: dict,
    subjects: list[str],
    interaction_context_status: str | None,
    verified_ingredients: list[str],
    negated_user_items: list[str] | None = None,
) -> dict:
    """依使用者自願提供的個人化設定檔，補充本次分析的參考資訊。

    Precedence（見唯讀稽核 Task F）：本次訊息裡明確的否定（negated_user_items，
    由 interaction_checker.py::check_interactions() 判定）優先於 Profile 裡
    儲存的既有資料——Profile 只能補充「既有背景資訊」，不得覆蓋當次明確否定，
    也不得把本次只是假設／詢問的搭配變成已確認同時使用。
    """
    profile_context = pipeline_result.get("user_profile_context")
    empty_result = {
        "profile_confirmed_items": [],
        "profile_relevant_interactions": [],
        "profile_personalization_applied": False,
        "profile_confirmed_merge": [],
        "profile_alert_section": None,
    }
    if not isinstance(profile_context, dict) or not profile_context.get("profile_available"):
        return empty_result

    current_supplements = profile_context.get("current_supplements") or []
    medication_or_diet_notes = profile_context.get("medication_or_diet_notes") or []
    profile_confirmed_items = _dedupe(list(current_supplements) + list(medication_or_diet_notes))

    profile_relevant_interactions = _lookup_profile_relevant_interactions(subjects, profile_confirmed_items)

    # P0 修正（Task A／F）：本次訊息若已明確否定某個項目（例如「我沒有吃
    # 紅麴，只吃魚油」的「紅麴」），即使 Profile 裡確實記錄了這個項目，也不得
    # 用它組出「依您先前設定，您已表示目前同時使用…」這類提醒——那會直接與
    # 使用者剛剛講的話矛盾。這裡在查到 Profile 相關搭配之後，立刻排除掉這次
    # 明確否定的項目，讓後面不管是「已確認同時使用」提示還是
    # profile_confirmed_merge（計分用）都不會再看到它。
    negated_set = set(negated_user_items or [])
    if negated_set:
        profile_relevant_interactions = [
            item for item in profile_relevant_interactions if item.get("object") not in negated_set
        ]

    self_use_confirmed = _has_self_use_confirmation_signal(_extract_original_text(pipeline_result))
    profile_confirmed_merge: list[dict] = []
    if profile_relevant_interactions and (interaction_context_status == "confirmed_co_use" or self_use_confirmed):
        profile_confirmed_merge = profile_relevant_interactions

    last_reviewed = profile_context.get("profile_last_reviewed_at")
    source_note = (
        f"個人設定資料：由您自行提供（最後更新：{last_reviewed}）"
        if last_reviewed
        else "個人設定資料：由您自行提供"
    )

    items: list[str] = []
    if profile_confirmed_merge:
        for item in profile_confirmed_merge[:3]:
            items.append(
                f"依您先前設定，您已表示目前同時使用「{item.get('object', '')}」，此次也確認使用"
                f"「{item.get('subject', '')}」，嚴重程度：{_severity_label_local(item.get('severity'))}，"
                "建議先諮詢醫師或藥師。"
            )
    elif profile_relevant_interactions:
        for item in profile_relevant_interactions[:3]:
            items.append(
                f"依您先前提供的設定，您目前有使用「{item.get('object', '')}」。若您打算使用這款"
                f"「{item.get('subject', '')}」，此搭配可能需要進一步確認。"
            )

    allergy_matches = _match_allergy_alerts(profile_context.get("allergies") or [], verified_ingredients)
    for allergy, ingredient in allergy_matches[:3]:
        items.append(
            f"您先前填寫對「{allergy}」相關成分需特別留意，而此產品的已驗證成分包含「{ingredient}」，"
            "建議使用前諮詢專業人員。"
        )

    profile_alert_section = None
    if items:
        profile_alert_section = {"title": "依您的設定提醒", "items": items, "source_note": source_note}

    return {
        "profile_confirmed_items": profile_confirmed_items,
        "profile_relevant_interactions": profile_relevant_interactions,
        "profile_personalization_applied": bool(profile_relevant_interactions or allergy_matches),
        "profile_confirmed_merge": profile_confirmed_merge,
        "profile_alert_section": profile_alert_section,
    }


def _determine_risk_regulatory_scope(pipeline_result: dict) -> str:
    """Round B.2.9 Task F：這次分析的內容比較像「台灣一般食品／保健食品廣告」
    還是「海外法規分類產品（例如日本「指定医薬部外品」）」，只依既有的
    foreign_product_evidence（Round B.2.8，multimodal_merge._extract_foreign_regulatory_observation()
    的 OCR 觀察結果，純讀取，不重新掃描、不新增規則）判斷，不新增任何海外
    法規資料庫查詢能力，也不修改 foreign_product_evidence 本身的產生邏輯。

    回傳 "foreign_regulated_product"（包裝上觀察到已知海外法規分類用語）／
    "taiwan_food"（完全沒有這類觀察，預設視為台灣一般食品／保健食品情境，
    沿用既有分析邏輯）／"unknown"（無法判斷，目前保留給未來擴充，本輪一律
    只會回傳前兩者之一）。
    """
    foreign_evidence = (pipeline_result.get("multimodal_bundle_stage") or {}).get("foreign_product_evidence")
    if isinstance(foreign_evidence, dict) and foreign_evidence.get("classification"):
        return "foreign_regulated_product"
    return "taiwan_food"


def generate_demo_report(pipeline_result: dict) -> dict:
    """產生保健食品風險分析報告（拍照／語音／一般文字共用的預設分析流程）。

    依需求規格書第 5、8 點，這裡會完整取出 Controller Agent（語意萃取）
    產生的 7 個本體欄位（產品名稱／品牌／主要宣稱／其他宣稱／產品宣稱／
    內容量／使用方式），並在資料不足時明確告知使用者缺少哪些資訊，
    而不是直接輸出 Unknown。
    """
    # Professor Release A3 Task 2：改用共用的 _extract_semantic_source()（原本
    # 這裡是重複的行內邏輯，且沒有套用 URL 多來源列表 normalize，見該函式與
    # _normalize_combined_semantic_source() 的完整說明），不再自行重複判斷
    # combined_semantic_result 的形狀。純粹消除重複、套用同一份 merge
    # priority，不改變任何既有行為（text／image／speech，以及未啟用
    # embedded image 的 link，_normalize_combined_semantic_source() 會原樣
    # 傳回，行為與修改前完全相同）。
    semantic_source = _extract_semantic_source(pipeline_result)

    knowledge_stage = _extract_knowledge_stage(pipeline_result)
    # 核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。
    # interaction_warnings（用於風險計分、AI 摘要、重點、建議等既有欄位）只能
    # 來自已經過 interaction context 判定為 pair_query／confirmed_co_use 的
    # assessed_interactions；product_only／uncertain 情境下查到的候選交互作用
    # 只能放進 potential_interaction_hints，以假設性語氣顯示，不計分。
    interaction_warnings = _build_assessed_interaction_warnings(knowledge_stage)
    potential_interaction_hints = _build_potential_interaction_hints(knowledge_stage)
    interaction_context = _extract_interaction_context(knowledge_stage)
    interaction_section = _build_interaction_section(
        interaction_context["interaction_context_status"], potential_interaction_hints, interaction_warnings
    )
    knowledge_status = knowledge_stage.get("status", "disabled")
    knowledge_disclaimer = _build_knowledge_status_description(knowledge_status)

    # LINE 個人化安全設定檔 MVP：依使用者自願提供且已同意套用的設定檔內容，
    # 產生「依您的設定提醒」區塊。只有本次訊息本身就是 confirmed_co_use，或
    # 使用者本次明確確認正在使用本次查詢的產品時，才會把設定檔項目併入
    # 已確認交互作用計分；product_only／pair_query／uncertain 情境下只顯示
    # 假設語氣的個人化提醒，不影響 interaction_context_status 本身。
    _profile_query_subjects = (knowledge_stage.get("result") or {}).get("query", {}).get("subjects") or []
    _profile_product_stage = _extract_product_retrieval_stage(pipeline_result)
    _profile_product = _profile_product_stage.get("product") if _profile_product_stage.get("status") == "found" else None
    _profile_verified_ingredients = _dedupe_list(
        _profile_product.get("ingredients") if isinstance(_profile_product, dict) else []
    )
    profile_personalization = _build_personalized_profile_section(
        pipeline_result,
        _profile_query_subjects,
        interaction_context["interaction_context_status"],
        _profile_verified_ingredients,
        interaction_context["negated_user_items"],
    )
    if profile_personalization["profile_confirmed_merge"]:
        # 設定檔已確認項目與本次已確認使用的產品形成 confirmed interaction，
        # 併入 assessed／confirmed 清單與計分依據，但 interaction_context_status
        # 本身維持依本次訊息內容判定的原值，不被 profile 覆蓋。
        merged_raw = profile_personalization["profile_confirmed_merge"]
        interaction_warnings = interaction_warnings + _format_interaction_items(merged_raw)
        interaction_context["assessed_interactions"] = interaction_context["assessed_interactions"] + merged_raw
        interaction_context["confirmed_interactions"] = interaction_context["confirmed_interactions"] + merged_raw
        interaction_context["interaction_score_contribution"] = max(
            interaction_context["interaction_score_contribution"],
            max((_severity_rank(str(item.get("severity") or "unknown").lower()) for item in merged_raw), default=0),
        )

    label_info = _extract_label_information(semantic_source)
    entities = _extract_entities(semantic_source)
    claims = _collect_claims(semantic_source)
    # Final Release Stabilization Section 12：進入風險關鍵字比對／
    # claim_category／red_flag 計分之前，先過濾掉用法／警語／保存方式／
    # 投保客服／醫療安全提醒這類非行銷宣稱內容，避免包裝上的安全警語
    # 本身把產品誤判成 medium／high 廣告風險。
    claims = sanitize_package_claims_for_risk(claims, label_info)
    evidence_mentions = semantic_source.get("evidence_mentions") if isinstance(semantic_source, dict) else None
    if not isinstance(evidence_mentions, list):
        evidence_mentions = []

    _debug_log_risk_analysis_input(pipeline_result, claims, label_info)

    original_text = _extract_original_text(pipeline_result)
    all_flags = []
    claim_categories = []
    risk_signals = []
    risk_level = "unknown"
    matched_high_keywords = []
    matched_medium_keywords = []
    claim_texts = []
    claim_analysis_lines = []
    claimed_effect_texts = []

    for claim in claims:
        claim_category = claim.get("claim_category")
        if claim_category:
            claim_categories.append(str(claim_category))
        flags = _normalize_flags(claim.get("possible_red_flags"))
        all_flags.extend(flags)
        claim_text = _extract_claim_text(claim)
        claim_texts.append(claim_text)
        matched_high_keywords.extend(_text_contains_keyword(claim_text, HIGH_KEYWORDS))
        matched_medium_keywords.extend(_text_contains_keyword(claim_text, MEDIUM_KEYWORDS))

        claimed_effect = claim.get("claimed_effect") if isinstance(claim, dict) else None
        if claimed_effect:
            claimed_effect_texts.append(str(claimed_effect))

        category_label = CLAIM_CATEGORY_LABELS.get(str(claim_category), CLAIM_CATEGORY_LABELS["unknown"])
        certainty_label = CERTAINTY_LEVEL_LABELS.get(str(claim.get("certainty_level")), "肯定程度不明確")
        flag_labels = [RISK_FLAG_DESCRIPTIONS[f] for f in _normalize_flags(claim.get("possible_red_flags")) if f in RISK_FLAG_DESCRIPTIONS]
        analysis_line = f"「{_limit_text_local(claim_text, 60)}」－類型：{category_label}；肯定程度：{certainty_label}"
        if flag_labels:
            analysis_line += "；風險特徵：" + "；".join(flag_labels)
        claim_analysis_lines.append(analysis_line)

    if original_text:
        matched_high_keywords.extend(_text_contains_keyword(original_text, HIGH_KEYWORDS))
        matched_medium_keywords.extend(_text_contains_keyword(original_text, MEDIUM_KEYWORDS))

    matched_high_keywords = _dedupe(matched_high_keywords)
    matched_medium_keywords = [
        keyword for keyword in _dedupe(matched_medium_keywords) if keyword not in matched_high_keywords
    ]
    all_flags = _dedupe(all_flags)
    claim_categories = _dedupe(claim_categories)

    risk_regulatory_scope = _determine_risk_regulatory_scope(pipeline_result)

    # Round B.2.9 Task F：包裝上出現合法海外法規醫療用語（例如日本「指定
    # 医薬部外品」包裝常見的「消化不良」「便秘」「整腸」等字樣）時，這類
    # 字眼在其海外法規分類下是合法用語，不是台灣食品廣告誇大宣稱——不得
    # 只因為 GPT 語意萃取把它標成 medical_treatment_claim／disease_treatment
    # 就自動判定高風險。這裡只排除「純粹醫療效能措辭」這一種訊號來源，
    # 保留其他既有高風險訊號（誇大絕對化字眼、延壽宣稱等）完全不變——
    # 誇大宣稱本身的風險與是否為海外法規產品無關，不受這裡影響；也完全
    # 不影響 interaction_checker.py 的交互作用計分本身。
    is_medical_wording_only_signal = (
        "disease_treatment" in claim_categories or "medical_treatment_claim" in all_flags
    )
    has_other_high_signal = bool(set(all_flags) & (HIGH_RISK_FLAGS - {"medical_treatment_claim"})) or bool(
        matched_high_keywords
    )
    if risk_regulatory_scope == "foreign_regulated_product" and is_medical_wording_only_signal and not has_other_high_signal:
        has_high_signal = False
    else:
        has_high_signal = (
            "disease_treatment" in claim_categories
            or bool(set(all_flags) & HIGH_RISK_FLAGS)
            or bool(matched_high_keywords)
        )
    # RA-2 Section 6：跟高風險訊號的邏輯一致——「health_benefit／
    # disease_prevention」這兩個 claim_category，在海外法規分類產品（例如
    # 日本「指定医薬部外品」常見的「整腸」「便秘改善」）上是合法的既有法規
    # 分類用語，不是台灣一般食品的誇大健康宣稱，不能單獨讓 risk_level 被
    # 拉到 medium。MEDIUM_RISK_FLAGS（模糊科學話術、權威／名人背書、
    # 突破式話術）與 matched_medium_keywords（誇大行銷關鍵字）代表的是與
    # 法規分類無關的話術風險特徵，不受這裡影響。
    is_medical_category_only_signal = (
        risk_regulatory_scope == "foreign_regulated_product"
        and any(category in claim_categories for category in ["health_benefit", "disease_prevention"])
    )
    has_medium_signal = (
        bool(set(all_flags) & MEDIUM_RISK_FLAGS)
        or (
            not is_medical_category_only_signal
            and any(category in claim_categories for category in ["health_benefit", "disease_prevention"])
        )
        or bool(matched_medium_keywords)
    )

    if has_high_signal:
        risk_level = "high"
    elif has_medium_signal:
        risk_level = "medium"
    elif claims:
        risk_level = "low"

    knowledge_max_level = "unknown"
    if any(item["severity"] == "high" for item in interaction_warnings):
        knowledge_max_level = "high"
    elif any(item["severity"] == "medium" for item in interaction_warnings):
        knowledge_max_level = "medium"
    elif any(item["severity"] == "low" for item in interaction_warnings):
        knowledge_max_level = "low"

    final_risk_level = _max_risk_level(risk_level, knowledge_max_level)

    # P0 修正（Task D）：「宣稱」相關文案只有在真的有 claim／誇大訊號時才能
    # 使用；若這次的風險等級是被交互作用資料撐起（或至少同等），且完全沒有
    # claim 訊號，就必須改用中性的交互作用語意，不得誤用「宣稱分析」「誇大
    # 宣稱」等與使用者實際輸入（沒有提供任何廣告或功效宣稱）不符的措辭。
    # 既有 claim_analysis_query／Scam Warning（有真正 claim／詐騙訊號）不受影響。
    #
    # 這裡直接重用 has_high_signal／has_medium_signal（而不是自己另外看
    # claim_categories 是否非空）：語意萃取常常會把使用者自己的問句本身
    # （例如「如果以後想吃紅麴跟魚油呢？」）誤判成一筆 claim_category=
    # "general_promotion" 的宣稱，這種良性、無風險特徵的分類不代表使用者
    # 真的提供了廣告或功效宣稱內容，不能算進「有意義的 claim 訊號」，
    # 否則這裡永遠判不出 is_interaction_driven。
    has_meaningful_claim_signal = bool(has_high_signal or has_medium_signal)
    is_interaction_driven = bool(
        interaction_warnings
        and not has_meaningful_claim_signal
        and _severity_rank(knowledge_max_level) >= _severity_rank(risk_level)
    )

    if "disease_treatment" in claim_categories:
        risk_signals.append("內容中出現疑似「疾病治療」相關宣稱，一般食品不得宣稱醫療效能。")
    if any(category in claim_categories for category in ["health_benefit", "disease_prevention"]):
        risk_signals.append("內容包含保健功效／疾病預防宣稱，建議查證是否有可靠實證支持。")

    for flag in all_flags:
        description = RISK_FLAG_DESCRIPTIONS.get(flag)
        if description:
            risk_signals.append(description)

    if matched_high_keywords:
        risk_signals.append(f"偵測到高風險用詞：{'、'.join(matched_high_keywords[:3])}。")
    if matched_medium_keywords:
        risk_signals.append(f"偵測到中等風險用詞：{'、'.join(matched_medium_keywords[:3])}。")
    if interaction_warnings:
        risk_signals.append("知識庫比對到可能的交互作用資料，詳見下方交互作用警示。")
    elif knowledge_status == "not_found":
        risk_signals.append("知識庫未比對到已知的交互作用資料，但這不代表產品絕對安全。")
    elif knowledge_status in {"failed", "unavailable"}:
        risk_signals.append("知識庫查詢本次未能完成，交互作用風險資訊可能不完整。")

    risk_signals = _dedupe(risk_signals)
    if not risk_signals:
        risk_signals = ["本次擷取到的內容中，未偵測到明顯的宣稱風險特徵。"]

    deduped_claim_texts = _dedupe(claim_texts)
    main_claims = deduped_claim_texts[:3]
    other_claims = deduped_claim_texts[3:8]
    if not main_claims and _has_short_text_claim(original_text):
        main_claims = [original_text]
    if not main_claims:
        main_claims = ["本次輸入內容中未擷取到明確的健康或功效宣稱文字。"]
    if not other_claims:
        other_claims = ["除主要宣稱外，未偵測到其他宣稱內容。"]

    if not claim_analysis_lines:
        claim_analysis_lines = ["由於未擷取到明確的宣稱文字，本次無法針對宣稱內容進行分析。"]

    # 產品宣稱／佐證資料（evidence_mentions），對應規格書第 5 點的「產品宣稱」欄位。
    endorsement_claims = []
    for mention in evidence_mentions:
        if not isinstance(mention, dict):
            continue
        evidence_text = str(mention.get("evidence_text") or "").strip()
        if not evidence_text:
            continue
        evidence_type_label = EVIDENCE_TYPE_LABELS.get(str(mention.get("evidence_type")), "來源類型不明")
        issue_label = EVIDENCE_ISSUE_LABELS.get(str(mention.get("possible_issue")), "")
        line = f"「{_limit_text_local(evidence_text, 60)}」（{evidence_type_label}"
        if issue_label and issue_label != "無明顯疑慮":
            line += f"，{issue_label}"
        line += "）"
        endorsement_claims.append(line)
    endorsement_claims = _dedupe(endorsement_claims)[:5]
    if not endorsement_claims:
        endorsement_claims = ["本次輸入內容中未偵測到產品認證、機構背書或研究佐證等相關文字。"]

    # 產品標示資訊（產品名稱／品牌／內容量／使用方式），資料不足時要明確告知，而非顯示 Unknown。
    product_name = (label_info.get("product_name") or "").strip() if isinstance(label_info.get("product_name"), str) else None
    brand_name = (label_info.get("brand_name") or "").strip() if isinstance(label_info.get("brand_name"), str) else None
    net_content = (label_info.get("net_content") or "").strip() if isinstance(label_info.get("net_content"), str) else None
    usage = (label_info.get("usage") or "").strip() if isinstance(label_info.get("usage"), str) else None

    # 若 Retriever（Supabase → Neo4j）查到官方登記資料，優先採用查詢結果，
    # 而不是只用語意萃取（AI 由輸入內容猜測）的品牌／品名；官方核准的功效／成分
    # 也一併記下來，後面組「主要成分」「功效」時優先使用。
    retrieved_product_stage = _extract_product_retrieval_stage(pipeline_result)
    retrieved_product = (
        retrieved_product_stage.get("product")
        if retrieved_product_stage.get("status") == "found"
        else None
    )
    retrieved_product = retrieved_product if isinstance(retrieved_product, dict) else {}
    if retrieved_product.get("product_name"):
        product_name = str(retrieved_product["product_name"]).strip() or product_name
    if retrieved_product.get("brand_name"):
        brand_name = str(retrieved_product["brand_name"]).strip() or brand_name

    # Answer-First, Compact UX Patch Task H：URL identity preservation。
    # 根因：這裡先前只讀 label_information.product_name／brand_name，官方
    # 資料庫查無資料（retrieved_product_stage.status != "found"，例如網址
    # 擷取到的產品資料庫尚未收錄）時就完全沒有下一層 fallback；但語意萃取
    # 對「網頁上寫的產品名稱／品牌」有時會歸進 entities.products／
    # entities.brands，不會進 label_information（同一種類別非決定性，見
    # Reliability Patch P1-A 對 entities.ingredients／entities.products 的
    # 說明），導致官方資料庫查無資料時，網頁本來就有辨識到的品牌／產品名稱
    # 也一併被清空、變成完全沒有身分資訊可顯示。
    #
    # 這裡只在 label_information／官方查詢結果都沒有值時，才 fallback 使用
    # entities.products／entities.brands 第一個合理值，純粹是「把語意萃取
    # 已經辨識到的內容顯示出來」，不是宣稱這是官方查證結果——是否查到官方
    # 資料完全由 retrieved_product_stage.status（下面的 database_incomplete_note
    # ／_describe_product_retrieval()，本輪未修改其判斷邏輯）獨立決定，不會
    # 因為這裡多了一個顯示名稱就被誤判成「已查證」。品牌官網／網頁本身
    # 不會被當成官方來源，只是識別到的名稱字串。
    #
    # 品牌先 fallback（品牌字串本身不太會跟成分名稱混淆）；產品名稱只有在
    # 「品牌也確實存在」時才 fallback，用品牌＋產品名稱同時出現作為佐證——
    # 這是為了避免與既有規則衝突：純成分／搭配問句（例如「魚油和紅麴可以
    # 一起吃嗎？」）有時也會被語意萃取把裸成分名稱歸進 entities.products，
    # 但這種情況沒有品牌可以佐證，不得被誤判成「已辨識到產品」，否則會
    # 違反既有規則「純成分／交互作用問句沒有指定產品是正常的，不得要求
    # 補品牌與產品名稱」（見 no_product_message 的既有邏輯）。
    if not brand_name:
        entity_brands = [item for item in (entities.get("brands") or []) if isinstance(item, str) and item.strip()]
        if entity_brands:
            brand_name = entity_brands[0].strip()
    if not product_name and brand_name:
        entity_products = [item for item in (entities.get("products") or []) if isinstance(item, str) and item.strip()]
        if entity_products:
            product_name = entity_products[0].strip()

    retrieved_ingredients = _dedupe_list(retrieved_product.get("ingredients"))
    retrieved_category = str(retrieved_product.get("category") or "").strip() or None
    retrieved_license_no = str(retrieved_product.get("license_no") or "").strip() or None

    missing_field_labels = []
    if not product_name:
        missing_field_labels.append("產品名稱")
    if not brand_name:
        missing_field_labels.append("品牌")
    if not net_content:
        missing_field_labels.append("內容量／淨重")
    if not usage:
        missing_field_labels.append("使用方式")

    product_name_display = product_name or "本次未能辨識出明確的產品名稱"
    brand_name_display = brand_name or "本次未能辨識出明確的品牌名稱"
    net_content_display = net_content or "本次未能辨識出明確的內容量／淨重"
    usage_display = usage or "本次未能辨識出明確的使用方式說明"

    missing_fields_note = None
    if missing_field_labels:
        missing_fields_note = (
            f"本次分析中，以下欄位因輸入內容有限而無法辨識：{'、'.join(missing_field_labels)}。"
            "其餘分析結果如下，僅供參考；如需完整資訊，建議提供更清楚的照片或更完整的描述。"
        )

    # 判定原因（風險層級是根據哪些條件判斷出來的）
    reason_parts = []
    if "disease_treatment" in claim_categories:
        reason_parts.append("內容中出現疑似「疾病治療」宣稱")
    if matched_high_keywords:
        reason_parts.append(f"偵測到高風險用詞（{'、'.join(matched_high_keywords[:3])}）")
    if set(all_flags) & HIGH_RISK_FLAGS:
        reason_parts.append("宣稱內容包含醫療效能或絕對化用語等高風險特徵")
    if matched_medium_keywords:
        reason_parts.append(f"偵測到中等風險用詞（{'、'.join(matched_medium_keywords[:3])}）")
    if set(all_flags) & MEDIUM_RISK_FLAGS:
        reason_parts.append("宣稱內容包含未經證實或權威背書等中等風險特徵")
    if interaction_warnings:
        reason_parts.append("知識庫比對到可能的交互作用資料")

    if reason_parts:
        risk_reason = "；".join(reason_parts) + "。"
    elif not claims:
        risk_reason = "由於本次輸入資訊不足（未擷取到明確的宣稱內容），系統無法判定具體風險層級與成因，建議提供更完整的產品標示或宣稱內容以利分析。"
    else:
        risk_reason = "本次擷取到的宣稱內容未觸發已知的高風險或中風險特徵。"

    # 法規提醒
    regulation_notice = (
        "本結果僅為 AI 初步篩檢，不代表官方法規判定。依食品安全衛生管理法規定，"
        "一般食品不得宣稱具有醫療效能；如欲確認廣告或標示是否違規，"
        "請洽衛生福利部食品藥物管理署或所在地衛生局查證。"
    )
    if "disease_treatment" in claim_categories or final_risk_level == "high":
        regulation_notice = (
            "本次內容疑似涉及誇大或醫療效能相關宣稱，此類廣告可能違反食品安全衛生管理法相關規定。"
            + regulation_notice
        )

    # 建議事項
    suggestion_parts = [
        "本分析結果僅供參考，不能作為醫療建議。",
        "如有相關疾病、正在服藥或有特殊健康狀況，請務必諮詢醫師或藥師後再使用。",
    ]
    if interaction_warnings:
        suggestion_parts.append("這項搭配需要留意，建議先問過藥師，確認能不能和您目前服用的藥物或食品一起使用。")
    # P0 修正（Task D）：這句話是在提醒「不要只依廣告宣稱做決定」，只有在
    # 真的有 claim 訊號時才有意義；is_interaction_driven 為 True 時（沒有
    # 真正的宣稱內容，risk_level 純粹是交互作用資料撐起來的），不得出現
    # 「廣告宣稱」字眼。
    if final_risk_level in {"high", "medium"} and not is_interaction_driven:
        suggestion_parts.append("建議先查證產品的正式核可字號與相關證明文件，避免僅依廣告宣稱做出購買或使用決定。")
    suggestion = " ".join(suggestion_parts)

    # 資料來源說明
    input_type = _extract_input_type(pipeline_result)
    input_source_label = INPUT_TYPE_DEBUG_LABELS.get(input_type, "使用者輸入")
    knowledge_source_label = {
        "partial": "本地交互作用知識庫",
        "not_found": "本地交互作用知識庫（未比對到結果）",
        "failed": "本地交互作用知識庫（本次查詢未成功）",
        "unavailable": "本地交互作用知識庫（本次無法使用）",
        "disabled": "本次未啟用知識庫比對",
    }.get(knowledge_status, "本地交互作用知識庫")
    product_stage = retrieved_product_stage
    product_retrieval_note = _describe_product_retrieval(product_stage)
    if retrieved_license_no:
        product_retrieval_note += f" 官方登記字號：{retrieved_license_no}。"
    _debug_section(
        "retrieved_product",
        f"product_retrieval_stage：{product_stage}\n"
        f"實際採用的品牌／品名（優先使用查詢結果，查無資料才 fallback 語意萃取）：brand={brand_name!r}, product={product_name!r}",
    )
    source_note = (
        f"本報告依據使用者提供的「{input_source_label}」內容，經 AI 語意分析與 {knowledge_source_label} 比對後產生，"
        f"僅為輔助判讀之初步結果，非官方資料庫查證結果。{product_retrieval_note}"
    )

    # 主要成分／功效／適用族群／注意事項：長輩友善版面「詳細產品資訊」需要的欄位。
    # 官方登記資料庫查到的成分／核准功效優先於語意萃取猜測的內容。
    active_ingredients = retrieved_ingredients or _dedupe_list(
        label_info.get("active_or_key_ingredients")
    ) or _dedupe_list(entities.get("ingredients"))
    claimed_effects = (
        ([f"官方核准功效：{retrieved_category}"] if retrieved_category else [])
        + _dedupe(claimed_effect_texts)
    )[:5] or ["本次未能辨識出明確的功效宣稱。"]
    target_groups = _dedupe_list(entities.get("target_groups"))
    precautions = _dedupe_list(label_info.get("warnings")) + _dedupe_list(label_info.get("allergen_info"))
    precautions = _dedupe(precautions)[:4] or ["本次未標示明確的注意事項，如有特殊體質或病史請自行留意。"]

    # 是否找到明確商品：先只看「品牌或品名有沒有被辨識出來」（不算純成分片段），
    # 這才是使用者說的「有沒有辨識到商品」。辨識到商品之後，再另外判斷資料庫
    # 有沒有收錄這項商品的完整資料，這是兩件不同的事，訊息不能混在一起講：
    #   - 沒辨識到品牌／品名（或圖片模糊看不清楚）→「本次未提供特定產品資料」
    #   - 有辨識到品牌／品名，但資料庫查無這項商品 →「已辨識出產品名稱，但資料庫尚未收錄」
    #   - 有辨識到品牌／品名，資料庫也查到了 → 不需要額外提示，直接顯示查到的官方資料
    #
    # Product Verification Presentation Cleanup（Task E）：generate_demo_report()
    # 服務的是 general／claim_analysis_query（含純成分／搭配類問題，例如
    # 「如果以後想吃紅麴跟魚油呢？」），不是產品查證意圖——這類問題本來就不
    # 需要提供品牌／產品名稱，不得要求使用者「補充完整的品牌與產品名稱」或
    # 「提供更清楚的照片」，那是 product_query／registration_query（真的需要
    # product identity）才適用的文案，見 generate_product_query_report()／
    # generate_registration_report()，兩者本輪未變動。
    product_identified = bool(product_name) or bool(brand_name)
    no_product_message = None
    database_incomplete_note = None
    if not product_identified:
        no_product_message = "本次未提供特定產品資料，因此僅針對您詢問的成分或搭配資訊進行分析。"
        missing_fields_note = None  # 已經有更明確的 no_product_message，不需要重複列出缺了哪些產品欄位
    elif retrieved_product_stage.get("status") != "found":
        database_incomplete_note = "已辨識出產品名稱，但目前資料庫尚未收錄，已改查官方資料（詳見下方「資料來源」說明）。"

    # Professor Release A3 Task 5：product_identified=True 只代表「從輸入
    # 內容（語意萃取／webpage）辨識到產品身分」，不等於「official_verified」
    # （官方產品紀錄已核對）——兩者語意不同，容易被誤讀成同一件事。這裡不
    # 更動 product_identified 既有欄位語意（避免大量改動既有呼叫端／測試），
    # 額外補一個 identity_source 供需要區分兩者的呼叫端（例如 URL Analysis
    # Context）使用："official_verified"（資料庫實際查到）／
    # "webpage_semantic"（只有語意萃取辨識到，尚未經官方資料驗證）／None
    # （完全沒有辨識到）。
    if not product_identified:
        identity_source = None
    elif retrieved_product_stage.get("status") == "found":
        identity_source = "official_verified"
    else:
        identity_source = "webpage_semantic"

    greeting = GREETING_BY_INPUT_TYPE.get(input_type, GREETING_BY_INPUT_TYPE["default"])
    conclusion_emoji, conclusion_text = _build_conclusion(final_risk_level, is_interaction_driven)
    has_exaggeration = _has_exaggeration_signal(claim_categories, matched_high_keywords, all_flags)
    ai_summary = _build_ai_summary(
        risk_level=final_risk_level,
        product_name=product_name,
        active_ingredients=active_ingredients,
        target_groups=target_groups,
        precautions=precautions,
        interaction_warnings=interaction_warnings,
        has_exaggeration=has_exaggeration,
        is_interaction_driven=is_interaction_driven,
    )
    key_points = _build_key_points(
        risk_level=final_risk_level,
        precautions=precautions,
        target_groups=target_groups,
        interaction_warnings=interaction_warnings,
        has_exaggeration=has_exaggeration,
    )
    recommendations = _build_app_recommendations(
        risk_level=final_risk_level,
        interaction_warnings=interaction_warnings,
        has_exaggeration=has_exaggeration,
    )

    # P0 修正：「沒有成立風險 ≠ 可以安心食用」（見上方
    # INTERACTION_CONTEXT_NO_ASSESSMENT_* 常數說明）。只在 final_risk_level
    # 剛好是 "low"、且本次是 product_only／uncertain／informational 情境、
    # 且完全沒有 assessed interaction（含 Profile 併入的部分，interaction_warnings
    # 在這裡已經是合併後的最終值）時才覆蓋；pair_query／confirmed_co_use
    # 有 assessed interaction 的情況、high／medium 風險、以及有實際 claim
    # 訊號支撐的一般誇大宣稱情境，皆不受影響。
    no_assessment_context = _has_no_interaction_assessment_context(interaction_context, interaction_warnings)
    if final_risk_level == "low" and no_assessment_context:
        conclusion_emoji = INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_EMOJI
        conclusion_text = INTERACTION_CONTEXT_NO_ASSESSMENT_CONCLUSION_TEXT
        ai_summary = INTERACTION_CONTEXT_NO_ASSESSMENT_SUMMARY
        if key_points:
            key_points = [INTERACTION_CONTEXT_NO_ASSESSMENT_KEY_POINT, *key_points[1:]]

    # Task 9：URL 專屬結論措辭覆蓋（見 URL_CLAIM_CONCLUSION_BY_RISK_LEVEL
    # 說明），只影響 conclusion_emoji／conclusion_text 這兩個顯示欄位，不影響
    # final_risk_level 本身或其他既有欄位的計算方式。
    if input_type == "link" and not is_interaction_driven:
        conclusion_emoji, conclusion_text = URL_CLAIM_CONCLUSION_BY_RISK_LEVEL.get(
            final_risk_level, URL_CLAIM_CONCLUSION_BY_RISK_LEVEL["unknown"]
        )

    _debug_section(
        "final_summary_input",
        (
            f"product_identified={product_identified}\n"
            f"risk_level={final_risk_level}\n"
            f"product_name={product_name!r}, brand_name={brand_name!r}\n"
            f"active_ingredients={active_ingredients}\n"
            f"claim_categories={claim_categories}\n"
            f"interaction_warnings 筆數={len(interaction_warnings)}\n"
            f"has_exaggeration={has_exaggeration}"
        ),
    )

    # 詐騙／可疑廣告警示（P0 修正）：primary intent 是「這是不是詐騙」時，
    # 產品名稱只能當成 verification target（查證證據之一），不可以因為
    # 資料庫查無資料就宣稱「已確認為詐騙」，也不可以因為辨識到產品名稱就
    # 改用產品查詢卡。這裡的欄位是額外附加的，不影響既有欄位（title／
    # risk_level／claim_analysis 等既有行為維持不變）。
    scam_scan_text = _extract_scam_scan_text(pipeline_result)
    is_scam_signal = _is_scam_signal(scam_scan_text)
    scam_suspicious_claims, scam_sales_tactics = _detect_scam_signals(scam_scan_text)
    if not product_name:
        scam_verification_message = "本次內容未辨識出明確的產品名稱，暫無法進行產品資料查證。"
    elif retrieved_product_stage.get("status") == "found":
        scam_verification_message = f"已在系統串接的產品／官方資料中找到與『{product_name}』相符的紀錄，可作為查證依據之一。"
    elif retrieved_product_stage.get("status") == "confirmation_required":
        scam_verification_message = f"系統找到與『{product_name}』相近的候選產品，但尚未確認為完全相符的紀錄。查無完全相符資料不代表已確認為詐騙。"
    else:
        scam_verification_message = (
            f"目前在系統串接的產品／官方資料中，尚未找到與『{product_name}』相符的完整紀錄。"
            "查無資料不代表已確認為詐騙。"
        )
    _scam_attempted_sources = retrieved_product_stage.get("attempted_sources") or ["Supabase", "Neo4j", "TFDA"]
    scam_verification_result = {
        "product_name": product_name,
        "verification_status": retrieved_product_stage.get("status", "not_run"),
        # 優先使用 product_retrieval_stage 實際回報的每個來源查詢狀態（例如
        # "supabase(connected_no_match)"），查無此欄位才 fallback 成固定清單，
        # 避免自行捏造查證來源與真正執行過的查詢不一致。
        "attempted_sources": _scam_attempted_sources,
        "source_details": _format_verification_sources(_scam_attempted_sources),
        "message": scam_verification_message,
    }
    scam_risk_badge = SCAM_RISK_BADGES.get(final_risk_level, SCAM_RISK_BADGES["unknown"])

    report = {
        "title": "保健食品風險分析報告",
        "input_type": input_type,
        "greeting": greeting,
        "conclusion_emoji": conclusion_emoji,
        "conclusion_text": conclusion_text,
        "ai_summary": ai_summary,
        "key_points": key_points,
        "recommendations": recommendations,
        "product_identified": product_identified,
        "identity_source": identity_source,
        "no_product_message": no_product_message,
        "database_incomplete_note": database_incomplete_note,
        "product_name": product_name_display,
        "brand_name": brand_name_display,
        "net_content": net_content_display,
        "usage": usage_display,
        "active_ingredients": active_ingredients or ["本次未能辨識出明確的主要成分。"],
        "claimed_effects": claimed_effects,
        "target_groups": target_groups or ["本次未標示明確的適用族群。"],
        "precautions": precautions,
        "missing_fields_note": missing_fields_note,
        "main_claims": main_claims,
        "other_claims": other_claims,
        "claim_analysis": claim_analysis_lines[:5],
        "endorsement_claims": endorsement_claims,
        "risk_signals": risk_signals[:6],
        # P0 修正（Task D）：risk_level 是否由交互作用資料驅動（沒有真正的
        # claim／誇大訊號）。templates.py 用這個欄位判斷要不要顯示「宣稱分析」
        # 區塊，避免使用者根本沒提供宣稱內容，畫面卻出現宣稱相關文案。
        "is_interaction_driven": is_interaction_driven,
        "risk_level": final_risk_level,
        # Round B.2.9 Task F：taiwan_food／foreign_regulated_product／unknown，
        # 見 _determine_risk_regulatory_scope()；純粹附加資訊，不影響既有欄位。
        "risk_regulatory_scope": risk_regulatory_scope,
        "risk_reason": risk_reason,
        "regulation_notice": regulation_notice,
        "suggestion": suggestion,
        "source_note": source_note,
        "summary": _build_risk_summary(final_risk_level),
        "interaction_warnings": interaction_warnings,
        "knowledge_status": knowledge_status,
        "knowledge_disclaimer": knowledge_disclaimer,
        # interaction context（規格書第十三點）：圖片／語音／文字共用同一套判定，
        # 可追蹤「查得到的潛在交互作用」與「真正計入風險分數的交互作用」分別是誰。
        "interaction_context_status": interaction_context["interaction_context_status"],
        "interaction_risk_scope": interaction_context["interaction_risk_scope"],
        "observed_products": [product_name] if product_name else [],
        "user_mentioned_items": interaction_context["user_mentioned_items"],
        "confirmed_user_items": interaction_context["confirmed_user_items"],
        "negated_user_items": interaction_context["negated_user_items"],
        "requested_pair_items": interaction_context["requested_pair_items"],
        "potential_interactions": interaction_context["potential_interactions"],
        "assessed_interactions": interaction_context["assessed_interactions"],
        "confirmed_interactions": interaction_context["confirmed_interactions"],
        "interaction_score_contribution": interaction_context["interaction_score_contribution"],
        "potential_interaction_hints": potential_interaction_hints,
        "interaction_section": interaction_section,
        "profile_confirmed_items": profile_personalization["profile_confirmed_items"],
        "profile_relevant_interactions": profile_personalization["profile_relevant_interactions"],
        "profile_personalization_applied": profile_personalization["profile_personalization_applied"],
        "profile_alert_section": profile_personalization["profile_alert_section"],
        # 詐騙／可疑廣告警示附加欄位（見上方說明）。
        "is_scam_signal": is_scam_signal,
        "scam_suspicious_claims": scam_suspicious_claims,
        "scam_sales_tactics": scam_sales_tactics,
        "scam_verification_result": scam_verification_result,
        "scam_risk_badge": scam_risk_badge,
        "scam_advice": SCAM_ADVICE_ITEMS,
    }

    _debug_log_risk_analysis_output(report)
    return report


# ---------------------------------------------------------------------------
# safety_query（「這樣能吃嗎／安全嗎」類提問）專用包裝
#
# 修正「資料不足時錯誤判定安全」的問題：generate_demo_report() 只要語意萃取
# 抽到任何一句宣稱（即使只是使用者自己問句被萃取出來的普通陳述，沒有任何
# 紅旗或高/中風險關鍵字），就會把 risk_level 定為 "low"，導致 conclusion_text
# 顯示「建議可以安心食用」。但使用者輸入的產品名稱／成分本身不能被當作
# 已驗證的安全依據——只有 Supabase／Neo4j／TFDA 實際查到產品資料，或知識庫
# 比對到交互作用等 retrieval evidence，才可以支持「安心食用」這類肯定結論。
#
# 這裡刻意不修改 generate_demo_report() 本身，只在它回傳的結果之上包一層，
# 只影響 safety_query 這個意圖；claim_analysis_query／general 仍直接呼叫
# generate_demo_report()，行為完全不變。
# ---------------------------------------------------------------------------

SAFETY_QUERY_INSUFFICIENT_EVIDENCE_MESSAGE = (
    "目前缺乏足夠的產品成分、健康狀況與用藥資訊，無法直接判定是否適合食用，請向醫師或藥師確認。"
)

# product_retrieval_stage.status == "found" 只能證明資料庫裡有這項產品，不能
# 證明適合「個人」食用（健康狀況、用藥情形、實際攝取量都不是資料庫查得到的），
# 沒有明確風險或交互作用證據時，一律改用這句話，不可以輸出「安心食用」等結論。
SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE = (
    "已找到相符的產品資料，但是否適合個人食用仍需考量健康狀況、用藥及攝取量，請向醫師或藥師確認。"
)


def _apply_safety_query_conclusion(report: dict, emoji: str, message: str) -> dict:
    report["conclusion_emoji"] = emoji
    report["conclusion_text"] = message
    report["ai_summary"] = message
    report["summary"] = message
    if report.get("key_points"):
        report["key_points"] = [f"是否建議食用：{message}", *report["key_points"][1:]]
    return report


# ---------------------------------------------------------------------------
# RA-3 Section 5：claim_analysis_query 專屬包裝——「這個真的有效嗎？」不得
# 再用完整 generate_demo_report()／build_risk_report_flex() 的通用風險
# 報告卡當 Primary（那張卡回答的是「這次內容整體風險層級」，不是使用者
# 真正問的「這幾個宣稱能不能信」）。這裡在 generate_demo_report() 之上
# 另外抽出最多 3 個主要宣稱，依現有 evidence 決定判斷結果，不修改
# generate_demo_report() 本身、不新增風險計分邏輯。
# ---------------------------------------------------------------------------

CLAIM_VERDICT_OFFICIAL_EVIDENCE = "有官方產品核准證據"
CLAIM_VERDICT_SOURCED_BUT_INSUFFICIENT = "有來源佐證，但不足以驗證效果"
CLAIM_VERDICT_PACKAGE_OR_AD_ONLY = "僅在包裝／廣告看到，尚無法驗證"
CLAIM_VERDICT_UNDETERMINED = "無法判定"

CLAIM_ANALYSIS_NO_CLAIMS_MESSAGE = "目前沒有辨識到明確的功效宣稱內容，無法針對宣稱進行分析。"
CLAIM_ANALYSIS_DEFAULT_CONCLUSION = "目前不能只靠這些宣稱內容確認效果是否屬實。"


def _classify_claim_verdict(claim: dict, product_found_with_official_claim: bool, has_specific_evidence: bool) -> str:
    """依現有 evidence 決定判斷結果，不得固定寫「未驗證」。"""
    if product_found_with_official_claim:
        return CLAIM_VERDICT_OFFICIAL_EVIDENCE
    if has_specific_evidence:
        return CLAIM_VERDICT_SOURCED_BUT_INSUFFICIENT
    claim_text = str((claim or {}).get("claim_text") or "").strip()
    if not claim_text:
        return CLAIM_VERDICT_UNDETERMINED
    return CLAIM_VERDICT_PACKAGE_OR_AD_ONLY


def generate_claim_analysis_report(pipeline_result: dict) -> dict:
    """claim_analysis_query（「這個真的有效嗎？」類提問）專屬包裝，只在
    generate_demo_report() 回傳結果之上包一層，不修改 generate_demo_report()
    本身，只影響 claim_analysis_query 這個意圖。

    5.3 含量 != 效果、5.4 背書 != 效果：這裡不新增額外的含量／背書偵測，
    沿用既有 claim_category／possible_red_flags（vague_scientific_claim／
    celebrity_or_expert_authority_claim 等既有分類），只是不把它們的判斷
    結果講成「效果已證實」，見 _classify_claim_verdict() 的保守用詞。
    """
    report = generate_demo_report(pipeline_result)

    semantic_source = _extract_semantic_source(pipeline_result)
    label_info = _extract_label_information(semantic_source)
    claims = _collect_claims(semantic_source)
    claims = sanitize_package_claims_for_risk(claims, label_info)

    evidence_mentions = semantic_source.get("evidence_mentions") if isinstance(semantic_source, dict) else None
    if not isinstance(evidence_mentions, list):
        evidence_mentions = []
    has_specific_evidence = any(
        isinstance(mention, dict) and mention.get("is_specific") for mention in evidence_mentions
    )

    product_stage = _extract_product_retrieval_stage(pipeline_result)
    product = product_stage.get("product") if isinstance(product_stage.get("product"), dict) else {}
    # 5.5 官方 Product Record：官方有產品紀錄不等於廣告每一項宣稱都成立，
    # 官方查不到也不等於宣稱一定是假——這裡只在「真的查到官方核准功效
    # 分類」時，才把這個當成單一項可信證據來源，不是「官方查到產品」就
    # 全部宣稱都算數。
    product_found_with_official_claim = product_stage.get("status") == "found" and bool(
        product.get("approved_health_claim") or product.get("category")
    )

    claim_views = []
    for claim in claims[:3]:
        claim_text = _extract_claim_text(claim)
        if not claim_text:
            continue
        verdict = _classify_claim_verdict(claim, product_found_with_official_claim, has_specific_evidence)
        claim_views.append({"claim_text": claim_text, "verdict": verdict})

    report["claim_views"] = claim_views
    report["claim_overflow_count"] = max(0, len(claims) - len(claim_views))
    report["conclusion_text"] = (
        CLAIM_ANALYSIS_DEFAULT_CONCLUSION if claim_views else CLAIM_ANALYSIS_NO_CLAIMS_MESSAGE
    )
    report["conclusion_emoji"] = "⚪"
    return report


def generate_safety_query_report(pipeline_result: dict) -> dict:
    """safety_query（「這樣能吃嗎／安全嗎」類提問）專用包裝，只在
    generate_demo_report() 回傳結果之上包一層，不修改 generate_demo_report()
    本身，只影響 safety_query 這個意圖。

    規則：
    - 有明確風險證據（risk_level high／medium）時，維持原本的警示結論。
    - 有交互作用證據時（即使嚴重程度只是 low），也要維持示警語氣，不可以讓
      「低風險→安心食用」的措辭外露。
    - 兩者都沒有時，product found 只能證明資料庫裡有這項產品，不能證明適合
      個人食用；product not found 則代表連產品資料都沒有，兩種情況都一律
      禁止輸出「安心食用」「放心食用」「確認安全」「沒有風險」等肯定結論。
    """
    report = generate_demo_report(pipeline_result)

    if report.get("risk_level") in {"high", "medium"}:
        report["safety_reasons"] = build_safety_query_reasons(report, pipeline_result)
        return report

    interaction_warnings = report.get("interaction_warnings") or []
    if interaction_warnings:
        top = interaction_warnings[0]
        subject = top.get("subject", "") or (report.get("product_name") or "")
        message = (
            f"「{subject}」和「{top.get('object', '')}」一起使用需要留意，"
            "建議先問過醫師或藥師，確認能不能和您目前服用的藥物或食品一起使用。"
        )
        report = _apply_safety_query_conclusion(report, "🟡", message)
        report["safety_reasons"] = build_safety_query_reasons(report, pipeline_result)
        return report

    product_stage = _extract_product_retrieval_stage(pipeline_result)
    if product_stage.get("status") == "found":
        message = SAFETY_QUERY_PRODUCT_FOUND_NO_RISK_EVIDENCE_MESSAGE
    else:
        message = SAFETY_QUERY_INSUFFICIENT_EVIDENCE_MESSAGE

    report = _apply_safety_query_conclusion(report, "⚪", message)
    report["safety_reasons"] = build_safety_query_reasons(report, pipeline_result)
    return report


# RA-3 Section 4：Safety Primary Contract——「這個安全嗎？」不得再用完整
# generate_demo_report()／build_risk_report_flex() 的通用風險報告卡當
# Primary（那張卡會塞完整法規段落／來源段落／成分列表／宣稱列表，答非所
# 問）。這裡只從既有 report 欄位（不重新計算任何風險分數）依優先順序抽出
# 最多 3 點「為什麼」，供 templates.py::build_safety_query_flex() 使用。
def build_safety_query_reasons(report: dict, pipeline_result: dict | None = None) -> list[str]:
    """依優先順序：1) 已知 interaction／medication concern 2) package
    warnings 3) expiry warning 4) important ingredient evidence
    5) regulatory/evidence limitation 6) claim-screening concern。
    最多回傳 3 點，不因為資料多就全塞。
    """
    reasons: list[str] = []

    interaction_warnings = report.get("interaction_warnings") or []
    if interaction_warnings:
        top = interaction_warnings[0]
        reasons.append(
            f"「{top.get('subject', '')}」與「{top.get('object', '')}」的搭配需要留意"
            + (f"（{top.get('symptoms')}）" if top.get("symptoms") else "")
        )

    precautions = report.get("precautions") or []
    real_precautions = [p for p in precautions if "本次未標示" not in p]
    if real_precautions and len(reasons) < 3:
        reasons.append(f"包裝標示注意事項：{real_precautions[0]}")

    expiry_evidence = None
    if isinstance(pipeline_result, dict):
        expiry_evidence = (pipeline_result.get("multimodal_bundle_stage") or {}).get("expiry_evidence")
    if isinstance(expiry_evidence, dict) and expiry_evidence.get("is_expired") and len(reasons) < 3:
        expiry_display = expiry_evidence.get("expiry_date_normalized") or expiry_evidence.get("expiry_date_raw")
        reasons.append(f"包裝標示的有效期限為 {expiry_display}，已經過期")

    active_ingredients = report.get("active_ingredients") or []
    real_ingredients = [i for i in active_ingredients if "本次未能辨識" not in i]
    if real_ingredients and not interaction_warnings and len(reasons) < 3:
        reasons.append(f"偵測到主要成分：{'、'.join(real_ingredients[:3])}，是否適合仍需依個人狀況判斷")

    if report.get("risk_regulatory_scope") == "foreign_regulated_product" and len(reasons) < 3:
        reasons.append("包裝屬於海外法規分類產品，台灣官方查證結果可能有限")
    elif not report.get("product_identified") and len(reasons) < 3:
        reasons.append("目前沒有足夠的產品身分資訊可供查證")

    if report.get("risk_level") in {"high", "medium"} and not report.get("is_interaction_driven") and len(reasons) < 3:
        reasons.append("宣稱內容包含需要查證的字眼，尚無法確認效果是否屬實")

    return reasons[:3]


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect C：general 意圖的 Primary 呈現不得再用
# build_risk_report_flex()（完整風險報告：法規段落／來源段落／成分列表／
# 宣稱列表／AI 摘要／本次重點全部塞在同一張卡）當 Primary——這張卡是
# REPORT_BUILDERS 裡唯一還指向 build_risk_report_flex() 的意圖，只換
# 呈現層，不修改、不刪除 generate_demo_report() 既有的風險計分／證據判斷
# 邏輯本身（safety／evidence logic 完全保留）。
# ---------------------------------------------------------------------------


def generate_general_query_report(pipeline_result: dict) -> dict:
    """general 意圖專屬包裝，只在 generate_demo_report() 回傳結果之上包一層，
    抽出最多 3 點理由供 templates.build_general_query_flex() 的 compact 卡
    使用；conclusion_text／conclusion_emoji／risk_level 等既有欄位完全沿用
    generate_demo_report() 的計算結果，不重新計分。
    """
    report = generate_demo_report(pipeline_result)
    report["general_reasons"] = build_safety_query_reasons(report, pipeline_result)
    return report


def _limit_text_local(value: str, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# 分析流程失敗（OCR/語音辨識/擷取失敗）的友善訊息判斷
# 對應需求規格書第 6 點：OCR 失敗不可直接輸出 Unknown，要給明確的引導訊息。
# ---------------------------------------------------------------------------

NEEDS_RETAKE_MARKER = "__NEEDS_RETAKE__"

# 與 research_pipeline/src/link_bridge.py 的 LINK_FAILURE_CATEGORY_MARKER
# 保持同一個字串（該檔案不對外曝露常數給 line_demo_app import，兩專案之間
# 本來就不互相 import，是既有慣例，見 NEEDS_RETAKE_MARKER 同樣的作法）。
LINK_FAILURE_CATEGORY_MARKER = "__LINK_FAILURE_CATEGORY__"

# fetch_failed：HTTP 層本身失敗（timeout／連線失敗／403／429／5xx／不支援的
# content type），代表這個網頁目前真的讀不到。
# content_extraction_empty：HTTP 已經成功拿到 HTML，只是所有正文萃取層
# （JSON-LD／trafilatura／DOM／metadata fallback）都沒有取得足夠內容——
# 這跟「網頁無法開啟」是完全不同的情境，不得使用同一句文案。
LINK_FAILURE_MESSAGES = {
    "fetch_failed": "目前無法讀取這個網頁，可能是網站暫時無法連線或限制存取。",
    "content_extraction_empty": (
        "已成功讀取網頁，但暫時無法擷取足夠的商品內容。\n"
        "您也可以提供產品名稱或包裝照片協助查詢。"
    ),
}

NEEDS_RETAKE_REASON_LABELS = {
    "glare": "照片有反光，導致部分文字無法辨識",
    "blurry": "照片模糊，導致文字無法辨識",
    "too_dark": "照片太暗，導致文字無法辨識",
    "cropped": "照片內容被截斷，沒有拍到完整包裝",
    "unknown": "圖片清晰度不足，無法辨識內容",
}


def _build_link_failure_notice(message: str) -> str:
    """依 link_bridge.py 編碼進錯誤訊息的 failure_category（fetch_failed／
    content_extraction_empty），組出不會互相混用的中文引導訊息；查無可辨識
    的分類時，維持原本較保守的通用文案（不確定失敗原因時不誤導使用者）。
    """
    if LINK_FAILURE_CATEGORY_MARKER in message:
        _, _, remainder = message.partition(LINK_FAILURE_CATEGORY_MARKER + ":")
        failure_category, _, _original_message = remainder.partition(":")
        failure_category = failure_category.strip()
        if failure_category in LINK_FAILURE_MESSAGES:
            return LINK_FAILURE_MESSAGES[failure_category]

    return (
        "很抱歉，目前無法擷取這個網址的內容，可能是網頁無法開啟或內容不支援解析。\n"
        "請確認網址正確且可正常開啟，或改用文字描述後再傳送一次。"
    )


def is_pipeline_failed(pipeline_result: dict) -> bool:
    """判斷這次分析流程是否已經在某個步驟失敗（而不是正常但沒有宣稱內容）。"""
    return isinstance(pipeline_result, dict) and pipeline_result.get("status") == "failed"


def build_failure_notice(pipeline_result: dict) -> str:
    """依失敗原因組出給使用者的中文引導訊息，取代直接顯示 Unknown 或英文錯誤訊息。"""
    error = pipeline_result.get("error") if isinstance(pipeline_result, dict) else None
    message = str((error or {}).get("message") or "")

    if NEEDS_RETAKE_MARKER in message:
        _, _, remainder = message.partition(NEEDS_RETAKE_MARKER + ":")
        quality_issue, _, quality_note = remainder.partition(":")
        reason_label = NEEDS_RETAKE_REASON_LABELS.get(quality_issue.strip(), NEEDS_RETAKE_REASON_LABELS["unknown"])
        note_line = f"\n系統回饋：{quality_note.strip()}" if quality_note.strip() else ""
        return (
            "很抱歉，目前尚未能成功辨識這張照片的內容。\n"
            f"可能原因：{reason_label}。{note_line}\n\n"
            "請確認：\n"
            "📷 拍攝正面完整\n"
            "📷 光線充足\n"
            "📷 文字清楚\n"
            "📷 不要反光\n"
            "📷 距離不要太遠\n\n"
            "完成後重新上傳即可。"
        )

    stage = (pipeline_result.get("error") or {}).get("stage") if isinstance(pipeline_result, dict) else None
    if stage == "speech_tool":
        return (
            "很抱歉，目前尚未能成功辨識這段語音的內容，可能是錄音不清楚或內容過短。\n\n"
            "請重新錄製：\n"
            "🎤 環境安靜、減少背景雜音\n"
            "🎤 靠近麥克風清楚說話\n"
            "🎤 內容盡量完整描述產品或問題\n\n"
            "完成後重新傳送即可。"
        )
    if stage == "link_tool":
        return _build_link_failure_notice(message)
    if stage == "text_tool":
        return "很抱歉，目前無法分析這段文字內容，請確認內容不是空白後再重新傳送一次。"

    return (
        "分析時發生問題，請稍後再試。若是圖片或語音，請確認內容清楚後重新傳送。"
    )

# ---------------------------------------------------------------------------
# 共用：從 pipeline_result 取出 entities 與 label_information
# ---------------------------------------------------------------------------

def _label_info_of_combined_entry(entry: Any) -> dict:
    if not isinstance(entry, dict):
        return {}
    info = entry.get("label_information") if "label_information" in entry else entry
    return info if isinstance(info, dict) else {}


# Professor Release A3 Task 1-4：URL pipeline 在 include_link_images=True
# 時，combined_semantic_result 是 semantic_result_merger.py::
# merge_link_text_and_image_semantics() 產生的「多來源列表」形狀——
# combined_label_information 是 [{source, label_information}, ...] 列表
# （index 0 永遠是網頁本文 link_text，其餘依序是各張 embedded image），
# entities 欄位叫 combined_entities（已經是全部來源 union 過的結果），
# claims／evidence_mentions 也各自多包一層 {source, claim}/{source,
# evidence}。這個形狀跟一般扁平的 {label_information, entities, claims,
# evidence_mentions} 完全不同。
#
# 根因：_extract_label_information()／_extract_entities() 只認得扁平形狀，
# 對多來源列表形狀會直接讀到 None（因為壓根沒有 "label_information"／
# "entities" 這兩個 key），導致「Product Retrieval 已經用
# product_retrieval_bridge.py 自己另一份 _label_information_from_source()
# 正確查到大研生醫／視易適葉黃素，但 Risk Analysis／Reporter／Analysis
# Context 卻認為 product_identified=False」——這就是本輪唯一 P1。
#
# 這裡把多來源列表「壓平」成單一扁平 dict，供 _extract_label_information()／
# _extract_entities() 沿用（不改動這兩個既有函式本身），merge priority：
#   - 單值欄位（product_name／brand_name／usage／net_content／
#     manufacturer）：main webpage（index 0）優先，webpage 沒有才用第一個
#     「該欄位有值」的 embedded image 補充；一旦 webpage 已有值，後面任何
#     來源（含 embedded image 的 None）都不得覆蓋掉——不是 last-write-wins。
#   - 列表欄位（ingredients／active_or_key_ingredients／warnings／
#     allergen_info）：全部來源 union 後 normalize + dedupe，成分／警語
#     本來就適合合併，不是互斥的單一身分欄位。
#   - entities：combined_entities 已經是 merge 函式自己 union+dedupe 過的
#     最終結果，直接原樣使用，不重複處理。
#   - claims／evidence_mentions：從 combined_claims／combined_evidence_mentions
#     解包出原始內容（拿掉 {source, claim}/{source, evidence} 包裝層），
#     保留全部來源，不篩選、不按 source 過濾。
_COMBINED_LABEL_SINGLE_VALUE_FIELDS = ["product_name", "brand_name", "usage", "net_content", "manufacturer"]
_COMBINED_LABEL_LIST_FIELDS = ["ingredients", "active_or_key_ingredients", "warnings", "allergen_info"]


def _normalize_name_for_match(name: Any) -> str:
    """Professor Release A3.1：粗略正規化產品／品牌名稱以供比對是否為同一個
    目標，只處理大小寫、首尾空白、半形／全形空白，不做語意層面的同義詞
    判斷（例如不判斷「魚油」跟「Fish Oil」是同一件事）。
    """
    if not isinstance(name, str):
        return ""
    return name.strip().casefold().replace(" ", "").replace("　", "")


def _entry_source_list(entry: Any, key: str) -> list[str]:
    """讀取單一 combined_label_information 條目自己的 products／brands（見
    semantic_result_merger.py 新增的純附加欄位，不是全部來源 union 過的
    combined_entities），供 source-aware eligibility 判斷使用。
    """
    if not isinstance(entry, dict):
        return []
    values = entry.get(key)
    return [v.strip() for v in values if isinstance(v, str) and v.strip()] if isinstance(values, list) else []


def _is_embedded_image_eligible_for_target_ingredients(
    entry: dict,
    target_product_norm: str,
    target_brand_norm: str,
    primary_ingredients_norm: set[str],
) -> bool:
    """Professor Release A3.1 Task 4/5/6：embedded image 是不是可以補
    target-product 的成分證據。

    Embedded image 不是自動等於 target product 的標示——網頁上可能同時有
    品牌 Banner、其他產品推薦輪播、得獎／代言圖等。只有符合下列任一條件
    才視為 target-product 的補充證據，其餘一律不合併：保守原則是「寧可漏
    掉一張真的相關的圖，也不能把其他產品的成分錯誤地併入 target 的成分
    風險分析」。

    CASE A：這張圖自己的 product_name 正規化後與 target 一致。
    CASE B：這張圖的 products 只命中一個候選，且正是 target。
    CASE C：這張圖完全沒有任何 product identity，但品牌與 target 一致，
            且成分與 main webpage 的 primary ingredients 有合理 overlap
            （例如同一產品的背面標示特寫，圖片本身沒有印產品名稱）。

    Task 5／6：只要這張圖明確提到「其他」產品（跟 target 不同），或同時
    命中 2 種以上不同產品（多產品 promotional／carousel 圖），一律排除，
    即使品牌相同——same brand != same product。
    """
    label_info = _label_info_of_combined_entry(entry)
    entry_product_name = label_info.get("product_name")
    entry_products = _entry_source_list(entry, "products")
    entry_brand_name = label_info.get("brand_name")
    entry_brands = _entry_source_list(entry, "brands")

    named_products = ([entry_product_name] if entry_product_name else []) + entry_products
    named_products_norm = {_normalize_name_for_match(p) for p in named_products if p}

    other_products = named_products_norm - ({target_product_norm} if target_product_norm else set())
    if target_product_norm and other_products:
        return False
    if len(named_products_norm) >= 2:
        return False

    if target_product_norm and named_products_norm == {target_product_norm}:
        return True

    has_no_product_identity = not named_products_norm
    if has_no_product_identity and target_brand_norm:
        entry_brand_norms = {
            _normalize_name_for_match(b) for b in ([entry_brand_name] if entry_brand_name else []) + entry_brands
        }
        if target_brand_norm in entry_brand_norms:
            entry_ingredients = list(label_info.get("active_or_key_ingredients") or []) + list(
                label_info.get("ingredients") or []
            )
            entry_ingredients_norm = {
                _normalize_name_for_match(i) for i in entry_ingredients if isinstance(i, str)
            }
            if entry_ingredients_norm & primary_ingredients_norm:
                return True

    return False


def _is_embedded_image_claim_eligible_for_target(
    entry: dict | None,
    claim_text: str,
    target_product_norm: str,
    target_ingredient_names_norm: set[str],
) -> bool:
    """Professor Release A3.2 Task 3/4/5：embedded image 的某一筆 claim／
    evidence 是不是可以算 target product 自己的宣稱（target_scoped_claims），
    還是只能算「同一網頁其他區域」的宣傳內容（page_context_claims）。

    與 _is_embedded_image_eligible_for_target_ingredients() 共用同一套
    target identity 判斷（CASE A／B：這張圖明確就是 target product；Task 4：
    只要明確命中其他產品，或同時命中 2 種以上不同產品，一律排除，即使品牌
    相同——same brand != same product）。

    CASE C 對 claims 改成專屬版本：這張圖完全沒有 product identity 時
    （例如純品牌／醫師代言 Banner），不能只因為「同品牌」就把宣傳文字當成
    target product 的宣稱——必須是 claim 文字本身明確提到 target product
    名稱，或提到任一 target product 的成分名稱（SOURCE + SUBJECT 原則），
    才算 target-scoped；否則一律歸類為 page_context（例如「協助微胖」
    「幫你減重」「調整體質」這類沒有指名產品的品牌宣傳語）。
    """
    if entry is None:
        # 找不到對應的 combined_label_information 條目（理論上不會發生，
        # combined_claims 的每個 embedded_image 項目都帶 image_url，這裡是
        # 防禦性 fallback）：保守視為不合格，避免誤把來源不明的內容併入
        # target product 風險分析。
        return False

    label_info = _label_info_of_combined_entry(entry)
    entry_product_name = label_info.get("product_name")
    entry_products = _entry_source_list(entry, "products")
    named_products_norm = {_normalize_name_for_match(p) for p in ([entry_product_name] if entry_product_name else []) + entry_products if p}

    other_products = named_products_norm - ({target_product_norm} if target_product_norm else set())
    if target_product_norm and other_products:
        return False
    if len(named_products_norm) >= 2:
        return False
    if target_product_norm and named_products_norm == {target_product_norm}:
        return True

    has_no_product_identity = not named_products_norm
    if has_no_product_identity:
        text_norm = _normalize_name_for_match(claim_text)
        if target_product_norm and target_product_norm in text_norm:
            return True
        for ingredient_norm in target_ingredient_names_norm:
            if ingredient_norm and ingredient_norm in text_norm:
                return True

    return False


def _normalize_combined_semantic_source(source: dict) -> dict:
    if not isinstance(source, dict):
        return {}
    if "combined_label_information" not in source and "combined_entities" not in source:
        # 不是多來源列表形狀，原樣傳回——text／image／speech，以及未啟用
        # embedded image 的 link（combined_semantic_result 本身是 None，
        # 根本不會走到這裡）完全不受影響，既有行為與既有測試不變。
        return source

    label_entries = source.get("combined_label_information") or []
    if isinstance(label_entries, dict):
        label_entries = [label_entries]

    merged_label_info: dict = {}
    for field in _COMBINED_LABEL_SINGLE_VALUE_FIELDS:
        for entry in label_entries:
            value = _label_info_of_combined_entry(entry).get(field)
            if isinstance(value, str) and value.strip():
                merged_label_info[field] = value.strip()
                break

    # Task 2：target product／brand identity，沿用上面單值欄位掃描出來的
    # product_name／brand_name（main webpage／index 0 優先，webpage 完全
    # 沒有才會落到第一個有值的來源，與 product_retrieval_bridge.py 既有的
    # _label_information_from_source() 同一套「main webpage 優先」精神
    # 一致，不引入第二套不一致的判斷規則）。
    target_product_norm = _normalize_name_for_match(merged_label_info.get("product_name"))
    target_brand_norm = _normalize_name_for_match(merged_label_info.get("brand_name"))

    # Task 3：main webpage（index 0）本身一律視為 target-product 的 primary
    # evidence，不需要通過 eligibility 檢查；primary_ingredients 只取 main
    # webpage 自己的成分，供 CASE C overlap 判斷使用。
    main_entry = label_entries[0] if label_entries else {}
    main_label_info = _label_info_of_combined_entry(main_entry)
    primary_ingredients_norm = {
        _normalize_name_for_match(i)
        for i in (
            list(main_label_info.get("active_or_key_ingredients") or [])
            + list(main_label_info.get("ingredients") or [])
        )
        if isinstance(i, str)
    }

    eligible_entries: list[dict] = []
    for idx, entry in enumerate(label_entries):
        if idx == 0:
            eligible_entries.append(entry)
            continue
        if _is_embedded_image_eligible_for_target_ingredients(
            entry, target_product_norm, target_brand_norm, primary_ingredients_norm
        ):
            eligible_entries.append(entry)

    # Task 7：source-aware representation——不改動對外 schema，只額外記錄
    # 每個成分名稱來自哪些來源（main_webpage／embedded_image:{url}），供
    # 內部除錯／未來延伸使用。
    ingredient_source_map: dict[str, list[str]] = {}
    for field in _COMBINED_LABEL_LIST_FIELDS:
        collected: list[str] = []
        for entry in eligible_entries:
            values = _label_info_of_combined_entry(entry).get(field)
            if not isinstance(values, list):
                continue
            if entry is main_entry:
                source_label = "main_webpage"
            else:
                image_url = entry.get("image_url") if isinstance(entry, dict) else None
                source_label = f"embedded_image:{image_url}" if image_url else "embedded_image"
            for value in values:
                if not (isinstance(value, str) and value.strip()):
                    continue
                text = value.strip()
                collected.append(text)
                if field in ("ingredients", "active_or_key_ingredients"):
                    ingredient_source_map.setdefault(text, [])
                    if source_label not in ingredient_source_map[text]:
                        ingredient_source_map[text].append(source_label)
        merged_label_info[field] = _dedupe_list(collected)

    if ingredient_source_map:
        merged_label_info["_ingredient_source_map"] = ingredient_source_map

    combined_entities = source.get("combined_entities")
    entities = dict(combined_entities) if isinstance(combined_entities, dict) else {}
    # Task 9：interaction evidence／ingredient_evidence／analyze_ingredient_risk
    # 都是透過 entities.ingredients 或 label_information 的成分欄位取得候選；
    # combined_entities.ingredients 是 merge 函式自己做的全來源 union（不保留
    # 來源邊界，事後無法篩選），若原樣沿用會把已經被上面 eligibility 排除掉
    # 的其他產品成分重新帶回來。這裡改用已經套用 target-product eligibility
    # 過濾後的成分清單覆蓋，確保不管走 label_information 還是 entities 路徑，
    # 看到的都是同一份已過濾的 target-product 成分。products／brands／
    # organizations 等其他欄位不受影響，維持既有語意（不是本輪要處理的
    # 成分污染問題）。
    entities["ingredients"] = _dedupe_list(
        list(merged_label_info.get("active_or_key_ingredients") or [])
        + list(merged_label_info.get("ingredients") or [])
    )

    # Professor Release A3.2 Task 1-7：TARGET PRODUCT CLAIM SCOPE 與 PAGE
    # CONTEXT CLAIM SCOPE 分開，不得讓所有 embedded image claims 無條件
    # 加入 target product 的 Risk Analysis（真實案例：一張純品牌／醫師代言
    # Banner 完全沒有 product identity，卻把「協助微胖」「幫你減重」「調整
    # 體質」這類文字併入視易適葉黃素自己的風險判定，產生錯誤的
    # weight_loss／醫療效能疑慮）。
    #
    # image_url -> combined_label_information 條目的對照表，供判斷每筆
    # embedded_image claim／evidence 屬於哪張圖、那張圖有沒有 target
    # product identity。同一個 image_url 理論上只會出現一次（一張圖只有
    # 一筆語意萃取結果），用第一筆即可。
    image_entry_by_url: dict[str, dict] = {}
    for entry in label_entries[1:]:
        if isinstance(entry, dict):
            image_url = entry.get("image_url")
            if image_url and image_url not in image_entry_by_url:
                image_entry_by_url[image_url] = entry

    target_ingredient_names_norm = {
        _normalize_name_for_match(i)
        for i in (
            list(merged_label_info.get("active_or_key_ingredients") or [])
            + list(merged_label_info.get("ingredients") or [])
        )
    }

    def _split_by_target_scope(raw_items: list, wrapper_key: str, text_key: str) -> tuple[list, list]:
        target_scoped: list = []
        page_context: list = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            payload = item.get(wrapper_key)
            if not isinstance(payload, dict):
                continue
            if item.get("source") != "embedded_image":
                # Task 2：main webpage（link_text）本來就是這個頁面自己的
                # 內容，一律視為 target-scoped primary evidence（與 A3.1
                # 對成分欄位的既有處理一致）；main webpage 完全沒有辨識到
                # product identity 時，target_product_norm 會是空字串，
                # 後續 generate_demo_report() 既有的 no_product_message
                # 判斷不受影響（那是依 product_name／brand_name 是否為空
                # 判斷，這裡不重新判斷）。
                target_scoped.append(payload)
                continue
            entry = image_entry_by_url.get(item.get("image_url"))
            text = _extract_claim_text(payload) if wrapper_key == "claim" else str(payload.get(text_key) or "")
            if _is_embedded_image_claim_eligible_for_target(
                entry, text, target_product_norm, target_ingredient_names_norm
            ):
                target_scoped.append(payload)
            else:
                page_context.append(payload)
        return target_scoped, page_context

    target_claims, page_context_claims = _split_by_target_scope(
        source.get("combined_claims") or [], "claim", "claim_text"
    )
    target_evidence_mentions, page_context_evidence_mentions = _split_by_target_scope(
        source.get("combined_evidence_mentions") or [], "evidence", "evidence_text"
    )

    return {
        "label_information": merged_label_info,
        "entities": entities,
        # Task 7：Risk Analysis（claims／claim_categories／possible_red_flags／
        # exaggeration detection）只使用 target_scoped_claims，不使用
        # page_context_claims；沿用既有的 "claims" key，讓 generate_demo_report()
        # 等既有呼叫端不需要任何修改就自動吃到已過濾的結果。
        "claims": target_claims,
        "evidence_mentions": target_evidence_mentions,
        # Task 9/12：page-level 的宣傳內容（例如同頁面推薦其他產品、純品牌
        # ／醫師代言 Banner）保留在這兩個新欄位，供 Detailed Analysis／
        # Analysis Context 需要時使用，不進入 target product 的風險判定。
        "page_context_claims": page_context_claims,
        "page_context_evidence_mentions": page_context_evidence_mentions,
    }


def _extract_semantic_source(pipeline_result: dict) -> dict:
    """沿用 generate_demo_report() 的邏輯，取得語意萃取結果。"""
    combined_semantic = pipeline_result.get("combined_semantic_result")
    if combined_semantic:
        return _normalize_combined_semantic_source(combined_semantic)
    return (
        pipeline_result.get("semantic_extraction_stage", {})
        .get("semantic_result", {})
        .get("extracted_information", {})
    )


def _extract_entities(semantic_source: dict) -> dict:
    if not isinstance(semantic_source, dict):
        return {}
    entities = semantic_source.get("entities")
    return entities if isinstance(entities, dict) else {}


def _extract_label_information(semantic_source: dict) -> dict:
    if not isinstance(semantic_source, dict):
        return {}
    label_info = semantic_source.get("label_information")
    return label_info if isinstance(label_info, dict) else {}


def extract_label_information_and_entities(pipeline_result: dict) -> tuple[dict, dict]:
    """Professor Release A3 Task 2／6：公開版的 label_information／entities
    讀取入口，供 main.py 共用（main.py 原本自己另外複製了一份一模一樣、但
    沒有套用 URL 多來源列表 normalize 的邏輯——_extract_pipeline_identity_signals()，
    這是 Analysis Context／Image／Link routing 判斷這幾處也會踩到跟
    generate_demo_report() 一樣的 P1 BUG 的根因）。

    完全沿用 _extract_semantic_source()（已套用
    _normalize_combined_semantic_source() 的 URL 多來源列表 merge），不重新
    實作一份判斷邏輯。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    return _extract_label_information(semantic_source), _extract_entities(semantic_source)


def extract_claims_and_evidence_mentions(pipeline_result: dict) -> tuple[list[dict], list]:
    """Professor Release A3 Task 6／A3.2 Task 11：URL Analysis Context 需要
    保存 claims／evidence_mentions 原始內容（不只是已經格式化過的
    main_claims／endorsement_claims 顯示用文字），供之後需要更完整資訊時
    使用。完全沿用 _extract_semantic_source()（已套用 A3.1 的 URL 多來源
    列表 merge，以及 A3.2 的 TARGET PRODUCT CLAIM SCOPE 過濾——這裡回傳的
    是 target_scoped_claims，不含頁面其他區域的宣傳內容，見
    extract_page_context_claims_and_evidence()）與既有的 _collect_claims()，
    不重新實作解析邏輯。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    claims = _collect_claims(semantic_source)
    evidence_mentions = semantic_source.get("evidence_mentions") if isinstance(semantic_source, dict) else None
    if not isinstance(evidence_mentions, list):
        evidence_mentions = []
    return claims, evidence_mentions


def extract_page_context_claims_and_evidence(pipeline_result: dict) -> tuple[list[dict], list]:
    """Professor Release A3.2 Task 9／12：PAGE CONTEXT CLAIM SCOPE——同一個
    網頁其他區域（例如推薦其他產品的輪播、純品牌／醫師代言 Banner）的
    claims／evidence_mentions，不屬於 target product 自己的宣稱，不進
    Risk Analysis，但仍保留供 Detailed Analysis 的「頁面其他宣傳元素」
    區塊使用（見 _normalize_combined_semantic_source() 的
    page_context_claims／page_context_evidence_mentions）。text／image／
    speech，以及未啟用 embedded image 的 link，這兩個欄位不存在，一律
    回傳空列表（沒有「頁面其他區域」這個概念）。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    if not isinstance(semantic_source, dict):
        return [], []
    page_claims = semantic_source.get("page_context_claims")
    page_evidence = semantic_source.get("page_context_evidence_mentions")
    return (
        page_claims if isinstance(page_claims, list) else [],
        page_evidence if isinstance(page_evidence, list) else [],
    )


def _dedupe_list(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    seen = []
    for item in items:
        text = str(item).strip()
        if text and text not in seen:
            seen.append(text)
    return seen


# Release Acceptance Fix RA-1 Task G／Section 18：同 multimodal_merge.py
# 的多語言成分名稱顯示正規化（セサミン＝芝麻素、ビタミンE＝維生素E），
# 這裡獨立維護一份（既有慣例：跨模組不互相 import 私有正規化函式），只
# 用於「主要成分」顯示清單去重，不影響 raw label（完整標示）本身。
_INGREDIENT_DISPLAY_CANONICAL_MAP = {
    "セサミン": "芝麻素",
    "ビタミンe": "維生素E",
    "ビタミンd": "維生素D",
    "vitamin e": "維生素E",
    "vitamin d": "維生素D",
    "vitamin c": "維生素C",
    "vitamin b": "維生素B",
}


def _dedupe_canonical_ingredients(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    seen: list[str] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        canonical = _INGREDIENT_DISPLAY_CANONICAL_MAP.get(text.lower(), text)
        if canonical not in seen:
            seen.append(canonical)
    return seen


# ---------------------------------------------------------------------------
# A. 產品查詢卡 (product_query)
# ---------------------------------------------------------------------------

def generate_product_query_report(pipeline_result: dict) -> dict:
    """產品查詢卡的內容，服務 product_query（品牌產品查詢）與 health_food_query（保健食品查詢）。

    依查詢優先順序，先看 product_retrieval_stage（Supabase → Neo4j）是否有查到資料；
    查不到時才 fallback 使用語意萃取（AI 由輸入內容整理）的品牌／產品名稱，
    並在 note 中誠實說明資料來源，不會假裝有經過官方查證。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    entities = _extract_entities(semantic_source)
    label_info = _extract_label_information(semantic_source)
    product_stage = _extract_product_retrieval_stage(pipeline_result)

    # Round B.2.9 Task C／D：複合問句（例如「這算是保健食品嗎？功效是
    # 什麼？」）必須在主要回答裡同時回答「(1) 分類／台灣官方登記查證結果」
    # 與「(2) 包裝上標示的用途／功效」兩件事，不能只答分類、完全略過使用者
    # 也問到的功效部分。這裡的用詞刻意是「包裝標示」，不是「官方核准功效」
    # ——包裝上的宣稱只是廠商／包裝本身寫的內容，不是台灣官方核准的健康
    # 功效字號，即使包裝已核可，是否等同台灣官方核准仍以上方 product_stage
    # 的查證結果為準，兩者不得混為一談。查得到官方 approved_health_claim
    # 時（見 elif 分支），優先顯示那個更明確的官方欄位，這裡只補「資料庫
    # 沒有官方核可資料、但包裝本身有標示用途」的情境。
    package_labeled_purpose_texts: list[str] = []
    for claim in _collect_claims(semantic_source):
        claimed_effect = claim.get("claimed_effect") if isinstance(claim, dict) else None
        text = str(claimed_effect).strip() if claimed_effect else _extract_claim_text(claim).strip()
        if text:
            package_labeled_purpose_texts.append(text)
    package_labeled_purpose_texts = _dedupe(package_labeled_purpose_texts)[:3]

    raw_product_name = None
    raw_brand_name = None
    manufacturer = None
    if product_stage.get("status") == "found":
        product = product_stage.get("product") or {}
        raw_product_name = product.get("product_name") or label_info.get("product_name")
        raw_brand_name = product.get("brand_name") or label_info.get("brand_name")
        manufacturer = product.get("manufacturer") or label_info.get("manufacturer")
    else:
        raw_product_name = label_info.get("product_name")
        raw_brand_name = label_info.get("brand_name")
        manufacturer = label_info.get("manufacturer")

    products = _dedupe_list(entities.get("products"))
    brands = _dedupe_list(entities.get("brands"))
    organizations = _dedupe_list(entities.get("organizations"))

    # Answer-First, Compact UX Patch Task H：URL identity preservation。與
    # generate_demo_report() 同一個根因與同一個修法（見該處完整說明）：
    # label_information／官方查詢結果都沒有值時，才 fallback 使用
    # entities.products／entities.brands。products 只有唯一一筆候選時才
    # 拿來當顯示名稱，多筆候選維持原本的 disambiguation_candidates 流程，
    # 不自行擇一；品牌先 fallback，產品名稱只有在品牌也確實存在時才
    # fallback（避免把純成分名稱誤判成產品，見 generate_demo_report() 同一段
    # 說明）。
    if not raw_brand_name and brands:
        raw_brand_name = brands[0]
    if not raw_product_name and raw_brand_name and len(products) == 1:
        raw_product_name = products[0]

    product_name = raw_product_name or "本次未能辨識出明確的產品名稱"
    brand_name = raw_brand_name or "本次未能辨識出明確的品牌名稱"
    manufacturer = manufacturer or "本次未能辨識出明確的製造商資訊"

    # 多候選產品判斷：沒有單一明確產品名稱，但同時萃取到多個不同產品時，
    # 不要自己隨便挑一個回答，改為請使用者確認是哪一款（多輪對話 disambiguation）。
    disambiguation_candidates = []
    if product_stage.get("status") != "found" and not label_info.get("product_name") and len(products) > 1:
        disambiguation_candidates = products[:5]

    # 先判斷「有沒有辨識到商品」（品牌或品名，不含純成分片段），
    # 再判斷資料庫有沒有收錄，這是兩件不同的事：
    #   - 沒辨識到品牌／品名 →「資訊不足，請補充」
    #   - 有辨識到，但資料庫查無 →「已辨識出產品名稱，但資料庫尚未收錄」
    #   - 有辨識到，資料庫也查到了 → 直接呈現查到的官方資料，不需要額外提示
    product_identified = bool(raw_product_name) or bool(raw_brand_name)
    database_incomplete_note = None
    # Release Candidate R1 Section 13-17：not_found 時是否已經有可用的包裝
    # 證據（成分／用法／警語／包裝標示用途任一項存在），決定顯示 STATE D
    # （不是查無資料，仍可用包裝內容回答）還是 STATE E（真的資訊不足，
    # 下一步是補拍照片）；只新增這個旗標與 next_step_note 供 templates.py
    # 使用，不變動既有 conclusion_text 措辭（避免影響既有斷言）。
    package_evidence_available = bool(
        package_labeled_purpose_texts
        or _dedupe_list(label_info.get("warnings"))
        or _dedupe_list(label_info.get("active_or_key_ingredients"))
        or _dedupe_list(label_info.get("ingredients"))
        or (label_info.get("usage") or "").strip()
    )
    next_step_note = None
    if not product_identified:
        conclusion_emoji, conclusion_text = "⚪", "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。"
        ai_summary = "這次提供的資訊還不足以辨識出明確的產品或品牌名稱，建議提供更完整的照片或描述，以便進一步查詢。"
        next_step_note = "請補拍產品正面、背面或成分／注意事項標示。"
    elif product_stage.get("status") != "found":
        # Answer-First, Compact UX Patch Task K：not_found ≠ illegal，這個
        # 不變量在 product_query 卡也要保留，不是只有 registration_query 才有。
        conclusion_emoji, conclusion_text = (
            "🟡",
            "目前沒有在本系統使用的台灣健康食品許可／登記資料中找到相符紀錄，"
            "因此目前不能把它判定為台灣健康食品許可產品。這不代表產品違法，"
            "它也可能屬於一般食品、海外產品或其他法規類別。",
        )
        database_incomplete_note = "已辨識出產品名稱，但目前資料庫尚未收錄，已改查官方資料（詳見下方「資料來源」說明）。"
        ai_summary = (
            f"根據您提供的內容，AI 辨識出這項產品可能是「{product_name}」（品牌：{brand_name}），"
            "但目前資料庫尚未收錄這項產品的完整資料，以下資訊僅為 AI 初步整理，正確性請以官方或原廠資料為準。"
        )
        # Task C／D：資料庫查無官方核可資料時，若包裝本身已標示用途／功效
        # （例如 WAKAMOTO 的「効能・効果」），必須一併回答，不能因為「查無
        # 官方核可」就整段略過使用者也問到的功效部分，也不可以用「知識庫
        # 沒有此成分作用資料」這種措辭（那是 Ingredient HAS_EFFECT 查詢的
        # 文案，這裡是包裝標示，兩者證據來源不同，見 templates.py 顯示層）。
        if package_labeled_purpose_texts:
            ai_summary += (
                "包裝上標示的用途／功效為：" + "、".join(package_labeled_purpose_texts) + "。"
                "這是包裝本身的標示內容，不是台灣官方核准的健康食品功效。"
            )
        next_step_note = (
            "查看完整標示／資料來源了解更多。"
            if package_evidence_available
            else "請補拍產品正面、背面或成分／注意事項標示，以便進一步查證。"
        )
    else:
        product = product_stage.get("product") or {}
        match_type = product_stage.get("match_type") or product.get("match_type")
        # Final Release Stabilization Section 7：所有「查到官方紀錄」的
        # presentation 分支都改讀這個統一狀態，不再各自重複判斷
        # status_conflict_flag／record_type——record_type 只描述資料類型，
        # 不代表現行有效性，兩者混為一談正是歷史許可紀錄被誤呈現成
        # 「✅ 查到健康食品許可」的根因。
        regulatory_state = resolve_regulatory_evidence_state(product_stage)

        # Release Candidate R1 Section 15：status_conflict_flag 為 True 時，
        # 誠實並列官方資料 A／B 兩個互相矛盾的狀態欄位，絕對不能自行合併
        # 判斷成「目前核可」或「已失效」其中一種。
        if regulatory_state == REGULATORY_STATE_STATUS_CONFLICT:
            observed_status = product.get("certificate_status") or product.get("status") or "未知"
            status_suffix = product.get("status_suffix_raw") or "未知"
            conclusion_emoji, conclusion_text = (
                "⚠️",
                "查到官方紀錄，但官方狀態欄位存在不一致："
                f"官方資料A：依擷取日狀態：{observed_status}；"
                f"官方資料B：字號附註：{status_suffix}。"
                "目前無法僅依這筆資料確認其最新有效狀態，建議查看 TFDA 官方產品頁。",
            )
            ai_summary = (
                f"根據官方登記資料庫查詢結果，這項產品是「{product_name}」（品牌：{brand_name}），"
                "但官方資料本身的狀態欄位存在不一致，請以 TFDA 官方產品頁為準，本系統不自行判定其最新有效狀態。"
            )
        elif regulatory_state == REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD:
            # Section 8：status_suffix_raw 明確指出已失效／註銷／廢止／
            # 撤銷時，即使沒有被 Registry Sync 標記為 status_conflict，
            # 也絕對不能顯示「✅ 查到健康食品許可」——那筆許可字號本身
            # 已經不具現行效力，只能呈現成「歷史許可資料」。
            status_suffix = product.get("status_suffix_raw") or ""
            conclusion_emoji, conclusion_text = (
                "⚠️",
                "查到歷史健康食品許可資料，但目前有效狀態無法確認。"
                + (f"官方字號附註：{status_suffix}。" if status_suffix else ""),
            )
            ai_summary = (
                f"根據官方登記資料庫查詢結果，「{product_name}」（品牌：{brand_name}）曾有健康食品許可紀錄，"
                "但官方字號附註顯示這筆許可可能已不具現行效力，建議至 TFDA 官方頁面重新查證目前狀態，"
                "不代表目前仍為有效的健康食品許可。"
            )
        elif regulatory_state == REGULATORY_STATE_OFFICIAL_REGISTRATION_RECORD:
            conclusion_emoji, conclusion_text = (
                "✅",
                "查到錠狀／膠囊食品登記紀錄。這不等於健康食品許可，也不代表已核准保健功效。",
            )
            ai_summary = f"根據官方登記資料庫查詢結果，這項產品是「{product_name}」（品牌：{brand_name}），以下為查詢到的登記資訊。"
        elif regulatory_state == REGULATORY_STATE_CURRENT_OFFICIAL_RECORD:
            conclusion_emoji, conclusion_text = "✅", "查到健康食品許可。"
            ai_summary = f"根據官方登記資料庫查詢結果，這項產品是「{product_name}」（品牌：{brand_name}），以下為查詢到的官方許可資訊。"
        else:
            conclusion_emoji, conclusion_text = "🟢", "已透過官方登記資料庫查詢到這項產品的資料。"
            ai_summary = f"根據官方登記資料庫查詢結果，這項產品是「{product_name}」（品牌：{brand_name}），以下為查詢到的官方資訊。"

        if match_type == "alias_exact":
            conclusion_text += "（已透過舊品名找到目前官方紀錄）"

        next_step_note = (
            "此連結供重新查詢目前狀態，歷史資料不代表現行許可。"
            if regulatory_state in (REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD, REGULATORY_STATE_STATUS_CONFLICT)
            else "查看官方警語／資料來源了解更多。"
        )

    key_points = [
        f"產品名稱：{product_name}",
        f"品牌：{brand_name}",
        f"相關產品共 {len(products)} 項" if products else "本次未找到其他相關產品。",
    ]
    recommendations = ["如需確認正確性，請至品牌官方網站或衛生福利部食品藥物管理署（TFDA）查詢。"]

    # Final Release Stabilization Section 10：歷史許可資料（許可字號／
    # 申請商／官方警語／宣稱）可以保留給使用者參考，但必須明確標
    # 「【歷史許可資料】」，不能寫成「目前產品含...」這種暗示現行有效的
    # 措辭。
    if product_stage.get("status") == "found" and resolve_regulatory_evidence_state(product_stage) in (
        REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD,
        REGULATORY_STATE_STATUS_CONFLICT,
    ):
        historical_product = product_stage.get("product") or {}
        historical_license = historical_product.get("license_no")
        historical_applicant = historical_product.get("applicant")
        if historical_license or historical_applicant:
            historical_line = "【歷史許可資料】曾記載："
            if historical_license:
                historical_line += f"許可字號：{historical_license}；"
            if historical_applicant:
                historical_line += f"申請商：{historical_applicant}。"
            key_points.append(historical_line)

    # Answer-First, Compact UX Patch Task K：主卡只顯示 Top 3 成分（例如圖片
    # OCR 已經取得完整成分表時，也不得整段塞進主卡），完整成分清單仍保留在
    # 官方查到的產品資料／語意萃取結果（backend），這裡只是額外挑出一份
    # 精簡清單供 Flex 使用。
    if product_stage.get("status") == "found":
        top_ingredients = _dedupe_list((product_stage.get("product") or {}).get("ingredients"))
    else:
        top_ingredients = _dedupe_list(entities.get("ingredients")) or _dedupe_list(
            label_info.get("active_or_key_ingredients")
        )
    top_ingredients = top_ingredients[:3]

    # Task 7：主卡「本次辨識」最多顯示 1 個最重要的警語，完整警語清單保留在
    # label_info（Analysis Context 的 label_warnings 快照，見 main.py），
    # 「查看完整標示」postback 才會完整列出。
    top_warnings = _dedupe_list(label_info.get("warnings"))[:1]

    found_product = product_stage.get("product") or {} if product_stage.get("status") == "found" else {}

    return {
        "title": "產品查詢",
        "input_type": _extract_input_type(pipeline_result),
        "greeting": GREETING_BY_INPUT_TYPE.get(_extract_input_type(pipeline_result), GREETING_BY_INPUT_TYPE["default"]),
        "conclusion_emoji": conclusion_emoji,
        "conclusion_text": conclusion_text,
        "ai_summary": ai_summary,
        "key_points": key_points,
        "recommendations": recommendations,
        "product_identified": product_identified,
        "no_product_message": "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。",
        "database_incomplete_note": database_incomplete_note,
        # Release Candidate R1 Section 13-17：Universal Product Verification
        # 5-state 呈現所需的額外欄位，templates.py 依此決定按鈕數量／
        # 免責聲明／下一步文案，不影響既有欄位的既有行為。
        "record_type": found_product.get("record_type"),
        "status_conflict_flag": bool(found_product.get("status_conflict_flag")),
        # Final Release Stabilization Section 7：統一狀態，templates.py／
        # 其他呼叫端一律應該讀這個欄位判斷「歷史 vs 現行」，不要各自重新
        # 讀 record_type／status_conflict_flag 組合判斷一次。
        "regulatory_evidence_state": resolve_regulatory_evidence_state(product_stage),
        "status_suffix_raw": found_product.get("status_suffix_raw"),
        "match_type": product_stage.get("match_type") or found_product.get("match_type"),
        "license_no": found_product.get("license_no"),
        "applicant": found_product.get("applicant"),
        "package_evidence_available": package_evidence_available,
        "next_step_note": next_step_note,
        # Release Candidate R1 Section 13, 41：product_identified 只代表
        # 「有沒有辨識出品牌／品名」，不代表官方資料庫真的查到——STATE D
        # （not_found+package）也會 product_identified=True，但按鈕數量／
        # 呈現規格跟 STATE A／B（真的查到）不同，templates.py 需要這個
        # 明確旗標才能正確區分，不能只靠 product_identified。
        "is_found_in_database": product_stage.get("status") == "found",
        # Release Acceptance Fix RA-1 Section 23：Evidence-aware
        # Buttons——「查看完整標示」只在真的有包裝／標示證據時才顯示，
        # 避免按下去只得到「本次沒有任何標示」這種沒有價值的按鈕。純文字
        # product-name-only 查詢（例如「威望身寶寧」，從未拍過照片）沒有
        # 任何一項時，這裡會是 False。
        #
        # RA-2 Section 9：label_info 是語意萃取（GPT）的 label_information，
        # 不是官方資料庫欄位，所以「有沒有值」本身確實代表「這次語意萃取
        # 真的有結構化標示資料」，方向是對的；但純文字訊息（input_type ==
        # "text"）也可能讓 GPT 從使用者輸入的句子裡帶出 ingredients／usage
        # 之類的欄位（例如「台糖精選魚油膠囊 含Omega-3 有效嗎」），這並不是
        # 「真的看過包裝／照片」，只是使用者自己打字提到的內容——這裡額外
        # 要求 input_type == "image"（唯一代表「這次真的處理過照片」的
        # 訊號，多圖 Bundle finalize 也固定填 "image"），避免文字訊息被誤判
        # 成「有完整標示證據可以查看」而顯示「查看完整標示」按鈕，結果按下
        # 去才發現根本沒有拍過任何照片。
        "has_full_label_evidence": bool(
            _extract_input_type(pipeline_result) == "image"
            and (
                _dedupe_list(label_info.get("ingredients"))
                or _dedupe_list(label_info.get("warnings"))
                or (label_info.get("usage") or "").strip()
                or (label_info.get("net_content") or "").strip()
                or _dedupe_list(label_info.get("allergen_info"))
            )
        ),
        # Final Real-LINE Acceptance Defect 3：這次使用者提供內容的來源類型
        # （包裝／零售頁面／廣告／純文字），供 templates.py 決定「查看完整
        # 標示」是否該改用「查看辨識內容」這種不預設是官方包裝證據的中性
        # 措辭——not_found／零售頁面截圖不得被講成「完整標示」。
        "evidence_source_type": resolve_evidence_source_type(pipeline_result),
        "top_ingredients": top_ingredients,
        "top_warnings": top_warnings,
        "product_name": product_name,
        "brand_name": brand_name,
        "manufacturer": manufacturer,
        "related_products": products[:5] or ["本次未能辨識出明確的產品名稱"],
        "related_brands": brands[:5] or ["本次未能辨識出明確的品牌名稱"],
        "related_organizations": organizations[:3] or [],
        "note": _describe_product_retrieval(product_stage),
        "disambiguation_candidates": disambiguation_candidates,
        # Round B.2.9 Task C／D：包裝本身標示的用途／功效（evidence_source
        # 固定是 package_observation，不是官方核准資料），供 templates.py
        # 在主卡與分類結果並列顯示；沒有標示內容時維持空列表，不臆測。
        "package_labeled_purpose": package_labeled_purpose_texts,
        "package_labeled_purpose_evidence_source": "package_observation" if package_labeled_purpose_texts else None,
        # Round B.2.8 Task C／Section 6：只有 Bundle（多圖）流程才可能有值
        # （見 multimodal_merge._extract_foreign_regulatory_observation()）；
        # 純 OCR 觀察，不是官方驗證，templates.py 依 verification_status
        # 決定顯示成「包裝辨識到」還是「海外資料分類」，兩者都不得等同
        # 台灣健康食品許可。
        "foreign_product_evidence": (pipeline_result.get("multimodal_bundle_stage") or {}).get(
            "foreign_product_evidence"
        ),
        # RA-2 Section 7：只有 Bundle（多圖）流程才可能有值（見
        # multimodal_merge._extract_expiry_date_evidence()）；純包裝觀察，
        # templates.py 依 is_expired 決定是否顯示過期警告，優先權高於成分
        # 作用顯示（見該函式對 manufacture-date-only／未來日期的處理）。
        "expiry_evidence": (pipeline_result.get("multimodal_bundle_stage") or {}).get("expiry_evidence"),
    }


# ---------------------------------------------------------------------------
# B. 登記／合法性查詢卡 (registration_query)
#
# 查詢流程固定為 Supabase → Neo4j → TFDA Adapter（product_retrieval_stage，
# 已由 research_pipeline 執行完成，這裡只讀取結果，不重跑查詢、不改變順序）。
# 顯示文字必須依照 product_retrieval_stage 的實際狀態（status／attempted_sources）
# 組出，不可以不管查詢結果為何都固定顯示「尚未串接官方資料庫」這類舊文字，
# 那會讓使用者誤以為系統從未查詢過 TFDA，但實際上 TFDA 已經是查詢優先順序
# 第三順位，本次很可能已經查過了，只是查無相符的紀錄或本次連線失敗而已。
# ---------------------------------------------------------------------------

# 依需求規則固定的查無資料文字：只能表示查無紀錄、無法確認核可，並且要明確
# 提醒使用者「查無健康食品許可證」不等於「產品違法」（也可能只是一般食品），
# 不可以讓使用者誤以為查無資料就是違法。
# Answer-First, Compact UX Patch Task A：直接回答「沒有查到」，並保留既有
# not_found != illegal 這個安全不變量（不得讓使用者誤以為查無資料＝違法）。
REGISTRATION_NOT_FOUND_CONCLUSION = "目前沒有查到相符的健康食品許可／登記紀錄。這不等於產品違法，也可能屬於一般食品。"

# registration_verification_status 五種狀態對應的結論文字與情緒符號。
# official_confirmed 只能在「TFDA 直接命中」或「Supabase／Neo4j 找到有效
# 健康食品許可證後，再以許可證字號查詢 TFDA 且身分合理相符」時才可以使用，
# 不可以只依 Supabase／Neo4j found 就宣稱「官方登記資料」。
REGISTRATION_VERIFICATION_MESSAGES = {
    # Answer-First, Compact UX Patch Task A：直接回答「有沒有查到」，不要求
    # 使用者先看完「AI 分析摘要」才知道答案。
    "official_confirmed": "有查到這項產品的健康食品許可紀錄。",
    "local_record_found": "找到系統資料庫紀錄，但尚未完成官方資料核對。",
    "confirmation_required": "系統資料庫查到相符字號的紀錄，但產品名稱或申請商與您的查詢不完全一致，建議提供更完整的品名或洽詢廠商確認。",
    "not_found": REGISTRATION_NOT_FOUND_CONCLUSION,
    "lookup_failed": "本次部分資料來源無法連線，暫時無法完成確認。",
}

REGISTRATION_VERIFICATION_EMOJI = {
    "official_confirmed": "🟢",
    "local_record_found": "🟡",
    "confirmation_required": "🟡",
    "not_found": "🟡",
    "lookup_failed": "⚪",
}

# Neo4j Product Retrieval Phase 1：SupplementProduct（錠狀／膠囊食品查驗
# 登記）在結構上不可能通過「TFDA 健康食品官方核對」（完全不同的資料集），
# 上面 REGISTRATION_VERIFICATION_MESSAGES 的既有五種文案都是為「健康食品
# 許可」情境設計的，套用在錠狀／膠囊食品查驗登記上會讓使用者誤以為兩者是
# 同一種登記，因此獨立用一組專屬文案，明確區分：
#   錠狀／膠囊食品查驗登記 ≠ 健康食品許可 ≠ 具有核准保健功效
SUPPLEMENT_REGISTRATION_FOUND_EMOJI = "🟡"
# Answer-First, Compact UX Patch Task A：直接回答「有查到，但這不是健康食品
# 許可」，同一句話內仍保留「不代表已核准保健功效」——這是既有迴歸測試
# （test_registration_supplement_product_wording.py 等）鎖定的安全不變量
# （SupplementProduct 登記 ≠ 健康食品許可 ≠ 已核准保健功效），比起把這句話
# 移到次要說明欄位，直接留在主結論裡更不容易被精簡卡片截斷掉。
SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION = (
    "有查到錠狀／膠囊食品登記紀錄，但這不等於健康食品許可，也不代表已核准保健功效。"
)
SUPPLEMENT_REGISTRATION_FOUND_NEXT_STEP = (
    "如需確認是否具有核准保健功效，請另行查詢是否有健康食品許可證字號，或洽詢廠商確認。"
)

_REGISTRATION_NEXT_STEP_BY_VERIFICATION_STATUS = {
    "official_confirmed": "如仍有疑慮，建議進一步洽詢廠商或衛生福利部食品藥物管理署確認。",
    "local_record_found": "建議至衛生福利部食品藥物管理署官網（https://consumer.fda.gov.tw）自行查詢核可字號，以完成官方資料核對。",
    "confirmation_required": "請提供更完整的品名或包裝照片，或直接洽詢廠商確認是否為同一項產品。",
    "lookup_failed": "建議稍後再試，或直接至衛生福利部食品藥物管理署官網自行查詢。",
    "supplement_registration_found": SUPPLEMENT_REGISTRATION_FOUND_NEXT_STEP,
}


def _identity_reasonably_matches(found_product: dict, other_product: dict) -> bool:
    """判斷兩筆產品紀錄（例如 Supabase 找到的紀錄，與依同一許可證字號向 TFDA
    交叉核對回來的紀錄）是否合理指向同一項產品。

    規則：不得只因文字中都包含某個共同詞彙（例如都有「靈芝」）就視為同一
    產品，因此品名要求一定程度的整體相似度（不是子字串比對），申請商則要求
    正規化後完全相同（比對商業實體是否一致，不接受模糊比對）。
    """
    if not isinstance(found_product, dict) or not isinstance(other_product, dict):
        return False

    found_name = found_product.get("matched_product_name") or found_product.get("product_name") or ""
    other_name = other_product.get("matched_product_name") or other_product.get("product_name") or ""
    found_applicant = found_product.get("matched_applicant") or found_product.get("brand_name") or ""
    other_applicant = other_product.get("matched_applicant") or other_product.get("brand_name") or ""

    name_similarity = _name_similarity_local(
        _normalize_dedupe_text(found_name), _normalize_dedupe_text(other_name)
    )
    applicant_matches = bool(found_applicant) and (
        _normalize_dedupe_text(found_applicant) == _normalize_dedupe_text(other_applicant)
    )
    return name_similarity >= 0.6 and applicant_matches

# 固定的「查詢範圍」說明：本卡只確認健康食品許可證紀錄，不是在判定產品是否合法。
REGISTRATION_QUERY_SCOPE_NOTE = "本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。"

REGISTRATION_SUBSTATUS_LABELS = {
    "found": "已查詢，找到相符紀錄",
    "connected_no_match": "已查詢，未找到相符紀錄",
    "not_connected": "本次查詢未完成",
}


def _source_substatus(attempted_sources: list, source_name: str) -> str | None:
    """從 attempted_sources 逐一找出指定來源（supabase／neo4j／tfda）本次的實際
    狀態（connected_no_match／not_connected），不可以用整體 status 推測各來源
    狀態。找不到對應項目時回傳 None（代表這個來源根本沒有被嘗試到）。
    """
    for entry in attempted_sources or []:
        if entry == source_name:
            return "found"
        prefix = f"{source_name}("
        if entry.startswith(prefix) and entry.endswith(")"):
            return entry[len(prefix):-1]
    return None


# registration_tfda_verification_stage 的原始 status（main.py 的
# _attach_registration_tfda_verification 產生）對應到統一、明確的交叉核對
# 顯示狀態。找不到對應時一律視為 not_attempted（例如沒有許可證字號、
# 或這個 stage 根本沒有被附加）。
_TFDA_CROSS_CHECK_STATUS_BY_RAW_STATUS = {
    "found": "found",
    "not_found_in_tfda": "not_found",
    "lookup_failed": "failed",
    "no_permit_number": "not_attempted",
}

_TFDA_CROSS_CHECK_LABELS = {
    "found": "已核對，找到相符紀錄",
    "not_found": "已核對，未找到相符紀錄",
    "failed": "核對失敗，暫時無法完成確認",
    "not_attempted": "未執行核對",
}


def _derive_tfda_cross_check_status(tfda_verification_stage: dict | None) -> dict:
    """把 registration_tfda_verification_stage 轉成統一的交叉核對顯示狀態。

    優先讀取 main.py 直接附加的 tfda_verification_status／
    tfda_verification_attempted／tfda_verification_mode（新欄位）；
    沒有這些新欄位時（例如測試自行組出的舊格式 stage dict），改依原始
    status 推導，確保新舊格式都能得到一致、正確的結果，不需要另外遷移
    既有測試。

    這裡刻意跟「資料來源摘要」用的 attempted_sources（記錄嚴格查詢鏈本身
    有沒有查過 TFDA）完全分開來源：交叉核對是另一個獨立的查詢動作
    （依許可證字號向 TFDA 查詢），不會、也不應該寫進 attempted_sources。
    """
    tfda_verification_stage = tfda_verification_stage or {}
    raw_status = tfda_verification_stage.get("status")
    status = tfda_verification_stage.get("tfda_verification_status") or _TFDA_CROSS_CHECK_STATUS_BY_RAW_STATUS.get(
        raw_status, "not_attempted"
    )
    attempted = tfda_verification_stage.get("tfda_verification_attempted")
    if attempted is None:
        attempted = status != "not_attempted"
    mode = tfda_verification_stage.get("tfda_verification_mode")
    if mode is None and attempted:
        mode = "official_cache"
    return {
        "tfda_verification_attempted": bool(attempted),
        "tfda_verification_status": status,
        "tfda_verification_mode": mode,
    }


# Product Verification Presentation Cleanup：source_dataset_id → 官方資料集
# 中文名稱對照（真實 production Neo4j 資料已確認的兩種資料集）。查無對照時
# 改用該筆資料本身的 source_type（例如「健康食品（官方核可）」），一律不
# 自行捏造資料集名稱。
SOURCE_DATASET_LABELS = {
    6951: "健康食品資料集",
    9047: "輸入錠狀膠囊狀食品查驗登記資料",
}

# 真的沒有任何可驗證來源時的誠實 fallback 文案（不得顯示 Neo4j／Supabase／
# 「產品資料庫」這類系統儲存技術名稱，也不得顯示 raw attempted_sources）。
NO_VERIFIED_SOURCE_NOTE = "本次尚未取得可驗證的資料來源。"


def build_official_provenance_lines(
    product: dict | None,
    *,
    tfda_cross_check: dict | None = None,
    cache_updated_at: str | None = None,
) -> list[str] | None:
    """依實際找到的產品節點本身攜帶的 source_dataset_id／source_info_id／
    source_type／source_url 組出「衛福部食藥署公開資料」provenance 說明。

    Neo4j 只是目前系統儲存資料的技術實作，不是官方資料來源，使用者端不得
    看到「Neo4j」「Supabase」這類字眼；真正的來源是 source_dataset_id 對應
    的衛福部食藥署公開資料集，這裡直接讀取該筆資料本身已有的 provenance
    欄位（不重新查詢、不改變 retrieval 本身）。

    找不到 source_dataset_id 時（例如這筆資料是透過 TFDA 官方資料快取交叉
    核對取得，本身沒有 Neo4j 資料集 provenance），改用 tfda_cross_check
    （見 _derive_tfda_cross_check_status）組出「TFDA 官方公開資料快取」說明
    ——TFDA 是真實存在的官方機關，不是系統儲存技術名稱，可以讓使用者看到。

    兩者都沒有時回傳 None，由呼叫端改用誠實的 NO_VERIFIED_SOURCE_NOTE，
    不得自行捏造來源。
    """
    if isinstance(product, dict):
        dataset_id = product.get("source_dataset_id")
        if dataset_id is not None:
            # Release Acceptance Fix RA-1 Section 22：Source UI Cleanup——
            # official_dataset／資料集編號／InfoId 是內部技術欄位（backend
            # log／debug 仍完整保留在 product dict 本身，這裡只是不把它們
            # 組進使用者看得到的文字），改用 record_type（TFDA Product
            # Registry Sync 新增欄位，見 R1）判斷是「健康食品許可資料」還是
            # 「錠狀／膠囊食品查驗登記資料」，比舊版硬編碼兩個 dataset_id
            # 數字更通用，未來新的資料集 id 也適用；找不到 record_type 時
            # fallback 回既有 SOURCE_DATASET_LABELS／source_type，維持既有
            # 呼叫端相容。
            record_type = product.get("record_type")
            if record_type == "health_food_permit":
                dataset_label = "健康食品許可資料"
            elif record_type == "tablet_capsule_registration":
                dataset_label = "錠狀／膠囊食品查驗登記資料"
            else:
                dataset_label = SOURCE_DATASET_LABELS.get(dataset_id) or product.get("source_type") or "衛福部食藥署公開資料"
            lines = ["衛生福利部食品藥物管理署（TFDA）", dataset_label]
            official_url = product.get("official_product_url") or product.get("source_url")
            # Final Release Stabilization Section 11：歷史許可資料／狀態
            # 矛盾的官方連結可能已經失效或指向舊資料，不能 primary 說
            # 「查看官方產品頁」（暗示連結本身就是目前有效資料），改成
            # 引導使用者「前往 TFDA 官方查詢」目前狀態，並明確提醒歷史
            # 資料不代表現行許可。
            regulatory_state = resolve_regulatory_evidence_state({"status": "found", "product": product})
            is_historical_or_conflict = regulatory_state in (
                REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD,
                REGULATORY_STATE_STATUS_CONFLICT,
            )
            if official_url:
                if is_historical_or_conflict:
                    lines.append(f"前往 TFDA 官方查詢：{official_url}")
                    lines.append("此連結供重新查詢目前狀態，歷史資料不代表現行許可。")
                else:
                    lines.append(f"查看官方產品頁：{official_url}")
            return lines

    if tfda_cross_check and tfda_cross_check.get("tfda_verification_attempted"):
        status = tfda_cross_check.get("tfda_verification_status")
        label = _TFDA_CROSS_CHECK_LABELS.get(status, "未執行核對")
        lines = [f"TFDA 官方公開資料快取：{label}"]
        if cache_updated_at:
            lines.append(f"快取更新日期：{cache_updated_at}")
        return lines

    return None


def _build_source_detail_note(
    matched_product: dict | None = None,
    *,
    tfda_cross_check: dict | None = None,
    cache_updated_at: str | None = None,
) -> str:
    """組出「資料來源」文字區塊，文字與 conclusion_text 完全獨立，不可以
    互相複製。

    Product Verification Presentation Cleanup：改為直接讀取實際找到的產品
    節點本身的官方 provenance（source_dataset_id 等）或 TFDA 交叉核對結果，
    不再逐一列出 Supabase／Neo4j 各自的內部查詢狀態——那些是系統實作細節，
    不是使用者需要知道的「證據來源」，且舊格式（"supabase"／"neo4j"）已經
    不符合目前 attempted_sources 實際使用的 "neo4j_product"／
    "neo4j_supplement_product" 命名，繼續用舊格式比對只會恆常回報「未執行
    查詢」，與實際查詢結果矛盾。
    """
    lines = build_official_provenance_lines(
        matched_product, tfda_cross_check=tfda_cross_check, cache_updated_at=cache_updated_at
    )
    if lines:
        return "\n".join(lines)
    return NO_VERIFIED_SOURCE_NOTE


def _registration_status_from_stage(product_stage: dict, tfda_verification_stage: dict | None = None) -> dict:
    """依 product_retrieval_stage（以及 registration_query 專用的
    registration_tfda_verification_stage 交叉核對結果）組出登記查詢卡要顯示
    的內容。

    這裡只讀取既有查詢流程已經產生的結果（status／source／product／
    attempted_sources），不重新查詢、不改變 Supabase → Neo4j → TFDA 的順序。

    刻意把「一句話結論」（conclusion_text）、「查詢結果補充說明」
    （result_detail）、「建議下一步」（next_step_note）、「各來源查詢狀態」
    （source_detail_note）拆成互相獨立的欄位，確保 conclusion_text 不會被
    複製進其他說明文字，整張卡片也只會出現一次。
    """
    tfda_verification_stage = tfda_verification_stage or {}
    status = product_stage.get("status")
    attempted_sources = product_stage.get("attempted_sources") or []

    if status == "found":
        product = product_stage.get("product") or {}
        product = product if isinstance(product, dict) else {}
        source = product_stage.get("source")
        certificate_status = product.get("certificate_status")

        # official_confirmed 只能在以下兩種情況成立：
        # (1) TFDA 直接以產品查詢命中；或
        # (2) Supabase／Neo4j 找到有效健康食品許可證後，再以許可證字號查詢
        #     TFDA（見 main.py 的 _attach_registration_tfda_verification），
        #     且身分（品名＋申請商）合理相符。
        # 不得只依 Supabase／Neo4j found 就宣稱「官方登記資料」。
        if source == "tfda":
            verification_status = "official_confirmed"
            matched_product = product
            verification_source_label = "TFDA 公開資料"
            cache_updated_at = product.get("cache_updated_at")
        else:
            tfda_stage_status = tfda_verification_stage.get("status")
            if tfda_stage_status == "found":
                tfda_product = tfda_verification_stage.get("tfda_product") or {}
                if _identity_reasonably_matches(product, tfda_product):
                    verification_status = "official_confirmed"
                    matched_product = tfda_product
                    verification_source_label = "TFDA 公開資料"
                    cache_updated_at = tfda_product.get("cache_updated_at")
                else:
                    # 許可證字號相同，但產品名稱或申請商明顯不符（例如同一家
                    # 公司名下的不同品項），不得提前宣稱有官方許可證。
                    verification_status = "confirmation_required"
                    matched_product = product
                    verification_source_label = "系統資料庫（尚未通過 TFDA 核對）"
                    cache_updated_at = None
            elif tfda_stage_status == "lookup_failed":
                verification_status = "lookup_failed"
                matched_product = product
                verification_source_label = "系統資料庫"
                cache_updated_at = None
            else:
                # no_permit_number／not_found_in_tfda，或這個 stage 完全沒被
                # 附加（防呆，理論上 main.py 一律會附加）。
                verification_status = "local_record_found"
                matched_product = product
                verification_source_label = "系統資料庫"
                cache_updated_at = None

        conclusion_emoji = REGISTRATION_VERIFICATION_EMOJI[verification_status]
        conclusion_text = REGISTRATION_VERIFICATION_MESSAGES[verification_status]

        # record_type=="tablet_capsule_registration"（Neo4j SupplementProduct）
        # 覆蓋成專屬文案（見上方常數說明），不影響 record_type=="health_food_
        # permit"（Neo4j Product，既有五種狀態機完全不變）。
        if product.get("record_type") == "tablet_capsule_registration":
            verification_status = "supplement_registration_found"
            conclusion_emoji = SUPPLEMENT_REGISTRATION_FOUND_EMOJI
            conclusion_text = SUPPLEMENT_REGISTRATION_FOUND_CONCLUSION

        # 只有「衛部健食字……號」／「衛署健食字……號」（含健食規字）格式才可以
        # 標示為健康食品許可證；一般登錄號、資料表流水號都不可以冒充。
        permit_number = matched_product.get("health_food_permit_number") or _extract_health_food_permit_number(
            matched_product.get("license_no")
        )
        permit_text = f"健康食品許可證：{permit_number}" if permit_number else "健康食品許可證：未查到"
        matched_name = (
            matched_product.get("matched_product_name") or matched_product.get("product_name") or "未提供產品名稱"
        )
        matched_applicant = (
            matched_product.get("matched_applicant") or matched_product.get("brand_name") or "未提供申請商"
        )

        # 只要回傳 found（無論哪一種驗證層級），卡片都必須顯示命中身分：完整
        # 產品名稱、申請商、健康食品許可證、驗證來源，不得只靠一個許可證字號
        # 宣稱查詢成功。
        if verification_status == "lookup_failed":
            result_detail = None
        else:
            detail_lines = []
            if certificate_status:
                detail_lines.append(f"證況：{certificate_status}")
            detail_lines.extend(
                [
                    f"查到的產品：{matched_name}",
                    f"申請商：{matched_applicant}",
                    permit_text,
                    f"驗證來源：{verification_source_label}",
                ]
            )
            result_detail = "\n".join(detail_lines)

        if source == "tfda":
            # TFDA 直接命中：本來就是向 TFDA 官方資料快取查詢後得到這筆產品，
            # 不需要另一個獨立的交叉核對 stage，也必須明確標示「已核對、
            # 找到相符紀錄」，避免 official_confirmed 卻搭配
            # tfda_verification_status="not_attempted" 這種矛盾結果。
            cross_check = {
                "tfda_verification_attempted": True,
                "tfda_verification_status": "found",
                "tfda_verification_mode": "official_cache",
            }
        else:
            cross_check = _derive_tfda_cross_check_status(tfda_verification_stage)
        return {
            "conclusion_emoji": conclusion_emoji,
            "conclusion_text": conclusion_text,
            "result_detail": result_detail,
            "next_step_note": _REGISTRATION_NEXT_STEP_BY_VERIFICATION_STATUS.get(verification_status),
            # 這裡刻意優先讀取「原始」product_stage 找到的那筆產品（product），
            # 而不是可能被 TFDA 交叉核對覆蓋過的 matched_product：只要這筆資料
            # 本身就是從 Neo4j Product／SupplementProduct 查到的，就一定帶有
            # source_dataset_id 這個更明確的官方資料集出處，比「TFDA 官方公開
            # 資料快取：已核對」這句籠統說明更有價值，兩者都是誠實、真實查過
            # 的來源，不衝突；product 沒有 source_dataset_id 時（例如本來就是
            # 直接由 TFDA 命中，或走的是舊版 Supabase 案例）才 fallback 改用
            # TFDA 交叉核對狀態。
            "source_detail_note": _build_source_detail_note(
                product, tfda_cross_check=cross_check, cache_updated_at=cache_updated_at
            ),
            "verification_available": verification_status == "official_confirmed",
            "tfda_cache_updated_at": cache_updated_at,
            "registration_verification_status": verification_status,
            "matched_product_name": matched_name,
            "matched_applicant": matched_applicant,
            "health_food_permit_number": permit_number,
            "verification_source_label": verification_source_label,
            "tfda_verification_attempted": cross_check["tfda_verification_attempted"],
            "tfda_verification_status": cross_check["tfda_verification_status"],
            "tfda_verification_mode": cross_check["tfda_verification_mode"],
        }

    if status == "not_found":
        tfda_status = _source_substatus(attempted_sources, "tfda")
        if tfda_status == "not_connected":
            # Product Verification Presentation Cleanup：舊 Supabase 已不是
            # 正式產品資料來源，不得再提及；改讀取實際查詢過的
            # neo4j_product／neo4j_supplement_product 兩個來源狀態，並用
            # 使用者看得懂的登記類別名稱（而不是「Neo4j」這個系統儲存
            # 技術名稱）表達。
            health_food_status = _source_substatus(attempted_sources, "neo4j_product")
            supplement_status = _source_substatus(attempted_sources, "neo4j_supplement_product")
            source_labels = (("健康食品許可資料", health_food_status), ("錠狀／膠囊食品查驗登記資料", supplement_status))
            no_match_labels = [label for label, status_value in source_labels if status_value == "connected_no_match"]
            not_connected_labels = [
                label for label, status_value in source_labels if status_value in {"not_connected", "error", None}
            ]
            sentence_parts = []
            if no_match_labels:
                sentence_parts.append(f"{'、'.join(no_match_labels)}查無相符紀錄")
            if not_connected_labels:
                sentence_parts.append(f"{'、'.join(not_connected_labels)}本次查詢未完成")
            if not sentence_parts:
                sentence_parts.append("本次查詢未完成")

            conclusion_text = (
                f"{'，'.join(sentence_parts)}，且本次無法完成 TFDA 官方資料查詢，"
                "因此暫時無法確認健康食品核可狀態。"
            )
            next_step_note = "建議稍後再試，或直接至衛生福利部食品藥物管理署官網自行查詢。"
            # TFDA（官方核准與否的最終依據）本次沒有真的完成查詢，屬於外部服務
            # 未完成，不可以當成「查無資料」（not_found）。
            verification_status = "lookup_failed"
        else:
            conclusion_text = REGISTRATION_NOT_FOUND_CONCLUSION
            next_step_note = (
                "查無資料的可能原因包含尚未登記健康食品字號、資料庫尚未更新，或本身屬於一般食品（非健康食品）。"
                "建議至衛生福利部食品藥物管理署官網（https://consumer.fda.gov.tw）自行查詢，"
                "或直接洽詢廠商確認相關證明文件。"
            )
            verification_status = "not_found"

        return {
            "conclusion_emoji": "🟡",
            "conclusion_text": conclusion_text,
            "result_detail": None,
            "next_step_note": next_step_note,
            "source_detail_note": _build_source_detail_note(None),
            "verification_available": False,
            "tfda_cache_updated_at": None,
            "registration_verification_status": verification_status,
            "matched_product_name": None,
            "matched_applicant": None,
            "health_food_permit_number": None,
            "verification_source_label": None,
        }

    if status == "unavailable":
        return {
            "conclusion_emoji": REGISTRATION_VERIFICATION_EMOJI["lookup_failed"],
            "conclusion_text": REGISTRATION_VERIFICATION_MESSAGES["lookup_failed"],
            "result_detail": None,
            "next_step_note": _REGISTRATION_NEXT_STEP_BY_VERIFICATION_STATUS["lookup_failed"],
            "source_detail_note": _build_source_detail_note(None),
            "verification_available": False,
            "tfda_cache_updated_at": None,
            "registration_verification_status": "lookup_failed",
            "matched_product_name": None,
            "matched_applicant": None,
            "health_food_permit_number": None,
            "verification_source_label": None,
        }

    # status == "skipped"（沒有辨識到品牌或產品名稱，未執行查詢）或其他未預期狀態
    return {
        "conclusion_emoji": "⚪",
        "conclusion_text": "本次未辨識出明確的品牌或產品名稱。",
        "result_detail": None,
        "next_step_note": "請提供完整的品牌與產品名稱，或更清楚的照片，以便查詢官方登記資料。",
        "source_detail_note": _build_source_detail_note(None),
        "verification_available": False,
        "tfda_cache_updated_at": None,
        "registration_verification_status": "not_found",
        "matched_product_name": None,
        "matched_applicant": None,
        "health_food_permit_number": None,
        "verification_source_label": None,
    }


# registration_query 專用：語意萃取沒有辨識出品牌／品名（product_retrieval_stage
# 因此變成 skipped）時，把原始問句中常見的「查詢語氣」詞彙移除，剩下的文字才有
# 可能是實際的品牌／產品名稱，可以再試一次既有的 Supabase→Neo4j→TFDA 查詢流程，
# 而不是直接放棄查詢。固定把剩餘文字整段當作 product_name 查詢，不可以自行拆解
# 或猜測「哪一段是品牌、哪一段是產品名稱」，避免捏造品牌。
REGISTRATION_FALLBACK_STRIP_PHRASES = [
    "有登記合法嗎", "有登記嗎", "有許可證嗎", "有核可嗎",
    "是否合法", "合法嗎", "有登記", "登記", "許可證", "核可", "嗎",
]


def derive_registration_fallback_product_query(pipeline_result: dict) -> str:
    """從原始問句移除查詢語氣詞彙，回傳剩餘文字作為 fallback_product_query。

    剩餘文字整段清理後才會啟用；這是「完整品名 fallback」的輸入，呼叫端
    （main.py 的 _attach_registration_fallback_retrieval）只在既有嚴格結構化
    查詢（strict structured search，使用語意萃取的 brand_name／product_name）
    沒有結果（status 為 skipped 或 not_found）時才會呼叫這裡，不影響已經找到
    唯一且身分合理產品的既有流程。

    Answer-First, Compact UX Patch Task L 唯讀稽核發現的既有缺陷：
    _extract_original_text() 只讀 original_input.text／url，speech（語音）
    這個 input_type 的 original_input 只有 audio_path，沒有文字欄位，導致
    這裡對語音輸入永遠回傳空字串——不只是語音候選建議功能用不到，既有的
    「完整品名 fallback」重試機制本身，對語音輸入也一直是靜默失效的
    （從來沒有真的重試過）。這裡補上 fallback：找不到 original_input 文字
    時，改用 tool_stage.analysis_text（STT／OCR／網頁擷取後的純文字，
    research_pipeline 統一 schema，所有 input_type 都會填），純粹是把既有
    行為擴大到本來就該涵蓋、但實際上從未真正執行過的語音情境，不改變既有
    文字輸入的行為（文字輸入 original_input.text 本來就有值，不會走到這個
    fallback）。
    """
    cleaned = _extract_original_text(pipeline_result)
    if not cleaned:
        analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text")
        if isinstance(analysis_text, str):
            cleaned = analysis_text.strip()
    for phrase in REGISTRATION_FALLBACK_STRIP_PHRASES:
        cleaned = cleaned.replace(phrase, "")
    return cleaned.strip()


def classify_registration_fallback_match(fallback_product_query: str, retrieval_result: dict) -> dict:
    """依「完整品名 fallback」重新查詢後的候選清單，判斷這是不是精確命中。

    純邏輯函式，不重新查詢、不修改任何輸入，只依既有查詢結果（含所有候選，
    不只是被排序在最前面的那一筆）做分類，避免品牌不確定就誤排除完整品名
    精確相符的產品，也避免只因通用詞彙重疊（例如都含「靈芝」）就誤判為
    精確命中：

    - "exact"：正規化後的完整產品名稱與 fallback_product_query 完全相同，
      且只有唯一一筆這樣的候選。
    - "ambiguous"：有候選，但沒有唯一一筆完全相同名稱的候選（可能是多筆
      相似候選，也可能只有通用詞彙部分相符），必須交由使用者確認，
      不可以自行擇一或宣稱官方核可。
    - "none"：完全沒有任何候選。
    """
    normalized_query = _normalize_dedupe_text(fallback_product_query)
    candidates = retrieval_result.get("candidates") if isinstance(retrieval_result, dict) else None
    candidates = [c for c in candidates if isinstance(c, dict)] if isinstance(candidates, list) else []

    if not candidates or not normalized_query:
        return {"match_kind": "none", "matched_product": None}

    exact_matches = [
        candidate
        for candidate in candidates
        if _normalize_dedupe_text(
            candidate.get("matched_product_name") or candidate.get("product_name")
        )
        == normalized_query
    ]

    if len(exact_matches) == 1:
        return {"match_kind": "exact", "matched_product": exact_matches[0]}

    # 多筆完全同名候選，或完全沒有精確相符（僅通用詞彙／部分相似）：都必須
    # 交由使用者確認，不得自行擇一，也不得宣稱官方核可。
    return {"match_kind": "ambiguous", "matched_product": None}


def generate_registration_report(pipeline_result: dict) -> dict:
    semantic_source = _extract_semantic_source(pipeline_result)
    label_info = _extract_label_information(semantic_source)
    original_text = _extract_original_text(pipeline_result)
    product_stage = _extract_product_retrieval_stage(pipeline_result)

    # 從原文中偵測疑似字號文字僅作為輔助資訊（使用者輸入內容本身寫了什麼），
    # 不影響官方查證狀態的判斷，官方查證狀態一律以 product_retrieval_stage 為準。
    import re

    license_pattern = re.compile(
        r"(衛署|衛部|衛福部)?\s*(食字|健食字|健食規|藥製字)?第?\s*[A-Za-z0-9\-]{4,}\s*號"
    )
    match = license_pattern.search(original_text or "")
    detected_license_text = match.group(0) if match else None

    raw_manufacturer = label_info.get("manufacturer")
    contact = label_info.get("contact_info") or {}
    raw_address = contact.get("address") if isinstance(contact, dict) else None
    has_manufacturer_info = bool(raw_manufacturer or raw_address)

    # registration_query 專用的 TFDA 交叉核對結果（由 main.py 的
    # _attach_registration_tfda_verification 附加；只在 Supabase／Neo4j found
    # 時才會嘗試核對，TFDA 直接命中或本來就查無資料時不會有這個 stage）。
    tfda_verification_stage = pipeline_result.get("registration_tfda_verification_stage") or {}
    status_info = _registration_status_from_stage(product_stage, tfda_verification_stage)

    # registration_fallback_stage 由 main.py 的 _attach_registration_fallback_retrieval
    # 附加，只在既有嚴格結構化查詢（strict structured search）沒有結果時才會
    # 存在。match_kind == "ambiguous" 代表完整品名 fallback 找到候選，但沒有
    # 唯一一筆完全相符的品名（可能是多筆相似候選，也可能只有通用詞彙部分
    # 相符），必須直接覆蓋為 confirmation_required，不得沿用 not_found／found
    # 分支的結論文字，也不得讓 TFDA 交叉核對結果（若剛好存在）誤導使用者。
    fallback_stage = pipeline_result.get("registration_fallback_stage") or {}
    if fallback_stage.get("match_kind") == "ambiguous":
        status_info = {
            "conclusion_emoji": REGISTRATION_VERIFICATION_EMOJI["confirmation_required"],
            "conclusion_text": REGISTRATION_VERIFICATION_MESSAGES["confirmation_required"],
            "result_detail": None,
            "next_step_note": _REGISTRATION_NEXT_STEP_BY_VERIFICATION_STATUS["confirmation_required"],
            "source_detail_note": status_info.get("source_detail_note"),
            "verification_available": False,
            "tfda_cache_updated_at": None,
            "registration_verification_status": "confirmation_required",
            "matched_product_name": None,
            "matched_applicant": None,
            "health_food_permit_number": None,
            "verification_source_label": None,
        }

    # 使用者輸入的產品名稱（供卡片同時顯示「使用者輸入名稱」與「查到的完整
    # 產品名稱」比對，讓使用者自行判斷是否為同一項產品）。
    user_input_name = (
        (product_stage.get("query") or {}).get("product_name")
        or label_info.get("product_name")
        or None
    )

    # 除錯／測試專用欄位（規則七）：不必全部顯示在 Flex，但要讓測試與後續
    # 除錯能追蹤這次到底是走既有嚴格結構化查詢，還是完整品名 fallback。
    # 有 fallback_stage 時，一律以它當下捕捉到的「原始語意萃取結果」為準
    # （即使是 None 也要如實反映，例如 GPT 完全沒抽出品牌／品名的情境），
    # 不可以誤用 fallback 查詢覆蓋後的 product_retrieval_stage.query 當作
    # 「GPT 萃取結果」，那是 fallback_product_query，不是原始萃取值。
    if fallback_stage:
        extracted_brand_name = fallback_stage.get("extracted_brand_name")
        extracted_product_name = fallback_stage.get("extracted_product_name")
    else:
        extracted_brand_name = (product_stage.get("query") or {}).get("brand_name")
        extracted_product_name = (product_stage.get("query") or {}).get("product_name")

    tfda_product_for_debug = tfda_verification_stage.get("tfda_product") or {}

    input_type = _extract_input_type(pipeline_result)
    return {
        "title": "健康食品許可證查詢",
        "input_type": input_type,
        "conclusion_emoji": status_info["conclusion_emoji"],
        "conclusion_text": status_info["conclusion_text"],
        "result_detail": status_info["result_detail"],
        "query_scope_note": REGISTRATION_QUERY_SCOPE_NOTE,
        "next_step_note": status_info["next_step_note"],
        "source_detail_note": status_info["source_detail_note"],
        "detected_license_text": detected_license_text,
        "manufacturer": raw_manufacturer or "未提供製造商資訊",
        "manufacturer_address": raw_address or "未提供地址資訊",
        "has_manufacturer_info": has_manufacturer_info,
        "verification_available": status_info["verification_available"],
        "tfda_cache_updated_at": status_info.get("tfda_cache_updated_at"),
        "health_food_permit_number": status_info.get("health_food_permit_number"),
        "registration_verification_status": status_info.get("registration_verification_status"),
        "matched_product_name": status_info.get("matched_product_name"),
        "matched_applicant": status_info.get("matched_applicant"),
        "verification_source_label": status_info.get("verification_source_label"),
        "user_input_name": user_input_name,
        "is_exact_match": status_info.get("registration_verification_status") == "official_confirmed",
        # 除錯／測試專用欄位（規則七），不必全部顯示在 Flex。
        "registration_query_strategy": fallback_stage.get("strategy", "structured") if fallback_stage else "structured",
        "fallback_product_query": fallback_stage.get("fallback_product_query"),
        "extracted_brand_name": extracted_brand_name,
        "extracted_product_name": extracted_product_name,
        "matched_permit_number": status_info.get("health_food_permit_number"),
        "tfda_matched_product_name": (
            tfda_product_for_debug.get("matched_product_name") or tfda_product_for_debug.get("product_name")
        ),
        "tfda_matched_applicant": (
            tfda_product_for_debug.get("matched_applicant") or tfda_product_for_debug.get("brand_name")
        ),
        "tfda_matched_permit_number": (
            tfda_product_for_debug.get("health_food_permit_number") or tfda_verification_stage.get("permit_number")
        ),
        # TFDA 交叉核對狀態（規則一）：畫面與測試都必須能明確分辨「已核對、
        # 找到相符紀錄」「已核對、未找到」「核對失敗」「未執行核對」，不可以
        # 用 attempted_sources（嚴格查詢鏈本身有沒有查過 TFDA）來推測交叉核對
        # 有沒有執行過，兩者是不同的查詢動作。
        "tfda_verification_attempted": status_info.get("tfda_verification_attempted", False),
        "tfda_verification_status": status_info.get("tfda_verification_status", "not_attempted"),
        "tfda_verification_mode": status_info.get("tfda_verification_mode"),
    }


# ---------------------------------------------------------------------------
# C. 成分／功效查詢卡 (ingredient_query)
# ---------------------------------------------------------------------------

# 查無資料時「成分列表」固定顯示的訊息（只顯示這一則，不與舊的
# 「本次未能辨識出明確的成分列表」文字混用）。
INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE = "目前未取得可驗證的成分資料。"

# 語意萃取有時會把使用者自己的提問（例如「這個產品有哪些成分」）誤判成一筆
# 宣稱，claimed_effect 變成「成分詢問」這種描述使用者意圖的文字，不是產品
# 真正的功效宣稱，不可以顯示在「宣稱功效」區塊。
_INGREDIENT_QUERY_INTENT_KEYWORDS = ["詢問", "查詢", "提問", "訊問"]


def _is_user_intent_claim(claim: dict, claimed_effect: str) -> bool:
    if not isinstance(claim, dict):
        return False
    if str(claim.get("claim_category")) == "unknown":
        return True
    return any(keyword in claimed_effect for keyword in _INGREDIENT_QUERY_INTENT_KEYWORDS)


# 健康食品許可證字號格式：僅接受「衛部/衛署」+「健食字」或「健食規字」+
# 「第…號」，一般食品登錄號、資料表流水號、stable_id 都不符合這個格式。
# 與 knowledge_retrieval 三個 adapter 裡的同名函式邏輯一致（本專案 adapter／
# report_agent 之間不互相 import，是既有慣例），比對前先收攏所有空白
# （含全形空白），允許「第」與字號之間、字號與「號」之間有任意空白。
_HEALTH_FOOD_PERMIT_PATTERN = re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$")


def _extract_health_food_permit_number(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("　", "")
    text = re.sub(r"\s+", "", text)
    if _HEALTH_FOOD_PERMIT_PATTERN.match(text):
        return text
    return None


def _stable_id_identifier(stable_id: str) -> str | None:
    """從 stable_id（格式固定為 "{source}:{opaque_id}"，opaque_id 本身可能再含
    ":"，例如 "supabase:info_health_food:衛部健食字第A00458號"）取出最後一段
    識別碼，用來判斷是否為健康食品許可證字號、或作為候選去重的輔助鍵。
    """
    if not stable_id or ":" not in stable_id:
        return None
    return stable_id.rpartition(":")[2] or None


# 常見不影響識別的符號（含全形／半形標點與 ®、™ 等商標符號），候選去重比對
# 時要先拿掉，避免同一產品因為多打／少打一個符號被誤判成兩筆不同的候選。
_CANDIDATE_TEXT_NOISE_PATTERN = re.compile(
    r"[®™©·・、，,。.\-_/\\|()（）\[\]【】\"'　]+"
)


def _normalize_dedupe_text(value: Any) -> str:
    """候選去重用的文字正規化：Unicode NFKC（統一全形／半形）、去除換行與
    Tab、去除常見中英文標點與 ®／™ 等符號、收攏多餘空白、頭尾空白與大小寫。
    """
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\t", " ")
    text = _CANDIDATE_TEXT_NOISE_PATTERN.sub("", text)
    text = re.sub(r"\s+", "", text)
    return text.strip().lower()


def _name_similarity_local(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


_CANDIDATE_SOURCE_PRIORITY = {"tfda": 3, "supabase": 2, "neo4j": 1}


def _candidate_dedupe_key(candidate: dict) -> tuple:
    """候選去重鍵，依優先順序：
    a. 有有效健康食品許可證字號：用許可證字號。
    b. 沒有許可證、但有申請商／品牌資訊：正規化品名＋正規化申請商。
    c. 連申請商／品牌都沒有：只能用正規化品名本身。
    """
    identifier = _stable_id_identifier(candidate.get("stable_id") or "")
    permit_number = _extract_health_food_permit_number(identifier)
    if permit_number:
        return ("permit", permit_number)

    normalized_name = _normalize_dedupe_text(candidate.get("name"))
    normalized_applicant = _normalize_dedupe_text(candidate.get("brand_or_applicant"))
    if normalized_applicant:
        return ("name_applicant", normalized_name, normalized_applicant)
    return ("name_only", normalized_name)


def _candidate_best_score(
    candidate: dict, query_product_name: str | None, query_brand_name: str | None
) -> tuple:
    """同一去重群組裡，挑選「最佳候選」的排序依據（依優先順序）：
    有有效許可證 > 品名與使用者查詢相似度較高 > 品牌相符 > 申請商資訊較完整 >
    產品欄位較完整 > 來源優先順序（TFDA > Supabase > Neo4j）。
    """
    identifier = _stable_id_identifier(candidate.get("stable_id") or "")
    has_permit = bool(_extract_health_food_permit_number(identifier))
    name = str(candidate.get("name") or "")
    brand_or_applicant = str(candidate.get("brand_or_applicant") or "")
    similarity = _name_similarity_local(query_product_name, name)
    brand_matches = bool(
        query_brand_name
        and _normalize_dedupe_text(brand_or_applicant) == _normalize_dedupe_text(query_brand_name)
    )
    return (
        1 if has_permit else 0,
        round(similarity, 4),
        1 if brand_matches else 0,
        len(brand_or_applicant.strip()),
        len(name.strip()),
        _CANDIDATE_SOURCE_PRIORITY.get(candidate.get("source"), 0),
    )


def _dedupe_candidate_products(
    candidates: list, query_product_name: str | None = None, query_brand_name: str | None = None
) -> list[dict]:
    """候選產品去重：同一健康食品許可證字號視為同一筆；沒有許可證字號時，
    改用「正規化品名＋正規化申請商（或品牌）」去重。同一去重群組只保留
    「最佳候選」一筆（見 _candidate_best_score），不合併不同候選的成分等
    資料，保留該候選原本的 stable_id，不改變 postback 格式。
    """
    groups: dict[tuple, list[dict]] = {}
    order: list[tuple] = []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        key = _candidate_dedupe_key(candidate)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(candidate)

    deduped: list[dict] = []
    for key in order:
        group = groups[key]
        best = max(
            group,
            key=lambda c: _candidate_best_score(c, query_product_name, query_brand_name),
        )
        deduped.append(best)
    return deduped


def _resolve_brand_and_applicant(found_product: dict) -> tuple[str | None, str | None]:
    """從精確查到的產品紀錄分別解析出「可信的品牌」與「申請商／公司」，不得
    把 applicant/company 自動當作品牌顯示（規則一）。

    部分資料表（例如 food_registration_records_23／24 這類一般食品登記，
    本來就沒有獨立的品牌欄位）的 adapter 只能把申請商名稱一併填進
    brand_name，導致畫面誤把「大研生醫國際股份有限公司」這種申請商全銜
    標示成「品牌」。規則：只有 brand_name 正規化後與申請商／製造商不同，
    才視為可信的品牌值，可以顯示「品牌」；如果兩者正規化後相同，視為沒有
    可信的品牌值，只顯示「申請商」，不得同時顯示成品牌又顯示成申請商。
    """
    raw_brand = found_product.get("brand_name")
    raw_brand = raw_brand.strip() if isinstance(raw_brand, str) else None

    applicant = found_product.get("matched_applicant") or found_product.get("manufacturer")
    applicant = applicant.strip() if isinstance(applicant, str) else None

    normalized_brand = _normalize_dedupe_text(raw_brand)
    normalized_applicant = _normalize_dedupe_text(applicant)

    trusted_brand = None
    if raw_brand and (not normalized_applicant or normalized_brand != normalized_applicant):
        trusted_brand = raw_brand

    return trusted_brand, (applicant or None)


def classify_ingredient_enrichment_match(
    permit_number: str | None,
    product_name: str | None,
    applicant: str | None,
    retrieval_result: dict,
) -> dict:
    """判斷「同一產品身分」補充查詢（規則四）的候選清單裡，有沒有一筆紀錄
    可以合理視為同一項產品、且帶有可驗證成分，用來補充
    exact_found_without_ingredients 狀態缺少的成分資料。

    純邏輯函式，不重新查詢；只接受兩種身分匹配基準（依優先序），且候選
    本身必須帶有非空 ingredients 才算「找到」：
    1. "permit_number"：健康食品許可證字號完全相同。
    2. "exact_name_applicant"：normalized product_name 與 normalized
       申請商／品牌都完全相同。
    不得使用同品牌、部分相似品名、相似候選排序等寬鬆條件，避免把「日本
    大研頂級魚油軟膠囊」的成分套給「大研德國極品魚油軟膠囊」。
    """
    candidates = retrieval_result.get("candidates") if isinstance(retrieval_result, dict) else None
    candidates = [c for c in candidates if isinstance(c, dict)] if isinstance(candidates, list) else []

    if permit_number:
        for candidate in candidates:
            candidate_permit = candidate.get("health_food_permit_number")
            if candidate_permit and candidate_permit == permit_number and candidate.get("ingredients"):
                return {"match_basis": "permit_number", "matched_product": candidate}

    if product_name and applicant:
        normalized_name = _normalize_dedupe_text(product_name)
        normalized_applicant = _normalize_dedupe_text(applicant)
        for candidate in candidates:
            candidate_name = candidate.get("matched_product_name") or candidate.get("product_name")
            candidate_applicant = candidate.get("matched_applicant") or candidate.get("brand_name")
            if (
                _normalize_dedupe_text(candidate_name) == normalized_name
                and _normalize_dedupe_text(candidate_applicant) == normalized_applicant
                and candidate.get("ingredients")
            ):
                return {"match_basis": "exact_name_applicant", "matched_product": candidate}

    return {"match_basis": None, "matched_product": None}


_OFFICIAL_COMPONENT_AMOUNT_PATTERN = re.compile(r"^([A-Za-z]+)\s+([\d.]+)\s*~\s*([\d.]+)\s*(\S+)$")
_OFFICIAL_COMPONENT_LEADING_CODE_PATTERN = re.compile(r"^([A-Za-z]+)\b")
_OFFICIAL_COMPONENT_NAME_PORTION_PATTERN = re.compile(r"^(.*?)(?=\d)")

_OFFICIAL_COMPONENT_UNKNOWN_DESCRIPTION = "目前系統尚未收錄此成分的中文白話說明。"


def _parse_official_component_amount(raw_text: str) -> dict | None:
    """解析 TFDA「保健功效相關成分」欄位裡單一原始文字（例如「EPA 391 ~ 529
    mg/g」），拆出成分代碼與含量範圍。只支援「代碼 數字 ~ 數字 mg/g」這種
    固定格式（截止時間接近，本輪不擴大支援範圍，見規則六），格式不符就
    回傳 None，呼叫端改用原始文字 raw fallback，不自行猜測或硬套格式。
    """
    if not raw_text:
        return None
    match = _OFFICIAL_COMPONENT_AMOUNT_PATTERN.match(str(raw_text).strip())
    if not match:
        return None
    code, amount_min_text, amount_max_text, unit = match.groups()

    def _to_number(text: str):
        return float(text) if "." in text else int(text)

    return {
        "code": code.upper(),
        "raw_amount_text": f"{amount_min_text} ~ {amount_max_text} {unit}",
        "amount_min": _to_number(amount_min_text),
        "amount_max": _to_number(amount_max_text),
        "amount_unit": unit,
    }


def _format_official_component_display_amount(amount_min, amount_max, amount_unit: str) -> str:
    """把「每公克含量」轉成長輩看得懂的中文敘述。規則六／十：不得把 mg/g
    轉換成「每顆」「每粒」「每份」「每日建議量」，因為原始資料本來就是
    「每公克」為單位，不是每顆膠囊或每份的含量，轉換成那些單位會是捏造
    換算；除了「數字範圍 + mg/g」以外的格式一律用 raw fallback，不擴大
    支援範圍。
    """
    def _fmt(value) -> str:
        return str(int(value)) if float(value).is_integer() else str(value)

    unit_label = "毫克" if amount_unit == "mg/g" else amount_unit
    return f"每公克約含 {_fmt(amount_min)}～{_fmt(amount_max)} {unit_label}"


def _extract_official_component_leading_code(raw_text: str) -> str | None:
    """從原始文字開頭擷取可能的成分代碼（例如「EPA 不少於 391 mg/g」→
    "EPA"），只用來嘗試查表，不代表這就是「正確答案」；查無受控對照時
    完全不影響是否顯示這筆官方成分（規則二：glossary 只能提供額外的中文
    名稱／英文全名／長輩友善說明，不能決定該官方成分是否存在）。
    """
    if not raw_text:
        return None
    match = _OFFICIAL_COMPONENT_LEADING_CODE_PATTERN.match(str(raw_text).strip())
    return match.group(1).upper() if match else None


def _extract_official_component_name_portion(raw_text: str) -> str:
    """glossary 查無對照時，嘗試從原始文字裡取出「數字含量之前」的名稱片段
    當作顯示名稱（例如「未知官方成分 X 20 mg」→「未知官方成分 X」）；找不到
    數字就整段原始文字都當作名稱，不得因此漏掉官方原始內容。
    """
    text = str(raw_text or "").strip()
    if not text:
        return text
    match = _OFFICIAL_COMPONENT_NAME_PORTION_PATTERN.match(text)
    portion = match.group(1).strip() if match else ""
    return portion or text


def build_official_component_items(
    raw_component_texts: list[str], source: str, source_url: str | None
) -> list[dict]:
    """把 TFDA「保健功效相關成分」原始文字（例如 ["EPA 391 ~ 529 mg/g",
    "DHA 259 ~ 351 mg/g"]）轉成 official_component_items。

    核心規則（P0 修正）：只要 TFDA 精確命中的同一產品紀錄中，「保健功效
    相關成分」存在非空內容，就必須保留並顯示，不得因為 glossary 查無對照、
    含量格式解析失敗、單位不認識、不是範圍數值、中文說明尚未收錄而刪除
    整筆官方成分——glossary 只能提供額外的中文名稱／英文全名／長輩友善
    說明，不能決定該官方成分是否存在。

    三層顯示策略：
    1. 已知成分（glossary 命中）且含量格式可解析：顯示長輩友善名稱＋
       「每公克約含...」含量敘述＋glossary 說明。
    2. 已知成分但含量格式無法標準化：顯示長輩友善名稱＋
       「官方資料：{原始文字}」＋glossary 說明，不自行換算、不丟棄原始內容。
    3. 完全查無 glossary 對照：顯示（盡力擷取的）原始名稱片段＋
       「官方資料：{原始文字}」＋「目前系統尚未收錄此成分的中文白話說明。」，
       不得由 LLM 自動生成說明、不得猜測中文名稱或用途。
    """
    items = []
    for raw_text in raw_component_texts or []:
        raw_component_text = str(raw_text).strip() if raw_text else ""
        if not raw_component_text:
            continue

        parsed = _parse_official_component_amount(raw_component_text)
        code = parsed["code"] if parsed else _extract_official_component_leading_code(raw_component_text)
        glossary_entry = lookup_official_component(code) if code else None

        if glossary_entry:
            zh_name = glossary_entry["zh_name"]
            english_name = glossary_entry["english_name"]
            display_name = glossary_entry["display_name"]
            plain_description = glossary_entry["plain_description"]
            elder_friendly_description = glossary_entry["elder_friendly_description"]
            description_status = "controlled_glossary"
        else:
            zh_name = None
            english_name = None
            display_name = _extract_official_component_name_portion(raw_component_text)
            plain_description = ""
            elder_friendly_description = _OFFICIAL_COMPONENT_UNKNOWN_DESCRIPTION
            description_status = "not_available"

        if parsed:
            raw_amount_text = parsed["raw_amount_text"]
            display_amount = _format_official_component_display_amount(
                parsed["amount_min"], parsed["amount_max"], parsed["amount_unit"]
            )
            amount_parse_status = "parsed"
        else:
            raw_amount_text = None
            display_amount = f"官方資料：{raw_component_text}"
            amount_parse_status = "raw_fallback"

        items.append(
            {
                "code": code,
                "zh_name": zh_name,
                "english_name": english_name,
                "display_name": display_name,
                "raw_component_text": raw_component_text,
                "raw_component_name": code,
                "raw_amount_text": raw_amount_text,
                "display_amount": display_amount,
                "plain_description": plain_description,
                "elder_friendly_description": elder_friendly_description,
                "description_status": description_status,
                "amount_parse_status": amount_parse_status,
                "source": source,
                "source_url": source_url,
                "data_scope": "health_effect_related_components",
            }
        )
    return items


def _build_ingredient_items(raw_ingredients: list[str], source_type: str) -> list[dict]:
    """把資料庫查到的原始成分名稱轉成顯示層用的結構（見 ingredient_glossary.py）。

    只負責查表與組資料，不自行猜測翻譯、分類或功效說明；查無受控對照時
    zh_name 為 None、role_type 為 "unknown"、plain_description 為空字串。
    """
    items = []
    for raw_name in raw_ingredients:
        zh_name, role_type, plain_description = lookup_ingredient(raw_name)
        items.append(
            {
                "raw_name": raw_name,
                "zh_name": zh_name,
                "role_type": role_type,
                "plain_description": plain_description,
                "source_type": source_type,
            }
        )
    return items


def _derive_context_aware_insufficient_data_guidance(
    input_type: str, has_ocr_ingredient_hint: bool
) -> dict:
    """規則十五／十六：確認產品但查無任何可確認成分（含 TFDA／Neo4j 補查後
    仍然沒有）、或完全查無產品時的「下一步」建議，必須依輸入情境判斷，不得
    固定要求拍攝包裝背面，不得假設使用者手邊有實體產品，照片只能是選擇性
    補充方式之一。

    - 圖片輸入、且既有 OCR／Vision 已辨識出成分標示內容（情境 C）：不得再次
      要求拍攝成分表，改提示已使用既有辨識結果，如需進一步確認可提供官方
      識別資訊。
    - 圖片輸入、但只看得到正面（沒有成分標示內容，情境 B）：這裡才可以
      自然建議補拍背面，但仍要同時保留其他輸入方式，不能只有這一個選項。
    - 純文字（或語音／連結等非圖片輸入，情境 A）：不得假設使用者手邊有
      實體產品，不得直接命令拍照；改提供完整品名、許可證字號、資料來源等
      多種替代方式，照片只能是其中「若之後手邊有產品」的順帶選項。
    """
    if input_type == "image" and has_ocr_ingredient_hint:
        return {
            "scenario": "image_with_label",
            "recommendations": [
                "已使用包裝標示辨識結果供您參考，如需進一步確認，可提供完整品名或健康食品許可證字號。",
            ],
        }
    if input_type == "image":
        return {
            "scenario": "image_front_only",
            "recommendations": [
                "目前從這張照片與可查詢資料中，還無法確認完整成分。若方便，可再提供包裝背面的原料或成分標示。",
                "也可以提供完整品名或健康食品許可證字號，讓系統進一步確認。",
            ],
        }
    return {
        "scenario": "text_only",
        "recommendations": [
            "您可以提供更完整的產品名稱、許可證字號或產品資料來源，讓系統進一步確認。"
            "若之後手邊有產品，也可以傳送包裝上的成分標示照片。",
        ],
    }


# ---------------------------------------------------------------------------
# Phase 2：effect_query（功效查詢）專用 Reporter。
#
# 刻意不共用 generate_ingredient_report()：那個函式同時服務
# ingredient_query／usage_query／general_knowledge_query，是「注意事項優先」
# 的呈現邏輯；effect_query 必須是「功效優先」，兩種邏輯糾纏在一起會讓日後
# 修改互相影響，因此獨立成一個新函式（見 Phase 2 Task 0 最小修改原則：
# 只新增，不重構既有共用卡片）。
#
# Effect 主答案只能來自 main.py 附加的 ingredient_effect_retrieval_stage
# （Neo4j (:Ingredient)-[:HAS_EFFECT]->(:Effect) 唯讀查詢結果），
# Interaction／caution 只能作為「補充注意事項」，不得反過來取代 Effect 答案。
# ---------------------------------------------------------------------------

# Answer-First, Compact UX Patch Task E／F：Ingredient HAS_EFFECT provenance
# guard。最新 provenance audit 已確認：HAS_EFFECT 這批資料原始建立來源是
# 功效.csv，可以逐列追溯到原始 CSV row，但原始 CSV 本身沒有 source_url、
# 沒有 reference／evidence 欄位、沒有標註官方發布單位，也沒有跟其他來源
# 交叉驗證過。因此這批資料現階段只能誠實稱為「系統知識庫收錄的成分作用
# 整理」，不得使用「官方功效」「官方驗證」「官方資料顯示」「已驗證的功效」
# 「可驗證的功效資料」「研究證實」這類字眼描述 HAS_EFFECT——那些字眼只有
# Product→CLAIMS_EFFECT（來自健康食品許可資料）才可以用，見 generate_registration_report()
# 完全不同的一套文案，兩者不得混用。「知識圖譜」是資料庫技術實作名稱
# （呼應 Product Verification Presentation Cleanup 對 Neo4j／Supabase 的
# 同一原則），user-facing 文字一律改講「系統知識庫」。
EFFECT_NOT_FOUND_NOTE = "這不代表此成分沒有其他作用，而是目前系統資料仍有限。"
EFFECT_UNAVAILABLE_MESSAGE = "目前暫時無法取得成分作用資料，請稍後再試。"
EFFECT_SCOPE_NOTE = (
    "以上為目前系統知識庫收錄的成分作用整理，僅供一般資訊參考，"
    "不代表官方核准功效或醫療證據。"
)
# Professor Release A2 Task 15／16：唯讀 provenance 盤點發現目前 production
# HAS_EFFECT 關係「多數」source_type／source_url 是空字串（沿用 CSV 匯入時
# 未逐筆附來源的既有狀態），但「少數」（例如手動補充的 web_research 項目）
# 確實有真實的 source_type／source_url。舊版固定寫死「系統整理資料：
# 功效.csv」對所有 Effect 一視同仁是不準確的——這裡改成不指名具體檔案的
# 保守版通用說明，只有 find_ingredient_effects() 實際查到某筆關係有真實
# source_url 時，才額外列出該筆的真實來源（見 _build_effect_source_note()）。
EFFECT_SOURCE_NOTE = "系統整理資料；原始資料未附逐筆文獻來源。"


def _build_effect_source_note(effects: list[dict]) -> str:
    """Task 16／Round B.2.5：依這次實際查到的 effects（每筆可能帶
    source_type／source_url，見 neo4j_adapter.find_ingredient_effects()）
    組出誠實的來源說明。

    沒有任何一筆有真實 source_url 時，只顯示保守通用說明；有的話，額外
    列出「哪些項目已標明實際來源」，不得對沒有真實來源的項目也宣稱有
    逐筆文獻來源。

    Round B.2.5：真實 LINE E2E 發現，多個 effect 共用同一個 source_url 時
    （例如「葉黃素」的 3 項作用都來自同一篇臺大醫院健康電子報網頁），舊版
    逐筆列出會讓同一個網址在 Flex 裡重複顯示 3 次。這裡改成先依
    source_url 分組，同一個網址只顯示一次，並列出這個來源涵蓋了哪幾項
    作用；來源名稱只用網址本身的網域（urlparse().netloc），不臆造
    出版者中文名稱（例如不寫死「臺大醫院」），避免顯示未經確認的
    publisher 資訊。
    """
    sourced = [
        item for item in effects
        if isinstance(item, dict) and item.get("name") and item.get("source_url")
    ]
    if not sourced:
        return EFFECT_SOURCE_NOTE

    grouped_names_by_url: dict[str, list[str]] = {}
    url_order: list[str] = []
    for item in sourced:
        url = item["source_url"]
        name = item["name"]
        if url not in grouped_names_by_url:
            grouped_names_by_url[url] = []
            url_order.append(url)
        if name not in grouped_names_by_url[url]:
            grouped_names_by_url[url].append(name)

    lines = [EFFECT_SOURCE_NOTE, "其中以下項目已標明實際來源："]
    for url in url_order[:3]:
        names = grouped_names_by_url[url]
        if len(names) > 1:
            domain = urlparse(url).netloc or url
            lines.append(f"「{'、'.join(names)}」（{len(names)} 項作用共用此來源，{domain}）：{url}")
        else:
            lines.append(f"「{names[0]}」：{url}")
    return " ".join(lines)


def _build_compact_effect_source_summary(effects: list[dict]) -> str | None:
    """Round B.2.9 Task I：主卡只顯示「幾項作用中有幾筆已標明外部來源」這種
    一句話摘要，不直接把完整網址放進主卡——真實案例：葉黃素 3 項作用共用
    同一個網址，_build_effect_source_note() 逐字把網址放進主卡的「資料
    來源」區塊，讓卡片過長。完整網址仍完整保留在 source_note 欄位（見
    _build_effect_source_note()，不修改其行為，也不影響既有依賴 source_note
    內容的呼叫端／測試），只是 build_effect_flex() 改在主卡優先顯示這裡的
    摘要。沒有任何一筆有真實 source_url 時回傳 None，主卡改用既有
    EFFECT_SOURCE_NOTE 保守說明。
    """
    total = len([item for item in effects if isinstance(item, dict) and item.get("name")])
    sourced_urls: list[str] = []
    for item in effects:
        if isinstance(item, dict) and item.get("name") and item.get("source_url"):
            url = item["source_url"]
            if url not in sourced_urls:
                sourced_urls.append(url)
    if not sourced_urls:
        return None
    return f"{total} 項作用有 {len(sourced_urls)} 筆已標明外部來源，完整出處請見「資料來源」。"


def _extract_query_ingredient_for_effect(pipeline_result: dict) -> str | None:
    """直接使用語意萃取已結構化好的成分候選，不重新從 raw_text 手工切字／
    正規化（見 Phase 2 Task 12：語意萃取已經能把使用者輸入中非語意性的
    空格，例如「DH A」，正規化成「DHA」，這裡只需要原樣沿用，不得自行
    hardcode 任何特定成分的空格處理）。

    Reliability Patch P1-A：Priority 1 為 entities.ingredients；只有它是空
    的才 fallback 到 Priority 2 entities.products 第一個合理值（GPT 對裸
    成分名稱的類別歸屬本身有自然變異，見 main.py 同名函式的完整說明），
    最後才是既有的 Priority 3 label_information.active_or_key_ingredients。
    這裡取到的候選一律只會拿去對 Neo4j Ingredient 做 HAS_EFFECT 查詢
    （實際查詢在 main.py::_attach_ingredient_effect_retrieval() 已經完成，
    這裡只是為了讓報告文字使用同一個候選字串），不會把 Product 名稱當成
    Ingredient 的功效來源。必須與 main.py::_extract_query_ingredient_for_effect()
    維持相同 priority。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    entities = _extract_entities(semantic_source)
    ingredients = _dedupe_list(entities.get("ingredients"))
    if ingredients:
        return ingredients[0]
    products = _dedupe_list(entities.get("products"))
    if products:
        return products[0]
    label_info = _extract_label_information(semantic_source)
    active_ingredients = _dedupe_list(label_info.get("active_or_key_ingredients"))
    if active_ingredients:
        return active_ingredients[0]
    return None


def generate_effect_report(pipeline_result: dict) -> dict:
    """effect_query（功效查詢）報告：Effect 是主答案，Interaction／caution
    只是補充（見 Phase 2：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval）。
    """
    query_ingredient = _extract_query_ingredient_for_effect(pipeline_result)

    effect_stage = pipeline_result.get("ingredient_effect_retrieval_stage") or {}
    effect_status = effect_stage.get("status") or "not_found"
    matched_ingredient_name = effect_stage.get("matched_ingredient_name")
    raw_effects = effect_stage.get("effects") or []
    effect_names = _dedupe_list(
        [item.get("name") for item in raw_effects if isinstance(item, dict) and item.get("name")]
    )

    # 補充注意事項：沿用既有 knowledge_retrieval_stage（Interaction 檢索，
    # 本輪完全未修改該查詢本身或計分邏輯），只挑「已依 interaction context
    # 判定為使用者本次確實在問的搭配／確認使用」的項目，且沿用
    # _format_interaction_items() 既有的最多 3 筆限制（Phase 2 Task 9：
    # 「最多顯示 2～3 項重要補充」）。
    knowledge_stage = _extract_knowledge_stage(pipeline_result)
    supplementary_cautions = _build_assessed_interaction_warnings(knowledge_stage)

    display_name = query_ingredient or matched_ingredient_name or "此成分"

    source_note_summary = None
    if effect_status == "found" and effect_names:
        conclusion_text = f"目前系統知識庫收錄以下與『{display_name}』相關的作用資訊。"
        not_found_note = None
        scope_note = EFFECT_SCOPE_NOTE
        source_note = _build_effect_source_note(raw_effects)
        # Round B.2.9 Task I：主卡使用的精簡版本，完整網址仍在 source_note，
        # 不影響既有依賴 source_note 內容的呼叫端／測試。
        source_note_summary = _build_compact_effect_source_summary(raw_effects)
    elif effect_status == "unavailable":
        conclusion_text = EFFECT_UNAVAILABLE_MESSAGE
        not_found_note = None
        scope_note = None
        source_note = None
    else:
        conclusion_text = f"目前系統知識庫中尚未收錄足夠的『{display_name}』相關作用資訊。"
        not_found_note = EFFECT_NOT_FOUND_NOTE
        scope_note = None
        source_note = None

    return {
        "query_ingredient": query_ingredient,
        "matched_ingredient_name": matched_ingredient_name,
        "effect_status": effect_status,
        "effects": effect_names,
        "effect_count": len(effect_names),
        "conclusion_text": conclusion_text,
        "not_found_note": not_found_note,
        "scope_note": scope_note,
        "source_note": source_note,
        # Round B.2.9 Task I：主卡優先顯示的精簡來源摘要（沒有真實 source_url
        # 時為 None，由呼叫端 fallback 回完整版 source_note／EFFECT_SOURCE_NOTE）。
        "source_note_summary": source_note_summary,
        "supplementary_cautions": supplementary_cautions,
    }


def generate_ingredient_report(pipeline_result: dict) -> dict:
    """成分查詢卡的內容。

    同時服務 ingredient_query（成分查詢）、usage_query（用法查詢）、
    general_knowledge_query（一般知識問答）三種意圖。effect_query（功效查詢）
    自 Phase 2 起改用獨立的 generate_effect_report()（Effect-first，見上方），
    這裡不再服務 effect_query。
    因此需要先秀出「品牌＋產品」，讓使用者知道這份成分資訊對應的是哪個產品
    （例如「大研生醫 德國頂級魚油 成分有哪些？」要先確認品牌與產品名稱）。

    依查詢優先順序，先看 product_retrieval_stage（Supabase → Neo4j）是否查到產品資料；
    查不到時才 fallback 使用語意萃取的品牌／產品／成分資訊，並誠實標示資料來源。
    """
    semantic_source = _extract_semantic_source(pipeline_result)
    entities = _extract_entities(semantic_source)
    label_info = _extract_label_information(semantic_source)
    claims = _collect_claims(semantic_source)
    product_stage = _extract_product_retrieval_stage(pipeline_result)

    found_product = product_stage.get("product") if product_stage.get("status") == "found" else None
    found_product = found_product if isinstance(found_product, dict) else {}
    # 狀態 C／D 的分野：只有 product_retrieval_stage 精確確認為 "found" 時，
    # 才可以說「已找到資料庫產品紀錄」；提前算出來，品牌／申請商解析與成分
    # 補充查詢都需要用到。
    is_exact_found = product_stage.get("status") == "found"
    # 規則十五：「資料不足」下一步建議必須依輸入情境判斷，沿用既有
    # input_type 欄位（text／image／speech／link／unknown），不得另外建立
    # 功能重複的平行欄位；提前算出來供狀態機使用。
    input_type = _extract_input_type(pipeline_result)

    product_name = found_product.get("product_name") or label_info.get("product_name") or "本次未能辨識出明確的產品名稱"

    # 品牌／申請商語意分離（規則一）：只有精確查到產品時，才套用「不得把
    # applicant/company 自動當作品牌」的可信度判斷；未精確查到時，
    # label_info.brand_name 本來就是使用者／GPT 自己講的品牌用詞，不是
    # adapter 填入的申請商欄位，不需要這層判斷。
    if is_exact_found:
        brand_name, applicant_name = _resolve_brand_and_applicant(found_product)
    else:
        brand_name = found_product.get("brand_name") or label_info.get("brand_name") or None
        applicant_name = None

    # 只有 product_retrieval_stage 實際查到的產品資料（found_product）才算是
    # verified_ingredients；使用者輸入（entities／label_information）萃取出來的
    # 成分只是「使用者提及」，不能當作已驗證資料放進 verified_ingredients／
    # ingredients（成分列表），兩者不可以混用，也不可以互相 fallback。
    verified_ingredients = _dedupe_list(found_product.get("ingredients"))

    # 同一產品身分補充查詢（規則四／六／七／八，main.py 的
    # _attach_ingredient_enrichment 附加）：這筆確認產品本身沒有成分資料時，
    # 才會嘗試對 TFDA／Neo4j 做精確身分成分補查。TFDA 的 ingredients 來自
    # 「保健功效相關成分」，Neo4j 的 ingredients 來自 CONTAINS 關係，兩者都
    # 不是完整原料表，不得直接併入 verified_ingredients／主要營養機能成分
    # 這種暗示「完整成分」的欄位，必須用獨立的 official_component_items
    # （data_scope 明確標示）分開呈現。兩來源都找到同一產品時，優先顯示
    # TFDA（官方公開資料，含量範圍更完整），Neo4j 視為補充佐證，不直接疊加
    # 進使用者看到的成分清單，避免 DHA／DHA（二十二碳六烯酸）重複顯示。
    enrichment_stage = pipeline_result.get("ingredient_enrichment_stage") or {}
    enrichment_attempted = bool(enrichment_stage.get("attempted"))
    enrichment_status = enrichment_stage.get("status", "not_attempted")
    enrichment_match_basis = enrichment_stage.get("match_basis")
    enrichment_selected_source = enrichment_stage.get("selected_source")
    enrichment_sources_attempted = enrichment_stage.get("sources_attempted") or []
    enrichment_source_results = enrichment_stage.get("source_results") or {}
    enrichment_matched_product = enrichment_stage.get("matched_product") or {}

    official_component_items: list[dict] = []
    ingredient_data_scope = None
    if enrichment_status == "found" and enrichment_selected_source:
        official_component_items = build_official_component_items(
            enrichment_matched_product.get("ingredients"),
            source=enrichment_selected_source.upper() if enrichment_selected_source == "tfda" else "Neo4j",
            source_url=enrichment_matched_product.get("source_url"),
        )
        if official_component_items:
            ingredient_data_scope = official_component_items[0]["data_scope"]
    user_mentioned_ingredients = (
        _dedupe_list(entities.get("ingredients"))
        or _dedupe_list(label_info.get("ingredients"))
        or _dedupe_list(label_info.get("active_or_key_ingredients"))
    )
    ingredients = verified_ingredients

    user_mentioned_ingredients_note = None
    if user_mentioned_ingredients and not verified_ingredients:
        user_mentioned_ingredients_note = (
            f"使用者提及成分：{'、'.join(user_mentioned_ingredients[:5])}（尚未經資料來源確認）"
        )

    # active_ingredients（既有欄位，維持原本語意與行為不變）：只能來自資料庫
    # 實際查到的產品資料，不可以在 retrieval 查無資料時，把 entities／
    # label_information 這類使用者輸入萃取出來的成分詞彙當作已驗證的主要成分。
    active_ingredients = (
        _dedupe_list(label_info.get("active_or_key_ingredients"))
        if product_stage.get("status") == "found"
        else []
    )

    # ingredient_items／主要營養機能成分／其他配方成分：顯示層專用結構，把
    # verified_ingredients 這種原始英文原料名稱轉成中文為主、英文為輔的呈現，
    # 並依受控對照表的角色分類分區，不得把賦形劑／膠囊外殼成分當成主要成分。
    ingredient_items = _build_ingredient_items(verified_ingredients, source_type="product_record")
    primary_nutrient_items = [item for item in ingredient_items if item["role_type"] in ("active", "nutrient")]
    other_formulation_items = [item for item in ingredient_items if item["role_type"] == "other"]
    unclassified_ingredient_items = [item for item in ingredient_items if item["role_type"] == "unknown"]
    primary_nutrient_display = [
        item["zh_name"] or f"{item['raw_name']}（中文名稱待確認）" for item in primary_nutrient_items
    ]

    # 官方核准保健功效：一律直接讀取 adapter 已經標準化好的欄位，不得再用
    # found_product["category"]（唯讀資料語意檢查已確認：Supabase 的 category
    # 是混雜成分／規格標準說明的複合字串，Neo4j 的 category 其實是許可審查
    # 法源類別「衛署健食字」／「衛署健食規字」，兩者都不能直接當保健功效）。
    # approved_health_claim_categories 是官方核准的保健功效「類別」清單；
    # approved_health_claim_text 是官方核准的完整宣稱原文，兩者分開呈現，
    # 不得由 AI 擴寫或互相混用。查無資料時保持空值，交由畫面隱藏對應區塊。
    approved_health_claim_categories = _dedupe_list(found_product.get("approved_health_claim_categories"))
    approved_health_claim_text = str(found_product.get("approved_health_claim_text") or "").strip()

    # 成分的一般作用：只能來自受控成分對照表（ingredient_glossary.py）的
    # plain_description，沒有可信說明的成分不會出現在這份清單裡。
    ingredient_general_descriptions = _dedupe_list(
        [
            f"{item['zh_name'] or item['raw_name']}：{item['plain_description']}"
            for item in ingredient_items
            if item["plain_description"]
        ]
    )

    # 健康食品許可證字號：一律直接讀取 adapter 已經驗證過格式的欄位
    # （只有「衛部/衛署健食(規)?字第…號」格式才會有值），不再自行從
    # found_product["license_no"] 重新驗證一次，避免兩邊規則不同步。
    health_food_permit_number = found_product.get("health_food_permit_number")

    # 成分名稱不得被誤植進「宣稱功效」：比對已驗證成分（含中文譯名）與使用者
    # 提及成分，命中的 claimed_effect 視為誤判，直接排除。
    _ingredient_name_variants = {_normalize_dedupe_text(name) for name in verified_ingredients}
    _ingredient_name_variants |= {_normalize_dedupe_text(name) for name in user_mentioned_ingredients}
    _ingredient_name_variants |= {
        _normalize_dedupe_text(item["zh_name"]) for item in ingredient_items if item["zh_name"]
    }
    _ingredient_name_variants.discard("")

    effect_descriptions = []
    for claim in claims:
        claimed_effect = claim.get("claimed_effect") if isinstance(claim, dict) else None
        if not claimed_effect:
            continue
        claimed_effect = str(claimed_effect)
        if _is_user_intent_claim(claim, claimed_effect):
            continue
        if _normalize_dedupe_text(claimed_effect) in _ingredient_name_variants:
            continue
        effect_descriptions.append(claimed_effect)
    effect_descriptions = _dedupe_list(effect_descriptions)

    usage = label_info.get("usage") or ""
    warnings = _dedupe_list(label_info.get("warnings"))

    # 是否辨識到商品（品牌或品名）跟「資料庫有沒有收錄」是兩件事，訊息不能混在一起講。
    product_identified = bool(
        found_product.get("product_name") or label_info.get("product_name")
        or found_product.get("brand_name") or label_info.get("brand_name")
    )
    # 狀態 C／D 的分野：只有 product_retrieval_stage 精確確認為 "found" 時，
    # 才可以說「已找到資料庫產品紀錄」；即使 AI 從使用者句子抽出品牌或產品
    # 名稱（product_identified 為真），只要 retrieval 不是 found，就仍屬於
    # 狀態 D（not_found），不可以顯示「已辨識產品」這種暗示已確認身分的措辭。
    # （is_exact_found 已於函式開頭算好，這裡不重複賦值。）

    # 同品牌近似產品候選（confirmation_required，狀態 E）：只有在既有嚴格
    # 查詢（product_retrieval_stage）查無資料時，才看呼叫端是否額外執行了
    # 同品牌近似品名搜尋（product_similar_candidates_stage，只有
    # ingredient_query 會觸發，不影響其他意圖與既有查詢順序）。近似命中不得
    # 視為 found，也不得套用候選的成分／功效／用法。
    candidates_stage = pipeline_result.get("product_similar_candidates_stage") or {}
    match_status = None
    candidate_products: list[dict] = []
    is_confirmation_required = (
        product_stage.get("status") != "found" and candidates_stage.get("status") == "found"
    )

    # P0 修正：一般保健品／成分類別查詢（例如「魚油有哪些注意事項」「葉黃素
    # 有什麼作用」）不得被當成「特定產品查詢」硬性要求品牌／產品名稱。
    #
    # 判斷依據：product_retrieval_stage.status == "skipped" 代表語意萃取
    # 「根本沒有辨識出任何品牌或產品名稱」（不是查過找不到，是連查都沒查，
    # 見 research_pipeline_service.py 的 extract_brand_and_product()），
    # 這跟 status == "not_found"（使用者明確在問某個產品，只是查無資料，
    # 仍應維持既有狀態 D「請補充品牌與產品名稱」的行為）是兩種完全不同的
    # 情境，不可以混用同一套「資訊不足」文案。
    # 語意萃取（GPT）對「魚油」這類詞，有時歸類進 entities.ingredients，
    # 有時歸類進 entities.products（同樣的句型結構，抽取結果不一定穩定）。
    # product_retrieval_stage.status == "skipped" 已經證明
    # label_information.product_name／brand_name 兩者皆無，代表這裡的
    # entities.products 充其量只是一個鬆散辨識出的主題詞，不是可查詢的
    # 具體商品名稱，因此在判斷「使用者這次提到了哪個成分／保健品概念」時，
    # 兩個欄位都要考慮，不能只看 entities.ingredients，否則會因為 GPT
    # 分類不穩定而讓同樣語意的句子有時候被誤判成「沒有提到任何成分」。
    generic_query_concept_terms = user_mentioned_ingredients or _dedupe_list(entities.get("products"))

    is_generic_ingredient_query = (
        product_stage.get("status") == "skipped"
        and not is_confirmation_required
        and bool(generic_query_concept_terms)
    )

    if is_confirmation_required:
        # 狀態 E：confirmation_required——有多個可能產品，確認前不顯示任何
        # 成分、功效、用法或警語。
        match_status = "confirmation_required"
        # 候選去重：見 _dedupe_candidate_products()；用同一次嚴格查詢的
        # 品名／品牌作為「與使用者查詢相似度」及「品牌是否相符」的比對基準。
        query_info = product_stage.get("query") or {}
        candidate_products = _dedupe_candidate_products(
            candidates_stage.get("candidates") or [],
            query_product_name=query_info.get("product_name"),
            query_brand_name=query_info.get("brand_name"),
        )
        for candidate in candidate_products:
            candidate["health_food_permit_number"] = _extract_health_food_permit_number(
                _stable_id_identifier(candidate.get("stable_id") or "")
            )
        conclusion_emoji, conclusion_text = "🟡", "找到可能相符的產品，請確認是否為您詢問的商品。"
        ai_summary = (
            "找到可能相符的產品，但尚未經您確認是否為同一項商品，暫不提供成分、功效或用法等資訊，"
            "請確認完整品名或提供包裝照片，以便為您查詢正確資料。"
        )
        key_points = [
            "找到可能相符的產品，需要您確認。",
            "確認前不會顯示成分、功效或用法等資訊。",
            "請確認完整品名或提供包裝照片，以便查詢正確資料。",
        ]
        recommendations = ["請點選候選產品確認，或提供更完整的品名／包裝照片。"]
    elif is_generic_ingredient_query:
        # 一般保健品／成分類別查詢：不要求品牌／產品名稱，直接以成分本身為
        # 查詢對象，查詢知識庫（本地交互作用資料集）裡與這個成分相關的
        # 一般注意事項／潛在搭配資訊。potential_interactions 只能作為「一般
        # 注意事項」的假設性提醒（例如「若同時使用紅麴……」），不得宣稱
        # 使用者目前確實存在這項交互作用（沿用既有 interaction context
        # 「查得到可能交互作用」不等於「使用者目前確實正在同時使用」原則）。
        ingredient_name = generic_query_concept_terms[0]
        product_name = None  # 明確不使用「本次未能辨識出明確的產品名稱」這種措辭。

        knowledge_stage = _extract_knowledge_stage(pipeline_result)
        potential_hints = _build_potential_interaction_hints(knowledge_stage)
        normalized_ingredient = _normalize_dedupe_text(ingredient_name)
        relevant_hints = [
            hint for hint in potential_hints if _normalize_dedupe_text(hint.get("subject", "")) == normalized_ingredient
        ] or potential_hints
        has_evidence = bool(relevant_hints)

        if has_evidence:
            conclusion_emoji, conclusion_text = "🟢", f"已為您整理「{ingredient_name}」相關的一般注意事項。"
            hint_lines = []
            for hint in relevant_hints[:3]:
                object_name = hint.get("object", "")
                description = hint.get("description", "")
                if object_name and description:
                    hint_lines.append(f"若同時使用「{object_name}」，可能需要注意：{description}。")
                elif object_name:
                    hint_lines.append(f"若同時使用「{object_name}」，可能需要進一步確認。")
            ai_summary = (
                f"「{ingredient_name}」是常見的保健品／成分，以下整理知識庫中與其相關的一般注意事項，"
                "僅供參考，實際使用仍請依個人健康狀況與用藥情形諮詢專業人員。"
            )
            key_points = [f"查詢成分：{ingredient_name}"] + hint_lines
            recommendations = ["如有特殊健康狀況、正在服藥或有慢性病史，建議使用前諮詢醫師或藥師。"]
        else:
            conclusion_emoji, conclusion_text = "⚪", f"目前知識庫中尚未找到足夠的「{ingredient_name}」相關可驗證資料。"
            ai_summary = (
                f"目前知識庫中尚無足夠的「{ingredient_name}」相關可驗證資料，無法提供進一步的注意事項或功效說明，"
                "這不代表這項成分絕對安全或絕對不安全。"
            )
            key_points = [f"查詢成分：{ingredient_name}", "目前知識庫尚無足夠的可驗證資料。"]
            recommendations = ["建議諮詢醫師、藥師或營養師，取得更完整的專業建議。"]

        note = (
            "本次為一般成分／保健品查詢，未執行產品資料庫（Supabase／Neo4j／TFDA）查詢；"
            "以上注意事項資料來源：本地交互作用知識庫，僅供參考，不代表官方查證結果。"
        )
        generic_ingredient_has_evidence = has_evidence
    else:
        has_verified_ingredients = bool(verified_ingredients)
        has_approved_claim_categories = bool(approved_health_claim_categories)
        has_approved_claims = has_approved_claim_categories or bool(approved_health_claim_text)
        has_official_related_components = bool(official_component_items)
        # 狀態 C／F：exact_found_without_ingredients／
        # exact_found_with_official_related_components——已透過精確查詢／
        # stable_id 確認產品身分（found_product 存在），但這筆紀錄本身沒有
        # 完整成分表；跟狀態 D（連身分都沒確認）明確區分，內容獨立於
        # A／B／D 共用邏輯。
        is_exact_found_without_ingredients = is_exact_found and not has_verified_ingredients

        if is_exact_found_without_ingredients and has_official_related_components:
            # 狀態 F：exact_found_with_official_related_components——TFDA／
            # Neo4j 精確身分成分補查（規則四／六／七／八）找到官方保健功效
            # 相關成分。不得把這個狀態當成「取得完整原料」，也不得再顯示
            # 狀態 C 的「產品紀錄未提供可驗證成分」文字（矛盾）。
            conclusion_emoji, conclusion_text = (
                "🟢",
                "已確認此產品，並在 TFDA 官方資料中查到保健功效相關成分。",
            )
            component_names = "、".join(item["display_name"] for item in official_component_items)
            ai_summary = (
                f"已確認產品身分與健康食品許可資料，並在 TFDA 官方資料中查到保健功效相關成分（{component_names}）。"
                "以上為保健功效相關成分，不等於完整原料或配方。"
            )
            key_points = [f"官方可確認的保健功效相關成分：{component_names}。"]
            if has_approved_claim_categories:
                key_points.append(f"官方核准保健功效類別：{'、'.join(approved_health_claim_categories[:3])}")
            recommendations = [
                "以上為 TFDA 許可資料中的保健功效相關成分，不等於產品的完整原料或完整配方；"
                "如需完整成分表，建議直接查看包裝標示或洽詢廠商確認。"
            ]
        elif is_exact_found_without_ingredients:
            # 不得使用「本次未能辨識出明確成分」「AI 無法辨識成分」「已找到
            # 成分與功效」「成分資訊詢問」這類措辭，必須明確表達「產品身分
            # 已確認，只是這筆紀錄與 TFDA／Neo4j 補查都沒有成分資料」。
            if enrichment_status == "failed":
                conclusion_emoji, conclusion_text = (
                    "⚪",
                    "已確認此產品，但本次查詢 TFDA／Neo4j 官方資料時發生問題，暫時無法確認成分內容。",
                )
                ai_summary = (
                    "已確認產品身分與健康食品許可資料，但本次無法完成 TFDA／Neo4j 的成分補充查詢，"
                    "建議稍後再試。"
                )
                key_points = ["本次 TFDA／Neo4j 成分補充查詢未能完成，非查無資料。"]
                recommendations = ["建議稍後再試一次，或直接洽詢廠商確認成分資料。"]
            else:
                conclusion_emoji, conclusion_text = (
                    "🟡",
                    "已找到這項產品，但目前可查詢的資料未提供可確認的成分內容。",
                )
                ai_summary = (
                    "已確認產品身分與健康食品許可資料，但這筆紀錄、TFDA 與 Neo4j 官方資料"
                    "都未提供可確認的成分內容，因此目前無法列出可驗證成分。"
                )
                key_points = ["目前可查詢的資料未提供可確認的成分內容。"]
                # 官方核准保健功效只能作為補充資訊，不得取代成分回答；只有標準化
                # 欄位（approved_health_claim_categories）確實有值時才顯示。
                if has_approved_claim_categories:
                    key_points.append(f"官方核准保健功效類別：{'、'.join(approved_health_claim_categories[:3])}")
                guidance = _derive_context_aware_insufficient_data_guidance(
                    input_type, bool(user_mentioned_ingredients)
                )
                recommendations = guidance["recommendations"]
        else:
            # 狀態文字依「是否精確找到產品」「有沒有已驗證成分」「有沒有官方核准
            # 保健功效」動態決定，不再由使用者自己的宣稱文字（effect_descriptions）
            # 驅動，避免在沒有官方核准功效資料時仍宣稱「已整理出成分與功效資訊」。
            if has_verified_ingredients and has_approved_claims:
                # 狀態 A：exact_found_with_ingredients_and_claim
                conclusion_emoji, conclusion_text = "🟢", "已為您整理出產品成分與官方核准保健功效。"
            elif has_verified_ingredients and not has_approved_claims:
                # 狀態 B：exact_found_with_ingredients
                conclusion_emoji, conclusion_text = "🟢", "已找到產品成分資料；目前未取得官方核准保健功效資料。"
            else:
                # 狀態 D：not_found（retrieval 不是 found，即使 AI 抽出了品牌或
                # 產品名稱，也仍屬於這個狀態，不得顯示「已辨識產品」）。
                conclusion_emoji, conclusion_text = "⚪", "目前查不到這項產品的可驗證成分資料。"

            summary_parts = []
            if primary_nutrient_display:
                summary_parts.append(f"這項產品的主要營養／機能成分包含{'、'.join(primary_nutrient_display[:2])}")
            elif has_verified_ingredients:
                summary_parts.append("這項產品已查到成分資料，但主要營養／機能成分仍待確認")
            if has_approved_claim_categories:
                summary_parts.append(f"官方核准的保健功效類別為{'、'.join(approved_health_claim_categories[:2])}")
            if not summary_parts:
                summary_parts.append("這次提供的資訊還不足以辨識出明確的成分或功效內容，建議提供更清楚的照片或描述")
            ai_summary = "，".join(summary_parts) + "。"
            if has_verified_ingredients:
                ai_summary += "實際效果因人而異，建議依照標示的使用方式食用。"

            key_points = []
            if primary_nutrient_display:
                key_points.append(f"主要營養／機能成分：{'、'.join(primary_nutrient_display[:3])}")
            elif has_verified_ingredients:
                key_points.append("已找到成分資料，主要營養／機能成分仍待確認。")
            else:
                key_points.append("本次未能辨識出明確的成分。")
            key_points.append(
                f"官方核准保健功效類別：{'、'.join(approved_health_claim_categories[:3])}"
                if has_approved_claim_categories
                else "目前未取得官方核准保健功效資料。"
            )
            if usage and is_exact_found:
                key_points.append(f"使用方式：{_limit_text_local(usage, 40)}")

            if has_verified_ingredients:
                recommendations = ["建議依照產品標示的使用方式與建議攝取量食用，如有疑慮請諮詢藥師。"]
            else:
                # 狀態 D：not_found，下一步建議依輸入情境判斷（規則十五），
                # 不得固定要求拍攝包裝背面、不得假設使用者手邊有實體產品。
                guidance = _derive_context_aware_insufficient_data_guidance(
                    input_type, bool(user_mentioned_ingredients)
                )
                recommendations = guidance["recommendations"]

    # 狀態 D（not_found）不顯示健康食品許可證／官方功效／成分一般作用／使用
    # 方式／警語；這裡統一把 usage／warnings 在非精確確認狀態下清空，讓
    # templates.py 不需要重複判斷 is_exact_found，也避免其他呼叫端不小心
    # 漏掉這個規則。
    if not is_exact_found:
        usage = ""
        warnings = []

    # 狀態 D（not_found，即使 AI 抽出了品牌或產品名稱也一樣）不得顯示
    # 「已辨識出產品名稱」「已改查官方資料」「詳見下方『資料來源』說明」這種
    # 誤導文字——使用者輸入中抽出產品文字，不代表資料來源已確認該產品；
    # 查無資料也不能證明所有資料庫均未收錄。這個提示框本來就只服務 D 狀態
    # （E 狀態 confirmation_required 由 templates.py 另一個專屬 builder 產生，
    # 完全不會讀取這個欄位），因此直接整個拿掉，不需要另外的條件判斷。
    database_incomplete_note = None

    # 狀態 D 的「資料來源」改用簡短、依實際 attempted_sources 逐一列出的說明
    # （規則七），不可以再用 _describe_product_retrieval() 那種冗長、帶有
    # 「已辨識出產品名稱」等誤導措辭的段落；A／B／C（is_exact_found）狀態
    # 維持既有的詳細資料來源說明。一般成分／保健品查詢（狀態 G／H）已在上面
    # 自己組好專屬的 note，這裡不得覆蓋。
    if not is_generic_ingredient_query:
        note = (
            _describe_product_retrieval(product_stage)
            if is_exact_found
            else _build_ingredient_not_found_source_note(product_stage.get("attempted_sources") or [])
        )
    # 狀態 F（exact_found_with_official_related_components）的資料來源改用
    # 官方成分補查實際命中的來源，顯示官方來源網址與實際快取更新日期
    # （規則十四），不得沿用 _describe_product_retrieval() 描述的「確認產品
    # 本身」查詢來源（那可能是 Supabase，不是保健功效相關成分的真正來源）。
    if official_component_items:
        source_label = "TFDA 官方公開資料快取" if enrichment_selected_source == "tfda" else "Neo4j 產品知識圖譜"
        note_parts = [f"資料來源：{source_label}"]
        source_url = enrichment_matched_product.get("source_url")
        if source_url:
            note_parts.append(f"官方來源網址：{source_url}")
        cache_updated_at = enrichment_matched_product.get("cache_updated_at")
        if cache_updated_at:
            note_parts.append(f"快取更新日期：{cache_updated_at}")
        note = "；".join(note_parts) + "。"

    # 卡片顯示狀態（除錯／測試專用，不必顯示在 Flex）：與既有 A／B／C／D／E
    # 狀態機定義一致，由同一組已經算好的欄位推導，不重複業務邏輯。狀態
    # G／H（一般成分／保健品查詢，有／無可驗證資料）獨立於既有的
    # is_exact_found 判斷，必須在 confirmation_required 之後、D 之前判斷，
    # 避免被 "not is_exact_found" 誤歸類成狀態 D（那是「特定產品查無資料」，
    # 語意上跟「一般成分查詢」完全不同）。
    if match_status == "confirmation_required":
        ingredient_display_state = "E"
    elif is_generic_ingredient_query:
        ingredient_display_state = "G" if generic_ingredient_has_evidence else "H"
    elif not is_exact_found:
        ingredient_display_state = "D"
    elif not verified_ingredients:
        ingredient_display_state = "F" if official_component_items else "C"
    elif approved_health_claim_categories or approved_health_claim_text:
        ingredient_display_state = "A"
    else:
        ingredient_display_state = "B"

    return {
        "title": "成分／功效查詢",
        "input_type": input_type,
        "greeting": GREETING_BY_INPUT_TYPE.get(input_type, GREETING_BY_INPUT_TYPE["default"]),
        "conclusion_emoji": conclusion_emoji,
        "conclusion_text": conclusion_text,
        "ai_summary": ai_summary,
        "key_points": key_points,
        "recommendations": recommendations,
        "product_identified": product_identified,
        "no_product_message": "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。",
        "database_incomplete_note": database_incomplete_note,
        "product_name": product_name,
        "brand_name": brand_name,
        "applicant_name": applicant_name,
        "ingredients": ingredients[:8] or [INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE],
        "active_ingredients": active_ingredients[:5],
        "claimed_effects": effect_descriptions[:5],
        "usage": usage,
        "warnings": warnings[:4],
        "note": note,
        "verified_ingredients": verified_ingredients,
        "user_mentioned_ingredients": user_mentioned_ingredients,
        "user_mentioned_ingredients_note": user_mentioned_ingredients_note,
        "match_status": match_status,
        "candidate_products": candidate_products,
        "product_retrieval_status": product_stage.get("status"),
        "ingredient_items": ingredient_items,
        "primary_nutrient_items": primary_nutrient_items,
        "other_formulation_items": other_formulation_items,
        "unclassified_ingredient_items": unclassified_ingredient_items,
        "approved_health_claim_categories": approved_health_claim_categories,
        "approved_health_claim_text": approved_health_claim_text,
        "ingredient_general_descriptions": ingredient_general_descriptions,
        "health_food_permit_number": health_food_permit_number,
        "ingredient_display_state": ingredient_display_state,
        # P0 修正：一般保健品／成分類別查詢（狀態 G／H）專用欄位。
        # query_mode == "generic_ingredient" 時，templates.py 改用專屬版面，
        # 顯示「查詢成分：{ingredient_name}」，不得顯示「您輸入的產品名稱」
        # 或「本次未能辨識出明確的產品名稱」。
        "query_mode": "generic_ingredient" if is_generic_ingredient_query else "product",
        "ingredient_name": ingredient_name if is_generic_ingredient_query else None,
        # 除錯／測試專用欄位（規則十二），不必全部顯示在 Flex。
        "ingredient_enrichment_attempted": enrichment_attempted,
        "ingredient_enrichment_status": enrichment_status,
        "ingredient_enrichment_match_basis": enrichment_match_basis,
        "ingredient_enrichment_selected_source": enrichment_selected_source,
        "ingredient_enrichment_sources_attempted": enrichment_sources_attempted,
        "ingredient_enrichment_source_results": enrichment_source_results,
        "ingredient_enrichment_evidence": [
            {
                "source": source_name,
                "matched_product_name": (result.get("product") or {}).get("matched_product_name")
                or (result.get("product") or {}).get("product_name"),
                "matched_permit_number": (result.get("product") or {}).get("health_food_permit_number"),
                "ingredient_count": len((result.get("product") or {}).get("ingredients") or []),
            }
            for source_name, result in enrichment_source_results.items()
            if result.get("status") == "found"
        ],
        "ingredient_data_scope": ingredient_data_scope,
        "official_component_items": official_component_items,
    }


def generate_confirmed_ingredient_report(
    product: dict, input_type: str = "text", ingredient_enrichment_stage: dict | None = None
) -> dict:
    """使用者從同品牌近似產品候選中確認某一項後（依 stable_id 精確取得完整
    資料），直接以該產品資料產生已驗證的成分／功效查詢卡，不再是
    confirmation_required 狀態。

    product 的欄位形狀跟 product_retrieval_stage.product（find_product 的回傳
    格式）一致：product_name／brand_name／ingredients／...等。

    ingredient_enrichment_stage：main.py 的 _attach_ingredient_enrichment()
    附加的「同一產品身分補充查詢」結果（規則四），這筆確認產品本身沒有
    verified_ingredients 時才會有內容；沒有提供時視為未執行補充查詢。
    """
    product = product if isinstance(product, dict) else {}
    pipeline_result = {
        "product_retrieval_stage": {
            "status": "found",
            "source": None,
            "product": product,
            "attempted_sources": [],
        },
        "original_input": {},
        "pipeline": {"input_type": input_type},
    }
    if ingredient_enrichment_stage:
        pipeline_result["ingredient_enrichment_stage"] = ingredient_enrichment_stage
    return generate_ingredient_report(pipeline_result)


# ---------------------------------------------------------------------------
# D. 交互作用查詢卡 (interaction_query)
# 直接沿用 generate_demo_report() 裡已經寫好的 _build_interaction_warnings()，
# 只是不需要風險等級文字包裝，改成更聚焦交互作用本身的呈現。
# ---------------------------------------------------------------------------

INTERACTION_QUERY_NO_EVIDENCE_MESSAGE = (
    "目前資料庫未找到可直接確認的交互作用紀錄，不代表一定沒有風險，請向醫師或藥師確認。"
)

# RA-2 Completion Pass Section 8：Interaction Coverage Safety——當這次查詢
# 因為包裝完整原料表被 query_builder.py 的 excipient／bounded fallback
# 排除掉大部分項目（見 build_knowledge_query() 的 interaction_terms_
# excluded_excipient／interaction_terms_excluded_bounded），只用少量主要
# 成分比對過，不能讓使用者誤以為「全部原料都已檢查過」。
INTERACTION_QUERY_PARTIAL_COVERAGE_MESSAGE = (
    "目前已針對可辨識的主要成分進行已收錄交互作用比對，"
    "這不代表所有原料都已被完整評估，如有疑慮請向醫師或藥師確認。"
)


def generate_interaction_report(pipeline_result: dict) -> dict:
    """交互作用查詢卡：每筆呈現的證據都必須同時符合「查詢成分」與「查詢藥物／
    藥物類別」雙重比對，不可以只憑成分比對就宣稱有交互作用（例如「魚油可以和
    抗凝血藥一起吃嗎」不可以扯到跟「抗凝血藥」完全無關的「紅麴」）。
    """
    knowledge_stage = _extract_knowledge_stage(pipeline_result)
    knowledge_status = knowledge_stage.get("status", "disabled")

    knowledge_result = knowledge_stage.get("result") or {}
    knowledge_query = knowledge_result.get("query") or {}
    evidence_ingredient_terms = knowledge_query.get("subjects") or []
    evidence_drug_terms = knowledge_query.get("objects") or []

    if "assessed_interactions" in knowledge_result:
        # 真正經過 check_interactions() 的 interaction context 判定（pair_query／
        # confirmed_co_use 才計分，product_only／uncertain 一律不計分）。
        interaction_warnings = _build_assessed_interaction_warnings(knowledge_stage)
    else:
        # 舊格式相容（呼叫端未經過新版 check_interactions()，例如測試直接
        # 建構 knowledge_retrieval_stage）：沒有辨識出任何藥物／食物／保健品
        # 類別（objects 是空的）時，代表沒有可以雙重比對的另一方，不可以把
        # 資料庫裡「只比對到成分」的結果當成交互作用證據。
        interaction_warnings = _build_interaction_warnings(knowledge_stage)
        if not evidence_drug_terms:
            interaction_warnings = []

    _debug_section(
        "Interaction Query Evidence",
        (
            f"evidence_ingredient_terms（查詢成分）={evidence_ingredient_terms}\n"
            f"evidence_drug_terms（查詢藥物／類別）={evidence_drug_terms}\n"
            f"雙重匹配後的交互作用筆數={len(interaction_warnings)}"
        ),
    )

    # Answer-First, Compact UX Patch Task A／B：主結論直接回答「能不能一起
    # 用」，不要求使用者先看完「根據知識庫比對」這種偵測報告式的敘述才知道
    # 答案；語氣自然化、直接點名是哪兩項東西（不寫「這項產品」，
    # interaction_query 問的本來就是成分／保健品搭配，不一定有具體產品）。
    # 不寫「絕對禁止」「絕對不能一起吃」這類過度斷言的字眼。
    severity_emoji = {"high": "🔴", "medium": "🟡", "low": "🟡"}
    if interaction_warnings:
        top_severity = interaction_warnings[0].get("severity", "unknown")
        conclusion_emoji = severity_emoji.get(top_severity, "🟡")
        conclusion_text = "不建議直接一起使用。"
        top = interaction_warnings[0]
        subject = top.get("subject", "")
        object_name = top.get("object", "")
        symptom_or_reason = str(top.get("symptoms") or top.get("description") or "").strip()
        ai_summary = (
            f"目前查到「{subject}」和「{object_name}」之間有{_user_facing_severity_label(top.get('severity'))}的搭配資訊"
            + (f"，可能{symptom_or_reason}" if symptom_or_reason else "")
            + "，建議先問過醫師或藥師再一起使用。"
        )
    else:
        # Release Acceptance Fix RA-1 Section 19-20：DHA/EPA 不得自動等同
        # 魚油——查詢端（main.py::_run_follow_up_interaction_and_push()）
        # 判斷這次查詢成分只有 DHA/EPA、包裝沒有明確「魚油／fish oil」字樣
        # 時，會附上 evidence_boundary_note，說明「無法直接套用魚油×紅麴
        # 這類紀錄」，比單純一句「沒有找到資料」更有用，也不會誤導使用者
        # 以為系統已經確認兩者搭配沒有風險。
        evidence_boundary_note = knowledge_result.get("evidence_boundary_note")
        # RA-2 Completion Pass Section 8：query_builder.py 對完整原料表的
        # excipient／bounded fallback 排除項目，透傳到 knowledge_result
        # ["query"]，這裡只讀取、不重新計算，誠實反映「本次比對範圍有沒有
        # 被縮限過」。
        query_meta = knowledge_result.get("query") or {}
        has_excluded_ingredient_terms = bool(
            query_meta.get("interaction_terms_excluded_excipient")
            or query_meta.get("interaction_terms_excluded_bounded")
        )
        conclusion_emoji = "⚪"
        if evidence_boundary_note:
            conclusion_text = evidence_boundary_note
        elif has_excluded_ingredient_terms:
            conclusion_text = INTERACTION_QUERY_PARTIAL_COVERAGE_MESSAGE
        else:
            conclusion_text = INTERACTION_QUERY_NO_EVIDENCE_MESSAGE
        ai_summary = conclusion_text

    key_points = [
        f"共找到 {len(interaction_warnings)} 筆可能的交互作用。" if interaction_warnings else "目前資料庫未找到可直接確認的交互作用紀錄。",
    ]
    if interaction_warnings:
        top = interaction_warnings[0]
        key_points.append(
            f"最需留意：「{top.get('subject', '')}」和「{top.get('object', '')}」"
            f"（{_user_facing_severity_label(top.get('severity'))}）"
        )
    key_points.append("如有疑慮，請問過醫師或藥師，不要僅依本結果自行判斷。")
    recommendations = ["如有疑慮，請問過醫師或藥師，不要僅依本結果自行判斷是否可一起使用。"]

    interaction_context = _extract_interaction_context(knowledge_stage)

    input_type = _extract_input_type(pipeline_result)
    return {
        "title": "交互作用查詢",
        "input_type": input_type,
        "greeting": GREETING_BY_INPUT_TYPE.get(input_type, GREETING_BY_INPUT_TYPE["default"]),
        "conclusion_emoji": conclusion_emoji,
        "conclusion_text": conclusion_text,
        "ai_summary": ai_summary,
        "key_points": key_points,
        "recommendations": recommendations,
        "interaction_warnings": interaction_warnings,
        "knowledge_status": knowledge_status,
        "knowledge_disclaimer": _build_knowledge_status_description(knowledge_status),
        "has_warnings": bool(interaction_warnings),
        "evidence_ingredient_terms": evidence_ingredient_terms,
        "evidence_drug_terms": evidence_drug_terms,
        "interaction_context_status": interaction_context["interaction_context_status"],
        "interaction_risk_scope": interaction_context["interaction_risk_scope"],
        "confirmed_user_items": interaction_context["confirmed_user_items"],
        "requested_pair_items": interaction_context["requested_pair_items"],
        "negated_user_items": interaction_context["negated_user_items"],
    }


def _severity_label_local(severity: str | None) -> str:
    return {"high": "高", "medium": "中", "low": "低"}.get(str(severity), "未知")


# ---------------------------------------------------------------------------
# E. 一般保健需求／類別推薦卡 (category_recommendation_query)
#
# 對應「一般保健需求被判定為產品查詢資訊不足」修正需求：使用者只是描述健康需求
# 或身體部位（例如「保養眼睛」「顧肝」），沒有指定任何品牌或產品名稱，這種問題
# 不應該被導去產品查詢卡查資料庫（那張卡查不到品牌/品名只會回「資訊不足」）。
#
# 這裡完全不查詢 Supabase／Neo4j／TFDA（不屬於產品比對流程），只依關鍵字比對
# 使用者描述的健康需求，回答「相關的保健成分類別」，不指定或推薦特定品牌，
# 也不宣稱可以治療、根治或預防疾病，並固定提醒使用前詢問醫師／藥師／藥局
# 專業人員。
# ---------------------------------------------------------------------------

HEALTH_GOAL_CATEGORIES = [
    {
        "label": "眼睛保養",
        "keywords": ["眼睛", "護眼", "顧眼", "視力"],
        "categories": ["葉黃素", "玉米黃素", "DHA／Omega-3", "花青素（如藍莓萃取）", "維生素A"],
    },
    {
        "label": "肝臟保養",
        "keywords": ["肝", "護肝", "顧肝"],
        "categories": ["薑黃素", "穀胱甘肽（GSH）", "水飛薊（奶薊）", "卵磷脂"],
    },
    {
        "label": "骨骼與關節保養",
        "keywords": ["骨頭", "骨質", "關節", "骨骼"],
        "categories": ["鈣", "維生素D", "葡萄糖胺", "膠原蛋白"],
    },
    {
        "label": "腸胃保養",
        "keywords": ["腸胃", "腸道", "消化", "便秘"],
        "categories": ["益生菌", "益生元", "膳食纖維"],
    },
    {
        "label": "心血管保養",
        "keywords": ["心血管", "血脂", "膽固醇", "血壓"],
        "categories": ["Omega-3魚油", "紅麴", "輔酶Q10", "納豆激酶"],
    },
    {
        "label": "免疫力保養",
        "keywords": ["免疫力", "抵抗力"],
        "categories": ["維生素C", "鋅", "益生菌", "維生素D"],
    },
    {
        "label": "睡眠保養",
        "keywords": ["睡眠", "失眠", "睡不著"],
        "categories": ["色胺酸", "GABA", "鎂", "甘胺酸"],
    },
    {
        "label": "體力與精神保養",
        "keywords": ["體力", "疲勞", "精神不濟", "提神"],
        "categories": ["維生素B群", "輔酶Q10", "人蔘"],
    },
]

GENERAL_CATEGORY_RECOMMENDATION = {
    "label": "一般保健",
    "categories": ["綜合維生素礦物質", "Omega-3魚油", "益生菌"],
}

CATEGORY_RECOMMENDATION_PROFESSIONAL_REMINDER = (
    "本建議僅列出一般常見的相關保健成分類別，不代表適合每個人，也無法取代醫師診斷或專業判斷。"
    "購買或食用前，請務必詢問醫師、藥師或藥局專業人員，確認是否適合您目前的健康狀況與用藥情形。"
)


def _detect_health_goal(text: str) -> dict:
    text = text or ""
    for topic in HEALTH_GOAL_CATEGORIES:
        if any(keyword in text for keyword in topic["keywords"]):
            return topic
    return GENERAL_CATEGORY_RECOMMENDATION


def generate_category_recommendation_report(pipeline_result: dict) -> dict:
    """一般保健需求／類別推薦卡：只回答相關保健成分類別，不推薦特定品牌，

    也不需要使用者提供品牌或產品名稱，因此不會出現「資訊不足，請補充品牌與
    產品名稱」這類訊息。這個報告完全不經過產品比對／資料庫查詢流程。
    """
    original_text = _extract_original_text(pipeline_result)
    topic = _detect_health_goal(original_text)
    categories = topic["categories"]

    ai_summary = (
        f"關於「{topic['label']}」，一般常見會關注的保健成分類別包含"
        f"{'、'.join(categories[:3])}等，這些屬於日常保養常見的營養素方向，"
        "實際是否需要補充、補充多少，會因個人健康狀況而不同，建議依標示的建議攝取量使用。"
    )

    key_points = [
        f"保健需求方向：{topic['label']}",
        f"相關保健成分類別：{'、'.join(categories[:4])}",
        "本建議不指定或推薦特定品牌，選購時請自行比較不同產品的標示與核可字號。",
        "購買或食用前，請詢問醫師、藥師或藥局專業人員。",
    ]

    recommendations = [
        "建議依照產品標示的建議攝取量食用，不要自行增加份量。",
        "若您正在服藥或有慢性病史，請先詢問醫師或藥師後再選購與食用。",
    ]

    report = {
        "title": "一般保健建議",
        "input_type": _extract_input_type(pipeline_result),
        "greeting": "😊 我幫您整理了一些方向！",
        "conclusion_emoji": "🟢",
        "conclusion_text": f"以下是關於「{topic['label']}」常見的保健成分類別，僅供參考。",
        "ai_summary": ai_summary,
        "key_points": key_points,
        "recommendations": recommendations,
        "topic_label": topic["label"],
        "ingredient_categories": categories,
        "professional_reminder": CATEGORY_RECOMMENDATION_PROFESSIONAL_REMINDER,
    }
    return report


# ---------------------------------------------------------------------------
# Flex 字卡重整／延伸查詢：Ingredient Risk Flex 的呈現轉換（adapter）
#
# Product Verification 卡（product_query／registration_query）上的「查看成分
# 風險」postback 需要沿用「當時那次分析已經算好的資料」，而不是重新設計一套
# 風險引擎。main.py 在建立 analysis_context 時，risk_level／interaction_warnings
# 都是直接沿用既有 generate_demo_report()（claims＋知識庫交互作用比對的既有
# 計分邏輯，pair_query／confirmed_co_use 才計分、product_only／uncertain 不計分
# 的規則完全不變）算出來的既有欄位；這裡的函式純粹只是「把既有欄位轉成使用者
# 端精簡 schema」的呈現層轉換，不重新計分、不新增規則、不建立新的風險引擎。
# ---------------------------------------------------------------------------

RISK_LEVEL_LABELS = {"low": "一般注意", "medium": "建議留意", "high": "需特別留意", "insufficient": "資料有限"}
RISK_LEVEL_EMOJI = {"insufficient": "⚪", "low": "🟢", "medium": "🟡", "high": "🔴"}

# Round B.2 Task 14／15：interaction_warnings 每筆自己的 severity（high／
# medium／low，見 knowledge_retrieval/src/interaction_checker.py
# _severity_for_interaction()）才是 ingredient_risk_status 唯一的依據，
# 數字越大代表越需要留意，用於在多筆 interaction_warnings 裡取最高者。
_INTERACTION_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}


def _max_interaction_severity(interaction_warnings: list) -> str | None:
    """真實 LINE E2E 發現的既有 bug：Ingredient Risk 卡片曾直接沿用
    context["risk_level"]（generate_demo_report() 依「這次宣稱文字有沒有
    誇大特徵」算出的 claim-analysis 風險等級）當作「這個成分安不安全」的
    答案——「宣稱沒有觸發中高風險特徵」＝claim risk_level=low，但這跟
    「這個成分有沒有已知交互作用」是完全不同的兩個問題，即使根本沒有查過
    任何交互作用，也會被誤顯示成「成分低風險」。

    這裡改成只依這次真的算出來的 interaction_warnings 本身的 severity
    決定 ingredient_risk_status，不讀取、也不受 context["risk_level"]
    影響（那個欄位保留給其他既有呼叫端，例如 Product Verification 卡本身
    的宣稱風險判斷，完全不變）。
    """
    best_rank = 0
    best = None
    for item in interaction_warnings or []:
        severity = str((item or {}).get("severity") or "").lower()
        rank = _INTERACTION_SEVERITY_RANK.get(severity, 0)
        if rank > best_rank:
            best_rank = rank
            best = severity
    return best


# ---------------------------------------------------------------------------
# Release Acceptance Fix RA-1 Task F／Section 16-17：Dosage Evidence
# Semantics——「一日請勿超過4顆」是攝取上限（maximum_limit），不是建議每天
# 吃4顆（recommended_dosage），兩者語意完全不同，不得混用同一句「包裝
# 標示：X」呈現，否則使用者會把上限誤解成建議量。純關鍵字規則，不 hardcode
# 任何特定產品／品牌，對任何包裝文字都適用。
# ---------------------------------------------------------------------------
_MAXIMUM_LIMIT_USAGE_PATTERN = re.compile(
    r"請勿超過|不可超過|不得超過|切勿超過|每日上限|每日不(?:得|可)?超過|最多(?:不超過)?"
)
_USAGE_DOSAGE_NUMBER_PATTERN = re.compile(
    r"(?:[一二兩三四五六七八九十]+|\d+)\s*(?:顆|錠|包|粒|滴|匙|ml|毫升|mg|公克|g)"
)

MAXIMUM_LIMIT_USAGE_CLARIFICATION_NOTE = "這是攝取上限，不是建議每天吃到這個數量。"


def is_usage_text_maximum_limit_only(usage_text: str | None) -> bool:
    """判斷這段用法文字是否『整段只是攝取上限敘述，沒有其他獨立的建議
    攝取量資訊』——「一日請勿超過4顆」屬於這種情況；「每日建議2顆，一日
    請勿超過4顆」已經有明確建議量，不屬於這種情況（把「請勿超過…」子句
    遮蔽後，若剩餘文字仍有獨立的劑量數字，代表另有明確建議量）。只用於
    決定要不要額外提醒『這是上限，不是建議量』，不影響既有 usage 顯示
    邏輯本身、不臆造任何劑量數字。
    """
    if not usage_text or not usage_text.strip():
        return False
    if not _MAXIMUM_LIMIT_USAGE_PATTERN.search(usage_text):
        return False
    remaining = re.sub(
        r"[^，,。；;\n]*(?:" + _MAXIMUM_LIMIT_USAGE_PATTERN.pattern + r")[^，,。；;\n]*",
        "",
        usage_text,
    )
    return not _USAGE_DOSAGE_NUMBER_PATTERN.search(remaining)


# ---------------------------------------------------------------------------
# Final Release Stabilization Section 7-11：Regulatory Evidence State——
# 目前最大的 correctness 問題是「歷史登記紀錄」被直接當成「現行有效
# 許可」呈現。record_type 只描述「這筆資料原本是什麼類型」（健康食品
# 許可資料 vs 錠狀／膠囊食品查驗登記），不代表「目前是否仍然有效」；
# 這裡建立獨立的 regulatory_evidence_state，把「資料類型」與「現行有效性」
# 兩件事分開判斷，任何 presentation 邏輯都應該讀這個狀態，不是直接讀
# record_type／status_conflict_flag 各自判斷一次（避免各處判斷邏輯分裂）。
# ---------------------------------------------------------------------------

REGULATORY_STATE_CURRENT_OFFICIAL_RECORD = "current_official_record"
REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD = "historical_official_record"
REGULATORY_STATE_STATUS_CONFLICT = "status_conflict"
REGULATORY_STATE_OFFICIAL_REGISTRATION_RECORD = "official_registration_record"
REGULATORY_STATE_OFFICIAL_NOT_FOUND = "official_not_found"
REGULATORY_STATE_PACKAGE_ONLY = "package_only"
REGULATORY_STATE_UNKNOWN = "unknown"

# Section 8：status_suffix_raw 內出現這些字樣時，代表這筆許可字號附註已經
# 明確指出「不再現行有效」，即使 status_conflict_flag（Registry Sync 判斷
# 欄位彼此矛盾用的旗標）本身是 False（例如 status 欄位本身也已經一致地
# 顯示非核可狀態，不是「矛盾」，而是「已經確認歷史化」）也一樣不能顯示
# 「✅ 查到健康食品許可」。純字面關鍵字比對，不做否定詞語意判斷。
_HISTORICAL_STATUS_SUFFIX_KEYWORDS = ["本證失效", "註銷", "廢止", "撤銷", "失效"]


def resolve_regulatory_evidence_state(product_stage: dict) -> str:
    """Section 7：依 product_retrieval_stage 判斷 regulatory_evidence_state。

    只依序判斷：
    1. 沒有查到官方紀錄 → OFFICIAL_NOT_FOUND（是否有包裝證據可用是呼叫端
       另外判斷的 PACKAGE_ONLY／真正資訊不足，這裡不重複判斷）。
    2. status_conflict_flag==True → STATUS_CONFLICT（官方欄位本身互相矛盾，
       不得自行選邊）。
    3. record_type=="health_food_permit" 且 status_suffix_raw 明確指出已經
       失效／註銷／廢止／撤銷 → HISTORICAL_OFFICIAL_RECORD。
    4. record_type=="health_food_permit"（且無上述問題）→ CURRENT_OFFICIAL_RECORD。
    5. record_type=="tablet_capsule_registration" → OFFICIAL_REGISTRATION_RECORD
       （這類紀錄本身不主張「健康食品許可」，不需要區分歷史／現行，見既有
       STATE B 措辭：「這不等於健康食品許可，也不代表已核准保健功效」）。
    6. 其餘（record_type 缺失等舊資料形狀）→ UNKNOWN，呼叫端 fallback 回
       既有保守措辭，不得假裝已判斷出明確狀態。
    """
    if product_stage.get("status") != "found":
        return REGULATORY_STATE_OFFICIAL_NOT_FOUND

    product = product_stage.get("product") or {}
    record_type = product.get("record_type")
    status_conflict_flag = bool(product.get("status_conflict_flag"))
    status_suffix_raw = str(product.get("status_suffix_raw") or "")

    if status_conflict_flag:
        return REGULATORY_STATE_STATUS_CONFLICT

    if record_type == "health_food_permit":
        if any(keyword in status_suffix_raw for keyword in _HISTORICAL_STATUS_SUFFIX_KEYWORDS):
            return REGULATORY_STATE_HISTORICAL_OFFICIAL_RECORD
        return REGULATORY_STATE_CURRENT_OFFICIAL_RECORD

    if record_type == "tablet_capsule_registration":
        return REGULATORY_STATE_OFFICIAL_REGISTRATION_RECORD

    return REGULATORY_STATE_UNKNOWN


# Professor Release A2 Task 5／6：「查看成分風險」P1 BUG 的根因是
# _create_product_verification_analysis_context() 只在 product_retrieval_stage
# 真的 status=="found" 時才填入 verified_ingredients；圖片／連結已經由 OCR／
# Vision／語意萃取辨識出成分（label_information.active_or_key_ingredients／
# label_information.ingredients／entities.ingredients），但資料庫查無此產品
# （not_found）時，這些已經取得的證據會被整批丟棄，導致「查看成分風險」
# 顯示「缺少完整的成分資料」——這是錯的：「Product DB not_found」不等於
# 「圖片／頁面上其實沒有成分資訊」。這裡建立統一的 5 層 fallback，讓
# main.py 建立 Analysis Context、以及往後任何需要「這次到底有哪些成分證據」
# 的地方都能共用同一套判斷，不需要各自重新兜規則。
INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT = "verified_product"
INGREDIENT_EVIDENCE_SOURCE_SEMANTIC = "semantic_recognition"
INGREDIENT_EVIDENCE_SOURCE_NONE = "none"


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect 3：Evidence Provenance——使用者提供的
# 證據（圖片 OCR／使用者文字）不是只有「有沒有」的差別，還必須誠實區分
# 「這段內容到底是從哪裡來的」，不能一律標成「產品包裝辨識」。真實案例：
# 使用者上傳的是 iOPEN Mall 商品頁面截圖（GMADP®乳酸菌口含錠），OCR 明顯
# 含有零售頁面訊號（iOPEN Mall／店家選物／加入收藏／補貨中／購物車／
# 賣家中心），卻被舊版無條件標成「產品包裝辨識」／「查看完整標示」，讓
# 使用者誤以為這是官方包裝標示證據。
#
# 這裡不建立第二套跟既有 INGREDIENT_EVIDENCE_SOURCE_* 無關的分類系統——
# 兩者回答不同問題：INGREDIENT_EVIDENCE_SOURCE_* 回答「這批成分證據可不可信
# （官方資料庫 vs 語意辨識）」，這裡的 EVIDENCE_SOURCE_* 回答「使用者這次
# 提供的原始內容，畫面本身看起來是什麼類型（包裝／零售頁面／廣告／純文字）」，
# 兩者一起使用才能組成完整、誠實的證據來源說明。
EVIDENCE_SOURCE_OFFICIAL_DATABASE = "official_database"
EVIDENCE_SOURCE_PHYSICAL_PACKAGE = "physical_package"
EVIDENCE_SOURCE_RETAILER_PAGE = "retailer_page"
EVIDENCE_SOURCE_ADVERTISEMENT = "advertisement"
EVIDENCE_SOURCE_USER_TEXT = "user_text"

EVIDENCE_SOURCE_LABELS = {
    EVIDENCE_SOURCE_OFFICIAL_DATABASE: "官方產品資料",
    EVIDENCE_SOURCE_PHYSICAL_PACKAGE: "包裝辨識內容",
    EVIDENCE_SOURCE_RETAILER_PAGE: "商品頁面辨識內容",
    EVIDENCE_SOURCE_ADVERTISEMENT: "廣告內容辨識",
    EVIDENCE_SOURCE_USER_TEXT: "使用者提供資訊",
}

# 只用來從 OCR 文字判斷「這張圖片看起來像什麼」的通用關鍵字，不是任何
# 特定商家／平台的 hardcode 判斷（電商通路本身常見的頁面元件用詞，換成
# 任何一個電商平台的截圖都會出現類似字樣）。
_RETAILER_PAGE_OCR_KEYWORDS = [
    "iopen", "iopen mall", "店家選物", "加入收藏", "補貨中", "購物車", "賣家中心",
    "蝦皮", "momo", "pchome", "加入購物車", "已加入購物車", "已售完", "已收藏",
    "商品規格", "運費", "蝦皮商城", "賣場",
]
_ADVERTISEMENT_OCR_KEYWORDS = [
    "立即購買", "限時優惠", "限量搶購", "點我看更多", "sponsored", "獨家優惠",
    "下單享折扣", "廣告",
]


def _extract_raw_ocr_text_for_evidence_source(pipeline_result: dict) -> str:
    """優先使用多圖 Bundle 每張照片各自保留的原始 OCR 文字（見
    multimodal_merge.py source_items[*].raw_analysis_text）——
    pipeline_result["tool_stage"]["analysis_text"] 在 Bundle finalize 流程
    裡（見 main.py::_build_pipeline_result_from_merged_stage()）已經被改寫
    成「已辨識到的產品顯示名稱」，不是完整 OCR 原文，會漏掉零售頁面／廣告
    的版面訊號字樣；沒有 Bundle（純文字／URL）時才 fallback 回
    tool_stage.analysis_text。
    """
    bundle_stage = pipeline_result.get("multimodal_bundle_stage")
    if isinstance(bundle_stage, dict):
        texts = [
            item.get("raw_analysis_text", "")
            for item in (bundle_stage.get("source_items") or [])
            if isinstance(item, dict) and item.get("raw_analysis_text")
        ]
        if texts:
            return " ".join(texts)
    analysis_text = (pipeline_result.get("tool_stage") or {}).get("analysis_text")
    return analysis_text if isinstance(analysis_text, str) else ""


def resolve_evidence_source_type(pipeline_result: dict) -> str:
    """依這次輸入的實際內容，判斷使用者提供的證據屬於哪一種來源類型（見
    EVIDENCE_SOURCE_* 的完整說明）。official_database 由呼叫端另外依
    product_retrieval_stage.status=="found" 判斷（那是官方資料庫本身的
    provenance，跟這裡的「使用者提供內容屬於什麼類型」是不同問題），這裡
    只負責 physical_package／retailer_page／advertisement／user_text 四種。
    """
    input_type = _extract_input_type(pipeline_result)
    if input_type != "image":
        return EVIDENCE_SOURCE_USER_TEXT
    normalized_text = _extract_raw_ocr_text_for_evidence_source(pipeline_result).lower()
    if any(keyword in normalized_text for keyword in _RETAILER_PAGE_OCR_KEYWORDS):
        return EVIDENCE_SOURCE_RETAILER_PAGE
    if any(keyword in normalized_text for keyword in _ADVERTISEMENT_OCR_KEYWORDS):
        return EVIDENCE_SOURCE_ADVERTISEMENT
    return EVIDENCE_SOURCE_PHYSICAL_PACKAGE


def resolve_ingredient_evidence(pipeline_result: dict, report: dict | None = None) -> tuple[list[str], str]:
    """依優先順序解析「這次分析到底有哪些成分證據可用」：

    1. product_retrieval_stage 真的查到（status=="found"）的官方產品成分
    2. label_information.active_or_key_ingredients（OCR／語意萃取的主要成分）
    3. label_information.ingredients（OCR／語意萃取的完整成分列表）
    4. entities.ingredients（語意萃取辨識出的成分實體）
    5. report 既有的 active_ingredients（呼叫端已經算好、尚未落到前四層時的
       最後 fallback，例如已經組好的 report dict 有自己的 active_ingredients）

    回傳 (ingredients, source)，source 只會是
    "verified_product"（官方產品紀錄）／"semantic_recognition"（圖片／頁面／
    語音等辨識出的成分，尚未經官方產品資料驗證）／"none"（完全沒有證據）。
    這個區分用來讓使用者端誠實標示「以下根據圖片辨識出的成分進行分析」而
    不是暗示成官方產品紀錄。
    """
    product_stage = _extract_product_retrieval_stage(pipeline_result)
    if product_stage.get("status") == "found":
        product = product_stage.get("product") or {}
        verified = _dedupe_canonical_ingredients(product.get("ingredients"))
        if verified:
            return verified, INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT

    semantic_source = _extract_semantic_source(pipeline_result)
    label_info = _extract_label_information(semantic_source)
    entities = _extract_entities(semantic_source)

    # Release Acceptance Fix RA-1 Task G：這裡是「這次到底有哪些可用成分
    # 證據」的統一出口（風險摘要／成分效果查詢都會用到這份清單），套用
    # 多語言顯示正規化去重，避免「セサミン」「芝麻素」這種同一成分的不同
    # 語言表述被當成兩個不同成分重複列出；label_info.get("ingredients")
    # 這裡是「完整成分列表」當成分析證據使用的 fallback，不是
    # 「查看完整標示」那個獨立的 raw label 顯示欄位，套用正規化不影響
    # 那邊的原始文字呈現。
    for candidate in (
        label_info.get("active_or_key_ingredients"),
        label_info.get("ingredients"),
        entities.get("ingredients"),
    ):
        deduped = _dedupe_canonical_ingredients(candidate)
        if deduped:
            return deduped, INGREDIENT_EVIDENCE_SOURCE_SEMANTIC

    if report:
        fallback = _dedupe_canonical_ingredients(report.get("active_ingredients"))
        if fallback:
            return fallback, INGREDIENT_EVIDENCE_SOURCE_SEMANTIC

    return [], INGREDIENT_EVIDENCE_SOURCE_NONE


# ---------------------------------------------------------------------------
# Release Acceptance Fix RA-1 Task C／Section 6-8：Ingredient Evidence
# Resolver——「完整成分未知」不等於「完全沒有任何成分資訊」。官方紀錄即使
# 沒有完整成分列表，只要警語／宣稱文字明確寫出「本品含X」「含有X」，就是
# 一種可用的 partial evidence，必須誠實呈現（而不是叫使用者自己提供成分）。
# ---------------------------------------------------------------------------

INGREDIENT_EVIDENCE_STATUS_COMPLETE_PACKAGE = "complete_package"
INGREDIENT_EVIDENCE_STATUS_OFFICIAL_STRUCTURED = "official_structured"
INGREDIENT_EVIDENCE_STATUS_OFFICIAL_PARTIAL_MENTION = "official_partial_mention"
INGREDIENT_EVIDENCE_STATUS_PACKAGE_ONLY = "package_only"
INGREDIENT_EVIDENCE_STATUS_UNAVAILABLE = "unavailable"

_OFFICIAL_INGREDIENT_MENTION_PATTERN = re.compile(
    r"(?:本品|本產品)?(?:含有|內含|添加|含)([^，,。；;：:\s]{2,12})"
)


def extract_official_ingredient_mentions(texts: list) -> list:
    """Section 7：從官方警語／宣稱／注意事項文字中抽出明確提及的成分名稱
    （「本品含甘草素」→「甘草素」）。這不是完整成分表，只是官方文字明確
    提及的部分成分，呼叫端必須用 official_partial_mention 這個狀態誠實
    區分，不得當成完整成分清單，也不臆測任何文字中沒有明確寫出的成分。
    """
    mentions: list = []
    for text in texts or []:
        if not isinstance(text, str) or not text.strip():
            continue
        for match in _OFFICIAL_INGREDIENT_MENTION_PATTERN.finditer(text):
            substance = match.group(1).strip()
            if substance and substance not in mentions:
                mentions.append(substance)
    return mentions


def resolve_ingredient_evidence_status(pipeline_result: dict, report: dict | None = None) -> dict:
    """在既有 resolve_ingredient_evidence()（完全不變，繼續給既有呼叫端
    使用）之外，額外判斷這次成分證據屬於哪一種「有用程度」，完全沒有結構化
    成分清單時，嘗試從官方 claims／官方警語文字中抽出「本品含X」這類明確
    提及的成分名稱，避免把「沒有完整成分表」誤答成「完全沒有任何成分
    資訊」。回傳 {"ingredients", "source", "status", "official_ingredient_mentions"}。
    """
    ingredients, source = resolve_ingredient_evidence(pipeline_result, report)

    product_stage = _extract_product_retrieval_stage(pipeline_result)
    semantic_source = _extract_semantic_source(pipeline_result)
    label_info = _extract_label_information(semantic_source)

    has_full_label = bool(_dedupe_list(label_info.get("ingredients")))
    has_active_label = bool(_dedupe_list(label_info.get("active_or_key_ingredients")))

    official_mentions: list = []
    if not ingredients:
        product = (product_stage.get("product") or {}) if product_stage.get("status") == "found" else {}
        candidate_texts = []
        official_warning_text = product.get("official_warning_text")
        if official_warning_text:
            candidate_texts.append(official_warning_text)
        for claim in (product.get("claims") or []):
            if isinstance(claim, dict):
                text = claim.get("text") or claim.get("claim_text")
                if text:
                    candidate_texts.append(text)
            elif isinstance(claim, str):
                candidate_texts.append(claim)
        # 圖片／頁面辨識到的包裝警語本身也可能明確寫出「含X」，不是只有
        # 官方資料庫紀錄才會有這種措辭。
        candidate_texts.extend(_dedupe_list(label_info.get("warnings")))
        official_mentions = extract_official_ingredient_mentions(candidate_texts)

    if ingredients and source == INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT:
        status = INGREDIENT_EVIDENCE_STATUS_OFFICIAL_STRUCTURED
    elif ingredients and has_full_label and has_active_label:
        status = INGREDIENT_EVIDENCE_STATUS_COMPLETE_PACKAGE
    elif ingredients:
        status = INGREDIENT_EVIDENCE_STATUS_PACKAGE_ONLY
    elif official_mentions:
        status = INGREDIENT_EVIDENCE_STATUS_OFFICIAL_PARTIAL_MENTION
    else:
        status = INGREDIENT_EVIDENCE_STATUS_UNAVAILABLE

    return {
        "ingredients": ingredients,
        "source": source,
        "status": status,
        "official_ingredient_mentions": official_mentions,
    }


def has_sufficient_ingredient_data(context: dict) -> bool:
    """context 是否有「足夠成分證據」，可以建立 Ingredient Risk Flex。

    Task 5 修正：不再只看 verified_ingredients（官方產品紀錄），只要
    ingredient_evidence（見 resolve_ingredient_evidence()，可能來自圖片／頁面
    辨識）有內容就視為足夠；完全沒有任何來源的成分證據時，才顯示 Insufficient
    Information Flex，避免硬湊出一張看起來像有分析結果、但其實沒有實際成分
    依據的風險卡。

    Release Acceptance Fix RA-1 Task C：official_ingredient_mentions（官方
    警語／宣稱文字明確提及的部分成分，見 resolve_ingredient_evidence_status()）
    也視為足夠——「完整成分未知」不等於「完全沒有任何成分資訊」，不能因為
    沒有完整清單就整段拒答。
    """
    context = context or {}
    if context.get("ingredient_evidence"):
        return True
    if context.get("official_ingredient_mentions"):
        return True
    return bool(context.get("verified_ingredients"))


def build_ingredient_risk_view(context: dict) -> dict:
    """把 analysis_context 裡既有的 risk_level／interaction_warnings／
    verified_ingredients 轉成 Ingredient Risk Flex 要顯示的精簡 schema：

    {risk_level, risk_label, headline, risk_basis, ingredients_to_watch,
     analysis_ingredients, reasons, recommendation, sources}

    畫面只顯示 low／medium／high／insufficient 與對應中文字，不顯示任何
    內部數字分數，不重新計分——risk_level 完全沿用 context 既有的
    generate_demo_report() 計分結果，這裡純粹是呈現層轉換。

    Round B.1 Task 17：「資料庫沒有查到已知交互作用紀錄」不等於「低風險」
    ——舊版邏輯把任何不是 low／medium／high 的原始值（通常是完全沒有 claims
    也沒有交互作用時的 "unknown"）直接預設成 "low"，等於把「沒有證據」講成
    「證據顯示安全」。

    Round B.2 Task 14／15：進一步發現，即使 raw_risk_level 真的是明確的
    low／medium／high，那也是 generate_demo_report() 依「這次宣稱文字有沒有
    誇大特徵」算出的 claim-analysis 風險等級，跟「這個成分本身有沒有已知
    交互作用」是完全不同的問題，同樣不能直接當成 ingredient risk 顯示——
    這裡改成完全不讀取 context["risk_level"]，ingredient_risk_status 只依
    interaction_warnings 各自的 severity 決定（見 _max_interaction_severity()），
    不影響 context 本身的 risk_level（backend claim-analysis 計分完全不變，
    那個欄位仍給其他既有呼叫端使用）。
    """
    context = context or {}
    interaction_warnings = context.get("interaction_warnings") or []
    label_warnings = _dedupe_list(context.get("label_warnings"))

    max_severity = _max_interaction_severity(interaction_warnings)
    # Task 15：High／medium／low 只在真的有對應 severity 的
    # interaction_warnings 時才會出現；沒有已知交互作用（不論成分資料
    # 有沒有）一律落在 display-only 的 "insufficient" 中性狀態，headline
    # 依「有沒有成分證據」進一步區分措辭（見下方）。
    ingredient_risk_status = max_severity if max_severity in {"low", "medium", "high"} else "insufficient"
    risk_label = RISK_LEVEL_LABELS[ingredient_risk_status]

    product_name = context.get("product_name") or "本次查詢的產品"
    # Task 5／6：優先使用 ingredient_evidence（可能來自官方產品紀錄，也可能
    # 來自圖片／頁面辨識），沒有時才 fallback 回舊的 verified_ingredients
    # 欄位（維持向後相容，例如既有測試直接建構 context dict）。
    ingredient_evidence = _dedupe_list(context.get("ingredient_evidence"))
    verified_ingredients = _dedupe_list(context.get("verified_ingredients"))
    evidence_source = context.get("ingredient_evidence_source") or (
        INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT if verified_ingredients else INGREDIENT_EVIDENCE_SOURCE_NONE
    )
    all_ingredients = ingredient_evidence or verified_ingredients
    is_official_record = evidence_source == INGREDIENT_EVIDENCE_SOURCE_VERIFIED_PRODUCT
    # Release Acceptance Fix RA-1 Task C：官方警語／宣稱文字明確提及的
    # 部分成分（見 resolve_ingredient_evidence_status()）——不是完整成分
    # 表，只在完全沒有結構化成分清單時才作為 fallback 顯示依據。
    official_mentions = _dedupe_list(context.get("official_ingredient_mentions"))

    # Task 18／15：Answer-First——第一件事一定是直接回答「現在需不需要
    # 注意」，不是只丟出一個 high／medium／low 字樣讓使用者自己猜為什麼；
    # 措辭與 risk_label 使用同一套嚴重程度字眼（需特別留意／建議留意／
    # 一般注意），與既有 SEVERITY_LABELS（templates.py，interaction 詳情卡
    # 已經在用）一致，不建立第二套用語。
    emoji = RISK_LEVEL_EMOJI.get(ingredient_risk_status, "🟡")
    if interaction_warnings:
        top = interaction_warnings[0]
        subject = top.get("subject") or ""
        obj = top.get("object") or ""
        mechanism = str(top.get("reason_mechanism") or "").strip()
        if subject and obj:
            pair_text = f"「{subject}」與「{obj}」"
        else:
            pair_text = f"「{subject or obj}」" if (subject or obj) else "本次詢問的搭配"
        headline = f"【目前判斷】{emoji} {risk_label}。{pair_text}存在需要注意的搭配資訊{('，' + mechanism) if mechanism else '。'}"
    elif not all_ingredients and official_mentions:
        # Release Acceptance Fix RA-1 Section 7：完整成分表未取得，但官方
        # 警語／宣稱明確提到本品含哪些成分——這是有用的 partial evidence，
        # 不能跟「完全沒有任何成分資訊」用同一句「資料不足」帶過。
        headline = (
            f"【目前判斷】⚪ 目前官方紀錄沒有提供「{product_name}」的完整成分表，"
            f"但官方警語／宣稱明確提到本品含「{'、'.join(official_mentions[:3])}」。"
        )
    elif not all_ingredients:
        # Task 15：完全沒有成分證據——「資料不足，無法判定明確風險」，
        # 不是「沒有查到已知交互作用」（那句話暗示至少查過成分，這裡連
        # 成分資料都沒有）。
        headline = f"【目前判斷】⚪「{product_name}」目前資料不足，無法判定明確風險。"
    else:
        # Task 15：有成分證據、但沒有任何已知交互作用紀錄——誠實說「沒有
        # 查到」，不是「低風險」。
        headline = "【目前判斷】⚪ 目前未發現已知交互作用，但資料仍有限。"

    # Section 7：完全沒有結構化成分清單時，才 fallback 用官方部分提及成分，
    # 不得跟結構化清單混在一起顯示，避免使用者誤以為那是完整成分表。
    effective_ingredients = all_ingredients or official_mentions
    ingredients_to_watch = effective_ingredients[:5] or ["本次未取得可驗證的成分資料。"]
    # Task 20：Top 3 成分作用摘要用的「真正成分名稱」清單，不含
    # ingredients_to_watch 可能出現的「本次未取得可驗證的成分資料」placeholder
    # 字串——main.py 用這個欄位去查 HAS_EFFECT，不是去查一句提示文字。
    analysis_ingredients = effective_ingredients[:3]

    # Task 19：判斷依據——只能來自這次真的算出來的 evidence 欄位，最多 3 點，
    # 不是 GPT 生成的推理，也不得暗示「官方產品紀錄未找到」本身就是成分
    # 高風險的原因。
    risk_basis: list[str] = []
    if interaction_warnings:
        risk_basis.append(f"查到 {len(interaction_warnings)} 筆相關交互作用紀錄。")
    if label_warnings:
        risk_basis.append(f"包裝上有 {len(label_warnings)} 項需要留意的警語。")
    if not interaction_warnings and all_ingredients:
        risk_basis.append(f"{len(all_ingredients)} 個主要成分目前沒有足夠交互作用資料。")
    if all_ingredients and not is_official_record:
        risk_basis.append("官方產品紀錄未找到，以下依圖片／頁面辨識出的成分分析。")
    if not all_ingredients and official_mentions:
        risk_basis.append("完整成分表目前未取得，以下為官方警語／宣稱明確提及的部分成分。")
    if not risk_basis:
        risk_basis.append("目前沒有足夠資料可供判斷，建議提供更完整的產品資訊。")
    risk_basis = risk_basis[:3]

    reasons = []
    for item in interaction_warnings[:3]:
        subject = item.get("subject", "")
        obj = item.get("object", "")
        mechanism = str(item.get("reason_mechanism") or "").strip()
        if subject and obj:
            reasons.append(f"「{subject}」與「{obj}」同時使用時，{mechanism or '可能產生交互作用'}。")
        elif mechanism:
            reasons.append(mechanism)
    if not reasons:
        reasons = ["目前資料庫未比對到已知的交互作用紀錄，但這不代表完全沒有風險。"]

    recommendation = (
        "建議先諮詢醫師或藥師，確認是否可與您目前使用的其他產品或藥物一併使用。"
        if interaction_warnings
        else "建議仍留意產品標示的每日建議攝取量，如有疑慮請諮詢醫師或藥師。"
    )

    sources = context.get("source_summary") or ["產品資料庫", "系統知識庫"]

    # Task 5：明確區分「官方產品紀錄」與「圖片／頁面辨識出的成分」，不得讓
    # 使用者誤以為每一筆都是已驗證的官方資料。
    evidence_note = (
        None
        if is_official_record or not all_ingredients
        else "以下成分為根據圖片／頁面辨識出的資訊，尚未經官方產品紀錄驗證。"
    )
    if not all_ingredients and official_mentions:
        evidence_note = "完整成分表目前未取得，以上僅為官方警語／宣稱明確提及的部分成分，不是完整成分表。"

    ingredient_evidence_status = context.get("ingredient_evidence_status") or (
        INGREDIENT_EVIDENCE_STATUS_OFFICIAL_PARTIAL_MENTION
        if not all_ingredients and official_mentions
        else None
    )

    return {
        # Round B.2 Task 14／15：risk_level／ingredient_risk_status 是同一個
        # 值的兩個鍵名——risk_level 保留給既有呼叫端（templates.py／既有
        # 測試）沿用，ingredient_risk_status 是本輪 ticket 使用的正式名稱，
        # 兩者故意保持同步，不是兩套不同的判斷。
        "risk_level": ingredient_risk_status,
        "ingredient_risk_status": ingredient_risk_status,
        "risk_label": risk_label,
        "headline": headline,
        "risk_basis": risk_basis,
        "ingredients_to_watch": ingredients_to_watch,
        "analysis_ingredients": analysis_ingredients,
        "reasons": reasons[:3],
        "recommendation": recommendation,
        "sources": sources,
        "is_official_record": is_official_record,
        "evidence_note": evidence_note,
        "ingredient_evidence_status": ingredient_evidence_status,
        "official_ingredient_mentions": official_mentions,
    }


# Round B.1 Task 20／21／22／23：成分作用資訊（重用既有 Ingredient→
# HAS_EFFECT→Effect 檢索，main.py::run_ingredient_effect_retrieval()，不建立
# 新資料）。Effect 只用來回答「這個成分通常做什麼」，完全不參與、也不影響
# risk_level 計分——risk 仍然只看 interaction_warnings／既有 evidence，見
# build_ingredient_risk_view()；這裡純粹是額外的說明性資訊。
# Round B.2.9 Task H：這裡本來就是「作用」欄位的內容本身，不能再帶
# 「作用資訊：」前綴——templates.py 顯示時固定會加上「作用：」這個欄位
# 標籤（見 _ingredient_effect_summary_block()），兩者相加會變成「作用：
# 作用資訊：……」這種重複標籤（真實 LINE E2E 發現的顯示錯誤）。
EFFECT_NOT_COLLECTED_NOTE = "目前系統知識庫尚未收錄足夠資料。"


def build_ingredient_effect_summaries(
    top_ingredients: list, effect_results: dict, interaction_warnings: list, limit: int = 3
) -> list:
    """把 main.py 已經查好的 HAS_EFFECT 結果（effect_results：
    {ingredient_name: run_ingredient_effect_retrieval() 回傳的 dict}）轉成
    「【成分名】作用：.../本次提醒：...」精簡結構。

    limit 預設 3，供 Primary Card 使用（Task 24：Progressive Disclosure，
    主卡最多顯示 3 個主要成分）；「查看全部成分與作用」postback（Task 25）
    需要完整清單時，呼叫端會傳入更大的 limit，不受主卡的 3 項上限。

    「本次提醒」只來自這次真的算出來的 interaction_warnings（該成分是不是
    subject／object 之一），不是 Effect 資料本身——Effect 沒有查到
    （status != "found" 或沒有 effects）時，誠實顯示「目前系統知識庫尚未
    收錄足夠資料」，不得由 GPT 補功效（Task 22）。
    """
    warnings_by_ingredient: dict[str, list] = {}
    for item in interaction_warnings or []:
        if not isinstance(item, dict):
            continue
        for key in ("subject", "object"):
            name = item.get(key)
            if name:
                warnings_by_ingredient.setdefault(name, []).append(item)

    summaries = []
    for ingredient in (top_ingredients or [])[:limit]:
        effect_result = (effect_results or {}).get(ingredient) or {}
        effects = effect_result.get("effects") or []
        has_effect_data = effect_result.get("status") == "found" and bool(effects)

        if has_effect_data:
            effect_names = [
                item.get("name") for item in effects if isinstance(item, dict) and item.get("name")
            ][:3]
            effect_text = "、".join(effect_names) if effect_names else None
            effect_source_note = _build_effect_source_note(effects)
        else:
            effect_text = None
            effect_source_note = None

        related_warnings = warnings_by_ingredient.get(ingredient) or []
        if related_warnings:
            top = related_warnings[0]
            other = top.get("object") if top.get("subject") == ingredient else top.get("subject")
            mechanism = str(top.get("reason_mechanism") or "").strip()
            if other:
                reminder = f"與「{other}」搭配需留意，{mechanism or '可能產生交互作用'}。"
            else:
                reminder = mechanism or "本次搭配需留意。"
        else:
            reminder = "目前未查到相關交互作用紀錄。"

        summaries.append(
            {
                "ingredient": ingredient,
                # Task 22：沒查到 HAS_EFFECT 資料時誠實顯示「尚未收錄足夠
                # 資料」，不得由 GPT 補功效；effect_source_note 只在真的有
                # 查到資料時才有值，供 Task 23 provenance 顯示使用。
                "effect_display": effect_text if has_effect_data else EFFECT_NOT_COLLECTED_NOTE,
                "effect_source_note": effect_source_note,
                "reminder": reminder,
                # Round B.2.9 Task H：結構化狀態欄位，供 templates.py 判斷要不要
                # 把多個 not_found 成分聚合成一句話，不再依賴比對顯示文字字串
                # 本身（避免文案調整時連動壞掉聚合邏輯）。
                "effect_status": "found" if has_effect_data else "not_found",
                "interaction_note": reminder,
            }
        )
    return summaries


def build_full_label_view(context: dict) -> dict:
    """Task 8：「查看完整標示」postback 用的完整標示資訊（不受 Primary Card
    的精簡字數預算限制，使用者明確點擊才會看到，可以完整顯示）。

    完全沿用 Task 6 存進 Analysis Context 的語意萃取快照（label_ingredients／
    label_active_ingredients／label_warnings／label_allergen_info／
    label_usage／label_net_content／ingredient_evidence），不重新查詢或
    重新萃取；官方產品紀錄的 verified_ingredients（如果有）優先於圖片／頁面
    辨識出的成分列表。
    """
    context = context or {}
    product_name = context.get("product_name") or "本次查詢的產品"

    ingredients = _dedupe_list(context.get("verified_ingredients")) or _dedupe_list(
        context.get("ingredient_evidence")
    ) or _dedupe_list(context.get("label_active_ingredients")) or _dedupe_list(
        context.get("label_ingredients")
    )

    return {
        "product_name": product_name,
        "ingredients": ingredients or ["本次未取得可辨識的成分資料。"],
        "usage": context.get("label_usage") or None,
        "warnings": _dedupe_list(context.get("label_warnings")),
        "allergen_info": _dedupe_list(context.get("label_allergen_info")),
        "net_content": context.get("label_net_content") or None,
        # Final Real-LINE Acceptance Defect 3：讓 templates.build_full_label_flex()
        # 可以依這次證據的實際來源類型調整標題（例如零售頁面截圖不該標成
        # 「完整標示資訊」），見 EVIDENCE_SOURCE_LABELS 的完整說明。
        "evidence_source_type": context.get("evidence_source_type"),
    }


# Professor Release A3 Task 7：URL 主卡「查看產品資料」上限，先顯示合理數量
# 即可（不是完整成分表），完整內容仍在 backend／Analysis Context。
URL_PRODUCT_DATA_MAX_INGREDIENTS = 7


def build_url_product_data_view(context: dict) -> dict:
    """Task 7：URL 主卡「查看產品資料」postback 用的內容。

    與 Task 8 的 build_full_label_view()（Image 主卡「查看完整標示」）刻意
    分開一個獨立函式，即使兩者目前實作類似：URL 情境需要額外顯示品牌，
    且官方查證狀態的措辭與 Image 情境不同（見下方 official_record_found），
    分開才不會為了改 URL 措辭而牽動 Image 既有行為（本輪不得修改 Image
    flow）。完全沿用 Analysis Context 已存的語意萃取快照
    （semantic_ingredients／semantic_usage／semantic_net_content，見
    main.py _create_url_claim_analysis_context()），不重新查詢或萃取。
    """
    context = context or {}
    product_name = context.get("product_name") or context.get("semantic_product_name")
    brand_name = context.get("brand_name") or context.get("semantic_brand_name")

    ingredients = (
        _dedupe_list(context.get("semantic_ingredients"))
        or _dedupe_list(context.get("ingredient_evidence"))
        or _dedupe_list(context.get("label_active_ingredients"))
        or _dedupe_list(context.get("label_ingredients"))
    )

    return {
        "product_name": product_name,
        "brand_name": brand_name,
        "ingredients": ingredients[:URL_PRODUCT_DATA_MAX_INGREDIENTS],
        "usage": context.get("semantic_usage") or context.get("label_usage") or None,
        "net_content": context.get("semantic_net_content") or context.get("label_net_content") or None,
        # Task 7：不得把品牌官網／網頁內容顯示成官方查證結果——這裡只是
        # 「這次是否真的有查到官方產品紀錄」的旗標，由呼叫端（templates.py）
        # 決定要顯示哪一句誠實說明，不在這裡直接寫死文案。
        "official_record_found": bool(context.get("official_record_found")),
    }


# Task 3／12：交互作用查詢「查看詳細原因」postback 最多列出 5 筆，其餘用
# overflow_count 提示「另有 X 項已分析，此處僅列出較重要項目」，不整批塞爆
# 這張延伸卡片（延伸卡片本身不受主卡字數預算限制，但仍要有合理上限）。
INTERACTION_DETAIL_MAX_ITEMS = 5


# RA-3 Section 6：Interaction Detail 必須真正使用既有的 reason_mechanism
# ——舊版 build_interaction_detail_view() 主要取 symptoms／description，
# 跟 Primary 卡（templates.build_interaction_flex()）顯示的內容重複，
# reason_mechanism 這個既有欄位完全沒被用到。這裡不新增任何藥理
# pathway／臨床比例／發生率／劑量門檻的猜測，只在資料集確實沒有這些
# 欄位時，誠實說明「目前資料不足以判斷個別劑量差異或實際發生機率」。
INTERACTION_DETAIL_EVIDENCE_BOUNDARY_NOTE = "目前資料不足以判斷個別劑量差異或實際發生機率。"

NO_REASON_MECHANISM_FALLBACK = "目前資料庫沒有進一步的機制說明。"
NO_SYMPTOMS_FALLBACK = "目前資料庫沒有進一步的影響說明。"


def has_meaningful_interaction_detail(interaction_warnings: list) -> bool:
    """RA-3 Section 6.3：Information Gain Gate——Primary 卡只顯示第一筆
    interaction_warning 的 symptoms，如果 Detail 比起來沒有新增任何實質
    evidence（沒有第二筆以上的項目、也沒有非空的 reason_mechanism 可以
    多講），就不該顯示「查看判斷依據」按鈕，不能只是換個樣式重複同一件
    事。
    """
    if not interaction_warnings:
        return False
    if len(interaction_warnings) >= 2:
        return True
    top = interaction_warnings[0]
    return bool(str(top.get("reason_mechanism") or "").strip())


def build_interaction_detail_view(context: dict) -> dict:
    """Task 3／RA-3 Section 6.2：「查看判斷依據」postback 用的完整交互
    作用原因列表——【為什麼需要留意】用 reason_mechanism（既有欄位，過去
    完全沒被用到）、【可能影響】用 symptoms（跟 Primary 一致，不是重複而
    是補充完整列表，不只第一筆）、【證據邊界】固定誠實聲明（資料集本身
    沒有 dose／incidence／個別機率欄位）、【資料來源】沿用既有措辭。

    完全沿用建立 Analysis Context 當時已經算好的 interaction_warnings（見
    main.py _create_interaction_analysis_context()，直接複用
    generate_interaction_report() 的既有計分結果），不重新查詢知識庫、不
    重新計分，不自行補藥理 pathway／臨床比例／發生率／劑量門檻。
    """
    context = context or {}
    interaction_warnings = context.get("interaction_warnings") or []

    items = []
    for item in interaction_warnings[:INTERACTION_DETAIL_MAX_ITEMS]:
        subject = item.get("subject", "")
        object_ = item.get("object", "")
        severity_label = _user_facing_severity_label(item.get("severity"))
        reason_mechanism = str(item.get("reason_mechanism") or "").strip() or NO_REASON_MECHANISM_FALLBACK
        symptoms = str(item.get("symptoms") or "").strip() or NO_SYMPTOMS_FALLBACK
        items.append(
            {
                "subject": subject, "object": object_, "severity_label": severity_label,
                "reason_mechanism": reason_mechanism, "symptoms": symptoms,
            }
        )
    overflow_count = max(len(interaction_warnings) - INTERACTION_DETAIL_MAX_ITEMS, 0)

    return {
        "items": items,
        "overflow_count": overflow_count,
        "evidence_boundary_note": INTERACTION_DETAIL_EVIDENCE_BOUNDARY_NOTE,
        "disclaimer": context.get("knowledge_disclaimer") or "",
        "sources": context.get("source_summary") or ["系統交互作用知識庫"],
    }


# Task 12：URL「查看詳細分析」postback 的上限，超過的部分只用 overflow 提示，
# 不整批塞爆延伸卡片。
URL_DETAIL_MAX_CLAIMS = 5
URL_DETAIL_MAX_EVIDENCE = 3
URL_DETAIL_MAX_OTHER_RISKS = 3
# A3.2 Task 5／9：頁面其他宣傳元素最多顯示 3 項，且是中性描述（不指名
# 「協助微胖」「幫你減重」這類原始行銷文字，避免使用者誤以為這是系統在
# 幫忙轉述宣稱內容）。
PAGE_CONTEXT_DISPLAY_MAX_ITEMS = 3
PAGE_CONTEXT_DISCLAIMER = "以下是同一網頁其他區域的宣傳內容，未確認是針對目前產品。"


def build_url_detailed_analysis_view(context: dict) -> dict:
    """Task 12／A3.2 Task 9：URL 主卡「查看詳細分析」postback 用的完整內容，
    分成兩區：

    A. 目前產品宣稱（target_scoped_claims）：完全沿用建立 Analysis Context
       當時（generate_demo_report()／generate_safety_query_report() 既有
       欄位，A3.2 起這些欄位本身已經是 target-scoped，見
       report_agent._normalize_combined_semantic_source()）已經算好的
       main_claims／other_claims／endorsement_claims／risk_signals，不重新
       分析、不重新判定風險層級。
    B. 頁面其他宣傳元素（page_context_claims，可選，最多 3 項）：同一網頁
       其他區域（例如推薦其他產品、純品牌／醫師代言 Banner）的宣傳內容，
       中性描述、不當成 target product 的風險判定依據，並附上明確聲明。

    兩區不得混在一起顯示。
    """
    context = context or {}
    main_claims = _dedupe_list(context.get("main_claims"))
    other_claims = _dedupe_list(context.get("other_claims"))
    endorsement_claims = _dedupe_list(context.get("endorsement_claims"))
    risk_signals = _dedupe_list(context.get("risk_signals"))

    all_claims = main_claims + other_claims
    claims_shown = all_claims[:URL_DETAIL_MAX_CLAIMS]
    claims_overflow = max(len(all_claims) - URL_DETAIL_MAX_CLAIMS, 0)

    evidence_shown = endorsement_claims[:URL_DETAIL_MAX_EVIDENCE]
    evidence_overflow = max(len(endorsement_claims) - URL_DETAIL_MAX_EVIDENCE, 0)

    other_risks_shown = risk_signals[:URL_DETAIL_MAX_OTHER_RISKS]
    other_risks_overflow = max(len(risk_signals) - URL_DETAIL_MAX_OTHER_RISKS, 0)

    total_overflow = claims_overflow + evidence_overflow + other_risks_overflow

    # B 區：page_context_claims／page_context_evidence_mentions 只用來判斷
    # 「有沒有其他宣傳元素」，顯示文字一律用中性描述（不逐字轉述原始行銷
    # 話術），避免使用者誤以為系統在幫忙宣傳，也避免把「協助微胖」這類文字
    # 原封不動地顯示出來造成二次誤導。
    page_context_claims = context.get("page_context_claims") or []
    page_context_evidence = context.get("page_context_evidence_mentions") or []
    page_context_items: list[str] = []
    if page_context_claims:
        page_context_items.append(f"頁面其他區域另有 {len(page_context_claims)} 項相關宣傳內容")
    if page_context_evidence:
        page_context_items.append(f"頁面其他區域出現 {len(page_context_evidence)} 項專家／得獎等佐證內容")
    if page_context_items:
        page_context_items.append("此類內容未確認是針對目前查詢產品")
    page_context_items = page_context_items[:PAGE_CONTEXT_DISPLAY_MAX_ITEMS]

    return {
        "claims": claims_shown or ["本次輸入內容中未擷取到明確的健康或功效宣稱文字。"],
        "evidence": evidence_shown,
        "other_risks": other_risks_shown,
        "overflow_count": total_overflow,
        "risk_reason": context.get("risk_reason") or "",
        "regulation_notice": context.get("regulation_notice") or "",
        "page_context_items": page_context_items,
        "page_context_disclaimer": PAGE_CONTEXT_DISCLAIMER if page_context_items else None,
    }
