from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HUAMEI_")

    app_name: str = "华美 SaaS 管理后台"
