# 風險層級樣式與中文標籤（畫面全面改為繁體中文，且顏色需一眼可辨識）
RISK_STYLES = {
    "high": {"label": "高風險", "color": "#D93025", "background": "#FCE8E6"},
    "medium": {"label": "中風險", "color": "#F29900", "background": "#FFF4E5"},
    "low": {"label": "低風險", "color": "#188038", "background": "#E6F4EA"},
    "unknown": {"label": "無法判定", "color": "#5F6368", "background": "#F1F3F4"},
}

INPUT_TYPE_LABELS = {
    "text": "文字輸入",
    "link": "網址連結",
    "image": "拍照辨識",
    "speech": "語音辨識",
    "unknown": "未知輸入類型",
}

# A2 — True Compact UX audit 發現：上一輪只改了 report_agent.py 內部用的
# user-facing severity 字樣，這份 templates.py 自己的 SEVERITY_LABELS（供
# _build_interaction_section()／_effect_caution_section() 這兩個 templates.py
# 本地函式使用，與 report_agent.py 同名函式是兩個不同函式）沒有一起改，
# 導致真實 LINE 的 interaction_query 卡片（build_interaction_flex() 在
# report 沒有 interaction_section 欄位時會 fallback 用到這裡，見下方
# _build_interaction_section() 的說明）仍然顯示「嚴重程度：高」。這裡才是
# 真正外露給使用者看的欄位，backend severity（high/medium/low）完全不變。
SEVERITY_LABELS = {
    "high": "需特別留意",
    "medium": "建議留意",
    "low": "一般注意",
    "unknown": "建議留意",
}

# ---------------------------------------------------------------------------
# 字卡重整（Flex Message 視覺整理）用的柔和色盤。
#
# 規則：每張卡只用「該次狀態的一種主要提示色」，且只能小範圍使用（header／
# 狀態文字／icon／左側色條／主要按鈕），不得整張卡大面積填色，也不得同一張
# 卡同時出現紅黃綠。這裡刻意獨立於既有 RISK_STYLES（沿用給 build_risk_report_flex
# 等既有卡片使用，避免大規模改動已測試通過的既有卡片配色），只給本輪新增／
# 調整的卡片（Ingredient Risk／Insufficient／詐騙警示 header）使用。
# ---------------------------------------------------------------------------
CARD_ACCENT_COLORS = {
    "low": "#7FA98B",
    "medium": "#C79A4A",
    "high": "#C9786F",
    "general": "#7189A6",
    "insufficient": "#8B8580",
}
TEXT_PRIMARY_COLOR = "#333333"
TEXT_SECONDARY_COLOR = "#666666"
CARD_BACKGROUND_COLOR = "#FFFFFF"
CARD_SECONDARY_BLOCK_COLOR = "#F6F7F8"
RISK_LEVEL_LABEL_FALLBACK = {"low": "一般注意", "medium": "建議留意", "high": "需特別留意", "insufficient": "資料有限"}


def _risk_style(risk_level: str) -> dict:
    return RISK_STYLES.get(risk_level, RISK_STYLES["unknown"])


def _input_type_label(input_type: str) -> str:
    return INPUT_TYPE_LABELS.get(input_type, INPUT_TYPE_LABELS["unknown"])


def _severity_label(severity: str) -> str:
    return SEVERITY_LABELS.get(severity, SEVERITY_LABELS["unknown"])


def _limit_text(value: str, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def _limited_items(items: list[str], limit: int, default: str) -> list[str]:
    visible_items = [_limit_text(item, 120) for item in items if str(item).strip()][:limit]
    return visible_items or [default]


def _ingredient_item_lines(items: list[dict], limit: int = 6) -> list[str]:
    """把 ingredient_items（見 report_agent.py）轉成顯示文字：中文名稱在前、
    英文原文在後；查無受控中文對照時顯示原文並標註「中文名稱待確認」，
    不可以只顯示未翻譯的全大寫英文原料。
    """
    lines = []
    for item in items[:limit]:
        raw_name = str(item.get("raw_name") or "").strip()
        zh_name = item.get("zh_name")
        if zh_name:
            lines.append(_limit_text(f"{zh_name}（{raw_name}）" if raw_name else zh_name, 120))
        else:
            lines.append(_limit_text(f"{raw_name}（中文名稱待確認）" if raw_name else "中文名稱待確認", 120))
    return lines or ["尚無資料"]


def _section(title: str, items: list[str], color: str, item_size: str = "md", title_size: str = "md") -> dict:
    """條列式段落。item_size/title_size 預設從 sm 提高為 md，讓長輩用戶更容易閱讀。"""
    contents = [
        {"type": "text", "scaling": True, "text": title, "weight": "bold", "size": title_size, "color": "#202124"}
    ]
    for item in items:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "scaling": True, "text": "•", "size": item_size, "color": color, "flex": 0, "weight": "bold"},
                    {"type": "text", "scaling": True, "text": item, "wrap": True, "size": item_size, "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _build_interaction_section(interactions: list[dict]) -> dict:
    contents = [
        {"type": "text", "scaling": True, "text": "交互作用警示", "weight": "bold", "size": "lg", "color": "#D93025"},
    ]
    for interaction in interactions[:3]:
        subject = _limit_text(interaction.get("subject", ""), 40)
        object_ = _limit_text(interaction.get("object", ""), 40)
        severity = interaction.get("severity", "unknown")
        description = _limit_text(interaction.get("description", ""), 80)
        contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": f"{subject} × {object_}", "wrap": True, "size": "lg", "color": "#D93025", "weight": "bold"},
                    {"type": "text", "scaling": True, "text": f"嚴重程度：{_severity_label(severity)}", "wrap": True, "size": "md", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": f"可能原因：{description}", "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


_INTERACTION_CONTEXT_COLORS = {
    "product_only": "#5F6368",
    "pair_query": "#F29900",
    "confirmed_co_use": "#D93025",
    "uncertain": "#5F6368",
}


def _build_interaction_context_box(report: dict) -> dict | None:
    """依 report_agent.generate_demo_report()／generate_interaction_report()
    算出的 interaction_context_status（product_only／pair_query／
    confirmed_co_use／uncertain，圖片／語音／文字共用同一套判定）組出對應的
    區塊。舊格式（沒有 interaction_context_status，例如舊版測試直接建構的
    report dict）回傳 None，由呼叫端 fallback 回既有的「交互作用警示」區塊，
    維持向後相容。
    """
    status = report.get("interaction_context_status")
    section = report.get("interaction_section")
    if not status or not section:
        return None

    color = _INTERACTION_CONTEXT_COLORS.get(status, "#5F6368")
    contents = [
        {"type": "text", "scaling": True, "text": section.get("title", ""), "weight": "bold", "size": "lg", "color": color},
        {"type": "text", "scaling": True, "text": _limit_text(section.get("summary", ""), 200), "wrap": True, "size": "md", "color": "#3C4043"},
    ]
    for item in (section.get("items") or [])[:3]:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "scaling": True, "text": "•", "size": "md", "color": color, "flex": 0, "weight": "bold"},
                    {"type": "text", "scaling": True, "text": _limit_text(item, 160), "wrap": True, "size": "md", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _build_profile_alert_box(report: dict) -> dict | None:
    """LINE 個人化安全設定檔 MVP：「依您的設定提醒」獨立區塊。只有
    report_agent 判定有可顯示內容（profile_alert_section 非 None）時才渲染，
    固定附上「個人設定資料：由您自行提供」與最後更新時間，不得標示為 TFDA
    官方資料、醫療紀錄或系統驗證結果。
    """
    section = report.get("profile_alert_section")
    if not section or not section.get("items"):
        return None

    contents = [
        {"type": "text", "scaling": True, "text": section.get("title", "依您的設定提醒"), "weight": "bold", "size": "lg", "color": "#1A73E8"},
    ]
    for item in section["items"][:5]:
        contents.append(
            {
                "type": "box",
                "layout": "baseline",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "scaling": True, "text": "•", "size": "md", "color": "#1A73E8", "flex": 0, "weight": "bold"},
                    {"type": "text", "scaling": True, "text": _limit_text(item, 200), "wrap": True, "size": "md", "color": "#3C4043", "flex": 1},
                ],
            }
        )
    contents.append(
        {"type": "text", "scaling": True, "text": _limit_text(section.get("source_note", ""), 120), "wrap": True, "size": "xs", "color": "#5F6368"}
    )
    return {"type": "box", "layout": "vertical", "spacing": "md", "contents": contents}


def _thick_divider() -> dict:
    """區隔「摘要／重點／建議」與「詳細資訊」等主要段落用的視覺分隔線。"""
    return {"type": "text", "scaling": True, "text": "────────────", "size": "xs", "color": "#BDBDBD", "align": "center"}


def _build_summary_intro(
    report: dict,
    accent_color: str,
    background_color: str,
    extra_line: str | None = None,
) -> list[dict]:
    """親切開場 → 一句話結論 → AI 分析摘要 → 本次重點 → 呷安心建議，長輩友善版面統一由此組出，供每張卡共用。

    使用者要求「先看懂結果，再看細節」：AI 分析摘要是一段自然語言段落（不是條列），
    本次重點與呷安心建議才用條列呈現，之後才輪到詳細產品資訊。
    """
    greeting = report.get("greeting") or "😊 我幫您查詢完成囉！"
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    ai_summary = report.get("ai_summary") or "本次分析未能整理出明確的摘要說明，建議提供更完整的內容再查詢一次。"
    # Answer-First, Compact UX Patch Task D／G：主卡「本次重點」最多 3 點，
    # 完整清單仍保留在 report["key_points"]／backend，不從資料裡刪除。
    key_points = _limited_items(report.get("key_points", []), 3, "本次分析未能整理出明確的重點。")
    recommendations = _limited_items(report.get("recommendations", []), 3, "本分析結果僅供參考，請自行留意產品標示與相關警語。")

    conclusion_contents = [
        {
            "type": "text", "scaling": True,
            "text": f"{conclusion_emoji} {conclusion_text}",
            "weight": "bold",
            "size": "xl",
            "wrap": True,
            "color": accent_color,
        },
    ]
    if extra_line:
        conclusion_contents.append({"type": "text", "scaling": True, "text": extra_line, "size": "sm", "color": "#5F6368"})

    return [
        {"type": "text", "scaling": True, "text": greeting, "weight": "bold", "size": "xl", "wrap": True, "color": "#202124"},
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": conclusion_contents,
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "📝 AI 分析摘要", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "scaling": True, "text": ai_summary, "wrap": True, "size": "lg", "color": "#3C4043"},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("📌 本次重點", key_points, accent_color, item_size="lg"),
        {"type": "separator", "color": "#E0E0E0"},
        _section("💡 呷安心建議", recommendations, "#188038", item_size="lg"),
        _thick_divider(),
    ]


def _build_knowledge_message(status: str) -> dict | None:
    if status == "disabled":
        return None
    if status == "not_found":
        text = "本次未在知識庫中比對到已知的交互作用資料，這不代表產品絕對安全。"
    elif status in {"failed", "unavailable"}:
        text = "知識庫查詢本次未能完成，本報告僅根據語意分析結果產生。"
    else:
        return None
    return {
        "type": "text", "scaling": True,
        "text": text,
        "wrap": True,
        "size": "lg",
        "color": "#5F6368",
    }


_SCAM_RISK_ACCENT_COLORS = {
    "high": CARD_ACCENT_COLORS["high"],
    "medium": CARD_ACCENT_COLORS["medium"],
    "low": CARD_ACCENT_COLORS["low"],
    "unknown": CARD_ACCENT_COLORS["general"],
}


def _build_scam_warning_flex(report: dict) -> dict:
    """詐騙／可疑廣告警示卡（P0：明確詐騙／可疑廣告詢問被 product_query 搶走）。

    primary intent 是「這是不是詐騙／這廣告可信嗎」時使用；句子裡出現的
    產品名稱只作為 verification target（查證證據之一），不會因為資料庫
    查無資料就宣稱「已確認為詐騙」，也不會因為辨識到產品名稱就改回產品
    查詢卡。分五區：風險判斷／可疑宣稱／可疑話術／查證結果／建議。
    """
    risk_level = report.get("risk_level", "unknown")
    # 詐騙警示卡只用「該次風險等級對應的一種主要提示色」，且只在 header／
    # 風險判斷文字這類小範圍元素使用；high 不得用大面積鮮紅，改用柔和的
    # 乾燥玫瑰色（見 CARD_ACCENT_COLORS），其餘區塊一律用中性灰階文字，
    # 不會同一張卡同時出現紅黃綠三色。
    accent_color = _SCAM_RISK_ACCENT_COLORS.get(risk_level, _SCAM_RISK_ACCENT_COLORS["unknown"])
    scam_risk_badge = report.get("scam_risk_badge") or "⚪ 資訊不足，建議提供更完整內容以利判斷"

    # Answer-First, Compact UX Patch Task D／G：主卡最多顯示 Top 3 可疑訊號，
    # 完整清單仍保留在 report["scam_suspicious_claims"]／["scam_sales_tactics"]
    # （backend／Analysis Context），不從資料裡刪除，只是主卡不一次全部顯示。
    suspicious_claims = _limited_items(
        [f"{item.get('text', '')}\n　→ {item.get('note', '')}" for item in report.get("scam_suspicious_claims", [])],
        3,
        "本次輸入內容中未偵測到明確的療效／醫療相關宣稱字詞。",
    )
    sales_tactics = _limited_items(
        [f"{item.get('text', '')}\n　→ {item.get('note', '')}" for item in report.get("scam_sales_tactics", [])],
        3,
        "本次輸入內容中未偵測到明確的銷售話術字詞。",
    )

    verification_result = report.get("scam_verification_result") or {}
    verification_product_name = verification_result.get("product_name") or "本次未辨識出明確的產品名稱"
    verification_source_details = _limited_items(
        verification_result.get("source_details", []), 5, "本次未執行產品資料查證。"
    )
    verification_message = verification_result.get("message") or "查無資料不代表已確認為詐騙。"

    advice_items = _limited_items(
        report.get("scam_advice", []), 6, "重要決策請諮詢專業人士，不要僅依廣告內容購買。"
    )

    body_contents = [
        {"type": "text", "scaling": True, "text": "😟 這則訊息可能需要您多加留意", "weight": "bold", "size": "xl", "wrap": True, "color": "#202124"},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "🚨 風險判斷", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "scaling": True, "text": scam_risk_badge, "wrap": True, "size": "lg", "weight": "bold", "color": accent_color},
            ],
        },
        _thick_divider(),
        # 其餘區塊一律用中性灰階（TEXT_SECONDARY_COLOR）而非各自的紅／橙／綠，
        # 避免同一張卡同時出現紅黃綠三色；「一種主要提示色」只用在 header／
        # 風險判斷文字這兩處小範圍元素。
        _section("⚠️ 可疑宣稱", suspicious_claims, TEXT_SECONDARY_COLOR, item_size="md"),
        _thick_divider(),
        _section("📣 可疑話術", sales_tactics, TEXT_SECONDARY_COLOR, item_size="md"),
        _thick_divider(),
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "🔎 查證結果", "weight": "bold", "size": "md", "color": "#202124"},
                {"type": "text", "scaling": True, "text": f"產品：{_limit_text(verification_product_name, 60)}", "wrap": True, "size": "md", "color": "#3C4043"},
                *[
                    {"type": "text", "scaling": True, "text": line, "wrap": True, "size": "md", "color": "#3C4043"}
                    for line in verification_source_details
                ],
                {"type": "text", "scaling": True, "text": _limit_text(verification_message, 260), "wrap": True, "size": "sm", "color": "#5F6368"},
            ],
        },
        _thick_divider(),
        _section("💡 建議", advice_items, TEXT_SECONDARY_COLOR, item_size="md"),
    ]

    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "sm",
            "backgroundColor": accent_color,
            "contents": [
                {"type": "text", "scaling": True, "text": "詐騙／可疑廣告警示", "weight": "bold", "size": "xxl", "color": "#FFFFFF", "wrap": True},
                {"type": "text", "scaling": True, "text": "可疑宣稱、詐騙話術與查證結果", "size": "sm", "color": "#FFFFFF"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "lg",
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": "本結果僅為 AI 初步篩檢之可疑訊號提示，非官方詐騙認定，僅供參考。",
                    "wrap": True,
                    "size": "sm",
                    "color": "#5F6368",
                }
            ],
        },
    }
    return flex_content


def _ingredient_effect_summary_block(summary: dict) -> dict:
    """Task 20：主卡 Top 3 主要成分「【成分名】作用：.../本次提醒：...」
    區塊，清楚區分「系統收錄作用」（HAS_EFFECT，不影響風險判斷）與
    「本次需要注意」（這次算出來的 interaction_warnings），不得把兩者
    混為一談（Task 21：Effect 不參與 Risk Scoring）。"""
    ingredient = summary.get("ingredient") or ""
    effect_display = summary.get("effect_display") or EFFECT_NOT_COLLECTED_NOTE_FALLBACK
    reminder = summary.get("reminder") or "目前未查到相關交互作用紀錄。"
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "margin": "sm",
        "contents": [
            {"type": "text", "scaling": True, "text": f"【{_limit_text(ingredient, 30)}】", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
            {"type": "text", "scaling": True, "text": f"作用：{_limit_text(effect_display, 100)}", "wrap": True, "size": "xs", "color": TEXT_SECONDARY_COLOR},
            {"type": "text", "scaling": True, "text": f"本次提醒：{_limit_text(reminder, 100)}", "wrap": True, "size": "xs", "color": TEXT_SECONDARY_COLOR},
        ],
    }


# Round B.2.9 Task H：與 report_agent.EFFECT_NOT_COLLECTED_NOTE 同步移除
# 「作用資訊：」前綴，避免與下方固定加上的「作用：」欄位標籤重複顯示成
# 「作用：作用資訊：……」。
def _is_effect_found_summary(summary: dict) -> bool:
    """Round B.2.9 Task H：優先讀取結構化的 effect_status（新欄位，見
    report_agent.build_ingredient_effect_summaries()），舊呼叫端（既有測試
    直接傳 dict、沒有這個欄位）才 fallback 比對顯示文字，維持向後相容。
    """
    status = summary.get("effect_status")
    if status:
        return status == "found"
    return bool(summary.get("effect_display")) and summary.get("effect_display") != EFFECT_NOT_COLLECTED_NOTE_FALLBACK


def _split_effect_summaries_by_status(summaries: list[dict]) -> tuple[list[dict], list[dict]]:
    """Round B.2.9 Task H：把成分作用清單拆成「有查到作用資料」與「尚未
    收錄」兩組，供呼叫端把後者聚合成一句話，不再逐項重複相同的樣板文字。
    """
    found: list[dict] = []
    not_found: list[dict] = []
    for summary in summaries or []:
        if not isinstance(summary, dict):
            continue
        (found if _is_effect_found_summary(summary) else not_found).append(summary)
    return found, not_found


def _is_fully_uninformative_not_found_summary(summary: dict) -> bool:
    """Round B.2.9 Task H：detail view（「查看全部成分與作用」）聚合時，只
    合併「完全沒有任何資訊」的項目——沒有作用資料、也沒有真正的交互作用
    提醒（reminder 只是既有的通用未查到文字）。如果這個成分其實有實際的
    交互作用提醒（即使沒有作用資料），仍必須保留獨立區塊顯示，不能因為
    聚合而讓使用者漏看真正的安全提醒。
    """
    if _is_effect_found_summary(summary):
        return False
    reminder = str(summary.get("interaction_note") or summary.get("reminder") or "").strip()
    return not reminder or reminder == "目前未查到相關交互作用紀錄。"


def _aggregated_not_found_effect_text(not_found_summaries: list[dict]) -> str:
    """呼叫端（主卡最多 3 項、detail view 每頁最多 6 項，見既有分頁上限）
    本身已經是有界的小清單，這裡刻意列出全部成分名稱，不截斷——只是把
    「作用：目前系統知識庫尚未收錄足夠資料」這句重複樣板文字合併成一句話，
    不是要隱藏使用者原本看得到的成分名稱本身（見「查看全部成分與作用」
    既有測試對完整清單的要求）。
    """
    names = [s.get("ingredient") for s in not_found_summaries if s.get("ingredient")]
    if len(names) == 1:
        return f"「{_limit_text(names[0], 20)}」目前尚無作用資料。"
    preview = "、".join(_limit_text(name, 20) for name in names)
    return f"另有 {len(names)} 項成分目前尚無作用資料：{preview}。"


EFFECT_NOT_COLLECTED_NOTE_FALLBACK = "目前系統知識庫尚未收錄足夠資料。"
# 與 report_agent.EFFECT_SCOPE_NOTE 文字刻意保持一致（templates.py 不 import
# report_agent，避免循環 import，這裡獨立宣告同一份保守用語）。
_EFFECT_SCOPE_NOTE = (
    "以上為目前系統知識庫收錄的成分作用整理，僅供一般資訊參考，"
    "不代表官方核准功效或醫療證據。"
)


def build_ingredient_risk_flex(risk_view: dict, effect_summaries: list[dict] | None = None, analysis_id: str | None = None) -> dict:
    """成分風險摘要卡（Ingredient Risk Flex）：Product Verification 卡片
    「查看成分風險」postback 之後顯示的延伸查詢結果。

    輸入是 report_agent.py::build_ingredient_risk_view() 已經轉換好的精簡
    schema（risk_level／risk_label／headline／risk_basis／ingredients_to_watch／
    reasons／recommendation／sources），這裡純粹只負責排版，不做任何風險
    判斷；畫面只顯示 low／medium／high／insufficient 對應的中文字，不出現
    任何內部數字分數。

    Round B.1 Task 18／19／20／24：Answer-First——headline 本身已經是「直接
    回答」，這裡额外加上【判斷依據】（≤3 點，只來自真實 evidence）與 Top 3
    主要成分的作用／本次提醒摘要（effect_summaries，main.py 已經查好、不在
    這裡重新查詢），保持主卡精簡（Progressive Disclosure，其餘全部成分／
    完整標示／資料來源一律透過下方按鈕另外查看，不塞回主卡）。
    """
    risk_level = risk_view.get("risk_level") or "insufficient"
    risk_label = risk_view.get("risk_label") or RISK_LEVEL_LABEL_FALLBACK.get(risk_level, "資料有限")
    accent_color = CARD_ACCENT_COLORS.get(risk_level, CARD_ACCENT_COLORS["insufficient"])

    headline = risk_view.get("headline") or "已為您整理成分風險摘要。"
    risk_basis = _limited_items(risk_view.get("risk_basis", []), 3, "目前沒有足夠資料可供判斷。")
    ingredients_to_watch = _limited_items(
        risk_view.get("ingredients_to_watch", []), 5, "本次未取得可驗證的成分資料。"
    )
    recommendation = risk_view.get("recommendation") or "如有疑慮，請諮詢醫師或藥師，不要僅依本結果自行判斷。"
    sources = _limited_items(risk_view.get("sources", []), 4, "產品資料庫")
    # Task 5：圖片／頁面辨識出的成分 ≠ 官方產品紀錄，這裡明確標示證據來源，
    # 不讓使用者誤以為每一筆都已經過官方資料驗證。
    evidence_note = risk_view.get("evidence_note")

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": risk_label, "weight": "bold", "size": "sm", "color": accent_color},
                {"type": "text", "scaling": True, "text": _limit_text(headline, 120), "wrap": True, "size": "md", "weight": "bold", "color": TEXT_PRIMARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("判斷依據", risk_basis, accent_color, item_size="sm"),
        {"type": "separator", "color": "#E0E0E0"},
        _section("需注意成分", ingredients_to_watch, accent_color, item_size="md"),
    ]
    if evidence_note:
        body_contents.append(
            {"type": "text", "scaling": True, "text": _limit_text(evidence_note, 100), "wrap": True, "size": "xs", "color": "#8A5A00"}
        )

    # Final Release Stabilization Section 24：Ingredient Usefulness
    # Contract——成分頁不該只是列名字，主卡先用一句話回答「辨識到幾項
    # 主要成分、其中幾項系統查得到作用資料」，讓使用者對「有多少可用
    # 資訊」有明確預期，再往下看細節。total_ingredient_count 沒有值時
    # （既有呼叫端／測試未提供，向後相容）不顯示這句摘要。
    total_ingredient_count = risk_view.get("total_ingredient_count")
    effect_available_count = risk_view.get("effect_available_count")
    if isinstance(total_ingredient_count, int) and total_ingredient_count > 0:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"已辨識 {total_ingredient_count} 項主要成分，目前系統有 {effect_available_count or 0} 項可查到成分作用資料。",
                "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR,
            }
        )

    if effect_summaries:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": "主要成分作用", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR}
        )
        # Round B.2.9 Task H：主卡只呈現「真的有作用資料」的 2-3 項，
        # 尚未收錄的成分不逐項重複相同樣板文字，聚合成一句資料侷限說明，
        # 詳細清單仍可透過「查看全部成分與作用」postback 取得。
        found_summaries, not_found_summaries = _split_effect_summaries_by_status(effect_summaries[:3])
        for summary in found_summaries[:3]:
            body_contents.append(_ingredient_effect_summary_block(summary))
        if not_found_summaries:
            body_contents.append(
                {
                    "type": "text", "scaling": True,
                    "text": _limit_text(_aggregated_not_found_effect_text(not_found_summaries), 100),
                    "wrap": True, "size": "xs", "color": TEXT_SECONDARY_COLOR, "margin": "sm",
                }
            )

    body_contents.extend([
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "建議", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "scaling": True, "text": _limit_text(recommendation, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "資料來源", "size": "xs", "color": TEXT_SECONDARY_COLOR},
                {"type": "text", "scaling": True, "text": "、".join(sources), "wrap": True, "size": "xs", "color": TEXT_SECONDARY_COLOR},
            ],
        },
    ])

    # Task 25：只有真的有 analysis_id（能安全建立延伸查詢）時才顯示按鈕，
    # 沒有的呼叫端（例如既有測試直接呼叫、不帶 analysis_id）維持原本無按鈕
    # 的樣子，不 regression。
    # Final Release Stabilization Section 26：只有少數成分有作用資料時，
    # 按鈕名稱不該叫「查看全部成分與作用」（暗示會看到「全部」都有作用），
    # 改成「查看已知成分作用」，如實反映內容。
    if (
        isinstance(total_ingredient_count, int)
        and total_ingredient_count > 0
        and isinstance(effect_available_count, int)
        and effect_available_count < total_ingredient_count
    ):
        ingredient_effects_button_label = "查看已知成分作用"
    else:
        ingredient_effects_button_label = "查看全部成分與作用"

    footer_buttons = None
    if analysis_id:
        footer_buttons = [
            _postback_button(
                ingredient_effects_button_label,
                f"action=view_ingredient_effects&analysis_id={analysis_id}",
                style="primary",
            ),
            _postback_button(
                "查看完整標示",
                f"action=view_full_label&analysis_id={analysis_id}",
                style="secondary",
            ),
            _postback_button(
                "查看資料來源",
                f"action=view_sources&analysis_id={analysis_id}",
                style="secondary",
            ),
        ]

    return _build_bubble(
        header_title="成分風險摘要",
        header_subtitle=risk_label,
        header_color=accent_color,
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


# ---------------------------------------------------------------------------
# Professor Release Round B.3 Task I／J：Multi-question Compact Answer Card。
#
# 一則訊息一次問多題（或短時間連續傳多則問題）時，不逐題各送一張既有的
# 大型卡片（產品查詢卡／成分風險卡／交互作用卡／功效卡各自的完整版面），
# 改成一張精簡整理卡：每題最多【標題】＋1~2 行答案，最多同時顯示 4 題，
# 超過的部分透過「查看其他回答」postback 分頁；不重複顯示 disclaimer／
# 資料來源／技術資料庫名稱／Analysis ID，全部只在卡片最底部出現一次
# （沿用 _build_bubble() 既有的固定 disclaimer，見該函式）。
# ---------------------------------------------------------------------------


def _multi_question_answer_block(answer: dict) -> dict:
    lines = answer.get("lines") or []
    contents: list[dict] = [
        {
            "type": "text", "scaling": True,
            "text": f"【{_limit_text(answer.get('title') or '', 20)}】",
            "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR,
        }
    ]
    for line in lines[:2]:
        contents.append(
            {
                "type": "text", "scaling": True,
                "text": _limit_text(str(line), 120),
                "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR,
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "xs", "margin": "md", "contents": contents}


def build_multi_question_summary_flex(view: dict) -> dict:
    """Task I：一則訊息主卡「幫您一起整理好了」。

    view 需要：answers（這一頁最多 4 筆，見 resolve_multi_question_answers()
    的輸出結構）、total_count（全部題數）、current_page／total_pages、
    analysis_id。
    """
    answers = view.get("answers") or []
    total_count = view.get("total_count", len(answers))
    current_page = view.get("current_page", 1)
    total_pages = view.get("total_pages", 1)
    analysis_id = view.get("analysis_id")

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#E8F0FE",
            "contents": [
                {"type": "text", "scaling": True, "text": "幫您一起整理好了", "weight": "bold", "size": "lg", "color": "#202124"},
                {"type": "text", "scaling": True, "text": f"共回答 {total_count} 個問題", "size": "sm", "color": "#5F6368"},
            ],
        },
    ]
    for answer in answers:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_multi_question_answer_block(answer))

    # Task J：超過 4 題時，這一頁只顯示這 4 題，底部提示還有幾題已整理——
    # 除了最後一頁，其餘每頁的題數就是呼叫端使用的分頁大小，用它推算目前
    # 為止已顯示的累計題數，不需要 templates.py 額外依賴 main.py 的分頁
    # 常數（避免不必要的模組耦合）。
    if current_page < total_pages and answers:
        shown_so_far = current_page * len(answers)
        remaining = max(total_count - shown_so_far, 0)
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"另外還有 {remaining} 個問題已整理。",
                "wrap": True, "size": "xs", "color": "#5F6368", "margin": "md",
            }
        )

    footer_buttons: list[dict] = []
    if analysis_id:
        has_interaction_found = any(
            a.get("category") == "interaction" and a.get("status") == "found" for a in answers
        )
        if has_interaction_found:
            footer_buttons.append(
                _postback_button("查看交互作用原因", f"action=view_interaction_detail&analysis_id={analysis_id}")
            )
        if current_page < total_pages:
            footer_buttons.append(
                _postback_button(
                    "查看其他回答",
                    f"action=view_more_question_answers&analysis_id={analysis_id}&page={current_page + 1}",
                    style="primary",
                )
            )
        footer_buttons.append(_postback_button("查看完整標示", f"action=view_full_label&analysis_id={analysis_id}"))
        footer_buttons.append(_postback_button("查看資料來源", f"action=view_sources&analysis_id={analysis_id}"))
        # Task I：Footer buttons 最多 3 個，優先順序：交互作用安全提醒／
        # 分頁導覽 > 完整標示 > 資料來源。
        footer_buttons = footer_buttons[:3]

    return _build_bubble(
        header_title="多問題整理",
        header_subtitle=f"第 {current_page}／{total_pages} 頁" if total_pages > 1 else "一次幫您整理好",
        header_color="#1A73E8",
        body_contents=body_contents,
        footer_buttons=footer_buttons or None,
    )


def build_ingredient_effects_detail_flex(view: dict) -> dict:
    """Round B.1 Task 25／Round B.2.1 Task 18：「查看全部成分與作用」
    postback 的詳細清單——顯示 analysis_ingredients（拿去做 interaction／
    effect lookup／風險摘要的主要成分，不是完整標示成分表，那個是「查看
    完整標示」的職責），每項清楚區分「系統收錄作用」（HAS_EFFECT，如有）
    與「本次需要注意」（interaction_warnings，如有），不得把 Effect 當成
    Risk。

    view 需要額外帶 total_count／current_page／total_pages／analysis_id
    才會顯示分頁按鈕；沒有帶（例如既有呼叫端／測試只傳 items）時只顯示
    這一頁內容，不出現分頁按鈕，向後相容。

    Release Acceptance Fix RA-1 Task D／Section 11-12：呼叫端（main.py）
    只會把「有作用證據」的成分放進 items／分頁（每頁最多 4 項），完全沒有
    作用證據的成分改放進 no_effect_ingredients，這裡統一 group 成一句話
    顯示，不逐一產生「目前無作用資料」卡片；items 為空、且 no_effect_
    ingredients 也為空時（理論上不會發生，呼叫端有更早的防線）才顯示
    「本次未取得可辨識的成分資料」。
    """
    product_name = view.get("product_name") or "本次查詢的產品"
    items = view.get("items") or []
    total_count = view.get("total_count", len(items))
    current_page = view.get("current_page", 1)
    total_pages = view.get("total_pages", 1)
    analysis_id = view.get("analysis_id")
    # Release Acceptance Fix RA-1 Task D／Section 11-12：完全沒有作用證據
    # 的成分（呼叫端已經排除在分頁之外，不佔用分頁名額），統一 group 成一句
    # 話顯示，不逐一產生「目前無作用資料」卡片；呼叫端只在其中一頁（通常
    # 是最後一頁）帶這個欄位，避免同一句話在每一頁重複出現。
    no_effect_ingredients = [name for name in (view.get("no_effect_ingredients") or []) if name]

    body_contents: list[dict] = [
        {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "weight": "bold", "size": "lg", "wrap": True, "color": TEXT_PRIMARY_COLOR},
        {"type": "separator", "color": "#E0E0E0"},
    ]
    if not items:
        body_contents.append(
            {"type": "text", "scaling": True, "text": "本次未取得可辨識的成分資料。", "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR}
        )
    # Round B.2.9 Task H：這一頁裡完全沒有作用資料、也沒有實際交互作用
    # 提醒的成分，不逐項重複相同樣板文字，聚合成一句話；有真正提醒內容的
    # 成分仍維持獨立區塊，不因聚合而漏看安全提醒。
    aggregatable_items = [item for item in items if _is_fully_uninformative_not_found_summary(item)]
    individual_items = [item for item in items if item not in aggregatable_items]
    for item in individual_items:
        body_contents.append(_ingredient_effect_summary_block(item))
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
    if aggregatable_items:
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": _limit_text(_aggregated_not_found_effect_text(aggregatable_items), 150),
                "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR,
            }
        )
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
    if items:
        body_contents.pop()  # 移除最後一個多餘的分隔線

    if no_effect_ingredients:
        preview = "、".join(_limit_text(name, 20) for name in no_effect_ingredients[:10])
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"以下成分目前在系統中沒有可驗證的作用資料：{preview}。",
                "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR, "margin": "md",
            }
        )

    body_contents.append(
        {"type": "text", "scaling": True, "text": _EFFECT_SCOPE_NOTE, "wrap": True, "size": "xs", "color": "#8A5A00", "margin": "md"}
    )
    # Final Release Stabilization Section 27：Effect Safety——Ingredient
    # HAS_EFFECT 是成分層級的知識庫整理，不是「這個產品」的核准功效，兩者
    # 必須明確分開講，不能讓使用者以為查到成分作用等於這個產品真的有這個
    # 保健功效。
    body_contents.append(
        {
            "type": "text", "scaling": True,
            "text": "以下為成分層級資料，不代表此產品具有相同保健功效。",
            "wrap": True, "size": "xs", "color": "#8A5A00",
        }
    )

    footer_buttons = None
    if analysis_id and total_pages > 1:
        footer_buttons = []
        if current_page > 1:
            footer_buttons.append(
                _postback_button(
                    "上一頁",
                    f"action=view_ingredient_effects&analysis_id={analysis_id}&page={current_page - 1}",
                    style="secondary",
                )
            )
        if current_page < total_pages:
            footer_buttons.append(
                _postback_button(
                    "下一頁",
                    f"action=view_ingredient_effects&analysis_id={analysis_id}&page={current_page + 1}",
                    style="primary",
                )
            )

    return _build_bubble(
        header_title="全部成分與作用",
        header_subtitle=f"共 {total_count} 項主要成分（第 {current_page}／{total_pages} 頁）"
        if total_pages > 1
        else f"共 {total_count} 項主要成分",
        header_color=CARD_ACCENT_COLORS["general"],
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def build_full_label_flex(view: dict) -> dict:
    """「查看完整標示」卡（Task 8）：使用者明確點擊才顯示，不受 Primary Card
    的精簡字數預算限制，可以完整列出辨識到的成分／用法／警語／過敏原／
    內容量，這裡是使用者自己要求的「完整資訊」，不是主卡預設呈現。

    Final Real-LINE Acceptance Defect 3：evidence_source_type 不是
    "physical_package"（零售頁面截圖／廣告截圖）時，標題不得繼續講「完整
    標示資訊」——那個字面代表這是完整、可信的官方包裝標示內容，改用中性
    的辨識內容標題，未提供時（既有呼叫端／既有測試）安全 fallback 為原本
    的「完整標示資訊」，不影響既有卡片。
    """
    product_name = view.get("product_name") or "本次查詢的產品"
    evidence_source_type = view.get("evidence_source_type")
    is_physical_package = evidence_source_type in (None, "physical_package")
    header_title = "完整標示資訊" if is_physical_package else "辨識內容"
    header_subtitle = "本次辨識到的完整內容" if is_physical_package else "本次辨識到的內容（非官方包裝標示）"
    ingredients_section_title = "完整辨識成分" if is_physical_package else "辨識到的成分"
    ingredients = view.get("ingredients") or ["本次未取得可辨識的成分資料。"]
    usage = view.get("usage")
    warnings = view.get("warnings") or []
    allergen_info = view.get("allergen_info") or []
    net_content = view.get("net_content")

    body_contents: list[dict] = [
        {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "weight": "bold", "size": "lg", "wrap": True, "color": TEXT_PRIMARY_COLOR},
        {"type": "separator", "color": "#E0E0E0"},
        _section(ingredients_section_title, ingredients, TEXT_SECONDARY_COLOR, item_size="md"),
    ]
    if usage:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "用法用量", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                    {"type": "text", "scaling": True, "text": _limit_text(usage, 300), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
                ],
            }
        )
    if warnings:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("警語", warnings, "#D93025", item_size="md"))
    if allergen_info:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("過敏原資訊", allergen_info, "#F29900", item_size="md"))
    if net_content:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"內容量：{_limit_text(net_content, 60)}", "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR}
        )

    return _build_bubble(
        header_title=header_title,
        header_subtitle=header_subtitle,
        header_color="#5F6368",
        body_contents=body_contents,
    )


# Professor Release A3 Task 7：網頁內容查證主卡「查看產品資料」——與
# build_full_label_flex()（Image 主卡「查看完整標示」）刻意分開，措辭與
# 官方查證狀態說明不同，且本輪不得修改 Image flow。
_URL_PRODUCT_DATA_UNOFFICIAL_NOTE = "以上為網頁內容辨識結果，不代表官方產品登記資料。"
_URL_PRODUCT_DATA_NOT_FOUND_NOTE = "目前未取得相符的官方產品紀錄。"


def build_url_product_data_flex(view: dict) -> dict:
    """網頁內容查證主卡「查看產品資料」postback（Task 7）：顯示網頁辨識到的
    產品／品牌／主要成分（最多 7 項）／使用方式／內容量，並清楚標示這是
    網頁內容辨識結果、不是官方產品登記資料——不得把品牌官網內容顯示成
    TFDA 這類官方查證結果。
    """
    product_name = view.get("product_name") or "本次未能辨識出明確的產品名稱"
    brand_name = view.get("brand_name") or "本次未能辨識出明確的品牌名稱"
    ingredients = view.get("ingredients") or ["本次未取得可辨識的成分資料。"]
    usage = view.get("usage")
    net_content = view.get("net_content")
    official_record_found = bool(view.get("official_record_found"))

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "產品", "size": "xs", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": TEXT_PRIMARY_COLOR, "wrap": True},
            ],
        },
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "品牌", "size": "xs", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": _limit_text(brand_name, 60), "size": "md", "color": TEXT_PRIMARY_COLOR, "wrap": True},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("主要成分", ingredients, TEXT_SECONDARY_COLOR, item_size="md"),
    ]
    if usage:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "使用方式", "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                    {"type": "text", "scaling": True, "text": _limit_text(usage, 300), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
                ],
            }
        )
    if net_content:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"內容量：{_limit_text(net_content, 60)}", "wrap": True, "size": "sm", "color": TEXT_SECONDARY_COLOR}
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {"type": "text", "scaling": True, "text": _URL_PRODUCT_DATA_UNOFFICIAL_NOTE, "wrap": True, "size": "xs", "color": "#8A5A00"}
    )
    if not official_record_found:
        body_contents.append(
            {"type": "text", "scaling": True, "text": _URL_PRODUCT_DATA_NOT_FOUND_NOTE, "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    return _build_bubble(
        header_title="產品資料",
        header_subtitle="網頁內容辨識結果",
        header_color="#5F6368",
        body_contents=body_contents,
    )


def build_insufficient_info_flex(view: dict) -> dict:
    """資料不足卡（Insufficient Information Flex）：只在「完成這次主要分析
    真正必要的資料缺少」時使用（例如延伸成分風險查詢時，前一次分析沒有
    完整成分資料）。不得顯示 low／medium／high 或任何推測性風險結論。
    """
    headline = view.get("headline") or "目前無法完成這項分析"
    missing_reason = view.get("missing_reason") or "目前提供的資訊還不足以完成這項分析。"
    how_to_fix = view.get("how_to_fix") or "請提供更完整的資訊或更清楚的照片，我再為您查詢一次。"
    accent_color = CARD_ACCENT_COLORS["insufficient"]
    # Release Acceptance Fix RA-1 Section 8：header 預設仍是「資料不足，
    # 需要您補充」（既有呼叫端相容），但像「查看成分風險」這種使用者本來
    # 就是因為不知道成分才查詢的情境，措辭不該像在要求使用者自己知道
    # 答案，呼叫端可以自訂 header_title／header_subtitle。
    header_title = view.get("header_title") or "資料不足，需要您補充"
    header_subtitle = view.get("header_subtitle") or "這項分析目前還無法完成"
    missing_label = view.get("missing_label") or "缺少什麼"
    how_to_fix_label = view.get("how_to_fix_label") or "如何補充"

    body_contents = [
        {"type": "text", "scaling": True, "text": _limit_text(headline, 60), "weight": "bold", "size": "lg", "wrap": True, "color": TEXT_PRIMARY_COLOR},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": missing_label, "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "scaling": True, "text": _limit_text(missing_reason, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": how_to_fix_label, "weight": "bold", "size": "sm", "color": TEXT_PRIMARY_COLOR},
                {"type": "text", "scaling": True, "text": _limit_text(how_to_fix, 200), "wrap": True, "size": "md", "color": TEXT_SECONDARY_COLOR},
            ],
        },
    ]

    return _build_bubble(
        header_title=header_title,
        header_subtitle=header_subtitle,
        header_color=accent_color,
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# RA-3 Section 4：safety_query 專屬 Primary 卡——「這個安全嗎？」不得再用
# build_risk_report_flex()（完整風險報告：法規段落／來源段落／成分列表／
# 宣稱列表／AI摘要／本次重點／建議事項，答非所問的根因）當 Primary。
#
# 版面固定：1 句結論 → 最多 3 個理由 → 1 個下一步 → 最多 2 個按鈕，
# 不重複顯示同一個資訊兩次（结論已經回答「能不能」，不需要再重複一次
# AI 摘要／本次重點）。
# ---------------------------------------------------------------------------

SAFETY_QUERY_NEXT_STEP_TEXT = "如有疑慮，請洽詢醫師或藥師，勿僅依本結果自行判斷。"


def build_safety_query_flex(report: dict) -> dict:
    if report.get("input_type") == "link":
        # 既有的網頁內容查證卡（_build_url_claim_flex()）本來就是
        # build_risk_report_flex() 內部對 input_type=="link" 的既有分流
        # ——這裡沿用同一個分流，不影響既有的 URL Analysis Context 呈現。
        return _build_url_claim_flex(report)
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前資訊不足，無法判定是否適合食用。"
    risk_level = report.get("risk_level")
    accent_color = {"high": "#D93025", "medium": "#F29900"}.get(risk_level, "#5F6368")
    background_color = {"high": "#FCE8E6", "medium": "#FEF7E0"}.get(risk_level, "#F1F3F4")

    body_contents: list[dict] = [
        {
            "type": "box", "layout": "vertical", "paddingAll": "16px",
            "cornerRadius": "10px", "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold", "size": "lg", "wrap": True, "color": accent_color,
                },
            ],
        },
    ]

    reasons = (report.get("safety_reasons") or [])[:3]
    if reasons:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("原因", reasons, accent_color))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box", "layout": "vertical", "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "下一步", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "scaling": True, "text": SAFETY_QUERY_NEXT_STEP_TEXT, "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    footer_buttons = []
    analysis_id = report.get("analysis_id")
    if analysis_id:
        ingredient_evidence_status = report.get("ingredient_evidence_status")
        if ingredient_evidence_status != "unavailable":
            label = "查看成分重點" if ingredient_evidence_status == "official_partial_mention" else "查看成分風險"
            footer_buttons.append(
                _postback_button(label, f"action=analyze_ingredient_risk&analysis_id={analysis_id}", style="primary")
            )
        footer_buttons.append(
            _postback_button(
                "查看資料來源", f"action=view_sources&analysis_id={analysis_id}",
                style="secondary" if footer_buttons else "primary",
            )
        )
    footer_buttons = footer_buttons[:2]

    return _build_bubble(
        header_title="保健食品風險分析", header_subtitle="安全性判斷",
        header_color=accent_color, body_contents=body_contents, footer_buttons=footer_buttons,
    )


# ---------------------------------------------------------------------------
# RA-3 Section 5：claim_analysis_query 專屬 Primary 卡——「這個真的有效
# 嗎？」不得再用 build_risk_report_flex() 當 Primary。第一行直接回答，
# 最多顯示 3 個主要宣稱各自的判斷結果，更多才顯示「查看其他宣稱」提示
# （本輪不新增分頁機制，只誠實告知還有幾則）。
# ---------------------------------------------------------------------------


def build_claim_analysis_flex(report: dict) -> dict:
    if report.get("input_type") == "link":
        return _build_url_claim_flex(report)
    conclusion_text = report.get("conclusion_text") or "目前不能只靠這些宣稱內容確認效果是否屬實。"
    claim_views = report.get("claim_views") or []
    overflow_count = report.get("claim_overflow_count") or 0

    body_contents: list[dict] = [
        {
            "type": "box", "layout": "vertical", "paddingAll": "16px",
            "cornerRadius": "10px", "backgroundColor": "#E8F0FE",
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"⚪ {conclusion_text}",
                    "weight": "bold", "size": "lg", "wrap": True, "color": "#1A73E8",
                },
            ],
        },
    ]

    for view in claim_views:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box", "layout": "vertical", "spacing": "xs",
                "contents": [
                    {
                        "type": "text", "scaling": True,
                        "text": f"宣稱：{_limit_text(view.get('claim_text') or '', 60)}",
                        "weight": "bold", "size": "sm", "wrap": True, "color": "#202124",
                    },
                    {
                        "type": "text", "scaling": True,
                        "text": f"目前判斷：{view.get('verdict') or CLAIM_VERDICT_UNDETERMINED_FALLBACK}",
                        "wrap": True, "size": "sm", "color": "#5F6368",
                    },
                ],
            }
        )

    if overflow_count > 0:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"另外還有 {overflow_count} 則宣稱未在此列出，實際內容請以包裝／廣告原文為準。",
                "wrap": True, "size": "xs", "color": "#5F6368",
            }
        )

    return _build_bubble(
        header_title="宣稱內容查證", header_subtitle="效果是否屬實",
        header_color="#1A73E8", body_contents=body_contents,
    )


CLAIM_VERDICT_UNDETERMINED_FALLBACK = "無法判定"


# ---------------------------------------------------------------------------
# Final Real-LINE Acceptance Defect C：general 意圖專屬 Primary 卡——
# REPORT_BUILDERS 裡最後一個還指向 build_risk_report_flex()（完整風險
# 報告：法規段落／來源段落／成分列表／宣稱列表／AI 摘要／本次重點全部
# 塞在同一張卡）的意圖。版面與 build_safety_query_flex() 一致：1 句結論
# → 最多 3 個理由 → 1 個下一步，不重複顯示同一個資訊兩次。
# ---------------------------------------------------------------------------

GENERAL_QUERY_NEXT_STEP_TEXT = "如需要更明確的查證，可以提供產品名稱、包裝照片或許可證字號，我再進一步協助確認。"


def build_general_query_flex(report: dict) -> dict:
    if report.get("input_type") == "link":
        # 既有的網頁內容查證卡（_build_url_claim_flex()）本來就是
        # build_risk_report_flex() 內部對 input_type=="link" 的既有分流，
        # 這裡沿用同一個分流，不影響既有的 URL Analysis Context 呈現。
        return _build_url_claim_flex(report)

    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前資訊不足，無法給出明確結論。"
    risk_level = report.get("risk_level")
    accent_color = {"high": "#D93025", "medium": "#F29900"}.get(risk_level, "#5F6368")
    background_color = {"high": "#FCE8E6", "medium": "#FEF7E0"}.get(risk_level, "#F1F3F4")

    body_contents: list[dict] = [
        {
            "type": "box", "layout": "vertical", "paddingAll": "16px",
            "cornerRadius": "10px", "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold", "size": "lg", "wrap": True, "color": accent_color,
                },
            ],
        },
    ]

    reasons = (report.get("general_reasons") or [])[:3]
    if reasons:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("原因", reasons, accent_color))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box", "layout": "vertical", "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "下一步", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "scaling": True, "text": GENERAL_QUERY_NEXT_STEP_TEXT, "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    return _build_bubble(
        header_title="保健食品初步查詢", header_subtitle="AI 概要判斷",
        header_color=accent_color, body_contents=body_contents,
    )


def build_risk_report_flex(report: dict) -> dict:
    """組出保健食品風險分析報告的 Flex Message。

    版面以長輩閱讀習慣為優先，由上而下依序是：
    1. 親切開場
    2. 一句話結論（emoji 表示風險燈號）
    3. 分析重點摘要（3~5 點，AI 整理出的重點，不是下方內容的截斷版）
    4. 詳細產品資訊：品名／品牌／主要成分／功效／適用族群／注意事項／法規提醒／資料來源
    5. 更多分析細節（其他宣稱、宣稱分析、產品宣稱佐證、交互作用等，供想深入了解的使用者參考）

    畫面上所有文字一律使用繁體中文，資料不足時要有明確的中文提示，不可只顯示 Unknown。

    P0 修正：primary intent 是「這是不是詐騙／這廣告可信嗎」時（report["is_scam_signal"]
    為 True，見 report_agent.py 的 _is_scam_signal()），改組成詐騙／可疑廣告警示卡，
    不使用一般的保健食品風險分析卡版面（避免使用者把「查證疑慮」誤讀成一般產品分析）。
    """
    if report.get("is_scam_signal"):
        return _build_scam_warning_flex(report)

    # Professor Release A2 Task 9／10：URL（網頁／連結）輸入的預設使用者
    # 需求不是「這個產品安不安全」，而是「這個頁面是否有需要特別查證的地方，
    # 下一步該做什麼」，用完全不同、更精簡的主卡（不與文字／圖片／語音共用
    # 這張大卡，避免真實 LINE 卡片過長；也避免文字／圖片／語音既有版面與
    # 既有測試受影響）。
    if report.get("input_type") == "link":
        return _build_url_claim_flex(report)

    risk_level = report.get("risk_level", "unknown")
    style = _risk_style(risk_level)
    input_label = _input_type_label(report.get("input_type", "unknown"))

    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次資訊不足，暫時無法判斷是否適合食用。"
    key_points = _limited_items(report.get("key_points", []), 5, "本次分析未能整理出明確的重點。")

    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    brand_name = report.get("brand_name") or "本次未能辨識出明確的品牌名稱"
    net_content = report.get("net_content") or "本次未能辨識出明確的內容量／淨重"
    usage = report.get("usage") or "本次未能辨識出明確的使用方式說明"
    missing_fields_note = report.get("missing_fields_note")

    active_ingredients = _limited_items(report.get("active_ingredients", []), 6, "本次未能辨識出明確的主要成分。")
    claimed_effects = _limited_items(report.get("claimed_effects", []), 5, "本次未能辨識出明確的功效宣稱。")
    target_groups = _limited_items(report.get("target_groups", []), 4, "本次未標示明確的適用族群。")
    precautions = _limited_items(report.get("precautions", []), 4, "本次未標示明確的注意事項，如有特殊體質請自行留意。")
    regulation_notice = report.get("regulation_notice") or "本結果僅為 AI 初步篩檢，不代表官方法規判定，如有疑慮請洽衛生福利部食品藥物管理署查證。"
    source_note = report.get("source_note") or "本報告為 AI 輔助判讀之初步結果，非官方資料庫查證結果。"

    main_claims = _limited_items(report.get("main_claims", []), 3, "本次輸入內容中未擷取到明確的健康或功效宣稱文字。")
    other_claims = _limited_items(report.get("other_claims", []), 5, "除主要宣稱外，未偵測到其他宣稱內容。")
    endorsement_claims = _limited_items(
        report.get("endorsement_claims", []), 5, "本次輸入內容中未偵測到產品認證、機構背書或研究佐證等相關文字。"
    )
    risk_signals = _limited_items(report.get("risk_signals", []), 4, "本次擷取到的內容中，未偵測到明顯的宣稱風險特徵。")
    claim_analysis_lines = report.get("claim_analysis") or ["由於未擷取到明確的宣稱文字，本次無法針對宣稱內容進行分析。"]
    risk_reason = report.get("risk_reason") or "目前擷取到的資訊不足以判定明確的風險成因。"
    suggestion = report.get("suggestion") or "本分析結果僅供參考，不能作為醫療建議，重要決策請諮詢專業人士。"

    interaction_warnings = report.get("interaction_warnings", []) or []
    knowledge_disclaimer = report.get("knowledge_disclaimer") or ""

    # 1+2+3：親切開場、一句話結論、重點摘要——一開始就讓長輩掌握「能不能吃」，不用先看產品資訊。
    body_contents = _build_summary_intro(
        report, style["color"], style["background"], extra_line=f"輸入方式：{input_label}"
    )

    if missing_fields_note:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#FFF4E5",
                "contents": [
                    {"type": "text", "scaling": True, "text": _limit_text(missing_fields_note, 200), "wrap": True, "size": "md", "color": "#8A5A00", "weight": "bold"},
                ],
            }
        )

    # 詳細產品資訊——依序：品牌／品名／成分／功效／適用族群／注意事項／法規提醒／資料來源。
    # 若本次沒有找到明確商品（product_identified=False），不可以硬塞一堆
    # 「本次未能辨識出...」的品牌/品名/成分欄位，改顯示單一明確提示，
    # 直接說明接下來是針對宣稱內容分析，不是在講某個具體產品。
    product_identified = report.get("product_identified", True)
    # 這張卡服務 general／claim_analysis_query（含純成分／搭配類問題），不是
    # 產品查證意圖，預設文案不得要求補充品牌／產品名稱或照片（見 Task E）。
    no_product_message = report.get("no_product_message") or "本次未提供特定產品資料，因此僅針對您詢問的成分或搭配資訊進行分析。"
    database_incomplete_note = report.get("database_incomplete_note")

    body_contents.append({"type": "text", "scaling": True, "text": "📦 詳細產品資訊", "weight": "bold", "size": "md", "color": "#202124"})

    if product_identified:
        if database_incomplete_note:
            body_contents.append(
                {
                    "type": "box",
                    "layout": "vertical",
                    "paddingAll": "12px",
                    "cornerRadius": "8px",
                    "backgroundColor": "#FFF4E5",
                    "contents": [
                        {"type": "text", "scaling": True, "text": _limit_text(database_incomplete_note, 100), "wrap": True, "size": "md", "weight": "bold", "color": "#8A5A00"},
                    ],
                }
            )
        body_contents.extend(
            [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "md",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "xs",
                            "contents": [
                                {"type": "text", "scaling": True, "text": "品牌", "size": "xs", "color": "#5F6368"},
                                {"type": "text", "scaling": True, "text": _limit_text(brand_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
                            ],
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "xs",
                            "contents": [
                                {"type": "text", "scaling": True, "text": "品名", "size": "xs", "color": "#5F6368"},
                                {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "size": "xl", "weight": "bold", "color": "#202124", "wrap": True},
                            ],
                        },
                    ],
                },
                _section("成分", active_ingredients, "#188038", item_size="lg"),
                _section("功效", claimed_effects, "#F29900", item_size="lg"),
                _section("適用族群", target_groups, "#1A73E8", item_size="lg"),
                _section("注意事項", precautions, "#D93025", item_size="lg"),
            ]
        )
    else:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "contents": [
                    {"type": "text", "scaling": True, "text": _limit_text(no_product_message, 100), "wrap": True, "size": "lg", "weight": "bold", "color": "#3C4043"},
                ],
            }
        )

    body_contents.extend(
        [
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "scaling": True, "text": "法規提醒", "weight": "bold", "size": "md", "color": "#D93025"},
                    {"type": "text", "scaling": True, "text": _limit_text(regulation_notice, 260), "wrap": True, "size": "lg", "color": "#3C4043"},
                ],
            },
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "資料來源", "weight": "bold", "size": "md", "color": "#202124"},
                    {"type": "text", "scaling": True, "text": _limit_text(source_note, 420), "wrap": True, "size": "md", "color": "#5F6368"},
                ],
            },
        ]
    )

    # 更多分析細節——給想深入了解的使用者，放在核心資訊之後。
    body_contents.extend([_thick_divider(), {"type": "text", "scaling": True, "text": "🔎 更多分析細節", "weight": "bold", "size": "md", "color": "#202124"}])

    # 內容量／使用方式一樣是產品專屬欄位，沒找到商品就不要顯示，避免又是一堆「本次未能辨識出」。
    if product_identified:
        body_contents.extend(
            [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "scaling": True, "text": "內容量／淨重", "size": "xs", "color": "#5F6368"},
                        {"type": "text", "scaling": True, "text": _limit_text(net_content, 60), "size": "md", "color": "#202124", "wrap": True},
                    ],
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {"type": "text", "scaling": True, "text": "使用方式", "size": "xs", "color": "#5F6368"},
                        {"type": "text", "scaling": True, "text": _limit_text(usage, 120), "size": "md", "color": "#202124", "wrap": True},
                    ],
                },
            ]
        )

    body_contents.extend(
        [
            _section("主要宣稱", main_claims, style["color"], item_size="md", title_size="sm"),
            _section("其他宣稱", other_claims, "#5F6368", item_size="md", title_size="sm"),
            _section("產品宣稱／佐證資料", endorsement_claims, "#1A73E8", item_size="md", title_size="sm"),
            _section("可能風險", risk_signals, style["color"], item_size="md", title_size="sm"),
        ]
    )

    # P0 修正（Task D）：is_interaction_driven 為 True 時（這次的風險是交互作用
    # 資料驅動，使用者根本沒有提供廣告或功效宣稱），不得顯示「宣稱分析」這個
    # 區塊——即使 claim_analysis_lines 只是 fallback 的「未擷取到明確宣稱」
    # 文字，區塊標題本身仍會讓人誤以為系統在分析某種宣稱內容。
    if not report.get("is_interaction_driven"):
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "md",
                "contents": [
                    {"type": "text", "scaling": True, "text": "宣稱分析", "weight": "bold", "size": "sm", "color": "#202124"},
                    *[
                        {"type": "text", "scaling": True, "text": line, "wrap": True, "size": "md", "color": "#3C4043"}
                        for line in claim_analysis_lines
                    ],
                ],
            }
        )

    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "判定原因", "weight": "bold", "size": "sm", "color": "#202124"},
                {"type": "text", "scaling": True, "text": _limit_text(risk_reason, 260), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    interaction_context_box = _build_interaction_context_box(report)
    if interaction_context_box:
        body_contents.append(interaction_context_box)
    elif interaction_warnings:
        body_contents.append(_build_interaction_section(interaction_warnings))
    elif knowledge_disclaimer:
        body_contents.append(
            {"type": "text", "scaling": True, "text": _limit_text(knowledge_disclaimer, 200), "wrap": True, "size": "md", "color": "#5F6368"}
        )

    profile_alert_box = _build_profile_alert_box(report)
    if profile_alert_box:
        body_contents.append(profile_alert_box)

    body_contents.extend(
        [
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": [
                    {"type": "text", "scaling": True, "text": "建議事項", "weight": "bold", "size": "sm", "color": "#202124"},
                    {"type": "text", "scaling": True, "text": _limit_text(suggestion, 260), "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            },
        ]
    )

    flex_content = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "sm",
            "backgroundColor": style["color"],
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": "保健食品風險分析報告",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#FFFFFF",
                    "wrap": True,
                },
                {
                    "type": "text", "scaling": True,
                    "text": "AI 智慧風險分析結果",
                    "size": "sm",
                    "color": "#FFFFFF",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "spacing": "lg",
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "backgroundColor": "#F8F9FA",
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": "僅供參考，非醫療建議，重要決策請諮詢專業人士。",
                    "wrap": True,
                    "size": "sm",
                    "color": "#5F6368",
                }
            ],
        },
    }

    banner = "=" * 26
    print(
        f"\n{banner}\n【Flex Card】\n{banner}\n"
        f"最後輸出的內容摘要：\n"
        f"結論={conclusion_emoji} {conclusion_text}\n"
        f"本次重點={key_points}\n"
        f"產品名稱={product_name!r}, 品牌={brand_name!r}\n"
        f"主要成分數={len(active_ingredients)}, 功效數={len(claimed_effects)}, "
        f"適用族群數={len(target_groups)}, 注意事項數={len(precautions)}, "
        f"交互作用警示數={len(interaction_warnings)}\n"
    )

    return flex_content


# ---------------------------------------------------------------------------
# A2 Task 9／10：URL（網頁／連結）內容查證主卡
# ---------------------------------------------------------------------------

def _build_url_claim_flex(report: dict) -> dict:
    """True Compact 網頁內容查證主卡（對應「網頁內容查證」Primary Card
    mockup）。只保留「一句話結論」「辨識到的品牌／產品」「最需要留意的
    宣稱（最多3項）」「一句建議」＋按鈕，不呼叫 _build_summary_intro()、
    不顯示完整宣稱清單／完整文獻列表／完整使用族群／完整成分／長篇法規
    提醒——這些延伸資訊改用「查看詳細分析」／「查看產品資料」postback。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "這個頁面目前沒有足夠內容可供查證。"
    product_identified = report.get("product_identified", False)
    product_name = report.get("product_name") or ""
    brand_name = report.get("brand_name") or ""
    main_claims = [c for c in (report.get("main_claims") or []) if c][:3]
    risk_level = report.get("risk_level", "unknown")
    accent_color = {"high": "#D93025", "medium": "#F29900", "low": "#F9AB00"}.get(risk_level, "#5F6368")
    background_color = {"high": "#FCE8E6", "medium": "#FFF4E5", "low": "#FFF8E1"}.get(risk_level, "#F1F3F4")

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    if product_identified and (product_name or brand_name):
        identity_text = "｜".join(_limit_text(name, 40) for name in (brand_name, product_name) if name)
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"辨識到：{identity_text}", "wrap": True, "size": "md", "weight": "bold", "color": "#202124"}
        )

    if main_claims:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("最需要留意", [_limit_text(c, 40) for c in main_claims], accent_color))

    recommendation = (
        "不要只依廣告頁內容決定購買或使用，可再確認產品登記與宣稱來源。"
        if main_claims
        else "如需確認正確性，建議至品牌官方網站或衛生福利部食品藥物管理署（TFDA）查詢。"
    )
    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "scaling": True, "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    return _build_bubble(
        header_title="網頁內容查證",
        header_subtitle="AI 網頁內容查證摘要",
        header_color=accent_color,
        body_contents=body_contents,
        footer_buttons=_url_claim_buttons(report.get("analysis_id")),
    )


def _url_claim_buttons(analysis_id: str | None) -> list[dict] | None:
    """網頁內容查證主卡專用的三顆延伸查詢按鈕：「查看產品資料」／「查看成分
    風險」／「查看詳細分析」，沿用同一套 analysis_id／owner／TTL 驗證機制，
    不建立新的暫存資料結構。

    Professor Release A3 Task 7：「查看產品資料」改用專屬的
    view_product_data（build_url_product_data_flex()），不再重用
    view_full_label——後者是 Image 主卡「查看完整標示」專用（本輪不得修改
    Image flow），且不會顯示品牌／官方查證狀態說明，直接沿用會導致 URL
    情境顯示錯誤（真實案例：明明語意萃取已取得成分，卻顯示「本次未能
    辨識出明確的主要成分」）。

    Professor Release A3.1 Task 11：改成「查看產品資料／查看成分風險／查看
    詳細分析」三顆（拿掉「查看資料來源」，URL 情境的 source_summary 本來就
    只是一句通用文字，價值不如「查看成分風險」——成分風險 postback
    （analyze_ingredient_risk）沿用同一套 Analysis Context 既有機制，讀的是
    _create_url_claim_analysis_context() 已經存的 ingredient_evidence
    （Task 9：與 target-product ingredients 同一份已過濾的成分，不會把
    carousel 廣告區其他產品的成分一併分析進去）。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看產品資料",
            f"action=view_product_data&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看成分風險",
            f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
            style="secondary",
        ),
        _postback_button(
            "查看詳細分析",
            f"action=view_detailed_analysis&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


def build_url_detailed_analysis_flex(view: dict) -> dict:
    """Task 12／A3.2 Task 9：「查看詳細分析」postback 顯示的完整（但仍有
    上限）內容，使用者明確點擊才會看到，不受主卡字數預算限制。

    分兩區，不得混在一起顯示：
    A.「目前產品宣稱」：target_scoped_claims（這次查詢產品自己的宣稱）。
    B.「頁面其他宣傳元素」（可選，最多 3 項）：page_context_claims，同一
       網頁其他區域的宣傳內容，附上明確聲明「未確認是針對目前產品」。
    """
    claims = view.get("claims") or ["本次輸入內容中未擷取到明確的健康或功效宣稱文字。"]
    evidence = view.get("evidence") or []
    other_risks = view.get("other_risks") or []
    overflow_count = view.get("overflow_count") or 0
    page_context_items = view.get("page_context_items") or []
    page_context_disclaimer = view.get("page_context_disclaimer")

    body_contents: list[dict] = [
        {"type": "text", "scaling": True, "text": "目前產品宣稱", "weight": "bold", "size": "sm", "color": "#202124"},
        _section("宣稱內容", claims, "#F29900", item_size="md"),
    ]
    if evidence:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("認證／背書／佐證資料", evidence, "#1A73E8", item_size="md"))
    if other_risks:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("其他可能風險", other_risks, "#D93025", item_size="md"))
    if overflow_count:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"另有 {overflow_count} 項內容已分析，此處僅列出較重要項目。", "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    regulation_notice = view.get("regulation_notice")
    if regulation_notice:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append({"type": "text", "scaling": True, "text": _limit_text(regulation_notice, 260), "wrap": True, "size": "xs", "color": "#5F6368"})

    if page_context_items:
        body_contents.append(_thick_divider())
        body_contents.append({"type": "text", "scaling": True, "text": "頁面其他宣傳元素", "weight": "bold", "size": "sm", "color": "#5F6368"})
        if page_context_disclaimer:
            body_contents.append(
                {"type": "text", "scaling": True, "text": page_context_disclaimer, "wrap": True, "size": "xs", "color": "#8A5A00"}
            )
        body_contents.append(_section("其他區域內容", page_context_items, "#5F6368", item_size="sm"))

    return _build_bubble(
        header_title="網頁內容詳細分析",
        header_subtitle="完整分析內容",
        header_color="#F29900",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# A. 產品查詢卡
# ---------------------------------------------------------------------------

def build_product_query_flex(report: dict) -> dict:
    """A2 Task 7：True Compact 產品辨識主卡（對應「產品辨識」Primary Card
    mockup）。只保留「一句話結論」「本次辨識（品牌＋主要成分，最多3個，
    重要警語最多1個）」「一句建議」＋按鈕，不再呼叫 _build_summary_intro()
    （會多出 AI 分析摘要／本次重點／呷安心建議，是真實 LINE 卡片過長的根因
    之一）；相關產品／相關品牌／完整資料來源這類延伸資訊改成透過「查看完整
    標示」／「查看資料來源」postback 顯示，不放在主卡。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    product_identified = report.get("product_identified", True)
    no_product_message = report.get("no_product_message") or "資訊不足，請補充完整的品牌與產品名稱，或提供更清楚的照片。"
    accent_color = "#1A73E8" if product_identified else "#5F6368"
    background_color = "#E8F0FE" if product_identified else "#F1F3F4"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    # RA-2 Section 7：過期警告優先權高於成分作用顯示——放在主卡最上方
    # （conclusion 之前），只有 is_expired=True 才顯示（見
    # multimodal_merge._extract_expiry_date_evidence()：未來日期／只有
    # 製造日期時 is_expired 一律是 False，這裡不會誤觸發)。
    expiry_evidence = report.get("expiry_evidence")
    if isinstance(expiry_evidence, dict) and expiry_evidence.get("is_expired"):
        expiry_display = expiry_evidence.get("expiry_date_normalized") or expiry_evidence.get("expiry_date_raw")
        body_contents.insert(
            0,
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "10px",
                "backgroundColor": "#FCE8E6",
                "contents": [
                    {
                        "type": "text", "scaling": True,
                        "text": f"⚠️ 包裝標示的有效期限為 {expiry_display}，已經過期，請勿再食用，如有不適請洽詢醫師或藥師。",
                        "weight": "bold", "size": "sm", "wrap": True, "color": "#C5221F",
                    },
                ],
            },
        )

    if not product_identified:
        body_contents.append(
            {"type": "text", "scaling": True, "text": _limit_text(no_product_message, 100), "wrap": True, "size": "md", "color": "#3C4043"}
        )
    else:
        # Round B.2.3 Task 17：真實 LINE 發現主卡只顯示品牌＋主要成分，
        # 完全省略了產品名稱本身（例如「85%高濃度頂級魚油」）——產品名稱
        # 比品牌更重要，只要語意萃取／官方查詢有給出明確的 product_name
        # （非 generate_product_query_report() 的「本次未能辨識出明確的
        # 產品名稱」預設字串），就一定要顯示，排在品牌前面。
        recognition_items: list[str] = []
        report_product_name = report.get("product_name")
        if report_product_name and report_product_name != "本次未能辨識出明確的產品名稱":
            recognition_items.append(f"產品：{_limit_text(report_product_name, 60)}")
        recognition_items.append(f"品牌：{_limit_text(report.get('brand_name') or '本次未能辨識出明確的品牌名稱', 40)}")
        top_ingredients = report.get("top_ingredients") or []
        if top_ingredients:
            recognition_items.append(
                "主要成分：" + "、".join(_limit_text(name, 20) for name in top_ingredients[:3])
            )
        top_warning = (report.get("top_warnings") or [None])[0]
        if top_warning:
            recognition_items.append(f"注意：{_limit_text(top_warning, 60)}")

        # Release Candidate R1 Section 13：官方查到（record_type 有值）時
        # 附上許可／登記字號與申請商，供使用者核對，不佔用主卡篇幅顯示
        # 完整官方資料（那是「查看資料來源」按鈕的內容）。
        record_type = report.get("record_type")
        if record_type:
            license_no = report.get("license_no")
            if license_no:
                license_label = "許可證字號" if record_type == "health_food_permit" else "登記字號"
                recognition_items.append(f"{license_label}：{_limit_text(str(license_no), 40)}")
            applicant = report.get("applicant")
            if applicant:
                recognition_items.append(f"申請商：{_limit_text(applicant, 40)}")

        # Round B.2.8 Task C／Section 6-7：海外／其他法規類別觀察——只有
        # verification_status 決定用詞，觀察到的（package_observation）
        # 只能說「包裝辨識到」，不得宣稱官方認證；真的有可信 source_url
        # （source_verified）才能說「海外資料分類」，且一定要同時註明
        #「不等於台灣健康食品許可」，不讓使用者誤以為兩者可以互相取代。
        foreign_evidence = report.get("foreign_product_evidence")
        if isinstance(foreign_evidence, dict) and foreign_evidence.get("classification"):
            classification = foreign_evidence["classification"]
            if foreign_evidence.get("verification_status") == "source_verified" and foreign_evidence.get("source_url"):
                recognition_items.append(f"海外資料分類：{_limit_text(classification, 40)}（不等於台灣健康食品許可）")
            else:
                recognition_items.append(f"包裝辨識到：{_limit_text(classification, 40)}（非官方驗證）")

        # Round B.2.9 Task C／D：複合問句（分類＋功效）必須在主卡同時回答
        # 包裝本身標示的用途／功效，用詞固定是「包裝標示」，不是「官方核准
        # 功效」——即使上方結論是「查無官方許可紀錄」，只要包裝本身有標示
        # 用途，就不能整段略過，也不能誤用 Ingredient HAS_EFFECT 查詢那句
        # 「知識庫沒有此成分作用資料」的文案（兩者證據來源不同）。
        package_purpose = report.get("package_labeled_purpose") or []
        if package_purpose:
            recognition_items.append(
                "包裝標示用途：" + "、".join(_limit_text(text, 40) for text in package_purpose[:3])
                + "（非官方核准功效）"
            )

        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("本次辨識", recognition_items, accent_color))

        recommendation = (report.get("recommendations") or ["想知道這些成分是否需要注意，可查看成分風險。"])[0]
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                    {"type": "text", "scaling": True, "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
                ],
            }
        )

        # Release Candidate R1 Section 13 STATE A／B：官方查到時的固定
        # 免責聲明，一律只出現一次，不得與其他區塊重複；record_type 沒有
        # 值（not_found+package，STATE D）時不顯示，避免暗示「查到官方
        # 資料」。
        if report.get("record_type") and not report.get("status_conflict_flag"):
            disclaimer_text = (
                "查到官方許可不代表一定適合每一位使用者。"
                if report.get("record_type") == "health_food_permit"
                else "這不等於健康食品許可，僅供資料核對參考。"
            )
            body_contents.append(
                {
                    "type": "text", "scaling": True,
                    "text": disclaimer_text,
                    "wrap": True,
                    "size": "xxs",
                    "color": "#80868B",
                    "margin": "md",
                }
            )

    # Release Candidate R1 Section 13, 41：按鈕數量必須依「官方資料庫是否
    # 真的查到」決定，不能只看 product_identified（那只代表有沒有辨識出
    # 品牌／品名）——STATE D（not_found+package）product_identified 也是
    # True，但按鈕數量上限是 2，不是 3。report 沒有這個新欄位時（既有測試
    # 直接建構 report dict、未包含這個 key），安全 fallback 為
    # product_identified，維持既有行為不變。
    is_found_in_database = report.get("is_found_in_database", product_identified)
    footer_buttons = (
        _product_verification_buttons(
            report.get("analysis_id"),
            report.get("ingredient_evidence_status"),
            report.get("has_full_label_evidence", True),
            report.get("evidence_source_type"),
        )
        if is_found_in_database
        else _extension_query_buttons(report.get("analysis_id"))
    )

    return _build_bubble(
        header_title="產品辨識",
        header_subtitle="AI 產品辨識摘要",
        header_color=accent_color,
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


# ---------------------------------------------------------------------------
# B. 登記／合法性查詢卡
# ---------------------------------------------------------------------------

def _registration_section(title: str, body: str, text_color: str = "#3C4043", text_size: str = "sm") -> dict:
    return {
        "type": "box",
        "layout": "vertical",
        "spacing": "xs",
        "contents": [
            {"type": "text", "scaling": True, "text": title, "weight": "bold", "size": "md", "color": "#202124"},
            {"type": "text", "scaling": True, "text": body, "wrap": True, "size": text_size, "color": text_color},
        ],
    }


def build_registration_flex(report: dict) -> dict:
    """健康食品許可證查詢卡：只顯示「查詢結果」「查詢範圍」「建議下一步」
    「資料來源」四個固定區塊，字號／製造商區塊只在使用者實際輸入／資料庫確實
    查到對應資料時才顯示。conclusion_text 只會在「查詢結果」出現一次，不會被
    複製進其他區塊。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "本次查詢狀態未知。"
    result_detail = report.get("result_detail")
    query_scope_note = report.get("query_scope_note") or (
        "本結果僅確認健康食品許可證紀錄，不等同判定一般食品是否合法。"
    )
    next_step_note = report.get("next_step_note")
    source_detail_note = report.get("source_detail_note") or ""
    detected_license = report.get("detected_license_text")
    has_manufacturer_info = report.get("has_manufacturer_info", False)
    verification_available = report.get("verification_available", False)

    status_color = "#188038" if verification_available else "#F29900"

    result_contents = [
        {"type": "text", "scaling": True, "text": f"{conclusion_emoji} {conclusion_text}", "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
    ]
    if result_detail:
        # result_detail 現在可能是多行文字（查到的產品／申請商／健康食品
        # 許可證／驗證來源，見規則「registration_query 卡片必須顯示命中
        # 身分」），限制長度放寬避免被截斷。
        result_contents.append({"type": "text", "scaling": True, "text": _limit_text(result_detail, 400), "wrap": True, "size": "md", "color": "#3C4043"})

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#FFF4E5" if not verification_available else "#E6F4EA",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                *result_contents,
            ],
        },
    ]

    # 字號區塊：只有使用者實際輸入字號時才顯示。
    if detected_license:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "偵測到的字號文字", "size": "xs", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": _limit_text(detected_license, 80), "size": "md", "weight": "bold", "color": "#202124", "wrap": True},
                ],
            }
        )

    # 製造商區塊：製造商與地址皆無資料時，整個隱藏。
    if has_manufacturer_info:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section(
                "製造商資訊",
                [report.get("manufacturer", "未提供"), report.get("manufacturer_address", "未提供")],
                "#5F6368",
            )
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(_registration_section("查詢範圍", query_scope_note))

    if next_step_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_registration_section("建議下一步", _limit_text(next_step_note, 300)))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_detail_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="健康食品許可證查詢",
        # 副標題避免過長被截斷，縮短為固定格式。
        header_subtitle="公開資料查詢結果｜非政府官方服務",
        header_color=status_color,
        body_contents=body_contents,
        footer_buttons=_extension_query_buttons(report.get("analysis_id")),
    )


# ---------------------------------------------------------------------------
# C. 成分／功效查詢卡
# ---------------------------------------------------------------------------

CANDIDATE_SOURCE_LABELS = {
    "supabase": "Supabase 產品資料庫",
    "neo4j": "Neo4j 產品知識圖譜",
    "tfda": "TFDA 官方開放資料",
}

# 與 report_agent.py 的 INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE 保持一致：
# verified_ingredients 為空時，「成分列表」只顯示這一句固定訊息。
INGREDIENT_QUERY_NO_VERIFIED_INGREDIENTS_MESSAGE = "目前未取得可驗證的成分資料。"


def _build_candidate_confirmation_ingredient_flex(report: dict) -> dict:
    """同品牌近似產品候選（confirmation_required）：只顯示候選品名／申請商／
    資料來源，以及確認前的提示文字，不可以顯示成分、功效或用法等資訊。
    """
    body_contents = _build_summary_intro(report, "#F29900", "#FFF4E5")
    body_contents.append({"type": "text", "scaling": True, "text": "找到可能相符的產品", "weight": "bold", "size": "md", "color": "#202124"})

    for candidate in (report.get("candidate_products") or [])[:3]:
        name = candidate.get("name") or "未提供品名"
        brand_or_applicant = candidate.get("brand_or_applicant") or "未提供申請商"
        source = candidate.get("source")
        stable_id = candidate.get("stable_id") or ""
        source_label = CANDIDATE_SOURCE_LABELS.get(source, source or "未知來源")
        permit_number = candidate.get("health_food_permit_number")

        # 規則：每筆候選新增簡短資料狀態。
        #
        # 健康食品許可證：候選階段從未對 TFDA 做過官方核對（那是確認產品後
        # 才會發生的事），只要這筆候選本身沒有有效字號，就只能誠實顯示
        # 「目前未取得」，不可以顯示「未查到」——「未查到」意味著已經實際
        # 完成官方查詢且確認沒有，候選階段從未做過這個查詢動作。
        #
        # 成分資料：candidate_products 目前的資料結構（find_similar_by_brand()
        # 回傳的輕量候選，只有 name／brand_or_applicant／source／stable_id）
        # 本來就不攜帶 ingredients，這不代表資料庫沒有成分，只代表候選階段
        # 還沒有查過。因此固定顯示「確認產品後查詢」，讓使用者知道點擊
        # 「確認此產品」後才會實際查詢成分；只有候選物件未來真的帶有明確、
        # 可驗證的 ingredient_availability 欄位時，才可以改顯示「已收錄」／
        # 「目前未收錄」，不得單純用「有沒有 ingredients 這個 key」推論。
        ingredient_availability = candidate.get("ingredient_availability")
        if ingredient_availability is True:
            ingredient_status_text = "成分資料：已收錄"
        elif ingredient_availability is False:
            ingredient_status_text = "成分資料：目前未收錄"
        else:
            ingredient_status_text = "成分資料：確認產品後查詢"

        candidate_texts = [
            {"type": "text", "scaling": True, "text": _limit_text(name, 60), "size": "md", "weight": "bold", "color": "#202124", "wrap": True},
            {"type": "text", "scaling": True, "text": f"申請商：{_limit_text(brand_or_applicant, 60)}", "size": "sm", "color": "#5F6368", "wrap": True},
            {
                "type": "text", "scaling": True,
                "text": f"健康食品許可證：{permit_number}" if permit_number else "健康食品許可證：目前未取得",
                "size": "sm",
                "color": "#5F6368",
                "wrap": True,
            },
            {
                "type": "text", "scaling": True,
                "text": ingredient_status_text,
                "size": "sm",
                "color": "#5F6368",
                "wrap": True,
            },
        ]
        candidate_texts.append({"type": "text", "scaling": True, "text": f"資料來源：{source_label}", "size": "xs", "color": "#5F6368"})

        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#F1F3F4",
                "spacing": "xs",
                "contents": candidate_texts,
            }
        )
        if stable_id:
            # postback data 必須帶 stable_id，不可以只帶品名，否則使用者確認後
            # 無法精確取得同一產品（品名可能有多筆相似或重複）。
            body_contents.append(
                {
                    "type": "button", "scaling": True,
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "postback",
                        "label": "確認此產品",
                        "data": f"action=confirm_ingredient_product&stable_id={stable_id}",
                        "displayText": f"確認：{_limit_text(name, 30)}",
                    },
                }
            )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "text", "scaling": True,
            "text": "請確認完整品名或提供包裝照片",
            "wrap": True,
            "size": "md",
            "weight": "bold",
            "color": "#8A5A00",
        }
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="需要您確認產品",
        header_color="#F29900",
        body_contents=body_contents,
    )


def _build_generic_ingredient_flex(report: dict) -> dict:
    """成分／功效查詢卡狀態 G／H（一般保健品／成分類別查詢，例如「魚油有
    哪些注意事項」「葉黃素有什麼作用」）：不要求品牌／產品名稱，顯示
    「查詢成分：{ingredient_name}」，不得顯示「您輸入的產品名稱」或
    「本次未能辨識出明確的產品名稱」這類暗示使用者在問特定產品的文字。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前資料不足。"
    ingredient_name = report.get("ingredient_name") or "本次查詢的成分"
    ai_summary = report.get("ai_summary") or ""
    key_points = _limited_items(report.get("key_points", []), 5, "本次分析未能整理出明確的重點。")
    recommendations = _limited_items(
        report.get("recommendations", []), 3, "如有疑慮，建議諮詢醫師或藥師。"
    )
    source_note = report.get("note") or ""

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": "#202124",
                },
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "查詢成分", "size": "xs", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": _limit_text(ingredient_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
            ],
        },
    ]

    if ai_summary:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": _limit_text(ai_summary, 260), "wrap": True, "size": "md", "color": "#3C4043"}
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(_section("一般注意事項", key_points, "#188038"))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    next_step_text = "\n".join(_limit_text(str(item), 200) for item in recommendations)
    body_contents.append(_registration_section("建議事項", next_step_text))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle=f"一般保健品查詢：{_limit_text(ingredient_name, 20)}",
        header_color="#188038",
        body_contents=body_contents,
    )


def _build_ingredient_not_found_flex(report: dict) -> dict:
    """成分／功效查詢卡狀態 D（not_found，product_retrieval_status 不為
    found、也不是 confirmation_required）：只保留「查詢結果」「您輸入的
    產品名稱」「使用者提及成分」（有值才顯示）「建議下一步」「資料來源」
    五個區塊。

    不顯示 AI 分析摘要、本次重點、成分列表、官方核准保健功效、成分的一般
    作用、其他配方成分、使用方式、警語、健康食品許可證——這些都暗示已經
    對某個確認過身分的產品整理出資訊，但狀態 D 代表資料來源根本查無這項
    產品，顯示這些區塊只會製造語意矛盾（例如同時出現「查無可驗證成分」與
    一份看起來完整的成分清單）。product_name 一律標示為「您輸入的產品
    名稱」，不得標示為官方已驗證產品。
    """
    conclusion_emoji = report.get("conclusion_emoji") or "⚪"
    conclusion_text = report.get("conclusion_text") or "目前查不到這項產品的可驗證成分資料。"
    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    user_mentioned_ingredients_note = report.get("user_mentioned_ingredients_note")
    # 規則十五／十六：下一步建議依輸入情境判斷，可能有多個選項（例如純文字
    # 情境同時提供品名／許可證字號／資料來源／選擇性照片），不得只取第一項
    # 而遺漏其他選項，也不得只剩「請拍攝包裝背面」這個預設文字。
    recommendations = report.get("recommendations") or [
        "您可以提供更完整的產品名稱、許可證字號或產品資料來源，讓系統進一步確認。"
    ]
    source_note = report.get("note") or ""

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": "#202124",
                },
            ],
        },
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "您輸入的產品名稱", "size": "xs", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
            ],
        },
    ]

    if user_mentioned_ingredients_note:
        # 使用者提及的成分只是從輸入內容萃取，尚未經 Supabase／Neo4j／TFDA
        # 驗證，不可以混進成分區塊，也不可以進入 verified_ingredients／
        # active_ingredients／主要營養機能成分／官方核准功效／成分一般作用。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": _limit_text(user_mentioned_ingredients_note, 200),
                "wrap": True,
                "size": "sm",
                "color": "#8A5A00",
            }
        )

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    next_step_text = "\n".join(_limit_text(str(item), 200) for item in recommendations)
    body_contents.append(_registration_section("建議下一步", next_step_text))

    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        _registration_section("資料來源", _limit_text(source_note, 300), text_color="#5F6368", text_size="xs")
    )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="目前查不到可驗證的產品資料",
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# Phase 2：effect_query（功效查詢）專用 Flex。
#
# 「主要作用」必須排在一般注意事項／建議事項／資料說明之前（見 Phase 2
# Task 7／9：Effect 是主答案，Interaction 只是補充，第一屏就要看得到作用，
# 不得讓使用者讀完注意事項才知道作用是什麼）。刻意獨立於 build_ingredient_flex()
# （該卡是 ingredient_query／usage_query／general_knowledge_query 共用的
# 「注意事項優先」呈現，本輪不改動）。
# ---------------------------------------------------------------------------


def _effect_caution_section(cautions: list[dict]) -> dict:
    contents = [{"type": "text", "scaling": True, "text": "注意事項", "weight": "bold", "size": "md", "color": "#202124"}]
    for item in cautions[:3]:
        subject = _limit_text(item.get("subject", ""), 40)
        object_ = _limit_text(item.get("object", ""), 40)
        severity = item.get("severity", "unknown")
        contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"{subject} × {object_}（嚴重程度：{_severity_label(severity)}）",
                "wrap": True,
                "size": "sm",
                "color": "#3C4043",
            }
        )
    return {"type": "box", "layout": "vertical", "spacing": "xs", "contents": contents}


def build_effect_flex(report: dict) -> dict:
    """成分／功效查詢卡（effect_query 專用）：Effect-first，資訊順序固定為
    查詢結果／查詢成分 → 主要作用 → （選擇性）注意事項 → 資料說明 → 資料來源。
    """
    conclusion_text = report.get("conclusion_text") or "本次查詢狀態未知。"
    query_ingredient = report.get("query_ingredient")
    matched_ingredient_name = report.get("matched_ingredient_name")
    effects = report.get("effects") or []
    not_found_note = report.get("not_found_note")
    scope_note = report.get("scope_note")
    # Round B.2.9 Task I：主卡優先顯示精簡摘要（例如「3 項作用有 1 筆已標明
    # 外部來源」），不直接把完整網址放進主卡；沒有摘要（例如查無任何真實
    # source_url）時才 fallback 回原本的 source_note（例如保守版 EFFECT_SOURCE_NOTE
    # 說明文字，本身也不含網址）。
    source_note = report.get("source_note_summary") or report.get("source_note")
    supplementary_cautions = report.get("supplementary_cautions") or []

    found = bool(effects)
    header_color = "#188038" if found else "#8B8580"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": "#E6F4EA" if found else "#F1F3F4",
            "spacing": "sm",
            "contents": [
                {"type": "text", "scaling": True, "text": "查詢結果", "weight": "bold", "size": "md", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": conclusion_text, "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
                {
                    "type": "text", "scaling": True,
                    "text": f"查詢成分：{query_ingredient or matched_ingredient_name or '未提供'}",
                    "wrap": True,
                    "size": "sm",
                    "color": "#3C4043",
                },
            ],
        }
    ]

    # 主要作用：必須排在注意事項／建議事項／資料說明之前，第一屏就要看得到。
    # Answer-First, Compact UX Patch Task D：主卡最多顯示 3 個重點，完整清單
    # 仍保留在 report["effects"]／backend，不從資料裡刪除。
    if found:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("主要作用", [_limit_text(name, 60) for name in effects[:3]], "#188038"))
    elif not_found_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_registration_section("補充說明", not_found_note, text_color="#5F6368"))

    if supplementary_cautions:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_effect_caution_section(supplementary_cautions))

    if scope_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _registration_section("資料說明", scope_note, text_color="#5F6368", text_size="xs")
        )

    if source_note:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _registration_section("資料來源", source_note, text_color="#5F6368", text_size="xs")
        )

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle="系統知識庫成分作用資訊",
        header_color=header_color,
        body_contents=body_contents,
    )


def build_ingredient_flex(report: dict) -> dict:
    """成分查詢卡。

    這張卡服務 ingredient_query（成分查詢）、usage_query（用法查詢）、
    general_knowledge_query（一般知識問答）。effect_query（功效查詢）自
    Phase 2 起改用獨立的 build_effect_flex()（Effect-first，不是這張卡的
    「注意事項優先」呈現），見上方 build_effect_flex()。
    需先顯示「品牌＋產品」，讓使用者確認這是哪個產品的資訊
    （例如「大研生醫 德國頂級魚油 成分有哪些？」），再顯示使用方式與成分內容。
    """
    if report.get("match_status") == "confirmation_required":
        return _build_candidate_confirmation_ingredient_flex(report)

    if report.get("query_mode") == "generic_ingredient":
        # P0 修正：一般保健品／成分類別查詢（狀態 G／H），不要求品牌／產品
        # 名稱，使用專屬版面，不得落入下面「product_retrieval_status != found」
        # 的產品未找到版面（那個版面固定顯示「您輸入的產品名稱」，語意上
        # 不適用於「使用者根本沒有在問特定產品」的情況）。
        return _build_generic_ingredient_flex(report)

    if report.get("product_retrieval_status") != "found":
        # 狀態 D：product_retrieval_stage 不為 found，且不是
        # confirmation_required（已在上面提早回傳），即使 AI 從使用者句子
        # 抽出品牌或產品名稱，也一律使用專屬的精簡版面。
        return _build_ingredient_not_found_flex(report)

    product_name = report.get("product_name") or "本次未能辨識出明確的產品名稱"
    # 品牌／申請商分開處理（不得把 applicant/company 自動當作品牌）：
    # report_agent.py 已經判斷過可信度，這裡只負責顯示，brand_name／
    # applicant_name 任一個沒有值就不顯示對應那一行，不使用預設空值文字。
    brand_name = report.get("brand_name")
    applicant_name = report.get("applicant_name")
    # 只有精確查到的產品（product_retrieval_status == "found"）才算官方已驗證
    # 商品；其餘情況（查無、只是使用者輸入／AI 辨識猜測）都必須明確標示是
    # 「您輸入的產品名稱」，不可以呈現成官方已驗證產品。
    is_verified_match = report.get("product_retrieval_status") == "found"
    product_label = "產品" if is_verified_match else "您輸入的產品名稱"

    primary_nutrient_items = report.get("primary_nutrient_items") or []
    other_formulation_items = report.get("other_formulation_items") or []
    unclassified_ingredient_items = report.get("unclassified_ingredient_items") or []
    has_any_ingredient_item = bool(
        primary_nutrient_items or other_formulation_items or unclassified_ingredient_items
    )

    # 宣稱功效／警語／使用方式：沒有已驗證資料時，整個區塊隱藏，不顯示
    # 「本次未能辨識出...」這類預設空值文字。
    raw_claimed_effects = report.get("claimed_effects") or []
    raw_warnings = report.get("warnings") or []
    # 官方核准保健功效類別（approved_health_claim_categories）與官方核准宣稱
    # 完整原文（approved_health_claim_text）必須分開顯示，不得合併成一個欄位、
    # 也不得由 AI 互相擴寫。
    approved_health_claim_categories = report.get("approved_health_claim_categories") or []
    approved_health_claim_text = report.get("approved_health_claim_text") or ""
    ingredient_general_descriptions = report.get("ingredient_general_descriptions") or []
    # 狀態 F（exact_found_with_official_related_components）：TFDA／Neo4j
    # 精確身分成分補查找到的官方保健功效相關成分，跟一般成分列表
    # （ingredient_items）是不同概念，不得混在同一個區塊，也不得稱為
    # 「完整成分」「完整原料表」「完整配方」「全部成分」。
    official_component_items = report.get("official_component_items") or []
    usage = report.get("usage") or ""
    database_incomplete_note = report.get("database_incomplete_note")
    user_mentioned_ingredients_note = report.get("user_mentioned_ingredients_note")
    health_food_permit_number = report.get("health_food_permit_number")

    body_contents = _build_summary_intro(report, "#188038", "#E6F4EA")
    if database_incomplete_note:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#FFF4E5",
                "contents": [
                    {"type": "text", "scaling": True, "text": _limit_text(database_incomplete_note, 100), "wrap": True, "size": "md", "weight": "bold", "color": "#8A5A00"},
                ],
            }
        )
    product_box_contents = [
        {"type": "text", "scaling": True, "text": product_label, "size": "xs", "color": "#5F6368"},
        {"type": "text", "scaling": True, "text": _limit_text(product_name, 60), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
    ]
    # 規則一：brand_name 有可信值才顯示「品牌」；applicant_name 有值才顯示
    # 「申請商」；若只有申請商，僅顯示申請商，不得因為公司名稱存在就推論
    # 品牌，也不得同一個值同時冒充品牌又冒充申請商。
    if brand_name:
        product_box_contents.append(
            {"type": "text", "scaling": True, "text": f"品牌：{_limit_text(brand_name, 60)}", "size": "sm", "color": "#5F6368", "wrap": True}
        )
    if applicant_name:
        product_box_contents.append(
            {"type": "text", "scaling": True, "text": f"申請商：{_limit_text(applicant_name, 60)}", "size": "sm", "color": "#5F6368", "wrap": True}
        )
    if is_verified_match:
        # 健康食品許可證字號：只有精確查到的產品才顯示，且只接受
        # 「衛部健食字……號」／「衛署健食字……號」格式，避免把一般登錄號、
        # 資料表流水號冒充成健康食品許可證。
        permit_text = f"健康食品許可證：{health_food_permit_number}" if health_food_permit_number else "健康食品許可證：未查到"
        product_box_contents.append({"type": "text", "scaling": True, "text": permit_text, "size": "sm", "color": "#5F6368", "wrap": True})
    body_contents.append({"type": "box", "layout": "vertical", "spacing": "xs", "contents": product_box_contents})

    if usage:
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "12px",
                "cornerRadius": "8px",
                "backgroundColor": "#E6F4EA",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "使用方式", "size": "xs", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": _limit_text(usage, 160), "size": "lg", "weight": "bold", "color": "#202124", "wrap": True},
                ],
            }
        )

    if has_any_ingredient_item:
        # 依受控對照表的角色分類分區顯示，中文名稱在前、英文原文在後；
        # 不得把賦形劑／膠囊外殼成分（other）與尚未分類成分（unknown）當成
        # 主要營養／機能成分。
        if primary_nutrient_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("主要營養／機能成分", _ingredient_item_lines(primary_nutrient_items), "#188038")
            )
        if other_formulation_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("其他配方成分", _ingredient_item_lines(other_formulation_items), "#5F6368")
            )
        if unclassified_ingredient_items:
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
            body_contents.append(
                _section("尚未分類成分", _ingredient_item_lines(unclassified_ingredient_items), "#5F6368")
            )
    # 狀態 C（exact_found_without_ingredients）：已在 report_agent.py 用
    # conclusion_text／ai_summary／key_points 明確表達「產品身分已確認，但
    # 這筆紀錄沒有完整成分表」，不再另外顯示「成分列表」區塊重複同一件事
    # （這個 has_any_ingredient_item 為空的分支，在狀態 D 已被提早導向專屬
    # 精簡版面之後，只會在狀態 C／F 出現）。
    if official_component_items:
        # 狀態 F：官方可確認的保健功效相關成分（規則十四）。每個成分固定
        # 顯示「顯示名稱」「含量」「簡單說明」，說明文字一律來自受控字典
        # （elder_friendly_description），不得由 LLM 即時產生或擴寫。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        component_section_contents = [
            {"type": "text", "scaling": True, "text": "官方可確認的保健功效相關成分", "weight": "bold", "size": "md", "color": "#202124"}
        ]
        for item in official_component_items:
            component_section_contents.append(
                {
                    "type": "text", "scaling": True,
                    "text": item.get("display_name") or item.get("code") or "",
                    "wrap": True,
                    "size": "lg",
                    "weight": "bold",
                    "color": "#188038",
                }
            )
            display_amount = item.get("display_amount")
            if display_amount:
                component_section_contents.append(
                    {"type": "text", "scaling": True, "text": f"含量：{display_amount}", "wrap": True, "size": "sm", "color": "#3C4043"}
                )
            elder_friendly_description = item.get("elder_friendly_description")
            if elder_friendly_description:
                component_section_contents.append(
                    {
                        "type": "text", "scaling": True,
                        "text": f"簡單說明：{elder_friendly_description}",
                        "wrap": True,
                        "size": "sm",
                        "color": "#5F6368",
                    }
                )
        body_contents.append({"type": "box", "layout": "vertical", "spacing": "sm", "contents": component_section_contents})

    if user_mentioned_ingredients_note:
        # 使用者提及的成分只是從輸入內容萃取，尚未經 Supabase／Neo4j／TFDA
        # 驗證，不可以混進成分區塊裡，改用獨立、明確標示未經確認的提示。
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": _limit_text(user_mentioned_ingredients_note, 200),
                "wrap": True,
                "size": "xs",
                "color": "#8A5A00",
            }
        )

    if approved_health_claim_categories:
        # 官方核准保健功效類別：只能來自精確產品紀錄本身的健康食品許可資料
        # （approved_health_claim_categories），沒有資料時整個區塊隱藏，
        # 不得由成分推測，也不得自行擴寫成完整功效描述。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("官方核准保健功效類別", _limited_items(approved_health_claim_categories, 5, ""), "#188038")
        )

    if approved_health_claim_text:
        # 官方核准宣稱：顯示官方原文（或合理長度節錄），不得由 AI 重寫成
        # 治療效果；approved_health_claim_categories 與這裡完全分開呈現。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("官方核准宣稱", [_limit_text(approved_health_claim_text, 300)], "#188038")
        )

    if official_component_items:
        # 規則十四：固定的三則重要提醒，不得省略，也不得由 LLM 改寫。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section(
                "重要提醒",
                [
                    "以上為 TFDA 許可資料中的保健功效相關成分，不等於產品的完整原料或完整配方。",
                    "上述數值是每公克中的含量，不代表每顆膠囊的含量。",
                    "成分的一般說明不代表單一成分可以治療疾病。",
                ],
                "#D93025",
            )
        )

    if ingredient_general_descriptions:
        # 成分的一般作用：來自受控成分知識對照，必須加註不代表官方核准功效。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            _section("成分的一般作用", _limited_items(ingredient_general_descriptions, 5, ""), "#5F6368")
        )
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": "以上為成分一般資訊，不代表本產品已獲官方核准具有該功效。",
                "wrap": True,
                "size": "xs",
                "color": "#8A5A00",
            }
        )

    if raw_claimed_effects:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("宣稱功效", _limited_items(raw_claimed_effects, 5, ""), "#F29900"))

    if raw_warnings:
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(_section("警語", _limited_items(raw_warnings, 4, ""), "#D93025"))

    if is_verified_match:
        # 已驗證產品才附上完整的資料來源說明；查無資料時不要放冗長的資料庫
        # 技術說明，優先提示（拍攝包裝背面）已經在「呷安心建議」顯示過。
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": _limit_text(report.get("note", ""), 420), "wrap": True, "size": "xs", "color": "#5F6368"}
        )

    # 狀態 D（not_found）用專屬的副標題，不可以沿用「AI 成分與功效摘要」這種
    # 暗示已經整理出資訊的措辭；狀態 A／B／C（is_verified_match 為真）維持
    # 原本的副標題。
    header_subtitle = "AI 成分與功效摘要" if is_verified_match else "目前查不到可驗證的產品資料"

    return _build_bubble(
        header_title="成分／功效查詢",
        header_subtitle=header_subtitle,
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# D. 交互作用查詢卡
# ---------------------------------------------------------------------------

def build_interaction_flex(report: dict) -> dict:
    """A2 Task 3：True Compact 交互作用查詢主卡。

    真實 LINE E2E 測試發現：舊版一律呼叫 _build_summary_intro()（AI 分析
    摘要／本次重點／呷安心建議）再疊加一個「交互作用警示」區塊，兩段內容
    重複描述同一件事，而且 generate_interaction_report() 從未填入
    interaction_section 欄位，導致一定會 fallback 到 templates.py 本地版
    _build_interaction_section()（用的是舊的 SEVERITY_LABELS，見上方 Task 4
    修正），這是「嚴重程度：高」外露與內容重複兩個問題共同的根因。這裡改成
    只保留「一句話結論」「配對」「一句原因」「一句建議」＋按鈕，不呼叫
    _build_summary_intro()，也不再輸出「AI 分析摘要」「本次重點」「呷安心
    建議」「交互作用警示」這些重複區塊。
    """
    interaction_warnings = report.get("interaction_warnings", []) or []
    knowledge_status = report.get("knowledge_status", "disabled")
    conclusion_emoji = report.get("conclusion_emoji") or ("🔴" if interaction_warnings else "⚪")
    conclusion_text = report.get("conclusion_text") or "本次分析未能得出明確結論。"
    accent_color = "#D93025" if interaction_warnings else "#5F6368"
    background_color = "#FCE8E6" if interaction_warnings else "#F1F3F4"

    body_contents: list[dict] = [
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "cornerRadius": "10px",
            "backgroundColor": background_color,
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": f"{conclusion_emoji} {conclusion_text}",
                    "weight": "bold",
                    "size": "lg",
                    "wrap": True,
                    "color": accent_color,
                },
            ],
        },
    ]

    if interaction_warnings:
        top = interaction_warnings[0]
        subject = _limit_text(top.get("subject", ""), 40)
        object_ = _limit_text(top.get("object", ""), 40)
        description = _limit_text(str(top.get("symptoms") or top.get("description") or "").strip(), 80)
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"{subject} × {object_}", "wrap": True, "size": "lg", "weight": "bold", "color": accent_color}
        )
        if description:
            body_contents.append(
                {"type": "text", "scaling": True, "text": f"需要留意：{description}", "wrap": True, "size": "md", "color": "#3C4043"}
            )
    else:
        message = _build_knowledge_message(knowledge_status) or {
            "type": "text", "scaling": True,
            "text": "目前沒有找到已知的交互作用資料。這不代表絕對安全，如有疑慮請諮詢藥師。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        }
        body_contents.append({"type": "separator", "color": "#E0E0E0"})
        body_contents.append(message)

    recommendation = (report.get("recommendations") or ["如有疑慮，請問過醫師或藥師，不要僅依本結果自行判斷。"])[0]
    body_contents.append({"type": "separator", "color": "#E0E0E0"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "建議", "weight": "bold", "size": "sm", "color": "#188038"},
                {"type": "text", "scaling": True, "text": _limit_text(recommendation, 150), "wrap": True, "size": "md", "color": "#3C4043"},
            ],
        }
    )

    header_color = "#D93025" if interaction_warnings else "#5F6368"

    return _build_bubble(
        header_title="交互作用查詢",
        header_subtitle="AI 交互作用篩檢摘要",
        header_color=header_color,
        body_contents=body_contents,
        footer_buttons=(
            _interaction_extension_buttons(report.get("analysis_id"), interaction_warnings)
            if interaction_warnings else None
        ),
    )


def _has_meaningful_interaction_detail(interaction_warnings: list | None) -> bool:
    """RA-3 Section 6.3：Information Gain Gate——跟
    report_agent.has_meaningful_interaction_detail() 是同一份邏輯，templates.py
    刻意維持零跨模組 import 的既有慣例（純呈現層），這裡自行保留一份極小的
    判斷，不建立共用依賴。Primary 卡只顯示第一筆 interaction_warning 的
    symptoms，只有「還有第二筆以上」或「第一筆有非空 reason_mechanism」
    才算有新增實質 evidence。
    """
    warnings = interaction_warnings or []
    if not warnings:
        return False
    if len(warnings) >= 2:
        return True
    return bool(str(warnings[0].get("reason_mechanism") or "").strip())


def _interaction_extension_buttons(analysis_id: str | None, interaction_warnings: list | None = None) -> list[dict] | None:
    """Task 3／RA-3 Section 6.1：交互作用查詢主卡專用的延伸查詢按鈕，沿用
    同一套 analysis_id／owner／TTL 驗證機制（見 main.py
    _create_interaction_analysis_context()），不建立新的暫存資料結構。

    合併原本「查看詳細原因」／「查看資料來源」兩個按鈕成一個「查看判斷
    依據」——資料來源本來就已經內嵌在詳細原因卡片裡（見
    build_interaction_detail_flex()），不需要分開兩個按鈕呈現同一件事。

    Section 6.3 Information Gain Gate：如果 Detail 內容跟 Primary 比起來
    沒有新增任何實質 evidence，完全不顯示這個按鈕，不能只是換樣式重複
    同一件事。
    """
    if not analysis_id:
        return None
    if not _has_meaningful_interaction_detail(interaction_warnings):
        return None
    return [
        _postback_button(
            "查看判斷依據",
            f"action=view_interaction_detail&analysis_id={analysis_id}",
            style="primary",
        ),
    ]


def build_interaction_detail_flex(view: dict) -> dict:
    """Task 3／12／RA-3 Section 6.1-6.2：「查看判斷依據」postback 顯示的
    完整交互作用判斷依據，使用者明確點擊才會看到，不受主卡字數預算限制。

    每組配對依序顯示【為什麼需要留意】（reason_mechanism）、【可能影響】
    （symptoms）——不是 Primary 的重複，是完整列出＋補上 Primary 沒有
    顯示的機制說明；【證據邊界】固定誠實聲明；【資料來源】沿用既有措辭。
    """
    items = view.get("items") or []
    overflow_count = view.get("overflow_count") or 0
    evidence_boundary_note = view.get("evidence_boundary_note") or ""
    disclaimer = view.get("disclaimer") or ""
    sources = _limited_items(view.get("sources") or [], 4, "系統交互作用知識庫")

    body_contents: list[dict] = []
    if items:
        for item in items:
            body_contents.append(
                {
                    "type": "box", "layout": "vertical", "spacing": "xs",
                    "contents": [
                        {
                            "type": "text", "scaling": True,
                            "text": f"「{item.get('subject', '')}」與「{item.get('object', '')}」（{item.get('severity_label', '')}）",
                            "weight": "bold", "size": "md", "wrap": True, "color": "#D93025",
                        },
                        {"type": "text", "scaling": True, "text": "為什麼需要留意", "weight": "bold", "size": "xs", "color": "#5F6368"},
                        {"type": "text", "scaling": True, "text": item.get("reason_mechanism", ""), "wrap": True, "size": "sm", "color": "#3C4043"},
                        {"type": "text", "scaling": True, "text": "可能影響", "weight": "bold", "size": "xs", "color": "#5F6368", "margin": "sm"},
                        {"type": "text", "scaling": True, "text": item.get("symptoms", ""), "wrap": True, "size": "sm", "color": "#3C4043"},
                    ],
                }
            )
            body_contents.append({"type": "separator", "color": "#E0E0E0"})
    else:
        body_contents.append(
            {"type": "text", "scaling": True, "text": "目前沒有更詳細的交互作用原因說明。", "wrap": True, "size": "md", "color": "#3C4043"}
        )
        body_contents.append({"type": "separator", "color": "#E0E0E0"})

    if evidence_boundary_note:
        body_contents.append(
            {
                "type": "box", "layout": "vertical", "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": "證據邊界", "weight": "bold", "size": "xs", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": evidence_boundary_note, "wrap": True, "size": "xs", "color": "#5F6368"},
                ],
            }
        )
        body_contents.append({"type": "separator", "color": "#E0E0E0"})

    if overflow_count:
        body_contents.append(
            {"type": "text", "scaling": True, "text": f"另有 {overflow_count} 項內容已分析，此處僅列出較重要項目。", "wrap": True, "size": "xs", "color": "#5F6368"}
        )
    if disclaimer:
        body_contents.append({"type": "text", "scaling": True, "text": _limit_text(disclaimer, 220), "wrap": True, "size": "xs", "color": "#5F6368"})
    body_contents.append(
        {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "contents": [
                {"type": "text", "scaling": True, "text": "資料來源", "size": "xs", "color": "#5F6368"},
                {"type": "text", "scaling": True, "text": "、".join(sources), "wrap": True, "size": "xs", "color": "#5F6368"},
            ],
        }
    )

    return _build_bubble(
        header_title="交互作用判斷依據",
        header_subtitle="完整分析內容",
        header_color="#D93025",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# E. 一般保健需求／類別推薦卡
#
# 服務 category_recommendation_query：使用者只描述健康需求或身體部位
# （例如「保養眼睛」），沒有指定品牌或產品名稱，這張卡只呈現相關保健成分類別，
# 不需要品牌／品名欄位，也不會出現「資訊不足，請補充品牌與產品名稱」。
# ---------------------------------------------------------------------------

def build_category_recommendation_flex(report: dict) -> dict:
    ingredient_categories = _limited_items(
        report.get("ingredient_categories", []), 6, "本次未能歸納出明確的保健成分類別。"
    )
    professional_reminder = report.get("professional_reminder") or (
        "本建議僅供參考，購買或食用前請詢問醫師、藥師或藥局專業人員。"
    )

    body_contents = _build_summary_intro(report, "#188038", "#E6F4EA")
    body_contents += [
        {"type": "separator", "color": "#E0E0E0"},
        _section("相關保健成分類別", ingredient_categories, "#188038"),
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "12px",
            "cornerRadius": "8px",
            "backgroundColor": "#FFF4E5",
            "contents": [
                {
                    "type": "text", "scaling": True,
                    "text": _limit_text(professional_reminder, 260),
                    "wrap": True,
                    "size": "md",
                    "weight": "bold",
                    "color": "#8A5A00",
                },
            ],
        },
    ]

    return _build_bubble(
        header_title="一般保健建議",
        header_subtitle="保健成分類別參考（非特定品牌推薦）",
        header_color="#188038",
        body_contents=body_contents,
    )


# ---------------------------------------------------------------------------
# 共用 bubble 組裝（把原本 build_risk_report_flex 裡重複的 header/footer 邏輯抽出來）
# 如果你的 templates.py 想保留 build_risk_report_flex 原本的寫法不變，
# 這個 helper 只給新的四張卡片共用即可，不用去改動 build_risk_report_flex。
# ---------------------------------------------------------------------------

def _postback_button(
    label: str,
    data: str,
    style: str = "secondary",
    display_text: str | None = None,
    color: str | None = None,
) -> dict:
    """一般延伸查詢用的 postback 按鈕（"key=value&..." 格式，與既有
    action=confirm_ingredient_product&stable_id=... 的格式一致），
    與個人化設定專用的 _profile_postback_button()（"profile:{action}" 格式）
    分開，避免混淆兩種不同的 postback data 格式。
    """
    button = {
        "type": "button", "scaling": True,
        "style": style,
        "height": "sm",
        "action": {
            "type": "postback",
            "label": label,
            "data": data,
            "displayText": display_text or label,
        },
    }
    if color:
        button["color"] = color
    return button


def _extension_query_buttons(analysis_id: str | None) -> list[dict] | None:
    """Product Verification 卡的延伸查詢按鈕：「查看成分風險」「查看資料來源」。

    只有呼叫端（main.py）真的成功建立 analysis_context 並回傳 analysis_id
    時才會顯示這兩顆按鈕；analysis_id 只是不透光的 opaque token（見
    analysis_context.py），不包含產品名稱、品牌、成分、LINE user id 或任何
    健康資訊本身。
    """
    if not analysis_id:
        return None
    return [
        _postback_button(
            "查看成分風險",
            f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
            style="primary",
        ),
        _postback_button(
            "查看資料來源",
            f"action=view_sources&analysis_id={analysis_id}",
            style="secondary",
        ),
    ]


def _product_verification_buttons(
    analysis_id: str | None,
    ingredient_evidence_status: str | None = None,
    has_full_label_evidence: bool = True,
    evidence_source_type: str | None = None,
) -> list[dict] | None:
    """Task 7／8：產品辨識主卡專用的延伸查詢按鈕，沿用同一套 analysis_id／
    owner／TTL 驗證機制，不建立新的暫存資料結構。

    Release Acceptance Fix RA-1 Section 8, 23：Evidence-aware Buttons——
    「查看成分風險」按鈕只在這次真的有可用的成分證據（結構化清單或官方
    警語明確提及的部分成分）時才顯示；「查看完整標示」只在真的有包裝／
    標示證據時才顯示（純文字 product-name-only 查詢從未拍過照片時沒有
    任何標示可看）。兩者皆無值時（既有呼叫端未提供，例如既有測試直接
    呼叫這個函式）安全 fallback 為「仍顯示」，維持既有行為不變。

    Final Real-LINE Acceptance Defect 3：evidence_source_type 不是
    "physical_package"（例如零售頁面截圖／廣告截圖）時，按鈕文字改用中性
    的「查看辨識內容」，不得繼續顯示「查看完整標示」——那個字面意味著這是
    完整、可信的官方包裝標示證據，零售頁面／廣告截圖不能給使用者這種印象。
    這裡刻意用字串字面比對（不 import report_agent 的常數），維持
    templates.py 零跨模組 import 的既有慣例；未提供時（既有呼叫端／既有
    測試）安全 fallback 為 "physical_package" 同等行為，不影響既有卡片。
    """
    if not analysis_id:
        return None
    show_ingredient_button = ingredient_evidence_status != "unavailable"
    buttons: list[dict] = []
    if show_ingredient_button:
        ingredient_button_label = (
            "查看成分重點" if ingredient_evidence_status == "official_partial_mention" else "查看成分風險"
        )
        buttons.append(
            _postback_button(
                ingredient_button_label,
                f"action=analyze_ingredient_risk&analysis_id={analysis_id}",
                style="primary",
            )
        )
    if has_full_label_evidence:
        full_label_button_label = (
            "查看完整標示" if evidence_source_type in (None, "physical_package") else "查看辨識內容"
        )
        buttons.append(
            _postback_button(
                full_label_button_label,
                f"action=view_full_label&analysis_id={analysis_id}",
                style="secondary" if buttons else "primary",
            )
        )
    buttons.append(
        _postback_button(
            "查看資料來源",
            f"action=view_sources&analysis_id={analysis_id}",
            style="secondary" if buttons else "primary",
        )
    )
    return buttons


# ---------------------------------------------------------------------------
# Answer-First, Compact UX Patch Task L：語音 registration_query STT 誤聽
# 候選建議卡。使用者必須明確點擊「是，查這個」才會套用候選，在那之前只是
# 建議，不自動 correction。
# ---------------------------------------------------------------------------


def build_speech_candidate_confirmation_flex(heard_name: str, candidate_name: str, token: str) -> dict:
    body_contents = [
        {"type": "text", "scaling": True, "text": "語音辨識可能有誤", "weight": "bold", "size": "lg", "color": "#202124", "wrap": True},
        {
            "type": "text", "scaling": True,
            "text": f"我聽到的產品名稱可能有誤，您是想查「{candidate_name}」嗎？",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
            "margin": "md",
        },
        {
            "type": "text", "scaling": True,
            "text": f"（本次語音辨識結果：「{heard_name}」）",
            "wrap": True,
            "size": "xs",
            "color": "#5F6368",
            "margin": "sm",
        },
    ]
    footer_buttons = [
        _postback_button(
            "是，查這個",
            f"action=confirm_speech_candidate&token={token}",
            style="primary",
            display_text=f"是，查「{candidate_name}」",
        ),
        _postback_button(
            "重新說一次",
            f"action=decline_speech_candidate&token={token}",
            style="secondary",
            display_text="重新說一次",
        ),
    ]
    return _build_bubble(
        header_title="產品名稱確認",
        header_subtitle="語音查詢輔助",
        header_color="#7189A6",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


# ---------------------------------------------------------------------------
# Professor Release Round B：Pending Multimodal Bundle 收圖確認卡
# ---------------------------------------------------------------------------


def _multimodal_bundle_buttons(bundle_id: str) -> list[dict]:
    """Task 9／10：「開始分析」／「取消重來」，postback data 只包含
    action＋不透光的 bundle_id，不夾帶 OCR／品牌／產品／成分等任何實際
    分析內容。"""
    return [
        _postback_button(
            "✅ 圖片傳完，開始分析",
            f"action=start_multimodal_analysis&bundle_id={bundle_id}",
            style="primary",
            color="#16883E",
        ),
        _postback_button(
            "✕ 取消這次查詢",
            f"action=cancel_multimodal_bundle&bundle_id={bundle_id}",
            style="secondary",
            color="#9B3A3A",
        ),
    ]


def build_multimodal_image_receipt_flex(item_count: int, bundle_id: str, pending_question_count: int = 0) -> dict:
    """Round B.1 Task 2：第 1 張照片專用的收圖確認卡——只說「已收到」，
    不得出現「正在分析」「AI 正在查詢資料庫」這類暗示正式分析已經開始的
    字眼（使用者這時候可能還要繼續傳背面／成分表照片）。第 2～5 張改用
    build_multimodal_image_receipt_text()（Task 3：簡短文字 receipt，不用
    每張都跳一張大 Flex），這裡只保留 item_count<=1 的完整卡片版本。

    Round B.3.1 Task F／Section 11：pending_question_count>0 代表使用者
    先傳了問題、這張照片才把 Query-First Pending 的問題 transfer 進新
    bundle（見 main.py 的完整說明），額外補一行告知使用者系統記得剛剛的
    問題，不需要重新輸入；沒有 pending 問題時（絕大多數情況）完全不影響
    既有卡片內容。
    """
    headline = "已收到圖片"
    subtext = "還可以繼續傳送產品正面、背面或成分表；傳完後請按下方綠色按鈕。"

    body_contents = [
        {"type": "text", "scaling": True, "text": headline, "weight": "bold", "size": "xl", "wrap": True, "color": "#202124"},
        {"type": "text", "scaling": True, "text": f"目前已收到 {item_count} 張", "weight": "bold", "size": "lg", "wrap": True, "color": "#16883E", "margin": "md"},
        {"type": "text", "scaling": True, "text": subtext, "wrap": True, "size": "lg", "color": "#303030", "margin": "md"},
    ]
    if pending_question_count:
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": f"也會一起回答剛剛記下的 {pending_question_count} 個問題。",
                "wrap": True, "size": "sm", "color": "#1A73E8", "margin": "md",
            }
        )

    return _build_bubble(
        header_title="圖片查詢",
        header_subtitle="請確認照片傳送進度",
        header_color="#146C43",
        body_contents=body_contents,
        footer_buttons=_multimodal_bundle_buttons(bundle_id),
    )


def build_multimodal_text_choice_flex(bundle_id: str, pending_text: str) -> dict:
    """Large, explicit choice card for question-like text during collection."""
    preview = _limit_text(pending_text, 100)
    return _build_bubble(
        header_title="請確認這段文字的用途",
        header_subtitle="圖片查詢仍在進行中",
        header_color="#7A4E00",
        body_contents=[
            {"type": "text", "text": "您正在進行圖片查詢，這段文字要作為產品補充，還是改問新問題？", "size": "lg", "weight": "bold", "wrap": True, "color": "#202124"},
            {"type": "text", "text": f"「{preview}」", "size": "md", "wrap": True, "color": "#444444", "margin": "md"},
        ],
        footer_buttons=[
            _postback_button("加入圖片說明", f"action=add_pending_text_to_image&bundle_id={bundle_id}", style="primary", color="#16883E"),
            _postback_button("改問新問題", f"action=switch_pending_text_to_question&bundle_id={bundle_id}", style="secondary", color="#9B3A3A"),
            _postback_button("返回圖片查詢", f"action=return_to_image_collection&bundle_id={bundle_id}", style="secondary"),
        ],
    )


def build_multimodal_image_receipt_text(item_count: int) -> str:
    """Round B.1 Task 3：第 2～5 張照片的簡短文字 receipt，不再重複跳出
    大型 Flex，也不得出現「AI 正在辨識並查詢資料庫」這類分析中字眼——
    這個階段仍然是 collecting，不是正式分析。開始分析／取消重來按鈕沿用
    第 1 張照片那張 Flex（LINE 舊訊息的 postback 按鈕本來就仍可點擊）。
    """
    return f"📷 已收到第 {item_count} 張照片，目前共 {item_count} 張。還可以繼續傳照片或補充問題，資料傳完後請按「開始分析」。"


def build_multimodal_question_recorded_text(question_text: str) -> str:
    """Round B.2.4 Task 14：Message Economy——收集階段記下問題時改回覆純
    文字，不再附一份「開始分析／取消重來」Flex（第 1 張收圖 Flex 已經有
    這兩顆按鈕）。取代 build_multimodal_question_recorded_flex()（仍保留
    供其他既有呼叫端／測試相容使用）。
    """
    return f"✅ 已記下問題：『{_limit_text(question_text, 60)}』"


def build_multimodal_question_added_text(question_text: str, total_count: int) -> str:
    """Round B.3 Task E：collecting 階段第二題（單獨傳送）時使用——同時
    回顯這一題內容，並告知目前累積題數，讓使用者確認系統真的記住了前一題
    （不是覆蓋掉）。"""
    return f"✅ 也記下『{_limit_text(question_text, 60)}』，目前共 {total_count} 個問題。"


def build_multimodal_question_count_only_text(total_count: int) -> str:
    """Round B.3 Task E：collecting 階段第三題以上（單獨傳送）時使用——
    不再逐題回顯內容（避免訊息越來越長），只回報目前累積題數。"""
    return f"✅ 收到，目前共記下 {total_count} 個問題。"


def build_multimodal_batch_questions_recorded_text(total_count: int) -> str:
    """Round B.3 Task E：一則訊息內一次拆出多個問題時使用——只回覆一則
    簡短文字，不逐題 push，也不代表『已經回答完畢』，只是先確認收到。"""
    return f"✅ 收到，我整理到 {total_count} 個問題，會一起幫您回答。"


def build_query_first_pending_recorded_text(question_count: int) -> str:
    """Round B.3.1 Task 10：使用者先問問題、還沒傳照片（Query-First）時的
    純文字回覆——不用 Flex，不立即分析／不送等待訊息，只誠實記下問題，
    等使用者之後傳照片或產品名稱時再一起回答（見 main.py
    PENDING_CONTEXTUAL_QUESTIONS_BY_OWNER 的完整說明）。
    """
    if question_count == 1:
        return "✅ 我先記下這個問題。請再傳產品照片或產品名稱，我會一起幫您整理。"
    return f"✅ 我先記下這 {question_count} 個問題。請再傳產品照片或產品名稱，我會一起幫您整理。"


def build_multimodal_question_duplicate_text(total_count: int) -> str:
    """Round B.3 Task D：使用者重複送出完全相同的問題（例如長輩不小心
    連續點兩次送出）時使用，誠實告知已經記錄過，不重複計入題數。"""
    return f"這個問題稍早已經記錄過了，目前共 {total_count} 個問題。"


def build_multimodal_question_recorded_flex(question_text: str, image_count: int, bundle_id: str) -> dict:
    """Round B.1 Task 4：使用者在 collecting 階段輸入明確查詢意圖的文字／
    語音問題時，只記下問題，不自動 finalize——這是本輪對 Round B 舊行為
    最重要的變更（見 Section 0 問題 A／main.py set_question() 呼叫端）。
    """
    headline = f"✅ 已記下您的問題：『{_limit_text(question_text, 60)}』"
    subtext = f"目前已收到 {image_count} 張照片。如果資料都傳完了，請按「開始分析」。"

    body_contents = [
        {"type": "text", "scaling": True, "text": headline, "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
        {"type": "text", "scaling": True, "text": subtext, "wrap": True, "size": "md", "color": "#3C4043", "margin": "md"},
    ]

    return _build_bubble(
        header_title="已記下您的問題",
        header_subtitle=f"目前共 {image_count} 張照片",
        header_color="#1A73E8",
        body_contents=body_contents,
        footer_buttons=_multimodal_bundle_buttons(bundle_id),
    )


def build_multimodal_start_analysis_wait_text(image_count: int, has_question: bool) -> str:
    """Round B.1 Task 5：使用者按下「開始分析」後、正式進入 analyzing 前的
    唯一一則等待訊息，不得每張圖片各送一次（那是 collecting 階段的既有
    receipt，已經送過），措辭要清楚說明「現在才是正式分析」。
    """
    with_question = "與問題" if has_question else ""
    return (
        f"呷安心小助手正在整合您提供的 {image_count} 張照片{with_question}，請稍候…\n"
        "AI 正在整理產品資訊並查詢相關資料，預計需要 5~10 秒。"
    )


def build_multimodal_still_processing_text(processing_count: int) -> str:
    """Round B.2.1 Task 2：使用者按「開始分析」時，如果還有圖片正在背景
    OCR／語意萃取、尚未整理完成，不得少算這張圖片就直接 finalize——但也
    不要求使用者自己記得「稍後重新按一次」，改為告知系統會在整理完成後
    自動開始分析（見 pending_multimodal_bundle.request_start_analysis()／
    check_and_consume_auto_start()）。"""
    return f"還有 {processing_count} 張照片正在整理。\n\n整理完成後我會自動開始分析，不用再按一次。"


def build_multimodal_ready_text(
    ready_count: int, failed_count: int, insufficient_evidence_count: int = 0
) -> str:
    """Round B.2.4 Task 13：Message Economy——使用者還沒按過「開始分析」，
    但照片都整理完成時的通知，改回覆純文字，不再附一次「開始分析／取消
    重來」Flex（第 1 張收圖 Flex 已經有這兩顆按鈕，不需要每次整理完成都
    重複附一份）。取代 build_multimodal_ready_flex()（仍保留供其他既有
    呼叫端／測試相容使用，本輪只是不再是預設呼叫路徑）。

    Final Real-LINE Acceptance Defect B（B3／B4）：ready_count 只代表「這些
    照片都已經跑完 OCR／Vision，進入終態」，不代表「每一張都清楚可用」。
    insufficient_evidence_count > 0 時（其中有照片被判定為
    product_related_insufficient——明顯跟產品有關，但關鍵標示不足以可靠
    辨識），不能再無條件說「已整理完成」，那會跟同一輪推播過的「部分標示
    不足以可靠辨識」互相矛盾；改用誠實反映「目前已有可分析資訊，但部分
    內容仍需要補拍」的措辭，仍然允許使用者直接按「開始分析」（不阻擋既有
    can-proceed-with-partial-evidence 的既有能力），只是不再宣稱完整。
    """
    if insufficient_evidence_count > 0:
        text = (
            f"已收到 {ready_count} 張照片，其中部分內容還需要補拍。\n"
            "目前已有可分析資訊，可以直接按上方「開始分析」；"
            "如果方便，補拍後可以得到較完整的結果。"
        )
    else:
        text = f"✅ {ready_count} 張照片已整理完成，可以按上方「開始分析」。"
    if failed_count > 0:
        text += "\n" + build_multimodal_partial_failure_notice(failed_count, ready_count)
    return text


def build_multimodal_ready_flex(ready_count: int, failed_count: int, bundle_id: str) -> dict:
    """Round B.2.1 Task 4：所有圖片都整理完成、使用者還沒按過「開始分析」
    時的「已整理完成」通知，只送一次（見
    pending_multimodal_bundle.check_and_consume_ready_notification()）。
    有整理失敗的照片時一併誠實告知，不 silent drop（Task 5）。
    """
    headline = f"✅ 已整理完成，目前共有 {ready_count} 張照片。"
    body_contents = [
        {"type": "text", "scaling": True, "text": headline, "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
        {
            "type": "text", "scaling": True,
            "text": "如果照片都傳完了，可以開始分析。",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
            "margin": "md",
        },
    ]
    if failed_count > 0:
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": build_multimodal_partial_failure_notice(failed_count, ready_count),
                "wrap": True,
                "size": "sm",
                "color": "#8A5A00",
                "margin": "md",
            }
        )
    return _build_bubble(
        header_title="多張圖片整理中",
        header_subtitle="已整理完成",
        header_color="#1A73E8",
        body_contents=body_contents,
        footer_buttons=_multimodal_bundle_buttons(bundle_id),
    )


def build_multimodal_partial_failure_notice(failed_count: int, ready_count: int) -> str:
    """Round B.2 Task 4：有圖片整理失敗時明確告知，不得 silent drop——
    使用者才知道「為什麼最後只分析了比我傳的張數少的照片」，而不是誤以為
    系統遺漏了他傳的某張照片。"""
    return f"其中 {failed_count} 張照片整理失敗，目前可使用其餘 {ready_count} 張。"


def build_multimodal_all_images_failed_text() -> str:
    """Round B.2 Task 4：所有照片都整理失敗時，不能假裝可以繼續分析。"""
    return "很抱歉，這次傳送的照片都無法順利整理，請重新傳送清楚的照片再試一次。"


def build_multimodal_auto_start_all_failed_text() -> str:
    """Round B.2.1 Task 5：使用者已經按過「開始分析」、承諾整理完成後會
    自動開始，但最後全部照片都整理失敗，沒有東西可以自動分析——必須明確
    告知，不能讓「自動開始」的承諾悄悄落空。"""
    return "很抱歉，這次傳送的照片都無法順利整理，沒有辦法自動開始分析。請重新傳送清楚的照片，或按「取消重來」。"


def build_multimodal_max_images_flex(bundle_id: str) -> dict:
    """Task 5：第 6 張（含）以上照片時的提示，不 crash、不覆蓋前 5 張。"""
    body_contents = [
        {
            "type": "text", "scaling": True,
            "text": "目前一次最多整理 5 張照片，我會先使用前 5 張進行分析。",
            "weight": "bold",
            "size": "lg",
            "wrap": True,
            "color": "#202124",
        },
    ]
    return _build_bubble(
        header_title="多張圖片整理中",
        header_subtitle="已達單次上限",
        header_color="#F29900",
        body_contents=body_contents,
        footer_buttons=_multimodal_bundle_buttons(bundle_id),
    )


def build_multimodal_identity_conflict_notice(candidates: list[str]) -> str:
    """Task 14：品牌／產品名稱在不同照片間不一致時的誠實提示文字（不得
    silently 選其中一個）。"""
    lines = ["不同照片辨識到的品牌或產品名稱略有差異："]
    for name in candidates[:5]:
        lines.append(f"• {name}")
    lines.append("建議確認包裝上的完整品牌或廠商名稱。")
    return "\n".join(lines)


def build_multimodal_identity_conflict_flex(candidates: list[str], clarification_id: str | None = None) -> dict:
    """Task 14／22／Round B.2 Task 19：多張圖片辨識到不一致的品牌／產品
    名稱時的卡片。不假裝精確查到某一個品牌／產品（Product Verification
    一律 confirmation_required）。

    Round B.2 Task 19／20：真實 LINE E2E 發現，這張卡片舊版還提供「查看
    成分風險」按鈕，但那個按鈕背後的 Analysis Context 是用
    resolve_ingredient_evidence() 從「整個 pipeline_result」取得成分證據
    ——當 identity_conflicts=True 時，這其實是把兩個不同產品（例如魚油
    產品與 UCC 咖啡）的成分全部混在一起，變成「這杯咖啡的豆子跟這瓶魚油
    的 Omega-3」被當成同一個產品的成分風險分析，完全沒有意義且會誤導
    使用者。這裡不再提供任何會把跨產品成分混成單一分析的按鈕——per-image
    的成分證據仍然保留在 multimodal_bundle_stage.source_items（供除錯／
    未來延伸使用），只是不在這裡包成一個假裝是「單一產品」的成分風險卡。

    Round B.2.2 Task 11：真實案例發現，multi-signal equivalence 仍然沒辦法
    涵蓋所有情況（例如兩張照片辨識文字差異太大），這時候與其武斷地說
    「請分開分析」，不如直接問使用者——「這些照片可能是同一產品嗎？」，
    附上 [是，同一產品]／[不是，分開處理] 按鈕；使用者明確確認後才會
    重新 merge（見 main.py confirm_same_multimodal_product 的完整說明），
    系統本身仍不自行判定，只有 clarification_id 存在（main.py 真的建立了
    對應的 PENDING_CLARIFICATIONS 紀錄）才會顯示這兩顆按鈕。
    """
    body_contents: list[dict] = [
        {"type": "text", "scaling": True, "text": "不同照片辨識到的品牌或產品名稱略有差異", "weight": "bold", "size": "lg", "wrap": True, "color": "#F29900"},
        {"type": "separator", "color": "#E0E0E0"},
        _section("辨識到的候選名稱", candidates[:5] or ["本次未能辨識出明確名稱"], "#F29900"),
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "text", "scaling": True,
            "text": "這些照片可能是同一產品嗎？",
            "wrap": True,
            "weight": "bold",
            "size": "md",
            "color": "#3C4043",
        },
        {
            "type": "text", "scaling": True,
            "text": "如果不是，請一次只上傳同一產品的照片，我才能正確分析成分與風險。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        },
    ]
    footer_buttons = None
    if clarification_id:
        footer_buttons = [
            _postback_button(
                "是，同一產品",
                f"action=confirm_same_multimodal_product&clarification_id={clarification_id}",
                style="primary",
            ),
            _postback_button(
                "不是，分開處理",
                f"action=reject_same_multimodal_product&clarification_id={clarification_id}",
                style="secondary",
            ),
        ]
    return _build_bubble(
        header_title="品牌／產品名稱不一致",
        header_subtitle="需要您確認",
        header_color="#F29900",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def build_clarification_ask_again_flex(clarification_id: str) -> dict:
    """Round B.2.2 Task 13：使用者的回覆不在「一樣／是／對」或「不是／不
    一樣」的高信心清單裡（例如「嗯」「不知道」）時，重新問一次，附上
    明確按鈕，不要求使用者自己再想一次該怎麼打字。"""
    body_contents = [
        {
            "type": "text", "scaling": True,
            "text": "您是要確認這些照片是同一個產品嗎？",
            "wrap": True,
            "weight": "bold",
            "size": "md",
            "color": "#202124",
        },
    ]
    footer_buttons = [
        _postback_button(
            "是，同一產品",
            f"action=confirm_same_multimodal_product&clarification_id={clarification_id}",
            style="primary",
        ),
        _postback_button(
            "不是，分開處理",
            f"action=reject_same_multimodal_product&clarification_id={clarification_id}",
            style="secondary",
        ),
    ]
    return _build_bubble(
        header_title="需要您確認",
        header_subtitle="是否為同一產品",
        header_color="#7189A6",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def build_compact_insufficient_flex(bundle_id: str) -> dict:
    """Round B.2.4 Task 8：真正證據不足（processing_not_ready 已經在
    readiness barrier 排除，這裡只會在全部照片都處理完成、但確實沒有
    product identity／meaningful ingredients／claims／warnings／usage 時
    才會被呼叫）的專用精簡卡片——取代 generate_demo_report()／
    build_risk_report_flex() 在 unknown state 仍會產生的超長內容（AI 分析
    摘要／本次重點／呷安心建議／詳細產品資訊／法規提醒／資料來源...等），
    也避免 _build_summary_intro() 的固定「已成功辨識您上傳的產品！」
    greeting 與「資訊不足」矛盾並存（見 Task 9）。整張卡不產生任何風險
    判斷內容、不暴露 Supabase／Neo4j 等技術名稱（見 Task 11）。
    """
    body_contents = [
        {"type": "text", "scaling": True, "text": "資料還不夠完整", "weight": "bold", "size": "lg", "wrap": True, "color": "#5F6368"},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "text", "scaling": True,
            "text": "我目前還沒讀到足夠的產品名稱或成分資訊，所以先不做風險判斷。",
            "wrap": True,
            "size": "sm",
            "color": "#3C4043",
        },
        {
            "type": "text", "scaling": True,
            "text": "建議補拍：\n• 產品正面\n• 成分／注意事項標示",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
            "margin": "md",
        },
    ]
    footer_buttons = [
        _postback_button(
            "繼續補照片",
            f"action=multimodal_insufficient_retry&bundle_id={bundle_id}",
            style="primary",
        ),
        _postback_button(
            "取消重來",
            f"action=cancel_multimodal_bundle&bundle_id={bundle_id}",
            style="secondary",
        ),
    ]
    return _build_bubble(
        header_title="資料還不夠完整",
        header_subtitle="尚無法判斷風險",
        header_color="#5F6368",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def build_general_supplement_need_flex() -> dict:
    """Round B.2.8 Task A：「我平常有吃魚，還需要另外吃魚油嗎？」這類一般
    保健諮詢問題的精簡回答——不套用完整的 generate_demo_report()／
    build_risk_report_flex()（AI 分析摘要／本次重點／呷安心建議／詳細
    產品資訊／法規提醒／資料來源…），這裡沒有具體產品、也沒有指南等級
    的攝取量證據，只誠實說明「還不足以判斷」，並邀請使用者提供更多資訊，
    不替使用者下醫療或營養處方、不 invent 建議攝取量。整張卡不建立
    Analysis Context、不附延伸查詢按鈕（沒有產品可供延伸查詢）。
    """
    body_contents = [
        {"type": "text", "scaling": True, "text": "是否需要補充？", "weight": "bold", "size": "lg", "wrap": True, "color": "#202124"},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "text", "scaling": True,
            "text": "不一定。光知道平常有攝取某類食物，還不足以判斷是否需要另外補充保健品。",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
        },
        {
            "type": "text", "scaling": True,
            "text": "是否需要額外補充，還要看平常飲食頻率、攝取量與個人健康／用藥情況，建議先諮詢醫師或營養師。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
            "margin": "md",
        },
        {
            "type": "text", "scaling": True,
            "text": "如果您願意，可以告訴我平常大概多久吃一次，我可以再協助您進一步了解。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
            "margin": "md",
        },
    ]
    return _build_bubble(
        header_title="是否需要補充？",
        header_subtitle="一般保健諮詢",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_usage_first_flex(
    usage_text: str | None,
    usage_conflict: bool,
    analysis_id: str | None,
    usage_secondary_note: str | None = None,
) -> dict:
    """Round B.2.5 Task 2／7、Round B.2.6：Question-First Final Response——
    使用者在 collecting 階段已經明確問過「這個怎麼吃」（question_intent==
    usage_query），開始分析後的 primary response 必須直接回答這個問題，
    不是先丟一張完整 Product Verification 卡（AI 分析摘要／本次重點／
    詳細產品資訊…）再讓使用者自己在裡面找食用方式。

    usage_text 直接沿用 multimodal_merge._merge_usage_evidence() 已經依
    evidence_kind 篩選過的 Primary 文字（正式標示／明確包裝劑量／補充
    用法說明，已排除行銷／加量式次要敘述，不在這裡做任何改寫／推算
    劑量）；usage_conflict=True 時，代表 Primary 層級跨照片辨識到的劑量
    彼此明確衝突，改顯示誠實的「請以實體包裝標示為準」，不 silently 選
    一個。usage_secondary_note（Round B.2.6）：包裝其他區域（例如「加強
    保養」的行銷式敘述）帶有跟 Primary 不同劑量結構時的誠實提醒，不是
    系統的建議，只是告知使用者包裝上還有其他描述，若要增加攝取量請自行
    確認或詢問專業人員。延伸查詢按鈕沿用既有 _product_verification_buttons()
    （查看成分風險／查看完整標示／查看資料來源），不建立平行的按鈕組。
    """
    if usage_conflict:
        headline = "⚪ 不同照片辨識到的食用方式略有差異"
        body_text = "請以實體包裝標示為準，或補拍更清楚的用法／食用方法標示。"
        accent_color = "#5F6368"
    elif usage_text:
        headline = "🟢 食用方式"
        body_text = usage_text
        accent_color = "#188038"
    else:
        headline = "⚪ 尚未辨識到明確的食用方式"
        body_text = "目前辨識到的包裝內容沒有清楚的食用方式，建議補拍用法／食用方法標示區域。"
        accent_color = "#5F6368"

    body_contents = [
        {"type": "text", "scaling": True, "text": headline, "weight": "bold", "size": "lg", "wrap": True, "color": accent_color},
        {"type": "separator", "color": "#E0E0E0"},
        {"type": "text", "scaling": True, "text": _limit_text(body_text, 300), "wrap": True, "size": "md", "color": "#3C4043"},
    ]
    if usage_secondary_note:
        body_contents.append(
            {
                "type": "text", "scaling": True,
                "text": _limit_text(usage_secondary_note, 150),
                "wrap": True,
                "size": "xs",
                "color": "#8A5A00",
                "margin": "md",
            }
        )
    body_contents.append(
        {
            "type": "text", "scaling": True,
            "text": "請以實際產品包裝標示為準，如有疑慮請洽詢醫師或藥師。",
            "wrap": True,
            "size": "xs",
            "color": "#5F6368",
            "margin": "md",
        }
    )
    return _build_bubble(
        header_title="食用方式",
        header_subtitle="回答您的問題",
        header_color="#1A73E8",
        body_contents=body_contents,
        footer_buttons=_product_verification_buttons(analysis_id),
    )


def build_multimodal_hard_conflict_flex(source_summaries: list[str], bundle_id: str) -> dict:
    """Round B.2.3 Task 6：Hard Conflict 專用卡——與 soft conflict（見
    build_multimodal_identity_conflict_flex()）的關鍵差異是**不提供**
    「是，同一產品」這個選項。Hard conflict 代表已經有強證據顯示這是
    兩個不同的產品（不同官方字號／品牌與產品核心同時明確不同／完全沒有
    成分重疊，見 multimodal_merge._classify_identity_conflict_level()），
    不是單純的 OCR／措辭差異，讓使用者一句「一樣」就強制合併，會把兩個
    不相關產品（例如配方時代魚油 vs SINSTON-GPH 山楂萃取物）的成分混成
    一份假的單一產品分析，非常危險。這裡只能重新上傳同一產品的照片，或
    取消重來——兩顆按鈕都指向同一個 cancel_multimodal_bundle action，
    postback data 只帶 action＋不透光的 bundle_id，不夾帶任何實際辨識
    內容（沿用既有 _multimodal_bundle_buttons() 同一慣例）。
    """
    body_contents: list[dict] = [
        {"type": "text", "scaling": True, "text": "照片看起來是不同產品", "weight": "bold", "size": "lg", "wrap": True, "color": "#D93025"},
        {"type": "separator", "color": "#E0E0E0"},
        {
            "type": "text", "scaling": True,
            "text": "目前辨識到的產品名稱與成分差異很大。為避免把不同產品的資料混在一起，我不會直接合併分析。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        },
        {"type": "separator", "color": "#E0E0E0"},
        _section("本次辨識", source_summaries[:5] or ["本次未能辨識出明確名稱"], "#D93025"),
    ]
    footer_buttons = [
        _postback_button(
            "重新上傳同一產品",
            f"action=cancel_multimodal_bundle&bundle_id={bundle_id}",
            style="primary",
        ),
        _postback_button(
            "取消重來",
            f"action=cancel_multimodal_bundle&bundle_id={bundle_id}",
            style="secondary",
        ),
    ]
    return _build_bubble(
        header_title="照片看起來是不同產品",
        header_subtitle="無法合併分析",
        header_color="#D93025",
        body_contents=body_contents,
        footer_buttons=footer_buttons,
    )


def _build_bubble(
    header_title: str,
    header_subtitle: str,
    header_color: str,
    body_contents: list[dict],
    footer_buttons: list[dict] | None = None,
) -> dict:
    footer_contents: list[dict] = list(footer_buttons or [])
    footer_contents.append(
        {
            "type": "text", "scaling": True,
            "text": "僅供參考，非醫療建議，重要決策請諮詢專業人士。",
            "wrap": True,
            "size": "xs",
            "color": "#5F6368",
            "margin": "md" if footer_buttons else "none",
        }
    )
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "spacing": "sm",
            "backgroundColor": header_color,
            "contents": [
                {"type": "text", "scaling": True, "text": header_title, "weight": "bold", "size": "lg", "color": "#FFFFFF"},
                {"type": "text", "scaling": True, "text": header_subtitle, "size": "xs", "color": "#FFFFFF"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "spacing": "md",
            "contents": body_contents,
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "spacing": "sm",
            "backgroundColor": "#F8F9FA",
            "contents": footer_contents,
        },
    }


# ---------------------------------------------------------------------------
# F. LINE 個人化安全設定檔 MVP
#
# 使用者可自願填寫過敏成分、慢性病、目前使用的保健品等，之後查詢產品或成分
# 時，系統會優先顯示與使用者設定較相關的提醒。本輪只做比賽版 MVP，不建立
# 複雜的醫療檔案系統，也不會自動診斷或推測疾病。
#
# postback data 一律使用 "profile:{action}" 格式（與其餘卡片既有的
# "key=value&..." 格式不同，這是本功能專用的固定格式），由
# main.py::_handle_postback_event() 依 "profile:" 前綴優先分派。
# ---------------------------------------------------------------------------


def _profile_postback_button(label: str, action: str, style: str = "primary", display_text: str | None = None) -> dict:
    return {
        "type": "button", "scaling": True,
        "style": style,
        "height": "sm",
        "action": {
            "type": "postback",
            "label": label,
            "data": f"profile:{action}",
            "displayText": display_text or label,
        },
    }


def build_onboarding_intro_flex() -> dict:
    """加好友後顯示的個人化設定邀請卡：「開始設定」／「先略過」二選一，
    在使用者尚未同意前，不建立任何完整健康設定內容。
    """
    body_contents = [
        {
            "type": "text", "scaling": True,
            "text": (
                "您可以自願填寫目前使用的保健品、過敏成分與健康注意事項。\n"
                "之後查詢產品時，系統會優先顯示與您較相關的提醒。\n"
                "此設定為選填，之後可以修改或刪除。"
            ),
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
        },
        _profile_postback_button("開始設定", "start", style="primary"),
        _profile_postback_button("先略過", "skip", style="secondary"),
    ]
    return _build_bubble(
        header_title="建立個人化安全設定",
        header_subtitle="選填，可隨時修改或刪除",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


_ONBOARDING_STEP_LABELS = {
    "current_supplements": "目前固定使用的保健品",
    "chronic_conditions": "健康狀況",
    "allergies": "過敏或不適合成分",
    "special_conditions": "特殊生理狀況",
    "medication_or_diet_notes": "用藥或飲食注意事項",
}


def build_onboarding_confirmation_flex(draft_profile: dict) -> dict:
    """五步驟填寫完成後的確認畫面：逐項列出剛剛填寫的內容，供使用者確認。"""
    body_contents = [
        {"type": "text", "scaling": True, "text": "【個人化安全設定確認】", "weight": "bold", "size": "md", "color": "#202124"},
    ]
    for step, label in _ONBOARDING_STEP_LABELS.items():
        values = draft_profile.get(step) or []
        display_value = "、".join(values) if values else "未填寫"
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": label, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": _limit_text(display_value, 120), "size": "md", "color": "#202124", "wrap": True},
                ],
            }
        )
    body_contents.append(
        {
            "type": "text", "scaling": True,
            "text": "以上資料皆為您自願提供，之後可隨時修改或刪除。\n請確認是否儲存個人化安全設定。",
            "wrap": True,
            "size": "sm",
            "color": "#5F6368",
        }
    )
    body_contents.extend(
        [
            _profile_postback_button("確認儲存", "confirm", style="primary"),
            _profile_postback_button("重新填寫", "restart", style="secondary"),
            _profile_postback_button("取消設定", "cancel", style="secondary"),
        ]
    )
    return _build_bubble(
        header_title="確認個人化設定",
        header_subtitle="確認後才會正式儲存",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_menu_flex() -> dict:
    """使用者輸入「個人化設定」或觸發 profile:menu 時顯示的選單。"""
    body_contents = [
        {"type": "text", "scaling": True, "text": "請選擇要進行的操作：", "wrap": True, "size": "md", "color": "#3C4043"},
        _profile_postback_button("查看目前設定", "view", style="primary"),
        _profile_postback_button("修改設定", "edit", style="secondary"),
        _profile_postback_button("刪除個人化設定", "delete_request", style="secondary"),
        _profile_postback_button("關閉", "close", style="secondary"),
    ]
    return _build_bubble(
        header_title="個人化設定",
        header_subtitle="查看／修改／刪除",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_view_flex(profile: dict | None) -> dict:
    """「查看目前設定」：只顯示已完成、已同意套用的正式欄位內容。"""
    if not profile or profile.get("onboarding_status") != "completed" or not profile.get("consent_personalization"):
        body_contents = [
            {
                "type": "text", "scaling": True,
                "text": "您目前尚未建立個人化設定，輸入「個人化設定」即可開始填寫。",
                "wrap": True,
                "size": "md",
                "color": "#3C4043",
            }
        ]
        return _build_bubble(
            header_title="目前的個人化設定",
            header_subtitle="尚未建立",
            header_color="#5F6368",
            body_contents=body_contents,
        )

    body_contents = []
    for step, label in _ONBOARDING_STEP_LABELS.items():
        values = profile.get(step) or []
        display_value = "、".join(values) if values else "（未填寫）"
        body_contents.append(
            {
                "type": "box",
                "layout": "vertical",
                "spacing": "xs",
                "contents": [
                    {"type": "text", "scaling": True, "text": label, "size": "xs", "color": "#5F6368"},
                    {"type": "text", "scaling": True, "text": _limit_text(display_value, 120), "size": "md", "color": "#202124", "wrap": True},
                ],
            }
        )
    last_reviewed = profile.get("last_reviewed_at")
    source_note = f"個人設定資料：由您自行提供（最後更新：{last_reviewed}）" if last_reviewed else "個人設定資料：由您自行提供"
    body_contents.append({"type": "text", "scaling": True, "text": source_note, "wrap": True, "size": "xs", "color": "#5F6368"})
    return _build_bubble(
        header_title="目前的個人化設定",
        header_subtitle="由您自行提供",
        header_color="#1A73E8",
        body_contents=body_contents,
    )


def build_profile_delete_confirm_flex() -> dict:
    """刪除個人化設定的二次確認畫面。"""
    body_contents = [
        {
            "type": "text", "scaling": True,
            "text": "確定要刪除您的個人化設定嗎？刪除後將不再套用先前的個人化提醒，此動作無法復原。",
            "wrap": True,
            "size": "md",
            "color": "#3C4043",
        },
        _profile_postback_button("確定刪除", "delete_confirm", style="primary"),
        _profile_postback_button("取消", "menu", style="secondary"),
    ]
    return _build_bubble(
        header_title="確認刪除個人化設定",
        header_subtitle="此動作無法復原",
        header_color="#D93025",
        body_contents=body_contents,
    )
