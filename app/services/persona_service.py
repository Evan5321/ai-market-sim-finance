"""用户画像生成服务（Step 3）。

职责：
- 基于项目输入 + 用户属性调查，构造提示词并调用 LLM 生成画像（T2.1/T2.2）；
- 校验输出 JSON 并持久化（T2.3）；
- 提供复用接口，跳过 LLM 调用以节省 Token（T2.4）。
"""
from __future__ import annotations

import logging

from app.config import Settings
from app.models.schemas import PersonaProfile
from app.models.project import Project
from app.services import storage_service as storage
from app.services.llm.batch import ProgressCallback
from app.services.llm.provider import LLMProvider

logger = logging.getLogger(__name__)


class PersonaService:
    """画像生成服务。"""

    def __init__(self, provider: LLMProvider, settings: Settings) -> None:
        self.provider = provider
        self.settings = settings

    def generate(
        self,
        project: Project,
        persona_count: int = 10,
        selected_attributes: list[str] | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> PersonaProfile:
        """生成一批用户画像。"""
        raise NotImplementedError("T2.2: 构造提示词 → batch_complete → 解析校验 → 落盘")

    def reuse(self, profile_id: str) -> PersonaProfile:
        """复用已保存画像（不调用 LLM）。"""
        raise NotImplementedError("T2.4: 从画像库读取并返回")

    def list_all(self) -> list[dict]:
        """画像库列表（供前端选择复用）。"""
        files = storage.list_files(storage.PROFILES_DIR)
        return [storage.load_json(p) for p in files]
