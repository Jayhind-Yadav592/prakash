-- =============================================================================
-- PRC SURGICAL — PostgreSQL Production Hardening & Least-Privilege Role Script
-- Run as PostgreSQL superuser/owner in Neon or self-hosted PostgreSQL.
-- NEVER commit real passwords here; inject password via psql `-v app_pw=...`.
-- =============================================================================

-- 1. Create dedicated non-superuser least-privilege runtime application role
-- Run interactively / via secret manager:
--   CREATE ROLE prcsurgical_app WITH LOGIN PASSWORD '<STRONG_32_CHAR_PASSWORD>'
--       NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION;

-- 2. Revoke default public schema creation abuse (CVE/privilege escalation defense)
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE neondb FROM PUBLIC;

-- 3. Grant minimal connection & schema usage to runtime application user
GRANT CONNECT ON DATABASE neondb TO prcsurgical_app;
GRANT USAGE ON SCHEMA public TO prcsurgical_app;

-- 4. Grant strictly CRUD (NO TRUNCATE, NO REFERENCES/TRIGGER/DDL) on application tables
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO prcsurgical_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO prcsurgical_app;

-- 5. Make Audit Log table append-only for runtime role (prevent log tampering even on app compromise!)
REVOKE UPDATE, DELETE ON TABLE catalogue_securityauditlog FROM prcsurgical_app;
GRANT SELECT, INSERT ON TABLE catalogue_securityauditlog TO prcsurgical_app;

-- 6. Default privileges for future tables created by migration role
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO prcsurgical_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO prcsurgical_app;

-- 7. Verify TLS encrypted connections in active sessions:
--   SELECT pid, usename, ssl, version, cipher FROM pg_stat_ssl JOIN pg_stat_activity USING (pid);
