from django.apps import AppConfig
from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured


@checks.register(checks.Tags.security)
def check_production_security_configuration(app_configs, **kwargs):
    from config.settings import validate_production_secrets

    errors = []
    try:
        validate_production_secrets(
            debug=bool(getattr(settings, "DEBUG", False)),
            testing=bool(getattr(settings, "TESTING", False)),
            secret_key=getattr(settings, "SECRET_KEY", ""),
            device_master_key=getattr(settings, "DEVICE_MASTER_KEY", ""),
            device_master_keys=getattr(settings, "DEVICE_MASTER_KEYS", {}),
            allowed_hosts=getattr(settings, "ALLOWED_HOSTS", []),
            caches=getattr(settings, "CACHES", None),
        )
    except ImproperlyConfigured as exc:
        errors.append(
            checks.Error(
                str(exc),
                id="devices.E001",
            )
        )
    return errors


class DevicesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "devices"
