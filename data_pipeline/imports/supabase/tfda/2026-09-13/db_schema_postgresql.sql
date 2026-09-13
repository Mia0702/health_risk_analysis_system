create schema if not exists tfda_registry;

create table if not exists tfda_registry.sources (
  source_id text primary key,
  dataset_id text not null,
  dataset_name text not null,
  provider text not null,
  metadata_url text not null,
  download_url text not null,
  license_name text not null,
  license_url text not null,
  update_frequency text,
  metadata_updated_at timestamptz,
  retrieved_at timestamptz not null,
  official_record_count integer not null,
  raw_file_name text not null,
  raw_file_sha256 text not null
);

create table if not exists tfda_registry.products (
  product_id uuid primary key,
  product_name_zh text not null,
  product_name_en text,
  product_category text not null,
  market_country_code text not null,
  origin_scope text not null,
  global_merge_status text not null,
  source_id text not null references tfda_registry.sources(source_id)
);

create table if not exists tfda_registry.companies (
  company_id uuid primary key,
  company_name text not null,
  company_name_normalized text not null,
  country_code text,
  phone text,
  address text
);

create table if not exists tfda_registry.regulatory_records (
  regulatory_record_id uuid primary key,
  product_id uuid not null references tfda_registry.products(product_id),
  applicant_company_id uuid not null references tfda_registry.companies(company_id),
  jurisdiction text not null,
  regulator text not null,
  record_type text not null,
  official_record_number text not null,
  secondary_record_number text,
  issued_date date,
  expiry_date date,
  status_original text,
  status_normalized text not null,
  date_validity_state text,
  category_original text,
  detail_url text,
  source_id text not null references tfda_registry.sources(source_id),
  source_record_index integer not null,
  raw_record_hash text not null,
  unique (source_id, official_record_number)
);

create table if not exists tfda_registry.ingredients (
  ingredient_id uuid primary key,
  ingredient_name text not null,
  ingredient_name_normalized text not null,
  language_code text,
  source_roles text
);

create table if not exists tfda_registry.product_ingredients (
  product_id uuid not null references tfda_registry.products(product_id),
  ingredient_id uuid not null references tfda_registry.ingredients(ingredient_id),
  ingredient_role text not null,
  sequence integer not null,
  source_record_id uuid not null references tfda_registry.regulatory_records(regulatory_record_id),
  evidence_text text,
  primary key (product_id, ingredient_id, ingredient_role, sequence)
);

create table if not exists tfda_registry.claims (
  claim_id uuid primary key,
  claim_type text not null,
  claim_text text not null,
  claim_text_normalized text not null,
  language_code text
);

create table if not exists tfda_registry.product_claims (
  product_id uuid not null references tfda_registry.products(product_id),
  claim_id uuid not null references tfda_registry.claims(claim_id),
  claim_relation text not null,
  source_record_id uuid not null references tfda_registry.regulatory_records(regulatory_record_id),
  primary key (product_id, claim_id)
);

create table if not exists tfda_registry.product_notices (
  notice_id uuid primary key,
  product_id uuid not null references tfda_registry.products(product_id),
  notice_type text not null,
  notice_text text not null,
  language_code text,
  source_record_id uuid not null references tfda_registry.regulatory_records(regulatory_record_id)
);

create table if not exists tfda_registry.source_records (
  source_record_id uuid primary key references tfda_registry.regulatory_records(regulatory_record_id),
  source_id text not null references tfda_registry.sources(source_id),
  source_record_index integer not null,
  official_record_number text not null,
  raw_record_hash text not null,
  raw_record_json jsonb not null
);

create index if not exists idx_tfda_products_name_zh on tfda_registry.products(product_name_zh);
create index if not exists idx_tfda_regulatory_official_number on tfda_registry.regulatory_records(official_record_number);
create index if not exists idx_tfda_regulatory_status on tfda_registry.regulatory_records(status_normalized);
create index if not exists idx_tfda_ingredients_name on tfda_registry.ingredients(ingredient_name_normalized);
create index if not exists idx_tfda_product_ingredients_ingredient on tfda_registry.product_ingredients(ingredient_id);
create index if not exists idx_tfda_product_claims_claim on tfda_registry.product_claims(claim_id);

