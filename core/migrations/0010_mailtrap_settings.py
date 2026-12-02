from django.db import migrations, models


def clear_legacy_resend_keys(apps, schema_editor):
    CompanySetting = apps.get_model('core', 'CompanySetting')
    for cs in CompanySetting.objects.all():
        if (cs.mailtrap_api_token or '').startswith('re_'):
            cs.mailtrap_api_token = ''
            cs.save(update_fields=['mailtrap_api_token'])


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_email_resend_settings'),
    ]

    operations = [
        migrations.RenameField(
            model_name='companysetting',
            old_name='resend_api_key',
            new_name='mailtrap_api_token',
        ),
        migrations.AlterField(
            model_name='companysetting',
            name='mailtrap_api_token',
            field=models.CharField(blank=True, default='', help_text='Mailtrap Sending API Token', max_length=150),
        ),
        migrations.AlterField(
            model_name='companysetting',
            name='sender_email',
            field=models.CharField(blank=True, default='Elvarion Holdings <support@elvarionholdings.com>', help_text='Sender address (must use verified domain in Mailtrap)', max_length=150),
        ),
        migrations.RunPython(clear_legacy_resend_keys, migrations.RunPython.noop),
    ]
