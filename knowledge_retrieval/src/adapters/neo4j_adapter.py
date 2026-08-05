from neo4j import GraphDatabase

import difflib
import os
import re

# 已知品牌別名（口語品牌 ↔ 官方登記全銜）。
# 「大研生醫」↔「大研生醫國際股份有限公司」為真實案例：使用者口語只會說
# 「大研生醫」，但官方登記全銜是「大研生醫國際股份有限公司」，兩者必須視為同一品牌。
KNOWN_BRAND_ALIASES: list[set[str]] = [
    {"大研生醫", "大研生醫國際股份有限公司"},
]

# 健康食品許可證字號格式：與 supabase_adapter.py／tfda_adapter.py 的同名函式
# 保持一致邏輯（本專案 adapter 之間不互相 import，是既有慣例）。
_HEALTH_FOOD_PERMIT_PATTERN = re.compile(r"^(衛部|衛署)健食(?:規)?字第[A-Za-z0-9\-]+號$")


def _extract_health_food_permit_number(value) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().replace("　", "")
    text = re.sub(r"\s+", "", text)
    if _HEALTH_FOOD_PERMIT_PATTERN.match(text):
        return text
    return None


def _name_similarity(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _normalize_brand_text(value: str | None) -> str:
    if not value:
        return ""
    return value.strip().lower()


def _brand_matches(candidate_applicant: str | None, requested_brand: str | None) -> bool:
    """判斷候選產品的申請商（applicant）是否等同於使用者指定的品牌。

    規則跟 supabase_adapter.py／tfda_adapter.py 的 _brand_matches 一致：沒指定
    品牌就不過濾；有指定品牌時，必須完全相同（忽略頭尾空白與大小寫）或透過既有
    別名表判定為同一品牌，否則一律視為不符，不可以用「子字串包含」這種模糊方式
    判斷口語品牌與公司全銜是同一家公司。
    """
    if not requested_brand:
        return True
    if not candidate_applicant:
        return False

    normalized_candidate = _normalize_brand_text(candidate_applicant)
    normalized_requested = _normalize_brand_text(requested_brand)
    if not normalized_candidate or not normalized_requested:
        return False
    if normalized_candidate == normalized_requested:
        return True

    for alias_group in KNOWN_BRAND_ALIASES:
        normalized_group = {_normalize_brand_text(alias) for alias in alias_group}
        if normalized_candidate in normalized_group and normalized_requested in normalized_group:
            return True

    return False


class Neo4jAdapter:
    def __init__(self):
        uri = os.getenv("NEO4J_URI")
        # 注意：Neo4j Aura 下載的憑證檔案裡叫做 NEO4J_USERNAME，不是 NEO4J_USER。
        # 這裡原本讀錯變數名稱，導致 .env 明明有設定，available 卻永遠是 False。
        user = os.getenv("NEO4J_USERNAME")
        password = os.getenv("NEO4J_PASSWORD")
        self.available = False
        self.driver = None
        if uri and user and password:
            try:
                self.driver = GraphDatabase.driver(uri, auth=(user, password))
                self.driver.verify_connectivity()
                self.available = True
                print("[Neo4j] Connected")
            except Exception as e:
                print("[Neo4j] Connection Failed")
                print(e)

    def find_interactions(
        self,
        subjects: list[str],
        objects: list[str] | None = None,
        predicates: list[str] | None = None,
        max_results: int = 20,
        debug: bool = False,
    ) -> list[dict]:
        raise NotImplementedError(
            "Neo4j adapter is reserved for the next phase."
        )

    def find_product(
        self,
        brand_name,
        product_name,
        max_results=5,
        debug=False
    ):
        if not self.available:
            raise ConnectionError("Neo4j 未連線")

        # 品名比品牌更具辨識度：真實 Product 節點的品牌／申請商欄位是 applicant
        # （完整法人全銜），跟口語品牌常常對不起來，所以資料庫端的查詢優先用
        # 品名撈候選；若同時指定品牌，還要再用 _brand_matches() 嚴格核對申請商
        # 是否相符，不符合就要排除，避免把不同公司的相似產品誤判成同一款。
        if product_name:
            query = """
            MATCH (p:Product)
            WHERE p.name CONTAINS $product
            RETURN p
            LIMIT $limit
            """
            # 品名＋品牌都有指定時，先多撈一些候選，再用 _brand_matches() 核對，
            # 避免真正符合品牌的那筆資料剛好被 max_results 截斷在撈取範圍之外。
            fetch_limit = max(max_results * 5, 20) if brand_name else max_results
            with self.driver.session() as session:
                result = session.run(query, product=product_name, limit=fetch_limit)
                candidates = [record["p"] for record in result]

            if brand_name:
                candidates = [row for row in candidates if _brand_matches(row.get("applicant"), brand_name)]

            if debug:
                print(f"[DEBUG][Neo4jAdapter] find_product 候選 {len(candidates)} 筆（品名={product_name!r}, 品牌={brand_name!r}）")

            return [self._build_product_dict(node) for node in candidates[:max_results]]

        if brand_name:
            query = """
            MATCH (p:Product)
            WHERE p.applicant CONTAINS $brand
            RETURN p
            LIMIT $limit
            """
            with self.driver.session() as session:
                result = session.run(query, brand=brand_name, limit=max_results)
                nodes = [record["p"] for record in result]
            return [self._build_product_dict(node) for node in nodes]

        return []

    @staticmethod
    def _build_product_dict(node) -> dict:
        """把 Neo4j Product 節點統一整理成跟 Supabase／TFDA adapter 一致的
        plain dict 格式（node 本身是 neo4j.graph.Node，不是 dict 的子類別；
        report_agent.py 原本的 `isinstance(found_product, dict)` 防呆會把
        Node 物件整個當成空字典丟棄，等同於 Neo4j 命中的資料完全遺失，
        這裡統一轉成 dict 順便修正這個問題）。

        重要：真實 Neo4j Product 節點的 category 屬性值只有「衛署健食字」
        「衛署健食規字」這兩種（已用 `MATCH (p:Product) RETURN p.category`
        對全部 561 筆節點驗證過），代表的是許可審查法源類別，不是保健功效，
        因此對應到 permit_review_type，approved_health_claim_categories／
        approved_health_claim_text 一律固定為空，除非未來 Neo4j 節點新增
        名稱明確、來源可追溯的保健功效屬性，否則不得由這裡生成任何官方核准
        功效資料。
        """
        name = node.get("name")
        applicant = node.get("applicant")
        license_no = node.get("license_no")
        return {
            "product_name": name,
            "brand_name": applicant,
            "manufacturer": applicant,
            "license_no": license_no,
            "ingredients": [],
            "source_table": "neo4j_product_graph",
            # 保留原始屬性名稱，避免破壞既有依賴這兩個 key 的呼叫端／測試。
            "applicant": applicant,
            "category": node.get("category"),
            "health_food_permit_number": _extract_health_food_permit_number(license_no),
            "permit_review_type": node.get("category"),
            "approved_health_claim_categories": [],
            "approved_health_claim_text": "",
            "record_source": "neo4j",
            "matched_product_name": name,
            "matched_applicant": applicant,
        }

    # -----------------------------------------------------------------
    # 同品牌近似品名候選搜尋（ingredient_query confirmation_required 流程專用）
    #
    # 只有在既有嚴格查詢 find_product() 已經查無資料時才會呼叫這裡；品牌一律
    # 用 _brand_matches()（完全相同或既有別名表）嚴格核對，不同品牌不得成為
    # 候選；品名則放寬為「相似度排序」。
    # -----------------------------------------------------------------

    def find_similar_by_brand(
        self,
        brand_name: str | None,
        product_name: str | None,
        max_results: int = 3,
        debug: bool = False,
    ) -> list[dict]:
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not brand_name:
            return []

        query = """
        MATCH (p:Product)
        RETURN p
        LIMIT $limit
        """
        with self.driver.session() as session:
            result = session.run(query, limit=200)
            all_nodes = [record["p"] for record in result]

        ranked: list[tuple[float, dict]] = []
        for node in all_nodes:
            applicant = node.get("applicant")
            if not _brand_matches(applicant, brand_name):
                continue
            name = node.get("name")
            ranked.append(
                (
                    _name_similarity(product_name, name),
                    {
                        "name": name,
                        "brand_or_applicant": applicant,
                        "source": "neo4j",
                        "stable_id": f"neo4j:{node.get('license_no')}",
                    },
                )
            )

        ranked.sort(key=lambda item: item[0], reverse=True)
        results = [candidate for _, candidate in ranked[:max_results]]
        if debug:
            print(f"[DEBUG][Neo4jAdapter] find_similar_by_brand 候選 {len(results)} 筆（品牌={brand_name!r}）")
        return results

    def get_by_stable_id(self, opaque_id: str):
        """依 find_similar_by_brand() 產生的 stable_id（扣掉來源前綴後的部分，
        也就是 license_no）精確取得單一產品節點。
        """
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not opaque_id:
            return None

        query = """
        MATCH (p:Product)
        WHERE p.license_no = $license_no
        RETURN p
        LIMIT 1
        """
        with self.driver.session() as session:
            result = session.run(query, license_no=opaque_id)
            rows = [record["p"] for record in result]
        return self._build_product_dict(rows[0]) if rows else None

    # -----------------------------------------------------------------
    # 精確產品成分補查專用（ingredient_query 的
    # retrieve_exact_product_ingredient_enrichment()）：只有在身分已經嚴格
    # 比對通過（健康食品許可證字號完全相同，或品名＋申請商都完全相同）時
    # 才會呼叫這裡，回傳這個 Product 節點透過
    # (Product)-[:CONTAINS]->(Ingredient) 關係找到的成分名稱。
    #
    # find_product()／find_similar_by_brand()／_build_product_dict() 完全不
    # 受影響，仍然固定回傳 ingredients=[]：一般的相似／子字串搜尋結果身分
    # 不夠確定，不應該對每一筆候選都額外做關係查詢；只有這個精確查詢方法
    # 才會真的讀取 CONTAINS 關係。
    # -----------------------------------------------------------------

    def get_exact_product_with_ingredients(
        self,
        license_no: str | None = None,
        product_name: str | None = None,
        applicant: str | None = None,
    ) -> dict | None:
        if not self.available:
            raise ConnectionError("Neo4j 未連線")
        if not license_no and not (product_name and applicant):
            return None

        if license_no:
            query = """
            MATCH (p:Product)
            WHERE p.license_no = $license_no
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p AS product, collect(DISTINCT i.name) AS ingredient_names
            LIMIT 1
            """
            params = {"license_no": license_no}
        else:
            query = """
            MATCH (p:Product)
            WHERE p.name = $product_name AND p.applicant = $applicant
            OPTIONAL MATCH (p)-[:CONTAINS]->(i:Ingredient)
            RETURN p AS product, collect(DISTINCT i.name) AS ingredient_names
            LIMIT 1
            """
            params = {"product_name": product_name, "applicant": applicant}

        with self.driver.session() as session:
            result = session.run(query, **params)
            rows = list(result)

        if not rows:
            return None

        record = rows[0]
        product_node = record["product"]
        ingredient_names = [name for name in (record["ingredient_names"] or []) if name]

        name = product_node.get("name")
        applicant_value = product_node.get("applicant")
        license_value = product_node.get("license_no")
        return {
            "product_name": name,
            "matched_product_name": name,
            "matched_applicant": applicant_value,
            "brand_name": applicant_value,
            "license_no": license_value,
            "health_food_permit_number": _extract_health_food_permit_number(license_value),
            "ingredients": ingredient_names,
            "source_url": product_node.get("url"),
            "record_source": "neo4j",
            "ingredient_data_scope": "knowledge_graph_related_ingredients",
        }
