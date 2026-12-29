"""
Django settings for medicarehub project (Production-Hardened Configuration).
"""

import os
import secrets
import sys
import urllib.parse
from pathlib import Path

import cloudinary
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

from catalogue.security_utils import load_env_file

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load local .env file if present (never committed to source control)
load_env_file(BASE_DIR / '.env')

IS_TEST_RUN = (len(sys.argv) > 1 and sys.argv[1] == 'test') or ('pytest' in sys.modules)

# Fail-closed DEBUG default: False in production unless explicitly enabled in local dev
DEBUG = os.environ.get('DEBUG', 'False').lower() in ('true', '1', 't')

# ---------------------------------------------------------------------------
# Cryptographic Secret Key Protection (Never hardcode production keys)
# ---------------------------------------------------------------------------
_env_secret_key = os.environ.get('SECRET_KEY', '').strip()
if _env_secret_key:
    SECRET_KEY = _env_secret_key
elif DEBUG or IS_TEST_RUN:
    # Ephemeral CSPRNG key for local dev / automated test execution only
    SECRET_KEY = secrets.token_urlsafe(64)
else:
    raise ImproperlyConfigured(
        "SECRET_KEY environment variable is required when DEBUG=False."
    )

if (not DEBUG) and (not IS_TEST_RUN):
    if len(SECRET_KEY) < 50 or SECRET_KEY.startswith('django-insecure-'):
        raise ImproperlyConfigured(
            "SECRET_KEY must be at least 50 high-entropy characters without 'django-insecure-' prefix."
        )

# ---------------------------------------------------------------------------
# Host & CSRF Origin Allowlists (Never use wildcard '*')
# ---------------------------------------------------------------------------
RENDER_EXTERNAL_HOSTNAME = os.environ.get('RENDER_EXTERNAL_HOSTNAME', '').strip().lower()
RENDER_EXTERNAL_URL = os.environ.get('RENDER_EXTERNAL_URL', '').strip().rstrip('/')
RENDER_PREVIEW = os.environ.get('IS_PULL_REQUEST', 'False').lower() in ('true', '1', 't')

_raw_hosts = os.environ.get('ALLOWED_HOSTS', '').strip()
if _raw_hosts:
    ALLOWED_HOSTS = [h.strip() for h in _raw_hosts.split(',') if h.strip() and h.strip() != '*']
else:
    ALLOWED_HOSTS = [
        '.onrender.com',
        'prakash-murex.vercel.app',
        '.vercel.app',
        'localhost',
        '127.0.0.1',
        '[::1]',
    ]

if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME != '*' and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

if IS_TEST_RUN and 'testserver' not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append('testserver')

_raw_csrf_origins = os.environ.get('CSRF_TRUSTED_ORIGINS', '').strip()
if _raw_csrf_origins:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in _raw_csrf_origins.split(',') if o.strip()]
else:
    CSRF_TRUSTED_ORIGINS = [
        'https://*.onrender.com',
        'https://prakash-murex.vercel.app',
        'https://*.vercel.app',
    ]

if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME != '*':
    _render_origin = f"https://{RENDER_EXTERNAL_HOSTNAME}"
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)

CSRF_FAILURE_VIEW = 'catalogue.views.csrf_failure_view'

# ---------------------------------------------------------------------------
# Application Definition & Security Middlewares
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sitemaps',
    'catalogue',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'catalogue.middleware.CloudflareAndBotProtectionMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'catalogue.middleware.Admin2FAEnforcementMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'catalogue.middleware.SecurityHeadersMiddleware',
]

ROOT_URLCONF = 'medicarehub.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'catalogue.seo_utils.seo_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'medicarehub.wsgi.application'

# ---------------------------------------------------------------------------
# PostgreSQL Database Configuration (TLS Required, Zero Hardcoded Credentials)
# ---------------------------------------------------------------------------
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
ALLOW_SQLITE_FALLBACK = os.environ.get('ALLOW_SQLITE_FALLBACK', 'False').lower() in ('true', '1', 't')

if DATABASE_URL:
    db_cfg = dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=int(os.environ.get('DB_CONN_MAX_AGE', '300')),
        conn_health_checks=True,
        ssl_require=True,
    )
    if 'postgresql' in db_cfg.get('ENGINE', '') or 'postgis' in db_cfg.get('ENGINE', ''):
        options = dict(db_cfg.get('OPTIONS', {}))
        options['sslmode'] = os.environ.get('PG_SSL_MODE', 'require')
        options['connect_timeout'] = int(os.environ.get('PG_CONNECT_TIMEOUT', '10'))
        pg_root_cert = os.environ.get('PG_SSL_ROOT_CERT', '').strip()
        if pg_root_cert:
            options['sslrootcert'] = pg_root_cert
        db_cfg['OPTIONS'] = options
    DATABASES = {'default': db_cfg}
elif DEBUG or IS_TEST_RUN or ALLOW_SQLITE_FALLBACK:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    raise ImproperlyConfigured(
        "DATABASE_URL environment variable is required in production. "
        "Provide a TLS-enabled PostgreSQL URI (e.g. postgresql://user:pass@host/db?sslmode=require)."
    )

if (not IS_TEST_RUN) and os.name == 'posix':
    import tempfile
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
            'LOCATION': os.path.join(tempfile.gettempdir(), 'prc_django_cache'),
            'TIMEOUT': 600,
            'OPTIONS': {'MAX_ENTRIES': 3000},
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'medicare-fast-cache',
            'TIMEOUT': 600,
        }
    }

# ---------------------------------------------------------------------------
# Authentication, Strong Password Policy & Hashing
# ---------------------------------------------------------------------------
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.BCryptSHA256PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
]

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 12},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# ---------------------------------------------------------------------------
# HTTPS, HSTS, Secure Sessions, Cookies & Security Headers
# ---------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = True

_enable_ssl_redirect = os.environ.get('SECURE_SSL_REDIRECT', 'True').lower() in ('true', '1', 't')
SECURE_SSL_REDIRECT = (not DEBUG) and (not IS_TEST_RUN) and _enable_ssl_redirect
SECURE_HSTS_SECONDS = 31536000 if (not DEBUG and not IS_TEST_RUN) else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = (not DEBUG and not IS_TEST_RUN)
SECURE_HSTS_PRELOAD = (not DEBUG and not IS_TEST_RUN)

SESSION_COOKIE_SECURE = (not DEBUG and not IS_TEST_RUN)
CSRF_COOKIE_SECURE = (not DEBUG and not IS_TEST_RUN)
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_AGE = int(os.environ.get('SESSION_COOKIE_AGE', '1800'))  # 30-minute idle session timeout
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

X_FRAME_OPTIONS = 'DENY'
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'
SECURE_CROSS_ORIGIN_OPENER_POLICY = 'same-origin'

# Request / File Upload Limits
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024  # 5 MB
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024  # 6 MB
DATA_UPLOAD_MAX_NUMBER_FIELDS = 250

# Admin / Cloudflare / Security Feature Toggles
ENABLE_ADMIN_LOGIN = os.environ.get('ENABLE_ADMIN_LOGIN', 'True').lower() in ('true', '1', 't')
REQUIRE_ADMIN_2FA = os.environ.get('REQUIRE_ADMIN_2FA', 'False').lower() in ('true', '1', 't')
LOGIN_MAX_ATTEMPTS = int(os.environ.get('LOGIN_MAX_ATTEMPTS', '5'))
LOGIN_LOCKOUT_SECONDS = int(os.environ.get('LOGIN_LOCKOUT_SECONDS', '900'))

CLOUDFLARE_PROXIED = os.environ.get('CLOUDFLARE_PROXIED', 'True').lower() in ('true', '1', 't')
REQUIRE_CLOUDFLARE_ORIGIN_SECRET = os.environ.get('REQUIRE_CLOUDFLARE_ORIGIN_SECRET', 'False').lower() in ('true', '1', 't')
CLOUDFLARE_ORIGIN_SECRET = os.environ.get('CLOUDFLARE_ORIGIN_SECRET', '').strip()

SECURITY_ALERT_EMAIL = os.environ.get('SECURITY_ALERT_EMAIL', '').strip()
SECURITY_ALERT_WEBHOOK_URL = os.environ.get('SECURITY_ALERT_WEBHOOK_URL', '').strip()
BACKUP_ENCRYPTION_KEY = os.environ.get('BACKUP_ENCRYPTION_KEY', '').strip()

# ---------------------------------------------------------------------------
# Buyer Inquiry Notification Settings (SMTP Email + Meta WhatsApp Cloud API)
# All credentials must be supplied via environment variables only.
# ---------------------------------------------------------------------------
EMAIL_BACKEND = os.environ.get('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend').strip()
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 't')
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False').lower() in ('true', '1', 't')
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '10'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.environ.get(
    'DEFAULT_FROM_EMAIL',
    EMAIL_HOST_USER or 'no-reply@prcsurgical.com',
).strip()
INQUIRY_RECIPIENT_EMAIL = os.environ.get(
    'INQUIRY_RECIPIENT_EMAIL',
    'info@prcsurgical.com',
).strip()

# Official Meta WhatsApp Cloud API only (graph.facebook.com)
META_WHATSAPP_ENABLED = os.environ.get('META_WHATSAPP_ENABLED', 'True').lower() in ('true', '1', 't')
META_WHATSAPP_API_VERSION = os.environ.get('META_WHATSAPP_API_VERSION', 'v21.0').strip()
META_WHATSAPP_PHONE_NUMBER_ID = os.environ.get('META_WHATSAPP_PHONE_NUMBER_ID', '').strip()
META_WHATSAPP_ACCESS_TOKEN = os.environ.get('META_WHATSAPP_ACCESS_TOKEN', '').strip()
META_WHATSAPP_RECIPIENT_NUMBER = os.environ.get('META_WHATSAPP_RECIPIENT_NUMBER', '').strip()
META_WHATSAPP_TEMPLATE_NAME = os.environ.get('META_WHATSAPP_TEMPLATE_NAME', '').strip()
META_WHATSAPP_TEMPLATE_LANGUAGE = os.environ.get('META_WHATSAPP_TEMPLATE_LANGUAGE', 'en_US').strip()
META_WHATSAPP_TIMEOUT = int(os.environ.get('META_WHATSAPP_TIMEOUT', '10'))

# SEO & Canonical Origin Settings (Single source of truth for canonicals, sitemap, robots, OG & schema)
_raw_site_base_url = os.environ.get('SITE_BASE_URL', '').strip().rstrip('/')
if _raw_site_base_url:
    SITE_BASE_URL = _raw_site_base_url
elif RENDER_EXTERNAL_URL:
    SITE_BASE_URL = RENDER_EXTERNAL_URL
else:
    SITE_BASE_URL = 'https://prakash-murex.vercel.app'
VERCEL_ENV = os.environ.get('VERCEL_ENV', '').strip().lower()
CANONICAL_REDIRECT_ENABLED = os.environ.get('CANONICAL_REDIRECT_ENABLED', 'False').lower() in ('true', '1', 't')
GA4_MEASUREMENT_ID = os.environ.get('GA4_MEASUREMENT_ID', 'G-EBGLCKNY2B').strip()

# ---------------------------------------------------------------------------
# Internationalization & Static Assets
# ---------------------------------------------------------------------------
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

WHITENOISE_USE_FINDERS = True
WHITENOISE_MANIFEST_STRICT = False
WHITENOISE_MAX_AGE = 31536000

# ---------------------------------------------------------------------------
# Cloudinary Configuration (Environment Variables Only — No Hardcoded Secrets)
# ---------------------------------------------------------------------------
CLOUDINARY_URL = os.environ.get('CLOUDINARY_URL', '').strip()
CLOUDINARY_CLOUD_NAME = os.environ.get('CLOUDINARY_CLOUD_NAME', '').strip()
CLOUDINARY_API_KEY = os.environ.get('CLOUDINARY_API_KEY', '').strip()
CLOUDINARY_API_SECRET = os.environ.get('CLOUDINARY_API_SECRET', '').strip()

if CLOUDINARY_URL and not CLOUDINARY_CLOUD_NAME:
    try:
        parsed_cld = urllib.parse.urlparse(CLOUDINARY_URL)
        CLOUDINARY_API_KEY = parsed_cld.username or ''
        CLOUDINARY_API_SECRET = parsed_cld.password or ''
        CLOUDINARY_CLOUD_NAME = parsed_cld.hostname or ''
    except Exception:
        pass

if CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET:
    cloudinary.config(
        cloud_name=CLOUDINARY_CLOUD_NAME,
        api_key=CLOUDINARY_API_KEY,
        api_secret=CLOUDINARY_API_SECRET,
        secure=True,
    )

STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

MEDICINE_IMAGE_ROOT = os.environ.get('MEDICINE_IMAGE_ROOT', str(BASE_DIR / 'media'))
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ---------------------------------------------------------------------------
# Security Monitoring & Structured Logging (Serverless Read-Only Safe)
# ---------------------------------------------------------------------------
_log_handlers = {
    'console': {
        'class': 'logging.StreamHandler',
        'formatter': 'security_json',
    },
}
_security_handler_names = ['console']

if not IS_TEST_RUN:
    try:
        _log_dir = BASE_DIR / 'logs'
        _log_dir.mkdir(parents=True, exist_ok=True)
        _probe_log = _log_dir / 'security.log'
        with open(_probe_log, 'a', encoding='utf-8'):
            pass
        _log_handlers['security_file'] = {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': str(_probe_log),
            'maxBytes': 5 * 1024 * 1024,
            'backupCount': 5,
            'encoding': 'utf-8',
            'formatter': 'security_json',
        }
        _security_handler_names.append('security_file')
    except OSError:
        pass

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'security_json': {
            'format': '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        },
    },
    'handlers': _log_handlers,
    'loggers': {
        'security': {
            'handlers': _security_handler_names,
            'level': 'INFO',
            'propagate': False,
        },
        'django.security': {
            'handlers': _security_handler_names,
            'level': 'WARNING',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'catalogue.notifications': {
            'handlers': _security_handler_names,
            'level': 'INFO',
            'propagate': False,
        },
    },
}
