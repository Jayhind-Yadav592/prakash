# Security Architecture & Hardening Guide — PRC SURGICAL

This document records the production security architecture, implemented controls, verification procedures, and operational runbooks for the **PRC SURGICAL** Django MVT + PostgreSQL platform.

> **Security Posture Disclaimer:** No internet-facing web application is 100% hack-proof. These controls follow defense-in-depth engineering principles across application, database, identity, network edge, and supply-chain layers to substantially reduce risk and limit blast radius.

---

## 1. Django Application Security (CSRF, XSS, SQLi, Sessions, Clickjacking)

- **CSRF Protection:**
  - `django.middleware.csrf.CsrfViewMiddleware` enabled globally across all state-changing `POST` forms and endpoints.
  - `CSRF_COOKIE_HTTPONLY = True`, `CSRF_COOKIE_SAMESITE = 'Lax'`, and `CSRF_COOKIE_SECURE = True` when `DEBUG=False`.
  - Custom `CSRF_FAILURE_VIEW` (`catalogue.views.csrf_failure_view`) logs `CSRF_FAILURE` events cleanly without exposing stack traces.
  - Dashboard logout (`dashboard:logout`) enforces `POST` + CSRF token verification to block logout-CSRF attacks.
  - `CSRF_TRUSTED_ORIGINS` is restricted to trusted production origins (`https://prakash-murex.vercel.app`, `https://*.vercel.app`, `https://*.onrender.com`, or explicit `CSRF_TRUSTED_ORIGINS` env override); untrusted tunnel wildcards were removed.
- **XSS Prevention:**
  - Server-side Django template auto-escaping remains enforced across all templates.
  - Client-side predictive autocomplete (`templates/base.html`) sanitizes all interpolated navigation URLs (`sanitizeNavUrl`) and media URLs (`sanitizeImgUrl`) alongside HTML attribute escaping (`escapeHtml`) to prevent DOM XSS.
  - `catalogue.models.resolve_media_url` rejects dangerous schemes (`javascript:`, `vbscript:`, `data:`, plain `http://`) and traversal tokens.
- **SQL Injection Prevention:**
  - All database queries across `catalogue/views.py`, `catalogue/dashboard_views.py`, `catalogue/search_engine.py`, and `catalogue/admin.py` use Django ORM parameterized queries (zero `.raw()`, zero `.extra()`, zero string-formatted SQL).
  - Query parameters (`category`, `page`, `limit`, `severity`, `view`, `q`) are strictly type-parsed (`parse_positive_int`), length-bounded, or validated against explicit allowlists.
- **Open Redirect Prevention:**
  - `catalogue.security_utils.get_safe_redirect_url` validates `next` login redirects with `url_has_allowed_host_and_scheme` against exact request host and HTTPS requirements, rejecting `//host` and off-site redirects.
- **Clickjacking Protection:**
  - `XFrameOptionsMiddleware` active with `X_FRAME_OPTIONS = 'DENY'`, reinforced by CSP `frame-ancestors 'none'`.
- **Session Hardening:**
  - `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = 'Lax'`, `SESSION_COOKIE_SECURE = True` (in production), `SESSION_COOKIE_AGE = 1800` (30-minute sliding idle timeout via `SESSION_SAVE_EVERY_REQUEST = True`), and `SESSION_EXPIRE_AT_BROWSER_CLOSE = True`.
  - Session keys rotate (`cycle_key()`) upon login and 2FA elevation.

---

## 2. PostgreSQL Security & Encrypted Backups

- **Credentials & TLS Enforcement (`medicarehub/settings.py`):**
  - Hardcoded PostgreSQL URIs were removed from `medicarehub/settings.py`, `render.yaml`, and `docker-compose.yml`.
  - Production (`DEBUG=False`) fails closed with `ImproperlyConfigured` if `DATABASE_URL` is absent.
  - Connections require TLS (`ssl_require=True`, `OPTIONS={'sslmode': 'require', 'connect_timeout': 10}`, plus optional `PG_SSL_ROOT_CERT` verification).
- **Least-Privilege Database Role (`deploy/postgres_hardening.sql`):**
  - Creates non-superuser runtime role `prcsurgical_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION`).
  - Revokes default `PUBLIC` schema creation rights and limits runtime role strictly to `SELECT, INSERT, UPDATE, DELETE` on application tables (no `DROP`, `TRUNCATE`, or DDL).
  - Restricts `catalogue_securityauditlog` to append-only (`SELECT, INSERT` only) for the runtime database user.
- **Encrypted Backups (`python manage.py secure_backup`):**
  - Exports gzip-compressed catalog data encrypted via Encrypt-then-MAC (`SHA-256 CTR + HMAC-SHA256` authenticated cipher) keyed with `BACKUP_ENCRYPTION_KEY` (minimum 32 characters, external to repo), setting `0600` permissions on local output archives and verifying tamper detection with `--verify`.
  - `*.enc`, `*.key`, and `backups/` are excluded from Git tracking via `.gitignore`.

---

## 3. Admin Panel Protection (`/dashboard/` & `/admin/`)

- **Strong Password Policy & Secure Provisioning:**
  - `AUTH_PASSWORD_VALIDATORS` enforces `min_length = 12` alongside similarity, common-password, and numeric-only checks.
  - Configured password hashers prioritize PBKDF2-SHA256 (plus BCrypt/Scrypt support).
  - `manage.py setup_admin` no longer embeds a default plaintext password and never prints credentials to stdout.
- **RFC 6238 Two-Factor Authentication (2FA):**
  - Staff accounts can enroll TOTP authenticator apps (`/dashboard/security/`) via inline SVG QR codes (`segno`), encrypted TOTP seeds at rest (`UserSecurityProfile.totp_secret_encrypted`), step replay protection (`last_totp_step`), and 8 salted single-use recovery backup codes.
  - Login challenges via `/dashboard/login/` withhold full authentication (`_pre_2fa_token` signed temporary token only) until 2FA succeeds on `/dashboard/2fa/verify/`.
  - `catalogue.middleware.Admin2FAEnforcementMiddleware` enforces 2FA verification across **both** `/dashboard/*` and Django `/admin/*` (closing `/admin/` bypass paths), and supports optional `ENABLE_ADMIN_LOGIN=False` to disable built-in `/admin/` altogether.
  - Set `REQUIRE_ADMIN_2FA=True` in production environment variables to mandate 2FA enrollment for all staff accounts.
- **Brute-Force Lockout Protection:**
  - Tracks failed attempts across IP + username (`LOGIN_MAX_ATTEMPTS = 5`, `LOGIN_LOCKOUT_SECONDS = 900`), locking out abusive attempts on both `/dashboard/login/` and `/admin/login/` with HTTP `429` responses and `CRITICAL` audit logs.
  - 2FA verification allows max `5` wrong OTP attempts per 10 minutes before terminating the pre-auth session and alerting.
- **Role-Based Access Control (RBAC):**
  - `UserSecurityProfile.role` + `@rbac_required(...)`:
    - `viewer`: Read-only access to dashboard overview, medicine lists, and category lists.
    - `catalog_editor`: Add and edit medicines/categories/images (`403` on delete, RBAC settings, and audit logs).
    - `superadmin`: Full access including deletions, user role assignments, account unlock, and security audit API access.

---

## 4. API Security

- **Authentication & Authorization:**
  - `/api/v1/security/events/` requires authenticated active staff (`401` JSON otherwise), `superadmin` RBAC role (`403` JSON otherwise), and verified 2FA session when 2FA is active (`403` JSON).
- **Rate Limiting:**
  - Public `/api/search-suggest/`: `60 requests / 60s` per resolved client IP (`429` JSON + `Retry-After` header).
  - Protected `/api/v1/security/events/`: `30 requests / 60s` per user+IP (`429` JSON + `Retry-After`).
  - Public `POST /contact/`: `5 submissions / 15 min` per IP (`429`).
- **Input Validation:**
  - Rejects query strings over `100` characters on `/api/search-suggest/` (`400`), strips ASCII control bytes, validates `limit` (`1..100`) and `severity` (`INFO|WARNING|CRITICAL`) on `/api/v1/security/events/`.

---

## 5. Server Security, TLS & Security Headers

- **Production Defaults (`medicarehub/settings.py`):**
  - `DEBUG` defaults fail-closed to `False`.
  - `ALLOWED_HOSTS` rejects `*` wildcard and defaults strictly to trusted domains + loopback dev hosts.
  - `SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')` and `USE_X_FORWARDED_HOST = True`.
  - `SECURE_SSL_REDIRECT = True`, `SECURE_HSTS_SECONDS = 31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS = True`, `SECURE_HSTS_PRELOAD = True` when `DEBUG=False`.
- **Response Headers (`catalogue.middleware.SecurityHeadersMiddleware`):**
  - `Content-Security-Policy`: Restricts origins for scripts, styles, fonts, images, frames, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`, and `upgrade-insecure-requests` (in production). *Note: `'unsafe-inline'`/`'unsafe-eval'` remain strictly scoped to preserve the existing Tailwind Play CDN + inline widget JS without redesigning the frontend.*
  - `Permissions-Policy`: `camera=(), microphone=(), geolocation=(), payment=(), usb=()`
  - `Referrer-Policy`: `strict-origin-when-cross-origin`
  - `X-Content-Type-Options`: `nosniff`
  - `X-Frame-Options`: `DENY`
  - `Cross-Origin-Opener-Policy`: `same-origin`
  - `Cache-Control: no-store, no-cache, must-revalidate, max-age=0, private` on `/dashboard/*`, `/admin/*`, and `/api/v1/*`.

---

## 6. Cloudflare WAF, DDoS & Bot Protection

- **Application Edge Middleware (`CloudflareAndBotProtectionMiddleware`):**
  - Resolves real visitor IP cleanly via `CF-Connecting-IP` when `CLOUDFLARE_PROXIED=True` (without trusting spoofable leftmost `X-Forwarded-For` values) and logs `CF-Ray` trace IDs.
  - Supports strict `X-Origin-Verify` shared secret verification (`REQUIRE_CLOUDFLARE_ORIGIN_SECRET=True` + `CLOUDFLARE_ORIGIN_SECRET`) to reject direct-to-origin requests that bypass Cloudflare WAF.
  - Immediately returns `403 Forbidden` and logs `BOT_PROBE` / `TRAVERSAL_PROBE` on exploit probes (`.env`, `.git`, `wp-login.php`, `xmlrpc.php`, `phpmyadmin`, path traversal `..`/`%2e%2e`, null bytes).
- **Cloudflare Dashboard Blueprint:** Complete WAF rules, Rate Limiting expressions, Full (Strict) TLS settings, and Bot Fight Mode rules are documented in `deploy/cloudflare_security_config.md`.

---

## 7. File Upload & SSRF Security

- **Uploaded Images (`validate_image_upload` across Dashboard & Django Admin):**
  - Maximum file size: `5 MB` (`MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024`, plus Django `FILE_UPLOAD_MAX_MEMORY_SIZE` & `DATA_UPLOAD_MAX_MEMORY_SIZE`).
  - Strict extension allowlist: `{'.png', '.jpg', '.jpeg', '.webp'}` (SVG, HTML, PHP, scripts, executables, and double-extension payloads like `payload.php.png` are rejected).
  - Real magic-byte / structure verification via Pillow (`Image.open` + `img.verify()` + format match in `{'PNG', 'JPEG', 'WEBP'}` + max dimension guard `6000x6000`).
  - Original client filenames are discarded and replaced with unpredictable UUID hex names (`{uuid4().hex}{ext}`).
- **External Image URLs (`validate_external_image_url`):**
  - Requires `https://` scheme and rejects `localhost`, `.internal`, `.local`, private RFC1918, loopback, and cloud metadata IPs (`169.254.0.0/16`).

---

## 8. Secrets Protection & Required Rotation

- Removed all hardcoded fallback secrets from source-controlled files:
  - `SECRET_KEY` insecure default (`django-insecure-...`) removed from `medicarehub/settings.py`.
  - Neon PostgreSQL `DATABASE_URL` strings removed from `medicarehub/settings.py` and `render.yaml`.
  - Cloudinary secret URL removed from `medicarehub/settings.py`.
  - Dev database password removed from `docker-compose.yml`.
  - Default admin password removed from `setup_admin.py`.
- Environment variable template documented in `.env.example`; `.env`, `*.key`, `*.pem`, `*.enc`, `logs/`, and `backups/` ignored in `.gitignore`.

### Mandatory Post-Deployment Secret Rotation Checklist
Because database/Cloudinary credentials and the old `SECRET_KEY` were previously committed in earlier Git history, rotate all of the following immediately before production deployment:
1. Rotate the Neon PostgreSQL user password / create the least-privilege `prcsurgical_app` role via `deploy/postgres_hardening.sql`.
2. Regenerate the Cloudinary API Secret in the Cloudinary Console.
3. Generate a brand-new 64+ character `SECRET_KEY` and configure `SECRET_KEY`, `DATABASE_URL`, `CLOUDINARY_URL`, `ALLOWED_HOSTS`, `DEBUG=False`, and `BACKUP_ENCRYPTION_KEY` in Vercel/Render environment variables.
4. Run database migrations against production PostgreSQL (`python manage.py migrate`) to create `catalogue_usersecurityprofile` and `catalogue_securityauditlog`.
5. Update admin passwords via `python manage.py setup_admin` and enroll TOTP 2FA under `/dashboard/security/`.

---

## 9. Security Monitoring & Suspicious Login Alerts

- **Database + Structured Stream Logging:**
  - All security events (`LOGIN_SUCCESS`, `LOGIN_FAILED`, `ACCOUNT_LOCKED`, `SUSPICIOUS_LOGIN`, `LOGIN_2FA_CHALLENGE`, `2FA_VERIFY_SUCCESS`, `2FA_FAILED`, `2FA_BRUTE_FORCE`, `BACKUP_CODE_USED`, `RBAC_DENIED`, `RBAC_ROLE_CHANGED`, `UPLOAD_REJECTED`, `CSRF_FAILURE`, `BOT_PROBE`, `TRAVERSAL_PROBE`, `ORIGIN_BYPASS_BLOCKED`) emit structured JSON logs on the `security` logger and persist to `catalogue_securityauditlog`.
  - Rotating file logs (`logs/security.log`) initialize automatically when the filesystem is writable and gracefully skip file creation on read-only serverless platforms (e.g., Vercel).
- **Suspicious Login Detection:**
  - `handle_post_login_security_checks` tracks IP address and hashed `User-Agent` per admin user and raises `SUSPICIOUS_LOGIN` warnings plus optional email (`SECURITY_ALERT_EMAIL`) or HTTPS webhook (`SECURITY_ALERT_WEBHOOK_URL`) alerts on IP/device changes or lockouts.
- **Audit Center UI & API:** SuperAdmins can inspect live security telemetry in `/dashboard/security/` or fetch JSON events from `/api/v1/security/events/`.

---

## 10. Dependency Scanning & Package Upgrades

Core `requirements.txt` packages were scanned against OSV.dev advisories and upgraded to patched releases with `0` known advisories at audit time (`python manage.py security_scan`):
- `Django`: `5.0.6` -> `>=5.2.20,<6.0` (resolves 44 advisories affecting 5.0.6 and satisfies `django-filter`)
- `pillow`: `12.3.0` -> `>=13.0.0` (resolves advisories affecting 12.3.0)
- `urllib3`: `1.26.6` -> `>=2.8.0,<3.0` (resolves 20 advisories affecting 1.26.6)
- `sqlparse`: `0.5.5` -> `>=0.6.1` (resolves 10 advisories affecting 0.5.5)
- Updated supporting packages: `django-filter>=26.2`, `psycopg2-binary>=2.9.13`, `dj-database-url>=3.1.2`, `whitenoise>=6.12.0`, `gunicorn>=27.0.1`, `cloudinary>=1.47.0`, and `segno>=1.6.6` (pure-Python QR SVG generator, 0 advisories).

### Operational Security Considerations & Known Limitations
- **Distributed Rate Limiting:** Built-in rate limiting currently uses Django's `LocMemCache` backend, which is per-worker / per-instance on serverless functions. Configure a shared Redis cache backend + Cloudflare Edge Rate Limiting rules for globally consistent rate limiting across distributed workers.
- **CSP Tradeoff:** `script-src` retains `'unsafe-inline'` and `'unsafe-eval'` because the existing frontend relies on Tailwind CSS CDN runtime JIT compilation and inline widget handlers without altering frontend layout. Migrating to a compiled CSS build pipeline + CSP nonces can eliminate `'unsafe-inline'`/`'unsafe-eval'` in a future frontend build step.
- **Audit Scope Notice:** Always run `python manage.py check --deploy` and `python manage.py security_scan` before each release.
