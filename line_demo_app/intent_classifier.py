"""Intent classifier for LINE text messages.

依關鍵字比對，判斷使用者這次輸入屬於哪一種查詢意圖，
決定最後要組出哪一張 Flex 卡片。分析流程本身不受影響，
所有意圖都共用同一份 research_pipeline 分析結果。
"""

from __future__ import annotations

# 詐騙／可疑廣告的明確查證疑問句關鍵字（P0：明確詐騙／可疑廣告詢問被
# product_query 搶走）。ENTITY ≠ INTENT：句子裡出現產品名稱不代表 primary
# intent 就是 product_query，只要命中這裡任一關鍵字，代表使用者本次主要
# 是在問「這是不是詐騙／這廣告可信嗎」，必須讓 claim_analysis_query 勝出。
# 同時匯出給 report_agent.py 使用（判斷是否要以「詐騙警示卡」呈現），
# 避免另外維護一份重複的關鍵字清單。
SCAM_EXPLICIT_QUESTION_KEYWORDS = [
    "詐騙", "騙人", "真的假的", "真的嗎", "可以相信", "假廣告", "可疑", "被騙",
]

# 意圖分類與對應關鍵字。
# 若同一句話同時命中多個分類，採「命中關鍵字數最多」者勝出；
# 若平手，採下列清單中較前面的分類優先（可依實際需求調整順序）。
#
# 依需求規格書第 12（意圖判斷／避免答非所問）點新增 usage_query、safety_query；
# 依使用者最新回饋再新增 health_food_query、effect_query、general_knowledge_query，
# 對應「保健食品查詢／成分查詢／功效查詢／一般知識問答」等分類，
# 避免不同類型的問題（例如純粹問功效、問保健食品本身）被誤套用同一張卡片。
INTENT_KEYWORDS: dict[str, list[str]] = {
    "product_query": [
        "品牌", "產品", "有哪些", "推薦", "可以買", "廠商", "哪些魚油", "哪些保健食品",
        "這是什麼", "是什麼", "哪裡買", "哪裡有賣",
    ],
    # 保健食品查詢：泛問「這個保健食品／健康食品如何」，與品牌產品查詢共用同一張產品卡。
    "health_food_query": [
        "保健食品", "保健品", "健康食品", "這個產品好嗎", "這個東西好嗎", "這款產品",
    ],
    # Product Verification Presentation Cleanup：明確「許可／登記」查證問句
    # （例如「威望身寶寧有健康食品許可嗎？」）必須優先判成 registration_query，
    # 不能被 health_food_query 的「健康食品」這類泛用詞蓋過——這類問句在問
    # 「這個產品是否有官方健康食品許可／登記」，是明確的合規查證意圖，不是
    # 在問「這個保健食品好不好」。新增的詞彙都是具體的查證用語（許可／核備／
    # 健食字／登錄），刻意不加「健康食品」「保健品」這類泛用詞，避免「什麼是
    # 健康食品」「健康食品有哪些」「推薦健康食品」這種一般問題被誤判。
    "registration_query": [
        "登記", "核可", "合法", "許可證", "衛福部", "字號", "證況",
        "許可", "核備", "健食字", "登錄",
    ],
    # 「注意事項」放在這裡（而不是 safety_query 或 product_query）：使用者問
    # 「魚油有哪些注意事項」是在問「這個成分／保健品」本身的一般注意事項，
    # 屬於成分／功效查詢的範疇，不是在問「有哪些產品」（product_query 的
    # 「有哪些」關鍵字純屬字面巧合，語意上完全是兩回事，見 P0 修正需求：
    # 一般保健品／成分查詢不得被誤判成需要品牌／產品名稱的產品查詢）。
    "ingredient_query": [
        "成分", "含有什麼", "成份", "含有哪些成分", "注意事項",
    ],
    # 功效查詢：問「效果／好處」本身，與廣告誇大查證（claim_analysis_query）的
    # 「有效嗎／真的嗎」語氣區分開來，避免兩者關鍵字互相搶分。
    "effect_query": [
        "功效", "有什麼作用", "有什麼效果", "有什麼好處", "效果如何", "作用是什麼", "好處是什麼",
    ],
    "interaction_query": [
        "一起吃", "交互作用", "衝突", "禁忌", "可以和", "不能和什麼一起吃",
    ],
    # 廣告誇大／醫療效能查證：這類詞代表內容本身在做誇大或醫療效能宣稱，
    # 屬於「安全／合規」相關意圖，不可被「保健食品」「產品」這類泛用詞蓋過
    # （見下方 SAFETY_CRITICAL_INTENTS 的優先判斷邏輯）。
    "claim_analysis_query": [
        "誇大", "真嗎", "能治療嗎", "有效嗎", "廣告", "宣稱", "違規",
        "治癒", "根治", "痊癒", "不用吃藥", "不需要吃藥", "免吃藥", "改善",
        # 詐騙／可疑廣告明確疑問句（見上方 SCAM_EXPLICIT_QUESTION_KEYWORDS 說明）。
        *SCAM_EXPLICIT_QUESTION_KEYWORDS,
        # 常見誇大療效／來源背書訊號：單獨出現不代表詐騙，但要能讓
        # claim_analysis_query 命中，才能把產品名稱只當成查證對象，
        # 而不是被 product_query 的「推薦」等泛用詞搶走 primary intent。
        "降血壓", "清血管", "名醫推薦", "醫師保證", "私訊購買",
    ],
    # 詢問用法用量／保存方式：例如「怎麼使用」「一天吃幾顆」。
    "usage_query": [
        "怎麼使用", "如何使用", "怎麼吃", "怎麼服用", "怎麼喝", "用法", "用量",
        "一天吃幾顆", "一次吃幾顆", "每天吃幾顆", "怎麼保存", "如何保存", "保存方式", "劑量",
    ],
    # 詢問成分安全性／是否可以吃／有沒有風險：例如「這樣能吃嗎」「有沒有風險」。
    "safety_query": [
        "安全嗎", "能吃嗎", "可以吃嗎", "能不能吃", "會怎樣", "有沒有風險", "危險嗎",
        "有副作用嗎", "副作用", "有沒有問題", "能不能用", "可以用嗎", "孕婦可以吃嗎", "懷孕可以吃嗎",
        "風險評估", "風險分析",
    ],
    # 一般知識問答：與特定品牌/產品無關的教育性提問，例如「魚油是什麼」「為什麼要吃益生菌」。
    "general_knowledge_query": [
        "是什麼意思", "什麼是", "為什麼要吃", "差別在哪", "差異在哪", "原理是什麼",
    ],
    # 一般保健需求／類別推薦：使用者只描述健康需求或身體部位（例如「保養眼睛」「顧肝」），
    # 沒有指定任何品牌或產品名稱，這種問題不該被導去產品查詢卡（那張卡查不到品牌/品名
    # 只會回「資訊不足，請補充品牌與產品名稱」，答非所問）。這裡只回答相關的保健成分類別，
    # 不指定或推薦特定品牌。
    "category_recommendation_query": [
        "保養", "可以吃", "想顧", "想保養", "想加強", "想改善",
        "有什麼保健品", "有什麼保健食品", "有什麼營養品",
        "推薦的保健品", "推薦保健品", "推薦什麼保健品",
        "應該補充什麼", "適合吃什麼", "怎麼保養", "如何保養",
    ],
}

# 分類優先順序（平手時使用），可依團隊討論調整
INTENT_PRIORITY = [
    "registration_query",
    "interaction_query",
    "usage_query",
    "safety_query",
    "claim_analysis_query",
    "effect_query",
    "ingredient_query",
    "category_recommendation_query",
    "health_food_query",
    "product_query",
    "general_knowledge_query",
]

# 安全／合規相關意圖：只要命中任一關鍵字，就必須直接勝出，
# 不可以跟 health_food_query／product_query 這類泛用詞比字數多寡。
# 這是修正「這個保健食品可以根治糖尿病，不用吃藥」被『保健食品』一詞
# 誤判成 health_food_query（產品查詢卡），蓋掉『根治／不用吃藥』等
# 更重要的誇大宣稱訊號的根本問題：泛用詞很常見，命中次數天生就比較多，
# 用純字數比較永遠會輸給安全訊號。
SAFETY_CRITICAL_INTENTS = [
    "registration_query",
    "interaction_query",
    "claim_analysis_query",
    "safety_query",
]

DEFAULT_INTENT = "general"


def _debug_log_intent_classification(text: str, intent: str) -> None:
    """輸出意圖判斷的除錯資訊，方便追查是否答非所問（需求規格書第 12 點）。"""
    banner = "=" * 26
    print(f"\n{banner}\n【Intent Classification】\n{banner}\n使用者輸入：\n{text}\n判斷意圖：\n{intent}\n")


def _pick_by_priority(top_intents: list[str]) -> str:
    for intent in INTENT_PRIORITY:
        if intent in top_intents:
            return intent
    return top_intents[0]


def classify_intent(text: str) -> str:
    """依關鍵字比對回傳最可能的意圖分類。

    找不到任何關鍵字時回傳 "general"，代表沿用預設的風險分析卡片
    （即目前 claim_analysis_query 用的 build_risk_report_flex）；
    這個預設只應該在真的判斷不出意圖時使用，不能變成「什麼問題都回同一張卡」。

    判斷分兩層：
    1. 先看安全／合規相關意圖（SAFETY_CRITICAL_INTENTS）有沒有命中任何關鍵字，
       只要有命中就直接採用，不跟其他意圖比字數。
       原因：「保健食品」「產品」這類泛用詞幾乎每句話都會出現，命中次數天生較多；
       若跟「根治」「不用吃藥」這類誇大宣稱訊號單純比字數，安全訊號永遠會輸，
       導致高風險宣稱被誤判成單純的產品查詢（見使用者回報的「文不對題」問題）。
    2. 都沒有命中安全意圖，才在其餘（資訊性）意圖之間比字數決定。
    """
    if not text or not text.strip():
        _debug_log_intent_classification(text, DEFAULT_INTENT)
        return DEFAULT_INTENT

    scores: dict[str, int] = {}
    for intent, keywords in INTENT_KEYWORDS.items():
        score = sum(1 for keyword in keywords if keyword in text)
        if score > 0:
            scores[intent] = score

    if not scores:
        _debug_log_intent_classification(text, DEFAULT_INTENT)
        return DEFAULT_INTENT

    safety_scores = {intent: score for intent, score in scores.items() if intent in SAFETY_CRITICAL_INTENTS}
    if safety_scores:
        max_safety_score = max(safety_scores.values())
        top_safety_intents = [intent for intent, score in safety_scores.items() if score == max_safety_score]
        intent = top_safety_intents[0] if len(top_safety_intents) == 1 else _pick_by_priority(top_safety_intents)
        _debug_log_intent_classification(text, intent)
        return intent

    max_score = max(scores.values())
    top_intents = [intent for intent, score in scores.items() if score == max_score]
    intent = top_intents[0] if len(top_intents) == 1 else _pick_by_priority(top_intents)
    _debug_log_intent_classification(text, intent)
    return intent
