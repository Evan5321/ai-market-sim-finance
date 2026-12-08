"""5 步流程页面路由（Step1~Step5 页面渲染）。"""
from flask import Blueprint, redirect, render_template, request, session, url_for

from app.routes.project_context import ensure_active_test_project
from app.services import test_project_service
from app.services.metrics.registry import get_registry

bp = Blueprint("main", __name__)


@bp.route("/step1")
def step1_entry():
    """Step 1：选择入口（构建虚拟产品 / 提出商业问题）。"""
    ensure_active_test_project()
    return render_template(
        "step1_entry.html",
        step="entry",
        entry_type=session.get("project_entry", "build_product"),
    )


@bp.route("/step2", methods=["GET", "POST"])
def step2_input():
    """Step 2：输入与配置，根据表单数据动态渲染不同界面。"""
    test_project = ensure_active_test_project()

    if request.method == "POST":
        entry_type = request.form.get("entry", "build_product")
        session["project_entry"] = entry_type
        session["measurement_model"] = request.form.get("measurement_model", "ab_test")
        fields = {
            key: value.strip()
            for key, value in request.form.items()
            if key not in ("entry", "measurement_model")
        }
        test_project_service.update_state(
            test_project["project_id"],
            "input",
            {"entry": entry_type, "measurement_model": session["measurement_model"], **fields},
            current_step=2,
            status="in_progress",
        )
    else:
        # GET 时从 session 恢复入口选择，避免点击流程条后丢失「商业问题」等选择
        entry_type = session.get("project_entry", "build_product")

    # 入口选择也写入项目状态，避免浏览器重启后业务问题路径回退为默认产品路径
    test_project_service.update_state(
        test_project["project_id"],
        "entry",
        {"entry": entry_type},
        current_step=2,
        status="in_progress",
    )

    project_input = session.get("project_inputs", {}).get(entry_type, {})

    return render_template(
        "step2_input.html",
        step="input",
        entry_type=entry_type,
        project_input=project_input,
        measurement_model=session.get("measurement_model", "ab_test"),
        show_build_product=(entry_type == "build_product"),
        show_business_question=(entry_type == "business_question"),
    )


@bp.route("/step3", methods=["GET", "POST"])
def step3_persona():
    """Step 3：生成用户画像（属性调查 + 生成/复用）。"""
    test_project = ensure_active_test_project()
    project_id = test_project["project_id"]
    reused_profile = None
    if request.method == "POST":
        # 用户画像浏览器选择了本地画像 → 直接复用，跳过 LLM 生成
        profile_id = request.form.get("selected_profile_id", "").strip()
        if profile_id:
            from app.services.persona_service import PersonaService

            try:
                reused_profile = PersonaService().reuse(profile_id)
                session["reused_profile_id"] = profile_id
                session["profile_origin"] = "reused"
                test_project_service.update_state(
                    project_id,
                    "persona",
                    {"selected_profile_id": profile_id},
                    links={"profile_id": profile_id, "profile_origin": "reused"},
                    current_step=4,
                    status="in_progress",
                )
            except FileNotFoundError:
                session.pop("reused_profile_id", None)
                session.pop("profile_origin", None)
        else:
            # 从 Step 2 提交进入：保存输入与测算模型，供画像生成/模拟使用
            entry_type = session.get("project_entry", "build_product")
            if entry_type == "business_question":
                project_input = {
                    "business_question": request.form.get("business_question", "").strip(),
                    "hypothesis": request.form.get("hypothesis", "").strip(),
                }
            else:
                project_input = {
                    "product_name": request.form.get("product_name", "").strip(),
                    "product_performance": request.form.get("product_performance", "").strip(),
                    "product_usage": request.form.get("product_usage", "").strip(),
                    "product_features": request.form.get("product_features", "").strip(),
                }

            measurement_model = request.form.get("measurement_model", "").strip()
            if measurement_model:
                session["measurement_model"] = measurement_model

            if any(project_input.values()):
                project_inputs = dict(session.get("project_inputs", {}))
                project_inputs[entry_type] = project_input
                session["project_inputs"] = project_inputs
                # 输入发生变化时，旧画像不再对应当前项目
                session.pop("reused_profile_id", None)
                session.pop("profile_origin", None)

            test_project_service.update_state(
                project_id,
                "input",
                {
                    "entry": entry_type,
                    "measurement_model": session.get("measurement_model", "ab_test"),
                    **project_input,
                },
                links=(
                    {"profile_id": None, "profile_origin": None}
                    if any(project_input.values())
                    else None
                ),
                current_step=3,
                status="in_progress",
            )
    elif session.get("reused_profile_id"):
        # 用户点击"取消复用"时清除 session，回到新建画像
        if request.args.get("cancel"):
            session.pop("reused_profile_id", None)
            session.pop("profile_origin", None)
            test_project_service.update_state(
                project_id,
                "persona",
                {"selected_profile_id": ""},
                links={"profile_id": None, "profile_origin": None},
                current_step=3,
                status="in_progress",
            )
        else:
            profile_id = session["reused_profile_id"]
            from app.services.persona_service import PersonaService

            try:
                reused_profile = PersonaService().reuse(profile_id)
            except FileNotFoundError:
                session.pop("reused_profile_id", None)
                session.pop("profile_origin", None)

    # 未生成画像时，从项目状态恢复上次填写的属性与数量
    persona_state = test_project.get("state", {}).get("persona", {})
    saved_attributes = persona_state.get("attributes")
    saved_custom = ""
    if saved_attributes:
        default_attrs = {"年龄", "收入", "技术熟练度"}
        saved_custom = next(
            (attr for attr in saved_attributes if attr not in default_attrs), ""
        )
    try:
        saved_count = int(persona_state.get("persona_count", 10) or 10)
    except (TypeError, ValueError):
        saved_count = 10

    return render_template(
        "step3_persona.html",
        step="persona",
        reused_profile=reused_profile,
        profile_origin=(
            session.get("profile_origin", "reused") if reused_profile else None
        ),
        error=None,
        selected_attributes=saved_attributes,
        custom_attribute=saved_custom,
        persona_count=max(1, min(50, saved_count)),
    )


@bp.route("/step3/generate", methods=["POST"])
def step3_generate():
    """Step 3：调用 LLM 生成用户画像，保存后回到 Step 3 预览。"""
    import logging

    from app.config import get_settings
    from app.models.project import Project
    from app.services import storage_service
    from app.services.llm.provider import get_default_provider
    from app.services.persona_service import PersonaService

    test_project = ensure_active_test_project()
    entry_type = session.get("project_entry", "build_product")
    if entry_type not in ("build_product", "business_question"):
        entry_type = "build_product"

    selected_attributes = [
        value.strip() for value in request.form.getlist("attributes[]") if value.strip()
    ]
    try:
        persona_count = int(request.form.get("persona_count", "10") or 10)
    except (TypeError, ValueError):
        persona_count = 10
    persona_count = max(1, min(50, persona_count))

    product_project = Project(
        project_id=storage_service.new_id("PRJ"),
        entry_type=entry_type,
        input=session.get("project_inputs", {}).get(entry_type, {}),
        config={"measurement_model": session.get("measurement_model", "ab_test")},
        llm_vendor=get_settings().llm_default_vendor,
    )

    try:
        storage_service.save_json(
            storage_service.project_path(product_project.project_id),
            product_project.model_dump(mode="json"),
        )
        profile = PersonaService(provider=get_default_provider()).generate(
            product_project,
            persona_count=persona_count,
            selected_attributes=selected_attributes,
        )
    except Exception as exc:  # noqa: BLE001 - 页面需要展示可读的失败原因
        logging.getLogger(__name__).exception("[step3] 画像生成失败")
        default_attrs = {"年龄", "收入", "技术熟练度"}
        return render_template(
            "step3_persona.html",
            step="persona",
            reused_profile=None,
            profile_origin=None,
            error=f"画像生成失败：{exc}",
            selected_attributes=selected_attributes,
            custom_attribute=next(
                (attr for attr in selected_attributes if attr not in default_attrs), ""
            ),
            persona_count=persona_count,
        )

    session["reused_profile_id"] = profile.profile_id
    session["profile_origin"] = "generated"
    session["project_id"] = product_project.project_id
    test_project_service.update_state(
        test_project["project_id"],
        "persona",
        {
            "attributes": selected_attributes,
            "persona_count": persona_count,
        },
        links={
            "product_project_id": product_project.project_id,
            "profile_id": profile.profile_id,
            "profile_origin": "generated",
        },
        current_step=4,
        status="in_progress",
    )
    return redirect(url_for("main.step3_persona"))


@bp.route("/step4", methods=["GET", "POST"])
def step4_simulation():
    """Step 4：模拟交互（指标调查 + 分组/轮次配置）。

    - POST：复用已保存模拟数据，或基于 Step 3 选定的画像运行新模拟
    - GET：渲染配置界面；?result=<simulation_id> 显示异步模拟完成后的结果
    """
    from app.services.simulation_service import SimulationService

    test_project = ensure_active_test_project()
    project_id = test_project["project_id"]
    simulation = None
    error = None

    # 异步模拟完成后 redirect 到 ?result=xxx
    if request.method == "GET":
        result_id = request.args.get("result", "").strip()
        if result_id:
            try:
                simulation = SimulationService().reuse(result_id)
                session["simulation_id"] = result_id  # 让 Step5 可无缝继续
                test_project_service.update_state(
                    project_id,
                    "simulation",
                    {"result": result_id},
                    links={"simulation_id": result_id},
                    current_step=5,
                    status="in_progress",
                )
            except FileNotFoundError as e:
                error = str(e)

    if request.method == "POST":
        # 1) 复用已保存模拟数据
        reuse_id = request.form.get("reuse_simulation", "").strip()
        if reuse_id:
            try:
                simulation = SimulationService().reuse(reuse_id)
                session["simulation_id"] = reuse_id  # 供 Step5 无缝分析同一份数据
                test_project_service.update_state(
                    project_id,
                    "simulation",
                    {"reuse_simulation": reuse_id},
                    links={"simulation_id": reuse_id},
                    current_step=5,
                    status="in_progress",
                )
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
                        "model": request.form.get("measurement_model")
                        or session.get("measurement_model", "ab_test"),
                        "hypothesis": request.form.get("hypothesis", "").strip(),
                        "groups": groups,
                    }
                    test_project_service.update_state(
                        project_id,
                        "simulation",
                        {
                            "metrics": metrics,
                            "hypothesis": experiment["hypothesis"],
                            "group_a": groups[0]["label"],
                            "group_b": groups[1]["label"],
                            "users_per_group": groups[0]["count"],
                            "rounds": int(request.form.get("rounds", 1) or 1),
                            "measurement_model": experiment["model"],
                        },
                    )
                    simulation = SimulationService(provider=get_default_provider()).run(
                        project_id="web",
                        profile_id=profile_id,
                        experiment=experiment,
                        metrics=metrics,
                        rounds=int(request.form.get("rounds", 1) or 1),
                    )
                    session["simulation_id"] = simulation.simulation_id
                    test_project_service.update_state(
                        project_id,
                        "simulation",
                        {"result": simulation.simulation_id},
                        links={"simulation_id": simulation.simulation_id},
                        current_step=5,
                        status="in_progress",
                    )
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
        metric_categories=get_registry().categories,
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

    test_project = ensure_active_test_project()
    project_id = test_project["project_id"]

    # 优先使用查询参数（Step5 下拉切换 / 加载分析表单），其次 session
    simulation_id = request.args.get("simulation_id", "").strip()
    if not simulation_id:
        simulation_id = session.get("simulation_id", "")
    if simulation_id:
        session["simulation_id"] = simulation_id

    # 仍无指定时，回退到 mtime 最新的一份模拟（与页面"最近一份"提示一致）
    auto_selected = False
    if not simulation_id:
        try:
            sims = SimulationService().list_all()
            if sims:
                simulation_id = sims[0]["simulation_id"]
                auto_selected = True
        except Exception:
            pass

    analysis_result = None
    charts = {}
    available_simulations = []
    metric_selector = None  # M3: 指标分析卡片的可选指标（snapshot 或注册表回退）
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
        # M3: 指标选择器数据（独立 try，失败不影响主体分析渲染）
        try:
            from app.services.metrics.engine import MetricEngine

            metric_selector = MetricEngine().selector_metrics(simulation_id)
        except Exception:
            metric_selector = None

    # 项目状态推进：自动兜底的数据不属于当前项目，不写入 link
    update_fields = {} if auto_selected else {"simulation_id": simulation_id}
    update_links = (
        {"simulation_id": simulation_id}
        if simulation_id and not auto_selected
        else None
    )
    test_project_service.update_state(
        project_id,
        "analysis",
        update_fields,
        links=update_links,
        current_step=5,
        status=(
            "completed"
            if analysis_result and not auto_selected
            else "in_progress"
        ),
    )

    return render_template(
        "step5_analysis.html",
        step="analysis",
        simulation_id=simulation_id,
        analysis=analysis_result,
        charts=charts,
        available_simulations=available_simulations,
        metric_selector=metric_selector,
        metric_categories=get_registry().categories,
        error=error,
        auto_selected=auto_selected,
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
