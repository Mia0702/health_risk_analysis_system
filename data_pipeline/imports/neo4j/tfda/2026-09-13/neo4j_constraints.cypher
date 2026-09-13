CREATE CONSTRAINT tfda_product_node_id IF NOT EXISTS FOR (n:Product) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_company_node_id IF NOT EXISTS FOR (n:Company) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_regulatory_node_id IF NOT EXISTS FOR (n:RegulatoryRecord) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_ingredient_node_id IF NOT EXISTS FOR (n:Ingredient) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_claim_node_id IF NOT EXISTS FOR (n:Claim) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_notice_node_id IF NOT EXISTS FOR (n:Notice) REQUIRE n.node_id IS UNIQUE;
CREATE CONSTRAINT tfda_source_node_id IF NOT EXISTS FOR (n:SourceDataset) REQUIRE n.node_id IS UNIQUE;
CREATE INDEX tfda_product_name IF NOT EXISTS FOR (n:Product) ON (n.name);
CREATE INDEX tfda_ingredient_name IF NOT EXISTS FOR (n:Ingredient) ON (n.name);
CREATE INDEX tfda_official_number IF NOT EXISTS FOR (n:RegulatoryRecord) ON (n.official_number);

