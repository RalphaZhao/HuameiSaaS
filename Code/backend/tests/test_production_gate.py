import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from pydantic import SecretStr

from app.config import Settings
from app.main import create_app
from app.services.production import production_findings, validate_production


class ProductionGateUnitTests(TestCase):
    def settings(self, directory: str, **overrides) -> Settings:
        values = {
            "env": "production",
            "mysql_url": SecretStr("mysql://huamei_app:secret@db.example.com:3306/huamei"),
            "auth_cookie_secure": True,
            "auth_origins": "https://admin.example.com",
            "export_dir": directory,
            "invitation_delivery_provider": "controlled",
            "invitation_outbox_key": SecretStr("production-outbox-key"),
            "recovery_enabled": True,
            "recovery_provider": "manual",
            "recovery_delivery_dir": directory,
            "recovery_outbox_key": SecretStr("production-recovery-key"),
        }
        values.update(overrides)
        return Settings(**values)

    def test_huamei_env_and_valid_production_profile(self) -> None:
        with TemporaryDirectory() as directory:
            settings = self.settings(directory)
            self.assertEqual(settings.environment, "production")
            self.assertEqual(production_findings(settings), [])
            validate_production(settings)
        with patch.dict(os.environ, {"HUAMEI_ENV": "production"}, clear=False):
            self.assertEqual(Settings().environment, "production")

    def test_production_rejects_unsafe_modes_cookie_origin_and_root_database(self) -> None:
        with TemporaryDirectory() as directory:
            settings = self.settings(
                directory, demo_mode=True, fixed_credentials_enabled=True,
                sample_restore_enabled=True, auth_cookie_secure=False,
                auth_origins="http://admin.example.com",
                mysql_url=SecretStr("mysql://root:secret@db.example.com:3306/huamei"),
            )
            findings = production_findings(settings)
            text = "；".join(findings)
            self.assertIn("demo", text)
            self.assertIn("固定凭据", text)
            self.assertIn("示例数据", text)
            self.assertIn("Secure Cookie", text)
            self.assertIn("HTTPS", text)
            self.assertIn("root", text)
            with self.assertRaises(ValueError):
                validate_production(settings)

    def test_export_directory_must_be_private_and_outside_workspace(self) -> None:
        with TemporaryDirectory() as workspace:
            export = Path(workspace) / "exports"
            export.mkdir()
            settings = self.settings(str(export))
            with patch("app.services.production.Path.cwd", return_value=Path(workspace)):
                findings = production_findings(settings)
            self.assertTrue(any("工作区" in finding for finding in findings))
        with TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            settings = self.settings(str(missing))
            self.assertTrue(any("导出目录必须存在且为目录" in finding for finding in production_findings(settings)))

    def test_manual_recovery_requires_private_writable_directory_and_key(self) -> None:
        with TemporaryDirectory() as directory:
            missing = Path(directory) / "missing-recovery"
            settings = self.settings(
                directory, recovery_delivery_dir=str(missing),
                recovery_outbox_key=None,
            )
            findings = production_findings(settings)
            self.assertTrue(any("找回投递目录必须存在且为目录" in item for item in findings))
            self.assertTrue(any("找回投递必须配置 outbox 密钥" in item for item in findings))

    def test_strict_preflight_and_startup_fail_fast(self) -> None:
        with TemporaryDirectory() as directory:
            development = self.settings(
                directory, env="development", auth_cookie_secure=False,
            )
            with self.assertRaises(ValueError):
                validate_production(development, strict=True)
        with patch.dict(os.environ, {
            "HUAMEI_ENV": "production",
            "HUAMEI_AUTH_COOKIE_SECURE": "0",
        }, clear=False):
            with self.assertRaises(ValueError):
                create_app()
