"""Phase 7 集成测试：两条路径端到端（Mock LLM）。

路径 1：构建虚拟产品 → 画像 → 模拟 → 分析 → 导出
路径 2：商业问题 → 画像 → 模拟 → 分析 → 导出
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from app.models.schemas import Persona, PersonaProfile
from app.services import storage_service as storage
from app.services.simulation_service import SimulationService
from app.services.analysis_service import full_analysis
from app.services.chart_service import render_all_charts
from tests.fakes.fake_provider import FakeProvider


def _save_test_profile(tmp_path: Path, monkeypatch) -> str:
    """保存一个测试画像并返回 profile_id。"""
    monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
    monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")
    monkeypatch.setattr(storage, "OUTPUTS_DIR", tmp_path / "outputs")

    personas = [
        Persona(
            user_id=f"U-{i:03d}",
            attributes={"年龄": 25 + i, "使用目的": "投资记账", "技术熟练度": "中等"},
            behavior_features=["理性分析", "关注数据"],
        )
        for i in range(1, 6)
    ]
    profile_id = "P-inttest-001"
    profile = PersonaProfile(
        profile_id=profile_id,
        project_id="test-project",
        personas=personas,
        llm_meta={"vendor": "fake", "model": "test-model"},
    )
    storage.save_json(storage.persona_path(profile_id), profile.model_dump())
    return profile_id


class TestPath1_BuildProduct:
    """路径 1：构建虚拟产品端到端。"""

    def test_full_flow_with_mock_llm(self, tmp_path: Path, monkeypatch):
        # 1. 准备画像
        profile_id = _save_test_profile(tmp_path, monkeypatch)
        provider = FakeProvider()

        # 2. 模拟交互
        svc = SimulationService(provider=provider, max_workers=2)
        experiment = {
            "model": "ab_test",
            "hypothesis": "延长试用期可提升转化",
            "groups": [
                {"name": "A", "label": "对照组", "description": "7 天试用", "count": 2},
                {"name": "B", "label": "实验组", "description": "14 天试用", "count": 2},
            ],
        }
        simulation = svc.run(
            project_id="test-product",
            profile_id=profile_id,
            experiment=experiment,
            metrics=["转化率", "留存率", "核心功能使用率"],
            rounds=1,
        )

        # 3. 验证模拟数据
        assert len(simulation.users) >= 1
        assert simulation.profile_id == profile_id
        assert simulation.llm_meta["vendor"] == "fake"

        # 4. 分析
        analysis = full_analysis(simulation.simulation_id)
        assert analysis["simulation_id"] == simulation.simulation_id
        assert analysis["metrics"]["total_users"] >= 1
        assert len(analysis["suggestions"]) >= 1

        # 5. 图表
        charts = render_all_charts(analysis["metrics"], analysis["cross"])
        assert len(charts) == 6


class TestPath2_BusinessQuestion:
    """路径 2：商业问题端到端。"""

    def test_full_flow_business_question(self, tmp_path: Path, monkeypatch):
        profile_id = _save_test_profile(tmp_path, monkeypatch)
        provider = FakeProvider()

        svc = SimulationService(provider=provider, max_workers=2)
        experiment = {
            "model": "ab_test",
            "hypothesis": "增加功能引导可降低流失率",
            "groups": [
                {"name": "A", "label": "无引导", "count": 3},
                {"name": "B", "label": "有引导", "count": 3},
            ],
        }
        simulation = svc.run(
            project_id="business-q",
            profile_id=profile_id,
            experiment=experiment,
            metrics=["转化率", "产品-市场匹配 (PMF)"],
            rounds=1,
        )

        assert len(simulation.users) >= 1
        analysis = full_analysis(simulation.simulation_id)
        assert "metrics" in analysis
        assert "suggestions" in analysis


class TestWebFlowIntegration:
    """Web 流程端到端（Flask test client）。"""

    def test_all_pages_accessible(self):
        from app import create_app

        app = create_app()
        app.config["TESTING"] = True
        client = app.test_client()

        for path in ["/", "/step2", "/step3", "/step4", "/step5", "/settings", "/usage"]:
            r = client.get(path)
            assert r.status_code == 200, f"{path} returned {r.status_code}"

    def test_api_endpoints_accessible(self):
        from app import create_app

        app = create_app()
        app.config["TESTING"] = True
        client = app.test_client()

        # 健康检查
        assert client.get("/api/health").status_code == 200

        # 画像列表
        r = client.get("/api/persona/list")
        assert r.status_code == 200

        # 用量统计
        r = client.get("/api/usage")
        assert r.status_code == 200

        # LLM 设置
        r = client.get("/api/settings/llm")
        assert r.status_code == 200
        data = r.get_json()
        assert "current_vendor" in data
        assert "vendors" in data

    def test_export_endpoints(self):
        from app import create_app

        app = create_app()
        app.config["TESTING"] = True
        client = app.test_client()

        # 获取已有模拟数据
        from app.services.simulation_service import SimulationService
        sims = SimulationService().list_all()
        if not sims:
            return  # 无数据跳过

        sim_id = sims[0]["simulation_id"]

        # JSON 导出
        r = client.get(f"/api/export/json?simulation_id={sim_id}")
        assert r.status_code == 200
        assert "application/json" in r.content_type

        # CSV 导出
        r = client.get(f"/api/export/csv?simulation_id={sim_id}")
        assert r.status_code == 200
        assert "text/csv" in r.content_type

        # 不存在
        assert client.get("/api/export/json?simulation_id=S-nonexistent").status_code == 404
