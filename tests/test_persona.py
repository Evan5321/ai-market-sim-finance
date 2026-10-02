"""Phase 2 用户画像生成服务单元测试。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.models.project import Project
from app.models.schemas import Persona, PersonaProfile
from app.services.persona_service import (
    PersonaService,
    _parse_personas,
    _strip_markdown,
    _build_input_summary,
)
from app.services import storage_service as storage
from tests.fakes.fake_provider import FakeProvider, PERSONA_JSON


# ========== T2.1 JSON 解析校验 ==========

class TestParsePersonas:
    """T2.1: LLM 输出 JSON 解析与校验。"""

    def test_parse_valid_json(self):
        """正常 JSON 数组正确解析。"""
        text = '[{"user_id": "U-001", "attributes": {"年龄": 25}, "behavior_features": ["理性"]}]'
        personas = _parse_personas(text, 1)
        assert len(personas) == 1
        assert personas[0].user_id == "U-001"
        assert personas[0].attributes["年龄"] == 25

    def test_parse_markdown_wrapped(self):
        """markdown 代码块包裹的 JSON 可解析。"""
        text = '```json\n[{"user_id": "U-001", "attributes": {}, "behavior_features": []}]\n```'
        personas = _parse_personas(text, 1)
        assert len(personas) == 1

    def test_parse_with_extra_text(self):
        """输出含额外文字时可提取 JSON 数组。"""
        text = '好的，以下是结果：\n[{"user_id": "U-001", "attributes": {}, "behavior_features": []}]\n以上。'
        personas = _parse_personas(text, 1)
        assert len(personas) == 1

    def test_parse_invalid_json(self):
        """完全无效的 JSON 返回空列表。"""
        personas = _parse_personas("这不是 JSON", 1)
        assert personas == []

    def test_parse_partial_invalid(self):
        """部分条目不合法时跳过，保留合法条目。"""
        text = '''[
            {"user_id": "U-001", "attributes": {}, "behavior_features": []},
            {"user_id": "U-002", "attributes": "应该是dict不是字符串"},
            {"user_id": "U-003", "attributes": {}, "behavior_features": ["理性"]}
        ]'''
        personas = _parse_personas(text, 3)
        assert len(personas) == 2  # 跳过第 2 条

    def test_strip_markdown(self):
        """_strip_markdown 去除代码块标记。"""
        assert _strip_markdown("```json\n[1,2]\n```") == "[1,2]"
        assert _strip_markdown("```\n[1,2]\n```") == "[1,2]"
        assert _strip_markdown("[1,2]") == "[1,2]"


class TestBuildInputSummary:
    """T2.5: 用户属性调查 → 提示词注入。"""

    def test_build_product_summary(self):
        """构建虚拟产品路径的输入摘要。"""
        project = Project(
            project_id="test",
            entry_type="build_product",
            input={
                "product_name": "AI记账",
                "product_performance": "智能识别",
                "product_usage": "个人记账",
                "product_features": "自动分类",
            },
        )
        summary = _build_input_summary(project)
        assert "AI记账" in summary
        assert "智能识别" in summary
        assert "个人记账" in summary
        assert "自动分类" in summary

    def test_build_business_question_summary(self):
        """构建商业问题路径的输入摘要。"""
        project = Project(
            project_id="test",
            entry_type="business_question",
            input={
                "business_question": "延长试用期的影响",
                "hypothesis": "可提升留存率",
            },
        )
        summary = _build_input_summary(project)
        assert "延长试用期" in summary
        assert "可提升留存率" in summary

    def test_build_empty_input(self):
        """空输入时返回默认提示。"""
        project = Project(
            project_id="test",
            entry_type="build_product",
            input={},
        )
        summary = _build_input_summary(project)
        assert "未提供" in summary


# ========== T2.2/T2.3 画像生成与落盘 ==========

class TestPersonaGenerate:
    """T2.2/T2.3: 画像生成服务 + 落盘。"""

    def test_generate_with_fake_provider(self, tmp_path: Path, monkeypatch):
        """使用 FakeProvider 生成画像并落盘。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

        provider = FakeProvider()
        svc = PersonaService(provider=provider, max_workers=2, batch_size=5)

        project = Project(
            project_id="test-proj",
            entry_type="build_product",
            input={"product_name": "AI记账助手", "product_usage": "个人记账"},
        )

        profile = svc.generate(
            project=project,
            persona_count=5,
            selected_attributes=["年龄", "收入"],
        )

        assert len(profile.personas) >= 1
        assert profile.project_id == "test-proj"
        assert profile.llm_meta["vendor"] == "fake"
        assert profile.llm_meta["total_tokens"] > 0

        # 验证文件落盘
        path = storage.persona_path(profile.profile_id)
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["profile_id"] == profile.profile_id

    def test_generate_progress_callback(self, tmp_path: Path, monkeypatch):
        """进度回调被正确调用。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

        provider = FakeProvider()
        svc = PersonaService(provider=provider, max_workers=2, batch_size=2)

        project = Project(project_id="test", entry_type="build_product", input={})

        progress_log: list[tuple[int, int]] = []
        svc.generate(
            project=project,
            persona_count=4,  # 2 batches
            progress_cb=lambda d, t: progress_log.append((d, t)),
        )

        assert len(progress_log) == 2
        assert progress_log[-1] == (2, 2)


# ========== T2.4 复用与列表 ==========

class TestPersonaReuse:
    """T2.4: 画像复用与列表。"""

    def test_reuse_existing(self, tmp_path: Path, monkeypatch):
        """复用已保存画像（不调用 LLM）。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

        # 先保存一个画像
        profile_data = {
            "profile_id": "P-test-001",
            "project_id": "proj-001",
            "personas": [
                {"user_id": "U-001", "attributes": {"年龄": 25}, "behavior_features": ["理性"]}
            ],
            "llm_meta": {"vendor": "deepseek"},
        }
        path = storage.persona_path("P-test-001")
        storage.save_json(path, profile_data)

        # 复用
        provider = FakeProvider()
        svc = PersonaService(provider=provider)
        profile = svc.reuse("P-test-001")

        assert profile.profile_id == "P-test-001"
        assert len(profile.personas) == 1
        assert provider.call_count == 0  # 未调用 LLM

    def test_reuse_not_found(self, tmp_path: Path, monkeypatch):
        """复用不存在的画像抛出 FileNotFoundError。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")

        provider = FakeProvider()
        svc = PersonaService(provider=provider)
        with pytest.raises(FileNotFoundError):
            svc.reuse("P-nonexistent")

    def test_list_all(self, tmp_path: Path, monkeypatch):
        """list_all 返回画像库列表。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        profiles_dir = tmp_path / "profiles"
        monkeypatch.setattr(storage, "PROFILES_DIR", profiles_dir)

        # 保存两个画像
        for pid in ("P-001", "P-002"):
            data = {
                "profile_id": pid,
                "project_id": "proj",
                "personas": [{"user_id": "U-001", "attributes": {}, "behavior_features": []}],
                "llm_meta": {"vendor": "deepseek", "generated_at": "2026-01-01T00:00:00"},
            }
            storage.save_json(storage.persona_path(pid), data)

        provider = FakeProvider()
        svc = PersonaService(provider=provider)
        result = svc.list_all()

        assert len(result) == 2
        ids = [r["profile_id"] for r in result]
        assert "P-001" in ids
        assert "P-002" in ids
