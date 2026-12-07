-- Optional alternative to the pgAdmin GUI, run as postgres against database postgres.
-- Replace the placeholder locally before executing. Do not commit a real password.
-- Execute CREATE DATABASE separately, outside a transaction (Auto-commit ON).
CREATE ROLE veyra_app WITH LOGIN PASSWORD 'REPLACE_WITH_LOCAL_PASSWORD'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE veyra_db OWNER veyra_app ENCODING 'UTF8' TEMPLATE template0;

-- Reconnect Query Tool to veyra_db as postgres before executing these statements:
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO veyra_app;
