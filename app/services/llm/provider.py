"""LLM 厂商适配器抽象与工厂。

- LLMProvider：所有厂商适配器的统一接口。
- LLMError：LLM 调用异常体系。
- get_provider()：按厂商名懒加载对应模块并实例化，
  避免在未安装某厂商 SDK 时影响应用启动（FR-07 多厂商支持）。
- get_default_provider()：从配置读取当前激活厂商并创建实例。
"""
from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


# ========== 异常体系 ==========

class LLMError(Exception):
    """LLM 调用基础异常。"""


class LLMTimeoutError(LLMError):
    """请求超时。"""


class LLMRateLimitError(LLMError):
    """触发速率限制（429）。"""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class LLMAuthError(LLMError):
    """认证失败（401/403）。"""


class LLMServerError(LLMError):
    """服务端错误（5xx）。"""


class LLMConnectionError(LLMError):
    """网络连接失败（可重试）。"""


class LLMClientError(LLMError):
    """其他客户端错误（4xx 非 401/403/429）。"""


# ========== 数据结构 ==========

@dataclass
class LLMUsage:
    """单次调用的 Token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    total_tokens: int = 0


@dataclass
class LLMResult:
    """单次调用结果。"""

    text: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    raw: object | None = None  # 原始响应对象（调试用）


# ========== 适配器抽象 ==========

class LLMProvider(ABC):
    """厂商适配器统一接口。"""

    vendor: str = ""

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout: int = 120,
        base_url: str | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = base_url

    @abstractmethod
    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        """执行一次文本补全调用。"""


# ========== 工厂 ==========

# 厂商名 → 适配器模块（模块内提供 create_provider() 工厂函数）
_PROVIDER_MODULES: dict[str, str] = {
    "openai": "app.services.llm.openai_provider",
    "anthropic": "app.services.llm.anthropic_provider",
    "gemini": "app.services.llm.gemini_provider",
    "deepseek": "app.services.llm.deepseek_provider",
    "siliconflow": "app.services.llm.siliconflow_provider",
}


def get_provider(
    vendor: str,
    api_key: str,
    model: str,
    timeout: int = 120,
    base_url: str | None = None,
) -> LLMProvider:
    """按厂商名懒加载并创建适配器实例。

    新厂商支持：新增适配器模块，并在此注册（设计原则 2：可扩展性）。
    base_url 仅对 OpenAI 兼容厂商（deepseek / siliconflow 等）生效。
    """
    module_name = _PROVIDER_MODULES.get(vendor.lower())
    if module_name is None:
        raise ValueError(
            f"不支持的 LLM 厂商: {vendor}（可用: {', '.join(_PROVIDER_MODULES)}）"
        )
    module = importlib.import_module(module_name)
    return module.create_provider(
        api_key=api_key, model=model, timeout=timeout, base_url=base_url
    )


def get_default_provider() -> LLMProvider:
    """从应用配置创建当前激活厂商的 Provider 实例。

    读取 config.Settings 中的 llm_default_vendor 及对应厂商的 API Key/Model/BaseURL。
    """
    from app.config import get_current_llm_config, get_settings

    s = get_settings()
    cfg = get_current_llm_config()

    if not cfg["api_key"]:
        raise LLMAuthError(
            f"厂商 [{s.llm_default_vendor}] 的 API Key 未配置。"
            f"请设置环境变量或写入 .env 文件。"
        )

    return get_provider(
        vendor=s.llm_default_vendor,
        api_key=cfg["api_key"],
        model=cfg["model"],
        timeout=s.request_timeout,
        base_url=cfg.get("base_url"),
    )
