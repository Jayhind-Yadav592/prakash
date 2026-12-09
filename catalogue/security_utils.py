"""
Core production security utilities for PRC SURGICAL (Django MVT + PostgreSQL).

Provides:
- Safe `.env` loader without exposing secrets
- Trusted client IP & Cloudflare Ray resolution
- Pure-stdlib authenticated encryption (HMAC-SHA256 CTR + Encrypt-then-MAC) for 2FA seeds and backups
- RFC 6238 TOTP 2FA + single-use salted backup codes + inline SVG QR generation
- Cache/DB brute-force lockout & sliding-window API rate limiting
- Granular RBAC checks (superadmin, catalog_editor, viewer)
- Strict file upload validation (size, extension, MIME/Pillow decode, UUID naming) & SSRF-safe URL checks
- Structured security audit logging and suspicious login detection
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import struct
import time
import urllib.parse
import urllib.request
import uuid
from datetime import timedelta
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import OperationalError, ProgrammingError
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from PIL import Image, UnidentifiedImageError

security_logger = logging.getLogger('security')

# Upload constraints
ALLOWED_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
ALLOWED_PILLOW_FORMATS = {'PNG', 'JPEG', 'WEBP'}
MAX_IMAGE_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_DIMENSION = 6000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_DIMENSION * MAX_IMAGE_DIMENSION

# Auth protection defaults
DEFAULT_MAX_LOGIN_ATTEMPTS = 5
DEFAULT_LOCKOUT_SECONDS = 900  # 15 minutes

ROLE_HIERARCHY = {
    'viewer': 1,
    'catalog_editor': 2,
    'superadmin': 3,
}

# Dangerous SSRF hostnames / networks
BLOCKED_HOSTNAMES = {'localhost', 'localhost.localdomain', 'metadata.google.internal', 'metadata'}


def load_env_file(env_path: Path):
    """Load key=value pairs from a local .env file without overriding already-set process env vars."""
    if not env_path.exists() or not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding='utf-8').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()
            if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


def get_client_ip(request) -> str:
    """
    Resolve client IP safely without trusting arbitrary client-spoofed X-Forwarded-For headers.

    - Behind Cloudflare (CLOUDFLARE_PROXIED=True), use CF-Connecting-IP if valid IP.
    - Behind Vercel/Render proxy, prefer X-Real-IP or rightmost proxy-appended IP, fallback REMOTE_ADDR.
    """
    if getattr(settings, 'CLOUDFLARE_PROXIED', False):
        cf_ip = request.META.get('HTTP_CF_CONNECTING_IP', '').strip()
        if _is_valid_ip(cf_ip):
            return cf_ip

    real_ip = request.META.get('HTTP_X_REAL_IP', '').strip()
    if _is_valid_ip(real_ip):
        return real_ip

    # Only inspect X-Forwarded-For rightmost hop added by immediate reverse proxy
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if xff:
        parts = [p.strip() for p in xff.split(',') if p.strip()]
        if parts and _is_valid_ip(parts[-1]):
            return parts[-1]

    remote = request.META.get('REMOTE_ADDR', '0.0.0.0').strip()
    return remote if _is_valid_ip(remote) else '0.0.0.0'


def get_cf_ray(request) -> str:
    """Return Cloudflare CF-Ray header truncated safely for security log correlation."""
    return (request.META.get('HTTP_CF_RAY') or '')[:64]


def _is_valid_ip(value: str) -> bool:
    if not value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def get_safe_redirect_url(request, candidate: str, fallback: str = 'dashboard:home') -> str:
    """Prevent Open Redirect attacks by strictly allowing local relative URLs matching request host."""
    if not candidate or not isinstance(candidate, str):
        return fallback
    cleaned = candidate.strip()
    # Disallow protocol-relative tricks like //evil.com or backslash variants /\evil.com
    if cleaned.startswith('//') or cleaned.startswith('/\\') or cleaned == 'dashboard:login':
        return fallback
    allowed_hosts = {request.get_host()}
    if url_has_allowed_host_and_scheme(cleaned, allowed_hosts=allowed_hosts, require_https=request.is_secure()):
        return cleaned
    return fallback


# ---------------------------------------------------------------------------
# Authenticated Encryption (Pure-Stdlib Encrypt-then-MAC, Zero Bloat)
# ---------------------------------------------------------------------------

def _derive_keys(purpose: bytes, master_secret: str = None):
    raw_secret = (master_secret or settings.SECRET_KEY or '').encode('utf-8')
    enc_key = hashlib.pbkdf2_hmac('sha256', raw_secret, b'prcsurgical-enc-' + purpose, 10000, dklen=32)
    mac_key = hashlib.pbkdf2_hmac('sha256', raw_secret, b'prcsurgical-mac-' + purpose, 10000, dklen=32)
    return enc_key, mac_key


def _ctr_xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    offset = 0
    counter = 0
    while offset < len(data):
        block = hmac.new(key, nonce + struct.pack('>Q', counter), hashlib.sha256).digest()
        chunk = data[offset:offset + len(block)]
        for i, b in enumerate(chunk):
            out[offset + i] = b ^ block[i]
        offset += len(block)
        counter += 1
    return bytes(out)


def encrypt_bytes(plaintext: bytes, purpose: bytes = b'totp-secret-v1', master_secret: str = None) -> bytes:
    """Encrypt bytes using SHA-256 CTR + HMAC-SHA256 (Encrypt-then-MAC)."""
    enc_key, mac_key = _derive_keys(purpose, master_secret=master_secret)
    nonce = secrets.token_bytes(16)
    ciphertext = _ctr_xor(enc_key, nonce, plaintext)
    mac = hmac.new(mac_key, b'v1|' + nonce + ciphertext, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(b'v1|' + nonce + mac + ciphertext)


def decrypt_bytes(token: bytes, purpose: bytes = b'totp-secret-v1', master_secret: str = None) -> bytes:
    """Verify HMAC-SHA256 tag in constant time and decrypt payload."""
    raw = base64.urlsafe_b64decode(token)
    if not raw.startswith(b'v1|') or len(raw) < 3 + 16 + 32:
        raise ValueError('Invalid encrypted token format.')
    nonce = raw[3:19]
    mac = raw[19:51]
    ciphertext = raw[51:]
    enc_key, mac_key = _derive_keys(purpose, master_secret=master_secret)
    expected_mac = hmac.new(mac_key, b'v1|' + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected_mac):
        raise ValueError('Encrypted payload authentication failed.')
    return _ctr_xor(enc_key, nonce, ciphertext)


def encrypt_secret(plaintext: str) -> str:
    return encrypt_bytes(plaintext.encode('utf-8'), purpose=b'totp-secret-v1').decode('ascii')


def decrypt_secret(encrypted_text: str) -> str:
    return decrypt_bytes(encrypted_text.encode('ascii'), purpose=b'totp-secret-v1').decode('utf-8')


# ---------------------------------------------------------------------------
# RFC 6238 TOTP Two-Factor Authentication & Single-Use Backup Codes
# ---------------------------------------------------------------------------

def generate_totp_secret() -> str:
    """Generate a cryptographically random 160-bit Base32 TOTP secret (RFC 4648)."""
    return base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')


def _totp_at_step(secret_b32: str, counter: int, digits: int = 6) -> str:
    normalized = secret_b32.strip().upper()
    pad_len = (-len(normalized)) % 8
    key = base64.b32decode(normalized + ('=' * pad_len))
    msg = struct.pack('>Q', counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def generate_totp_code(secret_b32: str, for_time: int = None) -> str:
    now = int(for_time if for_time is not None else time.time())
    return _totp_at_step(secret_b32, now // 30)


def verify_totp_code(secret_b32: str, code: str, last_used_step: int = None, window: int = 1):
    """
    Verify 6-digit TOTP code against current +-window steps with replay prevention.
    Returns (is_valid: bool, matched_step: int | None).
    """
    cleaned = re.sub(r'\s+', '', code or '')
    if not re.fullmatch(r'\d{6}', cleaned):
        return False, None
    current_step = int(time.time()) // 30
    for delta in range(-window, window + 1):
        step = current_step + delta
        if last_used_step is not None and step <= last_used_step:
            continue
        candidate = _totp_at_step(secret_b32, step)
        if hmac.compare_digest(candidate, cleaned):
            return True, step
    return False, None


def build_otpauth_uri(username: str, secret_b32: str, issuer: str = 'PRC Surgical Admin') -> str:
    label = urllib.parse.quote(f"{issuer}:{username}")
    params = urllib.parse.urlencode({'secret': secret_b32, 'issuer': issuer, 'algorithm': 'SHA1', 'digits': '6', 'period': '30'})
    return f"otpauth://totp/{label}?{params}"


def render_qr_svg(otpauth_uri: str) -> str:
    """Render an inline SVG QR code without disk writes."""
    import segno
    qr = segno.make(otpauth_uri, error='M')
    return qr.svg_inline(scale=5, border=2, dark='#14233B', light='#FFFFFF')


def generate_backup_codes(count: int = 8):
    """Generate human-readable single-use backup recovery codes and their salted hashes."""
    plaintext_codes = []
    hashed_codes = []
    alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    for _ in range(count):
        raw = ''.join(secrets.choice(alphabet) for _ in range(10))
        formatted = f"{raw[:5]}-{raw[5:]}"
        plaintext_codes.append(formatted)
        hashed_codes.append(make_password(raw))
    return plaintext_codes, hashed_codes


def verify_and_consume_backup_code(profile, submitted_code: str) -> bool:
    """Validate and consume a single-use backup code from UserSecurityProfile."""
    normalized = re.sub(r'[\s\-]+', '', (submitted_code or '').upper())
    if len(normalized) < 8 or not profile.backup_codes_hashes:
        return False
    hashes = list(profile.backup_codes_hashes)
    for idx, stored_hash in enumerate(hashes):
        if check_password(normalized, stored_hash):
            del hashes[idx]
            profile.backup_codes_hashes = hashes
            profile.save(update_fields=['backup_codes_hashes', 'updated_at'])
            return True
    return False


# ---------------------------------------------------------------------------
# Role-Based Access Control (RBAC) & Security Profiles
# ---------------------------------------------------------------------------

def get_or_create_security_profile(user):
    """Safely fetch or initialize UserSecurityProfile for a User (tolerates pre-migration runs)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    from .models import UserSecurityProfile
    try:
        profile, created = UserSecurityProfile.objects.get_or_create(
            user=user,
            defaults={'role': 'superadmin' if user.is_superuser else 'viewer'}
        )
        if created is False and user.is_superuser and profile.role != 'superadmin':
            profile.role = 'superadmin'
            profile.save(update_fields=['role', 'updated_at'])
        return profile
    except (OperationalError, ProgrammingError):
        return None


def get_user_role(user) -> str:
    """Resolve user RBAC role cleanly (`superadmin`, `catalog_editor`, `viewer`, or `none`)."""
    if not user or not user.is_authenticated or not user.is_active:
        return 'none'
    if user.is_superuser:
        return 'superadmin'
    if not user.is_staff:
        return 'none'
    profile = get_or_create_security_profile(user)
    if profile and profile.role in ROLE_HIERARCHY:
        return profile.role
    # Fallback when profile table is unavailable pre-migration: check explicit perms
    if user.has_perm('catalogue.delete_medicine'):
        return 'superadmin'
    if user.has_perm('catalogue.change_medicine') or user.has_perm('catalogue.add_medicine'):
        return 'catalog_editor'
    return 'viewer'


def user_has_role(user, minimum_role: str) -> bool:
    role = get_user_role(user)
    return ROLE_HIERARCHY.get(role, 0) >= ROLE_HIERARCHY.get(minimum_role, 99)


def rbac_required(minimum_role: str = 'viewer'):
    """Decorator enforcing authenticated active staff status plus RBAC role tier."""
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated or not request.user.is_active:
                from django.contrib.auth.views import redirect_to_login
                return redirect_to_login(request.get_full_path(), login_url='dashboard:login')
            if not (request.user.is_staff or request.user.is_superuser):
                log_security_event(
                    request, 'RBAC_DENIED', severity='WARNING',
                    details=f"Non-staff user blocked from {request.path}"
                )
                raise PermissionDenied('Staff access required.')
            if not user_has_role(request.user, minimum_role):
                log_security_event(
                    request, 'RBAC_DENIED', severity='WARNING',
                    user=request.user,
                    details=f"Role '{get_user_role(request.user)}' denied (requires '{minimum_role}') on {request.path}"
                )
                return HttpResponse(
                    '<h1>403 Forbidden</h1><p>Insufficient role permissions for this operation.</p>',
                    status=403
                )
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator


# ---------------------------------------------------------------------------
# Rate Limiting & Brute-Force Lockout
# ---------------------------------------------------------------------------

def check_rate_limit(scope: str, identifier: str, limit: int, window_seconds: int):
    """
    Cache-backed fixed/sliding window rate limiter.
    Returns (allowed: bool, remaining: int, retry_after: int).
    """
    key_hash = hashlib.sha256(f"{scope}:{identifier}".encode('utf-8')).hexdigest()[:32]
    cache_key = f"rl:{key_hash}"
    reset_key = f"rl_reset:{key_hash}"
    now = int(time.time())
    expires_at = cache.get(reset_key)
    if expires_at is None or expires_at <= now:
        cache.set(cache_key, 1, timeout=window_seconds)
        cache.set(reset_key, now + window_seconds, timeout=window_seconds)
        return True, max(0, limit - 1), 0

    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, 1, timeout=max(1, expires_at - now))
        return True, max(0, limit - 1), 0

    retry_after = max(1, expires_at - now)
    if count > limit:
        return False, 0, retry_after
    return True, max(0, limit - count), 0


def is_login_locked(request, username: str):
    """Check both IP+username cache lockout and DB UserSecurityProfile.locked_until."""
    ip = get_client_ip(request)
    norm_user = (username or '').strip().lower()
    cache_lock_key = f"lock:{hashlib.sha256(f'{ip}:{norm_user}'.encode()).hexdigest()[:24]}"
    ip_lock_key = f"lock_ip:{hashlib.sha256(ip.encode()).hexdigest()[:24]}"

    locked_until_ts = cache.get(cache_lock_key) or cache.get(ip_lock_key)
    now_ts = int(time.time())
    if locked_until_ts and locked_until_ts > now_ts:
        return True, int(locked_until_ts - now_ts)

    if norm_user:
        try:
            from django.contrib.auth import get_user_model
            from .models import UserSecurityProfile
            User = get_user_model()
            user = User.objects.filter(username__iexact=norm_user).first()
            if user:
                profile = UserSecurityProfile.objects.filter(user=user).first()
                if profile and profile.locked_until and profile.locked_until > timezone.now():
                    remaining = int((profile.locked_until - timezone.now()).total_seconds())
                    return True, max(1, remaining)
        except (OperationalError, ProgrammingError):
            pass
    return False, 0


def record_failed_login(request, username: str, reason: str = 'Invalid credentials'):
    """Increment brute-force failure counters and enforce account/IP lockout cleanly."""
    ip = get_client_ip(request)
    norm_user = (username or '').strip().lower()
    max_attempts = getattr(settings, 'LOGIN_MAX_ATTEMPTS', DEFAULT_MAX_LOGIN_ATTEMPTS)
    lock_seconds = getattr(settings, 'LOGIN_LOCKOUT_SECONDS', DEFAULT_LOCKOUT_SECONDS)

    user_key = f"fail_u:{hashlib.sha256(f'{ip}:{norm_user}'.encode()).hexdigest()[:24]}"
    ip_key = f"fail_ip:{hashlib.sha256(ip.encode()).hexdigest()[:24]}"

    u_fails = (cache.get(user_key) or 0) + 1
    ip_fails = (cache.get(ip_key) or 0) + 1
    cache.set(user_key, u_fails, timeout=lock_seconds)
    cache.set(ip_key, ip_fails, timeout=lock_seconds)

    locked_now = False
    if u_fails >= max_attempts:
        locked_now = True
        cache_lock_key = f"lock:{hashlib.sha256(f'{ip}:{norm_user}'.encode()).hexdigest()[:24]}"
        cache.set(cache_lock_key, int(time.time()) + lock_seconds, timeout=lock_seconds)
    if ip_fails >= max_attempts * 3:
        locked_now = True
        ip_lock_key = f"lock_ip:{hashlib.sha256(ip.encode()).hexdigest()[:24]}"
        cache.set(ip_lock_key, int(time.time()) + lock_seconds, timeout=lock_seconds)

    target_user = None
    if norm_user:
        try:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            target_user = User.objects.filter(username__iexact=norm_user).first()
            if target_user:
                profile = get_or_create_security_profile(target_user)
                if profile:
                    profile.failed_login_count = (profile.failed_login_count or 0) + 1
                    if profile.failed_login_count >= max_attempts:
                        profile.locked_until = timezone.now() + timedelta(seconds=lock_seconds)
                        locked_now = True
                    profile.save(update_fields=['failed_login_count', 'locked_until', 'updated_at'])
        except (OperationalError, ProgrammingError):
            pass

    severity = 'CRITICAL' if locked_now else 'WARNING'
    log_security_event(
        request,
        'ACCOUNT_LOCKED' if locked_now else 'LOGIN_FAILED',
        severity=severity,
        username=norm_user or '(empty)',
        user=target_user,
        details=f"{reason} (attempt {u_fails}/{max_attempts}, locked={locked_now})"
    )
    if locked_now:
        _dispatch_security_alert(
            f"[PRC Surgical Security] Login lockout triggered for '{norm_user}' from IP {ip}",
            f"Lockout triggered after {u_fails} failed attempts.\nIP: {ip}\nCF-Ray: {get_cf_ray(request)}\nPath: {request.path}"
        )


def reset_failed_login(request, user):
    """Clear lockout counters upon verified authentication."""
    ip = get_client_ip(request)
    norm_user = (user.username or '').strip().lower()
    cache.delete(f"fail_u:{hashlib.sha256(f'{ip}:{norm_user}'.encode()).hexdigest()[:24]}")
    cache.delete(f"lock:{hashlib.sha256(f'{ip}:{norm_user}'.encode()).hexdigest()[:24]}")
    profile = get_or_create_security_profile(user)
    if profile and (profile.failed_login_count or profile.locked_until):
        profile.failed_login_count = 0
        profile.locked_until = None
        profile.save(update_fields=['failed_login_count', 'locked_until', 'updated_at'])


# ---------------------------------------------------------------------------
# File Upload & SSRF URL Security Validation
# ---------------------------------------------------------------------------

def sanitize_uploaded_filename(original_name: str, verified_ext: str) -> str:
    """Strip path traversal components and generate an unpredictable UUID filename."""
    clean_ext = verified_ext.lower()
    if clean_ext not in ALLOWED_IMAGE_EXTENSIONS:
        clean_ext = '.png'
    return f"{uuid.uuid4().hex}{clean_ext}"


def validate_image_upload(uploaded_file):
    """
    Strictly validate uploaded product/category images:
    1. Max size (5 MB) & non-empty
    2. Filename safety (no traversal, null bytes, or double executable extensions)
    3. Strict allowlist (.png, .jpg, .jpeg, .webp — blocks SVG XSS & active files)
    4. Real magic-byte / header decode via Pillow (`verify()`) & max dimensions (<=6000x6000)

    Returns (is_valid: bool, safe_filename_or_error: str).
    """
    if uploaded_file is None:
        return False, 'No file was provided.'

    raw_name = (getattr(uploaded_file, 'name', '') or '').strip()
    if not raw_name or '\x00' in raw_name or '..' in raw_name or '/' in raw_name or '\\' in raw_name:
        return False, 'Invalid filename detected.'

    # Disallow dangerous double extensions like payload.php.png or script.html.jpg
    lower_name = raw_name.lower()
    dangerous_parts = {'.php', '.phtml', '.js', '.html', '.htm', '.svg', '.exe', '.sh', '.py', '.bat', '.cgi', '.asp', '.aspx', '.jsp'}
    suffixes = Path(lower_name).suffixes
    if not suffixes or any(s in dangerous_parts for s in suffixes):
        return False, 'Disallowed or unsafe file extension.'

    ext = Path(lower_name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return False, f'Unsupported image type "{ext}". Allowed types: PNG, JPG, JPEG, WebP.'

    size = getattr(uploaded_file, 'size', None)
    if size is None or size <= 0:
        return False, 'Uploaded image file is empty.'
    if size > MAX_IMAGE_UPLOAD_BYTES:
        return False, 'Uploaded image exceeds the 5 MB maximum allowed file size.'

    try:
        uploaded_file.seek(0)
        with Image.open(uploaded_file) as img:
            img_format = (img.format or '').upper()
            width, height = img.size
            img.verify()
        if img_format not in ALLOWED_PILLOW_FORMATS:
            return False, 'File content does not match a permitted raster image format (PNG, JPEG, WebP).'
        if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
            return False, f'Image dimensions exceed the maximum allowed {MAX_IMAGE_DIMENSION}x{MAX_IMAGE_DIMENSION} pixels.'
        uploaded_file.seek(0)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        return False, f'Invalid or corrupted image file: {exc}'

    canonical_ext = {
        'PNG': '.png',
        'JPEG': '.jpg',
        'WEBP': '.webp',
    }.get(img_format, ext)
    return True, sanitize_uploaded_filename(raw_name, canonical_ext)


def validate_external_image_url(url: str):
    """Allow only HTTPS public CDN/image URLs and block SSRF/script URIs."""
    cleaned = (url or '').strip()
    if not cleaned:
        return True, ''
    if len(cleaned) > 500:
        return False, 'Image URL exceeds 500 characters.'
    if any(ch in cleaned for ch in ('\x00', '\r', '\n', ' ')):
        return False, 'Invalid whitespace or control characters in URL.'

    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() != 'https':
        return False, 'External image URLs must use HTTPS.'
    host = (parsed.hostname or '').lower().strip('.')
    if not host or host in BLOCKED_HOSTNAMES or host.endswith('.local') or host.endswith('.internal'):
        return False, 'Private or local network hostnames are prohibited in image URLs.'
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved or ip_obj.is_multicast:
            return False, 'Private or internal IP addresses are prohibited in image URLs.'
    except ValueError:
        pass
    return True, cleaned


# ---------------------------------------------------------------------------
# Input Validation & Sanitization
# ---------------------------------------------------------------------------

def sanitize_search_query(raw_query: str, max_length: int = 100) -> str:
    """Strip ASCII control chars and enforce length caps on search queries."""
    if not raw_query or not isinstance(raw_query, str):
        return ''
    cleaned = re.sub(r'[\x00-\x1f\x7f]', '', raw_query).strip()
    return cleaned[:max_length]


def sanitize_text_input(raw_text: str, max_length: int = 2000) -> str:
    """Clean control chars (keeping normal newlines/tabs) and cap field length."""
    if not raw_text or not isinstance(raw_text, str):
        return ''
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', raw_text).strip()
    return cleaned[:max_length]


def parse_positive_int(raw_val):
    """Safely parse positive integer query/form IDs without throwing ValueError."""
    if raw_val in (None, ''):
        return None
    try:
        val = int(str(raw_val).strip())
        return val if val > 0 else None
    except (ValueError, TypeError):
        return None


CONTACT_FORM_TS_SALT = 'prc-contact-form-ts'
URL_SPAM_RE = re.compile(r'(?:https?://|www\.)', re.IGNORECASE)


def _sanitize_single_line(raw_text: str, max_length: int) -> str:
    """Collapse newlines/tabs and control chars into safe single-line text."""
    if not raw_text or not isinstance(raw_text, str):
        return ''
    cleaned = re.sub(r'[\r\n\t\x00-\x1f\x7f]+', ' ', raw_text)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    return cleaned[:max_length]


def generate_contact_form_token() -> str:
    """Create a short-lived signed timestamp token for contact form anti-bot timing checks."""
    return signing.dumps({'ts': round(time.time(), 3)}, salt=CONTACT_FORM_TS_SALT)


def check_contact_spam_submission(post_data, min_submit_seconds: float = 2.0):
    """Detect automated spam submissions via honeypot, signed render timing, and URL flood checks."""
    if (post_data.get('website') or '').strip():
        return True, 'honeypot'

    token = (post_data.get('contact_ts') or '').strip()
    if token:
        try:
            payload = signing.loads(token, salt=CONTACT_FORM_TS_SALT, max_age=7200)
            elapsed = time.time() - float(payload.get('ts', 0))
            if elapsed < min_submit_seconds:
                return True, 'too_fast'
        except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
            return True, 'invalid_token'

    for single_field in ('name', 'company', 'country', 'product'):
        if URL_SPAM_RE.search(str(post_data.get(single_field, '') or '')):
            return True, f'url_in_{single_field}'

    message_urls = URL_SPAM_RE.findall(str(post_data.get('message', '') or ''))
    if len(message_urls) > 2:
        return True, 'excessive_urls'

    return False, ''


def validate_contact_payload(post_data):
    """Validate & sanitize B2B inquiry form inputs safely in memory."""
    raw_email = str(post_data.get('email', '') or '')
    has_header_break = ('\r' in raw_email or '\n' in raw_email)

    name = _sanitize_single_line(post_data.get('name', ''), 120)
    company = _sanitize_single_line(post_data.get('company', ''), 160)
    email = _sanitize_single_line(raw_email, 180)
    phone = _sanitize_single_line(post_data.get('phone', ''), 40)
    country = _sanitize_single_line(post_data.get('country', ''), 100)
    product = _sanitize_single_line(post_data.get('product', ''), 180)
    message = sanitize_text_input(post_data.get('message', ''), 3000)

    errors = []
    if len(name) < 2:
        errors.append('Please enter a valid full name.')

    email_valid = False
    if not has_header_break and email:
        try:
            validate_email(email)
            email_valid = True
        except ValidationError:
            email_valid = False
    if not email_valid:
        errors.append('Please enter a valid business email address.')

    phone_digits = re.sub(r'\D', '', phone)
    if len(phone_digits) < 7 or len(re.sub(r'[^\d+]', '', phone)) < 7:
        errors.append('Please enter a valid phone or WhatsApp number.')
    if len(product) < 2:
        errors.append('Please specify the product name or molecule.')
    if len(message) < 5:
        errors.append('Please provide inquiry details or estimated quantity.')

    return errors, {
        'name': name,
        'company': company,
        'email': email,
        'phone': phone,
        'country': country,
        'product': product,
        'message': message,
    }


# ---------------------------------------------------------------------------
# Security Audit Logging & Suspicious Login Alerts
# ---------------------------------------------------------------------------

def log_security_event(request, event_type: str, severity: str = 'INFO', user=None, username: str = '', details: str = ''):
    """Write structured security telemetry to logger AND persist SecurityAuditLog safely."""
    ip = get_client_ip(request) if request else '0.0.0.0'
    cf_ray = get_cf_ray(request) if request else ''
    ua = ((request.META.get('HTTP_USER_AGENT') or '')[:300]) if request else ''
    path = ((request.path or '')[:300]) if request else ''
    actor = user if (user is not None and getattr(user, 'is_authenticated', False)) else (
        request.user if (request and getattr(request, 'user', None) and request.user.is_authenticated) else None
    )
    resolved_username = (username or (actor.username if actor else '') or 'anonymous')[:150]

    payload = {
        'event': event_type,
        'severity': severity,
        'username': resolved_username,
        'ip': ip,
        'cf_ray': cf_ray,
        'path': path,
        'details': (details or '')[:500],
    }
    log_fn = {
        'CRITICAL': security_logger.critical,
        'ERROR': security_logger.error,
        'WARNING': security_logger.warning,
    }.get(severity, security_logger.info)
    log_fn(json.dumps(payload, ensure_ascii=False))

    try:
        from .models import SecurityAuditLog
        SecurityAuditLog.objects.create(
            event_type=event_type[:50],
            severity=severity[:16],
            username=resolved_username,
            user=actor if (actor and actor.pk) else None,
            ip_address=ip[:64],
            cf_ray=cf_ray,
            user_agent=ua,
            path=path,
            details=(details or '')[:1000],
        )
    except (OperationalError, ProgrammingError):
        pass


def handle_post_login_security_checks(request, user) -> bool:
    """
    Track login IP/device metadata, detect anomalies (new IP or User-Agent),
    and emit suspicious login alerts when anomalies are detected.
    Returns True if suspicious anomaly detected.
    """
    ip = get_client_ip(request)
    ua = (request.META.get('HTTP_USER_AGENT') or '').encode('utf-8')
    ua_hash = hashlib.sha256(ua).hexdigest()
    profile = get_or_create_security_profile(user)
    is_anomaly = False

    if profile:
        prev_ip = profile.last_login_ip or ''
        prev_ua_hash = profile.last_user_agent_hash or ''
        if prev_ip and (prev_ip != ip or (prev_ua_hash and prev_ua_hash != ua_hash)):
            is_anomaly = True
            log_security_event(
                request,
                'SUSPICIOUS_LOGIN',
                severity='WARNING',
                user=user,
                details=f"New login context detected (prev_ip={prev_ip}, new_ip={ip})"
            )
            _dispatch_security_alert(
                f"[PRC Surgical Security] New location/device login for '{user.username}'",
                f"User: {user.username}\nPrevious IP: {prev_ip}\nNew IP: {ip}\nCF-Ray: {get_cf_ray(request)}"
            )
        profile.last_login_ip = ip[:64]
        profile.last_user_agent_hash = ua_hash
        profile.last_login_at = timezone.now()
        profile.save(update_fields=['last_login_ip', 'last_user_agent_hash', 'last_login_at', 'updated_at'])

    return is_anomaly


def _dispatch_security_alert(subject: str, message: str):
    """Dispatch non-blocking email/webhook notification when configured in production env."""
    alert_email = getattr(settings, 'SECURITY_ALERT_EMAIL', '')
    if alert_email:
        try:
            send_mail(
                subject=subject[:180],
                message=message[:2000],
                from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'security@prcsurgical.local'),
                recipient_list=[alert_email],
                fail_silently=True,
            )
        except Exception:
            pass

    webhook_url = getattr(settings, 'SECURITY_ALERT_WEBHOOK_URL', '')
    if webhook_url and webhook_url.startswith('https://'):
        try:
            req = urllib.request.Request(
                webhook_url,
                data=json.dumps({'text': f"{subject}\n{message}"}).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            urllib.request.urlopen(req, timeout=2)
        except Exception:
            pass


def api_json_error(message: str, status: int = 400, extra: dict = None) -> JsonResponse:
    body = {'error': message, 'status': status}
    if extra:
        body.update(extra)
    return JsonResponse(body, status=status)
