"""Final Real-LINE Acceptance — Official Retrieval Consistency + Multi-Image
Evidence Readiness Closure。

DEFECT A：Official product retrieval is not stable across valid OCR shapes。

根因（A1 追蹤結果，見 main.py::_run_product_retrieval_with_name_variants()
上方模組層級的完整說明）：這次語意萃取把品牌／品名乾淨拆開
（brand_name="台糖（台糖）"，product_name="精選魚油膠囊（精選魚油膠囊）"），
但兩邊字尾都黏了一段冗餘括號附註。_normalize_identity_text() 只會剝掉
括號符號本身、不會移除括號內容，所以候選字串正規化後變成「精選魚油膠囊
精選魚油膠囊」（頭尾重複黏在一起）；這個字串本身：(1) 直接送進 Tier 2/3
的 forward CONTAINS 一定失敗（官方品名不可能包住一個更長、還重複兩次的
字串）；(2) 也不會被 Tier 5b（OCR Superstring Recovery）攔截到，因為
Tier 5b 的分詞是用空白切詞，這個字串裡沒有空白，會被當成單一片段直接
跳過；(3) 即使 Tier 5b 真的執行，用「精選魚油膠囊」反向比對也還是缺了
「台糖」這個品牌字——這是「品牌與品名被正確拆成兩個獨立欄位、需要重新
組合」的情境，跟 Tier 5b 處理的「候選字串裡塞了多餘裝飾文字」是不同根因，
不能套用同一個修法。

修正分兩層：A2（安全展開「X（X）」括號附註成乾淨候選）＋A3（品牌與品名
被正確拆開時，組出「品牌＋品名」組合候選），兩者都只是「多給」保守候選，
完全重用既有 run_product_retrieval()／run_universal_product_identity_
resolution()，不建立第二套比對引擎。

DEFECT B：Multi-image low-quality / incomplete evidence produces
contradictory UX。

根因：Vision 已經明確判斷「畫面看起來是保健食品」
（visual_domain_hint.domain=="supplement_or_food"），但 OCR 文字沒有命中
任何食品/保健食品關鍵字、也沒有任何結構化標示欄位時，舊版
_resolve_image_domain_state() 仍然直接回傳完整的 IMAGE_DOMAIN_SUPPLEMENT_
OR_FOOD（視為證據完整），導致同一張圖片背景分析完成時混用「無法確認是不是
產品包裝」（其實是另一張圖片的 UNCERTAIN 訊息）與「已整理完成，可以開始
分析」這種互相矛盾的訊息。修正新增 IMAGE_DOMAIN_PRODUCT_RELATED_
INSUFFICIENT 這個中間狀態，區分「確定跟產品有關但證據不足」與「完全無法
判斷是不是產品」，並讓 bundle ready 通知讀取這個狀態，不再無條件宣稱
「已整理完成」。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import pytest
from fastapi.testclient import TestClient

import analysis_context
import pending_multimodal_bundle as pmb
import main
import templates


@pytest.fixture(autouse=True)
def _clean_stores():
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()
    yield
    pmb._reset_store_for_tests()
    analysis_context._reset_store_for_tests()
    main.PENDING_CLARIFICATIONS.clear()
    main.RECENT_ANALYSIS_BY_OWNER.clear()


def _all_strings(value) -> list[str]:
    collected: list[str] = []
    if isinstance(value, str):
        collected.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            collected.extend(_all_strings(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            collected.extend(_all_strings(item))
    return collected


def _flex_text(flex: dict) -> str:
    return "\n".join(_all_strings(flex))


# ---------------------------------------------------------------------------
# DEFECT A — Official Retrieval Consistency。
# ---------------------------------------------------------------------------

_OFFICIAL_TAISUGAR = {
    "record_type": "health_food_permit",
    "product_name": "台糖精選魚油膠囊",
    "matched_product_name": "台糖精選魚油膠囊",
    "applicant": "台灣糖業股份有限公司",
    "license_no": "衛署健食規字第000003號",
    "ingredients": ["魚油"],
}

_OFFICIAL_OTHER_BRAND_SAME_GENERIC_NAME = {
    "record_type": "health_food_permit",
    "product_name": "永信精選魚油膠囊",
    "matched_product_name": "永信精選魚油膠囊",
    "applicant": "永信藥品工業股份有限公司",
    "license_no": "衛署健食規字第000077號",
    "ingredients": ["魚油"],
}


def _realistic_run_product_retrieval(brand_name, product_name):
    """模擬真實 Tier 2/3 forward CONTAINS（官方品名必須包住候選字串）＋
    品牌嚴格核對（口語商標跟申請商全銜字面不同、沒有別名紀錄就判定不符），
    不是隨便回傳 found／not_found——這樣測試才是真的驗證候選字串內容本身
    有沒有辦法命中，而不是靠 mock 隨便放行掩蓋根因。
    """
    if not product_name:
        return {"status": "skipped", "source": None, "product": None, "attempted_sources": []}
    if product_name not in _OFFICIAL_TAISUGAR["product_name"]:
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]}
    if brand_name and brand_name != _OFFICIAL_TAISUGAR["applicant"]:
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]}
    return {
        "status": "found", "source": "neo4j",
        "product": dict(_OFFICIAL_TAISUGAR),
        "attempted_sources": ["neo4j"],
    }


def _ambiguous_run_product_retrieval(brand_name, product_name):
    """模擬真的有兩家不同廠商、品名剛好都含有同一段通用描述詞
    「精選魚油膠囊」的情境——沒有品牌或品牌無法縮小範圍時，必須是
    confirmation_required，不能自動選一筆。
    """
    if not product_name:
        return {"status": "skipped", "source": None, "product": None, "attempted_sources": []}
    catalog = (_OFFICIAL_TAISUGAR, _OFFICIAL_OTHER_BRAND_SAME_GENERIC_NAME)
    matches = [p for p in catalog if product_name in p["product_name"]]
    if brand_name:
        matches = [p for p in matches if p["applicant"] == brand_name]
    if not matches:
        return {"status": "not_found", "source": None, "product": None, "attempted_sources": ["neo4j"]}
    if len(matches) == 1:
        return {"status": "found", "source": "neo4j", "product": dict(matches[0]), "attempted_sources": ["neo4j"]}
    return {
        "status": "confirmation_required", "source": "neo4j", "product": None,
        "candidates": [dict(m) for m in matches], "attempted_sources": ["neo4j"],
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("台糖（台糖）", ["台糖"]),
        ("精選魚油膠囊（精選魚油膠囊）", ["精選魚油膠囊"]),
        ("Choice Fish Oil（精選魚油）", ["Choice Fish Oil", "精選魚油"]),
        ("台糖精選魚油膠囊", []),
        ("", []),
        (None, []),
    ],
)
def test_defect_a_parenthetical_expansion_is_generic_not_hardcoded(text, expected):
    """A2：不 hardcode 台糖／精選魚油——用任意「X（X）」／「A（B）」字串都
    要能正確展開，純字串結構規則，不認識任何特定品牌／產品名稱。"""
    assert main._expand_parenthetical_identity_variants(text) == expected


def test_defect_a_root_cause_brand_product_separated_recovers_via_strict_retrieval(monkeypatch):
    """核心驗收：語意萃取把品牌／品名正確拆開、但兩邊都黏了冗餘括號附註
    （真實案例形狀）時，_run_product_retrieval_with_name_variants() 必須
    透過組合候選在既有嚴格查詢（Tier 2/3）層級就救回官方紀錄——不需要靠
    Universal Resolver 才能找到，證明修的是真正的根因，不是恰好從
    fallback 路徑撿到正確答案。
    """
    universal_calls = []

    def _fail_universal(candidates, brand_hint=None):
        universal_calls.append((tuple(candidates), brand_hint))
        return {"status": "not_found"}

    monkeypatch.setattr(main, "run_product_retrieval", _realistic_run_product_retrieval)
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fail_universal)

    result = main._run_product_retrieval_with_name_variants(
        "台糖（台糖）",
        ["精選魚油膠囊（精選魚油膠囊）", "Choice Fish Oil（精選魚油）"],
    )

    assert result["status"] == "found"
    assert result["product"]["product_name"] == "台糖精選魚油膠囊"
    assert result["product"]["license_no"] == "衛署健食規字第000003號"
    assert universal_calls == [], "根因修正必須在嚴格查詢層級就成功，不應該還需要呼叫 Universal Resolver"


def test_defect_a_case1_noisy_longer_candidate_still_recovers_via_universal_resolver(monkeypatch):
    """CASE 1（必須維持）：OCR 候選比官方品名還長、還雜（品牌全銜／贈品
    文字黏在品名前後，沒有括號、也沒有拆開品牌），這種情境的根因是 Tier
    5b 要解決的問題，本輪不得 regress。
    """
    def _fail_strict(brand_name, product_name):
        return _realistic_run_product_retrieval(brand_name, product_name)

    def _fake_universal(candidates, brand_hint=None):
        assert "青蓮 台糖 精選魚油 膠囊" in candidates
        return {
            "status": "found", "source": "neo4j_universal",
            "product": dict(_OFFICIAL_TAISUGAR),
            "match_type": "ocr_superstring",
        }

    monkeypatch.setattr(main, "run_product_retrieval", _fail_strict)
    monkeypatch.setattr(main, "run_universal_product_identity_resolution", _fake_universal)

    result = main._run_product_retrieval_with_name_variants(None, ["青蓮 台糖 精選魚油 膠囊"])
    assert result["status"] == "found"
    assert result["product"]["product_name"] == "台糖精選魚油膠囊"
    assert result["product"]["license_no"] == "衛署健食規字第000003號"


def test_defect_a_ambiguous_generic_name_without_brand_requires_confirmation(monkeypatch):
    """A4：沒有品牌可以縮小範圍、候選字串本身又剛好符合兩家不同廠商的
    產品時，必須是 confirmation_required，絕對不能 matches[0] 自動選一筆。
    """
    monkeypatch.setattr(main, "run_product_retrieval", _ambiguous_run_product_retrieval)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {
            "status": "confirmation_required", "product": None,
            "candidates": [dict(_OFFICIAL_TAISUGAR), dict(_OFFICIAL_OTHER_BRAND_SAME_GENERIC_NAME)],
        },
    )

    result = main._run_product_retrieval_with_name_variants(None, ["精選魚油膠囊"])
    assert result["status"] == "confirmation_required"
    assert result.get("product") is None


def test_defect_a_manufacturer_alone_does_not_force_a_match(monkeypatch):
    """A4：申請商／製造商全銜只能是輔助證據，不能單獨強迫比對到某個產品
    ——品牌字串等於申請商全銜、但品名候選完全對不上任何官方紀錄時，仍然
    必須是 not_found，不得因為申請商剛好符合就湊出一個 found。
    """
    monkeypatch.setattr(main, "run_product_retrieval", _realistic_run_product_retrieval)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )
    result = main._run_product_retrieval_with_name_variants(
        "台灣糖業股份有限公司", ["完全不相關的品名"]
    )
    assert result["status"] == "not_found"


def test_defect_a_debug_observability_logs_candidates_and_final_result(monkeypatch, capsys):
    """A6：必須輸出足以稽核的 DEBUG 資訊（候選字串本身、策略、最終狀態），
    不需要印完整 pipeline_result 或任何機密資訊。
    """
    monkeypatch.setattr(main, "run_product_retrieval", _realistic_run_product_retrieval)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )
    main._run_product_retrieval_with_name_variants(
        "台糖（台糖）", ["精選魚油膠囊（精選魚油膠囊）"]
    )
    captured = capsys.readouterr().out
    assert "identity_recovery" in captured
    assert "raw_brand=" in captured
    assert "normalized_brand='台糖'" in captured
    assert "raw_candidates=" in captured
    assert "final_candidates=" in captured
    assert "strategy=" in captured
    assert "final_status=" in captured
    assert "canonical_product=" in captured


def test_defect_a_full_production_path_brand_and_product_separated_with_parentheses(monkeypatch):
    """A5 CASE 2（真實現況 OCR/semantic 形狀）：透過真正被 multimodal
    finalize 使用的 production 路徑（_handle_multimodal_image_receipt() 模擬
    OCR 完成 → _finalize_multimodal_bundle_and_push() 真正呼叫
    _run_product_retrieval_with_name_variants()），最終卡片必須顯示官方
    canonical 品名／字號，同時 OCR 觀察到的原始候選文字仍然被保留在
    Analysis Context（不是被官方名稱蓋掉、憑空消失）。
    """
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "run_product_retrieval", _realistic_run_product_retrieval)
    monkeypatch.setattr(
        main, "run_universal_product_identity_resolution",
        lambda candidates, brand_hint=None: {"status": "not_found"},
    )

    pipeline_result = {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "img.jpg"},
        "tool_stage": {
            "tool_name": "image_tool", "tool_result": {},
            "analysis_text": "台糖 青蓮 台糖 精選魚油 膠囊 Choice Fish Oil Cheery mind EPA DHA ω-3 台灣糖業股份有限公司",
        },
        "combined_semantic_result": {
            "label_information": {
                "product_name": "精選魚油膠囊（精選魚油膠囊）",
                "brand_name": "台糖（台糖）",
                "manufacturer": "台灣糖業股份有限公司",
                "active_or_key_ingredients": ["魚油"],
            },
            "entities": {
                "products": ["精選魚油膠囊（精選魚油膠囊）", "Choice Fish Oil（精選魚油）"],
                "brands": ["台糖（台糖）"],
            },
            "claims": [],
        },
        "product_retrieval_stage": {
            "status": "not_found", "source": None, "product": None, "attempted_sources": [],
        },
    }
    main._handle_multimodal_image_receipt("u-defect-a2", pipeline_result)
    bundle = pmb.get_active_bundle_for_owner("u-defect-a2")
    assert bundle is not None

    main._finalize_multimodal_bundle_and_push("u-defect-a2", bundle["bundle_id"], "product_query")

    combined_text = " ".join(_flex_text(item[-1]) if item[0] == "flex" else item[1] for item in push_sent)
    assert "台糖精選魚油膠囊" in combined_text
    assert "衛署健食規字第000003號" in combined_text

    recent_context = main._get_recent_analysis_context("u-defect-a2")
    assert recent_context is not None
    # OCR／package 觀察文字仍然分開保留，不是被官方 canonical 名稱蓋掉。
    assert recent_context.get("semantic_product_name") == "精選魚油膠囊（精選魚油膠囊）"
    assert recent_context.get("semantic_brand_name") == "台糖（台糖）"


# ---------------------------------------------------------------------------
# DEFECT B — Multi-Image Evidence Readiness。
# ---------------------------------------------------------------------------

def _clear_gummy_pipeline_result(user_id: str) -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "front.jpg"},
        "tool_stage": {
            "tool_name": "image_tool", "tool_result": {},
            "analysis_text": "グミサプリ 鉄 營養標示 成分 每日建議食用4粒 鐵22mg 膠原蛋白500mg",
        },
        "combined_semantic_result": {
            "label_information": {
                "product_name": "グミサプリ 鉄",
                "active_or_key_ingredients": ["鐵", "膠原蛋白"],
                "usage": "每日建議食用4粒",
            },
            "entities": {"products": ["グミサプリ 鉄"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }


def _insufficient_gummy_pipeline_result(reason: str = "文字模糊") -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "back.jpg"},
        "tool_stage": {
            "tool_name": "image_tool",
            "tool_result": {
                "visual_domain_hint": {"domain": "supplement_or_food", "reason": reason},
            },
            "analysis_text": "グミサプリ",
        },
        "combined_semantic_result": {
            "label_information": {"product_name": "グミサプリ 鉄"},
            "entities": {"products": ["グミサプリ 鉄"]},
            "claims": [],
        },
        "product_retrieval_stage": {"status": "skipped", "source": None, "product": None, "attempted_sources": []},
    }


def _ikea_pipeline_result() -> dict:
    return {
        "pipeline": {"input_type": "image"},
        "original_input": {"image_path": "ikea.jpg"},
        "tool_stage": {"tool_name": "image_tool", "tool_result": {}, "analysis_text": "IKEA ADILS leg"},
        "combined_semantic_result": {
            "label_information": {
                "brand_name": "IKEA", "product_name": "ADILS leg",
                "ingredients": [], "active_or_key_ingredients": [], "usage": None, "warnings": [],
            },
            "entities": {"products": ["ADILS leg"], "brands": ["IKEA"]},
            "claims": [],
        },
    }


def test_defect_b_case1_clear_supplement_image_is_usable_product_evidence(monkeypatch):
    """CASE B-1：清楚的保健食品照片 → 正常 Pending Bundle，維持既有
    「已收到第 1 張照片」collection 體驗，不受本輪新增狀態影響。"""
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))

    main._handle_multimodal_image_receipt("u-b1", _clear_gummy_pipeline_result("u-b1"))
    bundle = pmb.get_active_bundle_for_owner("u-b1")
    assert bundle is not None
    assert bundle["items"][0]["processing_status"] == "ready"
    assert bundle["items"][0]["domain_state"] == "supplement_or_food"
    assert any(kind == "flex" for kind, *_ in push_sent), "usable evidence 應該照常收到收件 Flex"
    assert not any("部分標示不足以可靠辨識" in text for item in push_sent if item[0] == "text" for text in [item[1]])


def test_defect_b_case2_blurred_supplement_is_product_related_insufficient_not_non_domain(monkeypatch):
    """CASE B-2：Vision 認得出是保健食品但文字模糊 → product_related_
    insufficient，不得說成「無法確認是不是產品包裝」，也不得被排除出
    bundle（不是 non-domain）。"""
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))

    main._handle_multimodal_image_receipt("u-b2", _insufficient_gummy_pipeline_result("文字模糊"))
    bundle = pmb.get_active_bundle_for_owner("u-b2")
    assert bundle is not None, "product_related_insufficient 不得被排除，必須保留在 bundle 裡"
    assert bundle["items"][0]["processing_status"] == "ready"
    assert bundle["items"][0]["domain_state"] == "product_related_insufficient"

    texts = [text for item in push_sent if item[0] == "text" for text in [item[1]]]
    assert any("部分標示不足以可靠辨識" in t for t in texts)
    assert not any("無法確認這是不是產品包裝" in t for t in texts)


def test_defect_b_case3_cropped_key_area_uses_general_wording_not_hardcoded_blur(monkeypatch):
    """CASE B-3：關鍵區域被裁切（不是模糊）也要落到同一個
    product_related_insufficient 狀態，且措辭不得武斷宣稱「模糊」——目前
    沒有可靠訊號可以判斷確切原因時，一律用通用措辭。"""
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))

    main._handle_multimodal_image_receipt("u-b3", _insufficient_gummy_pipeline_result("成分表被裁切、只看到一半"))
    bundle = pmb.get_active_bundle_for_owner("u-b3")
    assert bundle["items"][0]["domain_state"] == "product_related_insufficient"
    texts = [text for item in push_sent if item[0] == "text" for text in [item[1]]]
    assert any("部分標示不足以可靠辨識" in t for t in texts)
    # 通用措辭本身允許提到裁切／模糊／反光等「可能」原因，但不得武斷寫死
    # 只有「模糊」一種可能。
    assert any("裁切" in t for t in texts)


def test_defect_b_case4_one_usable_one_insufficient_same_bundle_no_contradiction(monkeypatch):
    """CASE B-4：同一個 bundle 收到 1 張可用 + 1 張證據不足的照片——
    到達張數＝2，但 ready 通知必須誠實反映實際證據狀態，不能同時出現
    「資訊不足／請補拍」與「2張照片已整理完成」這種互相矛盾的終態敘述。
    """
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))

    main._handle_multimodal_image_receipt("u-b4", _clear_gummy_pipeline_result("u-b4"))
    main._handle_multimodal_image_receipt("u-b4", _insufficient_gummy_pipeline_result("文字模糊"))

    bundle = pmb.get_active_bundle_for_owner("u-b4")
    assert bundle is not None
    assert len(bundle["items"]) == 2
    domain_states = {item["domain_state"] for item in bundle["items"]}
    assert domain_states == {"supplement_or_food", "product_related_insufficient"}

    # _handle_multimodal_image_receipt() 是測試便利函式，不會像真正背景
    # 工作一樣在 finally 區塊觸發 ready 檢查，這裡比照既有慣例手動呼叫一次
    # （見 main._run_image_analysis_and_push() 的 finally: 呼叫）。
    main._maybe_auto_start_or_notify_ready("u-b4", bundle)

    texts = [text for item in push_sent if item[0] == "text" for text in [item[1]]]
    combined = "\n".join(texts)

    # 不得同時出現「已整理完成」與「部分標示不足以可靠辨識」被講成互相
    # 矛盾的終態——已整理完成的措辭必須改口，誠實反映還有照片需要補拍。
    assert "已收到 2 張照片，其中部分內容還需要補拍" in combined
    assert "2 張照片已整理完成，可以按上方「開始分析」。" not in combined
    # 個別照片本身的訊息仍然各自正確：一張是收件確認，一張是證據不足提示。
    assert any("部分標示不足以可靠辨識" in t for t in texts)


def test_defect_b_case4_ready_text_helper_contract_directly():
    """補充單元測試：直接驗證 build_multimodal_ready_text() 本身的
    insufficient_evidence_count 參數化行為，不必每次都跑完整 bundle 流程。
    """
    assert templates.build_multimodal_ready_text(2, 0, 0) == (
        "✅ 2 張照片已整理完成，可以按上方「開始分析」。"
    )
    insufficient_text = templates.build_multimodal_ready_text(2, 0, 1)
    assert "已整理完成" not in insufficient_text
    assert "還需要補拍" in insufficient_text
    assert "開始分析" in insufficient_text


def test_defect_b_case5_pomme_ikea_non_domain_regression_preserved(monkeypatch):
    """CASE B-5：既有 IKEA 非領域排除必須完全不受本輪新增狀態影響——
    IKEA 沒有 visual_domain_hint，has_identity 為 True 但沒有食品證據，
    仍然是 GENERAL_NON_HEALTH_PRODUCT（排除），不會變成
    product_related_insufficient。"""
    push_sent: list = []
    monkeypatch.setattr(main, "push_text", lambda uid, text: push_sent.append(("text", text)))
    monkeypatch.setattr(main, "push_flex", lambda uid, alt, flex: push_sent.append(("flex", alt, flex)))
    monkeypatch.setattr(main, "run_product_retrieval", lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("非領域圖片不得執行 Product Retrieval")
    ))

    main._handle_multimodal_image_receipt("u-b5", _ikea_pipeline_result())
    assert pmb.get_active_bundle_for_owner("u-b5") is None
    texts = [text for item in push_sent if item[0] == "text" for text in [item[1]]]
    assert any("這張照片看起來不是保健食品、食品包裝或相關標示" in t for t in texts)
    assert not any("部分標示不足以可靠辨識" in t for t in texts)


def test_defect_b_resolver_unit_distinguishes_three_states():
    """B1 單元層級補充：同一份沒有 OCR 關鍵字/結構化證據的 label_information，
    只靠 visual_domain_hint 決定落在哪一種狀態——三態邏輯本身的直接驗證。
    """
    label_information = {"product_name": "グミサプリ 鉄"}
    entities = {"products": ["グミサプリ 鉄"]}

    # usable_product_evidence：OCR 關鍵字命中。
    assert main._resolve_image_domain_state(
        label_information, entities, "營養標示 成分 每日建議食用4粒", None
    ) == main.IMAGE_DOMAIN_SUPPLEMENT_OR_FOOD

    # product_related_but_insufficient：Vision 判斷是產品，但文字證據不足。
    assert main._resolve_image_domain_state(
        label_information, entities, "グミサプリ",
        visual_domain_hint={"domain": "supplement_or_food", "reason": "文字模糊"},
    ) == main.IMAGE_DOMAIN_PRODUCT_RELATED_INSUFFICIENT

    # non_domain：Vision 明確判斷不是保健食品/食品（IKEA／POMME 案例）。
    assert main._resolve_image_domain_state(
        {"brand_name": "IKEA", "product_name": "ADILS leg"}, {"brands": ["IKEA"]}, "IKEA ADILS leg",
        visual_domain_hint=None,
    ) == main.IMAGE_DOMAIN_GENERAL_NON_HEALTH_PRODUCT
