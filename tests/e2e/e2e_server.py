"""E2E 测试专用服务启动器（仅测试用，不修改任何业务代码）。

设计目标：
1. 使用临时工作目录作为 cwd，因此 storage_service 的 ``data/`` 写入不会污染仓库；
2. 预置结构可控的画像与模拟数据，便于断言具体数值；
3. 用 FakeProvider 替换 ``get_default_provider``，无需真实 API Key 即可跑通
   Step4 的异步模拟（进度弹窗 → 轮询 → 跳转结果页）完整链路。

用法（由 pytest fixture 自动调用，不建议手工运行）：
    E2E_WORKDIR=<临时目录> E2E_PORT=5001 E2E_SEED=1 python tests/e2e/e2e_server.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 必须在导入 app 之前切换 cwd：storage_service 使用相对路径 "data"
WORKDIR = Path(os.environ["E2E_WORKDIR"]).resolve()
WORKDIR.mkdir(parents=True, exist_ok=True)
os.chdir(WORKDIR)

# 指标注册表与 data/ 同理位于仓库根目录，随临时工作目录复制一份（M1 fail-fast 需要）
shutil.copytree(
    ROOT / "data" / "metric_registry",
    WORKDIR / "data" / "metric_registry",
    dirs_exist_ok=True,
)

# ---------------------------------------------------------------------------
# 预置数据（ID 与指标固定，测试可直接断言 50.0% / 0.0%）
# ---------------------------------------------------------------------------
PROFILE_ID = "P-E2E-001"
SIM_A_ID = "S-E2E-A"  # 2 用户 / 1 转化 → 整体转化率 50.0%
SIM_B_ID = "S-E2E-B"  # 2 用户 / 0 转化 → 整体转化率 0.0%

PROFILE = {
    "profile_id": PROFILE_ID,
    "project_id": "E2E",
    "personas": [
        {
            "user_id": "U-001",
            "attributes": {
                "年龄": 28,
                "性别": "男",
                "收入区间": "1.5-2.5万/月",
                "使用目的": "个人记账",
                "技术熟练度": "高",
            },
            "behavior_features": ["价格敏感", "重视隐私"],
        },
        {
            "user_id": "U-002",
            "attributes": {
                "年龄": 45,
                "性别": "女",
                "收入区间": "3-5万/月",
                "使用目的": "家庭理财",
                "技术熟练度": "低",
            },
            "behavior_features": ["需要简单操作", "重视隐私"],
        },
    ],
    "llm_meta": {"vendor": "fake", "model": "fake-model", "generated_at": "2026-08-01T10:00:00"},
}


def _simulation(
    sim_id: str,
    hypothesis: str,
    conversions: list[bool],
    metric_events: dict[str, list[dict]] | None = None,
    experiment_extra: dict | None = None,
) -> dict:
    """构造预置模拟数据。

    metric_events: 按 user_id 追加指标事件（M3 用，不含 trial/abandon/expired
    子串，避免影响既有转化/留存断言）；experiment_extra: 附加 experiment 字段
    （metrics / metrics_snapshot / rounds 等）。
    """
    metric_events = metric_events or {}
    users = []
    for idx, converted in enumerate(conversions, start=1):
        events = [
            {"event": "view_product", "timestamp": "2026-08-04T10:00:00+08:00", "detail": {}},
            {"event": "start_trial", "timestamp": "2026-08-04T10:05:00+08:00", "detail": {}},
        ]
        if converted:
            events.append(
                {
                    "event": "purchase",
                    "timestamp": "2026-08-04T10:10:00+08:00",
                    "detail": {"order_amount": 99},
                }
            )
        for offset, extra in enumerate(metric_events.get(f"U-{idx:03d}", [])):
            merged = dict(extra)
            merged.setdefault("timestamp", f"2026-08-04T10:{20 + offset:02d}:00+08:00")
            merged.setdefault("detail", {})
            events.append(merged)
        users.append(
            {
                "user_id": f"U-{idx:03d}",
                "group": "A" if idx == 1 else "B",
                "behavior_sequence": events,
                "conversion": converted,
                "conversion_stage": "purchase" if converted else None,
            }
        )
    experiment = {
        "model": "ab_test",
        "hypothesis": hypothesis,
        "groups": [
            {"name": "A", "label": "对照组", "description": "基准方案", "count": 2},
            {"name": "B", "label": "实验组", "description": "实验方案", "count": 2},
        ],
    }
    if experiment_extra:
        experiment.update(experiment_extra)
    return {
        "simulation_id": sim_id,
        "project_id": "web",
        "profile_id": PROFILE_ID,
        "experiment": experiment,
        "users": users,
        "llm_meta": {"vendor": "fake", "model": "fake-model", "generated_at": "2026-08-04T10:00:00"},
    }


# SIM_A（experiment 模式）：Step 4 勾选指标 → 落盘 metrics_snapshot，
# Step 5 选择器仅显示这 2 个指标。事件取值：
#   U-001(A): register + complete_onboarding + NPS 9 → 激活率 100%、NPS +100
#   U-002(B): NPS 4（不注册）→ 激活率 0%、NPS -100
SIM_A_METRIC_EVENTS = {
    "U-001": [
        {"event": "register"},
        {"event": "complete_onboarding"},
        {"event": "submit_nps_survey", "detail": {"score": 9}},
    ],
    "U-002": [
        {"event": "submit_nps_survey", "detail": {"score": 4}},
    ],
}
SIM_A_SNAPSHOT = [
    {"metric_id": "activation_rate", "name": "激活率", "category": "growth"},
    {"metric_id": "nps_score", "name": "净推荐值 (NPS)", "category": "satisfaction"},
]

# SIM_B（registry_fallback 模式）：不落盘指标 → 选择器回退注册表全量。
# 两组均有 register/complete_onboarding → 激活率可计算（100%）；
# 无 NPS 事件 → 计算 nps_score 触发"数据不足"降级（TC38）。
SIM_B_METRIC_EVENTS = {
    "U-001": [
        {"event": "register"},
        {"event": "complete_onboarding"},
    ],
    "U-002": [
        {"event": "register"},
    ],
}


def _seed() -> None:
    """写入预置数据。S-E2E-A 的 mtime 更旧，用于验证 Step5 的兜底选择逻辑。"""
    profiles_dir = WORKDIR / "data" / "profiles"
    simulations_dir = WORKDIR / "data" / "simulations"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    simulations_dir.mkdir(parents=True, exist_ok=True)

    (profiles_dir / f"{PROFILE_ID}.json").write_text(
        json.dumps(PROFILE, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    sim_a = _simulation(
        SIM_A_ID,
        "E2E A 组实验",
        [True, False],
        metric_events=SIM_A_METRIC_EVENTS,
        experiment_extra={"rounds": 1, "metrics": ["activation_rate", "nps_score"],
                          "metrics_snapshot": SIM_A_SNAPSHOT},
    )
    sim_b = _simulation(
        SIM_B_ID,
        "E2E B 组实验",
        [False, False],
        metric_events=SIM_B_METRIC_EVENTS,
    )
    path_a = simulations_dir / f"{SIM_A_ID}.json"
    path_b = simulations_dir / f"{SIM_B_ID}.json"
    path_a.write_text(json.dumps(sim_a, ensure_ascii=False, indent=2), encoding="utf-8")
    path_b.write_text(json.dumps(sim_b, ensure_ascii=False, indent=2), encoding="utf-8")

    # 固定 mtime：A 更旧、B 更新（list_all 按 mtime 倒序）
    now = 1_800_000_000
    os.utime(path_a, (now - 200, now - 200))
    os.utime(path_b, (now, now))


if os.environ.get("E2E_SEED") == "1":
    _seed()

# ---------------------------------------------------------------------------
# 替换 LLM Provider（FakeProvider 返回合法的行为序列 JSON）
# ---------------------------------------------------------------------------
from app.services.llm import provider as provider_mod  # noqa: E402
from tests.fakes.fake_provider import FakeProvider  # noqa: E402

FAKE_SIMULATION_JSON = json.dumps(
    [
        {
            "user_id": "U-001",
            "group": "",
            "behavior_sequence": [
                {"event": "view_product", "timestamp": "2026-08-04T10:00:00+08:00", "detail": {}},
                {"event": "start_trial", "timestamp": "2026-08-04T10:05:00+08:00", "detail": {}},
                {
                    "event": "purchase",
                    "timestamp": "2026-08-04T10:10:00+08:00",
                    "detail": {"order_amount": 99},
                },
            ],
            "conversion": True,
            "conversion_stage": "purchase",
        },
        {
            "user_id": "U-002",
            "group": "",
            "behavior_sequence": [
                {"event": "view_product", "timestamp": "2026-08-04T11:00:00+08:00", "detail": {}}
            ],
            "conversion": False,
            "conversion_stage": None,
        },
    ],
    ensure_ascii=False,
)

FAKE_PERSONA_JSON = json.dumps(
    [
        {
            "user_id": "U-001",
            "attributes": {
                "年龄": 28,
                "性别": "男",
                "收入区间": "1.5-2.5万/月",
                "使用目的": "个人记账",
                "技术熟练度": "高",
            },
            "behavior_features": ["价格敏感", "重视隐私"],
        }
    ],
    ensure_ascii=False,
)

_fake = FakeProvider(
    responses={
        "消费者行为模拟引擎": FAKE_SIMULATION_JSON,
        "资深市场调研专家": FAKE_PERSONA_JSON,
    },
    default_response=FAKE_PERSONA_JSON,
)
provider_mod.get_default_provider = lambda: _fake  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# 启动 Flask
# ---------------------------------------------------------------------------
from app import create_app  # noqa: E402

app = create_app()
port = int(os.environ.get("E2E_PORT", "5000"))
app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False, threaded=True)
