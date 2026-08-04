"""LLM 厂商适配器抽象与工厂。

- LLMProvider：所有厂商适配器的统一接口。
- get_provider()：按厂商名懒加载对应模块并实例化，
  避免在未安装某厂商 SDK 时影响应用启动（FR-07 多厂商支持）。
"""
from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMUsage:
    """单次调用的 Token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    total_tokens: int = 0


@dataclass
class LLMResult:
    """单次调用结果。"""

    text: str
    usage: LLMUsage = field(default_factory=LLMUsage)


class LLMProvider(ABC):
    """厂商适配器统一接口。"""

    vendor: str = ""

    def __init__(self, api_key: str, model: str, timeout: int = 120) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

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


# 厂商名 → 适配器模块（模块内提供 create_provider() 工厂函数）
_PROVIDER_MODULES: dict[str, str] = {
    "openai": "app.services.llm.openai_provider",
    "anthropic": "app.services.llm.anthropic_provider",
    "gemini": "app.services.llm.gemini_provider",
}


def get_provider(vendor: str, api_key: str, model: str, timeout: int = 120) -> LLMProvider:
    """按厂商名懒加载并创建适配器实例。

    新厂商支持：新增适配器模块，并在此注册（设计原则 2：可扩展性）。
    """
    module_name = _PROVIDER_MODULES.get(vendor.lower())
    if module_name is None:
        raise ValueError(f"不支持的 LLM 厂商: {vendor}（可用: {', '.join(_PROVIDER_MODULES)}）")
    module = importlib.import_module(module_name)
    return module.create_provider(api_key=api_key, model=model, timeout=timeout)
