-- Executed by the one-time PostgreSQL bootstrap superuser.
-- The owner role is used only for schema setup and trusted CSV ingestion.
-- The MCP server must use music_reader, never music_owner or the bootstrap role.

-- psql reads the credentials from the environment. :'name' safely quotes each
-- value as a SQL string literal; no password is stored in this file or argv.
\getenv owner_password MUSIC_OWNER_PASSWORD
\getenv reader_password MUSIC_READER_PASSWORD

CREATE ROLE music_owner
    LOGIN
    PASSWORD :'owner_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;

CREATE ROLE music_reader
    LOGIN
    PASSWORD :'reader_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;

REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO music_owner, music_reader;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA music AUTHORIZATION music_owner;
GRANT USAGE ON SCHEMA music TO music_reader;

-- Future tables created by music_owner are visible to music_reader only via SELECT.
ALTER DEFAULT PRIVILEGES FOR ROLE music_owner IN SCHEMA music
    GRANT SELECT ON TABLES TO music_reader;

-- Defense in depth: every new transaction for this login is read-only and bounded.
ALTER ROLE music_reader SET default_transaction_read_only = on;
ALTER ROLE music_reader SET statement_timeout = '5s';
ALTER ROLE music_reader SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE music_reader SET search_path = music, pg_catalog;
