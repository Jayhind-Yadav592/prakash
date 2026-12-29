"""
Production security middlewares for PRC SURGICAL:
1. CloudflareAndBotProtectionMiddleware — Origin verification, exploit-scanner blocking, path traversal defense.
2. Admin2FAEnforcementMiddleware — Brute-force protection on /admin/login/, 2FA session enforcement across /admin/ & /dashboard/.
3. SecurityHeadersMiddleware — Hardened CSP, Permissions-Policy, Referrer-Policy, Clickjacking & cache-control headers.
"""

import hmac
import re
import urllib.parse
from urllib.parse import quote, unquote

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect

from .security_utils import (
    get_client_ip,
    get_or_create_security_profile,
    handle_post_login_security_checks,
    is_login_locked,
    log_security_event,
    record_failed_login,
    reset_failed_login,
)
from .seo_utils import is_preview_request

# Paths commonly probed by automated vulnerability scanners & bots
SCANNER_PATH_RE = re.compile(
    r'(?:^|/)(?:\.env(?:\..*)?|\.git(?:/.*)?|\.svn(?:/.*)?|\.htaccess|\.htpasswd|'
    r'wp-login\.php|wp-admin(?:/.*)?|wp-content(?:/.*)?|xmlrpc\.php|'
    r'phpmyadmin(?:/.*)?|pma(?:/.*)?|cgi-bin(?:/.*)?|eval-stdin\.php|'
    r'\.aws(?:/.*)?|server-status|actuator(?:/.*)?)$',
    re.IGNORECASE,
)

TRAVERSAL_RE = re.compile(r'(\.\./|\.\.\\|%2e%2e|%252e%252e|\x00)', re.IGNORECASE)


class CloudflareAndBotProtectionMiddleware:
    """Protect origin server behind Cloudflare WAF/Proxy and block common automated probes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # 1. Optional strict Cloudflare Origin shared-secret enforcement (prevents direct-to-origin WAF bypass)
        if getattr(settings, 'REQUIRE_CLOUDFLARE_ORIGIN_SECRET', False):
            expected = getattr(settings, 'CLOUDFLARE_ORIGIN_SECRET', '')
            presented = request.META.get('HTTP_X_ORIGIN_VERIFY', '')
            if not expected or not hmac.compare_digest(presented, expected):
                log_security_event(
                    request, 'ORIGIN_BYPASS_BLOCKED', severity='CRITICAL',
                    details='Direct origin request without valid Cloudflare X-Origin-Verify header'
                )
                return HttpResponseForbidden('Direct origin access is forbidden.')

        # 2. Block path traversal & null-byte injection attempts
        raw_path = request.META.get('PATH_INFO', '') or request.path or ''
        decoded_path = unquote(raw_path)
        query_str = request.META.get('QUERY_STRING', '') or ''
        if TRAVERSAL_RE.search(raw_path) or TRAVERSAL_RE.search(decoded_path) or '\x00' in query_str:
            log_security_event(
                request, 'TRAVERSAL_PROBE', severity='WARNING',
                details=f"Blocked suspicious path/query pattern from {get_client_ip(request)}"
            )
            return HttpResponseForbidden('Invalid request path.')

        # 3. Block common scanner probes before routing/DB hits
        if SCANNER_PATH_RE.search(decoded_path):
            log_security_event(
                request, 'BOT_PROBE', severity='WARNING',
                details=f"Blocked scanner probe: {decoded_path[:120]}"
            )
            return HttpResponseForbidden('Access denied.')

        # 4. Future custom-domain canonical 301 redirect (disabled while vercel.app is primary)
        if getattr(settings, 'CANONICAL_REDIRECT_ENABLED', False):
            host_only = (request.get_host() or '').split(':')[0].lower()
            primary_base = getattr(settings, 'SITE_BASE_URL', '').strip().rstrip('/')
            primary_host = urllib.parse.urlparse(primary_base).netloc.split(':')[0].lower()
            if (
                primary_host
                and host_only
                and host_only not in (primary_host, 'localhost', '127.0.0.1', '[::1]', 'testserver')
            ):
                return redirect(f"{primary_base}{request.get_full_path()}", permanent=True)

        return self.get_response(request)


class Admin2FAEnforcementMiddleware:
    """
    Enforces brute-force lockout on /admin/login/, respects ENABLE_ADMIN_LOGIN toggle,
    and requires verified TOTP 2FA session for all 2FA-enabled admins across both /admin/ and /dashboard/.
    """

    EXEMPT_DASHBOARD_PATHS = (
        '/dashboard/login/',
        '/dashboard/logout/',
        '/dashboard/2fa/verify/',
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or ''

        # Optional attack-surface reduction: allow disabling built-in Django /admin/ in production
        if path.startswith('/admin/') and not getattr(settings, 'ENABLE_ADMIN_LOGIN', True):
            return HttpResponse('Not Found', status=404)

        # Brute-force & lockout guard specifically on built-in Django /admin/login/
        if path.rstrip('/') == '/admin/login' and request.method == 'POST':
            username = (request.POST.get('username') or '').strip()
            locked, wait_secs = is_login_locked(request, username)
            if locked:
                log_security_event(
                    request, 'LOCKOUT_BLOCKED', severity='WARNING',
                    username=username, details=f"Blocked locked login on /admin/login/ ({wait_secs}s left)"
                )
                return HttpResponse(
                    f'<h1>429 Too Many Login Attempts</h1>'
                    f'<p>Too many failed login attempts. Please wait {max(1, wait_secs // 60)} minute(s) before retrying.</p>',
                    status=429,
                )

            response = self.get_response(request)
            if request.user.is_authenticated:
                reset_failed_login(request, request.user)
                handle_post_login_security_checks(request, request.user)
                log_security_event(request, 'ADMIN_LOGIN_SUCCESS', user=request.user, details='Logged in via /admin/login/')
                profile = get_or_create_security_profile(request.user)
                if profile and profile.totp_enabled:
                    return redirect(f"/dashboard/2fa/verify/?next={quote('/admin/', safe='')}")
                if getattr(settings, 'REQUIRE_ADMIN_2FA', False):
                    return redirect('/dashboard/security/')
            else:
                record_failed_login(request, username, reason='Failed Django /admin/login/ authentication')
            return response

        # Enforce 2FA verification across /admin/ and /dashboard/ routes
        is_admin_route = path.startswith('/admin/')
        is_dashboard_route = path.startswith('/dashboard/') and path not in self.EXEMPT_DASHBOARD_PATHS

        if (is_admin_route or is_dashboard_route) and getattr(request, 'user', None) and request.user.is_authenticated:
            if not (request.user.is_active and (request.user.is_staff or request.user.is_superuser)):
                return HttpResponseForbidden('Administrative access required.')

            profile = get_or_create_security_profile(request.user)
            if profile and profile.totp_enabled:
                verified_ok = (
                    request.session.get('_2fa_verified') is True
                    and request.session.get('_2fa_user_id') == request.user.pk
                )
                if not verified_ok:
                    return redirect(f"/dashboard/2fa/verify/?next={quote(request.get_full_path(), safe='')}")
            elif getattr(settings, 'REQUIRE_ADMIN_2FA', False) and path != '/dashboard/security/':
                return redirect('/dashboard/security/')

        return self.get_response(request)


class SecurityHeadersMiddleware:
    """
    Injects modern browser security headers (CSP, Permissions-Policy, Referrer-Policy,
    X-Frame-Options, nosniff, COOP) and strict no-store cache headers on sensitive routes.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path or ''

        # Strict Content-Security-Policy calibrated to allow site's existing Tailwind/Fonts/Translate/GA4 assets
        upgrade_directive = "upgrade-insecure-requests; " if (not settings.DEBUG and request.is_secure()) else ""
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' "
            "https://cdn.tailwindcss.com https://translate.google.com "
            "https://translate.googleapis.com https://translate-pa.googleapis.com https://www.gstatic.com "
            "https://www.googletagmanager.com https://www.google-analytics.com https://static.cloudflareinsights.com; "
            "style-src 'self' 'unsafe-inline' "
            "https://fonts.googleapis.com https://cdnjs.cloudflare.com "
            "https://www.gstatic.com https://translate.googleapis.com; "
            "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com; "
            "img-src 'self' data: blob: https://res.cloudinary.com "
            "https://*.gstatic.com https://*.googleapis.com https://www.google-analytics.com https://www.googletagmanager.com https:; "
            "connect-src 'self' https://translate.googleapis.com https://translate-pa.googleapis.com https://translate.google.com "
            "https://www.google-analytics.com https://*.google-analytics.com https://*.analytics.google.com https://www.googletagmanager.com https://cloudflareinsights.com; "
            "frame-src 'self' https://translate.google.com; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            + upgrade_directive
        ).strip()

        response.setdefault('Content-Security-Policy', csp)
        response.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=(), usb=()')
        response.setdefault('Referrer-Policy', getattr(settings, 'SECURE_REFERRER_POLICY', 'strict-origin-when-cross-origin'))
        response.setdefault('X-Content-Type-Options', 'nosniff')
        response.setdefault('X-Frame-Options', getattr(settings, 'X_FRAME_OPTIONS', 'DENY'))
        response.setdefault('Cross-Origin-Opener-Policy', getattr(settings, 'SECURE_CROSS_ORIGIN_OPENER_POLICY', 'same-origin'))

        # Never cache authenticated admin/dashboard, private APIs, or ANY HTML page containing a CSRF token
        content_type = response.get('Content-Type', '')
        has_csrf_token = (
            'text/html' in content_type
            and hasattr(response, 'content')
            and b'csrfmiddlewaretoken' in response.content
        )
        if (
            has_csrf_token
            or path.startswith('/dashboard/')
            or path.startswith('/admin/')
            or path.startswith('/api/v1/')
            or path == '/contact/'
        ):
            response['Cache-Control'] = 'private, no-store, no-cache, must-revalidate, max-age=0'
            response['Pragma'] = 'no-cache'
            response['Expires'] = '0'

        # Emit X-Robots-Tag: noindex on Vercel/Render preview deployments only (never on primary production)
        if is_preview_request(request):
            response['X-Robots-Tag'] = 'noindex, nofollow'

        return response
