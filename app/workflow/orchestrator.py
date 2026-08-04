"""5 步流程状态机：entry → input → persona → simulation → analysis。

支持推进、回退与进度计算（FR-09 运行可见性 / FR-05 流程条）。
"""
from __future__ import annotations

from enum import Enum

from app.models.project import Project


class Step(str, Enum):
    ENTRY = "entry"
    INPUT = "input"
    PERSONA = "persona"
    SIMULATION = "simulation"
    ANALYSIS = "analysis"


_STEP_ORDER: list[Step] = [
    Step.ENTRY,
    Step.INPUT,
    Step.PERSONA,
    Step.SIMULATION,
    Step.ANALYSIS,
]


class WorkflowOrchestrator:
    """管理单个项目的 5 步流程状态与产物引用。"""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.current_step: Step = Step.ENTRY

    def advance(self) -> Step:
        """推进到下一步。"""
        index = _STEP_ORDER.index(self.current_step)
        if index < len(_STEP_ORDER) - 1:
            self.current_step = _STEP_ORDER[index + 1]
        return self.current_step

    def back(self) -> Step:
        """回退一步（改参数后重跑，FR-10）。"""
        index = _STEP_ORDER.index(self.current_step)
        if index > 0:
            self.current_step = _STEP_ORDER[index - 1]
        return self.current_step

    def progress(self) -> int:
        """当前流程进度百分比（0~100）。"""
        return int(_STEP_ORDER.index(self.current_step) / (len(_STEP_ORDER) - 1) * 100)
