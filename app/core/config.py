from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _interpolate_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_VAR_RE.sub(lambda m: os.getenv(m.group(1), ""), value)
    if isinstance(value, list):
        return [_interpolate_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _interpolate_env(v) for k, v in value.items()}
    return value


class SecurityConfig(BaseModel):
    allowed_internal_hosts: list[str] = Field(default_factory=list)
    fetch_link_preview: bool = False


class BillingConfig(BaseModel):
    enable_signup_gift: bool = False
    signup_gift_credits: int = 0
    insufficient_reply: str = "当前可用点数不足，请直接在此对话发送 /redeem 加您的卡密完成充值。"
    hold_ttl_seconds: int = 900
    hibernate_inactive_days: int = 7


class MediaConfig(BaseModel):
    max_image_bytes: int = 10_485_760
    max_voice_bytes: int = 5_242_880
    max_file_bytes: int = 20_971_520
    max_video_bytes: int = 52_428_800
    max_extracted_chars: int = 20_000
    max_zip_uncompressed_bytes: int = 104_857_600


class MemoryConfig(BaseModel):
    max_turns: int = 10
    ttl_seconds: int = 7200


class RouteConfig(BaseModel):
    command: str
    type: Literal["webhook", "openai"]
    description: str = ""
    enabled: bool = True
    # Common
    timeout_seconds: float = 30.0
    max_freeze_credits: int = 10
    # Webhook
    endpoint: str = ""
    secret: str = ""
    fixed_cost: int = 1
    # OpenAI compatible
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    max_tokens: int = 2000
    credits_per_1k_tokens: int = 10
    system_prompt: str = "你是一个专业、简洁的微信 AI 助手。"


class YamlConfig(BaseModel):
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    billing: BillingConfig = Field(default_factory=BillingConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    routes: list[RouteConfig] = Field(default_factory=list)


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MASTER_ENCRYPTION_KEY: str = "dev-insecure-change-me-32-bytes-key"
    ADMIN_SECRET_TOKEN: str = "dev-admin-change-me"
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/gateway.db"
    REDIS_URL: str = ""
    CONFIG_PATH: str = "./data/config.yaml"
    MEDIA_TMP_DIR: str = "./data/media_tmp"
    MEDIA_SIGNING_TTL_SECONDS: int = 3600
    PUBLIC_BASE_URL: str = "http://localhost:8000"
    ILINK_BASE_URL: str = "https://ilinkai.weixin.qq.com"
    ILINK_CDN_BASE_URL: str = "https://novac2c.cdn.weixin.qq.com/c2c"
    UPSTREAM_API_KEY: str = ""
    WEBHOOK_SECRET: str = ""


def load_yaml_config(config_path: str | Path) -> YamlConfig:
    path = Path(config_path)
    if not path.is_file():
        example_path = Path("config.example.yaml")
        if example_path.is_file():
            path = example_path
        else:
            return YamlConfig()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return YamlConfig()
    return YamlConfig.model_validate(_interpolate_env(raw))


class AppConfig:
    def __init__(self, env: EnvSettings | None = None, yaml_cfg: YamlConfig | None = None):
        self.env = env or EnvSettings()
        self.yaml = yaml_cfg or load_yaml_config(self.env.CONFIG_PATH)

    def allowed_internal_hosts(self) -> set[str]:
        return {h.strip().lower() for h in self.yaml.security.allowed_internal_hosts if h.strip()}
