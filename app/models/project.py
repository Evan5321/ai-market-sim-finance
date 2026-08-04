"""项目模型：一次完整 5 步流程的运行上下文（project.json）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

EntryType = Literal["build_product", "business_question"]


class Project(BaseModel):
    """项目 = 一次完整的「输入 → 画像 → 模拟 → 分析」流程。"""

    project_id: str
    entry_type: EntryType
    input: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    llm_vendor: str = "openai"
    created_at: datetime = Field(default_factory=datetime.now)

    # 运行中逐步填充的产物引用
    profile_id: str | None = None
    simulation_id: str | None = None
