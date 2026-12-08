"""Phase 1 LLM 服务层单元测试。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.llm.provider import (
    LLMAuthError,
    LLMError,
    LLMProvider,
    LLMRateLimitError,
    LLMResult,
    LLMServerError,
    LLMTimeoutError,
    LLMUsage,
    get_provider,
)
from app.services.llm.batch import batch_complete, batch_complete_detailed, BatchResult
from app.services.llm.usage import (
    estimate_tokens,
    get_usage_summary,
    record_usage,
    read_usage_log,
)
from app.services.llm.prompts.manager import (
    list_templates,
    load_prompt,
    get_latest_version,
)
from tests.fakes.fake_provider import FakeProvider, PERSONA_JSON, SIMULATION_JSON


# ========== T1.1 Provider 抽象与工厂 ==========

class TestProviderFactory:
    """T1.1: LLMProvider 抽象 + get_provider() 工厂。"""

    def test_get_provider_deepseek(self):
        """DeepSeek 适配器可通过工厂创建。"""
        p = get_provider("deepseek", api_key="sk-test", model="deepseek-v4-flash")
        assert p.vendor == "deepseek"
        assert p.model == "deepseek-v4-flash"
        assert p.base_url == "https://api.deepseek.com"

    def test_get_provider_siliconflow(self):
        """硅基流动适配器可通过工厂创建。"""
        p = get_provider("siliconflow", api_key="sk-test", model="deepseek-ai/DeepSeek-V4-Flash")
        assert p.vendor == "siliconflow"
        assert p.base_url == "https://api.siliconflow.cn/v1"

    def test_get_provider_openai(self):
        """OpenAI 适配器可通过工厂创建。"""
        p = get_provider("openai", api_key="sk-test", model="gpt-4o")
        assert p.vendor == "openai"
        assert p.base_url is None

    def test_get_provider_custom_base_url(self):
        """自定义 base_url 可覆盖默认值。"""
        p = get_provider("deepseek", api_key="sk-test", model="m", base_url="https://custom.api.com")
        assert p.base_url == "https://custom.api.com"

    def test_get_provider_unknown_vendor(self):
        """不支持的厂商应抛出 ValueError。"""
        with pytest.raises(ValueError, match="不支持的 LLM 厂商"):
            get_provider("unknown", api_key="k", model="m")

    def test_provider_is_abstract(self):
        """LLMProvider 是抽象类，不能直接实例化。"""
        with pytest.raises(TypeError):
            LLMProvider(api_key="k", model="m")  # type: ignore[abstract]


class TestDeepSeekProvider:
    """T1.2: DeepSeek 适配器继承 OpenAI 兼容接口。"""

    def test_deepseek_inherits_openai(self):
        """DeepSeekProvider 继承自 OpenAIProvider。"""
        from app.services.llm.openai_provider import OpenAIProvider
        from app.services.llm.deepseek_provider import DeepSeekProvider

        p = DeepSeekProvider(api_key="sk-test", model="deepseek-v4-flash")
        assert isinstance(p, OpenAIProvider)
        assert p.vendor == "deepseek"
        assert p.max_retries == 2  # 继承 OpenAI 的重试配置


class TestSiliconFlowProvider:
    """T1.2: 硅基流动适配器继承 OpenAI 兼容接口。"""

    def test_siliconflow_inherits_openai(self):
        """SiliconFlowProvider 继承自 OpenAIProvider。"""
        from app.services.llm.openai_provider import OpenAIProvider
        from app.services.llm.siliconflow_provider import SiliconFlowProvider

        p = SiliconFlowProvider(api_key="sk-test", model="m")
        assert isinstance(p, OpenAIProvider)
        assert p.vendor == "siliconflow"


# ========== T1.3 批量并发 ==========

class TestBatchComplete:
    """T1.3: batch_complete 并发批量调用。"""

    def test_batch_returns_all_results(self, fake_provider: FakeProvider):
        """并发调用返回所有结果。"""
        tasks = [
            {"system": "s", "user": f"task-{i}"}
            for i in range(5)
        ]
        results = batch_complete(fake_provider, tasks, max_workers=3)
        assert len(results) == 5
        assert fake_provider.call_count == 5

    def test_batch_preserves_count(self, fake_provider: FakeProvider):
        """结果数量与任务数量一致。"""
        tasks = [{"system": "s", "user": "u"}] * 10
        results = batch_complete(fake_provider, tasks, max_workers=5)
        assert len(results) == 10

    def test_batch_progress_callback(self, fake_provider: FakeProvider):
        """进度回调被正确调用。"""
        progress_log: list[tuple[int, int]] = []
        tasks = [{"system": "s", "user": "u"}] * 3
        batch_complete(
            fake_provider, tasks, max_workers=2,
            progress_cb=lambda done, total: progress_log.append((done, total)),
        )
        assert len(progress_log) == 3
        assert progress_log[-1] == (3, 3)

    def test_batch_tolerates_errors(self):
        """单个任务失败不阻塞其他任务。"""
        provider = FakeProvider(fail_on=True)
        tasks = [{"system": "s", "user": f"u-{i}"} for i in range(3)]
        results = batch_complete(provider, tasks, max_workers=2)
        assert len(results) == 0  # 全部失败

    def test_batch_mixed_success_failure(self):
        """部分成功部分失败时只返回成功结果。"""
        call_count = [0]
        provider = FakeProvider()
        # 让第 2 次调用失败
        original_complete = provider.complete

        def flaky_complete(*, system, user, **kwargs):
            call_count[0] += 1
            if call_count[0] == 2:
                raise LLMError("模拟失败")
            return original_complete(system=system, user=user, **kwargs)

        provider.complete = flaky_complete  # type: ignore[assignment]
        tasks = [{"system": "s", "user": f"u-{i}"} for i in range(3)]
        results = batch_complete(provider, tasks, max_workers=1)
        assert len(results) == 2  # 2 成功 1 失败

    def test_batch_detailed_returns_summary(self, fake_provider: FakeProvider):
        """batch_complete_detailed 返回 token 汇总。"""
        tasks = [{"system": "s", "user": "u"}] * 3
        result = batch_complete_detailed(fake_provider, tasks, max_workers=2)
        assert isinstance(result, BatchResult)
        assert result.success_count == 3
        assert result.error_count == 0
        assert result.total_tokens == 300  # 3 × 100
        assert result.total_prompt_tokens == 150  # 3 × 50


# ========== T1.4 用量记账 ==========

class TestUsage:
    """T1.4: Token 记账与费用估算。"""

    def test_record_usage_writes_log(self, tmp_path: Path, monkeypatch):
        """record_usage 追加日志到 jsonl 文件。"""
        from app.services.llm import usage as usage_mod

        log_path = tmp_path / "usage_log.jsonl"
        monkeypatch.setattr(usage_mod, "_USAGE_LOG", log_path)

        result = LLMResult(
            text="test",
            usage=LLMUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )
        record = record_usage("deepseek", "deepseek-v4-flash", "test_step", result)

        assert record["vendor"] == "deepseek"
        assert record["prompt_tokens"] == 100
        assert record["total_tokens"] == 150
        assert record["cost_usd"] > 0
        assert log_path.exists()

        # 验证文件内容是合法 JSON
        lines = log_path.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 1
        json.loads(lines[0])

    def test_record_usage_multiple(self, tmp_path: Path, monkeypatch):
        """多次调用追加多行。"""
        from app.services.llm import usage as usage_mod

        log_path = tmp_path / "usage_log.jsonl"
        monkeypatch.setattr(usage_mod, "_USAGE_LOG", log_path)

        result = LLMResult(
            text="test", usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        )
        record_usage("deepseek", "m", "step1", result)
        record_usage("openai", "gpt-4o", "step2", result)

        records = read_usage_log()
        assert len(records) == 2
        assert records[0]["vendor"] == "deepseek"
        assert records[1]["vendor"] == "openai"

    def test_get_usage_summary(self, tmp_path: Path, monkeypatch):
        """get_usage_summary 正确汇总。"""
        from app.services.llm import usage as usage_mod

        log_path = tmp_path / "usage_log.jsonl"
        monkeypatch.setattr(usage_mod, "_USAGE_LOG", log_path)

        result = LLMResult(
            text="test", usage=LLMUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
        )
        record_usage("deepseek", "m", "persona", result)
        record_usage("deepseek", "m", "simulation", result)

        summary = get_usage_summary()
        assert summary["total"]["calls"] == 2
        assert summary["total"]["total_tokens"] == 300
        assert "deepseek" in summary["by_vendor"]
        assert summary["by_vendor"]["deepseek"]["calls"] == 2
        assert "persona" in summary["by_step"]
        assert "simulation" in summary["by_step"]

    def test_get_usage_summary_empty(self, tmp_path: Path, monkeypatch):
        """无记录时返回空汇总。"""
        from app.services.llm import usage as usage_mod

        log_path = tmp_path / "usage_log.jsonl"
        monkeypatch.setattr(usage_mod, "_USAGE_LOG", log_path)

        summary = get_usage_summary()
        assert summary["total"]["calls"] == 0
        assert summary["by_vendor"] == {}

    def test_estimate_tokens_non_empty(self):
        """estimate_tokens 对非空文本返回正整数。"""
        tokens = estimate_tokens("你好世界 hello world")
        assert tokens > 0

    def test_estimate_tokens_cjk(self):
        """estimate_tokens 对中文文本估算合理。"""
        tokens = estimate_tokens("你好世界")
        assert tokens >= 4  # 4 个中文字 ≈ 6 token


# ========== T1.5 提示词模板管理 ==========

class TestPromptManager:
    """T1.5: 提示词模板目录与版本管理。"""

    def test_list_templates(self):
        """list_templates 返回已有模板。"""
        templates = list_templates()
        names = [t.name for t in templates]
        assert "persona" in names
        assert "simulation" in names
        assert "suggestion" in names

    def test_get_latest_version(self):
        """get_latest_version 返回 persona 的最新版本号。"""
        v = get_latest_version("persona")
        assert v >= 1

    def test_load_prompt_persona(self):
        """load_prompt 正确加载并渲染 persona 模板。"""
        text = load_prompt(
            "persona",
            persona_count=5,
            selected_attributes="年龄,收入",
            input_summary="测试产品",
        )
        assert "5" in text
        assert "年龄" in text
        assert "测试产品" in text

    def test_load_prompt_simulation(self):
        """load_prompt 正确加载并渲染 simulation 模板。"""
        text = load_prompt(
            "simulation",
            experiment="A/B 测试",
            metrics="转化率",
            persona_json='[{"user_id": "U-001"}]',
        )
        assert "A/B 测试" in text
        assert "转化率" in text

    def test_load_prompt_suggestion(self):
        """load_prompt 正确加载并渲染 suggestion 模板。"""
        text = load_prompt("suggestion", analysis_summary="转化率 42%")
        assert "转化率 42%" in text

    def test_load_prompt_missing_var(self):
        """缺少模板变量时保留原样（不抛异常）。"""
        text = load_prompt("persona", persona_count=5)  # 缺少 selected_attributes, input_summary
        assert "5" in text  # persona_count 被替换
        assert "{selected_attributes}" in text  # 未提供的变量保留原样

    def test_load_prompt_not_found(self):
        """不存在的模板抛出 FileNotFoundError。"""
        with pytest.raises(FileNotFoundError, match="提示词模板不存在"):
            load_prompt("nonexistent", var="x")

    def test_load_prompt_explicit_version(self):
        """指定版本号加载旧版本。"""
        text = load_prompt("persona", version=1, persona_count=1, selected_attributes="", input_summary="")
        assert "{persona_count}" not in text  # 变量已被替换
        assert "1" in text  # persona_count=1 被渲染


# ========== T1.6 错误处理（通过 Fake Provider 验证异常体系） ==========

class TestErrorHandling:
    """T1.6: 错误处理异常体系。"""

    def test_llm_error_hierarchy(self):
        """异常类继承关系正确。"""
        assert issubclass(LLMTimeoutError, LLMError)
        assert issubclass(LLMRateLimitError, LLMError)
        assert issubclass(LLMAuthError, LLMError)
        assert issubclass(LLMServerError, LLMError)

    def test_rate_limit_has_retry_after(self):
        """LLMRateLimitError 携带 retry_after。"""
        e = LLMRateLimitError("限流", retry_after=5.0)
        assert e.retry_after == 5.0

    def test_fake_provider_fail_raises_llm_error(self):
        """FakeProvider fail_on=True 时抛出 LLMError。"""
        provider = FakeProvider(fail_on=True)
        with pytest.raises(LLMError):
            provider.complete(system="s", user="u")

    def test_openai_provider_max_retries(self):
        """OpenAIProvider 默认重试次数为 2。"""
        from app.services.llm.openai_provider import OpenAIProvider
        p = OpenAIProvider(api_key="k", model="m")
        assert p.max_retries == 2


def test_env_example_uses_supported_deepseek_model():
    """BUG-13 回归：示例配置不得使用 DeepSeek 不支持的模型名。"""
    text = (Path(__file__).resolve().parents[1] / ".env.example").read_text(
        encoding="utf-8"
    )
    assert "DEEPSEEK_MODEL=deepseek-flash" in text
    assert "deepseek-v4.1-flash" not in text


def test_connection_error_is_retried(monkeypatch):
    """连接错误属于可重试错误，耗尽前应自动重试。"""
    from app.services.llm.openai_provider import OpenAIProvider
    from app.services.llm.provider import LLMConnectionError, LLMResult

    provider = OpenAIProvider(api_key="k", model="m", max_retries=2)
    calls = {"n": 0}

    def fake_do_complete(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise LLMConnectionError("connection reset")
        return LLMResult(text="OK")

    monkeypatch.setattr(provider, "_do_complete", fake_do_complete)
    monkeypatch.setattr("app.services.llm.openai_provider.time.sleep", lambda *_: None)

    result = provider.complete(system="s", user="u")
    assert result.text == "OK"
    assert calls["n"] == 3


def test_batch_detailed_preserves_task_indices():
    """部分任务失败时，成功结果仍保留原始任务下标。"""
    from app.services.llm.provider import LLMError

    provider = FakeProvider()
    original = provider.complete
    state = {"n": 0}

    def flaky(*, system, user, **kwargs):
        state["n"] += 1
        if state["n"] == 2:
            raise LLMError("boom")
        return original(system=system, user=user, **kwargs)

    provider.complete = flaky  # type: ignore[assignment]
    tasks = [{"system": "s", "user": f"u-{i}"} for i in range(3)]
    result = batch_complete_detailed(provider, tasks, max_workers=1)

    assert result.success_count == 2
    assert result.error_count == 1
    assert [r is not None for r in result.results_by_index] == [True, False, True]
