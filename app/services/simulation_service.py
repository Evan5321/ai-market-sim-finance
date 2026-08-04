"""模拟交互服务（Step 4）。

职责：
- 基于画像 + 实验分组配置 + 目标指标，构造提示词并调用 LLM 生成行为序列（T3.1/T3.2）；
- 校验输出（user_id/group/events/conversion/timestamp）并落盘（T3.2）；
- 提供复用接口（T3.3）。
"""
from __future__ import annotations

import logging

from app.config import Settings
from app.models.schemas import Simulation
from app.services import storage_service as storage
from app.services.llm.batch import ProgressCallback
from app.services.llm.provider import LLMProvider

logger = logging.getLogger(__name__)


class SimulationService:
    """模拟交互服务。"""

    def __init__(self, provider: LLMProvider, settings: Settings) -> None:
        self.provider = provider
        self.settings = settings

    def run(
        self,
        project_id: str,
        profile_id: str,
        experiment: dict,
        metrics: list[str] | None = None,
        rounds: int = 1,
        progress_cb: ProgressCallback | None = None,
    ) -> Simulation:
        """运行一轮或多轮模拟交互。"""
        raise NotImplementedError("T3.2: 按分组构造提示词 → batch_complete → 解析校验 → 落盘")

    def reuse(self, simulation_id: str) -> Simulation:
        """复用已保存的模拟数据。"""
        raise NotImplementedError("T3.3: 从模拟库读取并返回")

    def list_all(self) -> list[dict]:
        """模拟数据列表（供前端选择复用）。"""
        files = storage.list_files(storage.SIMULATIONS_DIR)
        return [storage.load_json(p) for p in files]
