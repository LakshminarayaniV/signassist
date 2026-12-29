import re
from django.db import migrations, models


def backfill_usernames(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    taken = set()
    for u in User.objects.exclude(username__isnull=True).exclude(username=""):
        taken.add(u.username.strip().lower())

    for u in User.objects.all().order_by("id"):
        if u.username and u.username.strip():
            continue
        raw_prefix = (u.email or "").split("@")[0]
        base = re.sub(r"[^A-Za-z0-9_.-]", "_", raw_prefix).strip("._-") or "user"
        base = base[:130]
        candidate = base
        suffix = 2
        while candidate.lower() in taken:
            candidate = f"{base}_{suffix}"
            suffix += 1
        u.username = candidate
        u.save(update_fields=["username"])
        taken.add(candidate.lower())


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_user_email_verified_accountactiontoken"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="username",
            field=models.CharField(
                blank=True,
                help_text="Unique username for login across website and desktop.",
                max_length=150,
                null=True,
            ),
        ),
        migrations.RunPython(backfill_usernames, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(
                blank=True,
                help_text="Unique username for login across website and desktop.",
                max_length=150,
                null=True,
                unique=True,
            ),
        ),
    ]
