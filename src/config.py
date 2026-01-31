from __future__ import annotations

import json

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    slack_webhook_url: str | None = None
    slack_default_alert_channel: str = "#eng-alerts"
    slack_default_digest_channel: str = "#eng-digest"
    github_repo_slugs_raw: str | None = Field(default=None, validation_alias="github_repo_slugs")

    @computed_field
    @property
    def github_repo_slugs(self) -> list[str]:
        value = self.github_repo_slugs_raw
        if value is None:
            return []
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    return []
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
                return []
            return [part.strip() for part in stripped.split(",") if part.strip()]
        return []

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
