"""FakeProvider 自检：确保测试基础设施可用（仅依赖标准库）。"""
from tests.fakes.fake_provider import PERSONA_JSON, FakeProvider


def test_fake_provider_returns_preset_text():
    provider = FakeProvider()
    result = provider.complete(system="s", user="u")
    assert result.text == PERSONA_JSON
    assert result.usage.total_tokens == 100
