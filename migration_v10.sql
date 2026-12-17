-- Upgrade an existing v9 database to v10 (run once). Fresh installs use schema.sql.
BEGIN;
ALTER TABLE plots ADD COLUMN lat double precision, ADD COLUMN lon double precision;
ALTER TABLE passport_tokens DROP CONSTRAINT passport_tokens_chain_check;
ALTER TABLE passport_tokens ADD CONSTRAINT passport_tokens_chain_check
  CHECK (chain IN ('hedera','algorand','xrpl','stellar','tron'));
COMMIT;
