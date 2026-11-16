# SPDX-License-Identifier: AGPL-3.0-or-later
"""首启动状态（packaging-plan.md P5）

- 落盘：userdata/output/state/first_run.json（开发态为项目根 output/state/first_run.json）；
- 快速路径：is_first_run() 只做一次 os.path.exists（单次 stat），远低于 1s，
  向导弹出判断不得触发任何子进程或重 IO；
- 环境摘要：优先读安装器写入的 env.json（§3 字段合同），缺失时由向导
  用 env_probe 子进程补齐（P1），本模块保持无状态、无 Qt 依赖；
- 推理来源选择记录在 choices 中，P6 云端 provider 据此读取（read_choices）。
"""
import json
import os
import time

from core.common.app_paths import config_dir, state_dir

SCHEMA = 1


def first_run_path() -> str:
    """first_run.json 完整路径。"""
    return os.path.join(state_dir(), "first_run.json")


def is_first_run() -> bool:
    """首启动判定（快速路径：单次 stat，<1s）。"""
    try:
        return not os.path.exists(first_run_path())
    except OSError:
        return True


def env_json_path() -> str:
    """安装器写入的 env.json 路径（打包态 userdata/config/env.json）。"""
    return os.path.join(config_dir(), "env.json")


def read_env():
    """读 env.json；缺失或损坏返回 None（由调用方走 env_probe 补齐）。"""
    try:
        with open(env_json_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def summary_rows(env):
    """归一化环境摘要行：[(标签, 值, 级别)]，级别 ok/warn/missing。

    env 可来自 env.json（安装器写入）或 env_probe 结果改写（键名对齐）。
    """
    if not isinstance(env, dict) or not env:
        return []
    rows = []

    py_v = env.get("python_version")
    rows.append(("Python", str(py_v) if py_v else "未检测到", "ok" if py_v else "missing"))

    torch_v = env.get("torch")
    rows.append(("PyTorch", str(torch_v) if torch_v else "未安装（本软件不打包运行时）",
                 "ok" if torch_v else "missing"))

    cuda = env.get("cuda")
    if cuda:
        gpu = env.get("gpu_arch")
        rows.append(("CUDA / GPU", "%s / %s" % (cuda, gpu or "未知架构"),
                     "ok" if gpu else "warn"))
    else:
        rows.append(("CUDA / GPU", "无（CPU 推理）", "warn"))

    tier = env.get("tier")
    rows.append(("推理档位", str(tier) if tier else "-", "ok" if tier else "missing"))

    base_python = env.get("base_python")
    if base_python:
        rows.append(("基础环境", str(base_python), "ok"))
    return rows


def mark_completed(choices) -> str:
    """首启动完成落盘（幂等覆盖）。choices 如 {"inference": "local"}。"""
    path = first_run_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {
        "schema": SCHEMA,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "choices": dict(choices or {}),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def read_choices():
    """读取已完成的首启动选择；未完成/损坏返回 None（P6 云端 provider 使用）。"""
    try:
        with open(first_run_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        choices = data.get("choices") if isinstance(data, dict) else None
        return choices if isinstance(choices, dict) else None
    except (OSError, ValueError):
        return None
