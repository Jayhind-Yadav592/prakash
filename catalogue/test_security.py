import io
import os
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from PIL import Image

from catalogue.models import (
    HealthCategory,
    Manufacturer,
    Medicine,
    SecurityAuditLog,
    UserSecurityProfile,
    resolve_media_url,
)
from catalogue.security_utils import (
    build_otpauth_uri,
    decrypt_bytes,
    encrypt_bytes,
    encrypt_secret,
    generate_backup_codes,
    generate_totp_code,
    generate_totp_secret,
    render_qr_svg,
    verify_totp_code,
)


def make_png_bytes(width=100, height=100, color=(20, 90, 160)):
    buf = io.BytesIO()
    Image.new('RGB', (width, height), color=color).save(buf, format='PNG')
    return buf.getvalue()


class SecurityHardeningTestSuite(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.csrf_client = Client(enforce_csrf_checks=True)

        self.superadmin = User.objects.create_user(
            username='sec_superadmin',
            password='SuperStrongPassword!2026',
            is_staff=True,
            is_superuser=True,
            is_active=True,
        )
        UserSecurityProfile.objects.create(user=self.superadmin, role='superadmin')

        self.editor = User.objects.create_user(
            username='sec_editor',
            password='EditorStrongPassword!2026',
            is_staff=True,
            is_superuser=False,
            is_active=True,
        )
        UserSecurityProfile.objects.create(user=self.editor, role='catalog_editor')

        self.viewer = User.objects.create_user(
            username='sec_viewer',
            password='ViewerStrongPassword!2026',
            is_staff=True,
            is_superuser=False,
            is_active=True,
        )
        UserSecurityProfile.objects.create(user=self.viewer, role='viewer')

        self.category = HealthCategory.objects.create(name='Surgical Care', slug='surgical-care')
        self.mfg = Manufacturer.objects.create(name='SafePharma Labs', slug='safepharma-labs')
        self.medicine = Medicine.objects.create(
            name='Cefazolin 1g',
            slug='cefazolin-1g',
            generic_name='Cefazolin Sodium',
            form='Injection',
            manufacturer=self.mfg,
            category=self.category,
            is_active=True,
        )

    # 1. CSRF, XSS, SQLi, Open Redirect, Clickjacking
    def test_csrf_enforced_on_sensitive_posts(self):
        r1 = self.csrf_client.post('/dashboard/login/', {'username': 'sec_superadmin', 'password': 'x'})
        self.assertEqual(r1.status_code, 403)
        self.assertTrue(SecurityAuditLog.objects.filter(event_type='CSRF_FAILURE').exists())

        r2 = self.csrf_client.post('/contact/', {'name': 'Test'})
        self.assertEqual(r2.status_code, 403)

    def test_xss_escaping_and_unsafe_media_url_blocking(self):
        payload = '<script>alert("xss")</script>'
        res = self.client.get('/search/', {'q': payload})
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertNotIn(payload, html)
        self.assertIn('&lt;script&gt;', html)

        self.assertEqual(resolve_media_url('javascript:alert(1)'), '')
        self.assertEqual(resolve_media_url('data:text/html,<script>'), '')
        self.assertEqual(resolve_media_url('http://insecure.example/a.png'), '')
        self.assertEqual(resolve_media_url('https://cdn.example.com/a.png'), 'https://cdn.example.com/a.png')

    def test_open_redirect_prevented_on_dashboard_login(self):
        res = self.client.post('/dashboard/login/?next=https://evil.example/phish', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, '/dashboard/')

        self.client.post('/dashboard/logout/')
        res2 = self.client.post('/dashboard/login/?next=//evil.example/phish', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        self.assertEqual(res2.status_code, 302)
        self.assertEqual(res2.url, '/dashboard/')

    def test_sqli_and_malformed_query_params_handled_safely(self):
        for route, params in [
            ('/medicines/', {'q': "' OR 1=1; --", 'view': 'invalid'}),
            ('/search/', {'q': "1' UNION SELECT null--"}),
            ('/api/search-suggest/', {'q': "' OR '1'='1"}),
        ]:
            res = self.client.get(route, params)
            self.assertEqual(res.status_code, 200)

        self.client.login(username='sec_superadmin', password='SuperStrongPassword!2026')
        dash = self.client.get('/dashboard/medicines/', {'category': 'not_an_integer'})
        self.assertEqual(dash.status_code, 200)

    def test_logout_requires_post(self):
        self.client.login(username='sec_superadmin', password='SuperStrongPassword!2026')
        get_out = self.client.get('/dashboard/logout/')
        self.assertEqual(get_out.status_code, 302)
        self.assertEqual(self.client.get('/dashboard/').status_code, 200)

        post_out = self.client.post('/dashboard/logout/')
        self.assertEqual(post_out.status_code, 302)
        self.assertIn('/dashboard/login/', post_out.url)

    # 2. Password Policy & Brute-Force Lockout
    def test_password_validator_enforces_min_12_chars(self):
        with self.assertRaises(ValidationError):
            validate_password('short123', user=self.superadmin)

    def test_brute_force_login_lockout(self):
        for _ in range(5):
            r = self.client.post('/dashboard/login/', {'username': 'sec_superadmin', 'password': 'wrongpassword'})
            self.assertEqual(r.status_code, 200)

        blocked = self.client.post('/dashboard/login/', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        self.assertEqual(blocked.status_code, 429)
        self.assertTrue(SecurityAuditLog.objects.filter(event_type='ACCOUNT_LOCKED').exists())

    def test_suspicious_login_anomaly_logged(self):
        r1 = self.client.post('/dashboard/login/', {
            'username': 'sec_editor',
            'password': 'EditorStrongPassword!2026',
        }, HTTP_X_REAL_IP='203.0.113.10', HTTP_USER_AGENT='BrowserA')
        self.assertEqual(r1.status_code, 302)
        self.client.post('/dashboard/logout/')

        r2 = self.client.post('/dashboard/login/', {
            'username': 'sec_editor',
            'password': 'EditorStrongPassword!2026',
        }, HTTP_X_REAL_IP='198.51.100.77', HTTP_USER_AGENT='BrowserB')
        self.assertEqual(r2.status_code, 302)
        self.assertTrue(SecurityAuditLog.objects.filter(event_type='SUSPICIOUS_LOGIN', username='sec_editor').exists())

    # 3. 2FA TOTP, Replay Defense, Recovery Codes, /admin/ Protection
    def test_totp_2fa_flow_replay_protection_and_backup_codes(self):
        secret = generate_totp_secret()
        codes, hashes = generate_backup_codes(count=4)
        svg = render_qr_svg(build_otpauth_uri('sec_superadmin', secret))
        self.assertIn('<svg', svg)

        profile = self.superadmin.security_profile
        profile.totp_secret_encrypted = encrypt_secret(secret)
        profile.totp_enabled = True
        profile.backup_codes_hashes = hashes
        profile.save()

        # Password step must NOT authorize dashboard yet
        login_res = self.client.post('/dashboard/login/', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        self.assertEqual(login_res.status_code, 302)
        self.assertIn('/dashboard/2fa/verify/', login_res.url)

        # Direct access to dashboard & admin blocked until 2FA completes
        self.assertIn('/dashboard/login/', self.client.get('/dashboard/').url)
        self.assertIn('/admin/login/', self.client.get('/admin/').url)

        # Bad OTP rejected
        bad_otp = self.client.post('/dashboard/2fa/verify/', {'otp_code': '000000'})
        self.assertEqual(bad_otp.status_code, 200)
        self.assertTrue(SecurityAuditLog.objects.filter(event_type='2FA_FAILED').exists())

        # Valid TOTP succeeds
        valid_code = generate_totp_code(secret)
        ok_otp = self.client.post('/dashboard/2fa/verify/', {'otp_code': valid_code})
        self.assertEqual(ok_otp.status_code, 302)
        self.assertEqual(self.client.get('/dashboard/').status_code, 200)
        self.assertEqual(self.client.get('/admin/').status_code, 200)

        # TOTP replay check on same time step must fail
        profile.refresh_from_db()
        replayed, _ = verify_totp_code(secret, valid_code, last_used_step=profile.last_totp_step)
        self.assertFalse(replayed)

        # Single-use backup code works once, fails second time
        self.client.post('/dashboard/logout/')
        self.client.post('/dashboard/login/', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        backup_res = self.client.post('/dashboard/2fa/verify/', {'otp_code': codes[0]})
        self.assertEqual(backup_res.status_code, 302)
        self.assertTrue(SecurityAuditLog.objects.filter(event_type='BACKUP_CODE_USED').exists())

        self.client.post('/dashboard/logout/')
        self.client.post('/dashboard/login/', {
            'username': 'sec_superadmin',
            'password': 'SuperStrongPassword!2026',
        })
        reused_backup = self.client.post('/dashboard/2fa/verify/', {'otp_code': codes[0]})
        self.assertEqual(reused_backup.status_code, 200)

    def test_admin_panel_blocks_bypass_without_2fa_session(self):
        secret = generate_totp_secret()
        profile = self.superadmin.security_profile
        profile.totp_secret_encrypted = encrypt_secret(secret)
        profile.totp_enabled = True
        profile.save()

        # Simulate password login via Django Client (bypasses dashboard_login view)
        self.client.force_login(self.superadmin)
        res = self.client.get('/admin/')
        self.assertEqual(res.status_code, 302)
        self.assertIn('/dashboard/2fa/verify/', res.url)

    # 4. RBAC Permissions
    def test_rbac_role_isolation(self):
        # Viewer cannot add, edit, or delete
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get('/dashboard/').status_code, 200)
        self.assertEqual(self.client.get('/dashboard/medicines/add/').status_code, 403)
        self.assertEqual(self.client.get(f'/dashboard/medicines/delete/{self.medicine.id}/').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/security/events/').status_code, 403)

        # Catalog Editor can add/edit, cannot delete or view security events API
        self.client.force_login(self.editor)
        self.assertEqual(self.client.get('/dashboard/medicines/add/').status_code, 200)
        self.assertEqual(self.client.post(f'/dashboard/medicines/delete/{self.medicine.id}/').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/security/events/').status_code, 403)

    # 5. API Security
    def test_api_authentication_validation_and_rate_limiting(self):
        unauth = self.client.get('/api/v1/security/events/')
        self.assertEqual(unauth.status_code, 401)

        self.client.force_login(self.superadmin)
        bad_param = self.client.get('/api/v1/security/events/', {'limit': 'abc'})
        self.assertEqual(bad_param.status_code, 400)

        bad_sev = self.client.get('/api/v1/security/events/', {'severity': 'BOGUS'})
        self.assertEqual(bad_sev.status_code, 400)

        ok_api = self.client.get('/api/v1/security/events/', {'limit': '5'})
        self.assertEqual(ok_api.status_code, 200)

        # Public search suggest length limit + exact rate limit boundary
        too_long = self.client.get('/api/search-suggest/', {'q': 'a' * 101})
        self.assertEqual(too_long.status_code, 400)

        cache.clear()
        for _ in range(60):
            r = self.client.get('/api/search-suggest/', {'q': 'ab'})
            self.assertEqual(r.status_code, 200)
        limited = self.client.get('/api/search-suggest/', {'q': 'ab'})
        self.assertEqual(limited.status_code, 429)
        self.assertIn('Retry-After', limited)

    def test_contact_validation_rate_limit_and_security_center_2fa_enrollment(self):
        # Contact validation + rate limit
        bad_contact = self.client.post('/contact/', {'name': 'A', 'email': 'bad', 'phone': '1', 'product': '', 'message': ''})
        self.assertEqual(bad_contact.status_code, 400)

        cache.clear()
        for idx in range(5):
            ok_c = self.client.post('/contact/', {
                'name': 'Dr Prakash',
                'email': f'buyer{idx}@hospital.org',
                'phone': '+919730318707',
                'product': 'Cefazolin 1g',
                'message': 'Requesting quote for 500 packs FOB Mumbai.',
            })
            self.assertEqual(ok_c.status_code, 302)
        throttled_c = self.client.post('/contact/', {
            'name': 'Dr Prakash',
            'email': 'buyer@hospital.org',
            'phone': '+919730318707',
            'product': 'Cefazolin 1g',
            'message': 'Requesting quote for 500 packs FOB Mumbai.',
        })
        self.assertEqual(throttled_c.status_code, 429)

        # Dashboard Security Center: 2FA enrollment + SuperAdmin RBAC role change
        self.client.force_login(self.superadmin)
        sec_get = self.client.get('/dashboard/security/')
        self.assertEqual(sec_get.status_code, 200)

        start_res = self.client.post('/dashboard/security/', {'action': 'start_2fa'})
        self.assertEqual(start_res.status_code, 200)
        pending_secret = self.client.session.get('_pending_2fa_setup_secret')
        self.assertTrue(pending_secret)

        confirm_res = self.client.post('/dashboard/security/', {
            'action': 'confirm_2fa',
            'current_password': 'SuperStrongPassword!2026',
            'otp_code': generate_totp_code(pending_secret),
        })
        self.assertEqual(confirm_res.status_code, 200)
        self.superadmin.security_profile.refresh_from_db()
        self.assertTrue(self.superadmin.security_profile.totp_enabled)
        self.assertEqual(len(self.superadmin.security_profile.backup_codes_hashes), 8)

        # Update editor role safely
        role_res = self.client.post('/dashboard/security/', {
            'action': 'update_role',
            'target_user_id': self.editor.id,
            'role': 'viewer',
        })
        self.assertEqual(role_res.status_code, 200)
        self.editor.security_profile.refresh_from_db()
        self.assertEqual(self.editor.security_profile.role, 'viewer')

    # 6. File Upload & SSRF Security
    def test_file_upload_validation_and_ssrf_defense(self):
        self.client.force_login(self.superadmin)

        svg_payload = SimpleUploadedFile('xss.svg', b'<svg onload="alert(1)"></svg>', content_type='image/svg+xml')
        r_svg = self.client.post('/dashboard/categories/add/', {'name': 'Bad SVG', 'icon': svg_payload})
        self.assertEqual(r_svg.status_code, 400)

        fake_png = SimpleUploadedFile('shell.php.png', b'<?php system($_GET["c"]); ?>', content_type='image/png')
        r_fake = self.client.post('/dashboard/categories/add/', {'name': 'Fake PNG', 'icon': fake_png})
        self.assertEqual(r_fake.status_code, 400)

        oversized = SimpleUploadedFile('huge.png', b'0' * (5 * 1024 * 1024 + 10), content_type='image/png')
        r_huge = self.client.post('/dashboard/categories/add/', {'name': 'Huge File', 'icon': oversized})
        self.assertEqual(r_huge.status_code, 400)

        ssrf_res = self.client.post('/dashboard/medicines/add/', {
            'name': 'SSRF Med',
            'image_url': 'http://169.254.169.254/latest/meta-data/',
        })
        self.assertEqual(ssrf_res.status_code, 400)

        valid_png = SimpleUploadedFile('clean_bottle.png', make_png_bytes(), content_type='image/png')
        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(MEDIA_ROOT=Path(tmpdir)):
                ok_med = self.client.post('/dashboard/medicines/add/', {
                    'name': 'Verified Bottle',
                    'manufacturer_id': self.mfg.id,
                    'category_id': self.category.id,
                    'is_active': 'on',
                    'image': valid_png,
                })
                self.assertEqual(ok_med.status_code, 302)
                created = Medicine.objects.get(name='Verified Bottle')
                saved_url = created.get_display_image_url
                self.assertNotIn('clean_bottle.png', saved_url)
                self.assertTrue(saved_url.endswith('.png'))

    # 7. Headers, WAF Bot Blocking, Cloudflare Origin Verify & Encrypted Backups
    def test_security_headers_and_bot_blocking(self):
        home = self.client.get('/')
        self.assertEqual(home['X-Frame-Options'], 'DENY')
        self.assertEqual(home['X-Content-Type-Options'], 'nosniff')
        self.assertIn("frame-ancestors 'none'", home['Content-Security-Policy'])
        self.assertIn("object-src 'none'", home['Content-Security-Policy'])
        self.assertIn('https://www.googletagmanager.com', home['Content-Security-Policy'])
        self.assertIn('https://www.google-analytics.com', home['Content-Security-Policy'])
        self.assertIn('Permissions-Policy', home)
        self.assertEqual(home['Referrer-Policy'], 'strict-origin-when-cross-origin')

        self.client.force_login(self.superadmin)
        dash = self.client.get('/dashboard/')
        self.assertIn('no-store', dash['Cache-Control'])

        for probe in ['/.env', '/.git/config', '/wp-login.php', '/static/../etc/passwd']:
            p_res = self.client.get(probe)
            self.assertEqual(p_res.status_code, 403)

        with override_settings(REQUIRE_CLOUDFLARE_ORIGIN_SECRET=True, CLOUDFLARE_ORIGIN_SECRET='secret-edge-token-123'):
            self.assertEqual(self.client.get('/').status_code, 403)
            self.assertEqual(self.client.get('/', HTTP_X_ORIGIN_VERIFY='secret-edge-token-123').status_code, 200)

    def test_encrypted_backup_integrity(self):
        payload = b'{"catalog": "secret_med_data"}'
        enc = encrypt_bytes(payload, purpose=b'backup-v1', master_secret='A' * 40)
        self.assertNotIn(b'secret_med_data', enc)
        dec = decrypt_bytes(enc, purpose=b'backup-v1', master_secret='A' * 40)
        self.assertEqual(dec, payload)

        tampered = bytearray(enc)
        tampered[-2] ^= 0xFF
        with self.assertRaises(ValueError):
            decrypt_bytes(bytes(tampered), purpose=b'backup-v1', master_secret='A' * 40)

        with tempfile.TemporaryDirectory() as tmpdir:
            with override_settings(BASE_DIR=Path(tmpdir), BACKUP_ENCRYPTION_KEY='Z' * 40):
                out_dir = Path(tmpdir) / 'backups'
                call_command('secure_backup', '--output-dir', 'backups')
                files = list(out_dir.glob('*.json.gz.enc'))
                self.assertEqual(len(files), 1)
                call_command('secure_backup', '--verify', str(files[0]))
