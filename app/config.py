"""应用配置：使用 pydantic-settings 从环境变量读取。"""
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置项。

    - API Key 仅从环境变量读取，严禁写入前端、日志或提交到仓库。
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
    metric_registry_dir: str = "data/metric_registry"  # 指标注册表目录（M1）

    # ---- LLM 调用参数 ----
    llm_default_vendor: str = "deepseek"
    max_workers: int = 5      # 并发批量调用数
    max_retries: int = 2      # LLM 调用重试次数
    max_tokens_per_call: int = 16384
    request_timeout: int = 120  # 秒
    token_budget_usd: float = 10.0  # 每次运行的 Token 预算上限（美元）

    # ---- DeepSeek 官方平台（默认主模型）----
    deepseek_api_key: str = Field(default="", validation_alias="DEEPSEEK_API_KEY")
    deepseek_model: str = Field(default="deepseek-flash", validation_alias="DEEPSEEK_MODEL")
    deepseek_base_url: str = Field(default="https://api.deepseek.com", validation_alias="DEEPSEEK_BASE_URL")

    # ---- 硅基流动 SiliconFlow ----
    siliconflow_api_key: str = Field(default="", validation_alias="SILICONFLOW_API_KEY")
    siliconflow_model: str = Field(default="deepseek-ai/DeepSeek-V4-Flash", validation_alias="SILICONFLOW_MODEL")
    siliconflow_base_url: str = Field(default="https://api.siliconflow.cn/v1", validation_alias="SILICONFLOW_BASE_URL")

    # ---- 其他厂商（可选，按需启用）----
    openai_api_key: str = Field(default="", validation_alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o", validation_alias="OPENAI_MODEL")
    anthropic_api_key: str = Field(default="", validation_alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field(default="claude-sonnet-4-20250514", validation_alias="ANTHROPIC_MODEL")
    gemini_api_key: str = Field(default="", validation_alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-2.5-pro", validation_alias="GEMINI_MODEL")


@lru_cache
def get_settings() -> Settings:
    """获取单例配置（环境变量变化时需重启进程）。"""
    return Settings()


def get_current_llm_config() -> dict:
    """获取当前激活厂商的 LLM 配置（api_key, model, base_url）。

    用于 get_provider() 调用。返回示例：
    {"api_key": "sk-xxx", "model": "deepseek-v4-flash", "base_url": "https://api.deepseek.com"}
    """
    s = get_settings()
    vendor = s.llm_default_vendor.lower()

    if vendor == "deepseek":
        return {
            "api_key": s.deepseek_api_key,
            "model": s.deepseek_model,
            "base_url": s.deepseek_base_url,
        }
    elif vendor == "siliconflow":
        return {
            "api_key": s.siliconflow_api_key,
            "model": s.siliconflow_model,
            "base_url": s.siliconflow_base_url,
        }
    elif vendor == "openai":
        return {"api_key": s.openai_api_key, "model": s.openai_model, "base_url": None}
    elif vendor == "anthropic":
        return {"api_key": s.anthropic_api_key, "model": s.anthropic_model, "base_url": None}
    elif vendor == "gemini":
        return {"api_key": s.gemini_api_key, "model": s.gemini_model, "base_url": None}
    else:
        raise ValueError(f"未配置的 LLM 厂商: {vendor}")
