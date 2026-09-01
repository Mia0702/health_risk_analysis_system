"""Professor Release Round B — Structured Multimodal Merge。

多張圖片的語意萃取結果不能無條件字串拼接（all_ocr_text = text1+text2+text3
當成唯一 truth），必須逐欄位 structured merge，並保留「這個值來自哪張圖片」
的來源追蹤，供 identity conflict 判斷與除錯使用（見 source_map）。

重用既有的 normalize／dedupe 慣例（與 report_agent.py A3/A3.1 系列同款輕量
邏輯，這裡獨立實作一份，避免跨模組 import 私有函式），不建立新的 alias
dictionary、不用 LLM 猜測哪個品牌／產品才是對的——多張圖片辨識到不同品牌／
產品時，明確標記 identity_conflicts，不 silently 選一個（same brand !=
same product，沿用 A3.1 已建立的原則）。
"""

from __future__ import annotations

import calendar
import re
from datetime import date

# Round B.1 Task 10：尾端劑型 suffix，僅用於 identity 比對正規化，
# display value 一律保留原始辨識文字。順序有意義——「軟膠囊」必須排在
# 「膠囊」前面，否則「軟膠囊」會先被「膠囊」規則命中而漏掉開頭的「軟」字。
_DOSAGE_FORM_SUFFIXES = ["軟膠囊", "膠囊", "錠劑", "錠", "顆粒"]

# 常見標點（全形／半形），identity 比對時視為雜訊拿掉，不影響 display value。
_PUNCTUATION_PATTERN = re.compile(r"[·．、,\.\-_／/]")
_PAREN_PATTERN = re.compile(r"[（(]([^（()）]*)[）)]")

# Professor Release Round B.3.1 Task D：entities.products 有時會同時收錄
# 同一張圖片上的多種產品名稱表述（例如中文品名與英文品名並列印在同一包裝
# 上），這是 Product Retrieval 需要嘗試的合理候選（見 main.py
# _run_product_retrieval_with_name_variants()），因此這裡把它們一併納入
# product_candidates，不再只看 label_information.product_name 單一欄位。
# 但 entities.products 偶爾也會混入泛用成分／類別詞彙（見 Round B.2.9 Task A
# 已修正的同類問題），必須先濾掉，避免這類詞彙變成 Product Retrieval 查詢
# 候選、比對到完全不相關的商業產品——與 main.py／
# research_pipeline/src/product_retrieval_bridge.py 的同名常數保持同步
# （純粹是泛用成分／類別詞彙清單，不是任何特定品牌，也不是醫療知識庫）。
_GENERIC_INGREDIENT_OR_CATEGORY_TERMS = {
    "魚油", "深海魚油", "omega-3", "omega3", "omega 3",
    "葉黃素", "紅麴", "紅曲",
    "維生素d", "維他命d", "維生素c", "維他命c", "維生素b", "維他命b",
    "dha", "epa", "益生菌", "膠原蛋白", "葡萄糖胺",
}

# Round B.1 Task 12／Round B.2.2 Task 8：只用 context 關鍵字判斷是否為
# 「成分／原料商標」或「原料供應商／原料大廠」，不 hardcode 任何特定商標
# 或供應商名稱（例如 CataLine／UC-II／Madeline／Lonza／VivoMega），規則
# 必須對任何未來出現的新商標／供應商文字同樣適用。真實案例：front image
# 抽到 brands=["配方時代","VivoMega"]，但原文是「來自挪威百年魚油大廠
# VivoMega」——VivoMega 是原料供應商，不是這個產品的品牌。
_TRADEMARK_CONTEXT_KEYWORDS = [
    "registered trademark",
    "trademark of",
    "manufactured by",
    "supplier",
    "商標",
    "註冊商標",
    "原料大廠",
    "原料供應商",
    "原料商",
    "大廠",
    "供應商",
]
_TRADEMARK_CONTEXT_WINDOW = 40


def _normalize_for_match(name) -> str:
    """粗略正規化以供比對是否為同一個目標，只處理大小寫、首尾空白、半形／
    全形空白，不做語意層面的同義詞判斷（例如不判斷「葉黃素」跟「金盞花
    萃取物（含葉黃素）」是同一件事——Task 15 明確要求不得暴力字面 merge）。

    仍保留給 usage／net_content 等「取第一個有值的來源」欄位的內部字面比對
    使用；product／brand identity 判斷改用下方更完整的
    _normalize_product_identity()。
    """
    if not isinstance(name, str):
        return ""
    return name.strip().casefold().replace(" ", "").replace("　", "")


def _strip_dosage_form_suffix(text: str) -> str:
    for suffix in _DOSAGE_FORM_SUFFIXES:
        if text.endswith(suffix):
            return text[: -len(suffix)]
    return text


def _normalize_product_identity(name) -> str:
    """Round B.1 Task 10：product／brand identity 判斷專用的 conservative
    normalization——只安全處理空格／常見標點／全半形／括號內完全相同 alias
    ／尾端劑型 suffix，不做大規模 fuzzy auto correction。display value 一律
    保留原始辨識文字，這裡的結果只用於 equality／conflict 判斷。

    範例：「阿鈣 晶立樂（阿鈣晶立樂）」與「阿鈣晶立樂膠囊」正規化後皆為
    「阿鈣晶立樂」，不再被誤判為 identity_conflict。
    """
    text = _normalize_for_match(name)
    if not text:
        return text
    text = _PUNCTUATION_PATTERN.sub("", text)
    match = _PAREN_PATTERN.search(text)
    if match:
        inner = match.group(1)
        outer = _PAREN_PATTERN.sub("", text)
        # 括號內文字與括號外文字實質相同（其一為另一子字串）時，視為同一件
        # 事的重複描述，只保留括號外本體；括號內容明顯是額外資訊（例如另一
        # 個不同的名稱）時保留原樣，不強行合併。
        if inner and outer and (inner == outer or inner in outer or outer in inner):
            text = outer
    text = _strip_dosage_form_suffix(text)
    return text


# Round B.2.2 Task 2：純比對用的別名，語意等同 _normalize_product_identity()
# ——ticket 用這個名稱指稱同一件事，這裡刻意保留舊名（既有呼叫端／測試
# 沿用）並提供這個別名，避免兩邊命名分裂。
_normalize_product_identity_for_comparison = _normalize_product_identity


def _strip_known_brand_prefix(product_core: str, brand_core: str) -> str:
    """Round B.2.2 Task 3：如果產品名稱正規化後開頭就是「已確認的品牌
    名稱」，比對時把這段品牌前綴拿掉——「配方時代85%高濃度頂級魚油」在
    已知品牌是「配方時代」時，比對核心會變成「85%高濃度頂級魚油」，才能
    跟同一產品另一張照片辨識到的「85%高濃度頂級魚油（高濃度魚油）」
    （正規化＋去括號重述後也是「85%高濃度頂級魚油」）正確判斷成同一個
    產品。只移除「同張／其他來源已明確辨識到的品牌」這個前綴，不做任何
    其他猜測性的前綴刪減。
    """
    if not product_core or not brand_core:
        return product_core
    if product_core.startswith(brand_core) and len(product_core) > len(brand_core):
        return product_core[len(brand_core):]
    return product_core


def _char_overlap_ratio(core_a: str, core_b: str) -> float:
    """粗略的字元集合重疊比例（Jaccard），只用於 Signal C 的「高重疊度」
    判斷，本身不足以單獨判定同一產品——一定要再搭配至少一項 supporting
    signal（見 _has_supporting_signal()），避免「都有魚油」「都有葉黃素」
    就被誤判成同一產品。
    """
    if not core_a or not core_b:
        return 0.0
    set_a, set_b = set(core_a), set(core_b)
    union = set_a | set_b
    if not union:
        return 0.0
    return len(set_a & set_b) / len(union)


def _has_supporting_signal(
    idx_a: int | None,
    idx_b: int | None,
    net_content_by_index: dict,
    manufacturer_by_index: dict,
    active_ingredients_by_index: dict,
    package_identifiers_by_index: dict,
) -> bool:
    """Round B.2.2 Task 5 Signal C：同品牌＋高重疊度之外，至少還要有一項
    具體的 supporting signal，才能判定同一產品——net_content 相同／
    manufacturer 相同／active ingredient 有重疊／package identifier 相同。
    """
    net_a, net_b = net_content_by_index.get(idx_a), net_content_by_index.get(idx_b)
    if net_a and net_b and _normalize_for_match(net_a) == _normalize_for_match(net_b):
        return True

    manufacturer_a, manufacturer_b = manufacturer_by_index.get(idx_a), manufacturer_by_index.get(idx_b)
    if manufacturer_a and manufacturer_b and _normalize_for_match(manufacturer_a) == _normalize_for_match(
        manufacturer_b
    ):
        return True

    # Task 6：只有 1 個成分重疊（例如都含「魚油」）不足以當 supporting
    # signal——同品牌底下的不同魚油產品很常只共用這一種成分名稱，這裡要求
    # 至少 2 項主要成分重疊，才算有意義的證據。
    ingredients_a = active_ingredients_by_index.get(idx_a) or set()
    ingredients_b = active_ingredients_by_index.get(idx_b) or set()
    if ingredients_a and ingredients_b and len(ingredients_a & ingredients_b) >= 2:
        return True

    identifiers_a = package_identifiers_by_index.get(idx_a) or set()
    identifiers_b = package_identifiers_by_index.get(idx_b) or set()
    if identifiers_a and identifiers_b and (identifiers_a & identifiers_b):
        return True

    return False


def _is_same_product_candidate(
    value_a: str,
    idx_a: int | None,
    value_b: str,
    idx_b: int | None,
    brand_core: str,
    net_content_by_index: dict,
    manufacturer_by_index: dict,
    active_ingredients_by_index: dict,
    package_identifiers_by_index: dict,
) -> bool:
    """Round B.2.2 Task 1／5：Same-Product Identity Resolution——multi-signal
    equivalence，不是單純的 normalized string exact equality。

    A. normalized core（已去品牌前綴）完全相同 → 同一產品。
    B. 較短的 core 完整包含在較長的 core 裡，且較短 core 長度 >= 4 個
       字元 → 同一產品（避免「魚油」這種太短、沒有辨識度的片段誤判）。
    C. 高字元重疊度（>=0.6）且至少一項 supporting signal（net_content／
       manufacturer／active ingredient overlap／package identifier）
       → 同一產品。

    B／C 都不額外要求「品牌完全相同」──呼叫端（_resolve_product_identity）
    只有在品牌沒有衝突時才會呼叫這裡，本身已經隱含「同品牌」前提。
    """
    core_a = _strip_known_brand_prefix(_normalize_product_identity_for_comparison(value_a), brand_core)
    core_b = _strip_known_brand_prefix(_normalize_product_identity_for_comparison(value_b), brand_core)
    if not core_a or not core_b:
        return False

    # Signal A
    if core_a == core_b:
        return True

    # Signal B
    shorter, longer = (core_a, core_b) if len(core_a) <= len(core_b) else (core_b, core_a)
    if len(shorter) >= 4 and shorter in longer:
        return True

    # Signal C
    if _char_overlap_ratio(core_a, core_b) >= 0.6 and _has_supporting_signal(
        idx_a, idx_b, net_content_by_index, manufacturer_by_index, active_ingredients_by_index, package_identifiers_by_index
    ):
        return True

    return False


def _pick_best_display_name(candidates: list[str]) -> str:
    """Round B.2.2 Task 7：多個 candidate 都判定為同一產品時，選「較完整、
    合理」的 display name——這裡用最長的原始字串（通常代表包含最多描述
    資訊，例如帶括號說明或帶品牌前綴的版本），不是隨便選第一個或最短的；
    display value 一律保留原始辨識文字，不做任何裁切。
    """
    return max(candidates, key=len)


def _resolve_product_identity(
    product_candidates: list[dict],
    brand_core: str,
    net_content_by_index: dict,
    manufacturer_by_index: dict,
    active_ingredients_by_index: dict,
    package_identifiers_by_index: dict,
) -> tuple[str | None, bool, list[str]]:
    """Round B.2.2 Task 1：Product identity 專用的 multi-signal 版本，取代
    直接沿用 _merge_identity_candidates() 的簡單「全部 normalize 後必須
    完全相同」判斷——那個規則太嚴格，會把「配方時代85%高濃度頂級魚油」與
    「85%高濃度頂級魚油（高濃度魚油）」這種同一產品的不同照片辨識結果，
    誤判成 identity_conflict（真實 LINE E2E 已確認的 false conflict）。

    做法：以第一個 candidate 為參考點，逐一用 _is_same_product_candidate()
    比對其餘每個 candidate；只要有任何一個不符合，就整批判定為
    conflict（不 silently 選一個，維持既有的保守原則）。
    """
    values = [c["value"] for c in product_candidates if c.get("value")]
    deduped_display = _dedupe(values)
    if not deduped_display:
        return None, False, []
    if len(deduped_display) == 1:
        return deduped_display[0], False, deduped_display

    # 同一個 display value 可能來自多個 source_index（極少見，但保守起見
    # 取第一個出現的 source_index 供 supporting signal 比對使用）。
    index_by_value: dict[str, int | None] = {}
    for candidate in product_candidates:
        value = candidate.get("value")
        if value and value not in index_by_value:
            index_by_value[value] = candidate.get("source_index")

    reference_value = deduped_display[0]
    reference_idx = index_by_value.get(reference_value)
    for value in deduped_display[1:]:
        idx = index_by_value.get(value)
        if not _is_same_product_candidate(
            reference_value,
            reference_idx,
            value,
            idx,
            brand_core,
            net_content_by_index,
            manufacturer_by_index,
            active_ingredients_by_index,
            package_identifiers_by_index,
        ):
            return None, True, deduped_display

    return _pick_best_display_name(deduped_display), False, deduped_display


def _package_identifiers_conflict(package_identifiers_by_index: dict) -> bool:
    """Round B.2.3 Task 4 Signal A：任兩張圖片各自都有明確的官方字號候選
    （衛部健食字號／註冊字號等，見 main.py::_extract_package_identifiers()），
    且彼此完全不重疊時，是「這兩張照片其實是不同產品」的鐵證——即使產品
    名稱字面看起來相似（甚至被 _is_same_product_candidate() 判定為同一
    產品），也不能讓文字巧合蓋掉包裝上明確、彼此矛盾的官方字號。
    """
    sets = [values for values in package_identifiers_by_index.values() if values]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            if not (sets[i] & sets[j]):
                return True
    return False


def _classify_identity_conflict_level(
    product_conflict: bool,
    product_candidate_values: list[str],
    product_index_by_value: dict,
    brand_conflict: bool,
    identifiers_conflict: bool,
    active_ingredients_by_index: dict,
) -> str:
    """Round B.2.3 Task 2-5：identity_conflict_level ∈ {"none","soft","hard"}。

    - none：沒有任何 product／brand 衝突。
    - hard：有強證據顯示這是「兩個不同的產品」，不是單純措辭／OCR 差異——
      不同的官方字號（Signal A）、品牌與產品核心「同時」明確不同
      （Signal B）、或產品核心相似度很低且雙方主要成分完全沒有重疊
      （Signal C）。刻意不把「manufacturer 不同」納入 hard 判斷——OEM／
      原料供應商本來就可能不同，不代表是不同產品（見 ticket Section 4
      的明確警告）。
    - soft：有衝突，但證據強度不到 hard——例如同品牌、產品名稱字面差異
      不小，但仍有一定重疊或不確定性，允許使用者確認是否為同一產品。
    """
    if not product_conflict and not brand_conflict:
        return "none"

    if identifiers_conflict:
        return "hard"

    if brand_conflict and product_conflict:
        return "hard"

    if product_conflict and len(product_candidate_values) >= 2:
        core_a = _normalize_product_identity_for_comparison(product_candidate_values[0])
        core_b = _normalize_product_identity_for_comparison(product_candidate_values[1])
        similarity = _char_overlap_ratio(core_a, core_b)
        shorter, longer = (core_a, core_b) if len(core_a) <= len(core_b) else (core_b, core_a)
        has_containment = bool(shorter) and shorter in longer
        idx_a = product_index_by_value.get(product_candidate_values[0])
        idx_b = product_index_by_value.get(product_candidate_values[1])
        ingredients_a = active_ingredients_by_index.get(idx_a) or set()
        ingredients_b = active_ingredients_by_index.get(idx_b) or set()
        both_have_ingredients = bool(ingredients_a) and bool(ingredients_b)
        ingredient_overlap = bool(ingredients_a & ingredients_b)
        if not has_containment and similarity < 0.3:
            if both_have_ingredients and not ingredient_overlap:
                return "hard"
            if not both_have_ingredients:
                # RA-2 Section 4：兩張都有明確、彼此完全不相似的 product
                # identity 本身就是 ticket 列出的 hard conflict 判斷依據之
                # 一，不應該因為其中一方沒有抽到成分資料（OCR／擷取失敗）
                # 就找不到重疊證據，反而降級成允許使用者一鍵覆蓋的 soft。
                # 只有在雙方都有成分且確實重疊時，才保留 soft（可能是同一
                # 產品的不同標示角度）。
                return "hard"

    return "soft"


def _is_secondary_trademark_brand(candidate: str, raw_text: str) -> bool:
    """Round B.1 Task 12：Trademark != Product Brand。

    如果這個 brand candidate 字串在該圖片 raw_analysis_text 裡「每一次」
    出現，前後 _TRADEMARK_CONTEXT_WINDOW 字內都出現「商標／註冊商標／
    registered trademark／trademark of」等 context 關鍵字，且沒有任何一次
    是在不同語境下出現，視為成分／原料商標，回傳 True——呼叫端應把它排除在
    會觸發 identity conflict 判斷的 primary brand_candidates 之外。

    candidate 完全沒有在 raw_text 中出現（例如 semantic extraction 從其他
    來源取得）時，保守回傳 False，不用猜的。
    """
    if not isinstance(candidate, str) or not candidate:
        return False
    if not isinstance(raw_text, str) or not raw_text:
        return False
    start = 0
    found_any = False
    while True:
        pos = raw_text.find(candidate, start)
        if pos == -1:
            break
        found_any = True
        window_start = max(0, pos - _TRADEMARK_CONTEXT_WINDOW)
        window_end = min(len(raw_text), pos + len(candidate) + _TRADEMARK_CONTEXT_WINDOW)
        window = raw_text[window_start:window_end]
        if not any(keyword in window for keyword in _TRADEMARK_CONTEXT_KEYWORDS):
            return False
        start = pos + len(candidate)
    return found_any


def _dedupe(items) -> list[str]:
    seen: list[str] = []
    for item in items or []:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text and text not in seen:
            seen.append(text)
    return seen


# Release Acceptance Fix RA-1 Task G／Section 18：Multilingual Ingredient
# Canonicalization——日文片假名／英文學名與中文慣用名稱本質是同一個成分
# （セサミン＝芝麻素、ビタミンE＝維生素E），user-facing 的「主要成分」
# 清單不該把同一個成分的不同語言表述重複列出。只收錄通用、已知的語言別名
# 對應（不是任何特定產品的 mapping），找不到對應就保留原文，不做任何
# 語意層面的猜測；raw label（完整標示）不受影響，只影響 active_or_key_
# ingredients 這份「主要成分」清單的顯示與去重。
_INGREDIENT_DISPLAY_CANONICAL_MAP = {
    "セサミン": "芝麻素",
    "ビタミンe": "維生素E",
    "ビタミンd": "維生素D",
    "vitamin e": "維生素E",
    "vitamin d": "維生素D",
    "vitamin c": "維生素C",
    "vitamin b": "維生素B",
}


def _canonicalize_ingredient_display_name(name: str) -> str:
    if not isinstance(name, str):
        return name
    stripped = name.strip()
    if not stripped:
        return stripped
    return _INGREDIENT_DISPLAY_CANONICAL_MAP.get(stripped.lower(), stripped)


def _dedupe_canonical_ingredients(items) -> list[str]:
    """先做語言別名正規化，再依正規化後的名稱去重——保留第一次出現時的
    canonical 顯示字串（如果第一次出現的是別名，仍會被轉成 canonical
    名稱，確保同一成分的所有表述都收斂成同一個顯示字串）。
    """
    seen: list[str] = []
    for item in items or []:
        if not isinstance(item, str):
            continue
        canonical = _canonicalize_ingredient_display_name(item.strip())
        if canonical and canonical not in seen:
            seen.append(canonical)
    return seen


# Round B.2.5（Usage-first Question Routing）／Round B.2.6（Usage Evidence
# Priority & Dosage Safety Closure）：Source-Aware Usage Evidence——先前
# 版本只取「第一張圖片的 usage 值」，其餘照片的食用方式資訊會被整段丟棄
# （真實案例：正面照片只有「一天2顆」，背面標示牌其實有更完整的「建議
# 隨餐或飯後搭配開水食用／一般保養每日2顆／食用方法：每日飯後搭配開水
# 食用，多食無益」）。
#
# Round B.2.6 P1 修正：單純把所有照片的 usage 句子無差別 union 後印出來
# 是不合格的——真實案例證明，包裝上「一般保養每日2顆」「加強保養早晚各
# 2顆」這類可能誘導使用者自行加量的次要／行銷式敘述，如果跟正式標示欄位
# （食用方法／食用量／建議用量／用法）與清楚的包裝劑量（一天2顆）不加
# 區分地並列顯示，等於系統在「建議」使用者可以自行加量，不是誠實呈現
# 包裝內容。這裡把每一句 usage clause 分類成四種 evidence_kind，Primary
# Answer 只採用前三種（正式標示／明確包裝劑量／補充用法說明），排除第四種
# （行銷／加量式次要敘述）；排除的內容仍完整保留在 usage_evidence（不會
# 從系統中消失，只是不會被當成系統對使用者的建議），且若排除的內容帶有跟
# Primary 不同結構的明確劑量，額外提供一句誠實提醒（不是「不同就整段
# 不顯示」，也不是「silently 選一個」）。
#
# 規則刻意全部使用通用關鍵字（食用方法／食用量／建議用量／用法／加強／
# 強效／密集／加量／加倍／早晚各／一般保養），不 hardcode 任何特定品牌或
# 產品名稱，對任何包裝文字都適用。
USAGE_EVIDENCE_KIND_FORMAL_LABEL = "formal_label_usage"
USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE = "explicit_package_dosage"
USAGE_EVIDENCE_KIND_USAGE_NOTE = "package_usage_note"
USAGE_EVIDENCE_KIND_PROMOTIONAL = "promotional_or_secondary_usage"
# Final Release Stabilization Section 14：Structured Usage Evidence
# Model——「一日請勿超過4顆」是攝取上限（maximum_limit），「每一份量4顆」
# 是營養標示的一份定義（serving_size），兩者都不是「建議每天吃多少」
# （recommended_dosage，仍歸類進既有 EXPLICIT_DOSAGE／FORMAL_LABEL）。
# 三者是不同語意維度，不該被當成互相矛盾的「劑量衝突」比較（見下方
# conflict 偵測只在 FORMAL_LABEL／EXPLICIT_DOSAGE 之間比較，MAXIMUM_LIMIT／
# SERVING_SIZE 刻意排除在外）。
USAGE_EVIDENCE_KIND_MAXIMUM_LIMIT = "maximum_limit_usage"
USAGE_EVIDENCE_KIND_SERVING_SIZE = "serving_size_usage"

_USAGE_EVIDENCE_PRIORITY = {
    USAGE_EVIDENCE_KIND_FORMAL_LABEL: 1,
    USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE: 2,
    USAGE_EVIDENCE_KIND_MAXIMUM_LIMIT: 2,
    USAGE_EVIDENCE_KIND_SERVING_SIZE: 2,
    USAGE_EVIDENCE_KIND_USAGE_NOTE: 3,
    USAGE_EVIDENCE_KIND_PROMOTIONAL: 4,
}

_USAGE_DOSAGE_PATTERN = re.compile(r"(?:[一二兩三四五六七八九十]+|\d+)\s*(?:顆|錠|包|粒|滴|匙|ml|毫升|mg|公克|g)")
_USAGE_CLAUSE_SPLIT_PATTERN = re.compile(r"[，,。！!；;\n]")
_USAGE_FORMAL_ANCHOR_PATTERN = re.compile(r"(?:食用方法|食用量|建議食用量|建議用量|用法)\s*[:：]")
# 「一般保養」「加強保養」等常見於保健食品包裝、依使用情境區分不同劑量的
# 行銷式敘述，跟「加強／強效／密集／加量／加倍／早晚各」同一類——都可能
# 誘導使用者自行選擇較高的攝取量，不得被當成系統對使用者的單一建議。
_USAGE_ESCALATION_PATTERN = re.compile(r"加強|強效|密集|加量|加倍|早晚各|一般保養")
_USAGE_FREQUENCY_PATTERNS = (
    ("twice_daily_each", re.compile(r"早晚各")),
    ("per_meal", re.compile(r"每餐")),
    ("daily_total", re.compile(r"每日|每天|一天|一日")),
)
# Section 14：攝取上限——「請勿超過」「不可超過」「每日上限」這類明確
# 表達「這是上限，不是建議量」的關鍵字，優先於一般數字劑量判斷。
_USAGE_MAXIMUM_LIMIT_PATTERN = re.compile(
    r"請勿超過|不可超過|不得超過|切勿超過|每日上限|每日不(?:得|可)?超過|最多(?:不超過)?"
)
# Section 14：每份量——營養標示常見的「每一份量／每份」，描述的是「一份
# 是多少」，不是「建議每天吃多少份」，兩者不能混為一談（見 Section 16）。
_USAGE_SERVING_SIZE_PATTERN = re.compile(r"每(?:一)?份(?:量)?|營養標示")


def _split_usage_clauses(text: str) -> list[str]:
    return [clause.strip() for clause in _USAGE_CLAUSE_SPLIT_PATTERN.split(text) if clause.strip()]


def _classify_usage_clause_kind(clause: str) -> str:
    """Round B.2.6／Final Release Stabilization Section 14：純關鍵字規則，
    判斷順序有意義——正式標示欄位優先；行銷／加量式次要敘述次之（即使
    同時含有數字劑量，也優先歸類成次要，不得被誤判成正式建議，例如
    「加強保養早晚各2顆」不能因為有「2顆」就被當成
    explicit_package_dosage）；接著才是攝取上限（maximum_limit）／每份量
    （serving_size）——這兩者都是「有數字劑量，但不是建議每天吃多少」的
    特例，必須比一般數字＋單位劑量判斷更早攔截，否則會被誤歸類成
    explicit_package_dosage，進而在 merge 階段被誤判成跟真正的建議量
    「劑量衝突」（見 _merge_usage_evidence() 的完整說明）；再來才是單純的
    數字＋單位劑量（視為建議攝取量）；其餘（無數字、無關鍵字，例如純粹的
    搭配方式說明）歸類成補充用法說明。
    """
    if _USAGE_FORMAL_ANCHOR_PATTERN.search(clause):
        return USAGE_EVIDENCE_KIND_FORMAL_LABEL
    if _USAGE_ESCALATION_PATTERN.search(clause):
        return USAGE_EVIDENCE_KIND_PROMOTIONAL
    if _USAGE_MAXIMUM_LIMIT_PATTERN.search(clause):
        return USAGE_EVIDENCE_KIND_MAXIMUM_LIMIT
    if _USAGE_SERVING_SIZE_PATTERN.search(clause) and _USAGE_DOSAGE_PATTERN.search(clause):
        return USAGE_EVIDENCE_KIND_SERVING_SIZE
    if _USAGE_DOSAGE_PATTERN.search(clause):
        return USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE
    return USAGE_EVIDENCE_KIND_USAGE_NOTE


def _usage_dosage_signature(clause: str) -> tuple[str, str] | None:
    """粗略抽出「頻率結構＋數字劑量」的簡化 signature（例如「每日2顆」與
    「一天2顆」都正規化成 ("daily_total", "2顆")，視為同一件事；「早晚各
    2顆」正規化成 ("twice_daily_each", "2顆")，結構不同，不視為同一件
    事），只用於判斷兩句劑量敘述是否結構相容，不做任何醫療劑量換算／
    計算器。沒有明確數字劑量時回傳 None。
    """
    match = _USAGE_DOSAGE_PATTERN.search(clause)
    if not match:
        return None
    number_token = match.group(0).replace(" ", "")
    frequency_kind = "unspecified"
    for kind, pattern in _USAGE_FREQUENCY_PATTERNS:
        if pattern.search(clause):
            frequency_kind = kind
            break
    return frequency_kind, number_token


# RA-2 Completion Pass Section 16：Net Content vs Daily Reference
# Quantity。日系保健食品包裝常見「27錠（成人1日量）中...1000錠」這種
# 寫法——「27錠（成人1日量）」是「一日的參考／建議攝取量」
# （daily_reference_quantity／serving_basis），不是這罐總共有幾錠
# （package_net_count／net_content）；「1000錠」才是真正的總淨含量。
_DAILY_REFERENCE_QUANTITY_PATTERN = re.compile(
    r"\d+(?:\.\d+)?\s*(?:錠|粒|包|顆|ml|毫升|g|公克)"
    r"\s*[（(][^（）()]*(?:1日量|一日量|日量|1日份|一日份|每日份)[^（）()]*[）)]"
)


def _parse_net_content_daily_reference(raw_text) -> dict:
    """只在明確比對到「N單位（...日量...）」這種格式時才拆分；比對不到
    時，完全不改動既有行為——package_net_count 直接等於原始 net_content
    全文（即使是「0.7g×30錠」「每包裝含30份」這類正常案例，也不強行二次
    解析，保持既有顯示語意，不冒任何截斷風險，也不影響既有 net_content
    欄位本身）。
    """
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    if not text:
        return {"daily_reference_quantity": None, "package_net_count": None}
    match = _DAILY_REFERENCE_QUANTITY_PATTERN.search(text)
    if not match:
        return {"daily_reference_quantity": None, "package_net_count": text}
    daily_reference_quantity = match.group(0).strip()
    remainder = (text[: match.start()] + text[match.end() :]).strip()
    remainder = remainder.lstrip("中，,、 ").strip()
    return {"daily_reference_quantity": daily_reference_quantity, "package_net_count": remainder or None}


USAGE_SECONDARY_DISCREPANCY_NOTE = (
    "包裝其他區域另有不同的攝取描述；若要增加攝取量，建議先確認產品正式標示或詢問專業人員。"
)


def _merge_usage_evidence(usage_evidence: list[dict]) -> dict:
    """Round B.2.6：把多張照片各自辨識到的食用方式文字，依 evidence_kind
    分出 Primary Answer 內容與應排除的次要／行銷式敘述。

    回傳：
        {
            "usage": str | None,                # Primary Answer 文字
            "usage_conflict": bool,              # Primary 層級內部明確衝突
            "usage_evidence": list[dict],        # 每句 clause 的完整分類紀錄
            "usage_secondary_note": str | None,  # 次要劑量差異提醒
        }

    不對任何文字做 LLM 推算／改寫——只做分句、分類、去重、串接，「一天2顆」
    永遠不會被本函式變成「每次2顆」。
    """
    all_clauses: list[dict] = []
    for item in usage_evidence:
        idx = item.get("source_index")
        for clause in _split_usage_clauses(item.get("text") or ""):
            kind = _classify_usage_clause_kind(clause)
            all_clauses.append(
                {
                    "source_index": idx,
                    "raw_text": clause,
                    "normalized_text": clause.replace(" ", ""),
                    "evidence_kind": kind,
                    "evidence_priority": _USAGE_EVIDENCE_PRIORITY[kind],
                }
            )

    if not all_clauses:
        return {
            "usage": None, "usage_conflict": False, "usage_evidence": [], "usage_secondary_note": None,
            "serving_size_text": None, "maximum_limit_text": None, "has_recommended_dosage": False,
        }

    primary_clauses = [c for c in all_clauses if c["evidence_kind"] != USAGE_EVIDENCE_KIND_PROMOTIONAL]
    secondary_clauses = [c for c in all_clauses if c["evidence_kind"] == USAGE_EVIDENCE_KIND_PROMOTIONAL]

    # Primary 層級內部衝突偵測：只在「正式標示／明確包裝劑量」這兩種
    # evidence_kind 裡找劑量 signature，彼此完全不同才算真的衝突——不是
    # 「有兩句都提到數字」就算衝突，是「結構化 signature 不同」才算。
    primary_dosage_signatures: list[tuple[str, str]] = []
    for clause_item in primary_clauses:
        if clause_item["evidence_kind"] in (
            USAGE_EVIDENCE_KIND_FORMAL_LABEL,
            USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE,
        ):
            signature = _usage_dosage_signature(clause_item["raw_text"])
            if signature and signature not in primary_dosage_signatures:
                primary_dosage_signatures.append(signature)

    usage_conflict = False
    for i in range(len(primary_dosage_signatures)):
        for j in range(i + 1, len(primary_dosage_signatures)):
            if primary_dosage_signatures[i] != primary_dosage_signatures[j]:
                usage_conflict = True

    if usage_conflict:
        merged_text = None
    else:
        seen_clauses: set[str] = set()
        merged_parts: list[str] = []
        for clause_item in primary_clauses:
            key = clause_item["normalized_text"]
            if key not in seen_clauses:
                seen_clauses.add(key)
                merged_parts.append(clause_item["raw_text"])
        if not merged_parts:
            merged_text = None
        elif len(merged_parts) == 1:
            # 只有單一分句時（例如整段來源文字本來就沒有逗號可切、或多張
            # 照片去重後只剩一句），原樣回傳，不額外加句號——避免把
            # 「每日一包」「一天2顆」這種單句原文改寫成「每日一包。」，
            # 保留與既有測試／舊版行為一致的「單一來源原封不動」語意。
            merged_text = merged_parts[0]
        else:
            merged_text = "，".join(merged_parts) + "。"

    # 次要／行銷式敘述如果帶有跟 primary 劑量結構不同的明確劑量，才提醒
    # 使用者「包裝其他區域另有不同的攝取描述」——不是每次有次要敘述就
    # 顯示（例如次要敘述講的其實跟 primary 是同一件事，或次要敘述根本
    # 沒有具體數字，就不需要提醒）。
    usage_secondary_note = None
    if not usage_conflict and primary_dosage_signatures:
        for clause_item in secondary_clauses:
            signature = _usage_dosage_signature(clause_item["raw_text"])
            if signature and signature not in primary_dosage_signatures:
                usage_secondary_note = USAGE_SECONDARY_DISCREPANCY_NOTE
                break

    # Final Release Stabilization Section 14, 16：結構化欄位，供呼叫端
    # 判斷「每份量4顆＋一日請勿超過4顆，但沒有獨立的建議攝取量」這種
    # 組合，回答時才能明確區分「這是上限／這是一份的定義」與「這是建議
    # 每天吃多少」，不會把每份量或上限誤答成建議量。
    serving_size_text = next(
        (c["raw_text"] for c in primary_clauses if c["evidence_kind"] == USAGE_EVIDENCE_KIND_SERVING_SIZE), None
    )
    maximum_limit_text = next(
        (c["raw_text"] for c in primary_clauses if c["evidence_kind"] == USAGE_EVIDENCE_KIND_MAXIMUM_LIMIT), None
    )
    has_recommended_dosage = any(
        c["evidence_kind"] in (USAGE_EVIDENCE_KIND_FORMAL_LABEL, USAGE_EVIDENCE_KIND_EXPLICIT_DOSAGE)
        for c in primary_clauses
    )

    return {
        "usage": merged_text,
        "usage_conflict": usage_conflict,
        "usage_evidence": all_clauses,
        "usage_secondary_note": usage_secondary_note,
        "serving_size_text": serving_size_text,
        "maximum_limit_text": maximum_limit_text,
        "has_recommended_dosage": has_recommended_dosage,
    }


# Release Candidate R1 Section 18：商標符號（®／™／©）與全形／半形標點不得
# 單獨造成品牌 identity conflict——真實案例「三多 SENTOSA」（正面）與
# 「三多®」（背面）本質是同一品牌的中英文並列表述與加註商標符號，不是兩個
# 不同品牌。這裡只抽出品牌比對用的 token 集合（中文連續字元視為一個
# token，英數字連續字元視為另一個 token，大小寫不敏感），不做任何語意層面
# 的同義詞判斷，也不影響 display value（一律保留原始辨識文字）。
_TRADEMARK_SYMBOL_PATTERN = re.compile(r"[®™©]")
_BRAND_TOKEN_PATTERN = re.compile(r"[一-鿿]+|[A-Za-z0-9]+")


def _brand_comparison_tokens(value: str) -> set[str]:
    if not isinstance(value, str):
        return set()
    cleaned = _TRADEMARK_SYMBOL_PATTERN.sub("", value)
    return {token.lower() for token in _BRAND_TOKEN_PATTERN.findall(cleaned) if token}


def _brand_values_compatible(value_a: str, value_b: str) -> bool:
    """Section 18：「三多 SENTOSA」／「三多®」／「三多」／「SENTOSA」都應
    視為相容——其中一者的 token 集合完整包含於另一者，視為同一品牌的不同
    表述（中英並列／加註商標符號／單獨使用其中一個名稱），不是不同品牌。
    只有在雙方都至少抽得出一個 token 時才判斷，避免空字串誤判為相容。
    """
    tokens_a = _brand_comparison_tokens(value_a)
    tokens_b = _brand_comparison_tokens(value_b)
    if not tokens_a or not tokens_b:
        return False
    return tokens_a <= tokens_b or tokens_b <= tokens_a


def _merge_identity_candidates(
    candidates: list[dict], normalizer=_normalize_product_identity
) -> tuple[str | None, bool, list[str]]:
    """Task 13／14：Product Identity Merge。

    candidates 是 [{"value": str, "source_index": int}, ...]。

    A. 全部來源 normalize 後一致（或只有一張圖片有值）→ 回傳該值，無衝突。
    B. 完全沒有任何來源提供值 → 回傳 None，無衝突。
    C. 多張圖片有不同 candidate（normalize 後仍不同）→ 衝突，回傳 None，
       identity_conflict=True，不 silently 選其中一個、不用 LLM 猜測。

    Round B.1 Task 10／11：預設改用 _normalize_product_identity（處理空格／
    常見標點／全半形／括號內同義 alias／劑型 suffix），取代原本過於簡陋、
    只做大小寫＋去空白的 _normalize_for_match，修正「阿鈣 晶立樂（阿鈣晶立
    樂）」與「阿鈣晶立樂膠囊」被誤判為不同產品的問題。display value（回傳
    的第一個元素與 candidate list）一律保留原始辨識文字，只有比對過程使用
    normalize 後的字串。
    """
    values = [c["value"] for c in candidates if c.get("value")]
    deduped_display = _dedupe(values)
    if not deduped_display:
        return None, False, []
    normalized_groups: dict[str, str] = {}
    for value in deduped_display:
        norm = normalizer(value)
        normalized_groups.setdefault(norm, value)
    if len(normalized_groups) == 1:
        return deduped_display[0], False, deduped_display
    return None, True, deduped_display


# Round B.2.8 Task C：Foreign / Other Regulatory Category Boundary——純
# OCR 關鍵字掃描，找到包裝上是否印有已知的「海外法規分類」用語（例如
# 「指定医薬部外品」）時，只記錄成一筆觀察（source_type=
# package_observation／verification_status=observed_on_package），不宣稱
# 官方驗證。清單本身是通用列舉（不 hardcode 任何特定品牌／產品名稱），
# 找不到就回傳 None，不 invent 任何分類。
_FOREIGN_REGULATORY_CLASSIFICATION_KEYWORDS = [
    "指定医薬部外品",
    "医薬部外品",
    "指定醫藥部外品",
    "醫藥部外品",
    "要指導医薬品",
    "一般用医薬品",
    "第一類医薬品",
    "第二類医薬品",
    "第三類医薬品",
    "OTC医薬品",
]


def _extract_foreign_regulatory_observation(source_items: list[dict]) -> dict | None:
    """回傳 {"jurisdiction", "classification", "source_type",
    "source_url", "verification_status"} 或 None（完全沒有比對到任何
    已知關鍵字）。verification_status 這裡只可能是 "observed_on_package"
    ——升級成 "source_verified" 需要真正可信的 source_url，這個函式本身
    不具備任何海外法規資料庫查詢能力，不負責、也不應該產生
    "source_verified"。
    """
    for item in source_items or []:
        raw_text = item.get("raw_analysis_text") or ""
        for keyword in _FOREIGN_REGULATORY_CLASSIFICATION_KEYWORDS:
            if keyword in raw_text:
                return {
                    "jurisdiction": None,
                    "classification": keyword,
                    "source_type": "package_observation",
                    "source_url": None,
                    "verification_status": "observed_on_package",
                }
    return None


# ---------------------------------------------------------------------------
# RA-2 Section 7：Expiry Date Detection——跟 _extract_foreign_regulatory_
# observation() 同一套原則，純 deterministic 正規表示式掃描
# raw_analysis_text，不靠 GPT 新欄位、不修改 semantic extraction schema／
# prompt。「有效期限／保存期限／賞味期限」類標籤才視為到期日；
# 「製造日期／製造年月日」類標籤只當成資訊性欄位，不觸發過期警告；
# 「LOT／批號／製造番号」類標籤完全排除在日期解析之外（這些後面接的是
# 批號，不是日期，即使剛好長得像數字也不能拿來判斷過期)。
# ---------------------------------------------------------------------------

_LOT_OR_BATCH_NUMBER_LABEL_PATTERN = re.compile(
    r"(?:LOT|Lot|批號|批号|製造番号|製造編號|製造番號)\s*[:：]?\s*[A-Za-z0-9\-]+"
)

_EXPIRY_DATE_LABEL_PATTERN = re.compile(
    r"(?:有效期限|保存期限|賞味期限|使用期限|消費期限|有效日期|EXP(?:IRY)?(?:\s*DATE)?|Best\s*before)"
    r"\s*[:：]?\s*(西暦)?\s*(\d{4})[.\-/年](\d{1,2})(?:[.\-/月](\d{1,2}))?"
)

_MANUFACTURE_DATE_LABEL_PATTERN = re.compile(
    r"(?:製造日期|製造年月日|製造日|MFG(?:\s*DATE)?|Manufactured(?:\s*on)?)"
    r"\s*[:：]?\s*(西暦)?\s*(\d{4})[.\-/年](\d{1,2})(?:[.\-/月](\d{1,2}))?"
)


def _strip_lot_or_batch_numbers(raw_text: str) -> str:
    """先把「LOT／批號／製造番号」這類批號標籤整段拿掉，避免批號後面接的
    數字（例如「LOT 2023051」）被誤判成日期。"""
    return _LOT_OR_BATCH_NUMBER_LABEL_PATTERN.sub("", raw_text or "")


def _normalize_label_date_match(match: "re.Match") -> tuple[str, date | None]:
    """把「2023.5」／「2023/05」／「2023-05」／「西暦2023.5」／「2023年5月
    20日」這類半形/全形混雜寫法，統一轉成 "YYYY-MM" 或 "YYYY-MM-DD" 字串，
    並回傳可比較的 date（沒有日資訊時，用該月最後一天代表「這個月都還在
    有效期限內」的保守解讀——避免把「這個月才過期」的產品提早誤判成已過
    期)。"""
    year = int(match.group(2))
    month = int(match.group(3))
    day_group = match.group(4)
    if not (1 <= month <= 12):
        return match.group(0), None
    if day_group:
        day = int(day_group)
        last_day = calendar.monthrange(year, month)[1]
        if not (1 <= day <= last_day):
            return f"{year:04d}-{month:02d}", date(year, month, last_day)
        return f"{year:04d}-{month:02d}-{day:02d}", date(year, month, day)
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}", date(year, month, last_day)


def _extract_expiry_date_evidence(source_items: list[dict]) -> dict | None:
    """回傳 {"expiry_date_raw", "expiry_date_normalized", "is_expired",
    "manufacture_date_normalized", "source_type", "verification_status"}
    或 None（完全沒有比對到任何已知的到期日標籤）。純包裝觀察，不宣稱
    官方驗證；is_expired 一律用「今天」跟正規化後的到期日（沒有日資訊時
    用當月最後一天）比較，未來日期或無法判斷都回傳 False，不用猜的。
    """
    today = date.today()
    for item in source_items or []:
        raw_text = _strip_lot_or_batch_numbers(item.get("raw_analysis_text") or "")
        expiry_match = _EXPIRY_DATE_LABEL_PATTERN.search(raw_text)
        if not expiry_match:
            continue
        expiry_display, expiry_value = _normalize_label_date_match(expiry_match)
        if expiry_value is None:
            continue
        manufacture_display = None
        manufacture_match = _MANUFACTURE_DATE_LABEL_PATTERN.search(raw_text)
        if manufacture_match:
            manufacture_display, _ = _normalize_label_date_match(manufacture_match)
        return {
            "expiry_date_raw": expiry_match.group(0).strip(),
            "expiry_date_normalized": expiry_display,
            "is_expired": expiry_value < today,
            "manufacture_date_normalized": manufacture_display,
            "source_type": "package_observation",
            "verification_status": "observed_on_package",
        }
    return None


# ---------------------------------------------------------------------------
# Round B.2.9 Task G：可信海外官方／製造商資料來源——唯讀稽核結論與
# provider／interface 邊界。
#
# 稽核結果：目前程式庫裡唯一會對外發出 HTTP 請求的地方是
# knowledge_retrieval/src/adapters/tfda_adapter.py（下載台灣 TFDA 官方開放
# 資料集本身，不是通用網頁搜尋），沒有任何 Google／Bing／購物平台／論壇
# 爬蟲能力，也沒有串接任何海外法規資料庫（例如日本 PMDA／厚生勞働省）的
# 既有 client。刻意不新增這類爬蟲——對 Google／Bing 搜尋結果或購物平台／
# 部落格內容做字串比對來「猜」海外法規分類，屬於不可信、容易誤判的證據
# 來源，比完全不顯示還危險（會讓使用者誤以為系統做過真正的官方查證）。
#
# 因此這裡只建立「未來如果要串接真正可信的海外官方／製造商資料來源」時
# 應該遵守的 provider 介面邊界與資料 schema，本身固定回傳 "unavailable"
# （fail closed），不產生任何猜測性的驗證結果，也不影響任何既有呼叫路徑
# ——目前完全沒有呼叫端使用這個函式，是給未來擴充預留的邊界，不是本輪
# 新增的使用者可見功能。
#
# 來源可信度分級（未來接上真正 provider 時必須遵守）：
#   Tier 1（官方監管機關）：政府法規機關網域，例如 pmda.go.jp（日本
#     醫藥品醫療機器綜合機構）、mhlw.go.jp（日本厚生勞働省）——唯一可以
#     標記為 verification_status="foreign_regulator_verified" 的來源，
#     使用者措辭只能是「海外官方資料」。
#   Tier 2（製造商官方網站）：verification_status="manufacturer_verified"，
#     使用者措辭只能是「製造商官方資料」，不得等同官方查證。
#   Tier 3（可信學術／醫療機構）：可作為輔助資訊，但不得標記為任何一種
#     「已驗證」狀態。
#   永遠不可信：購物平台（例如 Amazon／Rakuten／蝦皮）、部落格、論壇、
#     一般搜尋引擎的摘要片段——這些不得成為 verification_status 為
#     "*_verified" 的依據，最多只能維持既有 "observed_on_package"（純包裝
#     觀察，見 _extract_foreign_regulatory_observation()）。
_FOREIGN_REGULATORY_EVIDENCE_SCHEMA_KEYS = (
    "jurisdiction", "product_name", "classification", "authority_name",
    "source_type", "source_url", "verification_status",
)
_FOREIGN_REGULATORY_VERIFICATION_STATUSES = (
    "package_observed", "foreign_regulator_verified", "manufacturer_verified", "unavailable",
)


def fetch_foreign_regulatory_evidence(product_name: str | None, jurisdiction_hint: str | None = None) -> dict:
    """Round B.2.9 Task G：海外官方／製造商資料查證的 provider 介面邊界。

    目前沒有任何可信的 provider 可用（見上方稽核結論），固定 fail closed
    回傳 "unavailable"，不臆測、不呼叫任何搜尋引擎或購物平台。未來如果要
    串接真正的海外法規資料庫或製造商官網查證服務，應該在這裡實作，並且
    只能回傳 verification_status 為 "foreign_regulator_verified"（Tier 1）
    或 "manufacturer_verified"（Tier 2）其中之一，不得對 Tier 3 以下來源
    宣稱任何一種「已驗證」狀態。
    """
    return {
        "jurisdiction": jurisdiction_hint,
        "product_name": product_name,
        "classification": None,
        "authority_name": None,
        "source_type": None,
        "source_url": None,
        "verification_status": "unavailable",
    }


def merge_bundle_items(bundle: dict, force_same_product: bool = False) -> dict:
    """Task 11／12：把 bundle.items（每張圖片各自的語意萃取結果）做 structured
    merge，回傳 merged_multimodal_stage（見下方欄位說明），不是把 OCR 文字
    直接串接當唯一 truth。

    Round B.2.2 Task 11：force_same_product——使用者在 identity conflict
    卡片上明確點擊「是，同一產品」後，main.py 會用這個參數重新呼叫這裡。
    這是「使用者確認」，不是系統自己判定：即使 multi-signal equivalence
    （_resolve_product_identity()）判斷不出來，也會直接採用其中較完整的
    display name，不再標記 identity_conflicts。只影響這一次重新 merge，
    不改變 _resolve_product_identity() 本身的判斷規則。
    """
    items = bundle.get("items") or []

    product_candidates: list[dict] = []
    # Round B.3.1 Task D：見下方迴圈內的完整說明——刻意獨立於
    # product_candidates，不參與 identity conflict 判斷。
    product_name_alternates: list[dict] = []
    brand_candidates: list[dict] = []
    # Task 12：只出現在「商標／原料商標」語境下、沒有 package-level brand
    # 證據支持的 candidate，記在這裡供除錯／display 使用，但不進入會觸發
    # identity conflict 判斷的 brand_candidates。
    secondary_trademark_candidates: list[dict] = []
    usage_candidates: list[dict] = []
    net_content_candidates: list[dict] = []
    # Round B.2.2 Task 5：Signal C supporting evidence——manufacturer 相同、
    # net_content 已有的 usage/net_content_candidates 可重用，這裡另外用
    # per-source_index 的字典形式，方便同一產品判斷直接查兩個 source_index
    # 各自的值，不需要重新掃描整個 list。
    net_content_by_index: dict = {}
    manufacturer_by_index: dict = {}
    active_ingredients_by_index: dict = {}
    package_identifiers_by_index: dict = {}

    full_label_ingredients_sources: list[tuple[str, int]] = []
    # Task 15：兩個來源分開收集，迴圈結束後才依優先序決定
    # active_or_key_ingredients 最終要用哪一個（見迴圈內的完整說明）。
    active_key_ingredients_sources: list[tuple[str, int]] = []
    entities_ingredients_sources: list[tuple[str, int]] = []
    warnings_sources: list[tuple[str, int]] = []
    allergens_sources: list[tuple[str, int]] = []
    claims: list[dict] = []
    source_items: list[dict] = []
    # Task 6：每張圖片各自的包裝字號候選，補上 source_index 後平坦合併。
    package_identifiers: list[dict] = []

    for item in items:
        idx = item.get("source_index")
        label_info = item.get("label_information") or {}
        entities = item.get("entities") or {}
        semantic_result = item.get("semantic_result") or {}

        source_items.append(
            {
                "source_index": idx,
                "input_type": item.get("input_type"),
                "label_information": label_info,
                "entities": entities,
                "raw_analysis_text": item.get("raw_analysis_text") or "",
            }
        )

        raw_text = item.get("raw_analysis_text") or ""

        # Task 6：這張圖片自己的包裝字號候選（main.py 用 deterministic
        # regex 擷取，見 _extract_package_identifiers()），補上 source_index
        # 後平坦合併進 bundle 層級的清單。
        item_package_identifier_values: set = set()
        for identifier in item.get("package_identifiers") or []:
            if isinstance(identifier, dict):
                package_identifiers.append({**identifier, "source_index": idx})
                normalized_value = identifier.get("normalized_value")
                if normalized_value:
                    item_package_identifier_values.add(normalized_value)
        if item_package_identifier_values:
            package_identifiers_by_index[idx] = item_package_identifier_values

        # Round B.2.2 Task 5：Signal C 用的 per-image supporting evidence。
        item_net_content = label_info.get("net_content")
        if isinstance(item_net_content, str) and item_net_content.strip():
            net_content_by_index[idx] = item_net_content.strip()
        manufacturer = label_info.get("manufacturer")
        if isinstance(manufacturer, str) and manufacturer.strip():
            manufacturer_by_index[idx] = manufacturer.strip()
        item_active_ingredients: set = set()
        for ing in (label_info.get("active_or_key_ingredients") or []):
            if isinstance(ing, str) and ing.strip():
                item_active_ingredients.add(_normalize_for_match(ing))
        if item_active_ingredients:
            active_ingredients_by_index[idx] = item_active_ingredients

        product_name = label_info.get("product_name")
        if isinstance(product_name, str) and product_name.strip():
            product_candidates.append({"value": product_name.strip(), "source_index": idx})
        # Round B.3.1 Task D：同一張圖片的 entities.products 可能還有其他
        # 產品名稱表述（例如英文品名跟中文品名並列印在同一包裝上）。這裡
        # 刻意「不」併入 product_candidates（Task 1 Signal A／B／C 的
        # _is_same_product_candidate() 是為了比對『同一產品的不同拍照角度
        # ／不同措辭』設計的，中文與英文品名字面完全不同，會被誤判成
        # identity_conflict），改存進獨立的 product_name_alternates，只供
        # main.py 的 Product Retrieval 候選重試使用（見
        # _run_product_retrieval_with_name_variants()），不參與 identity
        # 一致性判斷。泛用成分／類別詞彙濾掉（見上方常數說明），不得成為
        # Product Retrieval 查詢候選。
        for item_product in (entities.get("products") or []):
            if not isinstance(item_product, str):
                continue
            candidate_value = item_product.strip()
            if not candidate_value or candidate_value.lower() in _GENERIC_INGREDIENT_OR_CATEGORY_TERMS:
                continue
            if candidate_value == product_name:
                continue
            product_name_alternates.append({"value": candidate_value, "source_index": idx})
        brand_name = label_info.get("brand_name")
        if isinstance(brand_name, str) and brand_name.strip():
            brand_value = brand_name.strip()
            if _is_secondary_trademark_brand(brand_value, raw_text):
                secondary_trademark_candidates.append({"value": brand_value, "source_index": idx})
            else:
                brand_candidates.append({"value": brand_value, "source_index": idx})

        for ing in label_info.get("ingredients") or []:
            if isinstance(ing, str) and ing.strip():
                full_label_ingredients_sources.append((ing.strip(), idx))
        # Round B.2.1 Task 15：analysis_ingredients 優先序——
        # 1. label_information.active_or_key_ingredients（包裝標示的主要／
        #    機能成分，最可信）
        # 2.（本 schema 沒有獨立的「主要成分／機能成分」欄位，
        #    active_or_key_ingredients 已涵蓋這一層）
        # 3. 只有整個 bundle 完全沒有 active_or_key_ingredients 時，才
        #    fallback 用 entities.ingredients（GPT 語意實體，範圍較寬，
        #    可能連賦形劑都算進去，例如明膠／玉米澱粉／蔗糖）。
        # 兩個來源分開收集、迴圈結束後才決定要用哪一個，不是像舊版那樣
        # 每張圖片都無條件把兩者 union 在一起——那正是真實案例「39 項
        # 主要分析成分」（其實是完整配方表混進了 analysis ingredients）
        # 的根因。
        for ing in label_info.get("active_or_key_ingredients") or []:
            if isinstance(ing, str) and ing.strip():
                active_key_ingredients_sources.append((ing.strip(), idx))
        for ing in entities.get("ingredients") or []:
            if isinstance(ing, str) and ing.strip():
                entities_ingredients_sources.append((ing.strip(), idx))

        usage = label_info.get("usage")
        if isinstance(usage, str) and usage.strip():
            usage_candidates.append({"value": usage.strip(), "source_index": idx})
        net_content = label_info.get("net_content")
        if isinstance(net_content, str) and net_content.strip():
            net_content_candidates.append({"value": net_content.strip(), "source_index": idx})

        # Task 17：warnings／allergens 全部來源 union，不得因某張圖片本身
        # 沒有警語（空陣列）就覆蓋掉另一張圖片已經辨識到的警語。
        for w in label_info.get("warnings") or []:
            if isinstance(w, str) and w.strip():
                warnings_sources.append((w.strip(), idx))
        for a in label_info.get("allergen_info") or []:
            if isinstance(a, str) and a.strip():
                allergens_sources.append((a.strip(), idx))

        # Task 18：claims 保留 source_index，供 finalize 階段依 identity
        # conflict 決定是否要標示為 target-scoped（重用 A3.1／A3.2 的
        # source-aware／target-scoped 精神，不建立新的 Claim Engine）。
        for claim in semantic_result.get("claims") or []:
            if isinstance(claim, dict):
                claims.append({"claim": claim, "source_index": idx})

    # Round B.2.2 Task 1／3：brand 先解出來（沿用既有簡單的「全部
    # normalize 後必須完全相同」規則，brand 名稱本身很少有「說明性重述」
    # 的問題），product identity 才需要用到已解出的品牌做前綴剝離＋
    # multi-signal equivalence（見 _resolve_product_identity()）。
    merged_brand_identity, brand_conflict, brand_candidate_values = _merge_identity_candidates(brand_candidates)

    # Release Candidate R1 Section 18：既有 _merge_identity_candidates()
    # 要求「全部來源 normalize 後完全相同」才不算衝突，對商標符號／中英
    # 並列這類正常包裝表述太嚴格。只有在既有嚴格規則已經判定為衝突時，
    # 才用 token-compatibility 再檢查一次是否其實是同一品牌的不同表述；
    # 全部候選兩兩相容才放行，任一組不相容就維持原本的 conflict 判斷，
    # 不放寬真正不同品牌的情況。
    if brand_conflict and len(brand_candidate_values) >= 2 and all(
        _brand_values_compatible(brand_candidate_values[0], other)
        for other in brand_candidate_values[1:]
    ):
        merged_brand_identity = _pick_best_display_name(brand_candidate_values)
        brand_conflict = False

    brand_core = _normalize_product_identity_for_comparison(merged_brand_identity) if merged_brand_identity else ""
    merged_product_identity, product_conflict, product_candidate_values = _resolve_product_identity(
        product_candidates,
        brand_core,
        net_content_by_index,
        manufacturer_by_index,
        active_ingredients_by_index,
        package_identifiers_by_index,
    )

    product_index_by_value: dict[str, int | None] = {}
    for candidate in product_candidates:
        value = candidate.get("value")
        if value and value not in product_index_by_value:
            product_index_by_value[value] = candidate.get("source_index")

    # Round B.2.3 Task 4 Signal A：即使 multi-signal matcher 判斷為同一
    # 產品，只要不同來源圖片各自有明確、彼此不重疊的官方字號證據，就是
    # 「這其實是兩個不同產品」的鐵證，強制視為 conflict——不能讓產品名稱
    # 字面相似掩蓋掉包裝上明確矛盾的官方字號。
    identifiers_conflict = _package_identifiers_conflict(package_identifiers_by_index)
    if identifiers_conflict and not product_conflict and len(product_candidates) >= 2:
        # 就算兩張照片的產品名稱字面完全相同（例如同一個泛用品名，但包裝
        # 上的官方字號不同——代表其實是兩個不同的登記產品），官方字號矛盾
        # 仍然必須強制視為 conflict，不能因為 deduped 後只剩一個 display
        # value 就放行。
        product_conflict = True
        merged_product_identity = None

    identity_conflict_level = _classify_identity_conflict_level(
        product_conflict,
        product_candidate_values,
        product_index_by_value,
        brand_conflict,
        identifiers_conflict,
        active_ingredients_by_index,
    )

    # Task 8／9／11／15：使用者明確確認「同一產品」時，直接採用較完整的
    # display name，不再標記 conflict——這是 user confirmation，不是 AI
    # 自己判定 multi-signal equivalence 通過。但這只適用於 soft
    # conflict——hard conflict 代表已經有強證據顯示是兩個不同產品（不同
    # 官方字號／品牌與產品核心同時明確不同／完全沒有成分重疊），即使
    # 使用者誤按「是，同一產品」或輸入「一樣」，也絕對不能被合併，這是
    # 一個 safety boundary，不是使用者體驗上的細節（main.py 本身也不會
    # 對 hard conflict 呼叫 force_same_product=True，這裡是最後一道防線）。
    if force_same_product and identity_conflict_level != "hard":
        if product_conflict and product_candidate_values:
            merged_product_identity = _pick_best_display_name(product_candidate_values)
            product_conflict = False
        if brand_conflict and brand_candidate_values:
            merged_brand_identity = _pick_best_display_name(brand_candidate_values)
            brand_conflict = False
        identity_conflict_level = "none"

    identity_conflicts: list[dict] = []
    if product_conflict:
        identity_conflicts.append({"field": "product_name", "candidates": product_candidate_values})
    if brand_conflict:
        identity_conflicts.append({"field": "brand_name", "candidates": brand_candidate_values})

    # Round B.2.3 Task 13：Hard Conflict Ingredient Boundary——已經確認是
    # 兩個不同產品時，禁止把兩邊的 ingredients／active_or_key_ingredients／
    # claims／warnings／usage／allergens union 成一份「單一產品」的資料。
    # 每張照片各自的原始資料仍完整保留在 source_items，只是不能再組成
    # final_summary_input。
    usage_evidence = [
        {"source_index": c["source_index"], "text": c["value"], "source_kind": "label_usage"}
        for c in usage_candidates
    ]

    if identity_conflict_level == "hard":
        full_label_ingredients: list[str] = []
        active_or_key_ingredients: list[str] = []
        analysis_ingredient_sources: list[tuple[str, int]] = []
        final_usage = None
        usage_conflict = False
        usage_secondary_note = None
        merged_usage_evidence: list[dict] = []
        usage_serving_size_text = None
        usage_maximum_limit_text = None
        usage_has_recommended_dosage = False
        final_net_content = None
        final_warnings: list[str] = []
        final_allergens: list[str] = []
        final_claims: list[dict] = []
    else:
        full_label_ingredients = _dedupe([name for name, _ in full_label_ingredients_sources])
        # Task 15：整個 bundle 只要有任何一張圖片給出 active_or_key_ingredients，
        # 就一律優先使用它（不 fallback），完全不看 entities.ingredients；只有
        # bundle 內完全沒有任何 active_or_key_ingredients 時，才 fallback 用
        # entities.ingredients（GPT 語意實體，範圍較寬）。
        if active_key_ingredients_sources:
            analysis_ingredient_sources = active_key_ingredients_sources
        else:
            analysis_ingredient_sources = entities_ingredients_sources
        active_or_key_ingredients = _dedupe_canonical_ingredients([name for name, _ in analysis_ingredient_sources])
        # Round B.2.5／B.2.6：改用 _merge_usage_evidence()——不再只取第一張
        # 圖片的 usage 值，也不再把行銷／加量式次要敘述跟正式標示無差別
        # 並列，見該函式的完整說明。
        usage_merge_result = _merge_usage_evidence(usage_evidence)
        final_usage = usage_merge_result["usage"]
        usage_conflict = usage_merge_result["usage_conflict"]
        usage_secondary_note = usage_merge_result["usage_secondary_note"]
        merged_usage_evidence = usage_merge_result["usage_evidence"]
        usage_serving_size_text = usage_merge_result["serving_size_text"]
        usage_maximum_limit_text = usage_merge_result["maximum_limit_text"]
        usage_has_recommended_dosage = usage_merge_result["has_recommended_dosage"]
        final_net_content = net_content_candidates[0]["value"] if net_content_candidates else None
        final_warnings = _dedupe([name for name, _ in warnings_sources])
        final_allergens = _dedupe([name for name, _ in allergens_sources])
        final_claims = claims

    # Task 12：source_map——不要求修改對外 schema，只額外記錄每個值來自哪張
    # 圖片，供除錯／未來延伸使用（例如「品牌 X ← image 1、成分 Y ← image 2」）。
    source_map = {
        "product_candidates": product_candidates,
        "brand_candidates": brand_candidates,
        "secondary_trademark_candidates": secondary_trademark_candidates,
        "ingredient_sources": {name: idx for name, idx in full_label_ingredients_sources},
        "active_ingredient_sources": {name: idx for name, idx in analysis_ingredient_sources},
        "warning_sources": {name: idx for name, idx in warnings_sources},
        "allergen_sources": {name: idx for name, idx in allergens_sources},
    }

    # Round B.2.3 Task 10：Source-Coupled Identity——merged_identity 額外
    # 記錄「最終採用的品牌／產品名稱各自來自哪些 source_index」，供
    # main.py 的 Brand/Product Pair Rule（Task 11）與測試直接驗證，不需要
    # 從 identity_conflicts／product_candidates 反推。conflict 存在時
    # （product_conflict 或 brand_conflict）代表沒有可信賴的單一配對，
    # source_indices 一律回傳空陣列。
    product_source_indices = (
        sorted({idx for idx in (c.get("source_index") for c in product_candidates) if idx is not None})
        if not product_conflict and merged_product_identity is not None
        else []
    )
    brand_source_indices = (
        sorted({idx for idx in (c.get("source_index") for c in brand_candidates) if idx is not None})
        if not brand_conflict and merged_brand_identity is not None
        else []
    )
    merged_identity = {
        "product_name": merged_product_identity,
        "brand_name": merged_brand_identity,
        "product_source_indices": product_source_indices,
        "brand_source_indices": brand_source_indices,
        "user_confirmed_same_product": force_same_product,
        "conflict_level": identity_conflict_level,
    }

    return {
        "bundle_id": bundle.get("bundle_id"),
        "image_count": len(items),
        "question_text": bundle.get("question_text"),
        "question_input_type": bundle.get("question_input_type"),
        "question_intent": bundle.get("question_intent"),
        "supplemental_texts": list(bundle.get("supplemental_texts") or []),
        "product_candidates": _dedupe([c["value"] for c in product_candidates]),
        # Round B.3.1 Task D：不參與 identity conflict 判斷，只供 Product
        # Retrieval 候選重試使用，見 main.py
        # _run_product_retrieval_with_name_variants()。
        "product_name_alternates": _dedupe([c["value"] for c in product_name_alternates]),
        "brand_candidates": _dedupe([c["value"] for c in brand_candidates]),
        "secondary_trademark_candidates": _dedupe([c["value"] for c in secondary_trademark_candidates]),
        "merged_product_identity": merged_product_identity,
        "merged_brand_identity": merged_brand_identity,
        # Task 16：full label（完整標示成分）與 analysis ingredients（實際
        # 拿去做 interaction／risk 分析的主要成分）分開兩層，不混成單一欄位。
        "ingredients": full_label_ingredients,
        "active_or_key_ingredients": active_or_key_ingredients,
        "usage": final_usage,
        # Round B.2.6：usage_evidence 是分句、分類後的完整紀錄（每筆含
        # source_index／raw_text／evidence_kind／evidence_priority，見
        # _merge_usage_evidence()），包含被排除在 Primary Answer 之外的
        # 行銷／加量式次要敘述——不會從系統中消失，只是不會被當成系統對
        # 使用者的建議。usage_raw_evidence 保留每張照片「整段」原始食用
        # 方式文字（source-aware，未分句，供除錯／backend 完整追溯使用）。
        # usage_conflict 標示 Primary 層級是否偵測到跨照片明確衝突的劑量
        # 資訊——衝突時 "usage" 會是 None，呼叫端應顯示誠實的「請以實體
        # 包裝標示為準」文案，不得 silently 選一個。usage_secondary_note
        # 是「次要敘述帶有跟 Primary 不同劑量結構」時的誠實提醒（不強制
        # 使用者一定要看到，呼叫端可以選擇放進主卡或「查看完整標示」）。
        "usage_evidence": merged_usage_evidence,
        "usage_raw_evidence": usage_evidence,
        "usage_conflict": usage_conflict,
        "usage_secondary_note": usage_secondary_note,
        # Final Release Stabilization Section 14, 16：結構化欄位——
        # serving_size（每份量）／maximum_limit（攝取上限）都不是
        # recommended_dosage（建議每天吃多少），呼叫端據此判斷「有份量／
        # 上限但沒有建議量」這種組合，回答時才能明確說明差異，不會把
        # 每份量或上限誤答成建議量（見 Section 16 範例）。
        "usage_serving_size_text": usage_serving_size_text,
        "usage_maximum_limit_text": usage_maximum_limit_text,
        "usage_has_recommended_dosage": usage_has_recommended_dosage,
        "net_content": final_net_content,
        # RA-2 Completion Pass Section 16：只在明確比對到「N單位（...日量
        # ...）」格式時才會有 daily_reference_quantity 值；一般案例（60錠／
        # 30粒／0.7g×30錠／每包裝含30份）daily_reference_quantity 固定是
        # None，package_net_count 就是原始 net_content 全文，不影響既有
        # net_content 欄位本身的既有行為。
        **_parse_net_content_daily_reference(final_net_content),
        "warnings": final_warnings,
        "allergens": final_allergens,
        # Task 6：包裝字號候選（每筆已含 source_index），供 main.py 決定
        # official identifier lookup 優先序與 user-facing 顯示（Task 10）。
        "package_identifiers": package_identifiers,
        "claims": final_claims,
        "source_items": source_items,
        # Round B.2.8 Task C：純 OCR 觀察，見 _extract_foreign_regulatory_observation()
        # 的完整說明；hard conflict 時不計算（跟 ingredients／usage 等欄位
        # 同一原則，兩個不同產品的包裝不應該混出一筆「這個 bundle 的海外
        # 法規分類」）。
        "foreign_product_evidence": (
            None
            if identity_conflict_level == "hard"
            else _extract_foreign_regulatory_observation(source_items)
        ),
        # RA-2 Section 7：純 OCR 觀察，見 _extract_expiry_date_evidence()。
        # hard conflict 時不計算，理由跟 foreign_product_evidence 相同——
        # 兩個不同產品的包裝不應該混出一筆「這個 bundle 的到期日」。
        "expiry_evidence": (
            None if identity_conflict_level == "hard" else _extract_expiry_date_evidence(source_items)
        ),
        "identity_conflicts": identity_conflicts,
        # Round B.2.3 Task 2：none／soft／hard，取代單純的 bool，見
        # _classify_identity_conflict_level() 的完整說明。
        "identity_conflict_level": identity_conflict_level,
        "merged_identity": merged_identity,
        # Task 11：這次的 identity 是不是由使用者明確確認「同一產品」而
        # 來（不是 AI 自己判定），供除錯／未來延伸使用。
        "user_confirmed_same_product": force_same_product,
    }
