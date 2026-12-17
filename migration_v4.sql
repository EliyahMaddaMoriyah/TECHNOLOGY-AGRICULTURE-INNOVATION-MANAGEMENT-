-- Upgrade an existing v3 database to v4 (run once). Fresh installs use schema.sql instead.
BEGIN;
ALTER TABLE passport_tokens ADD COLUMN chain text NOT NULL DEFAULT 'hedera' CHECK (chain IN ('hedera','algorand'));
ALTER TABLE passport_tokens DROP CONSTRAINT passport_tokens_pkey;
ALTER TABLE passport_tokens ADD PRIMARY KEY (company_id, batch_code, chain);
INSERT INTO passport_tokens (company_id, batch_code, status, chain)
  SELECT company_id, batch_code, CASE WHEN status = 'blocked' THEN 'blocked' ELSE 'pending' END, 'algorand'
  FROM passport_tokens WHERE chain = 'hedera' ON CONFLICT DO NOTHING;
CREATE TABLE messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  from_user int NOT NULL REFERENCES users,
  to_user int REFERENCES users,
  body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 1000),
  ts timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON messages (company_id, id);
COMMIT;
