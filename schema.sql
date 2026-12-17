-- TAIM Agri-Chain OS: PostgreSQL 14+ schema (multi-company)
CREATE TABLE companies (
  company_id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL,
  operation_type text NOT NULL DEFAULT 'Crops' CHECK (operation_type IN ('Crops','Livestock','Crops and livestock')));

CREATE TABLE users (
  user_id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  name text NOT NULL, title text NOT NULL DEFAULT '', email text NOT NULL, pw_hash text NOT NULL,
  role text NOT NULL DEFAULT 'member' CHECK (role IN ('owner','member')),
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX users_email_key ON users (lower(email));

-- Only a SHA-256 of each session token is stored, never the token itself.
CREATE TABLE sessions (
  token_hash text PRIMARY KEY,
  user_id int NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at timestamptz NOT NULL);
CREATE INDEX ON sessions (user_id);

-- "plots" are any production section: a field, camp, pen or greenhouse.
CREATE TABLE plots (
  company_id int NOT NULL REFERENCES companies, code text NOT NULL,
  ha numeric(6,2) NOT NULL, cult text NOT NULL, stage text NOT NULL, thc numeric(4,3),
  moist int, n int, ph numeric(3,1), om numeric(3,1), lat double precision, lon double precision,
  PRIMARY KEY (company_id, code));

CREATE TABLE hemp_batches (
  batch_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id int NOT NULL REFERENCES companies,
  batch_code text NOT NULL, plot_code text NOT NULL,
  cultivar_name text NOT NULL, planting_date date NOT NULL, harvest_date date NOT NULL,
  thc_test_pct numeric(4,3) NOT NULL,
  raw_biomass_kg numeric(10,2) NOT NULL CHECK (raw_biomass_kg > 0),
  harvested_by text NOT NULL, tested_by text NOT NULL, recorded_by int REFERENCES users,
  thc_compliant boolean GENERATED ALWAYS AS (thc_test_pct <= 0.200) STORED,
  UNIQUE (company_id, batch_code),
  FOREIGN KEY (company_id, plot_code) REFERENCES plots);

CREATE TABLE processed_outputs (
  output_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_batch_id uuid REFERENCES hemp_batches(batch_id),
  vertical_type text CHECK (vertical_type IN ('CLOTHES','PAGES','FIBRE','HEMPCRETE')),
  net_weight_kg numeric(10,2) NOT NULL, qr_passport_url text UNIQUE NOT NULL,
  warehouse_status text DEFAULT 'IN_STOCK');

CREATE TABLE academy_students (
  student_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id int NOT NULL REFERENCES companies,
  full_name text NOT NULL, specialization text, cohort_year int NOT NULL DEFAULT 2026,
  scholarship_status text, modules int[] NOT NULL DEFAULT '{0,0,0,0}', credential_hash text);

-- Who did what, in which section, on which day and time. The server sets ts.
CREATE TABLE work_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  ts timestamptz NOT NULL DEFAULT now(),
  user_id int REFERENCES users,
  worker_name text NOT NULL, section text NOT NULL, activity text NOT NULL,
  notes text NOT NULL DEFAULT '', batch_code text);
CREATE INDEX ON work_log (company_id, ts DESC);

-- One append-only hash chain per company.
CREATE TABLE ledger_blocks (
  height bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  ts timestamptz NOT NULL, event_type text NOT NULL, batch_code text NOT NULL,
  payload text NOT NULL, prev_hash text NOT NULL, hash text NOT NULL UNIQUE, anchor_tx text);

CREATE FUNCTION no_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
CREATE TRIGGER work_log_no_change BEFORE UPDATE OR DELETE ON work_log
  FOR EACH ROW EXECUTE FUNCTION no_change();

CREATE FUNCTION ledger_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (NEW.company_id, NEW.ts, NEW.event_type, NEW.batch_code, NEW.payload, NEW.prev_hash, NEW.hash)
     IS DISTINCT FROM (OLD.company_id, OLD.ts, OLD.event_type, OLD.batch_code, OLD.payload, OLD.prev_hash, OLD.hash)
  THEN RAISE EXCEPTION 'ledger_blocks is append-only (only anchor_tx may be filled in)'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ledger_no_change BEFORE UPDATE OR DELETE ON ledger_blocks
  FOR EACH ROW EXECUTE FUNCTION ledger_guard();

-- One Hedera NFT passport per batch. Blocked = failed THC test, never minted.
-- A batch can have one passport on each network (Hedera NFT serial, Algorand asset id).
CREATE TABLE passport_tokens (
  company_id int NOT NULL REFERENCES companies, batch_code text NOT NULL,
  chain text NOT NULL DEFAULT 'hedera' CHECK (chain IN ('hedera','algorand','xrpl','stellar','tron')),
  status text NOT NULL CHECK (status IN ('pending','minting','minted','blocked','failed','sending','sent','offered')),
  token_id text, serial bigint, tx_id text, network text, error text, minted_at timestamptz,
  sent_to text, sent_tx text, sent_at timestamptz,
  meta_url text, image_url text,
  PRIMARY KEY (company_id, batch_code, chain));

-- Public artwork and metadata for wallets, addressed by the first 32 characters of the batch's ledger fingerprint.
CREATE TABLE nft_art (
  h32 text PRIMARY KEY CHECK (h32 ~ '^[0-9a-f]{32}$'),
  company_id int NOT NULL REFERENCES companies,
  png bytea NOT NULL, json text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());

-- Team chat: to_user NULL means the whole-company channel.
CREATE TABLE messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  from_user int NOT NULL REFERENCES users,
  to_user int REFERENCES users,
  body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 1000),
  ts timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON messages (company_id, id);

-- Phone-to-phone calls: the server only passes the connection details (SDP) between two people.
-- The details are wiped when the call ends; the media never goes through the server.
CREATE TABLE calls (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id int NOT NULL REFERENCES companies,
  from_user int NOT NULL REFERENCES users, to_user int NOT NULL REFERENCES users,
  kind text NOT NULL CHECK (kind IN ('audio','video')),
  offer text, answer text,
  status text NOT NULL DEFAULT 'ringing' CHECK (status IN ('ringing','active','ended','declined','cancelled','missed')),
  ts timestamptz NOT NULL DEFAULT now(), ended_at timestamptz);
CREATE INDEX ON calls (to_user, status);

DO $$ BEGIN
  CREATE ROLE taim_public NOLOGIN;
  GRANT SELECT ON companies, plots, hemp_batches, ledger_blocks, work_log, passport_tokens TO taim_public;
EXCEPTION WHEN OTHERS THEN NULL;   -- hosted databases may not allow creating roles; the app does not need it
END $$;

-- No sample rows here: each company starts empty when it signs up (the sign-up form can add sample data).
