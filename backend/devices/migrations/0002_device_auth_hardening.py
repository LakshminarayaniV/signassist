# Generated manually for Stage 2.3.5 Device Authentication Hardening

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("devices", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="device",
            name="key_version",
            field=models.PositiveIntegerField(
                default=1,
                help_text="Active device secret version for HKDF derivation",
            ),
        ),
        migrations.AddField(
            model_name="device",
            name="master_key_version",
            field=models.CharField(
                default="v1",
                help_text="Master key ring version used to derive active secret",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="device",
            name="pending_key_version",
            field=models.PositiveIntegerField(
                blank=True,
                help_text="Staged key version during two-phase rotation",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="device",
            name="pending_secret_hash",
            field=models.CharField(
                blank=True,
                default="",
                help_text="Staged secret hash during two-phase rotation",
                max_length=64,
            ),
        ),
        migrations.CreateModel(
            name="DeviceNonce",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("device_id", models.UUIDField(db_index=True)),
                ("nonce", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
            ],
            options={
                "indexes": [
                    models.Index(
                        fields=["expires_at"], name="devices_nonce_exp_idx"
                    )
                ],
                "unique_together": {("device_id", "nonce")},
            },
        ),
    ]
