"""存储服务：项目 / 画像 / 模拟 / 分析数据的 JSON 读写。

- 目录约定（见 TECH_STACK.md §6）：
    data/projects/<project_id>/   项目工作目录
    data/profiles/                可复用的画像库
    data/simulations/             可复用的模拟数据
    data/outputs/                 导出文件
- 统一 UTF-8 写入（ensure_ascii=False）；原子写避免半截文件。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

BASE_DIR = Path("data")
PROJECTS_DIR = BASE_DIR / "projects"
PROFILES_DIR = BASE_DIR / "profiles"
SIMULATIONS_DIR = BASE_DIR / "simulations"
OUTPUTS_DIR = BASE_DIR / "outputs"


def _ensure_dirs() -> None:
    for d in (PROJECTS_DIR, PROFILES_DIR, SIMULATIONS_DIR, OUTPUTS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str) -> Path:
    """项目工作目录。"""
    return PROJECTS_DIR / project_id


# ---------- 通用 JSON 读写 ----------
def save_json(path: Path, data: dict | list, *, pretty: bool = True) -> Path:
    """原子写入 JSON 文件（临时文件 + rename）。"""
    _ensure_dirs()
    path = path if path.is_absolute() else BASE_DIR / path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2 if pretty else None)
    tmp.replace(path)
    logger.info("[storage] saved %s", path)
    return path


def load_json(path: Path) -> Any:
    """读取 JSON 文件，不存在返回 None。"""
    path = path if path.is_absolute() else BASE_DIR / path
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as f:
        return json.load(f)


# ---------- 各产物文件路径 ----------
def persona_path(profile_id: str) -> Path:
    return PROFILES_DIR / f"{profile_id}.json"


def simulation_path(simulation_id: str) -> Path:
    return SIMULATIONS_DIR / f"{simulation_id}.json"


def project_path(project_id: str) -> Path:
    return project_dir(project_id) / "project.json"


def analysis_path(simulation_id: str) -> Path:
    return SIMULATIONS_DIR / f"{simulation_id}_analysis.json"


# ---------- 列表与复用 ----------
def list_files(directory: Path) -> list[Path]:
    """列出目录下所有 JSON 文件（按修改时间倒序）。"""
    _ensure_dirs()
    return sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def new_id(prefix: str) -> str:
    """生成简单唯一 ID：P-20260804-0001 形式。"""
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{stamp}"
