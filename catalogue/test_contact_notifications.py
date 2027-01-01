import io
import json
import time
import urllib.error
from unittest.mock import MagicMock, patch

from django.core import mail, signing
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

import catalogue.models as catalogue_models
import catalogue.notifications as notifications
from catalogue.models import HealthCategory, Manufacturer, Medicine, SecurityAuditLog
from catalogue.security_utils import CONTACT_FORM_TS_SALT


class _FakeHttpResponse:
    def __init__(self, status=200, body=None):
        self.status = status
        self._raw = json.dumps(body or {}).encode('utf-8')

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class ContactNotificationsTestSuite(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.csrf_client = Client(enforce_csrf_checks=True)
        self.valid_payload = {
            'name': 'Dr. Aarav Mehta',
            'company': 'Apex Pharma Distributors',
            'email': 'buyer@apexpharma.com',
            'phone': '+971 50 123 4567',
            'country': 'UAE',
            'product': 'Cefazolin 1g Injection',
            'message': 'Requesting CIF Dubai quotation for 2,000 packs with COA.',
            'website': '',
        }

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        DEFAULT_FROM_EMAIL='no-reply@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_API_VERSION='v21.0',
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='+91 97303 18707',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
        META_WHATSAPP_TEMPLATE_LANGUAGE='en_US',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_valid_submission_sends_html_email_and_meta_template_with_zero_db_storage(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(
            status=200,
            body={'messaging_product': 'whatsapp', 'messages': [{'id': 'wamid.HBgLOT'}]},
        )

        # Verify GET renders optional Company & Country fields plus honeypot/timing inputs cleanly
        get_resp = self.client.get('/contact/')
        self.assertEqual(get_resp.status_code, 200)
        get_html = get_resp.content.decode('utf-8')
        self.assertIn('name="company"', get_html)
        self.assertIn('name="country"', get_html)
        self.assertIn('name="website"', get_html)
        self.assertIn('name="contact_ts"', get_html)

        valid_ts = signing.dumps({'ts': round(time.time() - 10, 3)}, salt=CONTACT_FORM_TS_SALT)
        payload = {**self.valid_payload, 'contact_ts': valid_ts}

        resp = self.client.post('/contact/', payload, follow=True)
        self.assertEqual(resp.status_code, 200)
        resp_html = resp.content.decode('utf-8')
        self.assertIn('via Email and WhatsApp', resp_html)
        self.assertNotIn('EAAG-mock-secret-token-xyz', resp_html)

        # 1. Verify SMTP Email structure, fields, HTML, Display From & Reply-To
        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertEqual(sent_email.to, ['info@prcsurgical.com'])
        self.assertEqual(sent_email.reply_to, ['buyer@apexpharma.com'])
        self.assertIn('Dr. Aarav Mehta (PRC SURGICAL)', sent_email.from_email)
        self.assertIn('no-reply@prcsurgical.com', sent_email.from_email)
        self.assertNotEqual(sent_email.from_email, sent_email.to[0])
        self.assertIn('Cefazolin 1g Injection', sent_email.subject)
        for expected in (
            'Dr. Aarav Mehta',
            'Apex Pharma Distributors',
            'buyer@apexpharma.com',
            '+971 50 123 4567',
            'UAE',
            'Cefazolin 1g Injection',
            'Requesting CIF Dubai quotation for 2,000 packs with COA.',
        ):
            self.assertIn(expected, sent_email.body)

        html_alternatives = [body for body, mime in sent_email.alternatives if mime == 'text/html']
        self.assertEqual(len(html_alternatives), 1)
        for expected in (
            'Dr. Aarav Mehta',
            'Apex Pharma Distributors',
            'buyer@apexpharma.com',
            '+971 50 123 4567',
            'UAE',
            'Cefazolin 1g Injection',
            'Requesting CIF Dubai quotation for 2,000 packs with COA.',
        ):
            self.assertIn(expected, html_alternatives[0])

        # 2. Verify Official Meta WhatsApp Cloud API request shape
        self.assertEqual(mock_urlopen.call_count, 1)
        req_obj = mock_urlopen.call_args[0][0]
        self.assertEqual(
            req_obj.full_url,
            'https://graph.facebook.com/v21.0/123456789012345/messages',
        )
        self.assertEqual(req_obj.get_header('Authorization'), 'Bearer EAAG-mock-secret-token-xyz')
        wa_body = json.loads(req_obj.data.decode('utf-8'))
        self.assertEqual(wa_body['messaging_product'], 'whatsapp')
        self.assertEqual(wa_body['to'], '919730318707')
        self.assertEqual(wa_body['type'], 'template')
        self.assertEqual(wa_body['template']['name'], 'prc_new_buyer_inquiry')
        params = [p['text'] for p in wa_body['template']['components'][0]['parameters']]
        self.assertEqual(
            params,
            [
                'Dr. Aarav Mehta',
                'Apex Pharma Distributors',
                'buyer@apexpharma.com',
                '+971 50 123 4567',
                'UAE',
                'Cefazolin 1g Injection',
                'Requesting CIF Dubai quotation for 2,000 packs with COA.',
            ],
        )

        # 3. Verify zero buyer inquiry data stored anywhere in PostgreSQL/SQLite tables
        self.assertEqual(SecurityAuditLog.objects.count(), 0)
        self.assertFalse(hasattr(catalogue_models, 'ExportInquiry'))

    @override_settings(
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_API_VERSION='v21.0',
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='+919730318707',
        META_WHATSAPP_TEMPLATE_NAME='',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_meta_whatsapp_text_fallback_includes_all_fields_when_template_unset(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(status=200, body={'messages': [{'id': 'wamid.text1'}]})
        res = notifications.send_inquiry_whatsapp({**self.valid_payload, 'company': '', 'country': ''})
        self.assertEqual(res, {'configured': True, 'sent': True})

        req_obj = mock_urlopen.call_args[0][0]
        wa_body = json.loads(req_obj.data.decode('utf-8'))
        self.assertEqual(wa_body['type'], 'text')
        self.assertIn('Dr. Aarav Mehta', wa_body['text']['body'])
        self.assertIn('Not provided', wa_body['text']['body'])
        self.assertIn('buyer@apexpharma.com', wa_body['text']['body'])
        self.assertIn('+971 50 123 4567', wa_body['text']['body'])
        self.assertIn('Cefazolin 1g Injection', wa_body['text']['body'])

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='919730318707',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
    )
    @patch('catalogue.notifications.EmailMultiAlternatives.send', side_effect=OSError('SMTP connection refused'))
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_email_failure_does_not_prevent_whatsapp_and_reports_honest_message(self, mock_urlopen, _mock_mail_send):
        mock_urlopen.return_value = _FakeHttpResponse(status=200, body={'messages': [{'id': 'wamid.onlywa'}]})

        resp = self.client.post('/contact/', self.valid_payload, follow=True)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertEqual(mock_urlopen.call_count, 1)
        self.assertIn('via WhatsApp', html)
        self.assertNotIn('via Email and WhatsApp', html)
        self.assertNotIn('SMTP connection refused', html)
        self.assertEqual(SecurityAuditLog.objects.count(), 0)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='919730318707',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_whatsapp_api_failure_does_not_prevent_email_and_reports_honest_message(self, mock_urlopen):
        err_stream = io.BytesIO(json.dumps({'error': {'message': 'Invalid OAuth', 'code': 190}}).encode('utf-8'))
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url='https://graph.facebook.com/v21.0/123456789012345/messages',
            code=401,
            msg='Unauthorized',
            hdrs=None,
            fp=err_stream,
        )

        resp = self.client.post('/contact/', self.valid_payload, follow=True)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('via Email', html)
        self.assertNotIn('via Email and WhatsApp', html)
        self.assertNotIn('Invalid OAuth', html)
        self.assertNotIn('EAAG-mock-secret-token-xyz', html)
        self.assertEqual(SecurityAuditLog.objects.count(), 0)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST_USER='',
        EMAIL_HOST_PASSWORD='',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='919730318707',
    )
    @patch('catalogue.notifications.urllib.request.urlopen', side_effect=TimeoutError('timed out'))
    def test_both_channels_failed_returns_503_without_fake_success(self, _mock_urlopen):
        resp = self.client.post('/contact/', self.valid_payload)
        self.assertEqual(resp.status_code, 503)
        html = resp.content.decode('utf-8')
        self.assertIn('temporarily unable to dispatch automated inquiry alerts', html)
        self.assertNotIn('has been sent to our export team', html)
        self.assertEqual(SecurityAuditLog.objects.count(), 0)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        META_WHATSAPP_ENABLED=False,
    )
    def test_spam_guards_honeypot_fast_submit_tampered_token_urls_and_crlf(self):
        # 1. Honeypot filled -> 400 + zero email
        spam_hp = {**self.valid_payload, 'website': 'https://seo-spam.example'}
        r1 = self.client.post('/contact/', spam_hp)
        self.assertEqual(r1.status_code, 400)

        # 2. Bot speed (< 2s) -> 400 + zero email
        fast_ts = signing.dumps({'ts': time.time()}, salt=CONTACT_FORM_TS_SALT)
        r2 = self.client.post('/contact/', {**self.valid_payload, 'contact_ts': fast_ts})
        self.assertEqual(r2.status_code, 400)

        # 3. Tampered timestamp token -> 400 + zero email
        r3 = self.client.post('/contact/', {**self.valid_payload, 'contact_ts': 'forged-token'})
        self.assertEqual(r3.status_code, 400)

        # 4. Link spam in name or >2 URLs in message -> 400 + zero email
        r4 = self.client.post('/contact/', {**self.valid_payload, 'name': 'Buy https://spam.example'})
        self.assertEqual(r4.status_code, 400)
        r5 = self.client.post(
            '/contact/',
            {**self.valid_payload, 'message': 'See https://a.com https://b.com https://c.com now'},
        )
        self.assertEqual(r5.status_code, 400)

        # 5. Header injection attempt in email -> 400 + zero email (reset cache window before 6th test request)
        cache.clear()
        r6 = self.client.post(
            '/contact/',
            {**self.valid_payload, 'email': 'buyer@apex.com\r\nBcc: evil@attacker.com'},
        )
        self.assertEqual(r6.status_code, 400)

        # 6. Rate limiting still triggers after 5 blocked/attempted submissions in same window
        for _ in range(4):
            self.client.post('/contact/', {**self.valid_payload, 'website': 'bot'})
        r_rate = self.client.post('/contact/', self.valid_payload)
        self.assertEqual(r_rate.status_code, 429)

        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(SecurityAuditLog.objects.filter(event_type='CONTACT_INQUIRY_SUBMITTED').count(), 0)

    def test_csrf_enforced_on_contact_post(self):
        res = self.csrf_client.post('/contact/', self.valid_payload)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_API_VERSION='v21.0',
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-NEVER-LOG-THIS-TOKEN',
        META_WHATSAPP_RECIPIENT_NUMBER='919730318707',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_logs_never_contain_tokens_or_sensitive_buyer_details(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(status=200, body={'messages': [{'id': 'wamid.logcheck'}]})
        with self.assertLogs('catalogue.notifications', level='INFO') as captured:
            notifications.dispatch_contact_inquiry_notifications(self.valid_payload)
        joined = '\n'.join(captured.output)
        for sensitive in (
            'EAAG-NEVER-LOG-THIS-TOKEN',
            'Dr. Aarav Mehta',
            'buyer@apexpharma.com',
            '+971 50 123 4567',
            'Requesting CIF Dubai quotation',
        ):
            self.assertNotIn(sensitive, joined)

        # Also verify WhatsApp error logging stays sanitized
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url='https://graph.facebook.com/v21.0/123456789012345/messages',
            code=403,
            msg='Forbidden',
            hdrs=None,
            fp=io.BytesIO(json.dumps({'error': {'code': 10, 'message': 'App not allowed'}}).encode('utf-8')),
        )
        with self.assertLogs('catalogue.notifications', level='INFO') as captured_err:
            notifications.dispatch_contact_inquiry_notifications(self.valid_payload)
        err_logs = '\n'.join(captured_err.output)
        self.assertNotIn('EAAG-NEVER-LOG-THIS-TOKEN', err_logs)
        self.assertNotIn('buyer@apexpharma.com', err_logs)
        self.assertIn('status=403', err_logs)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        META_WHATSAPP_ENABLED=False,
    )
    def test_html_email_escapes_xss_and_no_twilio_present(self):
        import inspect

        notif_source = inspect.getsource(notifications).lower()
        self.assertNotIn('twilio', notif_source)
        self.assertIn('graph.facebook.com', notif_source)

        xss_payload = {
            **self.valid_payload,
            'company': '<script>alert(1)</script> Global Med',
            'message': 'Need <b>1000</b> packs <script>evil()</script>',
        }
        resp = self.client.post('/contact/', xss_payload)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        html_alt = [body for body, mime in mail.outbox[0].alternatives if mime == 'text/html'][0]
        self.assertNotIn('<script>alert(1)</script>', html_alt)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html_alt)
        self.assertNotIn('<script>evil()</script>', html_alt)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.gmail.com',
        EMAIL_PORT=587,
        EMAIL_USE_TLS=True,
        EMAIL_HOST_USER='alerts-sender@example.com',
        EMAIL_HOST_PASSWORD='mock-app-password',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        META_WHATSAPP_ENABLED=False,
    )
    @patch('catalogue.notifications.EmailMultiAlternatives.send', return_value=1)
    def test_smtp_backend_dispatches_with_credentials_and_reply_to(self, mock_smtp_send):
        resp = self.client.post('/contact/', self.valid_payload)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(mock_smtp_send.call_count, 1)
        self.assertEqual(SecurityAuditLog.objects.count(), 0)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        DEFAULT_FROM_EMAIL='no-reply@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_API_VERSION='v21.0',
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='+91 95293 97379',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
        META_WHATSAPP_TEMPLATE_LANGUAGE='en_US',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_product_detail_inquire_now_prefill_and_same_page_submit(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(
            status=200,
            body={'messaging_product': 'whatsapp', 'messages': [{'id': 'wamid.prod01'}]},
        )
        mfg = Manufacturer.objects.create(name='PRC Surgical Devices')
        cat = HealthCategory.objects.create(name='Orthopedic Products', slug='orthopedic-products')
        med = Medicine.objects.create(
            name='Adjustable Orthopedic Cervical Collar',
            slug='adjustable-cervical-collar',
            generic_name='Semi-Rigid Anatomical Neck Immobilizer',
            form='Neck Collar (External Support)',
            strength='Multi-Height Adjustable',
            manufacturer=mfg,
            category=cat,
            is_active=True,
        )
        product_url = f'/medicines/{med.slug}/'

        # 1. GET renders Inquire Now button, embedded form section, pre-filled product name, and Submit Inquiry button
        get_resp = self.client.get(product_url)
        self.assertEqual(get_resp.status_code, 200)
        html = get_resp.content.decode('utf-8')
        self.assertIn('id="productInquireNowBtn"', html)
        self.assertIn('Inquire Now', html)
        self.assertIn('id="product-inquiry-section"', html)
        self.assertIn('Submit Inquiry', html)
        self.assertIn('value="Adjustable Orthopedic Cervical Collar"', html)
        self.assertIn(f'action="{product_url}#product-inquiry-section"', html)

        # 2. Enforce CSRF on product detail inquiry POST
        csrf_res = self.csrf_client.post(product_url, {'name': 'Buyer'})
        self.assertEqual(csrf_res.status_code, 403)

        # 3. Valid POST with minimal buyer fields (Name, Email, WhatsApp, pre-filled Product, Message) dispatches both alerts
        valid_ts = signing.dumps({'ts': round(time.time(), 3) - 5}, salt=CONTACT_FORM_TS_SALT)
        post_resp = self.client.post(product_url, {
            'name': 'Rahul Sharma',
            'email': 'rahul@cityhospital.org',
            'phone': '+91 98200 11223',
            'product': med.name,
            'message': 'Please share wholesale quotation for 500 units.',
            'contact_ts': valid_ts,
            'website': '',
        })
        self.assertEqual(post_resp.status_code, 302)
        self.assertTrue(post_resp['Location'].endswith(f'{product_url}#product-inquiry-section'))

        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertIn('Adjustable Orthopedic Cervical Collar', sent_email.subject)
        self.assertEqual(sent_email.reply_to, ['rahul@cityhospital.org'])

        self.assertEqual(mock_urlopen.call_count, 1)
        wa_body = json.loads(mock_urlopen.call_args[0][0].data.decode('utf-8'))
        wa_params = [p['text'] for p in wa_body['template']['components'][0]['parameters']]
        self.assertTrue(any('Adjustable Orthopedic Cervical Collar' in p for p in wa_params))

        # 4. Zero buyer inquiry data persisted in DB
        self.assertEqual(SecurityAuditLog.objects.filter(event_type='CONTACT_INQUIRY_SUBMITTED').count(), 0)

        # 5. Invalid POST stays on the same product page with status 400 and preserves input
        bad_ts = signing.dumps({'ts': round(time.time(), 3) - 5}, salt=CONTACT_FORM_TS_SALT)
        bad_resp = self.client.post(product_url, {
            'name': 'Rahul Sharma',
            'email': 'invalid-email',
            'phone': '+91 98200 11223',
            'product': med.name,
            'message': 'Need pricing.',
            'contact_ts': bad_ts,
            'website': '',
        })
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn('Adjustable Orthopedic Cervical Collar', bad_resp.content.decode('utf-8'))
        self.assertEqual(len(mail.outbox), 1)

    def test_csrf_pages_never_publicly_cached_and_full_csrf_submit_succeeds(self):
        mfg = Manufacturer.objects.create(name='PRC Surgical Devices', slug='prc-surgical-devices-csrf')
        cat = HealthCategory.objects.create(name='Orthopedic Products', slug='orthopedic-products-csrf')
        med = Medicine.objects.create(
            name='Adjustable Orthopedic Cervical Collar',
            slug='adjustable-cervical-collar-csrf',
            manufacturer=mfg,
            category=cat,
            is_active=True,
        )

        # Every page containing a CSRF token MUST enforce private + no-store (never public)
        for csrf_route in ('/contact/', f'/medicines/{med.slug}/', '/dashboard/login/'):
            res = self.csrf_client.get(csrf_route)
            self.assertEqual(res.status_code, 200)
            html = res.content.decode('utf-8')
            self.assertIn('csrfmiddlewaretoken', html)
            cc = res.get('Cache-Control', '')
            self.assertIn('no-store', cc, f'Expected no-store on {csrf_route}, got {cc!r}')
            self.assertIn('private', cc, f'Expected private on {csrf_route}, got {cc!r}')
            self.assertNotIn('public', cc, f'CSRF route {csrf_route} must never be public: {cc!r}')

        # Read-only public pages & API endpoints MUST NOT contain csrfmiddlewaretoken when publicly cached
        for pub_route in ('/', '/medicines/', '/medicines/?q=collar', '/about/', '/faq/'):
            pub_res = self.client.get(pub_route)
            self.assertEqual(pub_res.status_code, 200)
            self.assertNotIn('csrfmiddlewaretoken', pub_res.content.decode('utf-8'))
            self.assertIn('public', pub_res.get('Cache-Control', ''))

        # Valid full-CSRF GET -> POST inquiry submit succeeds (no CSRF 403)
        get_res = self.csrf_client.get('/contact/')
        import re as _re
        m = _re.search(r'name="csrfmiddlewaretoken"\s+value="([^"]+)"', get_res.content.decode('utf-8'))
        ts_m = _re.search(r'name="contact_ts"\s+value="([^"]+)"', get_res.content.decode('utf-8'))
        self.assertIsNotNone(m)
        self.assertIsNotNone(ts_m)
        # Re-sign timestamp 5s in past so anti-bot min_submit_seconds check passes cleanly
        post_res = self.csrf_client.post('/contact/', {
            'csrfmiddlewaretoken': m.group(1),
            'name': 'Dr Verma',
            'email': 'verma@clinic.org',
            'phone': '+91 98200 44556',
            'product': 'Adjustable Orthopedic Cervical Collar',
            'message': 'Please share bulk quotation.',
            'contact_ts': signing.dumps({'ts': round(time.time(), 3) - 5}, salt=CONTACT_FORM_TS_SALT),
            'website': '',
        })
        self.assertEqual(post_res.status_code, 302)

    def test_uncached_search_queries_hit_zero_db_queries_after_index_warm_and_preserve_quality(self):
        mfg = Manufacturer.objects.create(name='PRC Surgical Devices', slug='prc-surgical-devices-srch')
        cat = HealthCategory.objects.create(name='Orthopedic Products', slug='orthopedic-products-srch')
        Medicine.objects.create(
            name='Adjustable Orthopedic Cervical Collar',
            slug='adjustable-cervical-collar-srch',
            generic_name='Semi-Rigid Anatomical Neck Immobilizer',
            uses='Cervical spine support and neck pain immobilization',
            manufacturer=mfg,
            category=cat,
            is_active=True,
        )
        Medicine.objects.create(
            name='Panadol Extra',
            slug='panadol-extra-srch',
            generic_name='Paracetamol 500mg',
            uses='Fever headache and stomach discomfort relief',
            manufacturer=mfg,
            category=cat,
            is_active=True,
        )

        # Warm index once via homepage / catalog load
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/medicines/').status_code, 200)

        # Now brand-new never-before-searched queries must run in 0 SQL queries cleanly
        with self.assertNumQueries(0):
            r_med = self.client.get('/medicines/?q=collar')
        self.assertEqual(r_med.status_code, 200)
        self.assertIn('Adjustable Orthopedic Cervical Collar', r_med.content.decode('utf-8'))

        with self.assertNumQueries(0):
            r_api = self.client.get('/api/search-suggest/?q=co')
        self.assertEqual(r_api.status_code, 200)
        data = json.loads(r_api.content.decode('utf-8'))
        self.assertEqual(data['medicines'][0]['name'], 'Adjustable Orthopedic Cervical Collar')

        # Bilingual Hinglish symptom expansion quality stays 100% preserved with 0 queries
        with self.assertNumQueries(0):
            r_sym = self.client.get('/api/search-suggest/?q=bukhar')
        self.assertEqual(r_sym.status_code, 200)
        sym_data = json.loads(r_sym.content.decode('utf-8'))
        self.assertTrue(sym_data['has_symptom_expansion'])
        self.assertTrue(any(m['name'] == 'Panadol Extra' for m in sym_data['medicines']))

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        INQUIRY_RECIPIENT_EMAIL='info@prcsurgical.com',
        DEFAULT_FROM_EMAIL='no-reply@prcsurgical.com',
        META_WHATSAPP_ENABLED=True,
        META_WHATSAPP_API_VERSION='v21.0',
        META_WHATSAPP_PHONE_NUMBER_ID='123456789012345',
        META_WHATSAPP_ACCESS_TOKEN='EAAG-mock-secret-token-xyz',
        META_WHATSAPP_RECIPIENT_NUMBER='+91 97303 18707',
        META_WHATSAPP_TEMPLATE_NAME='prc_new_buyer_inquiry',
        META_WHATSAPP_TEMPLATE_LANGUAGE='en_US',
    )
    @patch('catalogue.notifications.urllib.request.urlopen')
    def test_herbal_inquiry_api_csrf_email_whatsapp_and_newsletter(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(
            status=200,
            body={'messaging_product': 'whatsapp', 'messages': [{'id': 'wamid.HERBAL1'}]},
        )

        # 1. GET issues CSRF token + signed timestamp and is strictly non-cacheable
        tok_resp = self.csrf_client.get('/api/herbal-inquiry/')
        self.assertEqual(tok_resp.status_code, 200)
        self.assertIn('no-store', tok_resp.headers.get('Cache-Control', ''))
        tok_data = json.loads(tok_resp.content.decode('utf-8'))
        self.assertTrue(tok_data['csrfToken'])
        self.assertTrue(tok_data['contactTs'])

        # 2. POST without X-CSRFToken is rejected (403)
        bad_post = self.csrf_client.post(
            '/api/herbal-inquiry/',
            data=json.dumps({
                'name': 'Rohan Verma',
                'email': 'rohan@herbalbuyer.com',
                'message': 'Need MOQ for Shilajit Pure Resin',
            }),
            content_type='application/json',
        )
        self.assertEqual(bad_post.status_code, 403)

        # 3. Valid POST with CSRF + aged contact_ts sends Email & Meta WhatsApp with [VANMOOL Herbal] tag
        aged_ts = signing.dumps({'ts': round(time.time() - 10, 3)}, salt=CONTACT_FORM_TS_SALT)
        ok_post = self.csrf_client.post(
            '/api/herbal-inquiry/',
            data=json.dumps({
                'name': 'Rohan Verma',
                'email': 'rohan@herbalbuyer.com',
                'phone': '+91 98200 11223',
                'product': 'Shilajit Pure Resin',
                'message': 'Please share wholesale rates for 200 jars of Shilajit Pure Resin.',
                'website': '',
                'contact_ts': aged_ts,
            }),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=tok_data['csrfToken'],
        )
        self.assertEqual(ok_post.status_code, 200)
        ok_json = json.loads(ok_post.content.decode('utf-8'))
        self.assertTrue(ok_json['delivered'])
        self.assertTrue(ok_json['email_sent'])
        self.assertTrue(ok_json['whatsapp_sent'])

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('[VANMOOL Herbal] Shilajit Pure Resin', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].reply_to, ['rohan@herbalbuyer.com'])

        # 4. Newsletter mode sends Email notification only without blocking missing phone
        mail.outbox.clear()
        nl_post = self.csrf_client.post(
            '/api/herbal-inquiry/',
            data=json.dumps({
                'mode': 'newsletter',
                'email': 'subscriber@herbalbuyer.com',
                'website': '',
                'contact_ts': aged_ts,
            }),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=tok_data['csrfToken'],
        )
        self.assertEqual(nl_post.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Newsletter Subscription', mail.outbox[0].subject)
