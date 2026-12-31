from django.db import migrations, models


def normalize_empty_usernames(apps, schema_editor):
    """
    Preserve all valid non-conflicting usernames exactly.
    For empty, whitespace-only, NULL, or case-insensitive duplicate values,
    assign a deterministic unique replacement based on user ID.
    """
    User = apps.get_model("accounts", "User")
    users = list(User.objects.all().order_by("id"))
    reserved_lower = {
        u.username.lower()
        for u in users
        if u.username is not None and u.username.strip()
    }
    seen_lower = set()
    for u in users:
        raw = u.username
        if raw is None or not raw.strip():
            base = f"user_{u.id}"
        elif raw.lower() in seen_lower:
            base = f"{raw[:135]}_{u.id}"
        else:
            seen_lower.add(raw.lower())
            continue

        candidate = base[:150]
        suffix = 1
        while candidate.lower() in seen_lower or candidate.lower() in reserved_lower:
            tag = f"_{suffix}"
            candidate = f"{base[: 150 - len(tag)]}{tag}"
            suffix += 1

        seen_lower.add(candidate.lower())
        u.username = candidate
        u.save(update_fields=["username"])


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_user_username"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="user",
            name="username",
        ),
        migrations.RenameField(
            model_name="user",
            old_name="display_name",
            new_name="username",
        ),
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(
                blank=True,
                help_text="Unique username for login and display across website and desktop.",
                max_length=150,
                null=True,
            ),
        ),
        migrations.RunPython(normalize_empty_usernames, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(
                blank=True,
                help_text="Unique username for login and display across website and desktop.",
                max_length=150,
                null=True,
                unique=True,
            ),
        ),
    ]
