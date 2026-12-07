# Cloudflare Production WAF, DDoS & Bot Protection Blueprint

Configure these exact rules in the Cloudflare Dashboard for the production domain pointing to your origin (Vercel / Render):

## 1. DNS & SSL/TLS
- **DNS Proxy:** Set `A`/`CNAME` records to **Proxied** (Orange Cloud) so origin IP/hostname is shielded.
- **SSL/TLS Mode:** `Full (strict)` with minimum TLS version `1.2` and `TLS 1.3` enabled.
- **Edge Certificates:** Enable **Always Use HTTPS**, **Automatic HTTPS Rewrites**, **HSTS** (`max-age=31536000; includeSubDomains; preload`), and **Opportunistic Encryption**.

## 2. Prevent Direct-to-Origin WAF Bypass
1. In Cloudflare Dashboard -> **Rules -> Transform Rules -> Modify Request Header**, add header:
   - Header name: `X-Origin-Verify`
   - Value: `<HIGH_ENTROPY_RANDOM_SECRET>`
2. Set in Vercel/Render environment variables:
   - `REQUIRE_CLOUDFLARE_ORIGIN_SECRET=True`
   - `CLOUDFLARE_ORIGIN_SECRET=<SAME_SECRET>`
3. Requests bypassing Cloudflare directly to the underlying host URL are immediately rejected with `403 Forbidden` by `CloudflareAndBotProtectionMiddleware`.

## 3. Managed WAF & Custom Firewall Rules
Enable **Cloudflare Managed Ruleset** + **OWASP Core Ruleset**, plus Custom WAF Rules:

- **Rule 1 — Admin & Dashboard Protection (Allowlist / Managed Challenge):**
  ```
  (http.request.uri.path starts_with "/admin" or http.request.uri.path starts_with "/dashboard")
  and not (ip.src in {<OFFICE_STATIC_IPS>})
  ```
  Action: `Managed Challenge` (or `Block` if strictly static-IP internal).

- **Rule 2 — Block Common Exploit & Config Probes:**
  ```
  (http.request.uri.path contains ".env" or http.request.uri.path contains ".git" or http.request.uri.path contains "wp-login" or http.request.uri.path contains "xmlrpc")
  ```
  Action: `Block` (defense in depth alongside Django `CloudflareAndBotProtectionMiddleware`).

## 4. Rate Limiting Rules
- **Login & 2FA Brute-Force Shield:**
  - Path matches `/dashboard/login/`, `/dashboard/2fa/verify/`, `/admin/login/` (POST)
  - Threshold: `5 requests per 60 seconds` per IP -> Action: `Block` for `15 minutes`
- **Public Search API Shield:**
  - Path matches `/api/search-suggest/`
  - Threshold: `60 requests per 60 seconds` per IP -> Action: `Managed Challenge` / `429`

## 5. Bot & DDoS Protection
- Enable **Bot Fight Mode** (or **Super Bot Fight Mode** on Pro/Business plans).
- Enable **Browser Integrity Check** and set **DDoS Attack Protection** HTTP L7 sensitivity to `High`.
- Configure **Cache Rules**: `Bypass Cache` for `/admin/*`, `/dashboard/*`, `/api/*`, and `/contact/`.
