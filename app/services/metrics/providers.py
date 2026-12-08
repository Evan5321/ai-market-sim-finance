"""前置依赖数据抽象层（EP-2）。

指标计算所需的上下文数据（行为事件流、分组配置、画像属性……）统一由
DataProvider 提供；新增前置依赖数据 = 实现一个 Provider 并 register_provider()，
核心引擎零改动。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from app.models.schemas import Simulation

logger = logging.getLogger(__name__)


@dataclass
class MetricContext:
    """一次指标计算的上下文（随 simulation 构建一次，跨指标复用）。"""

    simulation: Simulation


class DataProvider:
    """数据提供者基类：key 需与指标定义 source.provider 一致。"""

    key: str = ""

    def is_available(self, context: MetricContext) -> bool:
        """判断上下文是否满足本 Provider 的数据要求。"""
        return True

    def provide(self, context: MetricContext) -> Any:
        raise NotImplementedError


class SimulationEventsProvider(DataProvider):
    """内置 Provider：提供模拟数据（行为序列 / 分组 / 转化状态）。"""

    key = "simulation_events"

    def is_available(self, context: MetricContext) -> bool:
        return context.simulation is not None and len(context.simulation.users) > 0

    def provide(self, context: MetricContext) -> Simulation:
        return context.simulation


_PROVIDERS: dict[str, DataProvider] = {}


def register_provider(provider: DataProvider) -> None:
    """注册（或覆盖）一个 DataProvider（EP-2 扩展点）。"""
    if not provider.key:
        raise ValueError("DataProvider.key 不能为空")
    _PROVIDERS[provider.key] = provider
    logger.info("[metrics] 已注册 DataProvider: %s", provider.key)


def get_provider(key: str) -> DataProvider | None:
    """按 key 查询 Provider；未注册返回 None。"""
    return _PROVIDERS.get(key)


def known_providers() -> list[str]:
    return sorted(_PROVIDERS)


register_provider(SimulationEventsProvider())
