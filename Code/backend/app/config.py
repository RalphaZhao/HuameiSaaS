import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HUAMEI_", env_file=BACKEND_ENV_FILE,
        env_file_encoding="utf-8", extra="ignore",
    )

    app_name: str = "华美 SaaS 管理后台"
    mysql_url: SecretStr | None = None
    auth_origins: str = "http://127.0.0.1:5173"
    env: str = "development"
    auth_cookie_secure: bool = True
    demo_mode: bool = False
    fixed_credentials_enabled: bool = False
    sample_restore_enabled: bool = False
    export_dir: str | None = None
    recovery_enabled: bool = True
    recovery_provider: str = "manual"
    recovery_delivery_dir: str | None = None
    recovery_outbox_key: SecretStr | None = None
    invitation_delivery_provider: str = "controlled"
    invitation_delivery_dir: str | None = None
    invitation_outbox_key: SecretStr | None = None

    @field_validator("auth_origins")
    @classmethod
    def validate_origins(cls, value: str) -> str:
        origins = value.split(",")
        for origin in origins:
            parsed = urlsplit(origin.strip())
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or "*" in origin
            ):
                raise ValueError("来源必须是明确的 HTTP 或 HTTPS 源")
        return ",".join(origin.strip() for origin in origins)

    @property
    def environment(self) -> str:
        return self.env

    @property
    def authentication_ready(self) -> bool:
        return self.mysql_url is not None and bool(self.mysql_url.get_secret_value().strip())

    @property
    def allowed_auth_origins(self) -> frozenset[str]:
        return frozenset(self.auth_origins.split(","))

    @property
    def invitation_delivery_ready(self) -> bool:
        if self.invitation_delivery_provider != "controlled":
            return False
        return self.invitation_outbox_key is not None

    @property
    def recovery_delivery_ready(self) -> bool:
        if not self.recovery_enabled or self.recovery_provider != "manual":
            return False
        if self.recovery_outbox_key is None or not self.recovery_delivery_dir:
            return False
        root = Path(self.recovery_delivery_dir).expanduser()
        return root.is_dir() and os.access(root, os.W_OK)
