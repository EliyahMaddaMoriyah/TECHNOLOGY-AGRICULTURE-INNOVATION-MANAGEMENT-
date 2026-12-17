-- Upgrade an existing v14 database to v15 (run once). Fresh installs use schema.sql.
BEGIN;
ALTER TABLE passport_tokens ADD COLUMN meta_url text, ADD COLUMN image_url text;
CREATE TABLE nft_art (
  h32 text PRIMARY KEY CHECK (h32 ~ '^[0-9a-f]{32}$'),
  company_id int NOT NULL REFERENCES companies,
  png bytea NOT NULL, json text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
COMMIT;
