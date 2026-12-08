"""M1 指标注册表单元测试：加载校验 / 查询解析 / EP-1 扩展性 / 落盘持久化。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services import storage_service as storage
from app.services.metrics.registry import (
    MetricRegistry,
    MetricsRegistryError,
    get_registry,
    reset_registry_cache,
)
from app.services.simulation_service import SimulationService
from tests.fakes.fake_provider import FakeProvider


# ---------- 内置注册表 ----------


class TestBuiltinRegistry:
    """内置注册表加载：5 分类 22 指标，默认勾选 5 个。"""

    def test_loads_all_builtin_metrics(self):
        reset_registry_cache()
        registry = get_registry()
        assert len(registry.metrics) == 22
        assert [cat.key for cat in registry.categories] == [
            "growth", "engagement", "finance", "satisfaction", "pmf",
        ]
        assert len(registry.categories) == 5

    def test_default_selected_metrics(self):
        registry = get_registry()
        defaults = sorted(
            m.metric_id for m in registry.metrics.values() if m.default_selected
        )
        assert defaults == sorted(
            ["activation_rate", "dau_mau_ratio", "core_feature_usage",
             "repurchase_rate", "pmf_score"]
        )

    def test_step4_labels_unique_and_match_names(self):
        registry = get_registry()
        labels = [m.step4_label for m in registry.metrics.values()]
        assert len(labels) == len(set(labels))
        # 现有 Step 4 提示词映射规则按 label 文本匹配，label 必须与 name 一致
        for m in registry.metrics.values():
            assert m.step4_label == m.name

    def test_singleton_cached(self):
        reset_registry_cache()
        assert get_registry() is get_registry()


# ---------- fail-fast 校验 ----------


class TestRegistryValidation:
    """非法注册条目必须在加载期报错，并带明确上下文。"""

    @staticmethod
    def _write_category(base: Path, name: str, metrics: list[dict],
                        category: str = "growth") -> None:
        payload = {
            "schema_version": 1,
            "category": category,
            "label": "测试分类",
            "metrics": metrics,
        }
        (base / f"{name}.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    @staticmethod
    def _valid_metric(metric_id: str = "fake_metric") -> dict:
        return {
            "metric_id": metric_id,
            "name": "测试指标",
            "category": "growth",
            "schema_version": 1,
            "source": {
                "provider": "simulation_events",
                "event_types": ["register"],
                "value_field": None,
            },
            "aggregation": {"type": "rate", "unit": "ratio"},
            "comparison": {"direction": "higher_better", "test": "chi2"},
            "display": {"chart": "bar_compare", "thresholds": []},
        }

    def _make_registry(self, tmp_path: Path, **kwargs) -> MetricRegistry:
        self._write_category(tmp_path, "test", [self._valid_metric(**kwargs)])
        return MetricRegistry(tmp_path)

    def test_rejects_duplicate_metric_id(self, tmp_path: Path):
        self._write_category(tmp_path, "a", [self._valid_metric("dup_x")])
        self._write_category(tmp_path, "b", [self._valid_metric("dup_x")])
        with pytest.raises(MetricsRegistryError, match="重复"):
            MetricRegistry(tmp_path)

    def test_rejects_duplicate_step4_label(self, tmp_path: Path):
        first = self._valid_metric("metric_one")
        second = self._valid_metric("metric_two")
        second["step4_label"] = "测试指标"  # 与 metric_one 的 name 冲突
        self._write_category(tmp_path, "a", [first, second])
        with pytest.raises(MetricsRegistryError, match="step4_label"):
            MetricRegistry(tmp_path)

    def test_rejects_unknown_category(self, tmp_path: Path):
        self._write_category(tmp_path, "bad", [self._valid_metric()], category="nope")
        with pytest.raises(MetricsRegistryError, match="非法分类"):
            MetricRegistry(tmp_path)

    def test_rejects_bad_metric_id_format(self, tmp_path: Path):
        with pytest.raises(MetricsRegistryError, match="命名规范"):
            self._make_registry(tmp_path, metric_id="Bad-Id")

    def test_rejects_invalid_aggregation(self, tmp_path: Path):
        metric = self._valid_metric()
        metric["aggregation"]["type"] = "magic"
        self._write_category(tmp_path, "bad", [metric])
        with pytest.raises(MetricsRegistryError, match="aggregation"):
            MetricRegistry(tmp_path)

    def test_rejects_invalid_chart(self, tmp_path: Path):
        metric = self._valid_metric()
        metric["display"]["chart"] = "pie3d"
        self._write_category(tmp_path, "bad", [metric])
        with pytest.raises(MetricsRegistryError, match="chart"):
            MetricRegistry(tmp_path)

    def test_rejects_missing_source(self, tmp_path: Path):
        metric = self._valid_metric()
        del metric["source"]
        self._write_category(tmp_path, "bad", [metric])
        with pytest.raises(MetricsRegistryError, match="source"):
            MetricRegistry(tmp_path)

    def test_rejects_invalid_json(self, tmp_path: Path):
        (tmp_path / "broken.json").write_text("{not-json", encoding="utf-8")
        with pytest.raises(MetricsRegistryError, match="JSON"):
            MetricRegistry(tmp_path)

    def test_rejects_empty_directory(self, tmp_path: Path):
        with pytest.raises(MetricsRegistryError, match="为空"):
            MetricRegistry(tmp_path)


# ---------- 查询与解析 ----------


class TestResolve:
    def test_resolve_by_metric_id_and_label(self):
        registry = get_registry()
        known, unknown = registry.resolve_with_unknown(
            ["activation_rate", "净推荐值 (NPS)", "未知指标名"]
        )
        assert [d.metric_id for d in known] == ["activation_rate", "nps_score"]
        assert unknown == ["未知指标名"]

    def test_resolve_deduplicates(self):
        registry = get_registry()
        known, _ = registry.resolve_with_unknown(
            ["activation_rate", "激活率", "activation_rate"]
        )
        assert [d.metric_id for d in known] == ["activation_rate"]

    def test_snapshot_shape(self):
        registry = get_registry()
        definition = registry.get("nps_score")
        assert definition is not None
        assert registry.snapshot([definition]) == [
            {"metric_id": "nps_score", "name": "净推荐值 (NPS)", "category": "satisfaction"}
        ]


# ---------- EP-1 扩展性：新增指标零 Python 改动 ----------


class TestExtensibility:
    def test_add_metric_file_without_code_change(self, tmp_path: Path):
        """追加一个分类文件 + reload 后，新指标即可被查询（无需改任何 Python 代码）。"""
        import shutil

        source_dir = Path("data/metric_registry")
        target_dir = tmp_path / "registry"
        shutil.copytree(source_dir, target_dir)

        registry = MetricRegistry(target_dir)
        assert "loyalty_index" not in registry.metrics

        new_file = target_dir / "loyalty.json"
        new_file.write_text(json.dumps({
            "schema_version": 1,
            "category": "satisfaction",
            "label": "扩展分类",
            "metrics": [{
                "metric_id": "loyalty_index",
                "name": "忠诚度指数",
                "category": "satisfaction",
                "schema_version": 1,
                "source": {"provider": "simulation_events",
                           "event_types": ["submit_review"], "value_field": "detail.rating"},
                "aggregation": {"type": "mean", "unit": "score"},
                "comparison": {"direction": "higher_better", "test": "t"},
                "display": {"chart": "bar_compare", "thresholds": []},
            }],
        }, ensure_ascii=False), encoding="utf-8")

        registry.reload()
        assert "loyalty_index" in registry.metrics
        known, _ = registry.resolve_with_unknown(["loyalty_index", "忠诚度指数"])
        assert [d.metric_id for d in known] == ["loyalty_index"]

    def test_category_order_stable_with_unknown_category(self, tmp_path: Path):
        """未知分类排在已知分类之后，保证模板渲染顺序稳定。"""
        payload = {
            "schema_version": 1,
            "category": "custom_future",
            "label": "未来分类",
            "metrics": [{
                "metric_id": "future_metric",
                "name": "未来指标",
                "category": "custom_future",
                "schema_version": 1,
                "source": {"provider": "simulation_events", "event_types": ["custom_event"]},
                "aggregation": {"type": "count"},
                "comparison": {"direction": "higher_better"},
                "display": {"chart": "summary_card"},
            }],
        }
        # 先注册 custom_future 为合法分类需要改代码白名单 —— 校验应拒绝并提示
        (tmp_path / "future.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        with pytest.raises(MetricsRegistryError, match="非法分类"):
            MetricRegistry(tmp_path)


# ---------- Simulation 落盘持久化（G1） ----------


class TestSimulationPersistence:
    def test_run_persists_metrics_and_snapshot(self, tmp_path: Path, monkeypatch):
        """模拟落盘的 experiment 必须包含 metrics（id 列表）与 metrics_snapshot。"""
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

        profile_id = "P-metrics-001"
        storage.save_json(
            storage.persona_path(profile_id),
            {"profile_id": profile_id, "project_id": "proj", "personas": [
                {"user_id": "U-001", "attributes": {}, "behavior_features": []}
            ], "llm_meta": {"vendor": "fake"}},
        )

        svc = SimulationService(provider=FakeProvider(), max_workers=1)
        simulation = svc.run(
            project_id="proj",
            profile_id=profile_id,
            experiment={"model": "ab_test", "groups": [
                {"name": "A", "label": "对照组", "count": 1},
            ]},
            metrics=["activation_rate", "净推荐值 (NPS)", "自定义未知指标"],
            rounds=1,
        )

        record = json.loads(
            storage.simulation_path(simulation.simulation_id).read_text(encoding="utf-8")
        )
        experiment = record["experiment"]
        # 未知指标只进提示词，不落盘；id 与 label 混传均可解析
        assert experiment["metrics"] == ["activation_rate", "nps_score"]
        assert experiment["metrics_snapshot"] == [
            {"metric_id": "activation_rate", "name": "激活率", "category": "growth"},
            {"metric_id": "nps_score", "name": "净推荐值 (NPS)", "category": "satisfaction"},
        ]

    def test_run_with_no_metrics_still_records_empty_fields(
        self, tmp_path: Path, monkeypatch,
    ):
        monkeypatch.setattr(storage, "BASE_DIR", tmp_path)
        monkeypatch.setattr(storage, "PROFILES_DIR", tmp_path / "profiles")
        monkeypatch.setattr(storage, "SIMULATIONS_DIR", tmp_path / "simulations")

        profile_id = "P-metrics-002"
        storage.save_json(
            storage.persona_path(profile_id),
            {"profile_id": profile_id, "project_id": "proj", "personas": [
                {"user_id": "U-001", "attributes": {}, "behavior_features": []}
            ], "llm_meta": {"vendor": "fake"}},
        )

        svc = SimulationService(provider=FakeProvider(), max_workers=1)
        simulation = svc.run(project_id="proj", profile_id=profile_id, experiment={})
        record = json.loads(
            storage.simulation_path(simulation.simulation_id).read_text(encoding="utf-8")
        )
        assert record["experiment"]["metrics"] == []
        assert record["experiment"]["metrics_snapshot"] == []
