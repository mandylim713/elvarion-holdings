"""Email backend for the Mailtrap Sending API (https://mailtrap.io) - no extra package needed.

Supports Mailtrap API token configured via environment variable (MAILTRAP_API_TOKEN)
or dynamically in the Admin Console (CompanySetting)."""
import base64
import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.console import EmailBackend as ConsoleBackend
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend

logger = logging.getLogger(__name__)

MAILTRAP_SEND_URL = 'https://send.api.mailtrap.io/api/send'


def _resolve_company_settings():
    try:
        from core.models import CompanySetting
        return CompanySetting.get_settings()
    except Exception:
        return None


def get_active_mailtrap_token():
    cs = _resolve_company_settings()
    if cs and getattr(cs, 'mailtrap_api_token', ''):
        token = cs.mailtrap_api_token.strip()
        if token:
            return token
    return getattr(settings, 'MAILTRAP_API_TOKEN', '').strip()


def get_active_from_email():
    cs = _resolve_company_settings()
    if cs and getattr(cs, 'sender_email', ''):
        em = cs.sender_email.strip()
        if em:
            return em
    from_setting = getattr(settings, 'DEFAULT_FROM_EMAIL', '').strip()
    if from_setting:
        return from_setting
    if cs:
        return f"{cs.site_name} <support@{cs.domain}>"
    return "Elvarion Holdings <support@elvarionholdings.com>"


def parse_address_obj(raw_addr):
    """Convert 'Name <user@domain.com>' or 'user@domain.com' into Mailtrap's {email, name} dict."""
    name, addr = parseaddr((raw_addr or '').strip())
    obj = {'email': addr or (raw_addr or '').strip()}
    if name:
        obj['name'] = name
    return obj


class MailtrapEmailBackend(BaseEmailBackend):
    """Sends email via the Mailtrap Sending HTTPS API using standard library urllib."""

    def __init__(self, api_token=None, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_token = api_token

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        api_token = self.api_token or get_active_mailtrap_token()
        if not api_token:
            err = "Mailtrap API token is not configured. Set MAILTRAP_API_TOKEN or configure it in the Admin Console."
            logger.error(err)
            if not self.fail_silently:
                raise ValueError(err)
            return 0

        default_from = get_active_from_email()
        sent = 0

        for m in email_messages:
            sender = m.from_email or default_from
            payload = {
                'from': parse_address_obj(sender),
                'to': [parse_address_obj(addr) for addr in m.to if addr],
                'subject': m.subject,
            }
            if m.body:
                payload['text'] = m.body
            if m.cc:
                payload['cc'] = [parse_address_obj(addr) for addr in m.cc if addr]
            if m.bcc:
                payload['bcc'] = [parse_address_obj(addr) for addr in m.bcc if addr]
            if m.reply_to:
                first_reply = next((addr for addr in m.reply_to if addr), '')
                if first_reply:
                    payload['reply_to'] = parse_address_obj(first_reply)

            for body, mime in getattr(m, 'alternatives', []):
                if mime == 'text/html':
                    payload['html'] = body

            # If no html alternative provided but body starts with markup
            if 'html' not in payload and (m.body or '').lstrip().startswith(('<html', '<!DOCTYPE', '<div')):
                payload['html'] = m.body

            if 'text' not in payload and 'html' not in payload:
                payload['text'] = ''

            # Attachments support
            attachments = []
            for attachment in getattr(m, 'attachments', []):
                try:
                    if isinstance(attachment, tuple):
                        filename, content, mimetype = attachment
                        if isinstance(content, str):
                            content = content.encode('utf-8')
                        att_obj = {
                            'filename': filename,
                            'content': base64.b64encode(content).decode('ascii'),
                            'disposition': 'attachment',
                        }
                        if mimetype:
                            att_obj['type'] = mimetype
                        attachments.append(att_obj)
                except Exception as att_err:
                    logger.warning("Could not encode attachment: %s", att_err)
            if attachments:
                payload['attachments'] = attachments

            req = urllib.request.Request(
                MAILTRAP_SEND_URL,
                data=json.dumps(payload).encode('utf-8'),
                method='POST',
                headers={
                    'Authorization': f'Bearer {api_token}',
                    'Content-Type': 'application/json',
                    'Accept': 'application/json',
                    'User-Agent': 'ElvarionHoldings/1.0 (https://elvarionholdings.com)',
                }
            )

            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    resp_body = resp.read().decode('utf-8')
                    logger.info("Mailtrap sent successfully: %s", resp_body)
                    sent += 1
            except urllib.error.HTTPError as e:
                err_body = ''
                try:
                    err_body = e.read().decode('utf-8', errors='ignore')
                    err_json = json.loads(err_body)
                    errors = err_json.get('errors')
                    if isinstance(errors, list):
                        mt_msg = '; '.join(str(x) for x in errors)
                    else:
                        mt_msg = err_json.get('message', err_body)
                except Exception:
                    mt_msg = err_body or str(e)
                error_text = f"Mailtrap API error ({e.code}): {mt_msg}"
                logger.error(error_text)
                if not self.fail_silently:
                    raise RuntimeError(error_text) from e
            except (urllib.error.URLError, OSError) as e:
                error_text = f"Mailtrap connection failed: {e}"
                logger.error(error_text)
                if not self.fail_silently:
                    raise RuntimeError(error_text) from e

        return sent


class ConfiguredEmailBackend(BaseEmailBackend):
    """Dynamically routes emails to Mailtrap, SMTP, or Console based on active settings."""

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        import sys
        if 'test' in sys.argv:
            from django.core.mail.backends.locmem import EmailBackend as LocmemBackend
            return LocmemBackend(fail_silently=self.fail_silently).send_messages(email_messages)

        # Check Mailtrap first (Admin setting or ENV)
        mailtrap_token = get_active_mailtrap_token()
        if mailtrap_token:
            backend = MailtrapEmailBackend(api_token=mailtrap_token, fail_silently=self.fail_silently)
            return backend.send_messages(email_messages)

        # Check SMTP settings (Admin setting or ENV)
        cs = _resolve_company_settings()
        host = (cs.smtp_host if cs and cs.smtp_host else getattr(settings, 'EMAIL_HOST', '')).strip()
        if host:
            port = cs.smtp_port if cs and cs.smtp_port else getattr(settings, 'EMAIL_PORT', 587)
            user = cs.smtp_user if cs and cs.smtp_user else getattr(settings, 'EMAIL_HOST_USER', '')
            pwd = cs.smtp_password if cs and cs.smtp_password else getattr(settings, 'EMAIL_HOST_PASSWORD', '')
            use_tls = cs.smtp_use_tls if cs and cs.smtp_host else getattr(settings, 'EMAIL_USE_TLS', True)
            use_ssl = (port == 465)
            backend = SmtpBackend(
                host=host, port=port, username=user, password=pwd,
                use_tls=(use_tls and not use_ssl), use_ssl=use_ssl,
                fail_silently=self.fail_silently
            )
            return backend.send_messages(email_messages)

        # Fallback to console backend
        backend = ConsoleBackend(fail_silently=self.fail_silently)
        return backend.send_messages(email_messages)
