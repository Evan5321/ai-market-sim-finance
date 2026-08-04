"""测试用 Fake LLM Provider：返回固定内容，避免真实调用（CI 无需 API Key）。"""
from __future__ import annotations

from app.services.llm.provider import LLMProvider, LLMResult, LLMUsage

PERSONA_JSON = """[{"user_id": "U-001", "attributes": {"年龄": 28, "收入区间": "1.5-2.5万/月", "技术熟练度": "高", "使用目的": "个人记账"}, "behavior_features": ["价格敏感", "重视隐私"]}]"""

SIMULATION_JSON = """[{"user_id": "U-001", "group": "A", "behavior_sequence": [{"event": "view_product", "timestamp": "2026-08-04T10:00:00+08:00", "detail": {}}], "conversion": true, "conversion_stage": "purchase"}]"""


class FakeProvider(LLMProvider):
    """按 system+user 关键词返回预设 JSON 的假适配器。"""

    vendor = "fake"

    def __init__(self, responses: dict[str, str] | None = None) -> None:
        super().__init__(api_key="fake-key", model="fake-model", timeout=1)
        self.responses = responses or {}

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResult:
        text = self.responses.get(f"{system}|{user}", PERSONA_JSON)
        return LLMResult(
            text=text,
            usage=LLMUsage(prompt_tokens=50, completion_tokens=50, total_tokens=100),
        )
