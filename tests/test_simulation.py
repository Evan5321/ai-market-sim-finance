"""Phase 3 模拟交互服务单元测试。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models.schemas import ExperimentGroup, Simulation
from app.services.simulation_service import (
    SimulationService,
    _normalize_groups,
    _parse_users,
    _strip_markdown,
)
from app.services import storage_service as storage
from tests.fakes.fake_provider import FakeProvider


def _save_profile(tmp_path: Path, monkeypatch, user_count: int = 3) -> str:
    """保存一个测试画像并返回 profile_id。"""
    monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
    monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

    personas = [
        {"user_id": f"U-{i:03d}", "attributes": {"年龄": 25 + i}, "behavior_features": ["理性"]}
        for i in range(1, user_count + 1)
    ]
    profile_id = "P-test-001"
    storage.save_json(
        storage.persona_path(profile_id),
        {"profile_id": profile_id, "project_id": "proj-001", "personas": personas,
         "llm_meta": {"vendor": "fake"}},
    )
    return profile_id


# ========== T3.1 行为序列解析校验 ==========

class TestParseUsers:
    """T3.1: LLM 输出 JSON 解析与校验。"""

    def test_parse_valid_json(self):
        text = ('[{"user_id": "U-001", "group": "A", "behavior_sequence": '
                '[{"event": "view", "timestamp": "2026-08-04T10:00:00+08:00", "detail": {}}], '
                '"conversion": true, "conversion_stage": "purchase"}]')
        users = _parse_users(text, 1, "A", 1)
        assert len(users) == 1
        assert users[0].user_id == "U-001"
        assert users[0].group == "A"
        assert users[0].conversion is True
        assert len(users[0].behavior_sequence) == 1

    def test_parse_markdown_wrapped(self):
        text = '```json\n[{"user_id": "U-001", "group": "A", "behavior_sequence": [], "conversion": false}]\n```'
        users = _parse_users(text, 1, "A", 1)
        assert len(users) == 1

    def test_parse_with_extra_text(self):
        text = '结果如下：\n[{"user_id": "U-001", "group": "A", "behavior_sequence": [], "conversion": false}]\n完毕'
        users = _parse_users(text, 1, "A", 1)
        assert len(users) == 1

    def test_parse_invalid_json(self):
        users = _parse_users("这不是 JSON", 1, "A", 1)
        assert users == []

    def test_parse_partial_invalid(self):
        text = '''[
            {"user_id": "U-001", "group": "A", "behavior_sequence": [], "conversion": false},
            {"user_id": "U-002", "group": "A", "behavior_sequence": "不是列表", "conversion": false},
            {"user_id": "U-003", "group": "A", "behavior_sequence": [], "conversion": true}
        ]'''
        users = _parse_users(text, 3, "A", 1)
        assert len(users) == 2  # 跳过第 2 条

    def test_parse_backfill_group_and_uid(self):
        """缺失 group / user_id 时回填。"""
        text = ('[{"behavior_sequence": [], "conversion": true}, '
                '{"user_id": "X", "group": "B", "behavior_sequence": [], "conversion": false}]')
        users = _parse_users(text, 2, "A", 7)
        assert users[0].group == "A"
        assert users[0].user_id == "U-007"  # 回填编号

    def test_strip_markdown(self):
        assert _strip_markdown("```json\n[1]\n```") == "[1]"
        assert _strip_markdown("[1]") == "[1]"


# ========== T3.4 分组配置模型 ==========

class TestNormalizeGroups:
    """T3.4: A/B 测试分组配置规范化。"""

    def test_default_two_groups(self):
        groups = _normalize_groups({}, personas=[])
        assert [g.name for g in groups] == ["A", "B"]
        assert all(g.count > 0 for g in groups)

    def test_custom_groups_with_count(self):
        experiment = {"groups": [
            {"name": "A", "label": "对照组", "description": "7 天试用", "count": 20},
            {"name": "B", "label": "实验组", "description": "14 天试用", "count": 20},
        ]}
        groups = _normalize_groups(experiment, personas=[])
        assert groups[0].label == "对照组"
        assert groups[0].count == 20
        assert groups[1].description == "14 天试用"

    def test_count_derived_from_personas(self):
        """未指定用户数时按画像数量均分。"""
        personas = [None] * 10  # 10 个画像
        groups = _normalize_groups({}, personas)
        assert groups[0].count == 5
        assert groups[1].count == 5

    def test_experiment_group_instance_passthrough(self):
        g = ExperimentGroup(name="A", label="对照组", count=8)
        groups = _normalize_groups({"groups": [g]}, personas=[])
        assert groups[0].count == 8


# ========== T3.2 模拟生成与落盘 ==========

class TestSimulationRun:
    """T3.2: 模拟服务按组并发生成 + 进度回调 + 落盘。"""

    def test_run_with_fake_provider(self, tmp_path: Path, monkeypatch):
        profile_id = _save_profile(tmp_path, monkeypatch)
        provider = FakeProvider()  # 每次调用返回 1 个用户
        svc = SimulationService(provider=provider, max_workers=2)

        simulation = svc.run(
            project_id="test-proj",
            profile_id=profile_id,
            experiment={"model": "ab_test", "groups": [
                {"name": "A", "label": "对照组", "count": 2},
                {"name": "B", "label": "实验组", "count": 2},
            ]},
            metrics=["转化率"],
            rounds=1,
        )

        assert isinstance(simulation, Simulation)
        assert len(simulation.users) >= 1
        assert simulation.llm_meta["vendor"] == "fake"
        assert simulation.llm_meta["total_tokens"] > 0
        # 落盘
        path = storage.simulation_path(simulation.simulation_id)
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["simulation_id"] == simulation.simulation_id

    def test_run_requires_profile(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        svc = SimulationService(provider=FakeProvider())
        with pytest.raises(FileNotFoundError):
            svc.run(project_id="p", profile_id="P-missing", experiment={})

    def test_run_progress_callback(self, tmp_path: Path, monkeypatch):
        profile_id = _save_profile(tmp_path, monkeypatch)
        provider = FakeProvider()
        svc = SimulationService(provider=provider, max_workers=2)

        progress_log: list[tuple[int, int]] = []
        svc.run(
            project_id="p", profile_id=profile_id,
            experiment={},  # 默认 A/B 两组 → 2 tasks
            rounds=1,
            progress_cb=lambda d, t: progress_log.append((d, t)),
        )

        assert len(progress_log) == 2
        assert progress_log[-1] == (2, 2)

    def test_run_all_fail(self, tmp_path: Path, monkeypatch):
        """所有任务失败时抛出 LLMError。"""
        profile_id = _save_profile(tmp_path, monkeypatch)
        from app.services.llm.provider import LLMError

        svc = SimulationService(provider=FakeProvider(fail_on=True))
        with pytest.raises(LLMError):
            svc.run(project_id="p", profile_id=profile_id, experiment={})


# ========== T3.3 复用与列表 ==========

class TestSimulationReuse:
    """T3.3: 模拟数据复用与列表。"""

    def _save_simulation(self, tmp_path: Path, monkeypatch) -> str:
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")
        simulation_id = "S-test-001"
        data = {
            "simulation_id": simulation_id,
            "project_id": "proj",
            "profile_id": "P-001",
            "experiment": {"model": "ab_test", "groups": [{"name": "A", "count": 1}]},
            "users": [{
                "user_id": "U-001", "group": "A",
                "behavior_sequence": [{"event": "view", "timestamp": "2026-08-04T10:00:00+08:00", "detail": {}}],
                "conversion": True, "conversion_stage": "purchase",
            }],
            "llm_meta": {"vendor": "deepseek", "generated_at": "2026-01-01T00:00:00"},
        }
        storage.save_json(storage.simulation_path(simulation_id), data)
        return simulation_id

    def test_reuse_existing(self, tmp_path: Path, monkeypatch):
        simulation_id = self._save_simulation(tmp_path, monkeypatch)
        provider = FakeProvider()
        svc = SimulationService(provider=provider)
        simulation = svc.reuse(simulation_id)

        assert simulation.simulation_id == simulation_id
        assert len(simulation.users) == 1
        assert provider.call_count == 0  # 未调用 LLM

    def test_reuse_not_found(self, tmp_path: Path, monkeypatch):
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        svc = SimulationService(provider=FakeProvider())
        with pytest.raises(FileNotFoundError):
            svc.reuse("S-nonexistent")

    def test_list_all(self, tmp_path: Path, monkeypatch):
        self._save_simulation(tmp_path, monkeypatch)
        svc = SimulationService(provider=FakeProvider())
        result = svc.list_all()
        assert len(result) == 1
        assert result[0]["simulation_id"] == "S-test-001"
        assert result[0]["user_count"] == 1
