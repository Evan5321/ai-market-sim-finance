"""数据模型：用户画像 / 模拟交互 / 分析结果的 pydantic Schema。

结构与 PRD.md §7 中的 JSON 示例保持一致。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ---------- 用户画像（personas.json） ----------
class Persona(BaseModel):
    """单个虚拟用户画像。"""

    user_id: str
    attributes: dict[str, Any] = Field(default_factory=dict)
    behavior_features: list[str] = Field(default_factory=list)


class PersonaProfile(BaseModel):
    """一批用户画像。"""

    profile_id: str
    project_id: str
    personas: list[Persona] = Field(default_factory=list)
    llm_meta: dict[str, Any] = Field(default_factory=dict)


# ---------- 模拟交互（simulation.json） ----------
class ExperimentGroup(BaseModel):
    """A/B 测试分组配置（T3.4）：组标识、组名、组别描述、该组用户数。

    分组配置驱动提示词构造与 simulation.json 落盘字段。
    """

    name: str  # 组标识（如 A / B）
    label: str = ""  # 组名（如 对照组 / 实验组）
    description: str = ""  # 组别描述（如 7 天试用期）
    count: int = 10  # 该组用户数


class BehaviorEvent(BaseModel):
    """单个行为事件。"""

    event: str
    timestamp: datetime
    detail: dict[str, Any] = Field(default_factory=dict)


class SimulatedUser(BaseModel):
    """单个虚拟用户的完整行为序列。

    user_id / group 允许缺省：解析阶段会按分组与编号回填（容错 LLM 偶发遗漏）。
    """

    user_id: str = ""
    group: str = ""
    behavior_sequence: list[BehaviorEvent] = Field(default_factory=list)
    conversion: bool = False
    conversion_stage: str | None = None


class Simulation(BaseModel):
    """一次模拟交互实验。"""

    simulation_id: str
    project_id: str
    profile_id: str | None = None
    experiment: dict[str, Any] = Field(default_factory=dict)
    users: list[SimulatedUser] = Field(default_factory=list)
    llm_meta: dict[str, Any] = Field(default_factory=dict)


# ---------- 分析结果（analysis.json） ----------
class Analysis(BaseModel):
    """指标计算结果 + AI 建议。"""

    simulation_id: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    suggestions: list[str] = Field(default_factory=list)
