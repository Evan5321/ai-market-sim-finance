"""Phase 4 功能测试：页面导航、表单提交、API 端点、真实数据图表渲染。"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.services import storage_service as storage
from app.services.simulation_service import SimulationService

app = create_app()
app.config["TESTING"] = True
client = app.test_client()


def test_page(path: str, *contents) -> None:
    r = client.get(path)
    ok = "✅" if r.status_code == 200 else "❌"
    print(f"{ok} GET {path} -> {r.status_code}")
    assert r.status_code == 200, f"{path} returned {r.status_code}"
    for c in contents:
        assert c in r.get_data(as_text=True), f"{path} missing: {c}"


print("=" * 60)
print("1. 页面导航测试")
print("=" * 60)
test_page("/", "选择入口", "Step 1")
test_page("/step2", "Step 2", "输入与配置")
test_page("/step3", "Step 3", "生成用户画像")
test_page("/step4", "Step 4", "模拟交互")
test_page("/step5", "Step 5", "数据分析与建议")
print("  所有页面导航正常 (5/5)")

print()
print("=" * 60)
print("2. 表单提交测试")
print("=" * 60)

# Step3 复用已有画像
profiles = sorted(storage.list_files(storage.PROFILES_DIR))
print(f"  画像库: {[p.stem for p in profiles]}")
if profiles:
    pid = profiles[0].stem
    r = client.post("/step3", data={"selected_profile_id": pid})
    html = r.get_data(as_text=True)
    assert "已复用画像" in html, f"Step3 复用 {pid} 失败"
    print(f"  ✅ POST /step3 (reuse {pid}) -> 显示复用预览")

# Step4 复用已有模拟
sims = sorted(storage.list_files(storage.SIMULATIONS_DIR))
print(f"  模拟库: {[s.stem for s in sims]}")
if sims:
    sid = sims[-1].stem
    r = client.post("/step4", data={"reuse_simulation": sid})
    html = r.get_data(as_text=True)
    assert "模拟完成" in html or "继续复用该模拟数据" in html
    print(f"  ✅ POST /step4 (reuse {sid}) -> 显示预览")

    # Step5 加载分析
    r = client.get(f"/step5?simulation_id={sid}")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    print(f"  ✅ GET /step5?simulation_id={sid} -> {r.status_code}")

print()
print("=" * 60)
print("3. API 端点测试")
print("=" * 60)

# 健康检查
r = client.get("/api/health")
assert r.status_code == 200
print(f"  ✅ GET /api/health -> {r.get_json()}")

# 画像列表
r = client.get("/api/persona/list")
assert r.status_code == 200
data = r.get_json()
print(f"  ✅ GET /api/persona/list -> {len(data['profiles'])} profiles")

target_id = "S-20260806-111423"

# 分析 API (使用真实数据文件)
r = client.get(f"/api/analysis?simulation_id={target_id}")
assert r.status_code == 200
ana = r.get_json()
print(f"  ✅ GET /api/analysis?simulation_id={target_id}")
m = ana["metrics"]
print(f"     整体转化率: {m['overall_conversion_rate']*100:.1f}%")
print(f"     用户总数: {m['total_users']}")
print(f"     建议({len(ana['suggestions'])}): {ana['suggestions'][:2]}...")
assert m["overall_conversion_rate"] > 0
assert len(ana["suggestions"]) >= 1

# 图表 API (使用真实数据文件)
r = client.get(f"/api/analysis/charts?simulation_id={target_id}")
assert r.status_code == 200
charts = r.get_json().get("charts", {})
chart_types = [k for k, v in charts.items() if v]
print(f"  ✅ GET /api/analysis/charts")
print(f"     成功渲染 {len(chart_types)}/6 图表: {chart_types}")
assert "line" in chart_types
assert "pie" in chart_types

# 缺失参数
r = client.get("/api/analysis")
assert r.status_code == 400
print(f"  ✅ GET /api/analysis (无参数) -> 400")

# 不存在 ID
r = client.get("/api/analysis?simulation_id=S-nonexistent")
assert r.status_code == 404
print(f"  ✅ GET /api/analysis (不存在) -> 404")

print()
print("=" * 60)
print("4. 真实数据 S-20260806-111423 详细分析")
print("=" * 60)

r = client.get(f"/api/analysis?simulation_id={target_id}")
ana = r.get_json()
m = ana["metrics"]

print(f"  整体转化率: {m['overall_conversion_rate']*100:.1f}%")
print(f"  用户总数: {m['total_users']}")
print(f"  转化数: {m['total_converted']}")
print(f"  留存率: {m['retention_rate']*100:.1f}%")
print(f"  平均事件数: {m['avg_events_per_user']}")
print(f"  购买意愿分布: {m['purchase_intention']}")
print(f"  分阶段: {m['by_stage']}")
for g, stats in m["by_group"].items():
    print(f"  {g}组: {stats['total']}用户, {stats['converted']}转化, {stats['rate']*100:.1f}%")

sig = ana.get("significance", {})
if sig:
    print(f"  卡方检验: chi2={sig.get('chi2')}, p={sig.get('p_value')}, 显著={sig.get('significant')}")

cross = ana.get("cross", [])
print(f"  交叉聚合行数: {len(cross)}")
for row in cross[:5]:
    print(f"    {row['attribute']}={row['value']}: {row['rate']*100:.1f}% ({row['converted']}/{row['total']})")

print()
print("=" * 60)
print("5. 图表渲染")
print("=" * 60)

r = client.get(f"/api/analysis/charts?simulation_id={target_id}")
charts = r.get_json().get("charts", {})
for k, v in charts.items():
    status = "✅" if v else "⬜"
    length = len(v) if v else 0
    print(f"  {status} {k}: {length} chars")
assert charts["line"], "折线图应渲染"
assert charts["pie"], "饼图应渲染"
assert charts["bar"], "柱状图应渲染"
assert charts["funnel"], "漏斗图应渲染"
assert charts["radar"], "雷达图应渲染"

print()
print("🎯" + "=" * 56)
print("🎯 全部 Phase 4 功能测试通过！")
print("🎯" + "=" * 56)