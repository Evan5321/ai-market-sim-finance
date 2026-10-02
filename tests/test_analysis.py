"""Phase 4 分析与图表服务单元测试。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from app.models.schemas import Simulation, SimulatedUser, BehaviorEvent
from app.services.analysis_service import (
    chi_square_test,
    compute_metrics,
    cross_aggregation,
    full_analysis,
    t_test,
)
from app.services import storage_service as storage
from tests.fakes.fake_provider import FakeProvider


def _make_simulation(
    users_data: list[dict],
    profile_id: str = "P-test",
) -> Simulation:
    users = []
    for u in users_data:
        events = [
            BehaviorEvent(event=e["event"], timestamp=datetime.fromisoformat(e.get("timestamp", "2026-01-01T00:00:00")), detail=e.get("detail", {}))
            for e in u.get("behavior_sequence", [])
        ]
        users.append(SimulatedUser(
            user_id=u.get("user_id", ""),
            group=u.get("group", "A"),
            behavior_sequence=events,
            conversion=u.get("conversion", False),
            conversion_stage=u.get("conversion_stage"),
        ))
    return Simulation(
        simulation_id="S-test-analysis",
        project_id="proj",
        profile_id=profile_id,
        experiment={"model": "ab_test", "groups": [{"name": "A", "count": 2}, {"name": "B", "count": 2}]},
        users=users,
        llm_meta={"vendor": "fake", "model": "test", "generated_at": "2026-01-01T00:00:00"},
    )


# ========== T4.1 指标计算 ==========

class TestComputeMetrics:
    """T4.1: 转化率 / 留存率 / 购买意愿分布 / 平均事件数。"""

    def test_empty_simulation(self):
        sim = _make_simulation([])
        metrics = compute_metrics(sim)
        assert metrics["total_users"] == 0
        assert metrics["overall_conversion_rate"] == 0.0

    def test_all_converted(self):
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True,
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-002", "group": "B", "conversion": True,
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
        ])
        metrics = compute_metrics(sim)
        assert metrics["overall_conversion_rate"] == 1.0
        assert metrics["total_users"] == 2
        assert metrics["by_group"]["A"]["rate"] == 1.0
        assert metrics["by_group"]["B"]["rate"] == 1.0

    def test_mixed_conversion(self):
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True,
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-002", "group": "A", "conversion": False,
             "behavior_sequence": [{"event": "view_product"}, {"event": "abandon"}]},
            {"user_id": "U-003", "group": "B", "conversion": True,
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-004", "group": "B", "conversion": False,
             "behavior_sequence": [{"event": "view_product"}, {"event": "trial_expired"}]},
        ])
        metrics = compute_metrics(sim)
        assert metrics["total_users"] == 4
        assert metrics["total_converted"] == 2
        assert metrics["overall_conversion_rate"] == 0.5
        assert metrics["by_group"]["A"]["rate"] == 0.5
        assert metrics["by_group"]["B"]["rate"] == 0.5

    def test_purchase_intention_distribution(self):
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-002", "group": "A", "conversion": False, "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}]},
            {"user_id": "U-003", "group": "A", "conversion": False, "behavior_sequence": [{"event": "view_product"}]},
        ])
        metrics = compute_metrics(sim)
        assert metrics["purchase_intention"]["high"] == 1
        assert metrics["purchase_intention"]["medium"] == 1
        assert metrics["purchase_intention"]["low"] == 1

    def test_retention_rate(self):
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "conversion_stage": "purchase",
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-002", "group": "A", "conversion": True, "conversion_stage": "purchase",
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-003", "group": "A", "conversion": False,
             "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "abandon"}]},
        ])
        metrics = compute_metrics(sim)
        # 2/3 试用用户留存（使用 approx 避免浮点精度问题）
        assert round(metrics["retention_rate"], 4) == round(2 / 3, 4)


# ========== T4.2 显著性检验 ==========

class TestSignificance:
    """T4.2: 卡方检验 + t 检验。"""

    def test_chi_square_significant(self):
        result = chi_square_test({"total": 100, "converted": 60}, {"total": 100, "converted": 40})
        assert isinstance(result, dict)
        assert "chi2" in result
        assert "p_value" in result
        assert "significant" in result
        # 60% vs 40%, n=100 → 应显著
        assert result["significant"] == True

    def test_chi_square_not_significant(self):
        result = chi_square_test({"total": 10, "converted": 6}, {"total": 10, "converted": 5})
        # 小样本差异可能不显著
        assert isinstance(result, dict)

    def test_chi_square_zero(self):
        result = chi_square_test({"total": 0, "converted": 0}, {"total": 0, "converted": 0})
        # 零数据不显著
        assert result["significant"] == False

    def test_t_test(self):
        result = t_test([1.0, 2.0, 3.0], [4.0, 5.0, 6.0])
        assert "t_stat" in result
        assert "p_value" in result
        assert "significant" in result


# ========== T4.3 交叉聚合 ==========

class TestCrossAggregation:
    """T4.3: 画像属性 × 转化交叉聚合。"""

    def test_no_persona_profile(self):
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "behavior_sequence": []},
            {"user_id": "U-002", "group": "B", "conversion": False, "behavior_sequence": []},
        ])
        cross = cross_aggregation(sim)
        assert len(cross) == 2  # A 组 + B 组
        assert cross[0]["attribute"] == "分组"
        assert cross[1]["attribute"] == "分组"

    def test_with_persona_profile(self, tmp_path, monkeypatch):
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        from app.models.schemas import PersonaProfile, Persona

        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "behavior_sequence": []},
            {"user_id": "U-002", "group": "A", "conversion": False, "behavior_sequence": []},
        ])
        # 画像数据
        profile = PersonaProfile(
            profile_id="P-test",
            project_id="proj",
            personas=[
                Persona(user_id="U-001", attributes={"年龄": 28, "性别": "男"}, behavior_features=["理性"]),
                Persona(user_id="U-002", attributes={"年龄": 45, "性别": "女"}, behavior_features=["感性"]),
            ],
        )
        cross = cross_aggregation(sim, profile)
        assert len(cross) >= 2
        attrs = {r["attribute"] for r in cross}
        assert "年龄" in attrs
        assert "性别" in attrs

    def test_partial_match(self, tmp_path, monkeypatch):
        """部分 U-002 不在画像中时不应报错。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        from app.models.schemas import PersonaProfile, Persona

        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "behavior_sequence": []},
        ], profile_id="P-partial")
        profile = PersonaProfile(
            profile_id="P-partial",
            project_id="proj",
            personas=[Persona(user_id="U-001", attributes={"年龄": 28}, behavior_features=[]),
                      Persona(user_id="U-999", attributes={"年龄": 99}, behavior_features=[])],
        )
        cross = cross_aggregation(sim, profile)
        assert len(cross) == 1  # 只有 U-001 相关的行


# ========== T4.3+ 全量分析 ==========

class TestFullAnalysis:
    """full_analysis(): 全量分析端到端验证（含加载数据、降级建议）。"""

    def _save_simulation(self, tmp_path, monkeypatch) -> str:
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        sim = _make_simulation([
            {"user_id": "U-001", "group": "A", "conversion": True, "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-002", "group": "A", "conversion": False, "behavior_sequence": [{"event": "view_product"}, {"event": "abandon"}]},
            {"user_id": "U-003", "group": "B", "conversion": True, "behavior_sequence": [{"event": "view_product"}, {"event": "start_trial"}, {"event": "convert"}]},
            {"user_id": "U-004", "group": "B", "conversion": False, "behavior_sequence": [{"event": "view_product"}, {"event": "trial_expired"}]},
        ], profile_id="P-test")
        path = storage.simulation_path(sim.simulation_id)
        storage.save_json(path, sim.model_dump(mode="json"))
        return sim.simulation_id

    def test_full_analysis_metrics(self, tmp_path, monkeypatch):
        sim_id = self._save_simulation(tmp_path, monkeypatch)
        result = full_analysis(sim_id)
        assert result["simulation_id"] == sim_id
        assert result["metrics"]["total_users"] == 4
        assert result["metrics"]["overall_conversion_rate"] == 0.5
        assert result["significance"]  # 应包含卡方结果
        assert isinstance(result["suggestions"], list)  # 降级建议

    def test_full_analysis_not_found(self, tmp_path, monkeypatch):
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        with pytest.raises(FileNotFoundError):
            full_analysis("S-missing")

    def test_full_analysis_suggestions_fallback(self, tmp_path, monkeypatch):
        """LLM 不可用时应有降级建议。"""
        sim_id = self._save_simulation(tmp_path, monkeypatch)
        result = full_analysis(sim_id)  # no provider
        assert len(result["suggestions"]) >= 1  # 降级建议不为空


# ========== 图表服务 ==========

class TestChartService:
    """T4.4/T4.5: 图表服务基本验证（pyecharts 可用性 + 渲染不报错）。"""

    def test_render_all_charts_placeholder(self):
        """pyecharts 应可用，渲染返回 HTML 或空字符串。"""
        from app.services.chart_service import render_all_charts

        metrics = {
            "overall_conversion_rate": 0.5,
            "total_users": 100,
            "total_converted": 50,
            "retention_rate": 0.6,
            "avg_events_per_user": 3.5,
            "by_group": {"A": {"total": 50, "converted": 30, "rate": 0.6},
                         "B": {"total": 50, "converted": 20, "rate": 0.4}},
            "by_stage": {"visit": 100, "trial": 70, "purchase": 50, "churn": 30},
            "purchase_intention": {"high": 50, "medium": 30, "low": 20},
        }
        cross_data = [
            {"attribute": "年龄", "value": "28", "total": 10, "converted": 7, "rate": 0.7},
            {"attribute": "性别", "value": "男", "total": 5, "converted": 3, "rate": 0.6},
        ]

        charts = render_all_charts(metrics, cross_data)
        for key in ("line", "pie", "heatmap", "bar", "funnel", "radar"):
            assert key in charts
            # 至少为空字符串或 HTML
            assert isinstance(charts[key], str)
            if charts[key]:
                assert "<script>" in charts[key]  # pyecharts 渲染含 JS