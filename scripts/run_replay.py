"""
回放指令汇总运行脚本
================================
扫描 flow_configs/ 下的 test_*.json / scenario_*.json，收集所有「不含 agent.* 步骤」的确定性回放指令
（录制回放、标注/配置/版本/训练/推理等纯 action 序列），合并为一份汇总
场景集，复用现有 TestEngine 一次跑完。

用法:
    python scripts/run_replay.py                 # 生成汇总 config（默认 <用户数据根>/agent_sessions/replay_all.json）
    python scripts/run_replay.py --list          # 仅列出纳入的回放文件
    python scripts/run_replay.py --run           # 生成后直接在当前 sam3 环境运行
    python scripts/run_replay.py --out PATH      # 自定义输出路径
"""

import json
import os
import re
import sys
import argparse
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from core.common.app_paths import flow_configs_dir, sessions_dir  # noqa: E402

CONFIG_DIR = flow_configs_dir()
DEFAULT_OUT = os.path.join(sessions_dir(), "replay_all.json")

# 判断某份配置是否属于「真实对话」（含 agent.* 指令）
_AGENT_RE = re.compile(r'"action"\s*:\s*"(?:agent|remote_agent)\.')
def _is_dialog(raw):
    return bool(_AGENT_RE.search(raw))


def collect_replay_files():
    """返回纳入回放汇总的配置文件路径列表（不含 agent 步骤）。"""
    files = []
    for fn in sorted(os.listdir(CONFIG_DIR)):
        if not (fn.startswith(("test_", "scenario_")) and fn.endswith(".json")):
            continue
        path = os.path.join(CONFIG_DIR, fn)
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            continue
        if _is_dialog(raw):
            continue  # 对话类跳过，交给 run_dialog.py
        files.append(path)
    return files


def build_scenarios(files):
    """合并多个配置文件里的场景与 settings。"""
    scenarios, settings = [], {}
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"[replay] 跳过 {os.path.basename(path)}: 解析失败 {e}")
            continue
        for s in data.get("test_scenarios", []):
            s = dict(s)
            s.setdefault("enabled", True)
            s["_source"] = os.path.basename(path)  # 记录来源便于溯源
            scenarios.append(s)
        if not settings and data.get("settings"):
            settings = dict(data.get("settings"))
    return scenarios, settings


def main():
    ap = argparse.ArgumentParser(description="回放指令汇总运行脚本")
    ap.add_argument("--out", default=DEFAULT_OUT, help="汇总 config 输出路径")
    ap.add_argument("--list", action="store_true", help="仅列出回放文件")
    ap.add_argument("--run", action="store_true", help="生成后直接运行")
    args = ap.parse_args()

    files = collect_replay_files()
    print(f"[replay] 纳入 {len(files)} 个回放指令文件:")
    for p in files:
        print(f"  - {os.path.basename(p)}")

    if args.list:
        return

    scenarios, base_settings = build_scenarios(files)
    # 保证测试跑完自动退出
    settings = dict(base_settings)
    settings["auto_close_on_complete"] = True

    out = {
        "name": "replay_all",
        "description": "汇总历史确定性回放指令（自动生成）",
        "settings": settings,
        "test_scenarios": scenarios,
    }

    out_path = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    enabled = sum(1 for s in scenarios if s.get("enabled", True))
    print(f"\n[replay] 汇总 {len(scenarios)} 个场景（其中 enabled={enabled}）↘ \n  {out_path}")

    if args.run:
        main_py = os.path.join(ROOT, "core", "main.py")
        print(f"[replay] 启动测试: python core/main.py --test {out_path}")
        sys.exit(subprocess.call([sys.executable, main_py, "--test", out_path], cwd=ROOT))
    else:
        print("\n运行提示:")
        print(f'  conda run -n sam3 python core/main.py --test "{out_path}"')
        print("  (或) python " + os.path.relpath(__file__, ROOT) + " --run")


if __name__ == "__main__":
    main()
