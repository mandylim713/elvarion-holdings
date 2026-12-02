from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('mailer', '0001_initial'),
    ]

    operations = [
        migrations.RenameField(
            model_name='emaillog',
            old_name='resend_id',
            new_name='message_id',
        ),
        migrations.AlterField(
            model_name='emaillog',
            name='message_id',
            field=models.CharField(blank=True, help_text='Mailtrap message ID', max_length=120),
        ),
    ]
