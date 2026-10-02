"""用户画像生成 CLI 测试脚本。

用法：
    # 方式 1：通过命令行参数直接传 API Key 和模型
    python scripts/test_persona.py --api-key sk-xxx --model deepseek-ai/DeepSeek-V4-Flash --vendor siliconflow

    # 方式 2：通过环境变量（适合不想在命令行暴露 Key）
    $env:SILICONFLOW_API_KEY="sk-xxx"
    python scripts/test_persona.py --vendor siliconflow --model deepseek-ai/DeepSeek-V4-Flash

    # 方式 3：用 .env 文件（pydantic-settings 自动加载）
    # 在项目根目录创建 .env 写入 SILICONFLOW_API_KEY=sk-xxx
    python scripts/test_persona.py --vendor siliconflow

    # 指定画像数量和产品信息
    python scripts/test_persona.py --count 10 --product "AI记账助手" --usage "个人记账"

    # 自定义 base_url（如使用代理或私有部署）
    python scripts/test_persona.py --vendor siliconflow --base-url https://api.siliconflow.cn/v1

    # 复用已生成的画像（不调用 LLM）
    python scripts/test_persona.py --reuse P-20260805-143022

    # 列出所有已保存画像
    python scripts/test_persona.py --list
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

# 确保项目根目录可导入
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read_system_env(name: str) -> str:
    """读取 Windows 系统/用户环境变量（从注册表，兼容 setx 设置后未重启终端的情况）。

    os.environ 只继承父进程的环境变量，setx 写入注册表后旧进程看不到。
    此函数直接读注册表作为回退方案。
    """
    # 先试 os.environ（如果终端已刷新则直接可用）
    val = os.environ.get(name)
    if val:
        return val

    # Windows 回退：读注册表
    if sys.platform == "win32":
        try:
            import winreg

            # 先读用户级，再读系统级
            for scope in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    key = winreg.OpenKey(
                        scope,
                        r"Environment",
                        0,
                        winreg.KEY_READ,
                    )
                    val, _ = winreg.QueryValueEx(key, name)
                    winreg.CloseKey(key)
                    if val:
                        return val
                except (FileNotFoundError, OSError):
                    pass
        except ImportError:
            pass

    return ""


def main():
    parser = argparse.ArgumentParser(
        description="用户画像生成测试脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    # LLM 连接参数
    parser.add_argument("--vendor", default=None,
                        help="LLM 厂商：siliconflow / deepseek / openai（默认从环境变量 LLM_DEFAULT_VENDOR 读取）")
    parser.add_argument("--model", default=None,
                        help="模型 ID，如 deepseek-ai/DeepSeek-V4-Flash（默认从环境变量读取）")
    parser.add_argument("--api-key", default=None,
                        help="API Key（默认从环境变量 *_API_KEY 读取）")
    parser.add_argument("--base-url", default=None,
                        help="API 基地址（默认按厂商自动选择）")
    parser.add_argument("--timeout", type=int, default=120, help="请求超时秒数（默认 120）")

    # 生成参数
    parser.add_argument("--count", type=int, default=5, help="生成画像数量（默认 5）")
    parser.add_argument("--product", default="AI 记账助手", help="产品名称")
    parser.add_argument("--performance", default="基于大模型的智能记账，支持发票识别、自动分类", help="产品性能描述")
    parser.add_argument("--usage", default="个人记账、小微企业财务分析", help="产品主要用途")
    parser.add_argument("--features", default="AI 自动分类、多平台同步、隐私加密", help="产品特色卖点")
    parser.add_argument("--attrs", nargs="*", default=["年龄", "收入", "技术熟练度"],
                        help="用户属性调查选项")

    # 其他操作
    parser.add_argument("--reuse", default=None, help="复用已有画像的 profile_id")
    parser.add_argument("--list", action="store_true", help="列出所有已保存画像")

    args = parser.parse_args()

    # 列出画像
    if args.list:
        _list_profiles()
        return

    # 复用画像
    if args.reuse:
        print(f"复用画像: {args.reuse}（不调用 LLM）")
        _reuse_profile(args.reuse)
        return

    # 生成新画像
    vendor = args.vendor or _read_system_env("LLM_DEFAULT_VENDOR") or "siliconflow"
    print(f"=== 用户画像生成测试 ===")
    print(f"厂商:   {vendor}")

    # 获取 provider
    provider = _build_provider(
        vendor=vendor,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
        timeout=args.timeout,
    )
    if provider is None:
        _print_api_key_help(vendor)
        sys.exit(1)

    print(f"模型:   {provider.model}")
    print(f"基地址: {provider.base_url or '(默认)'}")
    print(f"产品:   {args.product}")
    print(f"画像数: {args.count}")
    print(f"属性:   {args.attrs}")
    print()

    # 构造项目
    from app.models.project import Project
    from app.services.persona_service import PersonaService

    project = Project(
        project_id=f"TEST-{int(time.time())}",
        entry_type="build_product",
        input={
            "product_name": args.product,
            "product_performance": args.performance,
            "product_usage": args.usage,
            "product_features": args.features,
        },
        llm_vendor=vendor,
    )

    svc = PersonaService(provider=provider, max_workers=3, batch_size=5)

    # 进度回调
    def on_progress(done: int, total: int):
        pct = done / total * 100
        print(f"\r  进度: {done}/{total} ({pct:.0f}%)", end="", flush=True)

    print("开始生成...")
    start_time = time.time()

    try:
        profile = svc.generate(
            project=project,
            persona_count=args.count,
            selected_attributes=args.attrs,
            progress_cb=on_progress,
        )
    except Exception as e:
        print(f"\n\n[错误] 生成失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    elapsed = time.time() - start_time
    print(f"\n\n生成完成！耗时 {elapsed:.1f}s")
    _print_profile(profile)


def _build_provider(
    vendor: str,
    model: str | None,
    api_key: str | None,
    base_url: str | None,
    timeout: int,
):
    """构建 LLM Provider，优先使用 CLI 参数，其次环境变量。"""
    from app.services.llm.provider import get_provider

    # API Key：CLI > 环境变量
    if api_key is None:
        api_key = _read_system_env(f"{vendor.upper()}_API_KEY")
    if not api_key:
        # 尝试从 .env 加载
        try:
            from app.config import get_current_llm_config, get_settings
            os.environ.setdefault("LLM_DEFAULT_VENDOR", vendor)
            get_settings.cache_clear()
            cfg = get_current_llm_config()
            api_key = cfg["api_key"]
            if model is None:
                model = cfg["model"]
            if base_url is None:
                base_url = cfg.get("base_url")
        except Exception:
            pass

    if not api_key:
        return None

    # Model：CLI > 环境变量 > 默认值
    if model is None:
        model = _read_system_env(f"{vendor.upper()}_MODEL")
    if not model:
        # 厂商默认模型
        defaults = {
            "siliconflow": "deepseek-ai/DeepSeek-V4-Flash",
            "deepseek": "deepseek-chat",
            "openai": "gpt-4o-mini",
        }
        model = defaults.get(vendor, "")
    if not model:
        return None

    # Base URL：CLI > 环境变量 > 厂商默认
    if base_url is None:
        base_url = _read_system_env(f"{vendor.upper()}_BASE_URL")
    if base_url is None:
        defaults = {
            "siliconflow": "https://api.siliconflow.cn/v1",
            "deepseek": "https://api.deepseek.com",
            "openai": None,
        }
        base_url = defaults.get(vendor)

    return get_provider(
        vendor=vendor,
        api_key=api_key,
        model=model,
        base_url=base_url,
        timeout=timeout,
    )


def _print_api_key_help(vendor: str):
    """打印 API Key 配置帮助。"""
    env_var = f"{vendor.upper()}_API_KEY"
    model_var = f"{vendor.upper()}_MODEL"
    print(f"\n[错误] 厂商 [{vendor}] 的 API Key 未配置。")
    print(f"\n请通过以下任一方式提供：")
    print(f"  1. 命令行参数：")
    print(f'     python scripts/test_persona.py --api-key sk-xxx --model deepseek-ai/DeepSeek-V4-Flash --vendor {vendor}')
    print(f"  2. 环境变量：")
    print(f'     $env:{env_var}="sk-xxx"')
    print(f'     $env:{model_var}="deepseek-ai/DeepSeek-V4-Flash"')
    print(f"  3. .env 文件（项目根目录）：")
    print(f"     {env_var}=sk-xxx")
    print(f"     {model_var}=deepseek-ai/DeepSeek-V4-Flash")


def _list_profiles():
    """列出已保存画像。"""
    from app.services import storage_service as storage

    storage._ensure_dirs()
    profiles = []
    for path in storage.list_files(storage.PROFILES_DIR):
        data = storage.load_json(path)
        if data:
            profiles.append(data)

    if not profiles:
        print("暂无已保存画像。")
        return

    print(f"共 {len(profiles)} 个画像：")
    print("-" * 80)
    for data in profiles:
        meta = data.get("llm_meta", {})
        print(f"  {data.get('profile_id', '?')}  |  "
              f"{len(data.get('personas', []))} 个画像  |  "
              f"厂商: {meta.get('vendor', '?')}  |  "
              f"模型: {meta.get('model', '?')}  |  "
              f"时间: {meta.get('generated_at', '?')}")


def _reuse_profile(profile_id: str):
    """复用画像。"""
    from app.services.persona_service import PersonaService
    from tests.fakes.fake_provider import FakeProvider

    svc = PersonaService(provider=FakeProvider())
    try:
        profile = svc.reuse(profile_id)
    except FileNotFoundError as e:
        print(f"[错误] {e}")
        sys.exit(1)
    _print_profile(profile)


def _print_profile(profile):
    """打印画像结果。"""
    print(f"\n{'=' * 60}")
    print(f"Profile ID:   {profile.profile_id}")
    print(f"项目 ID:      {profile.project_id}")
    print(f"画像数量:     {len(profile.personas)}")
    print(f"LLM 厂商:     {profile.llm_meta.get('vendor', '')}")
    print(f"模型:         {profile.llm_meta.get('model', '')}")
    print(f"Token 用量:   {profile.llm_meta.get('total_tokens', 0)} "
          f"(prompt={profile.llm_meta.get('prompt_tokens', 0)}, "
          f"completion={profile.llm_meta.get('completion_tokens', 0)})")
    print(f"{'=' * 60}")

    for i, p in enumerate(profile.personas):
        print(f"\n--- 画像 {i + 1}: {p.user_id} ---")
        print(f"属性: {json.dumps(p.attributes, ensure_ascii=False, indent=2)}")
        print(f"行为特征: {', '.join(p.behavior_features)}")

    print(f"\n{'=' * 60}")
    print(f"画像已保存到: data/profiles/{profile.profile_id}.json")
    print(f"复用命令: python scripts/test_persona.py --reuse {profile.profile_id}")
    print(f"列出画像: python scripts/test_persona.py --list")


if __name__ == "__main__":
    main()
