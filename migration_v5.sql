-- Upgrade an existing v4 database to v5 (run once). Fresh installs use schema.sql.
ALTER TABLE users ADD COLUMN title text NOT NULL DEFAULT '';
