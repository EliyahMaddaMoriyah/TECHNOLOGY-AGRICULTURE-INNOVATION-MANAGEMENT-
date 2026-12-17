-- Upgrade an existing v13 database to v14 (run once). Fresh installs use schema.sql.
BEGIN;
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
COMMIT;
