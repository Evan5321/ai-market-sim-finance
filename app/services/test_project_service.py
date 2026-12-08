"""测试项目管理服务。

一个"测试项目"对应一次完整的 5 步流程，独立保存在
``data/test_projects/<project_id>.json`` 中：

- meta：名称、描述、状态、当前步骤、创建/更新时间
- state：各步骤表单的实时快照（key 为 entry/input/persona/simulation/analysis）
- links：关联的 PRJ / 画像 / 模拟数据
- history：最近 20 次状态快照，用于误操作后的撤销

该服务只负责持久化，不依赖 Flask session。
"""
from __future__ import annotations

import copy
import json
import logging
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from app.services import storage_service

logger = logging.getLogger(__name__)

BASE_DIR = Path("data") / "test_projects"
_ID_RE = re.compile(r"^TP-\d{8}-\d{6}-[0-9a-f]{4}$")
_LOCK = threading.RLock()
_HISTORY_LIMIT = 20

STEP_KEYS = ("entry", "input", "persona", "simulation", "analysis")
STEP_NUMBERS = {key: index + 1 for index, key in enumerate(STEP_KEYS)}
STEP_LABELS = {
    1: "选择入口",
    2: "输入与配置",
    3: "生成用户画像",
    4: "模拟交互",
    5: "分析与建议",
}
STATUS_LABELS = {
    "draft": "草稿",
    "in_progress": "进行中",
    "completed": "已完成",
}


def _ensure_dir() -> None:
    BASE_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_id() -> str:
    """生成带随机后缀的项目 ID，避免同一秒创建冲突。"""
    return f"TP-{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"


def _path(project_id: str) -> Path:
    if not _ID_RE.match(project_id or ""):
        raise ValueError("测试项目 ID 格式不正确")
    return BASE_DIR / f"{project_id}.json"


def create(name: str, description: str = "") -> dict[str, Any]:
    """新建测试项目并落盘。"""
    name = (name or "").strip()
    description = (description or "").strip()
    if not name:
        raise ValueError("请输入测试项目名称")
    if len(name) > 80:
        raise ValueError("测试项目名称不能超过 80 个字符")
    if len(description) > 2000:
        raise ValueError("测试项目描述不能超过 2000 个字符")

    project = {
        "project_id": new_id(),
        "name": name,
        "description": description,
        "status": "draft",
        "current_step": 1,
        "revision": 1,
        "created_at": _now(),
        "updated_at": _now(),
        "state": {},
        "links": {},
        "history": [],
    }
    save(project)
    logger.info("[test_project] 已创建 %s（%s）", project["project_id"], name)
    return project


def get(project_id: str | None) -> dict[str, Any] | None:
    """读取项目；不存在或 ID 非法返回 None。"""
    if not project_id:
        return None
    try:
        data = storage_service.load_json(_path(project_id))
    except (ValueError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def list_all() -> list[dict[str, Any]]:
    """按更新时间倒序列出所有测试项目。"""
    _ensure_dir()
    projects: list[dict[str, Any]] = []
    for path in BASE_DIR.glob("TP-*.json"):
        try:
            data = storage_service.load_json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("project_id"):
            projects.append(data)
    projects.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
    return projects


def save(project: dict[str, Any]) -> dict[str, Any]:
    """保存项目并刷新 updated_at。"""
    _ensure_dir()
    project["updated_at"] = _now()
    project["revision"] = int(project.get("revision", 0))
    project.setdefault("state", {})
    project.setdefault("links", {})
    project.setdefault("history", [])
    storage_service.save_json(_path(project["project_id"]), project)
    return project


def _snapshot(project: dict[str, Any]) -> dict[str, Any]:
    return {
        "at": _now(),
        "step": int(project.get("current_step", 1)),
        "state": copy.deepcopy(project.get("state", {})),
        "links": copy.deepcopy(project.get("links", {})),
    }


def _normalize_step(step: str) -> str:
    if step not in STEP_KEYS:
        raise ValueError("无效的步骤")
    return step


def update_state(
    project_id: str,
    step: str,
    fields: dict[str, Any] | None = None,
    *,
    links: dict[str, Any] | None = None,
    current_step: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """合并某一步的表单快照，并按需更新关联数据/步骤/状态。

    每次真实变化都会把"变化前"的状态写入 history，供撤销使用。
    """
    step = _normalize_step(step)
    fields = fields or {}
    if not isinstance(fields, dict):
        raise ValueError("fields 必须是 JSON 对象")

    with _LOCK:
        project = get(project_id)
        if not project:
            raise FileNotFoundError("测试项目不存在")

        state = project.setdefault("state", {})
        old_step = copy.deepcopy(state.get(step, {}))
        new_step = dict(old_step)
        new_step.update(fields)
        new_links = dict(project.get("links", {}))
        if links:
            for key, value in links.items():
                if value is None:
                    new_links.pop(key, None)
                else:
                    new_links[key] = value

        changed = (
            new_step != old_step
            or new_links != project.get("links", {})
            or (current_step is not None and int(current_step) != project.get("current_step"))
            or (status is not None and status != project.get("status"))
        )
        if not changed:
            return project

        history = project.setdefault("history", [])
        snap = _snapshot(project)
        if not history or history[-1].get("state") != snap["state"] or history[-1].get("links") != snap["links"]:
            history.append(snap)
            if len(history) > _HISTORY_LIMIT:
                del history[: len(history) - _HISTORY_LIMIT]

        state[step] = new_step
        project["links"] = new_links
        if current_step is not None:
            project["current_step"] = max(1, min(5, int(current_step)))
        if status:
            project["status"] = status
        project["revision"] = int(project.get("revision", 0)) + 1
        save(project)
        return project


def undo(project_id: str) -> dict[str, Any]:
    """恢复到上一次自动保存前的状态。"""
    with _LOCK:
        project = get(project_id)
        if not project:
            raise FileNotFoundError("测试项目不存在")
        history = project.get("history", [])
        if not history:
            raise ValueError("没有可撤销的历史版本")
        snap = history.pop()
        project["state"] = snap.get("state", {})
        project["links"] = snap.get("links", {})
        project["current_step"] = int(snap.get("step", 1))
        project["status"] = _status_for_step(project["current_step"])
        project["revision"] = int(project.get("revision", 0)) + 1
        save(project)
        logger.info("[test_project] 已撤销 %s 到步骤 %s", project_id, project["current_step"])
        return project


def _status_for_step(step: int) -> str:
    if step <= 1:
        return "draft"
    if step >= 5:
        return "completed"
    return "in_progress"


def set_status(project_id: str, status: str) -> dict[str, Any]:
    if status not in STATUS_LABELS:
        raise ValueError("无效的项目状态")
    project = get(project_id)
    if not project:
        raise FileNotFoundError("测试项目不存在")
    project["status"] = status
    project["revision"] = int(project.get("revision", 0)) + 1
    return save(project)


def export_bundle(project_id: str) -> dict[str, Any]:
    """导出项目元数据、表单快照及关联产物。"""
    project = get(project_id)
    if not project:
        raise FileNotFoundError("测试项目不存在")
    links = project.get("links", {})

    def _safe_load(path_factory, value):
        if not value:
            return None
        try:
            return storage_service.load_json(path_factory(value))
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    bundle: dict[str, Any] = {
        "exported_at": _now(),
        "test_project": project,
    }
    product_project = _safe_load(
        storage_service.project_path, links.get("product_project_id")
    )
    if product_project is not None:
        bundle["product_project"] = product_project
    profile = _safe_load(storage_service.persona_path, links.get("profile_id"))
    if profile is not None:
        bundle["profile"] = profile
    simulation = _safe_load(
        storage_service.simulation_path, links.get("simulation_id")
    )
    if simulation is not None:
        bundle["simulation"] = simulation
        analysis = _safe_load(
            storage_service.analysis_path, links.get("simulation_id")
        )
        if analysis is not None:
            bundle["analysis"] = analysis
    return bundle


def summary(project: dict[str, Any]) -> dict[str, Any]:
    """给模板使用的轻量摘要。"""
    step = int(project.get("current_step", 1))
    return {
        "project_id": project.get("project_id", ""),
        "name": project.get("name", "未命名项目"),
        "description": project.get("description", ""),
        "status": project.get("status", "draft"),
        "status_label": STATUS_LABELS.get(project.get("status", "draft"), "草稿"),
        "current_step": step,
        "step_label": STEP_LABELS.get(step, f"Step {step}"),
        "updated_at": project.get("updated_at", ""),
        "created_at": project.get("created_at", ""),
        "persona_ready": bool(project.get("links", {}).get("profile_id")),
        "simulation_ready": bool(project.get("links", {}).get("simulation_id")),
    }
