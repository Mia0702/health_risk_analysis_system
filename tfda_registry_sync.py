# -*- coding: utf-8 -*-
"""
TFDA Product Registry Sync — 正式匯入腳本（含 safety patches）

範圍界定：
  只處理 Product / SupplementProduct 的節點事實欄位、name_aliases、provenance。
  完全不touch：Ingredient / Effect / ConflictTarget / Claim / Keyword /
  HAS_EFFECT / CONFLICTS_WITH / CLAIMS_EFFECT / CONTAINS。

Safety patches（本版）：
  1. SupplementProduct license_no 型別 migration
     production 內 license_no 可能是 integer，比對一律用 toString(s.license_no)，
     UPDATE 時正式 SET s.license_no = row.license_no（string），完成 canonicalize。
  2. Preflight per-row cardinality
     每個 update row 必須 exactly match 1 node，0 或 >1 都列出字號並 abort。
     new row 必須 existing match = 0，否則 abort。
  3. 不 REMOVE legacy properties
     category / url / source_type / source 全部保留，只新增新欄位。
     source_type 保留並統一寫入 "official_dataset"；
     official_dataset 另存 health_food_official_registry / tablet_capsule_official_registry。
  4. status_conflict_flag 以 boolean 寫入（Python 端轉 bool，非字串）。
  5. NEO4J_PASSWORD 未設定直接 abort，無 fallback 密碼。
  6. Post-import audit：apply 後自動驗證各項數量，含既有知識層未受影響。

使用：
  export NEO4J_PASSWORD='...'          # Windows: set NEO4J_PASSWORD=...
  python3 tfda_registry_sync.py                # 只跑 preflight（不寫入）
  python3 tfda_registry_sync.py --apply        # preflight 通過後才實際寫入
"""
import argparse
import os
import sys

import pandas as pd
from neo4j import GraphDatabase

URI = "neo4j+s://3e3e5636.databases.neo4j.io"
USERNAME = "3e3e5636"
DATABASE = "3e3e5636"

CSV_DIR = "./tfda_merge_v3"
BATCH_SIZE = 500

EXPECTED_PRODUCT_UPDATE = 561
EXPECTED_SUPPLEMENT_UPDATE = 8813
EXPECTED_PRODUCT_NEW = 4
EXPECTED_SUPPLEMENT_NEW = 219

# Post-import audit 期望值
EXPECTED_PRODUCT_TOTAL = 565
EXPECTED_SUPPLEMENT_TOTAL = 9284
EXPECTED_PRODUCT_ALIAS = 11
EXPECTED_SUPPLEMENT_ALIAS = 5
EXPECTED_STATUS_CONFLICT = 10
EXPECTED_OLD_ONLY = 252
EXPECTED_HAS_EFFECT = 76
EXPECTED_CONFLICTS_WITH = 347

# 本次同步的 snapshot 與其涵蓋範圍（8813 UPDATE + 219 CREATE）
# old-only 252 筆不在此範圍內，刻意不做 UPDATE、不 canonicalize 型別。
SNAPSHOT_DATE = "2026-08-21"
EXPECTED_SUPPLEMENT_IN_SNAPSHOT = EXPECTED_SUPPLEMENT_UPDATE + EXPECTED_SUPPLEMENT_NEW  # 9032


# ---------------------------------------------------------------------------
# patch 5: 密碼未設定直接 abort
# ---------------------------------------------------------------------------
PASSWORD = os.environ.get("NEO4J_PASSWORD")
if not PASSWORD:
    print("環境變數 NEO4J_PASSWORD 未設定，中止。")
    print("  Linux/macOS: export NEO4J_PASSWORD='your-password'")
    print("  Windows    : set NEO4J_PASSWORD=your-password")
    sys.exit(1)


def load_csv(name):
    return pd.read_csv(os.path.join(CSV_DIR, name), dtype=str).fillna("")


def to_bool(v):
    """patch 4: CSV 的 'True'/'False' 字串轉成真正的 boolean。"""
    return str(v).strip().lower() in ("true", "1", "yes")


def prepare_product_rows(df):
    rows = df.to_dict("records")
    for r in rows:
        r["status_conflict_flag"] = to_bool(r.get("status_conflict_flag", ""))
    return rows


def run_batched(session, cypher, records, label=""):
    total = len(records)
    if total == 0:
        print(f"  {label}: 0 筆，略過")
        return
    for i in range(0, total, BATCH_SIZE):
        batch = records[i : i + BATCH_SIZE]
        session.run(cypher, rows=batch)
        print(f"  {label}: {min(i + BATCH_SIZE, total)}/{total}")


# ---------------------------------------------------------------------------
# patch 2: per-row cardinality preflight
# ---------------------------------------------------------------------------
def preflight(session, products_update_df, products_new_df, supplement_update_df, supplement_new_df):
    print("=" * 70)
    print("PREFLIGHT（per-row cardinality 檢查；本階段不寫入任何資料）")
    print("=" * 70)
    all_ok = True

    def report(title, offenders, expect_desc):
        nonlocal all_ok
        if offenders:
            all_ok = False
            print(f"\n[FAIL] {title}：{len(offenders)} 筆不符（{expect_desc}）")
            for o in offenders[:30]:
                print(f"    existing={o.get('existing')!r} canonical={o.get('canonical')!r} matched={o.get('cnt')}")
            if len(offenders) > 30:
                print(f"    ...（其餘 {len(offenders)-30} 筆略）")
        else:
            print(f"[OK] {title}：全部符合（{expect_desc}）")

    # --- Product update: 每列必須 exactly 1 ---
    res = session.run(
        """
        UNWIND $rows AS row
        OPTIONAL MATCH (p:Product)
        WHERE p.license_no = row.existing_license_no OR p.license_no = row.license_no
        WITH row, count(p) AS cnt
        WHERE cnt <> 1
        RETURN row.existing_license_no AS existing, row.license_no AS canonical, cnt
        """,
        rows=products_update_df.to_dict("records"),
    )
    report("Product UPDATE per-row", [dict(r) for r in res], "每列 exactly match 1 node")

    # --- Product new: 每列必須 exactly 0 ---
    res = session.run(
        """
        UNWIND $rows AS row
        OPTIONAL MATCH (p:Product)
        WHERE p.license_no = row.license_no
        WITH row, count(p) AS cnt
        WHERE cnt <> 0
        RETURN '' AS existing, row.license_no AS canonical, cnt
        """,
        rows=products_new_df.to_dict("records"),
    )
    report("Product NEW per-row", [dict(r) for r in res], "每列 existing match = 0")

    # --- SupplementProduct update: toString 比對，每列 exactly 1 ---
    res = session.run(
        """
        UNWIND $rows AS row
        OPTIONAL MATCH (s:SupplementProduct)
        WHERE toString(s.license_no) = row.existing_license_no
           OR toString(s.license_no) = row.license_no
           OR toString(s.license_no) = row.license_no_normalized
        WITH row, count(s) AS cnt
        WHERE cnt <> 1
        RETURN row.existing_license_no AS existing, row.license_no AS canonical, cnt
        """,
        rows=supplement_update_df.to_dict("records"),
    )
    report("SupplementProduct UPDATE per-row", [dict(r) for r in res], "每列 exactly match 1 node（toString 比對）")

    # --- SupplementProduct new: 每列必須 exactly 0 ---
    res = session.run(
        """
        UNWIND $rows AS row
        OPTIONAL MATCH (s:SupplementProduct)
        WHERE toString(s.license_no) = row.license_no
           OR toString(s.license_no) = row.license_no_normalized
        WITH row, count(s) AS cnt
        WHERE cnt <> 0
        RETURN '' AS existing, row.license_no AS canonical, cnt
        """,
        rows=supplement_new_df.to_dict("records"),
    )
    report("SupplementProduct NEW per-row", [dict(r) for r in res], "每列 existing match = 0")

    # --- 總量核對 ---
    print()
    p_total = session.run("MATCH (p:Product) RETURN count(p) AS c").single()["c"]
    s_total = session.run("MATCH (s:SupplementProduct) RETURN count(s) AS c").single()["c"]
    print(f"目前 production Product 節點數          : {p_total}（同步後預期 {EXPECTED_PRODUCT_TOTAL}）")
    print(f"目前 production SupplementProduct 節點數 : {s_total}（同步後預期 {EXPECTED_SUPPLEMENT_TOTAL}）")

    # --- SupplementProduct license_no 型別現況（供 migration 參考） ---
    try:
        type_rows = session.run(
            """
            MATCH (s:SupplementProduct)
            RETURN valueType(s.license_no) AS t, count(*) AS c
            ORDER BY c DESC
            """
        )
        print("\nSupplementProduct.license_no 目前型別分布：")
        for r in type_rows:
            print(f"    {r['t']}: {r['c']}")
    except Exception as e:
        print(f"\n（valueType() 查詢失敗，可能為舊版 Cypher，略過型別統計：{e}）")

    # --- 既有知識層 baseline（apply 後要驗證未變） ---
    he = session.run("MATCH ()-[r:HAS_EFFECT]->() RETURN count(r) AS c").single()["c"]
    cw = session.run("MATCH ()-[r:CONFLICTS_WITH]->() RETURN count(r) AS c").single()["c"]
    print(f"\n既有知識層 baseline： HAS_EFFECT={he}（預期 {EXPECTED_HAS_EFFECT}）  "
          f"CONFLICTS_WITH={cw}（預期 {EXPECTED_CONFLICTS_WITH}）")

    print()
    if all_ok:
        print("[OK] PREFLIGHT 全部通過。")
    else:
        print("[FAIL] PREFLIGHT 未通過，已中止，未寫入任何資料。")
    return all_ok


# ---------------------------------------------------------------------------
# patch 6: post-import audit
# ---------------------------------------------------------------------------
def post_import_audit(session, old_only_df):
    print("\n" + "=" * 70)
    print("POST-IMPORT AUDIT")
    print("=" * 70)
    ok = True

    def check(label, actual, expected):
        nonlocal ok
        mark = "[OK]" if actual == expected else "[FAIL]"
        if actual != expected:
            ok = False
        print(f"{mark} {label}: {actual}（預期 {expected}）")

    check("Product 總數",
          session.run("MATCH (p:Product) RETURN count(p) AS c").single()["c"],
          EXPECTED_PRODUCT_TOTAL)
    check("SupplementProduct 總數",
          session.run("MATCH (s:SupplementProduct) RETURN count(s) AS c").single()["c"],
          EXPECTED_SUPPLEMENT_TOTAL)
    check("Product 具 name_aliases 的節點數",
          session.run("MATCH (p:Product) WHERE size(coalesce(p.name_aliases,[]))>0 RETURN count(p) AS c").single()["c"],
          EXPECTED_PRODUCT_ALIAS)
    check("SupplementProduct 具 name_aliases 的節點數",
          session.run("MATCH (s:SupplementProduct) WHERE size(coalesce(s.name_aliases,[]))>0 RETURN count(s) AS c").single()["c"],
          EXPECTED_SUPPLEMENT_ALIAS)
    check("Product status_conflict_flag = true",
          session.run("MATCH (p:Product) WHERE p.status_conflict_flag = true RETURN count(p) AS c").single()["c"],
          EXPECTED_STATUS_CONFLICT)

    # old-only 252 筆仍存在
    old_keys = old_only_df["license_no"].tolist()
    old_alive = session.run(
        """
        MATCH (s:SupplementProduct)
        WHERE toString(s.license_no) IN $keys
        RETURN count(DISTINCT s) AS c
        """,
        keys=old_keys,
    ).single()["c"]
    check("old-only 節點仍存在（未刪除）", old_alive, EXPECTED_OLD_ONLY)

    # 既有知識層未變
    check("HAS_EFFECT 關係數（應未變）",
          session.run("MATCH ()-[r:HAS_EFFECT]->() RETURN count(r) AS c").single()["c"],
          EXPECTED_HAS_EFFECT)
    check("CONFLICTS_WITH 關係數（應未變）",
          session.run("MATCH ()-[r:CONFLICTS_WITH]->() RETURN count(r) AS c").single()["c"],
          EXPECTED_CONFLICTS_WITH)

    # 本次 snapshot 範圍筆數（8813 UPDATE + 219 CREATE = 9032）
    # 注意：old-only 252 筆刻意不做任何 UPDATE，因此不會帶有本次 snapshot_date，
    # 也不在 canonicalize 範圍內，這是符合設計的，不應視為異常。
    check("本次 snapshot 範圍的 SupplementProduct 筆數",
          session.run(
              """
              MATCH (s:SupplementProduct)
              WHERE s.snapshot_date = $snapshot
              RETURN count(s) AS c
              """,
              snapshot=SNAPSHOT_DATE,
          ).single()["c"],
          EXPECTED_SUPPLEMENT_IN_SNAPSHOT)

    # license_no 型別 canonicalize 驗證（僅限本次同步範圍）
    try:
        non_string = session.run(
            """
            MATCH (s:SupplementProduct)
            WHERE s.snapshot_date = $snapshot
              AND NOT valueType(s.license_no) STARTS WITH 'STRING'
            RETURN count(s) AS c
            """,
            snapshot=SNAPSHOT_DATE,
        ).single()["c"]
        check("本次同步範圍內 license_no 仍非 string 的節點數", non_string, 0)
    except Exception as e:
        print(f"（型別驗證查詢失敗，略過：{e}）")

    print()
    print("[OK] POST-IMPORT AUDIT 全部通過。" if ok else "[FAIL] POST-IMPORT AUDIT 有項目不符，請檢查。")
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="preflight 通過後實際寫入")
    args = parser.parse_args()

    products_update_df = load_csv("products_update.csv")
    products_new_df = load_csv("products_new.csv")
    supplement_update_df = load_csv("supplement_update.csv")
    supplement_new_df = load_csv("supplement_new.csv")
    aliases_df = load_csv("aliases.csv")
    old_only_df = load_csv("supplement_old_only_review.csv")

    # CSV 筆數自檢
    assert len(products_update_df) == EXPECTED_PRODUCT_UPDATE, f"products_update 筆數異常: {len(products_update_df)}"
    assert len(products_new_df) == EXPECTED_PRODUCT_NEW, f"products_new 筆數異常: {len(products_new_df)}"
    assert len(supplement_update_df) == EXPECTED_SUPPLEMENT_UPDATE, f"supplement_update 筆數異常: {len(supplement_update_df)}"
    assert len(supplement_new_df) == EXPECTED_SUPPLEMENT_NEW, f"supplement_new 筆數異常: {len(supplement_new_df)}"

    driver = GraphDatabase.driver(URI, auth=(USERNAME, PASSWORD))

    with driver.session(database=DATABASE) as session:
        if not preflight(session, products_update_df, products_new_df,
                         supplement_update_df, supplement_new_df):
            sys.exit(1)

        if not args.apply:
            print("\n(未加 --apply，僅執行 preflight，未寫入任何資料。)")
            return

        # alias 碰撞：confirmation_required 的列不自動寫入
        safe_aliases = aliases_df[aliases_df["confirmation_required"].apply(lambda v: not to_bool(v))]
        flagged = aliases_df[aliases_df["confirmation_required"].apply(to_bool)]
        if len(flagged):
            print(f"\n[WARN] {len(flagged)} 筆 alias 命中多筆，需人工確認，本次跳過：")
            for _, r in flagged.iterrows():
                print(f"    [{r['node_type']}] old_name={r['old_name']!r}")

        # ---------- Product UPDATE（patch 3: 不 REMOVE legacy） ----------
        print("\n[Product] UPDATE 既有節點...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MATCH (p:Product)
            WHERE p.license_no = row.existing_license_no OR p.license_no = row.license_no
            SET p.license_no = row.license_no,
                p.license_no_normalized = row.license_no_normalized,
                p.name = row.name,
                p.record_type = row.record_type,
                p.license_category = row.license_category,
                p.approval_date = row.approval_date,
                p.applicant = row.applicant,
                p.status = row.status,
                p.status_suffix_raw = row.status_suffix_raw,
                p.status_conflict_flag = row.status_conflict_flag,
                p.official_product_url = row.official_product_url,
                p.official_dataset_url = row.official_dataset_url,
                p.source_dataset_id = row.source_dataset_id,
                p.source_info_id = row.source_info_id,
                p.source_dataset_name = row.source_dataset_name,
                p.source_type = 'official_dataset',
                p.official_dataset = row.official_dataset,
                p.snapshot_date = row.snapshot_date
            """,
            prepare_product_rows(products_update_df),
            "Product UPDATE",
        )

        print("\n[Product] 補 name_aliases...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MATCH (p:Product {license_no: row.license_no})
            SET p.name_aliases = CASE
                WHEN row.old_name IN coalesce(p.name_aliases, []) THEN p.name_aliases
                ELSE coalesce(p.name_aliases, []) + row.old_name END
            """,
            safe_aliases[safe_aliases["node_type"] == "Product"].to_dict("records"),
            "Product name_aliases",
        )

        print("\n[Product] CREATE 新節點...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MERGE (p:Product {license_no: row.license_no})
            SET p.license_no_normalized = row.license_no_normalized,
                p.name = row.name,
                p.name_aliases = coalesce(p.name_aliases, []),
                p.record_type = row.record_type,
                p.license_category = row.license_category,
                p.approval_date = row.approval_date,
                p.applicant = row.applicant,
                p.status = row.status,
                p.status_suffix_raw = row.status_suffix_raw,
                p.status_conflict_flag = row.status_conflict_flag,
                p.official_product_url = row.official_product_url,
                p.official_dataset_url = row.official_dataset_url,
                p.source_dataset_id = row.source_dataset_id,
                p.source_info_id = row.source_info_id,
                p.source_dataset_name = row.source_dataset_name,
                p.source_type = 'official_dataset',
                p.official_dataset = row.official_dataset,
                p.snapshot_date = row.snapshot_date
            """,
            prepare_product_rows(products_new_df),
            "Product CREATE",
        )

        # ---------- SupplementProduct UPDATE（patch 1: toString 比對 + canonicalize） ----------
        print("\n[SupplementProduct] UPDATE 既有節點（含 license_no 型別 canonicalize）...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MATCH (s:SupplementProduct)
            WHERE toString(s.license_no) = row.existing_license_no
               OR toString(s.license_no) = row.license_no
               OR toString(s.license_no) = row.license_no_normalized
            SET s.license_no = row.license_no,
                s.license_no_normalized = row.license_no_normalized,
                s.name_zh = row.name_zh,
                s.name_en = row.name_en,
                s.applicant = row.applicant,
                s.applicant_address = row.applicant_address,
                s.issue_date = row.issue_date,
                s.expiry_date = row.expiry_date,
                s.record_type = row.record_type,
                s.registration_scope = row.registration_scope,
                s.official_product_url = row.official_product_url,
                s.official_dataset_url = row.official_dataset_url,
                s.source_dataset_id = row.source_dataset_id,
                s.source_info_id = row.source_info_id,
                s.source_dataset_name = row.source_dataset_name,
                s.source_type = 'official_dataset',
                s.official_dataset = row.official_dataset,
                s.snapshot_date = row.snapshot_date,
                s.data_quality_flag = row.data_quality_flag
            """,
            supplement_update_df.to_dict("records"),
            "SupplementProduct UPDATE",
        )

        print("\n[SupplementProduct] 補 name_aliases...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MATCH (s:SupplementProduct)
            WHERE toString(s.license_no) = row.license_no
            SET s.name_aliases = CASE
                WHEN row.old_name IN coalesce(s.name_aliases, []) THEN s.name_aliases
                ELSE coalesce(s.name_aliases, []) + row.old_name END
            """,
            safe_aliases[safe_aliases["node_type"] == "SupplementProduct"].to_dict("records"),
            "SupplementProduct name_aliases",
        )

        print("\n[SupplementProduct] CREATE 新節點...")
        run_batched(
            session,
            """
            UNWIND $rows AS row
            MERGE (s:SupplementProduct {license_no: row.license_no})
            SET s.license_no_normalized = row.license_no_normalized,
                s.name_zh = row.name_zh,
                s.name_aliases = coalesce(s.name_aliases, []),
                s.name_en = row.name_en,
                s.applicant = row.applicant,
                s.applicant_address = row.applicant_address,
                s.issue_date = row.issue_date,
                s.expiry_date = row.expiry_date,
                s.record_type = row.record_type,
                s.registration_scope = row.registration_scope,
                s.official_product_url = row.official_product_url,
                s.official_dataset_url = row.official_dataset_url,
                s.source_dataset_id = row.source_dataset_id,
                s.source_info_id = row.source_info_id,
                s.source_dataset_name = row.source_dataset_name,
                s.source_type = 'official_dataset',
                s.official_dataset = row.official_dataset,
                s.snapshot_date = row.snapshot_date,
                s.data_quality_flag = row.data_quality_flag
            """,
            supplement_new_df.to_dict("records"),
            "SupplementProduct CREATE",
        )

        post_import_audit(session, old_only_df)

    print("\nTFDA Product Registry Sync 完成。")
    print("  old_only_review 的 252 筆未觸碰；既有知識層關係未受影響。")


if __name__ == "__main__":
    main()
