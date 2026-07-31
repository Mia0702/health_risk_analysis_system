"""迴歸測試：一般保健需求（沒有指定品牌／產品）不可以被誤判成
「產品查詢資訊不足」，必須被判定為 CATEGORY_RECOMMENDATION（category_recommendation_query）。

案例：「我想保養眼睛，有什麼保健品可以吃」目前會被「保健品」關鍵字帶去
health_food_query（產品查詢卡），但使用者根本沒有指定任何品牌或產品名稱，
最後只會顯示「資訊不足，請補充完整的品牌與產品名稱」，答非所問。

驗收案例（對應使用者需求文件）：
- 「保養眼睛可以吃什麼」→ category_recommendation_query
- 「大研生醫魚油有哪些成分」→ ingredient_query（既有的 PRODUCT_SPECIFIC_QUERY 行為，不可變動）
- 「雙鶴極品靈芝有合法登記嗎」→ registration_query（既有的 REGISTRATION_CHECK 行為，不可變動）
"""

from line_demo_app.intent_classifier import classify_intent


def test_general_eye_care_question_is_category_recommendation():
    intent = classify_intent("我想保養眼睛，有什麼保健品可以吃")
    assert intent == "category_recommendation_query"


def test_short_variant_eye_care_question_is_category_recommendation():
    intent = classify_intent("保養眼睛可以吃什麼")
    assert intent == "category_recommendation_query"


def test_other_general_health_goal_question_is_category_recommendation():
    intent = classify_intent("想顧肝，有推薦的保健品嗎")
    assert intent == "category_recommendation_query"


def test_specific_brand_ingredient_question_is_unchanged():
    """使用者已指定品牌＋產品名稱，問成分，必須維持既有的 ingredient_query 行為。"""
    intent = classify_intent("大研生醫魚油有哪些成分")
    assert intent == "ingredient_query"


def test_registration_check_question_is_unchanged():
    """既有的登記／合法性查詢行為不可變動。"""
    intent = classify_intent("雙鶴極品靈芝有合法登記嗎")
    assert intent == "registration_query"


def test_generic_health_food_question_without_recommendation_wording_is_unchanged():
    """單純問「這個保健食品好嗎」（沒有保養／可以吃什麼等推薦語氣）維持原本的 health_food_query。"""
    intent = classify_intent("這個保健食品好嗎")
    assert intent == "health_food_query"


def test_safety_critical_intent_still_wins_over_category_recommendation():
    """安全／合規訊號（例如根治、不用吃藥）不可以被一般保健推薦意圖蓋過。"""
    intent = classify_intent("這個保健食品可以根治糖尿病，不用吃藥")
    assert intent == "claim_analysis_query"
