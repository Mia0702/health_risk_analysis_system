-- First-version PGVector RAG storage. Supabase remains the system of record.
create schema if not exists extensions;
create extension if not exists vector with schema extensions;

create table public.rag_documents (
    id uuid primary key default gen_random_uuid(),
    external_id text not null check (btrim(external_id) <> ''),
    version text not null default '1' check (btrim(version) <> ''),
    source_type text not null,
    source_uri text,
    title text,
    country_code text,
    retrieved_at timestamptz not null default now(),
    review_status text not null default 'pending'
        check (review_status in ('pending', 'approved', 'rejected')),
    visibility text not null default 'private'
        check (visibility in ('private', 'public')),
    embedding_model text not null,
    embedding_dimensions integer not null
        check (embedding_dimensions = 1536),
    content_hash text not null,
    metadata jsonb not null default '{}'::jsonb,
    is_active boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (source_type, external_id, content_hash, embedding_model),
    unique (id, embedding_model)
);

create table public.rag_chunks (
    id uuid primary key default gen_random_uuid(),
    document_id uuid not null,
    chunk_index integer not null check (chunk_index >= 0),
    content text not null check (btrim(content) <> ''),
    content_hash text not null,
    page_number integer check (page_number is null or page_number > 0),
    section text,
    metadata jsonb not null default '{}'::jsonb,
    embedding_model text not null,
    embedding extensions.vector(1536),
    is_active boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (document_id, chunk_index),
    foreign key (document_id, embedding_model)
        references public.rag_documents(id, embedding_model) on delete cascade,
    check (not is_active or embedding is not null)
);

create index rag_documents_retrieval_filter_idx
    on public.rag_documents (review_status, is_active, source_type, country_code, embedding_model);
create index rag_documents_external_id_idx
    on public.rag_documents (source_type, external_id, created_at desc);
create index rag_chunks_document_active_idx
    on public.rag_chunks (document_id, is_active);
create index rag_chunks_embedding_hnsw_idx
    on public.rag_chunks using hnsw (embedding extensions.vector_cosine_ops)
    where embedding is not null;

create or replace function public.set_rag_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create trigger rag_documents_set_updated_at
before update on public.rag_documents
for each row execute function public.set_rag_updated_at();

create trigger rag_chunks_set_updated_at
before update on public.rag_chunks
for each row execute function public.set_rag_updated_at();

create or replace function public.match_rag_chunks(
    p_query_embedding extensions.vector(1536),
    p_match_threshold real default 0.75,
    p_match_count integer default 8,
    p_source_types text[] default null,
    p_country_codes text[] default null,
    p_embedding_model text default 'text-embedding-3-small'
)
returns table (
    chunk_id uuid,
    document_id uuid,
    external_id text,
    title text,
    source_type text,
    source_uri text,
    country_code text,
    content text,
    chunk_index integer,
    page_number integer,
    section text,
    metadata jsonb,
    similarity double precision
)
language sql
stable
security invoker
set search_path = ''
as $$
    select
        c.id,
        d.id,
        d.external_id,
        d.title,
        d.source_type,
        d.source_uri,
        d.country_code,
        c.content,
        c.chunk_index,
        c.page_number,
        c.section,
        c.metadata,
        1 - (c.embedding OPERATOR(extensions.<=>) p_query_embedding) as similarity
    from public.rag_chunks as c
    join public.rag_documents as d on d.id = c.document_id
    where c.embedding is not null
      and c.is_active
      and d.is_active
      and d.review_status = 'approved'
      and c.embedding_model = p_embedding_model
      and d.embedding_model = p_embedding_model
      and (p_source_types is null or d.source_type = any (p_source_types))
      and (p_country_codes is null or d.country_code = any (p_country_codes))
      and (1 - (c.embedding OPERATOR(extensions.<=>) p_query_embedding)) >= greatest(0.0, least(coalesce(p_match_threshold, 0.75), 1.0))
    order by c.embedding OPERATOR(extensions.<=>) p_query_embedding
    limit greatest(1, least(coalesce(p_match_count, 8), 50));
$$;

-- Atomically publish a complete version, then deactivate older versions.
create or replace function public.activate_rag_document_version(p_document_id uuid)
returns void
language plpgsql
security invoker
set search_path = ''
as $$
declare
    target public.rag_documents%rowtype;
begin
    select * into target
    from public.rag_documents
    where id = p_document_id
    for update;

    if target.id is null then
        raise exception 'RAG document not found';
    end if;
    if target.review_status <> 'approved' then
        raise exception 'Only approved RAG documents may be activated';
    end if;
    if not exists (
        select 1 from public.rag_chunks
        where document_id = target.id
          and is_active
          and embedding is not null
    ) then
        raise exception 'RAG document has no active embedded chunks';
    end if;
    if exists (
        select 1 from public.rag_chunks
        where document_id = target.id
          and (
              not is_active
              or embedding is null
              or embedding_model <> target.embedding_model
          )
    ) then
        raise exception 'RAG document has inactive, incomplete, or mixed-model chunks';
    end if;

    -- Publish the fully validated target first. PostgreSQL functions execute in
    -- the caller's transaction, so any later error rolls the entire switch back.
    update public.rag_documents
    set is_active = true
    where id = target.id;

    -- Only after the target is publishable do we retire older active versions.
    update public.rag_chunks as c
    set is_active = false
    from public.rag_documents as d
    where c.document_id = d.id
      and d.source_type = target.source_type
      and d.external_id = target.external_id
      and d.id <> target.id
      and c.is_active;

    update public.rag_documents
    set is_active = false
    where source_type = target.source_type
      and external_id = target.external_id
      and id <> target.id
      and is_active;
end;
$$;

alter table public.rag_documents enable row level security;
alter table public.rag_chunks enable row level security;

revoke all on table public.rag_documents, public.rag_chunks from public;
revoke select, insert, update, delete on table public.rag_documents, public.rag_chunks from anon;
revoke select, insert, update, delete on table public.rag_documents, public.rag_chunks from authenticated;
grant select, insert, update, delete on table public.rag_documents, public.rag_chunks to service_role;
grant usage on schema extensions to service_role;

revoke execute on function public.match_rag_chunks(extensions.vector, real, integer, text[], text[], text) from public;
revoke execute on function public.match_rag_chunks(extensions.vector, real, integer, text[], text[], text) from anon;
revoke execute on function public.match_rag_chunks(extensions.vector, real, integer, text[], text[], text) from authenticated;
grant execute on function public.match_rag_chunks(extensions.vector, real, integer, text[], text[], text) to service_role;

revoke execute on function public.activate_rag_document_version(uuid) from public;
revoke execute on function public.activate_rag_document_version(uuid) from anon;
revoke execute on function public.activate_rag_document_version(uuid) from authenticated;
grant execute on function public.activate_rag_document_version(uuid) to service_role;
