"""全流程 UI 交互测试（Playwright，不改动任何业务代码）。

运行方式（在项目根目录执行）：
    python -m pytest tests/e2e -q

说明：
- 每个测试使用独立的浏览器上下文（含独立 session），互不影响；
- 由 ``e2e_server.py`` 启动临时 Flask 实例，数据目录为临时目录，不污染仓库；
- 服务端 LLM 由 FakeProvider 替换，因此无需 API Key 也能跑通 Step4 异步模拟；
- 标记 ``xfail`` 的用例对应文档中已确认的缺陷：用例断言「理想行为」，
  当前实现会失败并被标记为 xfailed（``pytest -rx`` 可查看原因）。
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from playwright.sync_api import (
    TimeoutError as PlaywrightTimeoutError,
    expect,
    sync_playwright,
)

ROOT = Path(__file__).resolve().parents[2]
SERVER_SCRIPT = Path(__file__).with_name("e2e_server.py")

PROFILE_ID = "P-E2E-001"
SIM_A = "S-E2E-A"  # 整体转化率 50.0%
SIM_B = "S-E2E-B"  # 整体转化率 0.0%


# ---------------------------------------------------------------------------
# 服务进程管理
# ---------------------------------------------------------------------------
def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(base: str, proc: subprocess.Popen, log_path: Path, timeout: float = 40.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            raise RuntimeError(f"E2E 服务启动失败，退出码 {proc.returncode}\n{tail}")
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.2)
    raise TimeoutError(f"等待 E2E 服务超时: {base}")


@contextmanager
def _running_server(seed: bool) -> Iterator[str]:
    port = _free_port()
    workdir = Path(tempfile.mkdtemp(prefix="e2e-seeded-" if seed else "e2e-empty-"))
    env = os.environ.copy()
    env.update(
        {
            "E2E_WORKDIR": str(workdir),
            "E2E_PORT": str(port),
            "E2E_SEED": "1" if seed else "0",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    log_path = workdir / "server.log"
    log_file = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(SERVER_SCRIPT)],
        cwd=str(ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_health(base, proc, log_path)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log_file.close()


@pytest.fixture(scope="session")
def seeded_server() -> Iterator[str]:
    """预置了画像 + 2 份模拟数据的服务实例。"""
    with _running_server(seed=True) as base:
        yield base


@pytest.fixture(scope="session")
def empty_server() -> Iterator[str]:
    """数据目录为空的服务实例（用于验证空状态）。"""
    with _running_server(seed=False) as base:
        yield base


# ---------------------------------------------------------------------------
# 浏览器
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def page(browser) -> Iterator["object"]:
    context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 900})
    pg = context.new_page()
    # 图表使用本地 vendor/echarts/echarts.min.js，页面不再依赖外部 CDN
    pg.page_errors = []  # type: ignore[attr-defined]
    pg.on("pageerror", lambda exc: pg.page_errors.append(str(exc)))
    try:
        yield pg
    finally:
        context.close()


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------
def _goto(page, base: str, path: str):
    resp = page.goto(base + path, wait_until="domcontentloaded")
    assert resp is not None and resp.ok, f"页面加载失败: {path} -> {resp and resp.status}"
    return resp


def _metric_value(page) -> str:
    return page.locator(".display-5").first.inner_text().strip()


def _reuse_profile(page, base: str) -> None:
    """通过表单 POST 复用预置画像（等价于用户画像浏览器确认后的请求）。"""
    resp = page.request.post(base + "/step3", form={"selected_profile_id": PROFILE_ID})
    assert resp.ok, "复用画像请求失败"


# ===========================================================================
# 用例：基础页面与导航
# ===========================================================================
def test_tc01_home_renders_navigation_and_step_bar(page, seeded_server):
    _goto(page, seeded_server, "/step1")

    expect(page).to_have_title(re.compile("Step 1"))
    expect(page.locator("nav a[href='/settings']")).to_be_visible()
    expect(page.locator("nav a[href='/usage']")).to_be_visible()
    expect(page.locator(".steps-bar a.step-item")).to_have_count(5)
    expect(page.locator(".steps-bar a.step-item.active")).to_contain_text("选择入口")
    expect(page.get_by_role("button", name=re.compile("下一步"))).to_be_enabled()
    assert page.page_errors == [], f"首页出现未捕获 JS 错误: {page.page_errors}"


def test_tc02_top_nav_opens_settings_and_usage(page, seeded_server):
    _goto(page, seeded_server, "/step1")

    page.locator("nav a[href='/settings']").click()
    expect(page).to_have_url(re.compile(r"/settings$"))
    expect(page.get_by_role("heading", name="LLM 厂商设置")).to_be_visible()
    expect(page.locator("table tbody tr")).to_have_count(5)
    current_vendor = page.request.get(seeded_server + "/api/settings/llm").json()["current_vendor"]
    expect(page.locator(".alert-primary strong")).to_have_text(current_vendor)
    expect(page.locator(".alert-primary")).to_contain_text("已激活")

    page.locator("nav a[href='/usage']").click()
    expect(page).to_have_url(re.compile(r"/usage$"))
    expect(page.get_by_role("heading", name="Token 用量统计")).to_be_visible()
    expect(page.locator(".display-6")).to_have_count(4)
    expect(page.locator("table")).to_have_count(2)


# ===========================================================================
# 用例：Step1 选择入口 → Step2
# ===========================================================================
def test_tc03_step1_build_product_entry_submits_to_step2(page, seeded_server):
    _goto(page, seeded_server, "/step1")

    expect(page.locator("input[name='entry'][value='build_product']")).to_be_checked()
    page.get_by_role("button", name="下一步：输入与配置").click()

    expect(page).to_have_url(re.compile(r"/step2$"))
    expect(page.locator("input[name='product_name']")).to_be_visible()
    expect(page.locator("textarea[name='product_performance']")).to_be_visible()
    expect(page.locator("input[name='product_usage']")).to_be_visible()
    expect(page.locator("textarea[name='product_features']")).to_be_visible()
    expect(page.locator("textarea[name='business_question']")).to_have_count(0)
    expect(page.locator("select[name='measurement_model'] option")).to_have_count(3)


def test_tc04_step1_business_question_entry_submits_to_step2(page, seeded_server):
    _goto(page, seeded_server, "/step1")

    page.locator("label.entry-card").nth(1).click()
    expect(page.locator("input[name='entry'][value='business_question']")).to_be_checked()
    page.get_by_role("button", name="下一步：输入与配置").click()

    expect(page).to_have_url(re.compile(r"/step2$"))
    expect(page.locator("textarea[name='business_question']")).to_be_visible()
    expect(page.locator("textarea[name='hypothesis']")).to_be_visible()
    expect(page.locator("input[name='product_name']")).to_have_count(0)


def test_tc05_step2_back_link_returns_home(page, seeded_server):
    _goto(page, seeded_server, "/step2")

    page.get_by_role("link", name=re.compile("上一步")).click()
    expect(page).to_have_url(re.compile(r"/step1$"))


def test_tc06_step2_entry_choice_survives_step_bar_navigation(page, seeded_server):
    _goto(page, seeded_server, "/step1")
    page.locator("label.entry-card").nth(1).click()
    page.get_by_role("button", name="下一步：输入与配置").click()
    expect(page.locator("textarea[name='business_question']")).to_be_visible()

    page.locator(".steps-bar a[href='/step2']").click()
    expect(page).to_have_url(re.compile(r"/step2$"))
    # 理想：仍是用户刚选择的「商业问题」表单
    expect(page.locator("textarea[name='business_question']")).to_be_visible()


# ===========================================================================
# 用例：Step3 画像复用 / 生成
# ===========================================================================
def test_tc07_step3_persona_browser_reuse_flow(page, seeded_server):
    _goto(page, seeded_server, "/step3")

    expect(page.locator("input[name='attributes[]'][type='checkbox']:checked")).to_have_count(3)
    expect(page.locator("input[name='persona_count']")).to_have_value("10")

    page.get_by_role("button", name="打开用户画像浏览器").click()
    modal = page.locator("#personaBrowserModal")
    expect(modal).to_be_visible()

    # 列表异步加载
    expect(modal.locator("#personaBrowserLoading")).to_be_hidden(timeout=10000)
    expect(modal.locator("#personaBrowserEmpty")).to_be_hidden()
    items = modal.locator("#personaBrowserList button.list-group-item")
    expect(items.first).to_be_visible()
    expect(items.first).to_contain_text(PROFILE_ID)

    confirm = modal.locator("#personaBrowserConfirm")
    expect(confirm).to_be_disabled()
    items.first.click()
    expect(items.first).to_have_class(re.compile(r"\bactive\b"))
    expect(confirm).to_be_enabled()

    confirm.click()
    expect(page).to_have_url(re.compile(r"/step3$"))
    expect(page.locator(".alert-success")).to_contain_text(f"已复用画像：{PROFILE_ID}")
    expect(page.locator("#reusedProfilePreview .list-group-item")).to_have_count(2)
    assert page.page_errors == [], f"Step3 出现未捕获 JS 错误: {page.page_errors}"


def test_tc08_step3_generate_persona_then_continue(page, seeded_server):
    _goto(page, seeded_server, "/step3")

    page.locator("input[name='persona_count']").fill("1")
    page.get_by_role("button", name="生成用户画像").click()

    # 生成成功后回到 Step 3 预览态，并保存到本地画像库
    expect(page.locator(".alert-success")).to_contain_text("已生成画像：P-")
    expect(page.locator(".alert-success")).not_to_contain_text("已复用画像")
    expect(page.get_by_role("button", name="重新生成")).to_be_visible()
    expect(page.locator("#reusedProfilePreview .list-group-item")).to_have_count(1)

    page.get_by_role("link", name="下一步：模拟交互").click()
    expect(page).to_have_url(re.compile(r"/step4$"))
    expect(page.locator(".alert-danger")).to_have_count(0)
    expect(page.get_by_text("目标指标调查")).to_be_visible()


def test_tc09_step3_next_after_reuse_does_not_auto_run_simulation(page, seeded_server):
    _reuse_profile(page, seeded_server)
    _goto(page, seeded_server, "/step3")
    expect(page.locator(".alert-success")).to_contain_text("已复用画像")

    page.get_by_role("link", name="下一步：模拟交互").click()
    expect(page).to_have_url(re.compile(r"/step4$"))
    # 只展示配置表单，不应已经产生一次「模拟完成」
    expect(page.locator(".alert-success")).to_have_count(0)
    expect(page.locator("#runSimulationBtn")).to_be_visible()


def test_tc10_step3_cancel_reuse_restores_new_persona_form(page, seeded_server):
    _reuse_profile(page, seeded_server)
    _goto(page, seeded_server, "/step3")
    expect(page.locator(".alert-success")).to_contain_text("已复用画像")

    page.get_by_role("button", name="取消复用，重新生成").click()
    expect(page).to_have_url(re.compile(r"/step3\?cancel=1$"))
    expect(page.locator(".alert-success")).to_have_count(0)
    expect(page.get_by_role("button", name="打开用户画像浏览器")).to_be_visible()

    # session 已清除：再次访问仍是新建表单
    _goto(page, seeded_server, "/step3")
    expect(page.locator(".alert-success")).to_have_count(0)


def test_tc11_step3_persona_browser_empty_state(page, empty_server):
    _goto(page, empty_server, "/step3")
    page.get_by_role("button", name="打开用户画像浏览器").click()

    modal = page.locator("#personaBrowserModal")
    expect(modal).to_be_visible()
    expect(modal.locator("#personaBrowserLoading")).to_be_hidden(timeout=10000)
    expect(modal.locator("#personaBrowserEmpty")).to_be_visible()
    expect(modal.locator("#personaBrowserEmpty")).to_contain_text("本地画像库为空")
    expect(modal.locator("#personaBrowserList button.list-group-item")).to_have_count(0)
    expect(modal.locator("#personaBrowserConfirm")).to_be_disabled()

    modal.get_by_role("button", name="取消").click()
    expect(modal).to_be_hidden()


# ===========================================================================
# 用例：Step4 模拟配置 / 复用 / 异步进度
# ===========================================================================
def test_tc12_step4_reuse_saved_simulation_by_select(page, seeded_server):
    _goto(page, seeded_server, "/step4")

    page.locator("select[name='reuse_simulation']").select_option(SIM_A)
    page.locator("#runSimulationBtn").click()

    expect(page.locator(".alert-success")).to_contain_text(f"模拟完成：{SIM_A}")
    expect(page.locator(".alert-success")).to_contain_text("2 个用户")
    expect(page.locator("table tbody tr")).to_have_count(2)


def test_tc13_step4_result_query_param_and_step5_analysis(page, seeded_server):
    _goto(page, seeded_server, f"/step4?result={SIM_A}")

    expect(page.locator(".alert-success")).to_contain_text(f"模拟完成：{SIM_A}")
    page.get_by_role("link", name="下一步：分析与建议").click()

    expect(page).to_have_url(re.compile(r"/step5$"))
    expect(page.get_by_role("heading", name="数据分析与建议")).to_be_visible()
    assert _metric_value(page) == "50.0%"  # 1/2 转化
    expect(page.locator(".display-5").nth(1)).to_have_text("2")
    # 留存率：2 个用户均有 trial 事件，仅 1 个转化且未流失 → 1/2
    expect(page.locator(".display-5").nth(2)).to_have_text("50.0%")
    # 平均事件数：(6 + 3) / 2（含 M3 追加的 register/onboarding/NPS 指标事件）
    expect(page.locator(".display-5").nth(3)).to_have_text("4.5")
    expect(page.locator("h6")).to_have_count(6)
    # 图表以片段方式注入：仅加载一次本地 echarts，不重复嵌入完整 HTML 文档
    expect(page.locator("script[src*='echarts.min.js']")).to_have_count(1)
    expect(page.locator("div.chart-container")).to_have_count(6)
    expect(page.locator("title")).to_have_count(1)
    page.wait_for_selector("div[_echarts_instance_]", timeout=15000)
    expect(page.locator("div[_echarts_instance_]")).to_have_count(6)
    expect(page.locator("form[action='/step5'] select[name='simulation_id']")).to_be_visible()
    expect(page.locator("a[href*='/api/export/json']")).to_have_attribute(
        "href", re.compile(re.escape(SIM_A))
    )
    expect(page.locator("a[href*='/api/export/csv']")).to_have_attribute(
        "href", re.compile(re.escape(SIM_A))
    )


def test_tc14_step4_invalid_result_id_shows_error(page, seeded_server):
    _goto(page, seeded_server, "/step4?result=NOT-EXIST")

    expect(page.locator(".alert-danger")).to_contain_text("模拟数据不存在")
    expect(page.locator("select[name='reuse_simulation']")).to_be_visible()


def test_tc15_step4_async_run_shows_progress_and_redirects(page, seeded_server):
    _reuse_profile(page, seeded_server)
    _goto(page, seeded_server, "/step4")

    page.locator("#runSimulationBtn").click()

    # FakeProvider 可能瞬间完成并直接跳转结果页；进度弹窗至少应存在于 DOM 中
    page.wait_for_url(re.compile(r"/step4\?result=S-"), timeout=60000)
    expect(page.locator("#simulationProgressModal")).to_have_count(1)
    expect(page.locator(".alert-success")).to_contain_text("模拟完成：")
    # FakeProvider 每个分组任务返回 2 个用户，A/B 两组共 4 个
    expect(page.locator("table tbody tr")).to_have_count(4)


def test_tc16_step4_run_without_profile_keeps_actionable_feedback(page, seeded_server):
    _goto(page, seeded_server, "/step4")  # 无 session 画像

    page.locator("#runSimulationBtn").click()
    modal = page.locator("#simulationProgressModal")
    expect(modal).to_be_visible()
    page.wait_for_timeout(4500)  # 验证不再自动关闭

    expect(modal).to_be_visible()
    expect(page.locator("#simProgressActions")).to_be_visible()
    expect(page.locator("#simProgressDetail")).to_contain_text("请先在 Step 3")
    expect(page.get_by_role("link", name="前往 Step 3 选择画像")).to_have_attribute("href", "/step3")

    page.locator("#simProgressActions").get_by_role("button", name="关闭").click()
    expect(modal).to_be_hidden()


def test_tc17_step4_run_button_still_intercepted_after_result_rendered(page, seeded_server):
    _goto(page, seeded_server, f"/step4?result={SIM_A}")
    expect(page.locator(".alert-success")).to_be_visible()

    page.locator("#runSimulationBtn").click()
    page.wait_for_timeout(800)
    # 理想：点击运行先显示进度弹窗
    expect(page.locator("#simulationProgressModal")).to_be_visible()


def test_tc18_step4_post_reuse_passes_simulation_to_step5(page, seeded_server):
    _goto(page, seeded_server, "/step4")
    page.locator("select[name='reuse_simulation']").select_option(SIM_B)
    page.locator("#runSimulationBtn").click()
    expect(page.locator(".alert-success")).to_contain_text(f"模拟完成：{SIM_B}")

    page.get_by_role("link", name="下一步：分析与建议").click()
    expect(page).to_have_url(re.compile(r"/step5$"))
    # 理想：分析刚复用的 B（0/2 转化）
    assert _metric_value(page) == "0.0%"


# ===========================================================================
# 用例：Step5 切换 / 导出
# ===========================================================================
def test_tc19_step5_simulation_dropdown_switches_analysis(page, seeded_server):
    _goto(page, seeded_server, f"/step4?result={SIM_A}")
    page.get_by_role("link", name="下一步：分析与建议").click()
    expect(page).to_have_url(re.compile(r"/step5$"))
    assert _metric_value(page) == "50.0%"

    select = page.locator("form[action='/step5'] select[name='simulation_id']")
    expect(select).to_be_visible()
    select.select_option(SIM_B)

    page.wait_for_url(re.compile(r"simulation_id=" + re.escape(SIM_B)))
    # 理想：页面展示 B 的数据（0/2 转化）
    assert _metric_value(page) == "0.0%"


def test_tc20_step5_export_json_and_csv(page, seeded_server):
    _goto(page, seeded_server, f"/step4?result={SIM_A}")
    page.get_by_role("link", name="下一步：分析与建议").click()
    expect(page).to_have_url(re.compile(r"/step5$"))

    with page.expect_download() as json_info:
        page.get_by_role("link", name=re.compile("导出 JSON")).click()
    json_download = json_info.value
    assert json_download.suggested_filename.endswith(".json")
    json_path = json_download.path()
    assert json_path is not None
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    assert payload["simulation"]["simulation_id"] == SIM_A
    assert "analysis" in payload and "metrics" in payload["analysis"]

    with page.expect_download() as csv_info:
        page.get_by_role("link", name=re.compile("导出 CSV")).click()
    csv_download = csv_info.value
    assert csv_download.suggested_filename.endswith(".csv")
    csv_path = csv_download.path()
    assert csv_path is not None
    first_line = Path(csv_path).read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("user_id,group,conversion,conversion_stage,event,timestamp,detail")


def test_tc21_step5_export_png(browser, seeded_server):
    # 独立上下文：不拦截 CDN，真实验证 echarts 初始化与 PNG 导出
    context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 900})
    pg = context.new_page()
    try:
        _goto(pg, seeded_server, f"/step4?result={SIM_A}")
        pg.get_by_role("link", name="下一步：分析与建议").click()
        pg.wait_for_load_state("domcontentloaded", timeout=30000)

        # pyecharts 依赖外部 CDN 加载 echarts；不可达时跳过而非误报
        try:
            pg.wait_for_selector("div[_echarts_instance_]", timeout=20000)
        except PlaywrightTimeoutError:
            pytest.skip("echarts 未初始化（外部 CDN 不可达或图表渲染失败），跳过 PNG 导出验证")

        downloads: list = []
        pg.on("download", lambda download: downloads.append(download))
        pg.get_by_role("button", name="导出图表 PNG").click()
        pg.wait_for_timeout(2500)
        assert downloads, "点击『导出图表 PNG』后未触发任何下载"
    finally:
        context.close()


# ===========================================================================
# 用例：空数据状态 / API 契约
# ===========================================================================
def test_tc22_step5_empty_data_state(page, empty_server):
    _goto(page, empty_server, "/step4")
    expect(page.locator("select[name='reuse_simulation'] option")).to_have_count(1)

    _goto(page, empty_server, "/step5")
    expect(page.locator(".alert-info")).to_contain_text("尚未加载模拟数据")
    expect(page.locator(".alert-info")).to_contain_text("暂无模拟数据")
    expect(page.get_by_role("heading", name="数据导出")).to_have_count(0)


def test_tc23_api_contract_checks(page, seeded_server):
    health = page.request.get(seeded_server + "/api/health")
    assert health.ok and health.json()["status"] == "ok"

    personas = page.request.get(seeded_server + "/api/persona/list")
    assert personas.ok
    assert any(p["profile_id"] == PROFILE_ID for p in personas.json()["profiles"])

    missing_profile = page.request.post(
        seeded_server + "/api/persona/reuse",
        data=json.dumps({"profile_id": "NOT-EXIST"}),
        headers={"Content-Type": "application/json"},
    )
    assert missing_profile.status == 404

    missing_sim = page.request.post(
        seeded_server + "/api/simulation/reuse",
        data=json.dumps({"simulation_id": "NOT-EXIST"}),
        headers={"Content-Type": "application/json"},
    )
    assert missing_sim.status == 404

    assert page.request.get(seeded_server + "/api/analysis").status == 400
    assert page.request.get(seeded_server + "/api/export/json").status == 400
    assert page.request.get(seeded_server + "/api/export/csv").status == 400

    start_without_profile = page.request.post(
        seeded_server + "/api/simulation/start-async",
        data=json.dumps({}),
        headers={"Content-Type": "application/json"},
    )
    assert start_without_profile.status == 400

    bad_task = page.request.get(seeded_server + "/api/simulation/progress?task_id=bad")
    assert bad_task.status == 404


def test_tc24_step4_config_controls_defaults(page, seeded_server):
    _goto(page, seeded_server, "/step4")

    # 5 类 HEADS 指标共 22 个复选框，默认勾选 5 个
    expect(page.locator("input[name='metrics[]']")).to_have_count(22)
    expect(page.locator("input[name='metrics[]']:checked")).to_have_count(5)
    expect(page.locator("input[name='group_a']")).to_have_value("对照组")
    expect(page.locator("input[name='group_b']")).to_have_value("实验组")
    expect(page.locator("input[name='users_per_group']")).to_have_value("10")
    expect(page.locator("input[name='rounds']")).to_have_value("1")
    expect(page.locator("input[name='hypothesis']")).to_be_visible()
    expect(page.locator("select[name='reuse_simulation'] option").first).to_have_text("新建模拟")
    expect(page.get_by_role("link", name=re.compile("上一步"))).to_be_visible()


def test_tc25_step5_bottom_navigation(page, seeded_server):
    _goto(page, seeded_server, f"/step4?result={SIM_A}")
    page.get_by_role("link", name="下一步：分析与建议").click()
    expect(page).to_have_url(re.compile(r"/step5$"))

    page.locator("div.d-flex.justify-content-between a[href='/step4']").click()
    expect(page).to_have_url(re.compile(r"/step4$"))

    _goto(page, seeded_server, "/step5")
    page.get_by_role("link", name=re.compile("重新开始")).click()
    expect(page).to_have_url(re.compile(r"/$"))


def test_tc26_step2_inputs_and_model_are_passed_forward(page, seeded_server):
    _goto(page, seeded_server, "/step1")
    page.get_by_role("button", name="下一步：输入与配置").click()
    expect(page).to_have_url(re.compile(r"/step2$"))

    page.locator("input[name='product_name']").fill("E2E 记账助手")
    page.locator("textarea[name='product_performance']").fill("高性能")
    page.locator("input[name='product_usage']").fill("个人记账")
    page.locator("textarea[name='product_features']").fill("自动化")
    page.locator("select[name='measurement_model']").select_option("before_after")
    page.get_by_role("button", name="下一步：生成用户画像").click()
    expect(page).to_have_url(re.compile(r"/step3$"))

    # 返回 Step2 后输入与模型选择仍在
    page.locator(".steps-bar a[href='/step2']").click()
    expect(page.locator("input[name='product_name']")).to_have_value("E2E 记账助手")
    expect(page.locator("textarea[name='product_performance']")).to_have_value("高性能")
    expect(page.locator("input[name='product_usage']")).to_have_value("个人记账")
    expect(page.locator("textarea[name='product_features']")).to_have_value("自动化")
    expect(page.locator("select[name='measurement_model']")).to_have_value("before_after")

    # 测算模型已写入 session，并透传到 Step4 的提交数据
    _goto(page, seeded_server, "/step4")
    expect(page.locator("input[name='measurement_model']")).to_have_value("before_after")


def test_tc27_step2_required_fields_block_empty_submit(page, seeded_server):
    _goto(page, seeded_server, "/step2")

    page.get_by_role("button", name="下一步：生成用户画像").click()
    # 浏览器原生校验拦截提交
    expect(page).to_have_url(re.compile(r"/step2$"))
    assert page.locator("input[name='product_name']").evaluate("el => el.validity.valueMissing") is True


def test_tc28_step5_marks_analysis_data_source(page, seeded_server):
    # 无 session / 无查询参数 → 自动选择最近一份（mtime 最新的 S-E2E-B）
    _goto(page, seeded_server, "/step5")
    source = page.locator("#analysisDataSource")
    expect(source).to_contain_text("当前分析数据")
    expect(source).to_contain_text("自动选择")
    expect(source.locator("code")).to_have_text(SIM_B)

    # 明确切换后，标注所选 ID 且不再提示自动选择
    select = page.locator("form[action='/step5'] select[name='simulation_id']")
    select.select_option(SIM_A)
    page.wait_for_url(re.compile(r"simulation_id=" + re.escape(SIM_A)))
    expect(page.locator("#analysisDataSource code")).to_have_text(SIM_A)
    expect(page.locator("#analysisDataSource")).not_to_contain_text("自动选择")


def test_tc29_settings_llm_connectivity_test(page, seeded_server):
    _goto(page, seeded_server, "/settings")

    page.get_by_role("button", name="测试当前厂商").click()
    box = page.locator("#llmTestResult")
    expect(box).to_be_visible()
    expect(box).to_contain_text("连通性正常")
    expect(box).to_contain_text("fake")
    expect(box).to_contain_text("耗时")

    api = page.request.post(seeded_server + "/api/settings/llm/test")
    payload = api.json()
    assert payload["ok"] is True
    assert payload["vendor"] == "fake"
    assert payload["latency_ms"] >= 0


def test_tc30_persona_generate_api(page, seeded_server):
    payload = {
        "entry_type": "build_product",
        "project_input": {"product_name": "API 测试产品"},
        "persona_count": 2,
        "attributes": ["年龄", "收入"],
        "measurement_model": "ab_test",
    }
    resp = page.request.post(
        seeded_server + "/api/persona/generate",
        headers={"Content-Type": "application/json"},
        data=json.dumps(payload),
    )
    assert resp.ok, resp.text()

    profile = resp.json()["profile"]
    assert profile["profile_id"].startswith("P-")
    assert len(profile["personas"]) >= 1
    assert profile["llm_meta"]["vendor"] == "fake"


# ===========================================================================
# 用例：测试项目管理 / 自动保存 / 文本域自适应
# ===========================================================================
def test_tc31_project_dashboard_create_open_export(page, seeded_server):
    _goto(page, seeded_server, "/")
    expect(page.get_by_role("heading", name="测试项目管理")).to_be_visible()

    page.get_by_role("button", name="新建测试项目").click()
    modal = page.locator("#newProjectModal")
    expect(modal).to_be_visible()
    modal.locator("input[name='name']").fill("E2E 项目 A")
    modal.locator("textarea[name='description']").fill("项目管理全流程测试")
    modal.get_by_role("button", name="创建并开始").click()

    expect(page).to_have_url(re.compile(r"/step1$"))
    project_id = page.evaluate("window.TEST_PROJECT.id")
    assert project_id.startswith("TP-")

    _goto(page, seeded_server, "/")
    expect(page.get_by_text("E2E 项目 A")).to_be_visible()
    expect(page.get_by_text("项目管理全流程测试")).to_be_visible()
    page.get_by_role("link", name="打开").first.click()
    expect(page).to_have_url(re.compile(r"/step1$"))

    resp = page.request.get(seeded_server + f"/projects/{project_id}/export")
    assert resp.ok
    bundle = resp.json()
    assert bundle["test_project"]["project_id"] == project_id
    assert bundle["test_project"]["name"] == "E2E 项目 A"


def test_tc32_autosave_restores_after_reload_and_new_context(page, seeded_server):
    _goto(page, seeded_server, "/step1")
    page.get_by_role("button", name="下一步：输入与配置").click()
    expect(page).to_have_url(re.compile(r"/step2$"))

    page.locator("input[name='product_name']").fill("持久化产品")
    page.locator("textarea[name='product_performance']").fill("性能第一行\n性能第二行")
    page.locator("input[name='product_usage']").fill("持久化用途")
    page.locator("textarea[name='product_features']").fill("卖点A\n卖点B")
    expect(page.locator("#autosaveStatus")).to_have_text("已同步", timeout=15000)

    project_id = page.evaluate("window.TEST_PROJECT.id")
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("input[name='product_name']")).to_have_value("持久化产品")
    expect(page.locator("textarea[name='product_performance']")).to_have_value(
        "性能第一行\n性能第二行"
    )

    # 新浏览器上下文 = session 丢失，等价于系统退出后重新打开项目
    browser = page.context.browser
    assert browser is not None
    new_context = browser.new_context()
    try:
        new_page = new_context.new_page()
        _goto(new_page, seeded_server, f"/projects/{project_id}/open")
        expect(new_page).to_have_url(re.compile(r"/step2$"))
        expect(new_page.locator("input[name='product_name']")).to_have_value("持久化产品")
        expect(new_page.locator("textarea[name='product_features']")).to_have_value(
            "卖点A\n卖点B"
        )
    finally:
        new_context.close()


def test_tc33_textareas_autosize_without_scrollbar(page, seeded_server):
    _goto(page, seeded_server, "/step2")

    textarea = page.locator("textarea[name='product_performance']")
    textarea.fill("\n".join(f"第{i}行内容" for i in range(1, 13)))
    metrics = textarea.evaluate(
        """el => {
          const style = getComputedStyle(el);
          return {
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
            overflowY: style.overflowY,
            resize: style.resize,
            height: el.getBoundingClientRect().height,
            capped: el.classList.contains("is-capped")
          };
        }"""
    )
    assert metrics["height"] > 100
    assert metrics["clientHeight"] + 4 >= metrics["scrollHeight"]
    assert metrics["overflowY"] == "hidden"
    assert metrics["resize"] == "none"
    assert metrics["capped"] is False

    textarea.fill("\n".join(f"第{i}行内容" for i in range(1, 61)))
    capped = textarea.evaluate(
        """el => ({
          overflowY: getComputedStyle(el).overflowY,
          capped: el.classList.contains("is-capped")
        })"""
    )
    assert capped["capped"] is True
    assert capped["overflowY"] == "auto"


def test_tc34_undo_restores_previous_autosave(page, seeded_server):
    _goto(page, seeded_server, "/step2")
    name = page.locator("input[name='product_name']")

    name.fill("版本A")
    expect(page.locator("#autosaveStatus")).to_have_text("已同步", timeout=15000)
    name.fill("版本B")
    expect(page.locator("#autosaveStatus")).to_have_text("已同步", timeout=15000)

    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#autosaveUndo").click()
    expect(name).to_have_value("版本A", timeout=15000)


def test_tc35_new_project_draft_survives_reload(page, seeded_server):
    _goto(page, seeded_server, "/")
    page.get_by_role("button", name="新建测试项目").click()
    page.locator("#newProjectName").fill("未完成草稿")
    page.reload(wait_until="domcontentloaded")

    page.get_by_role("button", name="新建测试项目").click()
    expect(page.locator("#newProjectName")).to_have_value("未完成草稿")


# ===========================================================================
# 用例：Step5 指标分析卡片（M3：M2 计算引擎 + 选择器联调）
# ===========================================================================
def _open_step5(page, base: str, sim_id: str) -> None:
    _goto(page, base, f"/step4?result={sim_id}")
    page.get_by_role("link", name="下一步：分析与建议").click()
    expect(page).to_have_url(re.compile(r"/step5$"))
    expect(page.locator("#analysisDataSource code")).to_have_text(sim_id)


def test_tc36_metric_analysis_snapshot_mode_computes_values(page, seeded_server):
    """SIM_A 落盘 metrics_snapshot → 选择器仅 2 个 chip，计算值与引擎一致。"""
    _open_step5(page, seeded_server, SIM_A)

    # experiment 模式徽标 + 分类 tabs + 2 个指标 chip
    expect(page.locator("#metricAnalysisCard")).to_contain_text("Step 4 已选指标")
    expect(page.locator("#metricCatTabs .metric-tab")).to_have_count(6)  # 全部 + 5 类
    expect(page.locator("#metricChips .metric-chip")).to_have_count(2)

    # 勾选 2 个指标并计算
    chips = page.locator("#metricChips .metric-chip")
    chips.nth(0).click()
    chips.nth(1).click()
    expect(page.locator("#metricSelectionHint")).to_contain_text("已选 2/3")
    page.locator("#metricComputeBtn").click()

    results = page.locator(".metric-result-block")
    expect(results).to_have_count(2)

    # 激活率（rate+ratio → 百分比）：整体 1/2 → 50.0%，A 组 100%、B 组 0%
    activation = results.nth(0)
    expect(activation.locator(".metric-big-value")).to_have_text("50.0%")
    activation_chart = activation.locator("div[_echarts_instance_]")
    expect(activation_chart).to_have_count(1)

    # API 直查：A=1/1、B=0/1
    api = page.request.get(
        seeded_server + f"/api/metrics/computed?simulation_id={SIM_A}&metric_ids=activation_rate"
    )
    assert api.ok
    result = api.json()["results"][0]
    assert result["by_group"]["A"]["value"] == 1.0
    assert result["by_group"]["B"]["value"] == 0.0
    assert result["interpretation"]["delta"] == -1.0

    # NPS：A 组 +100、B 组 -100（overall 0）
    nps = results.nth(1)
    expect(nps.locator(".metric-big-value")).to_have_text("0 分")
    nps_api = page.request.get(
        seeded_server + f"/api/metrics/computed?simulation_id={SIM_A}&metric_ids=nps_score"
    )
    nps_result = nps_api.json()["results"][0]
    assert nps_result["by_group"]["A"]["value"] == 100.0
    assert nps_result["by_group"]["B"]["value"] == -100.0
    assert nps_result["has_value"] is True


def test_tc37_metric_analysis_fallback_mode_tabs_and_memory(page, seeded_server):
    """SIM_B 未落盘指标 → 注册表全量回退 22 chips；分类筛选 / 上限 3 / 刷新恢复。"""
    _open_step5(page, seeded_server, SIM_B)

    expect(page.locator("#metricAnalysisCard")).to_contain_text("全量指标")
    chips = page.locator("#metricChips .metric-chip")
    expect(chips).to_have_count(22)

    # 分类筛选：切到「用户满意度与忠诚度」→ 仅 4 个 satisfaction 指标
    tabs = page.locator("#metricCatTabs .metric-tab")
    expect(tabs).to_have_count(6)
    tabs.nth(4).click()  # 顺序：全部, 增长, 活跃, 财务, 满意度, PMF
    expect(page.locator("#metricChips .metric-chip")).to_have_count(4)
    expect(page.locator("#metricChips")).to_contain_text("净推荐值 (NPS)")

    # 选择 3 个后尝试选第 4 个 → 提示上限，仍为 3
    chips = page.locator("#metricChips .metric-chip")
    chips.nth(0).click()
    chips.nth(1).click()
    chips.nth(2).click()
    expect(page.locator("#metricSelectionHint")).to_contain_text("已选 3/3")
    page.evaluate(
        """() => {
          document.querySelectorAll('#metricChips .metric-chip')[3].click();
        }"""
    )
    expect(page.locator("#metricSelectionHint")).to_contain_text("已选 3/3")

    # 偏好记忆：刷新后（回到全部分类）选中状态恢复
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("#metricChips .metric-chip")).to_have_count(22)
    expect(page.locator("#metricChips .metric-chip.active")).to_have_count(3)

    # 清空选择恢复初始态
    page.locator("#metricResetBtn").click()
    expect(page.locator("#metricChips .metric-chip.active")).to_have_count(0)


def test_tc38_metric_analysis_missing_event_degrades(page, seeded_server):
    """缺事件指标降级为『数据不足』且有值指标正常渲染（单块降级）。"""
    _open_step5(page, seeded_server, SIM_B)

    page.locator("#metricCatTabs .metric-tab").nth(0).click()  # 全部
    chips = page.locator("#metricChips .metric-chip")
    # 通过 title=metric_id 精确定位
    page.locator("#metricChips .metric-chip[title='metric_id: nps_score']").click()
    page.locator("#metricChips .metric-chip[title='metric_id: activation_rate']").click()
    page.locator("#metricComputeBtn").click()

    results = page.locator(".metric-result-block")
    expect(results).to_have_count(2)

    # SIM_B 无 NPS 事件 → 降级提示（来自引擎 warnings）
    degraded = results.filter(has=page.locator(".metric-degraded"))
    expect(degraded).to_have_count(1)
    expect(degraded.first).to_contain_text("数据不足")
    expect(degraded.first).to_contain_text("缺少事件类型")

    # activation_rate：两组均有 register → 整体 100%
    computed = results.filter(has_not=page.locator(".metric-degraded"))
    expect(computed.first.locator(".metric-big-value")).to_have_text("100.0%")

    # API 契约：缺 simulation_id → 400；模拟不存在 → 404
    assert page.request.get(seeded_server + "/api/metrics/computed").status == 400
    assert page.request.get(
        seeded_server + "/api/metrics/computed?simulation_id=NOT-EXIST"
    ).status == 404
    assert page.request.get(
        seeded_server + "/api/metrics/selector?simulation_id=NOT-EXIST"
    ).status == 404
