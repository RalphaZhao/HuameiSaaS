import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.config import BACKEND_ENV_FILE, Settings


class SettingsEnvFileTests(TestCase):
    def test_default_env_file_is_pinned_to_backend_directory(self) -> None:
        self.assertEqual(Path(Settings.model_config["env_file"]), BACKEND_ENV_FILE)
        self.assertEqual(BACKEND_ENV_FILE, Path(__file__).resolve().parents[1] / ".env")

    def test_temporary_dotenv_is_loaded_as_utf8(self) -> None:
        with TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                "# 中文注释\n"
                "HUAMEI_APP_NAME=临时环境配置\n"
                "HUAMEI_MYSQL_URL=mysql://dev_user:dev_password@127.0.0.1:3306/dev_db\n"
                "HUAMEI_AUTH_ORIGINS=https://admin.example.test\n"
                "HUAMEI_AUTH_COOKIE_SECURE=0\n",
                encoding="utf-8",
            )
            with patch.dict(Settings.model_config, {"env_file": env_file}, clear=False):
                with patch.dict(os.environ, {}, clear=True):
                    settings = Settings()
        self.assertEqual(settings.app_name, "临时环境配置")
        self.assertEqual(settings.mysql_url.get_secret_value(), (
            "mysql://dev_user:dev_password@127.0.0.1:3306/dev_db"
        ))
        self.assertEqual(settings.auth_origins, "https://admin.example.test")
        self.assertFalse(settings.auth_cookie_secure)

    def test_environment_variables_override_dotenv(self) -> None:
        with TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("HUAMEI_APP_NAME=文件优先\n", encoding="utf-8")
            with patch.dict(Settings.model_config, {"env_file": env_file}, clear=False):
                with patch.dict(os.environ, {"HUAMEI_APP_NAME": "环境变量优先"}, clear=True):
                    settings = Settings()
        self.assertEqual(settings.app_name, "环境变量优先")

    def test_current_working_directory_dotenv_is_not_loaded(self) -> None:
        original = Path.cwd()
        with TemporaryDirectory() as directory:
            Path(directory, ".env").write_text(
                "HUAMEI_APP_NAME=外部意外文件\n", encoding="utf-8",
            )
            try:
                os.chdir(directory)
                with patch.dict(os.environ, {}, clear=True):
                    settings = Settings()
            finally:
                os.chdir(original)
        self.assertNotEqual(settings.app_name, "外部意外文件")
