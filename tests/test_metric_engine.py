"""M2 指标计算引擎单元测试。

覆盖：
- 全部聚合算子（count/sum/mean/median/rate 三规则/分子分母/nps/distinct_users/retention）；
- 抽取器（dig_value / extract_observations / extract_event_names）；
- DataProvider 可用性与 EP-2 注册扩展；
- 引擎主流程（显式指标 / 落盘指标 / 全量回退 / 单指标异常隔离 / by_round / 分布）；
- 检验与解读（chi2 / t / low_sample / 阈值标签 / delta）；
- MetricResult 契约与 selector_metrics（M3 数据源）。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.models.schemas import BehaviorEvent, SimulatedUser, Simulation
from app.services import storage_service as storage
from app.services.metrics.engine import AGGREGATORS, MetricEngine, _agg_nps, _agg_rate, _agg_retention
from app.services.metrics.extractors import (
    Observation,
    dig_value,
    extract_event_names,
    extract_observations,
)
from app.services.metrics.providers import (
    DataProvider,
    MetricContext,
    get_provider,
    known_providers,
    register_provider,
)
from app.services.metrics.registry import MetricDefinition, MetricRegistry, get_registry
from app.services.metrics.results import MetricResult

registry = get_registry()


# ---------- 构造工具 ----------

def ev(event: str, **detail) -> dict:
    return {"event": event, "timestamp": "2026-08-04T10:00:00+08:00", "detail": detail}


def user(uid: str, group: str, events: list[dict], conversion: bool = False) -> SimulatedUser:
    return SimulatedUser(
        user_id=uid,
        group=group,
        conversion=conversion,
        behavior_sequence=[BehaviorEvent(**e) for e in events],
    )


def make_simulation(users: list[SimulatedUser], experiment: dict | None = None) -> Simulation:
    return Simulation(
        simulation_id="S-TEST",
        project_id="T",
        experiment=experiment or {},
        users=users,
    )


def obs(uid: str, group: str, event: str, value=None) -> Observation:
    return Observation(
        user_id=uid, group=group, event=event, timestamp="t", value=value, detail={},
    )


@pytest.fixture
def sim_store(tmp_path, monkeypatch) -> Path:
    """把引擎的模拟读取重定向到临时目录（不污染仓库 data/）。"""
    sims_dir = tmp_path / "sims"
    sims_dir.mkdir()
    monkeypatch.setattr(storage, "simulation_path", lambda sid: sims_dir / f"{sid}.json")
    return sims_dir


def save_sim(sims_dir: Path, simulation: Simulation) -> None:
    (sims_dir / f"{simulation.simulation_id}.json").write_text(
        simulation.model_dump_json(), encoding="utf-8"
    )


@pytest.fixture
def engine() -> MetricEngine:
    return MetricEngine(registry=registry)


def compute_saved(engine: MetricEngine, sims_dir: Path, simulation: Simulation,
                  metric_ids: list[str] | None = None) -> list[MetricResult]:
    save_sim(sims_dir, simulation)
    return engine.compute(simulation.simulation_id, metric_ids=metric_ids)


# ---------- 聚合算子（EP-3） ----------


class TestAggregators:

    def test_aggregator_whitelist_complete(self):
        assert set(AGGREGATORS) == {
            "count", "sum", "mean", "median", "rate", "nps", "distinct_users", "retention",
        }

    def test_rate_boolean_semantics(self):
        """布尔率：true 占比（PMF 语义）。"""
        pmf = registry.get("pmf_score")
        observations = [obs("U-001", "A", "pmf_survey", True),
                        obs("U-002", "B", "pmf_survey", False),
                        obs("U-003", "A", "pmf_survey", True)]
        stats = _agg_rate(pmf, observations, users_in_scope=[])
        assert stats["value"] == round(2 / 3, 4)
        assert stats["sample_size"] == 3
        assert stats["positive_users"] == 2

    def test_rate_threshold_semantics(self):
        """阈值率：score >= threshold 占比（CSAT 语义，threshold=4）。"""
        csat = registry.get("csat")
        observations = [obs("U-001", "A", "submit_csat_survey", 5),
                        obs("U-002", "B", "submit_csat_survey", 4),
                        obs("U-003", "A", "submit_csat_survey", 2)]
        stats = _agg_rate(csat, observations, users_in_scope=[])
        assert stats["value"] == round(2 / 3, 4)
        assert stats["positive_users"] == 2

    def test_rate_event_occurrence_semantics(self):
        """事件发生率：有匹配事件的用户 ÷ 范围内用户（激活率语义）。"""
        activation = registry.get("activation_rate")
        users = [user("U-001", "A", [ev("register")]),
                 user("U-002", "B", []),
                 user("U-003", "A", [ev("register")]),
                 user("U-004", "B", [])]
        observations = extract_observations(activation, users)
        stats = _agg_rate(activation, observations, users_in_scope=users)
        assert stats["value"] == 0.5
        assert stats["sample_size"] == 4
        assert stats["positive_users"] == 2

    def test_rate_numerator_denominator_semantics(self):
        """分子/分母事件对：checkout_abandon ÷ add_to_cart（购物车放弃语义）。"""
        cart = registry.get("cart_abandon_rate")
        users = [
            user("U-001", "A", [ev("add_to_cart"), ev("checkout_abandon")]),
            user("U-002", "B", [ev("add_to_cart")]),  # 加购未放弃
            user("U-003", "A", []),                    # 无加购 → 不进分母
        ]
        observations = extract_observations(cart, users)
        stats = _agg_rate(cart, observations, users_in_scope=users)
        assert stats["value"] == 0.5          # 1 个放弃 ÷ 2 个加购
        assert stats["sample_size"] == 2
        assert stats["numerator_users"] == 1
        assert stats["denominator_users"] == 2

    def test_rate_denominator_missing_degrades(self):
        cart = registry.get("cart_abandon_rate")
        stats = _agg_rate(cart, [obs("U-001", "A", "checkout_abandon")], users_in_scope=[])
        assert stats["value"] is None
        assert any("denominator" in w for w in stats["warnings"])

    def test_nps_score(self):
        nps_def = registry.get("nps_score")
        observations = [obs("U-001", "A", "submit_nps_survey", 9),
                        obs("U-002", "B", "submit_nps_survey", 9),
                        obs("U-003", "A", "submit_nps_survey", 7),
                        obs("U-004", "B", "submit_nps_survey", 4)]
        stats = _agg_nps(nps_def, observations, users_in_scope=[])
        # 推荐者 2，贬损者 1 → (2-1)/4*100 = 25.0
        assert stats["value"] == 25.0
        assert stats["sample_size"] == 4

    def test_nps_filters_out_of_range_values(self):
        nps_def = registry.get("nps_score")
        observations = [obs("U-001", "A", "submit_nps_survey", 12),  # 非法分：被过滤
                        obs("U-002", "B", "submit_nps_survey", 10),
                        obs("U-003", "A", "submit_nps_survey", 0)]
        stats = _agg_nps(nps_def, observations, users_in_scope=[])
        # 过滤后仅 [10, 0]：推荐者 1、贬损者 1 → 0；若未过滤 12 会计入推荐者
        assert stats["value"] == 0.0
        assert stats["sample_size"] == 2

    def test_retention_operator(self):
        """retention 算子：试用且转化且未流失 ÷ 试用用户。"""
        retention_def = MetricDefinition(
            metric_id="retention_test", name="试用留存(测试)", category="pmf",
            step4_label="试用留存(测试)", description="", default_selected=False,
            schema_version=1,
            source={"provider": "simulation_events",
                    "event_types": ["start_trial", "subscription_abandoned"],
                    "value_field": None, "value_type": None},
            aggregation={"type": "retention"},
            comparison={"by": "group", "test": "none", "direction": "higher_better",
                        "min_sample": 30},
            display={"chart": "summary_card", "decimal": 2, "thresholds": []},
        )
        users = [
            user("U-001", "A", [ev("start_trial")], conversion=True),
            user("U-002", "B", [ev("start_trial"), ev("subscription_abandoned")], conversion=True),
            user("U-003", "A", [ev("start_trial")], conversion=False),
        ]
        observations = extract_observations(retention_def, users)
        stats = _agg_retention(retention_def, observations, users_in_scope=users)
        assert stats["value"] == round(1 / 3, 4)  # 试用 3 人：1 转化未流失
        assert stats["sample_size"] == 3

    def test_count_operator(self):
        pv = registry.get("page_views")
        users = [user("U-001", "A", [ev("page_view"), ev("page_view")]),
                 user("U-002", "B", [ev("page_view")])]
        observations = extract_observations(pv, users)
        stats = AGGREGATORS["count"](pv, observations, users_in_scope=users)
        assert stats["value"] == 3
        assert stats["sample_size"] == 2

    def test_distinct_users_operator(self):
        new_users_def = registry.get("new_users")
        users = [user("U-001", "A", [ev("install_app"), ev("install_app")]),
                 user("U-002", "B", [ev("download")])]
        observations = extract_observations(new_users_def, users)
        stats = AGGREGATORS["distinct_users"](new_users_def, observations, users_in_scope=users)
        assert stats["value"] == 2
        assert stats["positive_users"] == 2

    def test_sum_operator(self):
        ltv = registry.get("ltv")
        users = [user("U-001", "A", [ev("purchase", transaction_amount=99)]),
                 user("U-002", "B", [ev("purchase", transaction_amount=50),
                                     ev("transaction", transaction_amount=1.5)])]
        observations = extract_observations(ltv, users)
        stats = AGGREGATORS["sum"](ltv, observations, users_in_scope=users)
        assert stats["value"] == 150.5
        assert stats["sample_size"] == 2

    def test_mean_and_median_operators(self):
        session = registry.get("session_depth")  # mean / minutes
        users = [user("U-001", "A", [ev("start_session", duration_minutes=10)]),
                 user("U-002", "B", [ev("start_session", duration_minutes=20)]),
                 user("U-003", "A", [ev("start_session", duration_minutes=31)])]
        observations = extract_observations(session, users)
        assert AGGREGATORS["mean"](session, observations, users_in_scope=users)["value"] == 20.3333
        assert AGGREGATORS["median"](session, observations, users_in_scope=users)["value"] == 20

    def test_mean_without_values_degrades(self):
        session = registry.get("session_depth")
        users = [user("U-001", "A", [ev("start_session")])]  # 无 duration_minutes
        observations = extract_observations(session, users)
        stats = AGGREGATORS["mean"](session, observations, users_in_scope=users)
        assert stats["value"] is None
        assert stats["warnings"]


# ---------- 抽取器 ----------


class TestExtractors:

    def test_dig_value_basic_and_nested(self):
        assert dig_value({"score": 9}, "detail.score") == 9
        assert dig_value({"a": {"b": {"c": 1}}}, "detail.a.b.c") == 1
        assert dig_value({"score": 9}, "detail.missing") is None
        assert dig_value({"score": 9}, None) is None

    def test_extract_observations_filters_events_and_digs_value(self):
        nps_def = registry.get("nps_score")
        users = [user("U-001", "A", [ev("submit_nps_survey", score=9),
                                     ev("view_product")]),
                 user("U-002", "B", [ev("submit_nps_survey", score=4)])]
        observations = extract_observations(nps_def, users)
        assert len(observations) == 2
        assert [o.value for o in observations] == [9, 4]
        assert {o.group for o in observations} == {"A", "B"}

    def test_extract_event_names(self):
        users = [user("U-001", "A", [ev("register")]),
                 user("U-002", "B", [ev("register"), ev("login")])]
        assert extract_event_names(users) == {"register", "login"}


# ---------- Provider（EP-2） ----------


class TestProviders:

    def test_builtin_provider_available(self):
        provider = get_provider("simulation_events")
        assert provider is not None
        empty_context = MetricContext(simulation=make_simulation([]))
        full_context = MetricContext(simulation=make_simulation([user("U-001", "A", [])]))
        assert provider.is_available(empty_context) is False
        assert provider.is_available(full_context) is True

    def test_known_providers_contains_builtin(self):
        assert "simulation_events" in known_providers()

    def test_register_provider_extension_point(self):
        class DummyProvider(DataProvider):
            key = "dummy_test"

        register_provider(DummyProvider())
        assert get_provider("dummy_test") is not None

        with pytest.raises(ValueError):
            register_provider(DataProvider())  # 空 key 拒绝注册

    def test_missing_provider_yields_warning(self, sim_store, tmp_path):
        """指标引用未注册 Provider → 单指标降级且不抛异常（EP-2 边界）。"""
        simulation = make_simulation([user("U-001", "A", [ev("register")])])
        definition = registry.get("activation_rate")
        broken = {
            **definition.__dict__,
            "metric_id": "orphan_metric",
            "source": {**definition.source, "provider": "not_registered"},
        }
        custom_engine = MetricEngine(registry=MetricRegistry(str(_custom_dir([broken], tmp_path))))
        results = compute_saved(custom_engine, sim_store, simulation, metric_ids=["orphan_metric"])
        assert results[0].has_value is False
        assert any("未注册" in w for w in results[0].warnings)


# ---------- 引擎主流程 ----------


class TestEngineCompute:

    def test_explicit_metric_ids_with_real_values(self, engine, sim_store):
        """显式指定指标：激活率 A=100%/B=0%，NPS A=+100/B=-100（与 E2E 种子一致）。"""
        simulation = make_simulation(
            [
                user("U-001", "A", [ev("register"), ev("complete_onboarding"),
                                    ev("submit_nps_survey", score=9)], conversion=True),
                user("U-002", "B", [ev("submit_nps_survey", score=4)]),
            ],
            experiment={"groups": [{"name": "A", "count": 1}, {"name": "B", "count": 1}]},
        )
        results = compute_saved(
            engine, sim_store, simulation,
            metric_ids=["activation_rate", "nps_score"],
        )
        by_id = {r.metric_id: r for r in results}

        activation = by_id["activation_rate"]
        assert activation.has_value is True
        assert activation.overall["value"] == 0.5
        assert activation.by_group["A"]["value"] == 1.0
        assert activation.by_group["B"]["value"] == 0.0
        assert activation.agg_type == "rate"
        # 卡方检验（样本量 < 2 时跳过但返回结果）
        assert activation.significance is not None
        assert activation.significance["test"] == "chi2"
        assert activation.significance["significant"] is False
        assert activation.low_sample is True  # 1 < min_sample 30

        nps = by_id["nps_score"]
        assert nps.by_group["A"]["value"] == 100.0
        assert nps.by_group["B"]["value"] == -100.0
        assert nps.overall["value"] == 0.0  # (1 推荐 - 1 贬损) / 2 * 100
        assert nps.significance["test"] == "t"
        # 单观测组 t 检验 p 值为 NaN → 清洗为 1.0（合法 JSON）
        assert nps.significance["p_value"] == 1.0
        assert nps.significance["significant"] is False

    def test_interpretation_threshold_and_delta(self, engine, sim_store):
        simulation = make_simulation(
            [
                user("U-001", "A", [ev("register")]),
                user("U-002", "B", [ev("register")]),
            ],
        )
        results = compute_saved(engine, sim_store, simulation, metric_ids=["activation_rate"])
        result = results[0]
        # 阈值 0.4：overall 1.0 → 健康
        assert result.interpretation["threshold_label"] == "健康"
        assert result.interpretation["delta"] == 0.0
        assert result.interpretation["delta_label"] == "+0.0"

    def test_missing_events_degrades_with_warning(self, engine, sim_store):
        simulation = make_simulation([user("U-001", "A", [ev("view_product")])])
        results = compute_saved(engine, sim_store, simulation, metric_ids=["nps_score"])
        result = results[0]
        assert result.has_value is False
        assert result.overall is None
        assert any("缺少事件类型" in w and "submit_nps_survey" in w for w in result.warnings)

    def test_metric_ids_none_uses_experiment_metrics(self, engine, sim_store):
        """metric_ids=None：优先读取落盘 experiment.metrics。"""
        simulation = make_simulation(
            [user("U-001", "A", [ev("register")]),
             user("U-002", "B", [])],
            experiment={"metrics": ["activation_rate"], "rounds": 1},
        )
        results = compute_saved(engine, sim_store, simulation, metric_ids=None)
        assert [r.metric_id for r in results] == ["activation_rate"]

    def test_metric_ids_none_falls_back_to_registry(self, engine, sim_store):
        """无落盘指标（旧数据）→ 注册表全量回退 22 个。"""
        simulation = make_simulation([user("U-001", "A", [ev("view_product")])])
        results = compute_saved(engine, sim_store, simulation, metric_ids=None)
        assert len(results) == 22

    def test_unknown_saved_metrics_fall_back_to_registry(self, engine, sim_store):
        simulation = make_simulation(
            [user("U-001", "A", [ev("view_product")])],
            experiment={"metrics": ["ghost_metric"]},
        )
        results = compute_saved(engine, sim_store, simulation, metric_ids=None)
        assert len(results) == 22

    def test_single_metric_failure_isolated(self, sim_store, tmp_path, monkeypatch):
        """运行期算子异常 → 该指标降级，其余指标不受影响。

        注册表 fail-fast 会在加载期拒绝非法定义，因此用 monkeypatch 让
        sum 算子在运行期抛错来模拟计算异常。
        """
        good = {
            "metric_id": "ok_metric", "name": "正常指标", "category": "growth",
            "schema_version": 1, "description": "", "default_selected": False,
            "source": {"provider": "simulation_events", "event_types": ["register"],
                       "value_field": None, "value_type": None},
            "aggregation": {"type": "count", "unit": "users"},
            "comparison": {"by": "group", "test": "none", "direction": "higher_better",
                           "min_sample": 30},
            "display": {"chart": "summary_card", "decimal": 0, "thresholds": []},
        }
        broken = {
            **good,
            "metric_id": "broken_metric", "name": "坏指标",
            "aggregation": {"type": "sum", "unit": ""},
        }
        from app.services.metrics import engine as engine_module

        def _boom(*args, **kwargs):
            raise RuntimeError("boom")

        monkeypatch.setitem(engine_module.AGGREGATORS, "sum", _boom)
        custom_engine = MetricEngine(registry=MetricRegistry(str(_custom_dir([good, broken], tmp_path))))
        simulation = make_simulation([user("U-001", "A", [ev("register")])])
        results = compute_saved(custom_engine, sim_store, simulation)
        by_id = {r.metric_id: r for r in results}
        assert by_id["ok_metric"].has_value is True
        assert by_id["broken_metric"].has_value is False
        assert any("计算失败" in w and "boom" in w for w in by_id["broken_metric"].warnings)

    def test_unknown_simulation_raises_file_not_found(self, engine, sim_store):
        with pytest.raises(FileNotFoundError):
            engine.compute("S-NOT-EXIST")

    def test_by_round_aggregation(self, engine, sim_store):
        """rounds=2：每组 2 人 × 2 组 → 每轮 4 人（U-001..004 第 1 轮，U-005..008 第 2 轮）。"""
        simulation = make_simulation(
            [
                user("U-001", "A", [ev("register")]),
                user("U-002", "B", []),
                user("U-003", "A", [ev("register")]),
                user("U-004", "B", []),
                user("U-005", "A", []),
                user("U-006", "B", [ev("register")]),
                user("U-007", "A", [ev("register")]),
                user("U-008", "B", []),
            ],
            experiment={"rounds": 2, "groups": [{"name": "A", "count": 2},
                                                {"name": "B", "count": 2}]},
        )
        results = compute_saved(engine, sim_store, simulation, metric_ids=["activation_rate"])
        result = results[0]
        assert set(result.by_round) == {"1", "2"}
        assert result.by_round["1"]["value"] == 0.5  # 4 人中 2 人注册
        assert result.by_round["2"]["value"] == 0.5  # 4 人中 2 人注册

    def test_by_round_skipped_without_rounds(self, engine, sim_store):
        simulation = make_simulation(
            [user("U-001", "A", [ev("register")]), user("U-002", "B", [])],
            experiment={"groups": [{"name": "A", "count": 1}, {"name": "B", "count": 1}]},
        )
        results = compute_saved(engine, sim_store, simulation, metric_ids=["activation_rate"])
        assert results[0].by_round == {}

    def test_distribution_only_for_distribution_chart(self, engine, sim_store):
        simulation = make_simulation(
            [user("U-001", "A", [ev("submit_review", rating=4.5)]),
             user("U-002", "B", [ev("submit_review", rating=4.5),
                                 ev("submit_review", rating=3.0)])],
        )
        results = compute_saved(engine, sim_store, simulation,
                                metric_ids=["review_rating", "activation_rate"])
        by_id = {r.metric_id: r for r in results}
        assert by_id["review_rating"].distribution == {"3.0": 1, "4.5": 2}
        assert by_id["review_rating"].overall["value"] == 4.0  # mean
        assert by_id["activation_rate"].distribution is None  # 非 distribution 图表

    def test_high_cardinality_distribution_returns_none(self, engine, sim_store):
        events = [ev("submit_review", rating=i * 0.1) for i in range(25)]
        simulation = make_simulation([user("U-001", "A", events)])
        results = compute_saved(engine, sim_store, simulation, metric_ids=["review_rating"])
        assert results[0].distribution is None  # >20 个取值不构成有效分布

    def test_result_to_dict_contract(self, engine, sim_store):
        simulation = make_simulation([user("U-001", "A", [ev("register")])])
        results = compute_saved(engine, sim_store, simulation, metric_ids=["activation_rate"])
        payload = results[0].to_dict()
        assert set(payload) == {
            "metric_id", "name", "category", "unit", "agg_type", "chart", "decimal",
            "direction", "overall", "by_group", "by_round", "distribution",
            "significance", "interpretation", "warnings", "low_sample", "has_value",
        }


# ---------- 选择器数据（M3 数据源） ----------


class TestSelectorMetrics:

    def test_snapshot_mode(self, engine, sim_store):
        snapshot = [
            {"metric_id": "activation_rate", "name": "激活率", "category": "growth"},
            {"metric_id": "nps_score", "name": "净推荐值 (NPS)", "category": "satisfaction"},
        ]
        simulation = make_simulation(
            [user("U-001", "A", [])],
            experiment={"metrics": ["activation_rate", "nps_score"],
                        "metrics_snapshot": snapshot},
        )
        save_sim(sim_store, simulation)
        selector = engine.selector_metrics(simulation.simulation_id)
        assert selector["source"] == "experiment"
        assert selector["metrics"] == snapshot

    def test_fallback_mode_for_legacy_data(self, engine, sim_store):
        simulation = make_simulation([user("U-001", "A", [])])
        save_sim(sim_store, simulation)
        selector = engine.selector_metrics(simulation.simulation_id)
        assert selector["source"] == "registry_fallback"
        assert len(selector["metrics"]) == 22


# ---------- 工具 ----------


def _custom_dir(metrics: list[dict], tmp_path: Path) -> Path:
    """构造一个最小注册表目录（供自定义定义测试用）。"""
    root = tmp_path / "custom_registry"
    root.mkdir(exist_ok=True)
    payload = {
        "schema_version": 1, "category": "growth", "label": "测试",
        "metrics": metrics,
    }
    (root / "custom.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return root
