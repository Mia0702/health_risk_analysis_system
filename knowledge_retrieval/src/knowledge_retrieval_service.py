from __future__ import annotations

from datetime import datetime
import logging
from typing import Callable

from config.settings import OUTPUT_DIR
from .adapters.local_csv_adapter import LocalCsvAdapter
from .adapters.neo4j_adapter import Neo4jAdapter
from .adapters.pgvector_adapter import PgVectorAdapter
from .adapters.supabase_adapter import SupabaseAdapter
from .adapters.tfda_adapter import TfdaAdapter
from .interaction_checker import check_interactions, _severity_for_interaction
from .query_builder import normalize_semantic_input
from .result_formatter import build_knowledge_result

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
LOGGER = logging.getLogger(__name__)


def _embed_rag_query(question: str, model: str, dimensions: int) -> list[float]:
    from openai import OpenAI

    response = OpenAI().embeddings.create(
        model=model,
        dimensions=dimensions,
        input=question,
    )
    vectors = [item.embedding for item in response.data]
    if len(vectors) != 1 or len(vectors[0]) != dimensions:
        raise ValueError("Embedding response count or dimensions are invalid")
    return vectors[0]


def _rag_evidence_for_query(
    question: str,
    *,
    adapter: PgVectorAdapter | None = None,
    embed_query: Callable[[str, str, int], list[float]] | None = None,
    allow_synthetic: bool = False,
) -> dict:
    if not question.strip():
        return {"status": "no_evidence", "evidence": []}
    rag_adapter = adapter or PgVectorAdapter()
    if not rag_adapter.available:
        error = getattr(rag_adapter, "initialization_error", None)
        return {
            "status": "unavailable",
            "evidence": [],
            "error_type": type(error).__name__ if error else "ConnectionError",
        }
    try:
        embedding = (embed_query or _embed_rag_query)(
            question, rag_adapter.embedding_model, rag_adapter.embedding_dimensions
        )
        result = retrieve_rag_chunks(
            embedding,
            embedding_model=rag_adapter.embedding_model,
            adapter=rag_adapter,
            allow_synthetic=allow_synthetic,
        )
    except Exception as exc:
        LOGGER.warning("PGVector retrieval unavailable (%s)", type(exc).__name__)
        return {"status": "unavailable", "evidence": [], "error_type": type(exc).__name__}
    if result.get("status") == "unavailable":
        return {
            "status": "unavailable",
            "evidence": [],
            "error_type": result.get("error_type", "ConnectionError"),
        }
    evidence = []
    for match in result.get("matches", []):
        metadata = match.get("document_metadata") or match.get("metadata") or {}
        evidence.append(
            {
                "document_id": match.get("document_id"),
                "document_title": match.get("document_title") or match.get("title"),
                "chunk_text": match.get("chunk_text") or match.get("content"),
                "similarity": match.get("similarity"),
                "source_type": match.get("source_type"),
                "source_url": match.get("source_url") or match.get("source_uri"),
                "source_identifier": match.get("source_identifier")
                or metadata.get("source_identifier")
                or match.get("external_id"),
                "country_code": match.get("country_code"),
                "review_status": match.get("review_status"),
                "visibility": match.get("visibility"),
                "is_synthetic": bool(match.get("is_synthetic", False)),
            }
        )
    return {"status": "available" if evidence else "no_evidence", "evidence": evidence}


def find_profile_relevant_interactions(subjects: list[str], profile_items: list[str]) -> list[dict]:
    """LINE 個人化安全設定檔專用：查詢「本次查詢的產品／成分」與「使用者先前
    在個人化設定檔中已確認使用的項目」之間，資料庫中是否存在已知的交互作用。

    這是獨立於本次訊息 interaction context 判定之外的查詢，純粹供個人化提醒
    使用，不影響、也不取代 interaction_checker.check_interactions() 原本的
    potential/assessed/confirmed 判定（那是依「本次訊息內容」判定，這裡查的
    是「本次查詢產品」與「設定檔既有項目」的搭配，兩者資料來源不同）。
    """
    if not subjects or not profile_items:
        return []
    try:
        adapter = LocalCsvAdapter()
        interactions = adapter.find_interactions(subjects=subjects, objects=profile_items)
        for interaction in interactions:
            interaction["severity"] = _severity_for_interaction(interaction)
        return interactions
    except Exception:
        return []


def _select_adapter(adapter_name: str):
    if adapter_name == "local_csv":
        return LocalCsvAdapter()
    if adapter_name == "neo4j":
        return Neo4jAdapter()
    raise ValueError(f"Unsupported adapter_name: {adapter_name}")


def retrieve_health_interactions(
    extracted_information: dict,
    adapter_name: str = "local_csv",
    save_outputs: bool = True,
    debug: bool = False,
    include_rag: bool = True,
    allow_synthetic_rag: bool = False,
    rag_adapter: PgVectorAdapter | None = None,
    rag_embed_query: Callable[[str, str, int], list[float]] | None = None,
) -> dict:
    try:
        normalized_input = normalize_semantic_input(extracted_information)
        adapter = _select_adapter(adapter_name)
        result_data = check_interactions(normalized_input, adapter=adapter, debug=debug)
        result = build_knowledge_result(
            query=result_data["query"],
            interaction_results=result_data["interaction_results"],
            potential_interactions=result_data.get("potential_interactions"),
            assessed_interactions=result_data.get("assessed_interactions"),
            confirmed_interactions=result_data.get("confirmed_interactions"),
            interaction_context_status=result_data.get("interaction_context_status"),
            interaction_risk_scope=result_data.get("interaction_risk_scope"),
            user_mentioned_items=result_data.get("user_mentioned_items"),
            confirmed_user_items=result_data.get("confirmed_user_items"),
            negated_user_items=result_data.get("negated_user_items"),
            requested_pair_items=result_data.get("requested_pair_items"),
        )

        if include_rag:
            result["rag_evidence"] = _rag_evidence_for_query(
                normalized_input.get("raw_text", ""),
                adapter=rag_adapter,
                embed_query=rag_embed_query,
                allow_synthetic=allow_synthetic_rag,
            )

        if save_outputs:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_path = OUTPUT_DIR / f"{timestamp}_knowledge_retrieval_result.json"
            with output_path.open("w", encoding="utf-8") as stream:
                import json

                json.dump(result, stream, ensure_ascii=False, indent=2)
            result["output_file"] = str(output_path)

        return result
    except FileNotFoundError as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval data source is unavailable. The pipeline can continue, but interaction results are incomplete."
            ],
        }
    except NotImplementedError as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval adapter is not available in this version."
            ],
        }
    except Exception as exc:
        return {
            "status": "failed",
            "knowledge_status": "unavailable",
            "error": {
                "stage": "knowledge_retrieval",
                "message": str(exc),
            },
            "warnings": [
                "Knowledge Retrieval failed unexpectedly. The pipeline can continue without knowledge results."
            ],
        }


def _debug_log_product_search(source: str, brand_name, product_name, outcome: str) -> None:
    banner = "=" * 26
    print(
        f"\n{banner}\n【{source} Search】\n{banner}\n"
        f"查詢品牌：{brand_name}\n查詢產品：{product_name}\n查詢結果：{outcome}\n"
    )


def retrieve_product_info(
    brand_name: str | None,
    product_name: str | None,
    save_outputs: bool = True,
    debug: bool = False,
) -> dict:
    """依查詢優先順序取得產品資訊：Neo4j Product → Neo4j SupplementProduct → TFDA 官方開放資料。

    這是「Retriever」層，必須排在 LLM 整理答案之前執行，且找不到就要誠實回報，
    不能讓呼叫端誤以為 LLM 整理出來的內容是「查證過官方資料庫」的結果。

    Neo4j Product Retrieval Phase 1：舊 Supabase info_health_food／
    food_registration_records_* 表不再作為正式產品資料來源（該表已知會發生
    PGRST205「資料表不存在」錯誤），改由 Neo4j 的 Product（健康食品許可資料）
    與 SupplementProduct（錠狀／膠囊食品查驗登記）取代，這兩種節點都已在
    唯讀盤點中確認實際存在且可查詢。SupabaseAdapter 本身不刪除（仍供其他
    既有流程使用），只是這裡不再呼叫它。

    Neo4j 兩種節點都查無資料時，不能直接回「查無資料」，要先改查 TFDA
    （衛福部食品藥物管理署）官方開放資料集，這是本地快取的政府公開資料，
    不需要另外的連線帳密。只有三個來源都查無資料，才誠實回報
    「Neo4j、TFDA 皆未收錄」，並附上可再查證的建議，不能就這樣結束。

    重要：「連線失敗」跟「有連線但查無資料」是兩種不同的狀況，不可以混在一起講成
    「尚未連接」，否則明明資料庫已經連上、只是這次沒查到，也會被誤報成「沒接資料庫」，
    讓人誤以為是連線設定的問題，浪費時間排查錯的方向；「查詢過程本身發生錯誤」
    （例如 Neo4j 連線中斷）又是第三種狀況，同樣不可以混為一談，且絕對不能讓
    例外往外逃逸、中斷整條 pipeline（見 research_pipeline_service.py 的
    P0 graceful degradation：這裡屬於更內層的第二道防線）。
    """
    query = {"brand_name": brand_name, "product_name": product_name}
    attempted_sources: list[str] = []
    any_source_connected = False

    def _select_found_or_ambiguous(matches: list[dict], source_key: str) -> dict | None:
        """Professor Release Round B.2.9 Task A（Rule 2）：完全沒有
        brand_name 陪同、且這次查詢回傳一筆以上候選、卻沒有唯一一筆
        product_name 完全相符（正規化後）時，不得直接 candidates[0]→found
        ——這種情況通常代表 product_name 其實是泛用詞彙（例如「魚油」），
        字串部分比對／模糊比對到多筆完全不相關的商業產品，若直接採用第一筆，
        等於替使用者「選」了一個他從未問過的具體商品。

        只在沒有品牌陪同時才收緊，因為品牌陪同的查詢（例如「威望」+「魚油」）
        已經有額外的辨識線索，交由既有 adapter 的品牌比對邏輯處理，不在這裡
        重複判斷；只有唯一一筆候選、或找得到唯一一筆完全相符名稱的候選，
        仍照既有行為回傳 found，不影響任何既有的精確查詢情境（例如「威望
        身寶寧」）。
        """
        if not matches:
            return None
        if len(matches) == 1 or brand_name:
            return {
                "status": "found",
                "source": source_key,
                "product": matches[0],
                "candidates": matches,
                "query": query,
                "attempted_sources": attempted_sources + [source_key],
            }
        normalized_query = _normalize_identity_text(product_name)
        exact_matches = [
            m for m in matches
            if _normalize_identity_text(
                m.get("matched_product_name")
                or m.get("product_name")
                or m.get("name_zh")
                or m.get("name_en")
                or m.get("中文品名")
            )
            == normalized_query
        ] if normalized_query else []
        if len(exact_matches) == 1:
            return {
                "status": "found",
                "source": source_key,
                "product": exact_matches[0],
                "candidates": matches,
                "query": query,
                "attempted_sources": attempted_sources + [source_key],
            }
        return {
            "status": "confirmation_required",
            "source": source_key,
            "product": None,
            "candidates": matches,
            "query": query,
            "attempted_sources": attempted_sources + [source_key],
            "message": (
                f"查到 {len(matches)} 筆與「{product_name}」相關的候選產品，"
                "但沒有品牌資訊可以進一步確認是哪一項，無法直接判定為單一商品。"
            ),
        }

    if not brand_name and not product_name:
        return {
            "status": "skipped",
            "source": None,
            "product": None,
            "query": query,
            "attempted_sources": attempted_sources,
            "message": "本次未從輸入內容中辨識出品牌或產品名稱，略過產品資料庫查詢。",
        }

    # Priority 1：Neo4j Product（健康食品許可資料）
    try:
        neo4j_adapter = Neo4jAdapter()
        if neo4j_adapter.available:
            any_source_connected = True
            matches = neo4j_adapter.find_health_food_product(brand_name, product_name, debug=debug)
            _debug_log_product_search("Neo4j Product", brand_name, product_name, f"已連線，找到 {len(matches)} 筆資料")
            selected = _select_found_or_ambiguous(matches, "neo4j_product")
            if selected:
                return selected
            attempted_sources.append("neo4j_product(connected_no_match)")
        else:
            attempted_sources.append("neo4j_product(not_connected)")
            _debug_log_product_search("Neo4j Product", brand_name, product_name, "尚未連接（無 NEO4J_URI/NEO4J_USERNAME/NEO4J_PASSWORD，或連線失敗）")
    except Exception as exc:
        # 不得只 catch NotImplementedError：查詢過程本身發生的任何錯誤
        # （連線中斷、Cypher 執行失敗等）都必須安全降級，不能讓整條
        # pipeline crash。
        attempted_sources.append("neo4j_product(error)")
        _debug_log_product_search("Neo4j Product", brand_name, product_name, f"查詢發生錯誤：{exc}")

    # Priority 2：Neo4j SupplementProduct（錠狀／膠囊食品查驗登記）
    try:
        neo4j_adapter = Neo4jAdapter()
        if neo4j_adapter.available:
            any_source_connected = True
            matches = neo4j_adapter.find_supplement_product(brand_name, product_name, debug=debug)
            _debug_log_product_search("Neo4j SupplementProduct", brand_name, product_name, f"已連線，找到 {len(matches)} 筆資料")
            selected = _select_found_or_ambiguous(matches, "neo4j_supplement_product")
            if selected:
                return selected
            attempted_sources.append("neo4j_supplement_product(connected_no_match)")
        else:
            attempted_sources.append("neo4j_supplement_product(not_connected)")
            _debug_log_product_search("Neo4j SupplementProduct", brand_name, product_name, "尚未連接（無 NEO4J_URI/NEO4J_USERNAME/NEO4J_PASSWORD，或連線失敗）")
    except Exception as exc:
        attempted_sources.append("neo4j_supplement_product(error)")
        _debug_log_product_search("Neo4j SupplementProduct", brand_name, product_name, f"查詢發生錯誤：{exc}")

    # Priority 3：TFDA 官方開放資料（Neo4j Product／SupplementProduct 都查無資料才會查到這裡）。
    _debug_log_product_search(
        "TFDA", brand_name, product_name, "Neo4j Product／SupplementProduct 皆未收錄，改查 TFDA 官方開放資料"
    )
    try:
        tfda_adapter = TfdaAdapter()
        if tfda_adapter.available:
            any_source_connected = True
            matches = tfda_adapter.find_product(brand_name, product_name, debug=debug)
            _debug_log_product_search("TFDA", brand_name, product_name, f"已連線，找到 {len(matches)} 筆資料")
            selected = _select_found_or_ambiguous(matches, "tfda")
            if selected:
                return selected
            attempted_sources.append("tfda(connected_no_match)")
        else:
            attempted_sources.append("tfda(not_connected)")
            _debug_log_product_search("TFDA", brand_name, product_name, "本地快取無法使用（下載失敗且無舊快取）")
    except Exception as exc:
        attempted_sources.append("tfda(not_connected)")
        _debug_log_product_search("TFDA", brand_name, product_name, f"查詢失敗：{exc}")

    if any_source_connected:
        result = {
            "status": "not_found",
            "source": None,
            "product": None,
            "query": query,
            "attempted_sources": attempted_sources,
            "message": (
                "已依序查詢 Neo4j 知識圖譜（健康食品許可資料／錠狀膠囊食品查驗登記）與 TFDA 官方開放資料，"
                "目前官方與資料庫皆未收錄這項產品。"
                "建議：(1) 至衛生福利部食品藥物管理署官網（https://consumer.fda.gov.tw）自行查詢核可字號；"
                "(2) 直接查看產品包裝上的許可證字號與廠商資訊；(3) 若剛好是新核可或未登記的產品，"
                "建議聯繫廠商索取相關證明文件。"
            ),
        }
    else:
        result = {
            "status": "unavailable",
            "source": None,
            "product": None,
            "query": query,
            "attempted_sources": attempted_sources,
            "message": "Neo4j 與 TFDA 本次皆無法連線查詢，暫時無法查證官方產品資訊。",
        }

    if save_outputs:
        import json

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = OUTPUT_DIR / f"{timestamp}_product_retrieval_result.json"
        with output_path.open("w", encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
        result["output_file"] = str(output_path)

    return result


# ---------------------------------------------------------------------------
# Release Candidate R1 Section 6-13：Universal Product Verification 專用的
# 精確、別名感知產品身分解析，取代 product-name-only 情境下舊版可能因為
# GPT 拆字（brand／product 分離）或缺乏 alias 查詢而誤判 not_found 的行為。
#
# 只供新的 Universal Router（product-name-only → Product Verification）路徑
# 呼叫，不影響、也不取代 retrieve_product_info()／extract_brand_and_product()
# 本身，ingredient_query／registration_query／effect_query 等既有意圖繼續
# 使用原本的查詢路徑，行為完全不變。
# ---------------------------------------------------------------------------

import re as _re

_LICENSE_LIKE_PATTERNS = (
    _re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$"),
    _re.compile(r"^\d{6,}$"),
)


def _looks_like_license_no(text: str) -> bool:
    stripped = (text or "").strip()
    return any(pattern.match(stripped) for pattern in _LICENSE_LIKE_PATTERNS)


def _universal_found_result(product: dict, match_type: str, query: dict, candidates: list[dict] | None = None) -> dict:
    return {
        "status": "found",
        "source": "neo4j_universal",
        "product": product,
        "match_type": match_type,
        "candidates": candidates or [product],
        "query": query,
        "attempted_sources": ["neo4j_universal"],
    }


def resolve_product_identity_universal(
    candidates: list[str] | None,
    brand_hint: str | None = None,
    debug: bool = False,
) -> dict:
    """Section 10-12：依序嘗試 Tier 1（許可證字號精確比對）→ Tier 2/3
    （原始／語意萃取候選逐一與 Product.name／SupplementProduct.name_zh／
    name_en 做 NFKC 正規化後的精確比對，不帶品牌條件，避免品牌否決掉本來
    已經精確相符的名稱）→ Tier 4（name_aliases 精確比對）→ Tier 5b（Defect
    A：OCR Superstring Recovery——候選文字是官方品名的雜訊超集合，例如
    OCR 把品牌全銜／贈品文字黏在品名前後時，反向嚴格比對是否唯一包住某筆
    官方品名）→ Tier 6（既有 retrieve_product_info() 的保守 CONTAINS 查詢，
    brand_name 固定為 None，只有唯一候選才視為 found）→ Tier 7（多筆精確
    相符→confirmation_required，品牌只能用來在多筆精確相符時輔助縮小範圍，
    縮小後仍非唯一就維持 confirmation_required，不做 matches[0]）→ Tier 8
    （not_found）。

    candidates 應該依 Section 9 的優先順序（原始使用者文字／
    label_information.product_name／entities.products／語意萃取候選／
    multimodal product_name_alternates）排列，這裡本身不做候選來源判斷，
    只負責比對；每個候選都會 NFKC 正規化＋去重後才查詢，display 用途仍
    由呼叫端自行保留原始文字。
    """
    seen_norm: set[str] = set()
    cleaned_candidates: list[str] = []
    for candidate in candidates or []:
        if not isinstance(candidate, str):
            continue
        text = candidate.strip()
        if not text:
            continue
        norm = _normalize_identity_text(text)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        cleaned_candidates.append(text)

    query = {"candidates": cleaned_candidates, "brand_hint": brand_hint}

    if not cleaned_candidates:
        return {
            "status": "skipped",
            "source": None,
            "product": None,
            "match_type": None,
            "candidates": [],
            "query": query,
            "message": "本次未從輸入內容中辨識出可查詢的產品名稱候選，略過產品資料庫查詢。",
        }

    try:
        adapter = Neo4jAdapter()
    except Exception as exc:
        return {
            "status": "unavailable", "source": None, "product": None, "match_type": None,
            "candidates": [], "query": query, "message": f"Neo4j 無法初始化：{exc}",
        }
    if not adapter.available:
        return {
            "status": "unavailable", "source": None, "product": None, "match_type": None,
            "candidates": [], "query": query, "message": "Neo4j 本次無法連線查詢，暫時無法查證官方產品資訊。",
        }

    # Tier 1：許可證／登記字號精確比對。
    for candidate in cleaned_candidates:
        if not _looks_like_license_no(candidate):
            continue
        try:
            matches = adapter.find_by_exact_license_no(candidate, debug=debug)
        except Exception as exc:
            if debug:
                print(f"[resolve_product_identity_universal] 字號查詢失敗：{exc}")
            matches = []
        if len(matches) == 1:
            return _universal_found_result(matches[0], "license_exact", query)
        if len(matches) > 1:
            return {
                "status": "confirmation_required", "source": "neo4j_universal", "product": None,
                "match_type": None, "candidates": matches, "query": query,
                "message": f"查到 {len(matches)} 筆與字號「{candidate}」相關的官方紀錄，還不能確定是哪一項。",
            }

    # Tier 2/3/5：逐一候選與 Product.name／SupplementProduct.name_zh／
    # name_en 做精確比對（不帶品牌條件）。
    exact_matches: list[tuple[dict, str]] = []
    seen_identity_keys: set[tuple] = set()

    def _add_exact(product: dict, match_type: str) -> None:
        key = (product.get("record_source"), product.get("license_no"), product.get("matched_product_name") or product.get("product_name"))
        if key in seen_identity_keys:
            return
        seen_identity_keys.add(key)
        exact_matches.append((product, match_type))

    for candidate in cleaned_candidates:
        norm_candidate = _normalize_identity_text(candidate)
        if not norm_candidate:
            continue
        try:
            hf_candidates = adapter.find_health_food_candidates_for_exact_match(candidate, debug=debug)
        except Exception:
            hf_candidates = []
        for product in hf_candidates:
            name = product.get("matched_product_name") or product.get("product_name")
            if _normalize_identity_text(name) == norm_candidate:
                _add_exact(product, "name_exact")

        try:
            sp_candidates = adapter.find_supplement_candidates_for_exact_match(candidate, debug=debug)
        except Exception:
            sp_candidates = []
        for product in sp_candidates:
            if _normalize_identity_text(product.get("name_zh")) == norm_candidate:
                _add_exact(product, "name_exact")
            elif _normalize_identity_text(product.get("name_en")) == norm_candidate:
                _add_exact(product, "english_name_exact")

    # Tier 4：name_aliases 精確比對（只有 Tier 2/3/5 完全沒有結果時才查，
    # 別名節點數量很小，唯讀盤點顯示 Product=11／SupplementProduct=5）。
    if not exact_matches:
        try:
            alias_candidates = (
                adapter.find_health_food_products_with_aliases(debug=debug)
                + adapter.find_supplement_products_with_aliases(debug=debug)
            )
        except Exception:
            alias_candidates = []
        for candidate in cleaned_candidates:
            norm_candidate = _normalize_identity_text(candidate)
            if not norm_candidate:
                continue
            for product in alias_candidates:
                aliases = product.get("name_aliases") or []
                if any(_normalize_identity_text(alias) == norm_candidate for alias in aliases):
                    _add_exact(product, "alias_exact")

    if len(exact_matches) == 1:
        product, match_type = exact_matches[0]
        return _universal_found_result(product, match_type, query)

    if len(exact_matches) > 1:
        # Section 10：品牌只能是輔助訊號，只有在精確相符仍非唯一時才用它
        # 縮小範圍；縮小後仍非唯一，維持 confirmation_required，不做
        # matches[0]。
        if brand_hint:
            norm_brand = _normalize_identity_text(brand_hint)
            narrowed = [
                (product, match_type) for product, match_type in exact_matches
                if norm_brand and _normalize_identity_text(product.get("applicant")) == norm_brand
            ]
            if len(narrowed) == 1:
                product, match_type = narrowed[0]
                return _universal_found_result(product, match_type, query)
        return {
            "status": "confirmation_required", "source": "neo4j_universal", "product": None,
            "match_type": None, "candidates": [product for product, _ in exact_matches], "query": query,
            "message": f"查到 {len(exact_matches)} 筆可能相符的官方紀錄，還不能確定是哪一項。",
        }

    # Tier 5b：OCR Superstring Recovery——Defect A：語意萃取／OCR 有時會把
    # 品牌全銜、贈品文字或其他裝飾文字跟官方品名黏在一起（真實案例：官方
    # 品名「台糖精選魚油膠囊」，OCR 候選卻是「青蓮 台糖 精選魚油 膠囊」），
    # 導致候選文字本身「比官方品名還長、還雜」，Tier 2/3（p.name CONTAINS
    # candidate，要求 DB 品名包住候選文字）與 Tier 6 的既有 CONTAINS 查詢
    # 天生查不到，回報 not_found——這是圖片產品身分辨識問題，不是資料庫
    # 沒有收錄這項產品。
    #
    # 這裡反過來：先用候選文字拆出的個別片段（不是完整候選字串本身）當
    # 查詢字串，沿用既有 find_health_food_candidates_for_exact_match()／
    # find_supplement_candidates_for_exact_match()（跟 Tier 2/3 完全同一套
    # CONTAINS 查詢，不新增 Cypher、不建立第二套比對引擎）撈出可能相關的
    # 候選官方紀錄池，再回到 Python 層用 NFKC 正規化後的嚴格反向包含關係
    # （官方品名必須完整、原樣出現在候選文字裡）驗證，不是片段模糊比對。
    # 官方品名正規化後長度太短（例如單一個字）不採信，避免通用字在任何
    # 雜訊文字裡都「碰巧」被包住。唯一一筆通過驗證才自動採用；多筆通過
    # 驗證時，比照 Tier 7 只能用品牌輔助縮小，縮小後仍非唯一就維持
    # confirmation_required，不做 matches[0]。
    superstring_matches: list[tuple[dict, str]] = []
    superstring_seen_keys: set[tuple] = set()

    def _add_superstring(product: dict, match_type: str) -> None:
        key = (product.get("record_source"), product.get("license_no"), product.get("matched_product_name") or product.get("product_name"))
        if key in superstring_seen_keys:
            return
        superstring_seen_keys.add(key)
        superstring_matches.append((product, match_type))

    for candidate in cleaned_candidates:
        norm_candidate = _normalize_identity_text(candidate)
        if not norm_candidate:
            continue
        tokens = _tokenize_for_superstring_recovery(candidate)
        if len(tokens) < 2:
            # 只有一個片段時，候選文字本身就是一個完整詞彙，Tier 2/3 的
            # forward CONTAINS 已經足以涵蓋，這裡不需要重複查詢。
            continue
        pooled_products: list[dict] = []
        for token in tokens:
            try:
                pooled_products.extend(
                    adapter.find_health_food_candidates_for_exact_match(token, debug=debug)
                )
            except Exception:
                pass
            try:
                pooled_products.extend(
                    adapter.find_supplement_candidates_for_exact_match(token, debug=debug)
                )
            except Exception:
                pass
        for product in pooled_products:
            for name in (
                product.get("matched_product_name") or product.get("product_name"),
                product.get("name_zh"),
                product.get("name_en"),
            ):
                norm_name = _normalize_identity_text(name)
                if norm_name and len(norm_name) >= 4 and norm_name in norm_candidate:
                    _add_superstring(product, "ocr_superstring")

    if len(superstring_matches) == 1:
        product, match_type = superstring_matches[0]
        return _universal_found_result(product, match_type, query)

    if len(superstring_matches) > 1:
        if brand_hint:
            norm_brand = _normalize_identity_text(brand_hint)
            narrowed = [
                (product, match_type) for product, match_type in superstring_matches
                if norm_brand and _normalize_identity_text(product.get("applicant")) == norm_brand
            ]
            if len(narrowed) == 1:
                product, match_type = narrowed[0]
                return _universal_found_result(product, match_type, query)
        return {
            "status": "confirmation_required", "source": "neo4j_universal", "product": None,
            "match_type": None, "candidates": [product for product, _ in superstring_matches], "query": query,
            "message": f"查到 {len(superstring_matches)} 筆可能相符的官方紀錄（品名可能被其他文字包住），還不能確定是哪一項。",
        }

    # Tier 6：既有保守 CONTAINS 查詢（brand_name 固定為 None，避免品牌
    # 否決；只有唯一候選才視為 found，沿用 retrieve_product_info() 既有的
    # _select_found_or_ambiguous() 安全網，不在這裡重複實作）。
    for candidate in cleaned_candidates:
        variant_result = retrieve_product_info(brand_name=None, product_name=candidate, save_outputs=False, debug=debug)
        status = variant_result.get("status")
        if status == "found":
            return _universal_found_result(
                variant_result.get("product") or {}, "name_variant", query,
                candidates=variant_result.get("candidates"),
            )
        if status == "confirmation_required":
            return {
                "status": "confirmation_required", "source": variant_result.get("source"), "product": None,
                "match_type": None, "candidates": variant_result.get("candidates") or [], "query": query,
                "message": variant_result.get("message"),
            }

    return {
        "status": "not_found",
        "source": None,
        "product": None,
        "match_type": None,
        "candidates": [],
        "query": query,
        "message": (
            "已依序查詢 Neo4j 知識圖譜（健康食品許可資料／錠狀膠囊食品查驗登記，"
            "含官方登記別名）與保守查詢，目前官方與資料庫皆未收錄這項產品。"
            "這不代表產品違法或不安全，它可能是一般食品、海外產品、其他法規類別，"
            "或資料名稱不同。"
        ),
    }


# ---------------------------------------------------------------------------
# ingredient_query 同品牌近似產品候選流程專用（confirmation_required）
#
# 只有在 retrieve_product_info() 既有的嚴格查詢已經回傳 not_found／unavailable
# 時才會被呼叫（由呼叫端自行判斷是否要啟動，這裡不重複執行嚴格查詢，也不改變
# Supabase → Neo4j → TFDA 的既有查詢順序與 retrieve_product_info() 本身）。
# ---------------------------------------------------------------------------

def find_similar_brand_candidates(
    brand_name: str | None,
    product_name: str | None,
    max_results: int = 3,
    debug: bool = False,
) -> dict:
    """依既有查詢優先順序（Supabase → Neo4j → TFDA），找出「品牌相符（完全相同
    或既有別名表）、品名僅相似」的候選產品，供使用者確認。第一個查得到候選的
    來源即採用，不跨來源合併候選（維持與 retrieve_product_info() 一致的
    「找到就用，不再往下查」精神）。

    沒有品牌時，不同品牌無法排除，不可以任意配對品名，因此直接回傳 skipped。
    """
    if not brand_name:
        return {"status": "skipped", "source": None, "candidates": []}

    # 注意：這裡故意在函式內才組出 (名稱, 類別) 對照，而不是放在模組層級的常數，
    # 這樣測試用 monkeypatch 替換 SupabaseAdapter／Neo4jAdapter／TfdaAdapter 時
    # 才會真的生效（模組層級常數會在匯入當下就把類別物件寫死，monkeypatch 換不到）。
    for source_name, AdapterCls in (
        ("supabase", SupabaseAdapter),
        ("neo4j", Neo4jAdapter),
        ("tfda", TfdaAdapter),
    ):
        try:
            adapter = AdapterCls()
            if not adapter.available:
                continue
            candidates = adapter.find_similar_by_brand(
                brand_name=brand_name, product_name=product_name, max_results=max_results, debug=debug
            )
        except Exception as exc:
            print(f"[find_similar_brand_candidates] {source_name} 查詢失敗：{exc}")
            continue
        if candidates:
            return {"status": "found", "source": source_name, "candidates": candidates}

    return {"status": "not_found", "source": None, "candidates": []}


# ---------------------------------------------------------------------------
# ingredient_query 專用：已透過 stable_id 精確確認產品身分、但該筆紀錄自己
# 沒有 verified_ingredients 時的「同一產品身分」成分補充查詢。
#
# 不得呼叫 retrieve_product_info()／run_product_retrieval()：那條鏈路是
# Supabase → Neo4j → TFDA「第一個找到就停止、不跨來源合併」，Supabase 的
# info_health_food 表本來就沒有 ingredients 欄位，一旦 Supabase 先找到（即使
# 沒有成分），Neo4j／TFDA 就永遠沒有機會被查詢，即使它們確實握有這項產品的
# 成分關聯資料（見唯讀根因稽核：TFDA 保健功效相關成分、Neo4j CONTAINS
# Ingredient 關係）。這裡改成分別、獨立查詢 TFDA 與 Neo4j，兩者都會被嘗試，
# 不會因為某一個來源「找到但沒有成分」就跳過另一個來源。
# ---------------------------------------------------------------------------


def _normalize_identity_text(value) -> str:
    """身分比對專用的正規化：只用於嚴格比對（完全相同才算符合），不是模糊
    比對。跟 line_demo_app/report_agent.py 的 _normalize_dedupe_text() 邏輯
    一致（NFKC、去除常見標點、收攏空白、轉小寫），但 adapter／service 層
    之間不互相 import，是既有慣例，因此在這裡獨立實作一份。
    """
    import re
    import unicodedata

    if not value:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r"[®™©·・、，,。.\-_/\\|()（）\[\]【】\"'　]+", "", text)
    text = re.sub(r"\s+", "", text)
    return text.strip().lower()


def _tokenize_for_superstring_recovery(text: str) -> list[str]:
    """Defect A（Tier 5b）：把可能混有品牌全銜／贈品／裝飾文字的 OCR 候選
    文字，依常見分隔符號拆成片段，供既有 CONTAINS 查詢反過來找出「候選
    文字裡有沒有包住某個官方品名」的可能對象。純粹拆字，不做任何品牌／
    產品判斷，不 hardcode 任何特定字詞或產品。長度 1 的片段（單一字元）
    對 CONTAINS 查詢而言雜訊太大，予以排除。
    """
    import re as _re

    pieces = _re.split(r"[\s　,，、。.\-_/\\|()（）\[\]【】\"'·・®™©]+", text or "")
    return [piece for piece in pieces if len(piece) >= 2]


def _tfda_exact_lookup(
    permit_number: str | None, product_name: str | None, applicant: str | None, debug: bool
) -> dict:
    """獨立查詢 TFDA 官方資料快取，嚴格身分比對：優先用許可證字號完全相同
    （直接用既有 get_by_stable_id()，字號本身就是唯一鍵，不需要另外比對品名
    ／申請商）；沒有許可證字號時，才允許用「品名＋申請商都完全相同」比對，
    不得只比對品名或只比對申請商。
    """
    try:
        adapter = TfdaAdapter()
    except Exception as exc:
        return {"status": "failed", "product": None, "match_basis": None, "error": str(exc)}

    if not adapter.available:
        return {"status": "not_connected", "product": None, "match_basis": None}

    try:
        if permit_number:
            product = adapter.get_by_stable_id(permit_number)
            if product:
                return {"status": "found", "product": product, "match_basis": "permit_number"}

        if product_name and applicant:
            normalized_name = _normalize_identity_text(product_name)
            normalized_applicant = _normalize_identity_text(applicant)
            candidates = adapter.find_product(
                brand_name=applicant, product_name=product_name, max_results=10, debug=debug
            )
            for candidate in candidates:
                candidate_name = candidate.get("matched_product_name") or candidate.get("product_name")
                candidate_applicant = candidate.get("matched_applicant") or candidate.get("brand_name")
                if (
                    _normalize_identity_text(candidate_name) == normalized_name
                    and _normalize_identity_text(candidate_applicant) == normalized_applicant
                ):
                    return {"status": "found", "product": candidate, "match_basis": "exact_name_applicant"}

        return {"status": "not_found", "product": None, "match_basis": None}
    except Exception as exc:
        return {"status": "failed", "product": None, "match_basis": None, "error": str(exc)}


def _neo4j_exact_lookup(
    permit_number: str | None, product_name: str | None, applicant: str | None
) -> dict:
    """獨立查詢 Neo4j 產品知識圖譜，嚴格身分比對規則與 TFDA 相同（許可證字號
    優先，其次品名＋申請商都完全相同）。只有身分嚴格比對通過的 Product
    節點，才可以使用它 CONTAINS 的 Ingredient 節點（見
    Neo4jAdapter.get_exact_product_with_ingredients()）。
    """
    try:
        adapter = Neo4jAdapter()
    except Exception as exc:
        return {"status": "failed", "product": None, "match_basis": None, "error": str(exc)}

    if not adapter.available:
        return {"status": "not_connected", "product": None, "match_basis": None}

    try:
        product = None
        match_basis = None
        if permit_number:
            product = adapter.get_exact_product_with_ingredients(license_no=permit_number)
            if product:
                match_basis = "permit_number"
        if product is None and product_name and applicant:
            product = adapter.get_exact_product_with_ingredients(
                product_name=product_name, applicant=applicant
            )
            if product:
                match_basis = "exact_name_applicant"

        if product:
            return {"status": "found", "product": product, "match_basis": match_basis}
        return {"status": "not_found", "product": None, "match_basis": None}
    except Exception as exc:
        return {"status": "failed", "product": None, "match_basis": None, "error": str(exc)}


def retrieve_exact_product_ingredient_enrichment(
    permit_number: str | None,
    product_name: str,
    applicant: str | None,
    debug: bool = False,
) -> dict:
    """已透過 stable_id 精確確認產品身分、但該筆紀錄自己沒有 verified_
    ingredients 時的「同一產品身分」成分補充查詢（規則見呼叫端
    main.py 的 _attach_ingredient_enrichment()）。

    - 不呼叫 retrieve_product_info()／run_product_retrieval()。
    - 不是「第一個找到就停止」：TFDA 與 Neo4j 一定都會被嘗試，各自的查詢
      結果都會保留在 source_results，不會因為某一個來源「找到但沒有成分」
      就跳過另一個來源。
    - 身分比對嚴格：許可證字號完全相同優先；沒有許可證字號時，才允許用
      「品名＋申請商都完全相同」；不得使用同申請商但品名不同、同品牌、
      部分相似等寬鬆條件。
    - 兩個來源都找到同一產品時，優先顯示 TFDA（官方公開資料，含量範圍更
      完整），Neo4j 視為補充佐證，不直接把 Neo4j 的成分名稱疊加進使用者
      看到的成分清單，避免 DHA／DHA（二十二碳六烯酸）這種重複顯示。
    """
    sources_attempted: list[str] = []

    sources_attempted.append("tfda")
    tfda_result = _tfda_exact_lookup(permit_number, product_name, applicant, debug)

    sources_attempted.append("neo4j")
    neo4j_result = _neo4j_exact_lookup(permit_number, product_name, applicant)

    source_results = {"tfda": tfda_result, "neo4j": neo4j_result}

    if tfda_result["status"] == "found":
        selected_source = "tfda"
        selected_product = tfda_result["product"]
        match_basis = tfda_result["match_basis"]
        status = "found"
    elif neo4j_result["status"] == "found":
        selected_source = "neo4j"
        selected_product = neo4j_result["product"]
        match_basis = neo4j_result["match_basis"]
        status = "found"
    else:
        selected_source = None
        selected_product = None
        match_basis = None
        # 「查無資料」跟「查詢失敗」是兩種不同狀態：任一來源真的因為連線／
        # 執行錯誤而失敗，且沒有任何來源找到資料，就必須誠實回報失敗，
        # 不能算成查無資料。
        if any(result["status"] == "failed" for result in source_results.values()):
            status = "failed"
        else:
            status = "not_found"

    return {
        "status": status,
        "selected_source": selected_source,
        "match_basis": match_basis,
        "product": selected_product,
        "sources_attempted": sources_attempted,
        "source_results": source_results,
    }


# ---------------------------------------------------------------------------
# Phase 2：Neo4j Ingredient → HAS_EFFECT → Effect Retrieval（effect_query 專用）
# ---------------------------------------------------------------------------

INGREDIENT_EFFECT_SOURCE_NAME = "neo4j_ingredient_effect"


def retrieve_ingredient_effects(ingredient_name: str | None, debug: bool = False) -> dict:
    """查詢某個成分目前知識圖譜收錄的「相關作用」（(:Ingredient)-[:HAS_EFFECT]->
    (:Effect)）。回傳穩定的 structured result，status 明確區分：

    - "found"：Ingredient 找到且至少有一個 HAS_EFFECT 關聯。
    - "not_found"：Ingredient 不存在，或存在但沒有任何 HAS_EFFECT 關聯
      （兩者對使用者呈現同一句「尚未找到足夠資料」，這裡不特別區分）。
    - "unavailable"：Neo4j 本次無法連線／查詢過程發生錯誤，不得跟 not_found
      混為一談（見 Phase 2 需求：source unavailable ≠ not_found）。

    不得在沒有真實 source/provenance 欄位時自行捏造 source_url／dataset id／
    official source／evidence level。Professor Release A2 唯讀盤點確認
    HAS_EFFECT 關係上實際存在 source_type／source_url 屬性，但多數筆數是空
    字串（沿用 build_has_effect.py 匯入 功效.csv 時未逐筆附來源的既有狀態），
    只有少數（例如手動補充的 web_research 項目）有真實值；find_ingredient_effects()
    已經把每筆關係自己的 source_type／source_url 一併帶出（見
    adapters/neo4j_adapter.py），呼叫端（report_agent.py）依此決定顯示保守
    或真實來源文案，不得對所有 Effect 都寫死同一句來源說明。這裡的
    source="neo4j_ingredient_effect" 仍是整體查詢技術來源標籤，不是官方核准
    依據。
    """
    query_ingredient = (ingredient_name or "").strip() or None
    base_result = {
        "query_ingredient": query_ingredient,
        "matched_ingredient_name": None,
        "effects": [],
        "effect_count": 0,
        "source": INGREDIENT_EFFECT_SOURCE_NAME,
    }

    if not query_ingredient:
        return {**base_result, "status": "not_found"}

    try:
        adapter = Neo4jAdapter()
        if not adapter.available:
            return {**base_result, "status": "unavailable"}
        match = adapter.find_ingredient_effects(query_ingredient, debug=debug)
    except Exception as exc:
        if debug:
            print(f"[retrieve_ingredient_effects] 查詢發生錯誤：{exc}")
        return {**base_result, "status": "unavailable"}

    if not match or not match.get("effects"):
        return {**base_result, "status": "not_found"}

    effects = match["effects"]
    return {
        **base_result,
        "status": "found",
        "matched_ingredient_name": match.get("matched_ingredient_name"),
        "effects": effects,
        "effect_count": len(effects),
    }


def find_product_by_stable_id(stable_id: str | None, debug: bool = False) -> dict | None:
    """使用者從候選清單確認某一項產品後，依 stable_id（find_similar_brand_candidates
    產生）精確取得該產品的完整資料，用來產生成分報告。stable_id 格式固定為
    "{來源}:{該來源專用的識別資訊}"，只依前綴分派給對應的 Adapter，不做任何
    模糊比對。
    """
    if not stable_id or ":" not in stable_id:
        return None

    source_name, _, opaque_id = stable_id.partition(":")
    # 同上，在函式內查表而不是用模組層級常數，確保測試用 monkeypatch 換掉
    # SupabaseAdapter／Neo4jAdapter／TfdaAdapter 時能真的生效。
    AdapterCls = {
        "supabase": SupabaseAdapter,
        "neo4j": Neo4jAdapter,
        "tfda": TfdaAdapter,
    }.get(source_name)
    if AdapterCls is None:
        return None

    try:
        adapter = AdapterCls()
        if not adapter.available:
            return None
        return adapter.get_by_stable_id(opaque_id)
    except Exception as exc:
        print(f"[find_product_by_stable_id] {source_name} 查詢失敗：{exc}")
        return None


# ---------------------------------------------------------------------------
# Answer-First, Compact UX Patch Task L：語音 registration_query STT 誤聽
# 候選建議
# ---------------------------------------------------------------------------


def suggest_registration_candidate(heard_name: str | None, debug: bool = False) -> dict:
    """只在既有嚴格查詢與既有完整品名 fallback 都查無資料時，main.py 才會
    呼叫這裡。候選一律來自 Neo4jAdapter.find_registration_candidates_by_similarity()
    實際查到的 Product／SupplementProduct 節點，不使用 LLM 猜測產品名稱；
    查詢過程發生任何錯誤都安全降級為 unavailable，不得讓例外往外逃逸。
    """
    heard_name = (heard_name or "").strip()
    base_result = {"heard_name": heard_name or None, "candidate": None}
    if not heard_name:
        return {**base_result, "status": "not_found"}

    try:
        adapter = Neo4jAdapter()
        if not adapter.available:
            return {**base_result, "status": "unavailable"}
        candidates = adapter.find_registration_candidates_by_similarity(heard_name, max_results=1, debug=debug)
    except Exception as exc:
        if debug:
            print(f"[suggest_registration_candidate] 查詢發生錯誤：{exc}")
        return {**base_result, "status": "unavailable"}

    if not candidates:
        return {**base_result, "status": "not_found"}

    return {**base_result, "status": "found", "candidate": candidates[0]}


def retrieve_rag_chunks(
    query_embedding: list[float] | None,
    *,
    source_types: list[str] | None = None,
    country_codes: list[str] | None = None,
    match_threshold: float | None = None,
    match_count: int | None = None,
    embedding_model: str | None = None,
    adapter: PgVectorAdapter | None = None,
    allow_synthetic: bool = False,
) -> dict:
    """Retrieve approved long-form evidence without changing product query flows."""
    rag_adapter = adapter or PgVectorAdapter()
    return rag_adapter.search_chunks(
        query_embedding,
        source_types=source_types,
        country_codes=country_codes,
        match_threshold=match_threshold,
        match_count=match_count,
        embedding_model=embedding_model,
        allow_synthetic=allow_synthetic,
    )
