from django.apps import AppConfig


class MailerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name  = 'mailer'
    label = 'mailer'
    verbose_name = 'Elvarion Mailer'

    def ready(self):
        """
        On every startup: if MAILTRAP_API_TOKEN is set in the environment and
        CompanySetting.mailtrap_api_token is currently blank, write the token into the DB
        so the mailer works immediately without any manual admin step.
        """
        import os
        env_token = os.environ.get('MAILTRAP_API_TOKEN', '').strip()
        if not env_token:
            return
        try:
            from django.db import connection
            tables = connection.introspection.table_names()
            if 'core_companysetting' not in tables:
                return  # DB not migrated yet — skip safely
            from core.models import CompanySetting
            cs, _ = CompanySetting.objects.get_or_create(id=1)
            changed = False
            if not cs.mailtrap_api_token:
                cs.mailtrap_api_token = env_token
                changed = True
            if not cs.sender_email:
                cs.sender_email = os.environ.get(
                    'DEFAULT_FROM_EMAIL',
                    'Elvarion Holdings <support@elvarionholdings.com>'
                )
                changed = True
            if not cs.admin_email:
                cs.admin_email = 'support@elvarionholdings.com'
                changed = True
            if changed:
                cs.save(update_fields=['mailtrap_api_token', 'sender_email', 'admin_email'])
        except Exception:
            # Never crash the app startup for a seeding issue
            pass
