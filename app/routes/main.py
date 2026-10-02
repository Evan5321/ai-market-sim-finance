"""5 步流程页面路由（Step1~Step5 页面渲染）。"""
from flask import Blueprint, render_template, request, session

bp = Blueprint("main", __name__)


@bp.route("/")
def step1_entry():
    """Step 1：选择入口（构建虚拟产品 / 提出商业问题）。"""
    return render_template("step1_entry.html", step="entry")


@bp.route("/step2", methods=["GET", "POST"])
def step2_input():
    """Step 2：输入与配置，根据表单数据动态渲染不同界面。"""
    entry_type = request.form.get("entry", "build_product")

    if request.method == "POST":
        # 保存选择到 session
        session["project_entry"] = entry_type

    return render_template(
        "step2_input.html",
        step="input",
        entry_type=entry_type,
        show_build_product=(entry_type == "build_product"),
        show_business_question=(entry_type == "business_question"),
    )


@bp.route("/step3", methods=["GET", "POST"])
def step3_persona():
    """Step 3：生成用户画像（属性调查 + 生成/复用）。"""
    reused_profile = None
    if request.method == "POST":
        # 用户画像浏览器选择了本地画像 → 直接复用，跳过 LLM 生成
        profile_id = request.form.get("selected_profile_id", "").strip()
        if profile_id:
            from app.services.persona_service import PersonaService

            try:
                reused_profile = PersonaService().reuse(profile_id)
                session["reused_profile_id"] = profile_id
            except FileNotFoundError:
                session.pop("reused_profile_id", None)
    elif session.get("reused_profile_id"):
        # 用户点击"取消复用"时清除 session，回到新建画像
        if request.args.get("cancel"):
            session.pop("reused_profile_id", None)
        else:
            profile_id = session["reused_profile_id"]
            from app.services.persona_service import PersonaService

            try:
                reused_profile = PersonaService().reuse(profile_id)
            except FileNotFoundError:
                session.pop("reused_profile_id", None)

    return render_template(
        "step3_persona.html",
        step="persona",
        reused_profile=reused_profile,
    )


@bp.route("/step4", methods=["GET", "POST"])
def step4_simulation():
    """Step 4：模拟交互（指标调查 + 分组/轮次配置）。

    - POST：复用已保存模拟数据，或基于 Step 3 选定的画像运行新模拟
    - GET：渲染配置界面；?result=<simulation_id> 显示异步模拟完成后的结果
    """
    from app.services.simulation_service import SimulationService

    simulation = None
    error = None

    # 异步模拟完成后 redirect 到 ?result=xxx
    if request.method == "GET":
        result_id = request.args.get("result", "").strip()
        if result_id:
            try:
                simulation = SimulationService().reuse(result_id)
                session["simulation_id"] = result_id  # 让 Step5 可无缝继续
            except FileNotFoundError as e:
                error = str(e)

    if request.method == "POST":
        # 1) 复用已保存模拟数据
        reuse_id = request.form.get("reuse_simulation", "").strip()
        if reuse_id:
            try:
                simulation = SimulationService().reuse(reuse_id)
            except FileNotFoundError as e:
                error = str(e)

        # 2) 运行新模拟（需先在 Step 3 选定画像）
        else:
            profile_id = session.get("reused_profile_id")
            if not profile_id:
                error = "请先在 Step 3 生成或复用用户画像。"
            else:
                try:
                    from app.services.llm.provider import get_default_provider

                    metrics = request.form.getlist("metrics[]")
                    groups = [
                        {
                            "name": "A",
                            "label": request.form.get("group_a", "对照组") or "对照组",
                            "description": "基准方案",
                            "count": int(request.form.get("users_per_group", 10) or 10),
                        },
                        {
                            "name": "B",
                            "label": request.form.get("group_b", "实验组") or "实验组",
                            "description": "实验方案",
                            "count": int(request.form.get("users_per_group", 10) or 10),
                        },
                    ]
                    experiment = {
                        "model": "ab_test",
                        "hypothesis": request.form.get("hypothesis", "").strip(),
                        "groups": groups,
                    }
                    simulation = SimulationService(provider=get_default_provider()).run(
                        project_id="web",
                        profile_id=profile_id,
                        experiment=experiment,
                        metrics=metrics,
                        rounds=int(request.form.get("rounds", 1) or 1),
                    )
                    session["simulation_id"] = simulation.simulation_id
                except Exception as e:
                    error = f"模拟失败: {e}"

    # 供复用下拉框使用的模拟数据列表
    try:
        simulations = SimulationService().list_all()
    except Exception:  # pragma: no cover - 防御性兜底
        simulations = []

    return render_template(
        "step4_simulation.html",
        step="simulation",
        simulation=simulation,
        error=error,
        simulations=simulations,
    )


@bp.route("/step5")
def step5_analysis():
    """Step 5：数据分析 + 图表 + AI 建议。

    使用 session["simulation_id"] 中的模拟数据进行分析。
    若未指定 simulation_id，默认使用已有的模拟数据进行演示。
    """
    from app.services.analysis_service import full_analysis
    from app.services.chart_service import render_all_charts
    from app.services.simulation_service import SimulationService

    # 从 session 获取 simulation_id，否则使用已保存的最近一个模拟
    simulation_id = session.get("simulation_id", "")
    if not simulation_id:
        try:
            sims = SimulationService().list_all()
            if sims:
                simulation_id = sims[-1]["simulation_id"]
        except Exception:
            pass

    analysis_result = None
    charts = {}
    available_simulations = []
    error = None

    # 加载可用模拟列表
    try:
        available_simulations = SimulationService().list_all()
    except Exception:
        available_simulations = []

    if simulation_id:
        try:
            analysis_result = full_analysis(simulation_id)
            charts = render_all_charts(
                analysis_result.get("metrics", {}),
                analysis_result.get("cross", []),
            )
        except FileNotFoundError:
            error = f"模拟数据不存在: {simulation_id}"
        except Exception as e:
            error = f"分析失败: {e}"

    return render_template(
        "step5_analysis.html",
        step="analysis",
        simulation_id=simulation_id,
        analysis=analysis_result,
        charts=charts,
        available_simulations=available_simulations,
        error=error,
    )


@bp.route("/settings")
def llm_settings_page():
    """LLM 厂商设置页（查看当前配置，不暴露 API Key）。"""
    from app.config import get_settings

    s = get_settings()
    vendor = s.llm_default_vendor
    vendors = ["deepseek", "siliconflow", "openai", "anthropic", "gemini"]

    vendor_status = []
    for v in vendors:
        key_val = getattr(s, f"{v}_api_key", "")
        vendor_status.append({
            "name": v,
            "configured": bool(key_val),
            "model": getattr(s, f"{v}_model", ""),
            "is_active": v == vendor,
        })

    return render_template(
        "settings.html",
        step="settings",
        current_vendor=vendor,
        vendors=vendor_status,
        config={
            "max_workers": s.max_workers,
            "max_retries": s.max_retries,
            "max_tokens_per_call": s.max_tokens_per_call,
            "request_timeout": s.request_timeout,
            "token_budget_usd": s.token_budget_usd,
        },
    )


@bp.route("/usage")
def usage_page():
    """Token 用量统计面板。"""
    from app.services.llm.usage import get_usage_summary

    summary = get_usage_summary()
    return render_template(
        "usage.html",
        step="usage",
        summary=summary,
    )
