import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "supabase" / "migrations" / "20260910211645_add_pgvector_rag.sql"
SQL = MIGRATION.read_text(encoding="utf-8").lower()
COMPACT_SQL = re.sub(r"\s+", " ", SQL)


def test_migration_schema_contract():
    assert "create extension if not exists vector with schema extensions" in COMPACT_SQL
    assert "create table public.rag_documents" in COMPACT_SQL
    assert "create table public.rag_chunks" in COMPACT_SQL
    assert "embedding extensions.vector(1536)" in COMPACT_SQL
    assert "references public.rag_documents(id, embedding_model) on delete cascade" in COMPACT_SQL
    assert "using hnsw (embedding extensions.vector_cosine_ops)" in COMPACT_SQL
    assert "where embedding is not null" in COMPACT_SQL
    assert "alter table public.rag_documents enable row level security" in COMPACT_SQL
    assert "alter table public.rag_chunks enable row level security" in COMPACT_SQL


def test_document_provenance_contract():
    assert "external_id text not null check (btrim(external_id) <> '')" in COMPACT_SQL
    assert "version text not null default '1'" in COMPACT_SQL
    assert "retrieved_at timestamptz not null default now()" in COMPACT_SQL
    for field in (
        "source_type text not null",
        "source_uri text",
        "country_code text",
        "review_status text not null",
        "visibility text not null",
        "embedding_model text not null",
        "embedding_dimensions integer not null",
        "content_hash text not null",
        "is_active boolean not null",
        "created_at timestamptz not null",
        "updated_at timestamptz not null",
    ):
        assert field in COMPACT_SQL


def test_match_function_filters_before_bounded_limit():
    function_start = COMPACT_SQL.index("create or replace function public.match_rag_chunks")
    activation_start = COMPACT_SQL.index("create or replace function public.activate_rag_document_version")
    function_sql = COMPACT_SQL[function_start:activation_start]
    assert "d.review_status = 'approved'" in function_sql
    assert "c.is_active" in function_sql
    assert "d.is_active" in function_sql
    assert "c.embedding is not null" in function_sql
    assert "d.source_type = any (p_source_types)" in function_sql
    assert "d.country_code = any (p_country_codes)" in function_sql
    assert "c.embedding_model = p_embedding_model" in function_sql
    assert "d.embedding_model = p_embedding_model" in function_sql
    assert "1 - (c.embedding operator(extensions.<=>) p_query_embedding)" in function_sql
    assert "limit greatest(1, least(coalesce(p_match_count, 8), 50))" in function_sql
    assert function_sql.index("d.review_status = 'approved'") < function_sql.index("limit greatest")


def test_pgvector_distance_operators_are_schema_qualified_with_empty_search_path():
    assert COMPACT_SQL.count("operator(extensions.<=>)") == 3
    sql_without_qualified_operators = re.sub(
        r"operator\s*\(\s*extensions\.(?:<=>|<->|<#>)\s*\)",
        "",
        SQL,
    )
    assert re.search(r"<=>|<->|<#>", sql_without_qualified_operators) is None
    assert COMPACT_SQL.count("set search_path = ''") == 3


def test_pending_and_rejected_are_not_formally_retrievable():
    function_start = COMPACT_SQL.index("create or replace function public.match_rag_chunks")
    activation_start = COMPACT_SQL.index("create or replace function public.activate_rag_document_version")
    function_sql = COMPACT_SQL[function_start:activation_start]
    assert "review_status in ('pending', 'approved', 'rejected')" in COMPACT_SQL
    assert "d.review_status = 'approved'" in function_sql
    assert "review_status <> 'rejected'" not in function_sql
    assert "review_status <> 'pending'" not in function_sql


def test_match_rpc_is_service_role_only_and_can_retrieve_private_documents():
    signature = (
        "function public.match_rag_chunks(extensions.vector, real, integer, "
        "text[], text[], text)"
    )
    for role in ("public", "anon", "authenticated"):
        assert f"revoke execute on {signature} from {role}" in COMPACT_SQL
    assert f"grant execute on {signature} to service_role" in COMPACT_SQL

    function_start = COMPACT_SQL.index("create or replace function public.match_rag_chunks")
    activation_start = COMPACT_SQL.index("create or replace function public.activate_rag_document_version")
    function_sql = COMPACT_SQL[function_start:activation_start]
    assert "visibility = 'public'" not in function_sql
    assert "d.visibility" not in function_sql


def test_direct_table_access_is_denied_to_anon_and_authenticated():
    tables = "table public.rag_documents, public.rag_chunks"
    privileges = "select, insert, update, delete"
    assert f"revoke {privileges} on {tables} from anon" in COMPACT_SQL
    assert f"revoke {privileges} on {tables} from authenticated" in COMPACT_SQL
    assert f"grant {privileges} on {tables} to service_role" in COMPACT_SQL
    assert "grant select on public.rag_documents, public.rag_chunks to authenticated" not in COMPACT_SQL


def test_activation_is_service_role_only_and_requires_approved_active_chunks():
    signature = "function public.activate_rag_document_version(uuid)"
    for role in ("public", "anon", "authenticated"):
        assert f"revoke execute on {signature} from {role}" in COMPACT_SQL
    assert f"grant execute on {signature} to service_role" in COMPACT_SQL

    activation_start = COMPACT_SQL.index("create or replace function public.activate_rag_document_version")
    activation_sql = COMPACT_SQL[activation_start:]
    assert "if target.id is null" in activation_sql
    assert "if target.review_status <> 'approved'" in activation_sql
    assert "where document_id = target.id and is_active and embedding is not null" in activation_sql
    assert "not is_active or embedding is null or embedding_model <> target.embedding_model" in activation_sql

    publish = "update public.rag_documents set is_active = true where id = target.id"
    retire = "update public.rag_chunks as c set is_active = false"
    assert activation_sql.index(publish) < activation_sql.index(retire)


def test_embedding_model_and_dimension_mismatches_are_rejected():
    assert "embedding_dimensions integer not null check (embedding_dimensions = 1536)" in COMPACT_SQL
    assert "embedding extensions.vector(1536)" in COMPACT_SQL
    assert "foreign key (document_id, embedding_model) references public.rag_documents(id, embedding_model)" in COMPACT_SQL
    assert "check (not is_active or embedding is not null)" in COMPACT_SQL


def test_migration_does_not_mutate_existing_product_tables():
    created_tables = set(re.findall(r"create table public\.([a-z0-9_]+)", SQL))
    assert created_tables == {"rag_documents", "rag_chunks"}

    mutated_tables = set(
        re.findall(
            r"(?:alter table|update|insert into|delete from|drop table|truncate(?: table)?) "
            r"public\.([a-z0-9_]+)",
            SQL,
        )
    )
    assert mutated_tables <= {"rag_documents", "rag_chunks"}
