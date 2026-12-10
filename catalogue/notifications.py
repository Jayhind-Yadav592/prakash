"""
In-memory contact inquiry notification dispatchers (Django SMTP + Official Meta WhatsApp Cloud API).
Zero buyer inquiry data is persisted to PostgreSQL or SecurityAuditLog, and no credentials are hardcoded.
"""

import json
import logging
import re
import urllib.error
import urllib.request
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger('catalogue.notifications')


def _clean_single_line(value: str, max_len: int) -> str:
    """Normalize text for email headers and Meta Cloud API template parameters."""
    cleaned = re.sub(r'[\r\n\t]+', ' ', str(value or ''))
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    return cleaned[:max_len]


def _normalize_whatsapp_digits(raw_number: str) -> str:
    """Extract international phone digits without '+' prefix for Meta Graph API."""
    return re.sub(r'\D', '', str(raw_number or ''))


def _build_inquiry_context(inquiry: dict) -> dict:
    """Normalize inquiry fields in memory for templates without storing to DB."""
    return {
        'name': str(inquiry.get('name', '')).strip(),
        'company': str(inquiry.get('company', '')).strip(),
        'email': str(inquiry.get('email', '')).strip(),
        'phone': str(inquiry.get('phone', '')).strip(),
        'country': str(inquiry.get('country', '')).strip(),
        'product': str(inquiry.get('product', '')).strip(),
        'message': str(inquiry.get('message', '')).strip(),
    }


def _has_email_delivery_config() -> bool:
    """Verify whether Email recipient and SMTP credentials are configured."""
    recipient = (getattr(settings, 'INQUIRY_RECIPIENT_EMAIL', '') or '').strip()
    if not recipient:
        return False

    backend = (getattr(settings, 'EMAIL_BACKEND', '') or '').strip()
    if backend == 'django.core.mail.backends.smtp.EmailBackend':
        host = (getattr(settings, 'EMAIL_HOST', '') or '').strip()
        user = (getattr(settings, 'EMAIL_HOST_USER', '') or '').strip()
        password = getattr(settings, 'EMAIL_HOST_PASSWORD', '') or ''
        return bool(host and user and password)

    return bool(backend)


def send_inquiry_email(inquiry: dict) -> dict:
    """Send HTML + text inquiry alert via configured Django email backend with buyer Reply-To."""
    if not _has_email_delivery_config():
        logger.warning('Inquiry email skipped: recipient or SMTP credentials not configured.')
        return {'configured': False, 'sent': False}

    clean_inquiry = _build_inquiry_context(inquiry)
    recipient = (getattr(settings, 'INQUIRY_RECIPIENT_EMAIL', '') or '').strip()
    raw_from = (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip() or 'no-reply@prcsurgical.com'
    _, sender_addr = parseaddr(raw_from)
    sender_addr = _clean_single_line(sender_addr or raw_from, 180)
    site_url = (getattr(settings, 'SITE_BASE_URL', '') or 'https://prcsurgical.com').strip().rstrip('/')

    context = {
        'inquiry': clean_inquiry,
        'site_name': 'PRC SURGICAL',
        'site_url': site_url,
        'submitted_at': timezone.now(),
    }

    subject_product = _clean_single_line(clean_inquiry['product'], 80)
    subject_name = _clean_single_line(clean_inquiry['name'], 60)
    from_display = f'{subject_name} (PRC SURGICAL)' if subject_name else 'PRC SURGICAL Export Desk'
    from_header = formataddr((from_display, sender_addr))
    subject = f"[PRC SURGICAL Inquiry] {subject_product} - {subject_name}"
    reply_to_email = _clean_single_line(clean_inquiry['email'], 180)
    reply_to_list = [reply_to_email] if reply_to_email else []

    try:
        text_body = render_to_string('emails/contact_inquiry.txt', context)
        html_body = render_to_string('emails/contact_inquiry.html', context)

        message = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=from_header,
            to=[recipient],
            reply_to=reply_to_list,
        )
        message.attach_alternative(html_body, 'text/html')
        sent_count = message.send(fail_silently=False)
        if sent_count:
            logger.info('Inquiry email notification dispatched successfully.')
            return {'configured': True, 'sent': True}
        logger.warning('Inquiry email backend returned zero sent messages.')
        return {'configured': True, 'sent': False}
    except Exception as exc:
        logger.error('Inquiry email notification failed (%s).', type(exc).__name__)
        return {'configured': True, 'sent': False}


def build_meta_whatsapp_payload(inquiry: dict) -> dict:
    """Build official Meta WhatsApp Cloud API payload (approved template when set, else session text)."""
    clean_inquiry = _build_inquiry_context(inquiry)
    recipient_digits = _normalize_whatsapp_digits(getattr(settings, 'META_WHATSAPP_RECIPIENT_NUMBER', ''))
    template_name = (getattr(settings, 'META_WHATSAPP_TEMPLATE_NAME', '') or '').strip()
    template_language = (getattr(settings, 'META_WHATSAPP_TEMPLATE_LANGUAGE', '') or 'en_US').strip()

    if template_name:
        return {
            'messaging_product': 'whatsapp',
            'recipient_type': 'individual',
            'to': recipient_digits,
            'type': 'template',
            'template': {
                'name': template_name,
                'language': {'code': template_language},
                'components': [
                    {
                        'type': 'body',
                        'parameters': [
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['name'], 120) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['company'], 160) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['email'], 180) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['phone'], 40) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['country'], 100) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['product'], 180) or 'Not provided'},
                            {'type': 'text', 'text': _clean_single_line(clean_inquiry['message'], 900) or 'Not provided'},
                        ],
                    }
                ],
            },
        }

    text_lines = [
        'New B2B Inquiry - PRC SURGICAL',
        f"Buyer Name: {clean_inquiry['name']}",
        f"Company Name: {clean_inquiry['company'] or 'Not provided'}",
        f"Email: {clean_inquiry['email']}",
        f"Phone / WhatsApp: {clean_inquiry['phone']}",
        f"Country: {clean_inquiry['country'] or 'Not provided'}",
        f"Product Name: {clean_inquiry['product']}",
        f"Message: {clean_inquiry['message']}",
    ]
    return {
        'messaging_product': 'whatsapp',
        'recipient_type': 'individual',
        'to': recipient_digits,
        'type': 'text',
        'text': {
            'preview_url': False,
            'body': '\n'.join(text_lines)[:4096],
        },
    }


def send_inquiry_whatsapp(inquiry: dict) -> dict:
    """Push buyer inquiry notification via Official Meta WhatsApp Cloud API (graph.facebook.com)."""
    if not getattr(settings, 'META_WHATSAPP_ENABLED', False):
        logger.info('Meta WhatsApp notification disabled by configuration.')
        return {'configured': False, 'sent': False}

    api_version = (getattr(settings, 'META_WHATSAPP_API_VERSION', '') or 'v21.0').strip()
    phone_number_id = (getattr(settings, 'META_WHATSAPP_PHONE_NUMBER_ID', '') or '').strip()
    access_token = (getattr(settings, 'META_WHATSAPP_ACCESS_TOKEN', '') or '').strip()
    recipient_digits = _normalize_whatsapp_digits(getattr(settings, 'META_WHATSAPP_RECIPIENT_NUMBER', ''))
    timeout_secs = int(getattr(settings, 'META_WHATSAPP_TIMEOUT', 10) or 10)

    if not (phone_number_id and access_token and recipient_digits):
        logger.warning('Meta WhatsApp notification skipped: Cloud API environment credentials incomplete.')
        return {'configured': False, 'sent': False}

    if not re.fullmatch(r'v\d+\.\d+', api_version) or not phone_number_id.isdigit() or len(recipient_digits) < 7:
        logger.error('Meta WhatsApp notification skipped: invalid Cloud API configuration format.')
        return {'configured': False, 'sent': False}

    if not (getattr(settings, 'META_WHATSAPP_TEMPLATE_NAME', '') or '').strip():
        logger.warning(
            'META_WHATSAPP_TEMPLATE_NAME is unset; using session text mode (Meta requires approved templates outside 24h window).'
        )

    endpoint = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    payload = build_meta_whatsapp_payload(inquiry)

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {access_token}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_secs) as resp:
            status_code = getattr(resp, 'status', 200)
            raw_body = resp.read().decode('utf-8', errors='replace')
            parsed = json.loads(raw_body) if raw_body else {}
            if 200 <= status_code < 300 and isinstance(parsed.get('messages'), list) and len(parsed['messages']) > 0:
                logger.info('Meta WhatsApp Cloud API inquiry notification dispatched successfully.')
                return {'configured': True, 'sent': True}
            logger.error('Meta WhatsApp Cloud API returned unexpected response shape (status=%s).', status_code)
            return {'configured': True, 'sent': False}
    except urllib.error.HTTPError as exc:
        err_code = None
        try:
            err_body = exc.read().decode('utf-8', errors='replace')
            err_json = json.loads(err_body) if err_body else {}
            err_code = (err_json.get('error') or {}).get('code')
        except Exception:
            pass
        logger.error('Meta WhatsApp Cloud API HTTP failure (status=%s, meta_code=%s).', exc.code, err_code)
        return {'configured': True, 'sent': False}
    except Exception as exc:
        logger.error('Meta WhatsApp Cloud API dispatch failed (%s).', type(exc).__name__)
        return {'configured': True, 'sent': False}


def dispatch_contact_inquiry_notifications(inquiry: dict) -> dict:
    """Execute Email and Meta WhatsApp deliveries independently in memory."""
    email_res = send_inquiry_email(inquiry)
    wa_res = send_inquiry_whatsapp(inquiry)
    return {
        'email_configured': email_res['configured'],
        'email_sent': email_res['sent'],
        'whatsapp_configured': wa_res['configured'],
        'whatsapp_sent': wa_res['sent'],
    }
