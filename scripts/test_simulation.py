"""模拟交互 CLI 测试脚本（Phase 3）。

用法：
    # 基于已有画像运行 A/B 模拟（需先有画像，可用 scripts/test_persona.py 生成）
    python scripts/test_simulation.py --profile P-20260805-142009 --vendor siliconflow

    # 自定义分组配置与指标
    python scripts/test_simulation.py --profile P-xxx --group-a 对照组 --group-b 实验组 --users-per-group 10 --metrics 转化率 留存率

    # 多轮模拟
    python scripts/test_simulation.py --profile P-xxx --rounds 2

    # 复用已保存的模拟数据（不调用 LLM）
    python scripts/test_simulation.py --reuse S-20260805-000000

    # 列出所有已保存模拟数据
    python scripts/test_simulation.py --list

    # 列出可用画像（方便选择 --profile）
    python scripts/test_simulation.py --list-profiles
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
    """读取 Windows 系统/用户环境变量（从注册表，兼容 setx 设置后未重启终端的情况）。"""
    val = os.environ.get(name)
    if val:
        return val

    if sys.platform == "win32":
        try:
            import winreg

            for scope in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    key = winreg.OpenKey(scope, r"Environment", 0, winreg.KEY_READ)
                    val, _ = winreg.QueryValueEx(key, name)
                    winreg.CloseKey(key)
                    if val:
                        return val
                except (FileNotFoundError, OSError):
                    pass
        except ImportError:
            pass

    return ""


def _build_provider(vendor: str, model: str | None, api_key: str | None,
                    base_url: str | None, timeout: int):
    """构建 LLM Provider，优先使用 CLI 参数，其次环境变量。"""
    from app.services.llm.provider import get_provider

    if api_key is None:
        api_key = _read_system_env(f"{vendor.upper()}_API_KEY")
    if not api_key:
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

    if model is None:
        model = _read_system_env(f"{vendor.upper()}_MODEL")
    if not model:
        defaults = {
            "siliconflow": "deepseek-ai/DeepSeek-V4-Flash",
            "deepseek": "deepseek-chat",
            "openai": "gpt-4o-mini",
        }
        model = defaults.get(vendor, "")
    if not model:
        return None

    if base_url is None:
        base_url = _read_system_env(f"{vendor.upper()}_BASE_URL")
    if base_url is None:
        defaults = {
            "siliconflow": "https://api.siliconflow.cn/v1",
            "deepseek": "https://api.deepseek.com",
            "openai": None,
        }
        base_url = defaults.get(vendor)

    return get_provider(vendor=vendor, api_key=api_key, model=model,
                        base_url=base_url, timeout=timeout)


def main():
    parser = argparse.ArgumentParser(
        description="模拟交互测试脚本",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    # LLM 连接参数
    parser.add_argument("--vendor", default=None, help="LLM 厂商：siliconflow / deepseek / openai")
    parser.add_argument("--model", default=None, help="模型 ID（默认从环境变量读取）")
    parser.add_argument("--api-key", default=None, help="API Key（默认从环境变量读取）")
    parser.add_argument("--base-url", default=None, help="API 基地址（默认按厂商自动选择）")
    parser.add_argument("--timeout", type=int, default=120, help="请求超时秒数")

    # 模拟参数
    parser.add_argument("--profile", default=None, help="用户画像 profile_id（必需）")
    parser.add_argument("--metrics", nargs="*", default=["转化率", "留存率"],
                        help="目标指标")
    parser.add_argument("--rounds", type=int, default=1, help="模拟轮次（默认 1）")
    parser.add_argument("--group-a", default="对照组", help="A 组名称")
    parser.add_argument("--group-b", default="实验组", help="B 组名称")
    parser.add_argument("--users-per-group", type=int, default=10,
                        help="每组用户数（默认 10）")
    parser.add_argument("--hypothesis", default="", help="实验假设（可选）")

    # 其他操作
    parser.add_argument("--reuse", default=None, help="复用已保存模拟数据的 simulation_id")
    parser.add_argument("--list", action="store_true", help="列出所有已保存模拟数据")
    parser.add_argument("--list-profiles", action="store_true", help="列出可用画像")

    args = parser.parse_args()

    if args.list:
        _list_simulations()
        return
    if args.list_profiles:
        _list_profiles()
        return

    if args.reuse:
        print(f"复用模拟数据: {args.reuse}（不调用 LLM）")
        _reuse_simulation(args.reuse)
        return

    if not args.profile:
        print("[错误] 请指定 --profile <profile_id>（可用 --list-profiles 查看）")
        sys.exit(1)

    vendor = args.vendor or _read_system_env("LLM_DEFAULT_VENDOR") or "siliconflow"
    provider = _build_provider(vendor=vendor, model=args.model, api_key=args.api_key,
                               base_url=args.base_url, timeout=args.timeout)
    if provider is None:
        _print_api_key_help(vendor)
        sys.exit(1)

    print("=== 模拟交互测试 ===")
    print(f"厂商:   {vendor}")
    print(f"模型:   {provider.model}")
    print(f"画像:   {args.profile}")
    print(f"分组:   {args.group_a} / {args.group_b}（每组 {args.users_per_group} 人）")
    print(f"轮次:   {args.rounds}")
    print(f"指标:   {args.metrics}")
    print()

    from app.services.simulation_service import SimulationService

    experiment = {
        "model": "ab_test",
        "hypothesis": args.hypothesis,
        "groups": [
            {"name": "A", "label": args.group_a, "description": "基准方案", "count": args.users_per_group},
            {"name": "B", "label": args.group_b, "description": "实验方案", "count": args.users_per_group},
        ],
    }

    def on_progress(done: int, total: int):
        pct = done / total * 100
        print(f"\r  进度: {done}/{total} ({pct:.0f}%)", end="", flush=True)

    svc = SimulationService(provider=provider, max_workers=3)
    print("开始模拟...")
    start_time = time.time()

    try:
        simulation = svc.run(
            project_id=f"TEST-{int(time.time())}",
            profile_id=args.profile,
            experiment=experiment,
            metrics=args.metrics,
            rounds=args.rounds,
            progress_cb=on_progress,
        )
    except Exception as e:
        print(f"\n\n[错误] 模拟失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    elapsed = time.time() - start_time
    print(f"\n\n模拟完成！耗时 {elapsed:.1f}s")
    _print_simulation(simulation)


def _print_api_key_help(vendor: str):
    env_var = f"{vendor.upper()}_API_KEY"
    model_var = f"{vendor.upper()}_MODEL"
    print(f"\n[错误] 厂商 [{vendor}] 的 API Key 未配置。")
    print("\n请通过以下任一方式提供：")
    print(f"  1. 命令行参数：--api-key sk-xxx --model <模型ID> --vendor {vendor}")
    print(f"  2. 环境变量：")
    print(f'     $env:{env_var}="sk-xxx"')
    print(f'     $env:{model_var}="<模型ID>"')
    print(f"  3. .env 文件（项目根目录）：")
    print(f"     {env_var}=sk-xxx")


def _list_profiles():
    """列出可用画像。"""
    from app.services import storage_service as storage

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
        print(f"  {data.get('profile_id', '?')}  |  {len(data.get('personas', []))} 个画像")


def _list_simulations():
    """列出已保存模拟数据。"""
    from app.services.simulation_service import SimulationService

    sims = SimulationService().list_all()
    if not sims:
        print("暂无已保存模拟数据。")
        return

    print(f"共 {len(sims)} 个模拟数据：")
    print("-" * 80)
    for s in sims:
        groups = [g.get("name") for g in s.get("groups", [])]
        print(f"  {s.get('simulation_id', '?')}  |  {s.get('user_count', 0)} 用户  |  "
              f"分组: {','.join(groups)}  |  画像: {s.get('profile_id', '?')}")


def _reuse_simulation(simulation_id: str):
    """复用模拟数据。"""
    from app.services.simulation_service import SimulationService

    try:
        simulation = SimulationService().reuse(simulation_id)
    except FileNotFoundError as e:
        print(f"[错误] {e}")
        sys.exit(1)
    _print_simulation(simulation)


def _print_simulation(simulation):
    """打印模拟结果。"""
    print(f"\n{'=' * 60}")
    print(f"Simulation ID: {simulation.simulation_id}")
    print(f"画像 ID:       {simulation.profile_id}")
    print(f"用户数量:      {len(simulation.users)}")
    meta = simulation.llm_meta
    print(f"LLM 厂商:      {meta.get('vendor', '')}")
    print(f"模型:          {meta.get('model', '')}")
    print(f"Token 用量:    {meta.get('total_tokens', 0)} "
          f"(prompt={meta.get('prompt_tokens', 0)}, "
          f"completion={meta.get('completion_tokens', 0)})")
    print(f"{'=' * 60}")

    # 按分组统计
    from collections import defaultdict
    by_group: dict[str, dict] = defaultdict(lambda: {"total": 0, "converted": 0})
    for u in simulation.users:
        by_group[u.group]["total"] += 1
        if u.conversion:
            by_group[u.group]["converted"] += 1

    print("\n分组转化率：")
    for group, stats in by_group.items():
        rate = stats["converted"] / stats["total"] * 100 if stats["total"] else 0
        print(f"  {group}: {stats['converted']}/{stats['total']} ({rate:.1f}%)")

    print("\n前 5 个用户行为序列：")
    for u in simulation.users[:5]:
        events = [e.event for e in u.behavior_sequence[:6]]
        print(f"  {u.user_id} [{u.group}] conv={u.conversion} {u.conversion_stage or '-'}: "
              f"{' → '.join(events)}")

    print(f"\n{'=' * 60}")
    print(f"数据已保存到: data/simulations/{simulation.simulation_id}.json")
    print(f"复用命令: python scripts/test_simulation.py --reuse {simulation.simulation_id}")
    print(f"列出模拟: python scripts/test_simulation.py --list")


if __name__ == "__main__":
    main()
