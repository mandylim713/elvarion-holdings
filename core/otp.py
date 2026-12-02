"""Email one-time codes (sign-up verification, sign-in, password reset) and notification emails."""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from .models import EmailOTP, CompanySetting
from .email_backends import get_active_mailtrap_token, get_active_from_email

logger = logging.getLogger(__name__)

CODE_TTL = 10          # minutes
RESEND_WAIT = 60       # seconds between codes
MAX_PER_HOUR = 6
MAX_ATTEMPTS = 5

PURPOSE_TEXT = {
    'verify': ('Confirm your email', 'Use this code to confirm your email address.'),
    'login': ('Your sign-in code', 'Use this code to finish signing in.'),
    'reset': ('Reset your password', 'Use this code to choose a new password.'),
}


def email_configured():
    """True if either Mailtrap API or SMTP is configured via CompanySetting or environment."""
    try:
        cs = CompanySetting.get_settings()
        if cs.is_email_configured():
            return True
    except Exception:
        pass
    return bool(getattr(settings, 'MAILTRAP_API_TOKEN', '') or getattr(settings, 'EMAIL_HOST', ''))


def codes_available():
    """Codes can be sent (a real email service is set up) - or we are in local development."""
    return email_configured() or settings.DEBUG


def verification_enforced():
    return codes_available() and CompanySetting.get_settings().require_email_verification


def _hash(user, purpose, code):
    msg = f"{user.id}:{purpose}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


def wait_seconds(user, purpose):
    last = EmailOTP.objects.filter(user=user, purpose=purpose).first()
    if not last:
        return 0
    left = RESEND_WAIT - (timezone.now() - last.created_at).total_seconds()
    return max(0, int(left + 0.999))


def _brand_html(title, intro, code, minutes):
    cs = CompanySetting.get_settings()
    name = cs.site_name or 'Elvarion Holdings'
    return f"""<div style="background:#f4f1ea;padding:32px 12px;font-family:Arial,Helvetica,sans-serif">
<div style="max-width:480px;margin:0 auto;background:#fff;border:1px solid #e5dcc8;border-radius:12px;overflow:hidden;box-shadow:0 4px 18px rgba(0,0,0,0.04)">
<div style="background:#0a1424;color:#d9c08a;padding:22px;text-align:center;font-family:Georgia,serif;font-size:22px;letter-spacing:3px">{name.upper()}</div>
<div style="padding:30px 28px;color:#1b2434">
<h2 style="margin:0 0 10px;font-family:Georgia,serif;font-weight:600">{title}</h2>
<p style="margin:0 0 22px;line-height:1.6;color:#4a5568">{intro}</p>
<div style="text-align:center;font-size:34px;letter-spacing:10px;font-weight:700;background:#f4f1ea;border-radius:10px;padding:16px 0;color:#0a1424">{code}</div>
<p style="margin:22px 0 0;font-size:13px;color:#718096;line-height:1.6">This code expires in {minutes} minutes. If you did not ask for it you can ignore this email - nobody can use it without your password.</p>
</div></div></div>"""


def _record_email_log(to_address, subject, body_html, body_text='', status='sent', error_msg='', to_name='', sent_by='system'):
    """Best-effort audit trail in mailer.EmailLog for OTP and notification emails."""
    try:
        from mailer.models import EmailLog
        EmailLog.objects.create(
            to_address=to_address,
            to_name=to_name[:120] if to_name else '',
            subject=subject[:300],
            body_html=body_html,
            body_text=body_text,
            status=status,
            error_msg=str(error_msg)[:2000] if error_msg else '',
            sent_by=sent_by,
        )
    except Exception:
        pass


def _brand_notification_html(title, message, cta_url=None, cta_text=None):
    cs = CompanySetting.get_settings()
    name = cs.site_name or 'Elvarion Holdings'
    domain = cs.domain or 'elvarionholdings.com'
    if cta_url and cta_url.startswith('/'):
        cta_url = f"https://{domain}{cta_url}"
    button_html = ''
    if cta_url and cta_text:
        button_html = f"""<div style="text-align:center;margin:26px 0 10px">
<a href="{cta_url}" style="background:#0a1424;color:#d9c08a;text-decoration:none;padding:12px 28px;border-radius:8px;font-weight:600;display:inline-block;border:1px solid #c9aa66;font-size:14px;letter-spacing:1px">{cta_text}</a>
</div>"""
    return f"""<div style="background:#f4f1ea;padding:32px 12px;font-family:Arial,Helvetica,sans-serif">
<div style="max-width:520px;margin:0 auto;background:#fff;border:1px solid #e5dcc8;border-radius:12px;overflow:hidden;box-shadow:0 4px 18px rgba(0,0,0,0.04)">
<div style="background:#0a1424;color:#d9c08a;padding:22px;text-align:center;font-family:Georgia,serif;font-size:20px;letter-spacing:3px">{name.upper()}</div>
<div style="padding:30px 28px;color:#1b2434">
<h2 style="margin:0 0 14px;font-family:Georgia,serif;font-weight:600;font-size:20px;color:#0a1424">{title}</h2>
<div style="margin:0 0 20px;line-height:1.7;color:#374151;font-size:15px;white-space:pre-line">{message}</div>
{button_html}
<div style="margin-top:28px;padding-top:18px;border-top:1px solid #f0e9dc;font-size:12px;color:#8c95a6;line-height:1.5">
This is an institutional transmission from {name} ({domain}). If you require assistance, contact our executive concierge at {cs.support_email}.
</div></div></div></div>"""


def send_code(user, purpose):
    """Create and email a code. Returns (ok, wait_seconds, message)."""
    if not user.email:
        return False, 0, 'This account has no email address.'
    wait = wait_seconds(user, purpose)
    if wait:
        return False, wait, f'Please wait {wait} seconds before asking for another code.'
    since = timezone.now() - timedelta(hours=1)
    if EmailOTP.objects.filter(user=user, created_at__gte=since).count() >= MAX_PER_HOUR:
        return False, 600, 'Too many codes requested. Please try again later.'
    EmailOTP.objects.filter(user=user, purpose=purpose, used=False).update(used=True)
    code = f"{secrets.randbelow(1000000):06d}"
    otp_obj = EmailOTP.objects.create(
        user=user, purpose=purpose, code_hash=_hash(user, purpose, code),
        expires_at=timezone.now() + timedelta(minutes=CODE_TTL),
    )
    title, intro = PURPOSE_TEXT[purpose]
    cs = CompanySetting.get_settings()
    name = cs.site_name or 'Elvarion Holdings'
    from_email = cs.get_sender_email()
    subject = f"{code} is your {name} code"
    text_body = f"{title}\n\n{intro}\n\nCode: {code}\nIt expires in {CODE_TTL} minutes."
    html_body = _brand_html(title, intro, code, CODE_TTL)
    msg = EmailMultiAlternatives(subject, text_body, from_email, [user.email])
    msg.attach_alternative(html_body, 'text/html')
    to_name = f"{user.first_name} {user.last_name}".strip() or user.username
    try:
        msg.send(fail_silently=False)
    except Exception as e:
        otp_obj.delete()  # Don't impose a 60s resend cooldown when delivery failed
        logger.error('[otp] email failed (%s -> %s): %s', purpose, user.email, e)
        _record_email_log(
            user.email, f"[OTP:{purpose}] {title}",
            html_body.replace(code, '••••••'), text_body.replace(code, '••••••'),
            status='failed', error_msg=str(e), to_name=to_name, sent_by=f'otp:{purpose}',
        )
        return False, 0, f'We could not send the email right now ({e}). Please try again in a moment.'
    _record_email_log(
        user.email, f"[OTP:{purpose}] {title}",
        html_body.replace(code, '••••••'), text_body.replace(code, '••••••'),
        status='sent', to_name=to_name, sent_by=f'otp:{purpose}',
    )
    if not email_configured():
        logger.info("[otp] (no email service configured) code for %s / %s: %s", user.email, purpose, code)
    return True, RESEND_WAIT, f'We sent a 6-digit code to {mask_email(user.email)}.'


def check_code(user, purpose, code):
    code = (code or '').strip().replace(' ', '')
    otp = EmailOTP.objects.filter(user=user, purpose=purpose, used=False).first()
    if not otp or otp.expires_at < timezone.now() or not code.isdigit():
        return False
    otp.attempts += 1
    if otp.attempts > MAX_ATTEMPTS:
        otp.used = True
        otp.save()
        return False
    ok = hmac.compare_digest(otp.code_hash, _hash(user, purpose, code))
    if ok:
        otp.used = True
    otp.save()
    return ok


def mask_email(email):
    name, _, domain = email.partition('@')
    return (name[:2] + '***' if len(name) > 2 else name[:1] + '***') + '@' + domain


def notify(user, subject, message, cta_url=None, cta_text=None):
    """Institutional notification email, sent to an investor."""
    try:
        if not (email_configured() and user.email and getattr(user.profile, 'email_notifications', True)):
            return False
        cs = CompanySetting.get_settings()
        name = cs.site_name or 'Elvarion Holdings'
        from_email = cs.get_sender_email()
        full_subject = f"{subject} | {name}"
        text_body = f"{subject}\n\n{message}\n\n{name}"
        html_body = _brand_notification_html(subject, message, cta_url, cta_text)
        to_name = f"{user.first_name} {user.last_name}".strip() or user.username
        msg = EmailMultiAlternatives(full_subject, text_body, from_email, [user.email])
        msg.attach_alternative(html_body, 'text/html')
        try:
            msg.send(fail_silently=False)
            _record_email_log(user.email, full_subject, html_body, text_body, status='sent', to_name=to_name, sent_by='notify')
            return True
        except Exception as send_err:
            logger.error('[otp notify] failed (%s -> %s): %s', subject, user.email, send_err)
            _record_email_log(user.email, full_subject, html_body, text_body, status='failed', error_msg=str(send_err), to_name=to_name, sent_by='notify')
            return False
    except Exception as e:
        logger.error('[otp notify] unexpected error: %s', e)
        return False


def notify_admin(subject, message, cta_url=None):
    """Send immediate alert to company administrator(s) when transactions, KYC, or loans occur."""
    try:
        if not email_configured():
            return False
        from django.contrib.auth.models import User
        cs = CompanySetting.get_settings()
        recipients = []
        if cs.admin_email:
            recipients.append(cs.admin_email.strip())
        else:
            staff_emails = list(User.objects.filter(is_staff=True, is_active=True).exclude(email='').values_list('email', flat=True))
            if staff_emails:
                recipients.extend(staff_emails)

        if not recipients:
            return False

        name = cs.site_name or 'Elvarion Holdings'
        from_email = cs.get_sender_email()
        cta_text = "Review in Admin Console" if cta_url else None
        full_subject = f"[ADMIN ALERT] {subject} - {name}"
        text_body = f"ADMIN ALERT:\n\n{subject}\n\n{message}"
        html_body = _brand_notification_html(f"Admin Alert: {subject}", message, cta_url, cta_text)
        msg = EmailMultiAlternatives(full_subject, text_body, from_email, recipients)
        msg.attach_alternative(html_body, 'text/html')
        try:
            msg.send(fail_silently=False)
            for addr in recipients:
                _record_email_log(addr, full_subject, html_body, text_body, status='sent', to_name='Admin', sent_by='notify_admin')
            return True
        except Exception as send_err:
            logger.error('[otp notify_admin] failed (%s): %s', subject, send_err)
            for addr in recipients:
                _record_email_log(addr, full_subject, html_body, text_body, status='failed', error_msg=str(send_err), to_name='Admin', sent_by='notify_admin')
            return False
    except Exception as e:
        logger.error('[otp notify_admin] unexpected error: %s', e)
        return False


def send_test_email(to_email):
    """Send a live test message to verify Mailtrap or SMTP backend delivery."""
    cs = CompanySetting.get_settings()
    if not email_configured():
        raise ValueError(
            "No email provider is configured yet. Enter your Mailtrap API Token (or SMTP credentials) "
            "and click 'Save Email Settings' first."
        )
    name = cs.site_name or 'Elvarion Holdings'
    token = cs.get_mailtrap_api_token()
    provider = "Mailtrap Sending API" if token else "Configured SMTP Mailer"
    from_email = cs.get_sender_email()

    subject = f"Email Delivery Test - {name}"
    body = (
        f"Congratulations!\n\n"
        f"Your mailing system ({provider}) is successfully connected to {cs.domain}.\n\n"
        f"Active Sender: {from_email}\n"
        f"Recipient: {to_email}\n"
        f"Server Timestamp: {timezone.now():%Y-%m-%d %H:%M:%S UTC}\n"
    )
    html_body = _brand_notification_html(
        "Email System Connected",
        f"Your mailing system has been verified and is operational for <strong>{cs.domain}</strong>.<br><br>"
        f"<strong>Sender:</strong> {from_email}<br>"
        f"<strong>Provider:</strong> {provider}<br><br>"
        f"Your platform is now equipped to seamlessly deliver investor OTP verification codes, deposit receipts, withdrawal updates, and instant administrator alerts.",
        cta_url=f"https://{cs.domain}/management/#email",
        cta_text="Open Admin Console",
    )

    msg = EmailMultiAlternatives(
        subject=subject,
        body=body,
        from_email=from_email,
        to=[to_email]
    )
    msg.attach_alternative(html_body, 'text/html')
    try:
        msg.send(fail_silently=False)
        _record_email_log(to_email, subject, html_body, body, status='sent', sent_by='test_email')
    except Exception as e:
        _record_email_log(to_email, subject, html_body, body, status='failed', error_msg=str(e), sent_by='test_email')
        raise
    return True, f"Test email successfully dispatched to {to_email} via {provider}."
