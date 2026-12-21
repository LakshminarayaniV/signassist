import importlib.util
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from config.logging_filters import RedactingFilter, redact_log_text


def _load_deploy_script(script_name: str):
    scripts_dir = Path(settings.BASE_DIR).parent / "deploy" / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location(script_name, scripts_dir / f"{script_name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Stage56SecurityAndOpsTests(SimpleTestCase):
    def test_redacting_filter_scrubs_secrets_without_breaking_diagnostics(self):
        raw = (
            "Auth failed for user_id=42 Bearer abc.def.ghi "
            "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjoxfQ.sig12345 "
            "password=MySecretPass DEVICE_MASTER_KEY=super_secret_key_value "
            "https://app.example/reset-password?token=reset_tok_999"
        )
        redacted = redact_log_text(raw)
        self.assertIn("Auth failed for user_id=42", redacted)
        self.assertNotIn("abc.def.ghi", redacted)
        self.assertNotIn("sig12345", redacted)
        self.assertNotIn("MySecretPass", redacted)
        self.assertNotIn("super_secret_key_value", redacted)
        self.assertNotIn("reset_tok_999", redacted)

        record = logging.LogRecord(
            name="signassist.security",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="Login error token=%s",
            args=("secret_tok_abc",),
            exc_info=None,
        )
        self.assertTrue(RedactingFilter().filter(record))
        self.assertNotIn("secret_tok_abc", record.getMessage())

    def test_backup_retention_prunes_old_bundles_and_keeps_recent(self):
        backup_mod = _load_deploy_script("backup_coordinated")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            old_bkp = tmp_dir / "signassist_backup_20260101T000000Z.tar.enc"
            old_sha = tmp_dir / "signassist_backup_20260101T000000Z.tar.enc.sha256"
            new_bkp = tmp_dir / "signassist_backup_20261220T000000Z.tar.enc"
            new_sha = tmp_dir / "signassist_backup_20261220T000000Z.tar.enc.sha256"

            for f in (old_bkp, old_sha, new_bkp, new_sha):
                f.write_text("data", encoding="utf-8")

            old_time = time.time() - (20 * 86400)
            os.utime(old_bkp, (old_time, old_time))
            os.utime(old_sha, (old_time, old_time))

            pruned = backup_mod.prune_expired_backups(tmp_dir, retain_days=14)
            self.assertEqual(pruned, 1)
            self.assertFalse(old_bkp.exists())
            self.assertFalse(old_sha.exists())
            self.assertTrue(new_bkp.exists())
            self.assertTrue(new_sha.exists())

    def test_ops_health_check_and_launch_config_validator(self):
        ops_mod = _load_deploy_script("check_ops_health")
        cfg_mod = _load_deploy_script("verify_launch_config")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            # Missing backup -> unhealthy
            res_missing = ops_mod.check_ops_health(disk_path=tmp_dir, backup_dir=tmp_dir, max_disk_percent=99.9)
            self.assertFalse(res_missing["healthy"])

            # Fresh backup -> healthy
            (tmp_dir / "signassist_backup_20261220T120000Z.tar.enc").write_text("enc", encoding="utf-8")
            res_ok = ops_mod.check_ops_health(disk_path=tmp_dir, backup_dir=tmp_dir, max_disk_percent=99.9)
            self.assertTrue(res_ok["healthy"])

            # Placeholder detection
            sample_cfg = tmp_dir / "_headers"
            sample_cfg.write_text("connect-src 'self' https://api.yourdomain.example;", encoding="utf-8")
            self.assertFalse(cfg_mod.validate_launch_files([sample_cfg])["ready"])

            sample_cfg.write_text("connect-src 'self' https://api.signassist.org;", encoding="utf-8")
            self.assertTrue(cfg_mod.validate_launch_files([sample_cfg])["ready"])
