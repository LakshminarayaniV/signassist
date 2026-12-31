from django.db import migrations


def drop_legacy_code_hash(apps, schema_editor):
    connection = schema_editor.connection
    table_name = "accounts_accountactiontoken"

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                f"ALTER TABLE {table_name} DROP COLUMN IF EXISTS code_hash;"
            )
    elif connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute(f"PRAGMA table_info({table_name});")
            columns = {row[1] for row in cursor.fetchall()}
            if "code_hash" in columns:
                cursor.execute(f"ALTER TABLE {table_name} DROP COLUMN code_hash;")


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_remove_user_display_name"),
    ]

    operations = [
        migrations.RunPython(drop_legacy_code_hash, migrations.RunPython.noop),
    ]
