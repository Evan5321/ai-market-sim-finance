"""提示词模板包。"""
from app.services.llm.prompts.manager import (
    TemplateInfo,
    list_templates,
    load_prompt,
    load_system_prompt,
    get_latest_version,
)

__all__ = [
    "TemplateInfo",
    "list_templates",
    "load_prompt",
    "load_system_prompt",
    "get_latest_version",
]
