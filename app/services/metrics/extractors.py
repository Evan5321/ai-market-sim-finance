"""事件观测抽取器（EP-3）。

从用户行为序列中按指标定义抽取原始观测值；新增事件观测类型 = 注册
新的抽取逻辑，核心引擎零改动。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models.schemas import SimulatedUser
from app.services.metrics.registry import MetricDefinition


@dataclass(frozen=True)
class Observation:
    """一条原始观测：某个用户在某事件上的取值（value 可为 None 表示仅计数）。"""

    user_id: str
    group: str
    event: str
    timestamp: str
    value: Any = None
    detail: dict[str, Any] = field(default_factory=dict)


def dig_value(detail: dict[str, Any], path: str | None) -> Any:
    """按路径取值：'detail.score' → detail['score']；支持多级点路径。"""
    if not path:
        return None
    keys = [key for key in path.split(".") if key and key != "detail"]
    node: Any = detail
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def extract_observations(
    definition: MetricDefinition, users: list[SimulatedUser]
) -> list[Observation]:
    """按指标定义抽取全部观测（遍历事件序列，事件类型精确匹配）。"""
    event_types = set(definition.source.get("event_types") or [])
    value_field = definition.source.get("value_field")
    observations: list[Observation] = []
    for user in users:
        for event in user.behavior_sequence:
            if event.event not in event_types:
                continue
            observations.append(
                Observation(
                    user_id=user.user_id,
                    group=user.group,
                    event=event.event,
                    timestamp=str(event.timestamp),
                    value=dig_value(event.detail, value_field),
                    detail=dict(event.detail or {}),
                )
            )
    return observations


def extract_event_names(users: list[SimulatedUser]) -> set[str]:
    """收集数据中实际出现过的事件名（用于依赖缺失提示）。"""
    return {event.event for user in users for event in user.behavior_sequence}
