"""应用配置：使用 pydantic-settings 从 .env 读取（字段与 .env.example 对应）。"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置项。

    - 字段名与 .env 键一一对应（大小写不敏感）。
    - API Key 仅存在于服务端环境变量，严禁写入前端或提交到仓库。
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用 ----
    app_name: str = "ai-market-sim-finance"
    app_port: int = 5000
    debug: bool = False
    secret_key: str = "dev-secret-change-me"

    # ---- LLM 调用参数 ----
    llm_default_vendor: str = "openai"
    max_workers: int = 5      # 并发批量调用数
    max_retries: int = 2      # LLM 调用重试次数
    max_tokens_per_call: int = 4096
    request_timeout: int = 120  # 秒

    # ---- 各厂商 API Key 与模型（至少配置一家）----
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-20250514"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-pro"


@lru_cache
def get_settings() -> Settings:
    """获取单例配置（环境变量变化时需重启进程）。"""
    return Settings()
