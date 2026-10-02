"""提示词模板管理器。

- 模板文件命名规则：{name}_v{version}.txt（如 persona_v1.txt）
- system 前缀固定，由 OpenAIProvider 自动注入（Prompt Caching 友好）
- load_prompt() 加载并渲染模板（str.format 变量替换）
- list_templates() 列出所有可用模板
- 模板改动通过版本号管理（v1 → v2），不破坏旧流程
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from string import Template
from typing import NamedTuple

logger = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parent

# 模板文件名解析规则
_TEMPLATE_PATTERN = re.compile(r"^(.+?)_v(\d+)\.txt$")

# 变量占位符：{var_name}（仅匹配字母/数字/下划线，不匹配 JSON 花括号）
_VAR_PATTERN = re.compile(r"\{([a-zA-Z_]\w*)\}")


class TemplateInfo(NamedTuple):
    """模板信息。"""

    name: str
    version: int
    filename: str
    path: Path


def list_templates() -> list[TemplateInfo]:
    """列出所有可用模板，按 name 分组返回每个模板的最新版本。"""
    templates: list[TemplateInfo] = []
    for p in _PROMPTS_DIR.glob("*.txt"):
        m = _TEMPLATE_PATTERN.match(p.name)
        if m:
            templates.append(
                TemplateInfo(
                    name=m.group(1),
                    version=int(m.group(2)),
                    filename=p.name,
                    path=p,
                )
            )
    templates.sort(key=lambda t: (t.name, t.version))
    return templates


def get_latest_version(name: str) -> int:
    """获取指定模板的最新版本号。"""
    versions = [t.version for t in list_templates() if t.name == name]
    return max(versions) if versions else 1


def load_prompt(name: str, version: int | None = None, **variables: str) -> str:
    """加载并渲染提示词模板。

    Args:
        name: 模板名（如 "persona"、"simulation"、"suggestion"）
        version: 版本号，None 时自动使用最新版本
        **variables: 模板变量（通过 str.format 替换 {var_name}）

    Returns:
        渲染后的提示词文本

    Raises:
        FileNotFoundError: 模板不存在
        KeyError: 模板变量缺失
    """
    if version is None:
        version = get_latest_version(name)

    filename = f"{name}_v{version}.txt"
    path = _PROMPTS_DIR / filename

    if not path.exists():
        available = [t.filename for t in list_templates()]
        raise FileNotFoundError(
            f"提示词模板不存在: {filename}（可用: {', '.join(available) or '无'}）"
        )

    text = path.read_text(encoding="utf-8")

    # 使用正则替换 {var_name} 占位符（避免 JSON 花括号被 str.format 误解析）
    # 仅替换 variables 中提供的变量名，未提供的变量名保留原样并警告
    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        if var_name in variables:
            return str(variables[var_name])
        logger.warning("[prompt] 模板 %s 变量 {%s} 未提供值，保留原样", filename, var_name)
        return match.group(0)

    return _VAR_PATTERN.sub(_replace, text)


def load_system_prompt(name: str = "system", version: int | None = None) -> str:
    """加载 system 提示词（不含变量替换，直接返回原文）。

    如果不存在 system_v*.txt 则返回空字符串（由 Provider 的固定前缀兜底）。
    """
    if version is None:
        version = get_latest_version(name)

    filename = f"{name}_v{version}.txt"
    path = _PROMPTS_DIR / filename

    if not path.exists():
        return ""

    return path.read_text(encoding="utf-8").strip()
