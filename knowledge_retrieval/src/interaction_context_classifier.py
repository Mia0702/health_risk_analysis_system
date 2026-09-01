from __future__ import annotations

import re

from config.entity_aliases import get_aliases

# 核心原則：「查得到可能交互作用」不等於「使用者目前確實正在同時使用」。
# 這裡只依規則判斷使用者這次輸入屬於下列哪一種情境，圖片／語音／文字三種輸入
# 共用同一套判斷（輸入來源只影響 raw_text 的產生方式，不影響這裡的判斷邏輯）。
#
# 四種狀態：
#   product_only      使用者只提供一項產品／成分，沒有表示同時使用其他項目。
#   pair_query        使用者明確詢問兩項東西能否搭配，但未表示自己目前正在同時使用。
#   confirmed_co_use   使用者明確表示自己正在／目前有／已經同時使用兩項以上項目。
#   uncertain          語音辨識不完整、字詞不確定等，無法確認使用者實際狀況。

_UNCERTAIN_MARKER_PATTERN = re.compile(r"……|\.\.\.|好像|不確定|聽不清楚|沒聽清楚|不太確定")

_NEGATION_PATTERN = re.compile(r"(?:沒有|没有|不是|沒|没)(?:在)?(?:吃|服用|使用)")

_CONFIRMED_PATTERN = re.compile(
    r"(?:正在|已經在|已在|一直在|一直有|現在有|目前有|同時服用|同時使用|同時吃|"
    r"有在吃|有在服用|有吃|有服用|有使用|在吃|在服用|在使用)"
)

_HYPOTHETICAL_OR_QUESTION_PATTERN = re.compile(
    r"(?:如果|假如|要是|倘若|嗎|可以.*一起|能不能|能否|可不可以|一起吃|一起用|一起服用|會怎樣|會不會)"
)

# RA-3 Section 2：P0 root cause fix——「魚油跟紅麴」「紅麴跟魚油」這類
# 沒有「可以一起吃嗎」等疑問句型、但明確用「跟／和／與」把兩個項目連在
# 一起的說法，語意上就是在問／描述這兩者的搭配組合，不能因為沒有疑問語氣
# 就退回 mentioned_no_context（進而讓整次查詢被判成 product_only，真實
# LINE 案例已確認資料庫其實查得到魚油×紅麴的已收錄交互作用，卻因為這裡
# 誤判而完全不計分）。只有連接詞本身還不夠——必須同一個 clause 裡「同時」
# 出現另一個已知的 interaction target（見 _classify_clause() 的
# other_terms 參數），才視為 pair_query，避免「我跟朋友一起去買魚油」這種
# 「跟」字純粹是介系詞、沒有第二個搭配標的的句子被誤判。
_PAIRING_CONNECTOR_PATTERN = re.compile(r"跟|和|與")

_CLAUSE_SPLIT_PATTERN = re.compile(r"[，,。！!?？\n]")


def _split_clauses(text: str) -> list[str]:
    return [clause for clause in _CLAUSE_SPLIT_PATTERN.split(text) if clause.strip()]


def _clause_contains_term(clause: str, term: str) -> bool:
    lowered = clause.lower()
    if term and term.lower() in lowered:
        return True
    for alias in get_aliases(term):
        if alias and alias.lower() in lowered:
            return True
    return False


def _classify_clause(clause: str, other_terms: list[str] | None = None) -> str:
    if _NEGATION_PATTERN.search(clause):
        return "negated"
    if _CONFIRMED_PATTERN.search(clause) and not _HYPOTHETICAL_OR_QUESTION_PATTERN.search(clause):
        return "confirmed"
    if _HYPOTHETICAL_OR_QUESTION_PATTERN.search(clause):
        return "pair_query"
    if other_terms and _PAIRING_CONNECTOR_PATTERN.search(clause):
        for other in other_terms:
            if _clause_contains_term(clause, other):
                return "pair_query"
    return "mentioned_no_context"


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    unique: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def classify_interaction_context(raw_text: str | None, subjects: list[str] | None, objects: list[str] | None) -> dict:
    """依使用者這次輸入的原始文字（文字訊息原文／OCR 辨識文字／語音逐字稿，
    三種輸入共用同一份欄位與同一套規則），判斷這次查詢屬於哪一種
    interaction context，並標出否定／確認／搭配詢問的項目，供後續計分與
    顯示使用。
    """
    text = (raw_text or "").strip()
    subjects = subjects or []
    objects = objects or []

    if _UNCERTAIN_MARKER_PATTERN.search(text):
        return {
            "interaction_context_status": "uncertain",
            "interaction_risk_scope": "clarification_required",
            "user_mentioned_items": _dedupe(list(objects)),
            "confirmed_user_items": [],
            "negated_user_items": [],
            "requested_pair_items": [],
        }

    if not objects:
        return {
            "interaction_context_status": "product_only",
            "interaction_risk_scope": "informational",
            "user_mentioned_items": [],
            "confirmed_user_items": [],
            "negated_user_items": [],
            "requested_pair_items": [],
        }

    clauses = _split_clauses(text) if text else []
    if not clauses and text:
        clauses = [text]

    negated: list[str] = []
    confirmed: list[str] = []
    pair: list[str] = []

    for obj in objects:
        obj_clauses = [clause for clause in clauses if _clause_contains_term(clause, obj)]
        if not obj_clauses:
            # 找不到這個項目對應的語境（例如沒有 raw_text 可比對）時，不得視為
            # 已確認同時使用，只能落在語境不明，不進入任何計分清單。
            continue

        other_terms = [other for other in objects if other != obj]
        clause_kinds = {_classify_clause(clause, other_terms) for clause in obj_clauses}
        if "negated" in clause_kinds:
            negated.append(obj)
        elif "confirmed" in clause_kinds:
            confirmed.append(obj)
        elif "pair_query" in clause_kinds:
            pair.append(obj)
        # 其餘（只是單純提到、沒有明確動詞語境）不歸類為 confirmed 或 pair，
        # 避免「一句話同時出現兩個成分名稱」就被誤判為同時使用或明確詢問搭配。

    if confirmed:
        status, scope = "confirmed_co_use", "personal"
    elif pair:
        status, scope = "pair_query", "combination"
    else:
        status, scope = "product_only", "informational"

    return {
        "interaction_context_status": status,
        "interaction_risk_scope": scope,
        "user_mentioned_items": _dedupe(confirmed + pair + negated),
        "confirmed_user_items": _dedupe(confirmed),
        "negated_user_items": _dedupe(negated),
        "requested_pair_items": _dedupe(pair),
    }
