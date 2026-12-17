-- Upgrade an existing v12 database to v13 (run once). Fresh installs use schema.sql.
BEGIN;
ALTER TABLE passport_tokens DROP CONSTRAINT passport_tokens_status_check;
ALTER TABLE passport_tokens ADD CONSTRAINT passport_tokens_status_check
  CHECK (status IN ('pending','minting','minted','blocked','failed','sending','sent','offered'));
ALTER TABLE passport_tokens ADD COLUMN sent_to text, ADD COLUMN sent_tx text, ADD COLUMN sent_at timestamptz;
COMMIT;
